"""Sign in with ChatGPT for one local SIPL desktop installation.

The system browser only handles OpenAI consent. WebViews get neither OAuth
responses nor credentials. No browser profile, CLI or environment key is read.
https://developers.openai.com/siwc/token-sharing-open-source
"""
from __future__ import annotations
import base64
import ctypes as c
from ctypes import wintypes as w
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time
from urllib.parse import parse_qs, urlencode, urlsplit
import uuid

import httpx
import jwt
import openai_api as api
from flash_access import Flash

ISSUER = "https://auth.openai.com"
AUTH = ISSUER + "/api/accounts/authorize"
TOKEN = ISSUER + "/api/accounts/oauth/token"
JWKS = ISSUER + "/.well-known/jwks.json"
REVOKE = ISSUER + "/api/accounts/oauth/revoke"
DISCOVERY = ISSUER + "/.well-known/openid-configuration"
RESOURCE = "https://api.openai.com/v1"
PLAN = "chatgpt.tokens.use.direct"
SCOPE = "openid profile email offline_access resource.invoke " + PLAN
DYNAMIC = "dynamic_agent_client"
BAD_REFRESH = {"invalid_grant","invalid_refresh_token","token_expired",
               "refresh_token_expired","refresh_token_invalidated","refresh_token_reused"}
Problem = api.Problem


class _Blob(c.Structure):
    _fields_ = [('size', w.DWORD), ('data', c.c_void_p)]


def protected(data: bytes, *, decrypt=False) -> bytes:
    """Windows DPAPI CurrentUser. Never fall back to plaintext storage."""
    lib = c.WinDLL("crypt32", use_last_error=True)
    kernel = c.WinDLL("kernel32", use_last_error=True)
    operation = lib.CryptUnprotectData if decrypt else lib.CryptProtectData
    operation.argtypes = [c.POINTER(_Blob), c.c_void_p, c.POINTER(_Blob),
                          c.c_void_p,c.c_void_p,w.DWORD,c.POINTER(_Blob)]
    operation.restype = w.BOOL
    buf = c.create_string_buffer(data)
    before = _Blob(len(data),c.cast(buf,c.c_void_p))
    after = _Blob()
    if not operation(c.byref(before),None,None,None,None,1,c.byref(after)):
        raise Problem("当前 Windows 用户无法打开或保存本机授权。请检查登录用户及文件权限。")
    try:
        return c.string_at(after.data,after.size)
    finally:
        kernel.LocalFree.argtypes = [c.c_void_p]
        kernel.LocalFree.restype = c.c_void_p
        c.memset(after.data,0,after.size)
        kernel.LocalFree(after.data)
        c.memset(buf,0,len(data))


class Vault:
    def __init__(self, path: Path):
        self.path = path

    @classmethod
    def for_installation(cls, root: Path):
        # One named window per install. Different copies never reuse each
        # other's host identity or a rotating refresh token.
        folder = hashlib.sha256(str(root.resolve()).casefold().encode()).hexdigest()[:24]
        return cls(Path(os.environ["LOCALAPPDATA"]) / 'SIPL' / folder / 'connection.dat')

    def read(self):
        if not self.path.exists():
            return {"version":1,"host":uuid.uuid4().urn,"profiles":[],"active":0,"welcome":False}
        try:
            if self.path.stat().st_size > 2_000_000:
                raise ValueError
            data=json.loads(protected(self.path.read_bytes(),decrypt=True))
            if self.path.name=='flash.dat' and data['version']==1 and data['service']=='deepseek':
                return data
            if data['version']!=1 or uuid.UUID(data['host']).version!=4 or not isinstance(data['profiles'],list):
                raise ValueError
            return data
        except Exception:
            raise Problem("本机授权记录不可用。请用原 Windows 用户启动，离线课堂仍可用。") from None

    def write(self, body):
        try:
            raw=protected(json.dumps(body,ensure_ascii=False).encode())
            if len(raw)>2_000_000:
                raise ValueError
            self.path.parent.mkdir(parents=True,exist_ok=True)
            tmp=self.path.with_suffix('.saving')
            with tmp.open('wb') as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp,self.path)
        except Exception:
            raise Problem("Windows 无法安全保存本机授权。请检查磁盘和权限。") from None


