"""可重复核对的离散卷积。只在下标与数列的含义清楚时运行。"""
from decimal import Decimal
import re, unicodedata

def norm(s):
    return unicodedata.normalize("NFKC",s).lower().replace("−","-").replace("，",",")
def pair(text):
    seq=[]
    for name in ("x","h"):
        m=re.search(r"(?<![a-z])"+name+r"(?:\[n\])?\s*(?:=|为|是)\s*[\[{]([^\]}]+)[\]}]",text)
        if not m:return
        numbers=re.split(r'\s*,\s*|\s+',m[1].strip())
        if len(numbers)>14 or not all(re.fullmatch(r'[+-]?\d{1,6}(?:\.\d{1,6})?',n) for n in numbers):return
        seq.append([Decimal(n) for n in numbers])
    return seq

def convolve(x,h):
    for n in range(len(x)+len(h)-1):
        parts=[(k,n-k,x[k]*h[n-k]) for k in range(len(x)) if 0<=n-k<len(h)]
        yield sum(t[2] for t in parts),parts

def formatnum(v):
    return str(int(v)) if v==int(v) else format(v.normalize(),'f')
def array(a):
    return '['+', '.join(map(formatnum,a))+']'

def solve(q,prior=''):
    text=norm(q);prev=norm(prior)
    if re.search('循环|周期卷积|相关函数|翻转后|改成|换成|如果改|现在令|改为',text):return
    explicit=pair(text)
    values=explicit
    # 预写示范与本工具的答复均回显 x 和 h，供下一轮确认数组。
    if not explicit and re.search(r'两项|2项|哪几项|哪两项|卷积|抵消|第.{1,3}拍|y\[\d+\]|为什么是零',text):
        if re.search(r'[xh]\s*(?:\[n\])?\s*=',text):return
        values=pair(prev)
    if not values:return
    if re.search(r'从[^，。,]{0,3}?(?:[1-9一二三四五]|负|-\d)\s*(?:拍|开始|起)|起点|[-+]\d+处|起始|下标从[^0零]',text):
        return '需要先确认数组的起始下标。两个数组的第一个数分别对应哪个时刻？'
    if explicit and not re.search(r'卷积|输出|y\[|相消|抵消|拍|\*|\bconv\b',text):return
    x,h=values
    rows=list(convolve(x,h))
    intro=f"按线性卷积计算，假设 x={array(x)} 和 h={array(h)} 都从第 0 拍开始，范围外为零。"
    found=re.search(r'(?:第\s*|y\[|n\s*=\s*)(-?\d{1,4})(?:\s*拍|\]|\b)',text)
    n=int(found[1]) if found else (1 if "第1拍" in prev and not explicit else min(len(x),len(h))-1)
    answer="全部输出为 y="+array([r[0] for r in rows])+"。"
    if not 0<=n<len(rows):
        return intro+f"\n\n第 {n} 拍没有任何一对下标能相加得到 {n}，所以这一拍是 0。\n"+answer
    value,parts=rows[n]
    explain=[intro,f"要找第 {n} 拍，只配对下标之和为 {n} 的两项。因为第 k 拍到达的输入，要再过 {n}−k 拍，才会在目标时刻作出贡献。"]
    lines=[f"x[{i}] × h[{j}] = {formatnum(x[i])} × ({formatnum(h[j])}) = {formatnum(prod)}" for i,j,prod in parts]
    explain.append('\n'.join(lines))
    tail=f"共有 {len(parts)} 项，得到 y[{n}] = {formatnum(value)}。"
    if not value and any(p[2] for p in parts):tail+="有重叠的项刚好相消。"
    explain.append(tail+answer)
    return '\n\n'.join(explain)

def pitch(q):
    t=norm(q)
    return (bool(re.search(r'延迟|延时|晚.{0,6}播|推迟|时移|平移|x\(t-',t))
        and bool(re.search(r'音调|音高|变调|听起来.{0,4}高',t))
        and not re.search('变速|倍速|多普勒|随时间|混响|回声|变调器|时间伸缩',t))

def explain_pitch(ctx):
    """用一个单音核对相位项，避免小模型把角频率误认成频谱。"""
    intro='固定延迟只改变声音到达的时刻，单位时间内波形重复的次数保持不变，所以音调不变。'
    example='想象每秒振动 440 次的单音。整段录音晚 1 秒播出，每个波峰都一起晚到。相邻两峰仍相隔 1/440 秒，所以每秒还是振动 440 次。'
    formula='用 x(t)=sin(2πf₀t) 验证。延迟 a 秒后，y(t)=sin(2πf₀t−2πf₀a)。决定频率的 t 的系数没变，只多了固定的相位差 −2πf₀a。'
    check='再想一下，如果播放速度变成两倍且不做音调补偿，两个波峰之间的间隔会怎样变？'
    if "猜对" in ctx["record"] or "待复查" in ctx["record"]:check='把相邻两个波峰都往后推 1 秒，它们之间的时间差变了吗？'
    if re.search('简短|简洁|少说',ctx['style']):return intro+'\n\n'+example
    if re.search('先.*公式|公式优先',ctx['style']):example,formula=formula,example
    return '\n\n'.join([intro,example,formula,check])
