"""SIPL 中文课程与个人原页。只读固定资料包，禁止由浏览器指定磁盘路径。"""
from __future__ import annotations
import io, json, re, zipfile, threading, math
from pathlib import Path
from hashlib import sha256
from functools import lru_cache
from collections import Counter
import numpy as np
import knowledge as kb
import course_path as route

PUBLIC = kb.ROOT/'course'/'公开课程.sipl'
EXAM = PUBLIC.with_name('期末B卷.sipl')
COMMENT = PUBLIC.with_name('本机评注.sipl')
GROUPS={'section':'郑君里 · 逐节精讲','book':'我导入的教材','exam':'期末 B 卷','zheng':'郑君里 · 章与节','opp':'奥本海姆 · 章','translated':'MIT 中文习题','mit':'MIT 讲义','lessonpage':'讲义逐页中译','mitp':'MIT 习题册','mits':'MIT 解答册','comment':'教与写的记忆','mitpage':'MIT 原页索引'}
LABELS={'section':'主线讲解 · 自编题','book':'本机教材原页','exam':'B 卷复算','zheng':'章节例题','opp':'章节对照','translated':'中文题解','mit':'中文导读','lessonpage':'本页中文导读','mitp':'习题目录','mits':'解答目录','comment':'评注原页','mitpage':'原页定位'}
NUM='一二三四五六七八九十百〇零两0123456789'
def integer(s):
    if not s:return 0
    if s.isdecimal():return int(s)
    s=s.replace('两','二')
    n=0;d=0
    for a in s:
        if a in '十百':
            n+=(d or 1)*(10 if a=='十' else 100);d=0
        elif a in '一二三四五六七八九':d=d*10+NUM.index(a)+1
        elif a in '〇零':d*=10
        else:return 0
    return n+d

def locate(question):
    """结构化题号高于语义相似度。遇到越界题号也不代换成邻题。"""
    t=kb.normalized(question)
    direct=re.search(r'(?<![a-z])(?:p|s)(\d{1,3})[.．·-](\d{1,3})(?!\d)',t)
    if direct:return 'p%d.%d'%(int(direct[1]),int(direct[2]))
    n='(['+NUM+']{1,6})'
    exam=re.search(r'(选择|单选|填空|画图|绘图|作图|计算|解答|大题)(?:题)?(?:的)?(?:第)?'+n+r'(?:小)?题?',t)
    if exam and not t[exam.end():].startswith(('.', '秒', '分贝', 'hz','毫秒','的卷积','帧')) and (re.search('卷|期末|福大|福州大学|考试|考题|试题|真题|题|作图|画图|填空|单选|计算|选择',t)):
        key=exam[1];j=integer(exam[2])
        if '计算' in t and not re.search('题|期末|卷|福大|考试|真题|^[计]算'+n+'$',t):return None
        start,count=(0,10) if key in ('选择','单选') else (10,5) if key=='填空' else (15,2) if key in ('画图','作图','绘图') else (17,4)
        return f'b{start+j:02d}' if 1<=j<=count else 'missing'
    page=re.search('(?:第|p(?:df)?|页码)?'+n+'页',t)
    lecture=re.search('第?'+n+'讲',t)
    if lecture and page and not re.search('作业|习题册|解答册|试卷',t):
        return 'm%02dn_%d'%(integer(lecture[1]),integer(page[1]))
    if page and re.search('评注|记忆',t):
        val=integer(page[1])
        return 'c'+str(val+(23 if '书页' in t else 0))
    if re.search('期末|b卷|试卷|福大|福州大学',t):
        main=re.search('第?'+n+'题',t)
        if main:
            number=integer(main[1])
            if 1<=number<=10:return 'b%02d'%number if number>=6 else 'unspecified'+str(number)
            return 'missing'
    ch=re.search('第?'+n+'章',t)
    if ch:
        j=integer(ch[1])
        if re.search('奥本|奥氏|oppenheim',t):return f'o{j:02d}'
        if re.search('评注|教与写|教与学',t):
            return 'c'+str((78,85,97,116,124,143,158,169,191,202,214,235)[j-1]) if 1<=j<=12 else 'missing'
        part=re.search('第?'+n+'节',t[ch.end():])
        return f'z{j}.{integer(part[1])}' if part else f'z{j:02d}'
    lesson=re.search('第?'+n+'讲',t)
    if lesson:
        j=integer(lesson[1])
        prob=re.search(r'(?:习题|作业|第|练习)'+n+r'(?:小)?题',t)
        if prob:return 'p%d.%d'%(j,integer(prob[1]))
        return 'm%02d%s'%(j,'s' if re.search('解答|答案',t) else 'p' if re.search('作业|习题',t) else 'n')
    # 不把评分、音频时刻、采样率和门限中的小数当成书目编号。
    if not re.search(r'评注|奥本|mit|oppenheim|试卷|b卷|门限|交并比|正确率|分贝|分数|阈值',t):
        pair=re.search(r'(?<![a-z0-9.])([1-9]\d?)[.·](\d{1,2})(?![a-z0-9.%])',t)
        if pair:
            prefix=t[:pair.start()];suffix=t[pair.end():]
            directed=re.search(r'第$|郑君里|郑版|教材|章节|小节',prefix) or suffix.startswith('节')
            basic=(int(pair[1])<=12 and re.fullmatch(r'(请|请问|给我|讲解|讲讲|学习|打开|介绍|解释|完整讲解|详细讲解|只提示一步|[,，:：])*',prefix) and
                 (not suffix or re.match(r'[?？。！,，:：]|的|自测|讲解|例题|习题|怎么学|节|提示|原理|答案|题$',suffix)))
            if directed or basic:
                if re.match(r'秒|分贝|毫秒|米|伏|赫兹|帧|次|分数|是怎么算',suffix):return None
                return 'z%d.%d'%(int(pair[1]),int(pair[2]))
    return None

