"""Run from the repository root: python -m unittest discover -s tests"""
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

# server.py parses its CLI arguments and initializes data at import time.
_import_data=tempfile.TemporaryDirectory()
with patch.object(sys,'argv',['server.py','--data',_import_data.name,'--no-browser']):
    import server

class LectureExportTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data=Path(self.tmp.name)
        for folder in ('pdf','captures','logs'):
            (self.data/folder).mkdir()
        self.patch=patch.object(server,'DATA',self.data)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.a='a'*64; self.b='b'*64
        self.img='c'*64; self.other_img='d'*64
        for key in (self.a,self.b):
            with server.fitz.open() as pdf:
                pdf.new_page().insert_text((50,50),'sample')
                pdf.save(self.data/'pdf'/(key+'.pdf'))
        for key in (self.img,self.other_img):
            (self.data/'captures'/(key+'.png')).write_bytes(b'fixture')
        rows=[{'note_id':'note-a','type':'note_edit','elapsed_ms':1000,'text_delta':{'inserted':'my note'}},
              {'note_id':'note-b','type':'note_edit','elapsed_ms':2000,'text_delta':{'inserted':'other note'}}]
        (self.data/'logs'/'session-a.jsonl').write_text('\n'.join(map(json.dumps,rows))+'\n',encoding='utf-8')
        (self.data/'logs'/'session-b.jsonl').write_text(json.dumps(rows[1])+'\n',encoding='utf-8')
        (self.data/'notes.json').write_text('{"docs":[]}',encoding='utf-8')

    def package(self,note):
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
            server.write_lecture_zip(z,note,{'html':'<html>note</html>','tex':'latex','text':'plain'})
        return zipfile.ZipFile(io.BytesIO(buf.getvalue()))

    def test_only_selected_note_and_annotated_pdf(self):
        note={'id':'note-a','html':f'<img src="/capture?id={self.img}">',
              'pdfs':[{'id':self.a,'name':'slides.pdf','marks':[{'page':1,'type':'circle','rect':[.1,.1,.2,.2]}]}],
              'lectures':[{'id':'session-a'}]}
        with self.package(note) as z:
            self.assertEqual(set(z.namelist()),{
                'note.html','note.tex','note.txt','pdf/01-slides-original.pdf','pdf/01-slides-annotated.pdf',
                f'captures/{self.img}.png','logs/01-lecture-session-a.jsonl','logs/01-lecture-session-a.txt'})
            self.assertEqual(z.read('pdf/01-slides-original.pdf'),(self.data/'pdf'/(self.a+'.pdf')).read_bytes())
            with server.fitz.open(stream=z.read('pdf/01-slides-annotated.pdf'),filetype='pdf') as pdf:
                self.assertEqual(len(list(pdf[0].annots())),1)
            self.assertEqual(json.loads(z.read('logs/01-lecture-session-a.jsonl'))['note_id'],'note-a')
            self.assertIn('my note',z.read('logs/01-lecture-session-a.txt').decode())
            self.assertNotIn('other note',z.read('logs/01-lecture-session-a.txt').decode())

    def test_empty_note(self):
        with self.package({'id':'empty','html':''}) as z:
            self.assertEqual(set(z.namelist()),{'note.html','note.tex','note.txt'})

    def test_duplicate_and_unsafe_pdf_names(self):
        note={'id':'note-a','pdfs':[{'id':self.a,'name':'../slides.pdf'},{'id':self.b,'name':'../slides.pdf'}]}
        with self.package(note) as z:
            names=[n for n in z.namelist() if n.startswith('pdf/')]
            self.assertEqual(len(set(names)),4)
            self.assertTrue(all(len(n.split('/'))==2 and '..' not in n.split('/') for n in names))

if __name__=='__main__':
    unittest.main()
