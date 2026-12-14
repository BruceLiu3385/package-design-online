"""Cancellation/cleanup race coverage without services, files, or inference."""
import asyncio
import threading
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app.studio import Studio, offload


class StorageRaceTests(unittest.IsolatedAsyncioTestCase):
    async def wait_started(self, event):
        async with asyncio.timeout(3):
            while not event.is_set():
                await asyncio.sleep(.001)

    async def test_offload_waits_for_worker_under_repeated_cancellation(self):
        started, release, finished = threading.Event(), threading.Event(), threading.Event()
        def worker():
            started.set()
            try:
                if not release.wait(3):raise RuntimeError('test worker timeout')
                return 42
            finally:finished.set()
        job = asyncio.create_task(offload(worker))
        try:
            await self.wait_started(started)
            job.cancel(); await asyncio.sleep(.01)
            self.assertFalse(job.done()); self.assertFalse(finished.is_set())
            job.cancel(); await asyncio.sleep(.01)
            self.assertFalse(job.done())
        finally:
            release.set()
        with self.assertRaises(asyncio.CancelledError):await job
        self.assertTrue(finished.is_set())

    async def test_offload_preserves_normal_result_and_worker_failure(self):
        self.assertEqual(await offload(lambda: 42), 42)
        def fail():raise ValueError('expected failure')
        with self.assertRaisesRegex(ValueError, 'expected failure'):await offload(fail)

    async def test_cancelled_preview_keeps_render_lock_until_file_writer_finishes(self):
        studio = Studio(); studio.broadcast = AsyncMock()
        started, release = threading.Event(), threading.Event()
        def preview(_pid):
            started.set()
            if not release.wait(3):raise RuntimeError('test preview timeout')
            return {'ok': True}
        with patch('app.studio.render.preview', side_effect=preview):
            job = asyncio.create_task(studio.render_preview('project'))
            try:
                await self.wait_started(started)
                job.cancel(); await asyncio.sleep(.01)
                self.assertTrue(studio.render_locks['project'].locked())
                self.assertFalse(job.done())
            finally:release.set()
            with self.assertRaises(asyncio.CancelledError):await job
            self.assertFalse(studio.render_locks['project'].locked())

    def mocked_runtime(self):
        studio = Studio(); studio.active['project'] = 'turn-old'
        studio.refresh_title = AsyncMock(); studio.broadcast = AsyncMock()
        studio.snapshot = Mock(side_effect=lambda _pid: {'active': studio.active.get('project')})
        project = {'id': 'project', 'user_id': 'user', 'thread_id': 'thread'}
        def query(sql, *args, **kwargs):
            return project if sql.startswith('SELECT * FROM projects') else None
        return studio, query

    async def test_completion_stays_busy_and_cancellation_waits_for_image_save(self):
        studio, query = self.mocked_runtime()
        started, release, finished = threading.Event(), threading.Event(), threading.Event()
        def collect(*_args):
            started.set()
            try:
                if not release.wait(3):raise RuntimeError('test image save timeout')
            finally:finished.set()
        with patch('app.studio.s.query', side_effect=query), patch('app.studio.s.execute'), \
             patch('app.studio.image_workspace.is_image', return_value=True), \
             patch('app.studio.image_workspace.collect_native', side_effect=collect), \
             patch('app.studio.image_workspace.catalog', return_value=[]):
            job = asyncio.create_task(studio.on_message({'method': 'turn/completed', 'params': {'threadId': 'thread', 'turn': {'id': 'turn-old', 'status': 'completed'}}}))
            try:
                await self.wait_started(started)
                self.assertEqual(studio.active['project'], 'turn-old')
                self.assertTrue(studio.project_lock('project').locked())
                job.cancel(); await asyncio.sleep(.01)
                self.assertFalse(job.done()); self.assertFalse(finished.is_set())
                self.assertEqual(studio.active['project'], 'turn-old')
                self.assertTrue(studio.project_lock('project').locked())
            finally:release.set()
            with self.assertRaises(asyncio.CancelledError):await job
        self.assertTrue(finished.is_set())
        self.assertNotIn('project', studio.active)
        self.assertFalse(studio.project_lock('project').locked())
        self.assertIsNone(studio.broadcast.call_args.args[1]['active'])

    async def test_delayed_old_completion_preserves_new_turn_and_pending_answer(self):
        studio, query = self.mocked_runtime()
        studio.active['project'] = 'turn-new'
        studio.pending['new-question'] = {'project_id': 'project'}
        with patch('app.studio.s.query', side_effect=query), patch('app.studio.s.execute') as execute, \
             patch('app.studio.image_workspace.is_image', return_value=True), \
             patch('app.studio.image_workspace.collect_native'), \
             patch('app.studio.image_workspace.catalog', return_value=[]):
            await studio.on_message({'method': 'turn/completed', 'params': {'threadId': 'thread', 'turn': {'id': 'turn-old', 'status': 'completed'}}})
        self.assertEqual(studio.active['project'], 'turn-new')
        self.assertIn('new-question', studio.pending)
        self.assertFalse(any("status IN ('running','streaming','sending')" in call.args[0] for call in execute.call_args_list))

    async def test_failed_completion_postprocessing_releases_busy_state(self):
        studio, query = self.mocked_runtime()
        with patch('app.studio.s.query', side_effect=query), patch('app.studio.s.execute'), \
             patch('app.studio.image_workspace.is_image', return_value=True), \
             patch('app.studio.image_workspace.collect_native', side_effect=RuntimeError('save failed')):
            with self.assertRaisesRegex(RuntimeError, 'save failed'):
                await studio.on_message({'method': 'turn/completed', 'params': {'threadId': 'thread', 'turn': {'id': 'turn-old', 'status': 'completed'}}})
        self.assertNotIn('project', studio.active)
        self.assertFalse(studio.project_lock('project').locked())


if __name__ == '__main__':
    unittest.main()
