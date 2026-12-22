"""所选模型的 Responses 函数调用。只开放本轮信号的有限操作，全部数值由本机计算。"""
from __future__ import annotations

from dataclasses import dataclass
import json
import numpy as np
import re
import time

import openai_api
import knowledge as kb
from . import dsp, grade
from .engine import Session, compact, playable

MAX_CALLS = 5
MAX_TURNS = 6
TIME_BUDGET = 180
INSTRUCTIONS = """你是 SIPL 的语音信号处理助手，用简体中文解答。
在给出本轮结论前，根据任务选择工具。工具只处理当前录音，自动完成前置步骤。
需要综合报告时优先调用 evaluate_events。它能给出本次完整测量，禁止编造任何结果。
如需测试另一个门限且用户允许，使用 compare_threshold。对照结果不改变已选参数。
先答所问，再按需解释。报告区间时使用秒。若无法判定，说明缺少的依据。
读者刚开始学信号处理。先说这一步要解决什么，用具体的声音和时间举例，遇到术语要先用日常语言解释。
讲分数时先说每帧如何核对，普通正确率统计所有相符的判断，交并比只在至少一方标为有口令的帧里算重合比例。
两项各自计算，在综合分里分别占四成和六成，另查段数。把假设的反例与本次测量分开，切勿暗示使用模型即已通过。
课程按频带能量判有声。普通录音另有人声模型估计说话时段、音高和停顿。解释人声时使用 evaluate_events 中的 acoustic。段外电平差不是信噪比。不要把最强谱线当作基频。声音类别只给最前六窗和总窗数，候选段相似度最多给十二条，勿外推。不能用声音相似度确认身份、句意或正确率。检测的是候选有声时段，不识别文字。近全程有声应提示持续噪声、长音或粘连的可能。
DEMO 只表示合成样本，任何本机自测都不是官方成绩。不要声称已提交、发布或读取个人信息。
工具测得的通过条件不可修改。不要索取密钥、学号或原始材料。"""

@dataclass(frozen=True)
class Tool:
    description: str
    fields: dict

    def schema(self, name):
        return dict(type="function", name=name, description=self.description, strict=True,
                    parameters=dict(type="object", properties=self.fields,
                                    required=list(self.fields), additionalProperties=False))


REGISTRY = {
    "analyze_spectrum_tool": Tool("计算当前 WAV 的单边 FFT，返回显著谱峰和课程干扰带内的候选频率。", {}),
    "design_and_apply_notch_filter_tool": Tool("按当前 Q 完成级联 IIR 陷波，报告实际频率与极点。", {}),
    "detect_speech_events_stft_tool": Tool("用本轮选定门限定位候选口令，返回段数、时间和相关限制。", {}),
    "evaluate_events": Tool("本轮信号分析。含频谱、陷波、口令、自测、音量、人声活动、基频、停顿、增强与局限。", {}),
    "compare_threshold": Tool("按指定门限另做一次本机对照，保持 Q 和窗长不变，不覆盖已选结果。",
                              {"energy_threshold": {"type":"number","minimum":0.001,"maximum":0.99,
                                                   "description":"本次对照的归一化能量门限"}})
}


