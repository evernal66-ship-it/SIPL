"""有界离散题验算。只识别明确的数组与频率，题面不作可执行表达式处理。"""
import cmath as _cmath
from decimal import Decimal as _D
import math as _math
import re as _re

__all__ = ["solve"]

_LIMIT = 32
# 只替换全角 ASCII。兼容规范化会把 10³ 变成 103。
_WIDTH = {i: i - 0xfee0 for i in range(0xff01, 0xff5f)}
_WIDTH.update(str.maketrans("−、ₛ₀", "-,s0"))
_NUMBER = r"(?:[0-9]{1,4}(?:\.[0-9]{1,3})?|\.[0-9]{1,3})"
_ELEMENT = _re.compile(rf"[+-]?(?:{_NUMBER}(?:[+-](?:{_NUMBER})?j)?|(?:{_NUMBER})?j)")
_ARRAY = _re.compile(
    r"(?:(?P<name>[xhyab](?:\s*\[[nk]\])?)\s*(?:=|是|为)\s*)?"
    r"(?P<seq>\[(?!\s*[nk]\s*\])[^\[\]{}]*\]|\{[^\[\]{}]*\})", _re.I)
_INV = r"逆(?:dft|fft)|(?:dft|fft)(?:的)?逆变换|i(?:dft|fft)|离散(?:傅里叶|傅立叶)逆变换|逆离散(?:傅里叶|傅立叶)变换"
_FWD = r"dft|fft|离散(?:傅里叶|傅立叶)变换"
_CIRC = r"(?:循环|圆周|周期)卷积"
_POINTS = _re.compile(r"(?:N\s*=\s*([0-9]+)(?:\s*点)?|([0-9]+|[一二三四五六七八九十两]+)\s*点)")
_CN = {("十" if a == 1 else "一二三"[a-1]+"十" if a else "") +
       ("一二三四五六七八九"[b-1] if b else ""): 10*a+b
       for a in range(4) for b in range(10) if a or b}
_CN["两"] = 2
_COMMON = (r"请问|请帮我|请|帮我|求出|求解|求|计算|算出|算一下|验算|算|给出|已知|给定|"
           r"确定|写出|是否|是|为|怎么|如何|多少|什么|吗|呢|下列|下面|这个|它|的|并且|并|以及|"
           r"和|与|及|及其|其|做|进行|采用|用|对|若|设|那么|则|再|分别|详细|解释|步骤|"
           r"只给提示|先给提示|给我提示|只提示|提示|第一步|不要给答案|一下|问|令|列出|[,.;:?!。()\s]+")
_ARRAY_WORDS = _COMMON + (
    r"|有限长|有限|离散时间|离散|输入|输出|信号|频谱|序列|数组|样本|数据|时域|频域|"
    r"帕塞瓦尔定理|帕斯瓦尔定理|parseval定理|验证|总|取|从下标0开始|从0开始|下标从0开始|"
    r"末尾补零至|末尾补零到|补零到|补零至|先补零|补到|长度为|长度|变换结果|结果")


def _reply(section, title, text):
    return {"section": section, "title": title, "text": text}


def _items(seq):
    body = seq[1:-1].strip().lower().replace("i", "j")
    if "," in body:
        # 有逗号时允许 1 - 2j，但不能将 1 2 合并为 12。
        body = _re.sub(r"\s*([+-])\s*", r"\1", body)
        tokens = [s.strip() for s in body.split(",")]
    elif "j" in body:
        # [1 -2j] 既可能表示两个样本，也可能是一个复数，不能替用户选。
        tokens = [body]
    else:
        tokens = body.split()
    if not 1 <= len(tokens) <= _LIMIT or not all(_ELEMENT.fullmatch(t) for t in tokens):
        raise ValueError
    return [complex(t) for t in tokens]


def _real(x):
    return format(x, ".10g") if x else "0"


def _fmt(z):
    if not z.imag:
        return _real(z.real)
    im = ("" if abs(z.imag) == 1 else _real(abs(z.imag))) + "j"
    if not z.real:
        return ("-" if z.imag < 0 else "") + im
    return _real(z.real) + ("-" if z.imag < 0 else "+") + im


def _vec(v):
    return "[" + ", ".join(map(_fmt, v)) + "]"


