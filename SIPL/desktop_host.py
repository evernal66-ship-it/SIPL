"""SIPL。只允许有会话凭据的本机窗口更改模型。"""
from __future__ import annotations
import asyncio
import base64
import binascii
from pathlib import Path
import secrets
import socket
import sys
import threading
from typing import Literal
import re
from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import openai_api


class PrivacyAction(BaseModel):
    model_config = {"extra":"forbid","strict":True}
    action:Literal['intro','improve','protected']
    enabled:bool
    connection:str=Field(pattern=r'^[a-f0-9]{24}$')


class AccountAction(BaseModel):
    action: Literal["status","auto-on","auto-off","login","cancel","select","offline","logout","welcome","effort","flash","flash-check","flash-remove","astra","skip","use","remove","test"]
    service: Literal["","doubao","glm","deepseek","api"] = ""
    confirm: bool = False
    profile: int = Field(default=0, ge=0, le=12)
    edge: bool = True
    effort: Literal[*openai_api.ROUTE_EFFORT] = "default"
    model: str = Field(default="",pattern=r"^(?:gpt-[a-z0-9.-]{1,55})?$")
    connection: str = Field(default="",max_length=24)


class Desktop:
    """仅允许桌面窗口访问。在线请求结束前不切换模型或凭据。"""
    def __init__(self, app):
        self.app = app
        self.session = secrets.token_hex(32)
        self.lock = threading.Lock()
        self.active = 0
        self.changing = False
        self.accounts = None
        self.voice_file = None
        self.auto_voice = False
        self.starting = False
        self.start_state = 'offline'
        self.started = threading.Event()
        self.started.set()
        self.launch_done = False
        self.usage = getattr(app.state,'usage',None)

    def voice_status(self):
        auto=self.accounts.automatic() if hasattr(self.accounts,'automatic') else self.auto_voice
        return dict(automatic=auto, startup=self.start_state,
                    privacy=self.usage.status() if self.usage else None)

    def set_voice(self, enabled):
        if not self.voice_file:
            raise openai_api.Problem('请在桌面版中设置自动解读。')
        try:
            self.voice_file.parent.mkdir(parents=True,exist_ok=True)
            tmp=self.voice_file.with_suffix('.tmp')
            tmp.write_text('measurements-once-v1' if enabled else 'manual',encoding='ascii')
            tmp.replace(self.voice_file)
            self.auto_voice=enabled
        except OSError:
            raise openai_api.Problem('无法保存自动解读设置，请检查本机磁盘权限。') from None

    def start_connection(self, *, retry=False):
        with self.lock:
            if retry and self.start_state!='failed':
                return
            if (self.launch_done and not retry) or self.changing or self.active or self.accounts is None:
                return
            self.launch_done=True
            if openai_api.on_route():
                self.start_state='selected'
                return
            if not (openai_api.on_plan() or openai_api.on_flash()):
                return
            self.start_state='connecting'
            self.starting=True
            self.started.clear()
        def connect():
            state='failed'
            try:
                state=self.accounts.reconnect()
            except Exception:
                pass  # Never propagate provider responses or credentials to the WebView.
            finally:
                with self.lock:
                    self.start_state=state
                    self.starting=False
                    self.started.set()
        threading.Thread(target=connect,daemon=True,name='SIPL-models').start()

    def connect_accounts(self, accounts):
        """Expose account controls only inside the guarded desktop process."""
        self.accounts=accounts
        accounts.restore()
        if self.usage and self.usage.protected:
            accounts.protect()
        from chatgpt_login import Vault
        if not hasattr(accounts,'automatic') and isinstance(getattr(accounts,'vault',None),Vault):
            self.voice_file=accounts.vault.path.with_name('voice-mode.txt')
            try:
                self.auto_voice=self.voice_file.read_bytes()==b'measurements-once-v1'
            except OSError:
                pass
        self.app.state.voice_status=self.voice_status

        def store(service,model,key,revision):
            with self.lock:
                if self.changing or self.active or self.starting:
                    raise HTTPException(409,'请等待当前操作结束，再保存模型。')
                if not revision or not openai_api.matches(revision):
                    raise HTTPException(409,'模型设置已变化，请重新打开设置。')
                self.changing=True
            try:
                try:
                    if self.usage and self.usage.protected:
                        raise openai_api.Problem('已开启保密模式。请先在设置的隐私页关闭，再启用模型。')
                    message=accounts.save_api(service,model,key)
                    self.start_state='selected'
                    return {**accounts.display(),**self.voice_status(),'message':message}
                except openai_api.Problem as exc:
                    return {**accounts.display(),**self.voice_status(),'error':str(exc)}
                except Exception:
                    raise HTTPException(400,'保存失败，请检查本机权限和填写的内容。') from None
            finally:
                with self.lock:self.changing=False

        @self.app.post('/api/local-credential')
        async def local_credential(request:Request):
            # 手动解包，避免输入验证器将错误字段或密钥回显给界面。
            if not hasattr(accounts,'save_api') or request.headers.get('content-type','').split(';')[0]!='application/json':
                raise HTTPException(400,'请在 SIPL 设置中填写。')
            length=request.headers.get('content-length','')
            if not length.isdigit() or len(length)>5 or not 1<=int(length)<=4096:
                raise HTTPException(413,'请检查输入长度。')
            try:
                x=await request.json()
                if (type(x) is not dict or set(x)!={'service','model','key','revision'}
                        or not all(isinstance(v,str) for v in x.values())
                        or not re.fullmatch('[a-f0-9]{24}',x['revision'])):raise ValueError
            except (ValueError,KeyError,RecursionError,TypeError):
                raise HTTPException(400,'模型设置格式无效。') from None
            return await run_in_threadpool(store,**x)

        @self.app.post('/api/public-privacy')
        def privacy(data: PrivacyAction):
            if not self.usage:raise HTTPException(404,'请在 SIPL 桌面程序中操作。')
            with self.lock:
                if self.changing or self.starting or self.active:
                    raise HTTPException(409,'请等当前操作完成后调整隐私设置。')
                if not openai_api.matches(data.connection):
                    raise HTTPException(409,'当前设置已更新，请重新打开设置。')
                self.changing=True
            try:
                if data.action=='intro':
                    if self.usage.seen:raise HTTPException(409,'首次选择已保存。')
                    self.usage.configure(intro=True,improve=data.enabled)
                    accounts.actions('skip')
                elif data.action=='improve':
                    if self.usage.protected and data.enabled:raise HTTPException(409,'保密模式已关闭使用统计。')
                    self.usage.configure(improve=data.enabled)
                else:
                    if data.enabled:
                        accounts.protect()
                        self.start_state='offline'
                    self.usage.configure(protected=data.enabled)
                return {**accounts.display(),**self.voice_status()}
            except ValueError:
                raise HTTPException(400,'改进统计暂不可用，未发送数据。') from None
            except (OSError,openai_api.Problem):
                raise HTTPException(400,'保存失败，请检查本机目录写入权限。') from None
            finally:
                with self.lock:self.changing=False

        @self.app.post('/api/connection')
        def settings(data:AccountAction):
            if data.action=='cancel':
                accounts.cancel.set()
                return {'cancelled':True}
            with self.lock:
                if self.changing:
                    raise HTTPException(409,"正在处理账号设置，请稍候。")
                if data.action=='status':
                    return {**accounts.display(), **self.voice_status()}
                if self.starting:
                    raise HTTPException(409,'正在连接所选模型，请稍后更改设置。')
                if hasattr(accounts,'actions') and data.action!='skip' and not data.connection:
                    raise HTTPException(409,"请先从本机读取当前设置。")
                if data.connection and not openai_api.matches(data.connection):
                    raise HTTPException(409,"选项已更新，请重新打开模型列表。")
                if self.active:
                    raise HTTPException(409,"请等当前问题回答完成后再更改账号。")
                accounts.cancel.clear()
                self.changing=True
            try:
                try:
                    if (self.usage and self.usage.protected
                            and data.action not in ('offline','skip','remove','auto-off')):
                        raise openai_api.Problem('已开启保密模式，在线功能暂停。可在设置的隐私页管理。')
                    if data.action in ('skip','use','remove','test'):
                        if data.action in ('test','remove') and not data.confirm:
                            raise openai_api.Problem('请先在设置中确认操作。')
                        msg=accounts.actions(data.action,data.service)
                        if data.action in ('use','remove'):
                            self.start_state='selected' if openai_api.ready() else 'offline'
                    elif data.action in ('auto-on','auto-off'):
                        if hasattr(accounts,'set_automatic'):
                            if data.action=='auto-on' and not data.confirm:raise openai_api.Problem('请先确认新录音自动解读的用量。')
                            accounts.set_automatic(data.action=='auto-on')
                        else:self.set_voice(data.action=='auto-on')
                        msg='新录音会自动解读一次。' if self.voice_status()['automatic'] else '已改为手动生成解读。'
                    else:
                        msg=accounts.command(data.action,data.profile,data.edge,data.effort,data.model)
                        if data.action in ('offline','logout','select','login','flash-check','astra','flash','flash-remove'):
                            self.start_state='selected' if openai_api.ready() else 'offline'
                    return {**accounts.display(),**self.voice_status(),'message':msg}
                except openai_api.Problem as exc:
                    return {**accounts.display(),**self.voice_status(),'error':str(exc)}
                except Exception:
                    return {**accounts.display(),**self.voice_status(),'error':'未能完成账号设置，请在 SIPL 中重新尝试。'}
            finally:
                with self.lock:
                    self.changing=False

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope['headers'])
        if not secrets.compare_digest(headers.get(b'x-signaldesk-app', b''), self.session.encode('ascii')):
            await send({"type":"http.response.start","status":403,
                        "headers":[(b"cache-control",b"no-store"),(b"content-type",b"text/plain")]})
            await send({"type":"http.response.body","body":b"Open SIPL.exe to use this workspace."})
            return
        path=scope["path"].rstrip('/')
        # After a failed startup, the next recording can recheck permissions. Never
        # repeat a paid turn and never silently switch accounts or providers.
        if path=='/speech/insight' and self.start_state=='failed':
            self.start_connection(retry=True)
        if self.starting and path in ('/speech/insight','/speech/ask','/api/ask','/api/course-questions'):
            await asyncio.to_thread(self.started.wait)
        protect = path in ("/speech/insight","/speech/ask", "/api/ask", "/api/course-questions", "/api/course-preference", "/api/state", "/speech/status")
        if protect:
            with self.lock:
                busy = self.changing
                if not busy:self.active += 1
            if busy:
                from starlette.responses import JSONResponse
                return await JSONResponse({'detail':'正在切换账号，请稍后再试。'},status_code=409)(scope,receive,send)
        try:
            return await self.app(scope, receive, send)
        finally:
            if protect:
                with self.lock:
                    self.active -= 1

    def configure(self, command: str) -> str:
        with self.lock:
            if self.active or self.changing or self.starting:
                return "BUSY"
            if hasattr(self.accounts,'save_api'):return "INVALID"
            if command == "CLEAR":
                if self.accounts:
                    try:self.accounts.offline()
                    except openai_api.Problem:return "INVALID"
                else:openai_api.configure("", "")
                self.start_state='offline'
                return "OFFLINE"
            if not command.startswith(('SET\t','FLASH\t')) or len(command) > 2400:
                return "INVALID"
            try:
                action, model, raw = command.split('\t')
                key = base64.b64decode(raw, validate=True).decode("ascii")
                if not key.strip():
                    return "INVALID"
                if action=='FLASH':
                    if not self.accounts or model!='deepseek-flash':return "INVALID"
                    if openai_api.ready() and not (openai_api.on_flash() or openai_api.on_plan()) and openai_api._settings[1]==key:
                        return "INVALID"
                    self.accounts.set_flash(key)
                    self.start_state='selected'
                    return "ONLINE\tdeepseek-flash"
                if self.accounts and self.accounts.private_text(key):return "INVALID"
                if self.accounts:self.accounts.offline()
                openai_api.configure(model, key)
            except (ValueError, binascii.Error, UnicodeError, openai_api.Problem):
                return "INVALID"
            self.start_state='selected'
            return "ONLINE\t" + openai_api.model_id()


