"""课程基础图。只读本批次的信号与判断，各次绘制不共用画布或字体对象。"""
from __future__ import annotations

from io import BytesIO
from math import floor, log10
import os
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import signal

from . import dsp, grade

if TYPE_CHECKING:
    from .engine import Session


SIZE = 1920, 1080
INK, MUTED = "#102f42", "#456276"
TEAL, BLUE, RED, PURPLE = "#007967", "#315fa9", "#b74912", "#704899"
GRID, AXIS, FAINT = "#dce6ed", "#91a9ba", "#eef4f7"
LEFT, RIGHT = 164, 1760
TOP, LOWER = (258, 510), (632, 884)


def _font_path(bold):
    root = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    names = ("msyhbd.ttc", "msyh.ttc", "simhei.ttf", "simsun.ttc") if bold else (
        "msyh.ttc", "simhei.ttf", "simsun.ttc")
    for name in names:
        if (root / name).is_file():
            return str(root / name)
    raise OSError("绘制中文图表需要在 Windows 中安装微软雅黑、黑体或宋体。")


def _number(value):
    """最多六位有效数字。坐标标签避免负零和拥挤的尾零。"""
    return "0" if value == 0 else f"{value:.6g}".replace("-", "−")


def _ticks(end):
    target = end / 8
    order = 10 ** floor(log10(target))
    step = min((m * order for m in (1, 2, 2.5, 5, 10)), key=lambda x: abs(end / x - 8))
    return np.arange(1 + int(end / step + 1e-9)) * step


def _ceiling(peak):
    if peak < np.finfo(float).tiny:
        return 1.
    power = 10 ** floor(log10(peak))
    return next(f * power for f in (1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10, 12) if f * power >= peak)


def _xpos(box, pos, end):
    return box[0] + np.asarray(pos) * ((box[2] - box[0]) / end)


def _ypos(box, pos, low, high):
    return box[3] - (np.asarray(pos) - low) * ((box[3] - box[1]) / (high - low))


def _db(amplitude, limit):
    return 20 * np.log10(np.maximum(amplitude, 10 ** (limit / 20)))


def _dash(draw, x0, x1, y, color, width=3):
    for x in range(x0, x1, 25):
        draw.line((x, y, min(x + 15, x1), y), color, width)


class _Sheet:
    def __init__(self, session, number, title, detail):
        self.image = Image.new("RGB", SIZE, "white")
        self.draw = ImageDraw.Draw(self.image)
        self.fonts = {}
        self.paths = [_font_path(False), _font_path(True)]
        self.draw.rectangle((75, 38, 85, 64), TEAL)
        self.text(103, 50, f"SIPL    /    课程基础    /    {number:02}  ·  05", 25, TEAL, True)
        audio = session.audio
        channel = audio.channel_note
        self.text(1846, 50, f"{audio.seconds:.3f} s     /     {audio.fs:,} Hz     /     {channel}",
                  25, MUTED, anchor="rm")
        self.text(72, 115, title, 50, INK, True)
        filtered = session.filtered
        if filtered.frequencies:
            state = "陷波   " + "  ·  ".join(f"{f:g} Hz" for f in filtered.frequencies)
        else:
            state = "未匹配课程干扰峰   ·   直通"
        self.text(1846, 115, state, 30, TEAL if filtered.frequencies else MUTED, True, "rm")
        self.text(75, 171, detail, 26, MUTED)
        self.draw.line((75, 199, 1845, 199), GRID, 2)

    def text(self, x, y, label, size=25, color=INK, bold=False, anchor="lm"):
        key = size, bold
        if key not in self.fonts:
            self.fonts[key] = ImageFont.truetype(self.paths[bold], size,
                                                 layout_engine=ImageFont.Layout.BASIC)
        self.draw.text((round(x), round(y)), str(label), fill=color, font=self.fonts[key], anchor=anchor)

    def title(self, y, label, color=INK, note="", end=1846):
        self.draw.rounded_rectangle((75, y-13, 84, y+13), radius=3, fill=color)
        self.text(100, y, label, 28, color, True)
        if note:
            self.text(end, y, note, 24, MUTED, anchor="rm")

    def legend(self, y, labels):
        x = 1845
        for color, label in reversed(labels):
            self.text(x, y, label, 24, color, True, "rm")
            x -= int(self.fonts[24, True].getlength(label)) + 16
            self.draw.line((x - 48, y, x, y), color, 5)
            x -= 90

    def axes(self, box, extent, yticks, unit, *, opaque=False, xticks=None):
        x0, y0, x1, y1 = box
        low, high = yticks[0], yticks[-1]
        for v in yticks:
            y = round(_ypos(box, v, low, high))
            if not opaque:
                self.draw.line((x0, y, x1, y), AXIS if v == 0 else GRID, 2 if v == 0 else 1)
            self.draw.line((x0 - 7, y, x0, y), AXIS, 2)
            self.text(x0 - 18, y, _number(v), 23, MUTED, anchor="rm")
        for v in (_ticks(extent) if xticks is None else xticks):
            x = round(_xpos(box, v, extent))
            if not opaque:
                self.draw.line((x, y0, x, y1), GRID, 1)
            self.draw.line((x, y1, x, y1 + 6), AXIS, 2)
            self.text(x, y1 + 28, _number(v), 23, MUTED, anchor="mm")
        if not opaque:
            self.draw.line((x0, y0, x0, y1, x1, y1), AXIS, 2)
        self.text(x1 + 85, y1 + 28, unit, 23, MUTED, True, "rm")

    def save(self, caption):
        self.draw.rectangle((0, 961, SIZE[0], SIZE[1]), "#edf6f4")
        self.text(76, 1018, "读图", 27, TEAL, True)
        self.draw.line((163, 997, 163, 1039), "#a3c8c2", 2)
        self.text(193, 1018, caption, 26, INK)
        stream = BytesIO()
        self.image.save(stream, format="PNG", compress_level=4)
        return stream.getvalue()


