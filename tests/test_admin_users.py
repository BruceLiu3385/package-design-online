import asyncio,hashlib,json,tempfile,time,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch
import test_studio
from app import store as s,users,images
from app.main import studio,user_runtimes
from app.studio import Studio
from app.user_runtime import UserRuntimePool,ManagedRPC

class AdminAPITests(unittest.TestCase):
    setUpClass=classmethod(test_studio.APITests.setUpClass.__func__)
    tearDownClass=classmethod(test_studio.APITests.tearDownClass.__func__)
    def setUp(self):
        users.settings('owner');s.execute("UPDATE user_settings SET role='admin',enabled=1 WHERE user_id='owner'")
        self.client.post('/api/login',json={'username':'owner','password':'test-password-123'},headers=self.headers)
    def tearDown(self):s.execute("UPDATE user_settings SET role='user' WHERE user_id='owner'")
    def test_create_user_assign_reset_disable_and_no_secret_in_catalog_or_audit(self):
        aid='a'*32
        with patch.object(studio.accounts,'record',return_value={'id':aid}):
            result=self.client.post('/api/admin/users',json={'username':'new_'+s.uid()[:8],'account_id':aid},headers=self.headers)
        self.assertEqual(result.status_code,200,result.text);body=result.json();uid=body['user']['id'];password=body['initial_password']
        self.assertGreaterEqual(len(password),12)
        self.assertTrue(s.password_matches(password,s.query('SELECT password_hash FROM users WHERE id=?',(uid,),one=True)['password_hash']))
        overview=self.client.get('/api/admin/overview').json();self.assertNotIn(password,json.dumps(overview));self.assertNotIn('password_hash',json.dumps(overview))
        token='test-session-'+uid;s.execute('INSERT INTO sessions VALUES (?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),uid,time.time()+100))
        self.assertEqual(self.client.patch('/api/admin/users/'+uid,json={'enabled':False},headers=self.headers).status_code,200)
        self.assertFalse(s.query('SELECT token FROM sessions WHERE user_id=?',(uid,)))
        self.assertEqual(self.client.patch('/api/admin/users/'+uid,json={'enabled':True},headers=self.headers).status_code,200)
        reset=self.client.post('/api/admin/users/'+uid+'/reset-password',headers=self.headers).json()
        self.assertNotEqual(reset['initial_password'],password)
        self.assertNotIn(password,json.dumps(s.query('SELECT * FROM admin_audit')))
        self.assertNotIn(reset['initial_password'],json.dumps(s.query('SELECT * FROM admin_audit')))
    def test_history_is_paginated_cross_owner_read_only_and_normal_routes_stay_scoped(self):
        pid=self.client.post('/api/images',json={'title':'唯一历史-'+s.uid()},headers=self.headers).json()['id']
        s.execute('UPDATE projects SET user_id=? WHERE id=?',('other',pid));s.message(pid,'msg','user','使用者的完整历史')
        s.path(pid,'source/record.txt').write_text('stored report',encoding='utf8')
        result=self.client.get('/api/admin/history',params={'user_id':'other','kind':'image','q':'唯一历史','limit':1}).json()
        self.assertEqual(result['total'],1);self.assertEqual(result['items'][0]['id'],pid)
        snap=self.client.get('/api/admin/history/'+pid).json();self.assertTrue(snap['read_only']);self.assertEqual(snap['messages'][0]['text'],'使用者的完整历史')
        self.assertEqual(self.client.get('/api/images/'+pid).status_code,404)
        self.assertEqual(self.client.get('/api/admin/history/'+pid+'/file/source/record.txt').content,b'stored report')
        self.assertEqual(self.client.post('/api/admin/history/'+pid,headers=self.headers).status_code,405)
        self.assertEqual(self.client.get('/api/admin/history/'+pid+'/file/AGENTS.md').status_code,404)
        self.client.post('/api/login',json={'username':'other','password':'other-password-123'},headers=self.headers)
        self.assertEqual(self.client.get('/api/admin/overview').status_code,403)
        self.assertEqual(self.client.get('/api/admin/history/'+pid).status_code,403)
        self.assertEqual(self.client.post('/api/chatgpt/accounts/'+'a'*32+'/switch',headers=self.headers).status_code,403)
    def test_busy_assignment_is_rejected_and_admin_cannot_be_disabled(self):
        self.assertEqual(self.client.patch('/api/admin/users/owner',json={'enabled':False},headers=self.headers).status_code,400)
        with patch.object(user_runtimes,'user_busy',return_value=True):
            self.assertEqual(self.client.patch('/api/admin/users/other',json={'account_id':None},headers=self.headers).status_code,409)

class RuntimeIsolationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        s.init();self.uid=s.uid();s.execute('INSERT INTO users VALUES (?,?,?)',(self.uid,'u'+self.uid[:8],'unused'));users.settings(self.uid)
        self.pid=images.create(self.uid,'私有图片')['id']
    async def test_changed_assignment_fails_before_runtime_request(self):
        s.execute('UPDATE user_settings SET account_id=? WHERE user_id=?',('b'*32,self.uid))
        runtime=Studio();runtime.user_id=self.uid;runtime.assignment='a'*32;runtime.rpc.request=AsyncMock()
        with self.assertRaisesRegex(ValueError,'分配已更新'):await runtime.send(self.pid,'draw','model','high',[])
        runtime.rpc.request.assert_not_awaited()
    async def test_user_runtime_disconnect_does_not_interrupt_other_users(self):
        other=s.uid();s.execute('INSERT INTO users VALUES (?,?,?)',(other,'v'+other[:8],'unused'));pid=images.create(other,'其他')['id']
        runtime=Studio();runtime.user_id=self.uid;runtime.active={self.pid:'turn1',pid:'turn2'}
        await runtime.on_exit();self.assertIn(pid,runtime.active);self.assertNotIn(self.pid,runtime.active)
    async def test_import_copies_only_owned_rollout_and_no_auth_file(self):
        thread=s.uid();s.execute('UPDATE projects SET thread_id=? WHERE id=?',(thread,self.pid))
        with tempfile.TemporaryDirectory() as directory:
            legacy=Path(directory)/'legacy';home=Path(directory)/'user';(legacy/'sessions/2026').mkdir(parents=True);home.mkdir()
            (legacy/'auth.json').write_text('must not copy')
            source=legacy/'sessions/2026'/('rollout-'+thread+'.jsonl');source.write_text(json.dumps({'type':'session_meta','payload':{'id':thread}})+'\n')
            foreign=legacy/'sessions/2026'/('rollout-'+s.uid()+'.jsonl');foreign.write_text('foreign history')
            pool=UserRuntimePool(SimpleNamespace(accounts=SimpleNamespace(active_home=legacy)));runtime=Studio()
            pool.import_history(self.uid,home,runtime)
            self.assertEqual(len(list(home.rglob('*.jsonl'))),1);self.assertFalse((home/'auth.json').exists());self.assertIn(thread,runtime.resume_paths)
    async def test_external_refresh_rejects_new_assignment_and_hides_tokens_in_error(self):
        runtime=Studio();provider=SimpleNamespace(master=SimpleNamespace(accounts=SimpleNamespace(access_tokens=AsyncMock())))
        rpc=ManagedRPC(runtime,provider,self.uid,'a'*32,Path('unused'));rpc.send=AsyncMock()
        await rpc.receive({'method':'account/chatgptAuthTokens/refresh','id':1,'params':{'previousAccountId':'old'}})
        provider.master.accounts.access_tokens.assert_not_awaited();self.assertIn('error',rpc.send.call_args.args[0])
