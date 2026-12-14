"""Exact-project native history reclamation. Callers must stop affected RPCs first.

No service control, account changes, or writes to the application database occur
here. Paths come from fixed roots and verified database ownership, never clients.
"""
from contextlib import closing, contextmanager
from pathlib import Path
import datetime as dt
import json
import math
import os
import re
import shutil
import sqlite3
import stat
import time


UUID = re.compile(r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}\Z")
USER_ID = re.compile(r"(?:[a-f0-9]{32}|[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12})\Z")
NATIVE_DB = re.compile(r"(?:state|thread_history|goals|queue|memories|logs)_?\d*\.sqlite\Z")


class StorageError(ValueError):
    pass


def quote(value):
    return '"' + value.replace('"', '""') + '"'


@contextmanager
def readonly(file):
    # A quiescent WAL-format backup can have no sidecars. immutable mode avoids
    # SQLite creating fresh WAL/SHM files merely to inspect that snapshot.
    wal, shm = Path(str(file) + '-wal'), Path(str(file) + '-shm')
    has_frames = wal.exists() and wal.stat().st_size > 0
    # A zero-length WAL contains no transactions to replay; it is equivalent to
    # an absent WAL even if a previous checkpoint left that empty file behind.
    if has_frames and not shm.exists():
        raise StorageError('历史数据库仍有未完成的 WAL 状态')
    uri = file.as_uri() + ('?mode=ro' if has_frames else '?mode=ro&immutable=1')
    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA query_only=ON')
        yield db


