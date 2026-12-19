import json
import desktop
import catalog
import sqlite3
import threading
import time
from contextlib import asynccontextmanager, closing
from datetime import UTC, date, timedelta
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from typing import Literal
from monitor import now, fetch, pages, save, evaluate, Failure

root=desktop.data_dir()
database=root/'orders.sqlite'
credentials=desktop.credentials()
backup=root/'snapshot.bak'
lock=threading.Lock()
local_changes=threading.Lock()
state=dict(progress='',error='',next=None)


class Settings(BaseModel):
    shops:list[int]=[]
    interval:Literal[0,15,30,60,120]=30
    history:int=Field(30,ge=1,le=36500)
    normal:list[int]=[3,5,7,7,14]
    holiday:list[int]=[3,5,7,7,14]
    profile:Literal['normal','holiday']='normal'
    automatic:bool=False
    holiday_start:str=''
    holiday_end:str=''
    zone:str='America/New_York'
    business:bool=False
    company:str=''
    format:str='en-US'
    theme:str='light'


def connect():
    db=sqlite3.connect(database,timeout=30)
    db.row_factory=sqlite3.Row
    return db


def init():
    database.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with closing(connect()) as db:
        version=db.execute('pragma user_version').fetchone()[0]
        if version>1:
            raise RuntimeError('Database requires a newer POD Sentinel version.')
        if version==0:
            db.executescript("""
            begin;
            create table settings(value text);
            create table stores(id integer primary key,title text);
            create table orders(k text primary key,shop integer,num text,customer text,status text,created text,start text,finish text);
            create table providers(id text primary key);
            create table items(k text,provider text references providers,title text,qty integer,status text,start text,finish text,id text);
            create index item_key on items(k);
            create table shipments(k text,carrier text,number text,url text,delivered text,ids text);
            create index ship_key on shipments(k);
            create table history(k text,status text,observed text);
            create table alerts(k text,label text,primary key(k,label));
            create table actions(k text,label text,action text,until text,primary key(k,label));
            create table syncs(at text,error text);
            pragma user_version=1;
            commit;
            """)
        ensure_labels(db)


def ensure_labels(db):
    catalog.initialize(db)
    db.execute('create table if not exists shopify_labels(k text primary key,label text)')


def settings(db):
    row=db.execute('select value from settings').fetchone()
    cfg=(Settings.model_validate_json(row[0]) if row else Settings()).model_dump()
    if cfg['automatic']:
        cfg['manual_profile']=cfg['profile']
        today=now().astimezone(ZoneInfo(cfg['zone'])).date().isoformat()
        inside=cfg['holiday_start']<=today<=cfg['holiday_end']
        cfg['profile']='holiday' if inside else 'normal'
    return cfg


def schedule(cfg):
    state['next']=(now()+timedelta(minutes=cfg['interval'])).isoformat() if cfg['interval'] and cfg['shops'] and credentials.available else None


def client(token=''):
    if not token:
        token=credentials.read()
        if not token:
            raise Failure('Connect in Settings first.')
    return httpx.Client(base_url='https://api.printify.com/v1/',timeout=25,trust_env=False,
        headers={'Authorization':'Bearer '+token,'User-Agent':'POD Sentinel/1.0.3'})


def records(db,cfg,write=False):
    t=now().isoformat()
    result=[]
    actions={(r[0],r[1]):r[2] for r in db.execute('select * from actions where until is null or until>?',(t,))}
    children={}
    for table in ('items','shipments'):
        groups={}
        query = """select items.*, m.label as productModel, coalesce(b.name,n.title) as providerName, b.average as published,
                   b.checked as checkedAt from items left join benchmarks b using(blueprint,provider)
                   left join provider_names n using(provider)
                   left join product_models m using(blueprint)
                   """ if table=='items' else 'select * from shipments'
        for child in db.execute(query):
            groups.setdefault(child['k'],[]).append(dict(child))
        children[table]=groups
    for row in db.execute('select orders.*,label as shopify from orders left join shopify_labels using(k) order by created desc'):
        o=dict(row)
        if o['shop'] not in cfg['shops']:
            continue
        k=o['k']
        for key,table in [('items','items'),('ships','shipments')]:
            o[key]=children[table].get(k,[])
        labels=evaluate(o,cfg,t)
        if write:
            db.execute('delete from alerts where k=?',(k,))
            db.executemany('insert into alerts values(?,?)',[(k,l) for l in labels])
        o['alerts']={l:actions.get((k,l),'open') for l in labels}
        result.append(o)
    return result


def sync():
    error=''
    try:
        with closing(connect()) as db:
            cfg=settings(db)
            if not cfg['shops']:
                raise Failure('Select shops in Settings.')
            local_today=now().astimezone(ZoneInfo(cfg['zone'])).replace(hour=0,minute=0,second=0,microsecond=0)
            cutoff=(local_today-timedelta(days=cfg['history'])).astimezone(UTC).isoformat()
            with client() as api:
                channels={int(s['id']):s.get('sales_channel') for s in fetch(api,'shops.json')}
                for shop in cfg['shops']:
                    for n,rows in enumerate(pages(api,shop),1):
                        state['progress']=f'Shop {shop} · page {n}'
                        with db:
                            for order in rows:
                                save(db,shop,order,cutoff,channels.get(shop))
                catalog.refresh(db,api,cfg['shops'],cutoff,state)
            with db:
                records(db,cfg,True)
    except (Failure,desktop.CredentialError) as e:
        error=str(e)
    except Exception:
        error='Import interrupted. Check credentials, disk space and response format.'
    finally:
        try:
            state.update(progress='',error=error)
            with closing(connect()) as db, db:
                db.execute('insert into syncs values(?,?)',(now().isoformat(),error))
                schedule(settings(db))
        finally:
            lock.release()


