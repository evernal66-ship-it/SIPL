"""从当前信号估计普通说话时段。只在本机 CPU 运行，不读取课程标注。"""
from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
from math import gcd
from pathlib import Path

import numpy as np
from scipy import signal

FS, BLOCK, CONTEXT = 16000, 512, 64
STEP = BLOCK / FS
START, END = .50, .35
SILENCE, MIN_SPEECH, PAD = .20, .15, .03
MODEL = Path(__file__).with_name("models") / "silero_vad_16k_sequence.onnx"
MODEL_HASH = 'b8918bcf4e9e13870dd43a6eda22ab4faaa0afcb22b9c7cd6bc85900d30cffca'


@lru_cache(maxsize=1)
def model():
    import onnxruntime as ort
    data = MODEL.read_bytes()
    if sha256(data).hexdigest() != MODEL_HASH:
        raise ValueError("人声模型版本不符。")
    cfg = ort.SessionOptions()
    cfg.inter_op_num_threads = cfg.intra_op_num_threads = 1
    cfg.log_severity_level = 3
    return ort.InferenceSession(data, sess_options=cfg, providers=['CPUExecutionProvider'])


def confidence(x, fs):
    """每 32 ms 输出一次判断分。状态只在本次录音内从上一个块传入。"""
    if fs != FS:
        d = gcd(fs, FS)
        x = signal.resample_poly(x, FS//d, fs//d)
    x = np.asarray(x, dtype=np.float32)
    x = x - np.mean(x, dtype=np.float64)
    peak = float(np.max(np.abs(x)))
    # 轻声时只放大检测副本，不修改原声或参与判分的信号。
    gain = min(16.0, max(1.0, .35/max(peak, 1e-10)))
    y = np.pad(np.asarray(x*gain, dtype=np.float32), (CONTEXT, -len(x) % BLOCK))
    frames = np.lib.stride_tricks.sliding_window_view(y, BLOCK+CONTEXT)[::BLOCK]
    detector = model()
    hidden, cell = np.zeros((2, 1, 1, 128), dtype=np.float32)
    probs = []
    for start in range(0, len(frames), 512):
        block = np.ascontiguousarray(frames[start:start+512])
        p, hidden, cell = detector.run(['speech_probs','hn','cn'],
                                        {'input':block,'h':hidden,'c':cell})
        probs.append(p.ravel())
    result = np.concatenate(probs)
    if len(result)!=len(frames) or not np.isfinite(result).all():
        raise ValueError("本轮人声检测没有返回有效数值。")
    return np.clip(result,0,1), gain


def intervals(probs, seconds):
    """先用双门限检测，再合并短空隙。末块只计算真实时长。"""
    islands, begin = [], None
    for i, value in enumerate(probs):
        if begin is None:
            if value >= START:
                begin = i * STEP
        elif value < END:
            islands.append([begin, i * STEP])
            begin = None
    if begin is not None:
        islands.append([begin, seconds])
    merged = []
    for a, b in islands:
        if merged and a-merged[-1][1] < SILENCE:
            merged[-1][1] = b
        else:
            merged.append([a,b])
    return [[max(0.0, round(a-PAD, 6)), min(seconds, round(b+PAD, 6))]
            for a,b in merged if b-a>=MIN_SPEECH]


def detect(x, fs, *, course=False):
    """在课程合成题上避免把合成口令或真实区间说成自然人声。"""
    base = dict(model='Silero VAD 6.3', fs=FS, step_s=STEP, start=START, end=END,
                min_s=MIN_SPEECH, gap_s=SILENCE, pad_s=PAD, gain=1.0,
                intervals=[], duration_s=0.0, percent=0.0, pauses=[], max_pause_s=None)
    if course:
        return dict(base,status='course',note='课程合成信号按口令能量和参考时段分析，不据此推断谁在说话。'), np.empty(0)
    try:
        prob, gain = confidence(x, fs)
    except Exception:
        # ONNX Runtime 在不同 CPU/动态库环境中会抛专用异常。基础计算仍可交付。
        return dict(base,status='unavailable',note='本机人声模型未能运行。请使用 Check.cmd 检查发行文件。课程处理与声学测量已保留。'), np.empty(0)
    duration = len(x)/fs
    spans = intervals(prob,duration)
    pauses = [[a[1],b[0]] for a,b in zip(spans,spans[1:])]
    total = sum(z-a for a,z in spans)
    note = ('候选人声段包含首尾留量。停顿只统计相邻候选段之间的空隙。音乐可能误报为人声，测出的音高也可能来自伴奏。'
            if spans else '没有检出足够连续的人声。短音、轻声或噪声都可能影响判断，可试听并查看课程能量检测。')
    return dict(base,status='detected' if spans else 'none', note=note, gain=round(gain,5),
                intervals=spans, duration_s=total, percent=min(100.0,100*total/duration),
                pauses=pauses, max_pause_s=max((z-a for a,z in pauses),default=None)), prob
