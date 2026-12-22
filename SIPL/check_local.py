"""Check the local distribution, then exercise the real offline features and mock API."""
from hashlib import sha256
from pathlib import Path
import json
import os
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def file_hash(file):
    h=sha256()
    with file.open('rb') as src:
        for block in iter(lambda:src.read(1<<20),b""):
            h.update(block)
    return h.hexdigest()


def main():
    try:
        checks=json.loads((ROOT/'checksums.json').read_text('utf8'))
        if not isinstance(checks,dict) or not {'guide.html','runtime/python.exe','openai_api.py',
                'SIPL.exe','WebView2Loader.dll','Microsoft.Web.WebView2.Core.dll','chatgpt_login.py',
                'flash_access.py','web/picker.js','web/picker.css','web/account.js','public_accounts.py',
                'model_services.py','usage_counts.py','local_learning.py','tests/test_public.py','tests/test_local_learning.py',
                'speech/insight.py','speech/advisor.py','speech/transcribe.py','web/workbench.js','web/workbench.css',
                'speech/models/asr/LICENSE.txt','speech/models/asr/来源与许可.txt','speech/models/asr/model.int8.onnx',
                'speech/models/asr/tokens.txt','tests/test_automation.py','tests/test_advisor.py','tests/test_transcribe.py',
                'course/practice.json','lesson09/real_exam.py','lesson09/ui/exam.js','lesson09/ui/exam.css',
                'lesson09/ui/math/katex.min.js','lesson09/ui/math/katex.min.css','lesson09/ui/math/LICENSE.txt',
                'Microsoft.Web.WebView2.WinForms.dll','desktop_host.py','speech/local_task.py',
                'Start.cmd','launch.py','tests/test_guide.py','tests/test_desktop.py','speech/evidence.py'}<=set(checks):
            print("校验清单缺项。")
            return 2
        print(f"正在核对 {len(checks):,} 个发行文件。个人记录和导出的结果不在核对范围内。",flush=True)
        failures=[]
        for filename,digest in checks.items():
            path=ROOT/filename
            if ('..' in path.parts or Path(filename).is_absolute() or not path.is_file()
                    or path.is_symlink() or file_hash(path)!=digest):
                failures.append(filename)
        if failures:
            print(f"有 {len(failures)} 个文件缺失或发生变化。为避免误判，暂不运行测试。")
            print(*failures[:8],sep='\n')
            return 2
    except (OSError,ValueError,TypeError,KeyError):
        print("无法完整读取发行文件，请检查是否已全部解压。")
        return 2
    print("文件校验一致。以下测试使用隔离数据。在线服务和统计接收端均使用模拟响应。",flush=True)
    bank=json.loads((ROOT/'course/practice.json').read_text('utf8'))
    for group,label in (('exam','考研真题'),('homework','课后习题'),('book','课本例题及教学示例'),('original','自编题及变式')):
        number=sum(bank['sources'][q['src']]['group']==group for q in bank['items'])
        print(f'{label}　{number} 个作答单元（含独立小问）',flush=True)
    env={**os.environ,"HF_HUB_OFFLINE":"1","PYTHONDONTWRITEBYTECODE":"1"}
    total=0
    suites=[("语音、讲义、工作台与模型接口",['-m','unittest','discover','-s','tests']),
            ("课堂、问答与练习",['lesson09/test_lesson.py'])]
    for label,cmd in suites:
        child=subprocess.run([sys.executable,'-B','-X','utf8',*cmd],cwd=ROOT,env=env,
                              capture_output=True,text=True,encoding="utf8",errors='replace')
        text=child.stdout+'\n'+child.stderr
        count=re.search(r'Ran (\d+) tests?',text)
        if child.returncode or not count or int(count[1])==0 or not text.rstrip().endswith("OK"):
            print(label+' 有未通过的项目。')
            print(text[-3200:])
            return 1
        total+=int(count[1])
        print(f"{label}　{count[1]} 项通过",flush=True)
    print(f"本机核对完成，合计 {total} 项通过。此次自检不访问真实账号，不发送题目，不验证额度、现场录音或课程成绩。")
    return 0


if __name__=='__main__':
    raise SystemExit(main())
