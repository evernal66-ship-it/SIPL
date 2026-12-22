"""连续时间有理系统的本地验算。只接受受限的数值多项式文法。"""
from __future__ import annotations

from fractions import Fraction as _F
from math import factorial as _factorial, isqrt as _isqrt
import re as _re
import unicodedata as _unicode

__all__ = ["solve"]
_ZERO = (_F(0),)
_ONE = (_F(1),)
_S = (_F(0), _F(1))
_CAP = 4


class _Unsupported(ValueError):
    pass


# 系数按常数项到最高次排列。数值始终为有理数，重根与公因子不靠浮点容差判断。
def _trim(values):
    a = list(values)
    while len(a) > 1 and not a[-1]:
        a.pop()
    return tuple(a)


def _add(p, q, scale=1):
    out = list(p) + [_F(0)] * max(0, len(q) - len(p))
    for k, v in enumerate(q):
        out[k] += scale * v
    return _trim(out)


def _mul(p, q):
    out = [_F(0)] * (len(p) + len(q) - 1)
    for i, a in enumerate(p):
        for j, b in enumerate(q):
            out[i+j] += a*b
    return _trim(out)


def _div(p, q):
    """多项式长除法，返回商与余数。"""
    out = [_F(0)] * max(1, len(p) - len(q) + 1)
    while p != _ZERO and len(p) >= len(q):
        i = len(p) - len(q)
        out[i] = p[-1] / q[-1]
        p = _add(p, (_F(0),)*i + q, -out[i])
    return tuple(out), p


def _at(p, x):
    r = _F(0)
    for v in reversed(p):
        r = r*x + v
    return r


def _monic(p):
    return tuple(v/p[-1] for v in p)


def _simplify(n, d):
    a, b = n, d
    while b != _ZERO:
        a, b = b, _div(a, b)[1]
    gcd = _monic(a)
    n = _div(n, gcd)[0]
    d = _div(d, gcd)[0]
    return tuple(v/d[-1] for v in n), _monic(d), gcd


def _sqrt(q):
    """返回有理平方根。非平方数保留原根式。"""
    if q < 0:
        return None
    a, b = _isqrt(q.numerator), _isqrt(q.denominator)
    return _F(a,b) if a*a == q.numerator and b*b == q.denominator else None


def _rational_roots(p):
    if len(p) == 2:
        return [-p[0]/p[1]]
    if len(p) == 3:
        c, b, a = p
        r = _sqrt(b*b-4*a*c)
        if r is not None:
            return [(-b+r)/(2*a), (-b-r)/(2*a)]
    return []


def _checked(p):
    if len(p) > _CAP+1 or any(max(abs(v.numerator), v.denominator).bit_length() > 100 for v in p):
        raise _Unsupported("多项式过大。请把每边化到四次以内，并使用较小的整数或有限小数。")
    return p


_SYNTAX = "请把分子、分母分别加括号，例如 H(s)=(s+1)/[(s+2)(s+3)]。只支持实数系数、变量 s、加减乘及 1 至 4 次整数幂。"
_NUMBER = _re.compile(r"(?:[0-9]{1,6}(?:\.[0-9]{1,6})?|\.[0-9]{1,6})")
_TOKEN = _re.compile(_NUMBER.pattern + r"|[s()*+^/-]")


def _tokens(expr):
    if len(expr) > 128 or _re.search(r"[0-9.]\s+[0-9.]", expr):
        raise _Unsupported(_SYNTAX)
    expr = _re.sub(r"\s+", "", expr)
    stack = []
    for c in expr:
        if c in "([{":
            stack.append(c)
        if c in ")]}" and (not stack or {")":"(", "]":"[", "}":"{"}[c] != stack.pop()):
            raise _Unsupported(_SYNTAX)
        if len(stack) > 6:
            raise _Unsupported("括号层数过多，请先展开或整理成一、二阶因子。")
    if stack:
        raise _Unsupported(_SYNTAX)
    expr = expr.translate(str.maketrans("[]{}", "()()")).replace("**", "^")
    ts = _TOKEN.findall(expr)
    if not ts or len(ts) > 72 or "".join(ts) != expr:
        raise _Unsupported(_SYNTAX)
    return ts


