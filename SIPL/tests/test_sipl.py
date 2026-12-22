"""Exercise the real teaching routes offline. All state is isolated in memory."""
import json
from pathlib import Path
import re
import sqlite3
import sys
import unittest
from unittest.mock import Mock,patch
import uuid
from fastapi.testclient import TestClient

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'lesson09'),str(ROOT)]
import learning
import openai_api as api
import knowledge
from lesson09 import calculation
from speech import server
from speech.engine import DEMO_FILE,DEMO_REF,Options,Session

class SIPL(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        uri=f"file:sipl-{uuid.uuid4().hex}?mode=memory&cache=shared"
        def connect():
            db=sqlite3.connect(uri,uri=True)
            db.row_factory=sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            return db
        keeper=connect()
        cls.addClassCleanup(keeper.close)
        cls.enterClassContext(patch.object(learning,'connect',connect))
        cls.enterClassContext(patch.object(learning,'DB',Mock()))
        from app import app
        learning.init()
        if not getattr(app.state,'speech_mounted',False):
            server.mount(app)
            app.state.speech_mounted=True
        cls.app=app
        cls.client=cls.enterClassContext(TestClient(app,headers={'X-Classroom':'1'}))
        cls.lib=app.state.shelf.get()

    def setUp(self):
        self.enterContext(patch.object(api,'_settings',('','')))
        self.enterContext(patch.object(api,'complete',side_effect=AssertionError('no online model allowed')))
        self.enterContext(patch.object(api,'turn',side_effect=AssertionError('no online agent allowed')))

    def ask(self,q,**kwargs):
        res=self.client.post('/api/ask',json=dict(question=q,**kwargs))
        self.assertEqual(res.status_code,200,res.text[:150])
        rows=[json.loads(x) for x in res.text.splitlines()]
        self.assertTrue(rows[-1].get('done'),rows[-1])
        return rows[0],rows[-1]['text']

    def test_home_and_question_contract(self):
        js=(ROOT/'lesson09/ui/main.js').read_text('utf8')
        self.assertIn('关于信号与系统课程学习，你想问点什么？',js)
        self.assertIn('你可能想问',js)
        self.assertIn('换一批',js)
        self.assertIn('2000',js)
        self.assertNotIn('在线提问与发送范围',js)
        self.assertNotIn('id="onlineOptions"',js)
        settings=(ROOT/'web/account.js').read_text('utf8')
        self.assertIn('附上最近一轮对话',settings)
        self.assertIn('附上教学偏好和该知识点的学习摘要',settings)
        self.assertIn('id="tutorPicker"',js)
        for name in ('/','/classroom','/assets/account.js','/assets/account.css','/assets/picker.js','/assets/picker.css','/ui/recommend.js'):
            self.assertEqual(self.client.get(name).status_code,200)
        self.ask('什么是信号？'+' '*1994)
        self.assertEqual(self.client.post('/api/ask',json={'question':'信'*2001}).status_code,422)
        self.assertEqual(self.client.post('/api/connection',json={'action':'login'}).status_code,404)

    def test_signal_classroom_must_match_the_service_on_the_send_button(self):
        import flash_access
        f=flash_access.Flash(Mock(read=lambda:{'credential':'fixture-classroom-only'}))
        api.use_flash(f)
        row=api.status()
        choice=dict(question='什么是卷积？',mode='model',connection=row['connection'],channel='deepseek',model=flash_access.MODEL)
        for change in [dict(connection='wrong'),dict(channel='chatgpt'),dict(model=api.ASTRA),
                       dict(prior='previous service'),dict(prior='other',prior_connection='other')]:
            self.assertEqual(self.client.post('/api/ask',json={**choice,**change}).status_code,409)
        with patch.object(api,'complete',return_value=iter(['答复'])) as inner:
            r=self.client.post('/api/ask',json=choice)
            self.assertEqual(r.status_code,200)
            header=json.loads(r.text.splitlines()[0])
            self.assertEqual((header['kind'],header['channel'],header['model']),('DeepSeek','deepseek',flash_access.MODEL))
            self.assertTrue(json.loads(r.text.splitlines()[-1])['done'])
            self.assertNotIn('最近一轮对话',inner.call_args.args[0][1]['content'])

    def test_do_not_store_or_infer_from_secret_like_prompts(self):
        for text in ['误填sk-'+'x'*18,str(uuid.uuid4())]:
            for name,data in [('preferences',{'text':text}),('ask',{'question':text}),
                    ('samples',{'question':'题','response':text,'topic':'DELAY'}),
                    ('practice',{'topic':'DELAY','version':1,'action':'answer','answer':text})]:
                res=self.client.post('/api/'+name,json=data)
                self.assertIn(res.status_code,[400,422])
                self.assertNotIn(text,res.text)

    def test_exact_section_number_before_semantics(self):
        sections=[key for key,r in self.lib.rows.items() if r['group']=='section']
        self.assertEqual(len(sections),116)
        for code in sections:
            q=f'第 {code[1:]} 节'
            self.assertEqual(self.lib.locator(q),code)
            self.assertEqual(self.lib.search(q,'section',1)['results'][0]['id'],code)
        for term in ['0.41 秒','门限 0.18','66.26% 是什么','3.4kHz 单音','2.7 Hz','H(s)=1/(s+2.3)']:
            self.assertIsNone(self.lib.locator(term))
        info,reply=self.ask('请讲第 2.7 节')
        self.assertEqual(info['info']['material_id'],'z2.7')
        self.assertIn('卷积',reply)
        pinned,reply=self.ask('x=[1,2],h=[3,-1] 求卷积',material_id='z3.2')
        self.assertEqual(pinned['info']['material_id'],'z3.2')
        self.assertNotIn('y=[3, 5, -2]',reply)

    def test_every_interactive_exercise_uses_actual_values(self):
        js=(ROOT/'lesson09/ui/main.js').read_text('utf8')
        questions=re.findall("'([^']+)'",js.split('const practiceExamples=[')[1].split('\n]')[0])
        self.assertEqual(len(questions),9)
        checks=['y=[4, 13, 22, 15]','梯形','1/(jω+2)','6·e^(−2t)−6·e^(−3t)','8 个样点','-2+2j','[1, 1, 1, 1]','[3, 1, 1, 3]','3000']
        for q,expected in zip(questions,checks):
            with self.subTest(q=q):
                head,reply=self.ask(q)
                self.assertIn(head['kind'],('卷积逐项验算','本机验算'),(head['kind'],reply[:100]))
                self.assertIn(expected,reply)
                self.assertTrue(head['info']['materials'])
                h,first=self.ask(q,depth='hint')
                self.assertEqual(h['kind'],'一步提示')
                self.assertNotIn(expected,first)
                self.assertTrue(all('preview' not in x for x in h['info']['materials']))

    def test_cannot_borrow_answer_or_roc(self):
        for q in ['求 x(t)=cos(t^2) 的傅里叶变换','x=[3,2]，求线性卷积','求 x(t)=e^(-2t)u(t-1) 的傅里叶变换','已知 H(z)=1/(1-2z^(-1))，求稳定性']:
            head,reply=self.ask(q)
            self.assertNotIn('自编例题',reply)
            self.assertNotIn('卷积逐项验算',head['kind'])
        _,s=self.ask('H(s)=1/(s-1)，稳定吗？')
        self.assertIn('收敛域',s)
        _,s=self.ask('为什么录音延迟了，音调却没变？')
        self.assertIn('440',s)
        _,s=self.ask('x=[1,2],h=[3,-1] 求卷积')
        self.assertIn('y=[3, 5, -2]',s)

    def test_derived_exact_values(self):
        cases=[
            ('x(t)=e^{-3t}u(t)，求傅里叶变换和能量','1/6'),
            ('x(t)=e^(2t)u(t)，求拉普拉斯变换与收敛域','Re(s)>2'),
            ('x(t)=e^(2t)u(t)，求傅里叶变换','不收敛'),
            ('x(t)=sin(100πt)，求频率和周期','1/50 秒'),
            ('x[n]=cos(3πn/4)，求周期','8 个样点'),
            ('x[n]=sin(πn)，求周期','恒为 0'),
            ('x[n]=cos(2n)，求周期','不具周期性'),
            ('x(t)=u(t)-u(t-2)，h(t)=u(t)-u(t-2)，求卷积','三角形')]
        for q,part in cases:
            with self.subTest(q=q):
                r=calculation.problem(q)
                self.assertIn(part,r['text'])
                self.assertEqual(calculation.problem('完整讲解','full',q+'\n思路')['text'],r['text'])
        for q in ['求 x(t)=sin(2πt)+sin(3πt) 的周期','求 x(t)=e^(-2t)u(t-3) 的傅里叶变换','x(t)=e^(t)u(t)/3 的频谱']:
            self.assertTrue(calculation.problem(q)['unresolved'])

    def test_recording_binding(self):
        a=Session(DEMO_FILE.read_bytes(),DEMO_REF.read_bytes(),Options(mode='compare')).plan()
        b=Session(DEMO_FILE.read_bytes(),DEMO_REF.read_bytes(),Options(mode='fixed')).plan()
        self.app.state.runs.put(a)
        self.app.state.runs.put(b)
        q='解释本轮录音的评分'
        head,reply=self.ask(q,recording=True,recording_id=a.run_id)
        self.assertIn(a.run_id[:12],head['kind'])
        self.assertIn('82.70',reply)
        self.assertTrue(head['info']['private'])
        for data in [dict(recording_id=''),dict(recording_id='f'*32),dict(recording_id=a.run_id,mode='model')]:
            self.assertEqual(self.client.post('/api/ask',json={'question':q,'recording':True,**data}).status_code,409)

if __name__=='__main__':unittest.main()
