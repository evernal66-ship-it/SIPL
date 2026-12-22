"""随 SIPL 运行的检索验收。只读随包资料，内存中构造了长音频反例。"""
import unittest, io, sys, re, json, zipfile
from pathlib import Path
from unittest.mock import patch
import numpy as np
from scipy.io import wavfile

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'lesson09')]
import knowledge as kb
import study_library as lib
from speech import dsp
from speech.engine import Session
from PIL import Image

class LibraryChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s=lib.Shelf()
    def test_public_private_split(self):
        self.assertEqual(self.s.notes,[])
        local=lib.COMMENT.is_file()
        self.assertEqual((len(self.s.docs),self.s.pages),(80,1151) if local else (79,830))
        self.assertEqual(self.s.personal,local)
        self.assertTrue(self.s.status()['has_exam'])
        self.assertEqual(self.s.counts['exam'],21)
        self.assertEqual(self.s.counts['comment'],321 if local else 0)
        self.assertEqual(self.s.search('评注书页55页')['total'],int(local))
        self.assertEqual(self.s.search('B卷选择第9题')['results'][0]['id'],'b09')
        self.assertEqual(self.s.search('期末计算第四题')['results'][0]['id'],'b21')
        for name,n in [('fzu2021',9)]+([('zhengnotes',321)] if local else []):
            for p in range(1,n+1):
                with Image.open(io.BytesIO(self.s.image(name,p))) as im:im.verify()
        for n in range(1,22):
            r=self.s.card(f'b{n:02d}')
            self.assertTrue(r['body'] and r['method'] and r['doc']=='fzu2021')
        self.assertEqual((self.s.counts['zheng'],self.s.counts['opp']),(12,11))
        self.assertNotIn('book',self.s.counts)
        self.assertEqual(self.s.counts['translated'],267)
        self.assertEqual(self.s.counts['mit'],26)
        self.assertEqual(self.s.counts['lessonpage'],sum(v['pages'] for k,v in self.s.docs.items() if k.endswith('-notes')))
        self.assertEqual(self.s.matrix.shape,(len(self.s.ids),512))
    def test_every_lecture_reading(self):
        for n in range(1,27):
            c=self.s.card('m%02dn'%n)
            d=c['doc']
            for p in range(1,self.s.docs[d]['pages']+1):
                [t]=c['reading'][d][p]
                self.assertEqual(lib.locate(f'第{n}讲第{p}页'),t['id'])
                self.assertTrue(re.search('[一-龥]',t['intro']))
                self.assertEqual(t['intro'],self.s.rows[t['id']]['body'])
                self.assertEqual(t['example'],self.s.rows[t['id']]['method'])
    def test_chinese_questions(self):
        for k,r in self.s.rows.items():
            if r['group']!='translated':continue
            self.assertTrue(r['hint'] and r['method'] and r['body'])
            self.assertTrue(re.search('[一-龥]',r['body']))
            self.assertNotIn('\\n',r['method'])
            self.assertEqual(self.s.locator(r['title']),k)
            self.assertEqual(self.s.explain(k,'hint'),r['hint'])
            self.assertIn(r['method'],self.s.explain(k,'full'))
            self.assertTrue(0<r['solution_page']<=self.s.docs[r['solution_doc']]['pages'])
        self.assertIn('边界条件',self.s.explain('p4.12'))
        self.assertIn('带边',self.s.explain('p16.11'))
        self.assertIn('相同因子',self.s.explain('p26.3'))
    def test_page_to_original_link(self):
        c=self.s.card('p4.12')
        for prop in ('','solution_'):
            d=c[prop+'doc'];i=c[prop+'page']
            self.assertIn(c['id'],[r['id'] for r in c['reading'][d][i]])
            with Image.open(io.BytesIO(self.s.image(d,i))) as image:
                self.assertGreater(min(image.size),450)
                image.verify()
        with self.assertRaises(KeyError):self.s.image(c['doc'],0)
    def test_precise_not_fuzzy(self):
        for text,item in [('P４．２','p4.2'),('第十六讲第十一题','p16.11'),('奥本海姆第七章','o07'),('郑君里第三章','z03'),('第4讲第2页','m04n_2')]:
            self.assertEqual(self.s.search(text)['results'][0]['id'],item)
        for text in ('p4.100','B卷选择第11题','评注第378页','第39讲','郑君里第十三章','第4讲第250页'):
            self.assertEqual(self.s.search(text)['results'],[])
        self.assertEqual(lib.locate('期末计算第四题'),'b21')
        self.assertEqual(lib.locate('B卷选择第9题'),'b09')
        self.assertEqual(lib.locate('评注书页55页'),'c78')
        self.assertTrue(lib.locate('B卷第4题').startswith('unspecified'))
    def test_single_word_and_fallback(self):
        self.assertTrue(self.s.search('谱')['results'])
        real=self.s.search('采样定理')['results']
        self.assertTrue(real and real[0]['cosine']>0)
        with patch.object(kb,'encode',side_effect=ValueError()):
            result=self.s.search('卷积')
            self.assertIn('关键词',result['mode'])
            self.assertTrue(result['results'])
            self.assertIsNone(result['results'][0]['cosine'])
    def test_teacher_evidence(self):
        self.assertIn('Signal Intelligence & Processing Learning Agent',kb.NOTES['IDENTITY'][1])
        public=(ROOT/'teacher-v3.txt').read_text('utf8').strip()
        self.assertEqual(kb.ROLE,public)
        self.assertTrue(kb.TEACHING.startswith(public))
        titles=re.findall(r'^[一二三四五]、(.+)$',public,re.M)
        self.assertEqual(titles,['先解决我眼下的问题','决定应该帮我跨哪一步','根据我的话来决定下一轮',
                                  '按知识点查记忆，按证据判断能力','下课和继续'])
        for phrase in ('反例','独立掌握待验证','每轮最多留一个问题','存储工具确认写入成功','熟练度'):
            self.assertIn(phrase,kb.TEACHING)
        self.assertEqual(kb.mode('我想自己试，只提示一步'),'hint')
        self.assertEqual(kb.mode('完整讲解'),'full')
        self.assertEqual(kb.hint('LAB_SCORE').count('？'),1)
        self.assertNotIn('66.26',kb.hint('LAB_SCORE'))
        self.assertIn('不揭示答案',kb.public_prompt('hint'))
        self.assertIn('自检',kb.public_prompt('full'))
        with np.load(kb.INDEX,allow_pickle=False) as idx:
            self.assertEqual(idx['source'].item(),kb.ORIGIN)
            self.assertEqual(idx['topics'].tolist(),kb.KEYS)
            self.assertEqual(idx['model'].item(),kb.SIG)
            self.assertEqual(idx['tokenizer'].item(),kb.TOK)
            self.assertEqual(idx['vectors'].shape,(len(kb.KEYS),512))
            np.testing.assert_allclose(np.linalg.norm(idx['vectors'],axis=1),1,atol=1e-4)
            for k in ('LAB_SCORE','C4_FRAME','C6_RAG'):
                v=kb.SOURCES[k]
                np.testing.assert_allclose(idx['vectors'][kb.KEYS.index(k)],kb.encode(v['title']+'。'+v['note']),atol=1e-6)
        page=(ROOT/'guide.html').read_text('utf8').split('<script type=')[0]
        for question,key,anchor in [('66.26 怎么算','LAB_SCORE','default-score'),
                                    ('交并比有什么用','LAB_IOU','iou'),
                                    ('什么叫做 RAG','RAG','agent'),
                                    ('语音的工具调用','TOOLS','f7-167')]:
            result=kb.lookup(question)
            self.assertEqual(result['key'],key)
            self.assertTrue(result['vector'])
            hit=next(e for e in result['entries'] if e['url']=='/guide#'+anchor)
            self.assertIn('id="'+anchor+'"',page)
            self.assertTrue(hit['source'].startswith('SIPL '))
            self.assertIn(hit['source'],kb.references(result))
            self.assertIn(hit['title'],kb.references(result))
            self.assertIsNotNone(hit['cosine'])
    def test_single_tone_and_opposite_channels(self):
        t=np.arange(16000)/16000
        # 乘以 10 后仍在 PCM16 内，避免测试输入本身溢出。
        y=np.round(2000*np.sin(2*np.pi*350*t)).astype('i2')
        for left,right,pick in ((y,y,0),(y,-y,1),(np.zeros_like(y),np.zeros_like(y),0),(-y*9,y*10,2)):
            buf=io.BytesIO()
            wavfile.write(buf,16000,np.column_stack((left,right)))
            s=dsp.read_wav(buf.getvalue())
            self.assertEqual(s.channel_pick,pick)
            self.assertEqual(s.channels,2)
            if pick:
                np.testing.assert_allclose(s.x,(left if pick==1 else right)/32768)
                data=Session(s).report()
                self.assertIsNone(data['node2'])
                self.assertEqual(data['acoustic']['tracks']['original']['peak_hz'],350)
                self.assertIn(s.channel_note,' '.join(data['warnings']))
if __name__=='__main__':unittest.main()
