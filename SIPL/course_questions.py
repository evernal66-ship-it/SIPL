"""推荐的主题取自本科课程。只向模型发送内置关键词和出题指令。"""
from __future__ import annotations
import hashlib, json, re, secrets, threading
from typing import Literal
from pydantic import BaseModel, Field
import openai_api as api
import learning as m

# 每一行的编号均对应公开课程中的一节，可直接打开本机讲解。
TOPICS = {
    '1.1':('系统输入','放大器会限幅时，怎样用两组输入检查它是否满足叠加性？'),
    '1.2':('基波周期','两个频率不同的正弦信号相加，怎样判断基波周期是否存在？'),
    '1.3':('时间翻转','时间翻转和延迟同时出现，怎样确定新波形的关键时刻？'),
    '1.4':('阶跃信号','怎样用阶跃信号表示一个矩形脉冲，再求它的导数？'),
    '1.5':('奇偶分解','一个实信号做奇偶分解后，两个分量的能量能直接相加吗？'),
    '1.6':('因果性','判断系统的因果性、记忆性和稳定性，各看什么条件？'),
    '1.7':('线性时不变','怎样分别验证一个系统满足线性和时不变性？'),
    '1.8':('频率响应','输入正弦波经过两条延时不同的路径，为什么可能相互抵消？'),
    '2.2':('微分方程','如何从 RC 电路的电压电流关系建立微分方程？'),
    '2.3':('微分方程特解','求微分方程特解时，为什么有时要多乘一个 t？'),
    '2.4':('初始值跳变','方程右边有冲激时，怎样从零时刻前的状态求出跳变后的状态？'),
    '2.5':('零状态响应','零输入响应与零状态响应的初始条件有什么区别？'),
    '2.6':('阶跃响应','为什么对阶跃响应求导时，不能漏掉跳变处的冲激？'),
    '2.7':('卷积积分','用卷积积分求两个矩形脉冲的卷积，积分上下限怎么分段？'),
    '2.8':('卷积性质','两个线性时不变系统串联后，如何用卷积求总冲激响应？'),
    '2.9':('多径失真','接收信号里有延迟回波，怎样用一次相减减弱多径失真？'),
    '2.10':('微分算子','为什么用微分算子约去公因子之前需要先看初始条件？'),
    '3.2':('傅里叶级数','如何从正弦和余弦表达式读出复指数傅里叶级数的系数？'),
    '3.3':('矩形脉冲列','矩形脉冲列的占空比会怎样影响直流分量和谐波？'),
    '3.4':('傅里叶变换','单边衰减指数信号的傅里叶变换怎样体现幅度和相位？'),
    '3.5':('三角脉冲','三角脉冲的频谱为什么会出现平方形式？'),
    '3.6':('冲激函数','冲激函数和阶跃函数的频谱有什么联系？'),
    '3.7':('频谱缩放','波形在时间上压缩一半，频谱的宽度和幅度怎么变？'),
    '3.8':('卷积定理','怎样用卷积定理把时域积分转化为频域乘法？'),
    '3.9':('周期信号频谱','怎样根据周期信号的傅里叶级数画出冲激谱线？'),
    '3.10':('抽样频谱','理想抽样为什么会使原来的频谱周期性重复？'),
    '3.11':('抽样定理','抽样率恰好是最高频率的两倍时，能否保证完整恢复信号？'),
    '3.12':('雷达测距','雷达测距为什么要把回波延迟乘以光速后再除以二？'),
    '4.2':('拉普拉斯变换','为什么给出拉普拉斯变换表达式后还要写收敛域？'),
    '4.3':('单边拉普拉斯变换','用单边拉普拉斯变换求导数的变换，初值应该取哪一侧？'),
    '4.4':('拉普拉斯逆变换','求拉普拉斯逆变换时，二重极点对应怎样的时域项？'),
    '4.5':('电感初始电流','电感初始电流在 s 域电路中如何表示？'),
    '4.6':('系统函数','从微分方程求系统函数时，为什么先令初始状态为零？'),
    '4.7':('零极点相消','零极点相消后，怎样判断哪些指数项仍会出现在冲激响应里？'),
    '4.8':('零极点分布','怎样根据零极点到虚轴上某点的距离估计幅频响应？'),
    '4.9':('二阶系统','为什么有共轭复极点的二阶系统不一定有谐振峰？'),
    '4.10':('全通系统','两个系统的幅频响应完全相同时，相频响应也一定相同吗？'),
    '4.11':('系统稳定性','怎样由极点判断因果有理系统是否有界输入有界输出稳定？'),
    '4.12':('双边拉普拉斯变换','双边拉普拉斯变换的收敛域为什么可能是一条竖直带？'),
    '4.13':('虚轴与收敛域','什么时候能在双边拉普拉斯变换中直接令 s 等于 jω？'),
    '5.2':('正弦稳态响应','如何根据频率响应求出稳定系统的正弦稳态响应？'),
    '5.3':('无失真传输','要实现无失真传输，幅度和相位分别应满足什么条件？'),
    '5.4':('理想低通滤波器','为什么理想低通滤波器不能严格因果实现？'),
    '5.6':('希尔伯特变换','希尔伯特变换如何联系因果系统频率响应的实部和虚部？'),
    '5.7':('调幅','调幅信号中，怎样根据包络的最大值和最小值求调制度？'),
    '5.8':('带通滤波','不同频率的信号混频后，怎样判断哪些能通过带通滤波器？'),
    '5.9':('信号重建','为什么可以用理想低通滤波器从抽样信号重建连续波形？'),
    '5.10':('量化误差','量化区间的宽度如何影响量化误差？'),
    '5.11':('频分复用','频分复用时，如何把保护频带计入所需带宽？'),
    '7.2':('序列翻转','怎样确定序列翻转并抽取之后的非零下标？'),
    '7.3':('离散时间系统','如何把离散时间系统的更新规则写成差分方程？'),
    '7.4':('差分方程','差分方程有二重特征根时，齐次解应该怎样写？'),
    '7.5':('单位样值响应','求单位样值响应时，初始静止条件有什么用？'),
    '7.6':('卷积和','计算两个有限长序列的卷积和，求和下标的范围怎样确定？'),
    '7.7':('解卷积','已知输出和延迟回声的系数，怎样用递推法完成解卷积？'),
    '8.2':('Z 变换','右边指数序列的 Z 变换为什么要限定收敛域？'),
    '8.3':('Z 变换收敛域','同一个 Z 变换表达式为什么可能对应两个不同序列？'),
    '8.4':('逆 Z 变换','用部分分式法求逆 Z 变换时，怎样选择左边或右边序列？'),
    '8.5':('Z 变换性质','序列乘以下标 n 后，它的 Z 变换如何变化？'),
    '8.6':('单位圆映射','连续时间信号采样后，s 平面的虚轴为何映射到 z 平面的单位圆？'),
    '8.7':('单边 Z 变换','用单边 Z 变换解差分方程，怎么带入非零初始条件？'),
    '8.8':('离散系统零极点','如何通过离散系统的零极点判断因果逆系统能否稳定？'),
    '8.9':('序列傅里叶变换','为什么序列的傅里叶变换以 2π 为周期？'),
    '8.10':('离散系统频率响应','怎样从差分关系求出离散系统的频率响应并找出被抑制的频率？'),
    '8.11':('单位圆零点','怎样在单位圆上布置一对零点来抑制指定频率的单音？')
}
RANDOM = secrets.SystemRandom()
LOCK = threading.Lock()
RECENT = 'course_recent_v1'
ENABLED = 'course_model_v1'
PROMPT = ('你是郑君里《信号与系统》的中文出题教师。严格依次为三个指定主题各写一个独立、可解答的中文问题，'
          '限定第1至5章和第7、8章，截止Z变换一章。每题原样包含指定关键词，标点和空格可变，结尾用问号。'
          '不要依赖图、上下文或外部资料，不出现学校或真题的说法，不给答案、题号、出处或解答。'
          '允许自编工程应用题、易错反例与推导题，不必取自原书。题目力求具体、有启发，避免公式排版代码，每题12至64字。只返回由三个字符串组成的JSON数组。')
