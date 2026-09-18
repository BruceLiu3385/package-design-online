"""Fixed export pipeline. A technical check is not a printer's production approval."""
import base64
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import fitz
from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject, RectangleObject, TextStringObject

from . import store as s

SVG = 'http://www.w3.org/2000/svg'
INK = 'http://www.inkscape.org/namespaces/inkscape'
TECH_IDS = {'dieline', 'cut', 'cutcontour', 'crease', 'dimensions', 'guides', 'technical'}
ET.register_namespace('', SVG)
ET.register_namespace('inkscape', INK)
ET.register_namespace('xlink', 'http://www.w3.org/1999/xlink')


def run(args, timeout=90):
    result = subprocess.run([str(v) for v in args], capture_output=True, timeout=timeout, env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen'})
    if result.returncode:
        error = result.stderr.decode('utf-8', errors='replace')[-1500:]
        raise ValueError(f'{Path(args[0]).name} 处理失败：{error}')
    return result.stdout


def mm(value):
    if not isinstance(value, str) or not re.fullmatch(r'\s*\d+(?:\.\d+)?\s*mm\s*', value):
        raise ValueError('SVG 宽高必须使用 mm 单位')
    return float(value.strip()[:-2])


def validate_svg(data, spec, strip_technical=False):
    if len(data) > 50*1024*1024:
        raise ValueError('SVG 超过 50 MB')
    try:
        root = SafeET.fromstring(data)
    except (ET.ParseError, DefusedXmlException) as exc:
        raise ValueError('SVG XML 无效或包含禁止的实体声明') from exc
    if root.tag != '{'+SVG+'}svg':
        raise ValueError('文件不是有效 SVG')
    full_w = spec['width_mm'] + 2*spec['bleed_mm']
    full_h = spec['height_mm'] + 2*spec['bleed_mm']
    if abs(mm(root.get('width')) - full_w) > .02 or abs(mm(root.get('height')) - full_h) > .02:
        raise ValueError(f'SVG 画布须为含出血的 {full_w:g} × {full_h:g} mm，与 project.json 保持一致')
    viewbox = [float(v) for v in re.split(r'[\s,]+', root.get('viewBox', '').strip()) if v]
    if len(viewbox) != 4 or any(abs(a-b) > .02 for a, b in zip(viewbox, [0, 0, full_w, full_h])):
        raise ValueError('SVG viewBox 必须为 0 0 含出血宽mm 含出血高mm')
    if len(list(root.iter())) > 100000:
        raise ValueError('SVG 对象数量超过上限')
    for el in root.iter():
        local = el.tag.split('}')[-1].lower()
        if local in {'script', 'foreignobject', 'iframe', 'animate', 'animatetransform', 'set', 'audio', 'video', 'filter'}:
            raise ValueError(f'请将 {local} 效果转为安全的静态图形后再预览')
        strings = [el.text or '']
        for key, value in el.attrib.items():
            name = key.split('}')[-1].lower()
            if name.startswith('on'):
                raise ValueError('SVG 包含事件脚本')
            if name in ('href', 'src') and not value.startswith('#'):
                if local != 'image' or not re.match(r'^data:image/(png|jpeg|webp);base64,', value):
                    raise ValueError('SVG 图片须嵌入 PNG/JPEG/WebP，不能引用外部文件或网址')
                try:
                    image_data = base64.b64decode(value.split(',', 1)[1], validate=True)
                    with Image.open(io.BytesIO(image_data)) as im:
                        im.verify()
                except Exception as exc:
                    raise ValueError('SVG 嵌入图片损坏') from exc
            strings.append(value)
        for text in strings:
            urls = re.findall(r'url\((.*?)\)', text, re.I)
            if '@import' in text.lower() or '\\' in text or any(not value.strip().strip('\'\"').startswith('#') for value in urls):
                raise ValueError('SVG 包含外部样式引用')
        if local == 'image' and el.get('href'):
            # Ubuntu Inkscape 1.2 needs xlink:href for reliable raster embedding.
            el.set('{http://www.w3.org/1999/xlink}href', el.attrib.pop('href'))
    removed = []
    if strip_technical:
        for parent in list(root.iter()):
            for child in list(parent):
                ident = child.get('id', '').lower()
                label = child.get('{'+INK+'}label', '').lower()
                if ident in TECH_IDS or label in TECH_IDS or child.get('data-layer') == 'technical':
                    parent.remove(child)
                    removed.append(ident or label)
    return ET.tostring(root, encoding='utf-8', xml_declaration=True), removed


def raster_sources(data):
    """Measure source pixels against transformed physical size, before PDF optimization."""
    root = SafeET.fromstring(data)
    rows = []
    def multiply(a,b):
        return (a[0]*b[0]+a[2]*b[1],a[1]*b[0]+a[3]*b[1],a[0]*b[2]+a[2]*b[3],a[1]*b[2]+a[3]*b[3],a[0]*b[4]+a[2]*b[5]+a[4],a[1]*b[4]+a[3]*b[5]+a[5])
    def transform(text):
        result=(1,0,0,1,0,0)
        parts=re.findall(r'([a-zA-Z]+)\s*\(([^)]*)\)',text)
        if text.strip() and not parts:raise ValueError('无法检查图片变换')
        for name,args in parts:
            v=[float(x) for x in re.findall(r'[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?',args)]
            if name=='matrix' and len(v)==6:m=tuple(v)
            elif name=='translate' and len(v) in (1,2):m=(1,0,0,1,v[0],v[1] if len(v)>1 else 0)
            elif name=='scale' and len(v) in (1,2):m=(v[0],0,0,v[1] if len(v)>1 else v[0],0,0)
            elif name=='rotate' and len(v) in (1,3):
                angle=math.radians(v[0]);c=math.cos(angle);sn=math.sin(angle);m=(c,sn,-sn,c,0,0)
                if len(v)==3:m=multiply(multiply((1,0,0,1,v[1],v[2]),m),(1,0,0,1,-v[1],-v[2]))
            elif name in ('skewX','skewY') and len(v)==1:
                t=math.tan(math.radians(v[0]));m=(1,0,t,1,0,0) if name=='skewX' else (1,t,0,1,0,0)
            else:raise ValueError('图片含暂不支持的变换')
            result=multiply(result,m)
        return result
    def walk(el,matrix):
        matrix=multiply(matrix,transform(el.get('transform','')))
        local=el.tag.split('}')[-1]
        if el is not root and local=='svg':raise ValueError('请先展开嵌套 SVG 画布，以准确检查图片尺寸')
        if local=='image':
            if re.search(r'(?:^|;)\s*transform\s*:',el.get('style','')):raise ValueError('图片变换请使用 SVG transform 属性')
            try:
                width=float(el.get('width','0'));height=float(el.get('height','0'))
            except ValueError as exc:raise ValueError('图片宽高须为无单位数值，与毫米 viewBox 一致') from exc
            w=abs(width)*math.hypot(matrix[0],matrix[1]);h=abs(height)*math.hypot(matrix[2],matrix[3])
            if min(w,h)<=0:raise ValueError('嵌入图片尺寸无效')
            href=el.get('{http://www.w3.org/1999/xlink}href') or el.get('href','')
            with Image.open(io.BytesIO(base64.b64decode(href.split(',',1)[1]))) as im:px,py=im.size
            dpi=min(px*25.4/w,py*25.4/h)
            rows.append({'id':el.get('id','image-'+str(len(rows)+1)),'pixels':[px,py],'placed_mm':[round(w,3),round(h,3)],'effective_dpi':round(dpi,1),'source':'svg'})
        for child in el:walk(child,matrix)
    walk(root,(1,0,0,1,0,0))
    return rows


def fingerprint(pid):
    file = s.path(pid, 'design/artwork.svg')
    if not file.is_file():
        return None
    data = file.read_bytes() + s.path(pid, 'project.json').read_bytes()
    profile = s.path(pid, 'profiles/printer.icc')
    if profile.is_file():
        data += profile.read_bytes()
    return hashlib.sha256(data).hexdigest()


def preview(pid):
    spec = s.spec(pid)
    data = s.path(pid, 'design/artwork.svg').read_bytes()
    clean, _ = validate_svg(data, spec)
    directory = s.path(pid, 'preview')
    directory.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='render-', dir=directory) as temp:
        temp = Path(temp)
        svg = temp/'artwork.svg'
        svg.write_bytes(clean)
        png = temp/'preview.png'
        run(['inkscape', svg, '--export-type=png', '--export-width=1600', f'--export-filename={png}'])
        os.replace(png, directory/'preview.png')
    return {'fingerprint': fingerprint(pid), 'updated': time.time(), 'width_mm': spec['width_mm'], 'height_mm': spec['height_mm'], 'bleed_mm': spec['bleed_mm']}


