"""Offline DSP tests. Synthetic clean signals are used only for assertions."""
import json
from pathlib import Path
import sys
import unittest

import numpy as np
from scipy import signal

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from speech.dsp import DataError
from speech.voice_dsp import PITCH_NOTE, enhance, pitch


def fixture(fs=16000):
    """Two vowel-like harmonics with different pitch, modest vibrato and a pause."""
    spans = [[.25, .98], [1.3, 2.25]]
    x = np.zeros(round(2.7*fs))
    t = np.arange(len(x))/fs
    for (start, end), f in zip(spans, (123., 215.)):
        inside = (t>=start) & (t<end)
        a = t[inside]
        phase = 2*np.pi*f*a + .45*np.sin(2*np.pi*4*a)
        x[inside] = signal.windows.tukey(len(a), .14) * (
            .23*np.sin(phase) + .13*np.sin(2*phase) + .08*np.sin(3*phase))
    return x, t, spans


def improvement(y, x, target):
    return 10 * np.log10(np.sum((x-target)**2)/np.sum((y-target)**2))


class Enhancement(unittest.TestCase):
    def check(self, x, fs, spans):
        before = x.copy()
        y, info = enhance(x, fs, spans)
        np.testing.assert_array_equal(x, before)
        self.assertEqual(y.shape, x.shape)
        self.assertEqual(y.dtype, np.float64)
        self.assertTrue(np.isfinite(y).all())
        self.assertIs(type(info["applied"]), bool)
        self.assertTrue(info["method"])
        self.assertTrue(info["detail"])
        self.assertFalse(set(info["detail"]) & set(":;：；"))
        self.assertNotIn("snr",json.dumps(info, allow_nan=False).lower())
        if info["applied"]:
            self.assertLessEqual(np.max(abs(y)),min(np.max(abs(x)),32767/32768) + 1e-12)
        else:
            np.testing.assert_array_equal(y, x)
        return y, info

    def test_known_reference_hum_and_white_noise(self):
        for fs in (8000,11025,16000,22050,44100,48000):
            clean, t, spans = fixture(fs)
            noise = np.random.default_rng(fs).normal(size=len(t))
            for hum in (50,60):
                with self.subTest(fs=fs, hum=hum):
                    x = clean + .034*np.cos(2*np.pi*hum*t + .6) + .019*noise
                    y, info = self.check(x, fs, spans)
                    self.assertTrue(info["applied"])
                    self.assertEqual(info["steady_hum_hz"],hum)
                    self.assertTrue(info["wiener"])
                    self.assertGreater(improvement(y, x, clean),6.)

    def test_stationary_broadband_and_low_rumble(self):
        clean, t, spans = fixture()
        z = np.random.default_rng(4321).normal(size=len(t))
        for name, noise in [
                ("白噪声",.035*z), ("有色噪声",.014*signal.lfilter([1],[1,-.89],z)),
                ("低频",.14*np.sin(2*np.pi*27*t)+.04)]:
            with self.subTest(case=name):
                x = clean+noise
                y, info = self.check(x,16000,spans)
                self.assertTrue(info["applied"])
                self.assertGreater(improvement(y, x, clean),3.)
                if name=="低频":
                    self.assertEqual(info["highpass_hz"],55)

    def test_do_not_touch_clean_or_very_quiet_speech(self):
        x, t, spans = fixture()
        for level in (1.,.001):
            for hiss in (0.,1e-6):
                with self.subTest(level=level,hiss=hiss):
                    clean = x*level + hiss*np.sin(2*np.pi*2200*t)
                    _, info = self.check(clean,16000,spans)
                    self.assertFalse(info["applied"])

    def test_skip_noise_only_absent_or_doubtful_voice(self):
        x, t, spans = fixture()
        rng = np.random.default_rng(8043)
        for samples, events in [(np.zeros_like(x),spans),(.05*rng.normal(size=len(t)),spans),
                                (x,[]),(x,None),(x,[[.3,.33]]),(x,[[4,5]])]:
            with self.subTest(events=events):
                _, info = self.check(samples,16000,events)
                self.assertFalse(info["applied"])

    def test_no_reliable_noise_baseline(self):
        x, t, spans = fixture()
        noise = np.random.default_rng(52).normal(size=len(t))*.016
        whole = [[0,len(t)/16000]]
        _, info = self.check(x+noise,16000,whole)
        self.assertFalse(info["applied"])
        self.assertIn("不足",info["detail"])
        noise[t<1.] *= .02
        _, info = self.check(x+noise,16000,spans)
        self.assertFalse(info["applied"])
        self.assertIn("变化",info["detail"])
        y, info = self.check(x + .19*np.sin(2*np.pi*21*t),16000,whole)
        self.assertTrue(info["applied"])
        self.assertFalse(info["wiener"])
        self.assertLess(np.mean((y-x)**2),.0001)

    def test_interrupted_tone_is_not_a_continuous_hum(self):
        x, t, spans = fixture()
        y, info = self.check(x + .065*np.sin(2*np.pi*50*t)*(t<1.23),16000,spans)
        self.assertIsNone(info.get("steady_hum_hz"))
        self.assertEqual(y.shape, x.shape)

    def test_preserve_length_and_peak_even_at_odd_lengths(self):
        x, t, spans = fixture(44100)
        a = (x + .072*np.cos(2*np.pi*50*t) + .025*np.cos(2*np.pi*810*t))[:-123]
        a = a / np.max(abs(a)) * 1.05
        y, info = self.check(a,44100,spans)
        self.assertTrue(info["applied"])
        again, second = self.check(a,44100,spans)
        np.testing.assert_array_equal(again, y)
        self.assertEqual(info,second)

    def test_validation_and_shortest_recording(self):
        x = np.zeros(2000)
        for func in (enhance,pitch):
            for samples, fs, spans in [(x[:-1],8000,[]),(x,7999,[]),(x,48001,[]),
                                       (np.full_like(x,np.nan),8000,[]),
                                       (np.stack((x,x)),8000,[]),(x,8000,[[np.nan,.21]])]:
                with self.subTest(func=func.__name__,fs=fs),self.assertRaises(DataError):
                    func(samples,fs,spans)
        self.check(x,8000,[[0,.25]])
        t, hz = pitch(x,8000,[[0,.25]])
        self.assertEqual(len(t),21)
        self.assertTrue(np.isnan(hz).all())


