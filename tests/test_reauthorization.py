import json,secrets,time,unittest
from unittest.mock import AsyncMock,patch
from app.accounts import private_write
import test_accounts as account_tests
from test_accounts import fake_auth

class ReauthorizationTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=account_tests.AccountTests.asyncSetUp
    asyncTearDown=account_tests.AccountTests.asyncTearDown
    async def candidate(self,identity_name='second',target=None):
        aid=target or self.second;stage=secrets.token_hex(16)
        private_write(self.manager.home(stage)/'auth.json',fake_auth(identity_name,'NEW-REFRESH'))
        rpc=type('RPC',(),{})();rpc.stop=AsyncMock();rpc.request=AsyncMock(side_effect=[{'account':{'type':'chatgpt','planType':'pro'}},{'rateLimits':{'primary':{'usedPercent':10,'windowDurationMins':10080}}}])
        state={'status':'pending','profile_id':stage,'target_account_id':aid,'label':'Second','rpc':rpc,'user_code':'TEST-CODE','verification_url':'https://auth.openai.com/codex/device','expires_at':time.time()+900}
        self.manager.login=state;return state
    async def test_same_identity_reuses_record_preserves_label_and_calls_runtime_reset(self):
        label=self.manager.record(self.second)['label'];state=await self.candidate();callback=AsyncMock();self.manager.on_reauthorized=callback
        await self.manager.finish_login(state,True)
        self.assertEqual(state['status'],'completed');self.assertEqual(state['account_id'],self.second)
        self.assertEqual(len(self.manager.state['accounts']),2);self.assertEqual(self.manager.record(self.second)['label'],label)
        self.assertEqual((self.manager.home(self.second)/'auth.json').read_bytes(),fake_auth('second','NEW-REFRESH'))
        self.assertFalse((self.manager.home(state['profile_id'])/'auth.json').exists());self.assertNotIn('user_code',self.manager.login_public())
        callback.assert_awaited_once_with(self.second)
    async def test_wrong_identity_is_rejected_without_changing_credentials_or_registry(self):
        old=(self.manager.home(self.second)/'auth.json').read_bytes();state=await self.candidate('different')
        await self.manager.finish_login(state,True)
        self.assertEqual(state['status'],'failed');self.assertIn('与原账号不同',state['error'])
        self.assertEqual((self.manager.home(self.second)/'auth.json').read_bytes(),old);self.assertEqual(len(self.manager.state['accounts']),2)
    async def test_verification_error_preserves_original_and_cancel_cleans_candidate(self):
        old=(self.manager.home(self.second)/'auth.json').read_bytes();state=await self.candidate();state['rpc'].request=AsyncMock(side_effect=RuntimeError('offline'))
        await self.manager.finish_login(state,True);self.assertEqual(state['status'],'failed');self.assertEqual((self.manager.home(self.second)/'auth.json').read_bytes(),old)
        state=await self.candidate();self.assertTrue(self.manager.reauthorizing(self.second));await self.manager.cancel_login()
        self.assertFalse(self.manager.reauthorizing(self.second));self.assertFalse((self.manager.home(state['profile_id'])/'auth.json').exists())
    async def test_primary_update_restarts_authority_and_preserves_current_id(self):
        state=await self.candidate('first',self.first);await self.manager.finish_login(state,True)
        self.assertEqual(state['status'],'completed');self.assertEqual(self.manager.state['active'],self.first)
        self.assertEqual((self.active/'auth.json').read_bytes(),fake_auth('first','NEW-REFRESH'))
    async def test_different_pending_authorization_cannot_reuse_wrong_device_code(self):
        state=await self.candidate()
        with self.assertRaisesRegex(ValueError,'其他授权'):await self.manager.start_login('Other',self.first)
        self.assertEqual(self.manager.login,state)