def control(desktop, stop):
    # 父窗口退出或输入管道关闭时同步停止计算，不在后台驻留。
    try:
        while True:
            line = sys.stdin.readline(2402)
            if not line or line.rstrip('\r\n') == "STOP" or not line.endswith('\n'):
                break
            answer = desktop.configure(line.rstrip('\r\n'))
            line = None
            print(answer, flush=True)
    finally:
        if desktop.accounts:desktop.accounts.cancel.set()
        stop()


async def serve():
    import uvicorn
    from launch import create_app
    from public_accounts import PublicAccounts, profile_dir
    desktop = Desktop(create_app(profile_dir() / 'learning'))
    from usage_counts import UsageCounts
    desktop.usage=desktop.app.state.usage=UsageCounts(profile_dir())
    desktop.connect_accounts(PublicAccounts())
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(
            desktop, host="127.0.0.1", port=port, access_log=False,
            proxy_headers=False, log_level='critical', ws='none', timeout_graceful_shutdown=2))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        while not server.started:
            if task.done():
                await task
                raise RuntimeError("Server not started")
            await asyncio.sleep(.02)
        desktop.start_connection()
        print(f"READY\t{port}\t{desktop.session}", flush=True)
        loop = asyncio.get_running_loop()
        def stop():
            loop.call_soon_threadsafe(setattr, server, 'should_exit', True)
        threading.Thread(target=control, args=(desktop,stop), daemon=True).start()
        try:
            await task
        finally:
            desktop.app.state.books.close()
            desktop.usage.stop()


if __name__ == "__main__":
    try:
        asyncio.run(serve())
    except Exception:
        print("FAILED", flush=True)
        raise SystemExit(1)
    finally:
        openai_api.configure("", "")