def start():
    if not lock.acquire(False):
        raise Failure('A task is already running.')
    state.update(progress='Contacting Printify…',next=None,error='')
    threading.Thread(target=sync,daemon=True).start()


@asynccontextmanager
async def lifespan(app):
    init()
    credentials.initialize()
    with closing(connect()) as db:
        schedule(settings(db))
        row=db.execute('select error from syncs order by rowid desc limit 1').fetchone()
        state['error']=row[0] if row else ''
    stop=threading.Event()
    def timer():
        while not stop.wait(5):
            due=state['next']
            if due and due<=now().isoformat():
                try:
                    start()
                except Failure:
                    pass
    threading.Thread(target=timer,daemon=True).start()
    yield
    stop.set()


app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)


@app.middleware('http')
async def protect(request:Request,call_next):
    if request.headers.get('host') not in ('127.0.0.1:8765','localhost:8765') or (
        request.url.path.startswith('/api') and request.headers.get('X-Sentinel')!='1'):
        return JSONResponse({},403)
    response=await call_next(request)
    response.headers.update({'Cache-Control':'no-store','Referrer-Policy':'no-referrer',
        'Content-Security-Policy':"default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"})
    return response


@app.get('/api/state')
def status():
    with closing(connect()) as db:
        return dict(state,last=db.execute("select max(at) from syncs where error=''").fetchone()[0])


@app.get('/api/data')
def data():
    with closing(connect()) as db, db:
        db.execute('begin')
        cfg=settings(db)
        return dict(cfg=cfg,shops=[dict(r) for r in db.execute('select * from stores')],
            connected=credentials.available,storageWarning=credentials.warning,catalogWarning=catalog.status(db),orders=records(db,cfg),
            last=db.execute("select max(at) from syncs where error=''").fetchone()[0],**state)


def change(op,p):
    if op=='delete':
        credentials.delete()
        database.unlink(missing_ok=True)
        backup.unlink(missing_ok=True)
        init()
        state.update(error='',next=None)
        return
    with closing(connect()) as db, db:
        if op=='connect':
            token=p.get('token','').strip()
            with client(token) as api:
                shops=fetch(api,'shops.json')
            ids=[int(s['id']) for s in shops]
            if not set(settings(db)['shops'])<=set(ids) or any(r[0] not in ids for r in db.execute('select distinct shop from orders')):
                raise Failure('Shop access changed. Clear local data before switching accounts.')
            db.execute('delete from stores')
            db.executemany('insert into stores values(?,?)',[(int(s['id']),s['title']) for s in shops])
            if token:
                credentials.save(token)
            state.update(error='')
        elif op=='settings':
            cfg=Settings(**p)
            ZoneInfo(cfg.zone)
            if cfg.automatic or cfg.holiday_start or cfg.holiday_end:
                try:
                    cfg.holiday_start=date.fromisoformat(cfg.holiday_start).isoformat()
                    cfg.holiday_end=date.fromisoformat(cfg.holiday_end).isoformat()
                except ValueError:
                    raise Failure('Choose both holiday dates.')
                if cfg.holiday_end<cfg.holiday_start:
                    raise Failure('Holiday end must be on or after the start date.')
            for a in [cfg.normal,cfg.holiday]:
                if len(a)!=5 or min(a)<1 or not (a[0]<a[1]<a[2] and a[3]<a[4]):
                    raise Failure('Use increasing positive thresholds within each group.')
            if not set(cfg.shops)<=set(r[0] for r in db.execute('select id from stores')):
                raise Failure('Test connection to refresh shops.')
            db.execute('delete from settings')
            db.execute('insert into settings values(?)',(cfg.model_dump_json(),))
        elif op=='rebuild':
            if p.get('confirm') is not True:
                raise Failure('Confirm the alert reset first.')
            cfg=settings(db)
            if not cfg['shops']:
                raise Failure('Save a shop selection first.')
            for shop in cfg['shops']:
                db.execute('delete from actions where k in (select k from orders where shop=?)',(shop,))
            records(db,cfg,True)
            return
        elif op=='action':
            action=p['action']
            if action not in ('open','acknowledge','resolve','dismiss','snooze'):
                raise Failure('Unknown alert action.')
            until=(now()+timedelta(days=1)).isoformat() if action=='snooze' else None
            db.execute('insert or replace into actions values(?,?,?,?)',(p['k'],p['label'],action,until))
            return
        elif op=='backup':
            with closing(sqlite3.connect(backup)) as dest:
                db.backup(dest)
        elif op=='restore':
            if not backup.exists():
                raise Failure('Create a snapshot first.')
            with closing(sqlite3.connect(backup)) as src:
                if src.execute('pragma integrity_check').fetchone()[0]!='ok':
                    raise Failure('Invalid snapshot.')
                src.backup(db)
                ensure_labels(db)
        else:
            raise Failure('Unknown action.')
        schedule(settings(db))


@app.post('/api/{op}')
def command(op:str,p:dict):
    try:
        if op=='sync':
            start()
        elif op=='action':
            # SQLite serializes short page writes. Never race a restore or deletion.
            with local_changes:
                change(op,p)
        else:
            if not lock.acquire(False):
                raise Failure('Wait for the current operation to finish.')
            try:
                with local_changes:
                    change(op,p)
            finally:
                lock.release()
        return {}
    except (Failure,desktop.CredentialError) as e:
        return JSONResponse({'error':str(e)},400)
    except Exception:
        return JSONResponse({'error':'Check settings, time zone and local file permissions.'},400)


app.mount('/',StaticFiles(directory=desktop.RESOURCES/'web',html=True))
