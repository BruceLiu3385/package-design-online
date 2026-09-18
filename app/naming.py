"""Sidebar names are metadata: manual names never rewrite design files."""
import json
import re
import unicodedata
from . import store as s

DEFAULTS = ('未命名包装项目', '未命名项目', '新的包装项目', '新建项目', '')
PRIORITY = {'pending': -1, 'message': 0, 'attachment': 1, 'design': 2}


def normalize(title):
    if not isinstance(title, str):
        raise ValueError('请输入项目名称')
    title = ' '.join(title.split())
    if not title or len(title) > 100 or any(unicodedata.category(ch) in ('Cc', 'Cf') for ch in title):
        raise ValueError('项目名称须为 1–100 个字符，不含控制字符')
    return title


def bootstrap():
    with s.connect() as db:
        db.execute('''CREATE TABLE IF NOT EXISTS project_names (
          project_id TEXT PRIMARY KEY REFERENCES projects(id), mode TEXT NOT NULL,
          source TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0)''')
        for row in db.execute('SELECT id,title FROM projects').fetchall():
            db.execute('INSERT OR IGNORE INTO project_names VALUES (?,?,?,0)',
                       (row['id'], 'auto' if row['title'] in DEFAULTS else 'manual', 'pending'))
    # Recover existing unnamed projects from their already-generated design title.
    for row in s.query("SELECT project_id FROM project_names WHERE mode='auto'"):
        refresh(row['project_id'])


def initialize(pid, title):
    s.execute('INSERT OR IGNORE INTO project_names VALUES (?,?,?,0)',
              (pid, 'auto' if title in DEFAULTS else 'manual', 'pending'))


def apply(pid, title, source='manual'):
    title = normalize(title)
    with s.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        project = db.execute('SELECT * FROM projects WHERE id=?', (pid,)).fetchone()
        if not project:
            raise ValueError('项目不存在')
        meta = db.execute('SELECT * FROM project_names WHERE project_id=?', (pid,)).fetchone()
        mode = meta['mode'] if meta else ('auto' if project['title'] in DEFAULTS else 'manual')
        revision = meta['revision'] if meta else 0
        previous_source = meta['source'] if meta else 'pending'
        if source != 'manual':
            if mode == 'manual' or title in DEFAULTS or PRIORITY[source] < PRIORITY.get(previous_source, -1):
                return False
            if title == project['title'] and source == previous_source:
                return False
        db.execute('UPDATE projects SET title=? WHERE id=?', (title, pid))
        db.execute('INSERT OR REPLACE INTO project_names VALUES (?,?,?,?)',
                   (pid, 'manual' if source == 'manual' else 'auto', source, revision + 1))
    return True


def candidate(pid):
    # Size and path checks apply even to model-authored metadata.
    try:
        file = s.path(pid, 'project.json')
        if file.is_file() and file.stat().st_size <= 256 * 1024:
            spec = json.loads(file.read_text('utf-8'))
            title = normalize(spec.get('title') if isinstance(spec, dict) else None)
            if title not in DEFAULTS:
                return title, 'design'
    except (OSError, ValueError, TypeError):
        pass
    try:
        sources = sorted(s.path(pid, 'source').glob('*'), key=lambda f: f.name)
        for file in sources[:100]:
            if file.suffix.lower() not in ('.doc', '.docx', '.txt', '.pdf'):
                continue
            title = re.sub(r'^[a-f0-9]{8}_', '', file.stem)
            title = re.sub(r'[-_\s]*\d{1,2}[.月/-]\d{1,2}日?$', '', title).strip()
            if re.fullmatch(r'(?:image|img|scan|document|附件|文档|参考|print|review|dimensions)[\d _-]*', title, re.I):
                continue
            return normalize(title[:40]), 'attachment'
    except (OSError, ValueError):
        pass
    row = s.query("SELECT text FROM messages WHERE project_id=? AND role='user' AND status!='failed' ORDER BY seq LIMIT 1", (pid,), one=True)
    if row:
        title = re.split(r'[\n。！？!?]', row['text'], maxsplit=1)[0]
        title = re.sub(r'^(?:目标[：:]\s*|请帮我|帮我|请)', '', title).strip()
        # A generic attachment request has no product identity; keep waiting for
        # its document/design title rather than using a misleading boilerplate.
        if title and not re.match(r'(根据|按照|查看|参考|给我|检查|基于|继续|生成|请)', title):
            try:
                return normalize(title[:28]), 'message'
            except ValueError:
                pass
    return None


def refresh(pid):
    meta = s.query('SELECT mode FROM project_names WHERE project_id=?', (pid,), one=True)
    if meta and meta['mode'] == 'manual':
        return False
    value = candidate(pid)
    return apply(pid, *value) if value else False
