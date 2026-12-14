"""Authenticated shared disk capacity remains readable without a model runtime."""
import time
import unittest
from unittest.mock import AsyncMock, patch

import test_studio
from app import store as s, users
from app.main import storage, user_runtimes


class StorageSpaceAPITests(unittest.TestCase):
    setUpClass=classmethod(test_studio.APITests.setUpClass.__func__)
    tearDownClass=classmethod(test_studio.APITests.tearDownClass.__func__)

    def setUp(self):
        users.settings('owner')
        users.settings('other')
        s.execute("UPDATE user_settings SET role='user',enabled=1 WHERE user_id IN ('owner','other')")
        self.client.post('/api/login',json={'username':'owner','password':'test-password-123'},headers=self.headers)

    def tearDown(self):
        s.execute("UPDATE user_settings SET role='user',enabled=1 WHERE user_id IN ('owner','other')")

    def test_ordinary_user_and_administrator_receive_capacity_only_without_starting_runtime(self):
        sample={'totalBytes':1000,'freeBytes':350,'usedBytes':650}
        for role in ('user','admin'):
            with self.subTest(role=role):
                s.execute('UPDATE user_settings SET role=? WHERE user_id=?',(role,'owner'))
                with patch('app.main.storage_disk',return_value=sample), patch.object(user_runtimes,'get',new=AsyncMock()) as runtime:
                    before=time.time()
                    response=self.client.get('/api/storage')
                    after=time.time()
                self.assertEqual(response.status_code,200,response.text)
                result=response.json()
                self.assertEqual(set(result),{'disk','checkedAt'})
                self.assertEqual(result['disk'],sample)
                self.assertGreaterEqual(result['checkedAt'],before)
                self.assertLessEqual(result['checkedAt'],after)
                self.assertEqual(response.headers.get('cache-control'),'no-store')
                runtime.assert_not_awaited()

    def test_anonymous_and_disabled_users_cannot_read_capacity(self):
        self.client.post('/api/logout',headers=self.headers)
        with patch('app.main.storage_disk') as read_disk:
            self.assertEqual(self.client.get('/api/storage').status_code,401)
            read_disk.assert_not_called()
        self.client.post('/api/login',json={'username':'owner','password':'test-password-123'},headers=self.headers)
        s.execute("UPDATE user_settings SET enabled=0 WHERE user_id='owner'")
        with patch('app.main.storage_disk') as read_disk:
            self.assertEqual(self.client.get('/api/storage').status_code,401)
            read_disk.assert_not_called()

    def test_space_remains_readable_during_cleanup_without_registering_a_write(self):
        sample={'totalBytes':2000,'freeBytes':900,'usedBytes':1100}
        before=storage.in_flight
        with patch.object(storage,'locked',True), patch('app.main.storage_disk',return_value=sample), patch.object(user_runtimes,'get',new=AsyncMock()) as runtime:
            response=self.client.get('/api/storage')
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['disk'],sample)
        self.assertEqual(storage.in_flight,before)
        runtime.assert_not_awaited()

    def test_each_request_reads_current_capacity(self):
        first={'totalBytes':1000,'freeBytes':300,'usedBytes':700}
        second={'totalBytes':1000,'freeBytes':450,'usedBytes':550}
        with patch('app.main.storage_disk',side_effect=[first,second]) as read_disk:
            self.assertEqual(self.client.get('/api/storage').json()['disk'],first)
            self.assertEqual(self.client.get('/api/storage').json()['disk'],second)
        self.assertEqual(read_disk.call_count,2)

    def test_disk_error_has_generic_retryable_message_without_server_paths(self):
        with patch('app.main.storage_disk',side_effect=OSError('private-server-path/account-data')):
            response=self.client.get('/api/storage')
        self.assertEqual(response.status_code,503,response.text)
        self.assertEqual(response.json(),{'detail':'暂时无法读取服务器可用空间，请稍后重试'})
        self.assertEqual(response.headers.get('cache-control'),'no-store')


if __name__=='__main__':unittest.main()
