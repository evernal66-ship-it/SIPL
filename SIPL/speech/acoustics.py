"""完整录音的可解释测量。人声轨不改动课程陷波、逐帧判决或参考自测。"""
from __future__ import annotations

from dataclasses import dataclass
import math
import numpy as np

from . import activity, dsp

WINDOW_S = .020
BANDS = (0, 80, 300, 1000, 4000)
SAMPLE = activity.MODEL.parent / 'reading.wav'


@dataclass(frozen=True)
class Acoustics:
    info: dict
    probabilities: np.ndarray
    pitch_time: np.ndarray
    pitch_hz: np.ndarray
    enhanced: np.ndarray | None       # 仅在人声增强实际执行时提供 PCM16
    times: np.ndarray
    mel: object
    levels: dict[str, np.ndarray]     # 同一组 20 ms 窗，静音为 -inf


def db(x):
    """相对数字满幅的电平。零没有有限的对数，保留为空值。"""
    return 20*math.log10(x) if x>0 else None


def display_db(value):
    return f'{value:.1f} dBFS' if value is not None else '静音'


def _rms(y):
    return float(np.sqrt(np.mean(np.square(y))))


def _grid(n, fs):
    edges = np.rint(np.arange(math.ceil(50*n/fs)+1)*fs/50).astype(int)
    edges[-1] = n
    return np.unique(edges)


def _level(x, edges):
    return np.sqrt(np.add.reduceat(np.square(x),edges[:-1])/np.diff(edges))


def _spectrum(x, fs, spectrum, n):
    # 双精度、等长的真实单边 FFT。折合正负频率，DC 不计入频带及谱峰。
    hz = spectrum.hz
    mag = spectrum.magnitudes if x is None else abs(np.fft.rfft(x))/len(x)
    power = 2*np.square(mag)
    power[0] = 0
    if n % 2 == 0:
        power[-1] /= 2
    total = float(power.sum())
    live = total>1e-24
    win = int(np.argmax(power))
    peak = float(hz[win]) if live else None
    centroid = float(np.sum(hz*power)/total) if live else None
    bands = []
    for low,high in zip(BANDS, (*BANDS[1:],fs/2)):
        if low>=high:
            continue
        # 比较整数频率下标，避免 79.999999… 这类误差改变边界归属。
        left = (low*n + fs-1)//fs
        right = len(hz) if high == fs/2 else (high*n + fs-1)//fs
        pct = float(power[left:right].sum()*100/total) if live else None
        bands.append(dict(lo=low,hi=high,percent=pct))
    return dict(peak_hz=peak, centroid_hz=centroid, bands=bands)


def _metrics(x, edges, fs, spec, *, original=False):
    peak = float(np.max(np.abs(x)))
    values = _level(x, edges)
    p10,p90 = (float(v) for v in np.quantile(values,[.1,.9]))
    with np.errstate(divide='ignore'):
        levels = 20*np.log10(values)
    info = dict(peak_dbfs=db(peak), rms_dbfs=db(_rms(x)), low_dbfs=db(p10),
                high_dbfs=db(p90), spread_db=db(p90/p10) if p10>0 else None,
                near_full=int(np.sum(np.abs(x)>=.999)),
                dc=float(np.mean(x)), zcr_percent=float(100*np.mean(np.diff(np.signbit(x)))),
                **_spectrum(None if original else x,fs,spec,len(x)))
    return info,levels


def _voiced_sections(x, fs, spans, tt, f0):
    mask = np.zeros(len(x),dtype=bool)
    segments = []
    for i,(a,b) in enumerate(spans):
        start,stop = round(fs*a),round(fs*b)
        mask[start:stop]=True
        valid = f0[(tt>=a)&(tt<b)&np.isfinite(f0)]
        segment = x[start:stop]
        segments.append(dict(index=i+1,start_s=a,end_s=b,duration_s=b-a,
                        rms_dbfs=db(_rms(segment)),
                        pitch_hz=float(np.median(valid)) if len(valid)>=3 else None))
    return segments,mask


