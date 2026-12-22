"""问答页的本地引导。看讲解与真实练习记录分离。"""
from __future__ import annotations
import re,unicodedata
import knowledge as kb
from course import clean, TITLES

def evidence(card):
    # 描述可观察行为。只看示范不算提交作答，单次表现不能推出熟练。
    stats=card.get('evidence',{})
    n=stats.get('answered',0);own=stats.get('independent',0);guesses=stats.get('guessed',0)
    tried=stats.get('guided',0);runs=stats.get('streak',0)
    if not n:
        return ('尚未取得可评价的解题步骤。','需要一次独立作答。','尚无独立作答序列。')
    thought=('有 %d 次独立答对并给出了匹配的理由。'%own if own else '还缺一次无需提示、写清理由的正确作答。')
    method=f'独立写出理由 {own} 次，猜对 {guesses} 次，提示后答对 {tried} 次。'
    if stats.get('last') in ('conflict','check'):method+='最近一次仍有需要核对的地方。'
    elif len(stats.get('skills',[]))>=2:method+='已在不同练习步骤中给出依据，换题时仍需检查迁移。'
    else:method+='下一步用换过条件的题检验。'
    fluent=f'近期连续独立答对并给理由 {runs} 次。'
    if runs<3:fluent+='证据有限，暂不判断熟练。'
    else:fluent+='只说明这组练习的表现，未测限时速度和长期保持。'
    return thought,method,fluent

def record(card,e,status):
    if status=='shown':return
    stats=card.setdefault('evidence',{})
    def add(name):stats[name]=stats.get(name,0)+1
    add('answered');stats['last']=status
    for kind,label in [('reason','independent'),('guess','guessed'),('guided','guided')]:
        if status==kind:add(label)
    if status=='reason':
        stats['streak']=stats.get('streak',0)+1
        skills=stats.setdefault('skills',[])
        if e.skill not in skills:skills.append(e.skill)
    else:stats['streak']=0

def progress(q,m,practice=None):
    q=kb.normalized(q).strip('!。?')
    if q not in ('下课','保存进度','继续','接着上课','继续上课','继续学习','继续练习','我的进度','我学到哪里了','看看学习卡','我的学习卡','学习卡'):return
    state=m.snapshot()
    recent=state['topic']
    if recent not in state['cards']:recent='DELAY'
    c=state['cards'][recent]
    rows=[f'教学偏好　{state["preferences"]}']
    if q in ('继续','接着上课','继续上课','继续学习','继续练习'):
        rows=[]
    exercises=practice() if practice else []
    if exercises:
        main=sum(bool(r['tries']) for r in exercises)
        variants=sum(bool(r['probe']) for r in exercises)
        again=[r for r in exercises if r['revisit']]
        rows.append(f'本机练习室　已做 {main} 道原题，另做过 {variants} 道自编变式。')
        first=(again or exercises)[0]
        description=first['label'] if first['tries'] else '还没提交原题'
        if first['step']:description+=f'，从第 {first["step"]} 步「{first["review"]}」开始核对'
        if first['probe_retry']:
            description+='。本轮变式还需重做'
        elif first['probe']:
            description+='。变式'+{'right':'已选对','wrong':'待订正','guess':'猜对，待验证','fix':'订正后选对'}[first['probe']]
        rows.append(('建议先复习' if again else '最近练习')+f'　{first["title"]}（{first["section"]}）。{description}。')
        if first['status'] in ('pending','matched','missed'):
            rows.append('计算和证明题请对照推导逐步自核。自核结果不代表自动判分。')
        elif first['guessed']:
            rows.append('这道题曾标记为猜测。回练时先说明用到哪条性质，再试着独立算一遍。')
        if c['last'] and c.get('updated','')>exercises[0]['updated']:
            rows.append('上次自编练习　'+TITLES[recent]+' · '+c['last'][-1]['label']+'。')
        return recent,'\n\n'.join(rows),first['id']
    if c['last']:
        label=c['last'][-1]
        rows.append(f"最近练习　{TITLES[recent]} · {label['skill']}。{label['label']}。")
        rows.extend(f'{heading}　{text}' for heading,text in zip(('思路','方法掌握情况','熟练度'),evidence(c)))
    else:rows.append('当前知识点还没有练习记录。可以先从录音延迟入手。')
    if q in ('保存进度','下课','我的学习卡','看看学习卡','学习卡','我的进度','我学到哪里了'):
        rows.append('以上来自本机学习卡。练习室在你提交后更新，自由问答不会计入学情。')
    rows.append('下次从这一步开始\n'+c['exercise']['question'])
    return recent,'\n\n'.join(rows)

def free_step(q,prior,last):
    if last not in ('START','DELAY') or not prior:return None
    if re.search('第 2 秒拍手.*延迟 3 秒|第 2 秒拍手.*推迟 3 秒',prior):
        expected=5;why='起点在第 2 秒，推迟 3 秒就是沿时间轴往后移 3 秒，所以是 2+3=5 秒。反过来，5−3=2 秒，能回到原来的拍手位置。'
        ask='换一个数。第 1 秒拍手，设备延迟 5 秒，第几秒听到？'
    elif '第 1 秒拍手，设备延迟 5 秒' in prior:
        expected=6;why='第 1 秒开始再等 5 秒，所以是第 6 秒。用 6−5 也能找到原来的时刻。'
        ask='现在倒过来。第 8 秒听到声音，设备延迟 2 秒，原声在第几秒出现？'
    elif '第 8 秒听到声音，设备延迟 2 秒' in prior:
        expected=6;why='已知播放时刻，倒推输入要减去延迟。8−2=6，正向代回 6+2=8。'
        ask='把录音延迟 a 秒，写输出 y(t) 时，输入的自变量该用 t−a 还是 t+a？'
    elif '输入的自变量该用 t−a 还是 t+a' in prior:
        t=kb.normalized(q)
        if ('t-a' in t)==('t+a' in t):return
        return ('答对了。' if 't-a' in t else '先核对设备在播放哪一刻的原声。')+'当前时刻 t 播放的是 a 秒前的信号，所以 y(t)=x(t−a)。在 t=8、a=2 时，输入时刻是 6。\n\n试着在练习室独立解一次，那里会保存你的作答依据。'
    else:return
    t=clean(q)
    if re.fullmatch(r'(?:不会|我不会|不知道|我不知道|没思路|我不懂|提示一下|怎么做)[。?？!]*',t):
        return '先在纸上画一条向右的时间轴。已知的是输入时刻还是输出时刻？'
    if not re.fullmatch(r'[我想蒙的猜应该是也许可能觉得答案第在到秒钟听到播放时刻后出声了呀吧吗大概约正好对不知道怎么算因为所以延迟推迟和加等于减去往前移动,，!！。?？:+*=0-9().-]+',t):return
    nums=re.findall(r'(?<![\d.])-?\d+(?:\.\d+)?',re.split('因为|理由|,|。',t)[0])
    if not nums:return
    if len(nums)>1 and '=' not in t and '所以' not in t:return '请先给出你认为的一个时刻，再写依据。'
    value=float(nums[-1])
    if value!=expected:
        return ('你给出了一个具体时刻。把它代回检查一下，'+
        ('假如原声是第 '+str(value)+' 秒，再推迟 2 秒会得到第 8 秒吗？' if '倒过来' in prior and '第 8 秒听到声音' in prior else '推迟播放时，声音会出现在原声的左边还是右边？'))
    intro='答对了！'
    if '猜' in t or '蒙' in t:intro+='你愿意说明自己是猜的，这样就能把答案和方法分开检验。'
    return intro+why+'\n\n'+ask

