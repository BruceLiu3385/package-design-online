import asyncio
import json
import time
import unittest
from unittest.mock import AsyncMock, patch
import test_studio
from app import preferences, store as s
from app.model_catalog import fetch_models
from app.studio import Studio

MODELS=[{'model':'gpt-6-astra','isDefault':True,'supportedReasoningEfforts':[{'reasoningEffort':'high'},{'reasoningEffort':'ultra'}]}, {'model':'new-model','supportedReasoningEfforts':[{'reasoningEffort':'medium'}]}]

class ModelTests(unittest.IsolatedAsyncioTestCase):
    async def test_pagination_hidden_dedup_and_runtime_order(self):
        rpc=AsyncMock()
        rpc.request.side_effect=[{'data':[MODELS[0],{'model':'secret','hidden':True}],'nextCursor':'page2'}, {'data':[MODELS[1],MODELS[0],{}]}]
        self.assertEqual(await fetch_models(rpc),MODELS)
        self.assertEqual(rpc.request.call_args.args[1]['cursor'],'page2')

    async def test_failed_page_never_publishes_partial_catalog(self):
        studio=Studio();studio.connected=True;studio.models=MODELS
        studio.rpc.request=AsyncMock(side_effect=[{'data':[{'model':'partial'}],'nextCursor':'p2'},RuntimeError('failed')])
        await studio.refresh_models(force=True)
        self.assertEqual(studio.models,MODELS)
        self.assertTrue(studio.status()['models_error'])
        self.assertIsNone(studio.status()['models_refreshed'])

    async def test_repeated_cursor_rejected(self):
        rpc=AsyncMock();rpc.request.return_value={'data':[], 'nextCursor':'same'}
        with self.assertRaisesRegex(RuntimeError,'分页'):await fetch_models(rpc)
        self.assertEqual(rpc.request.await_count,2)

    async def test_refresh_coalesces_and_manual_refresh_bypasses_cache(self):
        studio=Studio();studio.connected=True
        studio.rpc.request=AsyncMock(return_value={'data':MODELS})
        await asyncio.gather(*(studio.refresh_models(force=True) for _ in range(3)))
        studio.rpc.request.assert_awaited_once()
        studio.models_attempted=time.time()-10
        await studio.refresh_models()
        studio.rpc.request.assert_awaited_once()
        await studio.refresh_models(force=True)
        self.assertEqual(studio.rpc.request.await_count,2)
        self.assertEqual(studio.status()['default_model'],'gpt-6-astra')

    async def test_account_change_clears_old_catalog_even_on_failure(self):
        studio=Studio();studio.connected=True;studio.models=MODELS
        studio.accounts.observe_current=lambda:None
        async def request(method,*args,**kwargs):
            if method=='account/read':return {'account':{'type':'chatgpt'}}
            if method=='model/list':raise RuntimeError('not available')
            return {}
        studio.rpc.request=AsyncMock(side_effect=request)
        await studio.refresh()
        self.assertEqual(studio.models,[])
        self.assertIsNone(studio.status()['default_model'])

    async def test_inflight_old_catalog_cannot_cross_account_boundary(self):
        studio=Studio();studio.connected=True
        started=asyncio.Event();finish=asyncio.Event()
        async def request(*args,**kwargs):
            started.set();await finish.wait();return {'data':MODELS}
        studio.rpc.request=AsyncMock(side_effect=request)
        task=asyncio.create_task(studio.refresh_models(force=True));await started.wait()
        studio.models_generation+=1;studio.models=[];finish.set();await task
        self.assertEqual(studio.models,[])

    async def test_route_forwards_model_refresh(self):
        from app import main
        from types import SimpleNamespace
        request=SimpleNamespace(state=SimpleNamespace(user={'id':'owner','role':'admin','account_id':None}))
        with patch.object(main.studio,'refresh_models',new=AsyncMock()) as refresh,patch.object(main.studio,'refresh_limits',new=AsyncMock()),patch.object(main.user_runtimes,'get',new=AsyncMock(return_value=main.studio)):
            await main.status(request,refresh_models=True)
            refresh.assert_awaited_once_with(force=True)

class PreferenceModelsTests(unittest.TestCase):
    def setUp(self):
        s.init();self.uid=s.uid()
        s.execute('INSERT INTO users VALUES (?,?,?)',(self.uid,self.uid,'unused'))

    def test_legacy_aliases_retired_and_model_id_preserved(self):
        value={'model':'gpt-6-astra','effort':'high','model_labels':{'gpt-6-astra':'星耀'}}
        s.execute('INSERT INTO preferences VALUES (?,?)',(self.uid,json.dumps(value)))
        self.assertEqual(preferences.read(self.uid)['model_labels'],{})
        result=preferences.save(self.uid,value,MODELS)
        self.assertEqual(result['model_labels'],{})
        self.assertEqual(result['model'],'gpt-6-astra')

    def test_obsolete_hidden_and_unsupported_effort_rejected(self):
        for value in [{'model':'gpt-5.2'},{'model':'secret'},{'model':'new-model','effort':'high'},{'effort':'ultra'}]:
            with self.subTest(value=value),self.assertRaises(ValueError):
                preferences.save(self.uid,value,MODELS+[{'model':'secret','hidden':True}])
        result=preferences.save(self.uid,{'model':'new-model','effort':'medium'},MODELS)
        self.assertEqual(result['model'],'new-model')
