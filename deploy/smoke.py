"""Two small real subscription turns to verify streaming, continuity and actual SVG edits."""
import asyncio
import hashlib
import json
import os
import secrets
import sqlite3
import time
from pathlib import Path

import httpx
import websockets

ROOT=Path('/var/lib/ai-packaging-studio')
ORIGIN='https://154.39.79.69'
BASE='http://127.0.0.1:8876'


async def main():
    token=secrets.token_urlsafe(48)
    digest=hashlib.sha256(token.encode()).hexdigest()
    with sqlite3.connect(ROOT/'studio.sqlite3') as db:
        user=db.execute('SELECT id FROM users ORDER BY username LIMIT 1').fetchone()
        assert user,'No migrated website user'
        db.execute('INSERT INTO sessions VALUES (?,?,?)',(digest,user[0],time.time()+1800))
    evidence={'started':time.time(),'turns':[]}
    try:
        async with httpx.AsyncClient(base_url=BASE,headers={'Cookie':'ai_packaging_session='+token,'X-Studio-Request':'1','Origin':ORIGIN},timeout=180) as client:
            status=(await client.get('/api/status')).json()
            assert status['connected'] and status['account']['logged_in'],status
            assert any(m.get('model')=='gpt-6-astra' for m in status['models']),'Astra unavailable'
            print('ACCOUNT_AND_ASTRA_OK',flush=True)
            response=await client.post('/api/projects',json={'title':'链路验收 · 矢量包装样稿','width_mm':180,'height_mm':120,'bleed_mm':3})
            response.raise_for_status()
            pid=response.json()['id'];evidence['project_id']=pid
            prompts=[
                '这是部署链路验收，创建纯矢量演示包装。只需完成一个简洁SVG，不要提问，不要联网，不要生成图片。读取project.json，在design/artwork.svg写出width=186mm height=126mm viewBox="0 0 186 126"的展开稿。淡紫色背景铺满出血区域。主标题AI PACKAGING放在x=14,y=48，字体DejaVu Sans，字号12mm；左下角写DESIGN VALIDATION / NOT FOR PRODUCTION，字号3mm；右侧绘制一个有层次的紫色圆形几何构图。独立组id=dieline绘制x=3,y=3,width=180,height=120的品红色矩形裁切参考。严格用这几个英文文字，不写虚构产品信息。保存文件并简短回复完成。',
                '继续修改刚才的同一份设计：只把主标题AI PACKAGING字号从12mm缩小到10mm，并向上移动2mm，即y从48改为46。其余内容、背景、右侧图案、刀模、画布和文字都不变。实际编辑design/artwork.svg，完成后简短回复。'
            ]
            thread=None
            for index,prompt in enumerate(prompts):
                async with websockets.connect(f'ws://127.0.0.1:8876/api/projects/{pid}/events',origin=ORIGIN,additional_headers={'Cookie':'ai_packaging_session='+token},max_size=8*1024*1024) as ws:
                    await ws.recv()
                    response=await client.post(f'/api/projects/{pid}/turn',json={'text':prompt,'model':'gpt-6-astra','effort':'medium','attachments':[]})
                    response.raise_for_status(); started=response.json()
                    if thread:assert thread==started['thread_id'],'thread changed between turns'
                    thread=started['thread_id']
                    deltas=0;events=0;deadline=time.monotonic()+480
                    print('TURN_STARTED',index+1,flush=True)
                    while time.monotonic()<deadline:
                        try:event=json.loads(await asyncio.wait_for(ws.recv(),35))
                        except asyncio.TimeoutError:
                            print('WAITING_FOR_TURN',index+1,flush=True)
                            continue
                        events+=1
                        if event['type']=='delta':deltas+=1
                        if event['type']=='snapshot' and not event.get('active'):
                            failures=[m for m in event['messages'] if m['status']=='failed']
                            assert not failures, failures
                            if any(m['role']=='assistant' for m in event['messages']):break
                    else:raise AssertionError('Turn timeout')
                    svg=ROOT/'projects'/pid/'design'/'artwork.svg'
                    assert svg.is_file(),'Codex did not create the SVG'
                    evidence['turns'].append({'thread_id':thread,'deltas':deltas,'events':events,'svg_sha256':hashlib.sha256(svg.read_bytes()).hexdigest()})
                    assert deltas>0,'No streaming deltas received'
                    print('TURN_COMPLETED',index+1,'deltas',deltas,flush=True)
            assert evidence['turns'][0]['svg_sha256']!=evidence['turns'][1]['svg_sha256'],'No actual file edit'
            import xml.etree.ElementTree as ET
            root=ET.parse(svg).getroot()
            title=next(el for el in root.iter() if el.tag.endswith('text') and 'AI PACKAGING' in ''.join(el.itertext()))
            assert float(title.attrib['y'])==46,title.attrib
            font=title.attrib.get('font-size') or next(v.split(':',1)[1] for v in title.attrib.get('style','').split(';') if v.startswith('font-size:'))
            assert float(font.replace('mm',''))==10,font
            preview=await client.post(f'/api/projects/{pid}/preview');preview.raise_for_status();assert not preview.json().get('error'),preview.text
            response=await client.post(f'/api/projects/{pid}/export');response.raise_for_status();report=response.json()
            assert report['status']=='CANDIDATE',report
            package=await client.get(f'/api/projects/{pid}/package/{report["version"]}');package.raise_for_status()
            evidence.update({'completed':time.time(),'report':report,'package_bytes':len(package.content),'status':'passed'})
            (ROOT/'verification').mkdir(exist_ok=True)
            (ROOT/'verification'/'smoke.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
            print('SMOKE_PASSED',json.dumps({'project_id':pid,'deltas':[t['deltas'] for t in evidence['turns']],'version':report['version'],'checks':len(report['checks']),'package_bytes':len(package.content)}),flush=True)
    finally:
        with sqlite3.connect(ROOT/'studio.sqlite3') as db:db.execute('DELETE FROM sessions WHERE token=?',(digest,))


if __name__=='__main__':asyncio.run(main())
