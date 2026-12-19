import os
import tempfile
import unittest
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
from contextlib import closing
from pathlib import Path
import app
import monitor
import desktop
from test_desktop import MemoryVault


class Synthetic(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        vault=MemoryVault()
        paths=patch.multiple(app,database=root/'test.sqlite',credentials=desktop.Credentials(factory=lambda: vault),
                             backup=root/'test.bak')
        paths.start()
        self.addCleanup(paths.stop)
        app.init()
        self.o=dict(id='synthetic',created_at='2025-01-01T00:00:00Z',status='in-production',
            line_items=[dict(status='in-production',quantity=2,print_provider_id=8)])
        self.cfg=app.Settings(shops=[1],zone='UTC').model_dump()

    def test_holiday_calendar(self):
        cfg=dict(self.cfg,shops=[],automatic=True,zone='America/New_York',
                 holiday_start='2026-12-20',holiday_end='2027-01-02')
        app.change('settings',cfg)
        for instant,expected in [('2026-12-20T04:59:00Z','normal'),
                                 ('2026-12-20T05:00:00Z','holiday'),
                                 ('2027-01-03T04:59:00Z','holiday'),
                                 ('2027-01-03T05:00:00Z','normal')]:
            with patch('app.now',return_value=monitor.datetime.fromisoformat(instant)):
                self.assertEqual(app.data()['cfg']['profile'],expected)
                self.assertEqual(app.data()['cfg']['manual_profile'],'normal')
        for end in ('','2026-12-19','2026-12-32'):
            with self.assertRaises(monitor.Failure):
                app.change('settings',dict(cfg,holiday_end=end))
        app.change('settings',dict(cfg,automatic=False,profile='holiday'))
        self.assertEqual(app.data()['cfg']['profile'],'holiday')
        app.change('settings',dict(cfg,automatic=False,profile='holiday',holiday_start='',holiday_end=''))
        saved=app.data()['cfg']
        self.assertEqual((saved['holiday_start'],saved['holiday_end'],saved['automatic'],saved['profile']),
                         ('','',False,'holiday'))

    def test_catalog_comparisons(self):
        item=dict(blueprint_id=42,print_provider_id=8,status='fulfilled',
                  sent_to_production_at='2025-01-03T12:00:00Z',fulfilled_at='2025-01-06T12:00:00Z')
        self.o['line_items']=[item,dict(item,print_provider_id=9),dict(item,blueprint_id=43)]
        values=[dict(id=8,title='Synthetic',production_time=dict(average=2.3,unit='business_days')),
                dict(id=9,production_time=None)]
        with closing(app.connect()) as db,db:
            monitor.save(db,1,self.o,'')
            models=[dict(id=42,brand='Sample',model='100',title='Tee')]
            with patch('catalog.fetch',side_effect=[values,values,models,[dict(id=9,title='Directory name')]]) as fetch:
                for _ in range(2):
                    app.catalog.refresh(db,None,[1],'',{})
                self.assertEqual(fetch.call_count,4)
            rows=app.records(db,self.cfg)[0]['items']
            self.assertEqual(rows[0]['productModel'],'Sample 100 — Tee')
            self.assertIsNone(rows[2]['productModel'])
            self.assertEqual([i['published'] for i in rows],[2.3,None,2.3])
            self.assertEqual(rows[1]['providerName'],'Directory name')
            self.assertEqual(rows[0]['businessDays'],1)
            self.assertEqual(rows[0]['duration'],3)
            db.execute("update benchmarks set checked='2000-01-01'")
            with patch('catalog.fetch',side_effect=monitor.Failure('Denied')):
                app.catalog.refresh(db,None,[1],'',{})
            self.assertEqual(app.catalog.status(db),'Denied')
            self.assertEqual(app.records(db,self.cfg)[0]['items'][0]['published'],2.3)

    def test_printify_shipping_issue(self):
        failed=dict(status='shipment_failure',id='a',quantity=1)
        self.o.update(status='fulfilled',line_items=[failed,dict(failed,id='b')],
                      shipments=[dict(number='fixture')])
        with closing(app.connect()) as db, db:
            monitor.save(db,1,self.o,'')
            row=app.records(db,self.cfg)[0]
            self.assertEqual(row['alerts'],{'Confirmed · Shipping issue':'open'})
            self.o['line_items']=[dict(failed,status='fulfilled')]
            monitor.save(db,1,self.o,'')
            self.assertFalse(app.records(db,self.cfg)[0]['alerts'])

    def test_pages(self):
        def handler(req):
            n=int(req.url.params['page'])
            return httpx.Response(200,json=dict(current_page=n,data=[self.o],last_page=2))
        with httpx.Client(base_url='https://example.invalid/',transport=httpx.MockTransport(handler)) as client:
            self.assertEqual(len(list(monitor.pages(client,1))),2)

    @patch('monitor.time.sleep')
    def test_errors(self,sleep):
        with httpx.Client(base_url='https://example.invalid/',transport=httpx.MockTransport(
            lambda req:httpx.Response(429,headers={'Retry-After':'3'}))) as client:
            with self.assertRaises(monitor.Failure):
                monitor.fetch(client,'shops.json')
            sleep.assert_any_call(3)

    def test_rules(self):
        o=dict(items=[],ships=[],start=None,created=self.o['created_at'],status='in-production')
        self.assertEqual(monitor.evaluate(o,self.cfg,'2025-01-06T00:00:00Z'),['Order age · overdue'])
        o['start']=o['created']
        self.cfg['business']=True
        self.assertEqual(monitor.evaluate(o,self.cfg,'2025-01-06T00:00:00Z'),['Production · warning'])

    def test_import_window(self):
        cfg=dict(self.cfg,history=30)
        o=dict(items=[dict(status='in-production',start=None,finish=None)],
               ships=[dict(delivered=None)],status='partially-fulfilled',
               created=self.o['created_at'],start=None,finish=self.o['created_at'])
        self.assertEqual(len(monitor.evaluate(o,cfg,'2025-01-31T00:00:00Z')),2)
        self.assertEqual(monitor.evaluate(o,cfg,'2025-02-01T00:00:00Z'),[])
        o['start']='2025-01-25T00:00:00Z'
        self.assertEqual(monitor.evaluate(o,cfg,'2025-02-01T00:00:00Z'),['Production · severe'])
        o['status']='has-issues'
        self.assertEqual(monitor.evaluate(o,dict(cfg,business=True),'2025-06-13T00:00:00Z'),['Confirmed · has-issues'])

    def test_hold_is_waiting_without_alerts(self):
        o=dict(status='on-hold',items=[],ships=[],start=None,created=self.o['created_at'])
        self.assertEqual(monitor.evaluate(o,self.cfg,'2025-01-09T00:00:00Z'),[])
        self.assertTrue(o['waiting'])
        o['status']='in-production'
        self.assertEqual(monitor.evaluate(o,self.cfg,'2025-01-09T00:00:00Z'),['Order age · severe'])

    def test_rebuild(self):
        with closing(app.connect()) as db,db:
            db.execute("insert into stores values(1,'Synthetic')")
            for shop in (1,2):
                monitor.save(db,shop,self.o,'')
        app.change('settings',self.cfg)
        for shop in (1,2):
            for action in ('dismiss','resolve','snooze','acknowledge'):
                app.change('action',dict(k=f'{shop}/synthetic',label=action,action=action))
        with self.assertRaises(monitor.Failure):
            app.change('rebuild',{})
        app.change('rebuild',dict(confirm=True))
        with closing(app.connect()) as db:
            self.assertEqual([r[0] for r in db.execute('select k from actions')],['2/synthetic']*4)
            self.assertEqual(db.execute('select count(*) from orders').fetchone()[0],2)
            self.assertEqual(app.settings(db),self.cfg)

    def test_shopify(self):
        self.o['metadata']=dict(order_type='api',shop_order_label='#1042',shop_order_id='1234567890123')
        with closing(app.connect()) as db,db:
            for channel,expected in [('shopify','#1042'),('etsy',None)]:
                monitor.save(db,1,self.o,'',channel)
                self.assertEqual(app.records(db,self.cfg)[0]['shopify'],expected)
            self.o['metadata']=dict(order_type='api',shop_order_id='manual-reference')
            monitor.save(db,1,self.o,'','shopify')
            self.assertIsNone(app.records(db,self.cfg)[0]['shopify'])

    @patch('app.fetch',return_value=[dict(id=1,sales_channel='shopify')])
    def test_sync(self,fetch):
        with closing(app.connect()) as db,db:
            db.execute("insert into stores values(1,'Synthetic')")
        app.change('settings',self.cfg)
        with patch('app.client'),patch('app.pages',return_value=[[self.o],[self.o]]):
            for _ in range(2):
                app.lock.acquire()
                app.sync()
                self.assertFalse(app.state['error'])
        with closing(app.connect()) as db:
            self.assertEqual(db.execute('select count(*) from history').fetchone()[0],1)
        self.assertEqual(len(app.data()['orders'][0]['items']),1)
        app.change('backup',{})
        app.change('restore',{})
        app.change('delete',{})
        self.assertFalse(app.data()['orders'])

    def test_alert_buttons_during_sync(self):
        with closing(app.connect()) as db,db:
            db.execute("insert into stores values(1,'Synthetic')")
            monitor.save(db,1,self.o,'')
        app.change('settings',self.cfg)
        with TestClient(app.app,base_url='http://127.0.0.1:8765',headers={'X-Sentinel':'1'}) as browser, app.lock:
            with patch('app.now',return_value=monitor.datetime.fromisoformat('2025-01-10T00:00:00Z')):
                def order():
                    return browser.get('/api/data').json()['orders'][0]
                row=order()
                label=next(iter(row['alerts']))
                for action in ('acknowledge','snooze','dismiss','resolve','open'):
                    response=browser.post('/api/action',json=dict(k=row['k'],label=label,action=action))
                    self.assertEqual(response.status_code,200)
                    self.assertEqual(order()['alerts'][label],action)

    def test_http(self):
        with TestClient(app.app,base_url='http://127.0.0.1:8765') as browser:
            self.assertEqual(browser.get('/').status_code,200)
            self.assertEqual(browser.get('/api/data').status_code,403)
            self.assertEqual(browser.get('/api/data',headers={'X-Sentinel':'1'}).json()['orders'],[])

    def test_partial_shipment(self):
        self.o.update(status='partially-fulfilled',shipments=[
            dict(number='A',delivered_at='2025-01-04T00:00:00Z'),dict(number='B')])
        with closing(app.connect()) as db, db:
            monitor.save(db,1,self.o,'')
            row=app.records(db,self.cfg)[0]
            self.assertTrue(row['prod'] and row['transit'])
            self.assertFalse(row['delivered'])
            self.assertEqual(len(row['ships']),2)

    @patch('app.fetch',return_value=[dict(id=1,title='Synthetic')])
    def test_token(self,fetch):
        app.change('connect',dict(token='synthetic-value'))
        self.assertTrue(app.credentials.available)
        with app.client() as client:
            self.assertEqual(client.headers['Authorization'],'Bearer synthetic-value')
        self.assertNotIn('synthetic-value',str(app.data()))


