"""每个结果包自带本批次记录。核验时不解压、不执行包内文件，按本机输入重算。"""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
from html import escape
import json
import re
import zipfile
import zlib

import numpy as np

from . import dsp, grade
from .engine import Options, Session
from .view import b64, stage_plots, summary

MAX_BUNDLE = 64 * 1024 * 1024


def digest(data):
    return sha256(data).hexdigest()


def encode_json(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n').encode()


def _npz(**values):
    # 固定归档时间戳。跨批次使用不同 run_id，同一环境可逐字节复算。
    output = BytesIO()
    with zipfile.ZipFile(output, "w") as z:
        for name, value in values.items():
            array = BytesIO()
            np.lib.format.write_array(array, np.asanyarray(value), allow_pickle=False)
            z.writestr(zipfile.ZipInfo(name + '.npy'), array.getvalue())
    return output.getvalue()


def _prediction(s, i):
    p = s.trials[i].pred
    return _npz(t_frames=s.frames.time, active_mask=p.active, detected_events=p.events,
                nperseg=s.frames.nperseg, noverlap=s.frames.noverlap, threshold=p.threshold,
                band_energy=s.frames.energy, analysis_fs=dsp.ANALYSIS_FS,
                input_sha256=s.audio.digest, run_id=s.run_id, attempt=i+1)


def _teaching(info):
    b = info['node2']
    if b is None:
        step = ('<p>本轮缺少可核对的同源基准，只报告检测结果。'
                '无法确认正确和错误各有多少帧，因此没有计算两项自测分数。</p>')
    else:
        yes, right = b['intersection'], b['correct']
        union, total = b['union'], b['total']
        divisor = str(union) if union else "0.00000001"
        step = f"""<p>标准区间内共有 {b['actual']} 帧。电脑把 {b['predicted']} 帧标为有口令。
双方都答“有”的是 {yes} 帧，双方都答“没有”的是 {right-yes} 帧。
漏掉 {b['false_negative']} 帧，多报 {b['false_positive']} 帧。</p>
<ol><li>交并比只看至少一方答“有”的地方。重合 {yes} 帧，合起来 {union} 帧，交并比约 {b['iou']:.2f}%。</li>
<li>普通正确率连空隙也计算。({yes} ＋ {right-yes}) ÷ {total} ≈ {b['accuracy']:.2f}%。</li>
<li>综合分约为 0.6 × ({yes} ÷ {divisor}) ＋ 0.4 × ({right} ÷ {total}) ≈ <b>{b['score']:.2f}%</b>。
计算交并比时分母加 0.00000001，最终判定使用未舍入值。</li>
<li>最后还要对段数。实际保留 {b['count']} 段，参考 {b['expected_count']} 段。定位自测<b>{'通过' if b['passed'] else '未通过'}</b>。</li></ol>
<p>在 frames.csv 中，reference 是标准答案。分别对 both_yes、either_yes、same 三列求和，可以核对 {yes}、{union}、{right} 这三个计数。</p>"""
    return f"""<h3>这一轮如何计分</h3>
<p>第 {info['selected']+1} 次尝试被选中，实际门限 {info['threshold']:g}。
电脑看了 {info['frame_count']} 帧，每一帧都回答“有口令”或“没有”。起止时间会去掉短段并保留两位小数，反推可能漏掉端点和短暂误报。评分使用本次整理前的原答卷。</p>
{step}
<h3>怎么读同一批次的文件</h3>
<p>filtered.wav 可直接播放。stage2_result.npz 保存高精度去噪波形和滤波器参数。
stage3_result.npz 保存本次定位的中心时刻 t_frames、原始判断 active_mask、整理后的时段 detected_events 以及设置。
两份 NPZ 与本报告共用上方的批次号。原始录音和参考文件保存在结果包之外，复核时需要相同的输入。</p>
<p>可用表格软件打开 frames.csv。编号从 0 开始，t_sec 是秒数，band_energy 是归一化能量。
active_1 等列记录每一次尝试，selected 是选中的一份。1 代表有口令，0 代表没有。</p>"""


def _report(info, pics, audio):
    legend = "横轴为时间，纵轴从下到上是 0–2 000 Hz。颜色从蓝绿到淡黄代表幅度从 −80 到 −10 dB。"
    sections = []
    for name,pic in zip(("输入语谱图", "处理后语谱图"), pics):
        sections.append(f'<h3>{name}</h3><figure><span>2 kHz<br>1 kHz<br>0 Hz</span>'
                        f'<img alt="{name}" src="data:image/png;base64,{b64(pic)}"></figure>'
                        f'<div><span>0 s</span><span>{info["seconds"]:.3f} s</span></div>')
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';media-src data:;img-src data:;style-src 'unsafe-inline'">
<title>SIPL · 语音分析报告</title>
<style>body{{max-width:880px;padding:24px;margin:auto;color:#173f36;font:15px/1.8 'Microsoft YaHei UI',sans-serif}}
h1{{font-size:26px}}h3{{font-size:16px;margin:24px 0 5px}}pre{{font:inherit;white-space:pre-wrap;overflow-wrap:anywhere;background:#f1f6f2;padding:20px;border-radius:14px}}
figure{{margin:0;display:grid;grid-template-columns:45px 1fr;align-items:center}}figure span{{line-height:64px;font-size:12px}}
img{{height:180px;width:100%;border-radius:5px}}div{{margin-left:45px;display:flex;justify-content:space-between;font:13px/1.7 monospace}}
audio{{width:100%}}p{{color:#456259}}@media print{{audio{{display:none}}figure{{break-inside:avoid}}}}</style>
<h1>语音分析报告</h1><pre>{escape(summary(info))}</pre>
{_teaching(info)}
<h3>处理后的音频</h3><audio controls preload="none" src="data:audio/wav;base64,{b64(audio)}"></audio>
{''.join(sections)}<p>{legend} 频率与语谱图仅供观察，判分依据为保存的浮点数组与逐帧预测。</p>
<p>节点一要求 ΔSNR ≥ 8 dB，极点至少四个且模全小于 1。节点二要求 0.6 × IoU + 0.4 × 帧一致率 ≥ 80%，并且段数相同。</p>
</html>""".encode()


def html_report(session, info=None, sound=None, enhanced=None):
    from . import reporting, voice_plots
    if info is None:
        info=session.report()
    audio=session.audio
    if sound is None:
        sound=dsp.write_wav(session.filtered.pcm,audio.fs)
    if enhanced is None and session.acoustics.enhanced is not None:
        enhanced=dsp.write_wav(session.acoustics.enhanced,audio.fs)
    return reporting.document(session,info,voice_plots.render(session,baseline=info['schema']==2),sound,enhanced,_teaching(info))


def artifacts(session: Session, *, legacy=False, baseline=False):
    info = session.report(legacy=legacy,baseline=baseline)
    fil, frm = session.filtered, session.frames
    sound = dsp.write_wav(fil.pcm,session.audio.fs)
    stage2 = _npz(filtered_sig=fil.y, poles=fil.poles, zeros=fil.zeros,
                  detected_f_whistle=fil.whistle if fil.whistle is not None else np.empty(0),
                  Q=fil.q, freqs=np.asarray(fil.frequencies), fs=session.audio.fs,
                  run_id=session.run_id, input_sha256=session.audio.digest)
    records = {'report.json':encode_json(info), 'summary.txt':summary(info).encode('utf-8-sig'),
               'filtered.wav':sound, 'stage2_result.npz':stage2}
    truth = grade.reference_mask(session.reference,frm) if session.reference else None
    extra = ',reference,both_yes,either_yes,same' if truth is not None else ''
    data = ['frame,t_sec,band_energy,'+','.join(f'active_{i+1}' for i in range(len(session.trials)))+',selected'+extra]
    chosen=session.selected.pred.active
    for j,t in enumerate(frm.time):
        row = [str(j), format(t,'.10g'), format(frm.energy[j],'.17g')]
        row.extend(str(tr.pred.active[j]) for tr in session.trials)
        row.append(str(chosen[j]))
        if truth is not None:
            real,detected=bool(truth[j]),bool(chosen[j])
            row.extend(str(int(v)) for v in (real,real and detected,real or detected,real==detected))
        data.append(','.join(row))
    records['frames.csv'] = ('\r\n'.join(data)+'\r\n').encode('ascii')
    for idx in range(len(session.trials)):
        name = 'stage3_result.npz' if idx == session.best else f'attempts/{idx+1:02d}_stage3_result.npz'
        records[name] = _prediction(session,idx)
    if legacy:
        records['report.html'] = _report(info,stage_plots(session),sound)
    else:
        from . import reporting, voice_plots, acoustics
        records.update(reporting.tables(session))
        if session.acoustics.enhanced is not None:
            records['enhanced.wav']=dsp.write_wav(session.acoustics.enhanced,session.audio.fs)
        if session.acoustics.info['segments']:
            records['speech_clips.wav']=acoustics.voice_wav(session)
        if not baseline:
            records['recommended.wav']=dsp.write_wav(session.advice.pcm,session.audio.fs)
            if session.advice.alternative is not None and info['advice']['selected']!='adaptive':
                records['adaptive.wav']=dsp.write_wav(session.advice.alternative,session.audio.fs)
            records['processing.csv']=reporting.processing(info['advice'])
        records.update({'figures/'+name+'.png':data for name,data in voice_plots.render(session,baseline=baseline).items()})
        records['report.html'] = html_report(session,info,sound,records.get('enhanced.wav'))
    records['manifest.json'] = encode_json(dict(schema=info['schema'], run_id=session.run_id,
                                                files={name:digest(value) for name,value in records.items()}))
    return records


def make_bundle(session: Session) -> bytes:
    stream = BytesIO()
    with zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=2) as z:
        for name,value in artifacts(session).items():
            z.writestr(name,value)
    return stream.getvalue()


def _verify(raw: bytes, wav: bytes, ref: bytes | None):
    if len(raw) > MAX_BUNDLE:
        raise dsp.DataError("结果包过大。")
    with zipfile.ZipFile(BytesIO(raw)) as z:
        files=z.infolist()
        if (not 8 <= len(files) <= 36 or len(set(z.namelist())) != len(files)
                or sum(item.file_size for item in files)>MAX_BUNDLE
                or any(m.compress_type not in (0,8) or m.flag_bits & 1 for m in files)
                or z.getinfo('manifest.json').file_size>8192
                or z.getinfo('report.json').file_size>512*1024):
            raise dsp.DataError("结果包结构异常，无法判定。")
        manifest=json.loads(z.read('manifest.json'))
        original=json.loads(z.read('report.json'))
        uid=manifest['run_id']
        if not re.fullmatch(r'[0-9a-f]{32}',uid) or original['run_id']!=uid or manifest['schema'] not in (1,2,3) or original['schema']!=manifest['schema']:
            raise dsp.DataError("批次编号或归档版本不匹配。")
        if original['input_sha256']!=digest(wav):
            raise dsp.DataError("本轮 WAV 与结果包来源不同。")
        if original['ref_sha256'] and (not ref or original['ref_sha256']!=digest(ref)):
            raise dsp.DataError("请选回生成本次结果时的同一份参考文件。")
        session=Session(wav,ref,Options(**original['options']))
        session.run_id=uid
        legacy=manifest['schema']==1
        baseline=manifest['schema']==2
        expected=artifacts(session,legacy=legacy,baseline=baseline)
        if set(z.namelist())!=set(expected):
            raise dsp.DataError("结果包包含缺失或额外的文件。")
        for name,value in expected.items():
            if name != 'manifest.json' and manifest['files'].get(name)!=digest(z.read(name)):
                raise dsp.DataError(f"{name} 与清单不符，可能误用了其他批次。")
            if value!=z.read(name):
                raise dsp.DataError(f"{name} 与本次重算不符，请检查输入、参数和运行时版本。")
    return session.report(legacy=legacy,baseline=baseline)


def verify_bundle(raw: bytes, wav: bytes, ref: bytes | None):
    """检查误混批次及复现性。在相同发行版上使用。文件摘要不提供身份认证。"""
    try:
        return _verify(raw,wav,ref)
    except dsp.DataError:
        raise
    except (zipfile.BadZipFile, KeyError, IndexError, OSError, ValueError, TypeError, RuntimeError,
            AttributeError, OverflowError, EOFError, zlib.error, RecursionError) as exc:
        raise dsp.DataError("无法读取本次结果包。请使用本版本由工作台导出的完整 ZIP。") from exc