def _closing(ts, i):
    level = 1
    for k in range(i+1, len(ts)):
        level += (ts[k] == "(") - (ts[k] == ")")
        if not level:
            return k
    raise _Unsupported(_SYNTAX)


def _polynomial(ts, candidates, fraction_side=False):
    if not ts:
        raise _Unsupported(_SYNTAX)
    result = _ZERO
    i = 0
    while i < len(ts):
        sign = -1 if ts[i] == "-" else 1
        if ts[i] in ("+", "-"):
            i += 1
        term = _ONE
        factors = 0
        while i < len(ts) and ts[i] not in ("+", "-"):
            value = ts[i]
            if value == "(":
                end = _closing(ts, i)
                atom = _polynomial(ts[i+1:end], candidates)
                i = end+1
            elif value == "s":
                atom = _S
                i += 1
            elif _NUMBER.fullmatch(value):
                atom = (_F(value),)
                i += 1
            else:
                raise _Unsupported(_SYNTAX)
            power = 1
            if ts[i:i+1] == ["^"]:
                if i+1 >= len(ts) or ts[i+1] not in ("1","2","3","4") or len(atom) == 1:
                    raise _Unsupported(_SYNTAX)
                power = int(ts[i+1])
                i += 2
            for _ in range(power):
                term = _checked(_mul(term, atom))
            factors += 1
            if i >= len(ts) or ts[i] in ("+", "-"):
                break
            if ts[i] == "*":
                i += 1
                if i >= len(ts) or ts[i] in ("+", "-"):
                    raise _Unsupported(_SYNTAX)
            elif ts[i] != "(" and not (ts[i] == "s" and _NUMBER.fullmatch(value)):
                raise _Unsupported(_SYNTAX)
        if not factors or (fraction_side and i < len(ts)):
            raise _Unsupported(_SYNTAX)
        result = _checked(_add(result, term, sign))
    candidates.update(_rational_roots(result))
    return result


def _parse(expr):
    ts = _tokens(expr)
    while ts and ts[0] == "(" and _closing(ts,0) == len(ts)-1:
        ts = ts[1:-1]
    roots = {_F(0)}
    if "/" not in ts:
        return _polynomial(ts,roots), _ONE, roots
    pos = ts.index("/")
    if ts.count("/") != 1 or ts[:pos].count("(") != ts[:pos].count(")"):
        raise _Unsupported(_SYNTAX)
    num, den = ts[:pos], ts[pos+1:]
    # a/bc 与 a/b*c 均可能表示不同分组。只有括号清楚时才接受复合分母。
    core = den[1:] if den[:1] in (["+"], ["-"]) else den
    if not core:
        raise _Unsupported(_SYNTAX)
    end = _closing(core,0) if core[0] == "(" else 0
    if len(core) != end+1 and not (len(core)==end+3 and core[end+1]=="^"):
        raise _Unsupported(_SYNTAX)
    n = _polynomial(num,roots,True)
    d = _polynomial(den,roots,True)
    if d == _ZERO:
        raise _Unsupported("分母恒等于零，给出的 H(s) 没有定义。请检查分母。")
    return n, d, roots



def _fmt(v):
    return str(v).replace("-", "−")


def _sum(parts):
    chunks = []
    for number, symbol in parts:
        if not number:
            continue
        sign = "−" if number < 0 else ("+" if chunks else "")
        size = abs(number)
        factor = "" if size == 1 and symbol else str(size)
        if factor and symbol.startswith("1/") and size.denominator==1:
            symbol = symbol[1:]
        simple = size.denominator==1 and (symbol.startswith("s^") or symbol in ("s","t"))
        multiply = factor and symbol and not symbol.startswith("/") and not simple
        chunks.append(sign + factor + ("·" if multiply else "") + symbol)
    return "".join(chunks) or "0"


def _polytext(p):
    return _sum((p[i], "" if not i else "s" if i == 1 else f"s^{i}") for i in reversed(range(len(p))))


def _ratio(n,d):
    top = _polytext(n)
    if d == _ONE:
        return top
    if sum(bool(x) for x in n)>1 or "/" in top:
        top = "("+top+")"
    return f"{top}/({_polytext(d)})"


