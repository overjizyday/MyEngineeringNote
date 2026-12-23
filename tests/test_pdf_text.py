import unittest
import pymupdf as fitz
from pdf_text import selectable_words


class PDFTextTests(unittest.TestCase):
    def test_korean_positioned_words_recover_spaces(self):
        with fitz.open() as doc:
            page=doc.new_page()
            x=60
            expected=['구성','명제의','진리값과']
            for text in expected:
                page.insert_text((x,100),text,fontname='korea',fontsize=18)
                x+=fitz.get_text_length(text,fontname='korea',fontsize=18)+4
            # The previous extraction merged these visually separated words.
            self.assertEqual([word[4] for word in page.get_text('words')],[''.join(expected)])
            result=selectable_words(page)
            self.assertEqual([word for _,word in result],expected)
            self.assertTrue(all(a[0][2]<b[0][0] for a,b in zip(result,result[1:])))

    def test_tight_styled_runs_keep_word_and_punctuation(self):
        with fitz.open() as doc:
            page=doc.new_page()
            page.insert_text((60,100),'항진명제',fontname='korea',fontsize=18)
            page.insert_text((132,100),'(tautology)',fontsize=18)
            self.assertEqual([word for _,word in selectable_words(page)],['항진명제(tautology)'])

    def test_standard_text_and_empty_page(self):
        with fitz.open() as doc:
            page=doc.new_page()
            page.insert_text((50,60),'ordinary PDF text')
            self.assertEqual([word for _,word in selectable_words(page)],['ordinary','PDF','text'])
            self.assertEqual(selectable_words(doc.new_page()),[])


if __name__=='__main__':
    unittest.main()
