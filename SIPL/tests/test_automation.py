"""Voice automation uses only in-memory identities, measurements and mock services."""
from __future__ import annotations
import base64
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import json
import sys
import time
import unittest
from unittest.mock import patch
import zipfile
import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import chatgpt_login as login
from desktop_host import Desktop
import openai_api as api
import flash_access as flash
from speech import server,acoustics,dsp,evidence,insight,transcribe
from speech.engine import DEMO_FILE, DEMO_REF,Session,Options

class Memory:
    def __init__(self,obj):self.data=deepcopy(obj)
    def write(self,obj):self.data=deepcopy(obj)
    def read(self):return deepcopy(self.data)

class AutoTests(unittest.TestCase):
    def setUp(self):
        for k,v in [('_settings',('','')),('_private_filter',None),('_preferred','default'),('_revision','dummy')]:
            self.enterContext(patch.object(api,k,v))
        self.enterContext(patch('httpx.HTTPTransport.handle_request',side_effect=AssertionError('network forbidden')))
        self.reply=200
        self.logs=[]
        self.attempts=[]
        self.transport=httpx.MockTransport(self.router)
        self.suite={'slug':api.ASTRA,'visibility':'list','supported_reasoning_levels':[{'effort':'high'},{'effort':'low'}]}
        self.profile=dict(access_token='test-only-synthetic-account',checked=True,listed=True,scopes=[login.PLAN],
                          catalog=login.available_models([self.suite]),expires_at=time.time()+3600,preferences={api.ASTRA:'low'})
        self.plan=Memory(dict(active=1,welcome=True,profiles=[self.profile]))
        self.direct=Memory(dict(version=1,credential='test-only-synthetic-other',service='deepseek',checked=True,selected='high'))
        t=np.arange(8000)/8000
        self.wav=dsp.write_wav(dsp.pcm16(.11*np.cos(2*np.pi*619*t)),8000)
        self.raw={'content-type':'application/octet-stream'}
        original=api.complete
        def completion(body,effort):
            return original(body,effort,transport=self.transport)
        self.enterContext(patch.object(api,'complete',completion))

    def router(self,request):
        self.logs.append((request.method,request.url.host,request.url.path))
        if request.method=='GET':
            self.assertTrue(request.url.path.endswith('/models'))
            return httpx.Response(self.reply,json={'models':[self.suite],'data':[{'id':flash.MODEL}]})
        self.assertTrue(request.url.path.endswith('/responses'))
        body=json.loads(request.content)
        self.attempts.append(body)
        if self.reply!=200:
            return httpx.Response(self.reply,json={'error':{'code':'service_unavailable'}})
        data=[dict(type='response.output_text.delta',delta='模拟解读完成'),dict(type='response.completed',response={'status':'completed','output':[]})]
        return httpx.Response(200,text=''.join('data: '+json.dumps(s)+'\n\n' for s in data))

    def start(self,*,service='chatgpt',paused=False,enabled=True,blocked=False):
        self.plan.data['service']=service
        self.plan.data['active']=int(service=='chatgpt')
        self.plan.data['profiles'][0]['paused']=paused
        if blocked:self.direct.data.update(blocked=True,checked=False)
        a=login.Accounts(self.plan,transport=self.transport,flash=flash.Flash(self.direct,transport=self.transport))
        self.d=Desktop(FastAPI())
        server.mount(self.d.app)
        self.d.connect_accounts(a)
        self.d.auto_voice=enabled
        self.client=self.enterContext(TestClient(self.d,headers={'X-SignalDesk-App':self.d.session,'X-Classroom':'1'}))
        self.d.start_connection()
        self.d.start_connection()
        self.assertTrue(self.d.started.wait(5))
        return self.client.get('/speech/status').json()

    def submit(self,raw=None,*,fresh=True,**options):
        config=api.status()
        raw=raw or self.wav
        res=self.client.post('/speech/run',params=dict(wav_size=len(raw),fresh=fresh,connection=config['connection'],**options),
                             content=raw,headers=self.raw)
        self.assertEqual(res.status_code,200)
        return res.json()

    def request(self,r,**options):
        c=api.status()
        data=dict(run_id=r['report']['run_id'],automatic=True,effort=c['default_effort'],
                  channel=c['channel'],model=c['model'],connection=c['connection'])
        data.update(options)
        return self.client.post('/speech/insight',json=data)

    def test_start_selected_only(self):
        for service,host in [('chatgpt','api.openai.com'),('deepseek','api.deepseek.com')]:
            self.logs.clear()
            c=self.start(service=service)
            self.assertEqual(c['startup'],'connected')
            self.assertEqual(len(self.logs),1)
            self.assertEqual(self.logs[0][:2],('GET',host))
            self.assertTrue(c['online'])
            self.assertEqual(c['default_effort'],'low' if service=='chatgpt' else 'high')
        self.assertFalse(self.attempts)

    def test_paused_offline_invalid(self):
        for kwargs in [dict(paused=True),dict(service='offline'),dict(service='deepseek',blocked=True)]:
            c=self.start(**kwargs)
            self.assertFalse(c['online'])
            self.assertIn(c['startup'],['paused','offline'])
            self.assertFalse(self.logs)

    def test_automatic_measurements_only(self):
        for service in ['chatgpt','deepseek']:
            self.attempts.clear()
            cfg=self.start(service=service)
            r=self.submit()
            self.assertTrue(r['auto_eligible'])
            self.assertFalse(self.attempts)
            text=self.client.post('/speech/transcribe',json={'run_id':r['report']['run_id']}).json()
            self.assertFalse(text['text'])
            self.assertEqual(self.request(r,transcript='private').status_code,422)
            self.assertEqual(self.request(r,model='wrong-model').status_code,409)
            first=self.request(r)
            self.assertEqual(first.status_code,200,first.text[:70])
            self.assertEqual(first.json()['text'],'模拟解读完成')
            self.assertEqual(self.request(r).status_code,409)
            self.assertEqual(len(self.attempts),1)
            body=self.attempts[0]
            self.assertEqual(body['reasoning']['effort'],cfg['default_effort'])
            self.assertEqual(body['model'],cfg['model'])
            self.assertNotIn('tools',body)
            self.assertEqual(len(body['input']),2)
            self.assertEqual(body['input'][0]['content'],insight.PROMPT)
            values=json.loads(body['input'][1]['content'])
            self.assertEqual(values['最强谱线Hz'],619)
            self.assertNotIn('同源参考',values)
            self.assert_numbers(values)
            self.assertNotIn(r['report']['run_id'],json.dumps(body))
            self.assertNotIn(r['report']['input_sha256'],json.dumps(body))

    def assert_numbers(self,x):
        if isinstance(x,list):
            for v in x:self.assert_numbers(v)
        elif isinstance(x,dict):
            for v in x.values():self.assert_numbers(v)
        else:self.assertTrue(x is None or type(x) in (int,float))

    def test_no_automatic_for_example_or_recompute(self):
        self.start()
        for r in [self.submit(fresh=False),self.submit(DEMO_FILE.read_bytes()),self.submit(acoustics.SAMPLE.read_bytes())]:
            self.assertFalse(r['auto_eligible'])
            self.assertEqual(self.request(r).status_code,409)
        self.assertFalse(self.attempts)

    def test_opt_out_preserves_manual(self):
        self.start(enabled=False)
        r=self.submit()
        self.assertFalse(r['auto_eligible'])
        self.assertEqual(self.request(r).status_code,409)
        self.assertFalse(self.attempts)
        self.assertEqual(self.request(r,automatic=False).status_code,200)
        self.assertEqual(len(self.attempts),1)

    def test_change_connection_expires_pending_turn(self):
        self.start()
        r=self.submit()
        self.d.accounts.command('flash')
        self.assertEqual(self.request(r).status_code,409)
        self.assertFalse(self.attempts)

    def test_one_failed_response_does_not_retry(self):
        self.start()
        r=self.submit()
        self.reply=503
        self.assertEqual(self.request(r).status_code,409)
        self.reply=200
        self.assertEqual(self.request(r).status_code,409)
        self.assertEqual(len(self.attempts),1)
        self.assertTrue(api.on_plan())

    def test_failed_start_rechecks_once_without_alternate_provider(self):
        self.reply=503
        c=self.start()
        self.assertEqual(c['startup'],'failed')
        self.assertEqual(self.plan.data['profiles'][0]['catalog'],self.profile['catalog'])
        r=self.submit()
        self.assertEqual(self.request(r).status_code,409)
        self.assertFalse(self.attempts)
        self.assertEqual([m for m,h,p in self.logs],['GET','GET'])
        self.reply=200
        r=self.submit()
        self.assertEqual(self.request(r).status_code,200)
        self.assertEqual([m for m,h,p in self.logs],['GET','GET','GET','POST'])
        self.assertTrue(all(h=='api.openai.com' for m,h,p in self.logs))

    def test_native_settings_reset_state(self):
        self.reply=503
        self.assertEqual(self.start()['startup'],'failed')
        value=base64.b64encode(b'isolated-test-data-only').decode('ascii')
        self.assertTrue(self.d.configure('FLASH\tdeepseek-flash\t'+value).startswith('ONLINE'))
        self.assertEqual(self.d.start_state,'selected')
        self.reply=200
        self.assertEqual(self.request(self.submit()).status_code,200)
        self.assertEqual(self.d.configure('CLEAR'),'OFFLINE')
        self.assertEqual(self.d.start_state,'offline')
        self.d.start_state='failed'
        self.assertEqual(self.d.configure('SET\tgpt-local-test\t'+value),'INVALID')
        value=base64.b64encode(b'separate-simulation-for-a-different-provider').decode('ascii')
        self.assertTrue(self.d.configure('SET\tgpt-local-test\t'+value).startswith('ONLINE'))
        self.assertEqual(self.d.start_state,'selected')

    def test_long_segments_one_request(self):
        self.start()
        group='e'*32
        for i in range(3):
            row=self.client.post('/speech/survey',params={'index':i,'group':group},headers=self.raw,content=self.wav).json()
            self.assertEqual(row['peak_hz'],619)
        self.assertFalse(self.attempts)
        r=self.submit(survey=group,parts=3)
        self.assertEqual(self.request(r,parts=0).status_code,409)
        self.assertEqual(self.request(r,survey='d'*32,parts=3).status_code,409)
        self.assertFalse(self.attempts)
        value=self.request(r,survey=group,parts=3)
        self.assertEqual(value.status_code,200,value.text[:130])
        self.assertEqual(self.request(r,survey=group,parts=3).status_code,409)
        self.assertEqual(len(self.attempts),1)
        data=json.loads(self.attempts[0]['input'][1]['content'])
        self.assert_numbers(data)
        self.assertEqual((data['总秒数'],len(data['各片段'])),(3,3))
        self.assertNotIn(group,json.dumps(data))
        for action in ['transcribe','audio']:
            route='/speech/part/'+action
            p=dict(index=1,digest='0'*64)
            self.assertEqual(self.client.post(route,params=p,headers=self.raw,content=self.wav).status_code,400)
            p['digest']=row['source_sha256']
            res=self.client.post(route,params=p,headers=self.raw,content=self.wav)
            self.assertEqual(res.status_code,200)
            if action=='audio':self.assertEqual(res.content,self.wav)
            else:self.assertEqual(res.json()['text'],'')
        self.assertEqual(len(self.attempts),1)

    def test_explanation_not_in_offline_export(self):
        self.start()
        raw=acoustics.SAMPLE.read_bytes()
        r=self.submit(raw)
        ref={'run_id':r['report']['run_id']}
        tx=self.client.post('/speech/transcribe',json=ref).json()
        self.assertEqual(tx['status'],'ok')
        self.assertEqual(self.request(r,automatic=False).status_code,200)
        self.assertNotIn(tx['segments'][0]['text'],json.dumps(self.attempts,ensure_ascii=False))
        archive=self.client.post('/speech/export',json=ref).content
        with zipfile.ZipFile(BytesIO(archive)) as z:
            self.assertIn('processing.csv',z.namelist())
            self.assertIn('figures/choice.png',z.namelist())
            selected=r['report']['advice']['selected']
            self.assertEqual(z.read('recommended.wav'),base64.b64decode(r['charts'][selected]))
            for name in z.namelist():
                content=z.read(name)
                self.assertNotIn('模拟解读完成'.encode(),content)
                self.assertNotIn(tx['segments'][0]['text'].encode(),content)
        result=evidence.verify_bundle(archive,raw,None)
        self.assertEqual(result['schema'],3)
        self.assertEqual(result['advice'],r['report']['advice'])

if __name__=='__main__':unittest.main()
