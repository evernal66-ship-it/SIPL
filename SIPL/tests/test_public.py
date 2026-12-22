"""SIPL regression tests. All HTTP uses in-memory ASGI or MockTransport."""
import json
from pathlib import Path
import os, secrets, sys, unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'lesson09')]
from speech.engine import DEMO_FILE, DEMO_REF, Session, Options
from speech import agent, insight
import openai_api as api
from model_services import SERVICES, Route, validate
from public_accounts import PublicAccounts, profile_dir
from chatgpt_login import Vault
from desktop_host import Desktop
from usage_counts import UsageCounts

ENDPOINT='https://sipl-insights.test.workers.dev/v1/counts'
MODELS={'doubao':'ep-example','glm':'glm-5.4','api':'gpt-5-mini','deepseek':'deepseek-flash'}
def event(*objects):
    text=''.join('data: '+json.dumps(k,ensure_ascii=False)+'\n\n' for k in objects)+'data: [DONE]\n\n'
    return httpx.Response(200,content=text.encode(),headers={'content-type':'text/event-stream'})
def delta(text,finish=None,reason=None):
    return {'choices':[{'delta':{'content':text,'reasoning_content':reason},'finish_reason':finish}]}
def normal(chat=True):
    if chat:return event(delta(None,reason='内部草稿'),delta('验证'),delta('成功','stop'))
    return event({'type':'response.output_text.delta','delta':'验证成功'},
                 {'type':'response.completed','response':{'status':'completed'}})
def fakekey():
    return secrets.token_hex(25)

