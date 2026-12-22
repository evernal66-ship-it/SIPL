"""No real browser, profile, network or paid inference. Mock OAuth and SSE."""
import base64
from copy import deepcopy
from pathlib import Path
import hashlib
import json
import sys
import threading
import time
import unittest
from urllib.parse import parse_qs,urlsplit
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import chatgpt_login as login
import openai_api as api
from desktop_host import Desktop
from speech import agent,server
from speech.engine import DEMO_FILE,DEMO_REF,Options,Session


class Memory:
    def __init__(self):
        self.data=dict(active=0,profiles=[],version=1,host='urn:uuid:00000000-0000-4000-8000-000000000000',welcome=False)
    def write(self,data):self.data=deepcopy(data)
    def read(self):return deepcopy(self.data)


def frame(*rows):
    return httpx.Response(200,headers={'Content-Type':'text/event-stream'},
        content=''.join('data: '+json.dumps(e)+'\n\n' for e in rows).encode())


def completed(out):
    return dict(type='response.completed',response=dict(status='completed',output=out))


class AccountTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.signed=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        pub=json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(cls.signed.public_key()))
        cls.jwks={'keys':[dict(pub,kid='local-test',alg='RS256',use='sig')]}
    def setUp(self):
        self.enterContext(patch.object(api,'_settings',("","")))
        self.enterContext(patch.object(api,'_revision','fixture'))
        self.enterContext(patch.object(api,'_preferred','default'))
        self.vault=Memory()
        self.routes=[]
        self.granted=True
        self.visible=True
        self.invalid=False
        self.wrong=False
        self.reject=False
        self.transport=httpx.MockTransport(self.handler)
        self.accounts=login.Accounts(self.vault,transport=self.transport)
        self.app=Desktop(FastAPI())
        server.mount(self.app.app)
        self.app.connect_accounts(self.accounts)
        self.h={'X-SignalDesk-App':self.app.session,'X-Classroom':'1'}
        self.client=self.enterContext(TestClient(self.app))
        self.client_id='oaiapp_demo'
        self.subject='fake123'
        def callback(flow,cancel,edge,**kwargs):
            self.request=flow
            flow.params['redirect_uri']='http://127.0.0.1:23450/auth/callback'
            return flow.read_callback('code=fake&state='+flow.state+'&client_id='+self.client_id)
        self.enterContext(patch.object(login.BrowserConsent,'wait',callback))

    def command(self,action,profile=0,**kwargs):
        r=self.client.post('/api/connection',json=dict(action=action,profile=profile,**kwargs),headers=self.h)
        self.assertEqual(r.status_code,200)
        for word in ('test-oauth-access','test-oauth-renew','@test.comABC','fake123','oaiapp_demo','id_token','refresh_token','access_token','urn:uuid:'):
            self.assertNotIn(word,r.text)
        return r.json()

    def handler(self,r):
        url=str(r.url)
        self.routes.append(url)
        self.assertNotIn('test-oauth',url)
        if url==login.TOKEN:
            data=parse_qs(r.content.decode())
            self.assertEqual(data['client_id'],[self.client_id])
            self.assertEqual(data['resource'],[login.RESOURCE])
            if data['grant_type']==['refresh_token']:
                self.assertNotIn('scope',data)
                if self.invalid:return httpx.Response(400,json={'error':'invalid_grant'})
                if self.reject:raise httpx.ConnectError("offline")
                return httpx.Response(200,json=dict(access_token='test-oauth-access-fresh',refresh_token='test-oauth-renew-fresh',
                            expires_in=3600,token_type='Bearer'))
            self.assertEqual(data['redirect_uri'],[self.request.params['redirect_uri']])
            b=base64.urlsafe_b64encode(hashlib.sha256(data['code_verifier'][0].encode()).digest()).decode().rstrip('=')
            self.assertEqual(b,self.request.params['code_challenge'])
            t=int(time.time())
            self.claims=dict(iss=login.ISSUER,aud=self.client_id,sub=self.subject,exp=t+3600,iat=t,
                    nonce='wrong' if self.wrong else self.request.nonce,email='fixture@test.com',email_verified=True)
            token=jwt.encode(self.claims,self.signed,algorithm='RS256',headers={'kid':'local-test'})
            return httpx.Response(200,json=dict(access_token='test-oauth-access',refresh_token='test-oauth-renew',
                    id_token=token,expires_in=3600,token_type='Bearer',scope=login.SCOPE if self.granted else 'openid email'))
        if url==login.JWKS:return httpx.Response(200,json=self.jwks)
        if url==login.DISCOVERY:return httpx.Response(200,json={'issuer':login.ISSUER,'revocation_endpoint':login.REVOKE})
        if url==login.REVOKE:
            self.assertEqual(parse_qs(r.content.decode())['token_type_hint'],['refresh_token'])
            return httpx.Response(200)
        if url==login.RESOURCE+'/models':
            self.assertIn(r.headers['Authorization'],('Bearer test-oauth-access','Bearer test-oauth-access-fresh'))
            return httpx.Response(200,json={'models':[{'slug':'unwanted','visibility':'list'},
                                  {'slug':api.ASTRA,'visibility':'list' if self.visible else 'hide'}]})
        raise AssertionError('unexpected route')

    @unittest.skipUnless(sys.platform=='win32','Windows only')
    def test_dpapi_current_user(self):
        b=b'SIPL synthetic test'
        x=login.protected(b)
        self.assertNotIn(b,x)
        self.assertEqual(login.protected(x,decrypt=True),b)

    def test_first_connection_persistence_no_startup_requests(self):
        self.assertFalse(self.command('status')['online'])
        self.assertEqual(self.routes,[])
        self.assertEqual(self.client.post('/api/connection',json={'action':'login'}).status_code,403)
        row=self.command('login')
        self.assertTrue(row['online'] and row['welcome'])
        self.assertEqual(self.request.params['client_id'],login.DYNAMIC)
        self.assertEqual(self.request.params['agent_name_hint'],'SIPL')
        self.assertEqual(row['model'],'gpt-6.3-astra')
        self.assertEqual(row['efforts'],['default','low','medium','high','xhigh','max'])
        self.assertEqual(row['channel'],'chatgpt')
        self.assertTrue(api.matches(row['connection']))
        self.assertFalse(api.matches(''))
        self.command('welcome',1)
        self.command('effort',1,effort='xhigh')
        self.assertFalse(api.matches(row['connection']))
        other=login.Accounts(self.vault,transport=self.transport)
        Desktop(FastAPI()).connect_accounts(other)
        self.assertTrue(api.ready())
        self.assertEqual(api.status()['default_effort'],'xhigh')
        self.assertFalse(other.display()['welcome'])
        self.assertEqual(self.routes,[login.TOKEN,login.JWKS,login.RESOURCE+'/models'])

    def test_unavailable_model_or_permission_never_substitutes(self):
        self.granted=False
        row=self.command('login')
        self.assertFalse(row['online'])
        self.assertNotIn(login.RESOURCE+'/models',self.routes)
        self.assertFalse(row['profiles'][0]['granted'])
        self.visible=False
        self.granted=True
        row=self.command('login',1)
        self.assertEqual(self.request.params['prompt'],'consent')
        self.assertNotIn('agent_name_hint',self.request.params)
        self.assertFalse(row['online'])
        self.assertIn('没有 GPT-6.3',row['error'])
        with self.assertRaises(api.Problem):
            list(api.complete([dict(role='user',content='mock')],transport=self.transport))
        self.visible=True
        self.assertTrue(self.command('select',1)['online'])

    def test_switch_signout_and_offline(self):
        self.command('login')
        self.client_id='oaiapp_second'
        self.assertEqual(self.command('login')['active'],2)
        self.assertEqual(self.command('select',1)['active'],1)
        self.assertFalse(self.command('logout',2)['profiles'][1]['connected'])
        self.assertTrue(api.ready())
        self.assertEqual(self.command('offline')['channel'],'offline')
        self.assertFalse(api.ready())
        self.command('select',1)
        self.command('logout',1)
        self.assertFalse(api.ready())
        for x in self.vault.data['profiles']:
            self.assertIn('client_id',x)
            self.assertNotIn('access_token',x)
            self.assertNotIn('refresh_token',x)
            self.assertNotIn('id_token',x)

    def test_login_cannot_replace_other_profile(self):
        self.command('login')
        original=self.vault.read()
        self.subject='another'
        self.assertIn('不一致',self.command('login',1)['error'])
        self.assertEqual(original,self.vault.data)
        self.wrong=True
        self.assertIn('身份',self.command('login',1)['error'])
        self.assertEqual(original,self.vault.data)
        self.assertTrue(api.ready())

    def test_state_and_identity(self):
        a=login.BrowserConsent('urn:uuid:fixture',{})
        self.assertIsNone(a.read_callback('state=irrelevant&code=mock'))
        self.assertIsNone(a.read_callback('state='+a.state+'&state=other'))
        for bad in ['error=access_denied','code=x','code=x&client_id='+login.DYNAMIC]:
            with self.assertRaises(api.Problem):a.read_callback('state='+a.state+'&'+bad)
        self.command('login')
        for change in [dict(iss='untrusted'),dict(aud='other'),dict(exp=1),dict(sub=''),dict(nonce='abc'),dict(azp='other')]:
            tok=jwt.encode({**self.claims,**change},self.signed,algorithm='RS256',headers={'kid':'local-test'})
            with self.assertRaises(api.Problem):
                login.verify_identity(tok,self.jwks,self.client_id,self.request.nonce)

    def test_renew_exactly_once_and_forget_only_on_terminal_error(self):
        self.command('login')
        profile=self.accounts._get()
        profile['expires_at']=1
        self.reject=True
        with self.assertRaises(api.Problem):self.accounts.bearer()
        self.assertIn('refresh_token',profile)
        self.reject=False
        results=[]
        threads=[threading.Thread(target=lambda:results.append(self.accounts.bearer())) for _ in range(4)]
        for t in threads:t.start()
        for t in threads:t.join()
        self.assertEqual(results,['test-oauth-access-fresh']*4)
        self.assertEqual(self.routes.count(login.TOKEN),3)
        self.assertEqual(self.vault.data['profiles'][0]['refresh_token'],'test-oauth-renew-fresh')
        self.invalid=True
        profile['expires_at']=1
        with self.assertRaises(api.Problem):self.accounts.bearer()
        self.assertNotIn('refresh_token',profile)
        self.assertFalse(api.ready())

    def test_locks_and_consent(self):
        self.command('login')
        self.app.active=1
        self.assertEqual(self.client.post('/api/connection',headers=self.h,json={'action':'offline'}).status_code,409)
        self.app.active=0
        self.app.changing=True
        self.assertEqual(self.app.configure('CLEAR'),'BUSY')
        self.assertEqual(self.client.post('/speech/ask',headers=self.h,json={}).status_code,409)
        self.app.changing=False
        data={'run_id':'1'*32,'question':'测试','consent':'send-using-openai-api','connection':api.status()['connection']}
        with patch.object(agent,'answer',side_effect=AssertionError('no inference')):
            self.assertEqual(self.client.post('/speech/ask',headers=self.h,json=data).status_code,409)

    def body(self,r):
        self.assertEqual(str(r.url),api.ENDPOINT)
        obj=json.loads(r.content)
        self.assertIs(obj['store'],False)
        self.assertIs(obj['stream'],True)
        self.assertNotIn('max_output_tokens',obj)
        self.assertNotIn('test-oauth',r.content.decode())
        self.assertEqual(obj['model'],api.ASTRA)
        self.assertEqual(r.headers['Authorization'],'Bearer test-oauth-access')
        return obj

    def test_plan_teacher_stream_and_efforts(self):
        self.command('login')
        messages=[dict(role='system',content='老师'),dict(role='user',content='题目')]
        def provider(r):
            data=self.body(r)
            self.assertEqual(data['input'][0]['role'],'developer')
            self.assertEqual(data.get('reasoning',{}).get('effort','default'),effort)
            return frame(dict(type='response.output_text.delta',delta='中文回答'),completed([]))
        for effort in api.ASTRA_EFFORT:
            self.assertEqual(''.join(api.complete(messages,effort,transport=httpx.MockTransport(provider))),'中文回答')
        self.assertEqual(messages[0]['role'],'system')
        for effort in ('none','minimal','unexpected'):
            with self.assertRaises(api.Problem):list(api.complete(messages,effort,transport=self.transport))

    def test_plan_voice_namespace_and_tool_result(self):
        self.command('login')
        session=Session(DEMO_FILE.read_bytes(),DEMO_REF.read_bytes(),Options(mode='compare')).plan()
        calls=[]
        def provider(r):
            data=self.body(r)
            calls.append(data)
            self.assertEqual(data['tools'][0]['type'],'namespace')
            self.assertEqual(data['tools'][0]['name'],'sipl')
            self.assertIn('evaluate_events',[t['name'] for t in data['tools'][0]['tools']])
            self.assertNotIn('input_sha256',r.content.decode())
            if len(calls)==1:
                return frame(completed([dict(type='function_call',namespace='sipl',name='evaluate_events',
                    call_id='sipl_test',arguments='{}',status='completed')]))
            self.assertEqual(data['input'][-1]['type'],'function_call_output')
            self.assertEqual(data['input'][-1]['call_id'],'sipl_test')
            self.assertEqual(data['tool_choice'],'none')
            return frame(completed([dict(type='message',role='assistant',status='completed',
                content=[dict(type='output_text',text='合成测试')])]))
        answer=agent.answer(session,'读一下本轮信号','low',budget=2,transport=httpx.MockTransport(provider))
        self.assertEqual(len(calls),2)
        self.assertEqual(answer['text'],'合成测试')

    def test_no_inference_retry_or_paid_fallback(self):
        self.command('login')
        for status in (401,403,429,503,200):
            received=[]
            def handler(r):
                received.append(self.body(r))
                if status!=200:return httpx.Response(status,json={'detail':'fixture-private'})
                return frame(dict(type='response.failed',response={'error':{'code':'subscription_sharing_usage_limit_exceeded'}}))
            with self.assertRaises(api.Problem) as exc:
                list(api.complete([dict(role='user',content='test')],transport=httpx.MockTransport(handler)))
            self.assertNotIn('fixture-private',str(exc.exception))
            if status in (200,429):self.assertIn('管理用量',str(exc.exception))
            self.assertEqual(len(received),1)
            self.assertTrue(api.on_plan())
            self.assertEqual(api.ready(),status!=200)
        self.assertTrue(api.status()['paused'])
        self.assertTrue(self.command('select',1)['online'])

    def test_select_disk_failure_fails_closed(self):
        self.command('login')
        self.client_id='oaiapp_second'
        revision=self.command('login')['connection']
        with patch.object(self.vault,'write',side_effect=OSError()):
            row=self.command('select',1)
        self.assertFalse(api.matches(revision))
        self.assertFalse(row['online'])
        self.assertEqual(row['active'],0)
        self.assertEqual(self.vault.data['active'],2)

    def test_default_and_expiry(self):
        self.command('login')
        self.accounts._get().update(refresh_token='',expires_at=time.time()+35)
        self.assertFalse(api.ready())
        self.command('offline')
        api.configure(api.ASTRA,'test-only-no-network')
        self.assertEqual(self.command('effort',effort='high')['default_effort'],'high')


if __name__=='__main__':unittest.main()