def _wave_limits(x, columns):
    # 每列保留正负两个极值，单点尖峰不会因为抽点而消失。
    starts = np.arange(columns) * len(x) // columns
    return np.minimum.reduceat(x, starts), np.maximum.reduceat(x, starts)


def _waveform(s, pcm):
    sheet = _Sheet(s, 1, "原始录音与课程输出波形",
                   f"{len(pcm):,} 个采样点    /    横轴为时间（秒）    /    纵轴为相对满量程的带符号振幅，两个面板共用刻度")
    peak = max(np.max(np.abs(s.audio.x)), np.max(np.abs(pcm)))
    scale = _ceiling(peak)
    post = "课程陷波后" if s.filtered.frequencies else "直通输出，未做陷波"
    for x, bounds, label, color in ((s.audio.x, TOP, "原始录音", BLUE),
                                    (pcm, LOWER, post + "（PCM16）", TEAL)):
        box = (LEFT, bounds[0], RIGHT, bounds[1])
        rms = np.sqrt(np.mean(np.square(x)))
        db = f"{20 * np.log10(rms):.1f} dBFS" if rms > 0 else "静音"
        sheet.title(box[1]-30, label, color,
                    f"峰值  {_number(np.max(np.abs(x)))}     /     均方根  {db}")
        sheet.axes(box, s.audio.seconds, np.linspace(-scale, scale, 5), "s")
        lo, hi = _wave_limits(x, RIGHT-LEFT+1)
        top = np.rint(_ypos(box, hi, -scale, scale)).astype(int)
        bottom = np.rint(_ypos(box, lo, -scale, scale)).astype(int)
        for i, (y0, y1) in enumerate(zip(top.tolist(), bottom.tolist())):
            tx = LEFT + i
            sheet.draw.line((tx, y0, tx, y1), color)
            if i and (top[i-1] > y1 or bottom[i-1] < y0):
                a, b = (top[i-1], y1) if top[i-1] > y1 else (bottom[i-1], y0)
                sheet.draw.line((tx-1, int(a), tx, b), color, 2)
    note = ("上下两幅图按时间对齐。看停顿处的起伏是否变小，再听原本较响的片段是否保留。单靠音量无法判定降噪质量。"
            if s.filtered.frequencies else
            "未启用陷波。下图为直通音频转成 PCM16 后的波形，若有微小差别，可能来自量化。两幅图使用同一振幅刻度。")
    return sheet.save(note)


def _peak_trace(hz, values, end, width):
    """横向压缩频谱时取每列最高峰，不能平均掉窄带干扰。"""
    stop = np.searchsorted(hz, end, side="right")
    freq, amp = hz[:stop], values[:stop]
    if len(amp) <= width + 1:
        return freq, amp
    edges = np.searchsorted(freq, (np.arange(width) + .5) * (end / width))
    starts = np.unique(np.r_[0, edges[edges < len(amp)]])
    return np.rint(freq[starts] * width / end) * (end / width), np.maximum.reduceat(amp, starts)


