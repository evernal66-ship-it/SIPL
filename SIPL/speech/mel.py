"""原声短时梅尔滤组、倒谱与频谱重心。与评分、声学模型内部特征独立。"""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np
from scipy import signal,fft

COUNT=40
FLOOR=-100.
@dataclass(frozen=True)
class Features:
    meta:dict
    time:np.ndarray
    filters:np.ndarray
    coefficients:np.ndarray
    centers:np.ndarray
    rolloff:np.ndarray
    crossings:np.ndarray
    rms:np.ndarray

def analyze(x,rate):
    x=np.asarray(x,dtype=np.float64)
    # 每一帧的中心在整数样点处。输入边界以零补齐，不额外生成超过录音长度的帧。
    L=max(2,2*round(rate*.0125))
    hop=round(rate*.010)
    nfft=1<<(2*L-1).bit_length()
    pos=np.arange(0,len(x),hop,dtype=np.int64)
    t=pos/rate
    f=np.fft.rfftfreq(nfft,1/rate)
    edge=700*np.expm1(np.linspace(0,np.log1p(rate/1400),COUNT+2))
    left,mid,right=edge[:-2,None],edge[1:-1,None],edge[2:,None]
    w=np.maximum(0,np.minimum((f-left)/(mid-left),(right-f)/(right-mid)))
    frames=np.lib.stride_tricks.sliding_window_view(np.pad(x,(L//2,L//2)),L)[pos]
    # 过零率的分母仅计算录音中真实存在的相邻点，首尾补零不参与。
    before=np.maximum(0,pos-L//2)
    stop=np.minimum(len(x),pos+L//2)
    integral=np.r_[0,np.cumsum(x*x)]
    rms=np.sqrt(np.maximum(0,integral[stop]-integral[before])/(stop-before))
    cross=np.r_[0,np.cumsum(np.diff(np.signbit(x)),dtype=np.int64)]
    zcr=100*(cross[stop-1]-cross[before])/(stop-before-1)
    win=signal.windows.hann(L,sym=False)
    div=nfft*(win@win)
    mel=np.zeros((COUNT,len(t)))
    centers=np.full(len(t),np.nan)
    rolloff=centers.copy()
    for start in range(0,len(t),192):
        sl=slice(start,min(start+192,len(t)))
        chunk=frames[sl]
        real=stop[sl]-before[sl]
        chunk=chunk-np.sum(chunk,axis=1,keepdims=True)/real[:,None]
        for k in np.flatnonzero(real<L):
            p=start+k
            if pos[p]<L//2:chunk[k,:L//2-pos[p]]=0
            if pos[p]+L//2>len(x):chunk[k,L//2+len(x)-pos[p]:]=0
        power=np.square(abs(fft.rfft(chunk*win,n=nfft,axis=-1)))/div
        power[:,1:-1]*=2
        for i,band in enumerate(w):
            idx=np.flatnonzero(band)
            mel[i,sl]=np.sum(power[:,idx]*band[idx],axis=1)
        whole=power.sum(axis=1)
        valid=whole>1e-10
        centers[sl][valid]=(np.sum(power[valid]*f,axis=1)/whole[valid])
        rolloff[sl][valid]=f[(np.cumsum(power[valid],axis=1)>=.85*whole[valid,None]).argmax(axis=1)]
    logs=10*np.log10(np.maximum(mel,10**(FLOOR/10)))
    coeff=fft.dct(logs,type=2,norm='ortho',axis=0)[:13]
    ok=np.isfinite(centers)
    # C0 也保留，绘图只看 C1–C12，减少整体响度的干扰。
    median=lambda v:float(np.median(v[ok])) if ok.any() else None
    active=int(np.sum(ok))
    meta=dict(bands=COUNT,fs_hz=rate,window=L,hop=hop,n_fft=nfft,frames=len(t),
        window_ms=1000*L/rate,hop_ms=1000*hop/rate,cepstra=13,usable=active,edge_hz=edge.tolist(),
        centroid_median_hz=median(centers),rolloff85_median_hz=median(rolloff),zcr_median_percent=median(zcr),
        source='原始录音 · 双声道按均值',note='帧中心从第 0 秒起，不超过最后一个样点。去帧均值，周期 Hann 窗，单边功率除以 FFT 点数与窗平方和的乘积。40 个三角梅尔滤组不做面积归一化。功率用 10 倍常用对数，最低 −100 dB。再对 40 个数作正交归一的二型离散余弦变换，取 C0–C12。单帧功率不超过 10⁻¹⁰ 时不计算重心、滚降频率和相关统计。')
    return Features(meta,t,logs,coeff,centers,rolloff,zcr,rms)

def describe(info):
    part=info['mel']
    text=(f"按原声每 {part['hop_ms']:.3g} 毫秒取一帧，窗长 {part['window_ms']:.3g} 毫秒，共 {part['frames']} 帧。"
          "将每帧功率谱汇总成 40 个梅尔频带，低频分得更细。取对数后再做余弦变换，保留 13 个系数（MFCC）。")
    if part['usable']:
        text+=(f"\n有 {part['usable']} 帧的功率足以计算频谱统计。对每一帧，从低频向上累计到总功率 85%，"
            f"首次达到的频率叫 85% 滚降频率。这些帧的滚降频率中位数是 {part['rolloff85_median_hz']:.1f} Hz，"
            f"频谱重心中位数为 {part['centroid_median_hz']:.1f} Hz。")
    else:text+='\n所有帧的去均值加窗功率都过低，不推测滚降频率或重心。'
    return text+'\n它们帮助观察音色随时间的变化，不能仅凭这些数值确定语音内容、说话人或正确率。'

def draw(session):
    from PIL import Image
    from .voice_plots import Sheet,core,TOP,LOWER,LEFT,AXIS,INK,MUTED,TEAL,_palette,_ypos
    s=session.acoustics.mel
    meta=s.meta
    sec=session.audio.seconds
    sheet=Sheet(session,'梅尔频谱与倒谱系数',
        f"原始录音    /    窗长 {meta['window_ms']:.3g} ms    /    每 {meta['hop_ms']:.3g} ms 一帧    /    峰值为 1 的 40 个三角滤波器    /    低频部分划分更细")
    right=1610
    pal=_palette()
    pos=np.minimum(len(s.time)-1,np.rint(np.linspace(0,sec,right-LEFT+1)/s.meta['hop_ms']*1000).astype(int))
    for bounds,raw,n,label,unit in [(TOP,s.filters,40,'梅尔频带编号 1–40  ·  越亮表示频带功率越高','功率 dB'),(LOWER,s.coefficients[1:],12,'倒谱系数 C1–C12  ·  中间的白色表示系数接近零','系数值')]:
        l,u=(FLOOR,0) if n==40 else (-90.,90.)
        if n==40:
            colors=pal
        else:
            colors=np.stack([np.interp(np.arange(256),[0,127.5,255],v) for v in [(24,249,177),(87,249,69),(143,243,26)]],axis=1).astype(np.uint8)
        levels=np.rint(np.clip((raw[::-1,pos]-l)/(u-l),0,1)*255).astype(np.uint8)
        heat=Image.fromarray(colors[levels]).resize((right-LEFT+1,bounds[1]-bounds[0]+1),Image.Resampling.NEAREST)
        sheet.image.paste(heat,(LEFT,bounds[0]))
        sheet.title(bounds[0]-30,label,TEAL)
        # 轴上整数放在相应频带和系数的中心。
        box=(LEFT,bounds[0],right,bounds[1])
        sheet.axes(box,sec,[.5,n+.5],'s',opaque=True)
        sheet.draw.rectangle((40,bounds[0]-17,LEFT-1,bounds[1]+14),'white')
        for tick in ([1,10,20,30,40] if n==40 else [1,3,6,9,12]):
            y=round(_ypos(box,tick,.5,n+.5))
            sheet.text(LEFT-16,y,str(tick),22,MUTED,anchor='rm')
        bar=(1700,bounds[0],1740,bounds[1])
        sheet.text(1748,bounds[0]-30,unit,23,INK,True,'mm')
        sheet.image.paste(Image.fromarray(colors[::-1,None]).resize((41,bounds[1]-bounds[0]+1),Image.Resampling.NEAREST),bar[:2])
        for level in ([-100,-75,-50,-25,0] if n==40 else [-90,-45,0,45,90]):
            y=round(_ypos(bar,level,l,u))
            sheet.text(1754,y,str(level),22,MUTED)
    return sheet.save('横轴为时间（秒）。颜色按右侧范围显示，超出范围取端点色。图像取最近帧，完整数值和 C0 见 mel.csv。')

