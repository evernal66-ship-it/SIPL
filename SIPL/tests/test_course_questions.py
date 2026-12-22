"""课程推荐的离线验收。仅使用内存数据库和模拟模型。"""
import sys, unittest, sqlite3, json, re
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'lesson09'),str(ROOT)]
import course_questions as c
import study_library as lib
from fastapi import HTTPException

class CourseBatch(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE config(name TEXT PRIMARY KEY, value TEXT)')
        self.enterContext(patch.object(c.m,'connect',return_value=self.db))
        self.app=SimpleNamespace(state=SimpleNamespace(voice_status=True,usage=SimpleNamespace(protected=False)))
        self.enterContext(patch.object(c.api,'_settings',('course-mock','test-fixture')))
        s=c.api.status()
        self.request=c.Generate(**{k:s[k] for k in ('channel','model','connection')})
        self.fake=self.enterContext(patch.object(c.api,'complete',side_effect=AssertionError('No external model')))
    def test_allowed_sections_and_rolling_history(self):
        sections=lib.Shelf().rows
        self.assertTrue(all('z'+k in sections and k[0] in '1234578' for k in c.TOPICS))
        c.set_enabled(False)
        previous=[]
        for _ in range(90):
            b=c.batch(self.request,self.app)
            self.assertEqual(b['source'],'local')
            keys=[x['section'] for x in b['items']]
            self.assertEqual(len(set(k[0] for k in keys)),3)
            self.assertFalse(set(previous[-30:])&set(keys))
            previous.extend(keys)
        self.fake.assert_not_called()
        self.assertEqual(len(json.loads(self.db.execute('select value from config where name=?',(c.RECENT,)).fetchone()[0])),30)
    def test_model_sends_only_internal_topics(self):
        def response(prompt,effort,timeout):
            keys=re.findall('「(.*?)」',prompt[-1]['content'])
            return iter([json.dumps(['怎样用具体的例子说明'+key+'的工程意义？' for key in keys],ensure_ascii=False)])
        self.fake.side_effect=response
        self.db.execute("insert into config values('pref','do-not-share-user-text')")
        p=c.batch(self.request,self.app)
        self.assertEqual(p['source'],'model')
        self.assertEqual(len(p['items']),3)
        self.assertNotIn('do-not-share-user-text',str(self.fake.call_args))
        self.fake.assert_called_once()
        self.assertEqual(self.fake.call_args.kwargs['timeout'],15.0)
    def test_wrong_output_or_timeout_stays_local(self):
        for result in [iter(['["天气好吗？","FFT怎么计算？","讲一讲神经网络？"]']),iter(['[]']),TimeoutError()]:
            self.fake.side_effect=[result]
            p=c.batch(self.request,self.app)
            self.assertEqual(p['source'],'fallback')
            self.assertEqual(len(p['items']),3)
            self.assertTrue(all(x['id']=='z'+x['section'] for x in p['items']))
        self.assertEqual(self.fake.call_count,3)
    def test_privacy_changed_connection_or_extra_fields(self):
        self.app.state.usage.protected=True
        self.assertEqual(c.batch(self.request,self.app)['source'],'local')
        with self.assertRaises(HTTPException):
            c.batch(self.request.model_copy(update=dict(model='a-different-model')),self.app)
        with self.assertRaises(ValueError):c.Generate(**self.request.model_dump(),history='private')
        self.fake.assert_not_called()
if __name__=='__main__':unittest.main()
