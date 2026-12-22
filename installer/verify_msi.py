"""Read-only MSI database and embedded payload verification. No installation is run."""
import ctypes as c
from ctypes import wintypes as w
from contextlib import contextmanager
from pathlib import Path
import json
import hashlib
import os
import struct
import subprocess
from zipfile import ZipFile
from make_msi import NAME, APP, UPGRADE, KEY, digest, inspect_zip, require, tag

msi=c.WinDLL('msi')
H=w.UINT
hp=c.POINTER(H)
dwordp=c.POINTER(w.DWORD)

def api(name,*args):
    function=getattr(msi,'Msi'+name)
    function.argtypes=args
    function.restype=w.UINT
    return function
close=api('CloseHandle',H)
open_db=api('OpenDatabaseW',w.LPCWSTR,w.LPCWSTR,hp)
open_view=api('DatabaseOpenViewW',H,w.LPCWSTR,hp)
execute=api('ViewExecute',H,H)
fetch=api('ViewFetch',H,hp)
get_count=api('RecordGetFieldCount',H)
get_text=api('RecordGetStringW',H,H,w.LPWSTR,dwordp)
read_stream=api('RecordReadStream',H,H,c.c_void_p,dwordp)
get_info=api('GetSummaryInformationW',H,w.LPCWSTR,H,hp)
get_property=api('SummaryInfoGetPropertyW',H,H,hp,c.POINTER(c.c_int),c.POINTER(w.FILETIME),w.LPWSTR,dwordp)

def checked(code):
    if code:
        raise OSError(code,c.FormatError(code))

@contextmanager
def handle(fn,*args):
    h=H()
    checked(fn(*args,c.byref(h)))
    try:
        yield h
    finally:
        close(h)

def records(db,query):
    with handle(open_view,db,query) as view:
        checked(execute(view,0))
        while True:
            row=H()
            result=fetch(view,c.byref(row))
            if result==259:
                break
            checked(result)
            try:
                yield row
            finally:
                close(row)

def table(db,name,columns):
    fields=','.join(f'`{name}`' for name in columns.split())
    rows=[]
    buffer=c.create_unicode_buffer(32768)
    for row in records(db,f'SELECT {fields} FROM `{name}`'):
        data=[]
        for idx in range(1,get_count(row)+1):
            size=w.DWORD(len(buffer))
            checked(get_text(row,idx,buffer,c.byref(size)))
            data.append(buffer.value)
        rows.append(tuple(data))
    return rows

def summary(db,field):
    with handle(get_info,db,None,0) as info:
        kind,num,t=H(),c.c_int(),w.FILETIME()
        text=c.create_unicode_buffer(2048)
        n=w.DWORD(len(text))
        checked(get_property(info,field,c.byref(kind),c.byref(num),c.byref(t),text,c.byref(n)))
        return text.value if kind.value==30 else num.value

def extract_stream(db,target):
    q="SELECT `Data` FROM `_Streams` WHERE `Name`='sipl.cab'"
    buf=c.create_string_buffer(1024*1024)
    count=0
    for row in records(db,q):
        count+=1
        with target.open('xb') as f:
            while True:
                size=w.DWORD(len(buf))
                checked(read_stream(row,1,buf,c.byref(size)))
                if not size.value:
                    break
                f.write(buf.raw[:size.value])
    require(count==1,'Missing or duplicate cabinet')

def long_name(n):
    return n.split(':')[0].split('|')[-1]

def check_cabinet(path,expected):
    # This package uses one self-contained CAB, with the hashed MSI IDs as
    # member names. Inspect that table before allowing an external extractor.
    with path.open('rb') as src:
        header=src.read(36)
        size,offset=struct.unpack_from('<I4xI',header,8)
        folders,count,flags=struct.unpack_from('<HHH',header,26)
        require(header[:4]==b'MSCF' and size==path.stat().st_size and flags==0 and
                count==len(expected) and offset==36+8*folders,'Unexpected cabinet layout')
        src.seek(offset)
        remaining=set(expected)
        for _ in range(count):
            length,_,folder=struct.unpack('<IIH6x',src.read(16))
            member=src.read(26)
            key=member[:25].decode('ascii')
            require(member[25:]==b'\0' and key in remaining and folder<folders and
                    length==expected[key][1],'Unexpected cabinet member')
            remaining.remove(key)
        require(not remaining,'Incomplete cabinet list')