def _spectrum(s, pcm):
    spec = s.spectrum
    raw = spec.magnitudes
    same = np.array_equal(s.audio.x, pcm)
    post = raw if same else np.abs(np.fft.rfft(pcm)) / len(pcm)
    sheet = _Sheet(s, 2, "单边频谱与低频细节",
                   f"频率分辨率  {s.audio.fs / len(pcm):.4g} Hz    /    课程幅度 A = |FFT| / N，正频率不加倍    /    横轴为频率（Hz）")
    sheet.title(228, f"0–{s.audio.fs/2:g} Hz   ·   20 × log10(A)（dB，下限 −100）")
    labels = ([(TEAL, "原始与直通输出重合")] if same else
              [(BLUE, "原始录音"), (TEAL, "课程陷波后" if s.filtered.frequencies else "直通输出（PCM16）")])
    sheet.legend(228, labels)
    stop = np.searchsorted(spec.hz, 2000, side="right")
    scale = _ceiling(max(raw[:stop].max(), post[:stop].max()))
    note = "原始幅度达到 0.08 才可能入选" if scale < .08 else "橙色虚线为课程找峰高度 0.08"
    sheet.title(602, "低频放大   ·   线性幅度 A", note=note)
    traces = [(post, TEAL, 3)] if same else [(raw, BLUE, 5), (post, TEAL, 2)]
    for bounds, end, limits in ((TOP, s.audio.fs/2, np.linspace(-100, 0, 5)),
                                (LOWER, 2000, np.linspace(0, scale, 5))):
        box = (LEFT, bounds[0], RIGHT, bounds[1])
        sheet.axes(box, end, limits, "Hz")
        for values, color, weight in traces:
            hz, amp = _peak_trace(spec.hz, values, end, RIGHT-LEFT)
            y = _db(amp, -100) if bounds == TOP else amp
            points = np.column_stack((_xpos(box, hz, end), _ypos(box, y, limits[0], limits[-1])))
            sheet.draw.line(np.rint(points).astype(int).ravel().tolist(), color, weight)
    if scale >= .08:
        _dash(sheet.draw, LEFT, RIGHT, round(_ypos(box, .08, 0, scale)), RED)
    measured = []
    for f in s.filtered.frequencies:
        # 课程中心频率已舍入至 0.1 Hz。长录音中同一舍入结果可能对应多个频点。
        lo, hi = np.searchsorted(spec.hz, [f - .050001, f + .050001])
        idx = lo + np.argmax(raw[lo:hi])
        x = round(_xpos(box, spec.hz[idx], 2000))
        y = round(_ypos(box, raw[idx], 0, scale))
        sheet.draw.ellipse((x-7, y-7, x+7, y+7), fill=BLUE, outline="white", width=2)
        sheet.text(x+15, max(y-16, box[1]+9), f"{f:g} Hz", 23, BLUE, True)
        measured.append(f"{f:g} Hz 附近  {raw[idx]:.5f} → {post[idx]:.5f}")
    return sheet.save(("同一频点的幅度 A    /    " + "      /      ".join(measured)) if measured else
                      "课程只在 48–52 Hz 和 850–1650 Hz 内选合格窄峰。本次没有匹配峰，无法据此断言录音中没有其他噪声。")


def _palette():
    # 单调增亮的连续色表，两张语谱图严格使用同一组映射。
    stops = np.array([(11, 23, 51), (33, 57, 111), (35, 103, 145), (25, 151, 155),
                      (107, 193, 150), (218, 224, 126), (255, 249, 188)])
    pts = np.linspace(0, len(stops)-1, 256)
    return np.rint(np.column_stack([np.interp(pts, np.arange(len(stops)), c)
                                   for c in stops.T])).astype(np.uint8)


def _heatmap(db, seconds, hop, w, h):
    """对齐帧中心与真实时间，最后一帧的补零不能把整幅图拉长。"""
    # 只在帧密度高于像素密度时做横向峰值压缩。
    step = seconds / hop / (w-1)
    if step > 1:
        cuts = np.ceil((np.arange(w) - .5) * step).astype(int)
        cuts[0] = 0
        db = np.maximum.reduceat(db[:, :int(np.ceil((w-.5)*step))], cuts, axis=1)
        step = 1.
    levels = np.clip(np.rint((db[::-1] + 90) * (255/90)), 0, 255).astype(np.uint8)
    src = Image.fromarray(levels)
    dy = (src.height - 1) / (h-1)
    # Pillow 的像素中心为 i + 0.5。上下边界分别对齐 2 kHz 和 0 Hz。
    region = ((1-step)/2, (1-dy)/2, min(src.width, .5+(w-.5)*step), src.height-(1-dy)/2)
    return src.resize((w, h), Image.Resampling.BILINEAR, box=region)


