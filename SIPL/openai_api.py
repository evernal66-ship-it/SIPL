"""Responses transport shared by the speech agent and the classroom.

Public desktop services use Windows-protected, provider-bound credentials. No credential discovery, endpoint overrides or automatic fallback.
"""
from contextlib import contextmanager
from functools import wraps
import json
import math
import re
import secrets
import threading

import httpx
import flash_access
import model_services


ENDPOINT = "https://api.openai.com/v1/responses"
ASTRA = "gpt-6.3-astra"
ASTRA_EFFORT = ("default", "low", "medium", "high", "xhigh", "max")
EFFORT = ("default", "none", "minimal", "low", "medium", "high", "xhigh", "max")
ROUTE_EFFORT = EFFORT + ("enabled",)
MAX_OUTPUT_TOKENS = 4096
_settings = ("", "")
_revision = secrets.token_hex(12)
_preferred = "default"
_private_filter = None
_selection_lock = threading.RLock()


def synchronized(fn):
    """Read the selected provider, model, effort and revision as a unit."""
    @wraps(fn)
    def guarded(*args,**kwargs):
        with _selection_lock:
            return fn(*args,**kwargs)
    return guarded


class Problem(Exception):
    """Safe to display. Never include request contents or provider error bodies."""


@synchronized
def configure(model: str, key: str) -> None:
    """Replace both values together. A blank key returns to offline mode."""
    global _settings, _revision
    _revision = secrets.token_hex(12)
    _settings = ("", "")
    if not isinstance(key, str) or not isinstance(model, str):
        raise Problem("请核对 OpenAI 模型 ID 和 API 密钥。")
    model, key = model.strip(), key.strip()
    if not key:
        return
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,179}", model)
            or re.search(r"(?:^|[.:_-])sk-", model, re.I) or key in model
            or 'deepseek' in model.lower() or possible_secret(model)):
        raise Problem("请在模型栏输入 OpenAI API 模型 ID，密钥只填在隐藏输入处。")
    if not re.fullmatch(r"[!-~]{12,1024}", key):
        raise Problem("OpenAI API 密钥格式不正确，请在启动窗口重新输入。")
    _settings = (model, key)


def ready() -> bool:
    return bool(_settings[1]) if isinstance(_settings[1],str) else _settings[1].ready()


def model_id() -> str:
    return _settings[0]


def on_route():
    return isinstance(_settings[1],model_services.Route)

def on_chat():
    return on_route() and _settings[1].chat

def on_plan():
    return not isinstance(_settings[1],(str,flash_access.Flash,model_services.Route))

@synchronized
def rotate():
    global _revision
    _revision=secrets.token_hex(12)

@synchronized
def use_route(route):
    global _settings
    if not isinstance(route,model_services.Route) or not route.ready():
        raise Problem('请先完成本机配置。')
    _settings=(route.model,route)
    rotate()

def channel():
    if on_route():return _settings[1].service
    return 'deepseek' if on_flash() else 'chatgpt' if on_plan() else 'api' if ready() else 'offline'

def voice_consent():
    return {'chatgpt':'send-using-chatgpt-plan','api':'send-using-openai-api','deepseek':'send-using-deepseek-api',
            'doubao':'send-using-doubao-api','glm':'send-using-glm-api'}.get(channel(),'')


def on_flash():
    return isinstance(_settings[1],flash_access.Flash)


@synchronized
def use_flash(connection):
    global _settings, _revision
    if not isinstance(connection,flash_access.Flash) or not connection.saved():
        raise Problem('请先在本机配置 DeepSeek。')
    _settings=(flash_access.MODEL,connection)
    _revision=secrets.token_hex(12)


def provider():
    if on_route():return _settings[1].label
    return 'DeepSeek' if on_flash() else 'OpenAI'


def possible_secret(text):
    if _private_filter and _private_filter(text):return True
    return bool(re.search(r'(?i)sk-[\w-]{8,}|(?<![\da-f])[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}(?![\da-f])|[\da-f]{24,}\.[a-z0-9_-]{6,}|Bearer\s+\S{12,}|eyJ[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]+\.',text))


