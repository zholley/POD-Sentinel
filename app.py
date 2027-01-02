import asyncio
import json
import desktop
import catalog
import sqlite3
import threading
import time
from contextlib import asynccontextmanager, closing
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import quote
from uuid import uuid4

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from typing import Literal
from monitor import now, fetch, pages, save, evaluate, Failure, cache_estimates

root=desktop.data_dir()
database=root/'orders.sqlite'
credentials=desktop.credentials()
backup=root/'snapshot.bak'
lock=threading.Lock()
local_changes=threading.Lock()
state=dict(progress='',error='',next=None)
REFRESH_DELAY=timedelta(minutes=5)


class DestinationThresholds(BaseModel):
    normal:list[int]
    holiday:list[int]


class Settings(BaseModel):
    shops:list[int]=[]
    shopify_handles:dict[str,str]={}
    interval:Literal[0,15,30,60,120]=30
    history:int=Field(30,ge=1,le=36500)
    normal:list[int]=[4,5,7,8,10]
    holiday:list[int]=[6,7,8,10,12]
    extended_us:DestinationThresholds|None=None
    international:DestinationThresholds|None=None
    profile:Literal['normal','holiday']='normal'
    automatic:bool=False
    holiday_start:str='2026-11-20'
    holiday_end:str='2026-12-20'
    zone:str='America/New_York'
    business:bool=False
    company:str=''
    format:str='en-US'
    theme:str='light'
    notifications:bool=True
    followup_reminders:bool=True

    def model_post_init(self, context):
        # Seed older installations from their saved US profiles, then save independently.
        for key,warning,extended in [('extended_us',4,6),('international',10,14)]:
            if getattr(self,key) is None:
                profiles={}
                for mode in ('normal','holiday'):
                    days=getattr(self,mode).copy()
                    if len(days)==5:
                        days[3]+=warning
                        days[4]+=extended
                    profiles[mode]=days
                setattr(self,key,DestinationThresholds(**profiles))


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
    db.execute('create table if not exists delivery_estimates(k text,item text,due text,primary key(k,item))')
    db.execute('create table if not exists estimate_checks(k text primary key,checked text)')
    db.execute('create table if not exists order_destinations(k text primary key,destination text not null)')
    db.execute('create table if not exists sync_limits(name text primary key,value text)')
    catalog.initialize(db)
    db.execute('''create table if not exists followups(
        k text primary key,customer text not null,email text not null,
        reason text not null,added text not null)''')
    columns={r[1] for r in db.execute('pragma table_info(followups)')}
    if 'important' not in columns:
        db.execute('alter table followups add column important integer not null default 0')
    if 'priority' not in columns:
        db.execute("alter table followups add column priority text not null default 'Normal' check(priority in ('High','Normal','Low'))")
    if 'due' not in columns:
        db.execute("alter table followups add column due text not null default ''")
    if 'reminded' not in columns:
        db.execute("alter table followups add column reminded integer not null default 0")
    if 'ticket' not in columns:
        db.execute("alter table followups add column ticket integer not null default 0")
    db.execute('create table if not exists order_tickets(k text primary key)')
    if 'ticket_date' not in columns:
        db.execute('alter table followups add column ticket_date text')
    if 'ticket_date' not in {r[1] for r in db.execute('pragma table_info(order_tickets)')}:
        db.execute('alter table order_tickets add column ticket_date text')
    db.execute('create table if not exists manual_followups(k text primary key,shop integer,label text)')
    db.execute('create table if not exists manual_printify(k text primary key,num text not null)')
    db.execute('create table if not exists shopify_labels(k text primary key,label text)')
    db.execute('create table if not exists shopify_order_ids(k text primary key,shopify_id text)')


def holiday_window(start,end,today):
    """Return the active or next inclusive annual range in local dates."""
    first,last=map(date.fromisoformat,(start,end))
    crosses=(last.month,last.day)<(first.month,first.day)
    def occurrence(d,year):
        try:
            return d.replace(year=year)
        except ValueError:  # February 29 in a non-leap year
            return date(year,2,28)
    year=today.year
    if occurrence(last,year)<today:
        year+=1
    return occurrence(first,year-int(crosses)),occurrence(last,year)