class PublicTests(unittest.TestCase):
    def setUp(self):
        self.temp=self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ,{'LOCALAPPDATA':self.temp}))
        for k in ('_private_filter','_settings','_revision','_preferred'):
            self.enterContext(patch.object(api,k,getattr(api,k)))
        api.guard_private_text(None)
        api.configure('','')
        self.sent=[]
        self.code=200
        def recv(req):
            self.sent.append(req)
            if self.code!=200:
                return httpx.Response(self.code,text=req.headers['Authorization'],headers={'Location':'https://invalid.example/'})
            return normal('chat/completions' in str(req.url))
        self.transport=httpx.MockTransport(recv)
        self.a=PublicAccounts(transport=self.transport)
        self.app=FastAPI()
        self.app.state.usage=UsageCounts(Path(self.temp),endpoint=ENDPOINT,transport=self.transport)
        self.addCleanup(self.app.state.usage.stop)
        self.host=Desktop(self.app)
        self.host.connect_accounts(self.a)
        self.client=TestClient(self.host)
        self.guard={'X-SignalDesk-App':self.host.session,'X-Classroom':'1'}
        self.client.headers.update(self.guard)

    def command(self,action,**kwargs):
        return self.client.post('/api/connection',json={'action':action,'connection':api.status()['connection'],**kwargs})
    def privacy(self,action,enabled):
        return self.client.post('/api/public-privacy',json=dict(action=action,enabled=enabled,connection=api.status()['connection']))
    def save(self,k,token,model='',**kwargs):
        return self.client.post('/api/local-credential',json={'model':model or MODELS[k],'service':k,'key':token,
                                    'revision':api.status()['connection'],**kwargs})
    def test_no_env_or_beta_profile_and_one_time_intro(self):
        self.assertFalse(api.ready())
        self.assertEqual(profile_dir(),Path(self.temp)/'SIPL-Public'/'profile')
        self.assertTrue(self.command('status').json()['needs_setup'])
        self.assertFalse(self.command('status').json()['privacy']['intro_seen'])
        self.assertEqual(self.privacy('intro',False).status_code,200)
        self.assertFalse(self.command('status').json()['needs_setup'])
        self.assertEqual(self.privacy('intro',True).status_code,409)
        another=UsageCounts(self.temp,endpoint=ENDPOINT)
        self.assertTrue(another.seen)
        self.assertFalse(another.enabled)
        self.assertFalse(self.sent)
    def test_guard_invalid_body_and_revision(self):
        key=fakekey()
        missing=TestClient(self.host)
        self.assertEqual(missing.post('/api/local-credential',json={'key':key}).status_code,403)
        self.assertEqual(missing.post('/api/public-privacy',json={}).status_code,403)
        for obj in ({'key':key},{'key':key,'service':'glm','model':None,'revision':'1234'},['token',key]):
            r=self.client.post('/api/local-credential',json=obj)
            self.assertEqual(r.status_code,400)
            self.assertNotIn(key,r.text)
        rev=api.status()['connection']
        self.assertEqual(self.save('api',key).status_code,200)
        self.assertEqual(self.save('api',key,revision=rev).status_code,409)
        self.assertEqual(self.command('effort',effort='high',connection=rev).status_code,409)
        self.assertFalse(self.sent)
    def test_protect_writes_and_fees(self):
        self.assertTrue(self.save('glm',fakekey()).json()['online'])
        self.assertIn('error',self.command('test',service='glm').json())
        self.assertIn('error',self.command('remove',service='glm').json())
        self.assertIn('error',self.command('auto-on').json())
        self.host.active=1
        self.assertEqual(self.privacy('protected',True).status_code,409)
        self.assertEqual(self.save('doubao',fakekey()).status_code,409)
        self.host.active=0
        self.assertFalse(self.sent)
        self.assertTrue(self.command('test',service='glm',confirm=True).json()['model_checked'])
        self.assertEqual(len(self.sent),1)
        self.assertEqual(json.loads(self.sent[0].content)['messages'],[{'role':'user','content':'只回复 OK。'}])
    def test_credential_isolation_roundtrip_and_forget(self):
        known={k:fakekey() for k in SERVICES}
        for name,key in known.items():
            detail=self.save(name,key)
            self.assertTrue(detail.json()['online'])
            self.assertEqual(detail.json()['channel'],name)
            self.assertFalse(detail.json()['automatic'])
            self.assertNotIn(key,detail.text)
        self.assertFalse(self.sent)
        for name,key in known.items():
            info=self.command('use',service=name).json()
            self.assertEqual(info['channel'],name)
            self.assertFalse(info['model_checked'])
            self.assertFalse(api.matches(''))
            self.assertEqual(''.join(api.complete([dict(role='user',content='测试')])), '验证成功')
            req=self.sent[-1]
            self.assertEqual(str(req.url),SERVICES[name][1])
            self.assertEqual(req.headers['authorization'],'Bearer '+key)
            self.assertTrue(api.status()['model_checked'])
            for alt in known.values():
                self.assertNotIn(alt.encode(),req.content)
                self.assertNotIn(alt,json.dumps(self.a.display()))
                self.assertNotIn(alt.encode(),self.a.vault.path.read_bytes())
        self.assertFalse((Path(self.temp)/'SIPL').exists())
        restored=PublicAccounts(transport=self.transport)
        restored.restore()
        self.assertEqual(api.channel(),'api')
        self.assertEqual(len(restored.display()['providers']),4)
        restored.actions('remove','api')
        self.assertFalse(api.ready())
        self.assertFalse(api.possible_secret(known['api']))
        for k in ['doubao','glm','deepseek']:self.assertTrue(api.possible_secret(known[k]))
        again=PublicAccounts(transport=self.transport)
        again.restore()
        self.assertFalse(api.ready())
        self.assertNotIn('api',again.display()['providers'])
    def test_secret_restrictions(self):
        k=fakekey()
        self.save('glm',k)
        self.assertIn('error',self.save('doubao',k).json())
        self.assertIn('error',self.save('api',k,'gpt-'+k).json())
        self.assertIn('error',self.save('glm',fakekey(),'https://invalid.example').json())
        self.save('api',fakekey())
        for text in [k,'sk-'+fakekey(),fakekey()[:32]+'.'+fakekey()[:14]]:
            with self.assertRaises(api.Problem):list(api.complete([dict(role='user',content='意外内容'+text)]))
        for service,model in [('api','gpt-'),('glm','ep-foo'),('deepseek','o3'),('doubao','ep-'),('other','bad')]:
            with self.assertRaises(api.Problem):validate(service,model,fakekey())
        self.assertFalse(self.sent)
    def test_privacy_stop_and_restore_offline(self):
        self.privacy('intro',True)
        self.save('glm',fakekey())
        self.command('auto-on',confirm=True)
        self.host.usage.increment('audio')
        s=self.privacy('protected',True).json()
        self.assertTrue(s['privacy']['protected'])
        self.assertFalse(s['online'] or s['automatic'] or s['privacy']['improve'])
        self.assertIn('error',self.save('doubao',fakekey()).json())
        self.assertIn('error',self.command('use',service='glm').json())
        self.assertIn('error',self.command('login').json())
        self.assertIn('error',self.command('test',service='glm',confirm=True).json())
        self.assertEqual(self.privacy('improve',True).status_code,409)
        with self.assertRaises(api.Problem):list(api.complete([dict(role='user',content='禁止发送')]))
        self.host.usage.flush()
        self.assertFalse(self.sent)
        again=PublicAccounts(transport=self.transport)
        again.restore()
        self.assertFalse(api.ready())
        self.privacy('protected',False)
        self.assertFalse(api.ready() or self.host.usage.enabled)
    def test_protected_clears_consent_for_all_providers_even_after_restart(self):
        for platform in ('glm','doubao'):
            self.save(platform,fakekey())
            self.assertTrue(self.command('auto-on',confirm=True).json()['automatic'])
        self.a.data['profiles'].append({'automatic':True,'voice_model':'gpt-fixture'})
        self.privacy('intro',True)
        self.assertTrue(self.privacy('protected',True).json()['privacy']['protected'])
        self.assertFalse(self.privacy('protected',False).json()['privacy']['improve'])
        for platform in ('glm','doubao'):
            self.assertFalse(self.command('use',service=platform).json()['automatic'])
        restart=PublicAccounts(transport=self.transport)
        restart.restore()
        self.assertFalse(restart.automatic())
        self.assertFalse(restart.data['profiles'][0].get('automatic'))
        self.assertNotIn('voice_model',restart.data['profiles'][0])
        self.assertFalse(self.sent)
    def test_logout_forgets_voice_consent_only_for_that_account(self):
        self.a.data['profiles']=[
            dict(client_id=fakekey(),access_token=fakekey(),automatic=True,voice_model='gpt-test'),
            dict(client_id=fakekey(),access_token=fakekey(),automatic=True,voice_model='gpt-other')]
        self.a._save()
        reply=self.command('logout',profile=1)
        self.assertEqual(reply.status_code,200)
        self.assertFalse(reply.json()['profiles'][0]['connected'])
        first,other=PublicAccounts(transport=self.transport).data['profiles']
        self.assertFalse(first.get('automatic'))
        self.assertNotIn('voice_model',first)
        self.assertTrue(other.get('automatic'))
        self.assertEqual(other.get('voice_model'),'gpt-other')
        self.assertFalse(self.sent)
    def test_voice_per_model_and_efforts(self):
        self.save('doubao',fakekey())
        self.assertTrue(self.command('auto-on',confirm=True).json()['automatic'])
        self.assertEqual(self.command('effort',effort='enabled').json()['default_effort'],'enabled')
        self.assertIn('error',self.command('effort',effort='max').json())
        self.save('glm',fakekey())
        self.assertFalse(self.a.automatic())
        self.assertEqual(list(api.efforts()),['default','low','high','max'])
        self.assertTrue(self.command('use',service='doubao').json()['automatic'])
        self.assertFalse(self.save('doubao','','ep-other').json()['automatic'])
        self.assertEqual(api.status()['default_effort'],'default')
        self.assertFalse(self.sent)
    def test_no_retry_on_status_or_redirect(self):
        for name in SERVICES:
            key=fakekey()
            for status in (401,402,403,429,500,307):
                self.code=status
                self.save(name,key)
                n=len(self.sent)
                with self.assertRaises(api.Problem) as e:
                    list(api.complete([dict(role='user',content='问题')]))
                self.assertNotIn(key,str(e.exception))
                self.assertEqual(len(self.sent),n+1)
                self.assertEqual(api.channel(),name)
                if status==401:self.assertFalse(api.ready())
    def test_chat_tools_and_replay(self):
        session=Session(DEMO_FILE.read_bytes(),DEMO_REF.read_bytes(),Options(mode='compare')).plan()
        for k,model,effort in [('glm','glm-5.4','low'),('doubao','ep-test','enabled'),('deepseek','deepseek-v4-flash','high')]:
            with self.subTest(channel=k):
                calls=[]
                key=fakekey()
                self.save(k,key,model)
                def respond(req):
                    body=json.loads(req.content)
                    calls.append(body)
                    self.assertFalse(body['stream'])
                    self.assertNotIn(key,req.content.decode())
                    self.assertNotIn(session.run_id,str(body))
                    self.assertNotIn('active_mask',str(body))
                    self.assertNotIn('demo.wav',str(body))
                    self.assertEqual(req.headers['Authorization'],'Bearer '+key)
                    if k=='doubao':self.assertEqual(body['thinking']['type'],'enabled')
                    else:self.assertEqual(body['reasoning_effort'],effort)
                    if len(calls)==1:
                        self.assertIn('evaluate_events',[t['function']['name'] for t in body['tools']])
                        f=dict(name='evaluate_events',arguments='{}')
                        msg=dict(role='assistant',content=None,reasoning_content='不可公开的中间值',
                                 tool_calls=[dict(id='call_1',type='function',function=f)])
                        end='tool_calls'
                    else:
                        self.assertNotIn('tools',body)
                        self.assertEqual(body['messages'][-2]['reasoning_content'],'不可公开的中间值')
                        self.assertEqual(body['messages'][-1]['tool_call_id'],'call_1')
                        self.assertEqual(body['messages'][-1]['role'],'tool')
                        msg=dict(role='assistant',content='测量完成。')
                        end='stop'
                    return httpx.Response(200,json={'choices':[{'message':msg,'finish_reason':end}]})
                result=agent.answer(session,'评测这次实验。',effort,budget=2,transport=httpx.MockTransport(respond))
                self.assertEqual(len(calls),2)
                self.assertEqual(result['requests'],2)
                self.assertEqual(result['calls'][0]['name'],'evaluate_events')
                self.assertNotIn('不可公开的中间值',str(result))
        self.assertFalse(self.sent)
    def test_truncated_or_bad_data(self):
        self.save('glm',fakekey())
        for res in [event(delta('未完')),event(delta('', 'stop')),event(delta('被截断','length')),event({'error':'failed'}),
                    httpx.Response(200,content=b'data: broken\n\n')]:
            with self.assertRaises(api.Problem):
                list(api.complete([dict(role='user',content='test')],transport=httpx.MockTransport(lambda req:res)))

