"""有边界的本机任务规划。每次运行自己的状态，不能复用上一轮文件。"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
from functools import cached_property
from threading import RLock
import json
from pathlib import Path
from uuid import uuid4

import numpy as np

from . import dsp, grade

HERE = Path(__file__).resolve().parents[1]
DEMO_FILE = HERE / "examples" / "demo.wav"
DEMO_REF = HERE / "examples" / "demo_ref.npz"
DEMO_HASH = sha256(DEMO_FILE.read_bytes()).hexdigest()
MODES = ("fixed", "blind", "compare")
MAX_TRIALS = 3


@dataclass(frozen=True)
class Options:
    threshold: float = 0.18
    window: int = 256
    q: float = 30.0
    mode: str = "fixed"

    def __post_init__(self):
        if type(self.window) is not int or self.window not in dsp.WINDOWS:
            raise dsp.DataError("请选择 128、256 或 512 点窗口。")
        if self.mode not in MODES:
            raise dsp.DataError("未知分析方式。")
        if type(self.q) not in (int, float) or not 20 <= self.q <= 45:
            raise dsp.DataError("Q 值应在 20 到 45 之间。")
        if type(self.threshold) not in (int, float) or not 0.001 <= self.threshold <= 0.99:
            raise dsp.DataError("能量门限应在 0.001 到 0.99 之间。")


@dataclass(frozen=True)
class Trial:
    pred: dsp.Prediction
    grade: dict | None
    reason: str

    def info(self, seconds: float):
        return dict(threshold=self.pred.threshold, events=playable(self.pred, seconds),
                    active=int(self.pred.active.sum()), grade=self.grade, reason=self.reason)


def playable(pred: dsp.Prediction, seconds: float):
    """补齐窗的中心可能超过文件末尾。原始帧与课程事件保留在 NPZ。"""
    return [[float(a), min(float(b), seconds)] for a, b in pred.events if a < seconds]


def blind_threshold(frames: dsp.Frames) -> float:
    """只使用观测能量。对背景相对稳定、口令间有停顿的合成数据较有用。"""
    background = float(np.quantile(frames.energy, 0.25))
    return round(float(np.clip(4.5 * background, 0.006, 0.18)), 5)


def next_threshold(trial: Trial) -> tuple[float, str]:
    s, old = trial.grade, trial.pred.threshold
    if s['false_negative'] > s['false_positive']:
        threshold = 0.02 if old > 0.02 else old / 2
        reason = "漏掉的帧更多，降低门限，检查弱边缘。"
    else:
        threshold = 0.02 if old < 0.02 else old * 2
        reason = "多标的帧较多，提高门限，检查粘连或误报。"
    return round(float(np.clip(threshold, 0.001, 0.99)), 6), reason


def _rank(trial: Trial):
    # 先比较是否完整达标，再比较未舍入的综合分。同分保留前次。
    return (trial.grade['passed'], trial.grade['score'])


def compact(x, digits=5):
    if isinstance(x, float):
        return round(x, digits)
    if isinstance(x, list):
        return [compact(v, digits) for v in x]
    if isinstance(x, dict):
        return {k: compact(v, digits) for k, v in x.items()}
    return x


class Session:
    """每段信号只做一次 FFT、滤波、STFT。改门限只刷新其下游产物。"""
    def __init__(self, wav: bytes | dsp.Recording, reference: bytes | None = None, options: Options = Options()):
        self.audio = wav if isinstance(wav, dsp.Recording) else dsp.read_wav(wav)
        self.options = options
        self.run_id = uuid4().hex
        self._reference_bytes = reference or b''
        self.reference = None
        self.issue = ""
        self.spectrum = self.filtered = self.frames = None
        self.node1 = None
        self.trials: list[Trial] = []
        self.best = 0
        self.stop = ""
        self.trace = []
        self.render_lock = RLock()
        self.pictures = None

    @property
    def demo(self):
        return self.audio.digest == DEMO_HASH

    def _step(self, tool: str, result: str):
        self.trace.append(dict(tool=tool, result=result))

    def analyze(self):
        if self.spectrum is None:
            self.spectrum = dsp.analyze_spectrum(self.audio)
            fs = '、'.join(f'{f:g}' for f in self.spectrum.targets)
            self._step("analyze_spectrum_tool", f"在课程干扰带内找到 {fs} Hz。" if fs else
                       "未找到满足条件的窄带峰，跳过陷波。")
        return self.spectrum

    def clean(self):
        if self.filtered is None:
            self.filtered = dsp.apply_notch(self.audio, self.analyze(), self.options.q)
            f = self.filtered
            msg = (f"Q = {f.q:g}，{len(f.poles)} 个极点，最大模 {f.radius:.6f}。" if len(f.poles)
                   else "保留输入波形，没有滤波器极点可检查。")
            self._step("design_and_apply_notch_filter_tool", msg)
        return self.filtered

    def locate(self):
        if self.frames is None:
            self.frames = dsp.stft(self.clean().pcm, self.audio.fs, self.options.window)
        if not self.trials:
            blind = self.options.mode == 'blind'
            value = blind_threshold(self.frames) if blind else self.options.threshold
            pred = dsp.detect(self.frames, value)
            reason = "按本段背景能量估计门限，未使用参考值。" if blind else "按指定门限检测。"
            self.trials.append(Trial(pred, None, reason))
            self._step("detect_speech_events_stft_tool",
                       f"门限 {value:g}，{len(pred.active)} 帧，检出 {len(pred.events)} 段。")
        return self.trials[0].pred

    def check(self):
        # 先冻结首次预测。答案绝不会作为 FFT、滤波、盲测门限或检测器的参数。
        pred = self.locate()
        if self.reference is not None or self.issue:
            return self.trials[0].grade
        try:
            ref = grade.load_reference(self._reference_bytes, self.audio)
            one = grade.evaluate_filter(ref, self.filtered)
            two = grade.evaluate_events(ref, self.frames, pred)
        except dsp.DataError as exc:
            self.issue = str(exc)
            self._step("evaluate_events", self.issue)
            return None
        self.reference = ref
        self.node1 = one
        self.trials[0] = Trial(pred, two, self.trials[0].reason)
        self._step("evaluate_events", f"同源核对通过。ΔSNR {one['delta_snr']:+.2f} dB，初次综合分 {two['score']:.2f}%。")
        return two

    def plan(self):
        if self.stop:
            return self
        self.check()
        if self.issue:
            self.stop = "没有可核验的同源基准，保留本次定位，未按分数调整。"
        elif self.options.mode != "compare":
            self.stop = ("检测结束后才读取基准，未按得分调整。" if self.options.mode == 'blind'
                         else "本轮使用固定门限，未自动调整。")
        elif not self.node1['passed']:
            self.stop = "节点一未通过，先核对干扰频率与 Q，暂不调整门限。"
        else:
            while True:
                best = self.trials[self.best]
                if best.grade['passed']:
                    self.stop = "两个节点均已通过，停止尝试。"
                    break
                if len(self.trials) >= MAX_TRIALS:
                    self.stop = "达到三次检测上限，保留较好的结果。"
                    break
                threshold, reason = next_threshold(best)
                if any(t.pred.threshold == threshold for t in self.trials):
                    self.stop = "候选门限已试过或到达边界，保留较好的结果。"
                    break
                pred = dsp.detect(self.frames, threshold)
                result = grade.evaluate_events(self.reference, self.frames, pred)
                trial = Trial(pred, result, reason)
                self.trials.append(trial)
                self._step('compare_threshold', f"{reason}门限 {threshold:g} 得 {result['score']:.2f}%。")
                if _rank(trial) <= _rank(best):
                    self.stop = "分数与达标状态没有改善，保留上一次结果。"
                    break
                self.best = len(self.trials) - 1
        return self

    @property
    def selected(self):
        self.plan()
        return self.trials[self.best]

    def warnings(self):
        p = self.selected.pred
        warnings = []
        if np.mean(p.active) >= 0.85:
            warnings.append("大部分帧持续有能量，可能是底噪、长音或口令粘连。请试听，不能直接确认口令。")
        if not len(p.events):
            warnings.append("没有找到持续至少 0.15 秒的候选段。请核对音量、频带和门限。")
        if np.any(p.events[:, 1] > self.audio.seconds):
            warnings.append("末帧包含补零。试听与报告区间已截到音频结尾，原始帧保留在 NPZ。")
        if self.audio.channel_pick:
            warnings.append("左右声道相消。两声道平均后的电平比更强的一路低超过 20 dB，已采用"+self.audio.channel_note+"分析。")
        elif self.audio.channels == 2:
            warnings.append("双声道取均值后分析，反相声道可能抵消。")
        if self.audio.fs != dsp.ANALYSIS_FS:
            warnings.append("定位使用 8 kHz 分析副本，导出音频保留原采样率。")
        if np.any(abs(self.filtered.y) >= 1):
            warnings.append("滤波波形存在超出 PCM16 幅度范围的样本，导出音频已限幅。")
        return warnings

    @cached_property
    def acoustics(self):
        from .acoustics import measure
        return measure(self)

    @cached_property
    def advice(self):
        from .advisor import assess
        return assess(self)

    def report(self, *, legacy=False, baseline=False) -> dict:
        self.plan()
        audio, f, frm = self.audio, self.filtered, self.frames
        info = dict(schema=1, run_id=self.run_id, sample="DEMO" if self.demo else "local",
                    input_sha256=audio.digest, ref_sha256=self.reference.digest if self.reference else None,
                    fs=audio.fs, seconds=audio.seconds, channels=audio.channels, samples=len(audio.x),
                    options=asdict(self.options), analysis_fs=dsp.ANALYSIS_FS,
                    peaks=list(self.spectrum.peaks), notches=list(f.frequencies),
                    whistle=f.whistle, poles=len(f.poles), radius=f.radius, clipped=int((abs(f.y) >= 1).sum()),
                    frame_count=len(frm.time), noverlap=frm.noverlap, band=list(dsp.BAND_HZ),
                    node1=self.node1, node2=self.selected.grade, issue=self.issue, selected=self.best,
                    threshold=self.selected.pred.threshold, events=playable(self.selected.pred, audio.seconds),
                    trials=[trial.info(audio.seconds) for trial in self.trials], stop=self.stop,
                    warnings=self.warnings(), trace=list(self.trace))
        # 用于网页对照，避免改变参数或换音频后仍解释旧结果。
        binding = {k: info[k] for k in ('input_sha256','ref_sha256','options','events','threshold','issue')}
        info['binding'] = sha256(json.dumps(binding, sort_keys=True).encode()).hexdigest()
        if not legacy:
            from copy import deepcopy
            from .voice_plots import catalogue
            info['schema'] = 2
            info['analysis_channel'] = audio.channel_note
            info['figures'] = catalogue(self,baseline=baseline)
            measured = info['acoustic'] = deepcopy(self.acoustics.info)
            voice, enh = measured['voice'], measured['enhancement']
            info['trace'].append(dict(tool='quality', result='测量全频谱、整段和短时电平、各频带能量与近满幅点。'))
            if voice['status']!='course':
                outcome = (f"找到 {len(voice['intervals'])} 段候选人声，共 {voice['duration_s']:.2f} 秒。"
                           if voice['intervals'] else voice['note'])
                info['trace'].append(dict(tool='vad',result=outcome))
                info['trace'].append(dict(tool='enhance',result=enh['detail']))
                from .acoustics import sound_summary
                info['trace'].append(dict(tool='sound_search',result=sound_summary(measured)))
                f0 = measured['pitch']['median_hz']
                if f0 is not None:
                    info['trace'].append(dict(tool='pitch',result=f"有稳定周期的片段中，基频中位数 {f0:.1f} Hz。"))
            if self.issue:
                if not self._reference_bytes:
                    info['issue'] = '未提供课程参考。音频测量照常完成，无法核算真实信噪比、定位正确率或课程分数。'
                    info['trace'] = [dict(tool=e['tool'],result=info['issue']) if e['tool']=='evaluate_events' else e for e in info['trace']]
                info['stop'] = '本轮已完成信号分析。没有匹配的课程参考，跳过按分数调参。'
            if not baseline:
                info['schema']=3
                info['advice']=deepcopy(self.advice.info)
                info['trace'].extend(dict(tool='advisor',result=x['title']+'　'+x['detail'])
                                     for x in info['advice']['steps'])
        return info

    def reanalyze(self, options: Options) -> Session:
        """复用已经解码的同一份输入。新参数用新批次，不改动旧的分析。"""
        return Session(self.audio, self._reference_bytes, options).plan()