def _radical(q):
    r = _sqrt(q)
    return _fmt(r) if r is not None else f"√({q})"


class _Roots:
    """保留精确实根及最多一个不能在有理域分解的二次因子。"""
    def __init__(self, p, candidates):
        self.real = {}
        remaining = _monic(p)
        for root in sorted(candidates,reverse=True):
            while len(remaining)>3 and not _at(remaining,root):
                self.real[root] = self.real.get(root,0)+1
                remaining = _div(remaining,(-root,_F(1)))[0]
        if len(remaining)>3:
            raise _Unsupported("高阶式请写成可分解的一次因子乘积，可另含一个二次因子，例如 H(s)=1/[(s+1)(s²+2s+5)]。")
        roots = _rational_roots(remaining)
        for root in roots:
            self.real[root] = self.real.get(root,0)+1
        self.real = dict(sorted(self.real.items(),reverse=True))
        self.quad = remaining if len(remaining)==3 and not roots else None
        if self.quad:
            self.a = -remaining[1]/2
            self.b2 = remaining[0]-self.a*self.a

    def describe(self):
        labels = [_fmt(p) + (f"（{m} 重）" if m>1 else "") for p,m in self.real.items()]
        if self.quad:
            mag = _radical(abs(self.b2))
            if self.b2>0:
                mag = "j" if mag=="1" else mag+"j"
            labels.append((_fmt(self.a) if self.a else "") + "±" + mag)
        return "、".join(labels) or "无"

    def reals(self):
        # 每项为 a+b√q，表示极点实部。比较有理边界时无需数值化。
        for p in self.real:
            yield p, 0, 0
        if self.quad:
            if self.b2>0:
                yield self.a, 0, 0
            else:
                yield self.a, 1, -self.b2
                yield self.a, -1, -self.b2

    def compare(self, x):
        for a,b,q in self.reals():
            diff = a-x
            if not b or diff*b>=0:
                yield b if b else (diff>0)-(diff<0)
            else:
                yield b*((q>diff*diff)-(q<diff*diff))

    def right_bound(self):
        if self.quad and self.b2<0:
            top = max(self.real,default=None)
            if top is None or max(self.compare(top))>0:
                return (_fmt(self.a)+"+" if self.a else "")+_radical(-self.b2)
        values = list(self.real)
        if self.quad and self.b2>0:
            values.append(self.a)
        return _fmt(max(values)) if values else None


def _time_exp(p):
    return "e^("+_sum([(p,"t")])+")" if p else ""


