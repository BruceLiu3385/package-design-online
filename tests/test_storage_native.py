"""Real temporary SQLite/filesystem tests; no production or model access."""
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import hashlib
import json
import os
import shutil
import sqlite3
import time
import unittest
import uuid

from app.storage_native import NativeStorage, StorageError


def uid():
    return str(uuid.uuid4())


class NativeStorageTests(unittest.TestCase):
    def setUp(self):
        scratch = Path(__file__).resolve().parents[1] / 'outputs'
        scratch.mkdir(exist_ok=True)
        self.root = scratch / ('native-' + uuid.uuid4().hex[:8])
        self.root.mkdir()
        self.root = self.root.resolve()
        self.addCleanup(self.cleanup_fixture)
        self.data = self.root / 'data'
        self.data.mkdir()
        self.owner, self.other = uid(), uuid.uuid4().hex
        self.old, self.keep, self.foreign, self.job = uid(), uid(), uid(), uid()
        self.thread, self.child, self.keep_thread = uid(), uid(), uid()
        self.home = self.data / 'user-runtimes' / self.owner
        self.home.mkdir(parents=True)
        self.legacy = self.root / 'legacy'
        self.legacy.mkdir()
        self.old_dir = self.data / 'projects' / self.old
        self.keep_dir = self.data / 'projects' / self.keep
        for folder in (self.old_dir, self.keep_dir):
            (folder / 'source').mkdir(parents=True)
            (folder / 'source' / 'image.png').write_bytes(b'private image bytes')
        self.job_dir = self.data / 'converter-jobs' / self.job
        self.job_dir.mkdir(parents=True)
        (self.job_dir / 'native-print.ai').write_bytes(b'private print source')
        self.now = time.time()
        self.old_at = self.now - 5 * 86400
        self.cutoff = self.now - 100
        self.web = self.data / 'studio.sqlite3'
        with closing(sqlite3.connect(self.web)) as db:
            db.executescript('''CREATE TABLE users(id TEXT PRIMARY KEY,username TEXT,password_hash TEXT);
              CREATE TABLE projects(id TEXT PRIMARY KEY,user_id TEXT,thread_id TEXT,created REAL,updated REAL);
              CREATE TABLE messages(id TEXT,project_id TEXT,status TEXT,created REAL,text TEXT);
              CREATE TABLE generated_images(project_id TEXT,created REAL,prompt TEXT);
              CREATE TABLE converter_jobs(id TEXT,project_id TEXT,status TEXT,created REAL,updated REAL);
              INSERT INTO users VALUES('fixture','fixture','keep-hash');''')
            db.executemany('INSERT INTO projects VALUES(?,?,?,?,?)', [
                (self.old, self.owner, self.thread, self.old_at, self.old_at),
                (self.keep, self.owner, self.keep_thread, self.now, self.now),
                (self.foreign, self.other, uid(), self.old_at, self.old_at)])
            db.execute('INSERT INTO messages VALUES(?,?,?,?,?)', ('old', self.old, 'completed', self.old_at, 'old private text'))
            db.execute('INSERT INTO converter_jobs VALUES(?,?,?,?,?)', (self.job, self.old, 'completed', self.old_at, self.old_at))
            db.commit()
        self.paths = {}
        self.seed_native(self.home)
        self.storage = NativeStorage(self.data, self.legacy)
        self.request = [{'id': self.old, 'user_id': self.owner, 'thread_id': self.thread, 'job_ids': [self.job]}]

    def cleanup_fixture(self):
        scratch = Path(__file__).resolve().parents[1] / 'outputs'
        assert self.root.parent == scratch and self.root.name.startswith('native-')
        shutil.rmtree(self.root)

    def seed_native(self, home):
        for name, text in [('auth.json', '{"token":"keep-secret"}'), ('config.toml', 'keep config'), ('credentials.json', 'keep credentials')]:
            (home / name).write_text(text)
        for thread, folder in ((self.thread, self.old_dir), (self.child, self.old_dir), (self.keep_thread, self.keep_dir)):
            rollout = home / 'sessions' / '2020' / ('rollout-' + thread + '.jsonl')
            rollout.parent.mkdir(parents=True, exist_ok=True)
            rollout.write_text(json.dumps({'type': 'session_meta', 'payload': {'id': thread, 'cwd': str(folder)}}) + '\n' + json.dumps({'text': 'old private tool payload'}))
            self.paths[(home, thread)] = rollout
            generated = home / 'generated_images' / thread
            generated.mkdir(parents=True)
            (generated / 'original.png').write_bytes(b'original pixels')
            (home / 'shell_snapshots').mkdir(exist_ok=True)
            (home / 'thread-writer-locks').mkdir(exist_ok=True)
            (home / 'shell_snapshots' / (thread + '.sh')).write_text('sensitive shell context')
            (home / 'thread-writer-locks' / (thread + '.lock')).touch()
        with closing(sqlite3.connect(home / 'state_5.sqlite')) as db:
            db.executescript('''PRAGMA auto_vacuum=INCREMENTAL;
              CREATE TABLE projects(id TEXT PRIMARY KEY,name TEXT);
              CREATE TABLE threads(id TEXT PRIMARY KEY,cwd TEXT,rollout_path TEXT,title TEXT,created_at INTEGER,updated_at INTEGER,project_id TEXT REFERENCES projects(id) ON DELETE SET NULL);
              CREATE TABLE thread_dynamic_tools(thread_id TEXT REFERENCES threads(id) ON DELETE CASCADE,payload TEXT);
              CREATE TABLE thread_spawn_edges(parent_thread_id TEXT,child_thread_id TEXT);
              CREATE TABLE project_roots(project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,path TEXT);
              CREATE TABLE project_idempotency_keys(project_id TEXT,key TEXT);
              CREATE TABLE remote_control_enrollments(account_id TEXT,token TEXT);
              INSERT INTO projects VALUES('old-native','private name'),('keep-native','keep name');
              INSERT INTO remote_control_enrollments VALUES('keep-account','keep-control');''')
            for thread, folder in ((self.thread, self.old_dir), (self.child, self.old_dir), (self.keep_thread, self.keep_dir)):
                native_project = 'keep-native' if thread == self.keep_thread else 'old-native'
                db.execute('INSERT INTO threads VALUES(?,?,?,?,?,?,?)', (thread, str(folder), str(self.paths[(home, thread)]), 'private title', self.old_at, self.old_at, native_project))
                db.execute('INSERT INTO thread_dynamic_tools VALUES(?,?)', (thread, 'private dynamic tool'))
            db.execute('INSERT INTO thread_spawn_edges VALUES(?,?)', (self.thread, self.child))
            db.execute('INSERT INTO project_roots VALUES(?,?)', ('old-native', str(self.old_dir)))
            db.execute('INSERT INTO project_idempotency_keys VALUES(?,?)', ('old-native', 'old-key'))
            db.commit()
        for name, table, payload in [('thread_history_1.sqlite', 'thread_items', 'item_json'),
                                      ('queue_1.sqlite', 'queued_items', 'payload_json'),
                                      ('goals_1.sqlite', 'thread_goals', 'objective'),
                                      ('logs_2.sqlite', 'logs', 'feedback_log_body'),
                                      ('memories_1.sqlite', 'stage1_outputs', 'raw_memory')]:
            with closing(sqlite3.connect(home / name)) as db:
                db.execute('PRAGMA auto_vacuum=INCREMENTAL')
                db.execute('CREATE TABLE ' + table + '(thread_id TEXT,' + payload + ' TEXT)')
                for thread in (self.thread, self.child, self.keep_thread):
                    db.execute('INSERT INTO ' + table + ' VALUES(?,?)', (thread, ('private-old ' * 5000) if thread != self.keep_thread else 'kept payload'))
                db.commit()
        for name, key in [('history.jsonl', 'session_id'), ('session_index.jsonl', 'id')]:
            (home / name).write_text('\n'.join(json.dumps({key: thread, 'text': 'private text'}) for thread in (self.thread, self.child, self.keep_thread)) + '\n')

    def rows(self, file, sql, parameters=()):
        with closing(sqlite3.connect(file)) as db:
            return db.execute(sql, parameters).fetchall()

    def change(self, sql, params=()):
        with closing(sqlite3.connect(self.web)) as db:
            db.execute(sql, params); db.commit()

    def fingerprint(self):
        return {str(p): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest()) for p in self.root.rglob('*') if p.is_file()}

    def test_preview_is_read_only_and_requires_no_new_files(self):
        before = self.fingerprint()
        result = self.storage.inspect(self.request, self.cutoff)
        self.assertGreater(result['files'], 5)
        self.assertGreater(result['bytes'], 50000)
        self.assertEqual(result['affectedUserIds'], [self.owner])
        self.assertFalse(result['legacyAffected'])
        self.assertEqual(before, self.fingerprint())

    def test_purge_removes_only_exact_project_native_content_and_preserves_web(self):
        before_web = self.web.read_bytes()
        result = self.storage.purge(self.request, self.cutoff)
        self.assertGreater(result['bytes'], 100000)
        self.assertFalse(self.old_dir.exists())
        self.assertFalse(self.job_dir.exists())
        self.assertTrue(self.keep_dir.exists())
        self.assertEqual(before_web, self.web.read_bytes())
        for thread in (self.thread, self.child):
            self.assertFalse(self.paths[(self.home, thread)].exists())
            self.assertFalse((self.home / 'generated_images' / thread).exists())
            self.assertFalse((self.home / 'shell_snapshots' / (thread + '.sh')).exists())
        self.assertTrue(self.paths[(self.home, self.keep_thread)].exists())
        self.assertEqual(self.rows(self.home / 'state_5.sqlite', 'SELECT id FROM threads'), [(self.keep_thread,)])
        self.assertEqual(self.rows(self.home / 'state_5.sqlite', 'SELECT id FROM projects'), [('keep-native',)])
        self.assertEqual(self.rows(self.home / 'state_5.sqlite', 'SELECT token FROM remote_control_enrollments'), [('keep-control',)])
        for name, table in [('thread_history_1.sqlite', 'thread_items'), ('queue_1.sqlite', 'queued_items'), ('goals_1.sqlite', 'thread_goals'), ('memories_1.sqlite', 'stage1_outputs'), ('logs_2.sqlite', 'logs')]:
            self.assertEqual(self.rows(self.home / name, 'SELECT thread_id FROM ' + table), [(self.keep_thread,)])
        for name in ('auth.json', 'config.toml', 'credentials.json'):
            self.assertTrue((self.home / name).exists())
        for name in ('history.jsonl', 'session_index.jsonl'):
            self.assertNotIn(self.thread, (self.home / name).read_text())
            self.assertIn(self.keep_thread, (self.home / name).read_text())
        again = self.storage.purge(self.request, self.cutoff)
        self.assertEqual(again['files'], 0)
        self.assertEqual(again['bytes'], 0)

    def test_legacy_copy_is_purged_and_requires_explicit_legacy_home(self):
        self.seed_native(self.legacy)
        no_legacy = NativeStorage(self.data)
        self.assertFalse(no_legacy.inspect(self.request, self.cutoff)['legacyAffected'])
        self.assertTrue(self.storage.inspect(self.request, self.cutoff)['legacyAffected'])
        self.storage.purge(self.request, self.cutoff)
        self.assertFalse(self.paths[(self.legacy, self.thread)].exists())
        self.assertTrue(self.paths[(self.legacy, self.keep_thread)].exists())
        self.assertTrue((self.legacy / 'auth.json').exists())

    def test_revalidates_owner_thread_activity_and_converter_job(self):
        for item in ({**self.request[0], 'user_id': self.other}, {**self.request[0], 'thread_id': self.keep_thread}, {**self.request[0], 'job_ids': [uid()]}):
            with self.assertRaises(StorageError):
                self.storage.purge([item], self.cutoff)
        self.change('UPDATE messages SET created=?', (self.now,))
        with self.assertRaisesRegex(StorageError, '活动'):
            self.storage.purge(self.request, self.cutoff)
        self.assertTrue(self.old_dir.exists())

    def test_all_active_web_statuses_are_protected(self):
        for status in ('running', 'streaming', 'sending', 'starting', 'retrying', 'queued', 'pending'):
            self.change('UPDATE messages SET status=?', (status,))
            with self.assertRaisesRegex(StorageError, '任务'):
                self.storage.purge(self.request, self.cutoff)
        self.assertTrue(self.old_dir.exists())

    def test_shared_root_or_child_thread_protects_other_project(self):
        for thread in (self.thread, self.child):
            self.change('UPDATE projects SET thread_id=? WHERE id=?', (thread, self.keep))
            with self.assertRaises(StorageError):
                self.storage.purge(self.request, self.cutoff)
        self.assertTrue(self.old_dir.exists())

    def test_mismatched_native_cwd_or_rollout_refuses_before_deletion(self):
        with closing(sqlite3.connect(self.home / 'state_5.sqlite')) as db:
            db.execute('UPDATE threads SET cwd=? WHERE id=?', (str(self.keep_dir), self.thread)); db.commit()
        with self.assertRaisesRegex(StorageError, '工作目录'):
            self.storage.purge(self.request, self.cutoff)
        self.assertTrue(self.old_dir.exists())

    def test_invalid_identifier_cutoff_and_duplicate_rejected(self):
        for request, cutoff in [([{**self.request[0], 'id': '../../outside'}], self.cutoff),
                                (self.request * 2, self.cutoff), (self.request, float('nan')),
                                (self.request, True), (self.request, self.now + 3600)]:
            with self.assertRaises(StorageError):
                self.storage.inspect(request, cutoff)

    def test_symlink_hardlink_and_mount_fail_before_any_removal(self):
        outside = self.root / 'outside'
        outside.write_text('preserve')
        link = self.old_dir / 'source' / 'linked'
        try:
            link.symlink_to(outside)
        except OSError:
            pass
        else:
            with self.assertRaisesRegex(StorageError, '符号链接'):
                self.storage.purge(self.request, self.cutoff)
            link.unlink()
        os.link(outside, link)
        with self.assertRaisesRegex(StorageError, '硬链接'):
            self.storage.purge(self.request, self.cutoff)
        link.unlink()
        with patch('app.storage_native.os.path.ismount', side_effect=lambda p: p == self.old_dir):
            with self.assertRaisesRegex(StorageError, '挂载'):
                self.storage.purge(self.request, self.cutoff)
        self.assertTrue(self.old_dir.exists())
        self.assertEqual(outside.read_text(), 'preserve')

    def orphan(self):
        self.change('DELETE FROM converter_jobs WHERE project_id=?', (self.old,))
        self.change('DELETE FROM projects WHERE id=?', (self.old,))
        for folder in (self.old_dir, self.home / 'generated_images' / self.thread, self.home / 'generated_images' / self.child):
            for file in [folder, *folder.rglob('*')]:
                os.utime(file, (self.old_at, self.old_at))
        for thread in (self.thread, self.child):
            os.utime(self.paths[(self.home, thread)], (self.old_at, self.old_at))

    def test_finalize_finds_old_unowned_project_and_native_orphans(self):
        self.orphan()
        result = self.storage.inspect([], self.now, finalize=True)
        self.assertEqual(result['orphanProjects'], 1)
        self.assertGreater(result['bytes'], 100000)
        self.storage.purge([], self.now, finalize=True)
        self.assertFalse(self.old_dir.exists())
        self.assertFalse(self.paths[(self.home, self.thread)].exists())
        self.assertTrue(self.keep_dir.exists())

    def test_finalize_keeps_a_full_day_safety_margin(self):
        self.orphan()
        os.utime(self.old_dir / 'source' / 'image.png', (self.now - 7200, self.now - 7200))
        result = self.storage.purge([], self.now, finalize=True)
        self.assertEqual(result['orphanProjects'], 0)
        self.assertTrue(self.old_dir.exists())
        self.assertTrue(self.paths[(self.home, self.thread)].exists())

    def test_finalize_also_recovers_native_orphan_when_project_folder_is_gone(self):
        self.orphan()
        import shutil
        shutil.rmtree(self.old_dir)
        result = self.storage.purge([], self.now, finalize=True)
        self.assertEqual(result['orphanProjects'], 1)
        self.assertFalse(self.paths[(self.home, self.thread)].exists())

    def test_finalize_deletes_content_db_backup_and_preserves_code_and_auth_only_db(self):
        folder = self.data / 'storage-backups' / 'release'
        folder.mkdir(parents=True)
        for name, script in [('studio.sqlite3', "CREATE TABLE messages(text TEXT); INSERT INTO messages VALUES('private old conversation');"),
                             ('credentials.sqlite3', "CREATE TABLE users(id TEXT,password_hash TEXT); INSERT INTO users VALUES('u','keep-secret');")]:
            with closing(sqlite3.connect(folder / name)) as db:
                db.executescript(script); db.commit()
        (folder / 'README.md').write_text('code backup')
        preview = self.storage.inspect([], self.now, finalize=True)
        self.assertGreater(preview['bytes'], 1000)
        self.assertTrue((folder / 'studio.sqlite3').exists())
        self.storage.purge([], self.now, finalize=True)
        self.assertFalse((folder / 'studio.sqlite3').exists())
        self.assertTrue((folder / 'credentials.sqlite3').exists())
        self.assertTrue((folder / 'README.md').exists())

    def test_compact_wal_preserves_readable_remaining_threads(self):
        for file in self.storage.databases(self.home):
            with closing(sqlite3.connect(file)) as db:
                self.assertEqual(db.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
        self.storage.purge(self.request, self.cutoff)
        for file in self.storage.databases(self.home):
            self.assertEqual(self.rows(file, 'PRAGMA integrity_check'), [('ok',)])

    def test_unknown_fts_schema_is_refused_and_external_content_fts_rebuilt(self):
        state = self.home / 'state_5.sqlite'
        with closing(sqlite3.connect(state)) as db:
            try:
                db.execute("CREATE VIRTUAL TABLE orphan_fts USING fts5(text)")
            except sqlite3.OperationalError:
                self.skipTest('SQLite FTS5 unavailable')
            db.commit()
        with self.assertRaisesRegex(StorageError, '全文索引'):
            self.storage.purge(self.request, self.cutoff)
        self.assertTrue(self.old_dir.exists())
        with closing(sqlite3.connect(state)) as db:
            db.execute('DROP TABLE orphan_fts')
            db.execute("CREATE VIRTUAL TABLE titles_fts USING fts5(title,content='threads',content_rowid='rowid')")
            db.execute("INSERT INTO titles_fts(titles_fts) VALUES('rebuild')")
            db.commit()
        self.storage.purge(self.request, self.cutoff)
        self.assertEqual(self.rows(state, 'SELECT COUNT(*) FROM titles_fts'), [(1,)])

    def test_compact_user_id_without_dashes_is_supported(self):
        second = self.data / 'user-runtimes' / self.other
        second.mkdir()
        (second / 'auth.json').write_text('keep')
        self.assertIn((second, self.other), self.storage.homes())

    def test_excluded_runtime_and_its_unattributed_project_orphan_are_preserved(self):
        self.orphan()
        storage = NativeStorage(self.data, excluded_users={self.owner})
        before = self.fingerprint()
        result = storage.purge([], self.now, finalize=True)
        self.assertTrue(result['pendingCleanup'])
        self.assertEqual(result['orphanProjects'], 0)
        self.assertEqual(before, self.fingerprint())
        with self.assertRaisesRegex(StorageError, '运行状态保护'):
            storage.inspect(self.request, self.cutoff)

    def test_native_activity_newer_than_preview_is_rechecked(self):
        with closing(sqlite3.connect(self.home / 'state_5.sqlite')) as db:
            db.execute('UPDATE threads SET updated_at=? WHERE id=?', (self.now, self.thread)); db.commit()
        with self.assertRaisesRegex(StorageError, '原生会话近期'):
            self.storage.purge(self.request, self.cutoff)
        self.assertTrue(self.old_dir.exists())

    def test_finalize_reclaims_only_aged_unowned_converter_directories(self):
        stale, recent = self.data / 'converter-jobs' / uid(), self.data / 'converter-jobs' / uid()
        for folder in (stale, recent):
            folder.mkdir(); (folder / 'source.zip').write_bytes(b'old converter payload')
        for file in (stale, stale / 'source.zip'):
            os.utime(file, (self.old_at, self.old_at))
        self.storage.purge([], self.now, finalize=True)
        self.assertFalse(stale.exists())
        self.assertTrue(recent.exists())
        self.assertTrue(self.job_dir.exists())

    def test_preview_closed_wal_backup_creates_no_sidecars(self):
        folder = self.data / 'storage-backups' / 'release'
        folder.mkdir(parents=True)
        backup = folder / 'studio.sqlite3'
        with closing(sqlite3.connect(backup)) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('CREATE TABLE messages(text TEXT)')
            db.execute("INSERT INTO messages VALUES('expired data')"); db.commit()
        self.assertFalse(Path(str(backup) + '-wal').exists())
        before = self.fingerprint()
        self.storage.inspect([], self.now, finalize=True)
        self.assertEqual(before, self.fingerprint())

    def test_preview_zero_length_wal_without_shm_is_read_only(self):
        for file in self.storage.databases(self.home):
            Path(str(file) + '-wal').touch()
            self.assertFalse(Path(str(file) + '-shm').exists())
        before = self.fingerprint()
        result = self.storage.inspect(self.request, self.cutoff)
        self.assertGreater(result['bytes'], 10000)
        self.assertEqual(before, self.fingerprint())

    def test_preview_nonempty_wal_without_shm_is_still_rejected(self):
        file = self.home / 'state_5.sqlite'
        Path(str(file) + '-wal').write_bytes(b'nonempty-uncheckpointed-wal')
        before = self.fingerprint()
        with self.assertRaisesRegex(StorageError, 'WAL'):
            self.storage.inspect(self.request, self.cutoff)
        self.assertEqual(before, self.fingerprint())

    def test_finalizer_reclaims_already_empty_sqlite_pages_without_deleting_live_rows(self):
        history = self.home / 'thread_history_1.sqlite'
        with closing(sqlite3.connect(history)) as db:
            db.execute('PRAGMA secure_delete=ON')
            db.execute('INSERT INTO thread_items VALUES(?,?)', ('temporary-cache', 'discarded payload ' * 50000))
            db.commit()
            db.execute("DELETE FROM thread_items WHERE thread_id='temporary-cache'"); db.commit()
            self.assertGreater(db.execute('PRAGMA freelist_count').fetchone()[0], 0)
        result = self.storage.inspect([], self.now, finalize=True)
        self.assertGreater(result['bytes'], 500000)
        self.assertIn(self.owner, result['affectedUserIds'])
        result = self.storage.purge([], self.now, finalize=True)
        self.assertGreater(result['bytes'], 500000)
        self.assertEqual(self.rows(history, 'PRAGMA freelist_count'), [(0,)])
        self.assertEqual(len(self.rows(self.home / 'state_5.sqlite', 'SELECT id FROM threads')), 3)

    def test_retry_recovers_unowned_same_project_descendant_without_parent_edge(self):
        with closing(sqlite3.connect(self.home / 'state_5.sqlite')) as db:
            db.execute('DELETE FROM thread_spawn_edges'); db.commit()
        self.storage.purge(self.request, self.cutoff)
        self.assertFalse(self.paths[(self.home, self.child)].exists())
        self.assertEqual(self.rows(self.home / 'thread_history_1.sqlite', 'SELECT thread_id FROM thread_items'), [(self.keep_thread,)])


if __name__ == '__main__':
    unittest.main()