def _transform(v, inverse=False):
    """按定义直接求和。先对相位下标取余，避免对很大的角度取三角函数。"""
    n = len(v)
    roots = [_cmath.exp((1 if inverse else -1) * 2j * _math.pi * k/n) for k in range(n)]
    scale = n if inverse else 1
    out = []
    for k in range(n):
        terms = [value * roots[(k*i) % n] for i, value in enumerate(v)]
        out.append(complex(_math.fsum(t.real for t in terms)/scale,
                           _math.fsum(t.imag for t in terms)/scale))
    return out


def _clean(z, ref):
    # 仅显示时去除舍入噪声，后续复核仍保留未舍入的数值。
    tol = ref * 1e-14
    return complex(z.real if abs(z.real) > tol else 0, z.imag if abs(z.imag) > tol else 0)


def _fixed(v):
    # 输入最多三位小数。转成千分之一为单位的整数，卷积累加时避免相消误差。
    return [(round(z.real*1000), round(z.imag*1000)) for z in v]


def _energy(v):
    return sum(a*a+b*b for a, b in _fixed(v))/1_000_000


def _circular(x, h):
    a, b = _fixed(x), _fixed(h)
    values = []
    for k in range(len(a)):
        re = im = 0
        for i, (u, v) in enumerate(a):
            p, q = b[(k-i) % len(a)]
            re += u*p - v*q
            im += u*q + v*p
        values.append(complex(re/1_000_000, im/1_000_000))
    return values


def _fourier(v, inverse, extra):
    n = len(v)
    out = _transform(v, inverse)
    total = _math.fsum(abs(z) for z in v)/(n if inverse else 1)
    result = [_clean(z, total) for z in out]
    ref = _energy(v)
    other = _math.fsum(abs(z)**2 for z in out)
    first = (f"第 0 个输出取所有输入的和再除以 {n}" if inverse
             else "第 0 格的指数因子都等于 1，直接求和")
    if inverse:
        eq = "x[n]=(1/N)Σₖ X[k] e^(j2πkn/N)"
        given, dest, op = "X[k]", "x[n]", "IDFT"
        left, right = other, ref/n
    else:
        eq = "X[k]=Σₙ x[n] e^(−j2πkn/N)"
        given, dest, op = "x[n]", "X[k]", "DFT"
        left, right = ref, other/n
    angle = ("正" if inverse else "负")
    next_step = (f"第 1 项的相邻权重之比为 e^({'j' if inverse else '−j'}2π/{n})"
                 f"，依次乘样本后相加{'，再除以 N' if inverse else ''}，得到 {_fmt(result[1])}。"
                 if n > 1 else "只有一个样本，正变换与逆变换都保持原值。")
    return (f"{n} 点 {op} 的结果为 {dest} ≈ {_vec(result)}。\n\n"
            f"① {_origin(n)}{extra}{given}={_vec(v)}。采用{angle}指数，正变换不缩放，逆变换除以 N。"
            f"求和下标为 0 至 {n-1}。\n{eq}。\n"
            f"② {first}，得 {_fmt(result[0])}。{next_step}\n"
            f"③ 用帕塞瓦尔等式验算。频域模平方和约为 {_real(ref if inverse else other)}。Σ|x[n]|² ≈ {_real(left)}，"
            f"Σ|X[k]|²/N ≈ {_real(right)}，两边应相等。"
            "结果按近似值显示，极小的浮点残差按零显示。")


def _origin(n):
    return f"按下标从 0 开始、N={n} 计算。"


