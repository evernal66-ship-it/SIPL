"""按当前录音选择试听副本。仅比较同一时段，独立于课程评分和原始波形。"""
from __future__ import annotations

from dataclasses import dataclass
from math import log10

import numpy as np

from . import dsp, voice_dsp

# 均为试听建议的保护条件，不改变课内算法、门限或自测分数。
MIN_PAUSE = .16
MIN_DROP_DB = 2.
MAX_STRONG_CHANGE = .32
MAX_DETAIL_LOSS_DB = 3.
MIN_CONTRAST_DB = 1.5


@dataclass(frozen=True)
class Advice:
    info: dict
    pcm: np.ndarray
    alternative: np.ndarray | None


@dataclass(frozen=True)
class _Tone:
    hz: float
    wave: np.ndarray


def _db(x):
    return round(20 * log10(float(x)), 5) if x > 0 else None


def _rms(y):
    return float(np.sqrt(np.mean(y*y))) if len(y) else 0.


def _difference(a, b):
    return round(a-b, 5) if a is not None and b is not None else None


def _evidence(pcm, name, key, fs, mask, before):
    """和实际播放的 PCM16 一致。段外包括开头和结尾，段内含人声检测留量。"""
    x = pcm.astype(np.float64)/32768
    voice_level = outside = None
    if mask.any():
        voice_level = _db(_rms(x[mask]))
        if np.count_nonzero(~mask) >= .1*fs:
            outside = _db(_rms(x[~mask]))
    return dict(key=key, name=name, rms_dbfs=_db(_rms(x)), speech_dbfs=voice_level,
                pause_dbfs=outside, clip=int(np.count_nonzero(np.abs(x) >= .999)),
                change_db=_difference(outside if before is None else before['pause_dbfs'],outside),
                voice_delta_db=_difference(voice_level,voice_level if before is None else before['speech_dbfs']),
                eligible=False, reason='')


def _profile(session, ac):
    """录音类型只作分流，不用于身份、语义或课程判定。"""
    v = ac['voice']
    raw = ac['tracks']['original']
    if v['status']=='course':
        return 'course', '课程口令'
    if raw['peak_dbfs'] is None:
        return 'silent', '静音'
    if raw['peak_hz'] is None:
        return 'steady', '恒定电平'
    if raw['rms_dbfs'] < -55:
        return 'quiet', '音量很低'
    if v['status']=='unavailable':
        return 'unknown', '仅声学测量'
    # 即使课程检测会将 1 kHz 纯音当作干扰，也要保护这类录音本身。
    # 总功率和最强谱线附近功率均不计直流。前后 4 个频点容纳半频点处的泄漏。
    mag = session.spectrum.magnitudes[1:]
    peak = int(np.argmax(mag))
    power = mag*mag
    if len(session.audio.x)%2 == 0:
        power[-1] *= .5
    if power[max(0,peak-4):peak+5].sum() > .94*power.sum():
        return 'steady','窄带持续音'
    windows = ac['environment']['windows']
    music = sum(w['label'] in ('音乐','歌声') for w in windows)
    if music and (music >= .25*len(windows) or music >= 3):
        return 'music', '有音乐线索'
    if v['intervals']:
        gap = _difference(raw['speech_dbfs'],raw['pause_dbfs'])
        if gap is not None and gap < 28:
            return 'mixed', '人声伴有背景'
        return 'speech','有人声线索'
    return 'other','未确认人声'


def _masks(n, fs, spans):
    speech = np.zeros(n,dtype=bool)
    quiet = np.ones(n,dtype=bool)
    guard = round(.05*fs)
    for a,b in spans:
        lo,hi = round(a*fs),round(b*fs)
        speech[lo:hi] = True
        quiet[max(0,lo-guard):hi+guard] = False
    return speech,quiet


