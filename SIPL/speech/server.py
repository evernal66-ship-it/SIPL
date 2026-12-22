"""本机工作台 HTTP 界面。只接收字节，不接收调用者提供的路径。"""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
import re
from threading import Lock
from time import monotonic

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

import openai_api
import learning_routes
from . import agent, dsp, grade, local_task
from .engine import DEMO_FILE, DEMO_REF, Options, Session
from .evidence import make_bundle, verify_bundle, html_report, MAX_BUNDLE
from . import acoustics, reporting, voice_plots, insight
from .view import charts

ROOT = Path(__file__).resolve().parents[1]
MAX_REQUEST = dsp.MAX_WAV + grade.MAX_REF


class RunRef(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    run_id: str = Field(pattern="^[0-9a-f]{32}$")


class LocalTask(RunRef):
    depth: str = Field(default='auto',pattern='^(auto|hint|full)$')
    instruction: str = Field(min_length=1, max_length=180)


class Ask(RunRef):
    question: str = Field(min_length=1, max_length=500)
    effort: str = 'default'
    budget: int = Field(default=3, ge=2, le=6)
    allow_trials: bool = False
    consent: str
    connection: str = Field(default='', max_length=24)
    model: str = Field(default='', max_length=180)


class Insight(RunRef):
    effort: str = Field(default='default',max_length=12)
    channel: str = Field(pattern='^(chatgpt|deepseek|api|doubao|glm)$')
    connection: str = Field(pattern='^[0-9a-f]{24}$')
    model: str = Field(min_length=1,max_length=180)
    automatic: bool = False
    survey: str = Field(default='',pattern='^(?:[0-9a-f]{32})?$')
    parts: int = Field(default=0,ge=0,le=21)


class CurrentRuns:
    """在本机进程短暂保留最近的任务。失效时拒绝猜用其他批次。"""
    def __init__(self):
        self.lock = Lock()
        self.runs = OrderedDict()

    def put(self, session):
        with self.lock:
            self.runs[session.run_id] = (monotonic(), session)
            while len(self.runs)>4:
                self.runs.popitem(last=False)

    def get(self, key):
        with self.lock:
            row = self.runs.get(key)
            if row is None or monotonic()-row[0] > 1800:
                self.runs.pop(key,None)
                raise HTTPException(409,"本轮结果已过期，请重新分析当前样本。")
            return row[1]

    def latest(self):
        with self.lock:
            if not self.runs:return None
            created,last=next(reversed(self.runs.values()))
            return last if monotonic()-created<=1800 else None

    def discard(self, key):
        with self.lock:
            self.runs.pop(key,None)


async def _receive(request, limit):
    if request.headers.get("content-type","").split(';')[0].strip() != 'application/octet-stream':
        raise HTTPException(415, "请从本机工作台选择文件。")
    data = bytearray()
    async for chunk in request.stream():
        if len(chunk)+len(data)>limit:
            raise HTTPException(413,"文件超过允许大小。")
        data.extend(chunk)
    return bytes(data)


def _sources(content: bytes, demo: bool, wav_size: int, ref_size: int):
    if (min(wav_size,ref_size)<0 or wav_size>dsp.MAX_WAV or ref_size>grade.MAX_REF
            or wav_size+ref_size!=len(content)):
        raise dsp.DataError("音频与参考数据长度异常。")
    if demo:
        if content:
            raise dsp.DataError("演示样本不能附加其他输入。")
        return DEMO_FILE.read_bytes(), DEMO_REF.read_bytes()
    if not wav_size:
        raise dsp.DataError("请先选择 WAV 音频。")
    return content[:wav_size], content[wav_size:]


def mount(app: FastAPI):
    runs = CurrentRuns()
    app.state.runs=runs
    if not hasattr(app.state,'shelf'):app.state.shelf=learning_routes.LazyShelf()
    online_lock = Lock()
    serial_asr = Lock()
    surveys=insight.SurveyBook()

    def voice_status():
        getter=getattr(app.state,'voice_status',None)
        return getter() if getter else dict(automatic=False,startup='offline')
    app.mount('/assets', StaticFiles(directory=ROOT/'web'), name='speech-assets')

    @app.exception_handler(dsp.DataError)
    async def invalid(request, exc):
        return JSONResponse({"detail": str(exc)},status_code=400)

    @app.exception_handler(openai_api.Problem)
    async def unavailable(request, exc):
        return JSONResponse({"detail": str(exc)},status_code=409)

    @app.get('/')
    def index():
        return FileResponse(ROOT/'web'/'index.html', media_type='text/html')

    @app.get('/guide')
    def guide():
        document=(ROOT/'guide.html').read_bytes()
        match=re.search(rb"script-src '(sha256-[A-Za-z0-9+/]{43}=)'",document[:1024])
        permission=match[1].decode('ascii') if match else 'none'
        policy=("default-src 'none'; style-src 'unsafe-inline'; script-src '"+permission+"'; "
                "img-src data:; media-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        return Response(document,media_type='text/html',headers={'Content-Security-Policy':policy})

    @app.get('/speech/status')
    def status():
        return {**openai_api.status(),**voice_status()}

    @app.get('/speech/reading')
    def reading():
        return FileResponse(acoustics.SAMPLE,media_type='audio/wav',filename='reading.wav')

    @app.post('/speech/run')
    async def run(request: Request, demo: bool=False, wav_size: int=0, ref_size: int=0,
                  fresh:bool=False, connection:str='', survey:str='', parts:int=0,
                  threshold: float=0.18, q: float=30.0, window: int=256, mode: str='fixed'):
        options=Options(threshold,window,q,mode)
        body = await _receive(request, MAX_REQUEST)
        def process():
            wav,ref=_sources(body,demo,wav_size,ref_size)
            session=Session(wav,ref,options).plan()
            if survey or parts:
                if not re.fullmatch('[0-9a-f]{32}',survey) or not 2<=parts<=21:
                    raise dsp.DataError('请重新核对全程片段。')
                session.survey_binding=(survey,parts)
            if (fresh and not demo and not session.demo and wav!=acoustics.SAMPLE.read_bytes()
                    and connection and openai_api.matches(connection) and voice_status()['automatic']):
                session.auto_connection=connection
            response=JSONResponse(dict(report=session.report(), charts=charts(session),
                                       auto_eligible=bool(getattr(session,'auto_connection',None))))
            runs.put(session)
            return response
        return await run_in_threadpool(process)

    @app.post('/speech/survey')
    async def survey(request: Request, index:int=0, mode:str='blind', group:str=''):
        # 长音频一段一算，避免中间片段替换工作台和教师正在使用的结果。
        if group and not re.fullmatch('[0-9a-f]{32}',group):
            raise dsp.DataError('录音批次格式不符。')
        if not 0<=index<21 or mode not in ('fixed','blind'):
            raise dsp.DataError("请用盲测或固定门限分析长录音。")
        body=await _receive(request,dsp.MAX_WAV)
        def process():
            s=Session(body,None,Options(mode=mode)).plan()
            r=s.report()
            a=r['acoustic']
            original=a['tracks']['original']
            v=a['voice']
            if group:
                surveys.append(group,index,r)
            plan=r['advice']
            return dict(index=index,samples=r['samples'],fs=r['fs'],channel=r['analysis_channel'],
                        advice={k:plan[k] for k in ('label','headline','selected','name','reason','next')},
                        source_sha256=r['input_sha256'],threshold=r['threshold'],events=r['events'],
                        status=v['status'],intervals=v['intervals'],
                        duration=v['duration_s'] if v['status'] in ('none','detected') else None,
                        rms=original['rms_dbfs'],peak=original['peak_dbfs'],clip=original['near_full'],
                        peak_hz=original['peak_hz'],f0=a['pitch']['median_hz'],
                        spectrum=original['bands'],notches=r['notches'],frame_count=r['frame_count'])
        return await run_in_threadpool(process)

    def transcript(s):
        from . import transcribe
        with serial_asr:
            return transcribe.recognize(s)

    @app.post('/speech/transcribe')
    def transcribe_run(data:RunRef):
        return {**transcript(runs.get(data.run_id)),'run_id':data.run_id}

    @app.post('/speech/part/{action}')
    async def process_part(action:str,request:Request,index:int,digest:str,mode:str='blind'):
        if (not 0<=index<21 or action not in ('transcribe','audio') or mode not in ('blind','fixed')
                or not re.fullmatch('[0-9a-f]{64}',digest)):
            raise dsp.DataError('片段或处理参数不符。')
        body=await _receive(request,dsp.MAX_WAV)
        def process():
            s=Session(body,None,Options(mode=mode))
            if s.audio.digest!=digest:
                raise dsp.DataError('音频来源发生变化，已停止处理。')
            s.plan()
            if action=='audio':
                return Response(dsp.write_wav(s.advice.pcm,s.audio.fs),media_type='audio/wav')
            return {**transcript(s),'index':index,'source_sha256':digest}
        return await run_in_threadpool(process)

    @app.post('/speech/insight')
    def interpret(data:Insight):
        if (not openai_api.ready() or not openai_api.target_matches(data.connection,data.channel,data.model)
                or data.effort not in openai_api.efforts()):
            raise HTTPException(409,'连接、模型或强度已变化。已保留本机结果，请核对设置后手动生成。')
        s=runs.get(data.run_id)
        if (data.survey,data.parts)!=getattr(s,'survey_binding',('',0)):
            raise HTTPException(409,'当前数据与整段录音不匹配，未发送。')
        if not online_lock.acquire(blocking=False):
            raise HTTPException(409,'另一条语音解读仍在处理，本次没有发送。')
        try:
            if data.automatic:
                if not voice_status()['automatic'] or getattr(s,'auto_connection',None)!=data.connection:
                    raise HTTPException(409,'本次录音已解读或未启用自动解读，未重复发送。')
                s.auto_connection=None  # 一次额度在发起前消耗，失败和中断也不自动重试。
                if voice_status()['startup'] in ('failed','paused'):
                    raise HTTPException(409,'启动时未能核对模型，请在设置中重新连接，再手动生成。')
            if data.survey:
                values=surveys.collect(data.survey,data.parts,s)
            elif not data.parts:
                values=insight.measures(s.report())
            else:
                raise dsp.DataError('缺少全程片段，请先完成本机分析。')
            result=insight.explain(values,data.effort)
            return {**result,'run_id':s.run_id,'parts':data.parts}
        finally:
            online_lock.release()

    @app.post('/speech/task')
    def task(data:LocalTask):
        original=runs.get(data.run_id)
        result,changed=local_task.execute(original,data.instruction,data.depth)
        learning_routes.accompany(app.state.shelf.get(),data.instruction,result,data.depth)
        result['source_id']=original.run_id
        if changed is not None:
            if hasattr(original,'survey_binding'):
                changed.survey_binding=original.survey_binding
            result['updated']=dict(report=changed.report(), charts=charts(changed))
            response=JSONResponse(result)
            runs.put(changed)
            return response
        return result

    @app.post('/speech/forget')
    def forget(run:RunRef):
        runs.discard(run.run_id)
        return {"done":True}

    @app.post('/speech/figure/{name}')
    def figure(name:str, run:RunRef):
        s=runs.get(run.run_id)
        if name not in voice_plots.available(s):
            raise HTTPException(404,'本批次没有这幅图。')
        return Response(voice_plots.render(s)[name],media_type='image/png')

    @app.post('/speech/pictures')
    def pictures(run:RunRef):
        return Response(reporting.picture_zip(runs.get(run.run_id)),media_type='application/zip')

    @app.post('/speech/html')
    def html(run:RunRef):
        return Response(html_report(runs.get(run.run_id)),media_type='text/html',
                        headers={'Content-Disposition':'attachment; filename="SIPL-report.html"'})

    @app.post('/speech/clips')
    def clips(run:RunRef):
        return Response(acoustics.voice_wav(runs.get(run.run_id)),media_type='audio/wav')

    @app.post('/speech/export')
    def export(run:RunRef):
        result=runs.get(run.run_id)
        return Response(make_bundle(result),media_type="application/zip",
                        headers={'Content-Disposition':f'attachment; filename="SIPL-{run.run_id[:12]}.zip"'})

    @app.post('/speech/verify')
    async def verify(request:Request,demo:bool=False,wav_size:int=0,ref_size:int=0):
        body=await _receive(request,MAX_REQUEST+MAX_BUNDLE)
        def check():
            n=wav_size+ref_size
            wav,ref=_sources(body[:n],demo,wav_size,ref_size)
            return verify_bundle(body[n:],wav,ref)
        rep=await run_in_threadpool(check)
        return dict(run_id=rep['run_id'], threshold=rep["threshold"], node1=rep['node1'],
                    node2=rep['node2'], options=rep["options"], verified=True, issue=rep["issue"])

    @app.post('/speech/ask')
    def explain(data:Ask):
        expected=openai_api.voice_consent()
        if (data.consent!=expected or not openai_api.ready() or not openai_api.matches(data.connection)
                or ((data.model or data.connection) and data.model!=openai_api.model_id())):
            raise HTTPException(409,"连接设置有变化，请核对当前模型。本机分析可以继续。")
        session=runs.get(data.run_id)
        if not online_lock.acquire(blocking=False):
            raise HTTPException(409,"另一个语音问题仍在处理，本次没有发送。")
        try:
            return agent.answer(session,data.question,data.effort,budget=data.budget,
                                allow_trials=data.allow_trials)
        finally:
            online_lock.release()
    return app