def tables(db):
    return {r['name']: r['sql'] or '' for r in db.execute(
        "SELECT name,sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}


def columns(db, table):
    return {r[1] for r in db.execute('PRAGMA table_info(' + quote(table) + ')')}


def stamp(value):
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            result = float(value)
            return result / 1000 if result > 1e12 else result
        return dt.datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
    except (ValueError, TypeError, AttributeError, OverflowError):
        raise StorageError('无法确认历史活动时间')


class NativeStorage:
    def __init__(self, data_root, legacy_home=None, backups=None, excluded_users=None):
        self.data = Path(data_root).absolute()
        self.legacy = Path(legacy_home).absolute() if legacy_home is not None else None
        # Only project-scoped copies are handled, never a guessed whole archive.
        self.backups = Path(backups).absolute() if backups is not None else self.data / 'storage-backups'
        self.web_db = self.data / 'studio.sqlite3'
        self.excluded_users = set(excluded_users or ())

    def checked(self, file, base):
        file, base = Path(file).absolute(), Path(base).absolute()
        if file != base and base not in file.parents:
            raise StorageError('清理路径超出应用范围')
        for part in (file, *file.parents):
            if part.is_symlink():
                raise StorageError('清理拒绝符号链接')
        if not file.exists():
            return None
        info = file.lstat()
        if file != base and os.path.ismount(file):
            raise StorageError('清理拒绝挂载目录')
        if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            raise StorageError('清理拒绝特殊文件')
        if stat.S_ISREG(info.st_mode) and info.st_nlink != 1:
            raise StorageError('清理拒绝共享硬链接')
        if file.resolve() != file:
            raise StorageError('清理路径解析不一致')
        return info

    def tree(self, target, base):
        result, pending = [], [Path(target)]
        while pending:
            file = pending.pop()
            info = self.checked(file, base)
            if info is None:
                continue
            result.append((file, info))
            if stat.S_ISDIR(info.st_mode):
                pending.extend(file.iterdir())
        return result

    def remove(self, target, base):
        entries = self.tree(target, base)
        result = {'files': 0, 'bytes': 0}
        for file, old in sorted(entries, key=lambda item: len(item[0].parts), reverse=True):
            current = self.checked(file, base)
            if current is None:
                continue
            if (old.st_ino, old.st_dev) != (current.st_ino, current.st_dev):
                raise StorageError('清理文件在检查后发生变化')
            if stat.S_ISDIR(current.st_mode):
                file.rmdir()
            else:
                result['files'] += 1
                result['bytes'] += current.st_size
                file.unlink()
        return result

    def request(self, projects, cutoff):
        if not isinstance(cutoff, (int, float)) or isinstance(cutoff, bool) or not math.isfinite(cutoff) or cutoff <= 0 or cutoff > time.time() + 60:
            raise StorageError('清理截止时间无效')
        if not isinstance(projects, list) or len(projects) > 10000:
            raise StorageError('清理项目列表无效')
        result = []
        for project in projects:
            if not isinstance(project, dict) or not UUID.fullmatch(str(project.get('id', ''))) or not USER_ID.fullmatch(str(project.get('user_id', ''))):
                raise StorageError('清理项目或使用者标识无效')
            if project['user_id'] in self.excluded_users:
                raise StorageError('清理使用者仍受运行状态保护')
            thread = project.get('thread_id')
            if thread is not None and not UUID.fullmatch(str(thread)):
                raise StorageError('清理线程标识无效')
            jobs = project.get('job_ids', [])
            if not isinstance(jobs, list) or any(not isinstance(job, str) or not UUID.fullmatch(job) for job in jobs):
                raise StorageError('清理转换任务标识无效')
            result.append({**project, 'thread_id': thread, 'job_ids': list(set(jobs))})
        if len({p['id'] for p in result}) != len(result):
            raise StorageError('清理项目重复')
        return result

    def web_rows(self):
        if self.checked(self.web_db, self.data) is None:
            raise StorageError('应用数据库不存在')
        with readonly(self.web_db) as db:
            if not {'id', 'user_id', 'thread_id', 'created', 'updated'} <= columns(db, 'projects'):
                raise StorageError('应用项目数据库结构无法安全识别')
            return [dict(row) for row in db.execute('SELECT * FROM projects')]

    def validate_web(self, projects, cutoff, live):
        wanted = {p['id']: p for p in projects}
        selected_threads = {p['thread_id'] for p in projects if p['thread_id']}
        for row in live:
            if row['id'] not in wanted and row['thread_id'] in selected_threads:
                raise StorageError('原生线程仍被其他项目使用')
        with readonly(self.web_db) as db:
            schema = tables(db)
            for project in projects:
                row = next((r for r in live if r['id'] == project['id']), None)
                if row is None or row['user_id'] != project['user_id'] or row['thread_id'] != project['thread_id']:
                    raise StorageError('清理项目归属或线程已变更')
                values = [row['created'], row['updated']]
                for table in ('messages', 'exports', 'generated_images', 'converter_jobs'):
                    if table not in schema:
                        continue
                    cols = columns(db, table)
                    if 'project_id' not in cols:
                        raise StorageError('应用历史数据库结构无法安全识别')
                    for col in ('created', 'updated', 'completed'):
                        if col in cols:
                            values.append(db.execute('SELECT MAX(' + quote(col) + ') FROM ' + quote(table) + ' WHERE project_id=?', (project['id'],)).fetchone()[0])
                    if 'status' in cols and db.execute('SELECT 1 FROM ' + quote(table) + " WHERE project_id=? AND status IN ('running','streaming','sending','starting','retrying','queued','pending') LIMIT 1", (project['id'],)).fetchone():
                        raise StorageError('清理项目仍有运行或等待中的任务')
                if any(stamp(value) >= cutoff for value in values if value is not None):
                    raise StorageError('清理项目近期仍有活动')
                actual_jobs = {r[0] for r in db.execute('SELECT id FROM converter_jobs WHERE project_id=?', (project['id'],))} if 'converter_jobs' in schema else set()
                if not set(project['job_ids']) <= actual_jobs:
                    raise StorageError('转换任务归属已变更')
                project['job_ids'] = sorted(actual_jobs)

    def homes(self):
        result = []
        root = self.data / 'user-runtimes'
        self.checked(root, self.data)
        for home in root.iterdir() if root.exists() else []:
            if USER_ID.fullmatch(home.name):
                if home.name in self.excluded_users:
                    continue
                self.checked(home, self.data)
                if not home.is_dir():
                    raise StorageError('使用者运行目录无效')
                result.append((home, home.name))
        if self.legacy is not None and self.legacy not in {item[0] for item in result}:
            self.checked(self.legacy, self.legacy)
            if self.legacy.exists():
                result.append((self.legacy, None))
        return result

    def databases(self, home):
        self.checked(home, home)
        result = []
        for file in home.iterdir() if home.exists() else []:
            if NATIVE_DB.fullmatch(file.name):
                self.checked(file, home)
                for suffix in ('-wal', '-shm'):
                    self.checked(Path(str(file) + suffix), home)
                result.append(file)
        return sorted(result)

    def metadata(self, home):
        records, rollouts = {}, {}
        for file in self.databases(home):
            with readonly(file) as db:
                schema = tables(db)
                if 'threads' in schema:
                    if not {'id', 'cwd', 'rollout_path'} <= columns(db, 'threads'):
                        raise StorageError('原生会话数据库结构无法安全识别')
                    for row in db.execute('SELECT * FROM threads'):
                        if UUID.fullmatch(str(row['id'])):
                            records[row['id']] = dict(row)
                if 'thread_spawn_edges' in schema:
                    if not {'parent_thread_id', 'child_thread_id'} <= columns(db, 'thread_spawn_edges'):
                        raise StorageError('原生子会话结构无法安全识别')
                    for parent, child in db.execute('SELECT parent_thread_id,child_thread_id FROM thread_spawn_edges'):
                        if UUID.fullmatch(str(parent)) and UUID.fullmatch(str(child)):
                            records.setdefault(child, {'id': child})['parent_thread_id'] = parent
        for folder in (home / 'sessions', home / 'archived_sessions'):
            for file, info in self.tree(folder, home):
                if not stat.S_ISREG(info.st_mode) or file.suffix != '.jsonl':
                    continue
                with file.open('rb') as stream:
                    line = stream.readline(1024 * 1024 + 1)
                if len(line) > 1024 * 1024:
                    raise StorageError('原生会话元数据过大')
                try:
                    row = json.loads(line)
                except (ValueError, UnicodeDecodeError):
                    raise StorageError('原生会话元数据无法识别')
                item = row.get('payload', {}) if isinstance(row, dict) and row.get('type') == 'session_meta' else {}
                thread = item.get('id')
                if not isinstance(thread, str) or not UUID.fullmatch(thread):
                    continue
                if not isinstance(item.get('cwd'), str):
                    raise StorageError('原生会话缺少工作目录')
                record = records.setdefault(thread, {'id': thread, 'cwd': item['cwd']})
                if record.get('cwd') != item['cwd']:
                    raise StorageError('原生会话工作目录不一致')
                rollouts.setdefault(thread, []).append(file)
        return records, rollouts

    def home_plan(self, home, owned, live, orphan_ids, cutoff):
        metadata, rollouts = self.metadata(home)
        ids = {p['id'] for p in owned} | orphan_ids
        workspaces = {self.data / 'projects' / pid for pid in ids}
        live_threads = {p['thread_id'] for p in live if p['thread_id']}
        threads = {p['thread_id'] for p in owned if p['thread_id']}
        for thread, record in metadata.items():
            cwd = Path(record.get('cwd', ''))
            if thread in threads and cwd not in workspaces:
                raise StorageError('原生会话工作目录与项目不一致')
            if thread in live_threads - threads and cwd in workspaces:
                raise StorageError('工作目录仍被其他项目会话使用')
            if cwd in workspaces and thread not in live_threads:
                # An exact private project cwd also covers a retry after its
                # parent/edge rows were removed by an earlier partial cleanup.
                threads.add(thread)
        changed = True
        while changed:
            changed = False
            for thread, record in metadata.items():
                if thread not in threads and thread not in live_threads and record.get('parent_thread_id') in threads and Path(record.get('cwd', '')) in workspaces:
                    threads.add(thread)
                    changed = True
        targets = set()
        for thread in threads:
            targets.add(home / 'generated_images' / thread)
            targets.add(home / 'thread-writer-locks' / (thread + '.lock'))
            targets.update(rollouts.get(thread, []))
            record = metadata.get(thread, {})
            for field in ('created_at', 'updated_at', 'created_at_ms', 'updated_at_ms', 'recency_at', 'recency_at_ms'):
                if record.get(field) is not None and stamp(record[field]) >= cutoff:
                    raise StorageError('原生会话近期仍有活动')
            expected = record.get('rollout_path')
            if expected and Path(expected).exists() and Path(expected) not in set(rollouts.get(thread, [])):
                raise StorageError('原生会话文件与线程元数据不一致')
        snapshots = home / 'shell_snapshots'
        self.checked(snapshots, home)
        for file in snapshots.iterdir() if snapshots.exists() else []:
            if any(re.fullmatch(re.escape(thread) + r'(?:\.[^/\\]+)?\.sh', file.name) for thread in threads):
                targets.add(file)
        for target in targets:
            self.tree(target, home)
        # Validate schema and JSONL before any deletion starts.
        estimates = sum(self.db_plan(file, threads)[1] for file in self.databases(home)) if threads else 0
        index_bytes = 0
        for name in ('history.jsonl', 'session_index.jsonl'):
            index = self.index_plan(home / name, home, threads)
            if index:
                index_bytes += index[1]
        if not estimates and not index_bytes and not any(target.exists() for target in targets):
            threads = set()
        return {'home': home, 'threads': threads, 'targets': targets, 'indexedBytes': estimates}

    def db_plan(self, file, threads):
        operations, estimated = [], 0
        if not threads:
            return operations, estimated
        placeholders, args = ','.join('?' for _ in threads), tuple(sorted(threads))
        with readonly(file) as db:
            schema = tables(db)
            fts = {name for name, sql in schema.items() if re.search(r'\bUSING\s+fts[345]\b', sql, re.I)}
            shadows = {name for name in schema if any(name.startswith(base + '_') for base in fts)}
            for table, sql in schema.items():
                if table in shadows:
                    continue
                cols = columns(db, table)
                key = 'thread_id' if 'thread_id' in cols else 'id' if table == 'threads' and 'id' in cols else 'job_key' if table == 'jobs' and 'job_key' in cols else None
                if table == 'threads' and key is None:
                    raise StorageError('原生会话主键无法安全识别')
                if table in fts:
                    external = re.search(r"\bcontent\s*=\s*['\"]([^'\"]+)['\"]", sql, re.I)
                    if external and external.group(1) in schema and ('thread_id' in columns(db, external.group(1)) or external.group(1) == 'threads'):
                        operations.append(('fts', table, None, None))
                        continue
                    if key is None:
                        raise StorageError('原生全文索引归属无法安全识别')
                if key:
                    where = quote(key) + ' IN (' + placeholders + ')'
                    operations.append(('delete', table, where, args))
                    payload = [c for c in cols if c not in ('id', 'thread_id')]
                    if payload:
                        expression = '+'.join('COALESCE(length(CAST(' + quote(c) + ' AS BLOB)),0)' for c in payload)
                        estimated += db.execute('SELECT COALESCE(SUM(' + expression + '),0) FROM ' + quote(table) + ' WHERE ' + where, args).fetchone()[0]
                elif table == 'thread_spawn_edges':
                    if not {'parent_thread_id', 'child_thread_id'} <= cols:
                        raise StorageError('原生子会话归属无法安全识别')
                    operations.append(('delete', table, 'parent_thread_id IN (' + placeholders + ') OR child_thread_id IN (' + placeholders + ')', args + args))
            # Referencing project roots/idempotency rows are removed only when
            # the last thread in their native project has been deleted.
        return operations, estimated

    def index_plan(self, file, home, threads):
        if self.checked(file, home) is None:
            return None
        kept, removed = [], 0
        with file.open('rb') as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                except (ValueError, UnicodeDecodeError):
                    raise StorageError('原生历史索引无法安全识别')
                if not isinstance(row, dict):
                    raise StorageError('原生历史索引无法安全识别')
                if any(row.get(key) in threads for key in ('id', 'thread_id', 'threadId', 'session_id')):
                    removed += len(line)
                else:
                    kept.append(line)
        return kept, removed

    def orphan_ids(self, live, homes, cutoff):
        before = min(cutoff, time.time() - 86400)
        owned = {p['id'] for p in live}
        result, candidates = set(), {}
        root = self.data / 'projects'
        self.checked(root, self.data)
        for file in root.iterdir() if root.exists() else []:
            if UUID.fullmatch(file.name) and file.name not in owned:
                candidates[file.name] = {'targets': [(file, self.data)], 'stamps': [], 'associated': False}
        for home, _uid in homes:
            records, rollouts = self.metadata(home)
            live_threads = {p['thread_id'] for p in live if p['thread_id']}
            for thread, row in records.items():
                cwd = Path(row.get('cwd', ''))
                if cwd.parent != root or not UUID.fullmatch(cwd.name) or cwd.name in owned or thread in live_threads:
                    continue
                candidate = candidates.setdefault(cwd.name, {'targets': [(cwd, self.data)], 'stamps': [], 'associated': False})
                candidate['associated'] = True
                candidate['targets'].extend((p, home) for p in rollouts.get(thread, []))
                candidate['targets'].append((home / 'generated_images' / thread, home))
                for name in ('created_at', 'updated_at', 'created_at_ms', 'updated_at_ms'):
                    if row.get(name) is not None:
                        candidate['stamps'].append(stamp(row[name]))
        for pid, candidate in candidates.items():
            # While a user runtime is protected, an otherwise unowned folder
            # may still belong to it. Only idle-home evidence can establish an
            # owner; defer bare orphan folders until all runtimes are idle.
            if self.excluded_users and not candidate['associated']:
                continue
            entries = [entry for target, base in candidate['targets'] for entry in self.tree(target, base)]
            if entries and all(info.st_mtime < before for _file, info in entries) and all(value < before for value in candidate['stamps']):
                result.add(pid)
        return result

    def plan(self, projects, cutoff, finalize):
        projects = self.request(projects, cutoff)
        live = self.web_rows()
        self.validate_web(projects, cutoff, live)
        homes = self.homes()
        orphans = self.orphan_ids(live, homes, cutoff) if finalize else set()
        targets = {(self.data / 'projects' / p['id'], self.data) for p in projects}
        targets.update((self.data / 'projects' / pid, self.data) for pid in orphans)
        for project in projects:
            targets.update((self.data / 'converter-jobs' / job, self.data) for job in project['job_ids'])
        if finalize and not self.excluded_users:
            # Former UI deletion could remove a converter row while leaving
            # its private payload directory. Only unowned, fully aged jobs are
            # eligible; no metadata is guessed from their file contents.
            jobs_root = self.data / 'converter-jobs'
            self.checked(jobs_root, self.data)
            with readonly(self.web_db) as db:
                known_jobs = {r[0] for r in db.execute('SELECT id FROM converter_jobs')} if 'converter_jobs' in tables(db) else set()
            for folder in jobs_root.iterdir() if jobs_root.exists() else []:
                if UUID.fullmatch(folder.name) and folder.name not in known_jobs:
                    entries = self.tree(folder, self.data)
                    if entries and all(info.st_mtime < min(cutoff, time.time() - 86400) for _file, info in entries):
                        targets.add((folder, self.data))
        # Scoped backup trees have an unambiguous project owner. Raw DB/tar
        # snapshots are intentionally left for a privileged, schema-aware job.
        self.checked(self.backups, self.backups)
        for pid in {p['id'] for p in projects} | orphans:
            for file in (self.backups / 'projects' / pid, self.backups / pid):
                targets.add((file, self.backups))
        for project in projects:
            targets.update((self.backups / 'converter-jobs' / job, self.backups) for job in project['job_ids'])
        if finalize:
            content_tables = {'projects', 'messages', 'exports', 'generated_images', 'threads',
                              'thread_items', 'thread_turns', 'thread_goals', 'queued_items', 'stage1_outputs', 'logs'}
            for file, info in self.tree(self.backups, self.backups):
                if not stat.S_ISREG(info.st_mode) or file.suffix not in {'.sqlite', '.sqlite3', '.db'}:
                    continue
                with readonly(file) as db:
                    contentful = any(db.execute('SELECT 1 FROM ' + quote(table) + ' LIMIT 1').fetchone() is not None
                                     for table in set(tables(db)) & content_tables)
                if contentful:
                    targets.add((file, self.backups))
                    for suffix in ('-wal', '-shm'):
                        targets.add((Path(str(file) + suffix), self.backups))
        targets = {(file, base) for file, base in targets
                   if not any((parent, base) in targets for parent in file.parents)}
        home_plans, affected = [], set()
        for home, uid in homes:
            selected = projects if uid is None else [p for p in projects if p['user_id'] == uid]
            item = self.home_plan(home, selected, live, orphans, cutoff)
            item['reclaimBytes'] = 0
            if finalize:
                for file in self.databases(home):
                    with readonly(file) as db:
                        item['reclaimBytes'] += db.execute('PRAGMA freelist_count').fetchone()[0] * db.execute('PRAGMA page_size').fetchone()[0]
            if item['threads'] or item['reclaimBytes']:
                home_plans.append(item)
                if uid:
                    affected.add(uid)
        count, size = 0, 0
        for file, base in targets:
            for _path, info in self.tree(file, base):
                if stat.S_ISREG(info.st_mode):
                    count += 1
                    size += info.st_size
        for item in home_plans:
            size += item['indexedBytes'] + item['reclaimBytes']
            for file in item['targets']:
                for _path, info in self.tree(file, item['home']):
                    if stat.S_ISREG(info.st_mode):
                        count += 1
                        size += info.st_size
            for name in ('history.jsonl', 'session_index.jsonl'):
                index = self.index_plan(item['home'] / name, item['home'], item['threads'])
                if index:
                    size += index[1]
        return {'targets': targets, 'homes': home_plans, 'files': count, 'bytes': size,
                'affectedUserIds': sorted(affected), 'orphanProjects': len(orphans),
                'pendingCleanup': bool(finalize and self.excluded_users),
                'legacyAffected': any(p['home'] == self.legacy for p in home_plans)}

    def inspect(self, projects, cutoff, finalize=False):
        plan = self.plan(projects, cutoff, finalize)
        return {key: plan[key] for key in ('files', 'bytes', 'affectedUserIds', 'orphanProjects', 'legacyAffected', 'pendingCleanup')}

    def prune_db(self, file, home, threads, reclaim=False):
        operations, _estimated = self.db_plan(file, threads)
        if not operations and not reclaim:
            return {'bytes': 0, 'pendingNativeReclaim': False}
        previous = self.checked(file, home)
        before = previous.st_size + sum(p.stat().st_size for p in (Path(str(file) + '-wal'),) if p.exists())
        with closing(sqlite3.connect(file, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA secure_delete=ON')
            db.execute('PRAGMA foreign_keys=ON')
            schema = tables(db)
            native_projects = set()
            if threads and 'threads' in schema and 'project_id' in columns(db, 'threads'):
                native_projects = {r[0] for r in db.execute('SELECT DISTINCT project_id FROM threads WHERE id IN (' + ','.join('?' for _ in threads) + ') AND project_id IS NOT NULL', tuple(threads))}
            # Deferred foreign keys allow all thread children to be pruned in a
            # single transaction even when schema declaration order differs.
            db.execute('PRAGMA defer_foreign_keys=ON')
            for kind, table, where, args in sorted(operations, key=lambda item: (item[0] == 'fts', item[1] == 'threads')):
                if kind == 'delete':
                    db.execute('DELETE FROM ' + quote(table) + ' WHERE ' + where, args)
                else:
                    db.execute('INSERT INTO ' + quote(table) + '(' + quote(table) + ") VALUES('rebuild')")
            for pid in native_projects:
                if db.execute('SELECT 1 FROM threads WHERE project_id=? LIMIT 1', (pid,)).fetchone():
                    continue
                for table in ('project_roots', 'project_idempotency_keys'):
                    if table in schema and 'project_id' in columns(db, table):
                        db.execute('DELETE FROM ' + quote(table) + ' WHERE project_id=?', (pid,))
                if 'projects' in schema and 'id' in columns(db, 'projects'):
                    db.execute('DELETE FROM projects WHERE id=?', (pid,))
            db.commit()
            db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            free = db.execute('PRAGMA freelist_count').fetchone()[0]
            mode = db.execute('PRAGMA auto_vacuum').fetchone()[0]
            if free and mode == 2:
                deadline = time.monotonic() + 15
                while free and time.monotonic() < deadline:
                    db.execute('PRAGMA incremental_vacuum(4096)').fetchall()
                    db.commit()
                    db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
                    current = db.execute('PRAGMA freelist_count').fetchone()[0]
                    if current >= free:
                        break
                    free = current
            elif free and shutil.disk_usage(file.parent).free > file.stat().st_size * 2 + 64 * 1024 * 1024:
                db.execute('PRAGMA auto_vacuum=INCREMENTAL')
                db.execute('VACUUM')
                db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            pending = db.execute('PRAGMA freelist_count').fetchone()[0] > 0
            if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise StorageError('原生数据库完整性检查失败')
        # Opening a WAL DB as a privileged account must not leave its user's
        # sidecars owned by root.
        if hasattr(os, 'chown'):
            for suffix in ('-wal', '-shm'):
                sidecar = Path(str(file) + suffix)
                info = self.checked(sidecar, home)
                if info is not None:
                    os.chown(sidecar, previous.st_uid, previous.st_gid)
                    os.chmod(sidecar, stat.S_IMODE(previous.st_mode))
        after = file.stat().st_size + sum(p.stat().st_size for p in (Path(str(file) + '-wal'),) if p.exists())
        return {'bytes': max(0, before - after), 'pendingNativeReclaim': pending}

    def purge(self, projects, cutoff, finalize=False):
        plan = self.plan(projects, cutoff, finalize)
        result = {'files': 0, 'bytes': 0, 'orphanProjects': plan['orphanProjects'], 'affectedUserIds': plan['affectedUserIds'], 'pendingNativeReclaim': False, 'pendingCleanup': plan['pendingCleanup']}
        # All paths, owners, indexes and schemas were validated before mutation.
        for item in plan['homes']:
            home, threads = item['home'], item['threads']
            for file in self.databases(home):
                reclaimed = self.prune_db(file, home, threads, reclaim=bool(item['reclaimBytes']))
                result['bytes'] += reclaimed['bytes']
                result['pendingNativeReclaim'] |= reclaimed['pendingNativeReclaim']
            for name in ('history.jsonl', 'session_index.jsonl'):
                file = home / name
                index = self.index_plan(file, home, threads)
                if index and index[1]:
                    info = self.checked(file, home)
                    temporary = file.with_name(file.name + '.retention-new')
                    if temporary.exists() or temporary.is_symlink():
                        raise StorageError('原生索引已有未完成的清理文件')
                    try:
                        with temporary.open('xb') as stream:
                            stream.writelines(index[0]); stream.flush(); os.fsync(stream.fileno())
                        os.chmod(temporary, stat.S_IMODE(info.st_mode))
                        if hasattr(os, 'chown'):
                            os.chown(temporary, info.st_uid, info.st_gid)
                        os.replace(temporary, file)
                        result['bytes'] += index[1]
                    finally:
                        temporary.unlink(missing_ok=True)
            for target in item['targets']:
                removed = self.remove(target, home)
                for key in ('files', 'bytes'):
                    result[key] += removed[key]
        for target, base in plan['targets']:
            removed = self.remove(target, base)
            for key in ('files', 'bytes'):
                result[key] += removed[key]
        return result
