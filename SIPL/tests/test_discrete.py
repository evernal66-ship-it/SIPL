"""离线验算的公开接口测试。用 NumPy 独立核对离散变换及循环卷积。"""
import re
import unittest
import numpy as np
from lesson09.discrete import solve


def values(answer):
    first = answer["text"].splitlines()[0]
    raw = first.split("≈ [", 1)[1].split("]", 1)[0]
    return [complex(z) for z in raw.split(", ")]


class DiscreteCheck(unittest.TestCase):
    def reply(self, q, section, depth="auto"):
        answer = solve(q, depth)
        self.assertIsNotNone(answer, q)
        self.assertEqual(set(answer), {"title", "section", "text"})
        self.assertTrue(answer["title"])
        self.assertEqual(answer["section"], section)
        self.assertIn("③", answer["text"], q)
        return answer

    def test_forward_sign(self):
        ans = self.reply("求 x[n]＝［１，２，３，４］ 的四点离散傅里叶变换", "9.3")
        self.assertEqual(values(ans), [10, -2+2j, -2, -2-2j])
        self.assertIn("负指数", ans["text"])
        self.assertIn("Σ|X[k]|²/N ≈ 30", ans["text"])

    def test_inverse_complex_and_scale(self):
        ans = self.reply("X[k]={10, -2 + 2j, −2, -2-2i} 求4点逆DFT", "9.3", "full")
        self.assertEqual(values(ans), [1, 2, 3, 4])
        self.assertIn("正指数", ans["text"])
        self.assertIn("1/N", ans["text"])

    def test_fft_equivalent_and_padding(self):
        ans = self.reply("x=[1 2]，末尾补零到4点做FFT", "9.6")
        self.assertEqual(values(ans), [3, 1-2j, -1, 1+2j])
        self.assertIn("末尾补零", ans["text"])
        inv = self.reply("X=[3,1-2j,-1,1+2j] 求 IFFT", "9.6")
        self.assertEqual(values(inv), [1, 2, 0, 0])

    def test_single_and_zero(self):
        for q, expected in [("求[.5]的DFT", [.5]), ("求[-j]的IDFT", [-1j]),
                            ("求[0,0,0]的DFT", [0,0,0]), ("[1.25+3j]求DFT", [1.25+3j])]:
            self.assertEqual(values(self.reply(q, "9.3")), expected)

    def test_energy(self):
        x = self.reply("x[n]=[3+4j,−j,0.5]，求总能量", "6.4")["text"]
        self.assertIn("E ≈ 26.25", x)
        self.assertIn("Σ|X[k]|²/N ≈ 26.25", x)
        y = self.reply("X[k]=[0,2j,1,0]，求时域能量", "6.4")["text"]
        self.assertIn("模平方和约为 5", y)
        self.assertIn("时域能量约为 1.25", y)

    def test_input_domain_and_requested_domain(self):
        sample = self.reply("x[n]=[1,2]，求频域能量", "6.4")["text"]
        self.assertIn("频域模平方和约为 10", sample)
        bins = self.reply("X=[1,2]，求时域能量", "6.4")["text"]
        self.assertIn("时域能量约为 2.5", bins)
        self.assertNotIn("③", solve("已知 [1,2] 求频域能量")["text"])

    def test_circular_no_implicit_linear(self):
        ans = self.reply("x=[1,2,1]，h=[1,-1,2]，求4点循环卷积", "9.7")
        self.assertEqual(values(ans), [3, 1, 1, 3])
        self.assertIn("mod N", ans["text"])
        ans = self.reply("x=[1,-j]和 h=[-1,3]用DFT求两点圆周卷积", "9.7")
        self.assertEqual(values(ans), [-1-3j, 3+1j])
        self.assertEqual(values(self.reply("求[1,2]与[1,-1]的周期卷积", "9.7")), [-1,1])

    def test_reference_all_lengths(self):
        rng = np.random.default_rng(1034)
        for n in range(1, 33):
            with self.subTest(n=n):
                x = rng.integers(-5, 6, n) + 1j*rng.integers(-5, 6, n)
                h = rng.integers(-5, 6, n)
                data = "[" + ",".join(f"{z.real:.0f}{z.imag:+.0f}j" for z in x) + "]"
                dft = values(self.reply(f"x={data}求DFT", "9.3"))
                inv = values(self.reply(f"X={data}求IDFT", "9.3"))
                circ = values(self.reply(f"x={data} h={h.tolist()} N={n} 求循环卷积", "9.7"))
                np.testing.assert_allclose(dft, np.fft.fft(x), atol=1e-8, rtol=1e-9)
                np.testing.assert_allclose(inv, np.fft.ifft(x), atol=1e-8, rtol=1e-9)
                linear = np.convolve(x,h)
                ref = linear[:n].copy()
                ref[:n-1] += linear[n:]
                np.testing.assert_array_equal(circ, ref)

    def test_no_truncation_or_implicit_fill(self):
        for q in ["x=[1,2,3], 求 2点DFT", "X=[1,2]，求4点IDFT",
                  "N=2, x=[1,2] 的 4点DFT", "x=[1,2,3], h=[1,2]，求循环卷积",
                  "x=[1,2,3], h=[1,2]，求两点循环卷积", "x=[1,2]从 n=-1 开始，做DFT",
                  "x=[1,2] 求归一化DFT", "x=[1,2]，改为[2,3]，求DFT",
                  "x=[1,2]，N=1.5，求DFT", "x=[1,2]，求0点DFT", "x=[1,2]补零至N点DFT",
                  "x=[1,2],N=33，求DFT", "x=[1,2]，先翻转再求DFT", "x=[1,2]求.4点DFT"]:
            with self.subTest(q=q):
                self.assertNotIn("≈", solve(q)["text"])

    def test_no_invalid_number_repair(self):
        for raw in ["[1+1,2]", "[x,2]", "[1e99]", "[NaN]", "[]", "[1,]", "[-1, ,2]",
                    "[1 -2j]", "[10000,1]", "[.0001]", "[10³,2]", "[1/2,0]",
                    "[1,2}", "[[1,0],[0,1]]", "[1;2]", "[1,2]*3", "[√2,π]", "[1,2]−3",
                    "["+",".join(["1"]*33)+"]"]:
            with self.subTest(raw=raw):
                reply = solve("求 x="+raw+" 的DFT")
                self.assertTrue(reply is None or "≈" not in reply["text"])

    def test_outside_scope(self):
        for q in ["", "x=[1,2]，h=[2,3]，求线性卷积", "用 DFT 计算 x=[1,2],h=[1,2]的卷积",
                  "x=[1,2] h=[2,3] 的卷积和", "x[n]的DFT是什么？", "什么是循环卷积",
                  "采样太慢为什么会混叠？", "x=[1,2]求DTFT", "H(s)=1/(s+1)，系统稳定吗？",
                  "接着上题", ("1"*1050)+"Hz采样", None]:
            with self.subTest(q=q):
                self.assertIsNone(solve(q))


