import hashlib,io,json,zipfile,unittest
from unittest.mock import patch
import test_bridge
from app import bridge,delivery,store as s


class DeliveryTests(unittest.TestCase):
    setUpClass = classmethod(test_bridge.BridgeTests.setUpClass.__func__)
    tearDownClass = classmethod(test_bridge.BridgeTests.tearDownClass.__func__)
    setUp = test_bridge.BridgeTests.setUp
    pair = test_bridge.BridgeTests.pair
    export = test_bridge.BridgeTests.export
    claim = test_bridge.BridgeTests.claim
    def make_bundle(self):
        pid,version,pdf=self.export()
        report=json.loads(s.query('SELECT report FROM exports WHERE project_id=? AND version=?',(pid,version),one=True)['report'])
        bundle=s.path(pid,'output/五套设计.zip')
        with zipfile.ZipFile(bundle,'w') as z:
            z.writestr('set-1/box/print-report.json',json.dumps(report))
            z.write(pdf,'set-1/box/print-CMYK.pdf')
            z.writestr('set-1/box/README.txt','历史进度：等待 AI')
            z.writestr('assets/reference.txt','preserve original')
        return pid,version,pdf,bundle

    def test_download_includes_late_ai_without_modifying_original(self):
        pid,version,pdf,bundle=self.make_bundle();original=bundle.read_bytes()
        device,_=self.pair();bridge.enqueue(pid,version);job,headers=self.claim(device)
        before=self.client.get(f'/api/projects/{pid}/file/output/五套设计.zip?download=true')
        self.assertEqual(before.status_code,200,before.text[:80] if before.status_code!=200 else '')
        with zipfile.ZipFile(io.BytesIO(before.content)) as z:self.assertNotIn('set-1/box/native-print.ai',z.namelist())
        data=b'%PDF-1.7\n'+b'transport-only native validator separately tested\n'*80
        import base64
        sha=hashlib.sha256(data).hexdigest()
        with patch.object(bridge,'validate_result',return_value={'sha256':sha,'private_editing_data':True}):
            response=self.client.post(f"/api/worker/v1/jobs/{job['id']}/result",content=data,headers={**headers,'X-File-Sha256':sha,'X-Illustrator-Report':base64.b64encode(b'{}').decode()})
        self.assertEqual(response.status_code,200,response.text)
        result=self.client.get(f'/api/projects/{pid}/file/output/五套设计.zip?download=true')
        self.assertEqual(result.status_code,200)
        with zipfile.ZipFile(io.BytesIO(result.content)) as z:
            self.assertEqual(z.read('set-1/box/native-print.ai'),data)
            self.assertTrue(json.loads(z.read('set-1/box/delivery-manifest.json'))['complete'])
            self.assertTrue(json.loads(z.read('CURRENT-DELIVERY-STATUS.json'))['parts'][0]['native_ai_verified'])
            self.assertEqual(z.read('assets/reference.txt'),b'preserve original')
        self.assertEqual(bundle.read_bytes(),original)
        self.assertFalse(list((s.ROOT/'download-snapshots').glob('*.zip')))
        catalog=delivery.catalog(pid);self.assertEqual(catalog['bundles'][0]['ready'],1)
        s.execute('UPDATE projects SET user_id=? WHERE id=?',('bridge-other',pid))
        self.assertEqual(self.client.get(f'/api/projects/{pid}/file/output/五套设计.zip?download=true').status_code,404)

    def test_mismatched_pdf_and_unsafe_archive_are_rejected(self):
        pid,version,pdf,bundle=self.make_bundle()
        with zipfile.ZipFile(bundle,'a') as z:z.writestr('../escape','bad')
        with self.assertRaises(ValueError):delivery.refreshed_bundle(pid,'output/五套设计.zip')
        pid,version,pdf,bundle=self.make_bundle()
        with zipfile.ZipFile(bundle) as z:report=z.read('set-1/box/print-report.json')
        with zipfile.ZipFile(bundle,'w') as z:
            z.writestr('set-1/box/print-report.json',report);z.writestr('set-1/box/print-CMYK.pdf','different PDF')
        with self.assertRaises(ValueError):delivery.refreshed_bundle(pid,'output/五套设计.zip')
