"""C 方案的两条路径。短学习卡随作答更新。独立样本库只接收主动收藏。"""
from datetime import datetime, timezone
from pathlib import Path
import json, sqlite3, os, re, hashlib
from fastapi import HTTPException
from course import TITLES, DEFAULT, LABELS, make, verdict
import guidance
HOME=Path(__file__).resolve().parent
DB=Path(os.environ.get("TUTOR_DB", HOME/"personal.sqlite"))
def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
def connect():
    con=sqlite3.connect(DB, timeout=15)
    con.row_factory=sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con
def init():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS cards(topic TEXT PRIMARY KEY, value TEXT, previous TEXT);
        CREATE TABLE IF NOT EXISTS problem_state(id TEXT PRIMARY KEY, value TEXT NOT NULL, previous TEXT);
        CREATE TABLE IF NOT EXISTS config(name TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS samples(id INTEGER PRIMARY KEY, topic TEXT, question TEXT, response TEXT, stage TEXT, qhash TEXT UNIQUE, updated TEXT);
        CREATE TABLE IF NOT EXISTS feedback(
            sample_id INTEGER PRIMARY KEY REFERENCES samples(id) ON DELETE CASCADE,
            since TEXT NOT NULL, evidence TEXT NOT NULL);
        """)
    DB.chmod(0o600)
def card(db,k):
    row=db.execute('select value from cards where topic=?',(k,)).fetchone()
    return json.loads(row[0]) if row else {"i":0,"attempts":0,"skills":{},"last":[],"ver":0}
def pref(db):
    x=db.execute("select value from config where name='pref'").fetchone()
    return x[0] if x else DEFAULT
def save(db,k,c,old):
    c["ver"]+=1
    c["updated"]=now()
    db.execute("INSERT OR REPLACE INTO cards VALUES(?,?,?)",(k,json.dumps(c,ensure_ascii=False),old))
    db.execute("INSERT OR REPLACE INTO config VALUES('recent',?)",(k,))
def question(k,c):
    ex=make(k,c["i"])
    return {f:getattr(ex,f) for f in ("title","question","unit","diagram","skill")} | {"hint":ex.hint if c.get("hint") else ""}
def snapshot():
    with connect() as db:
        recent=db.execute("select value from config where name='recent'").fetchone()
        cards={k:card(db,k) for k in TITLES}
        total=db.execute("select count(*) from samples").fetchone()[0]
        return dict(names=TITLES,topic=recent[0] if recent else 'DELAY',preferences=pref(db),samples=total,
          cards={k:c|{"exercise":question(k,c),"assessment":guidance.evidence(c)} for k,c in cards.items()})
def recall(k):
    # 模型只接收对应主题的状态摘要，不读取样本表、原回答或其他主题的记录。
    with connect() as db:
        c=card(db,k)
        notes=[f"{skill} · {n['label']}" for skill,n in c['skills'].items()]
        return pref(db), '。'.join(notes)[-180:] or "尚无此项练习记录"
def need(ok,why,code=400):
    if not ok:raise HTTPException(code,why)
def lesson(data):
    k=data.topic
    need(k in TITLES,"请先选知识点")
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        c=card(db,k);e=make(k,c["i"])
        need(data.version==c["ver"],"这道题已更新，请刷新后再试。",409)
        old=json.dumps(c,ensure_ascii=False)
        op=data.action
        if op=="undo":
            prev=db.execute("select previous from cards where topic=?",(k,)).fetchone()
            need(prev and prev[0],"没有可撤销的作答")
            restored=json.loads(prev[0]);restored["ver"]=c["ver"]
            save(db,k,restored,None)
            return dict(status="undo",text="已撤销最近一次作答。")
        if op=="clear":
            db.execute("delete from cards where topic=?",(k,))
            return dict(status="clear",text="已清除这一知识点的学习记录。")
        if op=="hint":
            status="help"
        elif op=="show":
            status="shown"
        else:
            need(op=="answer" and data.answer.strip(),"先写下你的答案。")
            status=verdict(k,e,data.answer,data.guess,c.get("hint",False))
        if status=="unclear":
            return dict(status=status,text="我还没读清你的最终数值。可以先写答案，接着用“因为”写理由。这次不计入记录。")
        if status=="help":
            c["hint"]=True
            prior=db.execute("select previous from cards where topic=?",(k,)).fetchone()
            save(db,k,c,prior[0] if prior else None)
            return dict(status=status,text=e.hint)
        c["attempts"]+=1
        guidance.record(c,e,status)
        entry=dict(label=LABELS[status],status=status,skill=e.skill,question=e.question,
          response=data.answer.strip() if op=="answer" else "查看解法",with_hint=bool(c.get("hint")),date=now())
        c["last"]=(c["last"]+[entry])[-2:]
        oldskill=c["skills"].get(e.skill,{})
        c["skills"][e.skill]=dict(label=entry['label'], count=oldskill.get("count",0)+1,
            evidence=entry["response"][:90], with_hint=entry["with_hint"])
        if status in ("check","conflict") and oldskill.get("label")==LABELS["reason"]:
            c["skills"][e.skill]["prior"]=oldskill["evidence"]
        retry=(status in ("check","conflict") and not c.get("hint"))
        flagged=k=="FT_TIME" and e.diagram[-1]==0 and status=="check"
        if retry:
            c["hint"]=True
            if status=="conflict":
                prompt={"CONV":"先拿掉设备，看原始的第 1 拍，那里真的没有输入吗？",
                        "DELAY":"先分清给出的是原声还是播放时刻，再核对你选的方向。",
                        "FT_TIME":"先从 u = t − a 反解 t。检查你用的是哪种正变换约定。"}
                reply="结果答对了！有一句理由还值得核对。"+prompt.get(k,e.hint)
            elif flagged:
                reply=("你选到了时移性质。" if "时移" in data.answer else "")+"先核对正变换的负号，再查换元。"+e.hint+" 暂时还不能断定是记忆问题。"
            else:
                reply="这次结果还需要核对。"+e.hint
            reply+="\n请把核对后的数值和理由写在一起。"
        else:
            intro={"reason":"答对了！你还写出了思路。","guess":"答对了！谢谢你告诉我这是猜的。我们把依据找出来。",
                   "number":"结果正确！接着看为什么。","guided":"答对了！刚才用过提示，下次可以独立试试。",
                   "check":"我们一起从最小的一步重新算。","shown":"先看一次完整示范。","conflict":"结果正确，理由还需要核实。"}[status]
            reply=intro+"\n"+e.step+"\n"+e.proof
            c["hint"]=False
            # 猜对时再试同方向、不同数据的题。时移符号出错时改查代换。
            change=2 if k in ("DELAY","FT_TIME") and status in ("guess","guided","shown","check","conflict") and not flagged else 1
            c["i"]+=change
        save(db,k,c,old)
        return dict(status=status, label=LABELS[status], text=reply, retry=retry,
             question=e.question, solution=e.answer if not retry else None, next=make(k,c["i"]).question)
def samples():
    with connect() as db:
        rows=db.execute("""SELECT s.*,f.since,f.evidence FROM samples s
                           LEFT JOIN feedback f ON s.id=f.sample_id ORDER BY s.id DESC""")
        result=[]
        for row in rows:
            sample=dict(row)
            sample['feedback']=json.loads(sample.pop('evidence') or '{}')
            sample['since']=sample['since'] or sample['updated']
            result.append(sample)
        return result

def collect(data):
    q,a=data.question.strip(),data.response.strip()
    need(q and a,"请填写完整的问题和示范回答")
    digest=hashlib.sha256(re.sub(r'\s','',q).encode()).hexdigest()
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        ts=now()
        try:
            if data.id is None:
                need(data.stage=="pending","新样本需要先复核")
                db.execute("insert into samples(topic,question,response,stage,qhash,updated) values(?,?,?,?,?,?)",
                      (data.topic,q,a,'pending',digest,ts))
                return 'pending'
            old=db.execute("""SELECT s.*,f.evidence,f.since FROM samples s
                          LEFT JOIN feedback f ON s.id=f.sample_id WHERE s.id=?""",(data.id,)).fetchone()
            need(old,"样本已移除",404)
            need(data.topic==old['topic'],"样本主题不一致，请刷新。",409)
            edited=(q,a)!=(old['question'],old['response'])
            facts=json.loads(old['evidence'] or '{}')
            if edited:
                # 修改后的讲解要重新评价，以前的反馈不再用于新文本。
                facts={}
            elif data.feedback is not None:
                facts=data.feedback.model_dump()
            stage='pending' if edited or facts.get('review')=='wrong' else data.stage
            since=ts if edited else old['since'] or old['updated']
            db.execute("update samples set question=?,response=?,stage=?,qhash=?,updated=? where id=?",
                    (q,a,stage,digest,ts,data.id))
            db.execute("INSERT OR REPLACE INTO feedback(sample_id,since,evidence) VALUES(?,?,?)",
                    (data.id,since,json.dumps(facts,ensure_ascii=False)))
            return stage
        except sqlite3.IntegrityError:
            raise HTTPException(409,"这道题已在样本库里，请直接复核原记录。")
def export(stage):
    need(stage in ("train","eval"),"请选择训练或测试")
    result=[]
    for item in samples():
        if item["stage"]!=stage or item["feedback"].get("review")=="wrong":continue
        q=item['question'];a=item['response']
        if stage=="train":
            row={"messages":[{"role":"system","content":"你是信号与系统教师。说明每步目的，按学生的回答引导思考。"},
                  {"role":"user","content":q},{"role":"assistant","content":a}]}
        else:row={"question":q,"reference":a}
        result.append(json.dumps(row,ensure_ascii=False))
    return ''.join(line+'\n' for line in result)