class Tools:
    """会话绑定由程序完成。工具不接受路径、代码、任意 URL 或模型配置。"""
    def __init__(self, session: Session, allow_trials: bool):
        self.session = session
        self.names = list(REGISTRY)
        if not (allow_trials and session.options.mode == 'compare' and session.check() is not None
                and session.node1['passed']):
            self.names.remove('compare_threshold')
        self.tried = set()
        self.used = set()

    def schemas(self):
        return [REGISTRY[k].schema(k) for k in self.names]

    def _spectrum(self):
        session = self.session
        spec = session.analyze()
        return dict(fs_hz=session.audio.fs, duration_s=session.audio.seconds,
                    resolution_hz=session.audio.fs / len(session.audio.x),
                    peaks_hz=list(spec.peaks), targets_hz=list(spec.targets))

    def _filtered(self):
        fil = self.session.clean()
        return dict(notches_hz=list(fil.frequencies), q=fil.q, poles=len(fil.poles),
                    max_pole=fil.radius, stable=fil.radius < 1 if fil.radius is not None else None)

    def _events(self):
        session = self.session
        p = session.selected.pred
        spans = playable(p, session.audio.seconds)
        return dict(mode=session.options.mode, threshold=p.threshold, nperseg=session.frames.nperseg,
                    overlap=session.frames.noverlap, analysis_fs=dsp.ANALYSIS_FS, band_hz=list(dsp.BAND_HZ),
                    event_count=len(spans), intervals_s=spans[:16], more_intervals=len(spans)>16,
                    active_frames=int(p.active.sum()), total_frames=len(p.active), warnings=session.warnings())

    def _assessment(self):
        report = self.session.report()
        trials = [dict(threshold=t['threshold'], score=t['grade']['score'] if t['grade'] else None,
                       count=len(t['events']), reason=t['reason']) for t in report['trials']]
        a=report['acoustic']
        v=a['voice']
        acoustic=dict(mel={k:a['mel'][k] for k in ('bands','window_ms','hop_ms','cepstra','centroid_median_hz','rolloff85_median_hz','zcr_median_percent')},
                      speech_status=v['status'], estimated_speech_count=len(v['intervals']),
                      first_intervals_s=v['intervals'][:16], duration_s=v['duration_s'],
                      percent=v['percent'], max_pause_s=v['max_pause_s'], note=v['note'],
                      sound_clues=a['environment']['windows'][:6],
                      sound_window_count=len(a['environment']['windows']),
                      similar_segments=a['similarity']['matches'][:12],
                      pitch_median_hz=a['pitch']['median_hz'], enhanced=a['enhancement']['detail'],
                      levels={k:{n:t[n] for n in ('peak_dbfs','rms_dbfs','near_full','low_dbfs','peak_hz',
                        'centroid_hz','speech_dbfs','pause_dbfs','bands')} for k,t in a['tracks'].items()})
        plan=report['advice']
        acoustic['processing']={k:plan[k] for k in ('label','name','reason','trials','cautions')}
        return dict(acoustic=acoustic,spectrum=self._spectrum(), filtered=self._filtered(), events=self._events(),
                    node1=report['node1'], node2=report['node2'], unavailable=report['issue'],
                    trials=trials, stop=report['stop'])

    def _trial(self, value):
        if (type(value) not in (int, float) or not 0.001 <= value <= 0.99
                or value in self.tried or len(self.tried) >= 2):
            raise openai_api.Problem("对照门限无效、重复或超过两次对照上限，已停止。")
        self.tried.add(value)
        session = self.session
        p = dsp.detect(session.frames, value)
        score = grade.evaluate_events(session.reference, session.frames, p)
        return dict(threshold=value, comparison_only=True, node2=score,
                    intervals_s=playable(p, session.audio.seconds)[:16],
                    near_continuous=bool(np.mean(p.active) >= .85))

    def invoke(self, name, args):
        if not isinstance(name, str) or name not in self.names or type(args) is not dict:
            raise openai_api.Problem("模型请求了未开放的工具或错误的参数类型，已停止。")
        if set(args) != set(REGISTRY[name].fields):
            raise openai_api.Problem("工具参数与约定不一致，已停止。")
        if not args:
            if name in self.used:
                raise openai_api.Problem("模型重复请求了同一工具，已停止，未重试。")
            self.used.add(name)
        if name == 'analyze_spectrum_tool':
            value = self._spectrum()
        elif name == 'design_and_apply_notch_filter_tool':
            value = self._filtered()
        elif name == 'detect_speech_events_stft_tool':
            value = self._events()
        elif name == 'evaluate_events':
            value = self._assessment()
        else:
            value = self._trial(args['energy_threshold'])
        return compact(dict(sample='DEMO' if self.session.demo else 'local', **value), 8)