def _one(params, name):
    vals=params.get(name,[''])
    if len(vals)!=1:
        raise Problem("授权返回参数不完整，请重新登录。")
    return vals[0]


class BrowserConsent:
    """One loopback listener per attempt. No URLs or request logs."""
    def __init__(self, host, registration, renew=False):
        self.state=secrets.token_urlsafe(32)
        self.nonce=secrets.token_urlsafe(32)
        self.verifier=secrets.token_urlsafe(64)
        self.saved=registration.get('client_id','')
        self.path='/begin/'+secrets.token_urlsafe(22)
        challenge=base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).decode().rstrip('=')
        self.params=dict(client_id=self.saved or DYNAMIC,ext_agent_host_id=host,
            response_type='code',resource=RESOURCE,scope=SCOPE,nonce=self.nonce,state=self.state,
            code_challenge=challenge,code_challenge_method='S256')
        if not self.saved:
            self.params['agent_name_hint']='SIPL'
        elif registration.get('id_token'):
            self.params['id_token_hint']=registration['id_token']
        if renew:
            self.params['prompt']='consent'

    def read_callback(self, query):
        try:
            fields=parse_qs(query,keep_blank_values=True,max_num_fields=18)
        except ValueError:
            return None
        state=fields.get('state',[])
        if len(state)!=1 or not secrets.compare_digest(state[0].encode(),self.state.encode()):
            return None
        if 'error' in fields:
            raise Problem("未完成 ChatGPT 授权。保留原有设置，仍可用本机讲解。")
        code=_one(fields,'code')
        client=_one(fields,'client_id') if 'client_id' in fields else self.saved
        if not code or len(code)>12288 or not re.fullmatch(r'[-A-Za-z0-9._:]{3,220}',client or '') or client==DYNAMIC:
            raise Problem("ChatGPT 未返回有效授权。请重新登录。")
        if self.saved and self.saved!=client:
            raise Problem("返回的账号注册信息与所选账号不一致，已停止。")
        return client,code

    def wait(self, cancel, edge, *, opener=None, seconds=300):
        attempt=self
        class Server(HTTPServer):
            allow_reuse_address=False
            def handle_error(self,*args):pass
            def server_bind(self):
                if os.name=='nt':
                    import socket
                    self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
                super().server_bind()

        class Callback(BaseHTTPRequestHandler):
            def setup(self):
                super().setup()
                self.connection.settimeout(2)
            def log_message(self,*args):pass
            def do_GET(self):
                u=urlsplit(self.path)
                if self.headers.get('Host')!=address or u.netloc or u.scheme or u.fragment:
                    return self.send_error(400)
                if u.path==attempt.path and not self.server.launched:
                    self.server.launched=True
                    self.send_response(302)
                    self.send_header('Location',AUTH+'?'+urlencode(attempt.params))
                    self.send_header('Referrer-Policy','no-referrer')
                    self.send_header('Cache-Control','no-store')
                    self.end_headers()
                    return
                if u.path!='/auth/callback' or not self.server.launched:
                    return self.send_error(404)
                try:
                    result=attempt.read_callback(u.query)
                except Problem as exc:
                    result=exc
                if result is None:
                    return self.send_error(400)
                self.server.result=result
                msg='授权没有完成。请返回 SIPL 查看详情。' if isinstance(result,Problem) else '已收到浏览器回调。请返回 SIPL 查看账号和模型核对结果。'
                page=('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>SIPL · ChatGPT</title>'
                      '<style>body{margin:15vh auto;padding:25px;max-width:550px;font:17px/1.8 system-ui;color:#19243a}'
                      'h1{letter-spacing:-1px}small{color:#556275}</style><h1>SIPL</h1><p>'+msg+'</p>'
                      '<small>现在可以关闭此标签页。</small></html>').encode()
                self.send_response(200)
                self.send_header('Content-Type','text/html; charset=utf-8')
                self.send_header('Content-Length',str(len(page)))
                self.send_header('Referrer-Policy','no-referrer')
                self.send_header('Cache-Control','no-store')
                self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
                self.end_headers()
                self.wfile.write(page)
        with Server(('127.0.0.1',0),Callback) as server:
            address='127.0.0.1:'+str(server.server_port)
            self.params['redirect_uri']='http://'+address+'/auth/callback'
            server.result=None
            server.launched=False
            server.timeout=.25
            start='http://'+address+self.path
            if opener:
                opener(start)
            else:
                try:
                    os.startfile(('microsoft-edge:' if edge else '')+start)
                except OSError:
                    raise Problem("未能启动浏览器。请尝试选择系统默认浏览器。") from None
            end=time.monotonic()+seconds
            while not cancel.is_set() and time.monotonic()<end:
                server.handle_request()
                if isinstance(server.result,Problem):
                    raise server.result
                if server.result:
                    return server.result
            raise Problem("已取消登录。" if cancel.is_set() else "等待授权超时，请重新登录。")


