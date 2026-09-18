import asyncio
import base64
import hashlib
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

os.environ.setdefault('STUDIO_DATA', tempfile.mkdtemp(prefix='bridge-tests-'))
os.environ['STUDIO_SECURE_COOKIE'] = '0'
os.environ['STUDIO_ORIGIN'] = 'http://testserver'
import fitz
from fastapi.testclient import TestClient
from app import bridge, store as s
from app.main import app, studio


class BridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.start = patch.object(studio, 'start', new=AsyncMock()); cls.start.start()
        cls.stop = patch.object(studio, 'stop', new=AsyncMock()); cls.stop.start()
        cls.client = TestClient(app); cls.client.__enter__()
        s.execute('INSERT OR IGNORE INTO users VALUES (?,?,?)', ('bridge-owner', 'bridge-owner', s.password_hash('bridge-password')))
        s.execute('INSERT OR IGNORE INTO users VALUES (?,?,?)', ('bridge-other', 'bridge-other', s.password_hash('other-password')))
        cls.web = {'X-Studio-Request': '1', 'Origin': 'http://testserver'}
        cls.client.post('/api/login', json={'username': 'bridge-owner', 'password': 'bridge-password'}, headers=cls.web).raise_for_status()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None); cls.start.stop(); cls.stop.stop()

    def setUp(self):
        s.execute('DELETE FROM converter_jobs')
        s.execute('DELETE FROM converter_devices')
        s.execute('DELETE FROM converter_pairings')

    def pair(self):
        response = self.client.post('/api/converters/pairing', headers=self.web)
        response.raise_for_status(); code = response.json()['code']
        response = self.client.post('/api/worker/v1/pair', json={'code': code, 'name': 'Unit test converter'})
        response.raise_for_status()
        return response.json(), code

    def export(self, pid=None, version='20260917-100000-abcdef'):
        if not pid:
            pid = self.client.post('/api/projects', json={'title': 'Bridge test'}, headers=self.web).json()['id']
        directory = s.path(pid, 'output/' + version); directory.mkdir(parents=True, exist_ok=True)
        source = directory / 'print-CMYK.pdf'
        with fitz.open() as doc:
            page = doc.new_page(width=186 * 72 / 25.4, height=126 * 72 / 25.4)
            page.draw_rect(fitz.Rect(5, 5, 200, 200), color=(0, 0, 0), fill=(.2, .7, .4))
            doc.save(source)
        report = {'status': 'CANDIDATE', 'version': version, 'spec': {'width_mm': 180, 'height_mm': 120, 'bleed_mm': 3},
                  'sha256': bridge.digest(source.read_bytes()), 'files': {'print-CMYK.pdf': 'output/' + version + '/print-CMYK.pdf'},
                  'deliverables': [{'kind': 'native_ai', 'status': 'needs_illustrator', 'file': None}], 'delivery_complete': False}
        s.execute('INSERT INTO exports VALUES (?,?,?,?)', (pid, version, json.dumps(report), time.time()))
        return pid, version, source

    def claim(self, device):
        response = self.client.post('/api/worker/v1/claim', json={}, headers={'Authorization': 'Bearer ' + device['token']})
        response.raise_for_status(); job = response.json()['job']
        return job, {'Authorization': 'Bearer ' + device['token'], 'X-Job-Lease': job['lease']} if job else None

    def test_pairing_one_time_csrf_and_revocation(self):
        self.assertEqual(self.client.post('/api/converters/pairing').status_code, 403)
        device, code = self.pair()
        self.assertEqual(self.client.post('/api/worker/v1/pair', json={'code': code, 'name': 'Reuse'}).status_code, 401)
        stored = s.query('SELECT token_hash FROM converter_devices WHERE id=?', (device['device_id'],), one=True)
        self.assertNotEqual(stored['token_hash'], device['token'])
        self.client.delete('/api/converters/' + device['device_id'], headers=self.web).raise_for_status()
        self.assertEqual(self.client.post('/api/worker/v1/claim', headers={'Authorization': 'Bearer ' + device['token']}).status_code, 401)

    def test_worker_credentials_do_not_grant_browser_access_or_other_accounts(self):
        device, _ = self.pair(); pid, version, _ = self.export()
        s.execute('UPDATE projects SET user_id=? WHERE id=?', ('bridge-other', pid)); bridge.enqueue(pid, version)
        job, _ = self.claim(device); self.assertIsNone(job)
        anonymous = TestClient(app)
        self.assertEqual(anonymous.get('/api/projects', headers={'Authorization': 'Bearer ' + device['token']}).status_code, 401)
        self.assertEqual(self.client.post('/api/worker/v1/claim').status_code, 401)
        self.assertEqual(self.client.post('/api/projects/' + pid + '/native-ai', json={}, headers=self.web).status_code, 400)

    def test_duplicate_enqueue_and_atomic_lease_fencing(self):
        device, _ = self.pair(); second, _ = self.pair(); pid, version, _ = self.export()
        first = bridge.enqueue(pid, version); self.assertEqual(first['id'], bridge.enqueue(pid, version)['id'])
        job, headers = self.claim(device)
        self.assertIsNone(self.claim(device)[0]); self.assertIsNone(self.claim(second)[0])
        self.assertEqual(self.client.get('/api/worker/v1/jobs/' + job['id'] + '/source', headers=headers).status_code, 200)
        self.assertEqual(self.client.get('/api/worker/v1/jobs/' + job['id'] + '/source', headers={'Authorization': 'Bearer ' + second['token'], 'X-Job-Lease': job['lease']}).status_code, 409)
        s.execute('UPDATE converter_jobs SET lease_until=0 WHERE id=?', (job['id'],))
        reissued, new_headers = self.claim(second); self.assertEqual(reissued['id'], job['id']); self.assertNotEqual(reissued['lease'], job['lease'])
        self.assertEqual(self.client.post('/api/worker/v1/jobs/' + job['id'] + '/progress', json={'phase': 'late'}, headers=headers).status_code, 409)
        self.assertEqual(self.client.get('/api/worker/v1/jobs/' + job['id'] + '/source', headers=new_headers).status_code, 200)

    def test_source_changes_and_fake_ai_rejected(self):
        device, _ = self.pair(); pid, version, source = self.export(); queued = bridge.enqueue(pid, version)
        job, headers = self.claim(device)
        data = source.read_bytes()
        inspection = {'reopened': True, 'artboards': 1, 'color_space': 'CMYK', 'linked_items': 0, 'text_frames': 0, 'page_items': 1, 'source_sha256': bridge.digest(data)}
        record = s.query('SELECT * FROM converter_jobs WHERE id=?', (queued['id'],), one=True)
        with self.assertRaisesRegex(ValueError, '私有编辑数据'):
            bridge.validate_result(source, record, inspection)
        response = self.client.post('/api/worker/v1/jobs/' + job['id'] + '/result', content=data, headers={**headers, 'X-File-Sha256': 'bad'})
        self.assertEqual(response.status_code, 400)
        source.write_bytes(data + b'changed')
        with self.assertRaises(ValueError): bridge.enqueue(pid, version)

    def test_old_version_result_does_not_replace_latest_and_ack_retry(self):
        device, _ = self.pair(); pid, v1, _ = self.export(); bridge.enqueue(pid, v1); job, headers = self.claim(device)
        _, v2, _ = self.export(pid, '20260917-100100-abcdef'); bridge.enqueue(pid, v2)
        data = b'%PDF-1.7\n' + b'unit transport fixture, validator separately tested\n' * 60
        sha = bridge.digest(data)
        extra = {**headers, 'X-File-Sha256': sha, 'X-Illustrator-Report': base64.b64encode(b'{}').decode()}
        with patch.object(bridge, 'validate_result', return_value={'sha256': sha, 'private_editing_data': True}):
            response = self.client.post('/api/worker/v1/jobs/' + job['id'] + '/result', content=data, headers=extra)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(json.loads(s.path(pid, 'output/latest.json').read_text('utf-8'))['version'], v2)
        old = json.loads(s.query('SELECT report FROM exports WHERE project_id=? AND version=?', (pid, v1), one=True)['report'])
        self.assertTrue(old['delivery_complete'])
        heartbeat = self.client.post('/api/worker/v1/jobs/' + job['id'] + '/progress', json={'phase':'late heartbeat'}, headers=headers)
        self.assertEqual(heartbeat.status_code, 200, heartbeat.text)
        self.assertEqual(heartbeat.json()['status'], 'completed')
        self.assertEqual(self.client.post('/api/worker/v1/jobs/' + job['id'] + '/progress', json={}, headers={**headers,'X-Job-Lease':'wrong'}).status_code,409)
        following, _ = self.claim(device)
        self.assertEqual(following['version'], v2)
        again = self.client.post('/api/worker/v1/jobs/' + job['id'] + '/result', content=data, headers=extra)
        self.assertTrue(again.json()['already_completed'])
        bad = self.client.post('/api/worker/v1/jobs/' + job['id'] + '/result', content=data, headers={**extra, 'X-File-Sha256': 'wrong'})
        self.assertEqual(bad.status_code, 409)

    def test_revoking_running_device_requeues_and_denies_late_result(self):
        device, _ = self.pair(); pid, version, _ = self.export(); bridge.enqueue(pid, version); job, headers = self.claim(device)
        self.client.delete('/api/converters/' + device['device_id'], headers=self.web).raise_for_status()
        self.assertEqual(bridge.jobs_for(pid)[0]['status'], 'queued')
        self.assertEqual(self.client.post('/api/worker/v1/jobs/' + job['id'] + '/result', content=b'old', headers=headers).status_code, 401)
        new, _ = self.pair(); self.assertEqual(self.claim(new)[0]['id'], job['id'])

    def test_changed_print_pdf_blocks_result_and_package(self):
        device, _ = self.pair(); pid, version, source = self.export(); bridge.enqueue(pid, version); job, headers = self.claim(device)
        source.write_bytes(source.read_bytes() + b'changed')
        data = b'not used by mocked structural validator\n' * 60
        extra = {**headers, 'X-File-Sha256': bridge.digest(data), 'X-Illustrator-Report': base64.b64encode(b'{}').decode()}
        with patch.object(bridge, 'validate_result', return_value={'sha256': bridge.digest(data)}):
            response = self.client.post('/api/worker/v1/jobs/' + job['id'] + '/result', content=data, headers=extra)
        self.assertEqual(response.status_code, 400, response.text)
        self.assertFalse(s.path(pid, 'output/' + version + '/native-print.ai').exists())
        self.assertEqual(self.client.get('/api/projects/' + pid + '/package/' + version).status_code, 400)

    def test_pairing_expiry_and_worker_websocket_auth(self):
        code = self.client.post('/api/converters/pairing', headers=self.web).json()['code']
        s.execute('UPDATE converter_pairings SET expires=0')
        self.assertEqual(self.client.post('/api/worker/v1/pair', json={'code': code, 'name': 'Expired'}).status_code, 401)
        device, _ = self.pair()
        with self.client.websocket_connect('/api/worker/v1/events', headers={'Authorization': 'Bearer ' + device['token']}) as ws:
            self.assertEqual(ws.receive_json()['type'], 'queue_changed')
        from starlette.websockets import WebSocketDisconnect
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect('/api/worker/v1/events') as ws: ws.receive_json()
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect('/api/worker/v1/events', headers={'Authorization': 'Bearer ' + device['token'], 'Origin': 'https://hostile.test'}) as ws: ws.receive_json()


if __name__ == '__main__': unittest.main()