def settings(db,*,calendar=False):
    row=db.execute('select value from settings').fetchone()
    cfg=(Settings.model_validate_json(row[0]) if row else Settings()).model_dump()
    if (calendar or cfg['automatic']) and cfg['holiday_start'] and cfg['holiday_end']:
        today=now().astimezone(ZoneInfo(cfg['zone'])).date()
        start,end=holiday_window(cfg['holiday_start'],cfg['holiday_end'],today)
        if calendar:
            cfg['holiday_window']=[start.isoformat(),end.isoformat()]
        if cfg['automatic']:
            cfg['manual_profile']=cfg['profile']
            cfg['profile']='holiday' if start<=today<=end else 'normal'
    return cfg


def schedule(cfg):
    state['next']=(now()+timedelta(minutes=cfg['interval'])).isoformat() if cfg['interval'] and cfg['shops'] and credentials.available else None


def client(token=''):
    if not token:
        token=credentials.read()
        if not token:
            raise Failure('Connect in Settings first.')
    return httpx.Client(base_url='https://api.printify.com/v1/',timeout=25,trust_env=False,
        headers={'Authorization':'Bearer '+token,'User-Agent':'POD Sentinel/1.2.0'})


def records(db,cfg,write=False):
    t=now().isoformat()
    result=[]
    actions={}
    for key,label,action,until in db.execute('select k,label,action,until from actions where until is null or until>?',(t,)):
        actions.setdefault(key,{})[label]=action
    estimates={(r[0],r[1]):r[2] for r in db.execute('select k,item,due from delivery_estimates')}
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
    for row in db.execute('''select orders.*,label as shopify,shopify_id,destination from orders
                             left join order_destinations using(k)
                             left join shopify_labels using(k) left join shopify_order_ids using(k)
                             order by created desc'''):
        o=dict(row)
        if o['shop'] not in cfg['shops']:
            continue
        k=o['k']
        for key,table in [('items','items'),('ships','shipments')]:
            o[key]=children[table].get(k,[])
        for index,item in enumerate(o['items']):
            item['estimate']=estimates.get((k,str(item['id'] or f'index:{index}')))
        labels=evaluate(o,cfg,t)
        if write:
            db.execute('delete from alerts where k=?',(k,))
            db.executemany('insert into alerts values(?,?)',[(k,l) for l in labels])
        decisions=actions.get(k,{})
        o['alerts']={l:decisions.get(l,'open') for l in labels if decisions.get(l)!='deleted'}
        o['alertHistory']={l:a for l,a in decisions.items() if a in ('dismiss','resolve','snooze')}
        result.append(o)
    return result


def new_urgent_count(rows,previous,cfg):
    zone=ZoneInfo(cfg['zone'])
    today=now().astimezone(zone).date()
    cutoff=today-timedelta(days=cfg['history'])
    return sum(1 for row in rows if any(
        action=='open' and (label.startswith('Confirmed') or 'severe' in label)
        and (row['k'],label) not in previous for label,action in row['alerts'].items()
    ) and row['created'] and cutoff<=datetime.fromisoformat(row['created']).astimezone(zone).date()<=today)


def sync_scope(cfg):
    return json.dumps([sorted(set(cfg['shops'])),cfg['history']])


def sync_status(db,cfg=None):
    last=db.execute("select max(at) from syncs where error=''").fetchone()[0]
    limits=dict(db.execute('select name,value from sync_limits'))
    current=now()
    until=current
    if last and limits.get('scope') in (None,sync_scope(cfg or settings(db))):
        until=max(until,datetime.fromisoformat(last)+REFRESH_DELAY)
    if 'retry' in limits:
        until=max(until,datetime.fromisoformat(limits['retry']))
    return dict(last=last,refreshAt=until.isoformat() if until>current else None)


