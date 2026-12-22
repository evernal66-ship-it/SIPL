"""一次解读只使用本机产生的数值。这个模块没有音频、文字或外部地址输入。"""
from __future__ import annotations
from collections import OrderedDict
from threading import Lock
from time import monotonic
import json
import math

import openai_api as api
from . import dsp

TRACKS=('original','filtered','enhanced','adaptive')
GROUPS=('course','speech','mixed','music','steady','quiet','silent','unknown','other')
PROMPT="""你是 SIPL 的信号与系统教师，用中文带初学者读一份已经实测的录音。下面是本机数值，没有录音或转写。
用自然、准确、简短的小标题分四段。先说主要发现，再用两三项本次数据解释依据和物理含义，然后说本机比较了哪些处理、为何保留或建议该轨，最后给可操作的试听与复核步骤。总计约 300 至 500 字。首次出现的术语要用一句话说清楚。避免夸张比喻，不用公式围栏或表格。
类型码 0 课程合成或参考，1 候选讲话，2 混合，3 音乐线索，4 稳定音，5 弱声，6 静音，7 未知，8 其他。轨道码 0 原声，1 课程滤波，2 人声增强，3 备选处理。段外下降为原声减处理后，段内变化为处理后减原声，均在相同候选人声时段上比较。电平用 dBFS，越接近 0 越强。null 是未确定。近满幅不证明失真。主谱线与基频不同。人声片段是估计，课程能量法也会圈进背景。多片段按时间排列，段界可能切断一句话，不把分段次数相加当成句数。
不得声称听过录音、读出内容、识别身份或保证听感，不推测不存在的数字。没有同源参考时不得给出信噪比、正确率、交并比、分数或编造变化。只依据给出的数据。"""

def _num(x):
    if x is None:
        return None
    if isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x):
        raise dsp.DataError('测量值不完整，已停止在线解读。')
    return round(x,3)


def measures(r, *, short=False):
    acoustic=r['acoustic']
    v=acoustic['voice']
    raw=acoustic['tracks']['original']
    advice=r['advice']
    picked=advice['selected']
    row={
        '秒':_num(r['seconds']),'采样率Hz':_num(r['fs']),
        '类型码':GROUPS.index(advice['profile']) if advice['profile'] in GROUPS else 7,
        '平均电平':_num(raw['rms_dbfs']),'峰值电平':_num(raw['peak_dbfs']),
        '近满幅点':_num(raw['near_full']),'最强谱线Hz':_num(raw['peak_hz']),
        '人声秒':_num(v['duration_s']) if v['status'] in ('detected','none') else None,
        '基频中位数Hz':_num(acoustic['pitch']['median_hz']),
        '课程有声段数':len(r['events']),'采用轨道码':TRACKS.index(picked),
        '轨道对照':[
            {'轨道码':TRACKS.index(t['key']),'段外下降dB':_num(t['change_db']),
             '段内变化dB':_num(t['voice_delta_db']),'近满幅点':_num(t['clip'])}
            for t in advice['trials'] if not short or t['key']==picked],
    }
    if not short:
        row.update({'人声段数':len(v['intervals']) if v['status'] in ('detected','none') else None,
                    '最长段间停顿秒':_num(v.get('max_pause_s')) if v.get('pauses') else None,
                    '陷波Hz':[_num(f) for f in r['notches']],
                    '帧数':_num(r['frame_count']),'门限':_num(r['threshold'])})
        if r['node1'] and r['node2']:
            row['同源参考']={'去噪提升dB':_num(r['node1']['delta_snr']),
                             '定位综合分百分比':_num(r['node2']['score']),
                             '交并比百分比':_num(r['node2']['iou']),
                             '逐帧一致率百分比':_num(r['node2']['accuracy'])}
    return row


class SurveyBook:
    """只保留短时片段的数值和本机来源核验值，不信任页面计算的汇总。"""
    def __init__(self):
        self.groups=OrderedDict()
        self.lock=Lock()

    def append(self,key,index,report):
        with self.lock:
            if index==0:
                self.groups[key]=(monotonic(),[])
            if key not in self.groups or len(self.groups[key][1])!=index:
                raise dsp.DataError('全程片段顺序不符，请重新导入。')
            self.groups[key][1].append((report['input_sha256'],report['samples'],measures(report,short=True)))
            while len(self.groups)>5:
                self.groups.popitem(last=False)

    def collect(self,key,count,s):
        with self.lock:
            born,rows=self.groups.get(key,(0,[]))
            if (monotonic()-born>1800 or len(rows)!=count or not 2<=count<=21
                    or not any(d==s.audio.digest for d,n,m in rows)
                    or not all(m['采样率Hz']==s.audio.fs for d,n,m in rows)):
                raise dsp.DataError('无法核对全程数值，请重新分析整段。')
            samples=sum(n for d,n,m in rows)
            voices=[m['人声秒'] for d,n,m in rows]
            energy=sum(n*10**(m['平均电平']/10) for d,n,m in rows if m['平均电平'] is not None)
            return {'总秒数':_num(samples/s.audio.fs),'分析片段数':len(rows),
                    '总人声秒':_num(sum(voices)) if None not in voices else None,
                    '全程平均电平':_num(10*math.log10(energy/samples)) if energy else None,
                    '各片段': [m for d,n,m in rows]}


def explain(data,effort):
    """One stateless turn. A failed stream never triggers a second attempt."""
    prompt=json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False)
    text=''.join(api.complete([{'role':'system','content':PROMPT},
                               {'role':'user','content':prompt}],effort=effort)).strip()
    if not text or len(text)>32000 or api.possible_secret(text):
        raise api.Problem('模型没有返回可显示的解读。未自动重试。')
    return dict(model=api.model_id(),effort=effort,text=text,requests=1)
