"""Offline Mandarin drafts for a single recording. No cloud, prompts or on-disk audio.

Model and token provenance: models/asr/来源与许可.txt. The private input is always
the original selected mono channel. The labels below refer to review intervals,
not phonetic boundaries, calibrated quality scores or the course reference.
"""
from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
from math import gcd, log
from pathlib import Path
import re
from threading import Lock
from unicodedata import normalize

import numpy as np
from scipy import fft, signal

from . import activity

FOLDER = Path(__file__).with_name('models') / 'asr'
MODEL = FOLDER / 'model.int8.onnx'
TOKENS = FOLDER / 'tokens.txt'
MODEL_HASH = '32e5f17cc9a77d480f8d94bda97b7cc7a40965b6651b35385813f561a74129c8'
TOKEN_HASH = '6fed8c6c248516f38e7faa19404b57413e8ce259f1cbc1fa4aebc86eac32fdfd'
MODEL_NAME = 'Zipformer CTC Small（普通话）'
FS = 16000
FRAME, HOP, NFFT = 400, 160, 512
STRIDE_S = 4 * HOP / FS
_RUN_LOCK = Lock()
_UNAVAILABLE = '本机普通话转写模型未能运行。请用 Check.cmd 核对发行文件，其他分析仍可使用。'
_UNCERTAIN = '未能得到可靠的普通话文字。请试听原声，或换一段更清楚、语句更完整的录音。'


def describe():
    """Cheap presence check. Exact identities are checked before model loading."""
    try:
        ready = (MODEL.is_file() and MODEL.stat().st_size == 62666860 and
                 TOKENS.is_file() and TOKENS.stat().st_size == 13366)
    except OSError:
        ready = False
    return dict(available=ready, model=MODEL_NAME, language='zh',
                note='仅在本机转写当前片段的普通话。首次使用需加载模型，文字和时间请试听核对。'
                if ready else _UNAVAILABLE)


def _result(status, note, segments=None):
    rows = segments if status == 'ok' and segments else []
    return dict(status=status, model=MODEL_NAME, language='zh', note=note,
                text='\n'.join(row['text'] for row in rows), segments=rows)


@lru_cache(maxsize=1)
def _backend(model_path, tokens_path):
    """Shared weights and vocabulary only. No network or model-download hooks."""
    data = model_path.read_bytes()
    raw = tokens_path.read_bytes()
    if sha256(data).hexdigest() != MODEL_HASH or sha256(raw).hexdigest() != TOKEN_HASH:
        raise ValueError('模型或词表与本机发行版不符。')
    tokens = tuple(line.rsplit(' ', 1)[0] for line in raw.decode('utf8').splitlines())
    if len(tokens) != 1000 or tokens[:3] != ('<blk>', '<sos/eos>', '<unk>'):
        raise ValueError('词表不符。')
    import onnxruntime as ort
    cfg = ort.SessionOptions()
    cfg.log_severity_level = 3
    cfg.intra_op_num_threads = 2
    cfg.inter_op_num_threads = 1
    cfg.enable_cpu_mem_arena = False
    cfg.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    cfg.add_session_config_entry('session.intra_op.allow_spinning', '0')
    return ort.InferenceSession(data, sess_options=cfg, providers=['CPUExecutionProvider']), tokens


