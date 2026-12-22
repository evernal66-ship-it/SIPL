"""本地讲义。数字严格对应随包的四秒示例，其他音频须回到工作台查本轮测量。"""
import re
import unicodedata

import json
from pathlib import Path
NOTES={k:[v['title'],v['note']] for k,v in json.loads(
    (Path(__file__).resolve().parents[1]/'lesson06/handbook.json').read_text('utf8')).items()
    if k.startswith('LAB_')}

def match(text):
    t=unicodedata.normalize('NFKC',text).lower().replace(' ','')
    for key,pattern in (
       ('LAB_HANDOFF',r'本轮逐帧|同一批次|两份npz|逐帧(判|预|结|答)|t_frames|active_mask|detected_events|还原.*帧|62[.]79|旧(文件|答卷)'),
       ('LAB_FILES',r'npz|wav|扩展名|文件后缀'),
       ('LAB_EMPTY',r'66[.]14|26[.]45|全(部)?(都)?答.{0,4}(没|无)|一声.*没.*(正确率|分)'),
       ('LAB_SCREEN',r'85[.]96|0[.]005|81[.]11'),
       ('LAB_SCORE',r'66[.]26|节点二|节点2|综合(得)?分|帧一致率|普通正确率'),
       ('LAB_IOU',r'交并比|交集|并集|\biou\b'),
       ('LAB_COUNT',r'85帧|166帧|[第号]152帧|怎么.*(答案|标准时段)|谁.*(标准|有口令)'),
       ('LAB_GATE',r'门限|阈值|粘连|黏连|沾粘|对照调参'),
       ('LAB_FRAME',r'帧|窗长|hann|汉宁窗|32毫秒|16毫秒|251次|补零|stft'),
       ('LAB_NOTCH',r'去噪|陷波|品质因数|节点一|信噪比'),
       ('LAB_REASON',r'口令|语音智能体|项目(的)?(目的|目标)|课程示例')
    ):
        if re.search(pattern,t):
            return key
    return None