def _notes(audio, orig, voice, method, filtered, enhanced):
    lines = []
    if orig['peak_dbfs'] is None:
        lines.append('分析声道完全静音。请检查录音设备、输入选择或左右声道是否相消。')
    elif orig['peak_hz'] is None:
        lines.append('只有恒定偏置，几乎没有可听的变化。请检查录音接线和输入。')
    else:
        if orig['near_full']:
            lines.append(f"有 {orig['near_full']} 个采样点接近数字满幅。可能出现失真，建议降低录音增益后复听。")
        if orig['rms_dbfs'] < -42:
            lines.append('整段录音电平偏低。先核对说话时的音量，再调整话筒距离，避免直接把底噪一起放大。')
        if abs(orig['dc'])>.02:
            lines.append('波形的均值偏离零点。请留意设备引入的直流偏置。')
        if orig['bands'][0]['percent']>20:
            lines.append('80 Hz 以下的能量占比较高，可能有电源嗡声、振动或风噪。请结合频谱和试听判断。')
        if voice['status']!='course' and orig['spread_db'] is not None and orig['spread_db']<4:
            lines.append('强弱变化很小，可能是持续音或稳定背景，能量法容易连成一整段。')
    if voice['status']!='course':
        lines.append(voice['note'])
        if method['applied']:
            from_db=filtered['pause_dbfs']
            to_db=enhanced['pause_dbfs']
            if from_db is not None and to_db is not None:
                delta=from_db-to_db
                wording=f"降低 {delta:.1f}" if delta>=0 else f"升高 {-delta:.1f}"
                lines.append(f'增强前后对照相同的非人声候选时段，平均电平{wording} dB。'
                             '这些时段可能含轻声，不能据此算真实信噪比。请对照试听，留意字头和尾音。')
            else:
                lines.append('没有足够的可比背景电平，请用相同播放音量复听增强前后的轻声与停顿。')
    if not lines:
        lines.append('请从图中找到干扰位置，再对照试听，并用逐帧结果核对时段。')
    return lines


def measure(session) -> Acoustics:
    """必须在课程基础处理完成后调用。音量、频带、人声分轨与导出波形一致。"""
    from . import voice_dsp, sound_events, similarity, mel
    session.plan()
    a, f = session.audio, session.filtered
    fs, x = a.fs, a.x
    edges = _grid(len(x),fs)
    t = (edges[1:]+edges[:-1])/(2*fs)
    base = f.pcm.astype(np.float64)/32768
    voice, probs = activity.detect(base,fs,course=session.demo or session.reference is not None)
    spans = voice['intervals']
    enhanced, tt, f0 = None, np.empty(0), np.empty(0)
    method = dict(applied=False, method='保留课程处理结果',
                  detail='合成口令只执行课程流程，跳过自然人声增强。' if voice['status']=='course'
                  else '没有可靠人声段，跳过进一步降噪，避免误删声音。')
    if spans:
        y, method = voice_dsp.enhance(base,fs,spans)
        if method['applied']:
            if y.shape!=base.shape or not np.isfinite(y).all():
                raise dsp.DataError('人声增强波形异常，请核对输入。')
            enhanced=dsp.pcm16(y)
        tt,f0=voice_dsp.pitch(enhanced.astype(np.float64)/32768 if enhanced is not None else base, fs, spans)
    segments,mask = _voiced_sections(base,fs,spans,tt,f0)
    valid = f0[np.isfinite(f0)]
    pitch = dict(count=len(valid), median_hz=None, p10_hz=None, p90_hz=None,
                 source='enhanced' if enhanced is not None else 'filtered', note=voice_dsp.PITCH_NOTE)
    if len(valid)>=3:
        pitch['p10_hz'],pitch['median_hz'],pitch['p90_hz']=map(float,np.quantile(valid,[.1,.5,.9]))
    tracks = dict(original=x,filtered=base)
    if enhanced is not None:
        tracks['enhanced']=enhanced.astype(np.float64)/32768
    metrics, levels = {},{}
    for name,y in tracks.items():
        row,levels[name]=_metrics(y,edges,fs,session.spectrum,original=name=='original')
        row['speech_dbfs']=db(_rms(y[mask])) if spans else None
        row['pause_dbfs']=db(_rms(y[~mask])) if spans and (~mask).sum()>=.1*fs else None
        metrics[name]=row
    # 在原声上检索固定窗，在课程输出上对照整段。不向其他录音传递向量。
    environment=(sound_events.analyze(x,fs) if voice['status']!='course' else
                 dict(status='course',model=sound_events.MODEL_NAME,dimension=sound_events.DIMENSION,
                      windows=[],note='本轮按合成口令计分，不给它套用自然环境的声音类别。'))
    neighbors=similarity.find_matches(base,fs,spans)
    notes=_notes(a,metrics['original'],voice,method,metrics['filtered'],metrics.get('enhanced'))
    features=mel.analyze(x,fs)
    info = dict(mel=features.meta,tracks=metrics, voice=voice, segments=segments, pitch=pitch, enhancement=method,
                notes=notes, window_ms=20, bins_hz=fs/len(x), environment=environment, similarity=neighbors)
    return Acoustics(info,probs,tt,f0,enhanced,t,features,levels)


