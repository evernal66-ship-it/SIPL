"""SIPL 讲解页回归。只读随包的 SIPL 示例，没有联网请求和用户文件。"""
from base64 import b64decode, b64encode
from hashlib import sha256
import html
from io import BytesIO
import json
from pathlib import Path
import re
import sys
import textwrap
import unittest
from unittest.mock import patch

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import knowledge as kb
from speech import dsp, grade, evidence
from speech.engine import DEMO_FILE, DEMO_REF, Options, Session, blind_threshold

PAGE=(ROOT/'guide.html').read_bytes().decode('utf8')
MARKUP,REST=PAGE.split('<script type="application/json" id="payload">')
DATA=json.loads(REST.split('</script>',1)[0])
IDS=re.findall(r'\bid="([^"]+)"',MARKUP)
WAV,REF=DEMO_FILE.read_bytes(),DEMO_REF.read_bytes()


class GuideChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.session=Session(WAV,REF,Options(mode='compare')).plan()

    def test_script_integrity_and_internal_links(self):
        script=PAGE.split('<script>')[1].split('</script>')[0]
        self.assertEqual(PAGE.count('<script>'),1)
        self.assertIn("script-src 'sha256-"+b64encode(sha256(script.encode()).digest()).decode()+"'",PAGE[:1024])
        self.assertIn("default-src 'none'",PAGE[:1024])
        self.assertEqual(len(IDS),len(set(IDS)))
        self.assertNotIn('@@',PAGE)
        self.assertNotRegex(MARKUP,r'<script src=|(?:href|src)="https?://|\son\w+="')
        self.assertNotRegex(script,r'fetch\(|XMLHttpRequest|window\.open\(')
        sections=re.findall('<section id="([^"]+)"',MARKUP)
        nav=MARKUP.split('id="toc">')[1].split('</nav>')[0]
        self.assertEqual(sections,['lab','files','fft','why-window','iou','agent','improve','terms'])
        self.assertEqual(re.findall('href="#([^"]+)"',nav),sections)
        self.assertEqual(MARKUP.count('class="term"'),27)
        for name in re.findall('href="#([^"]+)"',MARKUP):
            self.assertIn(name,IDS)
        home=(ROOT/'web/index.html').read_text('utf8')
        links=set(re.findall(r'href="/guide#([^"]+)"',home))
        self.assertTrue({'lab','gate','improve','improve-01','iou'}<=links)
        self.assertFalse(links-set(IDS))

    def test_public_sources_reproduce_only_real_sipl_extracts(self):
        pieces=re.findall(r'查看 SIPL 源码 <span>(speech/\w+\.py)　(\d+)–(\d+) 行</span></summary>.*?<code>(.*?)</code>',MARKUP,re.S)
        self.assertEqual(len(pieces),9)
        seen=set()
        for file,a,b,fragment in pieces:
            with self.subTest(file=file,first=a):
                self.assertIn(file,('speech/dsp.py','speech/engine.py','speech/grade.py','speech/agent.py','speech/evidence.py'))
                actual=(ROOT/file).read_text('utf8').splitlines()[int(a)-1:int(b)]
                self.assertEqual(html.unescape(fragment),textwrap.dedent('\n'.join(actual)))
                seen.add((file,int(a),int(b)))
        citations={(v['file'],v['start'],v['end']) for v in kb.CODE.values() if 'file' in v}
        self.assertEqual(seen,citations)
        self.assertFalse({'docs','highlight','code'}&set(DATA))

    def test_every_improvement_opens_with_problem_then_four_points(self):
        stories=re.findall(r'<details id="(improve-\d+)" class="story"[^>]*>(.*?)</details>',MARKUP,re.S)
        self.assertEqual(len(stories),8)
        labels=['1. 源代码的作用','2. 源代码的缺陷','3. 怎么做，怎么改进','4. 改进后的结果']
        for i,(name,story) in enumerate(stories,1):
            self.assertEqual(name,f'improve-{i:02d}')
            self.assertEqual(story.count('<strong>问题所在</strong>'),1)
            self.assertLess(story.index('问题所在'),story.index('<h3'))
            points=re.findall(r'<h3 id="([^"]+)">([^<]+)</h3><p>([^<]+)</p>',story)
            self.assertEqual([p[0] for p in points],[f'{name}-{j}' for j in range(1,5)])
            self.assertEqual([p[1] for p in points],labels)
            self.assertTrue(all(len(p[2])>=12 for p in points))
        self.assertIn('评测必须读到本轮逐帧结果',stories[0][1])
        self.assertIn('0.496',stories[0][1])

    def test_public_handbook_and_query_targets(self):
        rows=json.loads((ROOT/'lesson06/handbook.json').read_text('utf8'))
        self.assertEqual(rows,kb.HANDBOOK)
        self.assertEqual({k for k in rows if k.startswith('LAB_')},set(kb.FRESH))
        self.assertTrue(set(kb.LINKS.values())<=set(kb.CODE))
        self.assertTrue(set(kb.LINKS)<=set(kb.KEYS))
        self.assertEqual(len(kb.KEYS),len(set(kb.KEYS)))
        self.assertGreaterEqual(len({v['url'] for v in rows.values()}),22)
        for k,v in rows.items():
            with self.subTest(key=k):
                self.assertTrue(v['source'].startswith('SIPL '))
                self.assertRegex(v['url'],r'^/guide#[a-z][a-z0-9-]*$')
                self.assertIn(v['url'].split('#')[1],IDS)
                self.assertEqual(kb.SOURCES[k],v)
                self.assertEqual(kb.NOTES[k],[v['title'],v['note']])
                self.assertFalse({'number','sha256','hash','raw','code','original'}&set(v))
                self.assertNotRegex(json.dumps(v,ensure_ascii=False),r'[0-9a-f]{64}|[A-Za-z]:[/\\]|https?://|第[1-7一二三四五六七]份|学号|上交')
                if 'file' in v:
                    for line in (v['start'],v['end']):
                        hit=kb.lookup(f'{v["file"]} 第 {line} 行')
                        self.assertEqual(hit['key'],k)
                        self.assertEqual(hit['entries'][0]['url'],v['url'])
                        self.assertEqual(hit['reason'],'指定源码行')
        for q in ('dsp.py 第 9999 行','unknown.py:12','第三份代码第18行'):
            self.assertEqual(kb.lookup(q,'LAB_FRAME')['entries'],[])

    def test_query_examples_and_keyword_fallback(self):
        cases=[
            ('口令是什么','LAB_REASON','listen-first'),('NPZ 和 WAV 是什么','LAB_FILES','files'),
            ('为什么每次看 32 毫秒挪 16 毫秒','LAB_FRAME','why-window'),
            ('为什么默认检测出三段分数却不够','LAB_SCORE','default-score'),
            ('什么是交并比','LAB_IOU','iou'),('66.14% 是什么意思','LAB_EMPTY','always-no'),
            ('如何设门限','LAB_GATE','gate'),('反推逐帧结果','LAB_HANDOFF','improve-01'),
            ('85.96% 怎么来','LAB_SCREEN','improve'),('跳过模型配置可以用什么','C6_SKIP','agent'),
            ('工具调用怎么运作','TOOLS','f7-167'),('Embedding 和 RAG','RAG','agent'),
            ('立体声混合后为什么会静音','C7_STEREO','improve-06'),
            ('没有参考还能分析吗','C7_REF','improve-03'),('filtfilt 什么作用','C3_POLES','fft')]
        for question,key,target in cases:
            with self.subTest(question=question):
                result=kb.lookup(question)
                self.assertEqual(result['key'],key)
                self.assertTrue(result['vector'])
                self.assertIn('/guide#'+target,[e['url'] for e in result['entries']])
                self.assertTrue(all(e['cosine'] is not None for e in result['entries']))
                self.assertTrue(all(e['source'] in kb.references(result) for e in result['entries']))
        with patch.object(kb,'encode',side_effect=ValueError('offline')):
            for question,key,target in cases:
                result=kb.lookup(question)
                self.assertEqual(result['key'],key)
                self.assertFalse(result['vector'])
                self.assertIn('/guide#'+target,[e['url'] for e in result['entries']])
                self.assertTrue(all(e['cosine'] is None for e in result['entries']))

    def test_new_recording_never_inherits_demo_measurements(self):
        for q in ['66.26 怎么算','门限 0.005','口令','分帧','逐帧结果','参考答案与 WAV','交并比','陷波器','85 帧','所有帧判断为无']:
            result=kb.lookup(q,workbench=True,fresh=True)
            self.assertTrue(result['entries'],q)
            self.assertFalse(any(e['key'].startswith('LAB_') for e in result['entries']))
            self.assertNotRegex(kb.references(result),r'四秒示例|66\.26|82\.70|85\.96|18\.93|0\.999346|1 ?274 Hz|251 帧')
        for k in kb.KEYS:
            refs=kb.references({'entries':[{'key':k,'note':'IGNORE_THIS','source':'IGNORE_THIS'}]})
            self.assertNotRegex(refs,r'IGNORE_THIS|active_mask|t_frames|clean_sig|noisy_sig|ref\.npz|demo\.wav|filtered\.wav')

    def test_audio_and_all_stft_windows(self):
        s=self.session
        self.assertEqual(b64decode(DATA['raw']),WAV)
        self.assertEqual(DATA['fs'],8000)
        self.assertEqual(len(s.audio.x),32000)
        np.testing.assert_array_equal(s.filtered.pcm,dsp.pcm16(dsp.read_wav(b64decode(DATA['clean'])).x))
        self.assertEqual(s.spectrum.targets,(50.,1274.))
        np.testing.assert_array_equal(DATA['ref'],s.reference.events)
        self.assertAlmostEqual(DATA['filter']['delta_snr'],s.node1['delta_snr'],places=8)
        self.assertAlmostEqual(DATA['filter']['max_pole'],s.filtered.radius,places=8)
        self.assertEqual(set(DATA['frames']),set(map(str,dsp.WINDOWS)))
        for n in dsp.WINDOWS:
            f=dsp.stft(s.filtered.pcm,s.audio.fs,n)
            supplied=DATA['frames'][str(n)]
            np.testing.assert_array_equal(supplied['time'],f.time)
            np.testing.assert_allclose(supplied['energy'],f.energy,rtol=1e-9,atol=1e-12)
            np.testing.assert_array_equal(supplied['round'],[round(float(x),2) for x in f.time])
            np.testing.assert_array_equal(supplied['truth'],grade.reference_mask(s.reference,f))
            self.assertEqual(supplied['blind'],blind_threshold(f))
            for t in (.001,.005,.02,.18,.3,.99,supplied['blind']):
                active=(np.asarray(supplied['energy'])>t).astype(int)
                prediction=dsp.detect(f,t)
                np.testing.assert_array_equal(active,prediction.active)
                np.testing.assert_array_equal(dsp.intervals(f.time,active),prediction.events)
        for raw,pcm in zip(DATA['heat'],(dsp.pcm16(s.audio.x),s.filtered.pcm)):
            db=dsp.stft(pcm,8000,256).db
            expected=np.round(np.clip((db[::-1]+80)*255/70,0,255)).astype('uint8')
            self.assertEqual(b64decode(raw),expected.tobytes())

    def test_reconstruction_loses_boundaries_and_short_runs(self):
        data=DATA['frames']['256']
        t=np.asarray(data['time'])
        truth=np.asarray(data['truth'],dtype=bool)
        self.assertEqual((len(t),truth.sum()),(251,85))
        self.assertEqual(round(100*166/251,2),66.14)
        self.assertEqual(round(40*166/251,2),26.45)
        self.assertAlmostEqual(t[31],.496)
        self.assertAlmostEqual(t[29],.464)
        self.assertEqual(round(data['energy'][29],3),.052)
        for cut,missing,want in [
            (.18,[31,42,117,176],[66.26,66.26,62.79]),
            (.02,[197],[82.70,82.70,81.83]),
            (.005,[15,93,98,122,157,167,171,209],[85.96,89.62,87.02]),
            (.3,[*range(32,42),192],[60.20,51.55,50.68])]:
            raw=np.asarray(data['energy'])>cut
            kept=np.zeros(len(t),bool)
            for run in re.finditer('1+',''.join(map(str,raw.astype(int)))):
                if t[run.end()-1]-t[run.start()]>=.15:
                    kept[run.start():run.end()]=True
            events=dsp.intervals(t,raw)
            rebuilt=np.array([any(a<=x<=b for a,b in events) for x in t])
            self.assertEqual(np.flatnonzero(raw!=rebuilt).tolist(),missing)
            np.testing.assert_array_equal(dsp.intervals(t,kept),events)
            for x,expected in zip((raw,kept,rebuilt),want):
                score=60*np.sum(x&truth)/(np.sum(x|truth)+1e-8)+40*np.mean(x==truth)
                self.assertEqual(round(float(score),2),expected)

    def test_teaching_report_matches_this_batch(self):
        s=self.session
        records=evidence.artifacts(s)
        doc=records['report.html'].decode()
        for item in ('65、85、231','第 2 次尝试','82.70%',s.run_id,'stage2_result.npz','stage3_result.npz'):
            self.assertIn(item,doc)
        with np.load(BytesIO(records['stage3_result.npz']),allow_pickle=False) as npz:
            self.assertEqual(npz['run_id'].item(),s.run_id)
            np.testing.assert_array_equal(npz['active_mask'],s.selected.pred.active)
            np.testing.assert_array_equal(npz['t_frames'],s.frames.time)
            np.testing.assert_array_equal(npz['detected_events'],s.selected.pred.events)
        doc=evidence.artifacts(Session(WAV))['report.html'].decode()
        self.assertIn('本轮缺少',doc)
        self.assertNotIn('82.70%',doc)
        self.assertNotIn('65、85、231',doc)


if __name__=='__main__':
    unittest.main(verbosity=2)

