"""本地独立评测。仅这里解析参考 NPZ。所有判定均在舍入前完成。"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import math
import struct
import zipfile
import zlib

import numpy as np

from .dsp import (ANALYSIS_FS, DataError, Filtered, Frames, Prediction,
                  Recording, intervals, pcm16)

MAX_REF = 3 * 1024 * 1024
REF_KEYS = {"clean_sig", "noisy_sig", "events", "fs", "f_whistle"}


@dataclass(frozen=True)
class Reference:
    clean: np.ndarray
    noisy: np.ndarray
    events: np.ndarray
    whistle: float
    digest: str


def _read_array(data: bytes) -> np.ndarray:
    """先核对 NPY 头与长度，再分配数组。课程基准只包含实数。"""
    stream = BytesIO(data)
    version = np.lib.format.read_magic(stream)
    if version == (1, 0):
        shape, _, dtype = np.lib.format.read_array_header_1_0(stream)
    elif version == (2, 0):
        shape, _, dtype = np.lib.format.read_array_header_2_0(stream)
    else:
        raise DataError("不支持这个参考数组格式。")
    if (len(shape) > 2 or any(x < 0 or x > MAX_REF for x in shape)
            or dtype.kind not in 'iuf' or dtype.itemsize > 8
            or math.prod(shape) * dtype.itemsize != len(data) - stream.tell()):
        raise DataError("参考数据的类型或维度不符合课程格式。")
    array = np.load(BytesIO(data), allow_pickle=False)
    if not np.isfinite(array).all():
        raise DataError("参考数组含有缺失或无穷数值。")
    return array.astype(np.float64)


def load_reference(raw: bytes, audio: Recording) -> Reference:
    if not raw:
        raise DataError("未提供同源参考文件。可以定位口令，两个节点均无法判定。")
    if len(raw) > MAX_REF:
        raise DataError("参考文件超过 3 MiB，已跳过自测。")
    try:
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            members = archive.infolist()
            names = {m.filename for m in members}
            if len(members) != len(REF_KEYS) or names != {k + '.npy' for k in REF_KEYS}:
                raise DataError("需要生成器原始 ref.npz，须包含采样率、两份波形、哨声频率和参考区间。")
            if (sum(m.file_size for m in members) > MAX_REF
                    or any(m.compress_type not in (0, 8) or m.flag_bits & 1 for m in members)):
                raise DataError("基准包大小或压缩格式不符合要求。")
            arrays = {k: _read_array(archive.read(k + '.npy')) for k in REF_KEYS}
    except DataError:
        raise
    except (ValueError, SyntaxError, RuntimeError, OSError, EOFError, IndexError, KeyError,
            zipfile.BadZipFile, NotImplementedError, zlib.error, OverflowError, TypeError,
            struct.error, MemoryError, RecursionError) as exc:
        raise DataError("参考 NPZ 无法读取，请选回生成器输出的原始文件。") from exc
    clean, noisy, events = arrays['clean_sig'], arrays['noisy_sig'], arrays['events']
    if arrays['fs'].shape or arrays['f_whistle'].shape:
        raise DataError("采样率与哨声频率必须是单个数值。")
    if (audio.channels != 1 or not audio.pcm16 or audio.fs != ANALYSIS_FS
            or float(arrays['fs']) != audio.fs or clean.shape != audio.x.shape
            or noisy.shape != audio.x.shape):
        raise DataError("波形长度、采样率或声道不匹配。课程自测需原始 8 kHz 单声道 PCM16 WAV。")
    if (np.max(abs(noisy)) > 1 or np.max(abs(clean)) > 1 or np.sum(clean**2) <= 1e-12
            or not 0 < float(arrays['f_whistle']) < audio.fs / 2):
        raise DataError("基准波形或哨声数值异常，无法可靠判定。")
    if not np.array_equal(pcm16(noisy), pcm16(audio.x)):
        raise DataError("参考文件与音频不同源。逐点比对失败，已跳过两项自测。")
    if (events.ndim != 2 or events.shape[1] != 2 or len(events) == 0
            or np.any(events < 0) or np.any(events > audio.seconds)
            or np.any(events[:, 0] >= events[:, 1]) or np.any(events[1:, 0] <= events[:-1, 1])):
        raise DataError("参考区间缺失、越界、重叠或顺序错误。")
    return Reference(clean, noisy, events, float(arrays['f_whistle']), sha256(raw).hexdigest())


def _snr(clean: np.ndarray, x: np.ndarray) -> float:
    return float(10.0 * np.log10(np.sum(clean ** 2) / (np.sum((x - clean) ** 2) + 1e-12)))


def evaluate_filter(ref: Reference, fil: Filtered) -> dict:
    if (fil.y.shape != ref.clean.shape or not np.isfinite(fil.y).all()
            or fil.poles.ndim != 1 or not np.isfinite(fil.poles).all()):
        raise DataError("滤波结果与参考长度不符，或极点数值异常。")
    before, after = _snr(ref.clean, ref.noisy), _snr(ref.clean, fil.y)
    improvement = after - before
    count = len(fil.poles)
    stable = fil.radius is not None and fil.radius < 1.0
    reasons = []
    if improvement < 8:
        reasons.append("信噪比提升不足 8 dB")
    if count < 4:
        reasons.append("有效极点少于 4 个")
    if count and not stable:
        reasons.append("存在模值不小于 1 的极点")
    return dict(snr_in=before, snr_out=after, delta_snr=improvement, pole_count=count,
                max_pole=fil.radius, stable=stable if count else None,
                whistle_error=None if fil.whistle is None else abs(fil.whistle - ref.whistle),
                passed=not reasons, reasons=reasons)


def validate_prediction(frames: Frames, pred: Prediction, samples: int) -> None:
    t, mask, energy = frames.time, pred.active, frames.energy
    hop = frames.nperseg - frames.noverlap
    if not 0 < hop <= frames.nperseg or samples < frames.nperseg:
        raise DataError("窗长或重叠量与本次音频不符。")
    expect = np.arange(math.ceil(samples / hop) + 1) * hop / ANALYSIS_FS
    if (t.shape != expect.shape or mask.shape != t.shape or energy.shape != t.shape
            or not np.isfinite(t).all() or not np.allclose(t, expect, atol=1e-10, rtol=0)):
        raise DataError("帧时间轴、能量或掩码与本次采样不匹配。")
    if (not np.isfinite(energy).all() or not np.all((0 <= energy) & (energy <= 1))
            or not 0.001 <= pred.threshold <= 0.99 or not np.isin(mask, [0, 1]).all()
            or not np.array_equal(mask, energy > pred.threshold)):
        raise DataError("本轮门限、能量和逐帧判决不一致。")
    if not np.array_equal(pred.events, intervals(t, mask)):
        raise DataError("区间和本次逐帧判决不一致。")


def reference_mask(ref: Reference, frames: Frames) -> np.ndarray:
    """只给自测和自测后的本机讲解使用。与教师的闭区间规则一致。"""
    truth = np.zeros(len(frames.time), dtype=bool)
    for start, end in ref.events:
        truth |= (frames.time >= start) & (frames.time <= end)
    return truth


def evaluate_events(ref: Reference, frames: Frames, pred: Prediction) -> dict:
    validate_prediction(frames, pred, len(ref.noisy))
    truth = reference_mask(ref, frames)
    active = pred.active.astype(bool)
    overlap = int(np.sum(truth & active))
    union = int(np.sum(truth | active))
    correct = int(np.sum(truth == active))
    # 与课程版本一致，含分母的 1e-8，显示数值不参与判定。
    iou = overlap / (union + 1e-8) * 100.0
    accuracy = correct / len(truth) * 100.0
    score = 0.6 * iou + 0.4 * accuracy
    reasons = []
    if score < 80.0:
        reasons.append("综合分低于 80%")
    if len(pred.events) != len(ref.events):
        reasons.append("检出段数与参考段数不符")
    return dict(iou=iou, accuracy=accuracy, score=score, passed=not reasons, reasons=reasons,
                intersection=overlap, union=union, correct=correct, total=len(truth),
                false_positive=int(np.sum(active & ~truth)), false_negative=int(np.sum(~active & truth)),
                predicted=int(active.sum()), actual=int(truth.sum()),
                expected_count=len(ref.events), count=len(pred.events))
