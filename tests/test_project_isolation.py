import json
import unittest
from unittest.mock import AsyncMock, patch

import test_studio
from app import packaging, store as s
from app.rpc import CodexRPC, PROJECT_CONTEXT_CONFIG
import test_parallel


class ProjectIsolationTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = test_studio.ProtocolTests.asyncSetUp
    second_project = test_parallel.ParallelTests.second_project

    async def test_new_project_excludes_other_product_history_and_attachments(self):
        second = await self.second_project()
        s.path(self.pid, 'source/brief.txt').write_text('PRODUCT_A_SECRET_SENTINEL', encoding='utf-8')
        s.path(second, 'source/brief.txt').write_text('PRODUCT_B_OWN_BRIEF', encoding='utf-8')
        a = await self.studio.send(self.pid, 'PRODUCT_A_REQUEST', 'gpt-6-astra', 'medium', ['source/brief.txt'])
        s.message(self.pid, 'a-reply', 'assistant', 'PRODUCT_A_PREVIOUS_DESIGN')
        self.studio.rpc.request.reset_mock()
        b = await self.studio.send(second, 'PRODUCT_B_REQUEST', 'gpt-6-astra', 'medium', ['source/brief.txt'])
        calls = self.studio.rpc.request.call_args_list
        start = next(c.args[1] for c in calls if c.args[0] == 'thread/start')
        turn = next(c.args[1] for c in calls if c.args[0] == 'turn/start')
        payload = json.dumps([start, turn], ensure_ascii=False)
        self.assertNotEqual(a['thread_id'], b['thread_id'])
        self.assertEqual(start['cwd'], str(s.path(second)))
        self.assertEqual(start['config'], PROJECT_CONTEXT_CONFIG)
        self.assertEqual(start['developerInstructions'], packaging.INSTRUCTIONS)
        self.assertNotIn('history', start)
        self.assertNotIn('threadId', start)
        self.assertIn('PRODUCT_B_REQUEST', payload)
        self.assertIn('PRODUCT_B_OWN_BRIEF', payload)
        for sentinel in ['PRODUCT_A_REQUEST', 'PRODUCT_A_SECRET_SENTINEL', 'PRODUCT_A_PREVIOUS_DESIGN', a['thread_id']]:
            self.assertNotIn(sentinel, payload)
        self.assertEqual(turn['sandboxPolicy']['writableRoots'], [str(s.path(second))])
        self.assertEqual([i['path'] for i in turn['input'] if i['type'] == 'skill'], [str(packaging.SKILL)])
        self.assertTrue(all('PRODUCT_A_' not in m['text'] for m in s.messages(second)))

    async def test_after_reconnect_resume_keeps_own_thread_with_memories_disabled(self):
        second = await self.second_project()
        a = await self.studio.send(self.pid, 'A', 'gpt-6-astra', 'medium', [])
        b = await self.studio.send(second, 'B', 'gpt-6-astra', 'medium', [])
        self.studio.active.clear()
        self.studio.resumed.clear()
        self.studio.rpc.request.reset_mock()
        for pid, previous in [(second, b), (self.pid, a)]:
            result = await self.studio.send(pid, 'Continue own project', 'gpt-6-astra', 'medium', [])
            self.assertEqual(result['thread_id'], previous['thread_id'])
        resumes = [c.args[1] for c in self.studio.rpc.request.call_args_list if c.args[0] == 'thread/resume']
        self.assertEqual([c['threadId'] for c in resumes], [b['thread_id'], a['thread_id']])
        self.assertTrue(all(c['config'] == PROJECT_CONTEXT_CONFIG for c in resumes))
        self.assertTrue(all(c['excludeTurns'] is True for c in resumes))
        self.assertFalse(any(c.args[0] in ('thread/start', 'thread/fork') for c in self.studio.rpc.request.call_args_list))

    async def test_runtime_disables_shared_memory_and_parent_thread_inheritance(self):
        rpc = CodexRPC(AsyncMock(), AsyncMock())
        # Stop immediately after capturing spawn, without creating runtime tasks.
        with patch.dict('os.environ', {'CODEX_THREAD_ID': 'parent-A', 'CODEX_PARENT_THREAD_ID': 'parent-B'}):
            with patch('app.rpc.asyncio.create_subprocess_exec', new=AsyncMock(side_effect=RuntimeError('captured'))) as spawn:
                with self.assertRaisesRegex(RuntimeError, 'captured'):
                    await rpc.start()
        args, kwargs = spawn.call_args
        self.assertIn('memories.generate_memories=false', args)
        self.assertIn('memories.use_memories=false', args)
        self.assertNotIn('CODEX_THREAD_ID', kwargs['env'])
        self.assertNotIn('CODEX_PARENT_THREAD_ID', kwargs['env'])


class ProjectCreationTests(unittest.TestCase):
    setUpClass = classmethod(test_studio.APITests.setUpClass.__func__)
    tearDownClass = classmethod(test_studio.APITests.tearDownClass.__func__)
    make_project = test_studio.APITests.make_project

    def test_new_project_has_no_conversation_files_or_product_facts(self):
        first = self.make_project()
        s.execute('UPDATE projects SET thread_id=? WHERE id=?', ('existing-project-thread', first))
        s.message(first, 'sentinel', 'user', 'PRIVATE_PRODUCT_A')
        s.path(first, 'source/private.txt').write_text('PRIVATE_PRODUCT_A', encoding='utf-8')
        second = self.make_project()
        result = self.client.get('/api/projects/'+second).json()
        self.assertIsNone(result['project']['thread_id'])
        self.assertEqual(result['messages'], [])
        self.assertFalse(list(s.path(second, 'source').iterdir()))
        self.assertNotIn('PRIVATE_PRODUCT_A', s.path(second, 'AGENTS.md').read_text(encoding='utf-8'))
        self.assertNotEqual(first, second)