def sync():
    error=''
    api=None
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
                previous={tuple(r) for r in db.execute('select k,label from alerts')} if cfg['notifications'] else None
                rows=records(db,cfg,True)
            if previous is not None:
                count=new_urgent_count(rows,previous,cfg)
                if count:
                    try:
                        desktop.notify_urgent(count,getattr(app.state,'tray',None))
                    except Exception:
                        # Desktop notification failures must never fail an order import.
                        pass
    except (Failure,desktop.CredentialError) as e:
        error=str(e)
    except Exception:
        error='Import interrupted. Check credentials, disk space and response format.'
    finally:
        try:
            with closing(connect()) as db, db:
                db.execute('insert into syncs values(?,?)',(now().isoformat(),error))
                if not error:
                    db.execute("insert or replace into sync_limits values('scope',?)",(sync_scope(cfg),))
                retry=getattr(api,'retry_at',None)
                if isinstance(retry,datetime):
                    db.execute("insert or replace into sync_limits values('retry',?)",(retry.isoformat(),))
                schedule(settings(db))
        finally:
            state.update(progress='',error=error)
            lock.release()


def start():
    if not lock.acquire(False):
        raise Failure('A task is already running.')
    try:
        with closing(connect()) as db:
            if sync_status(db)['refreshAt']:
                raise Failure('Please wait for the Refresh countdown to finish.')
        state.update(progress='Contacting Printify…',next=None,error='')
        threading.Thread(target=sync,daemon=True).start()
    except Exception:
        lock.release()
        raise


def remind_followups():
    with local_changes,closing(connect()) as db,db:
        cfg=settings(db)
        if not cfg['notifications'] or not cfg['followup_reminders']:
            return
        today=now().astimezone(ZoneInfo(cfg['zone'])).date().isoformat()
        pending=[(r['k'],) for r in db.execute('''
            select f.k,coalesce(o.shop,m.shop) as shop from followups f
            left join orders o using(k) left join manual_followups m using(k)
            where (o.k is not null or m.k is not null)
            and f.due!='' and f.due<=? and f.reminded=0''',(today,))
            if r['shop'] is None or r['shop'] in cfg['shops']]
        if pending and desktop.notify_followups(len(pending),getattr(app.state,'tray',None)):
            db.executemany('update followups set reminded=1 where k=? and reminded=0',pending)


@asynccontextmanager
async def lifespan(app):
    init()
    credentials.initialize()
    with closing(connect()) as db:
        schedule(settings(db))
        row=db.execute('select error from syncs order by rowid desc limit 1').fetchone()
        state['error']=row[0] if row else ''
    stop=threading.Event()
    app.state.stop_monitor=stop
    def timer():
        next_reminder=0
        while not stop.wait(5):
            if time.monotonic()>=next_reminder:
                next_reminder=time.monotonic()+30
                try:
                    remind_followups()
                except (OSError,sqlite3.Error,RuntimeError):
                    # Retry on the next check without interrupting scheduled syncs.
                    pass
            due=state['next']
            if due and due<=now().isoformat():
                try:
                    start()
                except Failure:
                    pass
    timer_thread=threading.Thread(target=timer,daemon=True)
    timer_thread.start()
    try:
        yield
    finally:
        stop.set()
        timer_thread.join()
        # Let a background sync finish writing before shutting down.
        if getattr(app.state,'request_exit',None):
            app.state.request_exit=None
            await asyncio.to_thread(lock.acquire)
            lock.release()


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
        return dict(state,**sync_status(db))


def followup_rows(db):
    return db.execute('''select f.*,coalesce(o.shop,m.shop) as shop,coalesce(o.num,p.num) as num,
            coalesce(l.label,m.label) as shopify,i.shopify_id,m.k is not null as manual
            from followups f left join orders o using(k) left join shopify_labels l using(k)
            left join shopify_order_ids i using(k) left join manual_followups m using(k)
            left join manual_printify p using(k)
            where o.k is not null or m.k is not null order by
            case f.priority when 'High' then 0 when 'Normal' then 1 else 2 end,f.added,f.k''')


def shopify_number(label):
    return str(label or '').strip().lstrip('#').strip().casefold()