def verify_identity(encoded, keys, client, nonce):
    try:
        header=jwt.get_unverified_header(encoded)
        if header.get('alg')!='RS256' or not header.get('kid'):
            raise ValueError
        matches=[k for k in keys['keys'] if k.get('kid')==header['kid'] and k.get('use','sig')=='sig'
                 and k.get('alg','RS256')=='RS256' and k.get('kty')=='RSA']
        if len(matches)!=1:
            raise ValueError
        public=jwt.PyJWK.from_dict(matches[0],algorithm='RS256').key
        claims=jwt.decode(encoded,public,algorithms=['RS256'],issuer=ISSUER,audience=client,
                          options={'require':['sub','iss','aud','exp','iat','nonce']},leeway=5)
        if (not isinstance(claims['sub'],str) or not claims['sub'] or claims['nonce']!=nonce
                or claims.get('azp',client)!=client
                or (isinstance(claims['aud'],list) and len(claims['aud'])>1 and claims.get('azp')!=client)):
            raise ValueError
        return claims
    except Exception:
        raise Problem("无法核实 ChatGPT 返回的身份，未替换账号。请检查系统时间后重试。") from None


def _tokens(response, previous):
    if not isinstance(response,dict) or str(response.get('token_type','')).lower()!='bearer':
        raise Problem("ChatGPT 未返回有效授权。")
    try:
        ttl=int(response['expires_in'])
        if not 0<ttl<=86400:
            raise ValueError
        if not re.fullmatch(r'[!-~]{8,65536}',response['access_token']):
            raise ValueError
        scopes=response['scope'].split() if 'scope' in response else previous.get('scopes',[])
        fresh=response.get('refresh_token','')
        if (fresh or previous.get('refresh_token')) and not re.fullmatch(r'[!-~]{8,65536}',fresh):
            raise ValueError
    except (ValueError,TypeError,KeyError,AttributeError):
        raise Problem("ChatGPT 返回的授权信息不完整，需要重新登录。") from None
    return dict(access_token=response['access_token'],refresh_token=fresh,
                expires_at=time.time()+ttl,scopes=scopes)


def _forget(p):
    # 退出或授权永久失效后，再次登录需要重新选择是否自动解读新录音。
    for key in ('access_token','refresh_token','id_token','expires_at','scopes','listed','checked','paused','catalog',
                'automatic','voice_model'):
        p.pop(key,None)

