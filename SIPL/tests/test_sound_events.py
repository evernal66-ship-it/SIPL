"""Offline YAMNet regression. No TensorFlow installation, downloads or personal recordings required."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from speech import dsp
from speech import sound_events as audio


class YAMNetTests(unittest.TestCase):
    def test_distribution_and_official_synthetic_signals(self):
        """Match yamnet_test.py's clip-average top-10 criterion, not top-1."""
        self.assertEqual(sha256(audio.MODEL.read_bytes()).hexdigest(), audio.MODEL_HASH)
        self.assertIn("Apache License", audio.MODEL.with_name("yamnet-LICENSE.txt").read_text(encoding="utf8"))
        self.assertIn("yamnet.h5", audio.MODEL.with_name("yamnet-NOTICE.txt").read_text(encoding="utf-8-sig"))
        for x, expected in ((np.zeros(48000), 494),
                            (np.random.RandomState(51773).uniform(-1., 1., 48000), 514),
                            (np.sin(2*np.pi*440*np.arange(0., 3., 1/16000)), 495)):
            with self.subTest(expected=expected):
                scores, embedding = audio._infer(x, 16000)
                self.assertEqual(scores.shape, (6, 521))
                self.assertEqual(embedding.shape, (6, 1024))
                self.assertTrue(np.all((0 <= scores) & (scores <= 1)))
                self.assertTrue(np.all(embedding >= 0))
                self.assertIn(expected, np.argsort(scores.mean(axis=0))[-10:])

    def test_short_silent_corrupt_and_missing_model(self):
        fs = 16000
        x = np.sin(2*np.pi*200*np.arange(fs)/fs)
        before = x.copy()
        with patch.object(audio, "_infer", side_effect=AssertionError("unexpected inference")) as mock:
            for value, expected in ((x[:15599], "short"), (np.zeros(fs), "silent"),
                                    (np.zeros((fs, 2)), "unavailable"), (np.ones(fs), "silent"),
                                    (np.full(fs, np.nan), "unavailable")):
                result = audio.analyze(value, fs)
                self.assertEqual(result["status"], expected)
                self.assertEqual(result["windows"], [])
            mock.assert_not_called()
        with patch.object(audio, "MODEL", audio.MODEL.with_name("yamnet-missing.onnx")):
            self.assertEqual(audio.analyze(x, fs)["status"], "unavailable")
        with patch.object(audio, "MODEL", audio.MODEL.with_name("yamnet-LICENSE.txt")):
            self.assertEqual(audio.analyze(x, fs)["status"], "unavailable")
        with patch.object(audio, "_infer", side_effect=RuntimeError("platform error")):
            self.assertEqual(audio.analyze(x, fs)["status"], "unavailable")
        np.testing.assert_array_equal(x, before)

    def test_boundaries_and_full_overlap_exclusion(self):
        rng = np.random.default_rng(25)
        for fs, count in ((16000, 15600), (16000, 15601), (16000, 30960),
                          (22050, 44300), (8000, 16000), (48000, 1440000)):
            with self.subTest(fs=fs, length=count):
                x = .12 * rng.normal(size=count)
                result = audio.analyze(x, fs)
                self.assertEqual(result["status"], "ok")
                self.assertEqual(result["dimension"], 1024)
                frames = result["windows"]
                expected = 1 + int(np.ceil((count/fs - .975) / .48 - 1e-12))
                self.assertEqual(len(frames), expected)
                self.assertAlmostEqual(frames[-1]["end_s"], count/fs)
                self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
                for i, row in enumerate(frames, 1):
                    self.assertEqual(row["index"], i)
                    self.assertAlmostEqual(row["start_s"], (i-1)*.48)
                    self.assertTrue(0 <= row["score"] <= 1)
                    allowed = [j for j, r in enumerate(frames, 1)
                               if (r["end_s"] <= row["start_s"] or r["start_s"] >= row["end_s"])]
                    if allowed:
                        self.assertIn(row["other"], allowed)
                        self.assertTrue(0 <= row["cosine"] <= 1)
                    else:
                        self.assertIsNone(row["other"])
                        self.assertIsNone(row["cosine"])

    def test_duplicate_patch_wins_and_no_identity_or_emotion_labels(self):
        rng = np.random.default_rng(55)
        block = rng.uniform(-.2, .2, 23040)
        x = np.tile(block, 2)
        rows = audio.analyze(x, 16000)["windows"]
        self.assertEqual(rows[0]["other"], 4)
        self.assertEqual(rows[3]["other"], 1)
        self.assertEqual(rows[0]["cosine"], 1.)
        p = np.zeros((3, 521), dtype=np.float32)
        p[:, [1, 271, 494]] = 1.
        p[0, 132], p[1, 396], p[2, 0] = .70, .8, .299
        out = audio._windows(p, np.zeros((3, 1024)), 1.92)
        self.assertEqual([r["label"] for r in out], ["音乐", "哨声", "无明显线索"])
        self.assertTrue(all(r["other"] is r["cosine"] is None for r in out))

    def test_reading_and_parallel_replay(self):
        sample = dsp.read_wav(audio.MODEL.with_name("reading.wav").read_bytes())
        before = sample.x.copy()
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda _: audio.analyze(sample.x, sample.fs), range(3)))
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0], results[2])
        self.assertGreater(sum(r["label"] == "说话声" for r in results[0]["windows"]), 2)
        np.testing.assert_array_equal(sample.x, before)

    def test_low_tone_is_never_labeled_as_silence(self):
        t = np.arange(48000)/16000
        result = audio.analyze(.38*np.sin(2*np.pi*50*t), 16000)
        self.assertEqual(result["status"], "ok")
        self.assertTrue(all(row["label"] != "静音" for row in result["windows"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)