def verify(archive,package,work):
    work=work.resolve()
    work.mkdir(parents=True,exist_ok=False)
    cabinet=work/'sipl.cab'
    with ZipFile(archive) as z:
        hashes,version=inspect_zip(z)
        for k,want in hashes.items():
            with z.open('SIPL/'+k) as src:
                require(hashlib.file_digest(src,'sha256').hexdigest()==want,'ZIP checksum mismatch: '+k)
        expected={tag('F',k):(k,z.getinfo('SIPL/'+k).file_size,sha) for k,sha in hashes.items()}
    require(len(expected)==len(hashes),'Duplicate file id')
    # The second parameter is MSIDBOPEN_READONLY.
    with handle(open_db,str(package.resolve()),None) as db:
        props=dict(table(db,'Property','Property Value'))
        require(props.get('ProductName')==NAME and props.get('ProductVersion')==version,
                'Incorrect product name or version')
        platform=summary(db,7)
        require(props.get('ProductLanguage')=='2052' and platform=='x64;2052','Wrong platform or language')
        require(not props.get('ALLUSERS') and summary(db,15)&8 and summary(db,15)&2,
                'Expected compressed per-user package without elevation')
        require(props['UpgradeCode'].strip('{}').lower()==str(UPGRADE),'Unexpected upgrade family')
        require(table(db,'Media','Cabinet LastSequence')==[('#sipl.cab',str(len(expected)))],
                'Package must carry a single embedded cabinet')
        dirs={k:(p,long_name(n)) for k,p,n in table(db,'Directory','Directory Directory_Parent DefaultDir')}
        require(dirs['SiplPrograms']==('LocalAppDataFolder','Programs') and
                dirs['SiplFolder']==('SiplPrograms',APP),'Unexpected installation directory')
        targets={k:(folder,attributes,key) for k,folder,attributes,key in
                 table(db,'Component','Component Directory_ Attributes KeyPath')}
        membership=table(db,'FeatureComponents','Feature_ Component_')
        require(len(membership)==len(targets) and all(feature=='SiplMain' and comp in targets
                for feature,comp in membership),'Feature component map mismatch')
        reg=table(db,'Registry','Registry Root Key Name Value Component_')
        require(len(reg)==len(targets),'Unexpected count of registry values')
        for ident,root,key,name,value,component in reg:
            require(root=='1' and key==KEY and name==component and value=='#1' and
                    targets[component][2]==ident and int(targets[component][1])&4,'Unexpected registry write')
        removes=table(db,'RemoveFile','Component_ FileName DirProperty InstallMode')
        require(len(removes)==len(targets) and all(not pattern and folder==targets[component][0] and mode=='2'
                for component,pattern,folder,mode in removes),'Unexpected uninstall cleanup')
        shortcuts=table(db,'Shortcut','Directory_ Name Target WkDir Icon_')
        require(len(shortcuts)==2 and {s[0] for s in shortcuts}=={'DesktopFolder','ProgramMenuFolder'},
                'Missing shortcuts')
        require(all(long_name(name)==NAME and target=='[#'+tag('F','SIPL.exe')+']' and
                    folder=='SiplFolder' and icon=='Sipl.ico' for _,name,target,folder,icon in shortcuts),
                'Incorrect shortcut')
        actions=dict(table(db,'InstallExecuteSequence','Action Sequence'))
        require({'InstallFiles','CreateShortcuts','RemoveShortcuts','RemoveFiles','RegisterProduct',
                 'RemoveExistingProducts','RemoveRegistryValues','InstallFinalize'}<=set(actions),
                'Missing standard installer actions')
        tables={r[0] for r in table(db,'_Tables','Name')}
        custom=table(db,'CustomAction','Action Type') if 'CustomAction' in tables else []
        require(not set(actions).intersection(a[0] for a in custom),'Unexpected custom action during installation')
        controls=table(db,'Control','Dialog_ Control Text')
        require(any('安装' in text for _,_,text in controls),'Missing Chinese installer UI')
        files=table(db,'File','File Component_ FileName FileSize')
        require(len(files)==len(expected),'File count mismatch')
        for fid,component,name,size in files:
            folder=targets[component][0]
            path=long_name(name)
            for _ in range(64):
                if folder=='SiplFolder':
                    break
                folder,child=dirs[folder]
                path=child+'/'+path
            else:
                raise ValueError('Invalid directory tree')
            require(expected[fid][:2]==(path,int(size)),'Incorrect MSI path/size: '+path)
        extract_stream(db,cabinet)
    check_cabinet(cabinet,expected)
    # Read cabinet members as file IDs in a fresh working directory, never invoking msiexec.
    extracted=work/'files'
    extracted.mkdir()
    subprocess.run([str(Path(os.environ['WINDIR'])/'System32'/'expand.exe'),'-F:*',str(cabinet),str(extracted)],
                   check=True,stdout=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    received={p.name.casefold():p for p in extracted.iterdir()}
    require(set(received)=={k.casefold() for k in expected},'Cabinet entry mismatch')
    for key,(filename,_,want) in expected.items():
        require(digest(received[key.casefold()])==want,'Cabinet checksum error: '+filename)
    report=dict(name=NAME,version=version,platform=platform,scope='current-user',directories=len(targets),
                files=len(expected),shortcuts=['DesktopFolder','ProgramMenuFolder'],custom_execute_actions=0,
                zip_sha256=digest(archive),msi_sha256=digest(package),verified='all cabinet files match ZIP manifest')
    (work/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False),flush=True)

if __name__=='__main__':
    import sys
    verify(*map(Path,sys.argv[1:]))