def guard_private_text(check):
    """Desktop-only check against known local credentials, including the inactive service."""
    global _private_filter
    _private_filter=check


@synchronized
def use_plan(accounts):
    global _settings, _revision
    _settings = (accounts.plan_model(),accounts)
    _revision = secrets.token_hex(12)


@synchronized
def default_effort(name):
    global _preferred, _revision
    if name in ASTRA_EFFORT:
        _preferred=name
        _revision=secrets.token_hex(12)


def efforts():
    if on_route():return _settings[1].efforts
    if on_flash():return flash_access.EFFORT
    if on_plan():return _settings[1].plan_efforts()
    return ASTRA_EFFORT if model_id()==ASTRA else EFFORT


@synchronized
def status():
    return dict(online=ready(),model=model_id(),efforts=list(efforts()),
                channel=channel(),provider=provider() if channel()!='offline' else '',
                default_effort=_settings[1].effort if on_flash() or on_route() else _settings[1].plan_preference() if on_plan() else _preferred,
                model_checked=bool((on_flash() or on_route()) and _settings[1].checked),
                paused=bool(on_plan() and _settings[1].paused()),
                connection=_revision)


@synchronized
def matches(revision):
    # A pending question must not silently move to another account, key, or model.
    # The older stand-alone API-key client did not include a revision.
    return revision==_revision if revision else not on_plan() and not on_flash() and not on_route()


@synchronized
def target_matches(revision,channel,model):
    if not matches(revision):return False
    if not revision and not channel and not model:
        return not on_plan() and not on_flash() and not on_route()
    current=status()
    return current['channel']==channel and current['model']==model and current['connection']==revision


_STATUS = {
    400: "请核对模型支持的工具和推理强度，可改用模型默认强度。",
    401: "请核对 OpenAI API 密钥。",
    403: "请核对项目和模型访问权限。",
    404: "请核对 API 模型 ID 及项目访问权限。",
    429: "请检查 API 额度和速率限制。",
}


def plan_error(status, obj, request_id=''):
    error=obj.get('error',obj) if isinstance(obj,dict) else {}
    code=error.get('code','') if isinstance(error,dict) else ''
    if code=='subscription_sharing_usage_limit_exceeded':
        if on_plan():_settings[1].pause()
        msg="本次请求达到 ChatGPT 或 SIPL 的使用上限。请点“管理用量”查看。"
    elif status==429:
        msg="本次请求受到频率或用量限制。请在“管理用量”中核对后稍后再试。"
    elif status==401 or code=='subscription_sharing_invalid_user':
        msg="ChatGPT 未接受当前授权。请在设置中重新登录并检查套餐权限。"
    elif code=='subscription_sharing_user_not_eligible':
        msg="所选账号或工作区暂不支持在 SIPL 使用 ChatGPT 套餐。"
    elif code=='subscription_sharing_route_not_supported':
        msg="该连接暂不支持此类请求，请核对 ChatGPT 接入方式。"
    elif status==403:
        msg="当前套餐、工作区或服务区域未允许此次操作。请检查所选账号的权限。"
    elif status==503 or code in ('subscription_sharing_usage_unavailable','subscription_sharing_user_unavailable'):
        msg="暂时无法核对 ChatGPT 套餐或账号，保留本机授权，请稍后再试。"
    elif status==400 or code=='subscription_sharing_unsupported_capability':
        msg="ChatGPT 套餐不支持本次参数，请核对模型、推理强度与工具。"
    else:
        msg="ChatGPT 未完成此次请求，请检查连接和可用模型。"
    def identifier(s):
        return s if isinstance(s,str) and re.fullmatch(r'[a-zA-Z0-9_./\[\]-]{1,96}',s) and not re.search('sk-|bearer',s,re.I) else ''
    diagnostics=[identifier(code),identifier(error.get('param')) if isinstance(error,dict) else '',
                 identifier(request_id) if str(request_id).startswith('req_') else '']
    suffix=' · '.join(v for v in diagnostics if v)
    problem=Problem((f"HTTP {status}。 " if status else "")+msg+" 未切换到付费 API。"+(' '+suffix if suffix else ''))
    problem.shape='error' if isinstance(obj,dict) and 'error' in obj else 'detail' if isinstance(obj,dict) and 'detail' in obj else 'other'
    problem.status=status
    return problem