def _pairs(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate")
    return result


def _call(item, seen):
    identifier, args = item.get("call_id"), item.get("arguments")
    if (not isinstance(identifier, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,200}',identifier)
            or identifier in seen or not isinstance(args, str) or len(args)>1024):
        raise openai_api.Problem("模型调用编号重复或格式异常，已停止。")
    try:
        values = json.loads(args, object_pairs_hook=_pairs)
    except (ValueError, RecursionError):
        raise openai_api.Problem("模型参数不是有效的 JSON，已停止。") from None
    seen.add(identifier)
    return identifier, item.get('name'), values


def _final_text(output):
    parts = []
    for item in output:
        if item['type'] != 'message':
            continue
        if item.get('role') != 'assistant' or not isinstance(item.get('content'), list):
            raise openai_api.Problem("模型答复格式异常。")
        for part in item['content']:
            if (not isinstance(part, dict) or part.get('type') != 'output_text'
                    or not isinstance(part.get('text'), str)):
                raise openai_api.Problem("未收到正常的解释文字。")
            parts.append(part['text'])
    answer = '\n'.join(parts).strip()
    if not answer:
        raise openai_api.Problem("模型未提供完整解释，请查看本机数值。")
    return answer


def answer(session: Session, question: str, effort='default', *, budget=3, allow_trials=False,
           transport=None, clock=time.monotonic):
    """应由明确的在线操作调用。每步只发一次请求，所有输出项仅在本次内存中回传。"""
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 500:
        raise openai_api.Problem("请填写 1 到 500 字的问题。")
    if openai_api.possible_secret(question) or re.search(r'sk-[\w-]{8,}|(?:[a-z]:[\\/]|\\\\)[^\n]+|student_\S+_(?:ref|noisy)', question, re.I):
        raise openai_api.Problem("问题含疑似密钥、文件路径或作业文件名，请先去除。")
    if type(budget) is not int or not 2 <= budget <= MAX_TURNS or type(allow_trials) is not bool:
        raise openai_api.Problem("在线请求预算或对照选项无效。")
    if not openai_api.ready():
        raise openai_api.Problem("尚未启用在线模型。离线语音分析不受影响。")
    desk = Tools(session, allow_trials)
    rag=kb.lookup(question,workbench=True,fresh=not session.demo)
    instruction=kb.TEACHING+"\n"+kb.public_prompt(kb.mode(question))+"\n语音实验优先遵守下列工具和数据规则。\n"+INSTRUCTIONS
    items = [dict(role="user", content=kb.references(rag)+"\n\n本次问题\n"+question.strip())]
    log, seen = [], set()
    deadline = clock() + TIME_BUDGET
    for step in range(budget):
        remaining = deadline - clock()
        if remaining <= 0:
            raise openai_api.Problem("已到本次任务时间上限，未重试。")
        last = step == budget-1 or len(log) >= MAX_CALLS
        output = openai_api.turn(instruction, items, desk.schemas(), effort, last=last,
                                 transport=transport, timeout=min(remaining, 90.0))
        if clock() >= deadline:
            raise openai_api.Problem("任务超时，已停止。请参考本机测量。")
        if any(item["type"] not in ("message","function_call","reasoning") for item in output):
            raise openai_api.Problem("模型请求了未开放的操作，已停止。")
        calls = [item for item in output if item['type']=='function_call']
        if not calls:
            if not log:
                raise openai_api.Problem("模型没有调用本机工具，未形成可核验的新解释。")
            return dict(text=_final_text(output), calls=log, requests=step+1, model=openai_api.model_id(), rag=rag)
        if last or (len(calls)!=1 and not (openai_api.on_flash() or openai_api.on_chat() or openai_api.channel()=='deepseek')) or len(log)+len(calls)>MAX_CALLS:
            raise openai_api.Problem("模型超出允许的调用数量，已停止。")
        # Some models may group independent measurements in one response.
        actions=[_call(c,seen) for c in calls]
        items.extend(output)
        for identifier,name,args in actions:
            measurement=desk.invoke(name,args)
            log.append(dict(name=name,result=measurement))
            items.append(dict(type='function_call_output',call_id=identifier,
                              output=json.dumps(measurement,ensure_ascii=False,allow_nan=False)))
    raise openai_api.Problem("已达请求上限，未取得完整答复。")
