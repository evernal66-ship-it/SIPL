"""Offline, known-waveform controls for the playback recommendation. No model requests."""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np
from scipy import signal

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from speech import acoustics, activity, advisor, dsp, sound_events
from speech.engine import DEMO_FILE, DEMO_REF, Options, Session


def fixture(fs=16000):
    """Two synthetic voiced intervals with distinct harmonics and gentle vibrato."""
    spans = [[.25,.98],[1.3,2.25]]
    x = np.zeros(round(2.7*fs))
    t = np.arange(len(x))/fs
    for (a,b),f in zip(spans,(123.,215.)):
        m = (t>=a)&(t<b)
        phi = 2*np.pi*f*t[m]+.45*np.sin(2*np.pi*4*t[m])
        x[m] = signal.windows.tukey(m.sum(),.14)*(
            .23*np.sin(phi)+.13*np.sin(2*phi)+.08*np.sin(3*phi))
    return x,t,spans


def session(x, fs=16000, *, spans=None, labels=()):
    s = Session(dsp.write_wav(dsp.pcm16(x),fs),options=Options(mode='blind')).plan()
    if spans is not None:
        # Hold the VAD intervals constant when testing DSP independently of the classifier.
        v,_ = activity.detect([],fs,course=True)
        dt = sum(b-a for a,b in spans)
        v.update(status='detected' if spans else 'none',intervals=spans,duration_s=dt,
                 percent=100*dt/s.audio.seconds,note='')
        env = dict(status='ok',note='',windows=[dict(label=x) for x in labels])
        with patch.object(activity,'detect',return_value=(v,np.empty(0))), \
                patch.object(sound_events,'analyze',return_value=env):
            _ = s.acoustics
    return s


def improvement(y, x, clean):
    # The fixture is kept outside the engine. No reference goes into its decision.
    return 10*np.log10(np.sum((x-clean)**2)/np.sum((y.astype(float)/32768-clean)**2))