@contextmanager
def _request(body: dict, effort: str, transport, timeout: float):
    model, auth = _settings
    routed=isinstance(auth,model_services.Route)
    if routed:
        if auth.chat:raise Problem("模型接口与本次请求不符。")
        if transport is None:transport=auth.transport
    flash=isinstance(auth,flash_access.Flash) or (routed and auth.service=='deepseek')
    plan=not isinstance(auth,str) and not (flash or routed)
    endpoint=flash_access.ENDPOINT if flash else ENDPOINT
    if not auth:
        raise Problem("当前为本机模式，请先在设置中选择在线模型。")
    if effort not in efforts():
        raise Problem("不支持这项推理强度。")
    if not math.isfinite(timeout) or timeout <= 0:
        raise Problem("本次请求的时间已用完。")
    body.update(model=model, store=False)
    if flash:
        key=auth.bearer()
        for k in ('store','include','parallel_tool_calls'):body.pop(k,None)
        body['stream']=True
        body['max_output_tokens']=MAX_OUTPUT_TOKENS
        if 'tools' in body:
            body['tools']=[{k:v for k,v in spec.items() if k!='strict'} for spec in body['tools']]
            if body['tool_choice']=='auto' and not any(item.get('type')=='function_call_output' for item in body['input']):
                body['tool_choice']='required'
    elif plan:
        # SIWC plan preview requires a stateless Responses SSE request.
        body["stream"]=True
        body["input"]=[{**item,"role":"developer"} if item.get("role")=="system" else item
                       for item in body["input"]]
        if "tools" in body:
            body["tools"]=[dict(type="namespace",name="sipl",
                description="SIPL 当前录音的本机测量工具。",tools=body["tools"])]
        key=auth.bearer()
    else:
        body["max_output_tokens"]=MAX_OUTPUT_TOKENS
        key=auth.bearer() if routed else auth
    if effort != "default":
        body["reasoning"] = {"effort": effort}
    headers = {"Authorization": "Bearer " + key,
               "Accept": "text/event-stream" if body["stream"] else "application/json"}
    try:
        # Provider-generated tool IDs can be UUIDs. Only user content has
        # heuristic scanning. Exact credential checks also cover tool replays.
        content='\n'.join(str(t.get('content','')) for t in body['input'] if t.get('role') in ('user','system','developer'))
        serialized=json.dumps(body,ensure_ascii=False)
        if (key in serialized or json.dumps(key,ensure_ascii=False)[1:-1] in serialized
                or possible_secret(content) or (_private_filter and _private_filter(serialized))):
            raise Problem("待发送的内容包含 API 密钥，已停止请求。")
        # Explicit timeouts and a fixed HTTPS origin. Ignore system proxy variables.
        with httpx.Client(transport=transport, trust_env=False, follow_redirects=False,
                          timeout=httpx.Timeout(timeout, connect=min(12.0, timeout))) as client:
            with client.stream("POST", endpoint, headers=headers, json=body) as response:
                if response.status_code != 200:
                    if routed:
                        if response.status_code==401:auth.reject()
                        raise Problem(model_services.error_message(auth.service,response.status_code))
                    if flash:
                        if response.status_code in (401,403):auth.reject()
                        raise Problem(flash_access.error_message(response.status_code))
                    if plan:
                        try:
                            response.read()
                            obj=response.json()
                        except (ValueError,httpx.HTTPError):
                            obj={}
                        raise plan_error(response.status_code,obj,response.headers.get('x-request-id',''))
                    detail = _STATUS.get(response.status_code, "服务暂时不可用。")
                    raise Problem(f"OpenAI HTTP {response.status_code}。{detail}未自动重试。")
                yield response
                if routed:auth.checked=True
    except httpx.TimeoutException:
        raise Problem(provider()+" 请求超时，未自动重试。") from None
    except (httpx.HTTPError, OSError, ValueError, TypeError, AttributeError, RecursionError):
        raise Problem("无法读取 "+provider()+" 响应，请检查连接及返回格式。未自动重试。") from None


