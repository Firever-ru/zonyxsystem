import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch, AsyncMock
import httpx
from sqlalchemy import select

os.environ.update(DATABASE_URL='sqlite+aiosqlite:///:memory:', ENVIRONMENT='test', DEMO_PAYMENTS='false',
                  CORE_API_SERVICE_KEY='local-in-memory-test-key', TELEGRAM_BOT_TOKEN='')
from app.database import async_session_maker, engine, init_db
from app.main import app
from app.models import BillingAccount, BillingStatus, User, Server, Order, OrderStatus, Ticket
from app.services import device_provisioning as dp
from app.services.xui_client import NewClientResult, XUIError
from app.services.billing import renew_from_balance
from app import scheduler
from web.main import app as website
from web.api_client import core_api as web_api
from bot.api_client import core_api as bot_api
from bot.handlers.support import submit


class Service(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        assert engine.url.database == ':memory:'
        await init_db()
        await init_db()
        self.addAsyncCleanup(engine.dispose)
        self.api = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://core',
                                    headers={'X-Service-Key': os.environ['CORE_API_SERVICE_KEY']})
        self.addAsyncCleanup(self.api.aclose)
        self.enterContext(patch.object(web_api, '_http', self.api))
        self.enterContext(patch.object(bot_api, '_http', self.api))
        self.user = await bot_api.get_or_create_user(123456)
        self.uid = self.user['id']
        self.node = AsyncMock()
        self.node.create_client.return_value = NewClientResult('u','e','vless://mock',{'email':'e'})
        self.enterContext(patch.object(dp,'XUIClient',return_value=self.node))
        async with async_session_maker.begin() as db:
            for name in ['DE','NL']:
                db.add(Server(name=name,api_base_url='https://example.invalid',username='test',
                              password_encrypted='test',inbound_id=1))

    async def test_support(self):
        owner = await bot_api.get_or_create_user(567890)
        async with async_session_maker.begin() as db:
            (await db.get(User,owner['id'])).is_admin=True
        owner = await web_api.get_user(owner['id'])
        self.assertTrue(owner['is_admin'])
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=website),base_url='https://test') as site:
            with patch('web.routers.dashboard.get_logged_in_user',return_value=self.user):
                self.assertEqual((await site.get('/dashboard')).status_code,200)
            with patch('web.routers.support.get_logged_in_user',return_value=self.user):
                self.assertEqual((await site.post('/support',data={'message':'example report'})).status_code,303)
                message = AsyncMock()
                message.text = 'bot report'
                await submit(message,AsyncMock(),self.user)
                self.assertIn('bot report',(await site.get('/support')).text)
            with patch('web.routers.admin.get_logged_in_user',return_value=owner):
                response = await site.get('/admin/support')
                for value in ['example report','bot report','123456','UTC']:
                    self.assertIn(value,response.text)
                self.assertEqual((await site.post('/admin/support/1', data={'status':'resolved'})).status_code,303)
            self.assertEqual((await web_api.tickets(self.uid,False,1))[1]['status'],'resolved')
            self.assertEqual(await web_api.tickets(owner['id'],False,1),[])

    async def test_renew(self):
        await web_api.set_plan(self.uid,1)
        self.node.create_client.assert_not_called()
        async with async_session_maker.begin() as db:
            b = await dp.account(db,self.uid)
            self.assertIsNone(b.next_billing_date)
            b.balance_rub=300
            self.assertTrue(await renew_from_balance(db,b))
            self.assertEqual(self.node.create_client.await_count,2)
            first=b.next_billing_date
            self.assertTrue(await renew_from_balance(db,b))
            self.assertEqual(b.next_billing_date,first+timedelta(days=30))
            self.node.update_client.side_effect=XUIError('offline')
            self.assertFalse(await renew_from_balance(db,b))
            self.assertEqual(b.balance_rub,100)
        token=(await web_api.shared(self.uid))['url'].split('/')[-1]
        body,headers=await web_api.get_device_subscription(token,'test-a')
        import base64
        self.assertEqual(len(base64.b64decode(body).splitlines()),2)
        self.assertEqual(base64.b64decode(headers['profile-title'].split(':')[1]),b'zonyxvpn')

    async def test_subscription_display(self):
        from bot.handlers.devices import profile_text
        await web_api.set_plan(self.uid, 1)
        link = '/sub/'
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=website), base_url='https://test') as site:
            with patch('web.routers.dashboard.get_logged_in_user', return_value=self.user):
                for status, available in [('Ожидает оплаты', False), ('Оплачено, идёт активация', False), ('Активно', True)]:
                    page = await site.get('/dashboard')
                    current = await bot_api.shared(self.uid)
                    text = profile_text(current, await bot_api.get_billing_account(self.uid))
                    for body in (page.text, text):
                        self.assertIn(status, body)
                        self.assertEqual(link in body, available)
                    if status == 'Ожидает оплаты':
                        async with async_session_maker.begin() as db:
                            db.add(Order(user_id=self.uid, amount=100, status=OrderStatus.PAID,
                                         purpose='subscription', activation_pending=True))
                    elif not available:
                        self.assertEqual(await scheduler.sync_accounts(), 0)

    async def test_paid(self):
        from app.config import settings
        self.enterContext(patch.object(settings, 'rollypay_enabled', True))
        await web_api.set_plan(self.uid,1)
        with patch('app.routers.webhooks.RollyPayClient.verify_webhook_signature',return_value=True):
            for kind in ('top_up','subscription'):
                async with async_session_maker.begin() as db:
                    o=Order(user_id=self.uid,amount=100,purpose=kind,provider_order_id=kind)
                    db.add(o)
                for _ in range(2):
                    response=await self.api.post('/webhooks/rollypay',headers={'X-Signature':'test','X-Timestamp':'test'},
                        json=dict(order_id=o.id,payment_id=kind,amount='100.00',event_type='payment.paid',status='paid'))
                    self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(await scheduler.sync_accounts(),0)
        self.assertEqual(await scheduler.sync_accounts(),0)
        async with async_session_maker() as db:
            b=await dp.account(db,self.uid)
            self.assertEqual(b.balance_rub,100)
            self.assertEqual((b.next_billing_date-datetime.utcnow()).days,29)

    async def test_overdue(self):
        async with async_session_maker.begin() as db:
            b=await dp.account(db,self.uid)
            b.next_billing_date=datetime.utcnow()-timedelta(days=4)
        self.assertEqual(await scheduler.sync_accounts(),0)
        self.assertEqual((await web_api.get_billing_account(self.uid))['status'],'overdue')

    async def test_retry(self):
        await web_api.set_plan(self.uid,1)
        async with async_session_maker.begin() as db:
            db.add(Order(user_id=self.uid, amount=100, purpose='subscription', status=OrderStatus.PAID,
                         activation_pending=True))
        self.node.create_client.side_effect=XUIError('offline')
        self.assertEqual(await scheduler.sync_accounts(),0)
        async with async_session_maker() as db:
            self.assertTrue((await db.scalar(select(Order))).activation_pending)
            self.assertIsNone((await dp.account(db,self.uid)).next_billing_date)
        self.node.create_client.side_effect=None
        self.assertEqual(await scheduler.sync_accounts(),0)
        async with async_session_maker() as db:
            self.assertFalse((await db.scalar(select(Order))).activation_pending)
            b = await dp.account(db,self.uid)
            self.assertIsNotNone(b.next_billing_date)
            self.assertEqual(b.balance_rub,0)

    async def test_auto_and_notice(self):
        await web_api.set_plan(self.uid,1)
        async with async_session_maker.begin() as db:
            b=await dp.account(db,self.uid)
            b.next_billing_date=datetime.utcnow()+timedelta(hours=47)
            b.auto_renew=True
        await scheduler.check_low_balances()
        await scheduler.check_low_balances()
        notes=await web_api.list_notifications(self.uid)
        self.assertEqual(len(notes),1)
        self.assertIn(' 2 ',notes[0]['message'])
        await web_api.read_notice(self.uid,notes[0]['id'])
        async with async_session_maker.begin() as db:
            b=await dp.account(db,self.uid)
            b.balance_rub=200
            b.next_billing_date=datetime.utcnow()-timedelta(minutes=2)
        for _ in range(2):
            self.assertEqual(await scheduler.sync_accounts(),0)
        self.assertEqual((await web_api.get_billing_account(self.uid))['balance_rub'],100)

    async def test_shared_happ(self):
        import base64
        from app.config import settings
        self.enterContext(patch.object(settings, 'subscription_base_url', 'https://sub.example:2096'))
        self.assertEqual(await web_api.set_plan(self.uid,2), {'ok': True})
        async with async_session_maker.begin() as db:
            b = await dp.account(db,self.uid)
            self.assertEqual(b.monthly_price,180)
            b.balance_rub=180
            self.assertTrue(await renew_from_balance(db,b))
        url=(await web_api.shared(self.uid))['url']
        self.assertRegex(url,r'^https://sub.example:2096/sub/[A-Za-z0-9_-]{32}$')
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=website)) as site:
            async def fetch(id):
                return await site.get(url, headers={'X-HWID':id, 'X-Device-Model':id})
            self.assertEqual((await site.get(url)).status_code,400)
            for name in ['phone','phone','laptop']:
                response=await fetch(name)
                self.assertEqual(response.status_code,200)
                self.assertEqual(response.headers['profile-update-interval'],'12')
                self.assertEqual(len(base64.b64decode(response.text).splitlines()),2)
            self.assertEqual((await fetch('tablet')).status_code,403)
            self.assertEqual((await fetch('phone')).status_code,403)
            self.assertEqual(self.node.update_client.await_count,4)
            self.assertTrue(all(not c.args[0]['enable'] for c in self.node.update_client.await_args_list))
            await scheduler.sync_accounts()
            profile=await web_api.shared(self.uid)
            self.assertTrue(profile['blocked'])
            self.assertEqual(len(profile['devices']),3)
            await web_api.unlink(self.uid,profile['devices'][0]['id'])
            self.assertEqual((await fetch('phone')).status_code,403)
            self.assertEqual((await fetch('tablet')).status_code,200)
            self.assertEqual((await fetch('laptop')).status_code,200)
            await web_api.reset_profile(self.uid)
            self.assertEqual((await fetch('laptop')).status_code,404)
            self.assertNotEqual((await web_api.shared(self.uid))['url'],url)

    async def test_demo(self):
        from app.config import settings
        from web.api_client import CoreAPIError
        self.enterContext(patch.object(settings,'environment','demo'))
        self.enterContext(patch.object(settings,'demo_payments',True))
        self.enterContext(patch.object(settings,'demo_telegram_ids','123456'))
        gateway=self.enterContext(patch('app.services.rollypay_client.RollyPayClient.create_payment'))
        await web_api.set_plan(self.uid,1)
        await bot_api.create_top_up(self.uid,100,'https://test','https://test')
        order=await web_api.create_order(self.uid,'https://test','https://test')
        self.assertEqual(order['provider'],'demo')
        await scheduler.sync_accounts()
        self.assertTrue((await web_api.shared(self.uid))['url'])
        self.assertEqual((await web_api.get_billing_account(self.uid))['balance_rub'],100)
        other=await bot_api.get_or_create_user(321)
        with self.assertRaises(CoreAPIError):
            await web_api.set_plan(other['id'], 1)
        with self.assertRaises(CoreAPIError):
            await web_api.create_top_up(other['id'],100,'https://test','https://test')
        gateway.assert_not_called()

    async def test_payments_disabled_and_manual_credit(self):
        from app.config import settings
        from app.services.payments import checkout_available
        self.enterContext(patch.object(settings, 'demo_payments', False))
        from web.api_client import CoreAPIError
        from app.models import BalanceTransaction
        await web_api.set_plan(self.uid, 1)
        self.enterContext(patch.object(settings, 'rollypay_enabled', False))
        self.assertFalse(checkout_available(self.user))
        with self.assertRaises(CoreAPIError):
            await web_api.create_top_up(self.uid, 100, 'https://test', 'https://test')
        with self.assertRaises(CoreAPIError):
            await web_api.create_order(self.uid, 'https://test', 'https://test')
        owner = await bot_api.get_or_create_user(654321)
        async with async_session_maker.begin() as db:
            (await db.get(User, owner['id'])).is_admin = True
        payload = {'admin_user_id': owner['id'], 'amount': 180, 'note': 'Перевод 987654',
                   'operation_id': 'a' * 32}
        form_operation = 'b' * 32
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=website),base_url='https://test') as site:
            with patch('web.routers.admin._require_admin', new=AsyncMock(return_value=(owner, None))):
                first = await site.post(f'/admin/users/{self.uid}/manual-payment',
                    data={'amount':'180','note':'Перевод 987655','operation_id':form_operation}, follow_redirects=True)
                self.assertIn('Оплата записана и зачислена', first.text)
                second = await site.post(f'/admin/users/{self.uid}/manual-payment',
                    data={'amount':'180','note':'Перевод 987655','operation_id':form_operation}, follow_redirects=True)
                self.assertIn('Оплата записана и зачислена', second.text)
        first = await self.api.post(f"/admin/users/{self.uid}/manual-payment", json=payload)
        second = await self.api.post(f"/admin/users/{self.uid}/manual-payment", json=payload)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.status_code, 200, second.text)
        self.assertTrue(second.json()['already_processed'])
        async with async_session_maker() as db:
            self.assertEqual((await dp.account(db,self.uid)).balance_rub, 360)
            self.assertEqual(await db.scalar(select(BalanceTransaction.external_key).where(
                BalanceTransaction.external_key == 'manual-payment:' + 'a' * 32,
                BalanceTransaction.user_id == self.uid)), 'manual-payment:' + 'a' * 32)
        self.assertTrue(await web_api.renew(self.uid))
        self.assertEqual((await web_api.get_billing_account(self.uid))['balance_rub'], 260)

    async def test_provider_sandbox_restrictions_and_markers(self):
        from app.config import settings
        from app.services.payments import checkout_available
        self.enterContext(patch.object(settings, 'demo_payments', False))
        self.enterContext(patch.object(settings, 'rollypay_enabled', True))
        self.enterContext(patch.object(settings, 'rollypay_test_mode', True))
        self.enterContext(patch.object(settings, 'rollypay_test_telegram_ids', '123456'))
        self.assertTrue(checkout_available(self.user))
        owner = await bot_api.get_or_create_user(999321)
        self.assertFalse(checkout_available(owner))
        await web_api.set_plan(self.uid, 1)
        with patch('app.routers.orders.RollyPayClient.create_payment',
                   new=AsyncMock(return_value={'payment_url':'https://pay.test','provider_order_id':'sandbox-order'})) as create:
            order = await web_api.create_order(self.uid,'https://test/success','https://test/fail')
            async with async_session_maker() as db:
                stored_order = await db.get(Order, order['id'])
                self.assertTrue(stored_order.provider_test)
            self.assertEqual(create.await_args.kwargs['order_id'], order['id'])
