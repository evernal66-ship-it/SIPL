"""自包含、无外部脚本的本轮图文报告。网页、JSON、音频和表格使用同一测量对象。"""
from __future__ import annotations

from html import escape
from io import BytesIO
from base64 import b64encode
import zipfile
import numpy as np
from . import dsp, acoustics, voice_plots

CSS = """
*{box-sizing:border-box}body{margin:0;background:#f5f7f6;color:#193833;font:16px/1.78 "Segoe UI","Microsoft YaHei UI",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1140px;margin:auto;padding:34px 26px 90px}header,section,figure{margin:0 0 22px;background:#fff;border:1px solid #dae5df;border-radius:16px;padding:26px 30px}
header{background:#103a34;color:white;border:none;padding:32px 34px}header small{color:#c3e1d1;overflow-wrap:anywhere}h1,h2,h3,p,ul,ol{margin:0}p{margin:.45em 0;color:#3c5851}h1{font-size:30px;margin:8px 0}h2{font-size:22px;margin-bottom:13px}h3{font-size:17px;margin:18px 0 5px}nav{display:flex;flex-wrap:wrap;gap:6px 22px;margin-top:17px}a{color:#135b49;text-decoration:underline;text-underline-offset:4px}header a{color:#c9f5c1}header p{color:#e2f5ec}
.info{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:15px;padding:15px 0}.info div{padding:14px 18px;background:#eff6f1;border-radius:12px;color:#41685a;font-size:14px}.info b{display:block;color:#135a44;font-size:24px;line-height:1.45}
td,th{text-align:right;white-space:nowrap;border-bottom:1px solid #e0eae5;padding:8px 12px}th{background:#f0f6f3;font-weight:600}td:first-child,th:first-child{text-align:left}table{width:100%;border-collapse:collapse;font-size:15px}.scroll{overflow:auto;margin:12px 0}
figure{padding:16px 18px}img{width:100%;display:block;height:auto}figcaption{padding:8px 18px;color:#3f6058;font-size:15px}audio{width:100%;height:43px}.tip{padding:11px 16px;border-left:4px solid #257663;background:#f0f6f3}li+li{margin-top:5px}strong{color:#145843}ol,ul{padding-left:24px}small{font-size:14px}code{overflow-wrap:anywhere}
@media(max-width:720px){main{padding:10px}section,header{padding:18px}.info{grid-template-columns:1fr;gap:7px}figure{padding:5px}h1{font-size:23px}}
@media print{body{background:white;font-size:11pt}main{max-width:none;padding:0}header{background:white;color:#153932;padding:0}header p,header small{color:#244c43}nav,audio{display:none}figure,tr,.info{break-inside:avoid}section,figure{padding:10px;border:0}.scroll{overflow:visible}td,th{font-size:9pt;padding:5px}}
"""


def _fmt(val, unit='', digits=1, empty='—'):
    return f'{val:.{digits}f}{unit}' if val is not None else empty


def _table(head, rows):
    def cells(items, tag):
        return ''.join(f'<{tag}>{escape(str(v))}</{tag}>' for v in items)
    return ('<div class="scroll"><table><thead><tr>'+cells(head,'th')+'</tr></thead><tbody>'+
            ''.join('<tr>'+cells(row,'td')+'</tr>' for row in rows)+'</tbody></table></div>')


def _list(items):
    return '<ul>'+''.join('<li>'+escape(s)+'</li>' for s in items)+'</ul>'


def _url(content, media):
    return f'data:{media};base64,'+b64encode(content).decode('ascii')


def _player(label,content):
    return f'<h3>{label}</h3><audio controls preload="none" src="{_url(content,"audio/wav")}"></audio>'


def _facts(r):
    a=r['acoustic']
    v,p=a['voice'],a['pitch']
    if r['node2']:
        b=r['node2']
        items=[('信噪比提升',_fmt(r['node1']['delta_snr'],' dB',2)),
               ('课程能量法',f"{len(r['events'])} 段"),('本机定位自测',_fmt(b['score'],'%',2))]
    elif v['status']=='detected':
        items=[('候选人声',f"{len(v['intervals'])} 段"),('合计时长',_fmt(v['duration_s'],' 秒',3)),
               ('候选人声占比',_fmt(v['percent'],'%'))]
    else:
        o=a['tracks']['original']
        items=[('原声平均电平',acoustics.display_db(o['rms_dbfs'])),('最强谱线',_fmt(o['peak_hz'],' Hz')),
               ('课程能量法',f"{len(r['events'])} 段")]
    return '<div class="info">'+''.join(f'<div>{label}<b>{val}</b></div>' for label,val in items)+'</div>'