def snapshot(pid, label):
    source = s.path(pid, 'design/artwork.svg')
    if not source.is_file():
        return None
    stamp = time.strftime('%Y%m%d-%H%M%S') + '-' + s.uid()[:6]
    directory = s.path(pid, 'history/'+stamp)
    directory.mkdir(parents=True)
    shutil.copy2(source, directory/'artwork.svg')
    shutil.copy2(s.path(pid, 'project.json'), directory/'project.json')
    s.atomic_json(directory/'version.json', {'label': label, 'created': time.time(), 'fingerprint': fingerprint(pid)})
    return stamp


def check_pdf(file, spec):
    checks = []
    warnings = []
    full = [spec['width_mm']+2*spec['bleed_mm'], spec['height_mm']+2*spec['bleed_mm']]
    document = fitz.open(file)
    if len(document) != 1:
        raise ValueError('印刷 PDF 必须为单页完整展开稿')
    page = document[0]
    actual = [page.rect.width*25.4/72, page.rect.height*25.4/72]
    checks.append({'name': '页面物理尺寸', 'passed': all(abs(a-b)<.1 for a,b in zip(actual,full)), 'detail': f'{actual[0]:.2f} × {actual[1]:.2f} mm（含出血）'})
    dpi_rows = []
    for item in page.get_images(full=True):
        xref, _, px_w, px_h = item[:4]
        for rect in page.get_image_rects(xref):
            if rect.width and rect.height:
                dpi = min(px_w*72/rect.width, px_h*72/rect.height)
                dpi_rows.append({'xref': xref, 'pixels': [px_w,px_h], 'effective_dpi': round(dpi,1)})
    low = [row for row in dpi_rows if row['effective_dpi'] < 299.5]
    checks.append({'name': '图片有效分辨率', 'passed': not low, 'detail': f'{len(dpi_rows)} 处图片；{len(low)} 处低于 300 DPI' if dpi_rows else '纯矢量，无栅格图片'})
    checks.append({'name': '文字转曲', 'passed': not page.get_fonts(), 'detail': '无字体依赖' if not page.get_fonts() else '仍有字体，需检查嵌入情况'})
    rgb = []
    for xref in range(1, document.xref_length()):
        obj = document.xref_object(xref)
        if re.search(r'/DeviceRGB\b|/CalRGB\b|/N\s+3\b', obj):
            rgb.append(xref)
        if document.xref_is_stream(xref) and '/Subtype /Image' not in obj and '/N ' not in obj:
            stream = document.xref_stream(xref)
            if re.search(rb'(?<!\S)[\d.]+\s+[\d.]+\s+[\d.]+\s+(?:rg|RG)(?!\S)', stream):
                rgb.append(xref)
    checks.append({'name': 'CMYK / 灰度色彩', 'passed': not rgb, 'detail': '未检测到 RGB 色彩对象' if not rgb else f'检测到 RGB 对象：{sorted(set(rgb))}'})
    reader = PdfReader(file)
    pdf_page = reader.pages[0]
    trim = pdf_page.trimbox
    checks.append({'name': '裁切与出血框', 'passed': abs(float(trim.width)*25.4/72-spec['width_mm'])<.1 and abs(float(trim.height)*25.4/72-spec['height_mm'])<.1, 'detail': f'成品 {spec["width_mm"]:g} × {spec["height_mm"]:g} mm；出血 {spec["bleed_mm"]:g} mm'})
    checks.append({'name': 'ICC 输出意图', 'passed': bool(reader.trailer['/Root'].get('/OutputIntents')), 'detail': '配置文件已嵌入'})
    run(['qpdf', '--check', file])
    checks.append({'name': 'PDF 文件结构', 'passed': True, 'detail': 'qpdf 检查通过'})
    document.close()
    warnings += ['尚未执行完整 PDF/X 合规验证，不能标记为 PDF/X。', '刀模、文字事实、条码可读性、总墨量、叠印、出血内容和工厂签样仍须复核。']
    return checks, dpi_rows, warnings


