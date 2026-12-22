"""个人材料的只读接口。由应用启动器注入目录，在本机检索并组织讲解。"""
from __future__ import annotations
import re,zipfile
from fastapi import HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field, ConfigDict
import knowledge as kb
import course_path as route
from study_library import GROUPS, LABELS, LazyShelf, locate

class Search(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    query:str=Field(default='',max_length=180)
    group:str=Field(default='',max_length=18)
    offset:int=Field(default=0,ge=0,le=100000)
    limit:int=Field(default=16,ge=1,le=60)

def mount(app):
    import personal_books
    personal_books.mount(app)
    app.state.shelf=LazyShelf()

    @app.get('/api/library')
    def status():
        return app.state.shelf.get().status()
    @app.post('/api/library/search')
    def search(s:Search):
        if s.group and s.group not in GROUPS:raise HTTPException(400,'请选择现有分类。')
        if re.search('sk-[a-z0-9_-]{8,}',s.query,re.I):raise HTTPException(400,'请勿在检索框内粘贴密钥。')
        return app.state.shelf.get().search(s.query,s.group,s.limit,s.offset)
    @app.get('/api/library/card/{key}')
    def card(key:str):
        try:return app.state.shelf.get().card(key)
        except KeyError:raise HTTPException(404,'这里没有找到该卡片。请检查题号和资料是否齐全。') from None
    @app.get('/api/library/image/{doc}/{page}')
    def original(doc:str,page:int):
        try:return Response(app.state.shelf.get().image(doc,page),media_type='image/jpeg')
        except KeyError:raise HTTPException(404,'没有这幅原页。') from None
        except (zipfile.BadZipFile,ValueError,OSError):raise HTTPException(409,'页图读取或校验失败。请恢复资料包。') from None

def book_answer(lib,ctx,q,depth,last='',requested=''):
    hits,key=lib.related(q,ctx['key'],last,requested)
    ctx['materials']=hits
    # 将可能出现于回答的卷名、书名和书页候选同样视为本机信息。
    if key in ('choose','missing') or any(t['group'] in ('book','exam','comment') for t in hits):
        ctx['private']=True
    if not key:return None
    if key=='original' or (key in lib.rows and lib.rows[key]['group'] in ('section','zheng') and re.search('原书|原版|教材原题|原例题',q)):
        ctx.update(key='NONE',record='学习资料说明。',title='教材与自编例题的区别',note='目录和自编题不能替代原书。')
        ctx['rag']=dict(ctx['rag'],entries=[],key='NONE',reason='教材版本范围')
        return '资料范围','目前能按郑君里第三版的目录讲这一节并做自编题，未收录整本教材原文和原书全部例题。你可以看下方的同主题材料，或在“教材与题库”里导入有权使用的教材 PDF。'
    if key in ('missing','choose'):
        ctx.update(key='NONE',record='自由提问未计入练习。',title='请核对题号',note='题号、书名或题型要能唯一对应。')
        ctx['rag']=dict(ctx['rag'],entries=[],key='NONE',reason='按题号查找')
        if key=='missing':
            text='当前资料库没有找到相符的条目。可以输入“郑君里第 3 章”“奥本海姆第 7 章”或“P4.2”。'
            if not lib.personal and re.search('评注|教与写|教与学',q):text+='本机尚未加载这份评注。'
        else:
            text='找到了几处相关材料。请点选一个题号或补充页码。\n\n'+'\n'.join(t['title']+'　'+t['locator'] for t in hits)
        return '资料定位',text
    r=lib.rows[key]
    ctx.update(material_id=key,title=r['title'],note=r['locator'],private=r['group'] in ('exam','comment','book'))
    ctx['rag']=dict(ctx['rag'],entries=[],reason='本机原题与章节')
    ctx['key']='NONE'
    ctx['record']='按题号检索和查看讲解不计入成绩。'
    return ('一步提示' if depth=='hint' else LABELS[r['group']]),lib.explain(key,depth,q)

def public_lesson(lib,question,key,depth):
    """只从内置的公开原创小节选择材料。此路径不读取个人题卷、PDF、评注或录音。"""
    norm=kb.normalized(question)
    if route.material_group(norm) not in ('','section') or re.search('原书|原版|原题|原例题|录音|音频',norm):return ''
    name=locate(question) or route.primary(norm,key)
    s=lib.rows.get(name)
    if not s or s['group']!='section':return ''
    parts=[s['title'],s['locator'],s['goal'],s['idea']]
    if route.example_request(norm) or locate(question) or depth=='full':
        parts+=['自编例题　'+s['question'],s['hint'] if depth=='hint' else s['method']]
    return '\n'.join(parts)

def supplement(lib,ctx,answer,depth):
    """检索到可信主题的相关中文例题后，在本地明确标作举例，避免把相关题的数值当作用户答案。"""
    if depth=='hint' or not ctx.get('materials'):return answer
    hits=ctx['materials']
    if hits[0].get('primary'):
        r=lib.rows[hits[0]['id']]
        if r['group']=='section':
            text=answer+'\n\n郑君里学习主线　'+r['title']
            if depth=='full':
                text+='\n以下是一道自编题，使用题内给出的条件。\n'+r['question']+'\n'+r['method']
            return text
    if ctx['key']=='NONE' or depth=='full' and not ctx['key'].startswith(('LAB_','C1_','C2_','C3_','C4_','C5_','C6_','C7_')):
        for hit in hits:
            r=lib.rows[hit['id']]
            if (r['group'] not in ('zheng','opp','mit','lessonpage','translated') or (hit.get('cosine') or 0)<.55 or hit.get('common',0)<1):continue
            return answer+'\n\n延伸阅读 · '+r['title']+'\n'+r['body']+('\n'+r['method'] if depth=='full' and r['method'] else '')+'\n本段是相关材料，使用它自己的条件。'
    return answer

def accompany(lib,question,result,depth):
    anchor=result.get('rag',{}).get('key','')
    if locate(question) or re.search('卷积|采样|频谱|滤波|傅里叶|卷积|极点|系统函数|频率分辨率|加窗|时移|频域|时域|混叠',question):
        search=question if not anchor or anchor=='NONE' or locate(question) else kb.NOTES[anchor][0]+' '+question
        hits,_=lib.related(search,anchor)
        result['materials']=hits
        if kb.mode(question,depth)=='full' and hits and 'updated' not in result:
            r=lib.rows[hits[0]['id']]
            if r['group']=='section':
                result['text']+='\n\n郑君里学习主线 · '+r['title']+'（仅作理论对照）\n'+r['idea']
            elif r['group'] in ('mit','opp','zheng') and (hits[0].get('cosine') or 0)>=.54:
                result['text']+='\n\n拓展阅读 · '+r['title']+'（仅作理论对照）\n'+r['body'].split('自编例题')[0][:180]
    return result

