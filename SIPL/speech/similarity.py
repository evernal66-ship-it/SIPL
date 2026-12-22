"""同一条录音内的声学片段检索。只用当次波形计算特征，不保存索引。"""
from __future__ import annotations

from math import gcd

import numpy as np
from scipy import signal

from .dsp import DataError


_RATE = 8000
_FRAME, _HOP, _NFFT = 256, 80, 512
_BANDS, _STEPS, _RHYTHM = 24, 6, 12
_DIMENSION = _BANDS * (1+_STEPS) + _RHYTHM


def _filterbank():
    """80–3800 Hz 三角形梅尔滤波器。各行和为 1，消除频带宽度对噪声的偏置。"""
    frequencies = np.fft.rfftfreq(_NFFT, 1/_RATE)
    low, high = np.log1p(np.array([80.,3800.])/700.)
    edges = 700*np.expm1(np.linspace(low, high, _BANDS+2))[:, None]
    left, center, right = edges[:-2], edges[1:-1], edges[2:]
    weights = np.minimum((frequencies-left)/(center-left), (right-frequencies)/(right-center))
    weights = np.maximum(weights, 0.)
    return weights / weights.sum(axis=1, keepdims=True)


def _pool(n, count):
    """沿片段相对时间做三角加权。长短不同的片段也能在相同位置上比较。"""
    distance = (np.arange(n)+.5) * count/n - (np.arange(count)[:,None]+.5)
    weights = np.maximum(1. - abs(distance), 0.)
    return weights / np.maximum(weights.sum(axis=1, keepdims=True), 1e-12)


def _describe(clip, bank):
    if len(clip) < round(.12*_RATE):
        return None
    # 32 ms 窗，每 10 ms 一个局部频谱。减去每帧平均值以免直流偏置影响匹配。
    frames = np.lib.stride_tricks.sliding_window_view(clip, _FRAME)[::_HOP]
    frames = (frames - frames.mean(axis=1, keepdims=True)) * np.hanning(_FRAME)
    level = np.mean(frames**2, axis=1)
    # 首尾补零或中间整段静音不应把底噪估计拉到 0。保留相对峰值 50 dB 内的帧。
    support = level[level>level.max()*1e-5]
    if len(support)<8:
        return None
    floor, peak = np.quantile(support, [.1, .95])
    if peak < (5e-5)**2:
        return None
    floor = min(floor, .25*peak)
    strength = np.sqrt(np.clip((level-floor)/(peak-floor), 0., 1.))
    active = np.flatnonzero(strength>.10)
    if len(active)<8:
        return None
    # 只裁去首尾空隙。中间停顿仍参与节奏比较，弱帧减少对音色的影响。
    used = slice(active[0], active[-1]+1)
    strength = strength[used]
    power = np.abs(np.fft.rfft(frames[used], n=_NFFT, axis=1))**2
    bands = np.einsum("tf,bf->tb", power, bank)
    # 有足够弱帧时扣除各带持续存在的弱背景。长稳音没有这种对照，保留本身。
    if np.count_nonzero(strength < .32) >= 6:
        bands = np.maximum(bands - np.quantile(bands,.1,axis=0), 0.)
    # 每帧相对最强频带作对数压缩，抑制背景和整体增益变化。
    scale = np.maximum(.01*np.max(bands, axis=1), np.median(bands, axis=1))
    shape = np.log1p(bands / np.maximum(scale[:,None],1e-20))
    shape -= shape.mean(axis=1, keepdims=True)
    shape /= np.maximum(np.linalg.norm(shape, axis=1, keepdims=True), 1e-12)
    weights = strength / strength.sum()
    mean = np.einsum("t,tb->b", weights, shape)
    # 避免从无明显频谱结构的背景中硬选邻居。
    average = np.einsum("t,tb->b", weights, bands)
    if np.max(average) < 3*np.median(average) or np.linalg.norm(mean)<.15:
        return None
    local = _pool(len(strength), _STEPS) * strength
    changes = np.einsum("it,tb->ib", local, shape-mean)
    changes /= np.maximum(local.sum(axis=1, keepdims=True), .15)
    envelope = np.einsum("it,t->i", _pool(len(strength), _RHYTHM), strength)
    envelope -= envelope.mean()
    # 24 维平均音色、6×24 维音色变化、12 维相对强弱。
    # 平坦的节奏或音色不强行放大，用下限抑制近静音区的量化误差。
    parts = (mean / np.linalg.norm(mean),
             .75 * changes.ravel()/max(np.linalg.norm(changes),1.),
             .60 * envelope/max(np.linalg.norm(envelope),.7))
    vector = np.concatenate(parts)
    return vector / np.linalg.norm(vector)


def find_matches(x, fs, spans) -> dict:
    """给每个可比较的人声段找出本次录音中余弦最接近的另一段，原编号从 1 开始。"""
    result = dict(method="对数梅尔谱与强弱节奏", dimension=_DIMENSION,
                  note="只比较本次候选段的音色和强弱变化。余弦越大越接近，最接近的两段也可能差别很大。噪声、伴奏和切分位置都会影响结果。",
                  matches=[])
    if spans is None or len(spans)<2:
        return result
    x = np.asarray(x,dtype=np.float64)
    if (x.ndim!=1 or not np.isfinite(x).all() or not 8000<=fs<=48000 or int(fs)!=fs):
        raise DataError("片段比较需要 8 至 48 kHz 的单声道波形。")
    if not x.size:
        return result
    fs = int(fs)
    if fs!=_RATE:
        d = gcd(_RATE,fs)
        x = signal.resample_poly(x, _RATE//d, fs//d)
    bank = _filterbank()
    clips, vectors = [], []
    for index,span in enumerate(spans,1):
        try:
            a, b = map(float,span)
        except (TypeError,ValueError,OverflowError):
            continue
        if not 0<=a<b<=len(x)/_RATE+1e-9:
            continue
        start, end = round(a*_RATE), round(b*_RATE)
        feature = _describe(x[start:end],bank)
        if feature is not None:
            clips.append((index,start,end))
            vectors.append(feature)
    if len(clips)<2:
        return result
    # 各向量已单位化，点积就是余弦。去除与自身重叠的区间，同分优先较早编号。
    scores = np.einsum("ij,kj->ik", vectors, vectors)
    for (index,start,end),row in zip(clips,scores):
        candidates = [(float(s),other) for (other,left,right),s in zip(clips,row)
                      if right<=start or left>=end]
        if candidates:
            # 同一信号改变增益后，舍去浮点点积产生的末位误差再判并列。
            cosine, other = max(candidates,key=lambda item:round(item[0],12))
            result["matches"].append(dict(index=index,other=other,
                     cosine=round(max(-1.,min(1.,cosine)),6)))
    return result
