"""SIPL 本机启动器。Start.cmd 完全离线，OpenAI.cmd 仅在终端可选配置。"""
from __future__ import annotations

import argparse
import getpass
import os
from pathlib import Path
import socket
import sys
import threading
import time
import webbrowser

ROOT=Path(__file__).resolve().parent
sys.path[:0]=[str(ROOT),str(ROOT/'lesson09')]
import openai_api


def configure_online():
    if not sys.stdin.isatty():
        raise openai_api.Problem("只有交互终端可以输入密钥。可双击 Start.cmd 离线使用。")
    print("在线功能使用 OpenAI API，按实际请求计费。ChatGPT 订阅与 API 额度分别管理。")
    print("只在点击发送时联网。发送问题、完整教师提示词和相关内置讲义。语音工具另发工具说明和数值摘要。个人资料库与录音不会自动发送。")
    print("请填写支持 Responses API 和函数调用的模型 ID。直接回车使用离线功能。")
    model=input("OpenAI 模型 ID > ").strip()
    if not model:
        return
    if model.lower().startswith('sk-'):
        raise openai_api.Problem("模型 ID 输入有误，已停止。请勿将密钥填进模型栏。")
    key=getpass.getpass("OpenAI API Key（输入隐藏，回车跳过）> ")
    openai_api.configure(model,key)


def create_app(data_dir:Path):
    data_dir.mkdir(parents=True,exist_ok=True)
    os.environ['TUTOR_DB']=str(data_dir/'classroom.sqlite')
    os.environ['HF_HUB_OFFLINE']='1'
    from app import app
    from study_library import LazyShelf
    from local_learning import mount as mount_local_learning
    mount_local_learning(app,data_dir)
    app.state.shelf=LazyShelf(data_dir)
    from personal_books import LocalBooks
    app.state.books=LocalBooks(data_dir,app.state.shelf)
    from speech.server import mount
    if not getattr(app.state, 'speech_mounted', False):
        mount(app)
        app.state.speech_mounted=True
    return app


def serve(data_dir:Path,auto_open=True):
    import uvicorn
    app=create_app(data_dir)
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as sock:
        sock.bind(('127.0.0.1',0))
        url=f'http://127.0.0.1:{sock.getsockname()[1]}/'
        server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=sock.getsockname()[1],
                              access_log=False,log_level='warning',proxy_headers=False))
        print("SIPL　语音工作台",flush=True)
        print(f"OpenAI　{openai_api.model_id()} · 已输入密钥，尚未联网验证" if openai_api.ready()
              else "离线模式　语音处理、盲测和本地课堂均可使用。")
        print("本机地址",url,"　保持窗口开启，按 Ctrl+C 退出。",flush=True)
        if auto_open:
            def browse():
                for _ in range(150):
                    if server.started:
                        webbrowser.open(url)
                        return
                    time.sleep(.1)
            threading.Thread(target=browse,daemon=True).start()
        server.run(sockets=[sock])
        if not server.started:
            return 1
    return 0


def main():
    parser=argparse.ArgumentParser(description="SIPL 语音工作台")
    parser.add_argument('--openai',action="store_true",help='在终端手动配置 OpenAI 模型和密钥')
    parser.add_argument('--no-browser',action='store_true',help='只输出本机地址')
    args=parser.parse_args()
    try:
        if args.openai:
            configure_online()
        from public_accounts import profile_dir
        return serve(profile_dir()/'browser-local',not args.no_browser)
    except (openai_api.Problem,EOFError) as exc:
        print(str(exc) or '输入已结束，请重新打开启动器。')
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        openai_api.configure("","")


if __name__=='__main__':
    raise SystemExit(main())
