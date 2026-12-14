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

    def setUp(self):
        from app.main import studio
        self.client.cookies.clear()
        self.snapshot={'enabled':True,'active_id':'a'*32,'accounts':[
            {'id':'a'*32,'label':'First account','email_masked':'aa***@example.test','active':True},
            {'id':'b'*32,'label':'Second account','email_masked':'bb***@example.test','active':False}],
            'login':{'status':'pending','user_code':'ADMIN-ONLY','verification_url':'https://auth.openai.com/codex/device'}}
        self.public=patch.object(studio.accounts,'public',return_value=self.snapshot);self.public.start();self.addCleanup(self.public.stop)
        self.active=patch.object(studio,'active',{});self.active.start();self.addCleanup(self.active.stop)

    def login(self, username='account-guest'):
        from app import users,store as s
        users.settings(username);s.execute('UPDATE user_settings SET account_id=? WHERE user_id=?',('a'*32,username))
        self.client.post('/api/login',json={'username':username,'password':'test-password'},headers=self.headers).raise_for_status()

    def assert_ordinary_view(self, response):
        response.raise_for_status();value=response.json()
        self.assertFalse(value['can_manage']);self.assertNotIn('login',value)
        self.assertNotIn('ADMIN-ONLY',response.text);self.assertNotIn('verification_url',response.text)
        self.assertEqual(len(value['accounts']),1)
        self.assertEqual(value['accounts'][0]['id'],'a'*32)
        return value

    def test_authentication_required(self):
        self.assertEqual(self.client.get('/api/chatgpt/accounts').status_code,401)
        self.assertEqual(self.client.post('/api/chatgpt/accounts/'+'b'*32+'/switch',headers=self.headers).status_code,401)
        self.assertEqual(self.client.post('/api/chatgpt/accounts/refresh',headers=self.headers).status_code,401)

    def test_ordinary_user_only_sees_assigned_account_and_cannot_switch(self):
        from app.main import studio
        self.login()
        self.assert_ordinary_view(self.client.get('/api/chatgpt/accounts'))
        with patch.object(studio,'refresh_limits',new=AsyncMock()) as refresh:
            self.assert_ordinary_view(self.client.post('/api/chatgpt/accounts/refresh',headers=self.headers))
            refresh.assert_awaited_once_with(force=True)
        switched={**self.snapshot,'active_id':'b'*32}
        with patch.object(studio.accounts,'switch',new=AsyncMock(return_value=switched)) as switch:
            self.assertEqual(self.client.post('/api/chatgpt/accounts/'+'b'*32+'/switch',headers=self.headers).status_code,403)
            switch.assert_not_awaited()
        # Response filtering must not remove the administrator's pending login.
        self.assertEqual(self.snapshot['login']['user_code'],'ADMIN-ONLY')

    def test_ordinary_user_cannot_manage_authorization_or_labels(self):
        from app.main import studio
        self.login()
        with patch.object(studio.accounts,'start_login',new=AsyncMock()) as start, patch.object(studio.accounts,'cancel_login',new=AsyncMock()) as cancel, patch.object(studio.accounts,'save') as save:
            for method,path,body in [('GET','/login',None),('POST','/login',{'label':'x'}),('DELETE','/login',None),('PUT','/'+'a'*32,{'label':'changed'})]:
                with self.subTest(method=method,path=path):
                    self.assertEqual(self.client.request(method,'/api/chatgpt/accounts'+path,json=body,headers=self.headers).status_code,403)
            start.assert_not_awaited();cancel.assert_not_awaited();save.assert_not_called()

    def test_admin_keeps_authorization_access(self):
        from app.main import studio
        self.login('account-admin')
        value=self.client.get('/api/chatgpt/accounts').json()
        self.assertTrue(value['can_manage']);self.assertEqual(value['login']['user_code'],'ADMIN-ONLY')
        self.assertEqual(self.client.post('/api/chatgpt/accounts/login',json={'label':'x'}).status_code,403)
        with patch.object(studio.accounts,'start_login',new=AsyncMock(return_value={'status':'pending','user_code':'TEST-1234'})):
            self.assertEqual(self.client.post('/api/chatgpt/accounts/login',json={'label':'x'},headers=self.headers).json()['status'],'pending')

    def test_switch_and_refresh_still_require_csrf_checks(self):
        from app.main import studio
        self.login()
        with patch.object(studio.accounts,'switch',new=AsyncMock()) as switch, patch.object(studio.accounts,'refresh_all',new=AsyncMock()) as refresh:
            for path in ('/'+'b'*32+'/switch','/refresh'):
                self.assertEqual(self.client.post('/api/chatgpt/accounts'+path).status_code,403)
                self.assertEqual(self.client.post('/api/chatgpt/accounts'+path,headers={**self.headers,'Origin':'https://other.example'}).status_code,403)
            switch.assert_not_awaited();refresh.assert_not_awaited()

    def test_another_users_design_blocks_ordinary_switch_before_runtime_change(self):
        from app.main import studio
        self.login()
        with patch.object(studio,'active',{'another-users-project':'active-turn'}), patch.object(studio.accounts,'enabled',True), patch.object(studio.accounts,'state',{'active':'a'*32,'accounts':[{'id':'b'*32}]}), patch.object(studio.accounts,'probe',new=AsyncMock()) as probe, patch.object(studio.rpc,'stop',new=AsyncMock()) as stop:
            value=self.assert_ordinary_view(self.client.get('/api/chatgpt/accounts'))
            self.assertFalse(value['switch_blocked'])
            response=self.client.post('/api/chatgpt/accounts/'+'b'*32+'/switch',headers=self.headers)
            self.assertEqual(response.status_code,403)
            probe.assert_not_awaited();stop.assert_not_awaited()

    def test_export_blocks_switch_even_without_active_design(self):
        from app.main import studio
        from app.main import user_runtimes
        self.login()
        with patch.object(user_runtimes,'user_busy',return_value=True), patch.object(studio.accounts,'enabled',True), patch.object(studio.accounts,'state',{'active':'a'*32,'accounts':[{'id':'b'*32}]}), patch.object(studio.accounts,'probe',new=AsyncMock()) as probe:
            self.assertTrue(self.client.get('/api/chatgpt/accounts').json()['switch_blocked'])
            self.assertEqual(self.client.post('/api/chatgpt/accounts/'+'b'*32+'/switch',headers=self.headers).status_code,403)
            probe.assert_not_awaited()

    def test_admin_route_targets_existing_record_and_ordinary_user_is_denied(self):
        from app.main import studio
        self.login()
        self.assertEqual(self.client.post('/api/chatgpt/accounts/'+'a'*32+'/reauthorize',headers=self.headers).status_code,403)
        self.login('account-admin')
        with patch.object(studio.accounts,'record',return_value={'id':'a'*32,'label':'First account'}),patch.object(studio.accounts,'start_login',new=AsyncMock(return_value={'status':'pending','target_account_id':'a'*32})) as start:
            result=self.client.post('/api/chatgpt/accounts/'+'a'*32+'/reauthorize',headers=self.headers)
            self.assertEqual(result.status_code,200,result.text);start.assert_awaited_once_with('First account',target_account_id='a'*32)
    def test_busy_assigned_user_blocks_reauthorization_before_login(self):
        from app.main import studio,user_runtimes
        self.login('account-admin')
        with patch.object(studio.accounts,'record',return_value={'id':'a'*32,'label':'First'}),patch.object(user_runtimes,'user_busy',return_value=True),patch.object(studio.accounts,'start_login',new=AsyncMock()) as start:
            self.assertEqual(self.client.post('/api/chatgpt/accounts/'+'a'*32+'/reauthorize',headers=self.headers).status_code,409);start.assert_not_awaited()
