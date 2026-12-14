"""Durable project state; credentials are never placed in a design workspace."""
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(os.environ.get('STUDIO_DATA', './data')).resolve()
PROJECTS = ROOT / 'projects'
DB = ROOT / 'studio.sqlite3'


@contextmanager
def connect():
    db = sqlite3.connect(DB, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    try:
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def init():
    PROJECTS.mkdir(parents=True, exist_ok=True)
    with connect() as db:
        db.executescript('''
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), title TEXT NOT NULL, thread_id TEXT, created REAL NOT NULL, updated REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS messages (seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL, project_id TEXT NOT NULL REFERENCES projects(id), role TEXT NOT NULL, text TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'completed', detail TEXT NOT NULL DEFAULT '', created REAL NOT NULL, UNIQUE(project_id,id));
        CREATE TABLE IF NOT EXISTS exports (project_id TEXT NOT NULL REFERENCES projects(id), version TEXT NOT NULL, report TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY(project_id,version));
        CREATE TABLE IF NOT EXISTS preferences (user_id TEXT PRIMARY KEY REFERENCES users(id), value TEXT NOT NULL);
        ''')
        db.execute("UPDATE messages SET status='interrupted' WHERE status IN ('running','streaming','sending')")
        db.execute('DELETE FROM sessions WHERE expires < ?', (time.time(),))
    from . import bridge
    bridge.init()
    from . import naming
    naming.bootstrap()
    from . import images
    images.init()
    from . import users
    users.init()


def uid():
    return str(uuid.uuid4())


def password_hash(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1, dklen=32)
    return f'scrypt:{salt.hex()}:{digest.hex()}'


def password_matches(password, encoded):
    try:
        method, salt, expected = encoded.split(':')
        if method != 'scrypt':
            return False
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1, dklen=32)
        return hmac.compare_digest(actual.hex(), expected)
    except (ValueError, TypeError):
        return False


def query(sql, args=(), one=False):
    with connect() as db:
        rows = db.execute(sql, args).fetchall()
    rows = [dict(r) for r in rows]
    return (rows[0] if rows else None) if one else rows


def execute(sql, args=()):
    with connect() as db:
        db.execute(sql, args)


def project(pid, user_id=None):
    if not re.fullmatch(r'[a-f0-9-]{36}', pid):
        raise ValueError('项目不存在')
    p = query('''SELECT p.*, COALESCE(n.mode,'manual') AS title_mode,
                 COALESCE(n.revision,0) AS title_revision FROM projects p
                 LEFT JOIN project_names n ON n.project_id=p.id WHERE p.id=?''', (pid,), one=True)
    if not p or (user_id is not None and p['user_id'] != user_id):
        raise ValueError('项目不存在')
    return p


def path(pid, relative=''):
    project(pid)
    root = PROJECTS / pid
    candidate = root / relative
    if Path(relative).is_absolute() or any(part in ('..', '') for part in Path(relative).parts):
        raise ValueError('非法文件路径')
    # Reject symlinks and hard links even when their targets happen to be in scope.
    for parent in [candidate, *candidate.parents]:
        if parent == PROJECTS:
            break
        if parent.is_symlink():
            raise ValueError('不允许符号链接')
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError('文件超出项目范围')
    if resolved.is_file() and resolved.stat().st_nlink > 1:
        raise ValueError('不允许硬链接')
    return resolved


def atomic_json(file, value):
    tmp = file.with_name(file.name + '.' + secrets.token_hex(4) + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(tmp, file)


def spec(pid):
    value = json.loads(path(pid, 'project.json').read_text('utf-8'))
    for key in ('width_mm', 'height_mm'):
        if type(value.get(key)) not in (int, float) or not 10 <= value[key] <= 1200:
            raise ValueError('成品尺寸必须在 10–1200 mm 之间')
    if type(value.get('bleed_mm')) not in (int, float) or not 0 <= value['bleed_mm'] <= 20:
        raise ValueError('出血必须在 0–20 mm 之间')
    w, h = value['width_mm'] + 2*value['bleed_mm'], value['height_mm'] + 2*value['bleed_mm']
    if w*h*(300/25.4)**2 > 80_000_000:
        raise ValueError('300 DPI 画布超过 8000 万像素，请拆分部件')
    return value


def message(pid, mid, role, text='', status='completed', detail='', append=False):
    with connect() as db:
        db.execute('INSERT OR IGNORE INTO messages (id,project_id,role,text,status,detail,created) VALUES (?,?,?,?,?,?,?)',
                   (mid, pid, role, '', status, detail, time.time()))
        clause = 'text=text || ?' if append else 'text=?'
        db.execute(f'UPDATE messages SET {clause},status=?,detail=? WHERE project_id=? AND id=?', (text, status, detail, pid, mid))
        db.execute('UPDATE projects SET updated=? WHERE id=?', (time.time(), pid))


def messages(pid):
    return query('SELECT id,role,text,status,detail,created FROM messages WHERE project_id=? ORDER BY seq', (pid,))


def files(pid):
    root = path(pid)
    result = []
    for dirname in ('source', 'design', 'preview', 'output', 'history', 'profiles'):
        directory = path(pid, dirname)
        if not directory.exists():
            continue
        for f in directory.rglob('*'):
            if len(result) >= 1000:
                break
            try:
                relative = f.relative_to(root).as_posix()
                safe = path(pid, relative)
                if safe.is_file() and not any(p.startswith('.') for p in f.relative_to(root).parts):
                    stat = safe.stat()
                    result.append({'path': relative, 'name': f.name, 'size': stat.st_size, 'modified': stat.st_mtime})
            except (ValueError, OSError):
                continue
    return sorted(result, key=lambda f: (f['path'].split('/')[0], -f['modified']))
