from typing import Literal
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, Response, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel,Field
import os,json,re
import learning as m
import tutor,verify,guidance
from lesson09 import calculation,real_exam
import learning_routes
import course_questions as cq
import openai_api as api
from starlette.middleware.trustedhost import TrustedHostMiddleware
os.umask(0o077)
app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
app.add_middleware(TrustedHostMiddleware,allowed_hosts=["127.0.0.1","localhost","testserver"])
m.init()
learning_routes.mount(app)
app.mount("/ui",StaticFiles(directory=m.HOME/"ui"),name="ui")

class Step(BaseModel):
    topic:str
    version:int
    action:Literal["answer","hint","show","undo","clear"]
    answer:str=Field(default='',max_length=350)
    guess:bool=False

class Pref(BaseModel):
    text:str=Field(min_length=1,max_length=220)
class Question(BaseModel):
    exercise_id:str=Field(default='',pattern='^[a-z0-9]{0,18}$')
    question:str=Field(min_length=1,max_length=2000)
    prior:str=Field(default="",max_length=500)
    last_key:str=Field(default="",max_length=30)
    mode:Literal["auto","model"]="auto"
    connection:str=Field(default="",max_length=24)
    channel:Literal["","deepseek","chatgpt","api","doubao","glm"]=""
    model:str=Field(default="",max_length=180)
    prior_connection:str=Field(default="",max_length=24)
    effort:Literal[*api.ROUTE_EFFORT]="default"
    personal:bool=False
    recording:bool=False
    recording_id:str|None=Field(default=None,pattern='^(?:[0-9a-f]{32})?$')
    material_id:str=Field(default='',pattern='^[a-z0-9_.-]{0,38}$')
    last_material:str=Field(default='',pattern='^[a-z0-9_.-]{0,38}$')
    depth:Literal['auto','hint','full']='auto'
class Feedback(BaseModel):
    student:Literal["unknown","clear","stuck","style"]="unknown"
    review:Literal["unknown","verified","doubt","wrong"]="unknown"
    source:Literal["manual","ai","both"]="manual"
    transfer:Literal["unknown","independent","guided","guess","miss","later"]="unknown"
    comment:str=Field(default="",max_length=220)

class Sample(BaseModel):
    feedback:Feedback|None=None
    id:int|None=None
    topic:str
    question:str=Field(min_length=1,max_length=2000)
    response:str=Field(min_length=1,max_length=3500)
    stage:Literal["pending","train","eval"]="pending"

@app.middleware("http")
async def private(request:Request, call_next):
    if request.method not in ('HEAD','GET') and request.headers.get("x-classroom")!='1':
        return JSONResponse({"detail":"请从课堂页面提交。"},status_code=403)
    res=await call_next(request)
    res.headers['Cache-Control']='no-store'
    res.headers['X-Content-Type-Options']='nosniff'
    res.headers.setdefault('Content-Security-Policy',(
        "default-src 'self'; connect-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' blob: data:; media-src 'self' blob: data:; object-src 'none'; "
        "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
    ))
    res.headers['Referrer-Policy']='no-referrer'
    return res
@app.get('/classroom')
def index():return FileResponse(m.HOME/'ui/index.html')
@app.get('/api/state')
def state():
    selected=api.status()
    return {**m.snapshot(), **selected, 'online_ready':selected['online'],'course_model':cq.enabled(),'teaching':tutor.kb.TEACHING}
@app.get('/api/course-preference')
def course_preference():
    return dict(enabled=cq.enabled())

@app.post('/api/course-preference')
def change_course_preference(data:cq.Setting):
    m.need(api.matches(data.connection),'已切换模型，请重新打开设置。',409)
    m.need(not data.enabled or not getattr(getattr(app.state,'usage',None),'protected',False),
           '保密模式下不调用在线模型。',409)
    cq.set_enabled(data.enabled)
    return dict(enabled=cq.enabled())

@app.post('/api/course-questions')
def course_batch(data:cq.Generate):
    return cq.batch(data,app)

@app.post('/api/practice')
def practice(data:Step):
    m.need(not api.possible_secret(data.answer),"请勿把密钥保存在练习记录中。")
    return m.lesson(data)
@app.get('/api/problems')
def problems():
    return real_exam.listing()
@app.post('/api/problems')
def problem_step(data:real_exam.Work):
    result=real_exam.perform(data)
    counts=getattr(app.state,'usage',None)
    if counts is not None and data.action=='answer':
        try:counts.answer(result['section'],result['status'])
        except Exception:pass
    return result
@app.post('/api/preferences')
def prefer(data:Pref):
    m.need(data.text.strip(),"请填写你希望老师保留的教学偏好。")
    m.need(not api.possible_secret(data.text),"请勿把密钥保存在教学偏好中。")
    with m.connect() as db:db.execute("insert or replace into config values('pref',?)",(data.text.strip(),))
    return {'feedback':'已保存在本机。在线提问时可勾选发送教学偏好。'}
