"""每个主题各自出题。批改数值和少量可核实的理由，不把看不懂的文字猜成错误。"""
import re
import unicodedata
from dataclasses import dataclass

TITLES = {
    "DELAY": "录音延迟", "GAIN": "幅度缩放", "FT_SCALE": "时间尺度",
    "CONV": "离散卷积", "FT_TIME": "时移与相位", "FT_FREQ": "频移性质",
    "SAMPLE_ALIAS": "采样与混叠",
}
PARENT = {"DELAY":"信号的基本运算","GAIN":"信号的基本运算","FT_SCALE":"信号的基本运算",
          "CONV":"线性时不变系统","FT_TIME":"傅里叶变换","FT_FREQ":"傅里叶变换","SAMPLE_ALIAS":"采样定理"}
DEFAULT = "复杂题先从小例子找规律，再解释每一步的目的。猜对也要讲清原因，一次只问一个问题。"

@dataclass(frozen=True)
class Exercise:
    title: str
    skill: str
    question: str
    answer: int
    unit: str
    hint: str
    step: str
    proof: str
    pattern: str
    diagram: list

def make(key, i):
    a, b, c = (2,3,1) if not i else [(4,2,2),(1,5,3),(3,2,4),(4,4,2),(5,2,1),(1,3,4)][(i-1)%6]
    if key=="DELAY":
        if i%2==0:
            return Exercise("拍手声去哪了？","从输入推播放时刻",
                f"你在第 {a} 秒拍了一下手。设备会把每个声音延迟 {b} 秒播出。你会在第几秒听到这次拍手？",a+b,"秒",
                "先找到拍手的时刻。设备收到声音以后，才开始等待。",
                f"从第 {a} 秒开始往后数 {b} 秒，播放时刻是 {a} + {b} = {a+b} 秒。",
                f"反过来检查，播放与拍手相隔 {a+b} − {a} = {b} 秒，正好是设备的延迟。",
                fr"{a}\+{b}|{b}\+{a}|往后|向后|推迟|加上|再等",["delay",a,b])
        t=a+b+2
        return Exercise("铃声来自哪一秒？","从播放倒推输入",
            f"设备把所有声音推迟 {b} 秒。你在第 {t} 秒听到铃声。它在原录音中是第几秒出现的？",t-b,"秒",
            "现在已知终点，回到原录音需要沿着时间轴倒着走。",
            f"播放比原声晚 {b} 秒。要找原声，就从播放时刻往前退，{t} − {b} = {t-b} 秒。",
            f"把第 {t-b} 秒的原声再延迟 {b} 秒，回到第 {t} 秒。这个倒推过程就是 y(t) = x(t − {b})。",
            fr"{t}-{b}|往前|提前|倒推|减去|向前",["reverse",t,b])
    if key=="GAIN":
        v= -a if i%2 else a
        return Exercise("声音变大了","幅度与时间",f"放大器把每一拍的数值都乘 {b}，不引入延迟。第 2 拍的输入是 {v}，这拍的输出是多少？",v*b,"",
            "只看同一拍上的数值，先把时间下标保持不变。",f"设备缩放的是幅度。第 2 拍的数值变为 {v} × {b} = {v*b}。","乘常数会改变信号数值。只要增益非零，已有频率分量的位置仍保持不变。",r"乘|\*|倍",["gain",v,b])
    if key=="FT_SCALE":
        f=100*a
        return Exercise("把波形压短","时间与频率",f"一个 {f} Hz 的单音，以 {b} 倍速度直接播放，不做音调补偿。新的频率是多少 Hz？",f*b,"Hz",
            "在相同的一秒内，原来的振动会重复更多次还是更少次？",f"频率就是每秒重复的次数。原来每秒 {f} 次，时间压缩后每秒 {b} × {f} = {b*f} 次。","对应到公式，cos(2πft) 中的 t 被换成了倍速乘 t。",r"乘|\*|倍|周期|每秒",["scale",a,b])
    if key=="CONV":
        echo=[-1,1,-2,2,-3,3][i%6]; v=1 if i==0 else c
        return Exercise("两次短声相遇","同一拍的贡献",f"第 0、1 拍的输入分别为 1 和 {v}。设备原样播出，每个输入在下一拍还会产生它的 {echo} 倍回声。其余输入为 0。第 1 拍输出是多少？",
            v+echo,"","单独追踪两个声音。第 0 拍产生的回声与第 1 拍的新声，会落在同一拍。",
            f"第 0 拍的输入贡献回声 {echo}，第 1 拍的新声贡献 {v}。把同一拍的贡献相加，{v} + ({echo}) = {v+echo}。",
            "这就是卷积里的叠加。只有把落在同一时刻的贡献相加，才能看出是否抵消。",r"相加|抵[消销]|叠加|\+|回声.{0,10}新声|\d-\d",["conv",v,echo])
    if key=="FT_TIME":
        if i%2:
            return Exercise("换元时怎么移项？","验证变量代换",f"为了把延迟信号写回 x(u)，令 u = t − {b}。假如 u = {a}，原来的 t 是多少？",a+b,"",
                "先在等式两边同时加上延迟量。",f"要找原来的 t，在两边各加 {b}，得到 t = u + {b} = {a+b}。",
                f"代回负指数 e^(−jωt)，就有 e^(−jωu) · e^(−jω·{b})。第二项与积分变量 u 无关，可以提到积分外。",r"\+|加|移项",["shift",b,1])
        return Exercise("指数里为什么有负号？","时移公式的符号",f"采用负指数正变换。把 x(t) 延迟 {b} 秒，新频谱是 e^(jωk)X(ω)。系数 k 是多少？",-b,"",
            f"先令 u = t − {b}。要把原指数 −jωt 用 u 表示，先反解 t。",
            f"为了得到原频谱，要让积分里的信号写成 x(u)。令 u = t − {b}，于是 t = u + {b}。",
            f"将 t 代回 −jωt，得到 −jωu − jω·{b}。提到积分外的因子是 e^(−jω·{b})，所以 k = −{b}。",r"换元|代入|负指数|t=u\+|时移性质",["shift",b,0])
    if key=="FT_FREQ":
        k=b if i%2==0 else -b
        return Exercise("搬动一条谱线","频移方向",f"采用负指数正变换。输入中有一条 {a+5} Hz 的谱线，时域乘以 e^(j2π·({k})t)。这条谱线移到多少 Hz？",a+5+k,"Hz",
            "两个复指数相乘，指数相加。先确认乘上的频率是正还是负。",
            f"原谱线对应 e^(j2π·{a+5}t)。乘以另一个复指数后，频率相加，得到 {a+5} + ({k}) = {a+5+k} Hz。",
            "实数余弦调制一般产生两组平移副本，这里用的是单个复指数。",r"\+|\d-\d|相加|右移|左移",["freq",a+5,k])
    fs=10*b; f=fs-a
    return Exercise("采样后为什么变慢？","混叠的等效频率",f"以每秒 {fs} 次的速率均匀采样 {f} Hz 的实余弦。在 0 到 {fs//2} Hz 内，它和多少 Hz 的零相位余弦采样值完全相同？",a,"Hz",
        "相邻频谱副本相距一个采样频率。先求原频率与采样频率之差的绝对值。",
        f"每个样点都相差整周的相位，采样值不会改变。{f} − {fs} = −{a} Hz，余弦又是偶函数，所以也等效于 {a} Hz。",
        f"把 n 取整数，cos(2π·{f}n/{fs}) 与 cos(2π·{a}n/{fs}) 相等。",r"\d-\d|绝对值|相差|周期|折[叠返]|相减",["sample",f,fs])

