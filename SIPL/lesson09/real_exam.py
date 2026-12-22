"""按原题编号组织的课内练习。学习证据只来自已提交的回答。"""
from functools import lru_cache
import json
from pathlib import Path
import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
import learning as m
import openai_api as provider

FILE = Path(__file__).resolve().parents[1] / 'course' / 'practice.json'
CHAPTERS = {1,2,3,4,5,7,8}
EXAM_SCHOOLS = frozenset({'中国科学院大学','广东工业大学','南京理工大学','中国海洋大学',
                          '山东大学','上海科技大学','西安电子科技大学'})
GROUPS={'original':'自编题','exam':'考研真题','book':'课本例题','homework':'课后习题'}
RESULTS = {
    'right':'独立选对', 'guided':'提示后选对', 'guess':'猜对，待验证', 'fix':'订正后选对',
    'wrong':'需要订正', 'pending':'待自己核对', 'matched':'自核相符', 'missed':'自核有差异',
    'view':'看过讲解', 'hint':'用过提示', 'new':'未作答'
}
class Work(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    id:str=Field(pattern=r'^[a-z][a-z0-9]{1,17}$')
    action:Literal['open','hint','show','answer','assess','probe','retry','probe_retry','undo']='open'
    version:int=Field(default=0,ge=0)
    choice:str=Field(default='',max_length=1)
    text:str=Field(default='',max_length=1500)
    guess:bool=False
    step:int=Field(default=0,ge=0,le=40)

@lru_cache(maxsize=1)
def bank():
    data=json.loads(FILE.read_text('utf-8'))
    sources=data['sources']
    if any(s['group']=='exam' and s['name'] not in EXAM_SCHOOLS for s in sources.values()):
        raise ValueError('真题来源不在当前的内地高校范围内')
    index={}
    for q in data['items']:
        ref=q['id']
        if not re.fullmatch(r'[a-z][a-z0-9]{1,17}',ref) or ref in index:
            raise ValueError('练习题编号冲突')
        if int(q['section'].split('.')[0]) not in CHAPTERS or sources[q['src']]['group'] not in GROUPS:
            raise ValueError('超出练习范围')
        index[ref]=q
    return sources,index

def summary(k,v):
    entry=v.get('last') or {}
    status=entry.get('status') or ('view' if v.get('seen') else 'hint' if v.get('assisted') else 'new')
    probe=v.get('probe',{})
    old=v.get('earlier',{})
    label=RESULTS[status]
    if status=='guess' and not v.get('probe_retry') and probe.get('status') in ('right','fix'):
        label='原题猜对'
    if status=='fix' and entry.get('after_view'):label='看过解法后选对'
    if status=='matched' and entry.get('guess'):label='猜测后自核相符'
    return dict(id=k,version=v.get('version',0),status=status,label=label,
                tries=v.get('tries',0),updated=v.get('updated',''),revisit=bool(
                    status in ('wrong','pending','missed','view','hint') or
                    ((status in ('guess','guided','fix') or entry.get('guess')) and probe.get('status') not in ('right','fix')) or
                    probe.get('status') in ('wrong','guess') or v.get('probe_retry')),
                guessed=bool(v.get('guessed') or entry.get('guess') or probe.get('guess')),
                guided=bool(entry.get('assisted')),seen=bool(v.get('seen')),
                step=entry.get('step',0),probe=probe.get('status',''),probe_retry=bool(v.get('probe_retry')),
                earlier=RESULTS.get(old.get('status'),''))

def records():
    with m.connect() as db:
        return {k:summary(k,json.loads(v)) for k,v in db.execute('select id,value from problem_state order by rowid desc')
                if k in bank()[1]}

def listing():
    sources,questions=bank()
    rows=[{k:q[k] for k in ('id','src','kind','title','section','sectionName','loc','stem')} for q in questions.values()]
    return dict(sources=sources,items=rows,records=records())

def learning_card():
    sources,index=bank()
    result=[]
    for k,r in records().items():
        if not (r['tries'] or r['probe']):continue
        q=index[k]
        label=GROUPS[sources[q['src']]['group']]
        points=r['step']
        row={**r,'type':label,'title':q['title'],'section':q['section'],
             'review':q['steps'][points-1][0] if 1<=points<=len(q['steps']) else ''}
        result.append(row)
    return result

def save(db,k,v,before):
    v['version']=v.get('version',0)+1
    v['updated']=m.now()
    db.execute('insert or replace into problem_state values (?,?,?)',
               (k,json.dumps(v,ensure_ascii=False),before))

def public_item(q,v,undo):
    out={k:q[k] for k in ('id','title','kind','src','section','sectionName','loc','stem','options','image') if k in q}
    ref=q.get('localRef','')
    if re.fullmatch(r'm\d{2}[pn]_\d+',ref) or (re.fullmatch(r'c\d+',ref) and
            ((FILE.parent/'本机评注.sipl').is_file() or (m.DB.parent/'个人课程.sipl').is_file())):
        out['localRef']=ref
    out.update(summary(q['id'],v),undo=undo,hints=q['hints'][:v.get('hints',0)],
               last={} if v.get('retrying') else v.get('last',{}),
               retrying=v.get('retrying',False))
    wrong=v.get('wrong')
    if wrong and not v.get('shown'):
        out['error']=q['feedback'][ord(wrong)-65]
    if v.get('shown'):
        lesson={k:q[k] for k in ('answer','key','focus','steps','more','check','solutionImage') if k in q}
        lesson['probe']=q['probe'][:2]
        if v.get('probe') and not v.get('probe_retry'):
            lesson['probeResult']={**v['probe'],'key':q['probe'][2],'why':q['probe'][3]}
        out['lesson']=lesson
    return out

def perform(data):
    k=data.id
    q=bank()[1].get(k)
    m.need(q is not None,'这道题不在当前练习范围内。',404)
    op=data.action
    raw=data.text.strip()
    m.need(not provider.possible_secret(raw),'请不要把凭据写进练习。')
    with m.connect() as db:
        if op!='open':db.execute('BEGIN IMMEDIATE')
        row=db.execute('select value,previous from problem_state where id=?',(k,)).fetchone()
        v=json.loads(row[0]) if row else {}
        before=row[1] if row else None
        if op=='open':return public_item(q,v,bool(before))
        m.need(data.version==v.get('version',0),'本题进度已有变化，请重新打开题目。',409)
        last=v.get('last') or {}
        if op=='hint':
            n=v.get('hints',0)
            m.need(not v.get('shown') and n<len(q['hints']),'提示已读完，可以继续尝试或看完整讲解。')
            v.update(assisted=True,hints=n+1)
        elif op=='show':
            v.update(seen=True,shown=True)
        elif op=='answer':
            m.need(not v.get('shown'),'已经展开解法。请先选择重做。',409)
            choice=data.choice
            assisted=bool(v.get('assisted') or v.get('wrong'))
            corrected=bool(v.get('seen') or v.get('wrong') or last)
            if q['options']:
                m.need(choice in list('ABCDEFGH'[:len(q['options'])]) and not raw,'请选择一个选项。')
                status=('wrong' if choice!=q['key'] else 'guess' if data.guess else 'fix' if corrected else
                        'guided' if assisted else 'right')
            else:
                m.need(not choice and raw,'先写下自己的结果或思路。只想看讲解时可直接点“完整讲解”。')
                status='pending'
            before=json.dumps(v,ensure_ascii=False)
            if last:v['earlier']={'status':last['status']}
            # A transfer answer from an older attempt cannot confirm a new guess.
            if v.get('probe'):
                v['probe_retry']=True
            v.update(tries=v.get('tries',0)+1,guessed=bool(data.guess or v.get('guessed')),
                     last=dict(status=status,choice=choice,text=raw,guess=data.guess,
                     after_view=bool(v.get('seen') and not last),
                     assisted=assisted,reviewed=corrected),retrying=False)
            if status=='wrong':
                v.update(wrong=choice,assisted=True)
            else:
                v.update(shown=True,seen=True)
        elif op=='assess':
            m.need(v.get('shown') and not v.get('retrying') and not q['options'] and last.get('status') in ('pending','matched','missed'),
                   '请先提交思路，再逐步核对。')
            m.need(data.step<=len(q['steps']),'请选择本题中的步骤。')
            last.update(step=data.step,status='missed' if data.step else 'matched')
        elif op=='probe':
            retry=v.get('probe_retry')
            m.need(v.get('shown') and (not v.get('probe') or retry) and data.choice in ('A','B'),'请在变式中选择一次。')
            v['probe']=dict(choice=data.choice,guess=data.guess,status='wrong' if data.choice!=q['probe'][2]
                            else 'guess' if data.guess else 'fix' if retry or v.get('probe_seen') else 'right')
            v.update(probe_retry=False,probe_seen=True,guessed=bool(data.guess or v.get('guessed')))
        elif op=='probe_retry':
            m.need(v.get('shown') and v.get('probe') and not v.get('probe_retry'),'请先做一次变式。')
            v['probe_retry']=True
        elif op=='retry':
            m.need(last or v.get('shown') or v.get('assisted'),'还没有可重做的记录。')
            v.update(shown=False,hints=0,retrying=True)
            v.pop('wrong',None)
        elif op=='undo':
            m.need(before is not None,'没有可撤销的记录。')
            old=json.loads(before)
            old.update(version=v['version'],seen=bool(v.get('seen')),assisted=bool(v.get('assisted') or old.get('assisted')),
                       probe_seen=bool(v.get('probe_seen') or old.get('probe_seen')))
            v=old
            before=None
        save(db,k,v,before)
        return public_item(q,v,bool(before))

def coach(k,q,focus):
    """Follow a specific submitted exercise, never an arbitrary file or an unmarked online prompt."""
    item=bank()[1].get(k)
    m.need(item is not None,'请重新从练习室选择题目。',404)
    with m.connect() as db:
        row=db.execute('select value from problem_state where id=?',(k,)).fetchone()
        v=json.loads(row[0]) if row else {}
    m.need(v.get('shown'),'先在练习室展开这道题的讲解。',409)
    short=re.sub(r'\s+','',q)
    match=re.search(r'第([1-9]\d?|[一二三四五六七八九十])步',short)
    n=0
    if match:
        num=match[1]
        n=int(num) if num.isdigit() else '〇一二三四五六七八九十'.index(num)
    if short.rstrip('？?')==re.sub(r'\s+','',item['more'][0]).rstrip('？?'):
        return item['more'][1]+'\n\n回到原题\n'+item['focus']
    if focus=='hint':
        return item['hints'][0]
    if n and not (1<=n<=len(item['steps'])):
        return f'这道题一共分为 {len(item["steps"])} 步。请选其中一步，或选“完整讲解”。'
    if focus=='full' or re.search('完整|全过一遍|全部步骤',short):
        blocks=[item['answer'],item['focus']]+[str(i+1)+'　'+h+'\n'+t for i,(h,t) in enumerate(item['steps'])]
        return '\n\n'.join(blocks+['自检　'+item['check']])
    if n:
        head,line=item['steps'][n-1]
        prior=item['focus'] if n==1 else '先用上一步的结果。'+item['steps'][n-2][1]
        return f'第 {n} 步　{head}\n{line}\n\n为什么这样走\n{prior}\n\n核对　{item["check"]}'
    if re.search('检查|自检|验算|验证',short):return item['check']
    if re.search('变式|换一',short):return '自编题\n'+item['probe'][0]+'\nA　'+item['probe'][1][0]+'\nB　'+item['probe'][1][1]
    if re.search('基础|为什么|没懂|不懂|再讲',short):
        return item['more'][0]+'\n'+item['more'][1]+'\n\n回到原题\n'+item['focus']
    return item['focus']+'\n\n可以继续问「第 1 步怎么来」「怎样验算」或「完整讲解」。'
