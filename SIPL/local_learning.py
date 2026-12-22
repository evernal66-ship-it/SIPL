"""本机复习建议与汇总统计。评价和功能计数只向可选统计组件交付枚举名。"""
from collections import Counter
from pathlib import Path
import random
import re

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool
import learning
from lesson09 import real_exam


FEATURES = ('audio', 'teacher', 'guide', 'practice', 'library')
RATINGS = ('helpful', 'unclear')
COUNTERS = FEATURES + RATINGS
PREFIX = 'local-learning-v1/'
RESULTS = frozenset(('right', 'wrong', 'guided', 'guess', 'fix', 'pending', 'matched', 'missed'))
PROBES = frozenset(('right', 'wrong', 'guess', 'fix'))
GROUPS = frozenset(('original', 'homework', 'book', 'exam'))
MAX_COUNT = 2_147_483_647


def _counts():
    # 仅查询功能与评价计数，绝不枚举教学偏好、对话、原回答或样本库。
    with learning.connect() as db:
        rows = db.execute('select name, value from config where name like ?', (PREFIX + '%',))
        return {name[len(PREFIX):]: min(int(value), MAX_COUNT) for name, value in rows
                if name.startswith(PREFIX) and name[len(PREFIX):] in COUNTERS
                and isinstance(value, str) and re.fullmatch('[0-9]{1,10}', value)}


def _count_event(event):
    """只接受固定枚举。清零只操作本功能的键，保留课堂进度。"""
    if type(event) is not dict:
        raise ValueError
    if event.get('action') == 'visit' and set(event) == {'action', 'feature'} and event['feature'] in FEATURES:
        key = event['feature']
    elif event.get('action') == 'rate' and set(event) == {'action', 'rating'} and event['rating'] in RATINGS:
        key = event['rating']
    elif (event.get('action') == 'clear' and set(event) == {'action', 'confirm'}
          and event['confirm'] is True):
        key = None
    else:
        raise ValueError
    with learning.connect() as db:
        if key is None:
            db.executemany("update config set value='0' where name=?", [(PREFIX + k,) for k in COUNTERS])
        else:
            db.execute("""insert into config(name,value) values(?, '1')
                          on conflict(name) do update set value=min(?, max(0,cast(value as integer))+1)""",
                       (PREFIX + key, MAX_COUNT))


def _chapter(q):
    return int(q['section'].split('.')[0])


def _family(q):
    return re.sub(r' · [0-9]{2}$', '', q['title'])


def _review_reason(row):
    # 优先订正已知错误。自核、猜测和看过提示都不等于独立做对。
    if row['status'] == 'wrong':
        return 4, '订正原题', '上次选错了。先重新列式，再核对选项。'
    if row['probe'] == 'wrong':
        return 4, '重做变式', '上次变式选错了。回到原题，检查条件变在哪里。'
    if row['status'] == 'missed':
        return 3, '复核步骤', '上次自核发现差异，从标记的那一步重新计算。'
    if row['status'] == 'pending':
        return 2, '完成自核', '已提交思路，尚未逐步核对答案。'
    if row['status'] == 'guess' or row['probe'] == 'guess' or row['guessed']:
        return 1, '验证思路', '曾标记为猜测，试着解释依据并完成变式。'
    return 1, '独立再练', '上次参考过提示或订正，试试独立完成变式。'


