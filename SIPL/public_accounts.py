"""SIPL。Windows 本人目录下的加密连接记录，不读取内测版、其他人的授权或环境变量。"""
from __future__ import annotations
import os
from pathlib import Path
import openai_api as api
from chatgpt_login import Accounts, Vault
from model_services import SERVICES, Route, validate

def profile_dir():
    return Path(os.environ['LOCALAPPDATA'])/'SIPL-Public'/'profile'

class PublicAccounts(Accounts):
    def __init__(self,vault=None,*,transport=None):
        super().__init__(vault or Vault(profile_dir()/'connection.dat'),transport=transport,flash=False)
        self.links=self.data.setdefault('links',{})
        self.welcomed=False

    def private_text(self,text):
        if super().private_text(text):return True
        return any(r.get('key') and r['key'] in text for r in self.links.values())

    def _current(self):
        service=self.data.get('service','')
        return service[4:] if service.startswith('key:') else ''

    def _select_api(self,service):
        r=self.links.get(service)
        if service not in SERVICES or not r:
            raise api.Problem('请先配置这家服务商。')
        if self.data.get('active'):self.data['recent']=self.data['active']
        self.data.update(active=0,service='key:'+service)
        self._save()
        api.use_route(Route(service,r,transport=self.transport))

    def save_api(self,service,model,key):
        with self.lock:
            if self.error:raise api.Problem(self.error)
            if service not in SERVICES:raise api.Problem('请选择服务商。')
            if not isinstance(model,str) or not isinstance(key,str):raise api.Problem('请检查输入格式。')
            model,key=model.strip(),key.strip()
            old=self.links.get(service,{})
            if not key:key=old.get('key','')
            validate(service,model,key)
            if any(key==v.get('key') for name,v in self.links.items() if name!=service) or super().private_text(key):
                raise api.Problem('密钥与另一项服务相同。请使用当前服务商单独签发的密钥。')
            same=old.get('key')==key and old.get('model')==model
            record={'key':key,'model':model,'levels':old.get('levels',{}),
                    'automatic':bool(same and old.get('automatic'))}
            self.links[service]=record
            try:self._select_api(service)
            except Exception:
                if old:self.links[service]=old
                else:self.links.pop(service,None)
                raise
            return '已保存并选择 '+SERVICES[service][0]+'。尚未发送请求。'

    def restore(self):
        api.guard_private_text(self.private_text)
        api.default_effort(self.data.get('effort','default'))
        current=self._current()
        if not self.error and current and current in self.links and current in SERVICES:
            try:
                rec=self.links[current]
                validate(current,rec['model'],rec['key'])
                api.use_route(Route(current,rec,transport=self.transport))
                return
            except (TypeError,ValueError,KeyError,api.Problem):
                self.error='本机模型设置不完整。请检查当前 Windows 账户和数据目录。'
        if not self.error and self.data.get('service')=='chatgpt' and self.data['active']:
            api.use_plan(self)
        else:api.configure('','')

    def offline(self):
        with self.lock:
            if self.data['active']:self.data['recent']=self.data['active']
            self.data.update(service='offline',active=0)
            api.configure('','')
            if not self.error:self._save()

    def protect(self):
        """撤销所有模型的自动调用选择。普通离线切换仍保留各模型此前的选择。"""
        with self.lock:
            for row in (*self.links.values(), *self.data['profiles']):
                row['automatic']=False
                row.pop('voice_model',None)
            self.offline()

    def display(self):
        info=super().display()
        saved={k:{'model':r['model']} for k,r in self.links.items() if k in SERVICES}
        any_config=bool(saved or any(p['connected'] for p in info['profiles']))
        return {**info,'providers':saved,'has_config':any_config,
                'needs_setup':not any_config and not self.welcomed,
                'automatic':self.automatic()}

    def _voice_target(self):
        if api.on_plan() and self.data['active']:return self._get()
        if api.on_route():return self.links.get(self._current(),{})
        return {}

    def automatic(self):
        row=self._voice_target()
        return bool(row.get('automatic') and (not api.on_plan() or row.get('voice_model')==api.model_id()))

    def set_automatic(self,on):
        with self.lock:
            row=self._voice_target()
            if not row or (on and not api.ready()):raise api.Problem('请先选择可用模型。')
            row['automatic']=bool(on)
            if api.on_plan():row['voice_model']=api.model_id() if on else ''
            self._save()
            api.rotate()

    def actions(self,action,service='',effort='default'):
        with self.lock:
            if action=='skip':
                self.welcomed=True
                return '已进入本机模式。'
            if service not in SERVICES:raise api.Problem('请选择服务商。')
            if action=='use':
                self._select_api(service)
                return '已切换至 '+SERVICES[service][0]+'。未发送问题。'
            if action=='remove':
                if self._current()==service:
                    self.data.update(service='offline',active=0)
                    api.configure('','')
                self.links.pop(service,None)
                self._save()
                return '已从这台电脑移除该密钥。若需撤销，请到服务商控制台操作。'
            if action=='test':
                if self._current()!=service or not api.on_route() or not api.ready():
                    raise api.Problem('请先保存并选择这个模型。')
                text=''.join(api.complete([{'role':'user','content':'只回复 OK。'}], 'default'))
                if not text.strip():raise api.Problem('服务未返回正文。')
                return '模型已回复，文字连接可用。语音工具支持取决于所选模型。'
            raise api.Problem('不支持该设置。')

    def command(self,action,n=0,edge=True,effort='default',model=''):
        with self.lock:
            if action=='effort' and api.on_route():
                if effort not in api.efforts():raise api.Problem('该模型不支持此设置。')
                row=self.links[self._current()]
                row.setdefault('levels',{})[api.model_id()]=effort
                self._save()
                api.use_route(Route(self._current(),row,transport=self.transport))
                return '已记住此模型的推理设置。'
            if action in ('login','logout','select','astra','welcome','effort','offline'):
                return super().command(action,n,edge,effort,model)
            raise api.Problem('请在 SIPL 设置中配置模型。')

