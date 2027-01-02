from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo
import time
from email.utils import parsedate_to_datetime
from math import ceil
import httpx


def now():
    return datetime.now(UTC)


def stamp(s):
    if s:
        return datetime.fromisoformat(s).astimezone(UTC).isoformat()


def age(start, end, cfg):
    if not start or not end:
        return None
    zone = ZoneInfo(cfg['zone'])
    a,b = [datetime.fromisoformat(x).astimezone(zone).date() for x in (start,end)]
    n = max(0,(b-a).days)
    if cfg['business']:
        return n//7*5 + sum((a.weekday()+i+1)%7 < 5 for i in range(n%7))
    return n


class Failure(Exception):
    pass


def fetch(client,path,*,catalog=False,**params):
    retry_at=getattr(client,'retry_at',None)
    if isinstance(retry_at,datetime) and now()<retry_at:
        raise Failure('Printify rate limit reached. Retry later.')
    for attempt in range(4):
        time.sleep(.7 if catalog else .2)
        try:
            r = client.get(path,params=params)
            if r.status_code == 200:
                return r.json()
            if catalog and r.status_code==404:
                return []
            if r.status_code in (401,403):
                if catalog:
                    raise Failure('Printify denied catalog access. Check catalog.read permission in Settings.')
                raise Failure('Check token expiry and shop/order read permissions.')
            if r.status_code != 429 and r.status_code < 500:
                raise Failure(f'Printify returned HTTP {r.status_code}. Check selected shops.')
            wait = r.headers.get('Retry-After','0')
            if not wait.isdigit():
                try:
                    wait=str(max(0,ceil((parsedate_to_datetime(wait)-now()).total_seconds())))
                except (TypeError,ValueError,OverflowError):
                    wait='0'
            if r.status_code==429 and (attempt==3 or int(wait)>120):
                client.retry_at=now()+timedelta(seconds=int(wait) or 60)
                raise Failure('Printify rate limit reached. Retry later.')
            if int(wait)>120:
                raise Failure('Rate limited. Retry later.')
        except httpx.TransportError:
            wait='0'
        if attempt<3:
            time.sleep(max(2**attempt,int(wait) if wait.isdigit() else 0))
    raise Failure('Network, rate limit or service issue. Retry later.')


def pages(client,shop):
    page=1
    while True:
        body=fetch(client,f'shops/{int(shop)}/orders.json',page=page,limit=50)
        rows=body['data']
        if int(body['current_page'])!=page or not isinstance(rows,list):
            raise Failure('Unexpected pagination response.')
        if not rows:
            break
        yield rows
        if 'last_page' in body and page>=int(body['last_page']):
            break
        if 'next_page_url' in body and not body['next_page_url']:
            break
        page+=1


US_TERRITORIES={
    'PR','PRI','PUERTORICO','GU','GUM','GUAM','VI','VIR','USVIRGINISLANDS',
    'VIRGINISLANDSUS','UNITEDSTATESVIRGINISLANDS','USVI','AS','ASM','AMERICANSAMOA',
    'MP','MNP','CNMI','NORTHERNMARIANAISLANDS','COMMONWEALTHOFTHENORTHERNMARIANAISLANDS',
    'UM','UMI','USMINOROUTLYINGISLANDS','UNITEDSTATESMINOROUTLYINGISLANDS',
}


def destination_group(address):
    """Keep only a threshold group, never the delivery address."""
    def code(field):
        return ''.join(ch for ch in str(address.get(field) or '').upper() if ch.isalnum())
    country=code('country')
    region=code('region')
    if country in US_TERRITORIES:
        return 'extended_us'
    if country and country not in ('US','USA','UNITEDSTATES','UNITEDSTATESOFAMERICA'):
        return 'international'
    if len(region)==4 and region.startswith('US'):
        region=region[2:]
    if region in US_TERRITORIES or region in ('AK','ALASKA','HI','HAWAII','VIRGINISLANDS'):
        return 'extended_us'
    return 'us'


def cache_estimates(db,key,items):
    for index,item in enumerate(items):
        raw=item.get('estimated_delivery_at')
        if not raw:
            continue
        try:
            # Printify's midnight UTC value represents a date, not a local instant.
            due=stamp(raw)[:10]
        except (ValueError,TypeError,OverflowError):
            continue
        ref=str(item.get('id') or f'index:{index}')
        db.execute('insert or ignore into delivery_estimates values(?,?,?)',(key,ref,due))