def clean(t):
    t=unicodedata.normalize("NFKC",t).replace("−","-").replace("×","*").lower()
    t=t.translate(str.maketrans("零一二两三四五六七八九","01223456789"))
    t=re.sub(r"负(?=\s*\d)","-",t)
    t=re.sub(r"(?<!\d)十(?!\d)","10",t)
    t=re.sub(r"(\d)?十(\d)?",lambda m:str(10*int(m[1] or 1)+int(m[2] or 0)),t)
    t=re.sub(r"(?<=\d)加(?=\d)","+",t)
    t=re.sub(r"(?<=\d)减(?=\d)","-",t)
    t=re.sub(r"(?<=\d)乘(?=\d)","*",t)
    return re.sub(r"\s","",t)

def verdict(key, e, raw, guess, hint):
    t=clean(raw)
    unsure=guess or bool(re.search("猜|蒙的|不确定|也许|大概|可能吧|瞎选",t))
    if re.search(r"不会|不知道|不懂|给.*提示|没思路",t) and not re.search(r"\d",t):return "help"
    if re.search(r"模拟(学生|回答)|测试(数据|回答)|假设学生|举个例子",t):return "unclear"
    nums=r'[+-]?\d+(?:\.\d+)?'
    # 先识别答案，理由里的题干数字不能替代它。
    leading=re.split(r'因为|理由|我觉得是因为|我是这样|原因|由于|但是|不过|[,。!！;]',t)[0]
    target=re.findall(r'(?:第\d+拍(?:输出|输出值)?(?:等于|是|为)|答案(?:是|为)?|结果(?:是|为)?|所以(?:是|为)?|等于|=|k=|输出(?:是|为)?)第?('+nums+r')(?![\d.])',leading)
    vals=re.findall(nums,leading)
    times=re.findall(r'第?([0-9]+)秒(?:听到|播放|播出|输出)',t)
    if key=="DELAY" and "输入推" in e.skill and len(times)==1 and not target:
        val=times[0]
    elif target:
        val=target[-1]
    elif len(vals)==1:
        val=vals[0]
    else:
        options=re.findall(r'(?:答案(?:是|为)?|所以(?:是|为)?|等于|=|听到的是|输出(?:是|为)?)第?('+nums+r')(?![\d.])',t)
        if not options:return "unclear"
        val=options[-1]
    if re.search(r"或|还是|[?？].*[0-9]",t) and len(re.findall(nums,t))>1:return "unclear"
    if re.search(r"[=是为][+-]?\d+(?:[+*/-]|分之)\d+$",leading):return "unclear"
    if float(val)!=e.answer:return "check"
    if key=="CONV" and re.search(r"没(有)?输入|没(有)?声音进|输入(是|为)?0|没有新声",t):return "conflict"
    if key=="FT_TIME" and e.diagram[-1]==0 and re.search(r"t=u-|相位不变|幅度(谱)?变小",t):return "conflict"
    if key=="DELAY" and (('倒推' not in e.skill and re.search('减去|往前数',t)) or ('倒推' in e.skill and re.search('往后数|播放时刻加',t))):return "conflict"
    for a,op,b,c in re.findall(r"(?<![0-9.])(-?\d{1,6})([+*-])(-?\d{1,6})=(-?\d{1,7})(?![.0-9])",t):
        a,b=int(a),int(b)
        if {"+":a+b,"-":a-b,"*":a*b}[op]!=int(c):return "conflict"
    if unsure:return "guess"
    if hint:return "guided"
    if re.search(e.pattern,t):return "reason"
    return "number"

LABELS={"reason":"答对且提供了思路","number":"结果正确，理由待核实","guess":"猜对，待独立验证",
    "check":"结果待复查","conflict":"结果对，理由有疑点","guided":"提示后答对","shown":"看过示范，待验证"}
