import json
import unittest
from unittest.mock import AsyncMock, patch
import test_studio
from fastapi.testclient import TestClient
from app import naming, store as s
from app.main import app, studio


class NamingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.start=patch.object(studio,'start',new=AsyncMock());cls.stop=patch.object(studio,'stop',new=AsyncMock())
        cls.start.start();cls.stop.start();cls.client=TestClient(app);cls.client.__enter__()
        cls.headers={'X-Studio-Request':'1','Origin':'http://testserver'}
        for name in ('naming-owner','naming-other'):
            s.execute('INSERT INTO users VALUES (?,?,?)',(name,name,s.password_hash('test-password')))
        cls.client.post('/api/login',json={'username':'naming-owner','password':'test-password'},headers=cls.headers).raise_for_status()
    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None,None,None);cls.start.stop();cls.stop.stop()
    def project(self,title='未命名包装项目'):
        r=self.client.post('/api/projects',json={'title':title},headers=self.headers);r.raise_for_status()
        return r.json()['id']
    def design_title(self,pid,title):
        file=s.path(pid,'project.json');data=json.loads(file.read_text('utf-8'));data['title']=title;s.atomic_json(file,data)
    def test_design_title_updates_sidebar_and_new_revisions(self):
        pid=self.project();self.design_title(pid,'迷迭香固发皂 · 绿色植物包装')
        self.assertTrue(naming.refresh(pid));first=s.project(pid)
        self.assertEqual(first['title'],'迷迭香固发皂 · 绿色植物包装');self.assertEqual(first['title_mode'],'auto')
        self.assertFalse(naming.refresh(pid))
        self.design_title(pid,'迷迭香固发皂 · 礼盒系列');naming.refresh(pid)
        listing=next(p for p in self.client.get('/api/projects').json() if p['id']==pid)
        self.assertEqual(listing['title'],'迷迭香固发皂 · 礼盒系列')
        self.assertGreater(listing['title_revision'],first['title_revision'])
    def test_manual_name_during_active_turn_preserves_files_and_survives_auto_and_restart(self):
        pid=self.project();original=s.path(pid,'project.json').read_bytes();studio.active[pid]='ongoing-turn'
        try:
            with patch.object(studio,'broadcast',new=AsyncMock()) as broadcast:
                r=self.client.patch('/api/projects/'+pid,json={'title':'  我的春季系列  '},headers=self.headers)
                self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['title'],'我的春季系列')
                self.assertEqual(broadcast.call_args.args[1]['type'],'project')
            self.assertEqual(studio.active[pid],'ongoing-turn')
            self.assertEqual(s.path(pid,'project.json').read_bytes(),original)
            self.design_title(pid,'模型生成的另一个名字')
            self.assertFalse(naming.apply(pid,'延迟到达的自动名称','design'))
            self.assertFalse(naming.refresh(pid));naming.bootstrap()
            self.assertEqual(s.project(pid)['title'],'我的春季系列')
            self.assertEqual(s.project(pid)['title_mode'],'manual')
        finally:studio.active.pop(pid,None)
    def test_manual_same_title_still_locks_automatic_updates(self):
        pid=self.project();naming.apply(pid,'未命名包装项目');self.design_title(pid,'后来生成的设计名')
        self.assertFalse(naming.refresh(pid));self.assertEqual(s.project(pid)['title_mode'],'manual')
    def test_owner_and_csrf_are_enforced(self):
        pid=self.project()
        with TestClient(app) as other:
            self.assertEqual(other.patch('/api/projects/'+pid,json={'title':'x'},headers=self.headers).status_code,401)
            other.post('/api/login',json={'username':'naming-other','password':'test-password'},headers=self.headers)
            self.assertEqual(other.patch('/api/projects/'+pid,json={'title':'x'},headers=self.headers).status_code,404)
        self.assertEqual(self.client.patch('/api/projects/'+pid,json={'title':'x'}).status_code,403)
        self.assertEqual(s.project(pid)['title'],'未命名包装项目')
    def test_invalid_names_leave_title_and_revision_intact(self):
        pid=self.project();before=s.project(pid)
        for title in ('   ','\x00','x'*101,'误导\u202e标题'):
            r=self.client.patch('/api/projects/'+pid,json={'title':title},headers=self.headers)
            self.assertIn(r.status_code,(400,422))
        self.assertEqual(s.project(pid),before)
    def test_existing_unnamed_projects_backfill_but_custom_titles_are_preserved(self):
        auto=self.project();manual=self.project('既有人工项目名')
        for pid in (auto,manual):
            s.execute('DELETE FROM project_names WHERE project_id=?',(pid,));self.design_title(pid,'生成的精华液包装')
        naming.bootstrap()
        self.assertEqual(s.project(auto)['title'],'生成的精华液包装')
        self.assertEqual(s.project(manual)['title'],'既有人工项目名')
        naming.bootstrap();self.assertEqual(s.project(auto)['title_mode'],'auto')
    def test_attachment_fallback_is_replaced_by_generated_content(self):
        pid=self.project();s.path(pid,'source/1234abcd_肌肤护理贴包装设计9.17.doc').write_bytes(b'fixture')
        self.assertTrue(naming.refresh(pid));self.assertEqual(s.project(pid)['title'],'肌肤护理贴包装设计')
        self.design_title(pid,'肌肤护理贴 · 粉紫柔光礼盒');self.assertTrue(naming.refresh(pid))
        self.design_title(pid,'未命名包装项目');self.assertFalse(naming.refresh(pid))
        self.assertEqual(s.project(pid)['title'],'肌肤护理贴 · 粉紫柔光礼盒')
    def test_empty_project_waits_without_inventing_content(self):
        pid=self.project();self.assertFalse(naming.refresh(pid))
        s.message(pid,s.uid(),'user','根据上传的文档进行包装设计')
        self.assertFalse(naming.refresh(pid))
        self.assertEqual(s.project(pid)['title'],'未命名包装项目')
