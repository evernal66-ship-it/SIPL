"""本机环境声音线索与同一段录音的非重叠窗口检索。不会改变课程检测或人声增强。

YAMNet architecture and feature parameters: Copyright 2019 The TensorFlow Authors.
Apache-2.0, see models/yamnet-LICENSE.txt. SIPL uses a NumPy/SciPy frontend,
an ONNX conversion, a limited display vocabulary, and within-recording retrieval.
"""
from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
from math import gcd
from pathlib import Path
from threading import Lock

import numpy as np
from scipy import fft, signal

MODEL = Path(__file__).with_name("models") / "yamnet.onnx"
MODEL_HASH = "5beacbd5619e581889800614e91694eee7a3c7b0d4c6a769ac8455d2639febda"
MODEL_NAME = "Google YAMNet"
DIMENSION = 1024
FS = 16000
FRAME, STEP, NFFT = 400, 160, 512
PATCH, HOP = 96, 48
SUPPORT = (PATCH - 1) * STEP + FRAME       # 96 帧覆盖 0.975 秒实际波形
STRIDE = HOP * STEP                        # 每 0.48 秒取一次
THRESHOLD = .30
_INIT_LOCK = Lock()

# 仅显示官方类别表中的少数非敏感声音类别。模型的 Silence 类也可能来自 125 Hz 以下
# 的持续音，所以静音只按输入波形判断。不同类别分值不能相加。
_LABELS = {
    0: "说话声", 2: "说话声", 3: "说话声", 24: "歌声", 35: "口哨声",
    132: "音乐", 262: "音乐", 387: "提示音", 388: "提示音", 396: "哨声",
    475: "提示音", 490: "嗡鸣声", 495: "纯音",
    507: "噪声", 508: "环境噪声", 509: "静电杂音",
    510: "工频嗡声", 514: "白噪声", 515: "粉红噪声",
}
_IDS = tuple(_LABELS)


@lru_cache(maxsize=1)
def _model(path):
    import onnxruntime as ort
    content = path.read_bytes()
    if sha256(content).hexdigest() != MODEL_HASH:
        raise ValueError("YAMNet 权重与发行版不符。")
    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    options.log_severity_level = 3
    return ort.InferenceSession(content, sess_options=options, providers=["CPUExecutionProvider"])