def snapshot():
    """原题与其配套变式计为一个作答单元。推荐依据随练习撤销、订正和复核同步更新。"""
    sources, bank = real_exam.bank()
    questions = {k: q for k, q in bank.items() if sources[q['src']]['group'] in GROUPS}
    history = real_exam.records()
    submitted = {}
    chapters = {ch: dict(chapter=ch, attempted=0, review=0, wrong=0, independent=0)
                for ch in sorted(real_exam.CHAPTERS)}
    sections = Counter()
    for k, row in history.items():
        if k not in questions:
            continue
        # 重新作答会使上一次的变式失效，不能把旧变式计为这一次的对错。
        probe = row['probe'] if not row['probe_retry'] and row['probe'] in PROBES else ''
        if not row['tries'] and not probe:
            continue
        status = row['status'] if row['status'] in RESULTS else 'view'
        submitted[k] = dict(id=k, status=status, probe=probe, review=bool(row['revisit']))
        ch = chapters[_chapter(questions[k])]
        ch['attempted'] += 1
        ch['review'] += int(row['revisit'])
        ch['wrong'] += int(status == 'wrong' or probe == 'wrong')
        ch['independent'] += int(status == 'right')
        sections[questions[k]['section']] += 1

    # 排序只使用学习证据。先处理已知错题，再看章内待复习比例。
    # 分母加 2，使只做过一道题的章节不至于一直压过多次出错的章节。
    def priority(k):
        row = submitted[k]
        severity = _review_reason({**row, 'guessed': history[k]['guessed']})[0]
        ch = chapters[_chapter(questions[k])]
        return severity, ch['review'] / (ch['attempted'] + 2)

    pending = sorted((k for k in submitted if submitted[k]['review']), key=priority, reverse=True)
    picks = []
    used = set()

    def suggest(k, label, reason):
        if not k or k in used or len(picks) >= 3:
            return
        q = questions[k]
        record = history.get(k, {})
        picks.append(dict(id=k, title=q['title'], group=sources[q['src']]['group'],
                          chapter=_chapter(q), section=q['section'], sectionName=q['sectionName'],
                          label=label, reason=reason, tries=record.get('tries', 0),
                          status=record.get('status', 'new')))
        used.add(k)

    def correction(k):
        _, label, reason = _review_reason({**submitted[k], 'guessed': history[k]['guessed']})
        suggest(k, label, reason)

    if pending:
        first = pending[0]
        correction(first)
        section = questions[first]['section']
        # 同节的新题用于检查能否迁移。优先未看过解法、可自动判分的同类题。
        same = [k for k, q in questions.items() if q['section'] == section and k not in history]
        if same:
            original = questions[first]
            other = min(same, key=lambda k: (_family(questions[k]) != _family(original),
                                             questions[k]['kind'] != original['kind'],
                                             not questions[k]['options']))
            if _family(questions[other]) == _family(original):
                suggest(other, '同类变式', f'第 {section} 节有待复习的题。换一组数值，独立重算一次。')
            else:
                suggest(other, '同节新题', f'第 {section} 节有待复习的题，换一道题验证思路。')
        for k in pending[1:]:
            correction(k)
            if len(picks) == 3:
                break

    # 无作答记录时在第一章的不同小节中抽题，避开已查看的解法。
    if not submitted:
        starters = {}
        for k, q in questions.items():
            if k not in history and _chapter(q) == 1 and sources[q['src']]['group'] == 'original':
                starters.setdefault(q['section'], []).append(k)
        for section in random.sample(list(starters), min(3, len(starters))):
            suggest(random.choice(starters[section]), '入门练习', '还没有作答记录，从基础概念开始。')

    # 已有进度时优先接续最近一章，并在三个位置分散知识点。
    preferred = _chapter(questions[next(iter(submitted))]) if submitted else 1
    for _ in range(3 - len(picks)):
        occupied = {p['section'] for p in picks}
        def rank(k):
            q = questions[k]
            ch = _chapter(q)
            return (k in history, ch != preferred, q['section'] in occupied,
                    sections[q['section']], ch, sources[q['src']]['group'] != 'original',
                    int(q['section'].split('.')[1]), not q['options'])
        fresh = (k for k in questions if k not in submitted and k not in used)
        k = min(fresh, key=rank, default=None)
        if k is None:
            break
        if k in history:
            suggest(k, '尝试作答', '这道题曾经打开过，还没有提交答案。')
        elif not submitted:
            suggest(k, '入门练习', '还没有作答记录，从基础概念开始。')
        elif _chapter(questions[k]) == preferred:
            suggest(k, '接着练习', f'继续第 {preferred} 章，练习一道还没做过的题。')
        else:
            suggest(k, '拓展练习', '换个章节，试试一道还没看过的题。')
    if len(picks) < 3:
        for k in reversed(submitted):
            suggest(k, '回顾旧题', '重新独立做一道较早练过的题，检查是否仍能记住步骤。')
            if len(picks) == 3:
                break

    counts = _counts()
    practice = {name: sum(ch[name] for ch in chapters.values())
                for name in ('attempted', 'review', 'wrong', 'independent')}
    practice['self_checked'] = sum(r['status'] in ('matched', 'missed') for r in submitted.values())
    feedback = dict(schema='sipl-feedback-v1',
                    features={k: counts.get(k, 0) for k in FEATURES},
                    ratings={k: counts.get(k, 0) for k in RATINGS}, practice=practice)
    return dict(attempted=practice['attempted'], review=practice['review'],
                recommendations=picks, chapters=list(chapters.values()), feedback=feedback)


def mount(app, data_dir: Path):
    """使用 launch.create_app 已指定的课堂数据库，不在安装目录另写文件。"""
    if getattr(app.state, 'local_learning_mounted', False):
        return

    @app.get('/api/local-learning')
    def recommendations():
        return snapshot()

    @app.post('/api/local-learning')
    async def record_event(request: Request):
        if request.headers.get('x-classroom') != '1':
            raise HTTPException(403, '请在 SIPL 中操作。')
        try:
            n = request.headers.get('content-length', '')
            if (request.headers.get('content-type', '').split(';')[0].strip() != 'application/json'
                    or not n.isdecimal() or len(n) > 3 or not 1 <= int(n) <= 256):
                raise ValueError
            event = await request.json()
            await run_in_threadpool(_count_event, event)
        except (ValueError, TypeError, RecursionError):
            # 不回显不合规数据，更不会把任意字符串当作键或反馈文本存进本机。
            raise HTTPException(400, '仅可记录指定的功能次数或讲解评价。') from None
        # 必须先完成本机校验和记录。可选统计组件从不接收请求、题号或明细。
        if event['action'] in ('visit', 'rate'):
            try:
                usage = getattr(app.state, 'usage', None)
                if usage is not None:
                    key = event['feature'] if event['action'] == 'visit' else event['rating']
                    await run_in_threadpool(usage.increment, key)
            except Exception:
                # 统计失败不能使课堂操作报错，也不应重复计数或输出原始请求。
                pass
        return {'ok': True}

    app.state.local_learning_mounted = True
