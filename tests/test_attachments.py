import io
import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

os.environ.setdefault('STUDIO_DATA', tempfile.mkdtemp(prefix='attachment-tests-'))
from app import attachments, store as s


class AttachmentTests(unittest.TestCase):
    def setUp(self):
        s.init()
        s.execute('INSERT OR IGNORE INTO users VALUES (?,?,?)', ('reader', 'reader', 'unused'))
        self.pid = s.uid()
        s.execute('INSERT INTO projects VALUES (?,?,?,?,?,?)', (self.pid, 'reader', 'reference read', None, 1, 1))
        s.path(self.pid, 'source').mkdir(parents=True)

    def write(self, name, data):
        relative = 'source/' + name
        s.path(self.pid, relative).write_bytes(data)
        return relative

    def package(self, parts):
        data = io.BytesIO()
        with zipfile.ZipFile(data, 'w', zipfile.ZIP_DEFLATED) as z:
            for name, text in parts.items(): z.writestr(name, text)
        return data.getvalue()

    def test_text_sniffing_and_pagination_recover_all_characters(self):
        original = '产品名称：包装读取验收\n尺寸：180×120mm\n' * 400
        path = self.write('data.unusual-extension', original.encode('gb18030'))
        offset = 0; pieces = []
        while True:
            r = attachments.read(self.pid, path, offset, 777)
            self.assertEqual(r['status'], 'text', r)
            pieces.append(r['text'])
            if not r['has_more']: break
            offset = r['next_offset']
        self.assertEqual(''.join(pieces), original)

    @unittest.skipUnless(shutil.which('antiword'), 'Legacy DOC parser is installed on Ubuntu')
    def test_real_binary_doc_extracts_actual_body(self):
        path = self.write('旧版Word.DOC', Path(__file__).with_name('fixtures').joinpath('simple.doc').read_bytes())
        r = attachments.read(self.pid, path)
        self.assertEqual(r['status'], 'text', r)
        self.assertIn('simple file', r['text'])

    def test_docx_detected_even_without_extension(self):
        data = self.package({'word/document.xml': '<w:document xmlns:w="urn:word"><w:body><w:p><w:r><w:t>包装资料甲</w:t></w:r></w:p><w:p><w:r><w:t>第二段乙</w:t></w:r></w:p></w:body></w:document>'})
        r = attachments.read(self.pid, self.write('reference', data))
        self.assertIn('包装资料甲', r['text']); self.assertIn('第二段乙', r['text'])

    def test_spreadsheet_cells_shared_strings_and_formulas(self):
        data = self.package({'xl/workbook.xml': '<workbook/>', 'xl/sharedStrings.xml': '<sst xmlns="urn:sheet"><si><t>净含量</t></si></sst>',
                             'xl/worksheets/sheet1.xml': '<worksheet xmlns="urn:sheet"><sheetData><row><c r="A1" t="s"><v>0</v></c><c r="B1"><f>10*25</f><v>250</v></c></row></sheetData></worksheet>'})
        r = attachments.read(self.pid, self.write('data.xlsx', data))
        self.assertIn('A1: 净含量', r['text']); self.assertIn('B1: 250', r['text']); self.assertIn('10*25', r['text'])

    def test_slides_preserve_numeric_order(self):
        data = self.package({'ppt/presentation.xml': '<p/>', 'ppt/slides/slide10.xml': '<p xmlns:a="urn:a"><a:t>第十张</a:t></p>',
                             'ppt/slides/slide2.xml': '<p xmlns:a="urn:a"><a:t>第二张</a:t></p>'})
        r = attachments.read(self.pid, self.write('slides.pptx', data))
        self.assertLess(r['text'].index('第二张'), r['text'].index('第十张'))

    def test_binary_and_corrupt_doc_honestly_unreadable(self):
        for name, data in [('unknown.bin', b'\x00\x01\x02\x00'), ('broken.doc', b'not a word document')]:
            r = attachments.read(self.pid, self.write(name, data))
            self.assertEqual(r['status'], 'unreadable'); self.assertEqual(r['text'], '')

    def test_archives_do_not_extract_or_follow_external_entities(self):
        data = self.package({'../../outside.txt': 'must not be extracted'})
        r = attachments.read(self.pid, self.write('archive.zip', data))
        self.assertIn('未展开', r['text'])
        self.assertFalse(s.path(self.pid, 'outside.txt').exists())
        hostile = self.package({'word/document.xml': '<!DOCTYPE x [<!ENTITY x SYSTEM "file:///etc/passwd">]><x>&x;</x>'})
        r = attachments.read(self.pid, self.write('hostile.docx', hostile))
        self.assertEqual(r['status'], 'unreadable'); self.assertNotIn('root:', r['text'])

    def test_compression_bomb_rejected_before_parsing(self):
        data = self.package({'word/document.xml': 'A' * (attachments.MAX_XML + 1)})
        r = attachments.read(self.pid, self.write('oversized.docx', data))
        self.assertEqual(r['status'], 'unreadable')

    def test_scope_range_and_symlink_protection(self):
        for relative in ('../secret', 'source/../../secret', 'design/artwork.svg'):
            with self.assertRaises(ValueError): attachments.read(self.pid, relative)
        path = self.write('small.txt', b'abc')
        for offset, limit in [(-1, 5), (0, 30000), (True, 5)]:
            with self.assertRaises(ValueError): attachments.read(self.pid, path, offset, limit)
        if os.name != 'nt':
            s.path(self.pid, 'source/link').symlink_to('/etc/passwd')
            with self.assertRaises(ValueError): attachments.read(self.pid, 'source/link')

    def test_pdf_text_and_password_protection(self):
        import fitz
        with fitz.open() as doc:
            doc.new_page().insert_text((30,30),'Attachment PDF reference')
            path=self.write('document.pdf',doc.tobytes())
            self.assertIn('Attachment PDF reference',attachments.read(self.pid,path)['text'])
            encrypted=self.write('locked.pdf',doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256,owner_pw='owner',user_pw='locked'))
            result=attachments.read(self.pid,encrypted)
            self.assertEqual(result['status'],'unreadable')
            self.assertIn('加密',result['note'])

    def test_image_does_not_claim_to_extract_visual_text(self):
        from PIL import Image
        data=io.BytesIO();Image.new('RGB',(20,30),'red').save(data,format='TIFF')
        result=attachments.read(self.pid,self.write('reference.tiff',data.getvalue()))
        self.assertEqual(result['status'],'visual')
        self.assertEqual((result['width'],result['height']),(20,30))
        self.assertEqual(result['text'],'')

    def test_existing_threads_receive_bounded_real_content_and_next_offset(self):
        import json
        path=self.write('brief.txt',('正文' * 5000).encode('utf-8'))
        context=attachments.context(self.pid,[path])
        data=json.loads(next(line for line in context.splitlines() if line.startswith('[{')))
        self.assertEqual(data[0]['text'],'正文' * 2000)
        self.assertTrue(data[0]['has_more']); self.assertEqual(data[0]['next_offset'],4000)
        self.assertIn('attachment_cli.py',context)

    def test_readonly_cli_pagination_and_scope(self):
        import json,subprocess,sys
        path=self.write('reference.txt',b'0123456789')
        cli=Path(attachments.__file__).with_name('attachment_cli.py')
        command=[sys.executable,str(cli)]
        result=subprocess.run(command+[path,'--offset','4','--limit','3'],cwd=s.path(self.pid),capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout)['text'],'456')
        denied=subprocess.run(command+['source/../../secret'],cwd=s.path(self.pid),capture_output=True,text=True)
        self.assertNotEqual(denied.returncode,0)