def chunk(**x):return json.dumps(x,ensure_ascii=False)+'\n'
@app.post('/api/ask')
def ask(data:Question):
    q=data.question.strip()
    m.need(q,"请写下问题。")
    m.need(not api.possible_secret(q+"\n"+data.prior),"请勿在问题或对话中填写密钥。")
    remote = data.mode=="model"
    if data.exercise_id:
        m.need(not (remote or data.recording or data.recording_id or data.material_id or data.last_material),
               '练习室的题目上下文只能留在本机讲解。',409)
        body=real_exam.coach(data.exercise_id,q,tutor.kb.mode(q,data.depth))
        item=real_exam.bank()[1][data.exercise_id]
        info=dict(key='NONE',title=item['title'],exercise_id=data.exercise_id,private=True,
                  section=item['section'],record='本机追问不计入答题成绩。',style='针对这道题讲解',
                  note='本机题解，按题目条件推导。',materials=[],rag={'entries':[],'key':'NONE'})
        return StreamingResponse(iter([chunk(info=info,kind='练习室讲解'),chunk(text=body,done=True)]),media_type='application/x-ndjson')
    m.need(not remote or not (data.recording or data.recording_id or data.material_id or data.last_material),'本机原题和录音上下文只能用于本地讲解。',409)
    live=data.recording or (not remote and not data.material_id and bool(re.search(r'本轮录音|当前录音|这段录音|我的录音|当前语音|这段语音|本次录音|这段音频|本次音频|本轮评分',q)))
    session=None
    if live:
        if hasattr(app.state,'runs'):
            if data.recording_id:
                session=app.state.runs.get(data.recording_id)
            elif data.recording_id is None:
                # 兼容旧客户端。新客户端显式发送批次号，无录音时发送空字符串。
                session=app.state.runs.latest()
        m.need(session is not None,'当前没有可用的语音批次，请先在工作台分析录音。',409)
        m.need(len(q)<=180,'结合录音的提问请控制在 180 字以内。')
    m.need(not remote or (api.ready() and api.target_matches(data.connection,data.channel,data.model)),
           "当前授权或模型已变化，请在设置中核对后再发送。",409)
    # Older single-key clients submit no revision. A desktop client that
    # identifies its connection must identify the prior answer's origin too.
    m.need(not remote or not data.prior or (data.connection==data.prior_connection and api.matches(data.prior_connection)),
           "账号或模型已更改，无法附上之前的对话。请单独发送本次问题。",409)
    def stream():
        focus=tutor.kb.mode(q,data.depth)
        exact=verify.solve(q,data.prior) if not remote and focus!='hint' else ""
        ctx=tutor.context(("离散卷积。"+q) if exact else q,data.prior,data.last_key,focus)
        if session is not None:
            from speech import local_task,dsp
            try:
                reply,_=local_task.execute(session,q,focus,readonly=True)
                learning_routes.accompany(app.state.shelf.get(),q,reply,focus)
                ctx.update(key=reply['rag']['key'],title=reply['title'],rag=reply['rag'],
                     materials=reply.get('materials',[]),private=True,record='本轮解释不计入练习。',
                     note='来源是工作台批次 '+session.run_id[:12]+'，只读本次结果。')
                yield chunk(info=ctx,kind='工作台 · '+session.run_id[:12])
                yield chunk(text=('合成示例' if session.demo else '本地录音')+f'　{session.audio.seconds:.3f} 秒　门限 {session.selected.pred.threshold:g}\n\n'+reply['text'],done=True)
            except dsp.DataError as exc:
                yield chunk(error=str(exc))
            return
        if not remote:
            progress=guidance.progress(q,m,real_exam.learning_card) if not (data.last_key and q.strip()=='继续' and data.prior) else None
            step=guidance.free_step(q,data.prior,data.last_key) if not progress and focus!='hint' else None
            if progress or step:
                k=progress[0] if progress else 'DELAY'
                ctx.update(key=k,title='我的学习卡' if progress else '录音延迟的变式',private=bool(progress),
                     note='这里只解读课堂证据。自由问答不自动更新掌握度。',rag=tutor.kb.lookup('录音延迟' if not progress else '开始上课'))
                ctx['record']=m.recall(k)[1]
                if progress:ctx['rag']['entries']=[]
                if progress and len(progress)>2:
                    ctx.update(key='NONE',review_id=progress[2],record='自编题、例题与课后习题按提交记录统计，自编变式单列。')
                    ctx['rag']['key']='NONE'
                yield chunk(info=ctx,kind='本机学习卡' if progress else '引导练习')
                yield chunk(text=progress[1] if progress else step,done=True)
                return
            lib=app.state.shelf.get()
            free=not data.material_id and not lib.locator(q)
            solved=calculation.problem(q,focus,data.prior) if free else None
            if solved:
                material=lib.search('第 '+solved['section']+' 节','section',1)['results']
                ctx.update(key='NONE',title=solved['title'],note='按题目给出的条件处理。下方章节供查阅。',
                           record='本机验算不计入练习成绩。',materials=material,
                           rag=dict(ctx['rag'],key='NONE',entries=[],reason='本机验算'))
                kind='一步提示' if focus=='hint' else '题目条件与范围' if solved.get('unresolved') else '本机验算'
                yield chunk(info=ctx,kind=kind)
                yield chunk(text=solved['text'],done=True)
                return
            if (exact or verify.pitch(q)) and free:
                # 逐项验算或时移推导比同主题自编例题更直接，例题只能作为延伸来源。
                book=None
                ctx['materials']=lib.related('离散卷积' if exact else '时间平移','CONV' if exact else 'FT_TIME')[0]
            else:
                book=learning_routes.book_answer(lib,ctx,q,focus,data.last_material,data.material_id)
            if focus=='hint':
                ctx['materials']=[{name:v for name,v in h.items() if name!='preview'} for h in ctx['materials']]
            if book:
                yield chunk(info=ctx,kind=book[0])
                yield chunk(text=book[1],done=True)
                return
        if focus=='hint' and not remote:
            key=ctx['key']
            ctx['note']='仅提示第一步，解答与完整讲义暂时折叠。'
            for hit in ctx['rag']['entries']:hit['note']='选“完整讲解”后可查看原理。'
            yield chunk(info=ctx,kind="一步提示")
            yield chunk(text=tutor.kb.hint(key),done=True)
            return
        if remote:
            chapter=learning_routes.public_lesson(app.state.shelf.get(),q,ctx['key'],focus)
            if chapter:ctx['public_lesson']=chapter
            yield chunk(info=ctx,kind=api.provider(),model=api.model_id(),channel=api.status()['channel'],effort=data.effort,personal=data.personal,prior=bool(data.prior))
            try:
                for part in tutor.generate(q,ctx,data.prior,data.effort,data.personal):
                    yield chunk(text=part)
                yield chunk(done=True)
            except api.Problem as error:
                yield chunk(error=str(error))
            except Exception:
                yield chunk(error="未能完成请求，已停止。")
            return
        if not exact and verify.pitch(q):exact=verify.explain_pitch(ctx)
        ans=exact or tutor.planned(q,ctx,data.prior)
        kind=("时移公式核对" if verify.pitch(q) else "卷积逐项验算") if exact else "未找到匹配讲义" if ctx['key']=='NONE' else "讲义示范" if ans and ans!=ctx['note'] else "本地讲义"
        yield chunk(info=ctx,kind=kind)
        text=ans or ctx['note']
        if focus=='full' and not exact and ctx['key']!='NONE' and len(ctx['rag']['entries'])>1:
            hit=ctx['rag']['entries'][1]
            if hit['reason']=='对应源码':
                text+='\n\n结合程序核对 · '+hit['source']+'\n'+hit['note']
        if not exact:text=learning_routes.supplement(lib,ctx,text,focus)
        yield chunk(text=text,done=True)
    return StreamingResponse(stream(),media_type='application/x-ndjson',headers={'X-Accel-Buffering':'no'})