class Pitch(unittest.TestCase):
    def test_pure_tones_and_measurement_range(self):
        self.assertIn("YIN",PITCH_NOTE)
        self.assertIn("65",PITCH_NOTE)
        self.assertIn("500",PITCH_NOTE)
        for fs in (8000,22050,48000):
            t = np.arange(fs)/fs
            for hz in (65.,86.42,127.5,181.,235.6,440.,500.):
                with self.subTest(fs=fs, frequency=hz):
                    x = .25*np.sin(2*np.pi*hz*t)
                    centers,f0 = pitch(x,fs,[[0,1]])
                    self.assertTrue(np.all(np.diff(centers)>0))
                    np.testing.assert_allclose(np.diff(centers),.01,atol=1e-10)
                    self.assertEqual(centers.shape,f0.shape)
                    measured = f0[np.isfinite(f0)]
                    self.assertGreater(len(measured),.8*len(f0))
                    self.assertTrue(np.all((measured>=65)&(measured<=500)))
                    self.assertLess(np.median(abs(measured-hz)),.25)
            for hz in (50.,60.,510.,880.):
                with self.subTest(fs=fs, excluded=hz):
                    _,f0 = pitch(.25*np.sin(2*np.pi*hz*t),fs,[[0,1]])
                    self.assertFalse(np.isfinite(f0).any())

    def test_missing_fundamental_and_gliding_pitch(self):
        t = np.arange(32000)/16000
        f = 146.
        x = .23*np.sin(4*np.pi*f*t) + .18*np.sin(6*np.pi*f*t)
        _,f0 = pitch(x,16000,[[0,2]])
        self.assertLess(abs(np.nanmedian(f0)-f),.2)
        chirp = .22*np.sin(2*np.pi*(100*t+40*t**2))
        centers,f0 = pitch(chirp,16000,[[0,2]])
        self.assertGreater(np.mean(np.isfinite(f0)),.95)
        self.assertLess(np.nanmedian(abs(f0-(100+80*centers))),1.)

    def test_no_estimate_during_gaps_or_noise(self):
        x,t,spans = fixture()
        z = np.random.default_rng(103).normal(size=len(t))
        for samples in (np.zeros_like(x),.05*z):
            _,f0 = pitch(samples,16000,spans)
            self.assertTrue(np.isnan(f0).all())
        group,hz = pitch(x,16000,[])
        self.assertEqual((group.size,hz.size),(0,0))
        y = x+.02*z
        centers,f0 = pitch(y,16000,spans)
        allowed = np.zeros_like(centers,dtype=bool)
        for (start,end),expected in zip(spans,[123.,215.]):
            here = (centers>=start)&(centers<=end)
            allowed |= here
            self.assertGreater(np.mean(np.isfinite(f0[here])),.75)
            self.assertAlmostEqual(float(np.nanmedian(f0[here])),expected,delta=1.5)
        self.assertTrue(np.isnan(f0[~allowed]).all())
        again,repeated = pitch(y,16000,spans)
        np.testing.assert_array_equal(again,centers)
        np.testing.assert_array_equal(repeated,f0)


if __name__=="__main__":
    unittest.main(verbosity=2)
