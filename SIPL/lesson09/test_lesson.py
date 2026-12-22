"""课堂回归只用独立内存数据库和模拟的问答。"""
import unittest,json,sqlite3,sys,uuid
from collections import Counter
import httpx
from unittest.mock import patch,Mock
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'lesson09'),str(ROOT)]
import learning,verify
import openai_api as api
from course import make,verdict,TITLES
from fastapi.testclient import TestClient

def setUpModule():
    # Keep the shared memory database alive while FastAPI serves test requests.
    global client,tutor
    uri=f"file:signaldesk-{uuid.uuid4().hex}?mode=memory&cache=shared"
    def connect():
        con=sqlite3.connect(uri,uri=True)
        con.row_factory=sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        return con
    keeper=connect()
    unittest.addModuleCleanup(keeper.close)
    unittest.enterModuleContext(patch.object(learning,"connect",connect))
    # Keep chmod inert and opt out of the personal course pack in these tests.
    db_path=Mock()
    db_path.parent=ROOT/'tests'
    unittest.enterModuleContext(patch.object(learning,"DB",db_path))
    unittest.enterModuleContext(patch.object(api,"_settings",("","")))
    # Importing app initializes the tables. Do this only after isolating its DB.
    from app import app,tutor
    learning.init()
    client=unittest.enterModuleContext(TestClient(app,headers={'X-Classroom':'1'}))

def post(path,payload):
    r=client.post('/api/'+path,json=payload)
    assert r.status_code==200,r.text
    return r.json()
def lesson(topic,answer='',action="answer",guess=False):
    ver=learning.snapshot()['cards'][topic]['ver']
    return post('practice',{'topic':topic,'answer':answer,'action':action,'version':ver,'guess':guess})
