"""按课程第 2 份的公式生成虚构测试样本，用工作台重算两张表。离线，只读。"""
import csv
from hashlib import md5, sha256
from io import BytesIO
import json
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from speech import dsp, grade
from speech.engine import Session, Options

CASES = [f"CHECK-{n:03d}" for n in range(1, 65)]
CUTS = (.001, .005, .01, .02, .03, .04, .06, .08, .10, .12, .15, .18, .24, .30)


def synthetic(case, scale):
    # 与讲义第 2 份第 10～48 行的调用次序一致。只用虚构编号固定随机波形。
    rng = np.random.default_rng(int(md5(case.encode()).hexdigest()[:8], 16))
    t = np.arange(32000) / 8000
    clean = np.zeros(len(t))
    events = []
    for base in (.4, 1.6, 2.8):
        start = np.round(base + rng.uniform(-.15, .15), 2)
        end = np.round(start + np.round(rng.uniform(.35, .55), 2), 2)
        events.append((start, end))
        i = (t >= start) & (t <= end)
        f = rng.uniform(180, 260)
        clean[i] += (.6 * np.sin(2*np.pi*f*t[i]) +
                     .3 * np.sin(2*np.pi*(2*f)*t[i]) +
                     .2 * np.sin(2*np.pi*(3*f)*t[i])) * np.hanning(np.sum(i))
    clean = clean / (np.max(np.abs(clean)) + 1e-8) * .5
    whistle = float(rng.integers(850, 1650))
    noise = (rng.uniform(.25, .35) * np.sin(2*np.pi*50*t) +
             rng.uniform(.35, .45) * np.sin(2*np.pi*whistle*t) +
             scale * rng.standard_normal(len(t)))
    noisy = np.clip(clean + noise, -.98, .98)
    ref = BytesIO()
    np.savez(ref, fs=8000, clean_sig=clean, noisy_sig=noisy, events=np.array(events), f_whistle=whistle)
    wav = dsp.write_wav(dsp.pcm16(noisy), 8000)
    return Session(wav, ref.getvalue(), Options(mode='blind')).plan()


def require(condition, label):
    if not condition:
        raise ValueError('核对不一致，请检查程序版本或表格内容。' + str(label))


def status(flag):
    return '通过' if flag else '未通过'


def table(name, count):
    with (HERE/name).open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.reader(stream))[1:]
    require(len(rows) == count, name)
    return iter(rows)


def check():
    numeric = table("课程数值核对.csv", 910)
    noise = table("噪声对照.csv", 512)
    for scale in (.04, .08):
        passed = [0] * 4
        for case in (["DEMO"] + CASES if scale == .04 else CASES):
            s = synthetic(case, scale)
            require(not s.issue and s.node1 and s.reference, (case, scale))
            def near(x, y):
                return abs(float(x) - float(y)) < 1e-10
            if scale == .04:
                wave = sha256(dsp.write_wav(s.filtered.pcm, 8000)).hexdigest()
                for cut in CUTS:
                    r = next(numeric)
                    p = dsp.detect(s.frames, cut)
                    g = grade.evaluate_events(s.reference, s.frames, p)
                    require(r[0] == case and float(r[1]) == cut and int(r[2]) == g["count"]
                        and near(r[3], g["iou"]) and near(r[4], g["accuracy"]) and near(r[5], g["score"])
                        and r[6] == status(g["passed"]) and float(r[7]) == s.filtered.whistle
                        and near(r[8], s.node1["delta_snr"]) and near(r[9], s.filtered.radius)
                        and r[10] == status(s.node1["passed"]) and json.loads(r[11]) == p.events.tolist()
                        and r[12] == sha256(p.active.astype("u1").tobytes()).hexdigest()
                        and r[13] == s.audio.digest and r[14] == wave, (case, cut))
            if case == 'DEMO':
                continue
            for k, cut in enumerate((.18, .02, .005, s.selected.pred.threshold)):
                r = next(noise)
                p = dsp.detect(s.frames, cut)
                g = grade.evaluate_events(s.reference, s.frames, p)
                require(r[0] == case and float(r[1]) == scale and r[2] == ('盲测估计' if k == 3 else '固定门限')
                    and float(r[3]) == cut and int(r[4]) == g["count"] and int(r[5]) == g["false_positive"]
                    and near(r[6], g["score"]) and r[7] == status(g["passed"])
                    and near(r[8], s.node1["delta_snr"]) and r[9] == status(s.node1["passed"]), (case, scale, k))
                passed[k] += int(g["passed"])
        print(f'噪声系数 {scale}　定位自测通过数（0.18、0.02、0.005、盲测估计）', *passed)
    print('已逐项核对 910 组课程数值和 512 行噪声对照记录。全部一致。')


if __name__ == "__main__":
    check()
