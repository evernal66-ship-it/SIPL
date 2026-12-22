"""课程模板的数组接口。用独立函数复用本机内核，保留三个签名和返回约定。"""
import numpy as np

from . import dsp


def _record(sig, fs):
    x = np.asarray(sig)
    if (x.ndim != 1 or x.dtype.kind not in 'iuf' or not np.isfinite(x).all()
            or not 8000 <= fs <= 48000 or int(fs) != fs or len(x) < fs * 0.25):
        raise dsp.DataError("需要长度至少 0.25 秒、采样率 8 至 48 kHz 的单声道数组。")
    # 浮点滤波结果可能因瞬态略超出满量程，到导出 PCM16 时再限幅。
    values = dsp.normalized_samples(x, require_unit_float=False)
    return dsp.Recording(values, int(fs), 1, x.dtype == np.int16, "")


def analyze_spectrum(sig, fs=8000):
    """输入为归一化单声道浮点波形或 PCM 整数数组。证据不足时少于两个峰。"""
    return list(dsp.analyze_spectrum(_record(sig, fs)).targets)


def design_and_apply_notch_filter(sig, fs=8000, f0_list=[50.0, 1000.0], Q=30.0):
    """默认列表仅为兼容课程签名，转成新元组，绝不原地修改。"""
    audio = _record(sig, fs)
    freqs = tuple(float(k) for k in f0_list)
    if len(set(freqs)) != len(freqs):
        raise dsp.DataError("请去掉重复的陷波频率。")
    specification = dsp.Spectrum(np.empty(0), np.empty(0), (), freqs)
    result = dsp.apply_notch(audio, specification, Q)
    return result.y, result.poles


def detect_speech_events_stft(clean_sig, fs=8000, energy_threshold=0.15):
    """保留模板的 0.15 默认值。复现正式阶段三时显式传入 0.18。"""
    audio = _record(clean_sig, fs)
    frames = dsp.stft(dsp.pcm16(audio.x), audio.fs, 256)
    result = dsp.detect(frames, energy_threshold)
    return [tuple(row) for row in result.events.tolist()]