def _hop(frm):
    return (frm.nperseg - frm.noverlap) / dsp.ANALYSIS_FS


def _spectrogram(s):
    frm = s.frames
    hop = _hop(frm)
    before = dsp.pcm16(s.audio.x)
    original = frm if np.array_equal(before, s.filtered.pcm) else dsp.stft(before, s.audio.fs, frm.nperseg)
    sheet = _Sheet(s, 3, "处理前后语谱图",
                   f"两路均按 PCM16、8 kHz 分析    /    Hann 窗 {frm.nperseg} 点    /    帧移 {hop*1000:g} ms    /    横轴为时间（秒），纵轴为频率（Hz）")
    palette = _palette()
    right = 1614
    post = "课程陷波后" if s.filtered.frequencies else "直通输出，未做陷波"
    for db, bounds, label, color in ((original.db, TOP, "原始录音", BLUE),
                                     (frm.db, LOWER, post, TEAL)):
        box = (LEFT, bounds[0], right, bounds[1])
        heat = _heatmap(db, s.audio.seconds, hop, right-LEFT+1, bounds[1]-bounds[0]+1)
        heat.putpalette(palette.tobytes())
        sheet.image.paste(heat.convert("RGB"), (LEFT, bounds[0]))
        sheet.title(bounds[0]-30, label, color)
        sheet.axes(box, s.audio.seconds, [0, 500, 1000, 1500, 2000], "s", opaque=True)
    sheet.text(1746, 228, "幅度（dB）", 24, INK, True, "mm")
    bar = (1704, TOP[0], 1746, LOWER[1])
    colorbar = Image.fromarray(palette[::-1, None]).resize((bar[2]-bar[0], bar[3]-bar[1]+1),
                                                           Image.Resampling.NEAREST)
    sheet.image.paste(colorbar, bar[:2])
    for db in range(0, -91, -15):
        y = round(_ypos(bar, db, -90, 0))
        sheet.draw.line((bar[2], y, bar[2]+7, y), AXIS, 2)
        sheet.text(bar[2]+17, y, _number(db), 23, MUTED)
    return sheet.save("上下共用一条色标。越亮表示该时刻、该频率的幅度越大。横向亮线常对应持续音，局部亮斑需结合原声判断。")


def _mask_spans(mask, times, hop):
    edges = np.diff(np.pad(np.asarray(mask, dtype=np.int8), (1, 1)))
    starts = times[edges[:-1] == 1] - hop / 2
    ends = times[edges[1:] == -1] + hop / 2
    return np.column_stack((starts, ends))


def _strip(sheet, box, end, spans, y, name, info, color):
    x0, _, x1, _ = box
    sheet.text(74, y-16, name, 25, color, True)
    sheet.text(74, y+16, info, 22, MUTED)
    sheet.draw.rectangle((x0, y-20, x1, y+20), FAINT)
    if spans is None:
        sheet.text(x0+17, y, "未提供或未匹配同源参考，无法逐帧对照。", 22, MUTED)
        return
    coords = np.clip(np.rint(_xpos(box, spans, end)), x0, x1).astype(int)
    for left, right in coords.tolist():
        sheet.draw.rectangle((left, y-20, max(left, right-1), y+20), color)


