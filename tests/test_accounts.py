import asyncio,base64,json,os,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch

from app.accounts import AccountManager,identity,limits_summary,private_write


def fake_auth(account='first', session=None):
    data={'email':'account@example.test','https://api.openai.com/auth':{'chatgpt_account_id':account,'chatgpt_plan_type':'pro'}}
    token='fake.'+base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip('=')+'.test'
    return json.dumps({'auth_mode':'chatgpt','tokens':{'id_token':token,'access_token':'TEST-ACCESS-'+account,'refresh_token':session or 'TEST-REFRESH-'+account,'account_id':account}}).encode()


class AccountTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='account-tests-');root=Path(self.temp.name)
        self.active=root/'active';private_write(self.active/'auth.json',fake_auth())
        self.studio=SimpleNamespace(start_lock=asyncio.Lock(),operation_lock=asyncio.Lock(),active={},resumed={'thread-unchanged'},
            rpc=SimpleNamespace(start=AsyncMock(),stop=AsyncMock()),connected=True,error=None,account={'plan':'pro','logged_in':True},
            limits={'rateLimits':{'primary':{'usedPercent':15,'windowDurationMins':10080}}})
        self.studio.operations_busy=lambda:self.studio.operation_lock.locked()
        self.manager=AccountManager(self.studio,root/'vault',self.active);self.manager.bootstrap()
        self.first=self.manager.state['active']
        other=root/'other.json';other.write_bytes(fake_auth('second'));self.second=self.manager.import_file(other,'My second account')['id']
        async def refresh():
            self.studio.account={'plan':'pro','logged_in':True}
            self.studio.limits={'rateLimits':{'primary':{'usedPercent':20,'windowDurationMins':10080}}}
            self.manager.observe_current()
        self.studio.refresh=refresh;self.studio.refresh_limits=refresh

    async def asyncTearDown(self):
        await self.manager.stop();self.temp.cleanup()

    async def test_public_metadata_never_contains_credentials_or_private_paths(self):
        value=json.dumps(self.manager.public())
        for secret in ('TEST-ACCESS','TEST-REFRESH','account@example.test',str(self.active),'identity','session'):
            self.assertNotIn(secret,value)
        self.assertIn('ac***@example.test',value)
        self.assertIsNone(limits_summary({})['available'])
        self.assertEqual(limits_summary({'rateLimits':{'primary':{'usedPercent':100}}})['available'],False)

    async def test_switch_preserves_runtime_home_and_clears_resume_cache(self):
        self.manager.probe=AsyncMock()
        result=await self.manager.switch(self.second)
        self.assertEqual(result['active_id'],self.second)
        self.assertEqual(identity((self.active/'auth.json').read_bytes())['identity'],identity(fake_auth('second'))['identity'])
        self.assertEqual(self.studio.resumed,set())
        self.assertEqual(self.manager.record(self.first)['status'],'unknown')
        restarted=AccountManager(self.studio,self.manager.root,self.active);restarted.bootstrap()
        self.assertEqual(restarted.state['active'],self.second)
        self.assertEqual(len(restarted.state['accounts']),2)

    async def test_busy_rejects_before_any_credential_change(self):
        self.manager.probe=AsyncMock();self.studio.active={'project':'turn'}
        with self.assertRaisesRegex(ValueError,'当前设计'):
            await self.manager.switch(self.second)
        self.manager.probe.assert_not_awaited();self.studio.rpc.stop.assert_not_awaited()
        self.assertEqual((self.active/'auth.json').read_bytes(),fake_auth())
        self.studio.active={}
        async with self.studio.operation_lock:
            with self.assertRaises(ValueError):await self.manager.switch(self.second)

    async def test_failed_candidate_leaves_current_running(self):
        self.manager.probe=AsyncMock(side_effect=ValueError('invalid account'))
        with self.assertRaises(ValueError):await self.manager.switch(self.second)
        self.studio.rpc.stop.assert_not_awaited();self.assertEqual(self.manager.state['active'],self.first)

    async def test_failed_restart_rolls_back_auth_and_active_profile(self):
        self.manager.probe=AsyncMock();self.studio.rpc.start=AsyncMock(side_effect=[RuntimeError('unavailable'),None])
        with self.assertRaisesRegex(ValueError,'恢复原账号'):
            await self.manager.switch(self.second)
        self.assertEqual(self.manager.state['active'],self.first)
        self.assertEqual((self.active/'auth.json').read_bytes(),fake_auth())
        self.assertTrue(self.studio.connected)

    async def test_official_device_login_completion_and_cancellation(self):
        created=[]
        class LoginRPC:
            def __init__(inner,message,exit,home=None):inner.home=Path(home);inner.message=message;inner.stopped=False;created.append(inner)
            async def start(inner):pass
            async def stop(inner):inner.stopped=True
            async def request(inner,method,params=None,**kwargs):
                if method=='account/login/start':return {'verificationUrl':'https://auth.openai.com/codex/device','userCode':'TEST-1234','loginId':'login-test'}
                return {}
        with patch('app.accounts.CodexRPC',LoginRPC):
            result=await self.manager.start_login('Official login')
            self.assertEqual(result['status'],'pending');self.assertNotIn('rpc',result)
            self.assertEqual((await self.manager.start_login('Duplicate'))['user_code'],'TEST-1234')
            self.assertEqual(len(created),1)
            await self.manager.cancel_login();self.assertTrue(created[0].stopped)
            self.assertNotIn('user_code',self.manager.login_public())
            await self.manager.start_login('Current account')
            private_write(created[-1].home/'auth.json',fake_auth('third'))
            self.manager.probe=AsyncMock()
            await self.manager.finish_login(self.manager.login,True)
            self.assertEqual(self.manager.login_public()['status'],'completed')
            self.assertEqual(len(self.manager.state['accounts']),3)
            self.assertEqual(self.manager.state['active'],self.first)
            self.assertNotIn('user_code',self.manager.login_public())

    async def test_nonofficial_verification_url_is_not_exposed(self):
        class BadRPC:
            def __init__(self,*a,**kw):pass
            async def start(self):pass
            async def stop(self):pass
            async def request(self,*a,**kw):return {'verificationUrl':'https://example.test/phishing','userCode':'TEST-1234','loginId':'x'}
        with patch('app.accounts.CodexRPC',BadRPC):
            with self.assertRaises(ValueError):await self.manager.start_login('test')
        self.assertNotIn('verification_url',self.manager.login_public())


class AccountRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app.main import app,studio
        from app import store as s
        from fastapi.testclient import TestClient
        cls.env=patch.dict(os.environ,{'STUDIO_ADMIN_USERNAME':'account-admin'});cls.env.start()
        cls.start=patch.object(studio,'start',new=AsyncMock());cls.stop=patch.object(studio,'stop',new=AsyncMock());cls.start.start();cls.stop.start()
        cls.client=TestClient(app);cls.client.__enter__();cls.headers={'X-Studio-Request':'1'}
        s.execute('INSERT INTO users VALUES (?,?,?)',('account-admin','account-admin',s.password_hash('test-password')))
        s.execute('INSERT INTO users VALUES (?,?,?)',('account-guest','account-guest',s.password_hash('test-password')))
    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None,None,None);cls.start.stop();cls.stop.stop();cls.env.stop()
    def test_admin_access_and_csrf(self):
        from app.main import studio
        self.assertEqual(self.client.get('/api/chatgpt/accounts').status_code,401)
        self.client.post('/api/login',json={'username':'account-guest','password':'test-password'},headers=self.headers).raise_for_status()
        self.assertEqual(self.client.get('/api/chatgpt/accounts').status_code,403)
        self.assertEqual(self.client.post('/api/chatgpt/accounts/login',json={'label':'x'},headers=self.headers).status_code,403)
        self.client.post('/api/login',json={'username':'account-admin','password':'test-password'},headers=self.headers).raise_for_status()
        self.assertEqual(self.client.get('/api/chatgpt/accounts').status_code,200)
        self.assertEqual(self.client.post('/api/chatgpt/accounts/login',json={'label':'x'}).status_code,403)
        with patch.object(studio.accounts,'start_login',new=AsyncMock(return_value={'status':'pending','user_code':'TEST-1234'})):
            self.assertEqual(self.client.post('/api/chatgpt/accounts/login',json={'label':'x'},headers=self.headers).json()['status'],'pending')
