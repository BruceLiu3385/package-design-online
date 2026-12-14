import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import test_studio
from PIL import Image
from app import store as s, images
from app.studio import Studio


def png(color='green'):
    stream=io.BytesIO()
    Image.new('RGBA',(32,24),color).save(stream,format='PNG')
    return stream.getvalue()


class ImagesTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        s.init()
        self.user=s.uid()
        s.execute('INSERT INTO users VALUES (?,?,?)',(self.user,self.user,'unused'))
        self.pid=images.create(self.user,'图片测试')['id']

    def test_workspace_is_independent_and_has_no_packaging_spec(self):
        self.assertTrue(images.is_image(self.pid))
        self.assertFalse((s.path(self.pid)/'project.json').exists())
        with self.assertRaises(ValueError):images.own(self.pid,'other')
        self.assertNotIn('report',Studio().snapshot(self.pid))

    def test_capture_original_pixels_bytes_and_no_invented_image_model(self):
        data=png()
        result=images.capture(self.pid,{'id':'event1','result':base64.b64encode(data).decode(),'status':'completed'})
        self.assertEqual(s.path(self.pid,result['path']).read_bytes(),data)
        self.assertEqual((result['width'],result['height']),(32,24))
        self.assertIsNone(result['actual_model'])
        images.capture(self.pid,{'id':'event2','result':base64.b64encode(data).decode()})
        self.assertEqual(len(images.catalog(self.pid)),1)

    def test_failed_corrupt_and_non_image_events_rejected(self):
        for event in ({'status':'failed','result':base64.b64encode(png()).decode()},
                      {'result':'not base64'}, {'result':base64.b64encode(b'secret').decode()}):
            with self.subTest(event=event),self.assertRaises(ValueError):images.capture(self.pid,event)
        self.assertEqual(images.catalog(self.pid),[])

    def test_paths_cannot_read_credentials_or_other_projects(self):
        other=images.create(self.user,'其他图片')['id']
        s.path(other,'source/reference.png').write_bytes(png())
        with self.assertRaises(ValueError):images.capture(self.pid,{'savedPath':str(s.path(other,'source/reference.png'))})
        with self.assertRaises(ValueError):images.read_native_file(self.pid,str(Path.home()/'.codex'/'auth.json'))
        with self.assertRaises(ValueError):images.validate_references(self.pid,['source/../../secret.png'])

    def test_generated_images_can_be_edit_references(self):
        result=images.capture(self.pid,{'result':base64.b64encode(png()).decode()})
        inputs=images.validate_references(self.pid,[result['path']])
        self.assertEqual(inputs,[{'type':'localImage','path':str(s.path(self.pid,result['path']))}])
        with self.assertRaises(ValueError):images.validate_references(self.pid,[result['path']]*6)

    def test_code_mode_artifact_collection_is_bound_to_runtime_thread(self):
        thread=s.uid()
        s.execute('UPDATE projects SET thread_id=? WHERE id=?',(thread,self.pid))
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/thread).mkdir();(root/thread/'exec-1.png').write_bytes(png())
            other=root/s.uid();other.mkdir();(other/'exec-2.png').write_bytes(png('red'))
            with patch.object(images,'native_roots',return_value=[root]):images.collect_native(self.pid)
        self.assertEqual(len(images.catalog(self.pid)),1)
        self.assertEqual(images.catalog(self.pid)[0]['evidence'],'native_thread_artifact')

    def test_invalid_options_rejected_before_model_call(self):
        with self.assertRaises(ValueError):images.content('draw',{'ratio':'invalid'})
        self.assertIn('透明',images.content('draw',{'background':'transparent'}))

    def test_editor_preserves_original_and_sends_guide_and_location_comments(self):
        original=images.capture(self.pid,{'result':base64.b64encode(png()).decode()})['path']
        guide='source/guide.png';s.path(self.pid,guide).write_bytes(png('red'))
        edit={'operation':'annotate','source':original,'guide':guide,'regions':[{'x':.1,'y':.2,'right':.3,'bottom':.4}],'comments':[{'x':.2,'y':.3,'text':'改成金色'}]}
        valid=images.validate_edit(self.pid,[original,guide],edit)
        content=images.content('只改叶子',{'ratio':'wide','edit':valid})
        for text in ('16:9','第一张参考图','不要将涂抹颜色','改成金色'):self.assertIn(text,content)
        self.assertEqual(s.path(self.pid,original).read_bytes(),png())

    def test_editor_rejects_invalid_coordinates_missing_guide_and_cross_project_source(self):
        original=images.capture(self.pid,{'result':base64.b64encode(png()).decode()})['path']
        guide='source/guide.png';s.path(self.pid,guide).write_bytes(png('red'))
        edit={'operation':'erase','source':original,'guide':guide,'regions':[{'x':.1,'y':.2,'right':.3,'bottom':.4}]}
        for bad in ({**edit,'operation':'unknown'},{**edit,'regions':[]},{**edit,'guide':None},
                    {**edit,'regions':[{'x':float('nan'),'y':0,'right':1,'bottom':1}]},
                    {**edit,'regions':[{'x':0,'y':0,'right':0,'bottom':1}]},
                    {**edit,'comments':[{'x':2,'y':0,'text':'修改'}]},
                    {**edit,'source':'source/../../other.png'}):
            with self.subTest(edit=bad),self.assertRaises(ValueError):images.validate_edit(self.pid,[bad['source'],guide],bad)

    async def test_editor_turn_passes_unmodified_source_then_guide_to_native_runtime(self):
        original=images.capture(self.pid,{'result':base64.b64encode(png()).decode()})['path']
        guide='source/guide.png';s.path(self.pid,guide).write_bytes(png('red'))
        runtime=Studio();runtime.connected=True;runtime.account={'logged_in':True}
        runtime.models=[{'model':'gpt-6-sol','supportedReasoningEfforts':[{'reasoningEffort':'high'}]}]
        runtime.refresh_limits=AsyncMock();runtime.rpc.request=AsyncMock(side_effect=[{'thread':{'id':s.uid()}},{'turn':{'id':'edit1','status':'inProgress'}}])
        edit={'operation':'erase','source':original,'guide':guide,'regions':[{'x':0,'y':0,'right':.5,'bottom':.5}]}
        await runtime.send(self.pid,'移除选区','gpt-6-sol','high',[original,guide],{'edit':edit})
        inputs=runtime.rpc.request.call_args_list[-1].args[1]['input']
        self.assertEqual([item['path'] for item in inputs[1:]],[str(s.path(self.pid,original)),str(s.path(self.pid,guide))])
        self.assertIn('自然补全背景',inputs[0]['text'])
        self.assertEqual(s.path(self.pid,original).read_bytes(),png())

    async def test_image_turn_uses_image_rules_without_packaging_skill_or_tools(self):
        runtime=Studio();runtime.connected=True;runtime.account={'logged_in':True}
        runtime.models=[{'model':'gpt-6-sol','supportedReasoningEfforts':[{'reasoningEffort':'high'}]}]
        runtime.refresh_limits=AsyncMock();runtime.rpc.request=AsyncMock()
        runtime.rpc.request.side_effect=[{'thread':{'id':s.uid()}},{'turn':{'id':'t1','status':'inProgress'}}]
        with patch('app.studio.render.snapshot') as snapshot:
            await runtime.send(self.pid,'画一片叶子','gpt-6-sol','high',[],{'ratio':'square'})
        snapshot.assert_not_called()
        config=runtime.rpc.request.call_args_list[0].args[1]
        self.assertEqual(config['dynamicTools'],[])
        self.assertEqual(config['developerInstructions'],images.INSTRUCTIONS)
        inputs=runtime.rpc.request.call_args_list[1].args[1]['input']
        self.assertEqual([i['type'] for i in inputs],['text'])
        self.assertNotIn('$packaging-design',inputs[0]['text'])
        self.assertEqual(runtime.active[self.pid],'t1')

    async def test_native_completion_persists_image_and_turn_completion_skips_print(self):
        runtime=Studio();thread=s.uid()
        s.execute('UPDATE projects SET thread_id=? WHERE id=?',(thread,self.pid))
        runtime.active[self.pid]='t1'
        await runtime.on_message({'method':'item/completed','params':{'threadId':thread,'item':{'id':'image1','type':'imageGeneration','status':'completed','result':base64.b64encode(png()).decode()}}})
        with patch('app.studio.render.snapshot') as snapshot:
            await runtime.on_message({'method':'turn/completed','params':{'threadId':thread,'turn':{'id':'t1','status':'completed'}}})
        snapshot.assert_not_called()
        self.assertEqual(len(runtime.snapshot(self.pid)['images']),1)
        self.assertNotIn(self.pid,runtime.active)