def _frames(x, size):
    return x[:len(x)//size*size].reshape(-1,size)


def _frame_rms(x):
    return np.sqrt(np.mean(x*x,axis=1))


def _fit_line(session, x, quiet, typical, k):
    """拟合一根持续正弦。只有全程、分块、段外的幅度及相位都相符才允许扣除。

    仅尝试 45–65 Hz 的工频附近和 850–1650 Hz 课程干扰带。相位随时间
    的斜率用于修正非整周期频偏。检测不到稳定谱线时返回空，不追逐人声谐波。
    """
    fs = session.audio.fs
    duration = len(x)/fs
    if duration < 1.0 or typical < 1e-5:
        return None
    mag = session.spectrum.magnitudes
    if 2*mag[k] < max(.002,.43*typical):
        return None
    blocks = min(10, int(duration/.25))
    size = len(x)//blocks
    t = np.arange(len(x)) / fs
    approx = k/duration
    def fit(hz):
        angle = (2*np.pi*hz)*t
        real,imag = x*np.cos(angle),x*np.sin(angle)
        def parts(a):
            return 2*_frames(a,size).mean(axis=1)
        coef = parts(real) - 1j*parts(imag)
        gap = 2*complex(real[quiet].mean(), -imag[quiet].mean())
        return coef,gap
    coef, gap = fit(approx)
    # 估计相位线性分量，不接受超出最邻近 FFT 频点的修正。
    u = (np.arange(blocks)-(blocks-1)/2)*size/fs
    slope = np.sum(u*np.unwrap(np.angle(coef))) / np.sum(u*u)
    offset = float(slope / (2*np.pi))
    if abs(offset) > .51/duration:
        return None
    corrected = round(approx + offset, 7)
    if abs(offset)*duration > .005:
        coef, gap = fit(corrected)
    else:
        corrected = approx
    if not (45 <= corrected <= 65 or 850 <= corrected <= 1650):
        return None
    amp = abs(gap)
    if not (max(.002,.55*typical) <= amp <= 1.7*typical):
        return None
    # 不满足相位一致性的间歇音、变调乐音或局部响铃不得扣除。
    error = np.abs(coef-gap)/amp
    if np.median(error) > .20 or np.max(error) > .48 or abs(np.mean(coef)-gap) > .20*amp:
        return None
    phase = 2*np.pi*corrected*t + np.angle(gap)
    return _Tone(float(corrected),amp*np.cos(phase))


def _stable_lines(session, x, quiet, typical):
    """每个频带最多取一条。先减掉已验证的较强分量，再独立核对另一个频带。"""
    mag = session.spectrum.magnitudes
    duration = session.audio.seconds
    indices = []
    for low,high in ((45,65),(850,1650)):
        lo,hi = int(np.ceil(low*duration)),int(high*duration)+1
        indices.append(lo+int(np.argmax(mag[lo:hi])))
    tones = []
    for k in sorted(indices,key=mag.__getitem__,reverse=True):
        tone = _fit_line(session,x,quiet,typical,k)
        if tone is not None:
            tones.append(tone)
            x = x-tone.wave
            typical = _rms(x[quiet])
    return tones


def _tone_text(tones):
    return '、'.join(f'{tone.hz:.2f} Hz' for tone in tones)


def _exclude_tone(y, tones, quiet):
    # 复核时在每条轨道扣除同一方向的恒定分量，避免把已证实的稳态线谱
    # 衰减误报成人声损失。原始段内、段外电平均照常公布，不做这种扣除。
    for tone in tones:
        basis = tone.wave[quiet]
        gain = np.sum(y[quiet]*basis)/np.sum(basis*basis)
        y = y-gain*tone.wave
    return y


def _alternative(session, x, spans, tones, control):
    if tones:
        y = x.copy()
        for tone in tones:
            y -= tone.wave
        if np.max(np.abs(y)) < 1:
            return dsp.pcm16(y), '稳态音抑制', f'只减去持续的 {_tone_text(tones)} 正弦分量。'
    if session.filtered.frequencies:
        # 有未证实的强峰时，额外试一条绕过课程陷波的路径，避免直接误删。
        y, method = voice_dsp.enhance(x,session.audio.fs,spans)
        if method['applied']:
            return dsp.pcm16(y), '原声直降噪', '跳过课程陷波，在原声上尝试'+method['method']+'。'
    enhanced = session.acoustics.enhanced
    if enhanced is not None and not session.filtered.frequencies:
        # 测出增强给每个可比帧带来的相对波形差。按高分位数反推混合比例，
        # 尽量让九成可比帧的相对差低于四分之一。还须通过段内和段外复核。
        size,_,levels,_,usable = control
        diff = enhanced.astype(float)/32768 - x
        ratios = _frame_rms(_frames(diff,size)[usable])/levels[usable]
        p90 = float(np.quantile(ratios,.90))
        blend = max(5,min(14,int(5/max(p90,1e-6))))  # 每档 5%，取 25% 到 70%
        return (dsp.pcm16(x+(blend/20)*diff), '轻度降噪',
                f'根据人声段的波形变化，试用 {100-5*blend}% 原声和 {5*blend}% 增强声。')
    return None,'',''


def _protection(x, fs, mask, quiet, tones):
    """固定原声参考帧。强段核对波形差异，中等及以上响度帧检查局部衰减。"""
    size = round(.02*fs)
    reference = _exclude_tone(x,tones,quiet)
    blocks = _frames(reference,size)
    voiced = _frames(mask,size).all(axis=1)
    if voiced.sum() < 4:
        return None
    levels = _frame_rms(blocks)
    pivot = float(np.quantile(levels[voiced],.80))
    # 说话的段落内部也有短空隙。它们可能只剩背景，直接对这种帧限制衰减
    # 会把真正降下去的底噪误报为语音损伤。只在高出段外 RMS 至少 1.7 倍
    # 且不小于强帧电平 16% 的位置比较细节。
    floor = max(.0001,1.7*_rms(reference[quiet]))
    if pivot < floor:
        return None
    loud = voiced & (levels >= pivot)
    usable = voiced & (levels >= max(pivot*.16,floor))
    if np.count_nonzero(usable) < 3:
        return None
    return size,blocks,levels,loud,usable


def _compare(row, pcm, control, quiet, tones):
    """不能靠整轨降音量提高排名。重点复核包含人声的那些帧。"""
    size,blocks,levels,loud,usable = control
    test = _exclude_tone(pcm.astype(float)/32768,tones,quiet)
    aft = _frames(test,size)
    error = _rms(aft[loud]-blocks[loud])/_rms(blocks[loud])
    ratios = _frame_rms(aft[usable])/levels[usable]
    detail = _db(float(np.quantile(ratios,.10)))
    row['strong_change_percent'] = round(float(error)*100,4)
    row['detail_db'] = detail
    outside = row['change_db']
    inside = row['voice_delta_db']
    if row['clip']:
        return '处理后仍有接近满幅的采样点，保留试听。'
    if error > MAX_STRONG_CHANGE or detail is None or detail < -MAX_DETAIL_LOSS_DB:
        return '人声段内局部衰减或波形变化过大，暂不采用。'
    if outside is None or inside is None:
        return '有一侧电平无法用有限分贝表示，暂不自动采用。'
    if outside < MIN_DROP_DB:
        return f'段外电平降幅未达到 {MIN_DROP_DB:g} dB。'
    if outside+inside < MIN_CONTRAST_DB:
        return '段内和段外同时变轻，电平差改善不足。'
    row['eligible'] = True
    delta = '变化不到 0.1 dB' if abs(inside)<.05 else (
        f'升高 {inside:.1f} dB' if inside>0 else f'降低 {-inside:.1f} dB')
    return f'候选人声段外的电平比原声低 {outside:.1f} dB，段内{delta}。'


def _precheck(profile, ac, before, mask, quiet, fs):
    if profile=='course':
        return ''
    if profile=='silent':
        return '波形全为零，没有可恢复的声音。'
    if profile=='quiet':
        return '原声电平低于 −55 dBFS，先检查输入增益，避免把背景一起放大。'
    if profile=='unknown':
        return '人声检测不可用，不能可靠区分说话和背景。'
    if profile=='steady':
        if ac['tracks']['original']['peak_hz'] is None:
            return '波形几乎只有直流偏置，请检查录音输入。'
        return '能量集中在一条窄频带，自动去除可能删掉要听的声音。'
    if profile=='music':
        return '检测到音乐或歌声线索，按普通说话声去噪可能损伤伴奏。'
    if not mask.any():
        return '未找到可靠的连续人声段，先保留原声。'
    if before['clip']:
        return '原声有接近满幅的采样点，降噪不能恢复已经削掉的波峰。'
    if np.count_nonzero(quiet) < MIN_PAUSE*fs or before['pause_dbfs'] is None:
        return '段外可测背景不足，无法公平比较降噪效果。'
    return ''


def assess(session) -> Advice:
    """生成本轮试听建议。只读取已完成的分析，不改任何课程轨道、门限或成绩。"""
    ac = session.acoustics.info
    fs = session.audio.fs
    raw = dsp.pcm16(session.audio.x)
    x = raw.astype(float)/32768
    profile,label = _profile(session,ac)
    spans = ac['voice']['intervals']
    mask,quiet = _masks(len(x),fs,spans)
    tracks = {'original':raw}
    rows = [_evidence(raw,'原声','original',fs,mask,None)]
    before = rows[0]
    before.update(eligible=True,reason='保留输入作为试听和电平对照。')
    def add(key,name,pcm):
        tracks[key] = pcm
        row = _evidence(pcm,name,key,fs,mask,before)
        rows.append(row)
        return row
    if session.filtered.frequencies or profile=='course':
        add('filtered','课程陷波' if session.filtered.frequencies else '课程输出',session.filtered.pcm)
    if session.acoustics.enhanced is not None:
        add('enhanced','人声增强',session.acoustics.enhanced)
    cautions = []
    if before['clip']:
        cautions.append(f"原声有 {before['clip']} 个采样点接近满幅，若听到破音请降低输入增益重录。")
    if ac['voice']['status']=='unavailable':
        cautions.append('未能运行人声检测，请执行本机自检。')
    if ac['environment']['status']=='unavailable':
        cautions.append('声音分类不可用，类型线索只依据其他本机测量。')
    if session.audio.channel_pick:
        cautions.append('左右声道相消，试听和测量使用'+session.audio.channel_note+'。')
    detail = ''
    tones = []
    reference = None
    blocked = _precheck(profile,ac,before,mask,quiet,fs)
    if not blocked and profile!='course':
        size = round(.02*fs)
        off = _frames(quiet,size).all(axis=1)
        if off.sum() < 6:
            blocked = '完整的段外分析窗不足，暂不自动降噪。'
        else:
            levels = _frame_rms(_frames(x,size)[off])
            low,typical,high = np.quantile(levels,[.1,.5,.9])
            if typical < 1e-5 or typical < .012*_rms(x[mask]):
                blocked = '多数段外时刻已很安静，继续压低可能损失轻声。'
            elif high > 5*max(low,1e-10):
                blocked = '段外电平变化大，背景样本不足以代表全程。'
            else:
                tones = _stable_lines(session,x,quiet,float(typical))
                reference = _protection(x,fs,mask,quiet,tones)
                if reference is None:
                    blocked = '去掉稳定线谱后，候选人声与段外背景仍难分开。' if tones else '候选人声时长或响度不足，无法可靠核对细节。'
    if reference is not None:
        alt,name,method = _alternative(session,x,spans,tones,reference)
        if alt is not None and not any(np.array_equal(alt,v) for v in tracks.values()):
            add('adaptive',name,alt)
            detail = method
    # 课程强峰只是一种候选。对日常录音还应在段外验证其持续性。
    confirmed = all(any(abs(t.hz-f)<=.06+.51/session.audio.seconds for t in tones)
                    for f in session.filtered.frequencies)
    for row in rows[1:]:
        if profile=='course':
            row.update(eligible=True,reason='沿用课程输出，与本轮逐帧检测一致。')
        elif blocked:
            row['reason'] = blocked
        elif row['key'] in ('filtered','enhanced') and not confirmed:
            row['reason'] = '课程陷波处的强峰未通过持续性复核，可能属于要保留的声音。'
        else:
            row['reason'] = _compare(row,tracks[row['key']],reference,quiet,tones)

    chosen = before
    if profile=='course':
        chosen = rows[1]
        reason = f"沿用课程处理，应用 {len(session.filtered.frequencies)} 处陷波，保留 {len(session.selected.pred.events)} 段候选口令。"
        headline = '按课程流程核对口令。'
        next_step = '对照原声和课程输出，再查看逐帧判断。'
    else:
        viable = [row for row in rows[1:] if row['eligible']]
        if viable:
            best = max(row['change_db'] for row in viable)
            # 改善相差不到 1 dB 时，优先保留说话声较响处的原波形。
            chosen = min((row for row in viable if row['change_db']>=best-1.),
                         key=lambda row: row['strong_change_percent'])
            reason = chosen['reason']
            headline = f"建议先听{chosen['name']}。"
            next_step = '用相同播放音量切换原声，重点听字头、尾音和停顿。'
        else:
            rejected = list(dict.fromkeys(row['reason'] for row in rows[1:]))
            reason = blocked or (rejected[0] if len(rejected)==1 else
                                 '不同方案未能兼顾段外降噪和人声细节保护。' if rejected else
                                 '未发现适合自动处理的稳定干扰。')
            headline = '建议保留原声。'
            next_step = ('检查话筒和录音增益，换一段有清晰声音的录音。' if profile in ('silent','quiet')
                         else '查看频谱和语谱图，核对需要保留的声音。' if not spans or profile in ('steady','music')
                         else '试听较轻的字和停顿，录制时可在开头留一秒环境声。')
    if spans:
        cautions.append('人声段按模型估计，段外也可能有轻声。电平变化不能直接说明听感好坏。')
    if tones:
        cautions.append(f'细节复核先排除稳定的 {_tone_text(tones)} 分量，电平对照仍使用整条轨道。')
    if profile=='course':
        evidence = f"课程口令使用 {len(session.frames.time)} 帧，沿用本轮门限 {session.selected.pred.threshold:g}。"
    elif spans:
        evidence = f"固定 {len(spans)} 段候选人声，共 {mask.sum()/fs:.2f} 秒，段外共 {(~mask).sum()/fs:.2f} 秒。"
    else:
        evidence = '没有可比较的人声区间，保留全段声学测量。'
    peak = ac['tracks']['original']['peak_hz']
    observed = f"录音 {len(raw)/fs:.2f} 秒，" + (f"最强非直流谱线 {peak:.1f} Hz。" if peak is not None else '没有明显的非直流分量。')
    compared = '、'.join(row['name'] for row in rows)
    review = reason
    if chosen['key']!='original' and profile!='course':
        percent = chosen['strong_change_percent']
        fraction = '不到 0.1%' if percent < .05 else f'约 {percent:.1f}%'
        review += f"再核对相同的 20 毫秒短段，较响处的波形差与原波形的有效值之比{fraction}。"
    steps = [
        dict(title='识别录音',detail=observed),
        dict(title='对齐时段',detail=evidence),
        dict(title='比较方案',detail=(f'对照{compared}。' if len(rows)>1 else '仅保留原声。')+detail),
        dict(title='复核选择',detail=review)]
    info = dict(profile=profile,label=label,headline=headline,reason=reason,next=next_step,
                name=chosen['name'],selected=chosen['key'],trials=rows,steps=steps,cautions=cautions,
                steady_hz=round(tones[0].hz,5) if tones else None,
                stable_frequencies=[round(t.hz,5) for t in tones],alternative_method=detail)
    pcm = tracks[chosen['key']]
    if chosen['key'] in ('filtered','enhanced'):
        pcm = pcm.view()
        pcm.setflags(write=False)
    return Advice(info,pcm,tracks.get('adaptive'))
