"""第四课：先识别知识点，再读取当前学生的学习卡。纯 Python 云端演示。"""

# 同一条线索可以属于多个知识点。每组里只要命中一种说法即可。
SPECTRUM = ("频谱", "频域", "相位谱", "幅度谱", "傅里叶变换")
MOVE = ("向右移", "向左移", "右移", "左移", "平移")
# “时域要怎么做”也含“时域”，仅凭这个词无法判断移动的是哪条轴。
TIME_AXIS = ("秒", "时间轴") + tuple("时域" + verb for verb in MOVE)
FREQ_AXIS = ("赫兹", "hz", "频率轴") + tuple("频域" + verb for verb in MOVE)

# 知识库。键是稳定的知识点编号。每个知识点可以有多种识别方式。
# 例如第一种方式为“频谱等线索 + 延迟等线索”，第二种为“频谱 + 移动 + 秒”。
KNOWLEDGE = {
    "FT_TIME": {
        "path": "傅里叶变换 → 时移性质",
        "rules": [
            (SPECTRUM, ("时移", "时间平移", "延迟", "延时")),
            (SPECTRUM, MOVE, TIME_AXIS),
        ],
        "fact": "正变换采用负指数时，x(t−a) 的频谱为 exp(−jωa)X(ω)，幅度谱不变。",
    },
    "FT_FREQ": {
        "path": "傅里叶变换 → 频移性质",
        "rules": [(SPECTRUM, MOVE, FREQ_AXIS), (("频移性质",),)],
        "fact": "正变换采用负指数时，x(t) 乘 exp(jω₀t) 对应 X(ω−ω₀)。",
    },
    "SAMPLE_ALIAS": {
        "path": "采样 → 频谱混叠",
        "rules": [(("采样", "抽样"), ("重叠", "混叠", "叠在一起")), (("频谱混叠",),)],
        "fact": "均匀冲激采样会产生周期性频谱副本。副本重叠时可能产生混叠。",
    },
}

# 学习卡与课程知识分开存储。以下两名学生和作答均为虚构。
CARDS = {
    "A": {
        "FT_TIME": "选对时移性质，曾写错指数符号。先用换元核实原因。",
        "SAMPLE_ALIAS": "能画出频谱副本，尚未独立判断何时发生重叠。",
    },
    "B": {"FT_TIME": "能独立推导时移公式，下一步尝试相位谱变式题。"},
}


def find_topics(question):
    text = question.lower().replace("傅立叶", "傅里叶")
    result = []
    for topic_id, concept in KNOWLEDGE.items():
        for rule in concept["rules"]:
            # 每组找一条线索。每组都找到了，才认定这条规则匹配。
            clues = [next((word for word in group if word in text), None)
                     for group in rule]
            if all(clues):
                result.append((topic_id, clues))
                break
    return result


def retrieve(student_id, question):
    topics = find_topics(question)
    if not topics:
        return {"ask": "能补充题目中对信号做了什么操作，或给出原式吗？"}
    student_cards = CARDS.get(student_id, {})
    result = {}
    for topic_id, clues in topics:
        concept = KNOWLEDGE[topic_id]
        result[topic_id] = {
            "线索": clues,
            "课程位置": concept["path"],
            "课程知识": concept["fact"],
            "学习记录": student_cards.get(topic_id),
        }
    return result


if __name__ == "__main__":
    import json

    examples = [
        "一个信号在时间轴上向右移动了三秒，那么它的频谱会发生什么变化？",
        "采样频率降低后，为什么频谱副本会重叠？",
        "把频谱沿频率轴向右移动三赫兹，时域要怎么做？",
        "这张频谱图怎么读？",
    ]
    for q in examples:
        print(q)
        print(json.dumps(retrieve("A", q), ensure_ascii=False, indent=2))
