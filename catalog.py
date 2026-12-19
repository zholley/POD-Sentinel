"""Optional Printify averages, scoped to blueprint and provider."""
from datetime import timedelta
import math

from monitor import Failure, fetch, now


def initialize(db):
    db.execute('create table if not exists product_models(blueprint integer primary key, label text, checked text)')
    db.execute('create table if not exists provider_names(provider text primary key, title text, checked text)')
    if 'blueprint' not in {r[1] for r in db.execute('pragma table_info(items)')}:
        db.execute('alter table items add column blueprint integer')
    db.execute("""create table if not exists benchmarks(
        blueprint integer, provider text, name text, average real, checked text,
        primary key(blueprint,provider))""")
    db.execute('create table if not exists catalog_status(id integer primary key, message text)')


def directory(db,api):
    expiry=(now()-timedelta(days=1)).isoformat()
    if db.execute('select 1 from provider_names where checked>=? limit 1',(expiry,)).fetchone():
        return
    rows=fetch(api,'catalog/print_providers.json',catalog=True)
    with db:
        db.executemany('insert or replace into provider_names values(?,?,?)',
                       [(str(p['id']),p['title'],now().isoformat()) for p in rows if p.get('title')])


def product_models(db,api):
    expiry=(now()-timedelta(days=1)).isoformat()
    ids={r[0] for r in db.execute("""select distinct blueprint from items
        left join product_models using(blueprint)
        where blueprint>0 and (checked is null or checked<?)""",(expiry,))}
    if not ids:
        return
    rows=fetch(api,'catalog/blueprints.json',catalog=True)
    lookup={int(p['id']):p for p in rows}
    with db:
        for key in ids:
            entry=lookup.get(key,{})
            model=' '.join(str(entry[k]).strip() for k in ('brand','model') if entry.get(k))
            label=' — '.join(filter(None,[model,entry.get('title')]))
            db.execute("""insert into product_models values(?,?,?)
                on conflict(blueprint) do update set label=coalesce(excluded.label,product_models.label),
                checked=excluded.checked""",(key,label or None,now().isoformat()))


def refresh(db, api, shops, cutoff, state):
    """One rate-limited request per product type. Never block order imports on catalog access."""
    warning=''
    try:
        expired=(now()-timedelta(hours=6)).isoformat()
        pending={}
        for row in db.execute("""
            select distinct shop, i.blueprint, i.provider from items i join orders using(k)
            left join benchmarks b on b.blueprint=i.blueprint and b.provider=i.provider
            where created>=? and i.blueprint>0 and i.provider!='' and
            (b.checked is null or b.checked<?)""",(cutoff,expired)):
            if row[0] in shops:
                pending.setdefault(int(row[1]),set()).add(row[2])
        for n,(blueprint,providers) in enumerate(pending.items(),1):
            state['progress']=f'Provider averages {n}/{len(pending)}'
            rows=fetch(api,f'catalog/blueprints/{blueprint}/print_providers.json',catalog=True)
            lookup={str(p['id']):p for p in rows}
            with db:
                for provider in providers:
                    entry=lookup.get(provider,{})
                    metric=entry.get('production_time') or {}
                    value=metric.get('average')
                    if (metric.get('unit')!='business_days' or type(value) not in (int,float)
                            or not math.isfinite(value) or value<0):
                        value=None
                    db.execute('insert or replace into benchmarks values(?,?,?,?,?)',
                               (blueprint,provider,entry.get('title'),value,now().isoformat()))
    except Failure as exc:
        warning=str(exc)
    except Exception:
        warning='Unable to update Printify production averages. Retry Refresh later.'
    try:
        product_models(db,api)
    except Exception:
        warning=warning or 'Product model lookup unavailable. Showing cached names where available.'
    if not warning:
        try:
            directory(db,api)
        except (Failure,ValueError,KeyError,TypeError,AttributeError):
            # Product-specific names remain available without directory access.
            pass
    with db:
        db.execute('insert or replace into catalog_status values(1,?)',(warning,))


def status(db):
    row=db.execute('select message from catalog_status where id=1').fetchone()
    return row[0] if row else 'Refresh orders to retrieve Printify averages.'
