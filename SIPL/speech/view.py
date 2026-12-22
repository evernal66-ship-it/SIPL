"""从本次实测数组生成浏览器及本机报告使用的图。"""
from __future__ import annotations

from base64 import b64encode
from io import BytesIO

from PIL import Image
import numpy as np

from . import dsp, grade
from .engine import Session


def b64(content):
    return b64encode(content).decode('ascii')


def reduce_peaks(x: np.ndarray, bins: int):
    k = np.linspace(0, len(x), min(bins, len(x))+1, dtype=int)[:-1]
    return np.maximum.reduceat(x, k)


def heatmap(db: np.ndarray):
    """纵轴低频在下，高频在上。灰度间隔固定于 −80 至 −10 dB。"""
    palette = np.array([[13,28,35],[18,43,51],[22,70,78],[27,107,110],
                        [59,160,147],[146,213,166],[247,225,132],[255,255,223]], float)
    norm = np.clip((db[::-1, :] + 80) / 70, 0, 1) * (len(palette)-1)
    loc = np.arange(len(palette))
    rgb = np.stack([np.interp(norm,loc,col) for col in palette.T], axis=-1).astype(np.uint8)
    image = Image.fromarray(rgb)
    if image.width>1260:
        image = image.resize((1260, image.height),Image.Resampling.BOX)
    stream = BytesIO()
    image.save(stream, format="PNG", compress_level=2)
    return stream.getvalue()


def stage_plots(s: Session):
    s.plan()
    orig = dsp.stft(dsp.pcm16(s.audio.x), s.audio.fs, s.options.window)
    return heatmap(orig.db), heatmap(s.frames.db)


def charts(s: Session):
    s.plan()
    a, f, frm = s.audio, s.filtered, s.frames
    before, after = stage_plots(s)
    at = s.spectrum.hz <= 2000
    old = s.spectrum.magnitudes[at]
    new = (abs(np.fft.rfft(f.pcm.astype(float)/32768))/len(f.pcm))[at]
    traces = []
    for y, fft, pic in [(a.x,old,before), (f.pcm/32768.0,new,after)]:
        traces.append(dict(wave=reduce_peaks(abs(y),1440).round(5).tolist(),
                           fft=reduce_peaks(fft,960).round(8).tolist(), image=b64(pic)))
    enhance = s.acoustics.enhanced
    keys=['original','filtered']
    adaptive=s.advice.alternative
    for key,pcm in [('enhanced',enhance),('adaptive',adaptive)]:
        if pcm is None:
            continue
        keys.append(key)
        y=pcm.astype(float)/32768
        fft=(abs(np.fft.rfft(y))/len(y))[at]
        traces.append(dict(wave=reduce_peaks(abs(y),1440).round(5).tolist(),
                           fft=reduce_peaks(fft,960).round(8).tolist(),
                           image=b64(heatmap(dsp.stft(pcm,a.fs,s.options.window).db))))
    truth=grade.reference_mask(s.reference,frm).astype(int).tolist() if s.reference else None
    return dict(tracks=traces,track_keys=keys,
                adaptive=b64(dsp.write_wav(adaptive,a.fs)) if adaptive is not None else None,energy=frm.energy.tolist(), t=frm.time.tolist(), truth=truth,
                active=s.selected.pred.active.tolist(),
                peak_levels=[dict(hz=freq, before=float(old[i]), after=float(new[i]))
                             for freq in f.frequencies
                             for i in [min(len(old)-1,round(freq*a.seconds))]],
                filtered=b64(dsp.write_wav(f.pcm,a.fs)),
                enhanced=b64(dsp.write_wav(enhance,a.fs)) if enhance is not None else None,
                original=b64(dsp.write_wav(dsp.pcm16(a.x),a.fs)))


def event_text(events):
    return '、'.join(f"{a:.2f}–{b:.2f} s" if b == round(b,2)
                    else f"{a:.2f}–{int(b*1000)/1000:.3f} s" for a,b in events) or "未检出"


def summary(info):
    mode = dict(fixed='固定门限',compare='对照调参',blind='盲测估计')[info['options']['mode']]
    title = "DEMO 合成示范" if info['sample']=='DEMO' else "本地录音"
    freqs = '、'.join(f'{v:g}' for v in info['notches'])
    one,two = info['node1'],info['node2']
    rows = [
        f"SIPL　{title}　/　{mode}",f"批次　{info['run_id']}",
        f"输入　{info['fs']} Hz，{info['seconds']:.6g} 秒，{info['channels']} 声道",
        f"候选声段　{len(info['events'])} 段　{event_text(info['events'])}",
        (f"陷波频率　{freqs} Hz　Q = {info['options']['q']:g}" if freqs else "未发现满足课程规则的强峰，未执行陷波。"),
        (f"极点　{info['poles']} 个，最大模 {info['radius']:.8f}" if info['radius'] is not None else "没有极点可检查。"),
        f"定位　{info['analysis_fs']} Hz，180–800 Hz，Hann 窗 {info['options']['window']} 点，重叠 {info['noverlap']} 点，采用门限 {info['threshold']:g}",
    ]
    if info.get('acoustic'):
        from .acoustics import overview
        measured=info['acoustic']
        rows[3] = '课程能量法 · '+rows[3]
        lines = overview(measured)
        if measured['voice']['intervals']:
            lines.append('人声时段　'+'、'.join(f'{a:.3f}–{b:.3f} s' for a,b in measured['voice']['intervals']))
        rows[3:3] = lines
    if info.get('advice'):
        d=info['advice']
        rows[3:3]=['',d['label']+'　·　推荐'+d['name'],d['headline'],d['reason'],d['next'],*d['cautions'],'']
    if one is not None and two is not None:
        rows += [f"节点一　{'通过' if one['passed'] else '未通过'}　信噪比 {one['snr_in']:+.2f} → {one['snr_out']:+.2f} dB，提升 {one['delta_snr']:+.2f} dB",
                 f"节点二　{'通过' if two['passed'] else '未通过'}　综合分 {two['score']:.2f}%　检出 {two['count']} 段，参考 {two['expected_count']} 段",
                 f"交并比　{two['intersection']}/{two['union']} = {two['iou']:.2f}%　帧一致率 {two['correct']}/{two['total']} = {two['accuracy']:.2f}%",
                 f"漏检 {two['false_negative']} 帧，误报 {two['false_positive']} 帧。"]
        rows.extend(one['reasons']+two['reasons'])
    else:
        rows += [info['issue']] if info.get('acoustic') else ["两个节点均无法判定。",info['issue']]
    if info.get('acoustic'):
        rows.extend(x for x in info['acoustic']['notes'] if x not in rows)
    rows += ["", "检测记录"]
    for i,t in enumerate(info['trials']):
        note=f"{t['grade']['score']:.2f}%" if t['grade'] else "无法判定"
        rows.append(f"{i+1}　门限 {t['threshold']:g}　有声 {t['active']} 帧　{len(t['events'])} 段　{note}　{t['reason']}")
    rows += [info['stop'],*info['warnings'],"","本机测量用于学习和核对。候选段不代表已识别语义，结果不代表平台成绩。"]
    if len(info['trials']) > 1:
        rows.append("本次对照使用了当前参考的评分反馈，不能作为未知样本的盲测成绩。")
    return "\n".join(rows)+"\n"
