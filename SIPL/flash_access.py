"""DeepSeek V4.1 Flash via the official rolling alias. Never accepts a base URL."""
from __future__ import annotations
import re
import threading
import httpx

MODEL='deepseek-flash'
NAME='DeepSeek-V4.1-Flash-1214'
BASE='https://api.deepseek.com'
ENDPOINT=BASE+'/responses'
EFFORT=('default','none','low','high','max')

class Flash:
    def __init__(self,vault,*,transport=None):
        self.vault=vault
        self.transport=transport
        self.lock=threading.RLock()
        self.error=False
        try:
            saved=vault.read()
            self.checked=bool(saved.get('checked'))
            self.blocked=bool(saved.get('blocked'))
            self.effort=saved.get('selected','default')
            self._credential=saved.get('credential','')
            if self.effort not in EFFORT or not isinstance(self._credential,str):
                raise ValueError
        except Exception:
            self.error=True
            self.checked=False
            self.blocked=True
            self.effort='default'
            self._credential=''

    def saved(self):
        return bool(self._credential) and not self.error

    def ready(self):
        return self.saved() and not self.blocked

    def bearer(self):
        from openai_api import Problem
        if not self.ready():raise Problem("请打开设置，先单独配置 DeepSeek 密钥。")
        return self._credential

    def in_text(self,text):
        return bool(self._credential) and self._credential in text

    def _write(self,credential,checked,effort,blocked=False):
        from openai_api import Problem
        if self.error:raise Problem("当前 Windows 用户无法打开 DeepSeek 本机配置。")
        record=dict(version=1,credential=credential,checked=checked,selected=effort,service='deepseek',blocked=blocked)
        try:
            self.vault.write(record)
        except Exception:
            raise Problem("Windows 无法安全保存 DeepSeek 设置，未应用更改。") from None
        self._credential=credential
        self.effort=effort
        self.checked=checked
        self.blocked=blocked

    def reject(self):
        with self.lock:
            self.checked=False
            self.blocked=True
            self._write(self._credential,False,self.effort,True)

    def save(self,credential):
        from openai_api import Problem
        if not isinstance(credential,str) or not re.fullmatch(r'[!-~]{12,1024}',credential) or credential.startswith(('eyJ','sk-proj-','sk-svcacct-')):
            raise Problem("请在本机密码框填写 DeepSeek 官方 API 密钥。")
        with self.lock:self._write(credential,False,self.effort)

    def clear(self):
        with self.lock:self._write('',False,'default')

    def set_effort(self,value):
        from openai_api import Problem
        if value not in EFFORT:raise Problem('DeepSeek 不支持这一档强度。')
        with self.lock:
            if not self.saved():raise Problem('请先在本机配置 DeepSeek。')
            self._write(self._credential,self.checked,value,self.blocked)

    def check(self):
        """Checks the selected model at startup or on demand. Never sends a question."""
        from openai_api import Problem
        with self.lock:
            if not self.saved():raise Problem('请先在本机配置 DeepSeek。')
            key=self._credential
            try:
                with httpx.Client(transport=self.transport,timeout=15,follow_redirects=False,trust_env=False) as client:
                    r=client.get(BASE+'/models',headers={'Authorization':'Bearer '+key})
                if r.status_code!=200:
                    if r.status_code in (401,403):
                        self.reject()
                    raise Problem(error_message(r.status_code))
                body=r.json()
                models=body.get('data') if isinstance(body,dict) else None
                ok=isinstance(models,list) and any(isinstance(x,dict) and x.get('id')==MODEL for x in models)
                self._write(key,ok,self.effort,not ok)
                if not ok:raise Problem("当前 DeepSeek 模型列表中没有 deepseek-flash，未使用其他模型。")
                return "已确认 deepseek-flash 权限。没有发送题目。"
            except (ValueError,httpx.HTTPError,OSError):
                raise Problem("暂时无法核对 DeepSeek 模型，请检查网络设置。") from None

def error_message(status):
    return f"DeepSeek HTTP {status}。"+{
        400:"请核对题目、工具参数与推理强度。",
        401:"密钥未通过验证，请在设置中核对或更换。",
        402:"余额不足，请自行核对 DeepSeek 账户。",
        403:"账号暂未获准访问该模型或接口。",
        422:"请求参数不符合接口要求。",
        429:"已达到访问频率限制，请稍后再试。"
    }.get(status,'服务暂时不可用。')+"未重试，未切换其他服务。"