def export(pid):
    spec = s.spec(pid)
    source_data = s.path(pid, 'design/artwork.svg').read_bytes()
    source_fingerprint = fingerprint(pid)
    clean, removed = validate_svg(source_data, spec, strip_technical=True)
    source_images = raster_sources(clean)
    stamp = time.strftime('%Y%m%d-%H%M%S') + '-' + s.uid()[:6]
    directory = s.path(pid, 'output/'+stamp)
    directory.mkdir(parents=True)
    svg = directory/'artwork.svg'
    svg.write_bytes(clean)
    shutil.copy2(s.path(pid,'design/artwork.svg'),directory/'editable-source.svg')
    shutil.copy2(s.path(pid,'project.json'), directory/'project.json')
    proof = directory/'proof.pdf'
    run(['inkscape', svg, '--export-type=pdf', '--export-text-to-path', f'--export-filename={proof}'])
    run(['inkscape', svg, '--export-type=png', '--export-dpi=300', f'--export-filename={directory/"proof-300dpi.png"}'])
    profile = s.path(pid, 'profiles/printer.icc')
    supplied = profile.is_file()
    if not supplied:
        profile = Path('/usr/share/color/icc/ghostscript/default_cmyk.icc')
    icc = profile.read_bytes()
    if len(icc) < 128 or icc[36:40] != b'acsp' or icc[16:20] != b'CMYK':
        raise ValueError('需要有效的 CMYK ICC 配置文件')
    shutil.copy2(profile, directory/'output-profile.icc')
    converted = directory/'converted.pdf'
    run(['gs', '-dSAFER', '-dBATCH', '-dNOPAUSE', '-sDEVICE=pdfwrite', '-r300', '-dMaxShadingBitmapSize=350000000', '-dCompatibilityLevel=1.6', '-sColorConversionStrategy=CMYK', '-dProcessColorModel=/DeviceCMYK', f'-sOutputICCProfile={profile}', '-dDownsampleColorImages=false', '-dDownsampleGrayImages=false', '-dDownsampleMonoImages=false', f'-sOutputFile={converted}', proof])
    writer = PdfWriter(clone_from=str(converted))
    factor = 72/25.4
    b = spec['bleed_mm']*factor
    for page in writer.pages:
        page.trimbox = RectangleObject([b,b,b+spec['width_mm']*factor,b+spec['height_mm']*factor])
        page.bleedbox = RectangleObject(page.mediabox)
    profile_stream = DecodedStreamObject()
    profile_stream.set_data(icc)
    profile_stream[NameObject('/N')] = NumberObject(4)
    intent = DictionaryObject({NameObject('/Type'):NameObject('/OutputIntent'), NameObject('/S'):NameObject('/GTS_PDFX'), NameObject('/OutputConditionIdentifier'):TextStringObject('User supplied CMYK' if supplied else 'Generic CMYK proof'), NameObject('/Info'):TextStringObject('ICC output intent; PDF/X conformity not certified'), NameObject('/DestOutputProfile'):writer._add_object(profile_stream)})
    writer._root_object[NameObject('/OutputIntents')] = ArrayObject([writer._add_object(intent)])
    writer.add_metadata({'/Title': 'AI Packaging Studio - CMYK candidate', '/Subject': 'Print candidate. Requires printer preflight and approval.'})
    final = directory/'print-CMYK.pdf'
    writer.write(final)
    converted.unlink()
    checks, images, warnings = check_pdf(final, spec)
    # The delivery set contains exactly three distinct PDFs. The intermediate RGB
    # conversion PDF is not a fourth deliverable.
    proof.unlink()
    companion_pdfs(directory,spec,source_data)
    source_low=[image for image in source_images if image['effective_dpi']<299.5]
    checks.append({'name':'源图片有效分辨率','passed':not source_low,'detail':f'{len(source_images)} 张嵌入图片，{len(source_low)} 张低于 300 DPI' if source_images else '纯矢量原稿，无嵌入图片'})
    images = source_images + images
    if not supplied:
        warnings.insert(0, '使用通用 CMYK 配置。生产前请上传印刷厂指定 ICC 并重新导出。')
    if fingerprint(pid) != source_fingerprint:
        raise ValueError('导出期间设计发生变化，请重新导出')
    deliverables=[{'kind':kind,'file':name,'status':'generated'} for kind,name in [('print','print-CMYK.pdf'),('dimensions','dimensions.pdf'),('review','review.pdf')]]
    deliverables.append({'kind':'native_ai','file':None,'status':'needs_illustrator','detail':'等待独立 Windows 转换器调用 Illustrator；原始 SVG 随包保留。'})
    report = {'version': stamp, 'created': time.time(), 'status': 'CANDIDATE' if all(c['passed'] for c in checks) else 'FAILED', 'source_fingerprint': source_fingerprint, 'spec': spec, 'checks': checks, 'images': images, 'warnings': warnings, 'removed_layers': removed, 'printer_profile_supplied': supplied, 'pdfx_verified': False, 'sha256': hashlib.sha256(final.read_bytes()).hexdigest(), 'delivery_complete':False,'deliverables':deliverables,'files': {name: f'output/{stamp}/{name}' for name in ['artwork.svg','editable-source.svg','dimensions.pdf','review.pdf','proof-300dpi.png','print-CMYK.pdf','print-report.json','delivery-manifest.json','output-profile.icc']}}
    s.atomic_json(directory/'delivery-manifest.json',{'target':'3 PDFs + 1 native Illustrator AI','complete':False,'deliverables':deliverables,'editable_source':'editable-source.svg'})
    s.atomic_json(directory/'print-report.json', report)
    s.atomic_json(s.path(pid,'output/latest.json'), report)
    s.execute('INSERT INTO exports VALUES (?,?,?,?)',(pid,stamp,json.dumps(report,ensure_ascii=False),time.time()))
    if report['status'] != 'FAILED':
        from . import bridge
        bridge.enqueue(pid, stamp)
        report = json.loads(s.query('SELECT report FROM exports WHERE project_id=? AND version=?', (pid, stamp), one=True)['report'])
    return report