def sound_summary(info):
    from collections import Counter
    ev=info['environment']
    if not ev['windows']:
        return ev['note']
    labels=Counter(w['label'] for w in ev['windows'])
    marks='、'.join(f'{k} {n} 窗' for k,n in labels.most_common())
    return f"原声共检查 {len(ev['windows'])} 个相互重叠的窗口，其中{marks}。窗口数不能直接换算为说话时长。"


def overview(info):
    """用于离线任务与文本导出的短结论。"""
    v, p = info['voice'], info['pitch']
    original = info['tracks']['original']
    peak = original['peak_hz']
    text = [f"原声平均电平 {display_db(original['rms_dbfs'])}，峰值 {display_db(original['peak_dbfs'])}。"+
            (f"除去直流，最强谱线约在 {peak:.1f} Hz。" if peak is not None else '未找到可分析的非零频率。')]
    if v['status']=='detected':
        message=(f"估计有 {len(v['intervals'])} 段候选人声，共 {v['duration_s']:.2f} 秒，占 {v['percent']:.1f}%。")
        if v['pauses']:
            message+=f"中间有 {len(v['pauses'])} 次停顿，最长 {v['max_pause_s']:.2f} 秒。"
        text.append(message)
        if p['median_hz'] is not None:
            text.append(f"能测出音高的部分，基频中位数约 {p['median_hz']:.1f} Hz。")
    elif v['status']!='course':
        text.append(v['note'])
    if v['status']!='course':
        text.append(info['enhancement']['detail'])
        text.append(sound_summary(info))
    return text


def voice_wav(session):
    """按 VAD 时段裁剪试听副本，留 120 ms 段间隔，两端做 5 ms 渐变。"""
    analysis=session.acoustics
    spans=analysis.info['voice']['intervals']
    if not spans:
        raise dsp.DataError('没有可靠人声段可导出。')
    fs=session.audio.fs
    chosen=analysis.enhanced if analysis.enhanced is not None else session.filtered.pcm
    parts=[]
    for a,b in spans:
        if parts:
            parts.append(np.zeros(round(fs*.12)))
        part=chosen[round(a*fs):round(b*fs)].astype(np.float64)/32768
        ramp=np.linspace(0,1,min(round(fs*.005),len(part)//2))
        part[:len(ramp)]*=ramp
        part[-len(ramp):]*=ramp[::-1]
        parts.append(part)
    return dsp.write_wav(dsp.pcm16(np.concatenate(parts)),fs)