def _inverse(n,d,roots):
    """把有理式逐项精确分解。若 D=(s−p)^k Q，最高阶系数为 N(p)/Q(p)。"""
    whole, rem = _div(n,d)
    explanation = []
    if whole != _ZERO:
        explanation.append(f"先长除得到多项式 {_polytext(whole)}，常数项对应 δ(t)，s 的正整数幂对应冲激的各阶导数。")
    direct = []
    terms = []
    rational = []
    for k,c in enumerate(whole):
        if c:
            symbol = "δ"+"′"*k+"(t)"
            direct.append((c,symbol))
            rational.append((c,"" if not k else "s" if k==1 else f"s^{k}"))
    for p,order in roots.real.items():
        linear = (-p,_F(1))
        q = d
        for _ in range(order):
            q = _div(q,linear)[0]
        for k in range(order,0,-1):
            c = _at(rem,p)/_at(q,p)
            if k==order and len(rational)==len(direct):
                factor = f"({_polytext(linear)})" + (f"^{k}" if k>1 else "")
                explanation.append(f"将剩余分式乘 {factor}，再令 s={_fmt(p)}，"
                                   f"得到 1/{factor} 的系数 {_fmt(c)}。")
            rem = _div(_add(rem,q,-c),linear)[0]
            d = _div(d,linear)[0]
            if not c:
                continue
            frac = ("1/s" if p==0 else f"1/({_polytext(linear)})") + (f"^{k}" if k>1 else "")
            rational.append((c,frac))
            power = "" if k==1 else "t" if k==2 else f"t^{k-1}"
            symbol = "·".join(x for x in (power,_time_exp(p)) if x)
            terms.append((c/_factorial(k-1),symbol))
    if roots.quad:
        a, b2 = roots.a, roots.b2
        b = _radical(abs(b2))
        arg = "t" if b=="1" else b+"·t"
        m = rem[1] if len(rem)==2 else _F(0)
        k = rem[0]+a*m
        co, si = ("cos","sin") if b2>0 else ("cosh","sinh")
        r = _sqrt(abs(b2))
        trig = _sum([(m,f"{co}({arg})"), (k/r if r else k,f"{si}({arg})"+("" if r else "/"+b))])
        if not a:
            terms.extend([(m,f"{co}({arg})"), (k/r if r else k,f"{si}({arg})"+("" if r else "/"+b))])
        else:
            terms.append((1,_time_exp(a)+"·("+trig+")"))
        ratio = _ratio(rem,d)
        rational.append((-1,ratio[1:]) if ratio.startswith("−") else (1,ratio))
        shifted = "("+_polytext((-a,_F(1)))+")" if a else "s"
        explanation.append("二次分母配方为 "+shifted+"²"+("+" if b2>0 else "−")
                           +_fmt(abs(b2))+"，分子写作 "+_sum([(m,shifted),(k,"")])+"。"
                           +("按正弦和余弦的变换对还原。" if b2>0 else "用双曲正弦和双曲余弦还原，等价于两个实指数。"))
    terms = [(c,s) for c,s in terms if c]
    if len(terms)==1:
        c,s = terms[0]
        direct.append((c,s+"u(t)"))
    elif terms:
        direct.append((1, "("+_sum(terms)+")u(t)"))
    answer = _sum(direct)
    return answer, _sum(rational), "".join(explanation)


# 区分已知因果性、正在询问因果性和给定的双边收敛域。
_RE_PART = r"(?:re\(s\)|re\{s\}|re\[s\]|res|σ)"
_EDGE = r"[+-]?" + _NUMBER.pattern
_ROC_FORMAT = "请明确给出完整的开收敛域，例如 Re(s)>−2、Re(s)<1 或 −2<Re(s)<1。边界必须是约分后极点的实部。"


def _domain(words, roots):
    stated_left = bool(_re.search("非因果|反因果|逆因果|不是因果|不因果|左边系统|双边信号|双边冲激",words))
    uncertain = _re.search(
        r"因果(?:性|系统|条件)?(?:吗|么|是否|未知|不明|未给|不确定|与否|不详|还是|不知|如何|[?])|"
        r"(?:否|是不是|未|没|不(?!变)|缺|无|可能|并非|如何|能否|怎样|怎么|讨论|分析|辨别)[^,。?]{0,10}因果|"
        r"未指明|条件不明|不清楚|求因果性|因果或|可以因果|能因果|"
        r"(?:判断|确定|求)(?:系统|其|它)?的?因果(?:性|与否|[、,?])",words)
    causal = "因果" in words and not stated_left and not uncertain
    lo = hi = None
    words = _re.sub(rf"(?<![0-9.><≤≥])({_EDGE})([<>])({_RE_PART})(?![<>=≤≥])",
                    lambda m:m[3]+(">" if m[2]=="<" else "<")+m[1],words)
    match = _re.search(rf"(?:(?P<l>{_EDGE})<)?{_RE_PART}(?P<sign>[<>])(?P<r>{_EDGE})",words)
    if not match:
        if _re.search(rf"{_RE_PART}[><=≤≥]|[><=≤≥]{_RE_PART}|s[<>≤≥]|[<>≤≥]s|(?:roc|收敛域)(?:为|是|:|=)?[<>=≤≥\-+0-9]",words):
            raise _Unsupported(_ROC_FORMAT)
        if not list(roots.reals()) and stated_left:
            raise _Unsupported("约分后没有有限极点，冲激响应只可能在零时刻有支撑。请检查非因果条件。")
        if not list(roots.reals()):
            causal = True
        return causal, None
    before, after = words[:match.start()], words[match.end():]
    if ((_re.search(r"[<>=≤≥+\-*/^0-9.)]$",before) and not before.endswith(("roc=","收敛域=")))
            or _re.search(r"^[<>=≤≥+\-*/^0-9.a-z(]",after)
            or _re.search(rf"[<>≤≥]|{_RE_PART}",before+after)):
        raise _Unsupported(_ROC_FORMAT)
    if match["sign"]==">":
        if match["l"]:
            raise _Unsupported(_ROC_FORMAT)
        lo = _F(match["r"])
    else:
        hi = _F(match["r"])
        if match["l"]:
            lo = _F(match["l"])
    if lo is not None and hi is not None and lo>=hi:
        raise _Unsupported("收敛域下界必须严格小于上界。")
    low = list(roots.compare(lo)) if lo is not None else [1]*len(list(roots.reals()))
    high = list(roots.compare(hi)) if hi is not None else [-1]*len(low)
    if ((lo is not None and 0 not in low) or (hi is not None and 0 not in high)
            or any(a>0 and b<0 for a,b in zip(low,high))):
        raise _Unsupported("给出的收敛域与约分后的极点不符。收敛域内部不能有极点，有限边界要落在极点的实部上。")
    if (causal and hi is not None) or (stated_left and hi is None):
        raise _Unsupported("给出的收敛域和因果性条件相互矛盾。因果有理系统应取最右极点右侧的半平面。")
    has_axis = (lo is None or lo<0) and (hi is None or hi>0)
    return hi is None, has_axis