@app.get('/api/samples')
def pool():return m.samples()
@app.post('/api/samples')
def collect(data:Sample):
    m.need(not api.possible_secret(data.question+'\n'+data.response+'\n'+(data.feedback.comment if data.feedback else '')),"请勿将密钥写入教学样本。")
    m.need(data.topic in tutor.NOTES,'请选择有效的主题。')
    stage=m.collect(data)
    return {"ok":True,"stage":stage}
@app.delete('/api/samples/{uid}')
def drop(uid:int):
    with m.connect() as db:db.execute('delete from samples where id=?',(uid,))
    return {"ok":True}
@app.get('/api/export/{stage}')
def export(stage:str):
    if stage=="card":
        s=m.snapshot()
        out=json.dumps({"preferences":s['preferences'],"knowledge":{s['names'][k]:v for k,v in s['cards'].items() if v.get('attempts')},
                        "practice":real_exam.learning_card()},ensure_ascii=False,indent=2)
        return Response(out,media_type='application/json',headers={'Content-Disposition':'attachment; filename=learning-card.json'})
    return Response(m.export(stage),media_type='application/x-ndjson',headers={'Content-Disposition':f'attachment; filename=teacher-{stage}.jsonl'})
if __name__=='__main__':
    import uvicorn
    uvicorn.run(app,host="127.0.0.1",port=int(os.getenv('PORT','3000')),access_log=False)
