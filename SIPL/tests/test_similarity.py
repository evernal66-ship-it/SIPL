"""同一录音内的声学检索。只用人工构造信号及随包合成朗读样例。"""
import json
from pathlib import Path
import sys
import unittest

import numpy as np
from scipy import signal

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from speech import dsp, similarity


def tone(t, hz=240., rate=1.5):
    return .25*np.sin(2*np.pi*hz*t)*(.1+.9*np.sin(2*np.pi*rate*t)**2)


def batch(clips, fs):
    bounds = np.cumsum([0]+[len(c) for c in clips])/fs
    return similarity.find_matches(np.concatenate(clips), fs,
                                   list(zip(bounds[:-1],bounds[1:])))["matches"]


class Similarity(unittest.TestCase):
    def test_empty_silent_and_uninformative_segments(self):
        for fs in (8000,16000):
            t = np.arange(fs*2)/fs
            for spans in (None, [], [[0,1]], [[0,1],[1,1.09]], [[0,1],[.3,1.3]]):
                self.assertEqual(similarity.find_matches(tone(t),fs,spans)["matches"], [])
            spans = [[0,1],[1,2]]
            noise = np.random.default_rng(21).normal(size=len(t))
            for x in ([], np.zeros_like(t), np.full_like(t,.3), noise/65536, .03*noise,
                      tone(t)*1e-5, tone(t)*(t%1<.02)):
                self.assertEqual(similarity.find_matches(x,fs,spans)["matches"], [])

    def test_invalid_signal(self):
        x = np.zeros(16000)
        for data, fs in ((x,7999),(x,48001),(x,8000.5),(np.stack([x,x]),8000),
                         (np.full_like(x,np.nan),8000)):
            with self.subTest(fs=fs), self.assertRaises(dsp.DataError):
                similarity.find_matches(data,fs,[[0,1],[1,2]])

    def test_short_white_noise_does_not_form_tone_matches(self):
        rng = np.random.default_rng(97)
        clips = [.03*rng.normal(size=round(.12*44100)) for _ in range(40)]
        self.assertEqual(batch(clips,44100),[])

    def test_indices_survive_skips_and_overlap(self):
        t = np.arange(16000)/8000
        x = np.tile(tone(t), 2)
        spans = [[0,.08],[0,2],[-1,1],[.1,1.5], [np.nan,3],[],[3,2],[2,4],[4,6]]
        rows = similarity.find_matches(x,8000,spans)["matches"]
        self.assertEqual([(r["index"],r["other"]) for r in rows], [(2,8),(4,8),(8,2)])
        self.assertEqual(rows[0]["cosine"],1.)

    def test_contract_unit_length_and_purity(self):
        x = np.tile(tone(np.arange(8000)/8000),3)
        spans = np.array([[0,1],[1,2],[2,3]],float)
        original, bounds = x.copy(), spans.copy()
        result = similarity.find_matches(x,8000,spans)
        np.testing.assert_array_equal(x,original)
        np.testing.assert_array_equal(spans,bounds)
        self.assertEqual(result,similarity.find_matches(x,8000,spans))
        self.assertEqual(json.loads(json.dumps(result,allow_nan=False)),result)
        self.assertEqual(result["dimension"],180)
        vector = similarity._describe(x[:8000],similarity._filterbank())
        self.assertEqual(vector.shape,(result["dimension"],))
        self.assertAlmostEqual(float(np.linalg.norm(vector)),1.)
        self.assertIn("梅尔",result["method"])
        self.assertIn("本次",result["note"])
        for term in ("身份","文字","正确率","神经","置信度","概率"):
            self.assertNotIn(term,result["method"]+result["note"])
        self.assertEqual([r["other"] for r in result["matches"]],[2,1,1])
        for row in result["matches"]:
            self.assertEqual(set(row),{"index","other","cosine"})
            self.assertIs(type(row["cosine"]),float)
            self.assertEqual(row["cosine"],1.)

    def test_negative_cosine_is_not_a_probability(self):
        t = np.arange(16000)/8000
        rows = batch([.25*np.sin(2*np.pi*f*t) for f in (180,980)],8000)
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[0]["cosine"],rows[1]["cosine"])
        self.assertTrue(-1. <= rows[0]["cosine"] < 0.)

    def test_same_tone_tie_is_stable_under_gain_changes(self):
        x = .2*np.sin(2*np.pi*156*np.arange(8000)/8000)
        rows = batch([x*f for f in (1.,-.5,.13,.17)],8000)
        self.assertEqual([r["other"] for r in rows],[2,1,1,1])
        self.assertTrue(all(r["cosine"]==1. for r in rows))

    def test_relative_rhythm_gain_polarity_quantization_and_padding(self):
        for fs in (8000,11025,16000,22050,44100,48000):
            with self.subTest(fs=fs):
                t = np.arange(2*fs)/fs
                a, b = tone(t), tone(t,rate=.7)
                c = np.pad(dsp.pcm16(-.03*a)/32768.,(round(.07*fs),round(.14*fs)))
                rows = batch([a,b,c],fs)
                self.assertEqual(len(rows),3)
                self.assertEqual((rows[0]["other"],rows[2]["other"]),(3,1))
                self.assertGreater(rows[0]["cosine"],.99)
                self.assertLess(batch([a,b],fs)[0]["cosine"],.9)

    def test_internal_pause_position_matters(self):
        t = np.arange(16000)/8000
        x = .25*np.sin(2*np.pi*180*t)
        mid, early = x*((t<.8)|(t>1.2)), x*((t<.3)|(t>.7))
        rows = batch([mid,early,np.pad(-.04*mid,(560,1120))],8000)
        self.assertEqual(rows[0]["other"],3)
        self.assertGreater(rows[0]["cosine"],.99)
        self.assertLess(rows[1]["cosine"],.8)

    def test_pitch_order_with_same_average_spectrum(self):
        t = np.arange(32000)/16000
        a,b = [.2*np.sin(2*np.pi*f*t) for f in (151,363)]
        up,down = np.where(t<1,a,b),np.where(t<1,b,a)
        noisy = -.23*up+.003*np.random.default_rng(100).normal(size=len(t))
        rows = batch([up,down,noisy],16000)
        self.assertEqual(rows[0]["other"],3)
        self.assertGreater(rows[0]["cosine"],.98)
        self.assertLess(rows[1]["cosine"],.5)

    def test_repeated_reading_across_noise_types(self):
        # 使用固定切点排除人声检测版本的影响。只检验同一音频副本是否相互接近。
        wav = dsp.read_wav((ROOT/"speech"/"models"/"reading.wav").read_bytes())
        spans = [[.514,1.374],[1.762,4.542],[5.634,7.358],[8.45,8.99],[9.378,11.358]]
        clips = [wav.x[round(a*wav.fs):round(b*wav.fs)] for a,b in spans]
        for kind in ("none","white","colored","hum"):
            with self.subTest(noise=kind):
                copies = []
                for i,clip in enumerate(clips):
                    noise = np.random.default_rng(123+i).normal(size=clip.size)
                    if kind=="colored":
                        noise = signal.lfilter([1.],[1.,-.88],noise)
                    if kind=="hum":
                        noise = np.cos(2*np.pi*50*np.arange(clip.size)/wav.fs)
                    noise *= np.linalg.norm(clip)/np.linalg.norm(noise)/np.sqrt(10)
                    altered = -.25*(clip if kind=="none" else clip+noise)
                    copies.append(np.pad(dsp.pcm16(altered)/32768.,
                                         (round(.07*wav.fs),round(.14*wav.fs))))
                rows = batch(clips+copies,wav.fs)
                self.assertEqual([r["other"] for r in rows],[6,7,8,9,10,1,2,3,4,5])
                for row in rows:
                    self.assertEqual(row["cosine"],round(row["cosine"],6))
                    self.assertTrue(-1. <= row["cosine"] <= 1.)
                    if kind=="none":
                        self.assertGreater(row["cosine"],.99)


if __name__=="__main__":
    unittest.main(verbosity=2)
