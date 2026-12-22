"""课堂有理系统离线验算，全部输入由测试构造，仅读取本地业务模块。"""
from pathlib import Path
import random
import sys
import unittest
from decimal import Decimal, localcontext
from fractions import Fraction

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lesson09 import continuous as module
from lesson09.continuous import solve


class Continuous(unittest.TestCase):
    def query(self, q, *expected, section=None):
        data = solve(q)
        self.assertIsNotNone(data, q)
        self.assertEqual(set(data), {"section","title","text"})
        self.assertTrue(all(isinstance(v,str) and v.strip() for v in data.values()))
        if section:
            self.assertEqual(data["section"],section)
        for snippet in expected:
            self.assertIn(snippet,data["text"],q)
        self.assertNotIn("+−",data["text"])
        self.assertNotIn("−−",data["text"])
        return data["text"]

    def causal(self, expr, *expected):
        return self.query(f"已知因果系统 H(s)={expr}，求零极点、稳定性、冲激响应和单位阶跃响应。",
                          *expected,section="4.7")

    def test_chapter_example(self):
        q = "已知因果线性时不变系统 H(s)=6/[(s+2)(s+3)]，初态为零。求冲激响应、单位阶跃响应，并判断系统是否有界输入有界输出稳定。"
        text = self.query(q,"−2、−3","无有限零点","Re(s)>−2","左半平面",
                          "h(t)=(6·e^(−2t)−6·e^(−3t))u(t)",
                          "g(t)=(1−3·e^(−2t)+2·e^(−3t))u(t)","H(0)=1","验算",section="4.7")
        self.assertEqual(solve(q,"full")["text"],text)

    def test_non_unit_coefficients_and_normalization(self):
        self.causal("3/(2s+8)","极点为−4","h(t)=3/2·e^(−4t)u(t)","H(0)=3/8")
        self.causal("（２ｓ＋４）／（Ｓ²＋５Ｓ＋６）","公因子 s+2","极点为−3","h(t)=2·e^(−3t)u(t)")
        self.causal("−.5 / (s + 0.25)","极点为−1/4","H(0)=−2")
        self.causal("1/{(s+1) * (s+2)}","极点为−1、−2","H(0)=1/2")
        self.causal("1/(s**2+3*s+2)","极点为−1、−2")

    def test_causal_language(self):
        for lead in ["已知因果系统","已知系统因果","线性时不变的因果系统","给定因果时不变系统","判断因果系统","若因果"]:
            with self.subTest(lead=lead):
                self.query(lead+" H(s)=2/(s+1) 的冲激响应与稳定性","h(t)=2·e^(−t)u(t)","左半平面")

    def test_missing_or_negated_causality(self):
        for condition in ["", "未说明是否因果", "不指定因果性", "因果性未知", "系统因果吗？",
                          "能否判定因果", "不能假定因果", "不是因果系统", "非因果", "是否为因果系统", "求因果性"]:
            with self.subTest(condition=condition):
                text = self.query(f"H(s)=1/(s−2)，{condition}，求冲激响应及稳定性","收敛域")
                self.assertNotIn("h(t)=",text)
                self.assertNotIn("该因果系统",text)

    def test_zero_pole_only(self):
        self.query("H(s)=(s-1)/(s^2+4s+5) 的零极点？","极点为−2±j","零点为1","验算",section="4.6")
        self.query("H(s)=(s²+4)/(s+2)^2，零点、极点各是什么？","零点为±2j","极点为−2（2 重）")
        self.query("H(s)=1/(s−1) 是否稳定？","不能确定","收敛域",section="4.11")

    def test_proper_direct_term_and_polynomial(self):
        self.causal("s/(s+3)","h(t)=δ(t)−3·e^(−3t)u(t)","g(t)=e^(−3t)u(t)","H(0)=0")
        self.causal("s+1","不满足","微分项","h(t)=δ(t)+δ′(t)","g(t)=δ(t)+u(t)")
        self.causal("2","h(t)=2·δ(t)","g(t)=2·u(t)","常数增益")
        self.causal("0/(s-4)","恒零函数","h(t)=0","g(t)=0","无有限极点")

    def test_exact_cancellation_and_near_miss(self):
        self.causal("(s-1)/[(s-1)(s+2)]","公因子 s−1","极点为−2","内部状态","H(0)=1/2")
        self.causal("(s-1.000001)/[(s-1)(s+2)]","极点为1、−2","不稳定","右半平面")
        self.causal("(s+1)^2/(s+1)^3","公因子","h(t)=e^(−t)u(t)")
        self.query("因果 H(s)=(s-1)/(s-1)，内部稳定吗？","最小实现","公因子")

    def test_repeated_poles_and_cascade(self):
        self.causal("1/(s+3)^2","−3（2 重）","h(t)=t·e^(−3t)u(t)","H(0)=1/9")
        self.causal("1/(s+2)^3","−2（3 重）","h(t)=1/2·t^2·e^(−2t)u(t)","H(0)=1/8")
        self.causal("1/[(s+1)(s+2)(s+3)(s+4)]","−1、−2、−3、−4","H(0)=1/24")
        self.causal("1/[(s+1)(s²+4s+5)]","−1、−2±j","cos(t)","sin(t)","H(0)=1/5")

    def test_complex_and_irrational(self):
        self.causal("25/(s²+6s+25)","极点为−3±4j","25/4·sin(4·t)","H(0)=1")
        self.causal("1/(s²+2s+3)","极点为−1±√(2)j","sin(√(2)·t)/√(2)","左半平面")
        self.causal("1/(s^2+4s+1)","−2±√(3)","左半平面","sinh","Re(s)>−2+√(3)")
        self.causal("1/(s^2-2)","极点为±√(2)","右半平面","Re(s)>√(2)")
        self.causal("1/(s^2-4s+1)","2±√(3)","右半平面")

    def test_imaginary_axis(self):
        self.causal("1/(s^2+1)","虚轴","临界稳定","不满足","h(t)=sin(t)u(t)","g(t)=(1−cos(t))u(t)")
        self.causal("1/s","极点为0","临界稳定","h(t)=u(t)","g(t)=tu(t)")
        self.causal("1/s²","原点为重极点","h(t)=tu(t)","g(t)=1/2·t^2u(t)")
        self.query("H(s)=1/(s²+4)，稳定吗？","不满足","虚轴")

    def test_explicit_regions(self):
        self.query("H(s)=1/(s-1)，Re(s)<1，稳定吗？","非因果","虚轴位于域内","满足 BIBO")
        self.query("H(s)=1/(s+2)，Re(s)<−2，稳定吗？","虚轴在域外","不满足 BIBO")
        self.query("H(s)=1/[(s-1)(s+2)]，−2<Re(s)<1，判断稳定性","非因果","虚轴位于域内")
        self.query("H(s)=1/(s+2) Re(s)>-2，冲激响应","h(t)=e^(−2t)u(t)")
        self.query("H(s)=1/(s²+2s+3)，ROC 为 Re(s)>−1，求 h(t)","Re(s)>−1","sin(")
        text = self.query("H(s)=1/(s−1)，收敛域是 Re(s)<1，求单位阶跃响应","非因果")
        self.assertNotIn("g(t)=",text)

    def test_conflicting_or_invalid_regions(self):
        for cond in ("Re(s)>−3","Re(s)>−1","Re(s)≥−2","Re(s)>=−2","−4<Re(s)<0",
                     "Re(s)>−2+1","Re(s)>−2.4","Re(s)>−2 或 Re(s)<−2","Re(s)=−2"):
            with self.subTest(condition=cond):
                text=self.query(f"因果 H(s)=1/(s+2)，{cond}，求冲激响应","收敛域")
                self.assertNotIn("h(t)=",text)
        self.query("因果 H(s)=1/(s−2)，Re(s)<2，求冲激响应","矛盾")
        self.query("非因果 H(s)=1/(s−2)，Re(s)>2，求冲激响应","矛盾")

    def test_given_stability_is_not_the_same_as_a_question(self):
        self.query("H(s)=1/(s+2)，已知系统稳定，求冲激响应","推出因果性","h(t)=e^(−2t)u(t)")
        self.query("H(s)=1/(s−2)，已知系统稳定，求因果性","非因果")
        self.query("H(s)=1/(s²+1)，已知系统稳定，求冲激响应","不相容")
        self.query("H(s)=1/(s+1)，系统稳定吗？","不能确定")

    def test_known_zero_state_unit_inputs(self):
        self.query("因果 H(s)=1/(s+2)，初始条件为0，求 x(t)=u(t) 的零状态响应","g(t)=","H(0)=1/2")
        self.query("因果 H(s)=1/(s+2)，求 x(t)=δ(t) 的零状态响应","h(t)=e^(−2t)u(t)")
        self.query("因果 H(s)=1/(s+2)，求 x(t)=u(t)+1 的零状态响应","另列方程")
        self.query("因果 H(s)=1/(s+2)，初始条件为1，求冲激响应","另列方程")

    def test_conventions_and_equivalent_roc(self):
        for interval in ("−2<Re(s)", "Re{s}>−2", "Re[s]>−2", "σ>−2"):
            self.query(f"H(s)=1/(s+2)，{interval}，求冲激响应","h(t)=e^(−2t)u(t)")
        self.assertIsNone(solve("系统 H(s) 是否稳定？"))
        self.assertIsNone(solve("因果 H(s)=1/(s+2) 求频率特性"))

    def test_unsupported_or_incomplete(self):
        for expr in ["1/s+2","s+1/s+2","1/(s+1)(s+2)","1/(s+1)*(s+2)","1/s²(s+2)",
                     "1/2s","1/(s+k)","1/(s+1)+a","exp(-s)/(s+1)","1/(s+2)×e^(-s)",
                     "1/[s+1)","1/(s-1","s.2","2.3.4","s^(-1)","1/()","1/(s^2−s^2)",
                     "1/(s^5+1)","1/((s²+1)(s²+2))","2*","2++3","s s","1 2/(s+3)",
                     "(s+1)^10000","("*7+"s"+")"*7,"9"*500,"__import__('math').pi"]:
            with self.subTest(expr=expr):
                text=self.query(f"因果 H(s)={expr}，求冲激响应")
                self.assertNotIn("h(t)=", text)
                self.assertNotIn("极点为",text)
        self.query("因果 H(s)=1/(0s)，求稳定性","分母恒等于零")
        self.query("H(s)=1/(s−2)，H(s)=1/(s+2)，稳定吗？","一次给出一个")
        self.query("因果 H(s)=1/(s+2)，x(t)=u(t−2)，求阶跃响应","另列方程")

    def test_non_targets(self):
        for q in ("",None,"为什么频谱有负号", "求 x=[1,2],h=[2,3] 的卷积","H(z)=1/(1−2z⁻¹)，判断稳定性",
                  "讨论 H(s) 稳定性", "H(s)=1/(s−1)，求闭环稳定条件", "H(s)=1/(s+2)，求频率响应",
                  "H(s)=1/(s+2)，求根轨迹", "H(s)=1/(s+2)，改为另一种写法", "H(s)="+"s"*800):
            self.assertIsNone(solve(q),q)

    def test_hint_is_only_first_step(self):
        q="因果 H(s)=6/[(s+2)(s+3)]，求稳定性、冲激响应和阶跃响应"
        hint=solve(q,"hint")
        self.assertEqual(hint["section"],"4.7")
        self.assertIn("公因子",hint["text"])
        for token in ("−2","−3","h(t)=","g(t)=","左半平面","BIBO","Re(s)"):
            self.assertNotIn(token,hint["text"])

    def test_exact_algebra_and_generated_problems(self):
        # 用不同点的有理数值核对分子、分母和最大公因式，避免仅测试例句匹配。
        for factor in range(1,8):
            for a in range(-4,5):
                for b in range(1,6):
                    expr=f"({factor}s+{factor*b})/[(s+{b})(s{a:+})]"
                    n,d,guess=module._parse(expr)
                    top,bot,_=module._simplify(n,d)
                    self.assertEqual(module._Roots(bot,guess).real,{-a:1})
                    for value in (Fraction(9,2),Fraction(8)):
                        actual=module._at(top,value)/module._at(bot,value)
                        self.assertEqual(actual,Fraction(factor)/(value+a))
                    answer=solve("因果 H(s)="+expr+"，求稳定性、冲激响应")["text"]
                    self.assertIn("h(t)=",answer)
                    self.assertIn("左半平面" if a>0 else "右半平面" if a<0 else "虚轴",answer)

    def test_random_malformed_inputs_do_not_escape(self):
        rng=random.Random(234)
        for _ in range(600):
            expr="".join(rng.choices("0123[](){}-*+^/.se%;#", k=rng.randint(1,32)))
            result=solve("因果 H(s)="+expr+"，求冲激响应")
            self.assertTrue(result is None or len(result["text"])<3000)

    def test_quadratic_real_parts_against_high_precision_formula(self):
        with localcontext() as ctx:
            ctx.prec=70
            for a in range(1,5):
                for b in range(-8,9):
                    for k in range(-10,11):
                        _,d,guess=module._parse(f"1/({a}s^2{b:+}s{k:+})")
                        model=module._Roots(d,guess)
                        disc=Decimal(max(0,b*b-4*a*k)).sqrt()
                        values=[(-b+disc)/(2*a),(-b-disc)/(2*a)]
                        for bound in (-5,-1,0,1,6):
                            signs=set(model.compare(Fraction(bound)))
                            expected=set((v>bound)-(v<bound) for v in values)
                            self.assertEqual(signs,expected,(d,bound))


if __name__=="__main__":
    unittest.main()