def _metrics(a):
    names={'original':'原始录音','filtered':'课程输出','enhanced':'人声增强'}
    tracks=a['tracks']
    rows=[]
    for label,key,unit,digits in (
        ('峰值','peak_dbfs',' dBFS',1),('均方根电平','rms_dbfs',' dBFS',1),
        ('较安静的窗口 · P10','low_dbfs',' dBFS',1),('较响的窗口 · P90','high_dbfs',' dBFS',1),
        ('强弱差 · P90 − P10','spread_db',' dB',1),('接近满幅的采样点','near_full',' 点',0),
        ('直流偏置','dc','',5),('过零率','zcr_percent','%',2),
        ('最强谱线','peak_hz',' Hz',2),('能量加权的频谱中心','centroid_hz',' Hz',1),
        ('人声段内均方根','speech_dbfs',' dBFS',1),('人声段外均方根','pause_dbfs',' dBFS',1)):
        if key in ('speech_dbfs','pause_dbfs') and not a['segments']:
            continue
        zero='静音' if key in ('peak_dbfs','rms_dbfs','low_dbfs','high_dbfs') else '—'
        rows.append([label,*[_fmt(q[key],unit,digits,zero) for q in tracks.values()]])
    head=['测量项目',*[names[t] for t in tracks]]
    bands=[[f"{b['lo']:g}–{b['hi']:g} Hz",*[_fmt(q['bands'][i]['percent'],'%',2) for q in tracks.values()]]
           for i,b in enumerate(tracks['original']['bands'])]
    return f"""<h2>录音质量与频带</h2>
<p>每一列来自一条音轨。原声按录音采样率计算，课程输出和增强音频用实际导出的单声道 PCM16 波形计算。</p>
{_table(head,rows)}
<p><strong>电平和强弱差</strong>　dBFS 以数字满幅为 0，越接近 0 表示电平越高。峰值看最强的采样点，均方根反映一段时间的平均强度。绝对值达到 0.999 的点记为接近满幅，单凭这个计数无法断定已经削波。</p>
<p>把录音按 20 毫秒分段，末尾不足一窗时按实际长度计算。将各窗均方根从小到大排列，P10 和 P90 代表第 10、90 百分位附近的电平。P10 可供估计安静背景，持续讲话或长音会影响判断。强弱差与真实信噪比含义不同。</p>
<p><strong>波形与频率</strong>　直流偏置是波形的平均值，过零率统计相邻样点跨过零点的比例。最强谱线表示某个频率成分最突出。把各频率按能量加权求平均，得到频谱中心。两者都不能直接当作说话音高。</p>
<h3>各频带能量占比</h3>{_table(['频率范围',*head[1:]],bands)}
<p>计算时排除直流分量。每个频率只算在一行内，边界归入右边的频带，最高频点归入最后一行。百分比按每条音轨分别计算。没有有效数值的地方用横线标记。</p>"""


