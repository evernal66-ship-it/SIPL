"""从配套完整 ZIP 中校验并恢复运行资源，绝不覆盖源码或收集用户文件。"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import zipfile

BASE = Path(__file__).resolve().parent
APP = BASE / 'SIPL'

def file_digest(stream):
    return hashlib.file_digest(stream, 'sha256').hexdigest()

def restore(archive):
    locks = json.loads((BASE / 'assets.lock.json').read_text(encoding='utf-8'))
    if not locks or len(set(p.casefold() for p in locks)) != len(locks):
        raise ValueError('资源清单有重复或为空。')
    for name, sha in locks.items():
        path = PurePosixPath(name)
        if (path.is_absolute() or '..' in path.parts or '\\' in name or ':' in name or
                path.as_posix() != name or not re.fullmatch('[a-f0-9]{64}',sha) or
                not (name.startswith(('runtime/', 'scratch/')) or
                     name.endswith(('.sipl','.onnx','.dll')))):
            raise ValueError('无效资源项 '+name)
    with zipfile.ZipFile(archive) as z:
        if len(set(x.casefold() for x in z.namelist())) != len(z.namelist()):
            raise ValueError('压缩包包含重复路径。')
        # 在写入前先核对每个包内资源和本机目标，完全忽略包内应用代码。
        pending = []
        for name, sha in locks.items():
            item = z.getinfo('SIPL/' + name)
            dest = APP / name
            if (stat.S_ISLNK(item.external_attr >> 16) or item.is_dir() or
                    dest.resolve() != dest or not dest.resolve().is_relative_to(APP)):
                raise ValueError('不支持的文件或链接 '+name)
            with z.open(item) as src:
                if file_digest(src) != sha:
                    raise ValueError('资源与此版源码不匹配 '+name)
            if dest.exists():
                with dest.open('rb') as src:
                    if file_digest(src) != sha:
                        raise ValueError('现有文件与资源不符，已停止，未覆盖 '+name)
            else:
                pending.append((item,dest,sha))
        for item,dest,sha in pending:
            dest.parent.mkdir(parents=True,exist_ok=True)
            if dest.resolve()!=dest:
                raise ValueError('目标包含链接 '+str(dest))
            h=hashlib.sha256()
            with z.open(item) as src, dest.open('xb') as dst:
                while data:=src.read(1024*1024):
                    h.update(data)
                    dst.write(data)
            if h.hexdigest()!=sha:
                raise ValueError('写入校验失败 '+item.filename)
    print(f'校验 {len(locks):,} 个依赖文件，新增 {len(pending):,} 个。')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path,help='同版本的 SIPL-Win64.zip')
    restore(parser.parse_args().archive)