@app.get('/api/data')
def data():
    with closing(connect()) as db, db:
        db.execute('begin')
        cfg=settings(db,calendar=True)
        followups=[dict(r,ticket=bool(r['ticket']),important=bool(r['important']),
                        reminderCleared=r['reminded']==2) for r in followup_rows(db)
                   if r['shop'] is None or r['shop'] in cfg['shops']]
        by_key={f['k']:f for f in followups}
        by_number={(f['shop'],shopify_number(f['shopify'])):f for f in followups if f['shopify']}
        by_printify={(f['shop'],shopify_number(f['num'])):f for f in followups if f['num']}
        orders=records(db,cfg)
        standalone=dict(db.execute('select k,ticket_date from order_tickets'))
        for order in orders:
            follow=by_key.get(order['k'])
            if not follow and order['num']:
                follow=by_printify.get((order['shop'],shopify_number(order['num'])))
            if not follow and order['shopify']:
                follow=by_number.get((order['shop'],shopify_number(order['shopify'])))
            if follow:
                order.update(followup_key=follow['k'],ticket=follow['ticket'],ticket_date=follow['ticket_date'])
            elif order['k'] in standalone:
                order.update(ticket=True,ticket_date=standalone[order['k']])
        try:
            startup=desktop.windows_startup()
        except OSError:
            startup='unavailable'
        return dict(cfg=cfg,windowsStartup=startup,followups=followups,followupTickets=True,
            shops=[dict(r) for r in db.execute('select * from stores')],
            connected=credentials.available,storageWarning=credentials.warning,catalogWarning=catalog.status(db),orders=orders,
            **sync_status(db,cfg),**state)


def followup_order(db,key):
    row=db.execute('select shop from orders where k=?',(key,)).fetchone()
    if not row or row['shop'] not in settings(db)['shops']:
        raise Failure('Order unavailable. Check your selected stores.')
    return row['shop']


estimate_lock=threading.Lock()


def store_details(key,order):
    if not isinstance(order,dict) or 'line_items' not in order:
        return
    with closing(connect()) as db,db:
        cache_estimates(db,key,order.get('line_items') or [])
        db.execute('insert or replace into estimate_checks values(?,?)',(key,now().isoformat()))


@app.post('/api/delivery-estimate')
def delivery_estimate(p:dict):
    key=p.get('k')
    try:
        with estimate_lock,closing(connect()) as db:
            shop=followup_order(db,key)
            last=db.execute('select checked from estimate_checks where k=?',(key,)).fetchone()
            if not last or datetime.fromisoformat(last[0])<=now()-timedelta(hours=12):
                retry=db.execute("select value from sync_limits where name='retry'").fetchone()
                if retry and datetime.fromisoformat(retry[0])>now():
                    raise Failure('Retry later.')
                order_id=quote(key.split('/',1)[1],safe='')
                with client() as api:
                    try:
                        order=fetch(api,f'shops/{shop}/orders/{order_id}.json')
                    finally:
                        until=getattr(api,'retry_at',None)
                        if isinstance(until,datetime):
                            with db:
                                db.execute("insert or replace into sync_limits values('retry',?)",(until.isoformat(),))
                store_details(key,order)
            return dict(estimates=dict(db.execute('select item,due from delivery_estimates where k=?',(key,))))
    except (Failure,desktop.CredentialError,ValueError,KeyError,AttributeError):
        return JSONResponse({'error':'Estimate unavailable.'},400)


@app.post('/api/followup-email')
def followup_email(p:dict):
    try:
        key=p['k']
        with closing(connect()) as db:
            shop=followup_order(db,key)
        order_id=quote(key.split('/',1)[1],safe='')
        with client() as api:
            order=fetch(api,f'shops/{shop}/orders/{order_id}.json')
        store_details(key,order)
        return {'email':(order.get('address_to') or {}).get('email') or ''}
    except (Failure,desktop.CredentialError,ValueError,KeyError,AttributeError):
        return JSONResponse({'error':'Could not retrieve email. You can enter it manually.'},400)


def ticket_today(db):
    return now().astimezone(ZoneInfo(settings(db)['zone'])).date().isoformat()


def submission_date(db,value):
    if value is None:
        return None
    try:
        stamp=date.fromisoformat(value).isoformat()
    except (ValueError,TypeError):
        raise Failure('Choose a valid ticket date.')
    if stamp>ticket_today(db):
        raise Failure('Choose today or an earlier ticket date.')
    return stamp