def digest(b):return sha256(b).hexdigest()
def stamp(row,**extra):
    return {k:row[k] for k in ('id','group','title','locator','page','end')}|extra

def read_pack(path):
    with zipfile.ZipFile(path) as z:
        def read(name,n):
            item=z.getinfo(name)
            if item.file_size>n:raise ValueError()
            return z.read(item)
        meta=json.loads(read('catalog.json',3_000_000))
        if (meta['schema'],meta['weight'],meta['tokenizer'])!=(1,kb.SIG,kb.TOK):raise ValueError()
        limit=99_000_000 if 'pdf' in meta else 25_000_000
        payload=read('records.json',limit)
        vectors=read('vectors.npy',max(32_000_000,limit))
        if digest(payload)!=meta['records'] or digest(vectors)!=meta['vectors']:raise ValueError()
        values=json.loads(payload)
        matrix=np.load(io.BytesIO(vectors),allow_pickle=False)
        if (matrix.dtype!=np.float32 or matrix.shape!=(len(values['index']),512)
            or not np.allclose(np.linalg.norm(matrix,axis=1),1,atol=1e-4)):raise ValueError()
        ids=set();docs=meta['documents']
        for code,d in docs.items():
            if not re.fullmatch('[a-z0-9-]+',code) or len(d['images'])!=d['pages']:raise ValueError()
        rows=values['rows']
        for row in rows:
            name=row['id']
            if not re.fullmatch('[a-z0-9_.-]+',name) or name in ids or row['group'] not in GROUPS:raise ValueError()
            ids.add(name)
            if row['doc'] and not 1<=row['page']<=row['end']<=docs[row['doc']]['pages']:raise ValueError()
            if row.get('solution_doc') and not 1<=row['solution_page']<=docs[row['solution_doc']]['pages']:raise ValueError()
        if any(i not in ids for r in rows for i in r['refs']):raise ValueError()
        if any(not 0<=i['row']<len(rows) for i in values['index']):raise ValueError()
        return rows,values['index'],matrix,docs

def grams(q):
    text=kb.normalized(q)
    words=re.findall(r'[a-z]{2,}|[0-9]+(?:\.\d+)?|[\u4e00-\u9fff]+',text)
    return {p for w in words for p in ([w] if w.isascii() or len(w)==1 else [w[i:i+2] for i in range(len(w)-1)]) if p not in ('如何','可以','什么','么是','怎么','请问','为什么','这个','解释','以用','题目','详细','讲解','一个','说明')}

