"""语音工具内核。这里没有参考答案、网络或第三方模型依赖。"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from math import gcd
import struct
import warnings

import numpy as np
from scipy import signal
from scipy.io import wavfile

ANALYSIS_FS = 8000
MAX_WAV = 12 * 1024 * 1024
MAX_SECONDS = 30
MIN_SECONDS = 0.25
BAND_HZ = (180, 800)
WINDOWS = (128, 256, 512)
MIN_EVENT = 0.15


class DataError(ValueError):
    """只包含可以展示给用户的本地错误。"""


@dataclass(frozen=True)
class Recording:
    x: np.ndarray
    fs: int
    channels: int
    pcm16: bool
    digest: str
    channel_pick: int = 0     # 0 为正常单声道或双声道均值，1/2 为相消时的左/右声道
    @property
    def channel_note(self):
        return ('左声道' if self.channel_pick==1 else '右声道') if self.channel_pick else ('双声道均值' if self.channels==2 else '单声道')

    @property
    def seconds(self):
        return len(self.x) / self.fs


@dataclass(frozen=True)
class Spectrum:
    hz: np.ndarray
    magnitudes: np.ndarray
    peaks: tuple[float, ...]
    targets: tuple[float, ...]


@dataclass(frozen=True)
class Filtered:
    y: np.ndarray                    # 双精度波形，节点一使用
    pcm: np.ndarray                  # 量化后的整数，供试听和检测
    poles: np.ndarray
    zeros: np.ndarray
    frequencies: tuple[float, ...]
    q: float
    whistle: float | None

    @property
    def radius(self):
        return float(np.max(abs(self.poles))) if len(self.poles) else None


@dataclass(frozen=True)
class Frames:
    time: np.ndarray
    energy: np.ndarray
    db: np.ndarray
    nperseg: int
    noverlap: int


@dataclass(frozen=True)
class Prediction:
    threshold: float
    active: np.ndarray               # 去短毛刺之前，保留逐帧原判决
    events: np.ndarray               # 去短毛刺以后，区间按课程规则取两位


def normalized_samples(samples: np.ndarray, *, require_unit_float: bool = True):
    """SciPy 读出的 24 位 PCM 也左对齐到 int32，统一按容器量程缩放。"""
    if samples.dtype.kind == 'i' and samples.dtype.itemsize in (2, 4):
        return samples.astype(np.float64) / (1 << (8 * samples.dtype.itemsize - 1))
    if samples.dtype == np.uint8:
        return (samples.astype(np.float64) - 128) / 128
    if samples.dtype.kind == 'f' and samples.dtype.itemsize in (4, 8):
        x = samples.astype(np.float64)
        if not np.isfinite(x).all() or (require_unit_float and np.max(np.abs(x)) > 1):
            raise DataError("浮点 WAV 的所有样本必须为 −1 到 1 的有限数值。")
        return x
    raise DataError("请传入浮点波形、uint8、int16 或 int32 PCM 音频。")


def read_wav(raw: bytes) -> Recording:
    if not 44 <= len(raw) <= MAX_WAV or raw[:4] != b'RIFF' or raw[8:12] != b'WAVE':
        raise DataError("请选择未压缩的 RIFF WAV 文件，大小不超过 12 MiB。")
    if int.from_bytes(raw[4:8], 'little') + 8 > len(raw):
        raise DataError("WAV 不完整，请重新导出音频。")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', wavfile.WavFileWarning)
            fs, samples = wavfile.read(BytesIO(raw))
    except (ValueError, IndexError, OSError, EOFError, TypeError, OverflowError, ZeroDivisionError,
            struct.error, KeyError, UnboundLocalError) as err:
        raise DataError("无法解析 WAV，请另存为标准 PCM WAV。") from err
    if not 8000 <= fs <= 48000 or samples.ndim not in (1, 2):
        raise DataError("请使用采样率在 8 至 48 kHz 之间的 WAV。")
    channels = 1 if samples.ndim == 1 else samples.shape[1]
    if channels not in (1, 2) or not MIN_SECONDS <= len(samples) / fs <= MAX_SECONDS:
        raise DataError("支持单声道或双声道，时长须在 0.25 至 30 秒之间。")
    x = normalized_samples(samples)
    pick=0
    if channels == 2:
        # 两路极性相反时直接取均值可能把明明有声的录音变成全零。
        # 均值比更强一路低超过 20 dB 时，保留强的一路并在报告中标明。
        mid = x.mean(axis=1)
        power = np.einsum('ij,ij->j',x,x)
        strong = int(np.argmax(power))
        if np.einsum('i,i->',mid,mid) < .01*power[strong]:
            pick=strong+1
            x=x[:,strong].copy()
        else:x=mid
    return Recording(x, int(fs), channels, samples.dtype == np.int16, sha256(raw).hexdigest(),pick)


def pcm16(x: np.ndarray) -> np.ndarray:
    """复现本课 soundfile 的 PCM16 写入，先按 32 位量程舍入，再取高 16 位。

    直接 floor(x*32768) 在整数边界下方的极小邻域里会少 1，
    导致同一次生成的 WAV 与 NPZ 被误判为不同源。
    """
    scaled = np.rint(np.asarray(x,dtype=np.float64) * (1 << 31))
    pcm32 = np.clip(scaled, -(1 << 31), (1 << 31)-1).astype(np.int64)
    return (pcm32 >> 16).astype('<i2')


def write_wav(samples: np.ndarray, fs: int) -> bytes:
    stream = BytesIO()
    wavfile.write(stream, fs, np.asarray(samples, dtype='<i2'))
    return stream.getvalue()


def analyze_spectrum(record: Recording) -> Spectrum:
    n, fs = len(record.x), record.fs
    hz = np.fft.rfftfreq(n, 1.0 / fs)
    magnitudes = np.abs(np.fft.rfft(record.x)) / n
    indices, _ = signal.find_peaks(magnitudes, height=0.08, distance=max(1, int(30 / (fs / n))))
    peaks = tuple(round(float(hz[k]), 1) for k in indices)
    # 仅在课程已知干扰带中取最强峰，保护其他语音谐波。
    targets = []
    for lo, hi in ((48.0, 52.0), (850.0, 1650.0)):
        band = [i for i in indices if lo <= hz[i] <= hi]
        if band:
            best = max(band, key=magnitudes.__getitem__)
            targets.append(round(float(hz[best]), 1))
    return Spectrum(hz, magnitudes, peaks, tuple(targets))


def apply_notch(record: Recording, spectrum: Spectrum, q: float) -> Filtered:
    if not np.isfinite(q) or not 20 <= q <= 45:
        raise DataError("品质因数 Q 应在 20 到 45 之间。")
    y = record.x.copy()
    poles, zeros = [], []
    for freq in spectrum.targets:
        if not 0 < freq < record.fs / 2:
            raise DataError("陷波频率超出当前音频范围。")
        b, a = signal.iirnotch(freq, q, fs=record.fs)
        z, p, _ = signal.tf2zpk(b, a)
        if not np.all(np.abs(p) < 1):
            raise DataError("滤波器存在不稳定极点，已停止处理。")
        y = signal.filtfilt(b, a, y)
        poles.extend(p)
        zeros.extend(z)
    if not np.isfinite(y).all():
        raise DataError("滤波结果异常，无法继续定位。")
    whistle = next((f for f in spectrum.targets if f > 800), None)
    return Filtered(y, pcm16(y), np.asarray(poles, complex), np.asarray(zeros, complex),
                    spectrum.targets, float(q), whistle)


def analysis_samples(pcm: np.ndarray, fs: int) -> np.ndarray:
    x = pcm.astype(np.float64) / 32768.0
    if fs == ANALYSIS_FS:
        return x
    common = gcd(fs, ANALYSIS_FS)
    return signal.resample_poly(x, ANALYSIS_FS // common, fs // common)


def stft(pcm: np.ndarray, fs: int, window: int) -> Frames:
    if window not in WINDOWS:
        raise DataError("只支持 128、256 或 512 点 Hann 窗。")
    x = analysis_samples(pcm, fs)
    overlap = window // 2
    f, time, matrix = signal.stft(x, fs=ANALYSIS_FS, window='hann',
                                  nperseg=window, noverlap=overlap)
    band = (f >= BAND_HZ[0]) & (f <= BAND_HZ[1])
    energy = np.sum(np.abs(matrix[band, :]) ** 2, axis=0)
    energy = energy / (np.max(energy) + 1e-12)
    db = 20 * np.log10(np.abs(matrix[f <= 2000]) + 1e-6)
    return Frames(time, energy, db, window, overlap)


def intervals(time: np.ndarray, active: np.ndarray) -> np.ndarray:
    edges = np.diff(np.pad(active.astype(np.int8), (1, 1)))
    starts, ends = time[np.flatnonzero(edges == 1)], time[np.flatnonzero(edges == -1) - 1]
    result = [(round(float(s), 2), round(float(e), 2))
              for s, e in zip(starts, ends) if e - s >= MIN_EVENT]
    return np.array(result, dtype=np.float64).reshape(-1, 2)


def detect(frames: Frames, threshold: float) -> Prediction:
    if not np.isfinite(threshold) or not 0.001 <= threshold <= 0.99:
        raise DataError("能量门限应在 0.001 至 0.99 之间。")
    active = (frames.energy > threshold).astype(np.int64)
    return Prediction(float(threshold), active, intervals(frames.time, active))
