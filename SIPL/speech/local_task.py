"""语音工作台的本机指令。固定支持的动作不会自动转发至任何在线服务。"""
from __future__ import annotations
import re
import unicodedata

from . import dsp, grade, acoustics
from .engine import Options, Session

HELP = '可以输入“完整分析这段语音”“人声有几段”“查看频谱图”“分析噪声”“帮我去噪并找出口令”“比较门限 0.18 和 0.02”“用 0.02 重新分析”“盲测这段录音”或“分数怎么算”。其他问题可用右上角的问答。'
MODE = {'fixed':'固定门限','compare':'对照调参','blind':'盲测估计'}


def summary(session: Session, *, score_only=False):
    r = session.report()
    p = r['node2']
    spans = '、'.join(f'{a:g}～{z:g} 秒' for a,z in r['events'][:6])
    parts = []
    if not score_only:
        parts.extend(acoustics.overview(r['acoustic']))
        if r['notches']:
            f = '、'.join(f'{x:g}' for x in r['notches'])
            parts.append(f"已对 {f} Hz 做陷波处理。" +
                         (f"信噪比提高 {r['node1']['delta_snr']:.2f} dB。" if r['node1'] and r['node1']['delta_snr']>=0 else
                         f"信噪比降低 {-r['node1']['delta_snr']:.2f} dB。" if r['node1'] else ""))
        else:
            parts.append("没有找到课程指定的干扰峰，课程输出保持直通。")
        parts.append(f"课程能量法按门限 {r['threshold']:g}，共检查 {r['frame_count']} 帧，保留 {len(r['events'])} 段。" +
                     (spans + (" 等。" if len(r['events'])>6 else "。") if spans else ""))
    if p:
        yes = p['intersection']
        parts.append(f"标准答案有 {p['actual']} 帧口令，正确检出 {yes} 帧，漏 {p['false_negative']} 帧，多报 {p['false_positive']} 帧。"
                     f"定位综合分 {p['score']:.2f}%，{'通过' if p['passed'] else '未通过'}定位自测。")
        if score_only:
            parts.append((f"交并比只看至少一方判为有口令的帧，{yes} ÷ {p['union']} ≈ {p['iou']:.2f}%。" if p['union'] else
                          "没有一帧被任一方判为有口令，按课程公式交并比为 0%。") +
                         f"普通正确率还包括双方都判为没有的 {p['correct']-yes} 帧，"
                         f"{p['correct']} ÷ {p['total']} ≈ {p['accuracy']:.2f}%。"
                         f"综合分按交并比六成、普通正确率四成计算，至少 80% 且段数匹配才通过。本轮检出 {p['count']} 段，标准 {p['expected_count']} 段。")
        if len(r['trials'])>1:
            parts.append("本次使用了参考评分反馈。" + " → ".join(
                f"门限 {x['threshold']:g} 得 {x['grade']['score']:.2f}%" for x in r['trials'])+"。")
    else:
        parts.append(r['issue'])
    return '\n'.join(parts + r['warnings'])


def compare(session, values):
    if len(values)>2 or len(set(values))!=len(values):
        raise dsp.DataError("每次可以试一到两个不同的门限。")
    parts, choices, scores = [], [], []
    for cut in values:
        p = dsp.detect(session.frames,cut)
        text = f"门限 {cut:g}　{int(p.active.sum())} 帧判有，保留 {len(p.events)} 段。"
        if session.reference is not None:
            g = grade.evaluate_events(session.reference,session.frames,p)
            text += f"漏 {g['false_negative']} 帧，误报 {g['false_positive']} 帧，综合分 {g['score']:.2f}%，定位{'通过' if g['passed'] else '未通过'}。"
            scores.append(g)
        if p.active.mean()>=.85:
            text += ' 大部分帧都判有，请检查底噪或口令粘连。'
        parts.append(text)
        choices.append(cut)
    if not scores:
        parts.append(session.issue)
    elif len(scores)==2:
        a,b=scores
        diff=b['score']-a['score']
        if abs(diff) >= .005:
            parts.append(f"后一个门限的综合分比前一个{'高' if diff>0 else '低'} {abs(diff):.2f} 个百分点。")
    parts.append("这是本机试算，当前图表和导出内容保持原样。选定门限后会重新分析。")
    return dict(title="门限试算",text='\n'.join(parts),choices=choices)


