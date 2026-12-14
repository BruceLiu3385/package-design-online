"""Retention policy, preview binding, durable totals, and real temporary deletion."""
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from app import store as s, users
from app.storage import StorageRetention, keep_count


class StorageRetentionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        scratch = Path(__file__).resolve().parents[1] / 'outputs'
        scratch.mkdir(exist_ok=True)
        self.root = (scratch/('retention-'+s.uid())).resolve()
        self.root.mkdir()
        self.addCleanup(self.cleanup_fixture)
        for name, value in [('ROOT', self.root), ('PROJECTS', self.root/'projects'), ('DB', self.root/'studio.sqlite3')]:
            fixture = patch.object(s, name, value)
            fixture.start()
            self.addCleanup(fixture.stop)
        s.PROJECTS.mkdir()
        # The application's public content relations; no model, web server, or
        # optional PDF runtime is required to exercise actual SQLite deletion.
        with s.connect() as db:
            db.executescript('''
              PRAGMA journal_mode=WAL;
              CREATE TABLE users(id TEXT PRIMARY KEY,username TEXT UNIQUE NOT NULL,password_hash TEXT NOT NULL);
              CREATE TABLE sessions(token TEXT PRIMARY KEY,user_id TEXT REFERENCES users(id),expires REAL);
              CREATE TABLE projects(id TEXT PRIMARY KEY,user_id TEXT REFERENCES users(id),title TEXT,thread_id TEXT,created REAL,updated REAL);
              CREATE TABLE messages(seq INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT,project_id TEXT REFERENCES projects(id),role TEXT,text TEXT,status TEXT,detail TEXT,created REAL);
              CREATE TABLE exports(project_id TEXT REFERENCES projects(id),version TEXT,report TEXT,created REAL,PRIMARY KEY(project_id,version));
              CREATE TABLE image_workspaces(project_id TEXT PRIMARY KEY REFERENCES projects(id));
              CREATE TABLE generated_images(project_id TEXT REFERENCES projects(id),item_id TEXT,path TEXT,prompt TEXT,width INTEGER,height INTEGER,sha256 TEXT,actual_model TEXT,evidence TEXT,created REAL,PRIMARY KEY(project_id,item_id));
              CREATE TABLE converter_jobs(id TEXT PRIMARY KEY,user_id TEXT REFERENCES users(id),project_id TEXT REFERENCES projects(id),status TEXT,created REAL,updated REAL);
              CREATE TABLE converter_devices(id TEXT PRIMARY KEY,user_id TEXT REFERENCES users(id),token_hash TEXT);
              CREATE TABLE project_names(project_id TEXT PRIMARY KEY REFERENCES projects(id),mode TEXT,source TEXT,revision INTEGER);
              CREATE TABLE extension_content(project_id TEXT REFERENCES projects(id),payload TEXT);
              CREATE TABLE preferences(user_id TEXT PRIMARY KEY REFERENCES users(id),value TEXT);
            ''')
        self.owner, self.other, self.admin = s.uid(), s.uid(), s.uid()
        for uid, username in [(self.owner, 'owner'), (self.other, 'other'), (self.admin, 'administrator')]:
            s.execute('INSERT INTO users VALUES (?,?,?)', (uid, username, 'keep-password-hash'))
        users.init()
        s.execute("UPDATE user_settings SET role='admin' WHERE user_id=?", (self.admin,))
        self.busy = set()
        self.pool = SimpleNamespace(user_busy=lambda uid: uid in self.busy, runtimes={}, locks={}, drop=AsyncMock())
        self.studio = SimpleNamespace(
            start_lock=asyncio.Lock(), active={}, pending={}, previews={}, seen={},
            render_locks={}, project_operations={}, broadcast=AsyncMock(),
            accounts=SimpleNamespace(enabled=False, active_home=self.root/'legacy', login_public=lambda: {'status': 'idle'}),
            rpc=SimpleNamespace(stop=AsyncMock(), start=AsyncMock()), refresh=AsyncMock(),
        )
        self.storage = StorageRetention(self.studio, self.pool)
        self.storage.init()
        self.now = time.time()

    def cleanup_fixture(self):
        scratch = (Path(__file__).resolve().parents[1]/'outputs').resolve()
        assert self.root.parent == scratch and self.root.name.startswith('retention-')
        shutil.rmtree(self.root)

    def project(self, uid=None, age=500, image=False, payload=False):
        uid = uid or self.owner
        pid, thread, at = s.uid(), s.uid(), self.now-age
        s.execute('INSERT INTO projects VALUES (?,?,?,?,?,?)', (pid, uid, 'private-title-'+pid, thread, at, at))
        s.execute('INSERT INTO project_names VALUES (?,?,?,?)', (pid, 'manual', 'manual', 0))
        if image:
            s.execute('INSERT INTO image_workspaces VALUES (?)', (pid,))
        folder = s.PROJECTS/pid
        (folder/'source').mkdir(parents=True)
        (folder/'source'/'private.txt').write_text('private-project-body', encoding='utf8')
        if payload:
            for role in ('user', 'assistant', 'tool'):
                s.execute('INSERT INTO messages(id,project_id,role,text,status,detail,created) VALUES (?,?,?,?,?,?,?)',
                          (s.uid(), pid, role, 'private-message-body', 'completed', 'private-tool-body', at))
            s.execute('INSERT INTO exports VALUES (?,?,?,?)', (pid, 'v1', '{"private":"report"}', at))
            s.execute('INSERT INTO generated_images VALUES (?,?,?,?,?,?,?,?,?,?)',
                      (pid, 'im1', 'output/image.png', 'private-image-prompt', 1, 1, 'hash-'+pid, None, 'private-evidence', at))
            s.execute('INSERT INTO extension_content VALUES (?,?)', (pid, 'private-extension-body'))
            job = s.uid()
            s.execute('INSERT INTO converter_jobs VALUES (?,?,?,?,?,?)', (job, uid, pid, 'completed', at, at))
            target = self.root/'converter-jobs'/job
            target.mkdir(parents=True)
            (target/'print.ai').write_bytes(b'private-native-print')
            self.age_tree(target, at)
        self.age_tree(folder, at)
        return pid

    def age_tree(self, folder, at):
        for file in [*folder.rglob('*'), folder]:
            os.utime(file, (at, at))

    async def clean(self, count=1):
        preview = await self.storage.preview(count, self.admin)
        job = await self.storage.start(count, preview['previewToken'], self.admin)
        await self.storage.task
        return self.storage.job(job['id'])

    def test_keep_count_rejects_coercion_and_out_of_range_values(self):
        self.assertEqual(keep_count(1), 1)
        self.assertEqual(keep_count(10000), 10000)
        for value in (0, -1, 10001, True, False, 1.0, '10', None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                keep_count(value)

    def test_combines_packaging_images_per_user_and_keeps_complete_project(self):
        old = self.project(age=700, payload=True)
        middle = self.project(age=500, image=True, payload=True)
        newest = self.project(age=100)
        foreign_old = self.project(self.other, age=600, image=True)
        foreign_keep = self.project(self.other, age=50)
        plan = self.storage.plan(1)
        self.assertEqual({p['id'] for p in plan['projects']}, {old, middle, foreign_old})
        self.assertNotIn(newest, {p['id'] for p in plan['projects']})
        self.assertNotIn(foreign_keep, {p['id'] for p in plan['projects']})
        self.assertEqual({p['id'] for p in self.storage.plan(2)['projects']}, {old})
        old_counts = self.storage.counts(next(p for p in plan['projects'] if p['id'] == old))
        self.assertEqual({k: old_counts[k] for k in ('packagingProjects','messages','reports','images','tools')},
                         {'packagingProjects': 1, 'messages': 3, 'reports': 1, 'images': 1, 'tools': 1})

    def test_file_activity_and_uuid_tie_break_change_retention_order(self):
        first = self.project(age=700)
        second = self.project(age=100, image=True)
        at = self.now-1
        os.utime(s.PROJECTS/first/'source'/'private.txt', (at, at))
        self.assertEqual([p['id'] for p in self.storage.plan(1)['projects']], [second])
        for pid in (first, second):
            s.execute('UPDATE projects SET created=?,updated=? WHERE id=?', (self.now-50,self.now-50,pid))
            self.age_tree(s.PROJECTS/pid, self.now-50)
        self.assertEqual([p['id'] for p in self.storage.plan(1)['projects']], [min(first, second)])

    def test_busy_user_protects_all_its_projects_without_affecting_others(self):
        old, keep = self.project(age=700), self.project(age=100)
        foreign_old = self.project(self.other, age=800)
        self.project(self.other, age=50)
        self.busy.add(self.owner)
        plan = self.storage.plan(1)
        self.assertEqual([p['id'] for p in plan['projects']], [foreign_old])
        self.assertEqual(plan['skipped'], 1)
        self.busy.clear()
        s.execute('INSERT INTO messages(id,project_id,role,text,status,detail,created) VALUES (?,?,?,?,?,?,?)',
                  ('running', keep, 'assistant', '', 'streaming', '', self.now-200))
        for status in ('running', 'streaming', 'sending', 'starting', 'retrying', 'queued', 'pending'):
            s.execute('UPDATE messages SET status=? WHERE id=?', (status, 'running'))
            with self.subTest(status=status):
                self.assertNotIn(old, {p['id'] for p in self.storage.plan(1)['projects']})

    async def test_held_user_start_lock_and_unknown_active_task_are_fail_closed(self):
        old = self.project(age=700)
        self.project(age=100)
        foreign = self.project(self.other, age=800)
        self.project(self.other, age=50)
        lock = asyncio.Lock()
        await lock.acquire()
        self.pool.locks[self.owner] = lock
        self.assertEqual({p['id'] for p in self.storage.plan(1)['projects']}, {foreign})
        lock.release()
        self.assertIn(old, {p['id'] for p in self.storage.plan(1)['projects']})
        self.studio.active[s.uid()] = 'unknown-running-task'
        self.assertEqual(self.storage.plan(1)['projects'], [])

    async def test_preview_is_bound_to_owner_count_expiry_and_single_use(self):
        self.project(age=500)
        self.project(age=100)
        preview = await self.storage.preview(1, self.admin)
        token = preview['previewToken']
        for count, admin in ((2, self.admin), (1, self.other)):
            with self.assertRaises(ValueError):
                await self.storage.start(count, token, admin)
        self.storage.previews[token]['expires'] = time.time()-1
        with self.assertRaises(ValueError):
            await self.storage.start(1, token, self.admin)
        preview = await self.storage.preview(1, self.admin)
        with patch.object(self.storage, 'execute', new=AsyncMock()):
            await self.storage.start(1, preview['previewToken'], self.admin)
            await self.storage.task
        self.storage.locked = False
        with self.assertRaises(ValueError):
            await self.storage.start(1, preview['previewToken'], self.admin)

    async def test_new_activity_after_preview_protects_project_and_never_expands_scope(self):
        changed = self.project(age=800)
        old = self.project(age=700)
        keep = self.project(age=100)
        preview = await self.storage.preview(1, self.admin)
        s.execute('UPDATE projects SET updated=? WHERE id=?', (time.time()+1, changed))
        new = self.project(age=10)
        job = await self.storage.start(1, preview['previewToken'], self.admin)
        await self.storage.task
        result = self.storage.job(job['id'])
        self.assertEqual(result['status'], 'partial', result)
        remaining = {row['id'] for row in s.query('SELECT id FROM projects')}
        self.assertEqual(remaining, {changed, keep, new})
        self.assertFalse((s.PROJECTS/old).exists())
        self.assertEqual(result['deleted']['packagingProjects'], 1)

    async def test_writes_and_authorization_prevent_cleanup_start(self):
        preview = await self.storage.preview(1, self.admin)
        self.storage.in_flight = 1
        with self.assertRaises(ValueError):
            await self.storage.start(1, preview['previewToken'], self.admin)
        self.storage.in_flight = 0
        self.studio.accounts.login_public = lambda: {'status': 'pending'}
        with self.assertRaises(ValueError):
            await self.storage.start(1, preview['previewToken'], self.admin)
        self.assertIn(preview['previewToken'], self.storage.previews)
        self.assertEqual(s.query('SELECT * FROM storage_jobs'), [])

    async def test_file_change_and_newly_busy_user_after_preview_remain_intact(self):
        old = self.project(age=800)
        self.project(age=100)
        preview = await self.storage.preview(1, self.admin)
        file = s.PROJECTS/old/'source/private.txt'
        file.write_text('newly supplied content', encoding='utf8')
        at = time.time()+1
        os.utime(file, (at, at))
        job = await self.storage.start(1, preview['previewToken'], self.admin)
        await self.storage.task
        self.assertEqual(self.storage.job(job['id'])['deleted']['packagingProjects'], 0)
        self.assertEqual(file.read_text(encoding='utf8'), 'newly supplied content')
        self.age_tree(s.PROJECTS/old, self.now-800)
        preview = await self.storage.preview(1, self.admin)
        self.busy.add(self.owner)
        job = await self.storage.start(1, preview['previewToken'], self.admin)
        await self.storage.task
        result = self.storage.job(job['id'])
        self.assertEqual(result['status'], 'partial', result)
        self.assertEqual(result['deleted']['packagingProjects'], 0)
        self.assertTrue(file.exists())

    async def test_real_cleanup_removes_all_declared_content_children_and_preserves_accounts(self):
        old = self.project(age=800, image=True, payload=True)
        keep = self.project(age=50, payload=True)
        foreign = self.project(self.other, age=500, image=True, payload=True)
        device = s.uid()
        s.execute('INSERT INTO sessions VALUES (?,?,?)', ('keep-session-token', self.owner, self.now+1000))
        s.execute('INSERT INTO preferences VALUES (?,?)', (self.owner, '{"model":"keep-model"}'))
        s.execute('INSERT INTO converter_devices VALUES (?,?,?)', (device, self.owner, 'keep-device-token'))
        s.execute('UPDATE user_settings SET account_id=? WHERE user_id=?', ('keep-account-id', self.owner))
        job = await self.clean()
        self.assertEqual(job['status'], 'completed', job)
        self.assertEqual(job['deleted']['imageProjects'], 1)
        self.assertEqual(job['deleted']['messages'], 3)
        self.assertEqual(job['deleted']['reports'], 1)
        self.assertEqual(job['deleted']['images'], 1)
        self.assertEqual(job['deleted']['tools'], 1)
        self.assertGreaterEqual(job['deleted']['files'], 2)
        self.assertGreater(job['deleted']['bytes'], 0)
        for table in ('projects','messages','exports','generated_images','image_workspaces','project_names','converter_jobs','extension_content'):
            field = 'id' if table == 'projects' else 'project_id'
            self.assertEqual(s.query('SELECT * FROM '+table+' WHERE '+field+'=?', (old,)), [], table)
        self.assertFalse((s.PROJECTS/old).exists())
        self.assertTrue((s.PROJECTS/keep/'source/private.txt').exists())
        self.assertTrue((s.PROJECTS/foreign/'source/private.txt').exists())
        self.assertEqual(s.query('SELECT count(*) AS n FROM users', one=True)['n'], 3)
        self.assertEqual(s.query('SELECT token FROM sessions', one=True)['token'], 'keep-session-token')
        self.assertEqual(s.query('SELECT account_id FROM user_settings WHERE user_id=?', (self.owner,), one=True)['account_id'], 'keep-account-id')
        self.assertEqual(s.query('SELECT token_hash FROM converter_devices WHERE id=?', (device,), one=True)['token_hash'], 'keep-device-token')
        self.assertIn('keep-model', s.query('SELECT value FROM preferences', one=True)['value'])
        self.assertFalse(self.storage.locked)
        self.pool.drop.assert_any_await(self.owner)
        self.studio.broadcast.assert_any_await(old, {'type': 'deleted'})
        status = self.storage.status()
        owner = next(user for user in status['users'] if user['userId'] == self.owner)
        self.assertEqual(owner['retained']['packagingProjects'], 1)
        self.assertEqual(owner['retained']['files'], 1)
        self.assertGreater(owner['retained']['bytes'], 0)
        self.assertEqual(owner['total']['files'],owner['retained']['files']+owner['deleted']['files'])
        self.assertEqual(owner['deleted']['imageProjects'], 1)
        self.assertEqual(owner['total']['messages'], 6)
        durable = json.dumps(s.query('SELECT * FROM storage_jobs')+s.query('SELECT * FROM admin_audit'), ensure_ascii=False)
        for secret in (old, 'private-title-', 'private-message-body', 'private-image-prompt', 'private-tool-body', 'private-extension-body'):
            self.assertNotIn(secret, durable)

    async def test_per_user_totals_accumulate_and_restart_does_not_resume_deletion(self):
        old = self.project(age=500)
        self.project(age=100)
        job = await self.clean()
        self.assertEqual(job['deleted']['packagingProjects'], 1, job)
        newer = self.project(age=20, image=True)
        job2 = await self.clean()
        self.assertEqual(job2['status'], 'completed', job2)
        person = next(user for user in self.storage.status()['users'] if user['userId'] == self.owner)
        self.assertEqual(person['deleted']['packagingProjects'], 2)
        self.assertEqual(person['retained']['imageProjects'], 1)
        self.assertEqual(person['total']['packagingProjects'], 2)
        self.assertEqual({row['id'] for row in s.query('SELECT id FROM projects')}, {newer})
        s.execute("UPDATE storage_jobs SET status='running' WHERE id=?", (job2['id'],))
        again = StorageRetention(self.studio, self.pool)
        again.init()
        self.assertEqual(again.job(job2['id'])['status'], 'interrupted')
        self.assertIsNone(again.task)
        self.assertEqual({row['id'] for row in s.query('SELECT id FROM projects')}, {newer})
        self.assertFalse((s.PROJECTS/old).exists())

    async def test_end_to_end_cleanup_prunes_native_rollouts_images_sqlite_and_indexes(self):
        old = self.project(age=800, image=True, payload=True)
        keep = self.project(age=100)
        home = self.root/'user-runtimes'/self.owner
        home.mkdir(parents=True)
        (home/'auth.json').write_text('keep-authorization-secret', encoding='utf8')
        (home/'config.toml').write_text('keep-configuration', encoding='utf8')
        paths, threads = {}, {}
        db = sqlite3.connect(home/'state_5.sqlite')
        try:
            db.executescript('''CREATE TABLE threads(id TEXT PRIMARY KEY,cwd TEXT,rollout_path TEXT,title TEXT,created_at REAL,updated_at REAL);
              CREATE TABLE thread_items(thread_id TEXT REFERENCES threads(id),payload TEXT);''')
            for pid in (old, keep):
                thread = s.query('SELECT thread_id FROM projects WHERE id=?', (pid,), one=True)['thread_id']
                threads[pid] = thread
                path = home/'sessions'/'2020'/('rollout-'+thread+'.jsonl')
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({'type': 'session_meta', 'payload': {'id': thread, 'cwd': str(s.PROJECTS/pid)}})+'\n'+json.dumps({'text': 'private-native-text'}), encoding='utf8')
                paths[pid] = path
                image = home/'generated_images'/thread/'original.png'
                image.parent.mkdir(parents=True)
                image.write_bytes(b'private-native-pixels')
                db.execute('INSERT INTO threads VALUES (?,?,?,?,?,?)', (thread, str(s.PROJECTS/pid), str(path), 'private-native-title', self.now-1000,self.now-1000))
                db.execute('INSERT INTO thread_items VALUES (?,?)', (thread, 'private-native-item'))
            db.commit()
        finally:
            db.close()
        for name in ('history.jsonl', 'session_index.jsonl'):
            (home/name).write_text(''.join(json.dumps({'thread_id': threads[pid], 'text': 'private-native-history'})+'\n' for pid in (old,keep)), encoding='utf8')
        job = await self.clean()
        self.assertEqual(job['status'], 'completed', job)
        self.assertFalse(paths[old].exists())
        self.assertTrue(paths[keep].exists())
        self.assertFalse((home/'generated_images'/threads[old]).exists())
        self.assertTrue((home/'generated_images'/threads[keep]/'original.png').exists())
        with closing(sqlite3.connect(home/'state_5.sqlite')) as db:
            self.assertEqual(db.execute('SELECT id FROM threads').fetchall(), [(threads[keep],)])
            self.assertEqual(db.execute('SELECT thread_id FROM thread_items').fetchall(), [(threads[keep],)])
            self.assertEqual(db.execute('PRAGMA quick_check').fetchone()[0], 'ok')
        for name in ('history.jsonl', 'session_index.jsonl'):
            value = (home/name).read_text(encoding='utf8')
            self.assertNotIn(threads[old], value)
            self.assertIn(threads[keep], value)
        self.assertEqual((home/'auth.json').read_text(encoding='utf8'), 'keep-authorization-secret')
        self.assertEqual((home/'config.toml').read_text(encoding='utf8'), 'keep-configuration')


if __name__ == '__main__':
    unittest.main()
