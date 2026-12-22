"""从不含用户配置的干净源码构建适用于 Windows 的 SIPL。禁止以用户运行目录作为构建输入。"""
import hashlib,json,os,re,subprocess,sys,zipfile,shutil,io,collections
from pathlib import Path
from xml.etree import ElementTree as et

HERE=Path(__file__).resolve().parent
APP=HERE/'SIPL'
asset_file=HERE/'assets.lock.json'
def asset(path):
    return path.startswith(('runtime/','scratch/')) or path.endswith(('.sipl','.onnx','.dll'))
def digest(data):return hashlib.sha256(data).hexdigest()
def sha(file):
    with file.open('rb') as r:return hashlib.file_digest(r,'sha256').hexdigest()
def evidence(data,file):
    if re.search(rb'(?i)sk-[a-zA-Z0-9_-]{28,}|(?:ghp|gho|ghs|github_pat)_[A-Za-z0-9_]{28,}|-----BEGIN (?:RSA |EC )?PRIVATE KEY|(?<![a-z0-9])[a-z]:[\\/]+Users[\\/]+(?!Public|Default)|(?<![a-z0-9])[a-z]:[\\/]+(?:ChatGPT|Codex)[^\\/\s]*[\\/]|[a-f0-9]{32}\.[A-Za-z0-9_-]{12,}',data):
        raise ValueError('请核对文件中的凭据或本机路径 '+file)
def inventory():
    files={}
    pins=json.loads(asset_file.read_text('utf8'))
    for p in sorted(APP.rglob('*')):
        k=p.relative_to(APP).as_posix()
        if p.is_symlink() or getattr(p,'is_junction',lambda:False)():raise ValueError('链接 '+k)
        if not p.is_file() or k in ('desktop/Settings.cs','checksums.json'):continue
        if k.startswith(('qa/','data/','archive/','build/')) or '__pycache__' in k or p.name.startswith('.') and k not in pins:raise ValueError(k)
        if asset(k):
            if k not in pins or pins[k]!=sha(p):raise ValueError('依赖摘要不匹配 '+k)
        else:
            if p.suffix.lower() not in ('.py','.ps1','.css','.js','.html','.txt','.cmd','.json','.svg','.cs','.csv','.manifest','.ico','.npz','.woff2','.wav','.exe'):raise ValueError(k)
            if p.suffix in ('.npz','.exe','.wav') and k not in ('SIPL.exe','desktop/PdfImport.exe','lesson06/course_index.npz','examples/demo_ref.npz','examples/demo.wav','speech/models/reading.wav'):raise ValueError(k)
            evidence(p.read_bytes(),k)
        files[k]=p
    if set(pins)-set(files):raise ValueError('资源缺失')
    if not {'web/account.js','chatgpt_login.py','lesson06/course_index.npz','usage_counts.py','course/practice.json','public_accounts.py','tests/test_guide.py','来源与使用范围.txt','SIPL.exe','隐私说明.txt','desktop/PdfImport.exe','guide.html','LICENSE.txt'}<=set(files):raise ValueError('缺少必需文件')
    if {k for k in files if k.endswith('.sipl')}!={'course/公开课程.sipl','course/期末B卷.sipl'}:raise ValueError('资料包范围错误')
    with zipfile.ZipFile(files['course/期末B卷.sipl']) as z:
        meta=json.loads(z.read('catalog.json'))
        expect={'catalog.json','records.json','vectors.npy'}|{f'pages/fzu2021/{n:04d}.jpg' for n in range(1,10)}
        if set(meta['documents'])!={'fzu2021'} or set(z.namelist())!=expect or len(z.namelist())!=12:raise ValueError('B 卷内容异常')
        for k in ('catalog.json','records.json'):
            evidence(z.read(k),k)
            if b'zhengnotes' in z.read(k):raise ValueError('包含其他资料')
        rows=json.loads(z.read('records.json'))['rows']
        if {r['id'] for r in rows}!={f'b{j:02d}' for j in range(1,22)} or any(r['doc']!='fzu2021' or r['group']!='exam' for r in rows):raise ValueError('B 卷索引异常')
        for n,h in enumerate(meta['documents']['fzu2021']['images'],1):
            if h!=digest(z.read(f'pages/fzu2021/{n:04d}.jpg')):raise ValueError('B 卷原图校验失败')
    with zipfile.ZipFile(files['course/公开课程.sipl']) as z:
        meta=json.loads(z.read('catalog.json'))
        rows=json.loads(z.read('records.json'))['rows']
        if not (len(meta['documents'])==78 and meta['pages']==821 and len(z.namelist())==824 and z.testzip() is None and all(k.startswith('mit') for k in meta['documents'])):raise ValueError('课程资料校验未通过')
        if set(r['group'] for r in rows)-{'mitpage','lessonpage','translated','section','mit','mitp','mits','zheng','opp'}:raise ValueError('资料类别异常')
        for k in ('catalog.json','records.json'):evidence(z.read(k),k)
    bank=json.loads(files['course/practice.json'].read_text('utf8'))
    q=bank['items']; sources=bank['sources']
    groups=collections.Counter(sources[r['src']]['group'] for r in q)
    if not (groups=={'original':910,'book':44,'homework':304,'exam':297} and len({r['id'] for r in q})==len(q)==len({r['stem'] for r in q}) and {r['section'].split('.')[0] for r in q}==set('1234578')):raise ValueError('题库范围错误')
    if any(r['url'] and not r['url'].startswith(('https://ocw.mit.edu/','https://eng.libretexts.org/','https://admission.ucas.ac.cn/','https://yz.ouc.edu.cn/','https://gs.njust.edu.cn/','https://qlyxjxgl.sdu.edu.cn/','https://yzw.gdut.edu.cn/','https://sist.shanghaitech.edu.cn/','https://raw.githubusercontent.com/devindang/xidian811-821/df017f6c42decff89a540d67075953e4f1050823/','https://xuanshu.hep.com.cn/','https://est.tongji.edu.cn/')) for r in sources.values()):raise ValueError('题库来源异常')
    figures={'lesson09/ui/fig/'+r[key][0] for r in q for key in ('image','solutionImage') if key in r}
    if len(figures)!=120 or figures!={k for k in files if k.startswith('lesson09/ui/fig/')}:raise ValueError('图形不全')
    for k in figures:
        for el in et.fromstring(files[k].read_bytes()).iter():
            if el.tag.split('}')[-1] not in ('svg','path','text','defs','circle','rect','g','marker'):raise ValueError(k)
            if any(a.lower().startswith('on') or re.search('(?i)javascript:|https?:|data:|file:',v) for a,v in el.attrib.items()):raise ValueError(k)
    return files