def _completed(response: dict) -> None:
    if not isinstance(response, dict) or response.get("error"):
        raise Problem(provider()+" 返回错误，本次请求已停止。")
    if response.get("status") != "completed":
        raise Problem(provider()+" 响应未完成，可能已达到单次输出上限。")


def _events(response):
    for line in response.iter_lines():
        if not line.startswith('data:'):
            continue
        data=line[5:].strip()
        if data=='[DONE]':
            break
        event=json.loads(data)
        if not isinstance(event,dict) or not isinstance(event.get('type'),str):
            raise Problem(provider()+" 流式响应格式无效。")
        kind=event['type']
        if kind in ('response.refusal.delta','response.refusal.done'):
            raise Problem("模型拒绝了本次请求。")
        if kind=='response.incomplete':
            raise Problem("回答不完整，可能已达到单次输出上限。")
        if kind in ('error','response.failed'):
            if on_plan():raise plan_error(0,event.get('response',event),response.headers.get('x-request-id',''))
            raise Problem(provider()+" 返回错误，回答可能不完整。")
        if kind=='response.completed':
            _completed(event.get('response'))
            yield event
            return
        yield event
    raise Problem(provider()+" 连接提前结束，回答不完整。未自动重试。")


def turn(instructions: str, items: list, tools: list, effort="default", *,
         last=False, transport=None, timeout=90.0) -> list[dict]:
    """One stateless tool turn. The caller retains all output items in memory."""
    if on_chat():return _settings[1].turn(instructions,items,tools,effort,last,transport,timeout)
    body = dict(instructions=instructions, input=items, stream=False, tools=tools,
                tool_choice="none" if last else "auto", parallel_tool_calls=False,
                include=["reasoning.encrypted_content"])
    with _request(body, effort, transport, timeout) as response:
        if body['stream']:
            result=next(e['response'] for e in _events(response) if e['type']=='response.completed')
        else:
            response.read()
            result = response.json()
        _completed(result)
        output = result.get("output")
        if not isinstance(output, list) or not output:
            raise Problem(provider()+" 未返回可用的工具调用或答复。")
        for item in output:
            if not isinstance(item, dict) or not isinstance(item.get("type"), str):
                raise Problem(provider()+" 响应项目格式无效。")
            if item.get("status", "completed") != "completed":
                raise Problem(provider()+" 返回了未完成的项目。")
            if last and item["type"] == "function_call":
                raise Problem("总结阶段不允许再调用工具。")
            if item["type"]=="function_call" and item.get('namespace') not in (None,'sipl'):
                raise Problem("模型请求了未开放的工具组。")
            if item["type"] == "message":
                if any(part.get("type") == "refusal" for part in item.get("content", [])):
                    raise Problem("模型拒绝了本次请求，已停止调用。")
        return output


def complete(messages, effort="default", *, transport=None, timeout=120.0):
    """Yield only visible text. Partial streams always end with a Problem."""
    if on_chat():
        yield from _settings[1].complete(messages,effort,transport,timeout=timeout)
        return
    body = dict(input=messages, stream=True)
    emitted = False
    with _request(body, effort, transport, timeout) as response:
        for event in _events(response):
            kind = event["type"]
            if kind == "response.output_text.delta":
                part = event.get("delta")
                if not isinstance(part, str):
                    raise Problem(provider()+" 正文格式无效。")
                if part:
                    if on_route():_settings[1].visible(part)
                    emitted = True
                    yield part
            elif kind == "response.completed":
                if not emitted:
                    raise Problem(provider()+" 未返回可显示的正文。")
                return