def _energy(s):
    frm, pred = s.frames, s.selected.pred
    hop, events = _hop(frm), pred.events
    end = max(s.audio.seconds, frm.time[-1], events[-1, 1] if len(events) else 0)
    chosen = str(pred.threshold)
    low, high = dsp.BAND_HZ
    sheet = _Sheet(s, 4, "逐帧能量与候选时段",
                   f"第 {s.best+1} 次检测    /    实际门限 {chosen}    /    窗长 {frm.nperseg} 点    /    帧移 {1000*hop:g} ms    /    共 {len(frm.time):,} 帧    /    横轴按帧中心时间（秒）")
    sheet.title(228, f"{low}–{high} Hz 频带的归一化能量")
    sheet.legend(228, [(TEAL, "逐帧能量"), (RED, "判断门限  " + chosen)])
    box = (265, TOP[0], RIGHT, 567)
    x0, y0, x1, y1 = box
    ticks = _ticks(end)
    x = np.rint(_xpos(box, frm.time, end)).astype(int)
    y = np.rint(_ypos(box, frm.energy, 0, 1)).astype(int)
    line = np.column_stack((x, y)).ravel().tolist()
    sheet.draw.polygon([x0, y1, *line, int(x[-1]), y1], fill="#d8f0ea")
    sheet.axes(box, end, np.linspace(0, 1, 5), "s", xticks=ticks)
    sheet.draw.line(line, TEAL, 4, joint="curve")
    if len(x) <= 300:
        for cx, cy in zip(x.tolist(), y.tolist()):
            sheet.draw.ellipse((cx-3, cy-3, cx+3, cy+3), TEAL)
    _dash(sheet.draw, x0, x1, round(_ypos(box, pred.threshold, 0, 1)), RED, 4)
    for v in ticks:
        tx = round(_xpos(box, v, end))
        sheet.draw.line((tx, 626, tx, 895), GRID, 2)
        sheet.text(tx, 920, _number(v), 23, MUTED, anchor="mm")
    sheet.text(x1+85, 920, "s", 23, MUTED, True, "rm")
    active = _mask_spans(pred.active, frm.time, hop)
    _strip(sheet, box, end, active, 665, "逐帧判断", f"{int(pred.active.sum()):,} 帧为 1", TEAL)
    _strip(sheet, box, end, events, 759, "保留时段", f"{len(events)} 段", BLUE)
    ref = grade.reference_mask(s.reference, frm) if s.reference is not None else None
    reference = _mask_spans(ref, frm.time, hop) if ref is not None else None
    label = f"{int(ref.sum()):,} 帧为 1" if ref is not None else "未核验"
    _strip(sheet, box, end, reference, 853, "参考判断", label, PURPLE if ref is not None else MUTED)
    return sheet.save(f"能量严格大于门限才记 1。蓝条只保留首尾帧中心相距至少 {dsp.MIN_EVENT:g} 秒的连续段。评分时按逐帧判断对照参考，含末端补零帧。")


def _response_data(filtered, fs):
    # 纳入精确中心频率，避免固定网格跳过极窄的工频凹口。
    hz = np.unique(np.r_[np.linspace(0, 2000, 4097), filtered.frequencies])
    gain = np.ones_like(hz)
    for f in filtered.frequencies:
        b, a = signal.iirnotch(f, filtered.q, fs=fs)
        _, h = signal.freqz(b, a, worN=hz, fs=fs)
        gain *= np.abs(h) ** 2
    return hz, np.clip(_db(gain, -80), -80, 0)


def _pole_plot(sheet, fil):
    # 实部与虚部使用相同的单位长度，近似重叠的零、极点用空心圈与叉号区分。
    cx, cy, r = 1512, 550, 225
    draw = sheet.draw
    sheet.text(1512, 237, "单程设计的零点与极点", 28, INK, True, "mm")
    draw.line((cx-r-32, cy, cx+r+32, cy), AXIS, 2)
    draw.line((cx, cy-r-32, cx, cy+r+32), AXIS, 2)
    draw.ellipse((cx-r, cy-r, cx+r, cy+r), outline=AXIS, width=3)
    for v in (-1, -.5, .5, 1):
        x, y = round(cx + v*r), round(cy - v*r)
        draw.line((x, cy-5, x, cy+5), AXIS, 2)
        draw.line((cx-5, y, cx+5, y), AXIS, 2)
        # ±1 附近的刻度让开单位圆和低频陷波的零点、极点。
        offset = 26 if abs(v) == 1 else 0
        sheet.text(x+v*offset, cy+29, _number(v), 21, MUTED, anchor="mm")
        sheet.text(cx-14, y-v*offset, _number(v), 21, MUTED, anchor="rm")
    sheet.text(cx-13, cy+25, "0", 21, MUTED, anchor="rm")
    sheet.text(cx+r+48, cy, "实部", 23, INK, True)
    sheet.text(cx+20, cy-r-34, "虚部", 23, INK, True)

    def marker(x, y, pole):
        if pole:
            draw.line((x-7, y-7, x+7, y+7), RED, 4)
            draw.line((x-7, y+7, x+7, y-7), RED, 4)
        else:
            draw.ellipse((x-11, y-11, x+11, y+11), outline=BLUE, width=3)
    for points, pole in ((fil.zeros, False), (fil.poles, True)):
        for z in points:
            marker(round(cx+z.real*r), round(cy-z.imag*r), pole)
    marker(1290, 846, False)
    sheet.text(1315, 846, "零点", 24, BLUE, True)
    marker(1437, 846, True)
    sheet.text(1462, 846, "极点", 24, RED, True)
    draw.line((1559, 846, 1596, 846), AXIS, 3)
    sheet.text(1607, 846, "单位圆", 24, MUTED, True)
    sheet.text(cx, 908, f"{len(fil.poles)} 个极点    /    最大模值 {fil.radius:.8f}", 26, INK, True, "mm")