def all_no(session):
    if session.reference is None:
        return session.issue + '没有参考答案，无法核算如果全部答“没有”能得到多少分。'
    labels=grade.reference_mask(session.reference,session.frames)
    total=len(labels)
    present=int(labels.sum())
    absent=total-present
    return (f"假设每帧都答“没有口令”。老师用录音生成时记下的时间段作标准，逐一检查每帧的中心。"
            f"本次 {total} 帧里有 {present} 帧属于口令，其余 {absent} 帧是空隙。全答“没有”刚好把这些空隙都答对了。"
            f"\n普通正确率 = {absent} ÷ {total} ≈ {100*absent/total:.2f}%。这一步没有用交并比。"
            f"\n口令一帧都没找到，交并比为 0%。算综合分时才把它计入，0.6 × 0 ＋ 0.4 × ({absent} ÷ {total}) ≈ {40*absent/total:.2f}%。"
            "这是反例，未修改本轮检测。")


def explain_cut(session, value, *, default=False):
    if default:
        trial=session.reanalyze(Options())
        label='课程默认参数下的试算'
    else:
        trial=session.reanalyze(Options(value,session.options.window,session.options.q,'fixed'))
        label='按当前录音、窗长和 Q 值试算'
    return (f"{label}，门限 {trial.selected.pred.threshold:g}。\n" + summary(trial,score_only=True)
            + "\n这次只是解释，图表和导出结果未改动。")


def time_span(session, text):
    """先识别带单位的时间区间，按实际帧中心做闭区间计数。"""
    value=r'(\d+(?:\.\d+)?|\.\d+)'
    unit=r'(毫秒|ms|秒|s)?'
    hit=re.search(r'(?<![-\d.])'+value+unit+r'(?:到|至|~|—|–|-)'+value+unit,text)
    if not hit or (not hit[2] and not hit[4] and ('帧' not in text or '门限' in text or '阈值' in text)):
        return None
    def seconds(raw,mark):
        return float(raw)/(1000 if mark in ('ms','毫秒') else 1)
    first=seconds(hit[1],hit[2] or hit[4])
    last=seconds(hit[3],hit[4] or hit[2])
    if not 0<=first<=last<=session.audio.seconds:
        raise dsp.DataError(f'请按先后顺序输入本段 0～{session.audio.seconds:g} 秒内的时间。')
    times=session.frames.time
    indices=[i for i,t in enumerate(times) if first<=t<=last]
    gap=(session.frames.nperseg-session.frames.noverlap)/8
    message=(f"本轮每隔 {gap:g} 毫秒检查一次。按老师的规则，只统计中心落在 {first:g}～{last:g} 秒之间的帧，两个端点也算。")
    if not indices:
        return message+"这个区间内没有帧中心，共 0 帧。"
    a,b=indices[0],indices[-1]
    message+=f"\n第一帧编号 {a}，中心在 {times[a]:.3f} 秒。最后一帧编号 {b}，中心在 {times[b]:.3f} 秒。两端都算，所以 {b} − {a} ＋ 1 = {len(indices)} 帧。"
    n=int(session.selected.pred.active[indices].sum())
    return message+f"\n其中本轮门限 {session.selected.pred.threshold:g} 标出 {n} 帧有口令。区间内的总帧数和电脑判为有口令的帧数是两个不同的数值。"