def _speech(a):
    v,p=a['voice'],a['pitch']
    if v['status']=='course':
        return ''
    pieces=['<section id="voice"><h2>人声、停顿与音高</h2>']
    if v['status']=='unavailable':
        return ''.join(pieces)+'<p>'+escape(v['note'])+'</p></section>'
    pieces.append(f"""<p>以课程输出为输入，另取 16 kHz 单声道副本。Silero VAD 每 32 毫秒判断一次是否像说话。分值达到 0.50 时开始，降到 0.35 以下时结束。合并不足 0.20 秒的间隙，去掉不足 0.15 秒的段，两端各留最多 0.03 秒。</p>
<p>检测副本增益为 {v['gain']:g} 倍，仅用于人声判断。如有候选人声，段内电平来自课程输出，音高来自{'人声增强后' if p['source']=='enhanced' else '课程输出'}。</p>""")
    if a['segments']:
        rows=[]
        for i,q in enumerate(a['segments']):
            gap=v['pauses'][i] if i<len(v['pauses']) else None
            rows.append([q['index'],_fmt(q['start_s'],'',3),_fmt(q['end_s'],'',3),
                         _fmt(q['duration_s'],'',3),_fmt(q['rms_dbfs'],'',1),_fmt(q['pitch_hz'],'',1),
                         _fmt(gap[1]-gap[0],'',3) if gap else '—'])
        pieces.append(_table(['段','起点 (s)','终点 (s)','时长 (s)','电平 (dBFS)','基频中位数 (Hz)','后续停顿 (s)'],rows))
        if v['pauses']:
            pieces.append(f"<p>两段之间共 {len(v['pauses'])} 次停顿，最长 {v['max_pause_s']:.3f} 秒。开头和结尾的空白不计入停顿次数。</p>")
        if p['median_hz'] is not None:
            pieces.append(f"<p>基频表示声音规律振动的快慢，影响听到的音高。{p['count']} 个有效窗口的基频中位数约 {p['median_hz']:.1f} Hz，中间八成约为 {p['p10_hz']:.1f}–{p['p90_hz']:.1f} Hz。</p>")
        else:
            pieces.append('<p>没有足够稳定的周期，因此没有给出音高统计。</p>')
        pieces.append('<p>'+escape(p['note'])+'</p>')
        pieces.append('<p>每段及整段至少有 3 个有效窗口才报告基频中位数。分段结果可能受重叠说话和背景影响，不能据此推断人数或说了哪些字。</p>')
    else:
        pieces.append('<p>没有可列出的人声段。可以核对下方的检测分值和课程能量图，确认是否有短音或持续音。</p>')
    pieces.append('</section>')
    return ''.join(pieces)


def _compare(a):
    env,sim=a['environment'],a['similarity']
    if env['status']=='course':
        return ''
    chunks=['<section id="compare"><h2>声音线索与相似片段</h2>',
            '<p>'+escape(acoustics.sound_summary(a))+'</p>']
    if env['windows']:
        chunks.append('<h3>原声的短窗 · Google YAMNet</h3><p>'+escape(env['note'])+'</p>')
        chunks.append(_table(['窗号','原声范围（秒）','最高类别线索','模型分值','最相近窗号','余弦'],
            [[w['index'],f"{w['start_s']:.3f}–{w['end_s']:.3f}",w['label'],_fmt(w['score'],'',3),
              w['other'] or '—',_fmt(w['cosine'],'',3)] for w in env['windows']]))
    if sim['matches']:
        chunks.append('<h3>候选人声的整段对照</h3><p>按课程输出的 '+str(sim['dimension'])+
                      ' 维'+escape(sim['method'])+'特征对照。'+escape(sim['note'])+'</p>')
        chunks.append(_table(['原段','最相近的另一段','余弦'],
            [[row['index'],row['other'],_fmt(row['cosine'],'',3)] for row in sim['matches']]))
    chunks.append('<p>模型分值表示某类声音的线索强弱。余弦衡量方向接近程度，越接近 1 越相似。二者都不能解释成识别正确率。</p></section>')
    return ''.join(chunks)


def processing(plan):
    fields=['key','eligible','rms_dbfs','speech_dbfs','pause_dbfs','change_db','voice_delta_db','clip']
    return _csv(['recommended',*fields],[[int(x['key']==plan['selected']),*[x[k] for k in fields]]
                                          for x in plan['trials']])


def decision_section(plan):
    rows=[[x['name']+(' · 推荐' if x['key']==plan['selected'] else ''),
           _fmt(x['speech_dbfs']),_fmt(x['pause_dbfs']),_fmt(x['change_db']),_fmt(x['voice_delta_db']),
           x['clip'],x['reason']] for x in plan['trials']]
    return ('<section id="plan"><h2>'+escape(plan['headline'])+'</h2><p class="tip"><strong>推荐'+
            escape(plan['name'])+'</strong>　'+escape(plan['reason'])+'</p><p>'+escape(plan['next'])+'</p>'+
            '<h3>如何选择</h3>'+_list([x['title']+'　'+x['detail'] for x in plan['steps']])+
            _table(['试听音轨','人声段 dBFS','段外 dBFS','段外下降 dB','段内变化 dB','近满幅点','选择依据'],rows)+
            '<p>用同一组候选人声时段比较。段外下降是原声减处理后，正数表示段外变轻。段内变化是处理后减原声，负数表示人声段也变轻了。没有可比时段时留空。请用同一音量复听，尤其注意字头和尾音。</p>'+
            (_list(plan['cautions']) if plan['cautions'] else '')+
            '<p>recommended.wav 保存推荐音轨，processing.csv 可核对对比数值。课程评分使用原有课程轨。</p></section>')