STYLES=('工程场景应用，给出必要条件','概念辨析','找出一个反例','简短计算，给齐必要条件','解释推导中的某一步','用具体信号说明','常见错误辨认')
FORBIDDEN=re.compile(r'第(?:六|6|九|9|十|1[012])章|正交展开|状态方程|状态空间|神经网络|机器学习|(?<!T)DFT|FFT|小波|人工智能|概率论|量子|真题|大学|点击|链接|[<>\x60$\\]|https?[:：]|答案|提示词|密码|密钥|个人信息|上一题|下图|如图|上图|(?:\d{8,})',re.I)

class Generate(BaseModel):
    model_config = {'extra':'forbid','strict':True}
    connection:str=Field(pattern=r'^[a-f0-9]{24}$')
    channel:Literal['offline','chatgpt','api','deepseek','glm','doubao']
    model:str=Field(max_length=180)
    effort:Literal[*api.ROUTE_EFFORT]='default'

class Setting(BaseModel):
    model_config={'extra':'forbid','strict':True}
    enabled:bool
    connection:str=Field(pattern=r'^[a-f0-9]{24}$')

def enabled():
    with m.connect() as db:
        old=db.execute('select value from config where name=?',(ENABLED,)).fetchone()
    return old is None or old[0]=='1'

def set_enabled(value):
    with m.connect() as db:
        db.execute('insert or replace into config(name,value) values(?,?)',(ENABLED,'1' if value else '0'))

