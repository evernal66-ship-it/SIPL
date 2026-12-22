"""SIPL 离线命令行。结果包保存到全新文件，不改动任何输入。"""
import argparse
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from speech.dsp import DataError, MAX_WAV
from speech.engine import DEMO_FILE, DEMO_REF, MODES, Options, Session
from speech.evidence import make_bundle, verify_bundle, MAX_BUNDLE
from speech.grade import MAX_REF
from speech.view import summary


def read(path, limit):
    if not path.is_file() or path.stat().st_size > limit:
        raise DataError(f"无法打开文件或文件过大，上限 {limit//1024**2} MiB。")
    return path.read_bytes()


def main(argv=None):
    p=argparse.ArgumentParser(description='语音去噪、定位、独立自测与批次复核')
    p.add_argument('command',choices=('demo','run','verify'))
    p.add_argument('source',nargs='?',type=Path,help='run 的 WAV，或 verify 的结果 ZIP')
    p.add_argument('--wav',type=Path,help='复核时的原始 WAV，省略时使用 DEMO')
    p.add_argument('--ref',type=Path,help='同源参考文件，可不提供')
    p.add_argument('--mode',choices=MODES,help='fixed 固定、blind 盲测估计、compare 对照')
    p.add_argument('--threshold',type=float,default=0.18)
    p.add_argument('--window',type=int,default=256)
    p.add_argument('--q',type=float,default=30.0)
    p.add_argument('--out',type=Path,help='保存结果 ZIP 的目录。demo 默认只展示')
    args=p.parse_args(argv)
    if args.command!='demo' and not args.source:
        p.error('缺少输入文件。')
    if args.command=='demo' and (args.source or args.wav or args.ref):
        p.error('请使用 run 处理自己的录音。')
    if args.command=='run' and args.wav:
        p.error('run 后直接写 WAV 路径，--wav 用于 verify。')
    if args.command=='verify' and (args.out or args.ref and not args.wav):
        p.error('复核请指定原音频及可选基准，无需提供输出目录。')
    try:
        source=args.source if args.command=='run' else args.wav
        if source:
            wav=read(source,MAX_WAV)
            ref=read(args.ref,MAX_REF) if args.ref else None
        else:
            wav,ref=DEMO_FILE.read_bytes(),DEMO_REF.read_bytes()
        if args.command=='verify':
            info=verify_bundle(read(args.source,MAX_BUNDLE),wav,ref)
            print("核验一致　文件清单与本次重算结果吻合。")
            print(summary(info))
            return 0
        mode=args.mode or ('compare' if args.command=='demo' else 'fixed')
        s=Session(wav,ref,Options(args.threshold,args.window,args.q,mode)).plan()
        print(summary(s.report()))
        if args.out or args.command=='run':
            folder=args.out or ROOT/'results'
            folder.mkdir(exist_ok=True,parents=True)
            dest=folder/f"SIPL-{s.run_id[:12]}.zip"
            bundle=make_bundle(s)
            verify_bundle(bundle,wav,ref)
            with dest.open('xb') as out:
                out.write(bundle)
            print("已保存并复算",dest)
        return 0
    except DataError as exc:
        print("未完成。",str(exc),file=sys.stderr)
        return 2
    except OSError:
        print("读写文件失败，请核对路径、权限和可用空间。",file=sys.stderr)
        return 2


if __name__=='__main__':
    raise SystemExit(main())