def detail(session,s):
    """从实算数据回答语音问题。问题本身不会更改录音、参数或轨迹。"""
    a=session.acoustics.info
    v,p=a['voice'],a['pitch']
    orig=a['tracks']['original']
    def answer(title, message, chart=None):
        result=dict(title=title,text=message,choices=[])
        if chart in [x['id'] for x in session.report()['figures']]:
            result['figure']=chart
        return result
    if re.search(r'相似|最像|很像|相近的另|声音类别|背景音乐|yamnet|环境声|声音线索|有什么声音|有哪些声音',s):
        env,sim=a['environment'],a['similarity']
        content=[acoustics.sound_summary(a)]
        if env['windows']:
            if re.search('相似|最像|相近|很像',s):
                items=[w for w in env['windows'] if w['other'] is not None]
                if items:
                    w=max(items,key=lambda x:x['cosine'])
                    partner=env['windows'][w['other']-1]
                    content.append(f"原声短窗中，{w['start_s']:.3f}～{w['end_s']:.3f} 秒与 {partner['start_s']:.3f}～{partner['end_s']:.3f} 秒最相近，YAMNet 向量的余弦为 {w['cosine']:.3f}。")
                else:content.append('没有两个完全不重叠的窗口可以比较。')
                if sim['matches']:
                    m=max(sim['matches'],key=lambda x:x['cosine'])
                    content.append(f"另按候选人声的整段特征比较，第 {m['index']} 段和第 {m['other']} 段最相近，余弦为 {m['cosine']:.3f}。")
                content.append('余弦越接近 1，向量越接近。不能因此认定说了相同内容或来自同一人。')
            content.append('打开下方“录音质量与语音处理”中的相似片段表，可试听原声对照。')
        result=answer('声音线索与相似片段','\n'.join(content))
        result['similar']=bool(env['windows'] or sim['matches'])
        return result
    if re.search(r'梅尔|梅耳|mfcc|倒谱|mel谱|滚降|音色|过零率|频谱重心',s):
        from .mel import describe
        text=describe(a)
        if '过零率' in s:text=f"本轮原声的过零率为 {orig['zcr_percent']:.2f}%。按整段相邻样点符号是否改变计数，恰为零按非负值处理。\n"+text
        return answer('梅尔谱与音色变化',text,'mel')
    if re.search('人声段外|停顿.*电平|段外.*信噪比',s):
        return answer('段外电平与信噪比','段外电平不等于信噪比。段外包含背景声，也可能有漏检的人声。真实信噪比要用同源干净信号的功率与误差功率相除，再取 10 倍常用对数。\n'+('本轮课程处理的信噪比变化为 %.2f dB。'%session.node1['delta_snr'] if session.node1 else session.issue))
    if re.search('第[一二三四五六七八九十]+段',s):
        from study_library import integer
        s=re.sub(r'第([一二三四五六七八九十]{1,3})段',lambda m:'第'+str(integer(m[1]))+'段',s)
    chosen=re.search(r'第([0-9]{1,3})段',s)
    if chosen and re.search('人声|说话|基频|音高|开头|结尾|为什么|怎么判',s):
        if not a['segments']:return answer('本轮没有候选人声段',v['note'])
        n=int(chosen[1])
        if not 1<=n<=len(a['segments']):return answer('本轮候选段编号',f"请指定第 1 至第 {len(a['segments'])} 段。")
        seg=a['segments'][n-1]
        lo,hi=seg['start_s'],seg['end_s']
        prob=session.acoustics.probabilities
        pos=[i for i in range(len(prob)) if lo<=i*v['step_s']<hi]
        start=next((i for i in pos if prob[i]>=v['start']),None)
        gate=session.frames.time
        mask=(gate>=lo)&(gate<hi)
        cnt=int(session.selected.pred.active[mask].sum())
        pieces=[f"第 {n} 段候选人声在 {lo:.3f}～{hi:.3f} 秒，长 {hi-lo:.3f} 秒。"]
        if start is not None:
            pieces.append(f"从该段起点往后数，{start*v['step_s']:.3f} 秒处的模型分值为 {prob[start]:.4f}，达到开始线 0.50。低于 0.35 才结束，合并短间隔后两端最多再留 0.03 秒。")
        pieces.append(f"在同一范围内，老师的能量法检查 {int(mask.sum())} 帧，其中 {cnt} 帧超过本轮门限 {session.selected.pred.threshold:g}。这是判断能量，和模型的判断依据不同。")
        if seg['pitch_hz'] is not None:pieces.append(f"该段的基频中位数约 {seg['pitch_hz']:.1f} Hz。")
        return answer('这段为什么被标出来','\n'.join(pieces)+'\n'+v['note'])
    if re.search('完整分析|全面分析|详细分析|分析这段录音|分析这段新|录音分析|语音分析|分析语音信号|分析这段语音|全面处理|完整处理',s):
        return answer('完整录音分析',summary(session)+'\n'+'\n'.join(x for x in a['notes'] if x!=v['note']))
    if re.search('语谱|时频图|声谱图|波形图|频谱图|滤波器图|极零图|能量图|基频图|音高图|全部图|详细图|分析图|高清图',s):
        names=[('基频|音高','voice'),('时频|语谱|声谱','fullband'),('波形','waveform'),
               ('滤波器|极零','response'),('增强','enhancement'),('能量','energy')]
        chart=next((k for pattern,k in names if re.search(pattern,s)),'spectrum')
        fig=next((q for q in session.report()['figures'] if q['id']==chart),None)
        if fig:
            return answer(fig['title'],fig['caption']+'\n可以放大查看或保存为 PNG，也可从“导出结果”保存全套图片。',chart)
        return answer('本轮图表',v['note']+' '+a['enhancement']['detail'])
    if re.search('基频|音高|声调|音调|f0',s):
        if p['median_hz'] is None:
            return answer('本轮没有可靠的音高统计',v['note']+' '+p['note'])
        return answer('基频与音高',f"在 {p['count']} 个有效窗口中，约一半高于 {p['median_hz']:.1f} Hz，一半低于它。"
                      f"中间八成约为 {p['p10_hz']:.1f}～{p['p90_hz']:.1f} Hz。基频描述规律振动有多快，影响听到的音高。"
                      +"\n"+p['note'])
    if re.search('人声增强|增强人声|语音增强|增强语音|增强效果',s):
        method=a['enhancement']
        if not method['applied']:
            return answer('这次没有额外增强',method['detail']+' 原声和课程处理结果都可以试听。')
        return answer('本轮已做语音增强',method['method']+'。'+method['detail']+
                      '\n试听同一时间段的原声和增强结果，比较停顿处的底噪，再听字音的开头和结尾是否清楚。人声段是估计值，不能证明每个字都被完整保留。','enhancement')
    if re.search('背景声|噪声|噪音|底噪|嗡声|音量|声音大小|电平|音质|录音质量|失真|削波|削顶|响度|降噪效果',s):
        msg=(f"原声平均电平 {acoustics.display_db(orig['rms_dbfs'])}，峰值 {acoustics.display_db(orig['peak_dbfs'])}，"
             f"有 {orig['near_full']} 个点接近满幅。dBFS 以数字满幅为 0，越接近 0 越响。"
             f"\n将 20 毫秒的窗口按强弱排序，较安静的一端（P10）为 {acoustics.display_db(orig['low_dbfs'])}。这只能辅助估计背景。")
        if session.node1:
            msg+=f"\n本轮能与同源干净波形比较，课程处理的信噪比变化为 {session.node1['delta_snr']:+.2f} dB。"
        else:
            msg+='\n缺少同源干净波形，无法计算真实信噪比。'
        return answer('音量和背景噪声','\n'.join([msg,a['enhancement']['detail'],*a['notes']]))
    if re.search('最强频率|频谱|主频|频带|主要频率|频率最高|最强谱线|频谱中心|最响的频率',s):
        if orig['peak_hz'] is None:
            return answer('频谱与频带','没有有效的非零频率成分。请检查录音是否静音或只有恒定偏置。')
        bands='，'.join(f"{b['lo']:g}～{b['hi']:g} Hz 占 {b['percent']:.1f}%" for b in orig['bands'])
        msg=(f"原声最强的非零谱线约在 {orig['peak_hz']:.2f} Hz，按能量加权的频谱中心为 {orig['centroid_hz']:.1f} Hz。"
             "持续电源声也可能是最强谱线。判断人声音高要看基频。\n"+bands+"。")
        return answer('频率成分',msg)
    if re.search('人声|说话|停顿|静音|语音时长|几段语音|语音有几段|语音片段|语音活动|vad',s):
        if not v['intervals']:
            return answer('本轮人声检测',v['note']+f"\n课程能量法保留了 {len(session.selected.pred.events)} 段，只能说明有能量超过门限。")
        parts=[f"估计有 {len(v['intervals'])} 段候选人声，合计 {v['duration_s']:.3f} 秒，占 {v['percent']:.1f}%。"]
        for i,(start,end) in enumerate(v['intervals']):
            line=f"第 {i+1} 段　{start:.3f}～{end:.3f} 秒"
            if i<len(v['pauses']):
                a1,b1=v['pauses'][i]
                line+=f"　随后停顿 {b1-a1:.3f} 秒"
            parts.append(line)
        if v['pauses']:
            parts.append(f"最长停顿 {v['max_pause_s']:.3f} 秒。")
        parts.append(v['note']+' 人声段数不能用来推断说话人数。')
        return answer('人声与停顿','\n'.join(parts))
    return None