def _pass_note(sheet, spec):
    sheet.text(1240, 239, "课程的找峰条件", 28, INK, True)
    sheet.text(1240, 315, "两段频带中都未选出合格干扰峰。", 27, MUTED)
    for (lo, hi), y in (((48, 52), 422), ((850, 1650), 595)):
        left = np.searchsorted(spec.hz, lo)
        right = np.searchsorted(spec.hz, hi, side="right")
        val = f"{np.max(spec.magnitudes[left:right]):.5f}" if right > left else "无频点"
        sheet.text(1240, y, f"{lo}–{hi} Hz", 30, BLUE, True)
        sheet.text(1240, y+56, f"带内最大幅度  {val}", 26, INK)
        sheet.draw.line((1240, y+113, 1828, y+113), GRID, 2)
    sheet.text(1240, 778, "局部峰须达到 0.08，还要满足峰间距。", 26, MUTED)
    sheet.text(1240, 852, "本次没有滤波器零点或极点。", 27, TEAL, True)


def _response(s):
    fil = s.filtered
    enabled = bool(fil.frequencies)
    detail = (f"品质因数 Q = {fil.q:g}    /    每节先正向再反向，双向幅度增益为单程幅度增益的平方"
              if enabled else "没有启用陷波器，直通增益为 1（0 dB）。此图描述数字滤波环节，不含 PCM16 量化。")
    sheet = _Sheet(s, 5, "双向陷波响应与零极点" if enabled else "直通响应与找峰条件", detail)
    sheet.title(238, "理论幅度增益（dB）", TEAL, "频率范围  0–2 000 Hz", end=1110)
    box = (LEFT, 299, 1060, 762)
    hz, gain = _response_data(fil, s.audio.fs)
    sheet.axes(box, 2000, [-80, -60, -40, -20, 0], "Hz")
    path = np.column_stack((_xpos(box, hz, 2000), _ypos(box, gain, -80, 0)))
    sheet.draw.line(np.rint(path).astype(int).ravel().tolist(), TEAL, 5, joint="curve")
    sheet.draw.line((1170, 223, 1170, 923), GRID, 2)
    if enabled:
        for f in fil.frequencies:
            x = round(_xpos(box, f, 2000))
            sheet.draw.ellipse((x-7, box[3]-7, x+7, box[3]+7), fill=TEAL)
            sheet.text(x+21, box[3]-29, f"{f:g} Hz", 25, TEAL, True)
        sheet.text(LEFT, 851, "各节单程的 −3 dB 带宽约为中心频率除以 Q", 24, MUTED)
        widths = "       /       ".join(f"{f:g} Hz  →  {f/fil.q:.2f} Hz" for f in fil.frequencies)
        sheet.text(LEFT, 905, widths, 26, INK, True)
        _pole_plot(sheet, fil)
        return sheet.save("左图下限为 −80 dB，实际录音还受首尾效应影响。右图的点可能重叠，判断单程稳定性应看极点最大模值是否小于 1。")
    sheet.text(LEFT, 852, "各频率的理论幅度不变。", 26, TEAL, True)
    sheet.text(LEFT, 907, "0 dB 表示原幅度通过，静音的波形振幅才是 0。", 24, MUTED)
    _pass_note(sheet, s.spectrum)
    return sheet.save("课程只针对指定范围内的窄带干扰。未匹配时不会强行压低任意频率，也没有滤波器极点可供判断。")


def render(session: Session) -> dict[str, bytes]:
    """导出五幅 16:9 课程图，恒定顺序、无随机批次与时间戳，不依赖报告模块。"""
    # 未规划的同一会话若被并发请求，首次检测和比较也只能运行一次。
    with session.render_lock:
        session.plan()
    pcm = session.filtered.pcm.astype(np.float64) / 32768.
    return {
        "waveform": _waveform(session, pcm),
        "spectrum": _spectrum(session, pcm),
        "spectrogram": _spectrogram(session),
        "energy": _energy(session),
        "response": _response(session),
    }