def companion_pdfs(directory,spec,source_data):
    clean,_=validate_svg(source_data,spec)
    source=directory/'review-source.svg';source.write_bytes(clean)
    intermediate=directory/'review-source.pdf'
    try:
        run(['inkscape',source,'--export-type=pdf','--export-text-to-path',f'--export-filename={intermediate}'])
        with fitz.open(intermediate) as artwork:
            original=artwork[0].rect
            # Reference sheets preserve the artwork at actual scale, with labels outside.
            width=max(original.width+112,420);height=original.height+156
            x=(width-original.width)/2;y=78
            rect=fitz.Rect(x,y,x+original.width,y+original.height)
            for name,title in [('dimensions.pdf','DIMENSION REFERENCE'),('review.pdf','REVIEW PROOF')]:
                with fitz.open() as doc:
                    page=doc.new_page(width=width,height=height)
                    page.insert_text((38,28),title,fontsize=13,color=(.22,.20,.30))
                    page.insert_text((38,46),'Artwork at 100% scale. Reference sheet - not the production print file.',fontsize=8)
                    page.show_pdf_page(rect,artwork,0)
                    if name=='dimensions.pdf':
                        b=spec['bleed_mm']*72/25.4
                        page.draw_rect(rect,color=(.60,.60,.65),width=.5)
                        page.draw_rect(fitz.Rect(rect.x0+b,rect.y0+b,rect.x1-b,rect.y1-b),color=(.8,0,.45),width=.5,dashes='[3 2] 0')
                        page.draw_line((rect.x0,rect.y0-14),(rect.x1,rect.y0-14),color=(.35,.35,.40),width=.5)
                        for px in (rect.x0,rect.x1):page.draw_line((px,rect.y0-18),(px,rect.y0-10),color=(.35,.35,.40),width=.5)
                        page.insert_text((rect.x0+8,rect.y0-20),f"Full width {spec['width_mm']+2*spec['bleed_mm']:g} mm",fontsize=8)
                        text=f"Trim {spec['width_mm']:g} x {spec['height_mm']:g} mm | Bleed {spec['bleed_mm']:g} mm each side"
                    else:
                        text='Review content, layout and technical layers. Not for production printing.'
                    page.insert_text((38,rect.y1+28),text,fontsize=9)
                    page.insert_text((38,rect.y1+46),'Artboard dimensions are not a factory dieline. Panel geometry requires confirmation.',fontsize=8)
                    doc.save(directory/name,garbage=4,deflate=True)
    finally:
        source.unlink(missing_ok=True);intermediate.unlink(missing_ok=True)


