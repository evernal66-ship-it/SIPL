"""Local Mandarin ASR with the built-in synthetic reading. No user recordings."""
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
import json
import math
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import Mock, patch

import numpy as np
from scipy import signal

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from speech import dsp
from speech import transcribe as asr
from speech.engine import DEMO_FILE, DEMO_REF, Session

READING = asr.FOLDER.parent / 'reading.wav'
LINES = ['同学们好今天我们来分析一段新的录音', '请注意中间的停顿', '最后比较处理前后的声音']


def session_for(samples, fs=16000):
    return Session(dsp.write_wav(dsp.pcm16(samples), fs))


class MandarinTests(unittest.TestCase):
    def assert_empty(self, r, *allowed):
        self.assertIn(r['status'], allowed)
        self.assertEqual(r['text'], '')
        self.assertEqual(r['segments'], [])
        self.assertTrue(r['note'])

    def assert_draft(self, result, seconds, reference):
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['language'], 'zh')
        self.assertEqual(result['model'], asr.MODEL_NAME)
        self.assertTrue(result['segments'])
        self.assertTrue(result['note'])
        txt = result['text'].replace('\n', '')
        self.assertGreaterEqual(SequenceMatcher(None, reference, txt).ratio(), .90)
        self.assertEqual(result['text'], '\n'.join(x['text'] for x in result['segments']))
        end = 0.
        for row in result['segments']:
            self.assertLessEqual(end, row['start'])
            self.assertLess(row['start'], row['end'])
            self.assertLessEqual(row['end'], seconds)
            self.assertRegex(row['text'], r'^[\u3400-\u9fff]+$')
            end = row['end']
        self.assertEqual(result, json.loads(json.dumps(result, allow_nan=False)))

    def test_offline_reading_and_no_course_state_changes(self):
        run = Session(READING.read_bytes()).plan()
        samples = run.audio.x.copy()
        before = run.report(legacy=True)
        attributes = set(vars(run))
        with patch.object(socket.socket, 'connect', side_effect=AssertionError('offline only')) as net:
            output = asr.recognize(run)
            net.assert_not_called()
        self.assert_draft(output, run.audio.seconds, ''.join(LINES))
        self.assertEqual(len(output['segments']), 3)
        for seg, (a, b) in zip(output['segments'], [(0,5), (5,8), (8,12)]):
            self.assertGreaterEqual(seg['start'], a)
            self.assertLessEqual(seg['end'], b)
        np.testing.assert_array_equal(run.audio.x, samples)
        self.assertEqual(run.report(legacy=True), before)
        self.assertEqual(set(vars(run)), attributes)
        self.assertNotIn('同学们', json.dumps(run.report(legacy=True), ensure_ascii=False))

    def test_reordered_parallel_inputs_are_independent(self):
        x = dsp.read_wav(READING.read_bytes()).x
        a, b = x[5*16000:8*16000], x[8*16000:12*16000]
        def different(order):
            return (np.concatenate((a,b)), LINES[1]+LINES[2]) if order else (
                np.concatenate((b,a)), LINES[2]+LINES[1])
        rates = [8000, 44100, 48000]
        runs, expected = [], []
        for index, fs in enumerate(rates):
            samples, text = different(index % 2)
            g = math.gcd(16000, fs)
            runs.append(session_for(signal.resample_poly(samples, fs//g, 16000//g), fs))
            expected.append(text)
        with ThreadPoolExecutor(max_workers=2) as pool:
            answers = list(pool.map(asr.recognize, runs))
        for r, s, ref in zip(answers, runs, expected):
            self.assert_draft(r, s.audio.seconds, ref)
        self.assertNotEqual(answers[0]['text'], answers[1]['text'])

    def test_synthetic_course_never_claims_to_recognize_words(self):
        with patch.object(asr, '_infer') as model:
            for ref in [None, DEMO_REF.read_bytes()]:
                run = Session(DEMO_FILE.read_bytes(), ref).plan()
                self.assert_empty(asr.recognize(run), 'no_speech')
            model.assert_not_called()

    def test_tones_and_silence_never_load_model(self):
        t = np.arange(32000) / 16000
        with patch.object(asr, '_infer') as model:
            for x in [np.zeros(4000), np.ones(16000)*.02, np.sin(2*np.pi*440*t)*.25,
                      np.sin(2*np.pi*330*t)*np.sin(2*np.pi*2*t)**2*.25]:
                self.assert_empty(asr.recognize(session_for(x)), 'no_speech')
            model.assert_not_called()

    def test_white_noise_clicks_and_sweeps_have_no_text(self):
        t = np.arange(48000) / 16000
        for x in [np.random.default_rng(81).normal(0, .12, len(t)),
                  signal.chirp(t, 140, 3, 1200)*.25, np.repeat([.1,-.1,.2,-.05], 12000)]:
            self.assert_empty(asr.recognize(session_for(x)), 'no_speech', 'uncertain')

    def test_lightweight_description_and_invalid_local_files(self):
        with patch.object(asr, '_backend') as init:
            self.assertTrue(asr.describe()['available'])
            with patch.object(asr, 'MODEL', asr.FOLDER / 'intentionally_missing.onnx'):
                self.assertFalse(asr.describe()['available'])
                self.assert_empty(asr.recognize(Session(READING.read_bytes())), 'unavailable')
            init.assert_not_called()
        with self.assertRaises(ValueError):
            asr._backend(asr.TOKENS, asr.TOKENS)

    def test_unsupported_characters_low_scores_and_no_spurious_fillers(self):
        spans = [[.25, 1.5], [2.1, 3.9]]
        for bad in [[(.35, '', -.01)], [(.4, '学', -2.), (.7, '习', -1.)],
                    [(.38 + .14*i, '丁', -.01) for i in range(5)], [(3., '言', -.05)]]:
            rows, gap = asr._segments(bad, spans, 4.)
            self.assertEqual(rows, [])
            self.assertTrue(gap)
        rows, gap = asr._segments([(.5, '学', -.02), (.9, '习', -.03), (2.5, '', -.01)], spans, 4.)
        self.assertEqual([r['text'] for r in rows], ['学习'])
        self.assertTrue(gap)

    def test_ctc_repeats_weakened_and_invalid_subwords(self):
        vocab = [line.rsplit(' ',1)[0] for line in asr.TOKENS.read_text('utf8').splitlines()]
        # Adjacent duplicates collapse. Blanks interrupt runs. A split byte group
        # decodes only after its final piece; partial bytes never become a word.
        enc = {v:k for k,v in asr._BYTES.items()}
        pieces = ''.join(enc[i] for i in '析'.encode('utf8'))
        split = [vocab.index('▁'+pieces[0])] + [vocab.index(c) for c in pieces[1:]]
        ids = [3,3,0,3,0,*split,0,split[0],0,2,0]
        scores = np.full((len(ids),len(vocab)), -50.)
        scores[np.arange(len(ids)), ids] = 0.
        chars = list(asr._characters(scores, vocab))
        self.assertEqual([entry[1] for entry in chars], ['的','的','析','',''])
        self.assertEqual(chars[1][0], .12)

    def test_bad_backend_isolated_and_no_local_path_exposed(self):
        run = Session(READING.read_bytes())
        with patch.object(asr, '_infer', side_effect=RuntimeError('private-data-path')):
            error = asr.recognize(run)
            self.assert_empty(error, 'unavailable')
            self.assertNotIn('private-data-path', str(error))
        with patch.object(asr.activity, 'detect', return_value=({'status':'unavailable'}, [])):
            self.assert_empty(asr.recognize(run), 'unavailable')
        bad = Mock()
        bad.run.return_value = (np.full((1,3,1000), np.nan), np.array([3]))
        with patch.object(asr, '_backend', return_value=(bad, [None]*1000)):
            self.assert_empty(asr.recognize(run), 'unavailable')

    def test_frame_shapes_and_long_caption_bounds(self):
        for n in [4000, 8081, 16500, 480000]:
            x = np.zeros(n, dtype=np.float32)
            fbank = asr._fbank(x)
            self.assertEqual(fbank.shape, ((n+80)//160,80))
            self.assertTrue(np.isfinite(fbank).all())
            self.assertEqual(fbank.dtype, np.float32)
        phrase = '请注意中间的停顿' * 2 + '大家好' * 2
        text = phrase*5
        cues = [(.05+i*.27, ch, -.04) for i, ch in enumerate(text)]
        rows, skipped = asr._segments(cues, [[.1,29.9]], 30.)
        self.assertFalse(skipped)
        self.assertGreater(len(rows), 3)
        self.assertEqual(''.join(r['text'] for r in rows), text)
        self.assertTrue(all(a['end']==b['start'] for a,b in zip(rows, rows[1:])))
        self.assertEqual(rows[-1]['end'], 30.)
        cues[-1] = (cues[-1][0], '', -3.)
        partial, skipped = asr._segments(cues, [[.1,29.9]], 30.)
        self.assertTrue(skipped)
        self.assertEqual(partial, rows[:-1])


if __name__ == '__main__':
    unittest.main(verbosity=2)