def available_models(entries):
    """Keep only public picker fields from this account's ordered catalog."""
    values=[]
    seen=set()
    for item in entries:
        if not isinstance(item,dict) or item.get('visibility')!='list':continue
        key=item.get('slug')
        if not isinstance(key,str) or not re.fullmatch(r'gpt-[a-z0-9][a-z0-9.-]{0,54}',key) or key in seen or api.possible_secret(key):continue
        name=item.get('display_name')
        if not isinstance(name,str) or not re.fullmatch(r'[ A-Za-z0-9.+-]{1,64}',name) or api.possible_secret(name):
            name='GPT-'+key[4:].replace('-',' ').title()
        raw=item.get('supported_reasoning_levels') or []
        allowed={row.get('effort') for row in raw if isinstance(row,dict) and isinstance(row.get('effort'),str)}
        opts=[k for k in api.EFFORT if k=='default' or k in allowed]
        if not allowed and key==api.ASTRA:opts=list(api.ASTRA_EFFORT)
        values.append(dict(id=key,label=name,efforts=opts))
        seen.add(key)
    return values


def catalog(p):
    if not p.get('access_token') or PLAN not in p.get('scopes',[]):return []
    if 'catalog' in p:return p['catalog']
    if p.get('listed'):
        return [dict(id=api.ASTRA,label="GPT-6.3 Astra",efforts=list(api.ASTRA_EFFORT))]
    return []