def package(pid,version):
    if not isinstance(version,str) or not re.fullmatch(r'\d{8}-\d{6}-[a-f0-9]{6}',version):raise ValueError('导出版本不存在')
    record=s.query('SELECT report FROM exports WHERE project_id=? AND version=?',(pid,version),one=True)
    if not record:raise ValueError('导出版本不存在')
    destination=s.path(pid,'output/'+version+'/print-package.zip')
    names=('artwork.svg','editable-source.svg','project.json','output-profile.icc','proof.pdf','proof-300dpi.png','print-CMYK.pdf','dimensions.pdf','review.pdf','print-report.json','delivery-manifest.json')
    report = json.loads(record['report'])
    print_file = s.path(pid, f'output/{version}/print-CMYK.pdf')
    if not print_file.is_file() or hashlib.sha256(print_file.read_bytes()).hexdigest() != report['sha256']:
        raise ValueError('印刷 PDF 已变化，请重新导出')
    if report.get('native_ai'):
        file = s.path(pid, f'output/{version}/native-print.ai')
        if not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest() != report['native_ai']['sha256']:
            raise ValueError('原生 AI 已变化，请重新导出并转换')
        names += ('native-print.ai', 'illustrator-report.json')
    temp=destination.with_name('print-package-'+s.uid()+'.zip.tmp')
    # s.path also checks links on the destination before opening it.
    s.path(pid,temp.relative_to(s.path(pid)).as_posix())
    with zipfile.ZipFile(temp,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        for name in names:
            file=s.path(pid,'output/'+version+'/'+name)
            if file.is_file():archive.write(file,name)
    os.replace(temp,destination)
    return destination
