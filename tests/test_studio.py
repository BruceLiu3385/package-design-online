import asyncio
import base64
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

os.environ['STUDIO_DATA'] = tempfile.mkdtemp(prefix='studio-tests-')
os.environ['STUDIO_SECURE_COOKIE'] = '0'
os.environ['STUDIO_ORIGIN'] = 'http://testserver'

from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader
from app import render, store as s
from app.main import app, studio

SPEC={'width_mm':180,'height_mm':120,'bleed_mm':3}
SAMPLE=b'''<svg xmlns="http://www.w3.org/2000/svg" width="186mm" height="126mm" viewBox="0 0 186 126"><rect width="186" height="126" fill="#ece5f2"/><circle cx="140" cy="50" r="35" fill="#7a578d"/><text x="13" y="53" font-family="DejaVu Sans" font-size="12" fill="#34273e">STUDIO TEST</text><g id="dieline"><rect x="3" y="3" width="180" height="120" fill="none" stroke="#ff00ff"/></g></svg>'''


class SVGTests(unittest.TestCase):
    def test_dimensions_include_bleed(self):
        render.validate_svg(SAMPLE,SPEC)
        with self.assertRaises(ValueError):render.validate_svg(SAMPLE,{**SPEC,'width_mm':170})
    def test_script_rejected(self):
        with self.assertRaises(ValueError):render.validate_svg(SAMPLE.replace(b'</svg>',b'<script>alert(1)</script></svg>'),SPEC)
    def test_external_image_rejected(self):
        with self.assertRaises(ValueError):render.validate_svg(SAMPLE.replace(b'</svg>',b'<image href="file:///etc/passwd"/></svg>'),SPEC)
    def test_entity_rejected(self):
        with self.assertRaises(Exception):render.validate_svg(b'<!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]>'+SAMPLE.replace(b'STUDIO TEST',b'&x;'),SPEC)
    def test_technical_layer_excluded(self):
        result,removed=render.validate_svg(SAMPLE,SPEC,True)
        self.assertEqual(removed,['dieline'])
        self.assertNotIn(b'#ff00ff',result)
        self.assertIn(b'STUDIO TEST',result)
    def test_embedded_raster_accepted(self):
        data=io.BytesIO();Image.new('RGB',(32,32),'red').save(data,format='PNG')
        svg=SAMPLE.replace(b'</svg>',b'<image x="10" y="10" width="10" height="10" href="data:image/png;base64,'+base64.b64encode(data.getvalue())+b'"/></svg>')
        render.validate_svg(svg,SPEC)
    def test_css_external_rejected(self):
        with self.assertRaises(ValueError):render.validate_svg(SAMPLE.replace(b'</svg>',b'<style>@import "https://example.com/a.css";</style></svg>'),SPEC)


class APITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.start_patch=patch.object(studio,'start',new=AsyncMock())
        cls.stop_patch=patch.object(studio,'stop',new=AsyncMock())
        cls.start_patch.start();cls.stop_patch.start()
        cls.client=TestClient(app)
        cls.client.__enter__()
        s.execute('INSERT OR IGNORE INTO users VALUES (?,?,?)',('owner','owner',s.password_hash('test-password-123')))
        s.execute('INSERT OR IGNORE INTO users VALUES (?,?,?)',('other','other',s.password_hash('other-password-123')))
        cls.headers={'X-Studio-Request':'1','Origin':'http://testserver'}
        cls.client.post('/api/login',json={'username':'owner','password':'test-password-123'},headers=cls.headers)
    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None,None,None)
        cls.start_patch.stop();cls.stop_patch.stop()
    def make_project(self):
        response=self.client.post('/api/projects',json={'title':'Export test',**SPEC},headers=self.headers)
        self.assertEqual(response.status_code,200,response.text)
        return response.json()['id']
    def test_auth_required(self):
        with TestClient(app) as anonymous:
            self.assertEqual(anonymous.get('/api/projects').status_code,401)
    def test_preferences_persist_and_are_account_scoped(self):
        chosen={'model':'gpt-6-astra','effort':'xhigh','model_labels':{'gpt-6-astra':'我的设计师'},'effort_labels':{'xhigh':'细致推敲'}}
        with patch.object(studio,'models',[{'model':'gpt-6-astra'}]):
            response=self.client.put('/api/preferences',json=chosen,headers=self.headers)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(self.client.get('/api/preferences').json(),{**chosen,'model_labels':{}})
        with TestClient(app) as other:
            other.post('/api/login',json={'username':'other','password':'other-password-123'},headers=self.headers)
            self.assertEqual(other.get('/api/preferences').json()['model_labels'],{})
        self.assertEqual(self.client.put('/api/preferences',json={'effort':'ultra'},headers=self.headers).status_code,400)
        self.assertEqual(self.client.put('/api/preferences',json={'model':'not-available'},headers=self.headers).status_code,400)
    def test_csrf_rejected(self):
        self.assertEqual(self.client.post('/api/projects',json={'title':'No'}).status_code,403)
    def test_other_owner_cannot_access(self):
        pid=self.make_project()
        s.execute('UPDATE projects SET user_id=? WHERE id=?',('other',pid))
        self.assertEqual(self.client.get('/api/projects/'+pid).status_code,404)
    def test_upload_and_restore_version(self):
        pid=self.make_project()
        url=f'/api/projects/{pid}/upload?role=artwork'
        res=self.client.post(url,files={'file':('art.svg',SAMPLE,'image/svg+xml')},headers=self.headers)
        self.assertEqual(res.status_code,200,res.text)
        v=render.snapshot(pid,'baseline')
        edited=SAMPLE.replace(b'STUDIO TEST',b'EDITED TITLE')
        self.client.post(url,files={'file':('art.svg',edited,'image/svg+xml')},headers=self.headers)
        with patch.object(studio,'render_preview',new=AsyncMock()):
            res=self.client.post(f'/api/projects/{pid}/restore/{v}',headers=self.headers)
        self.assertEqual(res.status_code,200,res.text)
        self.assertIn(b'STUDIO TEST',s.path(pid,'design/artwork.svg').read_bytes())
    def test_traversal_and_links_rejected(self):
        pid=self.make_project()
        with self.assertRaises(ValueError):s.path(pid,'../../studio.sqlite3')
        if os.name!='nt':
            (s.path(pid)/'source'/'link.txt').symlink_to('/etc/passwd')
            with self.assertRaises(ValueError):s.path(pid,'source/link.txt')
    def test_upload_script_never_served_inline(self):
        pid=self.make_project()
        res=self.client.post(f'/api/projects/{pid}/upload',files={'file':('hostile.svg',b'<svg><script>1</script></svg>','image/svg+xml')},headers=self.headers)
        rel=res.json()['path']
        download=self.client.get(f'/api/projects/{pid}/file/{rel}')
        self.assertIn('attachment',download.headers['content-disposition'])
    def test_any_source_extension_round_trips_without_execution(self):
        pid=self.make_project()
        for name in ('brief.doc','data.xls','slides.ppt','sample.rtf','design.psd','bundle.zip','program.exe','script.sh','page.html','README'):
            data=b'uploaded reference bytes: '+name.encode()
            res=self.client.post(f'/api/projects/{pid}/upload',files={'file':(name,data,'application/octet-stream')},headers=self.headers)
            self.assertEqual(res.status_code,200,res.text)
            download=self.client.get(f'/api/projects/{pid}/file/'+res.json()['path'])
            self.assertEqual(download.content,data)
            self.assertIn('attachment',download.headers['content-disposition'])
        for role in ('artwork','profile'):
            res=self.client.post(f'/api/projects/{pid}/upload?role={role}',files={'file':('brief.doc',b'data')},headers=self.headers)
            self.assertEqual(res.status_code,400)
    def test_websocket_rejects_wrong_origin(self):
        pid=self.make_project()
        with self.assertRaises(Exception):
            with self.client.websocket_connect(f'/api/projects/{pid}/events',headers={'origin':'https://evil.example'}):pass
    def test_export_preserves_scale_and_removes_dieline(self):
        pid=self.make_project()
        s.path(pid,'design/artwork.svg').write_bytes(SAMPLE)
        report=render.export(pid)
        self.assertEqual(report['status'],'CANDIDATE',report['checks'])
        self.assertFalse(report['pdfx_verified'])
        self.assertEqual(report['removed_layers'],['dieline'])
        pdf=PdfReader(s.path(pid,report['files']['print-CMYK.pdf']))
        page=pdf.pages[0]
        self.assertAlmostEqual(float(page.trimbox.width)*25.4/72,180,places=2)
        self.assertAlmostEqual(float(page.bleedbox.width)*25.4/72,186,places=2)
        with Image.open(s.path(pid,report['files']['proof-300dpi.png'])) as img:
            self.assertLessEqual(abs(img.width-186*300/25.4),1)
    def test_low_resolution_is_failed_not_upscaled(self):
        pid=self.make_project()
        data=io.BytesIO();Image.new('RGB',(20,20),'blue').save(data,format='PNG')
        svg=SAMPLE.replace(b'</svg>',b'<image x="10" y="70" width="30" height="30" href="data:image/png;base64,'+base64.b64encode(data.getvalue())+b'"/></svg>')
        s.path(pid,'design/artwork.svg').write_bytes(svg)
        report=render.export(pid)
        self.assertEqual(report['status'],'FAILED')
        self.assertTrue(any(i['effective_dpi']<100 for i in report['images']))
    def test_gradient_color_conversion_keeps_300dpi(self):
        pid=self.make_project()
        svg=SAMPLE.replace(b'<rect width="186"',b'<defs><linearGradient id="g"><stop offset="0" stop-color="#f0d7ff"/><stop offset="1" stop-color="#603070"/></linearGradient></defs><rect width="186"')
        svg=svg.replace(b'fill="#7a578d"',b'fill="url(#g)"')
        s.path(pid,'design/artwork.svg').write_bytes(svg)
        report=render.export(pid)
        self.assertEqual(report['status'],'CANDIDATE',report)
        self.assertTrue(all(row['effective_dpi']>=299.5 for row in report['images']))
    def test_three_distinct_pdfs_and_honest_ai_manifest(self):
        import zipfile
        pid=self.make_project();s.path(pid,'design/artwork.svg').write_bytes(SAMPLE)
        report=render.export(pid)
        with zipfile.ZipFile(render.package(pid,report['version'])) as archive:
            pdfs=[n for n in archive.namelist() if n.endswith('.pdf')]
            self.assertEqual(set(pdfs),{'print-CMYK.pdf','dimensions.pdf','review.pdf'})
            self.assertFalse(any(n.endswith('.ai') for n in archive.namelist()))
            self.assertEqual(len({archive.read(n) for n in pdfs}),3)
            manifest=json.loads(archive.read('delivery-manifest.json'))
            self.assertFalse(manifest['complete'])
            self.assertEqual(manifest['deliverables'][-1]['status'],'queued')
            self.assertIn(b'dieline',archive.read('editable-source.svg'))
        with __import__('fitz').open(s.path(pid,report['files']['dimensions.pdf'])) as doc:
            self.assertIn('180 x 120 mm',doc[0].get_text())


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from app.studio import Studio
        s.init()
        s.execute('INSERT OR IGNORE INTO users VALUES (?,?,?)',('owner','owner',s.password_hash('test-password-123')))
        self.studio=Studio();self.studio.connected=True;self.studio.account={'logged_in':True}
        self.studio.models=[{'model':'gpt-6-astra','supportedReasoningEfforts':[{'reasoningEffort':'medium'}]}]
        self.pid=s.uid()
        s.execute('INSERT INTO projects VALUES (?,?,?,?,?,?)',(self.pid,'owner','protocol',None,1,1))
        for folder in ('source','design','preview','output','history','profiles'):s.path(self.pid,folder).mkdir(parents=True)
        s.atomic_json(s.path(self.pid,'project.json'),SPEC)
        self.turn=0
        async def request(method,params=None,**kwargs):
            if method=='account/rateLimits/read':return {'ordinaryUsageAllowed':True}
            if method in ('thread/start','thread/resume'):return {'thread':{'id':'test-thread-'+self.pid}}
            if method=='turn/start':
                self.turn+=1;return {'turn':{'id':f'turn-{self.turn}','status':'inProgress'}}
        self.studio.rpc.request=AsyncMock(side_effect=request)

    async def test_default_model_reaches_thread_and_turn(self):
        self.studio.models = [{'model':'gpt-6.2-sol','isDefault':True}, {'model':'gpt-6.3-astra'}]
        await self.studio.send(self.pid,'test',None,'high',[])
        calls = [(c.args[0], c.args[1]['model']) for c in self.studio.rpc.request.call_args_list
                 if c.args[0] in ('thread/start','turn/start')]
        self.assertEqual(calls, [('thread/start','gpt-6.3-astra'), ('turn/start','gpt-6.3-astra')])

    async def test_stream_persistence_and_thread_resume(self):
        a=await self.studio.send(self.pid,'first','gpt-6-astra','medium',[])
        tid=a['thread_id']
        await self.studio.on_message({'method':'item/agentMessage/delta','params':{'threadId':tid,'itemId':'assistant-1','delta':'first '}})
        await self.studio.on_message({'method':'item/agentMessage/delta','params':{'threadId':tid,'itemId':'assistant-1','delta':'reply'}})
        await self.studio.on_message({'method':'turn/completed','params':{'threadId':tid,'turn':{'id':'turn-1','status':'completed'}}})
        self.assertEqual(s.messages(self.pid)[-1]['text'],'first reply')
        self.studio.resumed.clear()
        b=await self.studio.send(self.pid,'second','gpt-6-astra','medium',[])
        self.assertEqual(tid,b['thread_id'])
        methods=[c.args[0] for c in self.studio.rpc.request.call_args_list]
        self.assertEqual(methods.count('thread/start'),1)
        self.assertEqual(methods.count('thread/resume'),1)
        self.assertEqual(len(self.studio.snapshot(self.pid)['messages']),3)

    async def test_exhausted_quota_blocks_without_model_turn(self):
        import time
        self.studio.limits={'rateLimits':{'primary':{'usedPercent':100}}}
        self.studio.limits_refreshed=time.time()
        with self.assertRaises(ValueError):await self.studio.send(self.pid,'hello','gpt-6-astra','medium',[])
        self.studio.rpc.request.assert_not_called()

    async def test_skill_tools_resume_and_steer_same_thread(self):
        a=await self.studio.send(self.pid,'包装需求','gpt-6-astra','medium',[])
        calls=self.studio.rpc.request.call_args_list
        start=next(c.args[1] for c in calls if c.args[0]=='thread/start')
        self.assertIn('packaging_export_print',[t['name'] for t in start['dynamicTools']])
        self.assertIn('packaging_read_attachment',[t['name'] for t in start['dynamicTools']])
        turn=next(c.args[1] for c in calls if c.args[0]=='turn/start')
        self.assertTrue(any(i['type']=='skill' and Path(i['path']).is_file() for i in turn['input']))
        await self.studio.steer(self.pid,'标题再小一点',[])
        request=self.studio.rpc.request.call_args_list[-1]
        self.assertEqual(request.args[0],'turn/steer')
        self.assertEqual(request.args[1]['threadId'],a['thread_id'])
        self.assertEqual(request.args[1]['expectedTurnId'],'turn-1')
        self.assertEqual(s.messages(self.pid)[-1]['text'],'标题再小一点')
        await self.studio.on_message({'method':'turn/completed','params':{'threadId':a['thread_id'],'turn':{'id':'turn-1','status':'completed'}}})
        with self.assertRaises(ValueError):await self.studio.steer(self.pid,'too late',[])

    async def test_dynamic_tool_scoped_and_error_returned(self):
        a=await self.studio.send(self.pid,'检查文件','gpt-6-astra','medium',[])
        self.studio.rpc.send=AsyncMock()
        await self.studio.on_message({'id':55,'method':'item/tool/call','params':{'threadId':a['thread_id'],'tool':'packaging_list_files','arguments':{}}})
        self.assertTrue(self.studio.rpc.send.call_args.args[0]['result']['success'])
        await self.studio.on_message({'id':56,'method':'item/tool/call','params':{'threadId':a['thread_id'],'tool':'packaging_inspect_pdf','arguments':{'path':'../../outside.pdf'}}})
        self.assertFalse(self.studio.rpc.send.call_args.args[0]['result']['success'])
        await self.studio.on_message({'id':57,'method':'item/tool/call','params':{'threadId':'another-project','tool':'packaging_list_files','arguments':{}}})
        self.assertIn('error',self.studio.rpc.send.call_args.args[0])

    async def test_ultra_rejected_even_if_runtime_supports_it(self):
        self.studio.models[0]['supportedReasoningEfforts'].append({'reasoningEffort':'ultra'})
        with self.assertRaises(ValueError):await self.studio.send(self.pid,'hello','gpt-6-astra','ultra',[])

    async def test_attachment_reader_reaches_model_and_stays_project_scoped(self):
        s.path(self.pid,'source/brief.docx').write_bytes(b'reference')
        a=await self.studio.send(self.pid,'读取附件','gpt-6-astra','medium',['source/brief.docx'])
        turn=next(c.args[1] for c in self.studio.rpc.request.call_args_list if c.args[0]=='turn/start')
        self.assertIn('packaging_read_attachment',turn['input'][0]['text'])
        self.assertIn('"text": "reference"',turn['input'][0]['text'])
        self.assertIn('attachment_cli.py',turn['input'][0]['text'])
        self.studio.rpc.send=AsyncMock()
        await self.studio.on_message({'id':65,'method':'item/tool/call','params':{'threadId':a['thread_id'],'tool':'packaging_read_attachment','arguments':{'path':'source/brief.docx'}}})
        self.assertTrue(self.studio.rpc.send.call_args.args[0]['result']['success'])
        await self.studio.on_message({'id':66,'method':'item/tool/call','params':{'threadId':a['thread_id'],'tool':'packaging_read_attachment','arguments':{'path':'source/../../secret'}}})
        self.assertFalse(self.studio.rpc.send.call_args.args[0]['result']['success'])


if __name__=='__main__':unittest.main()