class AdvisorTests(unittest.TestCase):
    def check(self,s):
        ac = s.acoustics
        frozen = [s.audio.x,s.filtered.pcm,s.selected.pred.active,s.selected.pred.events]
        if ac.enhanced is not None:
            frozen.append(ac.enhanced)
        before = [x.copy() for x in frozen]
        state = (s.best,len(s.trials),len(s.trace),s.options,s.stop,
                 json.dumps(ac.info,allow_nan=False))
        a = advisor.assess(s)
        self.assertEqual(state,(s.best,len(s.trials),len(s.trace),s.options,s.stop,
                                 json.dumps(ac.info,allow_nan=False)))
        for old,actual in zip(before,frozen):
            np.testing.assert_array_equal(actual,old)
        d = a.info
        self.assertEqual(d,json.loads(json.dumps(d,allow_nan=False)))
        self.assertFalse({'input_sha256','run_id','note','samples','transcript'} & d.keys())
        self.assertNotIn('snr',json.dumps(d).lower())
        self.assertTrue(3<=len(d['steps'])<=5)
        self.assertTrue(all(d[k] for k in ('profile','label','reason','headline','next','name')))
        tracks = dict(original=dsp.pcm16(s.audio.x),filtered=s.filtered.pcm,
                      enhanced=ac.enhanced,adaptive=a.alternative)
        self.assertEqual(a.pcm.shape,s.audio.x.shape)
        self.assertEqual(a.pcm.dtype,np.int16)
        np.testing.assert_array_equal(a.pcm,tracks[d['selected']])
        rows = {r['key']:r for r in d['trials']}
        self.assertEqual(len(rows),len(d['trials']))
        self.assertTrue(rows[d['selected']]['eligible'])
        self.assertTrue(all(r['reason'] for r in rows.values()))
        self.assertEqual('adaptive' in rows,a.alternative is not None)
        if a.alternative is not None:
            self.assertEqual(a.alternative.shape,s.audio.x.shape)
            self.assertEqual(a.alternative.dtype,np.int16)
        if d['selected']=='adaptive':
            self.assertIs(a.alternative,a.pcm)
        # Independent level calculation from the actual int16 bytes on a common time mask.
        mask = np.zeros(len(a.pcm),dtype=bool)
        for start,end in ac.info['voice']['intervals']:
            mask[round(start*s.audio.fs):round(end*s.audio.fs)] = True
        for key,row in rows.items():
            wave = tracks[key].astype(float)/32768
            self.assertEqual(row['clip'],np.count_nonzero(np.abs(wave)>=.999))
            for k,y in [('rms_dbfs',wave),('speech_dbfs',wave[mask]),
                        ('pause_dbfs',wave[~mask] if mask.any() and (~mask).sum()>=s.audio.fs*.1 else [])]:
                if not len(y) or not np.any(y):
                    self.assertIsNone(row[k])
                else:
                    self.assertAlmostEqual(row[k],10*np.log10(np.mean(y*y)),delta=1.e-5)
            if row['change_db'] is not None:
                self.assertAlmostEqual(row['change_db'],rows['original']['pause_dbfs']-row['pause_dbfs'],places=5)
            if row['voice_delta_db'] is not None:
                self.assertAlmostEqual(row['voice_delta_db'],row['speech_dbfs']-rows['original']['speech_dbfs'],places=5)
        return a

    def test_course_output_and_scoring_are_independent(self):
        for mode,target in [('fixed',66.26),('compare',82.70)]:
            s = Session(DEMO_FILE.read_bytes(),DEMO_REF.read_bytes(),Options(mode=mode)).plan()
            self.assertEqual(round(s.selected.grade['score'],2),target)
            d = self.check(s).info
            self.assertEqual((d['profile'],d['selected']),('course','filtered'))
            self.assertEqual(round(s.selected.grade['score'],2),target)
            self.assertEqual(len(s.frames.time),251)

    def test_reading_real_local_models_and_parallel_determinism(self):
        s = Session(acoustics.SAMPLE.read_bytes(),options=Options(mode='blind')).plan()
        a = self.check(s)
        self.assertEqual(a.info['profile'],'mixed')
        self.assertEqual(a.info['selected'],'enhanced')
        self.assertIsNone(s.selected.grade)
        self.assertIsNotNone(a.alternative)
        self.assertGreater(next(t for t in a.info['trials'] if t['key']=='enhanced')['change_db'],10.)
        with ThreadPoolExecutor(max_workers=2) as pool:
            again = list(pool.map(advisor.assess,[s,s]))
        for other in again:
            self.assertEqual(a.info,other.info)
            self.assertEqual(a.pcm.tobytes(),other.pcm.tobytes())
            self.assertEqual(a.alternative.tobytes(),other.alternative.tobytes())

    def test_silence_bias_and_short_quiet_inputs(self):
        for x,profile in [(np.zeros(2000),'silent'),(np.full(2000,.3),'steady'),
                          (np.random.default_rng(3).normal(0,.0001,2001),'quiet')]:
            a = self.check(session(x,8000))
            self.assertEqual(a.info['selected'],'original')
            self.assertEqual(a.info['profile'],profile)
            self.assertIsNone(a.alternative)

    def test_pure_tone_is_preserved_even_inside_the_course_bands(self):
        t = np.arange(32000)/16000
        for f in [49.75,50.,440.,1100.,1100.25,1499.125]:
            x = .43*np.sin(2*np.pi*f*t)
            s = session(x)
            if f!=440:
                self.assertTrue(s.filtered.frequencies)
            a = self.check(s)
            self.assertEqual((a.info['profile'],a.info['selected']),('steady','original'))
            self.assertIsNone(a.alternative)

    def test_no_hallucinated_gain_on_clean_or_clipped_speech(self):
        clean,t,spans = fixture()
        for x in (clean,clean*.0001,np.clip(clean*6,-1,1)):
            a = self.check(session(x,spans=spans))
            self.assertEqual(a.info['selected'],'original')
            if np.any(abs(x)>=1):
                self.assertIn('满幅',a.info['reason'])

    def test_model_unavailable_is_not_counted_as_silence(self):
        clean,_,_ = fixture()
        with patch.object(activity,'confidence',side_effect=ValueError('test only')):
            a = self.check(session(clean))
        self.assertEqual((a.info['profile'],a.info['selected']),('unknown','original'))
        self.assertIn('不可用',a.info['reason'])

    def test_music_and_no_speech_take_priority_over_notch(self):
        clean,t,spans = fixture()
        # 1120 Hz spans exactly 3024 periods in 2.7 s, above the course peak threshold.
        x = clean+.2*np.cos(2*np.pi*1120*t)
        for v,labels,profile in [(spans,['音乐','音乐','说话声'],'music'),([],[],'other')]:
            s = session(x,spans=v,labels=labels)
            self.assertTrue(s.filtered.frequencies)
            a = self.check(s)
            self.assertEqual((a.info['profile'],a.info['selected']),(profile,'original'))

    def test_no_comparable_pauses_or_speech_only_tones(self):
        clean,t,spans = fixture()
        voice = ((t>=.25)&(t<.98))|((t>=1.3)&(t<2.25))
        x = clean+.36*voice*np.cos(2*np.pi*1120*t)
        for intervals in [spans,[[0,2.7]]]:
            s = session(x,spans=intervals)
            self.assertTrue(s.filtered.frequencies)
            a = self.check(s)
            self.assertEqual(a.info['selected'],'original')
            self.assertIsNone(a.alternative)

    def test_known_stationary_lines_not_on_fft_bins(self):
        for fs in (8000,11025,48000):
            clean,t,spans = fixture(fs)
            y = clean+.08*np.cos(2*np.pi*49.87*t+.3)+.1*np.sin(2*np.pi*1090.16*t)
            s = session(y,fs,spans=spans)
            a = self.check(s)
            self.assertEqual(a.info['selected'],'adaptive')
            np.testing.assert_allclose(sorted(a.info['stable_frequencies']),[49.87,1090.16],atol=.02)
            self.assertGreater(improvement(a.pcm,y,clean),15.)
            self.assertIsNone(s.selected.grade)

    def test_white_noise_full_and_light_candidates(self):
        clean,t,spans = fixture()
        noisy = clean+.032*np.random.default_rng(87).normal(size=len(t))
        a = self.check(session(noisy,spans=spans))
        self.assertEqual(a.info['selected'],'enhanced')
        self.assertIsNotNone(a.alternative)
        self.assertGreater(improvement(a.pcm,noisy,clean),3.)
        self.assertGreater(improvement(a.alternative,noisy,clean),1.)

    def test_less_automatic_gain_when_full_processing_changes_strong_frames(self):
        clean,t,spans = fixture()
        noise = np.random.default_rng(6).normal(size=len(t))
        gentle = self.check(session(clean+.018*noise,spans=spans))
        louder = clean+.12*noise
        cautious = self.check(session(louder,spans=spans))
        self.assertEqual(cautious.info['selected'],'adaptive')
        self.assertNotEqual(gentle.info['alternative_method'],cautious.info['alternative_method'])
        rows = {r['key']:r for r in cautious.info['trials']}
        self.assertFalse(rows['enhanced']['eligible'])
        self.assertLess(rows['adaptive']['strong_change_percent'],rows['enhanced']['strong_change_percent'])
        self.assertGreater(improvement(cautious.pcm,louder,clean),1.)

    def test_tone_present_only_with_voice_kept_by_alternative(self):
        clean,t,spans = fixture()
        mask = ((t>=.25)&(t<.98))|((t>=1.3)&(t<2.25))
        wanted = clean+.33*np.sin(2*np.pi*1120*t)*mask
        x = wanted+.015*np.random.default_rng(42).normal(size=len(t))
        s = session(x,spans=spans)
        a = self.check(s)
        self.assertEqual(s.filtered.frequencies,(1120.0,))
        self.assertEqual(a.info['selected'],'adaptive')
        self.assertIn('跳过课程陷波',a.info['alternative_method'])
        self.assertEqual(a.info['stable_frequencies'],[])
        self.assertGreater(improvement(a.pcm,x,wanted),1.)
        self.assertLess(improvement(s.filtered.pcm,x,wanted),0.)

    def test_stereo_opposite_channels_and_full_scale_negative_sample(self):
        clean,_,_ = fixture(11025)
        clean[1234] = -1.
        both = np.column_stack((clean,-.96*clean))
        s = session(both,11025)
        self.assertEqual(s.audio.channel_pick,1)
        a = self.check(s)
        self.assertEqual(a.info['selected'],'original')
        self.assertEqual(a.info['trials'][0]['clip'],1)
        self.assertTrue(any('左声道' in m for m in a.info['cautions']))

    def test_interrupted_tone_must_not_be_subtracted_continuously(self):
        clean,t,spans = fixture()
        x = clean+.21*np.cos(2*np.pi*1070*t)*(t<1.3)
        a = self.check(session(x,spans=spans))
        self.assertEqual(a.info['selected'],'original')
        self.assertEqual(a.info['stable_frequencies'],[])

    def test_volume_only_and_muted_voice_cannot_win(self):
        clean,t,spans = fixture()
        x = clean+.025*np.random.default_rng(12).normal(size=len(t))
        mask,quiet = advisor._masks(len(x),16000,spans)
        old = advisor._evidence(dsp.pcm16(x),'a','original',16000,mask,None)
        guard = advisor._protection(x,16000,mask,quiet,[])
        for candidate in [x*.72,x*.19,x*0.,x*np.where(mask,.4,.2)]:
            y = dsp.pcm16(candidate)
            row = advisor._evidence(y,'b','adaptive',16000,mask,old)
            msg = advisor._compare(row,y,guard,quiet,[])
            self.assertTrue(msg)
            self.assertFalse(row['eligible'])


if __name__=='__main__':
    unittest.main(verbosity=2)
