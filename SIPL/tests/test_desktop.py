"""离线检查桌面应用的本机指令、批次切换和设置。不会启动 GUI 或真实模型。"""
import base64
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import desktop_host
import openai_api
from speech import dsp, local_task, server
from speech.engine import DEMO_FILE, DEMO_REF, Options, Session
from speech.evidence import verify_bundle

WAV = DEMO_FILE.read_bytes()
REF = DEMO_REF.read_bytes()
DUMMY = 'fixture-api-placeholder'
SETTING = 'SET\tfixture-model\t' + base64.b64encode(DUMMY.encode()).decode()


class DesktopChecks(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(openai_api,'_settings',("","")))
        self.remote=self.enterContext(patch.object(openai_api,'turn',side_effect=AssertionError("No network")))
        app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
        server.mount(app)
        self.bridge=desktop_host.Desktop(app)
        self.client=self.enterClassContext(TestClient(self.bridge))
        self.headers={'X-SignalDesk-App':self.bridge.session,'X-Classroom':'1'}
        self.audio_headers=dict(self.headers,**{'Content-Type':'application/octet-stream'})

    def tearDown(self):
        self.remote.assert_not_called()

    def demo(self):
        return self.client.post('/speech/run?demo=true&mode=compare',headers=self.audio_headers,content=b'').json()['report']

    def submit(self,src,text):
        response=self.client.post('/speech/task',json={'run_id':src['run_id'],'instruction':text},headers=self.headers)
        self.assertEqual(response.status_code,200,response.text[:180])
        self.assertEqual(response.json()['source_id'],src['run_id'])
        return response.json()

    def test_independent_settings_not_written_to_http(self):
        self.assertEqual(self.client.get('/speech/status').status_code,403)
        self.assertEqual(self.bridge.configure(SETTING),'ONLINE\tfixture-model')
        status=self.client.get('/speech/status',headers=self.headers)
        self.assertTrue(status.json()['online'])
        self.assertNotIn(DUMMY,status.text)
        self.assertNotIn(self.bridge.session,status.text)
        self.assertIn("账号与模型设置",self.client.get('/',headers=self.headers).text)
        self.bridge.active=1
        self.assertEqual(self.bridge.configure("CLEAR"),"BUSY")
        self.assertTrue(openai_api.ready())
        self.bridge.active=0
        self.assertEqual(self.bridge.configure("CLEAR"),"OFFLINE")
        self.assertFalse(openai_api.ready())

    def test_control_closed_and_rejected_settings(self):
        for message in ('SET','SET\tfixture-model\t!','SET\tfixture-model\t','SET\tfixture-model\tYQ==','\n','A'*2800):
            self.assertEqual(self.bridge.configure(message),'INVALID')
            self.assertFalse(openai_api.ready())
        for value in ('STOP\n',''):
            stopped=[]
            with patch.object(sys,'stdin',io.StringIO(value)):
                desktop_host.control(self.bridge,lambda:stopped.append(True))
            self.assertEqual(stopped,[True])

    def test_local_tasks_cannot_invoke_model(self):
        self.bridge.configure(SETTING)
        r=self.demo()
        for query,want in [('分数怎么算','231 ÷ 251'),('交并比有什么用','65 ÷ 85'),
                            ('为什么要分帧','32 毫秒'),('NPZ 是什么','251 次判断'),('本轮结果','82.70%')]:
            with self.subTest(query=query):
                result=self.submit(r,query)
                self.assertIn(want,result['text'])
                self.assertNotIn('updated',result)
                self.assertNotIn(DUMMY,str(result))
        self.assertEqual(self.bridge.active,0)

    def test_preview_preserves_current_run_and_apply_uses_new_batch(self):
        r=self.demo()
        preview=self.submit(r,'比较门限 0.18 和 0.02')
        self.assertNotIn('updated',preview)
        self.assertEqual(preview['choices'],[.18,.02])
        self.assertIn('16.44 个百分点',preview['text'])
        fixed=self.submit(r,'用门限 0.18 重新分析')['updated']['report']
        self.assertNotEqual(r['run_id'],fixed['run_id'])
        self.assertEqual(r['input_sha256'],fixed['input_sha256'])
        self.assertEqual(r['ref_sha256'],fixed['ref_sha256'])
        self.assertEqual(fixed['options']['mode'],'fixed')
        self.assertAlmostEqual(fixed['node2']['score'],66.26,places=2)
        self.assertEqual(len(fixed['trials']),1)
        for original in (r,fixed):
            bundle=self.client.post('/speech/export',json={'run_id':original['run_id']},headers=self.headers)
            self.assertEqual(verify_bundle(bundle.content,WAV,REF),original)

    def test_modes_and_custom_threshold(self):
        r=self.demo()
        for query,mode,cut,want in [
            ('盲测这段录音','blind',.01089,85.29),('帮我去噪，找出口令并评分','compare',.02,82.70),
            ('用 0.005 重新分析','fixed',.005,85.96),('恢复课程默认值','fixed',.18,66.26)]:
            with self.subTest(query=query):
                r=self.submit(r,query)['updated']['report']
                self.assertEqual(r['options']['mode'],mode)
                self.assertEqual(r['threshold'],cut)
                self.assertAlmostEqual(r['node2']['score'],want,places=2)

    def test_missing_reference_never_borrows_demo_grade(self):
        a=Session(WAV).plan()
        p,b=local_task.execute(a,'比较 0.18 与 0.02')
        self.assertIsNone(b)
        self.assertNotIn('%',p['text'])
        self.assertIn('参考',p['text'])
        p,b=local_task.execute(a,'去噪并定位')
        self.assertEqual(b.options.mode,'blind')
        self.assertIsNone(b.selected.grade)
        self.assertNotIn('82.70',p['text'])
        with self.assertRaises(dsp.DataError):
            local_task.execute(a,'对照调参')

    def test_task_respects_original_window_and_q(self):
        s=Session(WAV,REF,Options(window=128,q=26,mode='blind')).plan()
        _,r=local_task.execute(s,'用门限 0.02 重新分析')
        self.assertEqual(r.options,Options(.02,128,26,'fixed'))
        self.assertEqual(len(r.frames.time),501)
        self.assertEqual(r.audio.digest,s.audio.digest)
        self.assertNotEqual(r.run_id,s.run_id)

    def test_unsupported_instructions_preserve_result(self):
        r=self.demo()
        for query in ('把录音提交到平台','换一个 Q=25','比较门限 0.5 和 1.5','请帮我翻译','不要盲测','随便聊聊天',
                      '比较门限 0.2 和 0.2','用门限 0.02 盲测','试试 0.1 0.2 0.3','盲测和对照调参','比较门限 18% 和 2%'):
            bad=self.client.post('/speech/task',headers=self.headers,json={'run_id':r['run_id'],'instruction':query})
            self.assertEqual(bad.status_code,400,query)
        self.assertIn('82.70%',self.submit(r,'本轮结果')['text'])

    def test_questions_do_not_run_a_new_task(self):
        r=self.demo()
        for query,parts in (
                ('对照调参是什么意思？',('根据参考分数','最多试三次')),
                ('别分析，告诉我本轮结果',('82.70%','65 帧')),
                ('这 4 秒里有 166 帧本来就没人说话，普通正确率还有 66.14%，为什么？',('166 ÷ 251','交并比为 0%','26.45%')),
                ('默认门限 0.18 为什么没通过',('漏 39 帧','66.26%','未通过定位自测')),
                ('66.26% 到底怎么计算',('46 ÷ 85','212 ÷ 251','66.26%')),
                ('为什么门限 0.02 可以通过？',('漏 20 帧','82.70%')),
                ('什么是口令？',('三段合成音',)),
                ('比较 0.18 和 0.02 有什么区别？',('16.44 个百分点',))):
            with self.subTest(query=query):
                row=self.submit(r,query)
                self.assertNotIn('updated',row)
                for expected in parts:
                    self.assertIn(expected,row['text'])
        self.assertIn('82.70%',self.submit(r,'本轮结果')['text'])

    def test_seconds_are_not_thresholds(self):
        r=self.demo()
        for q in ('为什么 0.41 秒到 0.76 秒有 22 帧','0.41～0.76秒共多少帧','410ms-760ms有几帧',
                  '0.41至0.76有多少帧','为什么 410 毫秒到 0.76 秒有 22 帧？'):
            with self.subTest(q=q):
                reply=self.submit(r,q)
                self.assertEqual(reply['choices'],[])
                self.assertNotIn('updated',reply)
                self.assertIn('47 − 26 ＋ 1 = 22 帧',reply['text'])
                self.assertIn('0.416 秒',reply['text'])
                self.assertIn('0.752 秒',reply['text'])
        for window in (128,256,512):
            session=Session(WAV,REF,Options(window=window)).plan()
            reply,change=local_task.execute(session,"为什么 0.41 秒到 0.76 秒有 22 帧")
            expected=sum(.41<=v<=.76 for v in session.frames.time)
            self.assertIn(f'= {expected} 帧',reply['text'])
            self.assertIsNone(change)
        counts=self.submit(r,'为什么是 85 帧和 166 帧？')
        self.assertIn('85 帧口令、166 帧空隙',counts['text'])
        self.assertIn('29 帧',counts['text'])
        self.assertIn('34 帧',counts['text'])
        self.assertIn('0 帧',self.submit(r,'0.001 秒到 0.002 秒有多少帧？')['text'])
        self.assertEqual(self.submit(r,'比较门限0.18和0.02')['choices'],[.18,.02])

    def test_expired_task_and_scope(self):
        r=self.demo()
        data={'instruction':'盲测','run_id':r['run_id']}
        refused=self.client.post('/speech/task',headers=self.headers,json=dict(data,model='wrong'))
        self.assertEqual(refused.status_code,422)
        self.client.post('/speech/forget',headers=self.headers,json={'run_id':r['run_id']})
        self.assertEqual(self.client.post('/speech/task',headers=self.headers,json=data).status_code,409)


if __name__=='__main__':
    unittest.main()
