"""In-memory checks for the five deterministic classroom figures on Windows."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
from scipy import signal

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from speech import dsp, figures, grade
from speech.engine import DEMO_FILE, DEMO_REF, Options, Session


WAV, REF = DEMO_FILE.read_bytes(), DEMO_REF.read_bytes()


class FigureTests(unittest.TestCase):
    def check_pngs(self, pages):
        self.assertEqual(tuple(pages), ("waveform", "spectrum", "spectrogram", "energy", "response"))
        self.assertLess(sum(map(len, pages.values())), 4_000_000)
        for raw in pages.values():
            with Image.open(BytesIO(raw)) as im:
                self.assertEqual((im.format, im.size), ("PNG", (1920, 1080)))
                self.assertFalse(im.info)
                im.verify()

    def test_parallel_replay_preserves_session_and_never_calls_report(self):
        s = Session(WAV, REF, Options(mode="compare"))
        with patch.object(Session, "report", side_effect=AssertionError("report recursion")):
            with ThreadPoolExecutor(max_workers=2) as workers:
                a, b = workers.map(figures.render, [s, s])
            self.assertEqual((s.best, len(s.trials), s.selected.pred.threshold), (1, 2, .02))
            self.check_pngs(a)
            self.assertEqual(a, b)
            # A new run ID has no effect on the graph itself.
            copy = Session(WAV, REF, s.options).plan()
            self.assertEqual(a, figures.render(copy))
            np.testing.assert_array_equal(s.audio.x, copy.audio.x)
            np.testing.assert_array_equal(s.filtered.pcm, copy.filtered.pcm)
            np.testing.assert_array_equal(s.frames.energy, copy.frames.energy)

    def test_actual_prediction_and_matched_reference_only(self):
        fixed = Session(WAV, REF, Options(threshold=.18)).plan()
        tuned = Session(WAV, REF, Options(mode="compare")).plan()
        unmatched = Session(WAV, b"bad reference", fixed.options).plan()
        labels = []
        text = figures._Sheet.text

        def collect(sheet, x, y, label, *args, **kwargs):
            labels.append(str(label))
            return text(sheet, x, y, label, *args, **kwargs)

        with patch.object(figures._Sheet, "text", collect):
            a = figures._energy(tuned)
            output = " ".join(labels)
            self.assertIn("实际门限 0.02", output)
            self.assertIn("65 帧为 1", output)
            self.assertIn("85 帧为 1", output)
            labels.clear()
            b = figures._energy(fixed)
            self.assertIn("46 帧为 1", labels)
            self.assertNotEqual(a, b)
            labels.clear()
            with patch.object(grade, "reference_mask", side_effect=AssertionError("no matched reference")):
                c = figures._energy(unmatched)
            self.assertIn("未核验", labels)
            self.assertNotIn("85 帧为 1", labels)
            self.assertNotEqual(b, c)

    def test_minimum_silence_maximum_noise_and_bypass(self):
        rng = np.random.default_rng(42)
        for fs, pcm, window in ((8000, np.zeros(2000, dtype=np.int16), 512),
                                (48000, rng.integers(-5000, 5000, 48000*30, dtype=np.int16), 128)):
            with self.subTest(fs=fs):
                s = Session(dsp.write_wav(pcm, fs), options=Options(mode="blind", window=window)).plan()
                self.assertEqual(s.filtered.frequencies, ())
                _, db = figures._response_data(s.filtered, fs)
                np.testing.assert_array_equal(db, np.zeros_like(db))
                pages = figures.render(s)
                self.check_pngs(pages)
                with Image.open(BytesIO(pages["spectrogram"])) as image:
                    x, y = figures.LEFT, figures.TOP[0]
                    w, h = 1200, figures.TOP[1] - y
                    a = image.crop((x, y, x+w, y+h))
                    y = figures.LOWER[0]
                    b = image.crop((x, y, x+w, y+h))
                    self.assertEqual(a.tobytes(), b.tobytes())

    def test_filtfilt_design_and_inclusion_of_off_grid_notch(self):
        # 1 000.5 Hz is not a multiple of the display's base frequency spacing.
        fs = 44100
        t = np.arange(fs*2) / fs
        pcm = dsp.pcm16(.4 * np.sin(2*np.pi*1000.5*t))
        s = Session(dsp.write_wav(pcm, fs), options=Options(q=45)).plan()
        self.assertEqual(s.filtered.frequencies, (1000.5,))
        hz, db = figures._response_data(s.filtered, fs)
        self.assertEqual(db[hz == 1000.5].item(), -80)
        b, a = signal.iirnotch(1000.5, 45, fs=fs)
        _, h = signal.freqz(b, a, worN=hz, fs=fs)
        np.testing.assert_allclose(db, np.clip(40*np.log10(np.maximum(abs(h), 1e-12)), -80, 0), atol=1e-10)
        self.check_pngs(figures.render(s))

    def test_preserves_isolated_peaks_and_signed_excursions(self):
        x = np.zeros(3017)
        x[120:122] = [-.9, .6]
        lo, hi = figures._wave_limits(x, 100)
        self.assertEqual((lo.min(), hi.max()), (-.9, .6))
        amp = np.abs(x)
        hz, peak = figures._peak_trace(np.arange(len(x)), amp, len(x)-1, 300)
        self.assertEqual(peak.max(), .9)
        self.assertLess(abs(hz[peak.argmax()] - 120), 6)
        spans = figures._mask_spans([1, 0, 1, 1, 0], np.arange(5)*.1, .1)
        np.testing.assert_allclose(spans, [[-.05, .05], [.15, .35]])

    def test_frame_centers_fill_real_duration_and_keep_high_frequency_on_top(self):
        # A pulse at 0.5 s and 2 kHz should appear at the top middle, even with a padded tail.
        for n, step in ((26, .04), (1001, .001)):
            matrix = np.full((33, n), -90.)
            k = n // 2
            matrix[-1, k] = 0.
            duration = (n - 1.2)*step
            heat = np.asarray(figures._heatmap(matrix, duration, step, 121, 65))
            self.assertEqual(int(heat[-1, :].max()), 0)
            self.assertGreater(int(heat[0, :].max()), 200)
            self.assertAlmostEqual(heat[0, :].argmax(), k*step/duration*120, delta=1.)


if __name__ == "__main__":
    unittest.main(verbosity=2)