def _stability(n,d,roots,causal,has_axis):
    if len(n)>len(d):
        return "按有界输入有界输出（BIBO）判据不稳定。分子次数高于分母，长除后含微分项。有界输入的导数未必有界，因而不满足稳定条件。"
    signs = list(roots.compare(_F(0)))
    if 0 in signs:
        msg = "按有界输入有界输出（BIBO）判据不稳定。虚轴上有极点，不满足收敛域包含整条虚轴的条件。"
        if causal and 1 not in signs:
            if roots.real.get(_F(0),0)>1:
                msg += "原点为重极点，响应会含随时间增长的多项式项。"
            else:
                msg += "虚轴单极点有时称为临界稳定，但共振输入仍可使输出无界。"
        return msg
    if has_axis is not None and not causal:
        return ("按给定收敛域，系统非因果，" +
                ("虚轴位于域内，因此满足 BIBO 稳定性。" if has_axis else "虚轴在域外，因此不满足 BIBO 稳定性。"))
    if not causal:
        return "仅凭这个代数式不能确定 BIBO 稳定性。需要知道收敛域是否包含整条虚轴，或确认系统为因果实现。"
    if 1 in signs:
        return "该因果系统不稳定。存在右半平面极点，冲激响应含增长项，不满足 BIBO 稳定性。"
    if signs:
        return "该因果系统满足有界输入有界输出（BIBO）稳定性。所有极点都在左半平面，普通响应部分绝对可积。"
    return "约分后只剩常数增益，对有界输入仍有界，满足 BIBO 稳定性。"