def save(db,shop,o,cutoff,channel=None):
    key=f"{shop}/{o['id']}"
    status=o['status']
    created=stamp(o['created_at'])
    old=db.execute('select status from orders where k=?',(key,)).fetchone()
    shipments=o.get('shipments') or []
    if not old and created<cutoff and (status in ('canceled','cancelled') or
        (status=='fulfilled' and shipments and all(s.get('delivered_at') for s in shipments))):
        return
    if not old or old[0]!=status:
        db.execute('insert into history values(?,?,?)',(key,status,now().isoformat()))
    customer=o.get('address_to') or {}
    db.execute('insert or replace into order_destinations values(?,?)',(key,destination_group(customer)))
    db.execute('insert or replace into orders values(?,?,?,?,?,?,?,?)',
        (key,shop,o.get('app_order_id') or o['id'],' '.join(customer.get(x) or '' for x in ('first_name','last_name')).strip(),
         status,created,stamp(o.get('sent_to_production_at')),stamp(o.get('fulfilled_at'))))
    # Shopify imports can have order_type "api" too. Never substitute an API external_id.
    meta=o.get('metadata') or {}
    label=str(meta.get('shop_order_label') or '').strip()
    db.execute('delete from shopify_order_ids where k=?',(key,))
    if channel=='shopify' and meta.get('order_type')!='manual' and meta.get('shop_order_id') and label:
        db.execute('insert or replace into shopify_labels values(?,?)',(key,label))
        order_id=str(meta['shop_order_id']).strip().removeprefix('gid://shopify/Order/')
        if order_id.isascii() and order_id.isdecimal():
            db.execute('insert into shopify_order_ids values(?,?)',(key,order_id))
    else:
        db.execute('delete from shopify_labels where k=?',(key,))
    db.execute('delete from items where k=?',(key,))
    db.execute('delete from shipments where k=?',(key,))
    cache_estimates(db,key,o.get('line_items') or [])
    for i in o.get('line_items') or []:
        provider=str(i.get('print_provider_id') or '')
        db.execute('insert or ignore into providers values(?)',(provider,))
        db.execute('insert into items values(?,?,?,?,?,?,?,?,?)',(key,provider,
            (i.get('metadata') or {}).get('title') or i.get('product_id'),i.get('quantity'),
            i.get('status'),stamp(i.get('sent_to_production_at')),stamp(i.get('fulfilled_at')),i.get('id'),i.get('blueprint_id')))
    for s in shipments:
        db.execute('insert into shipments values(?,?,?,?,?,?)',(key,s.get('carrier'),s.get('number'),
            s.get('url'),stamp(s.get('delivered_at')),','.join(map(str,s.get('line_item_ids') or []))))


def evaluate(o,cfg,t):
    group=o.get('destination')
    profiles=cfg.get(group) if group in ('extended_us','international') else None
    rules=(profiles or cfg)[cfg['profile']]
    o['overdueDays']=rules[1]
    def within_history(start):
        return age(start,t,{**cfg,'business':False}) <= cfg['history']
    items=o['items']
    ships=o['ships']
    status=o['status']
    closed=status in ('canceled','cancelled')
    active=[i for i in items if i['status']=='in-production']
    prod=not closed and (status=='in-production' or bool(active))
    delivered=bool(ships) and all(s['delivered'] for s in ships) and status=='fulfilled'
    transit=not closed and any(not s['delivered'] for s in ships)
    start=min((i['start'] for i in active if i['start']),default=o['start'])
    days=age(start or o['created'],t,cfg) if prod else None
    o.update(prod=prod,delivered=delivered,transit=transit,days=days,
             fallback=prod and not start,active=not closed and not delivered,
             waiting=status in ('pending','on-hold','sending-to-production','payment-not-received','cost-calculation'))
    alerts=[]
    if not closed and any(i['status']=='shipment_return_to_sender' for i in items):
        alerts.append('Confirmed · Return to sender')
    if not closed and any(i['status']=='shipment_failure' for i in items):
        alerts.append('Confirmed · Shipping issue')
    if status in ('has-issues','unfulfillable','source-check-failed','payment-not-received'):
        alerts.append('Confirmed · '+status)
    if prod and within_history(start or o['created']):
        level=sum(days>=n for n in rules[:3])
        if level:
            alerts.append(('Order age' if not start else 'Production')+' · '+['','warning','overdue','severe'][level])
    if transit and o['finish'] and within_history(o['finish']):
        n=age(o['finish'],t,cfg)
        if n>=rules[3]:
            alerts.append('Inferred · '+('extended' if n>=rules[4] else 'warning')+f' since fulfillment')
    for i in items:
        i['duration']=age(i['start'],i['finish'],cfg) if i['start'] and i['finish'] and i['finish']>=i['start'] else None
        end=i['finish'] or (t if i['status']=='in-production' else None)
        i['businessDays']=age(i['start'],end,dict(cfg,business=True)) if end and i['start'] and end>=i['start'] else None
    for s in ships:
        s['age']=age(o['finish'],s['delivered'] or t,cfg)
    return [] if status=='on-hold' else alerts