class Tests(unittest.TestCase):
    def setUp(self):
        api.configure("","")
        with learning.connect() as db:
            self.assertEqual(db.execute("PRAGMA database_list").fetchone()[2],"")
            for t in ['samples','config','cards','problem_state']:db.execute('DELETE FROM '+t)
    def test_problems_are_locked_local_and_scoped(self):
        from lesson09 import real_exam
        data=client.get('/api/problems').json()
        self.assertFalse(data['records'])
        self.assertEqual(set(int(x['section'].split('.')[0]) for x in data['items']),{1,2,3,4,5,7,8})
        self.assertEqual(set(s['group'] for s in data['sources'].values()),{'exam','original','book','homework'})
        for row in data['items']:
            self.assertFalse(set(row)&{'key','steps','hints','feedback','answer','probe'})
            a=real_exam.perform(real_exam.Work(id=row['id']))
            self.assertFalse(set(a)&{'lesson','probeResult','key','steps','answer'})
            self.assertEqual(a['probe'],'')  # Empty progress flag, no probe problem or key
            self.assertEqual(a['hints'],[])
            self.assertEqual(a['status'],'new')
        self.assertEqual(client.post('/api/problems',json={'id':'none'}).status_code,404)
        self.assertEqual(client.post('/api/problems',json={'id':'g31301','action':'probe','choice':'B'}).status_code,400)
        self.assertEqual(client.post('/api/ask',json={'question':'为什么','exercise_id':'g31301'}).status_code,409)
        self.assertEqual(client.post('/api/problems',headers={'X-Classroom':''},json={'id':'g31301'}).status_code,403)
    def test_hint_reveal_retry_guesses_and_evidence(self):
        from lesson09 import real_exam
        def take(action,v,**kwargs):
            return post('problems',dict(id='g31301',action=action,version=v,**kwargs))
        a=take('hint',0)
        self.assertNotIn('lesson',a)
        self.assertEqual(len(a['hints']),1)
        self.assertEqual(take('open',0)['hints'],a['hints'])
        self.assertFalse(real_exam.learning_card())
        self.assertEqual(client.post('/api/problems',json={'id':'g31301','action':'answer','choice':'D'}).status_code,409)
        a=take('answer',1,choice='D',guess=True)
        self.assertEqual(a['status'],'guess')
        self.assertTrue(a['last']['assisted'])
        self.assertTrue(a['revisit'])
        self.assertNotIn('probeResult',a['lesson'])
        self.assertEqual(len(a['lesson']['probe']),2)
        b=take('probe',2,choice='A')
        self.assertEqual(b['probe'],'wrong')
        self.assertTrue(b['revisit'])
        b=take('retry',3)
        self.assertNotIn('lesson',b)
        self.assertEqual(take('answer',4,choice='D')['status'],'fix')
        a=take('undo',5)
        self.assertEqual(a['status'],'guess')
        self.assertEqual(a['tries'],1)
        self.assertEqual(len(real_exam.learning_card()),1)
        self.assertTrue(all(c['attempts']==0 for c in learning.snapshot()['cards'].values()))
    def test_each_distractor_gets_its_own_next_step(self):
        from lesson09 import real_exam
        _,items=real_exam.bank()
        for k,q in items.items():
            step=lambda op,n,**kw:real_exam.perform(real_exam.Work(id=k,version=n,action=op,**kw))
            a=step('hint',0)
            b=step('hint',1)
            self.assertEqual(len(a['hints']),1)
            self.assertEqual(len(b['hints']),2)
            self.assertNotEqual(*b['hints'])
            self.assertNotIn('lesson',b)
            self.assertTrue(len(q['steps'])>=2)
            self.assertTrue(q['check'] and q['focus'])
            if q['options']:
                version=2
                for i,fb in enumerate(q['feedback']):
                    if fb=='+':continue
                    r=step('answer',version,choice=chr(i+65))
                    self.assertEqual(r['error'],fb)
                    self.assertNotIn('lesson',r)
                    self.assertEqual(r['status'],'wrong')
                    version+=1
                c=step('answer',version,choice=q['key'])
                self.assertEqual(c['status'],'fix')
            else:
                c=step('answer',2,text='我的推导')
                self.assertEqual(c['status'],'pending')
                self.assertTrue(c['revisit'])
            self.assertEqual(c['lesson']['steps'],q['steps'])
            self.assertEqual(c['lesson']['key'],q['key'])
            p=step('probe',c['version'],choice=q['probe'][2])
            self.assertEqual(p['probe'],'right')
            self.assertEqual(p['lesson']['probeResult']['why'],q['probe'][3])
    def test_guide_is_not_an_attempt_or_an_online_prompt(self):
        from lesson09 import real_exam
        q=post('problems',{'id':'g31301','action':'show'})
        self.assertEqual(q['tries'],0)
        self.assertFalse(real_exam.learning_card())
        self.assertEqual(q['status'],'view')
        with patch.object(api,'complete',side_effect=AssertionError('no real model')):
            for mode in ['auto','hint','full']:
                ans=client.post('/api/ask',json={'question':'为什么','exercise_id':'g31301','depth':mode})
                self.assertEqual(ans.status_code,200)
                header,answer=map(json.loads,ans.text.splitlines())
                self.assertTrue(header['info']['private'])
                self.assertEqual(header['info']['exercise_id'],'g31301')
                if mode=='full':self.assertIn('自检',answer['text'])
                if mode=='hint':self.assertNotIn('自检',answer['text'])
            for data in [dict(mode='model'),dict(recording=True),dict(material_id='z3.7')]:
                self.assertEqual(client.post('/api/ask',json={'exercise_id':'g31301','question':'第一步',**data}).status_code,409)
        post('problems',dict(id='g31301',action='retry',version=1))
        r=post('problems',dict(id='g31301',action='answer',version=2,choice='D'))
        self.assertEqual(r['status'],'fix')
    def test_open_ended_is_not_automatically_marked_correct(self):
        from lesson09 import real_exam
        def submit(**data):
            return client.post('/api/problems',json={'id':'b01',**data})
        self.assertEqual(submit(action='answer',text='').status_code,400)
        self.assertEqual(submit(action='assess').status_code,400)
        self.assertEqual(submit(action='answer',text=str(uuid.uuid4())).status_code,400)
        r=submit(action='answer',text='一个任意的答案').json()
        self.assertEqual(r['status'],'pending')
        self.assertEqual(submit(action='assess',version=1,step=39).status_code,400)
        r=submit(action='assess',version=1,step=2).json()
        self.assertEqual(r['status'],'missed')
        data=client.get('/api/export/card').json()
        self.assertEqual(data['practice'][0]['review'],r['lesson']['steps'][1][0])
        self.assertNotIn('一个任意的答案',json.dumps(data,ensure_ascii=False))
        self.assertNotIn('一个任意的答案',client.get('/api/problems').text)
        self.assertEqual(submit(action='assess',version=2,step=0).json()['status'],'matched')
        self.assertEqual(submit(action='undo',version=3).json()['tries'],0)
        self.assertFalse(real_exam.learning_card())
    def test_exam_sources_scope_and_unique_paper_positions(self):
        from lesson09 import real_exam
        data=client.get('/api/problems').json()
        sources={k:s for k,s in data['sources'].items() if s['group']=='exam'}
        rows=[q for q in data['items'] if q['src'] in sources]
        self.assertEqual(len(rows),297)
        self.assertEqual(len({(q['src'],q['loc']) for q in rows}),297)
        self.assertEqual({q['section'].split('.')[0] for q in rows},set('1234578'))
        self.assertEqual(Counter(sources[q['src']]['name'] for q in rows),{
            '中国科学院大学':25,'中国海洋大学':62,'南京理工大学':49,'广东工业大学':22,
            '山东大学':14,'上海科技大学':76,'西安电子科技大学':49})
        self.assertEqual(set(s['name'] for s in sources.values()),real_exam.EXAM_SCHOOLS)
        self.assertEqual(len(sources),20)
        self.assertEqual(len({s['sha256'] for s in sources.values()}),20)
        self.assertEqual({int(s['caption'][:4]) for s in sources.values()},set(range(2014,2026)))
        paths={'中国科学院大学':'https://admission.ucas.ac.cn/','中国海洋大学':'https://yz.ouc.edu.cn/',
               '南京理工大学':'https://gs.njust.edu.cn/','广东工业大学':'https://yzw.gdut.edu.cn/',
               '山东大学':'https://qlyxjxgl.sdu.edu.cn/','上海科技大学':'https://sist.shanghaitech.edu.cn/',
               '西安电子科技大学':'https://raw.githubusercontent.com/devindang/xidian811-821/df017f6c42decff89a540d67075953e4f1050823/'}
        for s in sources.values():
            self.assertRegex(s['sha256'],r'^[0-9a-f]{64}$')
            self.assertTrue(s['url'].startswith(paths[s['name']]))
            if s['name']=='西安电子科技大学':self.assertIn('非校方发布页',s['note'])
    def test_exam_image_hints_steps_and_local_coaching(self):
        q=post('problems',dict(id='u10'))
        self.assertEqual(q['image'][0],'u10.svg')
        fig=client.get('/ui/fig/'+q['image'][0])
        self.assertEqual(fig.status_code,200)
        self.assertIn('image/svg+xml',fig.headers['content-type'])
        q=post('problems',dict(id='t2501',action='hint'))
        self.assertEqual(len(q['hints']),1)
        self.assertNotIn('lesson',q)
        q=post('problems',dict(id='t2501',action='show',version=q['version']))
        pic=client.get('/ui/fig/'+q['lesson']['solutionImage'][0])
        self.assertIn('image/svg+xml',pic.headers['content-type'])
        with patch.object(api,'complete',side_effect=AssertionError('no real model')):
            res=client.post('/api/ask',json={'question':'第 2 步怎么做','exercise_id':'t2501'})
            self.assertEqual(res.status_code,200)
            h,a=map(json.loads,res.text.splitlines())
            self.assertTrue(h['info']['private'])
            self.assertIn(q['lesson']['steps'][1][1],a['text'])
            blocked=client.post('/api/ask',json={'question':'讲解','exercise_id':'t2501','mode':'model'})
            self.assertEqual(blocked.status_code,409)
    def test_practice_homework_sources_and_local_images(self):
        from lesson09 import real_exam
        data=client.get('/api/problems').json()
        hw=[q for q in data['items'] if data['sources'][q['src']]['group']=='homework']
        self.assertEqual(len(hw),304)
        original=[q for q in data['items'] if data['sources'][q['src']]['group']=='original']
        self.assertEqual(len(original),910)
        self.assertEqual(sum(data['sources'][q['src']]['group']=='book' for q in data['items']),44)
        self.assertEqual(len(set(q['id'] for q in data['items'])),1555)
        self.assertEqual(len(set(q['stem'] for q in data['items'])),1555)
        self.assertEqual(sum(data['sources'][q['src']]['url'].startswith('https://ocw.mit.edu/') for q in hw),299)
        self.assertTrue(all(data['sources'][q['src']]['url'].startswith(
            ('https://ocw.mit.edu/','https://xuanshu.hep.com.cn/','https://est.tongji.edu.cn/')) for q in hw))
        self.assertEqual({q['section'].split('.')[0] for q in hw},set('1234578'))
        self.assertTrue(all(q['stem'] for q in hw))
        self.assertEqual(hw[0]['id'],'zh735')
        self.assertFalse(any(data['sources'][q['src']]['url'] for q in original))
        with patch.object(Path,'is_file',return_value=True):
            self.assertNotIn('localRef',real_exam.perform(real_exam.Work(id='g10301')))
        for filename in ('本机评注.sipl','个人课程.sipl',''):
            with patch.object(Path,'is_file',lambda p:p.name==filename):
                item=real_exam.perform(real_exam.Work(id='zh735'))
                self.assertEqual(item.get('localRef'),'c166' if filename else None)
        q=post('problems',dict(id='h0106d'))
        self.assertEqual(q['localRef'],'m01p_2')
        self.assertNotIn('solutionImage',q)
        page=client.get('/api/library/card/'+q['localRef']).json()
        self.assertEqual((page['doc'],page['page']),('mit01-problems',2))
        pic=client.get('/api/library/image/mit01-problems/2')
        self.assertTrue(pic.content.startswith(b'\xff\xd8\xff'))
        self.assertEqual(pic.headers['content-type'],'image/jpeg')
        lesson=post('problems',dict(id=q['id'],action='show'))['lesson']
        for file in [q['image'][0],lesson['solutionImage'][0]]:
            fig=client.get('/ui/fig/'+file)
            self.assertEqual(fig.status_code,200)
            self.assertIn('image/svg+xml',fig.headers['content-type'])
        self.assertEqual(client.get('/ui/math/katex.min.js').status_code,200)
        self.assertEqual(client.get('/ui/math/fonts/KaTeX_Main-Regular.woff2').status_code,200)
    def test_guess_needs_a_new_probe_and_replay(self):
        from lesson09 import real_exam
        item=real_exam.bank()[1]['g31301']
        def take(action,v,**kw):
            return post('problems',dict(id=item['id'],action=action,version=v,**kw))
        take('hint',0)
        self.assertEqual(take('answer',1,choice=item['key'])['status'],'guided')
        r=take('probe',2,choice=item['probe'][2])
        self.assertFalse(r['revisit'])
        take('retry',3)
        r=take('answer',4,choice=item['key'],guess=True)
        self.assertTrue(r['revisit'] and r['probe_retry'])
        self.assertNotIn('probeResult',r['lesson'])
        self.assertIn('待验证',r['label'])
        r=take('probe',5,choice=item['probe'][2],guess=True)
        self.assertEqual(r['probe'],'guess')
        self.assertTrue(r['revisit'])
        self.assertNotIn('probeResult',take('probe_retry',6)['lesson'])
        r=take('probe',7,choice=item['probe'][2])
        self.assertEqual(r['probe'],'fix')
        self.assertFalse(r['revisit'])
        self.assertNotIn('待验证',r['label'])
        self.assertEqual(client.post('/api/problems',json={'id':'g31301','version':8,'action':'probe','choice':'B'}).status_code,400)
    def test_homework_card_and_step_prompts(self):
        from lesson09 import real_exam
        def ask(question,k=''):
            r=client.post('/api/ask',json=dict(question=question,exercise_id=k))
            self.assertEqual(r.status_code,200)
            h,p=map(json.loads,r.text.splitlines())
            return h['info'],p['text']
        with patch.object(api,'complete',side_effect=AssertionError('must stay local')):
            post('problems',dict(id='g10301',action='show'))
            post('problems',dict(id='g10301',action='retry',version=1))
            r=post('problems',dict(id='g10301',action='show',version=2))
            self.assertFalse(r['last'])
            self.assertFalse(real_exam.learning_card())
            self.assertEqual(client.post('/api/problems',json=dict(id='g10301',version=3,action='assess')).status_code,400)
            post('problems',dict(id='h0106d',action='answer',text='先定端点'))
            post('problems',dict(id='h0106d',version=1,action='assess',step=2))
            info,body=ask('我的学习卡')
            self.assertEqual(info['review_id'],'h0106d')
            self.assertIn('第 2 步',body)
            self.assertNotIn('先定端点',body)
            for k in ('b02','h0102'):
                lesson=post('problems',dict(id=k,action='show'))['lesson']
                info,body=ask(lesson['more'][0],k)
                self.assertEqual(info['exercise_id'],k)
                self.assertTrue(info['private'])
                self.assertTrue(body.startswith(lesson['more'][1]))
                self.assertIn(lesson['steps'][1][1],ask('再解释第 2 步，为什么这样做？',k)[1])
                self.assertIn('一共分为',ask('解释第 39 步',k)[1])
    def test_offline_classroom(self):
        page=client.get("/classroom")
        self.assertEqual(page.status_code,200)
        self.assertIn('href="/"',page.text)
        self.assertEqual(client.get('/api/state').json()['online_ready'],False)
        with patch.object(api,"complete",side_effect=AssertionError("unexpected request")):
            data=client.post('/api/ask',json=dict(question='什么是信号？'))
            self.assertTrue(json.loads(data.text.splitlines()[-1])['done'])
            self.assertEqual(client.post('/api/ask',json=dict(question='问',mode="model")).status_code,409)
    def test_speech_demo_tutor_uses_the_right_kind_of_score(self):
        last=""
        with patch.object(api,'complete',side_effect=AssertionError("unexpected request")):
            for q,expected,part in [
                ('为什么看32毫秒挪16毫秒','LAB_FRAME','251 帧'),
                ('为什么要这样','LAB_FRAME','Hann 窗'),
                ('口令是什么','LAB_REASON','开灯'),
                ('为什么有166帧','LAB_COUNT','22 帧'),
                ('交并比有啥用','LAB_IOU','两边都圈'),
                ('一声没找到，正确率为什么有66.14%？','LAB_EMPTY','26.45%'),
                ('66.26怎么算','LAB_SCORE','212 ÷ 251'),
                ('0.005呢','LAB_SCREEN','73 ÷ 90'),
                ('门限是什么','LAB_GATE','0.001'),
                ('NPZ，WAV是什么','LAB_FILES','stage3_result.npz'),
                ('为什么要交本轮逐帧结果和两份NPZ','LAB_HANDOFF','0.496'),
                ('active_mask和detected_events有什么区别','LAB_HANDOFF','62.79%'),
                ('怎么去噪','LAB_NOTCH','18.93')]:
                data=client.post('/api/ask',json=dict(question=q,last_key=last))
                self.assertEqual(data.status_code,200)
                chunks=[json.loads(line) for line in data.text.splitlines()]
                last=chunks[0]['info']['key']
                self.assertEqual(last,expected,q)
                self.assertIn(part,chunks[1]['text'])
                self.assertTrue(chunks[-1]['done'])
    def test_classroom_consent(self):
        api.configure("gpt-test","fake-for-classroom-test")
        state=client.get('/api/state').json()
        self.assertEqual(state['model'],"gpt-test")
        self.assertNotIn("fake-for",json.dumps(state))
        self.assertEqual(state["efforts"],list(api.EFFORT))
        post("preferences",{"text":"偏好仅在勾选后传输"})
        payload=dict(question="什么是信号？",mode="model",effort="medium")
        with patch.object(api,"complete",return_value=["示范","回答"]) as model:
            answer=client.post('/api/ask',json=payload)
            self.assertTrue(json.loads(answer.text.splitlines()[-1])['done'])
            model.assert_called_once()
            messages,effort=model.call_args.args
            self.assertEqual(effort,"medium")
            self.assertIn("什么是信号？",messages[1]["content"])
            self.assertNotIn("偏好仅在勾选后传输",messages[1]["content"])
            self.assertNotIn("最近一轮对话",messages[1]["content"])
            answer=client.post('/api/ask',json={**payload,"prior":"上一轮对话","personal":True})
            self.assertEqual(answer.status_code,200)
            text=model.call_args.args[0][1]["content"]
            self.assertIn("偏好仅在勾选后传输",text)
            self.assertIn("上一轮对话",text)
            invalid=client.post('/api/ask',json={**payload,"question":"sk-"+"x"*20})
            self.assertEqual(invalid.status_code,400)
            self.assertEqual(model.call_count,2)
        with patch.object(api,"complete",side_effect=api.Problem("响应中断")):
            reply=client.post('/api/ask',json=payload)
            final=json.loads(reply.text.splitlines()[-1])
            self.assertIn("响应中断",final["error"])
            self.assertNotIn("done",final)

    def test_ask_through_mock_responses(self):
        """Exercise FastAPI, topic retrieval, transport, SSE and NDJSON together."""
        api.configure("gpt-fixture","fake-for-classroom-test")
        captured=[]
        def handle(req):
            captured.append(json.loads(req.content))
            data=('data: {"type":"response.output_text.delta","delta":"回答片段"}\n\n'
                  'data: {"type":"response.completed","response":{"status":"completed"}}\n\n')
            return httpx.Response(200,content=data.encode(),headers={"Content-Type":"text/event-stream"})
        perform=api.complete
        transport=httpx.MockTransport(handle)
        with patch.object(api,"complete",lambda m,e:perform(m,e,transport=transport)):
            reply=client.post('/api/ask',json=dict(question="什么是信号？",mode="model"))
        events=[json.loads(line) for line in reply.text.splitlines()]
        self.assertEqual([e.get("text") for e in events if e.get("text")],["回答片段"])
        self.assertTrue(events[-1]["done"])
        self.assertEqual(len(captured),1)
        body=captured[0]
        self.assertEqual([m["role"] for m in body["input"]],["system","user"])
        self.assertIn("本地参考讲义",body["input"][1]["content"])
        self.assertNotIn("该主题学习摘要",body["input"][1]["content"])
        self.assertNotIn("reasoning",body)
        self.assertIs(body["store"],False)
    def test_guess(self):
        self.assertEqual(lesson('DELAY','第5秒，我是猜的')['status'],'guess')
        after=learning.snapshot()['cards']['DELAY']
        self.assertIn('第 1 秒',after['exercise']['question'])
        self.assertNotEqual(make('DELAY',after['i']).answer,5)
        self.assertEqual(lesson('DELAY','6，因为1+5=6')['status'],'reason')
        self.assertIn('倒推',learning.snapshot()['cards']['DELAY']['exercise']['skill'])
        lesson('DELAY',action='undo')
        self.assertEqual(learning.snapshot()['cards']['DELAY']['last'][0]['status'],'guess')
        lesson('DELAY',action='clear')
        self.assertEqual(learning.snapshot()['cards']['DELAY']['attempts'],0)
    def test_synthetic(self):
        for s in ("模拟学生答 5 秒","C","第 5 秒或第 6 秒"):
            self.assertEqual(lesson("DELAY",s)['status'],'unclear')
        self.assertFalse(learning.snapshot()['cards']['DELAY']['attempts'])
    def test_text(self):
        for key in TITLES:
            for i in range(18):
                ex=make(key,i)
                self.assertEqual(verdict(key,ex,str(ex.answer),False,False),"number")
        self.assertEqual(verdict("DELAY",make("DELAY",0),"五秒，因为二加三等于五",False,False),"reason")
        self.assertEqual(verdict("DELAY",make("DELAY",0),"第2秒拍手，第5秒输出",False,False),"number")
        self.assertEqual(verdict("DELAY",make("DELAY",0),"5，因为2+3=9",False,False),"conflict")
    def test_distinguish(self):
        self.assertEqual(lesson("CONV","第1拍是0，因为没有输入")["status"],"conflict")
        self.assertEqual(lesson("CONV","0，因为抵消")["status"],"guided")
        self.assertEqual(lesson("DELAY","5")["status"],"number")
        self.assertNotIn('从输入',learning.recall('CONV')[1])
        self.assertIn('提示后',learning.recall('CONV')[1])
    def test_stale(self):
        lesson("GAIN","6")
        r=client.post("/api/practice",json=dict(action="answer",topic="GAIN",version=0,answer="6"))
        self.assertEqual(r.status_code,409)
    def test_bound(self):
        for i in range(22):
            lesson("DELAY",action="show")
        c=learning.snapshot()["cards"]["DELAY"]
        self.assertEqual(len(c["last"]),2)
        self.assertLessEqual(len(learning.recall('DELAY')[1]),180)
        self.assertEqual(learning.samples(),[])
    def test_separation(self):
        post("preferences",{"text":"偏好不进入训练集"})
        data=dict(topic='CONV',question='小测题',response='解答')
        post('samples',data)
        self.assertFalse(learning.export("train") or learning.export("eval"))
        self.assertEqual(client.post('/api/samples',json=data).status_code,409)
        data.update(id=learning.samples()[0]['id'],stage='train')
        post('samples',data)
        self.assertNotIn('偏好不进入训练集',learning.export("train"))
        self.assertEqual(json.loads(learning.export("train"))["messages"][-1]["content"],"解答")
        data['stage']='eval';post('samples',data)
        self.assertFalse(learning.export("train"))
        self.assertEqual(json.loads(learning.export("eval"))["reference"],"解答")
        self.assertEqual(learning.snapshot()["cards"]['CONV']['attempts'],0)
    def test_feedback(self):
        row=dict(topic='CONV',question='问',response='答')
        post('samples',row)
        row.update(id=learning.samples()[0]['id'],stage='train',feedback={
            'student':'clear','source':'ai','review':'verified','transfer':'later','comment':'个人笔记'})
        post('samples',row)
        self.assertEqual(learning.samples()[0]['feedback']['transfer'],'later')
        self.assertNotIn('个人笔记',learning.export('train'))
        row['feedback']['review']='wrong'
        self.assertEqual(post('samples',row)['stage'],'pending')
        self.assertFalse(learning.export('train'))
        row['response']='更正后的内容'
        self.assertEqual(post('samples',row)['stage'],'pending')
        self.assertFalse(learning.samples()[0]['feedback'])
        client.delete('/api/samples/'+str(row['id']))
        with learning.connect() as db:self.assertEqual(db.execute('SELECT count(*) FROM feedback').fetchone()[0],0)
    def test_retrieve(self):
        for q,k in json.loads((learning.HOME.parent/'lesson06/questions.json').read_text(encoding='utf-8')):
            self.assertEqual(tutor.match(q),k)
        self.assertEqual(tutor.match('什么是频谱？'),'SPECTRUM')
        self.assertEqual(tutor.match('为什么采样会造成频谱重叠'),'SAMPLE_ALIAS')
        self.assertEqual(tutor.match('阶跃响应能用卷积求吗'),'CONV')
    def test_pitch(self):
        q="为什么录音延迟了，音调却不变？请举个例子。"
        data=client.post('/api/ask',json=dict(question=q)).text
        self.assertIn("440",data)
        self.assertIn("2πf₀t−2πf₀a",data)
        self.assertNotIn("X(f) = 2πf",data)
    def test_conv(self):
        prev=tutor.planned('为什么有重叠，卷积却可能等于零？',{},'')
        result=verify.solve('那为什么第1拍有两项？',prev)
        self.assertIn('x[0] × h[1]',result)
        self.assertIn('x[1] × h[0]',result)
        self.assertIn('y=[1, 0, -1]',result)
        self.assertIn('y=[4, 13, 22, 15]',verify.solve('卷积 x=[1,2,3], h=[4,5]'))
        rng=np.random.default_rng(42)
        for _ in range(100):
            x=rng.integers(-6,7,int(rng.integers(1,15))).tolist()
            h=rng.integers(-6,7,int(rng.integers(1,15))).tolist()
            self.assertEqual([v for v,_ in verify.convolve(x,h)],np.convolve(x,h).tolist())
if __name__=='__main__':unittest.main(verbosity=2)