def set_followup_ticket(db,key,submitted,added=None,stamp=None):
    row=db.execute('select added,ticket,ticket_date from followups where k=?',(key,)).fetchone()
    if not row or (added is not None and row['added']!=added):
        raise Failure('This follow-up is no longer available.')
    if not submitted:
        stamp=None
    elif stamp is None:
        stamp=row['ticket_date'] if row['ticket'] else ticket_today(db)
    db.execute('update followups set ticket=?,ticket_date=? where k=?',(submitted,stamp,key))
    return dict(ticket_date=stamp)


def set_order_ticket(db,key,submitted,stamp=None):
    if type(submitted) is not bool:
        raise Failure('Choose whether a Printify ticket was submitted.')
    shop=followup_order(db,key)
    linked=db.execute('select num,label from orders left join shopify_labels using(k) where k=?',(key,)).fetchone()
    number=shopify_number(linked['label'])
    printify=shopify_number(linked['num'])
    match=None
    for row in followup_rows(db):
        if row['k']==key:
            match=key
            break
        if row['shop']==shop and ((number and number==shopify_number(row['shopify'])) or
                                  (printify and printify==shopify_number(row['num']))):
            match=row['k']
    if match:
        return set_followup_ticket(db,match,submitted,stamp=stamp)
    elif submitted:
        if stamp:
            db.execute('insert or replace into order_tickets(k,ticket_date) values(?,?)',(key,stamp))
        else:
            db.execute('insert or ignore into order_tickets(k,ticket_date) values(?,?)',(key,ticket_today(db)))
        return dict(ticket_date=db.execute('select ticket_date from order_tickets where k=?',(key,)).fetchone()[0])
    else:
        db.execute('delete from order_tickets where k=?',(key,))
        return dict(ticket_date=None)


