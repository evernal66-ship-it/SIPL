"""原 SIPL 两段提示音练习。与雨课堂 DEMO 的逐帧自测分开。"""
from pathlib import Path
import json
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'course'),str(ROOT)]
from steps import tools_for_example
import openai_api as api

DESCRIPTIONS={'spectrum':'找最强谱峰。','filter_check':'检查陷波及极点。','events':'在半秒格上定位合成短音。'}
TOOLS=[dict(type='function',name=name,description=text,strict=True,
            parameters=dict(type="object",properties={},required=[],additionalProperties=False))
       for name,text in DESCRIPTIONS.items()]


def dispatch(call,registry):
    name=call.get('name')
    if (call.get('type')!='function_call' or name not in DESCRIPTIONS or name not in registry
            or json.loads(call.get('arguments','null'))!={} or not call.get('call_id')):
        raise api.Problem("未开放的工具或参数。")
    return dict(type='function_call_output',call_id=call['call_id'],
                output=json.dumps(registry[name](),ensure_ascii=False))


def answer(question,registry,effort='default',*,transport=None):
    import re
    if not 1<=len(question.strip())<=350 or re.search(r'sk-[\w-]{8,}',question,re.I):
        raise api.Problem("请检查问题，勿填写密钥。")
    prompt='按问题选一个工具分析本机两段合成短音，仅引用工具数值。不能替代课程自测。'
    items=[dict(role='user',content=question)]
    output=api.turn(prompt,items,TOOLS,effort,transport=transport)
    calls=[item for item in output if item['type']=='function_call']
    if len(calls)!=1:
        raise api.Problem("需要一次有效工具调用。")
    items.extend(output)
    items.append(dispatch(calls[0],registry))
    final=api.turn(prompt,items,TOOLS,effort,last=True,transport=transport)
    from speech.agent import _final_text
    return _final_text(final)


def main():
    registry=tools_for_example()
    print('两段合成短音，独立于雨课堂三段 DEMO。')
    for key,func in registry.items():
        print(key,func())
    if '--openai' not in sys.argv:
        return 0
    from launch import configure_online
    try:
        configure_online()
        if not api.ready():
            return 0
        question=input("请输入不含个人信息的短音问题 > ")
        effort=input("推理强度，回车用模型默认值 > ").strip() or 'default'
        print("将把问题、工具说明和一个测量摘要发给 OpenAI API。最多两次请求，按量计费。")
        if input("确认发送请输入 YES，其他输入取消 > ").strip()=='YES':
            print(answer(question,registry,effort))
        return 0
    except (ValueError,TypeError,api.Problem):
        print('未能完成在线处理。请核对参数或使用离线功能。')
        return 1
    finally:
        api.configure("","")


if __name__=='__main__':
    raise SystemExit(main())