@lru_cache(maxsize=1)
def _basis():
    """Kaldi-style 80-band log FBANK for this model, not the display Mel chart."""
    bins = np.log1p(np.arange(NFFT//2+1) * FS / NFFT / 700)
    edges = np.linspace(np.log1p(20/700), np.log1p((FS/2)/700), 82)
    left = (bins[:, None] - edges[:-2]) / (edges[1:-1] - edges[:-2])
    right = (edges[2:] - bins[:, None]) / (edges[2:] - edges[1:-1])
    filters = np.maximum(0, np.minimum(left, right)).astype(np.float32)
    window = np.hanning(FRAME).astype(np.float32)**.85
    filters.flags.writeable = window.flags.writeable = False
    return window, filters


def _fbank(samples):
    # 25 ms frames every 10 ms, reflected edges, mean removal and pre-emphasis.
    # This Zipformer expects normalized waveforms. Do not multiply by 32768.
    margin = (FRAME-HOP)//2
    x = np.pad(samples, (margin, FRAME//2), mode='symmetric')
    rows = np.lib.stride_tricks.sliding_window_view(x, FRAME)[::HOP]
    rows = rows - rows.mean(axis=1, keepdims=True)
    rows[:, 1:] -= .97 * rows[:, :-1]
    rows[:, 0] *= .03
    window, filters = _basis()
    power = np.abs(fft.rfft(rows * window, n=NFFT, workers=1))**2
    return np.log(np.maximum(power @ filters, np.finfo(np.float32).eps))


def _tone_only(samples):
    """Reject sustained pure/modulated tones that can trip the speech detector."""
    frames = np.lib.stride_tricks.sliding_window_view(samples, NFFT)[::NFFT//2]
    y = (frames - frames.mean(axis=1, keepdims=True)) * np.hanning(NFFT)
    power = np.abs(fft.rfft(y, workers=1))**2
    totals = power.sum(axis=1)
    active = totals > max(float(totals.max()) * 1e-4, 1e-14)
    if not active.any():
        return True
    six = np.partition(power[active], -6, axis=1)[:, -6:].sum(axis=1)
    return bool(np.mean(six > .995 * totals[active]) > .96)


def _byte_map():
    # Icefall Byte-BPE uses printable, normalization-stable Unicode scalars as
    # byte labels. The first 32 replace control bytes; ASCII [32,126] is literal.
    high = [chr(n) for n in range(256, 423) if normalize('NFKC', chr(n)) == chr(n)]
    symbols = high[:32] + [chr(n) for n in range(32,127)] + high[32:]
    return {value: index for index, value in enumerate(symbols)}


_BYTES = _byte_map()


def _characters(logp, tokens):
    """Collapse CTC runs, then decode complete Byte-BPE characters in order."""
    ids = logp.argmax(axis=1)
    boundaries = np.flatnonzero(ids != np.r_[-1, ids[:-1]])
    groups = []
    for a, b in zip(boundaries, [*boundaries[1:], len(ids)]):
        index = int(ids[a])
        if index == 0:
            continue
        label = tokens[index]
        if not groups or label.startswith('▁') or index < 3:
            groups.append((float(a)*STRIDE_S, [], []))
        groups[-1][1].append(label.removeprefix('▁'))
        groups[-1][2].append(float(logp[a:b, index].max()))
    for offset, pieces, logs in groups:
        try:
            decoded = bytes(_BYTES[c] for c in ''.join(pieces)).decode('utf8')
        except (KeyError, UnicodeError):
            decoded = ''
        # No repaired bytes, special tokens, control characters or guessed words.
        if not re.fullmatch(r'[\u3400-\u9fff]', decoded):
            decoded = ''
        yield offset, decoded, sum(logs)/len(logs)


def _infer(samples):
    with _RUN_LOCK:
        model, tokens = _backend(MODEL, TOKENS)
        feat = _fbank(samples)
        if not np.isfinite(feat).all():
            raise ValueError('录音特征无效。')
        logp, lengths = model.run(['log_probs', 'log_probs_len'],
                                  {'x': feat[None], 'x_lens': np.array([len(feat)], np.int64)})
        if (lengths.shape != (1,) or logp.ndim != 3 or logp.shape[0] != 1
                or logp.shape[2] != len(tokens) or not 0 < lengths[0] <= logp.shape[1]):
            raise ValueError('模型输出长度不符。')
        rows = logp[0, :int(lengths[0])]
        if not np.isfinite(rows).all():
            raise ValueError('模型输出无效。')
        return list(_characters(rows, tokens))


def _review_intervals(spans, seconds):
    # Join short breaks first. Keep a little audio for the consonants at each end.
    merged = []
    for a, b in spans:
        if merged and a-merged[-1][1] < .45 and b-merged[-1][0] <= 8:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    result = []
    for i, (a, b) in enumerate(merged):
        lo = (merged[i-1][1]+a)/2 if i else 0.
        hi = (b+merged[i+1][0])/2 if i+1 < len(merged) else seconds
        result.append((max(lo, a-.22), min(b+.12, hi)))
    return result


def _credible(unit, width):
    """Conservative rejection heuristics. These are not measured accuracies."""
    if not unit or not all(char for _, char, _ in unit):
        return False
    if not width*.70 <= len(unit) <= max(2, width*11):
        return False
    text = ''.join(char for _, char, _ in unit)
    if re.search(r'(.)\1{3,}|(.{2,3})\2{3,}', text):
        return False
    if len(unit) == 1:
        return width < 1.3 and unit[0][2] >= log(.88)
    logs = [score for _, _, score in unit]
    return min(logs) >= log(.18) and sum(logs)/len(logs) >= log(.65)


def _captions(block, a, b):
    """Break long, uninterrupted speech at nearby gaps in the CTC emissions."""
    while len(block) > 30 or (len(block) > 6 and b-a > 8):
        possible = [i for i in range(3, min(30, len(block)-2))
                    if 3 <= block[i][0]-a <= 7 and b-block[i][0] >= .8]
        if not possible:
            break
        k = max(possible, key=lambda i: block[i][0]-block[i-1][0])
        cut = (block[k][0]+block[k-1][0])/2 + .12
        if not a+.5 < cut < b-.5:
            break
        yield a, cut, block[:k]
        a, block = cut, block[k:]
    yield a, b, block


def _segments(cues, spans, seconds):
    windows = _review_intervals(spans, seconds)
    parts = [[] for _ in windows]
    skipped = False
    # CTC peaks are approximate. Pick the nearest voice interval, rejecting
    # outputs with no nearby acoustic speech evidence instead of snapping them.
    for cue in cues:
        t = cue[0] + STRIDE_S/2
        distance, i = min((max(lo-t, 0., t-hi), i) for i, (lo, hi) in enumerate(windows))
        if distance > .15:
            skipped = True
            continue
        parts[i].append(cue)
    rows = []
    for (a, b), block in zip(windows, parts):
        # Check each caption separately so one incomplete word at the edge of
        # a long recording cannot erase unrelated, clear parts of that recording.
        for lo, hi, piece in _captions(block, a, b):
            if not _credible(piece, hi-lo):
                skipped = True
                continue
            rows.append(dict(start=round(lo, 6), end=min(seconds, round(hi, 6)),
                             text=''.join(c for _, c, _ in piece)))
    return rows, skipped


def recognize(session):
    """Return only local text and playback ranges. Never mutate the course run."""
    if session.demo or session.reference is not None:
        return _result('no_speech', '课程合成口令按时段检测和评分，不当作普通话录音转写。')
    try:
        audio = session.audio
        seconds = float(audio.seconds)
        original = np.asarray(audio.x, dtype=np.float32)
        if (not .25 <= seconds <= 30 or not 8000 <= audio.fs <= 48000
                or original.ndim != 1 or not np.isfinite(original).all()):
            return _result('uncertain', _UNCERTAIN)
        div = gcd(FS, audio.fs)
        x = signal.resample_poly(original, FS//div, audio.fs//div) if audio.fs != FS else original
        x = np.asarray(x - x.mean(dtype=np.float64), dtype=np.float32)
        peak = float(np.max(np.abs(x)))
        if peak < 1e-5 or _tone_only(x):
            return _result('no_speech', '录音基本静音或只包含持续的窄带声音，未给出文字。')
        voice, _ = activity.detect(x, FS)
        if voice['status'] == 'unavailable':
            return _result('unavailable', '本机人声检测不可用，已跳过转写。请用 Check.cmd 核对发行文件。')
        if not voice['intervals']:
            return _result('no_speech', '没有检出足够连续的人声。轻声、短音和强噪声都可能造成漏检。')
        if not describe()['available']:
            return _result('unavailable', _UNAVAILABLE)
        x *= min(16., max(1., .35/peak))
        rows, skipped = _segments(_infer(x), voice['intervals'], seconds)
        if not rows:
            return _result('uncertain', _UNCERTAIN)
        note = ('部分片段不够清楚，已略过。' if skipped else '')
        note += '普通话自动转写。时间按原声中的候选人声和停顿估计，分行仅供试听定位。请核对同音字、数字和术语。'
        return _result('ok', note, rows)
    except Exception:
        # File, CPU and ORT failures must not expose local paths or abort analysis.
        return _result('unavailable', _UNAVAILABLE)
