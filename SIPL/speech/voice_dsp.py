"""保守的人声增强与基频测量。输入只有单声道波形、采样率和人声候选区间。"""
from __future__ import annotations

from math import gcd

import numpy as np
from scipy import fft, ndimage, signal

from .dsp import DataError


PITCH_NOTE = (
    "在人声候选段内，用 YIN 找出波形的重复周期，取倒数得到基频。每 10 毫秒测一次，"
    "每次取 50 毫秒，只保留相邻帧支持的 65–500 Hz 基频。"
    "清辅音、停顿和周期不清的部分留空。强噪声、音乐或多人重叠时可能误估。"
)


def _inputs(x, fs, intervals):
    x = np.asarray(x, dtype=np.float64)
    if (x.ndim != 1 or not np.isfinite(x).all() or not 8000 <= fs <= 48000
            or int(fs) != fs or not .25 <= len(x) / fs <= 30):
        raise DataError("人声分析需要 8 至 48 kHz、0.25 至 30 秒的有限单声道波形。")
    spans = np.asarray(intervals if intervals is not None else [], dtype=np.float64)
    if not spans.size:
        spans = np.empty((0, 2))
    if spans.ndim != 2 or spans.shape[1] != 2 or not np.isfinite(spans).all():
        raise DataError("请提供有效的人声候选区间。")
    spans = np.clip(spans, 0, len(x) / fs)
    return x, int(fs), spans[spans[:, 1] > spans[:, 0]]


def _inside(times, spans, margin=0.):
    """用有序端点统计每个时刻落在几个区间内，也适用于交叠的保护区。"""
    start = np.searchsorted(np.sort(spans[:, 0]) - margin, times, side="right")
    end = np.searchsorted(np.sort(spans[:, 1]) + margin, times, side="left")
    return start > end


def _unchanged(x, why):
    return x.copy(), dict(applied=False, method="保留当前波形", detail=why)


