"""Version-bound Illustrator jobs and dedicated, revocable device credentials.

The worker receives a validated print PDF, never a remote script or shell command.
Its token is scoped to one website account's conversion queue, not general APIs.
"""
import asyncio
import hashlib
import json
import math
import os
import secrets
import time
from pathlib import Path

import fitz
from PIL import Image, ImageChops, ImageStat
from pypdf import PdfReader
from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from . import store as s

router = APIRouter()
MAX_AI = 50 * 1024 * 1024
LEASE_SECONDS = 180
sockets = {}
result_locks = {}
on_change = None


def init():
    with s.connect() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS converter_pairings (
          code_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS converter_devices (
          id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), name TEXT NOT NULL,
          token_hash TEXT UNIQUE NOT NULL, created REAL NOT NULL, last_seen REAL NOT NULL DEFAULT 0,
          revoked INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS converter_jobs (
          id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), project_id TEXT NOT NULL REFERENCES projects(id),
          version TEXT NOT NULL, status TEXT NOT NULL, source_sha256 TEXT NOT NULL, device_id TEXT,
          lease_hash TEXT, lease_until REAL NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0,
          progress TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '', result_sha256 TEXT,
          created REAL NOT NULL, updated REAL NOT NULL, UNIQUE(project_id,version));
        CREATE INDEX IF NOT EXISTS converter_job_queue ON converter_jobs(user_id,status,created);
        ''')
        db.execute('DELETE FROM converter_pairings WHERE expires < ?', (time.time(),))


def digest(value):
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


def job_path(jid, name):
    # Job identifiers come from the database; no user-provided file names are used.
    import re
    if not re.fullmatch(r'[a-f0-9-]{36}', jid):
        raise ValueError('转换任务不存在')
    root = s.ROOT / 'converter-jobs' / jid
    root.mkdir(parents=True, exist_ok=True)
    return root / name


def public_job(job):
    return {k: job[k] for k in ('id', 'project_id', 'version', 'status', 'progress', 'error', 'created', 'updated', 'attempts')}


def jobs_for(pid):
    return [public_job(j) for j in s.query('SELECT * FROM converter_jobs WHERE project_id=? ORDER BY created DESC LIMIT 30', (pid,))]


def update_report(job, status, detail, native=None):
    """Update only this immutable export version. Never promote an older version."""
    pid, version = job['project_id'], job['version']
    with s.connect() as db:
        row = db.execute('SELECT report FROM exports WHERE project_id=? AND version=?', (pid, version)).fetchone()
        report = json.loads(row['report'])
        for item in report['deliverables']:
            if item['kind'] == 'native_ai':
                item.update(status=status, detail=detail, file='native-print.ai' if native else None, job_id=job['id'])
        report['delivery_complete'] = bool(native) and report['status'] != 'FAILED'
        if native:
            report['native_ai'] = native
            for name in ('native-print.ai', 'illustrator-report.json'):
                report['files'][name] = f'output/{version}/{name}'
        s.atomic_json(s.path(pid, f'output/{version}/print-report.json'), report)
        s.atomic_json(s.path(pid, f'output/{version}/delivery-manifest.json'), {
            'target': '3 PDFs + 1 native Illustrator AI', 'complete': report['delivery_complete'],
            'deliverables': report['deliverables'], 'editable_source': 'editable-source.svg',
            'native_ai_method': 'Illustrator saves and reopens an outlined CMYK print PDF; original authoring layers are not reconstructed.'})
        latest = db.execute('SELECT version FROM exports WHERE project_id=? ORDER BY created DESC LIMIT 1', (pid,)).fetchone()
        if latest['version'] == version:
            s.atomic_json(s.path(pid, 'output/latest.json'), report)
        db.execute('UPDATE exports SET report=? WHERE project_id=? AND version=?', (json.dumps(report, ensure_ascii=False), pid, version))
    return report


def enqueue(pid, version=None, retry=False):
    p = s.project(pid)
    saved = s.query('SELECT * FROM exports WHERE project_id=? ' + ('AND version=?' if version else 'ORDER BY created DESC LIMIT 1'), (pid, version) if version else (pid,), one=True)
    if not saved:
        raise ValueError('请先导出三份 PDF')
    report = json.loads(saved['report'])
    if report['status'] == 'FAILED':
        raise ValueError('请先处理印刷稿未通过的检查，再导出并转换 AI')
    source = s.path(pid, f"output/{saved['version']}/print-CMYK.pdf")
    data = source.read_bytes()
    if len(data) > MAX_AI or digest(data) != report['sha256']:
        raise ValueError('印刷 PDF 已变化或超过 50 MB，请重新导出')
    now = time.time()
    with s.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        old = db.execute('SELECT * FROM converter_jobs WHERE project_id=? AND version=?', (pid, saved['version'])).fetchone()
        if old and not (retry and old['status'] == 'failed'):
            return public_job(dict(old))
        if old:
            jid = old['id']
            db.execute("UPDATE converter_jobs SET status='queued',attempts=0,error='',progress='',lease_hash=NULL,device_id=NULL,updated=? WHERE id=?", (now, jid))
        else:
            jid = s.uid()
            job_path(jid, 'source.pdf').write_bytes(data)
            db.execute('INSERT INTO converter_jobs (id,user_id,project_id,version,status,source_sha256,created,updated) VALUES (?,?,?,?,?,?,?,?)', (jid, p['user_id'], pid, saved['version'], 'queued', digest(data), now, now))
    job = s.query('SELECT * FROM converter_jobs WHERE id=?', (jid,), one=True)
    update_report(job, 'queued', '等待独立 Windows 转换器领取；文字转曲，保留矢量对象，原始 SVG 随包提供。')
    return public_job(job)


def authenticate(headers):
    auth = headers.get('authorization', '')
    if not auth.startswith('Bearer ') or len(auth) > 160:
        raise HTTPException(401, '转换器未配对或已被撤销')
    device = s.query('SELECT * FROM converter_devices WHERE token_hash=? AND revoked=0', (digest(auth[7:]),), one=True)
    if not device:
        raise HTTPException(401, '转换器未配对或已被撤销')
    return device


def touch(device):
    s.execute('UPDATE converter_devices SET last_seen=? WHERE id=? AND revoked=0', (time.time(), device['id']))


def assigned(jid, device, lease, completed=False):
    job = s.query('SELECT * FROM converter_jobs WHERE id=? AND user_id=? AND device_id=?', (jid, device['user_id'], device['id']), one=True)
    if not job or not lease or not secrets.compare_digest(job['lease_hash'] or '', digest(lease)):
        raise HTTPException(409, '任务领取凭证已失效')
    if completed and job['status'] == 'completed':
        return job
    if job['status'] != 'running' or job['lease_until'] < time.time():
        raise HTTPException(409, '任务已超时或重新派发；旧结果不会覆盖')
    return job


async def changed(pid, user_id=None):
    if on_change:
        await on_change(pid)
    for queue, owner in list(sockets.values()):
        if user_id is None or owner == user_id:
            if queue.empty():
                queue.put_nowait(True)


async def small_json(request, maximum=8192):
    data = bytearray()
    async for part in request.stream():
        data.extend(part)
        if len(data) > maximum:
            raise HTTPException(413, '请求过大')
    try:
        value = json.loads(data)
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except (ValueError, TypeError):
        raise HTTPException(400, '需要 JSON 对象')


@router.get('/api/converters')
def devices(request: Request):
    rows = s.query('SELECT id,name,created,last_seen,revoked FROM converter_devices WHERE user_id=? ORDER BY created DESC', (request.state.user['id'],))
    for row in rows:
        row['online'] = not row['revoked'] and row['last_seen'] > time.time() - 65
    return {'devices': rows}


@router.get('/api/converters/download')
def download_client():
    file = Path(__file__).resolve().parents[1] / 'downloads' / 'AI-Print-Converter.exe'
    if not file.is_file():
        raise HTTPException(404, '转换器下载尚未发布')
    return FileResponse(file, media_type='application/octet-stream', filename='AI-Print-Converter.exe')


@router.post('/api/converters/pairing')
def pairing(request: Request):
    code = secrets.token_urlsafe(24)
    user = request.state.user['id']
    with s.connect() as db:
        db.execute('DELETE FROM converter_pairings WHERE user_id=? OR expires<?', (user, time.time()))
        db.execute('INSERT INTO converter_pairings VALUES (?,?,?)', (digest(code), user, time.time() + 600))
    return {'code': code, 'expires_in': 600}


@router.delete('/api/converters/{did}')
async def revoke(did: str, request: Request):
    user = request.state.user['id']
    with s.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute('SELECT id FROM converter_devices WHERE id=? AND user_id=?', (did, user)).fetchone():
            raise HTTPException(404, '设备不存在')
        db.execute('UPDATE converter_devices SET revoked=1 WHERE id=?', (did,))
        pending = [dict(r) for r in db.execute("SELECT * FROM converter_jobs WHERE device_id=? AND status='running'", (did,))]
        db.execute("UPDATE converter_jobs SET status='queued',lease_hash=NULL,lease_until=0,device_id=NULL,progress='',updated=? WHERE device_id=? AND status='running'", (time.time(), did))
    for job in pending:
        update_report(job, 'queued', '原设备已撤销，等待其他转换器')
        await changed(job['project_id'], user)
    return {'ok': True}


@router.post('/api/projects/{pid}/native-ai')
async def request_ai(pid: str, request: Request):
    s.project(pid, request.state.user['id'])
    body = await small_json(request)
    if set(body) - {'version'} or ('version' in body and not isinstance(body['version'], str)):
        raise HTTPException(400, '转换版本参数无效')
    result = await asyncio.to_thread(enqueue, pid, body.get('version'), True)
    await changed(pid, request.state.user['id'])
    return result


@router.post('/api/worker/v1/pair')
async def pair(request: Request):
    body = await small_json(request)
    code, name = body.get('code'), body.get('name')
    if not isinstance(code, str) or len(code) > 100 or not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
        raise HTTPException(400, '请填写配对码和设备名称')
    token, did, now = secrets.token_urlsafe(48), s.uid(), time.time()
    with s.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        entry = db.execute('SELECT * FROM converter_pairings WHERE code_hash=? AND expires>?', (digest(code), now)).fetchone()
        if not entry:
            raise HTTPException(401, '配对码已使用或过期，请在网页重新生成')
        db.execute('DELETE FROM converter_pairings WHERE code_hash=?', (digest(code),))
        db.execute('INSERT INTO converter_devices (id,user_id,name,token_hash,created,last_seen) VALUES (?,?,?,?,?,?)', (did, entry['user_id'], name.strip(), digest(token), now, now))
    return {'device_id': did, 'token': token, 'protocol': 1}


@router.post('/api/worker/v1/claim')
async def claim(request: Request):
    device = authenticate(request.headers)
    touch(device)
    now, lease = time.time(), secrets.token_urlsafe(32)
    expired = []
    with s.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        for row in db.execute("SELECT * FROM converter_jobs WHERE user_id=? AND status='running' AND lease_until<?", (device['user_id'], now)):
            job = dict(row)
            state = 'failed' if job['attempts'] >= 3 else 'queued'
            db.execute('UPDATE converter_jobs SET status=?,lease_hash=NULL,device_id=NULL,progress=?,error=?,updated=? WHERE id=?', (state, '', '转换器掉线或超时' if state == 'failed' else '', now, job['id']))
            expired.append((job, state))
        # One job per device, including reconnects. A running lease must finish or expire.
        active = db.execute("SELECT id FROM converter_jobs WHERE device_id=? AND status='running'", (device['id'],)).fetchone()
        row = None if active else db.execute("SELECT * FROM converter_jobs WHERE user_id=? AND status='queued' ORDER BY created LIMIT 1", (device['user_id'],)).fetchone()
        job = dict(row) if row else None
        if job:
            db.execute("UPDATE converter_jobs SET status='running',device_id=?,lease_hash=?,lease_until=?,attempts=attempts+1,progress='已领取，准备下载',error='',updated=? WHERE id=?", (device['id'], digest(lease), now + LEASE_SECONDS, now, job['id']))
    for expired_job, state in expired:
        update_report(expired_job, state, '转换器掉线或超时；可重新连接或重试')
        await changed(expired_job['project_id'], device['user_id'])
    if not job:
        return {'job': None}
    report = update_report(job, 'running', '独立 Windows 转换器处理中')
    await changed(job['project_id'], device['user_id'])
    return {'job': {**public_job(job), 'status': 'running', 'lease': lease, 'source_sha256': job['source_sha256'],
                    'source_bytes': job_path(job['id'], 'source.pdf').stat().st_size,
                    'width_mm': report['spec']['width_mm'] + 2 * report['spec']['bleed_mm'],
                    'height_mm': report['spec']['height_mm'] + 2 * report['spec']['bleed_mm'],
                    'lease_seconds': LEASE_SECONDS}}


@router.get('/api/worker/v1/jobs/{jid}/source')
def source(jid: str, request: Request):
    device = authenticate(request.headers)
    job = assigned(jid, device, request.headers.get('x-job-lease'))
    file = job_path(job['id'], 'source.pdf')
    if digest(file.read_bytes()) != job['source_sha256']:
        raise HTTPException(409, '输入文件校验失败')
    return FileResponse(file, media_type='application/pdf', filename='source.pdf')


@router.post('/api/worker/v1/jobs/{jid}/progress')
async def progress(jid: str, request: Request):
    device = authenticate(request.headers)
    job = assigned(jid, device, request.headers.get('x-job-lease'), completed=True)
    # A heartbeat already in flight may arrive after the result is committed.
    # Only the same device and lease may acknowledge this completed task.
    if job['status'] == 'completed':
        return {'ok': True, 'status': 'completed'}
    body = await small_json(request)
    phase = str(body.get('phase', '处理中'))[:120]
    touch(device)
    s.execute("UPDATE converter_jobs SET lease_until=?,progress=?,updated=? WHERE id=? AND status='running' AND lease_hash=?", (time.time() + LEASE_SECONDS, phase, time.time(), jid, job['lease_hash']))
    if phase != job['progress']:
        await changed(job['project_id'], device['user_id'])
    return {'ok': True}


@router.post('/api/worker/v1/jobs/{jid}/fail')
async def fail(jid: str, request: Request):
    device = authenticate(request.headers)
    job = assigned(jid, device, request.headers.get('x-job-lease'))
    body = await small_json(request)
    error = str(body.get('error', '转换未完成'))[:500]
    s.execute("UPDATE converter_jobs SET status='failed',error=?,progress='',updated=? WHERE id=? AND lease_hash=?", (error, time.time(), jid, job['lease_hash']))
    update_report(job, 'failed', error)
    await changed(job['project_id'], device['user_id'])
    return {'ok': True}


def validate_result(file, job, inspection):
    if inspection.get('reopened') is not True or inspection.get('color_space') != 'CMYK' or inspection.get('artboards') != 1 or inspection.get('linked_items') != 0:
        raise ValueError('Illustrator 回读检查未通过')
    if inspection.get('source_sha256') != job['source_sha256']:
        raise ValueError('回传结果不属于当前输入版本')
    if inspection.get('text_frames') != 0 or type(inspection.get('page_items')) is not int or inspection['page_items'] < 1:
        raise ValueError('AI 存在未转曲文字或没有可见对象')
    reader = PdfReader(file)
    if reader.is_encrypted or len(reader.pages) != 1:
        raise ValueError('需要单画板、PDF 兼容的原生 AI')
    root = reader.trailer['/Root']
    # Native editing data must be present, not merely a PDF renamed to .ai.
    piece = root.get('/PieceInfo') or reader.pages[0].get('/PieceInfo')
    piece = piece.get_object() if piece else {}
    native = piece.get('/Illustrator')
    if not native or not native.get_object().get('/Private'):
        raise ValueError('缺少 Illustrator 私有编辑数据，不能认定为原生 AI')
    report = json.loads(s.query('SELECT report FROM exports WHERE project_id=? AND version=?', (job['project_id'], job['version']), one=True)['report'])
    expected = [report['spec'][key] + 2 * report['spec']['bleed_mm'] for key in ('width_mm', 'height_mm')]
    with fitz.open(file) as ai, fitz.open(job_path(job['id'], 'source.pdf')) as original:
        page = ai[0]
        actual = [page.mediabox.width * 25.4 / 72, page.mediabox.height * 25.4 / 72]
        if any(abs(a - b) > .3 for a, b in zip(actual, expected)):
            raise ValueError('AI 画板尺寸与含出血印刷稿不一致')
        # Compare full pages, not PDF TrimBoxes. This detects lost artwork/layout.
        pixels = []
        for doc in (original, ai):
            pg = doc[0]
            pg.set_cropbox(pg.mediabox)
            pix = pg.get_pixmap(matrix=fitz.Matrix(.75, .75), colorspace=fitz.csRGB, alpha=False)
            pixels.append(Image.frombytes('RGB', (pix.width, pix.height), pix.samples).resize((800, 600)))
        delta = sum(ImageStat.Stat(ImageChops.difference(*pixels)).mean) / 3
        if not math.isfinite(delta) or delta > 12:
            raise ValueError('AI 与原印刷稿的预览差异过大，需人工检查后重新转换')
    return {'sha256': digest(file.read_bytes()), 'source_sha256': job['source_sha256'], 'illustrator': inspection,
            'private_editing_data': True, 'size_mm': actual, 'preview_mean_difference_255': round(delta, 3),
            'method': 'Illustrator native save/reopen from outlined CMYK print PDF',
            'scope': '结构、尺寸和预览一致性检查，不是印刷厂生产认证；原始作者图层未重建。'}


@router.post('/api/worker/v1/jobs/{jid}/result')
async def result(jid: str, request: Request):
    device = authenticate(request.headers)
    job = assigned(jid, device, request.headers.get('x-job-lease'), completed=True)
    claimed_hash = request.headers.get('x-file-sha256', '')
    # An acknowledgement lost in transit can be retried without re-converting.
    if job['status'] == 'completed':
        if claimed_hash == job['result_sha256']:
            return {'ok': True, 'already_completed': True}
        raise HTTPException(409, '该任务已有不同结果')
    async with result_locks.setdefault(jid, asyncio.Lock()):
        job = assigned(jid, device, request.headers.get('x-job-lease'))
        temp = job_path(jid, 'upload-' + secrets.token_hex(8) + '.ai')
        try:
            size = 0
            with temp.open('wb') as output:
                async for part in request.stream():
                    size += len(part)
                    if size > MAX_AI:
                        raise HTTPException(413, 'AI 文件不能超过 50 MB')
                    output.write(part)
            if size < 1024 or digest(temp.read_bytes()) != claimed_hash:
                raise HTTPException(400, 'AI 文件大小或 SHA-256 校验失败')
            import base64
            encoded = request.headers.get('x-illustrator-report', '')
            if len(encoded) > 12000:
                raise ValueError('检查报告过大')
            inspection = json.loads(base64.b64decode(encoded, validate=True))
            if not isinstance(inspection, dict):
                raise ValueError('检查报告格式错误')
            validated = await asyncio.to_thread(validate_result, temp, job, inspection)
            # Fence again after file I/O; revoked/expired workers cannot publish.
            device = authenticate(request.headers)
            assigned(jid, device, request.headers.get('x-job-lease'))
            print_file = s.path(job['project_id'], f"output/{job['version']}/print-CMYK.pdf")
            if not print_file.is_file() or digest(print_file.read_bytes()) != job['source_sha256']:
                raise ValueError('该版本的印刷 PDF 已变化，请重新导出；AI 未发布')
            destination = s.path(job['project_id'], f"output/{job['version']}/native-print.ai")
            os.replace(temp, destination)
            s.atomic_json(s.path(job['project_id'], f"output/{job['version']}/illustrator-report.json"), validated)
            update_report(job, 'generated', '已由独立转换器调用 Illustrator 保存、重新打开，并经服务器校验。', validated)
            s.execute("UPDATE converter_jobs SET status='completed',result_sha256=?,progress='已回传并验证',error='',updated=? WHERE id=? AND lease_hash=?", (claimed_hash, time.time(), jid, job['lease_hash']))
            await changed(job['project_id'], device['user_id'])
            return {'ok': True, 'sha256': claimed_hash, 'version': job['version']}
        finally:
            temp.unlink(missing_ok=True)


@router.websocket('/api/worker/v1/events')
async def events(websocket: WebSocket):
    try:
        device = authenticate(websocket.headers)
    except HTTPException:
        await websocket.close(code=4401)
        return
    # Native workers send an Authorization header; browser cookies never grant access.
    if websocket.headers.get('origin'):
        await websocket.close(code=4403)
        return
    await websocket.accept()
    queue = asyncio.Queue(maxsize=1)
    socket_id = s.uid()
    sockets[socket_id] = (queue, device['user_id'])
    try:
        while True:
            authenticate(websocket.headers)
            touch(device)
            await websocket.send_json({'type': 'queue_changed', 'protocol': 1})
            try:
                await asyncio.wait_for(queue.get(), 20)
            except asyncio.TimeoutError:
                pass
    except (WebSocketDisconnect, HTTPException, RuntimeError, OSError):
        pass
    finally:
        sockets.pop(socket_id, None)
        try:
            await websocket.close()
        except (RuntimeError, OSError):
            pass