def _energy_text(v, spectrum):
    n = len(v)
    total = _energy(v)
    if spectrum:
        time = _transform(v, True)
        check = _math.fsum(abs(x)**2 for x in time)
        return (f"频域数组的模平方和约为 {_real(total)}。按 {n} 点 DFT，"
                f"对应时域能量约为 {_real(total/n)}。\n\n"
                f"① {_origin(n)}频域给定 X[k]={_vec(v)}。正变换不缩放，逆变换除以 N。\n"
                "② 由帕塞瓦尔定理，时域能量为 Σ|X[k]|²/N。复数的模平方等于实部平方加虚部平方。\n"
                f"③ 用 IDFT 还原再验算，Σ|x[n]|² ≈ {_real(check)}。")
    freq = _transform(v)
    cross = _math.fsum(abs(z)**2 for z in freq)/n
    a, b = _fixed(v)[0]
    return (f"有限序列的能量 E ≈ {_real(total)}。\n\n"
            f"① {_origin(n)}给定 x[n]={_vec(v)}，范围外视为零。\n"
            f"② E=Σ|x[n]|²。复数要把实部、虚部分别平方后相加，"
            f"首项贡献为 {_real((a*a+b*b)/1_000_000)}。将所有贡献相加，不除以长度。\n"
            f"③ 用不缩放的正 DFT 验算。频域模平方和约为 {_real(cross*n)}，Σ|X[k]|²/N ≈ {_real(cross)}，应与时域结果相等。")


def _circ_text(x, h, extra):
    n = len(x)
    y = _circular(x, h)
    fx, fh = _transform(x), _transform(h)
    back = _transform([a*b for a, b in zip(fx, fh)], True)
    err = max(abs(a-b) for a, b in zip(y, back))
    example = ("y[0]=" + " + ".join(f"({_fmt(x[k])})×({_fmt(h[-k])})" for k in range(n))
               if n <= 6 else f"例如 k=1 时取 h[{n-1}]")
    return (f"{n} 点循环卷积 y[n] ≈ {_vec(y)}。\n\n"
            f"① {_origin(n)}{extra}x={_vec(x)}，h={_vec(h)}。把两列按 N 点周期延拓。\n"
            f"② y[n]=Σₖ x[k]h[(n−k) mod N]，k 从 0 到 {n-1}。求 y[0] 时，"
            f"第二个下标是 −k 对 N 取余。{example}，配对乘积相加得 y[0]≈{_fmt(y[0])}。\n"
            f"③ 用 IDFT(DFT(x)·DFT(h)) 验算，频域逐格相乘再逆变换，"
            f"与直接求和的最大绝对偏差约为 {_real(err)}。循环卷积会把超出一周的贡献绕回开头。")