@lru_cache(maxsize=1)
def _basis():
    """周期 Hann 窗及与 tf.signal.linear_to_mel_weight_matrix 相同的梅尔三角滤波器。"""
    hann = signal.windows.hann(FRAME, sym=False).astype(np.float32)
    bins = np.log1p(np.arange(NFFT // 2 + 1) * (FS / NFFT / 700.0))
    edges = np.linspace(np.log1p(125 / 700), np.log1p(7500 / 700), 66)
    up = (bins[:, None] - edges[:-2]) / (edges[1:-1] - edges[:-2])
    down = (edges[2:] - bins[:, None]) / (edges[2:] - edges[1:-1])
    mel = np.maximum(0., np.minimum(up, down)).astype(np.float32)
    hann.flags.writeable = mel.flags.writeable = False
    return hann, mel


def _patches(samples, fs):
    """保留原声电平。末尾按官方模型的 0.48 秒步长补齐，时间标签另截回原长度。"""
    x = np.asarray(samples, dtype=np.float32)
    if fs != FS:
        common = gcd(fs, FS)
        x = signal.resample_poly(x, FS // common, fs // common)
    hops = max(0, (len(x) - SUPPORT + STRIDE - 1) // STRIDE)
    x = np.pad(x, (0, SUPPORT + hops*STRIDE - len(x)))
    hann, mel = _basis()
    frames = np.lib.stride_tricks.sliding_window_view(x, FRAME)[::STEP]
    spectrum = np.abs(fft.rfft(frames * hann, n=NFFT, workers=1))
    log_mel = np.log(spectrum @ mel + np.float32(.001))
    segments = np.lib.stride_tricks.sliding_window_view(log_mel, PATCH, axis=0)[::HOP]
    return np.ascontiguousarray(segments.transpose(0, 2, 1)[:, None, :, :])


def _infer(samples, fs):
    # ORT 的 CPU 会话可共享。不同请求的录音、向量和分值都保留在局部变量中。
    with _INIT_LOCK:
        session = _model(MODEL)
    patches = _patches(samples, fs)
    scores, vectors = [], []
    for lo in range(0, len(patches), 8):
        p, v = session.run(["scores", "embedding"], {"log_mel": patches[lo:lo+8]})
        scores.append(p)
        vectors.append(v)
    scores, vectors = np.concatenate(scores), np.concatenate(vectors)
    if (scores.shape != (len(patches), 521) or vectors.shape != (len(patches), DIMENSION)
            or not np.isfinite(scores).all() or not np.isfinite(vectors).all()):
        raise ValueError("YAMNet 输出无效。")
    return scores, vectors


def _neighbors(vectors):
    """排除所有共享输入采样点的窗口及零向量，并列时保留较早的窗口。"""
    values = np.asarray(vectors, dtype=np.float64)
    lengths = np.linalg.norm(values, axis=1)
    unit = values / np.maximum(lengths[:, None], 1e-12)
    cosine = np.clip(unit @ unit.T, -1., 1.)
    starts = np.arange(len(values)) * STRIDE
    overlap = np.abs(starts[:, None] - starts[None, :]) < SUPPORT
    cosine[overlap | (lengths[:, None] <= 1e-12) | (lengths[None, :] <= 1e-12)] = -np.inf
    result = []
    for row in cosine:
        j = int(np.argmax(row))
        result.append((j+1, round(float(row[j]), 6)) if np.isfinite(row[j]) else (None, None))
    return result


def _windows(scores, vectors, seconds):
    nearest = _neighbors(vectors)
    rows = []
    for i, subset in enumerate(scores[:, _IDS]):
        index = int(np.argmax(subset))
        score = float(np.clip(subset[index], 0., 1.))
        name = _LABELS[_IDS[index]] if score >= THRESHOLD else "无明显线索"
        other, cosine = nearest[i]
        rows.append(dict(index=i+1, start_s=(i*STRIDE)/FS, end_s=min(seconds, (i*STRIDE+SUPPORT)/FS),
                         label=name, score=round(score, 6), other=other, cosine=cosine))
    return rows


def analyze(x, fs):
    """返回有限的本地声学线索。无模型或录音异常时，其他分析仍可继续。"""
    def result(status, note, windows=None):
        return dict(status=status, model=MODEL_NAME, dimension=DIMENSION, note=note,
                    windows=windows if windows is not None else [])

    try:
        samples = np.asarray(x, dtype=np.float64)
        if (samples.ndim != 1 or not isinstance(fs, (int, np.integer)) or not 8000 <= fs <= 48000
                or len(samples) > 30*fs or not np.isfinite(samples).all()):
            return result("unavailable", "声音线索需要 8–48 kHz 的单声道有效录音，最长 30 秒。")
        fs = int(fs)
        seconds = len(samples) / fs
        if seconds < SUPPORT / FS:
            return result("short", "录音不足 0.975 秒，未凑满第一个分析窗，跳过声音线索和相似时段检索。")
        if np.ptp(samples) < 1e-7:
            return result("silent", "录音静音或只有恒定偏置，没有足够的声音变化可供检索。")
        if not MODEL.is_file():
            return result("unavailable", "未找到本地 YAMNet 模型，其他分析不受影响。")
        scores, vectors = _infer(samples, fs)
        rows = _windows(scores, vectors, seconds)
    except Exception:
        # ORT 的异常随平台、动态库与部署版本而异，不能因此中止整份录音分析。
        return result("unavailable", "本地 YAMNet 未能完成分析，请检查模型与运行环境。其他测量仍可使用。")
    return result("ok", "按原声每 0.48 秒取一窗，覆盖 0.975 秒，末窗按需补零。"
                  "仅显示选定类别中的最高分，低于 0.30 标为无明显线索。"
                  "用 1 024 维声音向量的余弦值寻找同一录音中最相似的非重叠窗口，没有可比窗口时留空。"
                  "低频声可能漏检，音乐和噪声可能误判，声音相似不能确认内容或说话人。", rows)