def _levels(x, frame):
    windows = np.lib.stride_tricks.sliding_window_view(x, frame)[::frame//2]
    return np.sqrt(np.einsum("ij,ij->i", windows, windows) / frame)


def _steady_hum(x, fs, quiet, hop):
    """仅减去整段与停顿里同时存在、幅相相符的 50 或 60 Hz 周期分量。"""
    # 取每个段外帧中央的半窗，无交叠。分别核对前后半段以排除间歇音。
    mask = np.zeros(len(x), dtype=bool)
    starts = quiet*hop + (hop+1)//2
    mask[starts[:, None] + np.arange(hop)] = True
    minimum = max(.05*np.std(x), .4*np.std(x[mask]))
    for hz in (50, 60):
        # 整数 Hz 的模板每秒重复一次。
        period = np.exp(-2j*np.pi*hz*np.arange(fs)/fs)
        wave = np.tile(period, (len(x)+fs-1)//fs)[:len(x)]
        product = x*wave
        coefficient = 2*np.mean(product)
        if abs(coefficient) <= minimum:
            continue
        h = len(x)//2
        checks = (product[:h], product[h:], product[mask])
        if all(abs(2*np.mean(local)-coefficient) < .2*abs(coefficient) for local in checks):
            return x - (coefficient*wave.conj()).real, hz
    return x, None


def _wiener(x, fs, frame, indices):
    """仅用段外帧估计背景。压制增益在时频两轴平滑，保留原相位。"""
    _, _, z = signal.stft(x, fs, window="hann", nperseg=frame, noverlap=frame//2)
    power = np.square(np.abs(z))
    # power 的第 0 列中心为 0。调用者在未补零的完整帧上选背景。
    noise = np.median(power[:, indices+1], axis=1) / np.log(2.)
    # 用邻域内的平均功率估计维纳增益，减轻单个频点的随机波动。
    smooth = ndimage.gaussian_filter(power, sigma=(.9, 1.), mode="nearest")
    noise = ndimage.gaussian_filter1d(noise, .9, mode="nearest")[:, None]
    gain = np.clip(1. - 1.15 * noise / np.maximum(smooth, 1e-20), .20, 1.)
    gain = ndimage.gaussian_filter(gain, sigma=(.65, .55), mode="nearest")
    z *= gain
    _, y = signal.istft(z, fs, window="hann", nperseg=frame, noverlap=frame//2)
    return y[:len(x)]


def enhance(x, fs, intervals) -> tuple[np.ndarray, dict]:
    """按需抑制低频轰鸣和较稳定的背景。灰区优先保留语音。"""
    x, fs, spans = _inputs(x, fs, intervals)
    if not len(spans):
        return _unchanged(x, "没有检出人声候选段，保留当前波形，不额外降噪。")
    frame = 2 * round(.016 * fs)
    hop = frame // 2
    centers = np.arange(hop, len(x) - hop + 1, hop) / fs
    speech = _inside(centers, spans)
    if speech.sum()*hop/fs < .08 or np.std(x) < 1e-6:
        return _unchanged(x, "人声候选段过短或信号接近静音，保留当前波形。")

    # 人声边界两侧各留约 50 ms，再加半窗，避免把字头和字尾当作噪声样本。
    background = np.flatnonzero(~_inside(centers, spans, .05+hop/fs))
    gap_s = len(background)*hop/fs
    cleaned, hum = _steady_hum(x, fs, background, hop) if gap_s >= .3 else (x, None)
    # 只在低频干扰较强，且段外也能观察到时才做高通。
    # 单独使用低频总功率容易误删有声时才出现的低频变化。
    sos = signal.butter(4, 55., btype="highpass", fs=fs, output="sos")
    hp = signal.sosfiltfilt(sos, cleaned, padlen=round(.08*fs), padtype="even")
    low_band = _levels(cleaned-hp, frame)
    if gap_s >= .16:
        typical_low = np.median(low_band[background])
        highpass = (typical_low > .2*np.std(cleaned) and
                    typical_low > .7*np.median(low_band[speech]))
    else:
        highpass = np.median(low_band[speech]) > .36 * np.std(cleaned)
    y = hp if highpass else cleaned
    level = _levels(y, frame)
    voice_level = float(np.quantile(level[speech], .8))
    if voice_level < 1e-5:
        return _unchanged(x, "候选段在去除低频后几乎无声，无法可靠分离人声，保留当前波形。")

    use_spectrum = False
    if gap_s < .16:
        why = "可用的段外背景不足 0.16 秒，跳过宽带抑噪。"
    else:
        low, typical, high = np.quantile(level[background], [.1, .5, .9])
        if voice_level < 1.3 * typical:
            return _unchanged(x, "人声候选段与段外背景的音量过于接近，保留当前波形，避免误删。")
        if typical < max(1e-5, .02 * voice_level):
            why = "段外背景已很轻，跳过宽带抑噪，保留细节。"
        elif high > 5 * max(low, 1e-10):
            why = "段外音量变化较大，难以估计稳定噪声，跳过宽带抑噪。"
        else:
            y = _wiener(y, fs, frame, background)
            use_spectrum = True
            why = (f"从人声段外约 {gap_s:.2f} 秒的背景估计噪声谱，"
                   "用平滑维纳增益减轻底噪，每个时频点至少保留两成幅度。")
    if not hum and not highpass and not use_spectrum:
        return _unchanged(x, why)
    methods = []
    details = []
    if hum:
        methods.append("稳态工频抑制")
        details.append(f"检查了人声段外的停顿和录音前后半段，减去幅度和相位都相近的 {hum} Hz 分量。")
    if highpass:
        methods.append("低频抑制")
        details.append("用 55 Hz 双向高通减轻低频轰鸣。")
    if use_spectrum:
        methods.append("平滑维纳降噪")
    # 不做响度归一化。只在峰值超出输入或 PCM16 量程时等比缩小。
    ceiling = min(float(np.max(np.abs(x))), 32767./32768)
    peak = float(np.max(np.abs(y)))
    if not np.isfinite(peak) or peak < 1e-10:
        return _unchanged(x, "增强结果不可靠，已回退到当前波形。")
    if peak > ceiling:
        y = y * (ceiling/peak)
        why += "已等比降低峰值，防止削波。"
    return y, dict(applied=True, method="与".join(methods), detail="".join(details)+why,
                   steady_hum_hz=hum,
                   highpass_hz=55 if highpass else None, wiener=use_spectrum,
                   noise_sample_seconds=round(float(gap_s), 4) if use_spectrum else 0.)


def _yin(frames):
    """8 kHz、400 点帧。用固定 272 点片段与延迟 1–128 点的片段比较。"""
    width, lags = 272, np.arange(129)
    # 只取 0..128 的移位，未发生循环折回。利用 FFT 避免逐帧逐滞后循环。
    first = fft.rfft(frames[:, :width], n=400, axis=1)
    cross = fft.irfft(first.conj() * fft.rfft(frames, axis=1), axis=1)[:, :len(lags)]
    sums = np.pad(np.cumsum(frames**2, axis=1), ((0, 0), (1, 0)))
    diff = np.maximum(0., sums[:, width, None] + sums[:, width+lags] - sums[:, lags] - 2*cross)
    diff[:, 0] = 0.
    cmnd = diff * lags / np.maximum(np.cumsum(diff, axis=1), 1e-20)
    cmnd[:, 0] = 1.
    # 从短周期开始找第一个足够深的谷底。先搜索再限范围，防止高音被误判成半频。
    valleys = ((cmnd[:, 1:-1] < .2) & (cmnd[:, 1:-1] < cmnd[:, :-2])
               & (cmnd[:, 1:-1] <= cmnd[:, 2:]))
    k = np.argmax(valleys, axis=1) + 1
    rows = np.arange(len(frames))
    a, b, c = diff[rows, k-1], diff[rows, k], diff[rows, k+1]
    shift = .5 * (a-c) / np.maximum(a - 2*b + c, 1e-20)
    hz = 8000. / (k + np.clip(shift, -.5, .5))
    # 插值在边界可能有百分之一赫兹量级的偏差。
    valid = valleys.any(axis=1) & (hz >= 64.95) & (hz <= 500.05)
    return np.where(valid, np.clip(hz, 65., 500.), np.nan)


def pitch(x, fs, intervals) -> tuple[np.ndarray, np.ndarray]:
    """相邻基频互相校验，未检出、无声或不可靠的位置显式返回 NaN。"""
    x, fs, spans = _inputs(x, fs, intervals)
    if not len(spans):
        return np.empty(0), np.empty(0)
    if fs != 8000:
        d = gcd(fs, 8000)
        x = signal.resample_poly(x, 8000//d, fs//d)
    sos = signal.butter(3, [55., 1500.], btype="bandpass", fs=8000, output="sos")
    band = signal.sosfiltfilt(sos, x, padlen=640, padtype="even")
    frames = np.lib.stride_tricks.sliding_window_view(band, 400)[::80]
    times = (np.arange(len(frames))*80 + 200) / 8000
    hz = np.full(len(times), np.nan)
    energy = np.mean(frames**2, axis=1)
    inside = _inside(times, spans)
    if not inside.any():
        return times, hz
    valid = inside & (energy > max(1e-10, np.max(energy[inside])*1e-5))
    if valid.any():
        hz[valid] = _yin(frames[valid])
    # 不跨静音插值。相邻至少两帧有相近周期才显示。
    agree = np.abs(np.diff(hz)) < .15 * np.minimum(hz[1:], hz[:-1])
    hz[~(np.r_[False, agree] | np.r_[agree, False])] = np.nan
    return times, hz
