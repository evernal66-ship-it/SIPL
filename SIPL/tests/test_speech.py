"""Offline regression of the speech pipeline and exported evidence, entirely in memory."""
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np
from scipy.io import wavfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from speech import course_api, dsp, evidence, grade, view
from speech.engine import DEMO_FILE, DEMO_REF, MAX_TRIALS, Options, Session


WAV = DEMO_FILE.read_bytes()
REF = DEMO_REF.read_bytes()


def demo(**options):
    return Session(WAV, REF, Options(**options)).plan()


def wav(array, fs=8000):
    data = BytesIO()
    wavfile.write(data, fs, array)
    return data.getvalue()


def reference_arrays():
    with np.load(BytesIO(REF), allow_pickle=False) as ref:
        return {k: ref[k] for k in ref.files}


def as_npz(arrays):
    data = BytesIO()
    np.savez(data, **arrays)
    return data.getvalue()


def zip_records(records):
    data = BytesIO()
    with ZipFile(data, "w") as bundle:
        for name, value in records.items():
            bundle.writestr(name, value)
    return data.getvalue()


class SignalTests(unittest.TestCase):
    def test_pcm_quantization_clipping_and_roundtrip(self):
        x = np.array([-1.2, -1., -.51/32768, 0., .89/32768, .25, 1., 1.2])
        np.testing.assert_array_equal(dsp.pcm16(x), [-32768,-32768,-1,0,0,8192,32767,32767])
        r = dsp.read_wav(WAV)
        self.assertEqual((r.fs, r.channels, r.seconds, len(r.x)),(8000,1,4.,32000))
        self.assertTrue(r.pcm16)
        self.assertEqual(r.digest,sha256(WAV).hexdigest())
        np.testing.assert_array_equal(dsp.pcm16(reference_arrays()["noisy_sig"]),dsp.pcm16(r.x))
        np.testing.assert_array_equal(dsp.read_wav(dsp.write_wav(dsp.pcm16(r.x),r.fs)).x,r.x)

    def test_pcm16_sndfile_boundary_cases_exact_not_tolerance(self):
        x=np.array([-0.1970825196045163,0.10949707008811087,
                    (200-.5/65536)/32768,(200-.5001/65536)/32768,
                    (-200-.5/65536)/32768,(-200-.5001/65536)/32768])
        np.testing.assert_array_equal(dsp.pcm16(x),[-6458,3588,200,199,-200,-201])
        fs,values=wavfile.read(BytesIO(WAV))
        values=values.copy()
        values[10]+=1
        with self.assertRaises(dsp.DataError):
            grade.load_reference(REF,dsp.read_wav(wav(values,fs)))

    def test_spectrum_protects_voice_and_chooses_strongest_in_band(self):
        t = np.arange(16000)/8000
        # The strongest peak lies in the speech band and must survive.
        x = sum(amplitude*np.sin(2*np.pi*f*t) for f,amplitude in
                [(50,.18),(300,.27),(900,.17),(1250,.19),(1900,.17)])
        record = dsp.read_wav(wav(x))
        spec = dsp.analyze_spectrum(record)
        self.assertEqual(spec.peaks,(50.,300.,900.,1250.,1900.))
        self.assertEqual(spec.targets,(50.,1250.))
        self.assertEqual(spec.hz[1],.5)
        filtered = dsp.apply_notch(record,spec,30)
        spectrum_after = abs(np.fft.rfft(filtered.y))/len(x)
        self.assertLess(spectrum_after[2500],.002)
        self.assertGreater(spectrum_after[600],.125)
        self.assertEqual(len(filtered.poles),4)
        self.assertLess(filtered.radius,1.)
        np.testing.assert_array_equal(record.x,x)

    def test_course_array_wrappers_share_detection_core(self):
        s = demo()
        original = s.audio.x.copy()
        targets = course_api.analyze_spectrum(s.audio.x,8000)
        self.assertEqual(targets,[50.,1274.])
        y,p = course_api.design_and_apply_notch_filter(s.audio.x,8000,targets,30)
        np.testing.assert_array_equal(p,s.filtered.poles)
        np.testing.assert_array_equal(y,s.filtered.y)
        np.testing.assert_array_equal(s.audio.x,original)
        events = course_api.detect_speech_events_stft(y,8000,.18)
        self.assertTrue(all(isinstance(ev,tuple) for ev in events))
        np.testing.assert_array_equal(events,s.selected.pred.events)
        for f0 in ([0],[4000],[50,50]):
            with self.subTest(f0=f0), self.assertRaises(dsp.DataError):
                course_api.design_and_apply_notch_filter(s.audio.x,8000,f0)
        for x in (np.zeros(100),np.zeros((8000,2)),np.full(8000,np.nan)):
            with self.subTest(shape=x.shape), self.assertRaises(dsp.DataError):
                course_api.analyze_spectrum(x,8000)

    def test_array_input_pcm_matches_float_and_workbench(self):
        fs, samples=wavfile.read(BytesIO(WAV))
        reference=demo()
        for array in (samples,samples.astype(np.int32)*65536,samples/32768.):
            with self.subTest(dtype=array.dtype):
                freqs=course_api.analyze_spectrum(array,fs)
                self.assertEqual([50.,1274.],freqs)
                y,p=course_api.design_and_apply_notch_filter(array,fs,freqs)
                np.testing.assert_array_equal(y,reference.filtered.y)
                got=course_api.detect_speech_events_stft(y,fs,.18)
                np.testing.assert_array_equal(got,reference.selected.pred.events)
        raw8=np.array([0,128,255],dtype=np.uint8)
        np.testing.assert_array_equal(dsp.normalized_samples(raw8),[-1.,0.,127/128])
        with self.assertRaises(dsp.DataError):
            course_api.analyze_spectrum(samples.astype(np.int64),fs)

    def test_silence_and_opposite_stereo(self):
        tone = dsp.pcm16(.3*np.sin(2*np.pi*240*np.arange(8000)/8000))
        for x in (np.zeros(8000,dtype=np.int16),np.column_stack((tone,-tone))):
            with self.subTest(shape=x.shape):
                s = Session(wav(x),None,Options(mode="blind")).plan()
                self.assertEqual(s.spectrum.targets,())
                self.assertIsNone(s.filtered.radius)
                if x.ndim==1:
                    self.assertEqual(s.selected.pred.events.shape,(0,2))
                    self.assertFalse(s.selected.pred.active.any())
                else:
                    # 直接混成单声道会把反相的两路抵消。此时应与保留的单声道完全一致。
                    np.testing.assert_array_equal(x.mean(axis=1),np.zeros(8000))
                    self.assertEqual(s.audio.channel_pick,1)
                    one=Session(wav(tone),None,Options(mode="blind")).plan()
                    np.testing.assert_array_equal(s.audio.x,one.audio.x)
                    np.testing.assert_array_equal(s.selected.pred.events,one.selected.pred.events)
                    np.testing.assert_array_equal(s.selected.pred.active,one.selected.pred.active)
                    self.assertTrue(s.selected.pred.active.any())
                    self.assertEqual(s.report()['acoustic']['tracks']['original']['peak_hz'],240)
                self.assertTrue(np.isfinite(s.frames.db).all())
                self.assertTrue(s.warnings())
                self.assertIsNone(s.report()["node2"])

    def test_resampling_preserves_time_and_output_rate(self):
        for fs in (8000,16000,44100,48000):
            t = np.arange(fs*2)/fs
            x = .42*np.sin(2*np.pi*325*t) * ((t>=.51)&(t<1.17))
            with self.subTest(fs=fs):
                s = Session(wav(dsp.pcm16(x),fs)).plan()
                self.assertEqual(s.audio.fs,fs)
                self.assertEqual(len(s.frames.time),126)
                self.assertEqual(s.selected.pred.events.shape,(1,2))
                np.testing.assert_allclose(s.selected.pred.events[0],[.51,1.17],atol=.025)
                output = dsp.read_wav(dsp.write_wav(s.filtered.pcm,s.audio.fs))
                self.assertEqual((output.fs,output.seconds),(fs,2.))

    def test_continuous_activity_and_padded_tail_warning(self):
        t = np.arange(2215)/8000
        x = dsp.pcm16(.45*np.sin(2*np.pi*240*t))
        s = Session(wav(x),None,Options(threshold=.001)).plan()
        self.assertGreater(s.selected.pred.events[0,1],s.audio.seconds)
        self.assertEqual(s.report()["events"][-1][-1],s.audio.seconds)
        self.assertTrue(any("持续" in w for w in s.warnings()))
        self.assertTrue(any("补零" in w for w in s.warnings()))
        self.assertIn("持续",view.summary(s.report()))

    def test_window_grid_threshold_and_minimum_duration(self):
        for window,count in ((128,501),(256,251),(512,126)):
            with self.subTest(window=window):
                s = demo(window=window)
                self.assertEqual(s.frames.noverlap,window//2)
                self.assertEqual(len(s.frames.time),count)
                np.testing.assert_allclose(np.diff(s.frames.time),window/16000)
                self.assertEqual(s.selected.grade["total"],count)
        t = np.arange(40)*.016
        e = np.zeros(40)
        e[:10], e[16], e[-11:] = .19,.18,.19
        f = dsp.Frames(t,e,np.empty((0,40)),256,128)
        pred = dsp.detect(f,.18)
        self.assertEqual(int(pred.active.sum()),21)
        self.assertFalse(pred.active[16])
        np.testing.assert_array_equal(pred.events,[[.46,.62]])
        np.testing.assert_array_equal(dsp.intervals(np.array([0.,.15]),np.array([1,1])),[[0.,.15]])

    def test_invalid_audio_and_options(self):
        for raw in (b"",WAV[:-1],wav(np.zeros(1999)),wav(np.zeros(240001)),
                    wav(np.zeros((8000,3))),wav(np.zeros(8000),7999),
                    wav(np.zeros(49000),49000),wav(np.full(2000,np.inf)),wav(np.full(2000,1.2))):
            with self.subTest(size=len(raw)),self.assertRaises(dsp.DataError):
                dsp.read_wav(raw)
        for count in (2000,240000):
            self.assertEqual(len(dsp.read_wav(wav(np.zeros(count,dtype=np.int16))).x),count)
        for opts in (dict(q=float("nan")),dict(q=19.99),dict(q=45.1),
                     dict(threshold=False),dict(threshold=.0005),dict(threshold=float("inf")),
                     dict(window=128.),dict(window=1024),dict(mode="invalid")):
            with self.subTest(opts=opts), self.assertRaises(dsp.DataError):
                Options(**opts)


class GradeTests(unittest.TestCase):
    def test_demo_regression_all_frames_not_only_event_count(self):
        expected = {
            .18: (3,46,85,212,66.26,False),
            .02: (3,65,85,231,82.70,True),
            .001:(1,85,251,85,33.86,False),
            .005:(3,73,90,234,85.96,True),
        }
        for th,(count,hit,union,correct,score,passed) in expected.items():
            with self.subTest(threshold=th):
                s = demo(threshold=th)
                one,two = s.node1,s.selected.grade
                self.assertTrue(one["passed"])
                self.assertAlmostEqual(one["delta_snr"],18.93,places=2)
                self.assertAlmostEqual(one["max_pole"],.999346,places=6)
                self.assertEqual(one["pole_count"],4)
                self.assertEqual(one["whistle_error"],0.)
                self.assertEqual((two["count"],two["total"],two["actual"]),(count,251,85))
                self.assertEqual((two["intersection"],two["union"],two["correct"]),(hit,union,correct))
                self.assertAlmostEqual(two["iou"],100*hit/(union+1e-8))
                self.assertAlmostEqual(two["accuracy"],100*correct/251)
                self.assertAlmostEqual(two["score"],score,places=2)
                self.assertIs(two["passed"],passed)
        self.assertEqual(demo(threshold=.005).selected.grade["false_positive"],5)

    def test_each_filter_condition_is_required(self):
        s = demo()
        good = s.filtered
        for bad, reason in [
                (replace(good,y=s.reference.noisy),"信噪比"),
                (replace(good,poles=good.poles[:2]),"4"),
                (replace(good,poles=np.array([.4,.2,.2,1.])),"模值")]:
            with self.subTest(condition=reason):
                result = grade.evaluate_filter(s.reference,bad)
                self.assertFalse(result["passed"])
                self.assertTrue(any(reason in msg for msg in result["reasons"]))
        inaccurate = replace(good,whistle=good.whistle+1)
        result = grade.evaluate_filter(s.reference,inaccurate)
        self.assertTrue(result["passed"])
        self.assertEqual(result["whistle_error"],1.)
        for bad in (replace(good,y=good.y[:-1]),replace(good,poles=np.array([np.nan]))):
            with self.assertRaises(dsp.DataError):
                grade.evaluate_filter(s.reference,bad)

    def test_high_score_cannot_override_count_mismatch(self):
        s = demo()
        t = s.frames.time
        mask = np.zeros_like(t,dtype=bool)
        for start,end in s.reference.events:
            mask |= (t>=start)&(t<=end)
        mask[110] = False
        f = replace(s.frames,energy=mask.astype(float))
        result = grade.evaluate_events(s.reference,f,dsp.detect(f,.18))
        self.assertAlmostEqual(result["score"],99.13,places=2)
        self.assertEqual((result["count"],result["expected_count"]),(4,3))
        self.assertFalse(result["passed"])

    def test_pass_check_precedes_rounding(self):
        # Accuracy = 80 %. IoU is just below 80 % because the course adds 1e-8.
        n = 249*128
        t = np.arange(250)*.016
        energy = (np.arange(250)<200).astype(float)
        frames = dsp.Frames(t,energy,np.empty((0,len(t))),256,128)
        ref = grade.Reference(np.ones(n),np.ones(n),np.array([[0.,t[-1]]]),1100.,"")
        result = grade.evaluate_events(ref,frames,dsp.detect(frames,.18))
        self.assertEqual(result["count"],1)
        self.assertEqual(round(result["score"],2),80.)
        self.assertLess(result["score"],80.)
        self.assertFalse(result["passed"])

    def test_reject_mixed_frames_and_events(self):
        s = demo()
        f, p = s.frames,s.selected.pred
        for frames,pred in [
            (replace(f,time=f.time+.001),p), (replace(f,energy=f.energy[:-1]),p),
            (replace(f,noverlap=256),p), (replace(f,energy=np.full(len(f.time),np.nan)),p),
            (f,replace(p,active=p.active[:-1])), (f,replace(p,active=np.full_like(p.active,2))),
            (f,replace(p,threshold=.02)), (f,replace(p,events=p.events+.01))]:
            with self.assertRaises(dsp.DataError):
                grade.evaluate_events(s.reference,frames,pred)

    def test_reject_malformed_or_mismatched_references(self):
        d = reference_arrays()
        other = d["noisy_sig"].copy()
        other[30] += .001
        for changes in (
                dict(fs=16000),dict(noisy_sig=other),dict(clean_sig=np.zeros_like(other)),
                dict(clean_sig=other[:-1]),dict(noisy_sig=np.full_like(other,np.nan)),
                dict(events=np.array([[.1,.4],[.3,.6]])),dict(events=np.array([[0,4.01]])),
                dict(events=np.array([.1,.2])),dict(f_whistle=4000.),dict(f_whistle=np.array([900])),
                dict(fs="8000"),dict(extra=1)):
            with self.subTest(changed=list(changes)),self.assertRaises(dsp.DataError):
                grade.load_reference(as_npz({**d,**changes}),dsp.read_wav(WAV))
        for raw in (None,b"",REF[:-20],b"invalid",as_npz({"events":d["events"]}),
                    as_npz({**d,"noisy_sig":other})):
            with self.subTest(size=len(raw or b"")):
                s = Session(WAV,raw,Options(mode="compare")).plan()
                self.assertTrue(s.issue)
                self.assertIsNone(s.node1)
                self.assertIsNone(s.selected.grade)
                self.assertEqual(len(s.trials),1)
                self.assertEqual(len(s.selected.pred.events),3)
        x = dsp.read_wav(WAV).x
        for raw in (wav(x),wav(dsp.pcm16(np.column_stack([x,x]))),wav(dsp.pcm16(x[:-1]))):
            with self.assertRaises(dsp.DataError):
                grade.load_reference(REF,dsp.read_wav(raw))


class PlanningTests(unittest.TestCase):
    def test_blind_detection_finishes_before_reference_read(self):
        clean = Session(WAV,None,Options(mode="blind")).plan()
        s = Session(WAV,REF,Options(mode="blind"))
        with patch.object(grade,"load_reference",wraps=grade.load_reference) as load:
            p = s.locate()
            load.assert_not_called()
            self.assertEqual(p.threshold,clean.selected.pred.threshold)
            np.testing.assert_array_equal(p.active,clean.selected.pred.active)
            s.plan()
            s.plan()
            load.assert_called_once()
        self.assertIs(s.selected.pred,p)
        self.assertEqual(len(s.trials),1)
        self.assertIsNotNone(s.selected.grade)
        self.assertIsNone(clean.selected.grade)

    def test_compare_changes_only_threshold_and_stops_on_pass(self):
        for start in (.18,.001,.02):
            with self.subTest(start=start), \
                    patch.object(dsp,"stft",wraps=dsp.stft) as stft, \
                    patch.object(dsp,"apply_notch",wraps=dsp.apply_notch) as notch:
                s = demo(mode="compare",threshold=start)
                report = s.report()
                self.assertEqual(report,s.plan().report())
                self.assertEqual(report["threshold"],.02)
                self.assertTrue(report["node2"]["passed"])
                self.assertEqual(len(s.trials),1 if start==.02 else 2)
                self.assertEqual(s.trials[0].pred.threshold,start)
                stft.assert_called_once()
                notch.assert_called_once()

    def test_compare_pauses_if_filter_failed(self):
        first = demo().node1
        with patch.object(grade,"evaluate_filter",return_value={**first,"passed":False}):
            s = demo(mode="compare")
        self.assertEqual(len(s.trials),1)
        self.assertFalse(s.node1["passed"])
        self.assertIn("节点一",s.stop)

    def test_compare_stops_on_regression_and_honors_attempt_limit(self):
        base = demo().selected.grade
        for scores,best in [([67.,60.],0),([67.,68.,69.],2),([67.,68.,68.],1)]:
            results = [{**base,"score":score,"passed":False} for score in scores]
            with self.subTest(scores=scores),patch.object(grade,"evaluate_events",side_effect=results):
                s = demo(mode="compare")
                self.assertEqual(s.best,best)
                self.assertEqual(len(s.trials),len(scores))
                self.assertLessEqual(len(s.trials),MAX_TRIALS)
                self.assertEqual(s.selected.grade["score"],scores[best])


class EvidenceTests(unittest.TestCase):
    def test_csv_can_show_independent_teacher_counts(self):
        import csv
        for s in (demo(),demo(mode='compare'),demo(threshold=.005),demo(mode='blind')):
            data=evidence.artifacts(s)['frames.csv'].decode('ascii')
            rows=list(csv.DictReader(data.splitlines()))
            score=s.selected.grade
            for column,total in [('reference','actual'),('both_yes','intersection'),('either_yes','union'),
                                 ('same','correct'),('selected','predicted')]:
                self.assertEqual(sum(int(row[column]) for row in rows),score[total])
            self.assertEqual(rows[152]['reference'],'0')
            self.assertEqual(rows[26]['reference'],'1')
        self.assertNotIn(b'reference',evidence.artifacts(Session(WAV))['frames.csv'].splitlines()[0])

    def test_export_contains_current_prediction_and_raw_filter(self):
        s = demo(mode="compare")
        bundle = evidence.make_bundle(s)
        with ZipFile(BytesIO(bundle)) as z:
            manifest = json.loads(z.read("manifest.json"))
            self.assertEqual(manifest["run_id"],s.run_id)
            self.assertEqual(set(manifest["files"]),set(z.namelist())-{"manifest.json"})
            for name,digest in manifest["files"].items():
                self.assertEqual(sha256(z.read(name)).hexdigest(),digest)
            self.assertFalse(any(name.endswith("ref.npz") for name in z.namelist()))
            self.assertEqual(len(z.read("frames.csv").splitlines()),252)
            for name,trial,attempt in [("stage3_result.npz",s.selected,2),
                                       ("attempts/01_stage3_result.npz",s.trials[0],1)]:
                with np.load(BytesIO(z.read(name)),allow_pickle=False) as data:
                    self.assertEqual(data["run_id"].item(),s.run_id)
                    self.assertEqual(data["attempt"].item(),attempt)
                    self.assertEqual(data["input_sha256"].item(),s.audio.digest)
                    self.assertEqual(data["threshold"].item(),trial.pred.threshold)
                    np.testing.assert_array_equal(data["t_frames"],s.frames.time)
                    np.testing.assert_array_equal(data["active_mask"],trial.pred.active)
                    np.testing.assert_array_equal(data["detected_events"],trial.pred.events)
            with np.load(BytesIO(z.read("stage2_result.npz")),allow_pickle=False) as data:
                np.testing.assert_array_equal(data["filtered_sig"],s.filtered.y)
                np.testing.assert_array_equal(data["poles"],s.filtered.poles)
                self.assertEqual(data["run_id"].item(),s.run_id)
            np.testing.assert_array_equal(dsp.pcm16(dsp.read_wav(z.read("filtered.wav")).x),s.filtered.pcm)
        self.assertEqual(evidence.verify_bundle(bundle,WAV,REF),s.report())

    def test_mixed_batch_fails_even_when_manifest_has_updated_digest(self):
        old = demo(threshold=.18)
        new = demo(threshold=.02)
        self.assertNotEqual(old.run_id,new.run_id)
        self.assertNotEqual(old.report()["binding"],new.report()["binding"])
        records = evidence.artifacts(new)
        stage = "stage3_result.npz"
        for source in (old,demo(threshold=.02)):
            self.assertNotEqual(source.run_id,new.run_id)
            mixed = {**records,stage:evidence.artifacts(source)[stage]}
            with self.assertRaises(dsp.DataError):
                evidence.verify_bundle(zip_records(mixed),WAV,REF)
            manifest = json.loads(records["manifest.json"])
            manifest["files"][stage] = sha256(mixed[stage]).hexdigest()
            mixed["manifest.json"] = evidence.encode_json(manifest)
            with self.assertRaises(dsp.DataError):
                evidence.verify_bundle(zip_records(mixed),WAV,REF)

    def test_binding_requires_same_sources_and_complete_bundle(self):
        s = demo()
        archive = evidence.make_bundle(s)
        records = evidence.artifacts(s)
        for wav_data,ref in [(WAV,None),(WAV,REF+b"x"),(WAV[:-1],REF)]:
            with self.assertRaises(dsp.DataError):
                evidence.verify_bundle(archive,wav_data,ref)
        for broken in [archive[:100],zip_records({**records,"extra":b"not required"}),
                       zip_records({k:v for k,v in records.items() if k!="frames.csv"}),
                       zip_records({**records,"manifest.json":b"{}"})]:
            with self.assertRaises(dsp.DataError):
                evidence.verify_bundle(broken,WAV,REF)
        blind = Session(WAV,None,Options(mode="blind")).plan()
        self.assertEqual(evidence.verify_bundle(evidence.make_bundle(blind),WAV,None),blind.report())


if __name__=="__main__":
    unittest.main(verbosity=2)