def change_followup(db,p):
    action=p['action']
    creating=action=='add' and p.get('manual') is True
    key='manual/'+uuid4().hex if creating else p.get('k','')
    manual=creating or key.startswith('manual/')
    if manual:
        shops=settings(db)['shops']
        if creating:
            shop=p.get('shop')
        else:
            row=db.execute('select shop from manual_followups where k=?',(key,)).fetchone()
            if not row or action=='add':
                raise Failure('This follow-up is no longer available.')
            shop=row['shop']
        if (shop is not None and shop not in shops) or (creating and shops and shop is None):
            raise Failure('Choose a selected store.')
    else:
        shop=followup_order(db,key)
    if action=='clear-reminder':
        # 0 pending, 1 desktop notification sent, 2 explicitly cleared until rescheduled.
        if not db.execute("""update followups set reminded=2
                where k=? and added=? and due=? and due!='' and due<=?""",
                (key,p['added'],p['due'],ticket_today(db))).rowcount:
            raise Failure('The follow-up date changed. Refresh the list and try again.')
        return
    if action=='resolve':
        if db.execute('delete from followups where k=? and added=?',(key,p['added'])).rowcount and manual:
            db.execute('delete from manual_followups where k=?',(key,))
            db.execute('delete from manual_printify where k=?',(key,))
        return
    if action=='ticket':
        if type(p.get('ticket')) is not bool:
            raise Failure('Choose whether a Printify ticket was submitted.')
        return set_followup_ticket(db,key,p['ticket'],p['added'],submission_date(db,p.get('ticket_date')))
    if ('important' in p or action=='important') and type(p.get('important')) is not bool:
        raise Failure('Choose whether the follow-up is important.')
    if action=='important':
        if not db.execute('update followups set important=? where k=? and added=?',
                          (p['important'],key,p['added'])).rowcount:
            raise Failure('This follow-up is no longer available.')
        return
    priority=p.get('priority','Normal')
    if priority not in ('High','Normal','Low') or (action=='priority' and 'priority' not in p):
        raise Failure('Choose High, Normal or Low priority.')
    if action=='priority':
        if not db.execute('update followups set priority=? where k=? and added=?',
                          (priority,key,p['added'])).rowcount:
            raise Failure('This follow-up is no longer available.')
        return
    customer,email,reason=(p.get(field,'').strip() for field in ('customer','email','reason'))
    if not reason or len(reason)>4000:
        raise Failure('Enter a reason of up to 4,000 characters.')
    if len(customer)>250 or len(email)>320:
        raise Failure('Check the length of the customer name and email.')
    if manual:
        label=p.get('shopify','').strip()
        num=str(p.get('num') or '').strip().lstrip('#').strip()
        if label and not label.startswith('#'):
            label='#'+label
        if not customer or max(len(label),len(num))>100:
            raise Failure('Enter a customer name and keep each optional order number under 101 characters.')
        if shop is not None and (num or label):
            candidates=db.execute('select num,label from orders left join shopify_labels using(k) where shop=?',(shop,))
            matches=[r for r in candidates if (num and shopify_number(num)==shopify_number(r['num']))
                     or (label and shopify_number(label)==shopify_number(r['label']))]
            if matches:
                pairs=[r for r in matches if (not num or shopify_number(num)==shopify_number(r['num']))
                       and (not label or not r['label'] or shopify_number(label)==shopify_number(r['label']))]
                if not pairs:
                    raise Failure('These numbers do not match the same order in this store.')
                if len(pairs)==1:
                    num=num or pairs[0]['num']
                    if not label and pairs[0]['label']:
                        label='#'+pairs[0]['label'].lstrip('#')
    else:
        num=db.execute('select num from orders where k=?',(key,)).fetchone()[0]
        linked=db.execute('select label from shopify_labels where k=?',(key,)).fetchone()
        label=linked[0] if linked else ''
    if 'ticket' in p and type(p['ticket']) is not bool:
        raise Failure('Choose whether a Printify ticket was submitted.')
    if action=='add' or manual:
        number=shopify_number(label)
        def identity(*values):
            return tuple(' '.join(value.casefold().split()) for value in values)
        for other in followup_rows(db):
            if other['shop']!=shop or other['k']==key:
                continue
            if ((number and number==shopify_number(other['shopify'])) or
                    (num and shopify_number(num)==shopify_number(other['num']))):
                raise Failure('This order already has a follow-up. Edit it in Follow-Up Manager.')
            if (manual and not number and not num and other['manual'] and not other['shopify'] and not other['num']
                    and identity(customer,email,reason)==identity(other['customer'],other['email'],other['reason'])):
                raise Failure('This follow-up already exists. Edit it in Follow-Up Manager.')
    due=p.get('due','')
    if due!='':
        try:
            due=date.fromisoformat(due).isoformat()
        except (TypeError,ValueError):
            raise Failure('Choose a valid follow-up date.')
    if action=='add':
        if not db.execute('insert or ignore into followups(k,customer,email,reason,added,priority,due) values(?,?,?,?,?,?,?)',
                          (key,customer,email,reason,now().isoformat(),priority,due)).rowcount:
            raise Failure('This order already has a follow-up.')
    elif action=='edit':
        if not db.execute('update followups set customer=?,email=?,reason=?,priority=coalesce(?,priority) where k=? and added=?',
                          (customer,email,reason,p.get('priority'),key,p['added'])).rowcount:
            raise Failure('This follow-up is no longer available.')
        if 'due' in p:
            db.execute('update followups set due=?,reminded=0 where k=? and due<>?',(due,key,due))
    else:
        raise Failure('Unknown follow-up action.')
    if 'important' in p:
        db.execute('update followups set important=? where k=?',(p['important'],key))
    # Transfer a previously marked order to its new follow-up.
    transferred=[r for r in db.execute('''select t.k,t.ticket_date,l.label,o.num from order_tickets t
        join orders o using(k) left join shopify_labels l using(k) where o.shop=?''',(shop,))
        if r['k']==key or (shopify_number(label) and shopify_number(r['label'])==shopify_number(label))
        or (num and shopify_number(num)==shopify_number(r['num']))]
    if transferred:
        db.executemany('delete from order_tickets where k=?',[(r['k'],) for r in transferred])
    if 'ticket' in p or transferred:
        ticket=p.get('ticket',bool(transferred)) or (manual and bool(transferred))
        stamp=submission_date(db,p.get('ticket_date')) if ticket else None
        if transferred and ticket and not stamp:
            stamp=min((r['ticket_date'] for r in transferred if r['ticket_date']),default=None)
            db.execute('update followups set ticket=1,ticket_date=? where k=?',(stamp,key))
        else:
            set_followup_ticket(db,key,ticket,stamp=stamp)
    if manual:
        db.execute('insert or replace into manual_followups values(?,?,?)',(key,shop,label))
        if num:
            db.execute('insert or replace into manual_printify values(?,?)',(key,num))
        else:
            db.execute('delete from manual_printify where k=?',(key,))