class CountsTests(unittest.TestCase):
    def setUp(self):
        self.temp=self.enterContext(TemporaryDirectory())
        self.requests=[]
        def recv(req):
            self.requests.append(req)
            return httpx.Response(204)
        self.transport=httpx.MockTransport(recv)
        self.u=UsageCounts(self.temp,endpoint=ENDPOINT,transport=self.transport)
        self.addCleanup(self.u.stop)
    def test_opt_in_and_no_history_or_implicit_rejoin(self):
        self.u.increment('audio')
        self.u.flush()
        self.assertFalse(self.requests)
        self.u.configure(improve=True,intro=True)
        self.assertFalse(self.u.queue)
        self.u.increment('teacher')
        self.u.configure(improve=False)
        self.u.flush()
        self.assertFalse(self.requests)
        self.u.configure(improve=True)
        self.u.configure(protected=True)
        self.u.configure(protected=False)
        self.u.increment('audio')
        self.u.stop()
        self.assertFalse(self.requests)
    def test_whitelist_only_no_identifier(self):
        self.u.configure(improve=True)
        for k in ['teacher','audio','teacher','malformed','unclear','anything else','c6_wrong']:self.u.increment(k)
        self.u.answer('3.2','wrong'); self.u.answer('2.1','pending')
        self.u.answer('8.1','guided'); self.u.answer('6.1','wrong')
        self.u.stop()
        self.assertEqual(len(self.requests),1)
        r=self.requests[0]
        self.assertEqual(str(r.url),ENDPOINT)
        self.assertEqual(json.loads(r.content),dict(v=1,counts=dict(teacher=2,audio=1,c2_written=1,c3_wrong=1,c8_right=1,unclear=1)))
        self.assertFalse({'authorization','referer','cookie','x-signaldesk-app'}&set(r.headers))
    def test_consent_bound_to_origin(self):
        self.u.configure(improve=True)
        self.assertTrue(UsageCounts(self.temp,endpoint=ENDPOINT).enabled)
        self.assertFalse(UsageCounts(self.temp,endpoint=ENDPOINT.replace('.test.', '.other.')).enabled)
        self.assertFalse(UsageCounts(self.temp,endpoint='http://example.org').enabled)
        self.assertFalse(UsageCounts(self.temp,endpoint='https://evil.example/v1/counts').enabled)
        self.assertFalse(UsageCounts(self.temp,endpoint='').enabled)
    def test_no_clock_or_activity_when_disabled(self):
        self.u.increment('teacher')
        self.assertFalse(self.u.timer)
        self.assertFalse(self.u.path.exists())
        self.assertEqual(self.u.queue,{})