class Shelf:
    def __init__(self,personal=None,public=PUBLIC,exam=EXAM,comment=COMMENT):
        self.rows={};self.docs={};self.files={};self.notes=[]
        blocks=[];self.ids=[];self.pieces=[]
        packs=[('公开课程',public),('期末 B 卷',exam)]
        if comment and comment.is_file():packs.append(('本机评注',comment))
        packs.append(('个人课程',personal))
        if personal and (personal.parent/'books').is_dir():
            for pack in sorted((personal.parent/'books').glob('*/*.sipl')):
                if not re.fullmatch('[0-9a-f]{16}',pack.parent.name) or not re.fullmatch('[0-9a-f]{12}.sipl',pack.name):continue
                if pack.is_symlink() or pack.parent.is_symlink():continue
                packs.append(('本机教材',pack))
        for label,path in packs:
            if path is None or label=='个人课程' and not path.is_file():continue
            try:
                rows,parts,vectors,docs=read_pack(path)
                if label=='期末 B 卷' and (set(docs)!={'fzu2021'} or len(rows)!=21 or any(r['group']!='exam' for r in rows)):raise ValueError()
                if label=='本机评注' and (set(docs)!={'zhengnotes'} or len(rows)!=321 or any(r['group']!='comment' for r in rows)):raise ValueError()
                if label=='个人课程' and self.docs.keys() & docs.keys():
                    # 旧个人资料包可能同时收录了随新版提供的试卷。只拼接未载入的文档和对应向量。
                    docs={k:d for k,d in docs.items() if k not in self.docs}
                    if not docs:continue
                    keep={i:row for i,row in enumerate(rows) if row['doc'] in docs}
                    positions={i:j for j,i in enumerate(keep)}
                    select=[j for j,part in enumerate(parts) if part['row'] in keep]
                    rows=list(keep.values())
                    vectors=vectors[select]
                    parts=[dict(parts[j],row=positions[parts[j]['row']]) for j in select]
                if label=='本机教材':
                    allowed='u'+path.parent.name
                    if list(docs)!=[allowed] or any(r['group']!='book' or r['doc']!=allowed for r in rows):raise ValueError()
                if set(self.docs)&docs.keys() or any(r['id'] in self.rows for r in rows):raise ValueError()
                self.docs.update(docs)
                self.files.update({k:path for k in docs})
                self.rows.update({r['id']:r for r in rows})
                blocks.append(vectors)
                self.ids.extend(rows[item['row']]['id'] for item in parts)
                self.pieces.extend(item['text'] for item in parts)
            except Exception:
                self.notes.append(label+'未能通过检查，相关内容不可用。请恢复原资料包并重新启动。')
        for r in self.rows.values():
            loc=r.get('paired_page')
            if loc and 'c'+str(loc) in self.rows:
                r.update(refs=r['refs']+['c'+str(loc)],doc='zhengnotes',page=loc,end=loc)
                r['note']+='\n关联原页是第二版《评注》的'+('相关主题页。' if r.get('paired_kind')=='topic' else '本章起始页。')+'不等于第三版教材原页。'
        self.matrix=np.vstack(blocks) if blocks else np.zeros((0,512),np.float32)
        self.words=[kb.normalized(t) for t in self.pieces]
        self.heads={k:kb.normalized(v['title']+v['topic']) for k,v in self.rows.items()}
        self.counts=Counter(r['group'] for r in self.rows.values())
        self.pages=sum(d['pages'] for d in self.docs.values())
        self.personal='zhengnotes' in self.docs
        self.has_exam='fzu2021' in self.docs
    def status(self):
        return dict(groups=[dict(id=k,label=v,count=self.counts[k]) for k,v in GROUPS.items() if self.counts[k]],
               pages=self.pages,documents=len(self.docs),items=len(self.rows),passages=len(self.ids),
               personal=self.personal,has_exam=self.has_exam,notes=self.notes,
               outline=[dict(id=r['id'],title=r['title'].split(' · ')[-1],volume='上册' if int(r['id'][1:])<=6 else '下册',
                       sections=[dict(id=ref,title=self.rows[ref]['title']) for ref in r['refs'] if self.rows[ref]['group']=='section'])
                       for r in self.rows.values() if r['group']=='zheng'],
               books=[dict(id=k+'.1',name=d['title'],pages=d['pages']) for k,d in self.docs.items() if k.startswith('u')])
    def card(self,key):
        r=self.rows[key]
        data=dict(r)
        for prop in ('doc','solution_doc'):
            if r.get(prop):
                doc=self.docs[r[prop]]
                data[prop+'_info']={k:doc[k] for k in ('title','pages','origin','source')}
        data['refs']=[stamp(self.rows[k]) for k in r['refs']]
        # 分页导读只附在其所属讲义，原题及原解按起页回链中文题意。
        info={}
        for prop in ('doc','solution_doc'):
            doc=r.get(prop,'')
            if not doc.startswith('mit'):continue
            entries={}
            for item in self.rows.values():
                if item['group'] not in ('translated','lessonpage'):continue
                if item['doc']==doc:rng=range(item['page'],item['end']+1)
                elif item.get('solution_doc')==doc:rng=[item['solution_page']]
                else:continue
                for no in rng:
                    entry=stamp(item)
                    if item['group']=='lessonpage':
                        entry.update(intro=item['body'],example=item['method'])
                    entries.setdefault(no,[]).append(entry)
            info[doc]=entries
        if info:data['reading']=info
        return data
    def image(self,doc,page):
        if doc not in self.docs or page<1 or page>self.docs[doc]['pages']:raise KeyError()
        if doc.startswith('u'):
            path=self.files[doc].with_suffix('.pages')/f'{page:04d}.jpg'
            if path.is_symlink() or path.stat().st_size>7_000_000:raise ValueError()
            b=path.read_bytes()
            if digest(b)!=self.docs[doc]['images'][page-1] or not b.startswith(b'\xff\xd8'):raise ValueError()
            return b
        with zipfile.ZipFile(self.files[doc]) as z:
            info=z.getinfo(f'pages/{doc}/{page:04d}.jpg')
            if info.file_size>6_000_000:raise ValueError()
            b=z.read(info)
            if digest(b)!=self.docs[doc]['images'][page-1] or not b.startswith(b'\xff\xd8'):raise ValueError()
            return b
    def locator(self,q):
        text=kb.normalized(q)
        pg=re.search('第?(['+NUM+']{1,5})页',text)
        if pg:
            for k,d in self.docs.items():
                if k.startswith('u') and kb.normalized(d['title']) in text:return k+'.'+str(integer(pg[1]))
        return locate(q)
    def _match(self,q,group='',limit=16,offset=0):
        norm=kb.normalized(q)
        if not norm:
            cards=[stamp(r) for r in self.rows.values() if (r['group']==group if group else r['quick'])]
            return {'results':cards[offset:offset+limit],'total':len(cards),'mode':'目录'}
        loc=self.locator(q)
        if loc is None and norm in self.rows:loc=norm
        if loc and loc.startswith('unspecified'):
            n=int(loc[-1])
            cards=[stamp(v,exact=True) for v in self.rows.values() if v['group']=='exam' and ('第 %d 题'%n) in v['title']]
            return dict(results=cards,total=len(cards),mode='有多种题型，请指定题型')
        if loc:
            exact=[stamp(self.rows[loc],exact=True)] if loc in self.rows else []
            return dict(results=exact,total=len(exact),mode='按题号与页码定位' if exact else '未收录此编号，请核对书目、章或题号。')
        terms=grams(norm)
        named=route.material_group(norm)
        pin=route.primary(norm) if not named or named=='section' else ''
        try:
            vec=kb.encode(q,True)
            if not np.isfinite(vec).all():raise ValueError()
            # 每个分块只比较一次，按原页或完整题号合并，不让长页反复占位。
            sims=np.einsum('ij,j->i',self.matrix,vec)
            mode='中文语义与关键词'
        except Exception:
            sims=None;mode='向量模型不可用，仅用关键词'
        best={}
        for j,k in enumerate(self.ids):
            r=self.rows[k];g=r['group']
            if group and group!=g:continue
            text=self.words[j];head=self.heads[k]
            if len(norm)==1 and norm not in text and norm not in head:continue
            hits=sum(v in text for v in terms)
            names=sum(v in head for v in terms)
            sim=float(sims[j]) if sims is not None else 0
            found=norm in text or norm in head
            if not found and not hits and sim<.53:continue
            if not found and sim<.40 and hits<max(1,math.ceil(len(terms)*.35)):continue
            rank=sim+min(.15,.04*hits)+min(.14,.05*names)+.22*(norm in head)+.12*found
            if not group:
                if g in ('mitpage','mits','mitp'):rank-=.23
                if named and g==named:rank+=.36
                if not named or named=='section':
                    if g=='section':rank+=.13
                    if g=='zheng':rank+=.05
                if g in ('mit','lessonpage','translated'):rank+=.02
            if k==pin:rank+=.5
            if k not in best or best[k][0]<rank:best[k]=(rank,sim,j,hits)
        hits=[]
        for k,(rank,sim,i,found) in sorted(best.items(),key=lambda v:-v[1][0]):
            r=self.rows[k]
            preview=(r['note'] if r['group']=='mitpage' else r['body'] if r['group']!='comment' else self.pieces[i])[:96]
            hits.append(stamp(r,cosine=round(sim,4) if sims is not None else None,preview=preview,common=found))
        return {'results':hits[offset:offset+limit],'total':len(hits),'mode':mode}
    def search(self,q='',group='',limit=16,offset=0):
        return self._match(q.strip(),group,limit,offset)
    def related(self,q,key='',last='',requested=''):
        if not self.rows:return [],None
        loc=self.locator(q)
        norm=kb.normalized(q)
        if requested:
            loc=requested
        elif not loc and last in self.rows:
            previous=self.rows[last]
            if previous['group']=='section' and re.search('下一节|上一节|前一节|下一小节|上一小节',norm):
                loc=previous['next' if '下' in norm else 'prev'] or 'missing'
            elif re.match(r'^(?:那|这题|这节|这个|本节|本题|它|继续|换个|下一步|再讲|为什么[?？]?$|只给|只提示|完整|详细|解答|答案|提示|怎么做|具体|自检|自测|推导|变式|看答案|检查)',norm) and not route.material_group(norm) and route.primary(norm) in ('',last):
                loc=last
        if loc:
            if loc.startswith('unspecified'):
                options=self.search(q,'exam')['results']
                return options,'choose' if options else 'missing'
            if loc not in self.rows:return [],'missing'
            return [stamp(self.rows[loc],exact=True)],loc
        group=route.material_group(norm)
        topic=route.primary(norm,key)
        if topic in self.rows and group in ('','section'):
            # 明确章节或要一道例题时直接讲这节。一般概念先答所问，再附对应节。
            if group=='section' or route.example_request(norm) or key=='NONE' and route.primary(norm):
                if re.search('原书|原版|教材原题|原例题',norm):return [stamp(self.rows[topic])],'original'
                return [stamp(self.rows[topic],exact=True)],topic
        if not group and route.example_request(norm) and not topic:group='section'
        if not group and key in ('LAB_GATE','LAB_IOU','LAB_COUNT','LAB_SCORE','LAB_SCREEN','LAB_EMPTY','LAB_HANDOFF','LAB_REASON','LAB_FILES','RAG','TOOLS','VOICE','VOICE_LINE','ENHANCE','SOUND','LEVEL','GRADE','RECORDS','START'):
            return [],None
        if not group and key.startswith('C') and key[1:2].isdigit():return [],None
        if not group and key in ('ZCR','FORMANT','MEL','LECTURE','IDENTITY','SNR'):return [],None
        hits=self._match(q,group,12)['results']
        hits=[t for t in hits if t['group']!='mitpage' and (t.get('exact') or (t.get('cosine') or 0)>=.54 and t.get('common') or t.get('common',0)>=2 and (t.get('cosine') is None or t['cosine']>=.43))]
        if group=='section' and 'z01' in self.rows and norm in ('郑君里','郑君里信号与系统','郑君里教材','郑版'):
            return [stamp(self.rows['z01'])],'z01'
        if group and not hits:return [],'missing'
        if group and hits:
            if group=='section' and re.search('原书|原版|教材原题|原例题',norm):return hits[:3],'original'
            return hits[:3],hits[0]['id'] if len(hits)==1 or route.example_request(norm) else 'choose'
        extra=kb.primer.SUGGEST.get(key,()) or {
            'CONV':('m04n','o02'),'DELAY':('m02n',),'FFT':('z09',),'SPECTRUM':('m08n',),
            'LAPLACE':('m20n',),'Z':('m22n',),'SAMPLE_ALIAS':('m16n','o07'),'FT_TIME':('m09n',),
            'FT_SCALE':('m09n',),'FT_FREQ':('m13n',),'LTI':('m03n',),'CAUSAL':('m03n',),
            'ZERO':('m21n','m22n'),'NOTCH':('m12n',),'SERIES':('m07n','m10n'),'SIGNAL':('m01n',)}.get(key,())
        if topic in self.rows:
            parent='z%02d'%self.rows[topic]['chapter']
            pinned=[stamp(self.rows[topic],primary=True),stamp(self.rows[parent])]
            candidates=[t for t in hits if t['id'] not in (topic,parent) and t['group'] not in ('mits','mitp')]
            hits=pinned+([stamp(self.rows[t]) for t in extra if t in self.rows and t not in (topic,parent)][:1] or candidates)
        return hits[:3],None
    def explain(self,key,depth='auto',question=''):
        row=self.rows[key]
        if row['group']=='section':
            heading='郑君里《信号与系统》· '+row['title']+'\n按第三版目录编写，以下为原创讲解和练习。'
            if depth!='hint':
                lead={
                    'z9.6':('FFT 为什么能算得更快','FFT 和直接计算 DFT 得到同一组结果。基二 FFT 把长序列拆成更短的两组，重复利用共同的乘积。对 N 为 2 的幂，运算量从 N² 量级降到 N log₂ N 量级。'),
                    'z8.3':('同一个 z 变换表达式','可以。双边 z 变换需要同时给出代数式和收敛域。例如 1/(1−0.5z⁻¹) 在 |z|>0.5 时对应 (0.5)ⁿu[n]，在 |z|<0.5 时对应 −(0.5)ⁿu[−n−1]。两者的非零部分分别在时间轴右侧和左侧。'),
                    'z1.3':('时间翻转和延迟','先看括号。以 y(t)=x(2−t) 为例，先翻转成 x(−t)，再整体向右移 2 秒。若先右移 2 秒再翻转，会得到 x(−t−2)，一般不同。'),
                    'z2.7':('卷积积分的上下限','把两个非零区间都写成积分变量 τ 的范围，取交集。下限取两个左端点中较大的，上限取两个右端点中较小的。对普通函数，如果两段没有重叠长度，积分就为零。'),
                    'z4.11':('怎么从极点判断','先确认系统是否因果。对因果、真有理的连续时间系统，将公共因子约去后，所有极点都在左半平面才满足有界输入有界输出稳定。若未说明因果性，需看收敛域是否包含整个虚轴。')
                }.get(key)
                if lead and question.startswith(lead[0]):heading=lead[1]+'\n\n'+heading
            if re.search('自测|变式',question) or question.strip('。！？?！ ') in ('答案','看答案','自检') and re.search('答案',question):
                return heading+'\n\n变式自测　'+row['check']+('\n\n答案与检查　'+row['answer'] if (depth=='full' or re.search('答案|怎么做|解法',question)) and depth!='hint' else '\n\n先试着写出你的判断。想核对时问“自测答案”。')
            if depth=='hint':
                return heading+'\n\n自编例题　'+row['question']+'\n\n第一步　'+row['hint']
            return heading+'\n\n'+row['body']+'\n\n解法与检查\n'+row['method']+'\n\n变式自测　'+row['check']+('\n答案与检查　'+row['answer'] if depth=='full' else '')
        body=row['body'] if row['group']!='mitpage' else row['note']
        if row['group'] in ('comment','book'):
            return row['locator']+'。请点下方出处核对原页。\n\n'+('先核对这页的标题和你要用的条件。' if depth=='hint' else '以下为扫描识别文字，公式和上下标以原图为准。\n'+body[:850])
        if depth=='hint':
            if row['group']=='lessonpage':return row['body']
            return row['hint'] or '先看题目或本节标题，分清已知条件和最后要求的量。试着写出第一条关系式。'
        return '\n\n'.join(t for t in [body,('复核结论　'+row['verdict']) if row['verdict'] else '',row['method'],row['locator']+'。可在下方查看原页与完整出处。'] if t)

class LazyShelf:
    def __init__(self,dir=None):
        self.personal=Path(dir)/'个人课程.sipl' if dir else None
        self.lock=threading.Lock()
        self.current=None
    def reload(self):
        updated=Shelf(self.personal)
        with self.lock:self.current=updated
    def get(self):
        with self.lock:
            if self.current is None:self.current=Shelf(self.personal)
            return self.current