def verify_zip(file):
    with zipfile.ZipFile(file) as z:
        payload=z.read('SIPL/checksums.json')
        checks=json.loads(payload); checks['checksums.json']=digest(payload)
        if len(z.namelist())!=len(checks) or len(set(x.casefold() for x in checks))!=len(checks):raise ValueError('ZIP 中有重复或多余内容')
        for k,v in checks.items():
            if Path(k).is_absolute() or '..' in Path(k).parts or '\\' in k or ':' in k:raise ValueError(k)
            with z.open('SIPL/'+k) as src:
                if hashlib.file_digest(src,'sha256').hexdigest()!=v:raise ValueError(k)
    return checks
def portable(target,archive,checks,total):
    destination=target/'SIPL-Win64.exe'
    code='namespace SignalDeskPortable { internal static class Build {\n'
    for prop,v in dict(Manifest=checks['checksums.json'],MainApp=checks['SIPL.exe'],Host=checks['desktop_host.py'],
        Python=checks['runtime/python.exe'],Core=checks['Microsoft.Web.WebView2.Core.dll'],UI=checks['Microsoft.Web.WebView2.WinForms.dll'],
        Loader=checks['WebView2Loader.dll'],Bundle=sha(archive)).items():code+=f'internal const string {prop} = "{v}";\n'
    code+=f'internal const long Bytes = {total}L;\ninternal const int Count = {len(checks)};\n'+'} }\n'
    (target/'Build.cs').write_text(code,encoding='utf8')
    csc=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    subprocess.run([str(csc),'/nologo','/target:winexe','/platform:x64','/optimize+','/debug-','/codepage:65001',
        '/win32icon:'+str(APP/'desktop/SignalDesk.ico'),'/win32manifest:'+str(APP/'desktop/windows.manifest'),
        '/out:'+str(destination),'/reference:System.dll','/reference:System.Core.dll','/reference:System.Windows.Forms.dll',
        '/reference:System.Drawing.dll','/reference:System.IO.Compression.dll',
        '/resource:'+str(archive)+',SignalDesk.Payload',str(APP/'desktop/Portable.cs'),str(target/'Build.cs')],check=True,cwd=target)
    if destination.stat().st_size<=archive.stat().st_size:raise ValueError('打包失败')
    return destination
def build(target):
    files=inventory()
    target.mkdir(parents=True,exist_ok=False)
    archive=target/'SIPL-Win64.zip'
    total=0;checks={}
    print('Verified clean inputs.',len(files),flush=True)
    with zipfile.ZipFile(archive,'x',zipfile.ZIP_DEFLATED,compresslevel=4) as z:
        for k,p in files.items():
            data=p.read_bytes()
            checks[k]=digest(data)
            z.writestr('SIPL/'+k,data,compress_type=zipfile.ZIP_STORED if p.suffix=='.sipl' else zipfile.ZIP_DEFLATED)
            total+=len(data)
        listing=(json.dumps(checks,ensure_ascii=False,sort_keys=True,indent=1)+'\n').encode()
        z.writestr('SIPL/checksums.json',listing)
        total+=len(listing)
    verified=verify_zip(archive)
    if {**checks,'checksums.json':digest(listing)}!=verified:raise ValueError('ZIP 校验失败')
    print('ZIP verified',archive.stat().st_size,flush=True)
    exe=portable(target,archive,verified,total)
    sums=''.join(sha(f)+'  '+f.name+'\n' for f in [exe,archive])
    (target/'SHA256SUMS.txt').write_text(sums,encoding='ascii')
    print(sums,flush=True)
if __name__=='__main__':
    if sys.argv[1:]==['--check']:print(len(inventory()),'files passed.')
    else:build(Path(sys.argv[1]).resolve() if len(sys.argv)==2 else HERE/'release')

