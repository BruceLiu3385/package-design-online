import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from app import store as s
from app.studio import Studio


class TurnErrorTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        for field, value in [('ROOT', root), ('PROJECTS', root/'projects'), ('DB', root/'studio.sqlite3')]:
            replacement = patch.object(s, field, value)
            replacement.start()
            self.addCleanup(replacement.stop)
        s.init()
        self.pid = s.uid()
        s.execute('INSERT INTO users VALUES (?,?,?)', ('owner', 'owner', 'unused'))
        s.execute('INSERT INTO projects VALUES (?,?,?,?,?,?)', (self.pid, 'owner', 'Test', 'thread-1', 1, 1))
        self.studio = Studio()
        self.studio.broadcast = AsyncMock()
        self.studio.refresh_title = AsyncMock()
        self.studio.snapshot = Mock(return_value={})
        replacement = patch('app.studio.render.snapshot')
        replacement.start()
        self.addCleanup(replacement.stop)
        self.studio.active[self.pid] = 'turn-1'
        self.error = {'message': 'Selected model is at capacity. Please try a different model.', 'codexErrorInfo': 'other'}

    async def notify(self, turn='turn-1', retry=False):
        await self.studio.on_message({'method': 'error', 'params': {
            'threadId': 'thread-1', 'turnId': turn, 'error': self.error, 'willRetry': retry}})

    async def complete(self, turn='turn-1', failed=True):
        await self.studio.on_message({'method': 'turn/completed', 'params': {
            'threadId': 'thread-1', 'turn': {'id': turn, 'status': 'failed' if failed else 'completed',
                                           'error': self.error if failed else None}}})

    async def test_terminal_notification_and_completion_are_one_persistent_event(self):
        await self.notify()
        first = s.messages(self.pid)[0]
        await self.complete()
        rows = s.messages(self.pid)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['created'], first['created'])
        self.assertEqual(rows[0]['text'], self.error['message'])
        self.assertEqual(rows[0]['status'], 'failed')
        self.assertEqual(json.loads(rows[0]['detail'])['error'], self.error)
        self.assertNotIn(self.pid, self.studio.active)

    async def test_distinct_turn_failures_remain_distinct(self):
        await self.notify()
        await self.complete()
        await self.notify(turn='turn-2')
        await self.complete(turn='turn-2')
        self.assertEqual(len(s.messages(self.pid)), 2)

    async def test_retry_keeps_turn_active_and_success_recovers_event(self):
        await self.notify(retry=True)
        self.assertEqual(s.messages(self.pid)[0]['status'], 'running')
        self.assertEqual(self.studio.active[self.pid], 'turn-1')
        await self.complete(failed=False)
        rows = s.messages(self.pid)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['status'], 'recovered')

    async def test_exhausted_retries_update_existing_event(self):
        await self.notify(retry=True)
        await self.notify(retry=True)
        await self.notify()
        await self.complete()
        rows = s.messages(self.pid)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['status'], 'failed')
        self.assertFalse(json.loads(rows[0]['detail'])['will_retry'])

    async def test_completion_error_alone_is_still_displayed(self):
        await self.complete()
        self.assertEqual(s.messages(self.pid)[0]['status'], 'failed')


if __name__ == '__main__':
    unittest.main()