class Accounts:
    """Only methods on this object handle a ChatGPT plan's credential."""
    def __init__(self,vault,*,transport=None,flash=None):
        self.vault=vault
        self.flash=flash if flash is not None else (Flash(Vault(vault.path.with_name('flash.dat'))) if isinstance(vault,Vault) else None)
        self.transport=transport
        self.lock=threading.RLock()
        self.cancel=threading.Event()
        self.error=''
        try:
            self.data=vault.read()
        except Problem as exc:
            self.error=str(exc)
            self.data={'active':0,'profiles':[],'welcome':False}

    def _get(self,n=None):
        if n is None:n=self.data['active']
        return self.data['profiles'][n-1] if 0<n<=len(self.data['profiles']) else {}

    def private_text(self,text):
        if self.flash and self.flash.in_text(text):return True
        return any(p.get(k) and p[k] in text for p in self.data['profiles']
                   for k in ('access_token','refresh_token','id_token'))

    def plan_model(self):
        return self._get().get('choice',api.ASTRA)

    def plan_efforts(self):
        key=self.plan_model()
        return tuple(next((m['efforts'] for m in catalog(self._get()) if m['id']==key),
                          api.ASTRA_EFFORT if key==api.ASTRA else ('default',)))

    def plan_preference(self):
        base=self.data.get('effort','default') if self.plan_model()==api.ASTRA else 'default'
        saved=self._get().get('preferences',{}).get(self.plan_model(),base)
        return saved if saved in self.plan_efforts() else 'default'

    def last_profile(self):
        recent=self.data['active'] or self.data.get('recent',0)
        if self._get(recent).get('access_token'):return recent
        return next((i for i,p in enumerate(self.data['profiles'],1) if p.get('access_token')),0)

    def _save(self):
        if self.error:raise Problem(self.error)
        try:
            self.vault.write(self.data)
        except Exception:
            self.error="无法安全保存授权变更，本次已停用在线连接。请检查磁盘并重新打开 SIPL。"
            self.data['active']=0
            for p in self.data['profiles']:_forget(p)
            api.configure('','')
            raise Problem(self.error) from None

    def _call(self,url,*,form=None,bearer=None):
        try:
            with httpx.Client(transport=self.transport,trust_env=False,follow_redirects=False,timeout=16) as c:
                res=(c.post(url,data=form) if form is not None else
                     c.get(url,headers={'Authorization':'Bearer '+bearer} if bearer else {}))
                if url==REVOKE:return res.status_code,{}
                if len(res.content)>4_000_000:
                    raise ValueError
                try:data=res.json()
                except ValueError:data={}
                return res.status_code,data if isinstance(data,dict) else {}
        except (ValueError,httpx.HTTPError,OSError):
            raise Problem("连接 OpenAI 暂时失败，请检查网络。没有改用其他付费方式。") from None

    def _token(self,**grant):
        code,obj=self._call(TOKEN,form={**grant,'resource':RESOURCE})
        if code!=200:
            why=obj.get('error')
            if isinstance(why,dict):why=why.get('code')
            if grant['grant_type']=='refresh_token' and isinstance(why,str) and why in BAD_REFRESH:
                p=self._get()
                _forget(p)
                self._save()
                raise Problem("ChatGPT 授权已失效，请从设置重新登录。")
            raise Problem(f"ChatGPT 未完成授权（HTTP {code}）。请检查账号、权限及网络后再试。")
        return obj

    def ready(self):
        p=self._get()
        return bool(not self.paused() and p.get('access_token') and PLAN in p.get('scopes',[]) and p.get('listed') and
                    (p.get('refresh_token') or p.get('expires_at',0)>time.time()+70))

    def paused(self):
        return self._get().get('paused',False)

    def pause(self):
        with self.lock:
            p=self._get()
            if p:
                p['paused']=True
                self._save()

    def _access(self):
        p=self._get()
        if PLAN not in p.get('scopes',[]) or not p.get('access_token'):
            raise Problem("请先在 ChatGPT 授权页允许 SIPL 使用套餐额度。")
        if time.time()+70>=p['expires_at']:
            if not p.get('refresh_token'):
                raise Problem("ChatGPT 授权已到期，请在设置中重新登录。")
            fresh=self._token(grant_type='refresh_token',client_id=p['client_id'],refresh_token=p['refresh_token'])
            p.update(_tokens(fresh,p))
            self._save()
            if PLAN not in p.get('scopes',[]):
                raise Problem("ChatGPT 未授权使用套餐，已停止。")
        return p['access_token']

    def bearer(self):
        with self.lock:
            if self.paused():
                raise Problem("本账号已暂停。请在“管理用量”核对后，在设置中重新核对模型并恢复。")
            if not self._get().get('listed'):
                raise Problem("此连接尚未确认能使用所选 GPT，请在设置中核对模型。")
            return self._access()

    def reconnect(self):
        """Only the selected, authorized service. No inference, unpause or fallback."""
        with self.lock:
            if api.on_flash():
                if self.flash and self.flash.ready():
                    self.flash.check()
                    return 'connected'
                return 'paused'
            if not api.on_plan():
                return 'offline'
            p=self._get()
            if self.paused() or not p.get('access_token') or PLAN not in p.get('scopes',[]):
                return 'paused'
            self.check(startup=True)
            return 'connected'

    def check(self, *, startup=False):
        p=self._get()
        received=False
        if not startup:
            p.update(listed=False,checked=False,catalog=[])
        try:
            code,result=self._call(RESOURCE+'/models',bearer=self._access())
            if code!=200:raise api.plan_error(code,result)
            models=result.get('models')
            if not isinstance(models,list):raise Problem("未能读取账号可用模型，请稍后重新核对。")
            p['catalog']=available_models(models)
            if api.on_plan() and 'choice' not in p and p['catalog'] and not any(row['id']==api.ASTRA for row in p['catalog']):
                p['choice']=p['catalog'][0]['id']
                api.use_plan(self)
            model=next((x for x in p['catalog'] if x['id']==self.plan_model()),None)
            p.update(listed=bool(model),checked=True)
            received=True
            if not model:
                name="GPT-6.3 Astra" if self.plan_model()==api.ASTRA else "所选 GPT"
                raise Problem(f"已登录，但此账号的可用列表没有 {name}。请手动选择其他可用模型。")
            if not startup:p['paused']=False
            return "模型列表已确认 "+model['label']+"，尚未发送问题。"
        finally:
            if not startup or received:
                self._save()

    def select(self,n):
        if not self._get(n):raise Problem("请先选择已连接的账号。")
        self.data['active']=n
        self.data['service']='chatgpt'
        self._save()
        api.use_plan(self)
        return self.check()

    def login(self,n,edge,*,opener=None):
        if self.error:raise Problem(self.error)
        p=self._get(n)
        if n and not p:raise Problem("请选择正确的账号。")
        if not n and len(self.data['profiles'])>=12:raise Problem("已达到本机账号上限，请改用已注册账号。")
        self._save()
        flow=BrowserConsent(self.data['host'],p,bool(p.get('access_token') and PLAN not in p.get('scopes',[])))
        client,code=flow.wait(self.cancel,edge,opener=opener)
        if self.cancel.is_set():raise Problem("已取消登录。")
        if not n:
            if any(x['client_id']==client for x in self.data['profiles']):
                raise Problem("此账号已有注册记录，请从已有账号重新登录。")
            p={'client_id':client}
            self.data['profiles'].append(p)
            n=len(self.data['profiles'])
            self._save()
        response=self._token(grant_type='authorization_code',client_id=client,code=code,
                             code_verifier=flow.verifier,redirect_uri=flow.params['redirect_uri'])
        code,keys=self._call(JWKS)
        if code!=200:raise Problem("暂时无法核实 ChatGPT 身份，请稍后重试。")
        claims=verify_identity(response.get('id_token',''),keys,client,flow.nonce)
        if p.get('sub') and p['sub']!=claims['sub']:
            raise Problem("所选账号与完成授权的账号不一致，已保留原设置。")
        tokens=_tokens(response,{})
        if self.cancel.is_set():raise Problem("已取消登录。")
        email=claims.get('email','') if claims.get('email_verified') is True else ''
        if not isinstance(email,str) or not re.fullmatch(r'[^@\s]{1,128}@[A-Za-z0-9.-]{1,120}',email):
            email=''
        p.update(tokens,sub=claims['sub'],label=(email[:1]+'***@'+email.split('@')[-1]) if email else '',
                 id_token=response['id_token'],listed=False,checked=False)
        self.data['active']=n
        self.data['service']='chatgpt'
        self._save()
        api.use_plan(self)
        if PLAN not in p['scopes']:
            return "已登录，尚未允许 SIPL 使用 ChatGPT 套餐。仍可在本机学习。"
        return self.check()

    def offline(self):
        if self.data['active'] or self.data.get('service')=='deepseek':
            if self.data['active']:self.data['recent']=self.data['active']
            self.data['service']='offline'
            self.data['active']=0
            self._save()
        api.configure('', '')

    def logout(self,n):
        p=self._get(n)
        if not p:raise Problem("找不到所选账号。")
        ok=False
        if p.get('refresh_token'):
            for i in range(2):
                try:
                    status,discovery=self._call(DISCOVERY)
                    if status!=200 or discovery.get('issuer')!=ISSUER or discovery.get('revocation_endpoint')!=REVOKE:
                        if status>=500 and not i:
                            time.sleep(.35)
                            continue
                        break
                    code,_=self._call(REVOKE,form=dict(client_id=p['client_id'],token_type_hint='refresh_token',
                                                   token=p['refresh_token']))
                    ok=code==200
                    if code<500:break
                except Problem:pass
                if not i:time.sleep(.35)
        _forget(p)
        if self.data['active']==n:
            self.data['active']=0
            if not api.on_flash():
                self.data['service']='offline'
                api.configure('', '')
        self._save()
        return ("已退出该账号。" if ok else "本机已退出，未确认远端撤销。请到 ChatGPT 设置断开 SIPL。")

    def display(self):
        profiles=[]
        for i,p in enumerate(self.data['profiles'],1):
            profiles.append(dict(number=i,label=f"账号 {i}"+(" · "+p['label'] if p.get('label') else ""),
                connected=bool(p.get('access_token')),granted=PLAN in p.get('scopes',[]),
                listed=bool(p.get('listed')),checked=bool(p.get('checked')),paused=p.get('paused',False)))
        recent=self.last_profile()
        return {**api.status(),'profiles':profiles,'active':self.data['active'],'error':self.error,
                'recent':recent,'catalog':catalog(self._get(recent)),
                'flash_saved':bool(self.flash and self.flash.saved()),
                'flash_verified':bool(self.flash and self.flash.checked),
                'flash_blocked':bool(self.flash and self.flash.blocked),
                'flash_issue':bool(self.flash and self.flash.error),
                'preferred':self.data.get('effort','default'),
                'welcome':api.on_plan() and not self.data['welcome'] and self.ready()}

    def restore(self):
        api.guard_private_text(self.private_text)
        api.default_effort(self.data.get('effort','default'))
        if self.data.get('service')=='deepseek':
            if self.flash and self.flash.saved():api.use_flash(self.flash)
            else:api.configure('','')
        elif self.data['active']:
            api.use_plan(self)
        else:
            api.configure('','')

    def set_flash(self,key):
        with self.lock:
            if not self.flash or self.error:raise Problem("本机密钥保存位置不可用。")
            if any(key==p.get(k) for p in self.data['profiles'] for k in ('access_token','refresh_token','id_token')):
                raise Problem("请使用独立的 DeepSeek 密钥。")
            self.flash.save(key)
            self.command('flash')

    def command(self,action,n=0,edge=True,effort='default',model=''):
        with self.lock:
            if action=='flash':
                if not self.flash or not self.flash.saved():raise Problem("请先配置 DeepSeek 密钥。")
                self.data['service']='deepseek'
                self._save()
                api.use_flash(self.flash)
                return "已选择 DeepSeek。使用独立 API 额度，不会动用 ChatGPT 套餐。"
            if action=='flash-check' and self.flash:
                try:return self.flash.check()
                finally:
                    if api.on_flash():api.use_flash(self.flash)
            if action=='flash-remove' and self.flash:
                if api.on_flash():self.offline()
                self.flash.clear()
                return '已从本机移除 DeepSeek 密钥。仍需在服务商控制台撤销旧密钥。'
            if action=='astra':
                p=self._get(n)
                if not p.get('access_token'):
                    raise Problem('请先使用 ChatGPT 登录。')
                if n!=self.last_profile():
                    raise Problem('更换 ChatGPT 账号时请使用“切换并核对模型”，更新该账号的可用列表。')
                if model:
                    row=next((t for t in catalog(p) if t['id']==model),None)
                    if not row:raise Problem('该 GPT 不在所选账号的可用模型列表中，请重新核对。')
                    p.update(choice=model,listed=True)
                self.data.update(active=n,service='chatgpt')
                self._save()
                api.use_plan(self)
                return "已切换至 ChatGPT 套餐。" if self.ready() else "已切换至 ChatGPT，请核对授权和模型。"
            if action=='effort' and api.on_flash() and self.flash:
                self.flash.set_effort(effort)
                api.use_flash(self.flash)
                return '已保存 DeepSeek 的默认推理强度。'
            if action=='effort' and effort in api.efforts():
                if api.on_plan():
                    self._get().setdefault('preferences',{})[self.plan_model()]=effort
                else:
                    if effort not in api.ASTRA_EFFORT:raise Problem("该档仅支持在提问前单独调整。")
                    self.data['effort']=effort
                self._save()
                if api.on_plan():api.use_plan(self)
                else:api.default_effort(effort)
                return "已设为两个工作区的默认强度。每次提问时仍可单独选择。"
            if action=='login':return self.login(n,edge)
            if action=='offline':
                self.offline()
                return '已切换为本机模式。'
            if action=='logout':return self.logout(n)
            if action=='select':return self.select(n)
            if action=='welcome':
                self.data['welcome']=True
                self._save()
                return ''
            raise Problem("无法识别的账号操作。")