def _answer(n,d,candidates,words,impulse,step,stability):
    n,d,gcd = _simplify(n,d)
    poles = _Roots(d,candidates)
    zeros = _Roots(n,candidates).describe() if n != _ZERO else "恒零函数没有孤立零点"
    causal, axis = _domain(words,poles)
    given_stable = _re.search(r"(?:^|[,;。])(?:已知|若|设|假设|给定)?(?:该)?(?:系统(?:是|为)?(?:bibo)?稳定|稳定(?:的)?(?:线性时不变|lti)?系统)(?:[,;。]|$)",words)
    inferred = False
    if given_stable:
        sides = list(poles.compare(_F(0)))
        if (len(n)>len(d) or 0 in sides or axis is False or causal and 1 in sides):
            raise _Unsupported("稳定条件与系统函数或指定收敛域不相容。请检查微分项、虚轴极点和收敛域是否包含虚轴。")
        if axis is None and not causal:
            axis = True
            causal = 1 not in sides
            if causal and "非因果" in words:
                raise _Unsupported("全部极点在左半平面，若收敛域含虚轴，它应是右侧半平面，与非因果条件矛盾。")
            inferred = True
    left = "极点为" + poles.describe() if d != _ONE else "无有限极点"
    right = "零点为" + zeros if zeros!="无" and n!=_ZERO else ("无有限零点" if zeros=="无" else zeros)
    lines = [f"约分后的系统函数{left}，{right}。"]
    if gcd!=_ONE:
        lines.append(f"分子和分母有公因子 {_polytext(gcd)}，约去后 H(s)={_ratio(n,d)}。"
                     "极零抵消只说明零状态的输入输出关系，不能据此断定内部状态也稳定。")
    else:
        lines.append(f"将分母最高次系数化为 1，得到 H(s)={_ratio(n,d)}。"
                     "约分后分子的根给出有限零点，分母的根给出极点。")
    if inferred:
        lines.append("题设说明系统稳定，因此必须选包含虚轴的收敛域。"+("全部极点都在左半平面，所以可以推出因果性。" if causal else "存在右半平面极点，所以这个稳定实现非因果。"))
    if causal:
        bound=poles.right_bound()
        lines.append("因果实现取最右极点右侧，收敛域为 Re(s)>"+bound+"。" if bound else "没有有限极点，收敛域为整个有限 s 平面。")
    if stability and not inferred:
        lines.append(_stability(n,d,poles,causal,axis))
    if not causal and axis is None and (step or impulse or "因果" in words or "收敛域" in words or "roc" in words):
        lines.append("请补充完整收敛域或明确是否采用因果实现。同一代数式可能对应不同的时域响应。")
    if not causal and axis is not None and not stability and not inferred:
        lines.append("给定的收敛域不向右无限延伸，系统非因果。")
    if "内部稳定" in words or "渐近稳定" in words:
        lines.append("上述判据只检查输入输出稳定性。若要判断内部渐近稳定，还需给出状态方程或确认实现是最小实现。")
    if not causal and axis is not None and (impulse or step):
        lines.append("这里的收敛域对应非因果实现。本机只展开因果时域响应，不能直接把所有指数都乘 u(t)。")
    if causal and (impulse or step):
        lines.append("按零状态计算。u(t) 表示单位阶跃，δ(t) 表示单位冲激。")
        if any(m>1 for m in poles.real.values()) or (step and _F(0) in poles.real):
            lines.append("重极点逐阶展开。1/(s−p)^k 对应 t^(k−1)e^(pt)u(t)/(k−1)!。")
        seen = set()
        for wanted,label,name,is_step in [(impulse,"冲激响应","h(t)",False),(step,"单位阶跃响应","g(t)",True)]:
            if not wanted:
                continue
            a,b,_ = _simplify(n,_mul(d,_S)) if is_step else (n,d,_ONE)
            y, parts, note = _inverse(a,b,_Roots(b,candidates))
            op = "H(s)/s" if is_step else "H(s)"
            lines.append(f"{label}为 {name}={y}。\n"+("单位阶跃的变换为 1/s，故先算 H(s)/s。" if is_step else "")+
                         f"整理得 {op}={parts}，对各项取因果逆变换。")
            if note and note not in seen:
                seen.add(note)
                lines.append(note)
        if len(n)<=len(d):
            lead = _F(0) if len(n)<len(d) else n[-1]
            check = f"验算时看 s 沿正实轴趋于无穷时，H(s) 趋于 {_fmt(lead)}"
            check += "，这也是 g(0⁺) 的值。" if step else "，它等于 h(t) 中 δ(t) 的系数。"
            if step and all(k<0 for k in poles.compare(_F(0))):
                check += f"系统稳定，阶跃终值等于 H(0)={_fmt(n[0]/d[0])}。"
            lines.append(check)
        else:
            lines.append("验算时将 δ(t)、δ′(t)、δ″(t) 等依次换回 1、s、s² 等多项式项，再与其余分式合并。")
    elif len(d)>1:
        lines.append(f"验算时按重数把极点相加，应得到分母次高次项系数的相反数 {_fmt(-d[-2])}。")
    return "\n\n".join(lines)