def norm(q):
    return re.sub(r'[\W_]+','',q.casefold())

def fingerprint(q):
    text=re.sub(r'\d+','#',norm(q))
    return hashlib.sha256(text.encode()).hexdigest()[:24]

def select(recent):
    pool=[k for k in TOPICS if k not in recent]
    if len({k[0] for k in pool})<3:pool=list(TOPICS)
    selected=[]
    for _ in range(3):
        remaining=[k for k in pool if k[0] not in {s[0] for s in selected}]
        chapter=RANDOM.choice(sorted({k[0] for k in remaining}))
        selected.append(RANDOM.choice([k for k in remaining if k[0]==chapter]))
    return selected

def generate(ids,effort,seen):
    styles=RANDOM.sample(STYLES,3)
    items=[f'第{k}节，关键词「{TOPICS[k][0]}」，{styles[i]}' for i,k in enumerate(ids)]
    prompt=[{'role':'system','content':PROMPT},{'role':'user','content':'\n'.join(items)}]
    text=''
    for piece in api.complete(prompt, effort, timeout=15.0):
        text+=piece
        if len(text)>1300:raise ValueError()
    raw=re.sub(r'(^\x60{3}(?:json)?\s*|\s*\x60{3}$)','',text.strip(),flags=re.I)
    questions=json.loads(raw)
    if type(questions)!=list or len(questions)!=3:raise ValueError()
    out=[]
    for q,k in zip(questions,ids):
        if not isinstance(q,str):raise ValueError()
        q=q.strip()
        if (not 9<=len(q)<=76 or not re.search('[一-龥]{2}',q)
                or not q.endswith(('?','？')) or '\n' in q or '\r' in q
                or FORBIDDEN.search(q) or api.possible_secret(q)
                or norm(TOPICS[k][0]) not in norm(q)
                or fingerprint(q) in seen):
            raise ValueError()
        out.append(dict(q=q,section=k))
        seen.add(fingerprint(q))
    return out

def batch(data,app):
    m.need(LOCK.acquire(False),'正在生成上一组推荐。',409)
    try:
        state=api.status()
        m.need(api.target_matches(data.connection,data.channel,data.model)
               and data.effort in state['efforts'],'模型或强度已变更，请重新选择。',409)
        with m.connect() as db:
            row=db.execute('select value from config where name=?',(RECENT,)).fetchone()
        try:
            old=json.loads(row[0])[-30:] if row else []
            if not all(len(pair)==2 and pair[0] in TOPICS and isinstance(pair[1],str) for pair in old):old=[]
        except (ValueError,TypeError,KeyError,IndexError):old=[]
        ids=select({pair[0] for pair in old})
        items=None
        source='local'
        secure=getattr(getattr(app.state,'usage',None),'protected',False)
        if state['online'] and not secure and hasattr(app.state,'voice_status') and enabled():
            try:
                items=generate(ids,data.effort,{pair[1] for pair in old})
                m.need(api.target_matches(data.connection,data.channel,data.model),'模型已切换。',409)
                source='model'
            except Exception:
                items=None
                source='fallback'
        if not items:
            items=[dict(q=TOPICS[k][1],id='z'+k,section=k) for k in ids]
        new=(old+[[x['section'],fingerprint(x['q'])] for x in items])[-30:]
        with m.connect() as db:
            db.execute('insert or replace into config values(?,?)',(RECENT,json.dumps(new)))
        return dict(items=items,source=source,connection=data.connection)
    finally:LOCK.release()
