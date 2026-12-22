"""教学样例，非雨课堂原代码。仅构造两段提示音，模拟时间定位。"""
import numpy as np
from scipy import signal

def make_data():
    # 每秒 8000 个采样点，共 4 秒。两个 400 Hz 短音代表要寻找的事件。
    fs = 8000
    t = np.arange(4*fs) / fs
    on = ((t >= .5) & (t < 1)) | ((t >= 2) & (t < 2.5))
    clean = .45*np.sin(2*np.pi*400*t) * on
    noisy = clean + .22*np.sin(2*np.pi*1200*t)
    # 标签只交给评测，检测函数不接触标准答案。每半秒为一格。
    truth = np.array([0,1,0,0,1,0,0,0], dtype=bool)
    return fs, clean, noisy, truth

def peak_frequency(x, fs):
    # 取实信号的非负频率，去掉直流项。实验中干扰音是最强的谱峰。
    f = np.fft.rfftfreq(len(x), 1/fs)
    mag = abs(np.fft.rfft(x))
    k = 1 + np.argmax(mag[1:])
    return float(f[k])

def reduce_tone(x, fs, hz):
    # 只对已知为稳定窄带干扰的频率挖一个“凹口”。真实语音主峰也可能有用。
    b, a = signal.iirnotch(hz, Q=30, fs=fs)
    radius = float(np.max(np.abs(np.roots(a))))
    if radius >= 1:
        raise ValueError("极点检查未通过，停止滤波")
    # 离线双向滤波。真实时域流式处理要另外考虑因果性与延迟。
    return signal.filtfilt(b, a, x), radius

def snr(clean, estimate):
    # 已知干净参考时才可这样评估。误差中也包含滤波带来的失真。
    error = np.sum((estimate-clean)**2)
    return 10*np.log10(np.sum(clean**2)/max(error,1e-20))

def detect(y, fs):
    # 每 40 ms 看一小段，相邻帧隔 10 ms。Z 的行是频率，列是帧。
    f,t,Z = signal.stft(y, fs=fs, nperseg=320, noverlap=240,
                        boundary=None, padded=False)
    power = (abs(Z[(f >= 350) & (f <= 450)])**2).sum(axis=0)
    active = power > .005
    # 只针对上面的 4 秒 8 kHz 样例，按每半秒中超过一半的帧是否活跃来判断。
    return np.array([active[(t >= i/2) & (t < (i+1)/2)].mean() > .5
                     for i in range(8)])

def tools_for_example():
    fs, clean, noisy, truth = make_data()
    def spectrum():
        return {'strongest_hz': peak_frequency(noisy, fs)}
    def filter_check():
        y, radius = reduce_tone(noisy, fs, peak_frequency(noisy,fs))
        return {'max_pole_radius': round(radius,6),
                'delta_snr_db': round(float(snr(clean,y)-snr(clean,noisy)),2)}
    def events():
        y, _ = reduce_tone(noisy, fs, peak_frequency(noisy,fs))
        predicted = detect(y, fs)
        return {'active_intervals_s': [[i/2,(i+1)/2] for i,v in enumerate(predicted) if v],
                'grid_accuracy': round(float(np.mean(predicted==truth)),3)}
    return {'spectrum':spectrum,'filter_check':filter_check,'events':events}

if __name__=='__main__':
    for name, fn in tools_for_example().items():
        print(name, fn())
