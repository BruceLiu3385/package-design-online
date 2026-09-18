"""Refresh model-created ZIP deliveries with version-matched converter results.

The original ZIP remains unchanged. Each download is an immutable temporary
snapshot, so concurrent downloads and late converter results cannot corrupt it.
"""
import hashlib
import json
import tempfile
import zipfile
from functools import lru_cache
from pathlib import Path, PurePosixPath
from . import store as s


def records(pid):
    return {row['version']: json.loads(row['report']) for row in s.query(
        'SELECT version,report FROM exports WHERE project_id=? ORDER BY created DESC', (pid,))}


@lru_cache(maxsize=64)
def archive_parts(filename, modified, size):
    parts = []
    with zipfile.ZipFile(filename) as archive:
        for info in archive.infolist():
            if info.filename.endswith('/print-report.json') or info.filename == 'print-report.json':
                if info.file_size > 1_000_000:
                    continue
                try:
                    report = json.loads(archive.read(info))
                    parts.append({'prefix': info.filename[:-len('print-report.json')],
                                  'version': report['version'], 'sha256': report['sha256']})
                except (ValueError, KeyError, TypeError):
                    continue
    return parts


def matched_parts(file, reports):
    stat = file.stat()
    return [part for part in archive_parts(str(file), stat.st_mtime_ns, stat.st_size)
            if part['version'] in reports and reports[part['version']].get('sha256') == part['sha256']]


def catalog(pid):
    reports = records(pid)
    bundles = []
    # Model-created aggregate packages sit directly in output/. Version folders
    # have their own package endpoint and appear separately below.
    for file in s.path(pid, 'output').glob('*.zip'):
        try:
            file = s.path(pid, file.relative_to(s.path(pid)).as_posix())
            parts = matched_parts(file, reports)
            if not parts:
                continue
            items = []
            for part in parts:
                report = reports[part['version']]
                native = report.get('native_ai') and report.get('files', {}).get('native-print.ai')
                items.append({'label': part['prefix'].rstrip('/') or part['version'],
                              'version': part['version'], 'native_path': native,
                              'ready': bool(native), 'status': next((d['status'] for d in report.get('deliverables', []) if d.get('kind') == 'native_ai'), 'needs_illustrator')})
            bundles.append({'path': file.relative_to(s.path(pid)).as_posix(), 'name': file.name,
                            'modified': file.stat().st_mtime, 'parts': items,
                            'ready': sum(p['ready'] for p in items), 'total': len(items)})
        except (OSError, ValueError, zipfile.BadZipFile):
            continue
    versions = [{'version': version, 'ready': bool(r.get('native_ai')), 'status': r.get('status'),
                 'native_path': r.get('files', {}).get('native-print.ai')} for version, r in reports.items()]
    return {'bundles': sorted(bundles, key=lambda b: b['modified'], reverse=True), 'versions': versions}


def refreshed_bundle(pid, relative):
    if not relative.startswith('output/') or not relative.lower().endswith('.zip'):
        raise ValueError('请选择项目交付 ZIP')
    original = s.path(pid, relative)
    reports = records(pid)
    parts = matched_parts(original, reports)
    if not parts:
        return original, False
    directory = s.ROOT / 'download-snapshots'
    directory.mkdir(exist_ok=True)
    handle = tempfile.NamedTemporaryFile(prefix='delivery-', suffix='.zip', dir=directory, delete=False)
    target = Path(handle.name); handle.close()
    try:
        with zipfile.ZipFile(original) as source, zipfile.ZipFile(target, 'w', compression=zipfile.ZIP_DEFLATED) as out:
            entries = source.infolist()
            if len(entries) > 10000 or sum(i.file_size for i in entries) > 2 * 1024**3:
                raise ValueError('交付包过大，请按套拆分')
            names = set()
            for info in entries:
                path = PurePosixPath(info.filename)
                if path.is_absolute() or '..' in path.parts or '\\' in info.filename or ':' in info.filename or info.filename in names:
                    raise ValueError('交付包包含无效或重复路径')
                names.add(info.filename)
            replace = {}; statuses = []
            for part in parts:
                report = reports[part['version']]; prefix = part['prefix']
                # A copied report alone is insufficient: verify the actual PDF
                # inside this bundle before associating a native AI with it.
                with source.open(prefix + 'print-CMYK.pdf') as pdf:
                    sha = hashlib.file_digest(pdf, 'sha256').hexdigest()
                if sha != report['sha256']:
                    raise ValueError('交付包中的 PDF 与导出版本不一致，请重新打包')
                for name in ('print-report.json', 'delivery-manifest.json'):
                    file = s.path(pid, f"output/{part['version']}/{name}")
                    if file.is_file():
                        replace[prefix + name] = file
                if report.get('native_ai'):
                    file = s.path(pid, f"output/{part['version']}/native-print.ai")
                    if not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest() != report['native_ai']['sha256']:
                        raise ValueError('原生 AI 校验失败，请重新转换')
                    replace[prefix + 'native-print.ai'] = file
                    replace[prefix + 'illustrator-report.json'] = s.path(pid, f"output/{part['version']}/illustrator-report.json")
                statuses.append({'folder': prefix, 'version': part['version'], 'native_ai_verified': bool(report.get('native_ai'))})
            for info in entries:
                if info.filename in replace or info.filename == 'CURRENT-DELIVERY-STATUS.json':
                    continue
                with source.open(info) as src, out.open(info, 'w') as dst:
                    import shutil
                    shutil.copyfileobj(src, dst, 1024 * 1024)
            for name, file in replace.items():
                out.write(file, name)
            out.writestr('CURRENT-DELIVERY-STATUS.json', json.dumps({
                '说明': '本清单为下载时的实际状态。原包说明和对话中的转换进度是历史记录；各套原生 AI 与对应印刷 PDF 校验匹配。',
                'parts': statuses}, ensure_ascii=False, indent=2))
        return target, True
    except BaseException:
        target.unlink(missing_ok=True)
        raise
