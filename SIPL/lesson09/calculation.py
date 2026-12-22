"""Small exact exercise routes. Only recognized finite forms are computed.
When a formula cannot be read, do not use numbers from a retrieved example.
"""
from __future__ import annotations
from fractions import Fraction
import math
import re
import unicodedata
from lesson09 import continuous, discrete, verify

def _result(section,title,text):
    return dict(section=section,title=title,text=text)

def _clean(q):
    t=q.lower().replace('²','^2').replace('⁻','-')
    return re.sub(r'\s+','',unicodedata.normalize('NFKC',t)).replace('−','-').replace('×','*').replace('·','*').replace('π','pi').replace('δ','delta')

def _exp(t,hint):
    # Only one causal exponential, no unparsed offset, scale, delay or second term.
    if not re.search(r'傅[里立]叶|拉[普氏]|拉氏|频谱|fourier|laplace|求能量|信号能量',t):
        return
    m=re.fullmatch(r'(?:已知|给定|求|计算|信号|连续时间信号|下列|的|请|求出|求信号|,|:|x\(t\)=)*'
        r'e\^(?:\(([+-]?\d{0,4}(?:\.\d{1,4})?)\*?t\)|\{([+-]?\d{0,4}(?:\.\d{1,4})?)\*?t\}|([+-]?\d{0,4}(?:\.\d{1,4})?)\*?t)\*?u\(t\)'
        r'((?:的|计算|求|请|求出|频谱|信号|能量|和|以及|与|及其|及|收敛域|拉普拉斯变换|拉氏变换|傅[里立]叶变换|fourier变换|laplace变换|完整讲解|只提示一步|[,.。?、!])+)',t)
    if not m:return
    s=next(x for x in m.groups()[:3] if x is not None)
    if s in ('','-','+'):s+='1'
    try:a=Fraction(s)
    except (ValueError,ZeroDivisionError):return
    if '能量' in t and '变换' not in t and '频谱' not in t:
        which='6.7'
    elif re.search('拉普拉斯|拉氏|laplace|收敛域',t):
        which='4.2'
    else:which='3.5'
    title='单边指数信号的变换与能量'
    if hint:
        return _result(which,title,'先看 u(t) 的作用。它把 t<0 的部分置零，所以积分区间从 0 开始。把指数合在一起，再看 t 趋向正无穷时能否衰减。')
    def term(v):
        b=str(abs(a))
        return v+('+'+b if a<0 else '−'+b if a>0 else '')
    parts=['u(t) 是单位阶跃。它让 t<0 时的信号为零，所以只需从 0 积分到正无穷。']
    if which=='4.2':
        parts.append(f'拉普拉斯变换\n合并指数，X(s)=∫₀^∞ exp[−({term("s")})t]dt。要求 Re(s)>{a}，上限处的指数才趋于零。于是 X(s)=1/({term("s")})，收敛域为 Re(s)>{a}。')
    if re.search(r'傅[里立]叶|频谱|fourier',t):
        if a<0:
            parts.append(f'傅里叶变换\n以角频率 ω 为自变量，正变换用负指数，j²=−1。把原信号乘 e^(−jωt)，得到 X(jω)=∫₀^∞ exp[−({term("jω")})t]dt=1/({term("jω")})。\n\n自检　令 ω=0，X(0)={-1/a}，正好等于原信号的面积。用赫兹 f 表示时，把 ω 换成 2πf。')
        else:
            parts.append('普通傅里叶积分不收敛，不能直接令 s=jω。'+('当指数系数为 0 时，信号就是 u(t)，需要用广义函数解释其变换。' if not a else '信号向右指数增长。'))
    if '能量' in t:
        parts.append(f'能量\n对幅值平方积分，E=∫₀^∞ exp[({2*a})t]dt'+(f'={-1/(2*a)}。' if a<0 else '，积分发散，能量无穷大。'))
    return _result(which,title,'\n\n'.join(parts))