def _arrays(text, hint):
    low = text.lower()
    circ = bool(_re.search(_CIRC, low))
    inverse = bool(_re.search(_INV, low))
    direct = bool(_re.search(_FWD, _re.sub(_INV, "", low)))
    energy = "能量" in low
    if not (direct or inverse or energy or circ):
        return None
    if circ:
        sec, title = "9.7", "循环卷积"
        tip = "先确认周期 N，再把两列写到同样长。求首项时把第二列的下标写成 −k 对 N 取余。"
    elif inverse or direct:
        sec = "9.6" if "fft" in low else "9.3"
        title = "有限序列 IDFT" if inverse else "有限序列 DFT"
        tip = ("先写逆变换的正指数，令 n=0，别忘了逆变换的 1/N。" if inverse else
               "先确认变换长度 N，再令 k=0，观察负指数因子是否还随样本下标变化。")
    else:
        sec, title = "6.4", "有限序列能量"
        tip = "先求每个元素的模平方。若给的是频谱，还要确认 DFT 的缩放约定。"

    def need(message):
        return _reply(sec, title, message)

    if (inverse and direct) or (circ and (inverse or energy)):
        return need("请把不同运算拆开提问，先写清给出的数组是时域样本还是频域系数。")
    if _re.search(r"移位|翻转|反转|归一化|正交|缩放|单位化|等幅|酉变换|归一|补齐前|补在前|截取|截断", low):
        return need("当前只核对直接给出的数组。请先按题意写出处理后的数组，并确认正变换不缩放、逆变换除以 N。")
    records = list(_ARRAY.finditer(text))
    if not records:
        return None
    if len(records) != (2 if circ else 1):
        return need("请给出两列数据和循环长度 N。" if circ else "请只给出一个完整数组，使用方括号或花括号。")
    names = [_re.sub(r"\s+", "", m["name"] or "") for m in records]
    if any("[k]" in name.lower() for name in names) and (direct or circ):
        return need("带 k 下标的数组可能是频谱。请确认时域输入用 x[n] 表示，频域输入用 X[k] 表示。")
    if inverse and "[n]" in names[0].lower():
        return need("逆变换需要频域数组，请确认给出的是 X[k]。")
    if circ and all(names) and names[0].lower().split("[")[0] == names[1].lower().split("[")[0]:
        return need("两个数组使用了同一名称，请分别标为 x 和 h。")
    try:
        values = [_items(m["seq"]) for m in records]
    except ValueError:
        return need("每组需有 1 至 32 个数，整数部分最多四位，小数最多三位。用逗号分开，复数写成 1-2j。")
    rest = _ARRAY.sub(" ", text)
    if len(records) == 1 and names[0]:
        name = names[0][0]
        rest = _re.sub(rf"(?<![a-zA-Z]){name}(?:\[[nk]\])?(?![a-zA-Z])", " ", rest)
    if not circ and direct:
        rest = rest.replace("X[k]", " ")
    if not circ and inverse:
        rest = rest.replace("x[n]", " ")
    rest = _re.sub(r"从\s*(?:n|k)\s*=\s*0\s*开始|(?:下标)?从第?\s*0\s*(?:点|拍)?开始|一点提示", " ", rest)
    if _re.search(r"\.[0-9]+", rest):
        return need("长度 N 需要是 1 至 32 之间的整数。")
    sizes = []
    for m in _POINTS.finditer(rest):
        size = m[1] or m[2]
        sizes.append(int(size) if size.isascii() and len(size) <= 3 else _CN.get(size, 0))
    if any(not 1 <= z <= _LIMIT for z in sizes) or len(set(sizes)) > 1:
        return need("请指定唯一的长度 N，范围为 1 至 32 点。")
    body = _POINTS.sub(" ", rest).lower()
    body = _re.sub(rf"{_INV}|{_FWD}|{_CIRC}|能量", " ", body)
    if _re.sub(_ARRAY_WORDS, "", body):
        return need("题面还有未识别的条件。请只给数组、运算和长度 N。数组须按下标从 0 开始排列，其他起点请先说明。")
    if not sizes and "补" in body:
        return need("请写明末尾补零后的目标长度 N。")
    lengths = {len(v) for v in values}
    if circ and not sizes and len(lengths) > 1:
        return need("两列长度不同，循环卷积的周期不唯一。请指定 N，或先将两列补到相同长度。")
    n = sizes[0] if sizes else len(values[0])
    if n < max(lengths):
        return need("给定长度小于输入长度。请说明是截取还是按周期折叠，并直接给出处理后的数组。")
    if n > min(lengths) and (inverse or not (direct or circ)):
        return need("请给完整的 N 个数。缺少的频格或样本不一定是零。")
    if hint:
        return need(tip)
    extra = "不足 N 点的数组在末尾补零。" if min(lengths) < n else ""
    for v in values:
        v.extend([0j]*(n-len(v)))
    if circ:
        return need(_circ_text(*values, extra))
    if direct or inverse:
        return need(_fourier(values[0], inverse, extra))
    # “x[n] 求频域能量”中的频域是所求量，不能据此将输入当成频谱。
    spectrum = "[k]" in names[0].lower() or names[0] == "X"
    if not names[0] and ("频域" in body or "频谱" in body):
        return need("请用 x[n] 标明时域样本，或用 X[k] 标明给定的频域系数。")
    return need(_energy_text(values[0], spectrum))


_MAX = r"最高(?:信号)?频率(?:分量)?|最大频率|上限频率|频率上限|f_?max"
_SAMPLE = r"采样频率|采样率|抽样频率|抽样率|f_?s"
_TONE = r"信号频率|单音频率|正弦频率|余弦频率|频率|f_?0|f"
_FREQ = _re.compile(
    rf"(?:(?P<label>{_MAX}|{_SAMPLE}|{_TONE})(?:=|是|为|等于|:|取)?)?"
    r"(?P<num>[0-9]{1,9}(?:\.[0-9]{1,6})?|\.[0-9]{1,6})(?P<unit>khz|hz|千赫兹?|赫兹?)")
