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
        startup=patch.object(desktop,'windows_startup',return_value=False)
        self.startup=startup.start()
        self.addCleanup(startup.stop)
        paths=patch.multiple(app,database=root/'test.sqlite',credentials=desktop.Credentials(factory=lambda: vault),
                             backup=root/'test.bak')
        paths.start()
        self.addCleanup(paths.stop)
        app.init()
        self.o=dict(id='synthetic',created_at='2025-01-01T00:00:00Z',status='in-production',
            line_items=[dict(status='in-production',quantity=2,print_provider_id=8)])
        self.cfg=app.Settings(shops=[1],zone='UTC').model_dump()

    def test_confirmed_exit(self):
        from launch import BrowserServer,uvicorn
        server=BrowserServer(uvicorn.Config(app.app,log_config=None))
        with TestClient(app.app,base_url='http://127.0.0.1:8765') as browser:
            app.app.state.request_exit=server.request_exit
            self.assertEqual(browser.post('/api/exit',json={'confirm':True}).status_code,403)
            browser.headers['X-Sentinel']='1'
            self.assertEqual(browser.post('/api/exit',json={}).status_code,400)
            self.assertFalse(server.should_exit)
            self.assertFalse(app.app.state.stop_monitor.is_set())
            with app.lock:
                self.assertEqual(browser.post('/api/exit',json={'confirm':True}).status_code,200)
            self.assertTrue(server.should_exit)
            self.assertTrue(app.app.state.stop_monitor.is_set())

    def test_windows_startup_is_local(self):
        cfg=dict(self.cfg,shops=[])
        app.change('settings',cfg)
        self.startup.assert_not_called()
        app.change('settings',dict(cfg,windowsStartup=True))
        self.startup.assert_called_once_with(True)
        self.startup.side_effect=OSError
        with self.assertRaises(monitor.Failure):
            app.change('settings',dict(cfg,windowsStartup=False,history=60))
        self.assertEqual(app.data()['windowsStartup'],'unavailable')
        with closing(app.connect()) as db:
            self.assertEqual(app.settings(db),cfg)

    def test_new_install_defaults(self):
        with closing(app.connect()) as db:
            cfg=app.settings(db)
        self.assertTrue(cfg['notifications'])
        self.assertTrue(cfg['followup_reminders'])
        self.assertEqual(cfg['normal'],[4,5,7,8,10])
        self.assertEqual(cfg['holiday'],[6,7,8,10,12])
        self.assertEqual((cfg['holiday_start'],cfg['holiday_end']),('2026-11-20','2026-12-20'))
        self.assertEqual((cfg['profile'],cfg['automatic']),('normal',False))
        self.assertEqual((cfg['shops'],cfg['shopify_handles'],cfg['company']),([],{},''))

    def test_destination_thresholds(self):
        for region in ('AK','Hawaii','US-PR','Guam','U.S. Virgin Islands','AS','Northern Mariana Islands'):
            self.assertEqual(monitor.destination_group(dict(country='US',region=region)),'extended_us')
        for country in ('PR','GU','VI','AS','MP','UM','Puerto Rico'):
            self.assertEqual(monitor.destination_group(dict(country=country)),'extended_us')
        self.assertEqual(monitor.destination_group(dict(country='IN',region='AS')),'international')
        self.assertEqual(monitor.destination_group({}),'us')
        old=dict(normal=[2,4,6,7,10],holiday=[3,5,8,9,11])
        with closing(app.connect()) as db,db:
            db.execute('insert into settings values(?)',(app.json.dumps(old),))
            cfg=app.settings(db)
            self.assertEqual(cfg['extended_us']['normal'],[2,4,6,11,16])
            self.assertEqual(cfg['international']['holiday'],[3,5,8,19,25])
            db.execute("insert into stores values(1,'Demo')")
            for country,region in [('US','NY'),('US','AK'),('CA','ON')]:
                order=dict(self.o,id=region,address_to=dict(country=country,region=region))
                monitor.save(db,1,order,'2024-01-01')
        cfg.update(shops=[1],zone='UTC',automatic=True,holiday_start='2026-01-07',holiday_end='2026-01-09')
        cfg['extended_us']['normal']=[5,6,9,11,16]
        cfg['international']['normal']=[6,7,8,17,24]
        cfg['extended_us']['holiday']=[6,8,10,13,18]
        cfg['international']['holiday']=[7,9,11,19,25]
        app.change('settings',cfg)
        with patch('app.now',return_value=monitor.datetime.fromisoformat('2025-01-06T00:00:00Z')):
            rows={o['destination']:o for o in app.data()['orders']}
        self.assertEqual({k:v['overdueDays'] for k,v in rows.items()},{'us':4,'extended_us':6,'international':7})
        self.assertIn('Order age · overdue',rows['us']['alerts'])
        self.assertIn('Order age · warning',rows['extended_us']['alerts'])
        self.assertFalse(rows['international']['alerts'])
        with patch('app.now',return_value=monitor.datetime.fromisoformat('2025-01-07T00:00:00Z')):
            holiday=app.data()['orders']
        self.assertEqual({o['destination']:o['overdueDays'] for o in holiday},{'us':5,'extended_us':8,'international':9})
        for group,order in rows.items():
            order.update(status='fulfilled',items=[],ships=[dict(delivered=None)],finish=order['created'])
            for mode in ('normal','holiday'):
                rules=(cfg if group=='us' else cfg[group])[mode]
                for days,expected in [(rules[3]-1,[]),(rules[3],['Inferred · warning since fulfillment']),
                                      (rules[4],['Inferred · extended since fulfillment'])]:
                    when=monitor.datetime.fromisoformat(order['finish'])+app.timedelta(days=days)
                    self.assertEqual(monitor.evaluate(order,dict(cfg,profile=mode),when.isoformat()),expected)
        cfg['extended_us']['holiday']=[1,2,3,8,8]
        with self.assertRaises(monitor.Failure):
            app.change('settings',cfg)

    def test_holiday_calendar(self):
        cfg=dict(self.cfg,shops=[],automatic=True,zone='America/New_York',
                 holiday_start='2026-12-20',holiday_end='2027-01-02')
        app.change('settings',cfg)
        for instant,expected in [('2026-12-20T04:59:00Z','normal'),
                                 ('2026-12-20T05:00:00Z','holiday'),
                                 ('2027-01-03T04:59:00Z','holiday'),
                                 ('2027-01-03T05:00:00Z','normal'),
                                 ('2027-12-20T05:00:00Z','holiday'),
                                 ('2028-01-03T04:59:00Z','holiday'),
                                 ('2028-01-03T05:00:00Z','normal')]:
            with patch('app.now',return_value=monitor.datetime.fromisoformat(instant)):
                self.assertEqual(app.data()['cfg']['profile'],expected)
                self.assertEqual(app.data()['cfg']['manual_profile'],'normal')
        for end in ('','2026-12-19','2026-12-32','2027-12-20'):
            with self.assertRaises(monitor.Failure):
                app.change('settings',dict(cfg,holiday_end=end))
        app.change('settings',dict(cfg,automatic=False,profile='holiday'))
        self.assertEqual(app.data()['cfg']['profile'],'holiday')
        app.change('settings',dict(cfg,automatic=False,profile='holiday',holiday_start='',holiday_end=''))
        saved=app.data()['cfg']
        self.assertEqual((saved['holiday_start'],saved['holiday_end'],saved['automatic'],saved['profile']),
                         ('','',False,'holiday'))

    def test_annual_schedule(self):
        def on(day):
            with patch('app.now',return_value=monitor.datetime.fromisoformat(day+'T12:00:00Z')):
                return app.data()['cfg']
        self.assertEqual(on('2027-12-01')['profile'],'normal')
        app.change('settings',dict(self.cfg,shops=[],automatic=True))
        self.assertEqual(on('2027-11-20')['profile'],'holiday')
        self.assertEqual(on('2027-12-20')['profile'],'holiday')
        self.assertEqual(on('2027-12-21')['holiday_window'],['2028-11-20','2028-12-20'])
        app.change('settings',dict(self.cfg,shops=[],automatic=True,
                                   holiday_start='2028-02-29',holiday_end='2028-02-29'))
        cfg=on('2029-02-28')
        self.assertEqual(cfg['holiday_window'],['2029-02-28']*2)
        self.assertEqual(cfg['profile'],'holiday')
        app.change('settings',dict(cfg,theme='dark',profile=cfg['manual_profile']))
        self.assertEqual(on('2032-02-28')['holiday_window'],['2032-02-29']*2)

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
            returned=dict(failed,status='shipment_return_to_sender')
            self.o['line_items']=[returned,dict(returned,id='b')]
            monitor.save(db,1,self.o,'')
            self.assertEqual(app.records(db,self.cfg)[0]['alerts'],{'Confirmed · Return to sender':'open'})
            self.o['line_items']=[returned,dict(failed,id='b')]
            monitor.save(db,1,self.o,'')
            self.assertEqual(app.records(db,self.cfg)[0]['alerts'],
                             {'Confirmed · Return to sender':'open','Confirmed · Shipping issue':'open'})
            monitor.save(db,1,dict(self.o,status='canceled'),'')
            self.assertFalse(app.records(db,self.cfg)[0]['alerts'])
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

    @patch('app.now')
    def test_refresh_delay(self,clock):
        instant=monitor.datetime.fromisoformat('2026-12-01T12:00:00Z')
        clock.return_value=instant
        with closing(app.connect()) as db,db:
            db.execute("insert into stores values(1,'Synthetic')")
            db.execute("insert into stores values(2,'Other')")
        app.change('settings',self.cfg)
        with patch('app.client'),patch('app.fetch',return_value=[]),patch('app.pages',return_value=[]),patch('app.catalog.refresh'):
            app.lock.acquire()
            app.sync()
        app.init()
        end=(instant+monitor.timedelta(minutes=5)).isoformat()
        self.assertEqual(app.data()['refreshAt'],end)
        app.change('settings',dict(self.cfg,theme='dark'))
        clock.return_value=instant+monitor.timedelta(seconds=299)
        self.assertEqual(app.status()['refreshAt'],end)
        with self.assertRaises(monitor.Failure):
            app.start()
        self.assertFalse(app.lock.locked())
        for cfg in (dict(self.cfg,history=60),dict(self.cfg,shops=[2])):
            app.change('settings',cfg)
            self.assertIsNone(app.status()['refreshAt'])
        app.change('settings',self.cfg)
        clock.return_value=instant+monitor.timedelta(minutes=5)
        self.assertIsNone(app.status()['refreshAt'])
        with patch('app.client',side_effect=monitor.Failure('Offline')):
            app.lock.acquire()
            app.sync()
        self.assertIsNone(app.status()['refreshAt'])

    @patch('monitor.time.sleep')
    def test_rate_limit_delay(self,sleep):
        with closing(app.connect()) as db,db:
            db.execute("insert into stores values(1,'Synthetic')")
        app.change('settings',self.cfg)
        client=httpx.Client(base_url='https://example.invalid/',transport=httpx.MockTransport(
            lambda req:httpx.Response(429,headers={'Retry-After':'600'})))
        with patch('app.client',return_value=client):
            app.lock.acquire()
            app.sync()
        app.change('settings',dict(self.cfg,history=60))
        self.assertEqual(app.status()['refreshAt'],client.retry_at.isoformat())
        with self.assertRaises(monitor.Failure):
            app.start()

    def test_rules(self):
        o=dict(items=[],ships=[],start=None,created=self.o['created_at'],status='in-production')
        self.assertEqual(monitor.evaluate(o,self.cfg,'2025-01-06T00:00:00Z'),['Order age · overdue'])
        o['start']=o['created']
        self.cfg['business']=True
        self.assertEqual(monitor.evaluate(o,self.cfg,'2025-01-06T00:00:00Z'),[])
        self.assertEqual(monitor.evaluate(o,self.cfg,'2025-01-07T00:00:00Z'),['Production · warning'])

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

    def test_alert_history_reopens_only_one_decision(self):
        with closing(app.connect()) as db,db:
            db.execute("insert into stores values(1,'Synthetic')")
            for shop in (1,2):
                monitor.save(db,shop,self.o,'')
        app.change('settings',self.cfg)
        instant=monitor.datetime.fromisoformat('2025-01-05T00:00:00Z')
        with patch('app.now',return_value=instant):
            label=next(iter(app.data()['orders'][0]['alerts']))
            decisions={label:'dismiss','earlier issue':'resolve','shipping':'snooze'}
            for key,action in {**decisions,'seen':'acknowledge'}.items():
                app.change('action',dict(k='1/synthetic',label=key,action=action))
            app.change('action',dict(k='2/synthetic',label=label,action='dismiss'))
            orders=app.data()['orders']
            self.assertEqual(len(orders),1)
            self.assertEqual(orders[0]['alertHistory'],decisions)
            app.change('action',dict(k='1/synthetic',label=label,action='open'))
            row=app.data()['orders'][0]
            self.assertEqual(row['alerts'][label],'open')
            self.assertEqual(row['alertHistory'],{'earlier issue':'resolve','shipping':'snooze'})
        with patch('app.now',return_value=monitor.datetime.fromisoformat('2025-01-06T00:00:00Z')):
            self.assertEqual(app.data()['orders'][0]['alertHistory'],{'earlier issue':'resolve'})

    @patch('app.now',return_value=monitor.datetime.fromisoformat('2025-01-05T00:00:00Z'))
    def test_permanent_alert_deletion(self,_now):
        with closing(app.connect()) as db,db:
            db.execute("insert into stores values(1,'Synthetic')")
            monitor.save(db,1,self.o,'')
        app.change('settings',self.cfg)
        key='1/synthetic'
        label=next(iter(app.data()['orders'][0]['alerts']))
        entries=[dict(k=key,label=l,action=a) for l,a in
                 [(label,'dismiss'),('other','resolve'),('later','snooze')]]
        for entry in entries:
            app.change('action',entry)
        with self.assertRaises(monitor.Failure):
            app.change('delete-history',dict(entries=entries))
        with self.assertRaises(monitor.Failure):
            app.change('delete-history',dict(confirm=True,entries=[entries[0],dict(entries[1],action='dismiss')]))
        self.assertEqual(len(app.data()['orders'][0]['alertHistory']),3)
        app.change('delete-history',dict(confirm=True,entries=entries[::2]))
        with closing(app.connect()) as db,db:
            app.records(db,self.cfg,True)
        row,=app.data()['orders']
        self.assertNotIn(label,row['alerts'])
        self.assertEqual(row['alertHistory'],{'other':'resolve'})
        with self.assertRaises(monitor.Failure):
            app.change('action',dict(entries[0],action='open'))
        app.change('rebuild',dict(confirm=True))
        self.assertEqual(app.data()['orders'][0]['alerts'][label],'open')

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
                row=app.records(db,self.cfg)[0]
                self.assertEqual(row['shopify'],expected)
                self.assertEqual(row['shopify_id'],'1234567890123' if expected else None)
            self.o['metadata']['shop_order_id']='gid://shopify/Order/9876543210987654321'
            monitor.save(db,1,self.o,'','shopify')
            self.assertEqual(app.records(db,self.cfg)[0]['shopify_id'],'9876543210987654321')
            self.o['metadata']['order_type']='manual'
            monitor.save(db,1,self.o,'','shopify')
            self.assertIsNone(app.records(db,self.cfg)[0]['shopify_id'])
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

    @patch('app.now',return_value=monitor.datetime.fromisoformat('2025-01-09T12:00:00Z'))
    @patch('app.fetch',return_value=[dict(id=1)])
    @patch('desktop.notify_urgent')
    def test_notifications(self,notify,_fetch,_now):
        with closing(app.connect()) as db,db:
            db.execute("insert into stores values(1,'Synthetic')")
        app.change('settings',self.cfg)
        items=[self.o,dict(self.o,id='second',status='has-issues'),
               dict(self.o,id='old',status='has-issues',created_at='2024-01-01T00:00:00Z'),
               dict(self.o,id='warning',created_at='2025-01-05T00:00:00Z'),
               dict(self.o,id='hidden',status='has-issues',line_items=[])]
        app.change('action',dict(k='1/hidden',label='Confirmed · has-issues',action='dismiss'))
        def refresh():
            app.lock.acquire()
            app.sync()
            self.assertFalse(app.state['error'])
        with patch('app.client'),patch('app.pages',return_value=[items]),patch('app.catalog.refresh'):
            refresh()
            app.init()
            refresh()
            notify.assert_called_once_with(2,None)
            app.change('settings',dict(self.cfg,notifications=False))
            items.append(dict(self.o,id='muted'))
            refresh()
            app.change('settings',self.cfg)
            refresh()
            self.assertEqual(notify.call_count,1)
            items.append(dict(self.o,id='new'))
            notify.side_effect=OSError
            refresh()
            notify.assert_called_with(1,None)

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

    def test_first_delivery_estimate(self):
        item=dict(self.o['line_items'][0],id='item1')
        with closing(app.connect()) as db,db:
            db.execute("insert into stores values(1,'Synthetic')")
            monitor.save(db,1,dict(self.o,line_items=[item]),'')
        app.change('settings',self.cfg)
        key='1/synthetic'
        result=dict(line_items=[dict(item,estimated_delivery_at='2026-12-01T00:00:00.000Z')])
        with patch('app.client'),patch('app.fetch',return_value=result) as fetch:
            self.assertEqual(app.delivery_estimate({'k':'2/synthetic'}).status_code,400)
            for _ in range(2):
                self.assertEqual(app.delivery_estimate({'k':key}),dict(estimates={'item1':'2026-12-01'}))
            fetch.assert_called_once()
        app.store_details(key,dict(line_items=[dict(item,estimated_delivery_at='2026-12-12T00:00:00Z')]))
        with closing(app.connect()) as db,db:
            monitor.save(db,1,dict(self.o,line_items=[item]),'')
        self.assertEqual(app.data()['orders'][0]['items'][0]['estimate'],'2026-12-01')

    def test_important_followup(self):
        app.change('followup',dict(action='add',manual=True,customer='Sample',reason='Call',priority='Low'))
        row,=app.data()['followups']
        self.assertFalse(row['important'])
        app.change('followup',dict(row,action='important',important=True))
        app.init()
        self.assertEqual(app.data()['followups'],[dict(row,important=True)])
        with self.assertRaises(monitor.Failure):
            app.change('followup',dict(row,action='important',added='stale'))
        app.change('followup',dict(row,action='edit',important=False))
        self.assertEqual(app.data()['followups'],[row])

    def test_manual_order_numbers(self):
        with closing(app.connect()) as db,db:
            db.execute("insert into stores values(1,'Synthetic')")
            monitor.save(db,1,dict(self.o,app_order_id='123.45',metadata={'shop_order_label':'#72','shop_order_id':'7200'}),'','shopify')
            monitor.save(db,1,dict(self.o,id='other',app_order_id='123.46'),'')
        app.change('settings',self.cfg)
        manual=dict(action='add',manual=True,shop=1,customer='Sample',reason='Check')
        for numbers in [dict(num='#123.45'),dict(shopify='72')]:
            app.change('followup',dict(manual,**numbers))
            row,=app.data()['followups']
            self.assertEqual((row['num'],row['shopify']),('123.45','#72'))
            with self.assertRaises(monitor.Failure):
                app.change('followup',dict(manual,num='123.45'))
            app.change('followup',dict(row,action='resolve'))
        with self.assertRaises(monitor.Failure):
            app.change('followup',dict(manual,num='123.45',shopify='73'))
        app.change('followup',dict(manual,num='123.46'))
        app.change('order-ticket',dict(k='1/other',ticket=True))
        data=app.data()
        row,=data['followups']
        self.assertTrue(row['ticket'])
        self.assertEqual(next(o for o in data['orders'] if o['k']=='1/other')['followup_key'],row['k'])
        with self.assertRaises(monitor.Failure):
            app.change('followup',dict(action='add',k='1/other',reason='Duplicate'))
        app.change('followup',dict(row,action='edit',num='999.123'))
        self.assertEqual(app.data()['followups'][0]['num'],'999.123')

    def test_manual_followup_without_order(self):
        p=dict(action='add',manual=True,customer='Sample',reason='Send details')
        with self.assertRaises(monitor.Failure):
            app.change('followup',dict(p,customer=' '))
        app.change('followup',p)
        app.init()
        row,=app.data()['followups']
        self.assertTrue(row['manual'])
        self.assertFalse(row['shopify'])
        self.assertFalse(app.data()['orders'])
        with closing(app.connect()) as db,db:
            db.execute("insert into stores values(1,'Synthetic')")
        app.change('settings',self.cfg)
        app.change('followup',dict(p,shop=1,shopify='42'))
        first,second=app.data()['followups']
        self.assertEqual(second['shopify'],'#42')
        self.assertEqual(first['k'],row['k'])
        self.assertNotEqual(first['k'],second['k'])
        app.change('followup',dict(second,action='edit',reason='Updated',email='test@example.org'))
        self.assertEqual(app.data()['followups'][1]['reason'],'Updated')
        self.assertEqual(app.data()['followups'][1]['shopify'],'#42')
        app.change('settings',dict(self.cfg,shops=[]))
        self.assertEqual(app.data()['followups'],[row])
        app.change('settings',self.cfg)
        app.change('followup',dict(second,action='resolve'))
        self.assertEqual(app.data()['followups'],[row])
        self.assertFalse(app.data()['orders'])

    @patch('desktop.notify_followups',return_value=True)
    def test_clear_due_reminder(self,notify):
        app.change('followup',dict(action='add',manual=True,customer='Demo',reason='Check',due='2020-01-01'))
        row,=app.data()['followups']
        app.change('followup',dict(row,action='clear-reminder'))
        app.remind_followups()
        notify.assert_not_called()
        self.assertEqual(app.data()['followups'],[dict(row,reminderCleared=True,reminded=2)])
        app.change('followup',dict(row,action='edit',due='2020-01-02'))
        with self.assertRaises(monitor.Failure):
            app.change('followup',dict(row,action='clear-reminder'))
        app.remind_followups()
        notify.assert_called_once()
        self.assertFalse(app.data()['followups'][0]['reminderCleared'])

    @patch('desktop.notify_followups',return_value=True)
    def test_followup_reminders(self,notify):
        with closing(app.connect()) as db,db:
            db.execute("insert into stores values(1,'Synthetic')")
            monitor.save(db,1,self.o,'','shopify')
        cfg=dict(self.cfg,zone='America/New_York',interval=0)
        app.change('settings',cfg)
        manual=dict(action='add',manual=True,shop=1,customer='Test',reason='Call')
        with self.assertRaises(monitor.Failure):
            app.change('followup',dict(manual,due='2027-02-29'))
        app.change('followup',manual)
        app.change('followup',dict(manual,reason='Second request',due='2027-01-05'))
        app.change('followup',dict(action='add',k='1/synthetic',reason='Check',due='2027-01-05'))
        def check(instant):
            with patch('app.now',return_value=monitor.datetime.fromisoformat(instant)):
                app.remind_followups()
        check('2027-01-05T04:59:00Z')
        notify.assert_not_called()
        app.change('followup-reminders',dict(enabled=False))
        app.init()
        check('2027-01-05T05:00:00Z')
        notify.assert_not_called()
        self.assertTrue(app.data()['cfg']['notifications'])
        self.assertFalse(app.data()['cfg']['followup_reminders'])
        app.change('followup-reminders',dict(enabled=True))
        check('2027-01-05T05:00:00Z')
        app.init()
        row=next(r for r in app.data()['followups'] if r['manual'] and r['due'])
        app.change('followup',dict(row,action='edit',reason='Updated'))
        check('2027-01-06T06:00:00Z')
        notify.assert_called_once_with(2,None)
        app.change('followup',dict(row,action='edit',due='2027-01-07'))
        app.change('settings',dict(cfg,notifications=False))
        check('2027-01-08T06:00:00Z')
        self.assertEqual(notify.call_count,1)
        app.change('settings',cfg)
        notify.return_value=False
        check('2027-01-08T06:01:00Z')
        notify.return_value=True
        check('2027-01-08T06:02:00Z')
        notify.assert_called_with(1,None)
        self.assertEqual(notify.call_count,3)
        app.change('followup',dict(row,action='edit',due='2027-01-09'))
        app.change('followup',dict(row,action='resolve'))
        check('2027-01-10T06:00:00Z')
        self.assertEqual(notify.call_count,3)

    def test_popup_ticket(self):
        with closing(app.connect()) as db,db:
            db.execute("insert into stores values(1,'Synthetic')")
            monitor.save(db,1,self.o,'')
        app.change('settings',self.cfg)
        key='1/synthetic'
        def mark(value):
            app.change('order-ticket',dict(k=key,ticket=value))
        mark(True)
        app.init()
        self.assertTrue(app.data()['orders'][0]['ticket'])
        self.assertFalse(app.data()['followups'])
        mark(False)
        self.assertFalse(app.data()['orders'][0].get('ticket'))
        with patch('app.now',return_value=monitor.datetime.fromisoformat('2026-12-05T02:00:00Z')):
            mark(True)
        mark(True)
        self.assertEqual(app.data()['orders'][0]['ticket_date'],'2026-12-05')
        with patch('app.now',return_value=monitor.datetime.fromisoformat('2026-12-05T12:00:00Z')):
            for invalid in ('2026-12-06','2026-02-30',''):
                with self.assertRaises(monitor.Failure):
                    app.change('order-ticket',dict(k=key,ticket=True,ticket_date=invalid))
            app.change('order-ticket',dict(k=key,ticket=True,ticket_date='2026-11-28'))
        app.change('followup',dict(action='add',k=key,reason='Contact support'))
        row,=app.data()['followups']
        self.assertTrue(row['ticket'])
        mark(False)
        self.assertEqual(row['ticket_date'],'2026-11-28')
        self.assertEqual(app.data()['followups'],[dict(row,ticket=False,ticket_date=None)])
        with self.assertRaises(monitor.Failure):
            mark('yes')
        with self.assertRaises(monitor.Failure):
            app.change('order-ticket',dict(k='2/synthetic',ticket=True))

    def test_followup_ticket_and_duplicates(self):
        self.o['metadata']=dict(shop_order_label='#100',shop_order_id='1234')
        with closing(app.connect()) as db,db:
            for shop in (1,2):
                db.execute("insert into stores values(?,'Synthetic')",(shop,))
                monitor.save(db,shop,self.o,'','shopify')
        app.change('settings',dict(self.cfg,shops=[1,2]))
        manual=dict(action='add',manual=True,shop=1,customer='Sample',reason='Call',ticket=True)
        linked=dict(action='add',k='1/synthetic',reason='Contact support',ticket=True)
        app.change('followup',dict(manual,shopify='100'))
        app.init()
        data=app.data()
        row,=data['followups']
        self.assertTrue(data['followupTickets'])
        self.assertTrue(row['ticket'])
        orders={o['shop']:o for o in data['orders']}
        self.assertEqual(orders[1]['followup_key'],row['k'])
        self.assertTrue(orders[1]['ticket'])
        self.assertNotIn('followup_key',orders[2])
        app.change('order-ticket',dict(k='1/synthetic',ticket=False))
        self.assertFalse(app.data()['followups'][0]['ticket'])
        toggle=dict(action='ticket',k=row['k'],added=row['added'],ticket=True)
        with self.assertRaises(monitor.Failure):
            app.change('followup',dict(toggle,added='stale'))
        app.change('followup',toggle)
        app.init()
        self.assertEqual(app.data()['followups'][0],row)
        app.change('followup',dict(toggle,ticket_date='2020-02-29'))
        app.init()
        self.assertEqual(app.data()['followups'][0]['ticket_date'],'2020-02-29')
        self.assertEqual(next(o for o in app.data()['orders'] if o['shop']==1)['ticket_date'],'2020-02-29')
        self.assertTrue(next(o for o in app.data()['orders'] if o['shop']==1)['ticket'])
        for duplicate in (linked,dict(manual,shopify=' #100 ',reason='Different')):
            with self.assertRaises(monitor.Failure):
                app.change('followup',duplicate)
        app.change('followup',dict(row,action='edit',ticket=False))
        self.assertFalse(any(o.get('ticket') for o in app.data()['orders']))
        app.change('followup',dict(row,action='resolve'))
        app.change('followup',linked)
        self.assertTrue(any(o.get('ticket') for o in app.data()['orders']))
        with self.assertRaises(monitor.Failure):
            app.change('followup',dict(manual,shopify='100'))
        app.change('followup',manual)
        with self.assertRaises(monitor.Failure):
            app.change('followup',dict(manual,reason=' CALL '))
        app.change('followup',dict(manual,shop=2,shopify='100'))

    def test_followup_priority(self):
        with closing(app.connect()) as db,db:
            db.execute("insert into stores values(1,'Synthetic')")
            monitor.save(db,1,self.o,'','shopify')
        app.change('settings',self.cfg)
        app.change('followup',dict(action='add',k='1/synthetic',reason='Order'))
        order,=app.data()['followups']
        self.assertEqual(order['priority'],'Normal')
        for priority in ('Low','High'):
            app.change('followup',dict(action='add',manual=True,shop=1,customer='Test',reason=priority,priority=priority))
        def reasons():
            return [r['reason'] for r in app.data()['followups']]
        self.assertEqual(reasons(),['High','Order','Low'])
        change=dict(action='priority',k=order['k'],added=order['added'])
        with self.assertRaises(app.Failure):
            app.change('followup',dict(change,priority='Other'))
        app.change('followup',dict(change,priority='High'))
        app.init()
        self.assertEqual(reasons(),['Order','High','Low'])
        self.assertEqual(app.data()['followups'][0],dict(order,priority='High'))

    def test_followups(self):
        self.o['metadata']=dict(shop_order_label='#100',shop_order_id='1234')
        with closing(app.connect()) as db,db:
            db.execute("insert into stores values(1,'Synthetic')")
            for shop in (1,2):
                monitor.save(db,shop,self.o,'','shopify')
        app.change('settings',self.cfg)
        key='1/synthetic'
        app.change('action',dict(k=key,label='test',action='dismiss'))
        with TestClient(app.app,base_url='http://127.0.0.1:8765',headers={'X-Sentinel':'1'}) as browser:
            def post(**fields):
                return browser.post('/api/followup',json=fields).status_code
            def rows():
                return browser.get('/api/data').json()['followups']
            with patch('app.client'),patch('app.fetch',return_value={'address_to':{'email':'test@example.org'}}) as fetch:
                self.assertEqual(browser.post('/api/followup-email',json={'k':key}).json()['email'],'test@example.org')
                self.assertEqual(fetch.call_args.args[1],'shops/1/orders/synthetic.json')
                fetch.return_value={}
                self.assertEqual(browser.post('/api/followup-email',json={'k':key}).json()['email'],'')
            self.assertEqual(post(action='add',k='2/synthetic',reason='other store'),400)
            self.assertEqual(post(action='add',k=key,reason=' '),400)
            self.assertEqual(post(action='add',k=key,customer='Test',reason='Check delivery'),200)
            self.assertEqual(post(action='add',k=key,reason='Duplicate'),400)
            row,=rows()
            self.assertEqual((row['shopify'],row['shopify_id']),('#100','1234'))
            app.change('settings',dict(self.cfg,history=1))
            with closing(app.connect()) as db,db:
                monitor.save(db,1,self.o,'','shopify')
            app.init()
            self.assertEqual(rows(),[row])
            self.assertEqual(post(action='edit',k=key,added=row['added'],email='new@example.org',reason='Updated'),200)
            self.assertEqual(rows()[0]['reason'],'Updated')
            self.assertEqual(post(action='resolve',k=key,added=row['added']),200)
            self.assertEqual(rows(),[])
            with closing(app.connect()) as db:
                self.assertEqual(db.execute('select action from actions where k=?',(key,)).fetchone()[0],'dismiss')
                self.assertEqual(db.execute('select count(*) from orders where k=?',(key,)).fetchone()[0],1)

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


