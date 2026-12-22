"""隔离课堂数据库。覆盖作答、撤销、重做、反馈白名单以及配置隔离。"""
import json
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import Mock, patch
import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'lesson09')]
import learning
import local_learning as local
from lesson09 import real_exam


class AdaptiveReview(unittest.TestCase):
    url = '/api/local-learning'

    def setUp(self):
        uri = f"file:review-{uuid.uuid4().hex}?mode=memory&cache=shared"

        def connect():
            db = sqlite3.connect(uri, uri=True, timeout=10)
            db.row_factory = sqlite3.Row
            return db

        self.keeper = connect()
        self.addCleanup(self.keeper.close)
        self.enterContext(patch.object(learning, 'DB', Mock()))
        self.enterContext(patch.object(learning, 'connect', connect))
        learning.init()
        self.app = FastAPI()
        local.mount(self.app, ROOT)
        local.mount(self.app, ROOT)
        self.assertEqual(2, sum(r.path == self.url for r in self.app.routes))
        self.client = self.enterContext(TestClient(self.app, headers={'X-Classroom': '1'}))
        self.sources, self.bank = real_exam.bank()
        self.pick = next(q for q in self.bank.values()
                         if q['options'] and q['section'].startswith('7.')
                         and self.sources[q['src']]['group'] == 'original')
        self.write = next(q for q in self.bank.values() if not q['options'])

    def perform(self, q, op, **data):
        k = q['id']
        n = real_exam.records().get(k, {}).get('version', 0)
        return real_exam.perform(real_exam.Work(id=k, action=op, version=n, **data))

    def state(self, include=False):
        res = self.client.get(self.url + ('?include_ids=true' if include else ''))
        self.assertEqual(res.status_code, 200)
        return res.json()

    def event(self, **item):
        res = self.client.post(self.url, json=item)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json(), {'ok': True})

    def test_new_user_and_inactive_records(self):
        row = self.state()
        self.assertEqual([1, 2, 3, 4, 5, 7, 8], [c['chapter'] for c in row['chapters']])
        self.assertEqual((0, 0), (row['attempted'], row['review']))
        picks = row['recommendations']
        self.assertEqual(len(set(r['section'] for r in picks)), 3)
        self.assertTrue(all(r['chapter'] == 1 and r['status'] == 'new' and
                            r['group'] == 'original' for r in picks))
        self.perform(self.pick, 'hint')
        self.perform(self.write, 'show')
        self.assertNotIn('items', self.state(True)['feedback'])
        self.assertEqual(0, self.state()['attempted'])

    def test_wrong_answer_new_variant_and_verified_correction(self):
        q = self.pick
        self.perform(q, 'answer', choice='A' if q['key'] != 'A' else 'B')
        row = self.state()
        a, b, _ = row['recommendations']
        self.assertEqual(a['id'], q['id'])
        self.assertEqual('wrong', a['status'])
        self.assertEqual(b['section'], a['section'])
        self.assertNotEqual(a['id'], b['id'])
        self.assertEqual(b['title'].split(' · ')[0], a['title'].split(' · ')[0])
        self.assertEqual(b['status'], 'new')
        self.assertEqual(row['feedback']['practice'],
                         dict(attempted=1, review=1, wrong=1, independent=0, self_checked=0))
        self.perform(q, 'answer', choice=q['key'])
        self.assertEqual(self.state()['review'], 1)
        self.perform(q, 'probe', choice=q['probe'][2])
        done = self.state(True)
        self.assertEqual(done['review'], 0)
        self.assertTrue(all(item['chapter'] == 7 for item in done['recommendations']))
        self.assertNotIn('items', done['feedback'])
        self.assertNotIn(q['id'], json.dumps(done['feedback']))
        self.assertEqual(done['feedback']['practice']['independent'], 0)
        self.perform(q, 'undo')
        self.assertEqual(self.state()['recommendations'][0]['status'], 'wrong')

    def test_starter_draw_varies_without_inventing_attempts(self):
        with patch.object(local.random, 'sample', side_effect=lambda pool,n: pool[:n]):
            with patch.object(local.random, 'choice', side_effect=lambda pool: pool[0]):
                first = self.state()['recommendations']
            with patch.object(local.random, 'choice', side_effect=lambda pool: pool[-1]):
                second = self.state()['recommendations']
        self.assertEqual(len({q['id'] for q in first + second}), 6)
        self.assertEqual(len({q['section'] for q in first + second}), 3)
        self.assertEqual(self.state()['attempted'], 0)

    def test_exam_errors_are_reviewed_locally_without_feedback_ids(self):
        q = self.bank['u01']
        self.perform(q, 'answer', choice='A')
        row = self.state()
        first = row['recommendations'][0]
        self.assertEqual((first['id'], first['group'], first['status']), ('u01', 'exam', 'wrong'))
        self.assertEqual((row['attempted'], row['review']), (1, 1))
        self.assertNotIn('u01', json.dumps(row['feedback']))
        self.perform(q, 'answer', choice=q['key'])
        self.perform(q, 'probe', choice=q['probe'][2])
        self.assertEqual(self.state()['review'], 0)

    def test_review_prioritizes_repeated_difficulty_over_recency(self):
        pool = [q for q in self.bank.values()
                if q['options'] and self.sources[q['src']]['group'] == 'original']
        for ch in (7, 7, 1):
            q = next(q for q in pool if q['section'].startswith(str(ch)+'.'))
            pool.remove(q)
            self.perform(q, 'answer', choice='B' if q['key'] == 'A' else 'A')
        self.assertEqual(self.state()['recommendations'][0]['chapter'], 7)

    def test_guess_and_stale_probe(self):
        q = self.pick
        self.perform(q, 'answer', choice=q['key'], guess=True)
        self.assertEqual(self.state()['review'], 1)
        self.perform(q, 'probe', choice='A' if q['probe'][2] == 'B' else 'B')
        self.assertEqual(self.state()['feedback']['practice']['wrong'], 1)
        self.perform(q, 'probe_retry')
        observed = self.state(True)['feedback']
        self.assertEqual(observed['practice']['wrong'], 0)
        self.assertNotIn('items', observed)
        self.perform(q, 'probe', choice=q['probe'][2])
        self.assertEqual(self.state()['review'], 0)

    def test_submit_self_check_and_whitelist(self):
        q = self.write
        marker = 'do-not-export-personal-answer'
        self.perform(q, 'answer', text=marker)
        self.keeper.execute("insert into config values('pref',?)", (marker,))
        self.keeper.execute("insert into config values(?,?)", (local.PREFIX + 'extra', marker))
        self.keeper.execute("insert into problem_state values(?,?,NULL)", ('obsolete', marker))
        self.keeper.commit()
        pending = self.state()
        self.assertEqual(pending['review'], 1)
        self.perform(q, 'assess', step=1)
        result = self.state(True)
        self.assertNotIn(marker, json.dumps(result))
        feedback = result['feedback']
        self.assertEqual({'schema', 'features', 'ratings', 'practice'}, set(feedback))
        self.assertNotIn(q['id'], json.dumps(feedback))
        self.assertEqual(feedback['practice']['wrong'], 0)
        self.assertEqual(feedback['practice']['self_checked'], 1)
        self.assertEqual(set(feedback['features']), set(local.FEATURES))
        self.assertEqual(set(feedback['ratings']), set(local.RATINGS))
        self.assertEqual(set(feedback['practice']), {'attempted', 'review', 'wrong', 'independent', 'self_checked'})
        self.assertEqual(feedback, self.state()['feedback'])
        for suffix in ('?include_ids=1', '?include_ids=true', '?include_ids=true&items=yes'):
            self.assertEqual(feedback, self.client.get(self.url + suffix).json()['feedback'])
        self.perform(q, 'assess', step=0)
        p = self.state()['feedback']['practice']
        self.assertEqual((p['independent'], p['review'], p['self_checked']), (0, 0, 1))

    def test_accepted_events_and_reset_do_not_affect_progress(self):
        self.perform(self.pick, 'answer', choice=self.pick['key'])
        self.keeper.execute("insert into config values('pref','说明偏好')")
        self.keeper.commit()
        for feature in local.FEATURES:
            self.event(action='visit', feature=feature)
        for rating in ['helpful', 'helpful', 'unclear']:
            self.event(action='rate', rating=rating)
        current = self.state()['feedback']
        self.assertEqual(current['features'], {k: 1 for k in local.FEATURES})
        self.assertEqual(current['ratings'], dict(helpful=2, unclear=1))
        self.event(action='clear', confirm=True)
        cleared = self.state()['feedback']
        self.assertEqual(sum(cleared['ratings'].values()) + sum(cleared['features'].values()), 0)
        self.assertEqual(cleared['practice'], current['practice'])
        self.assertEqual(cleared['practice']['independent'], 1)
        self.assertEqual(learning.pref(self.keeper), '说明偏好')

    def test_unknown_or_oversized_payloads_never_echo_or_persist(self):
        marker = 'private-user-content'
        self.event(action='visit', feature='audio')
        for obj in [dict(action='rate', rating='wrong'), dict(action=marker), [],
                    dict(action='visit', feature=marker), dict(action='rate', rating='teacher'),
                    dict(action='rate', rating='helpful', prompt=marker),
                    dict(action='visit', feature=marker * 50), dict(action='visit', feature=['audio']),
                    dict(action='clear'), dict(action='clear', confirm=1)]:
            res = self.client.post(self.url, json=obj)
            self.assertEqual(res.status_code, 400)
            self.assertNotIn(marker, res.text)
        res = self.client.post(self.url, headers={'X-Classroom':'0'}, json={'action':'clear','confirm':True})
        self.assertEqual(res.status_code, 403)
        self.assertNotIn(marker, ' '.join(self.keeper.iterdump()))
        self.assertEqual(self.state()['feedback']['features']['audio'], 1)

    def test_optional_usage_hook_sees_only_validated_names_and_cannot_break_counts(self):
        usage = self.app.state.usage = Mock()
        self.event(action='visit', feature='practice')
        usage.increment.assert_called_once_with('practice')
        usage.increment.reset_mock()
        self.event(action='rate', rating='helpful')
        usage.increment.assert_called_once_with('helpful')
        usage.increment.reset_mock()
        self.state(True)
        self.event(action='clear', confirm=True)
        rejected = self.client.post(self.url, json=dict(action='visit', feature='audio', prompt='ignored'))
        self.assertEqual(400, rejected.status_code)
        with patch.object(local, '_count_event', side_effect=ValueError):
            failed = self.client.post(self.url, json=dict(action='rate', rating='unclear'))
            self.assertEqual(400, failed.status_code)
        usage.increment.assert_not_called()
        usage.increment.side_effect = RuntimeError('optional stats unavailable')
        self.event(action='rate', rating='unclear')
        usage.increment.assert_called_once_with('unclear')
        self.assertEqual(self.state()['feedback']['ratings']['unclear'], 1)
        self.app.state.usage = None
        self.event(action='visit', feature='audio')
        self.assertEqual(self.state()['feedback']['features']['audio'], 1)

    def test_full_bank_fallback_without_item_export(self):
        sample = dict(tries=1, status='right', guessed=False, probe='', probe_retry=False, revisit=False)
        complete = {q: sample.copy() for q in reversed(self.bank)}
        with patch.object(real_exam, 'records', return_value=complete):
            result = local.snapshot()
        self.assertEqual(len(self.bank), result['attempted'])
        self.assertNotIn('items', result['feedback'])
        self.assertLess(len(json.dumps(result['feedback'])), 512)
        self.assertEqual(len(set(p['id'] for p in result['recommendations'])), 3)


if __name__ == '__main__':
    unittest.main()