_RATE_WORDS = _COMMON + (
    rf"|{_MAX}|{_SAMPLE}|奈奎斯特|奈氏|奈奎斯托|nyquist|混叠|发生|是否|"
    r"无失真|无混叠|避免|防止|失真|重建|还原|恢复|需|需要|至少|最高|最低|最小|最大|"
    r"合理|够|可以|能否|能|会不会|有没有|有无|会|出现|判断|保证|产生|折叠|后|到|"
    r"采样|抽样|周期|间隔|率|单音|正弦波?|余弦波?|信号|低通|实值|声音|音调|要求|应|不混叠|"
    r"一个|一段|连续时间|连续|带限|理想|均匀|等间隔|按|以|频率|频点|多高|多大|多快|实信号|"
    r"对应|有效|原|用|时|下|几|在|取|为|khz|hz|赫兹|千赫兹")


def _hz(f):
    number = format(f, "f")
    if "." in number:
        number = number.rstrip("0").rstrip(".")
    label = number + " Hz"
    if f >= 1000:
        label += "（" + format((f/1000).normalize(), "f") + " kHz）"
    return label


def _minimum(f, fs):
    limit = f * 2
    if fs is None:
        verdict = f"奈奎斯特采样率为 {_hz(limit)}。为覆盖任意相位的边界单音，取 fₛ 大于这个值。"
    elif fs > limit:
        verdict = "满足严格的采样条件，理想情况下可避免混叠。"
    elif fs == limit:
        verdict = "恰好落在临界值。若最高频率处有任意相位的单音，不能保证唯一恢复。"
    else:
        verdict = "采样率低于两倍最高频率，不能保证无混叠。实际是否重叠还要看频谱。"
    period = _real(float(1000/limit))
    check = (f"当前采样率为 {_hz(fs)}，实际间隔约为 {_real(float(1000/fs))} 毫秒，"
             f"其奈奎斯特频率为 {_hz(fs/2)}。" if fs is not None else
             "把采样率除以 2，检查得到的频率是否严格高于信号上限。")
    return (f"{verdict}\n\n① 假设是从零频到 {_hz(f)} 的带限低通信号，做理想均匀采样。"
            f"频谱副本间隔为 fₛ，临界值为 2fₘₐₓ={_hz(limit)}。\n"
            f"② 对应的临界采样间隔 1/(2fₘₐₓ) 约为 {period} 毫秒。严格条件要求采样间隔更短。\n"
            f"③ 验算。{check}若恰好取两倍，sin(2πfₘₐₓt) 在各采样点等于 sin(πn)=0，"
            "可能与零信号无法区分。实际滤波器通常还要预留过渡带。")


def _alias(f, fs):
    remain = f % fs
    edge = fs/2
    out = min(remain, fs - remain)
    if f < edge:
        verdict = "原单音位于奈奎斯特频率以下，基带内不发生折返。"
    elif f == edge:
        verdict = "正好在奈奎斯特频率处，正负频率重合。"
    else:
        verdict = "原单音超出奈奎斯特频率，发生混叠。"
    if out == 0:
        note = "落在直流处，采样值为常量。若恰为零初相正弦，样本全为零。"
    elif out == edge:
        note = "此处只能保留交替样值，无法恢复任意相位。零初相正弦会采成全零。"
    elif remain > edge:
        note = "折回后对应负频率。余弦可改用正频率表示，零初相正弦要反号。"
    else:
        note = "基带内正频率可直接读出。仅凭这些样本无法排除相差整数倍采样率的其他输入。"
    return (f"实单音的基带等效频率为 {_hz(out)}。{verdict}\n\n"
            f"① 均匀采样频率 fₛ={_hz(fs)}，采样周期约为 {_real(float(1000/fs))} 毫秒，"
            f"奈奎斯特频率 fₛ/2={_hz(edge)}。\n"
            f"② 将 f={_hz(f)} 对 fₛ 取余得 r={_hz(remain)}。"
            f"再取 min(r, fₛ−r)，将频率放到 0 至 fₛ/2 的范围内。\n"
            f"③ 验算。原频率与余数相差 {int(f//fs)} 倍采样率，每个采样间隔相位相差整圈。{note}")