class ImageAPITests(unittest.TestCase):
    setUpClass=classmethod(test_studio.APITests.setUpClass.__func__)
    tearDownClass=classmethod(test_studio.APITests.tearDownClass.__func__)
    def test_image_project_visibility_and_owner_checks(self):
        result=self.client.post('/api/images',json={'title':'独立图片测试'},headers=self.headers)
        self.assertEqual(result.status_code,200)
        pid=result.json()['id']
        self.assertIn(pid,[p['id'] for p in self.client.get('/api/images').json()])
        self.assertNotIn(pid,[p['id'] for p in self.client.get('/api/projects').json()])
        self.assertEqual(self.client.post('/api/projects/'+pid+'/turn',json={'text':'draw'},headers=self.headers).status_code,400)
        self.client.post('/api/login',json={'username':'other','password':'other-password-123'},headers=self.headers)
        self.assertEqual(self.client.get('/api/images/'+pid).status_code,404)
        self.client.post('/api/login',json={'username':'owner','password':'test-password-123'},headers=self.headers)

    def test_upload_checks_actual_image_and_downloads_original(self):
        pid=self.client.post('/api/images',json={'title':'参考图测试'},headers=self.headers).json()['id']
        invalid=self.client.post('/api/images/'+pid+'/upload',files={'file':('pretend.png',b'not an image','image/png')},headers=self.headers)
        self.assertEqual(invalid.status_code,400)
        data=png()
        result=self.client.post('/api/images/'+pid+'/upload',files={'file':('image.png',data,'image/png')},headers=self.headers)
        self.assertEqual(result.status_code,200)
        response=self.client.get('/api/projects/'+pid+'/file/'+result.json()['path']+'?download=true')
        self.assertEqual(response.content,data)
        self.assertIn('attachment',response.headers['content-disposition'])
