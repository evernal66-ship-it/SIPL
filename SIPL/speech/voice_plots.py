"""同步展示实际输入的声学特征、人声活动和语音处理。PNG 均是当前测量重绘。"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw
from scipy import signal

from . import mel
from . import figures as core
from .figures import (_Sheet, _number, _xpos, _ypos, _palette, _heatmap, _dash,
                      TOP, LOWER, SIZE, LEFT, RIGHT, MUTED, INK, TEAL, BLUE, RED, GRID, AXIS, PURPLE)
from .acoustics import display_db

TITLES = {
    'waveform': ('波形对照','沿横轴找时间，再看振幅的正负和大小。上下两图的纵轴相同，能直接比较原始录音与课程输出。'),
    'spectrum': ('频谱图','越高的尖峰越突出。上图涵盖原采样率可观察的全部频率。下图放大 0–2 000 Hz，按老师源码的规则检查窄带干扰。'),
    'spectrogram': ('课程语谱图','横轴是时间，纵轴是频率。对照同一位置的亮度，判断持续干扰有没有减弱。为复现课程，此图只查看 0–2 000 Hz。'),
    'energy': ('逐帧能量','每一帧代表一小段录音。曲线超过门限的帧先记为 1，随后去掉短段。评分看原始逐帧判断。'),
    'response': ('滤波器','看哪些频率被压低。没有匹配峰时，课程部分保留输入，此时没有陷波器极点。'),
    'quality': ('电平与频带','看响度起伏和不同频段在总能量中各占多少。dBFS 越接近 0，数码电平越高。频带占比是相对值。'),
    'voice': ('人声与音高','上面估计哪些时段像说话，下面是有规律振动时测出的音高。没有可靠周期的地方留空。'),
    'enhancement': ('增强前后频谱','用同一尺度比较课程输出与人声增强。若低频下降且语音频带仍有细节，可继续试听字头、气声和停顿。'),
    'choice': ('处理前后对照','上图看原声与推荐音轨每 20 毫秒的电平。下图把两条波形逐点相减，观察哪些时刻变了。差值也可能包含有用的声音。'),
    'mel': ('梅尔谱与倒谱','上图每一行代表一个梅尔频带，较亮表示这段时间该带的功率较高。下图是把每帧的对数功率谱压缩后的 12 个系数，行号代表系数编号。不同颜色表示正负和大小。'),
    'fullband': ('全频语谱图','两路都使用输入采样率。先看高频细节，再看背景底色的变化。全图共用一条色标。'),
}

def available(s, *, baseline=False):
    a=s.acoustics
    keys=list(TITLES)[:6]
    if a.probabilities.size:
        keys.append('voice')
    if a.enhanced is not None:
        keys.append('enhancement')
    keys.extend(['fullband','mel'])
    if not baseline:
        keys.append('choice')
    return keys


def catalogue(s, *, baseline=False):
    return [dict(id=k,title=TITLES[k][0],caption=TITLES[k][1]) for k in available(s,baseline=baseline)]


class Sheet(_Sheet):
    def __init__(self,s,title,detail):
        self.image=Image.new('RGB',SIZE,'white')
        self.draw=ImageDraw.Draw(self.image)
        self.fonts={}
        self.paths=[core._font_path(False),core._font_path(True)]
        self.draw.rectangle((75,38,85,64),TEAL)
        self.text(103,50,'SIPL    /    语音与录音分析',25,TEAL,True)
        self.text(1846,50,f"{s.audio.seconds:.3f} s     /     {s.audio.fs:,} Hz     /     批次  {s.run_id[:12]}",25,MUTED,anchor='rm')
        self.text(72,115,title,50,INK,True)
        self.text(75,171,detail,26,MUTED)
        self.draw.line((75,199,1845,199),GRID,2)

    def curve(self,box,t,v,stop,lo,hi,color,width=4):
        x=_xpos(box,t,stop)
        y=_ypos(box,np.clip(v,lo,hi),lo,hi)
        points=np.rint(np.column_stack((x,y))).astype(int).ravel().tolist()
        if len(points)>2:
            self.draw.line(points,color,width,joint='curve')


def _output(s):
    a=s.acoustics
    if a.enhanced is not None:
        return a.enhanced,'enhanced','人声增强'
    return s.filtered.pcm,'filtered','课程陷波后' if s.filtered.frequencies else '课程直通'


def quality(s):
    a=s.acoustics
    _,chosen,name=_output(s)
    original,final=a.info['tracks']['original'],a.info['tracks'][chosen]
    sheet=Sheet(s,'录音电平与频带能量分布',
        f"20 ms 窗独立测量    /    原声峰值  {display_db(original['peak_dbfs'])}    /    原声均方根  {display_db(original['rms_dbfs'])}    /    接近满幅  {original['near_full']} 点")
    box=(LEFT,TOP[0],RIGHT,TOP[1])
    sheet.title(228,'短时平均电平（dBFS）')
    sheet.legend(228,[(BLUE,'原始录音'),(TEAL,name)])
    sheet.axes(box,s.audio.seconds,[-100,-80,-60,-40,-20,0],'s')
    sheet.curve(box,a.times,a.levels['original'],s.audio.seconds,-100,0,BLUE,6)
    sheet.curve(box,a.times,a.levels[chosen],s.audio.seconds,-100,0,TEAL,3)
    sheet.title(602,'各频带占总能量的比例（%）',note='不含直流分量    /    频带左闭右开，末段包含最高频点')
    bottom=874
    box=(LEFT,656,RIGHT,bottom)
    n=len(original['bands'])
    sheet.axes(box,n,[0,25,50,75,100],'Hz',xticks=[])
    for i,row in enumerate(original['bands']):
        x=round(_xpos(box,i+.5,n))
        sheet.text(x,907,f"{row['lo']:g}–{row['hi']:g}",24,INK,True,'mm')
        for j,(data,color) in enumerate(((original,BLUE),(final,TEAL))):
            p=data['bands'][i]['percent']
            val='无信号' if p is None else f'{p:.1f}%'
            center=x+(-63 if j==0 else 63)
            y=round(_ypos(box,p or 0,0,100))
            if y<bottom:
                sheet.draw.rectangle((center-45,y,center+45,bottom-1),color)
            sheet.text(center,y-20,val,23,color,True,'mm')
    return sheet.save('上图低于 −100 dBFS 的部分贴底。下图每种颜色分别合计约 100%，某频段占比上升也可能源于其他频段变弱。')


def voice(s):
    a=s.acoustics
    v,p=a.info['voice'],a.info['pitch']
    secs=s.audio.seconds
    sheet=Sheet(s,'人声活动与基频变化',
                f"Silero VAD    /    每 32 ms 判断一次    /    估计 {len(v['intervals'])} 段    /    共 {v['duration_s']:.3f} 秒    /    占录音时长 {v['percent']:.1f}%")
    box=(LEFT,TOP[0],RIGHT,TOP[1])
    sheet.title(228,'人声检测分值（0–1）',note='青色底纹为合并短停顿、剔除短段并留出两侧边缘后的人声候选段')
    for i,(a1,b1) in enumerate(v['intervals']):
        x1,x2=np.rint(_xpos(box,[a1,b1],secs)).astype(int)
        sheet.draw.rectangle((x1,box[1],x2,box[3]),'#dcf2eb')
    sheet.axes(box,secs,[0,.25,.5,.75,1],'s')
    for value,label,color in ((v['start'],'开始',RED),(v['end'],'结束',PURPLE)):
        y=round(_ypos(box,value,0,1))
        _dash(sheet.draw,LEFT,RIGHT,y,color)
        sheet.text(1771,y,label,23,color,True)
    t=np.minimum(np.arange(a.probabilities.size+1)*v['step_s'],secs)
    sheet.curve(box,np.repeat(t,2)[1:-1],np.repeat(a.probabilities,2),secs,0,1,TEAL)
    box=(LEFT,LOWER[0],RIGHT,LOWER[1])
    f0=p['median_hz']
    note=(f"基频中位数  {f0:.1f} Hz    /    10% 到 90% 分位  {p['p10_hz']:.1f}–{p['p90_hz']:.1f} Hz"
          if f0 is not None else '缺少可统计的稳定周期')
    sheet.title(602,'基频 F0（Hz）   ·   '+('人声增强后' if a.enhanced is not None else '课程输出'),note=note)
    sheet.axes(box,secs,[0,100,200,300,400,500],'s')
    if np.isfinite(a.pitch_hz).any():
        for ts,f in zip(a.pitch_time,a.pitch_hz):
            if np.isfinite(f):
                x,y=round(_xpos(box,ts,secs)),round(_ypos(box,f,0,500))
                sheet.draw.ellipse((x-4,y-4,x+4,y+4),fill=BLUE)
    else:
        sheet.draw.rectangle((561,723,1359,792),'white')
        sheet.text(960,756,'未检出可连续估计音高的人声，保留空白。',29,MUTED,True,'mm')
    return sheet.save('分值达到 0.50 时开始，低于 0.35 时结束。基频表示每秒的振动次数，清辅音和停顿处可能没有可测的音高。')


def enhancement(s):
    fs=s.audio.fs
    a=s.acoustics
    tracks=a.info['tracks']
    before=s.filtered.pcm.astype(float)/32768
    after=a.enhanced.astype(float)/32768
    sheet=Sheet(s,'人声增强前后的频谱',
          '先保留课程处理结果，再单独增强人声    /    两图均用 20 × log10(|FFT| / N) 表示幅度    /    下限 −110 dB')
    limits=[-110,-90,-70,-50,-30,-10,0]
    sheet.title(228,f'全频段  0–{fs/2:g} Hz（dB）')
    sheet.legend(228,[(BLUE,'增强前 · 课程输出'),(TEAL,'人声增强后')])
    sheet.title(602,'低频细节  0–500 Hz（dB）',note=a.info['enhancement']['method'])
    for arr,color,thickness in [(before,BLUE,5),(after,TEAL,2)]:
        mag=np.abs(np.fft.rfft(arr))/len(arr)
        for bounds,end in [(TOP,fs/2),(LOWER,500)]:
            box=(LEFT,bounds[0],RIGHT,bounds[1])
            if color==BLUE:
                sheet.axes(box,end,limits,'Hz')
            hz,amp=core._peak_trace(s.spectrum.hz,mag,end,RIGHT-LEFT)
            sheet.curve(box,hz,core._db(amp,-110),end,-110,0,color,thickness)
    bg=[tracks[k]['pause_dbfs'] for k in ('filtered','enhanced')]
    if all(b is not None for b in bg):
        return sheet.save(f'相同人声段外的平均电平从 {bg[0]:.1f} 到 {bg[1]:.1f} dBFS。电平变化不能代替信噪比，仍需复听轻声和尾音。')
    return sheet.save('两条曲线均保留各绘图列内的最高峰。未找到足够的可比较背景，请结合时频图和试听判断。')


def fullband(s):
    sec,fs=s.audio.seconds,s.audio.fs
    pcm,_,name=_output(s)
    n=2*round(.016*fs)
    sheet=Sheet(s,'全频语谱图对照',
                f"按输入采样率计算    /    Hann 窗 {n} 点    /    帧移 {n*500/fs:.3g} ms    /    横轴为时间（秒），纵轴为频率（Hz）")
    pal=_palette()
    right=1614
    for x,track,bounds,color in [(s.audio.x,'原始录音',TOP,BLUE),(pcm/32768.,name,LOWER,TEAL)]:
        _,t,z=signal.stft(x.astype(np.float32),fs,nperseg=n,noverlap=n//2,window='hann')
        db=core._db(np.abs(z),-90)
        # 频率过密时，按屏幕每一行取幅度最高的频点，以保留细窄谱线。
        rows=bounds[1]-bounds[0]+1
        if len(db)>rows:
            idx=np.r_[0,np.ceil((np.arange(1,rows)-.5)*(len(db)-1)/(rows-1)).astype(int)]
            db=np.maximum.reduceat(db,idx,axis=0)
        heat=_heatmap(db,sec,float(t[1]),right-LEFT+1,rows)
        heat.putpalette(pal.tobytes())
        sheet.image.paste(heat.convert('RGB'),(LEFT,bounds[0]))
        sheet.title(bounds[0]-30,track,color)
        sheet.axes((LEFT,bounds[0],right,bounds[1]),sec,np.linspace(0,fs/2,5),'s',opaque=True)
    sheet.text(1746,228,'幅度（dB）',24,INK,True,'mm')
    bar=(1704,TOP[0],1746,LOWER[1])
    sheet.image.paste(Image.fromarray(pal[::-1,None]).resize((42,bar[3]-bar[1]+1), Image.Resampling.NEAREST),bar[:2])
    for d in range(0,-91,-15):
        y=round(_ypos(bar,d,-90,0))
        sheet.draw.line((bar[2],y,bar[2]+7,y),AXIS,2)
        sheet.text(bar[2]+17,y,_number(d),23,MUTED)
    return sheet.save('短时频谱幅度取 20 × log10，低于 −90 dB 以最深色表示。频点或帧数多于像素时，保留对应范围内的最大幅度。')


def choice(s):
    from . import dsp
    from .acoustics import _grid, _level
    fs,secs=s.audio.fs,s.audio.seconds
    d=s.advice.info
    orig=dsp.pcm16(s.audio.x).astype(float)/32768
    final=s.advice.pcm.astype(float)/32768
    edges=_grid(len(orig),fs)
    times=(edges[1:]+edges[:-1])/(2*fs)
    def levels(x):
        return np.maximum(-100,20*np.log10(np.maximum(_level(x,edges),1e-5)))
    sheet=Sheet(s,'推荐方案与原声的差别',
                f"推荐 {d['name']}    /    {d['label']}    /    同一采样率、同一时间轴    /    比较实际试听的 WAV 音轨")
    sheet.title(228,'短时平均电平（dBFS）')
    sheet.legend(228,[(BLUE,'原声'),(TEAL,'推荐音轨')])
    top=(LEFT,TOP[0],RIGHT,TOP[1])
    low=(LEFT,LOWER[0],RIGHT,LOWER[1])
    for box in (top,low):
        sheet.axes(box,secs,[-100,-80,-60,-40,-20,0],'s')
    sheet.curve(top,times,levels(orig),secs,-100,0,BLUE,8)
    sheet.curve(top,times,levels(final),secs,-100,0,TEAL,3)
    note='两条音轨相同，差值为零。' if np.array_equal(final,orig) else '线条越高，对这段声音的改动越大。'
    sheet.title(602,'差值信号的电平（dBFS）',note=note)
    sheet.curve(low,times,levels(orig-final),secs,-100,0,PURPLE,4)
    return sheet.save('每 20 毫秒测一次。低于 −100 dBFS 的部分贴底。差值可能包含语音细节，不能把它直接当噪声。')


def render(s, *, baseline=False):
    """批次内只画一次。全部来源冻结后再换入缓存，不保留中间状态。"""
    with s.render_lock:
        if s.pictures is None:
            pics=core.render(s)
            for key,fn in [('quality',quality),('voice',voice),('enhancement',enhancement),('fullband',fullband),('mel',mel.draw)]:
                if key in available(s):
                    pics[key]=fn(s)
            s.pictures=pics
        if baseline:
            return {k:v for k,v in s.pictures.items() if k!='choice'}
        if 'choice' not in s.pictures:
            s.pictures={**s.pictures,'choice':choice(s)}
        return s.pictures
