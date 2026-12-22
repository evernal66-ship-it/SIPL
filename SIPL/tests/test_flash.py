"""Local-only regression suite for model selection, billing path and voice tools."""
from pathlib import Path
from copy import deepcopy
from unittest.mock import patch
import base64
import json
import sys
import time
import threading
import unittest
import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from desktop_host import Desktop
from speech import agent,server
from speech.engine import Session,Options,DEMO_FILE,DEMO_REF
import openai_api as api
import chatgpt_login as login
import flash_access as flash

A='only-a-local-plan-test-value'
B='only-a-local-flash-test-value'
C='only-another-fixture-value'
SOL='gpt-6.2-sol'
def pipe(s,service='FLASH',model=flash.MODEL):
    return '\t'.join((service,model,base64.b64encode(s.encode('ascii')).decode('ascii')))

def frame(out,*parts):
    all_events=[*parts,dict(type='response.completed',response=dict(status='completed',output=out))]
    return httpx.Response(200,text=''.join('event: '+x['type']+'\ndata: '+json.dumps(x)+'\n\n' for x in all_events))

class Memory:
    def __init__(self,seed=None):self.data=seed or {}
    def read(self):return deepcopy(self.data)
    def write(self,d):self.data=deepcopy(d)


class FlashTests(unittest.TestCase):
    def setUp(self):
        for field,initial in (('_settings',('','')),('_revision','test'),('_preferred','default'),('_private_filter',None)):
            self.enterContext(patch.object(api,field,initial))
        self.routed=[]
        self.models=[dict(id=flash.MODEL)]
        self.code=200
        self.f=Memory()
        sheet=login.available_models([
            dict(slug=api.ASTRA,visibility='list',display_name='GPT-6.3 Astra',account=A),
            dict(slug=SOL,visibility='list',supported_reasoning_levels=[{'effort':x} for x in ('low','high','max')]),
            dict(slug='gpt-hidden',visibility='hide'),
            dict(slug='gpt-6.2-sol',visibility='list'),
            dict(slug=flash.MODEL,visibility='list')])
        self.g=Memory(dict(version=1,active=1,welcome=True,profiles=[dict(access_token=A,refresh_token=C,scopes=[login.PLAN],
                         checked=True,listed=True,catalog=sheet,expires_at=time.time()+3600)]))
        self.connect()
        self.enterContext(patch('httpx.HTTPTransport.handle_request',side_effect=AssertionError('external connection prohibited')))

    def connect(self):
        self.flash=flash.Flash(self.f,transport=httpx.MockTransport(self.get))
        self.account=login.Accounts(self.g,flash=self.flash,transport=httpx.MockTransport(self.stop))
        self.desktop=Desktop(FastAPI())
        server.mount(self.desktop.app)
        self.desktop.connect_accounts(self.account)
        self.headers={'X-SignalDesk-App':self.desktop.session,'X-Classroom':'1'}
        self.c=self.enterContext(TestClient(self.desktop,headers=self.headers))

    def get(self,request):
        self.assertEqual(request.method,'GET')
        self.assertEqual(str(request.url),'https://api.deepseek.com/models')
        self.assertEqual(request.headers['Authorization'],'Bearer '+B)
        self.routed.append(request.url.path)
        return httpx.Response(self.code,json={'data':self.models,'message':A+B+C},
            headers={'Location':'https://example.invalid/missing'})

    def stop(self,request):
        raise AssertionError('unexpected OpenAI request')

    def command(self,action,**payload):
        response=self.c.post('/api/connection',json={'action':action,**payload})
        self.assertEqual(response.status_code,200)
        for key in (A,B,C,self.desktop.session):self.assertNotIn(key,response.text)
        return response.json()

    def enable(self):
        self.assertEqual(self.desktop.configure(pipe(B)),'ONLINE\t'+flash.MODEL)
        row=self.command('status')
        self.assertEqual(row['channel'],'deepseek')
        self.assertTrue(row['flash_saved'] and row['online'])
        self.assertFalse(row['flash_verified'])
        return row

    def test_authorization_is_not_a_generation(self):
        self.enable()
        self.assertFalse(self.routed)
        row=self.command('flash-check')
        self.assertTrue(row['flash_verified'] and row['online'])
        self.assertEqual(self.routed,['/models'])
        self.assertNotIn(B,str(self.g.data))
        self.assertNotIn(A,str(self.f.data))
        self.assertNotIn(C,str(self.f.data))
        self.assertNotIn(B,self.c.get('/speech/status').text)
        self.assertIn('ChatGPT',self.c.get('/assets/picker.js').text)
        self.assertTrue(self.account.ready())

    def test_model_catalog_and_approved_selection(self):
        row=self.command('status')
        self.assertEqual([m['id'] for m in row['catalog']],[api.ASTRA,SOL])
        self.assertEqual(row['catalog'][1]['efforts'],['default','low','high','max'])
        bad=self.command('astra',profile=1,model='gpt-hidden')
        self.assertIn('error',bad)
        self.assertEqual(row['connection'],bad['connection'])
        row=self.command('astra',profile=1,model=SOL)
        self.assertEqual(row['model'],SOL)
        self.assertIn('error',self.command('effort',effort='xhigh'))
        self.command('effort',effort='high')
        self.assertEqual(self.command('astra',profile=1,model=api.ASTRA)['default_effort'],'default')
        self.assertEqual(self.command('astra',profile=1,model=SOL)['default_effort'],'high')
        self.assertFalse(self.routed)

    def test_two_services_reopen_and_old_connection_rejected(self):
        self.command('effort',effort='xhigh')
        old=self.command('status')
        row=self.enable()
        self.assertFalse(api.matches(old['connection']))
        self.assertEqual(row['default_effort'],'default')
        self.assertIn('error',self.command('effort',effort='xhigh'))
        self.command('effort',effort='none')
        self.connect()
        row=self.command('status')
        self.assertTrue(row['online'])
        self.assertEqual((row['channel'],row['default_effort']),('deepseek','none'))
        self.assertEqual(self.c.post('/api/connection',json=dict(action='effort',effort='low',connection=old['connection'])).status_code,409)
        for j in range(8):
            a=self.command('astra',profile=1,model=api.ASTRA)
            self.assertEqual(a['default_effort'],'xhigh')
            self.assertFalse(api.matches(row['connection']))
            row=self.command('flash')
            self.assertEqual(row['default_effort'],'none')
            self.assertFalse(api.matches(a['connection']))
        self.assertFalse(self.routed)

    def test_snapshot_keeps_model_channel_and_revision_together(self):
        self.flash.save(B)
        old=api.status()
        captured=[]
        reading=threading.Event()
        release=threading.Event()
        start=threading.Event()
        def wait_preference():
            reading.set()
            if not release.wait(timeout=3):raise AssertionError('timeout')
            return 'default'
        def switch():
            start.set()
            api.use_flash(self.flash)
        with patch.object(self.account,'plan_preference',side_effect=wait_preference):
            t=threading.Thread(target=lambda:captured.append(api.status()))
            t.start()
            self.assertTrue(reading.wait(2))
            u=threading.Thread(target=switch)
            u.start()
            self.assertTrue(start.wait(2))
            u.join(.04)
            release.set()
            t.join(3);u.join(3)
        self.assertEqual(captured,[old])
        new=api.status()
        self.assertEqual(new['channel'],'deepseek')
        self.assertNotEqual(new['connection'],old['connection'])
        self.assertFalse(api.target_matches(new['connection'],old['channel'],old['model']))
        self.assertFalse(api.target_matches(new['connection'],new['channel'],old['model']))
        self.assertTrue(api.target_matches(new['connection'],new['channel'],new['model']))

    def test_shortcut_never_changes_account_or_uses_a_stale_list(self):
        self.account.data['profiles'].append(deepcopy(self.account._get()))
        before=self.command('status')
        for model in ('',SOL):
            result=self.command('astra',profile=2,model=model)
            self.assertIn('切换并核对模型',result['error'])
            self.assertEqual(result['active'],1)
            self.assertEqual(result['connection'],before['connection'])
        self.enable()
        self.assertIn('error',self.command('astra',profile=2,model=SOL))
        self.assertEqual(api.status()['channel'],'deepseek')
        self.assertEqual(self.command('astra',profile=1,model=SOL)['model'],SOL)
        self.assertFalse(self.routed)

    def test_different_api_keys_not_interchangeable(self):
        self.assertEqual(self.desktop.configure(pipe(A)),'INVALID')
        self.assertEqual(self.desktop.configure(pipe(C)),'INVALID')
        self.assertEqual(self.desktop.configure(pipe('sk-proj-'+'test'*3)),'INVALID')
        self.assertEqual(self.desktop.configure(pipe(B,model='gpt-6.3-astra')),'INVALID')
        self.assertTrue(api.on_plan())
        self.enable()
        self.assertEqual(self.desktop.configure(pipe(B,'SET',api.ASTRA)),'INVALID')
        self.assertTrue(api.on_flash())
        self.assertFalse(self.routed)

    def test_hidden_failure_and_no_billing_fallback(self):
        self.enable()
        self.command('flash-check')
        for status in [302,401,403,503]:
            self.code=status
            row=self.command('flash-check')
            self.assertIn(str(status),row['error'])
            if status in (401,403):
                self.assertTrue(row['flash_saved'] and row['flash_blocked'])
                self.assertFalse(row['online'])
                self.connect()
                self.assertFalse(api.ready())
            self.assertEqual(api.model_id(),flash.MODEL)
        self.code=200
        self.models=[dict(id='another-model')]
        self.assertFalse(self.command('flash-check')['online'])
        self.models=[dict(id=flash.MODEL)]
        self.assertTrue(self.command('flash-check')['online'])
        self.assertEqual(self.routed,['/models']*7)

    def test_remove_switch_and_reopen(self):
        self.enable()
        self.command('astra',profile=1)
        t=self.command('flash-remove')
        self.assertTrue(t['online'])
        self.assertFalse(t['flash_saved'])
        self.assertNotIn(B,str(self.f.data))
        self.enable()
        self.command('flash-remove')
        self.connect()
        self.assertEqual(self.command('status')['channel'],'offline')
        self.assertTrue(self.command('astra',profile=1)['online'])

    def test_unavailable_selected_key_does_not_substitute(self):
        self.enable()
        self.f.data={}
        self.connect()
        self.assertEqual(self.command('status')['channel'],'offline')
        self.assertTrue(self.account.ready())
        self.assertFalse(api.ready())

    def test_lock_and_explicit_voice_confirmation(self):
        previous=api.status()
        info=self.enable()
        self.desktop.active=1
        self.assertEqual(self.desktop.configure('CLEAR'),'BUSY')
        self.assertEqual(self.c.post('/api/connection',json=dict(action='astra',profile=1)).status_code,409)
        self.desktop.active=0
        for channel,rev in [('send-using-chatgpt-plan',info['connection']),('send-using-deepseek-api',''),
                ('send-using-openai-api',info['connection']),('send-using-deepseek-api',previous['connection'])]:
            self.assertEqual(self.c.post('/speech/ask',json=dict(run_id='a'*32,question='题',consent=channel,connection=rev)).status_code,409)
        self.assertFalse(self.routed)

    def test_private_text_blocked_across_channels(self):
        self.enable()
        for t in [A,B,C,'我的sk-'+'x'*22,str(uuid.uuid4()),'Bearer '+B]:
            self.assertTrue(api.possible_secret(t))
            with self.assertRaises(api.Problem):
                list(api.complete([dict(role='user',content=t)],transport=httpx.MockTransport(self.stop)))
        self.command('astra',profile=1)
        self.assertTrue(api.possible_secret(B))
        self.assertFalse(api.possible_secret('为什么 0.41 s 到 0.76 s 有 22 帧？'))

    def body(self,req):
        self.assertEqual(str(req.url),'https://api.deepseek.com/responses')
        self.assertEqual(req.method,'POST')
        self.assertEqual(req.headers['Authorization'],'Bearer '+B)
        for text in [A,B,C,'input_sha256','student_','ref.npz','session_id']:self.assertNotIn(text,req.content.decode())
        data=json.loads(req.content)
        self.assertEqual(data['model'],flash.MODEL)
        for key in ['store','include','parallel_tool_calls','previous_response_id','background']:self.assertNotIn(key,data)
        self.assertTrue(data['stream'])
        self.assertGreater(data['max_output_tokens'],0)
        return data

    def test_teacher_stream_supported_efforts_and_no_private_reasoning(self):
        self.enable()
        def handle(r):
            data=self.body(r)
            self.assertEqual(data.get('reasoning',{}).get('effort','default'),level)
            self.assertEqual(data['input'][0]['role'],'system')
            return frame([],dict(type='response.reasoning_text.delta',delta='hidden'),dict(type='response.output_text.delta',delta='卷积'))
        msg=[dict(role='system',content='教学'),dict(role='user',content='问题')]
        for level in flash.EFFORT:
            self.assertEqual(''.join(api.complete(msg,level,transport=httpx.MockTransport(handle))),'卷积')
        for bad in ('medium','xhigh','persistent'):
            with self.assertRaises(api.Problem):list(api.complete(msg,bad,transport=httpx.MockTransport(self.stop)))

    def test_voice_grouped_tools_are_validated_and_replayed_only_once(self):
        self.enable()
        session=Session(DEMO_FILE.read_bytes(),DEMO_REF.read_bytes(),Options(mode='compare')).plan()
        ids=[str(uuid.uuid4()) for _ in range(2)]
        history=[]
        def handle(r):
            data=self.body(r)
            history.append(data)
            self.assertTrue(all(t['type']=='function' and 'strict' not in t for t in data['tools']))
            if len(history)==1:
                self.assertEqual(data['tool_choice'],'required')
                return frame([dict(type='reasoning',content=[dict(type='reasoning_text',text='private calculation')])]+
                     [dict(type='function_call',call_id=k,name=n,arguments='{}') for k,n in zip(ids,('analyze_spectrum_tool','detect_speech_events_stft_tool'))])
            self.assertEqual(data['tool_choice'],'none')
            self.assertEqual([x['call_id'] for x in data['input'] if x.get('type')=='function_call_output'],ids)
            return frame([dict(type='message',role='assistant',content=[dict(type='output_text',text='本机测量已核对')])])
        result=agent.answer(session,'解释频谱图','low',budget=2,transport=httpx.MockTransport(handle))
        self.assertEqual(len(history),2)
        self.assertEqual(len(result['calls']),2)
        self.assertNotIn('private calculation',str(result))
        self.assertEqual(result['text'],'本机测量已核对')

    def test_invalid_credential_http_error_stops_and_omits_provider_body(self):
        self.enable()
        messages=[dict(role='user',content='题')]
        routes=[]
        def reject(req):
            self.body(req)
            routes.append(req.url.host)
            return httpx.Response(401,json={'error':{'message':A+B+C}})
        with self.assertRaises(api.Problem) as err:list(api.complete(messages,transport=httpx.MockTransport(reject)))
        for key in (A,B,C):self.assertNotIn(key,str(err.exception))
        self.assertIn('DeepSeek',str(err.exception))
        self.assertFalse(api.ready())
        self.assertTrue(api.on_flash())
        with self.assertRaises(api.Problem):list(api.complete(messages,transport=httpx.MockTransport(reject)))
        self.assertEqual(routes,['api.deepseek.com'])

    def test_write_failure_never_changes_key_silently(self):
        before=self.enable()
        with patch.object(self.f,'write',side_effect=OSError('fixture only')):
            self.assertEqual(self.desktop.configure(pipe('replacement-test-key')),'INVALID')
            self.assertIn('error',self.command('effort',effort='low'))
        self.assertEqual(self.flash.bearer(),B)
        self.assertEqual(api.status()['connection'],before['connection'])
        with patch.object(self.g,'write',side_effect=OSError('fixture only')):
            result=self.command('astra',profile=1)
            self.assertIn('error',result)
            self.assertFalse(result['online'])
            self.assertNotEqual(result['connection'],before['connection'])

if __name__=='__main__':unittest.main()
