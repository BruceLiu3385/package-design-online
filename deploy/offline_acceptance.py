"""Exercise the deployed HTTP/WebSocket/print pipeline without calling a model."""
import asyncio
import hashlib
import json
import secrets
import sqlite3
import time
from pathlib import Path
import httpx
import websockets

ROOT=Path('/var/lib/ai-packaging-studio')
SVG='''<svg xmlns="http://www.w3.org/2000/svg" width="186mm" height="126mm" viewBox="0 0 186 126">
<defs><linearGradient id="orb" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#e0c8eb"/><stop offset="1" stop-color="#705080"/></linearGradient></defs>
<g id="artwork"><rect width="186" height="126" fill="#ece4f0"/>
<circle cx="143" cy="49" r="40" fill="url(#orb)"/><circle cx="150" cy="66" r="25" fill="none" stroke="#eedaf4" stroke-width="0.25"/>
<path d="M111 19 L172 97 M121 10 L182 88" stroke="#d9c3e3" stroke-width="0.2"/>
<text x="14" y="20" font-family="DejaVu Sans" font-size="2.7" letter-spacing="1" fill="#87698f">PACKAGING / DESIGN STUDY</text>
<text id="title" x="14" y="56" font-family="DejaVu Sans" font-size="10" fill="#44304e">A new</text>
<text x="14" y="69" font-family="DejaVu Sans" font-size="10" fill="#44304e">perspective.</text>
<path d="M14 86 H60" stroke="#a78caf" stroke-width="0.25"/>
<text x="14" y="95" font-family="DejaVu Sans" font-size="2.4" fill="#87698f">VECTOR ARTWORK / CMYK EXPORT</text>
<text x="14" y="100" font-family="DejaVu Sans" font-size="2.4" fill="#87698f">DETERMINISTIC SAMPLE / NOT AI GENERATED</text>
<text x="14" y="115" font-family="DejaVu Sans" font-size="2" fill="#94779c">NOT FOR PRODUCTION  |  180 x 120 mm + 3 mm BLEED</text></g>
<g id="dieline" data-layer="technical"><rect x="3" y="3" width="180" height="120" fill="none" stroke="#ff00b4" stroke-width="0.15" stroke-dasharray="2 1"/></g></svg>'''


async def main():
    token=secrets.token_urlsafe(48);digest=hashlib.sha256(token.encode()).hexdigest()
    with sqlite3.connect(ROOT/'studio.sqlite3') as db:
        user=db.execute('SELECT id FROM users ORDER BY username LIMIT 1').fetchone()[0]
        db.execute('INSERT INTO sessions VALUES (?,?,?)',(digest,user,time.time()+600))
    try:
        headers={'Cookie':'ai_packaging_session='+token,'Origin':'https://154.39.79.69','X-Studio-Request':'1'}
        async with httpx.AsyncClient(base_url='http://127.0.0.1:8876',headers=headers,timeout=180) as client:
            p=await client.post('/api/projects',json={'title':'示例 · 矢量印刷链路（非 AI 生成）','width_mm':180,'height_mm':120,'bleed_mm':3});p.raise_for_status();pid=p.json()['id']
            async with websockets.connect(f'ws://127.0.0.1:8876/api/projects/{pid}/events',origin='https://154.39.79.69',additional_headers={'Cookie':'ai_packaging_session='+token}) as ws:
                initial=json.loads(await ws.recv());assert initial['type']=='snapshot'
                res=await client.post(f'/api/projects/{pid}/upload?role=artwork',files={'file':('sample.svg',SVG.encode(),'image/svg+xml')});res.raise_for_status()
                preview=await client.post(f'/api/projects/{pid}/preview');preview.raise_for_status();assert not preview.json().get('error'),preview.text
                got_preview=False
                for _ in range(10):
                    event=json.loads(await asyncio.wait_for(ws.recv(),10))
                    if event['type']=='preview':got_preview=True;break
                assert got_preview,'No live preview event'
                print('UPLOAD_AND_LIVE_PREVIEW_OK',flush=True)
                response=await client.post(f'/api/projects/{pid}/export');response.raise_for_status();report=response.json()
                assert report['status']=='CANDIDATE',report
                for name in ('print-CMYK.pdf','proof-300dpi.png','artwork.svg'):
                    result=await client.get(f'/api/projects/{pid}/file/'+report['files'][name]);result.raise_for_status();assert len(result.content)>100
                package=await client.get(f'/api/projects/{pid}/package/{report["version"]}');package.raise_for_status()
            async with websockets.connect(f'ws://127.0.0.1:8876/api/projects/{pid}/events',origin='https://154.39.79.69',additional_headers={'Cookie':'ai_packaging_session='+token}) as ws:
                again=json.loads(await ws.recv());assert again['report']['version']==report['version'];assert not again['report']['stale']
            evidence={'status':'passed','tested_at':time.time(),'project_id':pid,'report':report,'websocket_preview':True,'websocket_reconnect':True,'package_bytes':len(package.content),'real_ai_test':'blocked_by_subscription_quota','sample_origin':'deterministic SVG, not AI-generated'}
            (ROOT/'verification').mkdir(exist_ok=True)
            (ROOT/'verification'/'offline.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
            print('HTTP_PRINT_AND_RECONNECT_PASSED',json.dumps({'project_id':pid,'version':report['version'],'checks':len(report['checks']),'package_bytes':len(package.content)}),flush=True)
    finally:
        with sqlite3.connect(ROOT/'studio.sqlite3') as db:db.execute('DELETE FROM sessions WHERE token=?',(digest,))


if __name__=='__main__':asyncio.run(main())
