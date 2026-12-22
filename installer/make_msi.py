"""Build a per-user, offline x64 SIPL MSI from a verified release ZIP on Windows."""
from __future__ import annotations
import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import uuid
from xml.etree import ElementTree as ET
from zipfile import ZipFile

NAME = 'SIPL'
MSI = 'SIPL-Setup-Win64.msi'
APP = 'SIPL-Public'
UPGRADE = uuid.UUID('6d208cdc-dcd0-49dd-be94-c00bb94a0ac4')
PIN = '6ac824e1642d6f7277d0ed7ea09411a508f6116ba6fae0aa5f2c7daa2ff43d31'
KEY = r'Software\SIPL\Public\Components'
TEMPLATE = 'http://schemas.microsoft.com/wix/2006/wi'
MAX_BYTES = 1_400_000_000

def require(ok, detail):
    if not ok:
        raise ValueError(detail)

def digest(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def guid(name):
    return str(uuid.uuid5(UPGRADE, name)).upper()

def tag(prefix, name):
    return prefix + hashlib.sha256(name.encode()).hexdigest()[:24]

def no_duplicates(pairs):
    data = dict(pairs)
    require(len(data)==len(pairs), 'Duplicate path in integrity manifest')
    return data

def entry_name(key):
    """Allow regular file names from the public archive, never path aliases."""
    require(type(key) is str and key.startswith('SIPL/') and len(key)<=180, 'Invalid name')
    parts = key.split('/')[1:]
    for part in parts:
        require(re.fullmatch(r'[\w.+ -]+', part, re.UNICODE) and not part.endswith((' ','.'))
                and not part.startswith(' ') and
                not re.fullmatch(r'(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?',part,re.I),
                'Unsafe Windows filename: '+key)
        require(part.encode('gbk').decode('gbk')==part, 'Unsupported installer codepage')
    return '/'.join(parts)

def inspect_zip(z):
    infos = z.infolist()
    require(0<len(infos)<30000 and sum(f.file_size for f in infos)<MAX_BYTES, 'Archive size out of range')
    names=set()
    for f in infos:
        name=entry_name(f.filename)
        require(name.casefold() not in names and not f.is_dir() and not f.flag_bits&1 and
                stat.S_IFMT(f.external_attr>>16) in (0,stat.S_IFREG) and not f.external_attr&0x400, 'Invalid entry: '+name)
        names.add(name.casefold())
    require(z.getinfo('SIPL/checksums.json').file_size<6_000_000, 'Oversized manifest')
    raw=z.read('SIPL/checksums.json')
    hashes=json.loads(raw,object_pairs_hook=no_duplicates)
    require(type(hashes) is dict and 'checksums.json' not in hashes and
            {'SIPL.exe','desktop/SignalDesk.ico','desktop_host.py','runtime/python.exe',
             'course/practice.json','00-使用说明.txt','来源与使用范围.txt','隐私说明.txt','LICENSE.txt'}<=hashes.keys(),
            'Expected a SIPL distribution')
    require(all(isinstance(v,str) and re.fullmatch('[a-f0-9]{64}',v) for v in hashes.values()),'Bad SHA-256')
    hashes['checksums.json']=hashlib.sha256(raw).hexdigest()
    require({'SIPL/'+k for k in hashes}==set(z.namelist()),'Extra or missing file in ZIP')
    require(all(not (k.casefold().startswith(('profile/','build/','qa/','owner/','console/','data/'))
        or PurePosixPath(k).name.casefold() in {'console.dat','connection.dat','privacy-v1.json','classroom.sqlite'})
        for k in hashes),'Non-distribution data')
    version=re.search(r'^SIPL (\d+\.\d+\.\d+)\s',z.read('SIPL/00-使用说明.txt').decode('utf-8-sig'))
    require(version,'No release version')
    return hashes,version[1]

def extract(package,root):
    with ZipFile(package) as z:
        hashes,version=inspect_zip(z)
        for key,want in hashes.items():
            dest=root/key
            dest.parent.mkdir(parents=True,exist_ok=True)
            require(dest.resolve()==dest,'Unexpected redirection')
            h=hashlib.sha256()
            with z.open('SIPL/'+key) as src,dest.open('xb') as dst:
                while block:=src.read(1024*1024):
                    h.update(block)
                    dst.write(block)
            require(h.hexdigest()==want,'Unverified file: '+key)
    return hashes,version

def unpack_wix(path,out):
    # Only unpack a pinned official WiX release. No global installation or downloads.
    require(digest(path)==PIN,'Expected WiX 3.14.1 wix314-binaries.zip')
    with ZipFile(path) as z:
        for info in z.infolist():
            if '/' not in info.filename and info.filename.lower().endswith(('.dll','.exe','.config','.cub')):
                z.extract(info,out)
    return out

def write_terms(target):
    paragraphs=[
        'SIPL  |  安装与使用说明',
        '此程序会安装到当前 Windows 账户的本地应用目录，并在桌面和开始菜单添加“SIPL”。已保存的学习记录与模型配置由当前 Windows 账户管理。卸载程序会保留这些记录。',
        '请使用 64 位 Windows 10 或 11，预留至少 2 GB 空间，需有 .NET Framework 4.8 和 Edge WebView2 运行时。安装包内含 Python、本地模型与课程资料。安装期间不下载组件。',
        '首次打开可先使用本机功能。在线讲解使用自己的账号和额度。改进计划首次预先勾选，确认同意后才发送统计，可取消勾选。可在设置中查看数据范围并更改选择。',
        '本完整学习包仅供非商业学习。原创程序代码采用 MIT 许可。课程、练习、模型及第三方组件按各自条款使用。MIT OpenCourseWare 材料及改编适用 CC BY-NC-SA 4.0，Rice 例题改编适用 CC BY 3.0。请保留署名、来源、许可和改编声明。',
        '完整说明见安装目录的“来源与使用范围.txt”“隐私说明.txt”和 LICENSE.txt。'
    ]
    def rtf(s):
        return ''.join(c if ord(c)<128 else '\\u'+str(ord(c) if ord(c)<32768 else ord(c)-65536)+'?' for c in s)
    doc=r'{\rtf1\ansi\ansicpg936\deff0{\fonttbl{\f0\fswiss\fcharset134 Microsoft YaHei UI;}}\uc1\pard\sa135\f0\fs19 '
    doc+=r'\b\fs23 '+rtf(paragraphs[0])+r'\b0\fs19\par '
    doc+=r'\par '.join(map(rtf,paragraphs[1:]))+r'\par}'
    target.write_text(doc,encoding='ascii')

def write_wxs(path,hashes,version,compression):
    """Use one component per directory with a per-user HKCU key path."""
    add=ET.SubElement
    wix=ET.Element('Wix',xmlns=TEMPLATE)
    product=add(wix,'Product',Id=guid('version/'+version),Name=NAME,Language='2052',Codepage='936',Version=version,
                Manufacturer='SIPL contributors',UpgradeCode=str(UPGRADE).upper())
    add(product,'Package',InstallerVersion='500',Compressed='yes',InstallScope='perUser',
        InstallPrivileges='limited',SummaryCodepage='936',Description=NAME+' '+version)
    add(product,'MajorUpgrade',Schedule='afterInstallInitialize',DowngradeErrorMessage='已安装更新版本的 SIPL。')
    # Both installers use the same Windows shortcut name starting with 2.0.1.
    other=add(product,'Upgrade',Id='BAFD9350-B01A-45A3-8B29-D75F3CE36655')
    add(other,'UpgradeVersion',Minimum='2.0.1',IncludeMinimum='yes',OnlyDetect='yes',Property='SIPL_OTHER_INSTALL')
    add(product,'Condition',Message='此账户已安装来自其他渠道的 SIPL。请用原渠道的安装包更新，以免覆盖现有快捷方式。').text='Installed OR NOT SIPL_OTHER_INSTALL'
    add(product,'Media',Id='1',Cabinet='sipl.cab',EmbedCab='yes',CompressionLevel=compression)
    add(product,'Icon',Id='Sipl.ico',SourceFile=r'payload\desktop\SignalDesk.ico')
    add(product,'Property',Id='ARPPRODUCTICON',Value='Sipl.ico')
    add(product,'Property',Id='ARPURLINFOABOUT',Value='https://evernal66-ship-it.github.io/SIPL/')
    add(product,'Condition',Message='请在 64 位 Windows 10 或 11 上安装。').text=(
        'Installed OR VersionNT64')
    root=add(product,'Directory',Id='TARGETDIR',Name='SourceDir')
    add(root,'Directory',Id='DesktopFolder')
    add(root,'Directory',Id='ProgramMenuFolder')
    local=add(root,'Directory',Id='LocalAppDataFolder')
    programs=add(local,'Directory',Id='SiplPrograms',Name='Programs')
    base=add(programs,'Directory',Id='SiplFolder',Name=APP)
    feature=add(product,'Feature',Id='SiplMain',Title=NAME,Level='1',Absent='disallow')
    groups=defaultdict(list)
    for key in sorted(hashes):
        groups[str(PurePosixPath(key).parent)].append(key)
    directories={'.':base}
    def directory(folder):
        if folder not in directories:
            p=PurePosixPath(folder)
            directories[folder]=add(directory(str(p.parent)),'Directory',Id=tag('D',folder),Name=p.name)
        return directories[folder]
    for folder in list(groups):
        directory(folder)
    for folder,node in directories.items():
        component=tag('C',folder)
        add(feature,'ComponentRef',Id=component)
        c=add(node,'Component',Id=component,Guid=guid('folder/'+folder),Win64='yes')
        add(c,'RegistryValue',Root='HKCU',Key=KEY,Name=component,Type='integer',Value='1',KeyPath='yes')
        add(c,'RemoveFolder',Id=tag('R',folder),On='uninstall')
        for key in groups[folder]:
            add(c,'File',Id=tag('F',key),Name=PurePosixPath(key).name,
                Source='payload\\'+key.replace('/','\\'),DiskId='1',Vital='yes')
        if folder=='.':
            for loc in ('DesktopFolder','ProgramMenuFolder'):
                add(c,'Shortcut',Id='Sipl'+loc,Directory=loc,Name=NAME,Target='[#'+tag('F','SIPL.exe')+']',
                    WorkingDirectory='SiplFolder',Icon='Sipl.ico',IconIndex='0',Description='SIPL · 信号处理与 AI 教学')
    add(product,'UIRef',Id='WixUI_Minimal')
    add(product,'WixVariable',Id='WixUILicenseRtf',Value='terms.rtf')
    ET.indent(wix)
    ET.ElementTree(wix).write(path,encoding='utf-8',xml_declaration=True)

def build(args):
    src=args.archive.resolve(strict=True)
    out=args.output.resolve()
    require(not out.exists(), 'Please choose a new output directory')
    if args.sha256:
        require(digest(src)==args.sha256.lower(), 'Release ZIP checksum mismatch')
    out.mkdir(parents=True)
    sdk=unpack_wix(args.wix.resolve(strict=True),out/'tools')
    hashes,version=extract(src,out/'payload')
    print('Verified ZIP',version,len(hashes),'files including manifest',flush=True)
    write_wxs(out/'sipl.wxs',hashes,version,args.compression)
    write_terms(out/'terms.rtf')
    tmp=out/'tmp'
    tmp.mkdir()
    opts=dict(cwd=out,env={**os.environ,'TEMP':str(tmp),'TMP':str(tmp),'WIX_TEMP':str(tmp)},check=True,
              creationflags=subprocess.CREATE_NO_WINDOW)
    subprocess.run([sdk/'candle.exe','-nologo','-arch','x64','sipl.wxs'],**opts)
    subprocess.run([sdk/'light.exe','-nologo','-cultures:zh-cn','-ext',sdk/'WixUIExtension.dll',
                    '-spdb','-sval','-out',MSI,'sipl.wixobj'],**opts)
    print('MSI created, verifying embedded cabinet...',flush=True)
    from verify_msi import verify
    verify(src,out/MSI,out/'verification')
    value=digest(out/MSI)+'  '+MSI+'\n'
    (out/'MSI-SHA256.txt').write_text(value,encoding='ascii')
    print(value.strip(),flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    parser.add_argument('wix',type=Path,help='Official WiX 3.14.1 wix314-binaries.zip')
    parser.add_argument('output',type=Path,help='Use a fresh, short path')
    parser.add_argument('--sha256',help='Expected release ZIP SHA-256')
    parser.add_argument('--compression',choices=('mszip','high'),default='mszip',
                        help='MSZIP is faster. High uses slower LZX compression.')
    build(parser.parse_args())