_DEFINITION = _re.compile(r"(?<![a-z0-9_])h\s*\(\s*s\s*\)\s*(?:=|为(?!什么)|是(?!否|什么)|:)\s*")
_CUT = _re.compile(r"[,\n。;:!?、]|[\u3400-\u9fff]|\s+(?=(?:bibo|roc|re\b|poles?|zeros?|stable|impulse|step)\b)",_re.I)
_TOPIC = _re.compile(r"稳定|bibo|冲激|脉冲响应|阶跃|极点|零点|零极|收敛域|roc|h\(t\)|g\(t\)|因果性|是否因果|因果吗|poles?|zeros?|x\(t\)=")
_NO_SCOPE = _re.compile(r"环路|闭环|反馈|根轨迹|奈奎斯特|稳定裕度|增益裕度|相位裕度|频率响应|频率特性|频响|幅频|相频|离散系统|h\(z\)|改为|换成|改成|替换|比较两个|差分方程|傅里叶|状态空间")
_TITLES = {"4.6":"有理系统函数的零极点", "4.7":"由系统函数求时域响应", "4.11":"连续时间系统的稳定性", "4.12":"双边拉普拉斯变换与收敛域"}


def solve(question:str, depth:str="auto") -> dict | None:
    """读取一道含显式 H(s) 的中文问题。无关问题交给其他课堂功能。"""
    if not isinstance(question,str) or not question or len(question)>700:
        return None
    text = question.translate(str.maketrans({"²":"^2","³":"^3","⁴":"^4","−":"-","·":"*","×":"*","÷":"/","∗":"*"}))
    text = _unicode.normalize("NFKC",text).lower().replace("冲击响应","冲激响应")
    defns = list(_DEFINITION.finditer(text))
    if not defns:
        return None
    definition = defns[0]
    tail = text[definition.end():]
    end = _CUT.search(tail)
    expr = tail[:end.start() if end else len(tail)].strip()
    if expr.endswith(".") and not expr.endswith(".."):
        expr = expr[:-1]
    words = _re.sub(r"\s+","",text[:definition.start()] + "," + (tail[end.start():] if end else ""))
    if _NO_SCOPE.search(words) or (not _TOPIC.search(words) and words.strip(",。?!;") not in ("","已知","给定","系统函数","因果","因果系统","已知因果系统")):
        return None
    impulse = bool(_re.search(r"冲激响应|脉冲响应|h\(t\)|冲激[和与、及,](?:单位)?阶跃|单位冲激",words))
    step = bool(_re.search(r"阶跃响应|g\(t\)|阶跃[和与、及,](?:单位)?冲激|单位阶跃|冲激[和与、及,]阶跃",words))
    canonical = _re.search(r"x\(t\)=(u|δ)\(t\)(?![0-9a-z.+*/^−(-])",words)
    if canonical:
        words = words[:canonical.start()] + words[canonical.end():]
        impulse |= canonical[1]=="δ"
        step |= canonical[1]=="u"
    words = _re.sub(r"初始条件(?:为|是|=)(?:0|零)(?=$|[,;。])","",words)
    stability = bool(_re.search(r"稳定|bibo",words))
    section = ("4.7" if step or impulse else "4.11" if stability else
               "4.6" if _re.search("极点|零点|零极",words) else
               "4.12" if _re.search("收敛域|roc|因果",words) else "4.6")
    def result(answer):
        return dict(section=section,title=_TITLES[section],text=answer)
    if depth=="hint":
        return result("先把分子、分母分别因式分解，检查是否有能精确约去的公因子。暂时不要把未约分的分母根都当成系统极点。")
    if len(defns)>1:
        return result("请一次给出一个 H(s)，每个系统的因果性或收敛域要分别说明。")
    if _re.search(r"初始条件|非零初|非零状态|零输入响应|全响应|x\(t\)=|x\(s\)=|y[′']?\(0[+-]?\)=|单位斜坡|非单位阶跃|斜坡响应|[0-9]倍单位",words):
        return result("本机可用 H(s) 求零状态的单位冲激响应或单位阶跃响应。若求其他输入或非零初始条件下的响应，还需按原题另列方程。")
    if not expr or _re.search(r"[,;]\s*[+*/^=]|再加上|再乘以|再减去|加上|除以|乘以|平方|次方|[,;][加减乘除][0-9s(]",words):
        return result(_SYNTAX)
    try:
        return result(_answer(*_parse(expr),words,impulse,step,stability))
    except _Unsupported as exc:
        return result(str(exc))
