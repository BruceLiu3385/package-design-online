"""Authorization and write fences around explicit administrator reclamation."""
import unittest
from unittest.mock import patch
import test_studio
from app import store as s,users
from app.main import storage


class StorageAPITests(unittest.TestCase):
    setUpClass=classmethod(test_studio.APITests.setUpClass.__func__)
    tearDownClass=classmethod(test_studio.APITests.tearDownClass.__func__)

    def setUp(self):
        storage.init();users.settings('owner')
        s.execute("UPDATE user_settings SET role='admin',enabled=1 WHERE user_id='owner'")
        self.client.post('/api/login',json={'username':'owner','password':'test-password-123'},headers=self.headers)

    def tearDown(self):
        storage.locked=False
        s.execute("UPDATE user_settings SET role='user' WHERE user_id='owner'")

    def test_administrator_only_and_strict_keep_count(self):
        self.assertEqual(self.client.get('/api/admin/storage').status_code,200)
        for value in (True,'10',1.5,0,10001):
            self.assertEqual(self.client.post('/api/admin/storage/preview',json={'keepCount':value},headers=self.headers).status_code,422)
        self.assertEqual(self.client.post('/api/admin/storage/cleanup',json={'keepCount':10,'previewToken':'invalid'},headers=self.headers).status_code,400)
        self.client.post('/api/login',json={'username':'other','password':'other-password-123'},headers=self.headers)
        for path,method,body in [('/api/admin/storage','GET',None),('/api/admin/storage/jobs/missing','GET',None),('/api/admin/storage/preview','POST',{'keepCount':10}),('/api/admin/storage/cleanup','POST',{'keepCount':10,'previewToken':'invalid'})]:
            self.assertEqual(self.client.request(method,path,json=body,headers=self.headers).status_code,403)
        self.client.post('/api/logout',headers=self.headers)
        self.assertEqual(self.client.get('/api/admin/storage').status_code,401)

    def test_cleanup_blocks_new_writes_connections_and_claims_but_status_remains_readable(self):
        before=storage.in_flight
        with patch.object(storage,'locked',True):
            for path,method,body in [('/api/status','GET',None),('/api/projects','POST',{'title':'blocked'}),('/api/images','POST',{'title':'blocked'}),('/api/reconnect','POST',None),('/api/chatgpt/accounts/login','POST',{'label':'blocked'}),('/api/admin/users','POST',{'username':'blocked'}),('/api/worker/v1/jobs/claim','POST',{})]:
                response=self.client.request(method,path,json=body,headers=self.headers)
                self.assertEqual(response.status_code,503,response.text)
            self.assertEqual(self.client.get('/api/projects').status_code,200)
            self.assertEqual(self.client.get('/api/admin/storage').status_code,200)
            self.assertEqual(self.client.get('/api/health').status_code,200)
        self.assertEqual(storage.in_flight,before)


if __name__=='__main__':unittest.main()