def document(s, info, pics, sound, enhanced, teaching):
    from .mel import describe
    a=info['acoustic']
    v=a['voice']
    is_voice=v['status']!='course'
    head='语音处理与录音分析' if is_voice else '课程信号分析与自测'
    mode={'blind':'盲测估计','compare':'对照调参','fixed':'固定门限'}[info['options']['mode']]
    intro=(f"{info['seconds']:.3f} 秒　·　{info['fs']:,} Hz　·　{info['channels']} 声道　·　"
           f"{info['samples']:,} 个采样点　·　{len(pics)} 张图")
    brief=acoustics.overview(a)
    if info['node1']:
        brief.append(f"门限 {info['threshold']:g} 下，共检查 {info['frame_count']} 帧，漏掉 {info['node2']['false_negative']} 帧，多标 {info['node2']['false_positive']} 帧。")
    else:
        brief.append(info['issue'])
    brief.extend(x for x in a['notes'] if x not in brief)
    first='课程陷波后' if info['notches'] else '课程直通输出 · 未做陷波'
    audio=_player(first,sound)+(_player('人声增强后',enhanced) if enhanced else '')
    order=([key for key in ('voice','quality','enhancement','fullband') if key in pics] if is_voice else [])
    decision_html=''
    if 'advice' in info:
        d=info['advice']
        decision_html=decision_section(d)
        order.insert(0,'choice')
        raw=dsp.write_wav(dsp.pcm16(s.audio.x),s.audio.fs)
        audio=_player('原声 · 分析声道',raw)+audio
        if s.advice.alternative is not None:
            name=next(x['name'] for x in d['trials'] if x['key']=='adaptive')
            audio+=_player(escape(name),dsp.write_wav(s.advice.alternative,s.audio.fs))
    order.extend(key for key in pics if key not in order)
    panels=[]
    for key in order:
        title,note=voice_plots.TITLES[key]
        panels.append(f'<figure id="pic-{key}"><img alt="{title}" width="1920" height="1080" src="{_url(pics[key],"image/png")}"><figcaption><strong>{title}</strong>　{note}</figcaption></figure>')
    rows=[]
    for i,x in enumerate(info['trials']):
        rows.append([f"第 {i+1} 次"+(' · 选中' if i==info['selected'] else ''),f"{x['threshold']:g}",
                     x['active'],len(x['events']),_fmt(x['grade']['score'],'%',2) if x['grade'] else '—'])
    fil='、'.join(f'{f:g}' for f in info['notches'])
    decision=(f"已对 {fil} Hz 做双向陷波，Q = {info['options']['q']:g}。共有 {info['poles']} 个极点，最大模 {info['radius']:.8f}。"
              if fil else '课程条件未匹配，按原信号转为 PCM16，未设计陷波器。其他频带仍可能有背景声。')
    if info['node1']:
        b=info['node1']
        decision+=f"信噪比从 {b['snr_in']:.2f} 变为 {b['snr_out']:.2f} dB，变化 {b['delta_snr']:+.2f} dB。节点一{'通过' if b['passed'] else '未通过'}。"
    intervals='、'.join(f'{a1:.3f}–{b1:.3f} 秒' for a1,b1 in info['events']) or '没有达到最短时长的候选段'
    nav=''.join(f'<a href="#pic-{key}">{voice_plots.TITLES[key][0]}</a>' for key in order)
    reasons=([*info['node1']['reasons'],*info['node2']['reasons']] if info['node1'] else [])
    warnings=reasons+info['warnings']
    labels={'analyze_spectrum_tool':'检查窄峰','design_and_apply_notch_filter_tool':'课程滤波',
            'detect_speech_events_stft_tool':'按帧定位','evaluate_events':'核对基准','compare_threshold':'对照门限',
            'quality':'声学测量','vad':'人声活动','enhance':'人声增强','pitch':'基频','sound_search':'声音线索与向量检索','advisor':'处理复核'}
    history=''.join(f"<li><strong>{escape(labels.get(x['tool'],x['tool']))}</strong>　{escape(x['result'])}</li>" for x in info['trace'])
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';media-src data:;img-src data:;style-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<title>SIPL · {head} · {info['run_id'][:12]}</title><style>{CSS}</style></head>
<body><main><header><small>SIPL　 /　 Signal Intelligence &amp; Processing Learning Agent　 /　 本机报告　 /　 批次 {info['run_id']}</small><h1>{head}</h1>
<p>{intro}</p><nav><a href="#summary">分析结论</a>{'<a href="#voice">人声与停顿</a><a href="#compare">相似片段</a>' if is_voice else ''}<a href="#listen">试听</a><a href="#course">课程基础与自测</a><a href="#metric">详细测量</a><a href="#plots">高清图表</a><a href="#files">核对数据</a></nav></header>
{decision_html}<section id="summary"><h2>本次录音的主要发现</h2>{_facts(info)}{_list(brief)}
{'<p class="tip">此处为合成口令的课程自测。选择新录音后，程序会另外分析人声和停顿。</p>' if not is_voice else '<p class="tip">同一份输入做两种判断。课程规则检查某个频带是否够响，人声模型判断听起来是否像说话。两者的片段数、起止时间都可能不同。</p>'}</section>
<section id="listen"><h2>对照试听</h2><p>建议先调低播放音量，再用相同设置比较。保留原始文件，方便在工作台里切换到未处理的声音。</p>{audio}</section>
{_speech(a)}
{_compare(a)}
<section id="mel"><h2>梅尔谱与音色变化</h2><p>{describe(a)}</p>
<details><summary>核对计算方法与参数</summary><p>{a['mel']['note']}</p><p>mel.csv 的每一行按原声帧中心的时间排列，依次为均方根、过零率、频谱重心、85% 滚降频率、13 个倒谱系数和 40 个梅尔频带的对数功率。以上帧只用于分析音色，与课程定位的帧表分开。</p></details></section>
<section id="course"><h2>按老师源码完成基础分析</h2>
<h3>先找频率，再决定是否滤波</h3><p>在完整信号上计算快速傅里叶变换（FFT），频率格距 {a['bins_hz']:.5g} Hz。课程只在 48–52 Hz 和 850–1650 Hz 内选出满足找峰条件的最高峰，按 |FFT| ÷ 采样点数计算的幅度需达到 0.08。</p>
<p class="tip">{escape(decision)}</p>
<h3>分帧和门限检测</h3><p>用 8 kHz 副本做短时傅里叶变换（STFT）。一次取 {info['options']['window']} 点，约 {info['options']['window']/8:g} 毫秒，每次右移 {info['noverlap']/8:g} 毫秒。对 180–800 Hz 的能量归一化，超过门限记作 1。按帧中心计时，保留至少 0.15 秒的段。</p>
<p>本次采用{mode}，能量法标出的时段为 {intervals}。</p>
{_table(['运行','门限','标为有声的帧','保留段数','定位综合分'],rows)}
<p>{escape(info['stop'])}{' 使用了同一份参考的评分反馈，不能据此推断未见录音的成绩。' if len(rows)>1 else ''}</p>
{_list(warnings) if warnings else ''}
{teaching.split('<h3>怎么读同一批次的文件')[0]}
<p>节点一要求信噪比提高至少 8 dB，至少 4 个极点且模均小于 1。节点二要求综合分达到 80% 且段数与参考相同。真实信噪比和评分都需要配套的课程数据。人声增强和基频估计不参与这两项评分。</p></section>
<section id="metric">{_metrics(a)}</section>
<section id="plots"><h2>高清分析图</h2><p>每张图均为当前批次数据绘制，尺寸 1 920 × 1 080。可单独使用结果包中的 PNG。</p><nav>{nav}</nav></section>
{''.join(panels)}
<section id="files"><h2>本轮执行与文件核对</h2><ol>{history}</ol>
<h3>怎么读同一批次的文件</h3>{teaching.split('<h3>怎么读同一批次的文件</h3>')[-1]}
<p>figures 目录保存所有高清图。levels.csv 记录 20 毫秒窗口电平，spectrum.csv 记录各频率区间内实际峰值及其频率。表中空白表示无有效测量。report.json 保存检测规则、全部统计与输入摘要。</p>
{'<p>voice_activity.csv 逐窗保存人声分值。segments.csv 和 pitch.csv 在检出人声时提供时段和基频轨迹。speech_clips.wav 会将人声候选片段拼接，首尾做 5 毫秒渐变，中间留 120 毫秒，拼接后的时间不再对应原声。</p>' if v['status'] in ('detected','none') else ''}
{'<p>enhanced.wav 是完整长度的人声增强输出。该音轨与课程输出分开保存。</p>' if enhanced else ''}
<p>报告和结果包包含可听的录音。课程直通时，处理音轨与原声可能相同。只在本人同意后分享。复核使用原输入与完整 ZIP，逐文件重算依赖相同的程序、数值库和绘图字体。</p></section>
</main></body></html>""".encode('utf8')


def _csv(headers,rows):
    def field(x):
        if x is None or (isinstance(x,(float,np.floating)) and not np.isfinite(x)):
            return ''
        return f'{x:.10g}' if isinstance(x,(float,np.floating)) else str(x)
    lines=[','.join(headers)]
    lines.extend(','.join(field(x) for x in row) for row in rows)
    return ('\r\n'.join(lines)+'\r\n').encode('ascii')


def _spectrum(s):
    hz=s.spectrum.hz
    width=max(1.,s.audio.fs/len(s.audio.x))
    # 每个近 1 Hz 的非空区间保留各条音轨的最强谱线。低于 1 秒时逐个 FFT 格点输出。
    starts=(np.arange(len(hz)) if width>1 else np.flatnonzero(np.r_[True,np.diff(np.arange(len(hz),dtype=np.int64)*s.audio.fs//len(s.audio.x))!=0]))
    ends=np.r_[starts[1:],len(hz)]
    data=[hz[starts],hz[ends-1]]
    keys=['first_bin_hz','last_bin_hz']
    def add(name,values):
        keys.extend([name+'_peak_hz',name+'_amplitude'])
        peaks=np.maximum.reduceat(values,starts)
        indices=np.minimum.reduceat(np.where(values==np.repeat(peaks,ends-starts),
                                             np.arange(len(hz)),len(hz)),starts)
        data.extend([hz[indices],peaks])
    add('original',s.spectrum.magnitudes)
    for label,y in [('filtered',s.filtered.pcm),('enhanced',s.acoustics.enhanced)]:
        if y is not None:
            add(label,abs(np.fft.rfft(y.astype(np.float64)/32768))/len(y))
    return _csv(keys,zip(*data))


def tables(s):
    a=s.acoustics
    result={'levels.csv':_csv(['center_s',*[k+'_dbfs' for k in a.levels]],zip(a.times,*a.levels.values())),
            'spectrum.csv':_spectrum(s)}
    m=a.mel
    result['mel.csv']=_csv(['center_s','rms','zcr_percent','centroid_hz','rolloff85_hz']+['mfcc_'+str(i) for i in range(13)]+['mel_db_'+str(i+1) for i in range(40)],
            zip(m.time,m.rms,m.crossings,m.centers,m.rolloff,*m.coefficients,*m.filters))
    if len(a.probabilities):
        v=a.info['voice']
        result['voice_activity.csv']=_csv(['frame','start_s','end_s','vad_score'],
                ((i,i*v['step_s'],min((i+1)*v['step_s'],s.audio.seconds),p) for i,p in enumerate(a.probabilities)))
    if a.info['segments']:
        result['segments.csv']=_csv(list(a.info['segments'][0]),(row.values() for row in a.info['segments']))
        result['pitch.csv']=_csv(['center_s','f0_hz'],zip(a.pitch_time,a.pitch_hz))
    if a.info['environment']['windows']:
        titles=['index','start_s','end_s','label','score','other','cosine']
        rows=[','.join(titles)]
        rows.extend(','.join(str(v[key]) if v[key] is not None else '' for key in titles) for v in a.info['environment']['windows'])
        result['sound_windows.csv']=('\r\n'.join(rows)+'\r\n').encode('utf-8-sig')
    if a.info['similarity']['matches']:
        result['similar_segments.csv']=_csv(['index','other','cosine'],
            ((v['index'],v['other'],v['cosine']) for v in a.info['similarity']['matches']))
    return result


def picture_zip(s):
    stream=BytesIO()
    with zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_STORED) as z:
        for i,(k,b) in enumerate(voice_plots.render(s).items(),1):
            z.writestr(f"{i:02d}-{voice_plots.TITLES[k][0]}.png",b)
    return stream.getvalue()