class SamplingCheck(unittest.TestCase):
    def solved(self, q):
        ans = solve(q)
        self.assertIsNotNone(ans, q)
        self.assertEqual(ans["section"], "3.11")
        self.assertIn("③", ans["text"], q)
        return ans["text"]

    def test_nyquist_rate_and_interval(self):
        for q in ["最高频率为3.4 kHz，最低采样率和最大采样间隔是多少？",
                  "fmax=3400Hz，求奈奎斯特采样率", "信号最高频率为3.4千赫兹，采样频率至少应为多少？"]:
            txt = self.solved(q)
            self.assertIn("6800 Hz", txt)
            self.assertIn("0.1470588235 毫秒", txt)
            self.assertIn("大于", txt)

    def test_strict_boundary(self):
        for fs, expected in [("7999.99", "不能保证无混叠"), ("8000", "不能保证唯一恢复"),
                             ("8000.01", "避免混叠")]:
            text = self.solved(f"fmax=4kHz，fs={fs} Hz，是否会混叠？")
            self.assertIn(expected, text.splitlines()[0])
            self.assertIn("sin(πn)=0", text)

    def test_nyquist_frequency(self):
        self.assertIn("4000 Hz", self.solved("采样率为 8 kHz，奈奎斯特频率是多少？"))
        self.assertNotIn("③", solve("最高频率4kHz，奈奎斯特频率是多少？")["text"])

    def test_alias_and_phase(self):
        for q in ["5kHz单音以8kHz采样，混叠到多少Hz",
                  "以 8 000 Hz 采样 5 000 Hz 余弦，混叠频率是多少？",
                  "f=5000Hz，fs=8000Hz，是否会混叠？", "f₀=13kHz，fₛ=8kHz，求混叠频率"]:
            txt = self.solved(q)
            self.assertIn("3000 Hz", txt.splitlines()[0])
            self.assertIn("反号", txt)
        self.assertIn("不发生折返", self.solved("f=2kHz，fs=8kHz，求混叠频率"))
        self.assertIn("样本全为零", self.solved("f=16kHz，fs=8kHz，求混叠频率"))
        self.assertIn("交替样值", self.solved("f=12kHz，fs=8kHz，求混叠频率"))

    def test_across_nyquist_zones(self):
        for f in range(1, 150):
            txt = self.solved(f"f={f} Hz，fs=20 Hz，求混叠频率")
            fold = int(re.search(r"为 ([0-9]+) Hz", txt)[1])
            t = 2*np.pi*np.arange(17)/20
            self.assertTrue(0 <= fold <= 10)
            np.testing.assert_allclose(np.cos(f*t), np.cos(fold*t), atol=1e-12)

    def test_avoid_ambiguous_or_incomplete_inputs(self):
        for q in ["带宽4kHz 求最低采样率", "f=8kHz，fs=0Hz，混叠到多少？",
                  "f=4kHz，fs=-8kHz，求混叠频率", "f=4kHz，fs=8，求混叠频率",
                  "采样率8000 Hz 会不会混叠？", "f=2kHz和f=3kHz，fs=8kHz，混叠吗",
                  "fmax=4kHz，改为5kHz，求采样率", "以8kHz 非均匀采样6kHz单音，是否混叠",
                  "f=3.4MHz，fs=4000Hz，求混叠频率", "f=3.4kHz，fs=3.9mHz，求混叠频率",
                  "f=2kHz，采样率8kHz，带通欠采样时会怎样？"]:
            with self.subTest(q=q):
                ans = solve(q)
                self.assertTrue(ans is None or "③" not in ans["text"])

    def test_not_a_unique_frequency(self):
        reverse = solve("混叠频率为3kHz，采样率为8kHz，求原频率")["text"]
        self.assertIn("不能唯一确定", reverse)
        upper = solve("最高频率5kHz，采样率8kHz，求混叠频率")["text"]
        self.assertIn("单音频率", upper)
        self.assertNotIn("3000 Hz", upper)

    def test_hint_hides_answers(self):
        for q in ["x=[11,17,21] 求DFT", "X=[12,13,17,12] 求IDFT", "x=[1,12] 求能量",
                  "x=[1,3] h=[2,-5] 求循环卷积", "5kHz单音以8kHz采样，混叠到多少Hz",
                  "最高频率3400Hz，最低采样率是多少？", "采样率8000Hz，求奈奎斯特频率"]:
            with self.subTest(q=q):
                txt = solve(q, "hint")["text"]
                self.assertIn("先", txt)
                self.assertNotRegex(txt, r"≈|③|[0-9]{2}|Hz|结果|答案")
        self.assertNotIn("≈", solve("x=[11,17,21] 求DFT，先给提示")["text"])


if __name__ == "__main__":
    unittest.main()