def _sampling(text, hint):
    if not _re.search(r"采样|抽样|奈奎|混叠|折叠|f_?s|nyquist", text, _re.I):
        return None
    if not _re.search(r"[0-9]", text):
        return None
    if _re.search(r"[0-9]\s+[0-9]", text):
        text = _re.sub(r"(?<![0-9])([0-9]{1,3}) ([0-9]{3})(?=\s*(?:[kK]?[hH][zZ]|千?赫))",
                       r"\1\2", text)
        if _re.search(r"[0-9]\s+[0-9]", text):
            return None
    body = _re.sub(r"\s+", "", text.lower())
    matches = list(_FREQ.finditer(body))
    if not matches:
        return None

    def answer(msg):
        return _reply("3.11", "抽样定理与混叠", msg)

    clarify = ("请用 Hz 或 kHz 明确标注最高频率 fmax 或实单音频率 f，以及采样率 fs。"
               "仅给带宽时，还不能确定最高频率。")
    if _re.search(r"带通|带宽|载波|欠采样|非均匀|复指数|角频率|弧度|调频|改变|改为|改成|换成|除了", body):
        return answer(clarify)
    if _re.search(r"求原频率|原频率是|(?:混叠|折叠)(?:后|后的|到)?(?:频率)?(?:为|是|=)?[0-9.]", body):
        return answer("只知道混叠后的频率和采样率，通常不能唯一确定原频率。还需要原信号频段等限制。")
    rest = _FREQ.sub(" ", body)
    if _re.sub(_RATE_WORDS, "", rest):
        return answer(clarify)
    found = {}
    for m in matches:
        name = m["label"] or ""
        after = body[m.end():]
        if _re.fullmatch(_MAX, name):
            key = "max"
        elif _re.fullmatch(_SAMPLE, name) or (
                not name and _re.match(r"(?:的)?(?:采样率|采样频率|抽样率|抽样频率|采样|抽样)", after)):
            key = "sample"
        elif name or _re.match(r"(?:的)?(?:正弦|余弦|信号|单音|音调|声音)", after):
            key = "tone"
        else:
            return answer(clarify)
        val = _D(m["num"]) * (1000 if m["unit"].startswith(("k", "千")) else 1)
        if key in found or val <= 0:
            return answer(clarify)
        found[key] = val
    fs, top, tone = found.get("sample"), found.get("max"), found.get("tone")
    if top and tone:
        return answer(clarify)
    if top and _re.search(r"(?<!不)混叠(?:到|后|频率)|折叠(?:到|后|频率)", rest):
        return answer("最高频率只能给出信号的频率上限。若要计算某个分量折回到哪里，还需给出该单音频率与采样率。")
    if top and not fs and _re.search(r"(?:奈奎斯特|nyquist|最高不混叠)频率", body):
        return answer("奈奎斯特频率是给定采样率的一半，还需要采样率。若在问最低采样要求，请写“求奈奎斯特采样率”。")
    if top or (tone and _re.search("最低|最小|至少|奈奎斯特采样率", rest)) or (
            tone and not fs and _re.search("无混叠|避免混叠", body)):
        if hint:
            return answer("先画出最高频率两侧的频谱边界，再看相邻副本至少要相距多远才不重叠。")
        return answer(_minimum(top or tone, fs))
    if tone and fs:
        if hint:
            return answer("先将单音频率对采样率取余，再比较余数与奈奎斯特频率。")
        return answer(_alias(tone, fs))
    if fs and _re.search(r"(?:奈奎斯特|nyquist)频率|最高(?:不混叠)?频率", body):
        if hint:
            return answer("先想想均匀采样使频谱多久重复一次，再找出对称频段的边界。")
        return answer(f"奈奎斯特频率为 {_hz(fs/2)}。\n\n① 均匀采样使频谱以 fₛ={_hz(fs)} 为周期重复。"
                      "\n② 以零频为中心，正频率边界是 fₛ/2。\n③ 验算时把边界乘以 2，得到原采样率。"
                      "为保留任意相位的边界单音，应使信号最高频率严格低于这一边界。")
    return answer(clarify)


def solve(question: str, depth: str = "auto") -> dict | None:
    """返回可核对的离线步骤。其他题型交回教师路由。"""
    if not isinstance(question, str) or not 0 < len(question) <= 1024:
        return None
    text = question.translate(_WIDTH).strip()
    if not text or ("卷积" in text and ("线性" in text or not _re.search(_CIRC, text))):
        return None
    hint = depth == "hint" or bool(_re.search(r"只给提示|先给提示|给我提示|只提示|不要给答案", text))
    if "[" in text or "{" in text:
        return _arrays(text, hint)
    return _sampling(text, hint)