def _execute(session: Session, instruction: str, readonly=False):
    """返回解释和可选的新批次。未知指令不改变任何测量。"""
    clean=unicodedata.normalize("NFKC",instruction).lower().strip()
    s=re.sub(r'\s+','',clean)
    if not s or len(instruction)>180 or re.search(r'sk-|https?://|[\\/]|密码|密钥|上传|提交|删除|发送|发布|转写|翻译|下载|安装|打开文件|声纹|识别文字|口令内容|说了什么|实时录音',s):
        if re.search('转写|识别文字|说了什么',instruction):
            raise dsp.DataError('请在“人声与转写”里选择“本机转写”查看普通话文字。此处只分析录音的声学特征。')
        raise dsp.DataError('这里只接受针对当前录音的分析任务。'+HELP)
    session.plan()
    def answer(title,text):
        return dict(title=title,text=text,choices=[]), None
    span=time_span(session,s)
    if span is not None:
        return answer("这个时间段有多少帧",span)
    negated=bool(re.search(r'不要|别(改|分析|调|运行|执行|动|重新|做|测)|取消|停止|不想|不用|无需|不执行|不运行|不分析|不改|不做|不盲测|不要动',s))
    question=bool(re.search(r'\?|如何|怎么|为什么|为何|解释|讲解|是什么|什么|意思|多少分|得分|交并比|正确率|漏检|误报|iou|分数|查分|多少帧|几个|几段|有没有|是否|有啥|有何|区别|能否|懂|告诉|说明|原理|[吗呢嘛]|为啥|怎样|咋|66\.14|66\.26|26\.45|82\.70|85\.96',s))
    if negated and not (question or '本轮结果' in s):
        raise dsp.DataError("已保留当前结果。要在不改变当前图表的情况下试算，请输入“比较门限 0.18 和 0.02”。")
    if not negated and not re.search('门限|阈值|交并比|正确率|分数|默认|粘连|盲测|重跑|重新分析|评分|66[.]|82[.]|26[.]45',s):
        result=detail(session,s)
        if result is not None:
            return result,None
    if question or negated:
        if re.search(r'66\.14|26\.45|全[部都]*(?:答|猜|填|判|标)[^。]{0,5}(无|没|0)|一声.*没.*(正确率|分)',s):
            return answer("如果全部答“没有”",all_no(session))
        explicit=[float(x) for x in re.findall(r'(?<![-\d.])0?\.\d+(?![\d.%]|毫?秒|ms|s|hz|分贝|db)',s)]
        if len(explicit)==2 and all(.001<=v<=.99 for v in explicit) and re.search('比较|对比|对照|差别|区别|门限|阈值|试算',s):
            return compare(session,explicit),None
        if len(explicit)==1 and re.search(r'门限|阈值|通过|没过|得分|漏|误报|分数|正确率|交并比|检出|几段',s):
            if not .001<=explicit[0]<=.99:
                raise dsp.DataError("门限应在 0.001 到 0.99 之间。")
            return answer("指定门限下的结果",explain_cut(session,explicit[0],default='默认' in s and explicit[0]==.18))
        if re.search(r'66\.26|82\.70|85\.96',s):
            if not session.demo:
                return answer("本轮结果","这些百分数来自课程四秒示例。下面按你当前的录音核对。\n"+summary(session,score_only=True))
            cut=.18 if '66.26' in s else .02 if '82.70' in s else .005
            return answer("四秒示例的计算",explain_cut(session,cut,default=cut==.18))
        if re.search('对照调参|对照是什么|默认.*对照|盲测.*意思|盲测是什么|[粘黏沾]连|沾粘',s):
            return answer("默认、对照、盲测和粘连","默认是按老师给的门限 0.18 检测。对照调参先检查一次，再根据参考分数决定是否换门限，最多试三次。盲测只看录音估计门限，完成检测后才对答案。粘连是两段之间的空隙也被判断为有声，导致两段连成一段。")
        if '默认' in s and re.search(r'分|过|为什么|结果',s):
            return answer("课程默认值",explain_cut(session,.18,default=True))
        if re.search(r'口令是什么|什么是口令|口令.*意思',s):
            return answer("口令是什么","这个项目把一段需要找出来的声音叫作口令。四秒示例放入三段合成音。程序要标出每段从哪一秒开始、在哪一秒结束，不判断说了哪些字。")
        if re.search('85帧|166帧|标准答案.*帧|每段.*帧|三段.*帧|第一声.*帧',s):
            if session.reference is None:
                return answer("怎样数口令帧",session.issue)
            t=session.frames.time
            parts=[]
            for i,(a,b) in enumerate(session.reference.events[:12]):
                count=int(((t>=a)&(t<=b)).sum())
                parts.append(f"第 {i+1} 段 {a:g}～{b:g} 秒有 {count} 帧")
            n=int(grade.reference_mask(session.reference,session.frames).sum())
            return answer("口令和空隙各有多少帧","按每帧中心是否落在参考区间里计数。"+'，'.join(parts)+
                          ("，这里只列前 12 段" if len(session.reference.events)>12 else "")+
                          f"。本轮共 {n} 帧口令、{len(t)-n} 帧空隙，合计 {len(t)} 帧。")
        if re.search(r'逐帧.{0,9}(?:多少次|多少帧|几次)|(?:本轮|这次).{0,8}(?:多少次判断|检查了几次)',s):
            t=session.frames.time
            return answer("逐帧判断次数",f"这段录音一共检查 {len(t)} 次。每次检查一帧，相邻两帧的中心相隔 {1000*(t[1]-t[0]):g} 毫秒。"
                          f"通过门限的有 {int(session.selected.pred.active.sum())} 帧。相邻帧会重叠，不能把帧数乘以窗长当作说话时间。")
        if re.search('逐帧|npz|wav|保存|批次',s):
            return answer("本轮文件",f"WAV 用来播放声音，NPZ 保存程序需要的数组。去噪结果保存波形和滤波器，定位结果保存 {len(session.frames.time)} 次判断、时间和门限 {session.selected.pred.threshold:g}。"
                          f"时间表取整且去除了短段，无法还原每一次判断。报告和结果的批次号都以 {session.run_id[:8]} 开头。")
        if re.search(r'分帧|一帧|帧是什么|什么是帧|32毫秒|16毫秒|重叠|帧.*意思',s):
            return answer("一帧有多长",f"程序每次检查 {session.frames.nperseg/8:g} 毫秒，再移动 {session.frames.nperseg/16:g} 毫秒。一帧就是这次检查的小段。重叠一半，上一帧边缘的声音能在下一帧中间重新检查。本次一共有 {len(session.frames.time)} 帧。")
        if re.search('分数|评分|得分|多少分|查分|交并比|正确率|漏检|误报|iou|多少帧|节点二|综合分',s):
            return answer("本轮怎样计分",summary(session,score_only=True))
        if '门限' in s or '阈值' in s:
            pred = session.selected.pred
            return answer("门限的作用",f"每帧能量和最强一帧比较，超过 {pred.threshold:g} 才标为 1。本次有 {int(pred.active.sum())} 帧超过它。调低后可能找回轻声，也可能把空隙里的噪声标为口令。")
        if re.search('去噪|频率|频谱|段|滤波|口令|本轮|本次|节点一|干扰|分析的?结果|这次分析|通过|盲测',s):
            return answer("本轮结果",summary(session))
        raise dsp.DataError(HELP)
    compare_mode = bool(re.search(r'比较|对比|试算|试试|对照(?!调参)',s))
    if re.search('窗长|重叠|采样率|品质因数|[qQ][=值0-9]',s):
        raise dsp.DataError("请在“分析参数”里调整 Q 或窗长。这里可按门限试算。")
    values = re.findall(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?',s)
    if values:
        if not (compare_mode or re.search(r'阈值|门限|用|按|检测|分析|试',s)):
            raise dsp.DataError(HELP)
        if ('%' in s or re.search(r'秒|hz|赫兹|db|分贝|毫|帧|[0-9]\.{2}|\.\d+\.|[0-9]e',s)
                or len(values)>2 or any(not .001<=float(x)<=.99 for x in values)):
            raise dsp.DataError("门限应为 0.001 到 0.99 之间的小数。每次最多试两个门限。")
        nums=[float(x) for x in values]
    else:
        nums=[]
    if '盲测' in s and (nums or compare_mode or re.search('固定|默认|调参',s)):
        raise dsp.DataError("盲测会自动估计门限。请单独选择盲测或固定门限。")
    if compare_mode or len(nums)>1 or (nums and not re.search(r'检测|重新|重跑|运行|设置|设为|设成|分析|应用|改成|改为|执行|定位',s)):
        return compare(session,nums or [.18,.02]), None
    old=session.options
    action=re.sub(r'^(?:请|请你|帮我|帮忙|给我|为我|麻烦|把|再|现在|一下|这段录音|当前录音|本段录音|对这段录音|对当前录音|对本段录音)+','',s)
    action=re.sub(r'[,。!、;和并且及]|然后|再|一下|一遍|一次|这段录音|当前录音|本段录音|这段音频|当前音频|当前文件|一键|本机|吧','',action)
    if nums:
        if not re.fullmatch(r'(?:运行|执行|设置|设为|设成|改成|改为|采用|应用|用|将|按|以|指定|固定|能量|门限|阈值|为|到|=|:|重新|重跑|分析|检测|定位|去噪|评分|来|做|进行|[0-9.])+',action):
            raise dsp.DataError("请单独指定固定门限，例如“用门限 0.02 重新分析”。")
        options=Options(nums[0],old.window,old.q,'fixed')
    elif re.fullmatch(r'(?:做|执行|运行|开始|进行|重新|用|改为|切换到)*(?:盲测|盲测估计|自动估计门限)(?:分析|检测)?',action):
        options=Options(.18,old.window,old.q,'blind')
    elif re.fullmatch(r'(?:用|按|执行|恢复|运行|重新|采用|改为|切换到)*(?:课程|老师)?默认(?:值|门限|参数|设置)?(?:重新分析|分析|检测)?',action):
        options=Options()
    elif re.fullmatch(r'(?:做|执行|运行|开启|用|切换到|改为|重新|开始|进行)*(?:对照调参|自动调参|优化门限)',action):
        if session.reference is None:
            raise dsp.DataError('对照调参需要同源基准。'+session.issue)
        options=Options(.18,old.window,old.q,'compare')
    elif re.fullmatch(r'(?:重新|分析|去噪|降噪|找出口令|找口令|定位口令|定位|自测|评分|打分|滤波|检测口令|找出干扰|检测|给出分数|口令检测|自动分析|自动去噪|自动定位|自动评分|自动调参)+',action):
        options=Options(.18,old.window,old.q,'compare' if session.reference is not None else 'blind')
    elif re.search(r'本轮|报告|结果|总结',s):
        return answer('本轮结果',summary(session))
    else:
        raise dsp.DataError(HELP)
    if readonly:
        return answer('本轮测量',summary(session)+'\n教师只解读本轮结果。要应用新的参数，请回到语音工作台。')
    changed = session.reanalyze(options)
    return dict(title="已完成 · " + MODE[options.mode],text=summary(changed),choices=[]),changed

def execute(session: Session, instruction: str, depth='auto', *, readonly=False):
    """问题在本机同时查原理和本次测量。带参数的执行指令仍由原有受限解析器校验。"""
    import knowledge as kb
    text=kb.normalized(instruction)
    if not text or len(instruction)>180 or re.search(r'sk-|https?://|[\\/]|密码|密钥|上传|提交|删除|发送|发布|转写|翻译|下载|安装|打开文件|声纹|识别文字|口令内容|说了什么|实时录音',text):
        if re.search('转写|识别文字|说了什么',instruction):
            raise dsp.DataError('请在“人声与转写”里选择“本机转写”查看普通话文字。此处只分析录音的声学特征。')
        raise dsp.DataError('这里只接受针对当前录音的分析任务。'+HELP)
    rag=kb.lookup(instruction,workbench=True,fresh=not session.demo)
    if re.search(r'推荐.*(方案|轨道|处理|音轨)|保留原声|处理依据|怎么处理这段|综合分析|降噪建议|为什么选|推荐理由',text) and not re.search(r'重算|重新分析|改成|设置|调整为',text):
        d=session.advice.info
        content=[d['headline'],d['reason'],d['next']]
        if kb.mode(instruction,depth)=='hint':
            content=['先在同一音量下切换原声和推荐轨道，比较一处停顿和一个轻声的字尾。']
        else:
            content+=['','本机如何判断']+[x['title']+'　'+x['detail'] for x in d['steps']]
            content+=['','为什么这样比','直接把整段音量调低，人声和背景都会变轻。因此要固定人声时段，分别看段内与段外的变化，再复听。',*d['cautions']]
        return dict(title='处理建议 · '+d['name'],text='\n'.join(content),rag=rag,choices=[]),None
    k=rag['key']
    depth=kb.mode(instruction,depth)
    if depth=='hint':
        for entry in rag['entries']:entry['note']='选“完整讲解”再看依据。'
        return dict(title='只提示一步',text=kb.hint(k),rag=rag,choices=[]),None
    is_lesson=bool(re.search(r'怎么|为何|为什么|有啥|解释|意义|作用|讲解|原理|区别|怎么算|啥用|是什么|什么意思|看懂|没懂|如何|什么是|为啥|怎样|如何|源码|哪一行',text))
    pure=k in ('RAG','TOOLS','START','SAMPLE_ALIAS','CONV','FT_TIME','FT_FREQ','FT_SCALE','Z','LTI','CAUSAL','LAPLACE','DELAY','SIGNAL','GAIN','SERIES') or rag['reason']=='指定源码行'
    if k in kb.primer.CARDS and (k not in ('MEL','ZCR') or '原理' in text or '定义' in text):
        return dict(title=kb.NOTES[k][0],text=kb.NOTES[k][1],choices=[],rag=rag),None
    if (pure and is_lesson and not re.search('本轮|本次|语音分析|录音分析|完整分析|用门限|重新分析|本段|当前',text)) or k=='RAG' or rag['reason']=='指定源码行':
        return dict(title=kb.NOTES[k][0],text=kb.NOTES[k][1],choices=[],rag=rag),None
    try:result,new=_execute(session,instruction,readonly)
    except dsp.DataError as error:
        if str(error)!=HELP or not is_lesson or k=='NONE' or re.search(r'切换|重跑|重新|设置|改为|换一个',text):raise
        result,new=dict(title=kb.NOTES[k][0],text=kb.NOTES[k][1],choices=[]),None
    if new is None and not result['choices'] and (is_lesson or depth=='full') and k!='NONE':
        if k=='LAB_IOU' or ('交并比' in text and not session.demo and k=='GRADE'):
            result['text']='交并比专门检查应该标出来的地方有没有找准。假如标准圈了 3 格，程序也圈了 3 格，其中 2 格重合，那么并集是 3 ＋ 3 − 2 = 4 格，交并比就是 2 ÷ 4 = 50%。两边都没圈的静音不会让它变高。普通正确率要另外算。\n\n本轮核对\n'+result['text']
        elif (depth=='full' or k in ('VOICE_LINE','PITCH','SPECTRO','SOUND','FFT','VOICE') or k=='FRAMES') and not k.startswith('LAB_') and kb.NOTES[k][1] not in result['text']:
            result['text']+='\n\n原理\n'+kb.NOTES[k][1]
        if depth=='full' and len(rag['entries'])>1 and rag['entries'][1]['reason']=='对应源码':
            entry=rag['entries'][1]
            result['text']+='\n\n回到'+entry['source']+'\n'+entry['note']
    result['rag']=rag
    return result,new

