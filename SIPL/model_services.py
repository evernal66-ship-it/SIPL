"""SIPL 公用版的固定服务目录和 Chat Completions 适配层。

每个服务持有自己的凭据。只按用户选择的通道发送，不接受网页提供的主机。
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import math
import re

import httpx

SERVICES = {
    'doubao': ('豆包', 'https://ark.cn-beijing.volces.com/api/v3/chat/completions'),
    'glm': ('智谱 GLM', 'https://open.bigmodel.cn/api/paas/v4/chat/completions'),
    'deepseek': ('DeepSeek', 'https://api.deepseek.com/responses'),
    'api': ('OpenAI', 'https://api.openai.com/v1/responses')
}
PUBLIC_MODEL = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}')
MODEL_RULE = {
    'glm': r'glm-[a-zA-Z0-9][a-zA-Z0-9._-]*',
    'doubao': r'(?:doubao-|ep-)[a-zA-Z0-9][a-zA-Z0-9._-]*',
    'deepseek': r'deepseek-[a-zA-Z0-9][a-zA-Z0-9._-]*',
    'api': r'(?:(?:gpt-|chatgpt-|o[134]-|ft:)[A-Za-z0-9][A-Za-z0-9_.:-]*|o[134])'
}

def fail(message):
    from openai_api import Problem
    raise Problem(message)

def validate(service, model, key):
    import openai_api as api
    if service not in SERVICES:
        fail("请选择列表中的服务商。")
    if (not isinstance(model, str) or not PUBLIC_MODEL.fullmatch(model)
            or not re.fullmatch(MODEL_RULE[service],model)
            or api.possible_secret(model) or re.search(r'(?i)sk-|[a-f0-9]{26,}\.',model)):
        fail({'doubao':'模型 ID 请填写方舟控制台的 doubao-… 模型 ID 或 ep-… 接入点 ID。',
              'glm':'请填写以 glm- 开头的智谱模型 ID。',
              'deepseek':'请填写以 deepseek- 开头的 DeepSeek 官方模型 ID。',
              'api':'请填写支持 Responses API 的 OpenAI 模型 ID。'}[service])
    if (not isinstance(key, str) or not re.fullmatch(r'[!-~]{12,1024}',key)
            or key.lower().startswith(('bearer','https:', 'http:', 'eyj'))
            or key in model or PUBLIC_MODEL.fullmatch(key) and re.match(r'(?i)(doubao-|ep-|deepseek-|glm-|gpt-)',key)
            or (service!='api' and key.startswith(('sk-proj-','sk-svcacct-')))):
        fail("请核对 API 密钥。只粘贴密钥本身，不要填网址、模型名或 Bearer。")

def effort_levels(service, model):
    if service=='api':
        if model=='gpt-6.3-astra':
            return ('default','low','medium','high','xhigh','max')
        if model.startswith(('gpt-5','gpt-6','o1','o3','o4')):
            return ('default','low','medium','high')
    elif service=='deepseek':
        if model in ('deepseek-flash','deepseek-pro'):
            return ('default','none','low','high','max')
        if model.startswith('deepseek-v4-'):
            return ('default','none','high','max')
    elif service=='glm':
        if re.match(r'^glm-5\.[34](?:-|$)',model):
            return ('default','low','high','max')
        if model=='glm-5.2':return ('default','none','high','max')
        if model.startswith(('glm-4.5','glm-4.6','glm-4.7','glm-5')):
            return ('default','none','enabled')
    elif service=='doubao':
        return ('default','none','enabled')
    return ('default',)

def error_message(service, status):
    detail={
        400:'请检查模型 ID、推理设置与工具支持，可先使用模型默认强度。',
        401:'密钥未通过验证。请核对服务商、密钥和有效期。',
        402:'账户余额或可用额度不足。',
        403:'当前账号没有访问权限，请确认已开通相应模型服务。',
        404:'没有找到模型或接入点，请从控制台复制正确的 ID。',
        408:'连接已超时，请稍后再试。',
        413:'本次内容过长，请减少附带的上下文。',
        422:'参数不受支持，请检查模型及默认强度。',
        429:'请求受限，请检查余额、额度和请求频率。'
    }.get(status,'请求未完成，请稍后检查服务状态。')
    if service=='doubao' and status in (403,404):
        detail+='请使用北京区域的方舟推理接入点或已开通的模型。'
    return f'{SERVICES[service][0]} HTTP {status}。{detail}未重试，未切换服务。'

class Route:
    """一个不可跨服务重用的会话，每次选中或修改设置时生成新实例。"""
    def __init__(self,service,record,*,transport=None):
        self.service=service
        self.label,self.endpoint=SERVICES[service]
        self.model=record['model']
        self._key=record['key']
        self.efforts=effort_levels(service,self.model)
        self.effort=record.get('levels',{}).get(self.model,'default')
        if self.effort not in self.efforts:self.effort='default'
        self.checked=False
        self.blocked=False
        self.transport=transport
        self.chat=service in ('doubao','glm') or (service=='deepseek' and self.model not in ('deepseek-flash','deepseek-pro'))
        if service=='deepseek' and self.chat:
            self.endpoint='https://api.deepseek.com/chat/completions'

    def ready(self):
        return not self.blocked and bool(self._key)

    def bearer(self):
        if not self.ready():fail('当前密钥未通过验证，请在设置中更换或重新选择。')
        return self._key

    def reject(self):
        self.checked=False
        self.blocked=True

    def params(self,effort):
        if effort not in self.efforts:fail("当前模型不支持这一档推理设置。")
        if effort=='default':return {}
        if effort in ('none','enabled'):
            return {'thinking':{'type':'disabled' if effort=='none' else 'enabled'}}
        return {'reasoning_effort':effort}

    @contextmanager
    def request(self,body,timeout,transport):
        import openai_api as api
        if not math.isfinite(timeout) or timeout<=0:fail('请求时间已用完。')
        key=self.bearer()
        body.update(model=self.model)
        text=json.dumps(body,ensure_ascii=False)
        visible='\n'.join(str(i.get('content') or '') for i in body['messages'] if i.get('role') in ('system','user'))
        if (key in text or json.dumps(key,ensure_ascii=False)[1:-1] in text
                or api.possible_secret(visible) or (api._private_filter and api._private_filter(text))):
            fail('请求可能含有密钥或授权信息，已在本机拦截。')
        headers={'Authorization':'Bearer '+key,
                 'Accept':'text/event-stream' if body['stream'] else 'application/json'}
        try:
            with httpx.Client(transport=transport or self.transport,trust_env=False,follow_redirects=False,
                              timeout=httpx.Timeout(timeout,connect=min(12.,timeout))) as client:
                with client.stream('POST',self.endpoint,json=body,headers=headers) as res:
                    if res.status_code!=200:
                        if res.status_code==401:self.reject()
                        fail(error_message(self.service,res.status_code))
                    yield res
        except httpx.TimeoutException:
            fail(self.label+' 请求超时。未自动重试。')
        except (httpx.HTTPError,ValueError,KeyError,TypeError,AttributeError,IndexError,RecursionError,OSError):
            fail(self.label+' 连接中断或响应格式不完整。未重试，未切换其他服务。')

    def visible(self,txt):
        import openai_api as api
        if not isinstance(txt,str):fail('模型未返回有效的文字。')
        if api.possible_secret(txt):fail('响应中出现疑似密钥，未显示或保存。')
        return txt

    def complete(self,messages,effort,transport=None,*,timeout=120.0):
        """教学与测量值解读。只向页面转发正式回答，省略服务端推理字段。"""
        payload=dict(messages=messages,stream=True,max_tokens=4096,**self.params(effort))
        with self.request(payload,timeout,transport) as response:
            wrote=False
            for line in response.iter_lines():
                if not line.startswith('data:'):continue
                data=line[5:].strip()
                if data=='[DONE]':break
                if not data:continue
                event=json.loads(data)
                if event.get('error'):fail(self.label+' 返回错误，回答已中断。')
                choices=event.get('choices')
                if not choices:continue
                choice=choices[0]
                delta=choice.get('delta') or {}
                if delta.get('refusal') or delta.get('tool_calls'):
                    fail(self.label+' 未给出正常文字答复。')
                text=delta.get('content')
                if text:
                    yield self.visible(text)
                    wrote=True
                reason=choice.get('finish_reason')
                if reason=='stop':
                    if not wrote:fail('模型没有返回可显示的正文。')
                    self.checked=True
                    return
                if reason:failure(reason)
            fail(self.label+' 连接提前结束，回答可能不完整。未重试。')

    def turn(self,instructions,items,tools,effort,last,transport,timeout):
        messages=[{'role':'system','content':instructions}]
        for item in items:
            kind=item.get('type')
            if kind=='function_call':
                original=item.get('_chat_origin')
                if original is not None:
                    messages.append(original)
                elif '_chat_origin' not in item:
                    fail('上轮工具返回不完整。')
            elif kind=='function_call_output':
                messages.append(dict(role='tool',tool_call_id=item['call_id'],content=item['output']))
            elif item.get('role')=='user':
                messages.append(dict(role='user',content=item['content']))
            else:fail('上轮对话格式不受支持。')
        payload=dict(messages=messages,max_tokens=4096,stream=False,**self.params(effort))
        if not last:
            payload['tools']=[dict(type='function',function={k:t[k] for k in ('name','description','parameters')}) for t in tools]
            payload['tool_choice']='auto'
        with self.request(payload,timeout,transport) as res:
            res.read()
            data=res.json()
            if data.get('error'):fail(self.label+' 无法完成本次调用。')
            choice=data['choices'][0]
            msg=choice['message']
            if msg.get('role')!='assistant' or msg.get('refusal'):fail('模型没有正常答复。')
            calls=msg.get('tool_calls')
            finish=choice['finish_reason']
            if calls:
                if last or finish not in ('tool_calls','stop') or not isinstance(calls,list):
                    fail('模型在不应继续时请求了工具，已停止。')
                # 只在同一问题、同一模型的内存中传递协议需要的原始工具轮次。
                # 不把中间推理放入日志、UI、报告或后续新问题。
                original={k:msg[k] for k in ('role','content','reasoning_content','tool_calls') if k in msg}
                output=[]
                for i,c in enumerate(calls):
                    if c['type']!='function':fail('请求了未开放的工具类型。')
                    fn=c['function']
                    output.append(dict(type='function_call',name=fn['name'],arguments=fn['arguments'],
                                  call_id=c['id'],_chat_origin=original if i==0 else None))
                return output
            if finish!='stop':failure(finish)
            text=self.visible(msg.get('content'))
            if not text.strip():fail('模型未返回完整文字。')
            self.checked=True
            return [dict(type='message',role='assistant',content=[dict(type='output_text',text=text)])]

def failure(reason):
    if reason in ('sensitive','content_filter'):fail('服务商未允许本次内容。请调整问题。')
    if reason in ('length','model_context_window_exceeded'):fail('已达到模型长度限制，回答不完整。')
    fail('模型响应异常中止，未自动重试。')