def _tone(t,hint):
    if not re.search(r'周期|频率|频率是多少|角频率|多少赫兹',t):return
    m=re.fullmatch(r'(?:求|已知|请|给定|判断|信号|计算|:|,)*(?:x(\(t\)|\[n\]|\(n\))=)?(cos|sin)\('
       r'(\d{0,5}(?:\.\d{1,5})?)\*?(pi)?(?:/(\d{1,5}))?\*?([tn])(?:/(\d{1,5}))?\)'
       r'((?:,|。|\?|!|\.|是|求|多少|的|有|无|吗|是否|为|问|与|和|及|判断|信号|计算|基本|最小|正|角|频率|周期|性|多少赫兹|、)+)',t)
    if not m:return
    arg,fun,coef,pi,d1,k,d2,_=m.groups()
    if (d1 and d2) or (arg and arg[1]!=k):return
    d=int(d1 or d2 or 1)
    if not d:return
    a=Fraction(coef or '1')/d
    title='单个正弦或余弦的周期'
    if k=='t':
        if hint:return _result('1.2',title,'先找 t 前面的系数，它就是角频率。经过一个周期，相位应增加 2π。')
        if not a:return _result('1.2',title,'角频率为 0，信号恒定，任意正数都是周期，因此没有最小正周期。')
        omega=float(a)*(math.pi if pi else 1)
        f=omega/(2*math.pi)
        return _result('1.2',title,
            f'按 t 的单位为秒计算，角频率 ω₀={a}'+('π' if pi else '')+' rad/s。'
            +f'\n\n每转一周相位增加 2π，所以 f₀=ω₀/(2π)={str(a/2) if pi else "约 "+format(f,".9g")} Hz。'
            +f'\n最小正周期 T₀=1/f₀={str(2/a) if pi else "约 "+format(1/f,".9g")} 秒。'
            +'\n\n自检　把 t 换成 t+T₀，角度恰好多 2π，函数值不变。')
    if hint:return _result('7.2',title,'先用 n 的系数除以 2π，检查能否写成最简分数。离散序列的周期必须是正整数。')
    if '赫兹' in t:return _result('7.2',title,'离散序列的角频率单位是弧度/样点。要换算成赫兹，还需给出采样率，并约定取哪个频段。')
    if a and not pi:
        return _result('7.2',title,f'ω₀={a} 弧度/样点。ω₀/(2π) 是非零有理数除以 2π，结果是无理数。不存在正整数 N 使 ω₀N 为 2π 的整数倍，所以序列不具周期性。')
    cycles=a/2
    period=cycles.denominator
    if fun=='sin' and a.denominator==1:
        return _result('7.2',title,'对每个整数 n，正弦的相位都是 π 的整数倍，序列恒为 0。最小正整数周期为 1。')
    return _result('7.2',title,
        f'ω₀={a}π 弧度/样点。令相位增加 2π 的整数倍，要求 ω₀N=2πm，N 和 m 都是整数。'
        +f'\n\n化简得 ω₀/(2π)={cycles}，最小正整数周期为 {period} 个样点。'
        +f'\n\n自检　向后移动 {period} 个样点，相位增加 {cycles.numerator} 个整周。')

