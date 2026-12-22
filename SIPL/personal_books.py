"""使用 Windows 本地 PDF 渲染和 OCR。只在用户主动导入后创建本机教材。"""
from __future__ import annotations
from pathlib import Path
import hashlib,io,json,threading,re,subprocess,os,shutil,zipfile,uuid
import numpy as np
from fastapi import HTTPException,Request
from urllib.parse import unquote
import knowledge as kb

MAX_PDF=256*1024**2
HELPER=kb.ROOT/'desktop'/'PdfImport.exe'
def digest(b):return hashlib.sha256(b).hexdigest()
def encode(obj):return json.dumps(obj,ensure_ascii=False,separators=(',',':')).encode('utf8')
def images_for(path):
    return path.with_suffix('.pages')
def book_name(value):
    title=unquote(value,encoding='utf8',errors='replace').strip()
    if (not title or len(title)>60 or re.search(r'sk-[a-z0-9_-]{8,}|[\\/:*?"<>|\x00-\x1f]',title,re.I)):
        raise HTTPException(400,'请给本书填写一个不含特殊符号的简短名称，最多 60 字。')
    return title
def write_index(target,book,code,total,title,pages,report):
    docs={};rows=[];index=[];vec=[];images=[];recognized=0
    for p in range(1,total+1):
        f=pages/f'{p:04d}.jpg'
        data=f.read_bytes()
        if not 100<len(data)<=7_000_000 or data[:2]!=b'\xff\xd8':raise ValueError()
        images.append(digest(data))
        text=(pages/f'{p:04d}.txt').read_text('utf-8-sig',errors='replace').strip()
        if len(text)>24000:raise ValueError()
        if text:recognized+=1
        head=next((t for t in text.splitlines() if len(t.strip())>=4),'')[:47]
        label=f'{title} · 第 {p} 页'
        body=text or '此页没有识别出文字，请查看原图。'
        rows.append(dict(id=f'{code}.{p}',group='book',title=label,locator=f'本机 PDF · 第 {p}/{total} 页',
                 body=body,doc=code,page=p,end=p,topic=title+' '+head,hint='',method='',verdict='',
                 quick=p==1,note='本机导入的 PDF。识别文字用于定位，公式、表格、下标、题号和单位请查原页。',refs=[],source=''))
        for j,pos in enumerate(range(0,max(1,len(body)-48),280)):
            part=title+'。'+body[pos:pos+328]
            if len(index)>=48000:raise ValueError()
            index.append(dict(row=p-1,chunk=j,text=part))
            vec.append(kb.encode(part).astype(np.float32))
        report(stage='索引',done=p,total=total)
    docs[code]=dict(title=title,pages=total,images=images,origin='本机添加 · Windows PDF 与 OCR · 仅供个人学习',source='')
    content=encode(dict(rows=rows,index=index))
    buf=io.BytesIO()
    matrix=np.stack(vec)
    if matrix.shape!=(len(index),512) or not np.allclose(np.linalg.norm(matrix,axis=1),1,atol=1e-4):raise ValueError()
    np.save(buf,matrix,allow_pickle=False)
    vectors=buf.getvalue()
    meta=encode(dict(schema=1,weight=kb.SIG,tokenizer=kb.TOK,records=digest(content),vectors=digest(vectors),documents=docs,
                     pages=total,items=total,passages=len(index),pdf=book,recognized=recognized))
    if len(content)>85_000_000:raise ValueError()
    # 部分文件没有 .sipl 后缀，永远不会被自动加载。
    tmp=target.with_suffix('.building')
    with zipfile.ZipFile(tmp,'x',zipfile.ZIP_DEFLATED,compresslevel=2) as z:
        z.writestr('catalog.json',meta)
        z.writestr('records.json',content)
        z.writestr('vectors.npy',vectors,compress_type=zipfile.ZIP_STORED)
    with zipfile.ZipFile(tmp) as z:
        if z.testzip() is not None:raise ValueError()
    tmp.rename(target)
    return recognized