def change(op,p):
    if op=='delete':
        credentials.delete()
        database.unlink(missing_ok=True)
        backup.unlink(missing_ok=True)
        init()
        state.update(error='',next=None)
        return
    with closing(connect()) as db, db:
        if op=='order-ticket':
            return set_order_ticket(db,p['k'],p.get('ticket'),submission_date(db,p.get('ticket_date')))
        if op=='followup-reminders':
            if type(p.get('enabled')) is not bool:
                raise Failure('Choose On or Off for follow-up reminders.')
            row=db.execute('select value from settings').fetchone()
            cfg=Settings.model_validate_json(row[0]) if row else Settings()
            cfg.followup_reminders=p['enabled']
            db.execute('delete from settings')
            db.execute('insert into settings values(?)',(cfg.model_dump_json(),))
            return
        if op=='followup':
            return change_followup(db,p)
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
                first,last=map(date.fromisoformat,(cfg.holiday_start,cfg.holiday_end))
                if (last.year-1,last.month,last.day)>=(first.year,first.month,first.day):
                    raise Failure('Choose a holiday range shorter than one year. It repeats annually.')
            for name,group in [('US',cfg),('Extended Transit US',cfg.extended_us),('International',cfg.international)]:
                for mode in ('normal','holiday'):
                    a=getattr(group,mode)
                    if len(a)!=5 or min(a)<1 or not (a[0]<a[1]<a[2] and a[3]<a[4]):
                        raise Failure(f'{name} ({mode}): use increasing positive thresholds within each group.')
            if not set(cfg.shops)<=set(r[0] for r in db.execute('select id from stores')):
                raise Failure('Test connection to refresh shops.')
            db.execute('delete from settings')
            db.execute('insert into settings values(?)',(cfg.model_dump_json(),))
            if 'windowsStartup' in p:
                if type(p['windowsStartup']) is not bool:
                    raise Failure('Choose whether to start POD Sentinel at sign-in.')
                try:
                    desktop.windows_startup(p['windowsStartup'])
                except OSError:
                    raise Failure('Could not update Windows startup. Check your permissions and application path.')
        elif op=='delete-history':
            entries=p.get('entries')
            if p.get('confirm') is not True or not isinstance(entries,list) or not entries:
                raise Failure('Select alerts and confirm permanent deletion.')
            shops=settings(db)['shops']
            instant=now().isoformat()
            for entry in entries:
                key,label,action=(entry.get(field) for field in ('k','label','action'))
                if action not in ('dismiss','resolve','snooze'):
                    raise Failure('Only saved alert decisions can be deleted.')
                order=db.execute('select shop from orders where k=?',(key,)).fetchone()
                if not order or order['shop'] not in shops:
                    raise Failure('Order unavailable. Check your selected stores.')
                # Forget the decision but keep the rule suppressed until an explicit rebuild.
                changed=db.execute("""update actions set action='deleted',until=null
                    where k=? and label=? and action=? and (until is null or until>?)""",
                    (key,label,action,instant))
                if not changed.rowcount:
                    raise Failure('Alert history changed. Refresh and select the alerts again.')
            return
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
            if db.execute("select 1 from actions where k=? and label=? and action='deleted'",
                          (p['k'],p['label'])).fetchone():
                raise Failure('This alert was permanently deleted.')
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
        elif op=='exit':
            shutdown=getattr(app.state,'request_exit',None)
            if p.get('confirm') is not True or not shutdown:
                raise Failure('Use the Exit button in the desktop launcher.')
            app.state.stop_monitor.set()
            shutdown()
            return {'syncing':bool(state['progress'])}
        elif op in ('action','followup','followup-reminders','delete-history','order-ticket'):
            # SQLite serializes short page writes. Never race a restore or deletion.
            with local_changes:
                return change(op,p) or {}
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