def _pulses(t,hint):
    if not re.search('卷积|输出|y\\(t\\)',t):return
    m=re.fullmatch(r'(?:已知|求|线性|卷积|连续时间|信号|输入|冲激响应|,|:)*x\(t\)=u\(t\)-u\(t-(\d{1,4})\)'
                     r'(?:[,、;。]|和|与|系统|冲激响应|为)*h\(t\)=u\(t\)-u\(t-(\d{1,4})\)'
                     r'(?:,|。|\?|!|求|卷积|的|它们|两者|零状态|输出|响应|计算|y\(t\)|x\(t\)\*h\(t\)|完整讲解)+',t)
    if not m:return
    a,b=map(int,m.groups())
    if not a or not b:return
    if hint:return _result('2.7','矩形脉冲的卷积',f'先把积分变量记为 τ。x(τ) 只在 0 到 {a} 之间有值。把 h(t−τ) 的条件 0≤t−τ<{b} 改写成关于 τ 的不等式。')
    lo,hi=sorted([a,b])
    rows=[f'0≤t<{lo} 时，y(t)=t。']
    if lo!=hi:rows.append(f'{lo}≤t<{hi} 时，y(t)={lo}。')
    rows.extend([f'{hi}≤t<{a+b} 时，y(t)={a+b}−t。','其余时刻为 0。'])
    return _result('2.7','矩形脉冲的卷积',
          f'两段单位高度的矩形相卷积，结果是{"三角形" if a==b else "梯形"}，峰值为 {lo}。'
          +f'\n\n推导\n固定 t，x(τ) 的范围是 [0,{a})，h(t−τ) 的范围是 (t−{b},t]。端点的取法不改变积分。两者同时为 1 的区间长度就是卷积值。'
          +f'\ny(t)=max(0, min({a},t)−max(0,t−{b}))。'
          +'\n\n分段结果\n'+'\n'.join(rows)+f'\n\n自检　面积为 {lo}×{hi}={a*b}，等于两个原信号面积的乘积。')

def problem(q,depth='auto',prior=''):
    if not q or len(q)>2000:return
    t=_clean(q)
    hint=depth=='hint'
    if re.search('试卷|福大|期末卷|b卷|原题|原书|程序源码|评注|习题册|第.{1,5}页|本节例题|教材例题',t):return
    if prior and re.fullmatch(r'(?:继续|继续讲|完整讲解|完整解法|答案|怎么做|给出答案|再详细一点|为什么)[?。!]*',t):
        head=prior.split('\n',1)[0]
        if _clean(head)!=t and head:
            return problem(head,depth)
    data=continuous.solve(q,depth)
    if data:return data
    for solver in (_exp,_tone,_pulses):
        result=solver(t,hint)
        if result:return result
    if not re.search(r'[xyh]\(t\)=|e\^|h\(s\)=',t):
        data=discrete.solve(q,depth)
        if data:return data
    arrays=re.search(r'(?:[xh](?:\[n\])?)(?:=|为|是)[\[{]',t)
    if arrays and re.search(r'卷积|y\[|输出|\bconv\b|第.{1,3}拍',t):
        if not verify.pair(verify.norm(q)):
            return _result('7.6','线性卷积需要两组数','要算线性卷积，请把输入序列 x 和冲激响应 h 都写出来，例如 x=[1,2]，h=[3,-1]。本机逐项展开每组最多 14 个实数。')
        if hint:
            return _result('7.6','线性卷积第一步','先确认两个序列的第一个数是否都对应 n=0。再列出所有下标和为 n 的数对，写出 y[n]=Σₖ x[k]h[n−k]。')
    if re.search(r'(?:[xyhfg]\([tsnz]\)|[xyh]\[[nk]\])(?:=|为|是)|(?:求|算出|计算)(?:.*(?:sin|cos|exp|u|delta)\(|e\^)',t) or arrays:
        if verify.pitch(q) or (not hint and verify.solve(q)):return
        if re.search(r'(?:源码|课件|示例里|老师的代码|分帧|门限|采样点|第.+题)',t):return
        section='4.6' if 'h(s)' in t else '8.8' if 'h(z)' in t else '7.6' if arrays else '3.4' if '傅' in t else '1.7' if '线性' in t else '1.2'
        suggestion={'4.6':'写出 H(s) 的完整分子、分母，并说明是否因果或给出收敛域。','7.6':'把数组写为 x=[1,2] 和 h=[3,-1] 这样的格式，说明求哪种卷积或变换。','3.4':'请明确时间范围和变换约定。','1.7':'线性要检查叠加性，时不变要比较“先移位再经过系统”和“先经过系统再移位”。'}.get(section,'请写明完整表达式、已知条件和要求的量。')
        return dict(section=section,title='这道题还没有本机验算结果',unresolved=True,
                text='本机暂时无法可靠解析这组条件。'+suggestion+'下方章节可供查阅，里面的例题数值不代表本题结果。'+('' if hint else '\n\n要保留原题，可以点“带回题目”，再选择在线提问。'))