class LocalBooks:
    def __init__(self,root,shelf):
        self.root=Path(root)/'books'
        self.shelf=shelf
        self.lock=threading.RLock()
        self.snapshot=dict(running=False,stage='',message='',done=0,total=0)
        self.proc=None
    def info(self):
        with self.lock:return dict(self.snapshot,available=HELPER.is_file())
    def report(self,**value):
        with self.lock:self.snapshot.update(value)
    def begin(self,title):
        with self.lock:
            if self.snapshot['running']:raise HTTPException(409,'已有教材正在处理。请等本次完成。')
            if not HELPER.is_file():raise HTTPException(409,'未找到本机 PDF 组件，请核对发行文件。')
            self.snapshot=dict(running=True,stage='准备',message='',done=0,total=0,title=title,first='')
    def enqueue(self,content):
        title=self.snapshot['title']
        book=digest(content)
        short=book[:16]
        code='u'+short
        self.root.mkdir(parents=True,exist_ok=True)
        if self.root.is_symlink():raise HTTPException(400,'教材目录异常，未写入。')
        if code in self.shelf.get().docs:
            self.report(running=False,stage='已收录',message='同一份 PDF 已在资料库中，无需重复导入。',first=code+'.1')
            return
        if shutil.disk_usage(self.root).free<len(content)+400*1024**2:
            raise HTTPException(409,'磁盘剩余空间不足，请为原页和索引预留足够空间。')
        folder=self.root/short
        folder.mkdir(exist_ok=True)
        if folder.is_symlink():raise HTTPException(400,'教材目录异常。')
        src=folder/'source.pdf'
        if not src.exists():
            with src.open('xb') as out:out.write(content)
        elif src.is_symlink() or src.stat().st_size!=len(content) or digest(src.read_bytes())!=book:
            raise HTTPException(409,'本地教材文件与导入内容不一致，未覆盖原文件。')
        target=folder/(uuid.uuid4().hex[:12]+'.sipl')
        pages=images_for(target);pages.mkdir()
        threading.Thread(target=self.convert,args=(src,book,target,pages,title,code),daemon=True).start()
    def convert(self,src,book,target,pages,title,code):
        error='本机 PDF 处理未完成。请确认文件能正常打开且没有加密，或检查 Windows OCR 语言包与磁盘空间。'
        try:
            self.report(stage='原页与文字识别')
            with subprocess.Popen([str(HELPER),str(src),str(pages)],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL,encoding='utf-8-sig',errors='replace',creationflags=subprocess.CREATE_NO_WINDOW) as proc:
                self.proc=proc
                done=0;total=0;success=False
                for raw in proc.stdout:
                    line=raw.strip()
                    if re.fullmatch(r'TOTAL [0-9]+',line):
                        total=int(line[6:])
                        if not 1<=total<=1500:
                            proc.terminate();raise ValueError()
                        self.report(total=total)
                    if re.fullmatch(r'PAGE [0-9]+',line):
                        done=int(line[5:])
                        self.report(done=done)
                    if line.startswith('ERROR ') and re.fullmatch(r'[\u4e00-\u9fffA-Za-z0-9 ，、。（）]+',line[6:]):error=line[6:150]
                    if line=='DONE':success=True
                if proc.wait()!=0 or done!=total or not success or not 1<=total<=1500:raise ValueError()
            self.proc=None
            self.report(stage='索引',done=0)
            error='原页已生成，但未能建立可用的本地检索索引。请检查磁盘空间与 BGE 模型文件。'
            recognized=write_index(target,book,code,total,title,pages,self.report)
            self.shelf.reload()
            if code not in self.shelf.get().docs:raise ValueError()
            self.report(running=False,stage='完成',first=code+'.1',message=f'已收录 {total} 页，其中 {recognized} 页识别到可检索文字。请以原图核对公式。')
        except Exception:
            self.report(running=False,stage='未完成',message=error+' 已生成的本地文件保留在 data/books 中。')
        finally:self.proc=None
    def close(self):
        p=self.proc
        if p is not None and p.poll() is None:
            try:p.terminate()
            except OSError:pass

def mount(app):
    @app.get('/api/library/import')
    def status():
        obj=getattr(app.state,'books',None)
        return obj.info() if obj else dict(available=False,running=False)
    @app.post('/api/library/import')
    async def upload(request:Request):
        obj=getattr(app.state,'books',None)
        if not obj or request.headers.get('x-personal-library')!='keep-local-pdf' or request.headers.get('content-type')!='application/pdf':
            raise HTTPException(400,'请从资料库选择本机 PDF 并确认保存。')
        title=book_name(request.headers.get('x-book-title',''))
        obj.begin(title)
        try:
            payload=bytearray()
            async for block in request.stream():
                if len(payload)+len(block)>MAX_PDF:raise HTTPException(413,'PDF 太大，一份最多 256 MiB。')
                payload.extend(block)
            if len(payload)<50 or not payload.startswith(b'%PDF-'):raise HTTPException(400,'请选择普通 PDF 文件。')
            from starlette.concurrency import run_in_threadpool
            await run_in_threadpool(obj.enqueue,payload)
        except BaseException as exc:
            obj.report(running=False,stage='未完成',message='文件未能完成导入，请核对文件格式和目录写入权限。')
            if isinstance(exc,HTTPException):raise
            raise HTTPException(409,'本机写入失败。请核对磁盘空间和权限。') from None
        return obj.info()

