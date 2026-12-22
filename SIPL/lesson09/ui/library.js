'use strict'
const library = (() => {
  let meta, group='', query='', offset=0, serial=0, record, reader, priorScroll=0
  let section='main',volume=1,chapter=0,activeDoc='',savedIndex=false
  const positions=new Map()
  const batch=16
  const paths=id=>'#library/'+encodeURIComponent(id)
  const groupName=key=>meta.groups.find(v=>v.id===key)?.label||'课程资料'
  const dropId=()=>location.hash.split('/')[1]||''
  const link=(r,c='libRef')=>`<a class="${c}" href="${paths(r.id)}"><strong>${esc(r.title)}</strong><small>${esc(r.locator)}</small></a>`
  function scope(){
    const n=g=>meta.groups.find(v=>v.id===g)?.count||0
    return `<details class="libScope"><summary>收录范围、版本与授权</summary>
      <div><b>郑君里《信号与系统》</b>　以高等教育出版社第 3 版目录为主线，覆盖 12 章、116 节。每节包括原创讲解、例题及自测，每章另配一道综合例题。${meta.personal?'评注对应第 2 版，按主题关联，页码不等同于第 3 版。已收入《教与写的记忆——信号与系统评注》321 页原图和本地文字检索。':''}</div>
      <div><b>奥本海姆《信号与系统》</b>　按 Pearson 英文第 2 版的 11 章做主题对照。MIT 1982 年版指定阅读的页码单列。两套教材均未收录整本正文及原书全部例题。</div>
      <div><b>MIT 公开课</b>　${n('mit')} 讲，${n('lessonpage')} 页讲义有逐页中文导读，${n('translated')} 道中文编译题，保留原题号、题图、原解页和来源。中文题意和解题方法为学习整理，原始扫描页为英文。Alan V. Oppenheim, Signals and Systems, MIT OpenCourseWare, Massachusetts Institute of Technology。课程原作及其改编材料按 CC BY-NC-SA 4.0 署名、非商业使用、相同方式共享。许可见 https://creativecommons.org/licenses/by-nc-sa/4.0/</div>
      <div>${meta.has_exam?'福州大学期末 B 卷共 9 页，含 21 道独立复算和卷面差异说明。':''}${meta.personal?'本机评注仅供个人学习。':''}自动识别的文字只用来定位，符号、数值与图形请查原页。所有检索仅在本机执行。</div>
      <div>资料经过分段，用 BGE 模型为每段计算一个 512 维向量。题号先直接定位，普通提问用语义和关键词检索，优先推荐郑君里主线的相关小节。共 ${meta.passages.toLocaleString()} 个片段。</div></details>`
  }

  const routes={main:['郑君里《信号与系统》','第三版目录 · 每节都有中文讲解、原创例题和变式自测。'],
   comment:['教与写的记忆','郑君里《信号与系统评注》· 对照第二版。检索页码按 PDF 物理页计。'],
   exam:['期末 B 卷','福州大学 2021–2022 学年第一学期 · 9 页原卷 · 21 道复算。先试做，再核对原卷答案。'],
   opp:['奥本海姆《信号与系统》','按英文第二版的 11 章做中文主题对照，关联 MIT 课程。'],
   mit:['MIT 公开课','奥本海姆 · 26 讲，每页有中文导读，可以对照英文原页。'],
   translated:['MIT 中文习题','保留原题号、题图和解答页。先读中文题意，再看提示或解题过程。'],
   book:['本机 PDF','在这台电脑上添加你有权使用的教材。建立索引后，可以按书名和页码提问。'],
   all:['全部资料','按章节、题号或知识点查找，优先显示主教材的相关章节。']}
  function remember(){
    if(!$('#page .libPage'))return
    if(activeDoc){
      const sheet=$('.libSheet')
      positions.set(activeDoc,{read:reader?{...reader}:null,scroll:window.scrollY,left:sheet?.scrollLeft||0,top:sheet?.scrollTop||0,
                                expanded:Array.from(page.querySelectorAll('details')).map(item=>item.open)})
      if(positions.size>50)positions.delete(positions.keys().next().value)
    }else{
      priorScroll=window.scrollY
      savedIndex=true
    }
  }
  function highlight(k){
    for(const el of document.querySelectorAll('[data-shelf]')){
      if(el.dataset.shelf==='comment')el.hidden=!meta.personal
      if(el.dataset.shelf==='exam')el.hidden=!meta.has_exam
      if(el.dataset.shelf===k)el.setAttribute('aria-current','page')
      else el.removeAttribute('aria-current')
    }
  }
  function outline(){
    const upper=volume===1
    const all=meta.outline||[]
    const volumes=all.slice(upper?0:6,upper?6:12)
    const num=upper?0:6
    if(!volumes.length)return '<div class="box">未能载入章节，请检查公开课程文件。</div>'
    return `<div class="volumes" aria-label="选择册次">${['上册','下册'].map((v,i)=>`<button data-volume="${i+1}" aria-pressed="${volume===i+1}">${v}</button>`).join('')}<span>${upper?'第 1 至 6 章　·　66 节':'第 7 至 12 章　·　50 节'}</span></div>
      <div class="toc box">${volumes.map((v,i)=>`<details data-chapter="${num+i+1}" ${chapter===num+i+1?'open':''}>
       <summary><span>第 ${num+i+1} 章</span><b>${esc(v.title)}</b><small>${v.sections.length} 节</small>${arrow}</summary>
       <div class="topicRows">${v.sections.map(x=>`<a href="${paths(x.id)}"><span>${esc(x.title)}</span>${arrow}</a>`).join('')}
        <a class="chapterExample" href="${paths(v.id)}">本章综合例题 ${right}</a>
       </div></details>`).join('')}</div>`
  }
  function changeShelf(k){
    if(!routes[k])return
    remember()
    section=k;query='';offset=priorScroll=0;savedIndex=false
    group=['main','all'].includes(k)?'':k
    if(location.hash!=='#library')history.pushState({},'','#library')
    lastLibrary='#library'
    show().catch(e=>notify(e.message))
  }
  function catalogFilter(){
    const data=section==='all'?meta.groups:section==='mit'?meta.groups.filter(x=>['mit','lessonpage','mitp','mits','mitpage'].includes(x.id)):[]
    if(!data.length)return ''
    return `<select aria-label="资料类别" id="scopePick">${section==='all'?'<option value="">全部分类</option>':''}${data.map(x=>`<option value="${x.id}" ${x.id===group?'selected':''}>${esc(x.label)}（${x.count}）</option>`).join('')}</select>`
  }
  async function render(){
    const self=++serial
    clearTimeout(poll)
    page.innerHTML='<div class="box">正在本地读取资料目录…</div>'
    let response
    try{response=await api('library')}
    catch(e){if(self===serial&&view()==='library')unavailable('资料库未能载入。'+e.message);return}
    if(self!==serial||view()!=='library')return
    meta=response
    const p=dropId()
    activeDoc=p;reader=null
    highlight(section)
    if(p){
      if(!/^[a-z0-9_.-]+$/.test(p))return unavailable('题号格式不正确。')
      try{
        const item=await api('library/card/'+p)
        if(self!==serial||view()!=='library')return
        record=item
        const kind=({zheng:'main',section:'main',lessonpage:'mit',mitp:'mit',mits:'mit',mitpage:'mit'})[item.group]||item.group
        highlight(kind)
        if(kind==='main'&&section==='main'&&!query){
          const n=item.chapter||Number(item.id.slice(1))
          if(n>0){chapter=n;volume=n>6?2:1}
        }
        article(item)
      }catch(e){if(self===serial&&view()==='library')unavailable(e.message)}
      return
    }
    record=null
    const [name,desc]=routes[section]
    const promptText=({main:'查小节、知识点或题号，例如 2.7、采样定理、P4.2',comment:'输入评注第 78 页，或要查找的内容',exam:'输入题号或知识点，例如选择第 9 题',translated:'查题号，例如 P4.2',mit:'输入第 4 讲、知识点或页码',book:'输入已导入的书名、页码或关键词'})[section]||'输入编号、书名或知识点'
    page.innerHTML=`<section class="libPage">
      <div class="libTop"><div><h1>${name}</h1><p class="description">${desc}</p></div>
      ${section==='main'?'<span class="libCount">12 章　·　116 节</span>':section==='all'?`<span class="libCount">${meta.documents} 份资料 · ${meta.pages} 页原图</span>`:''}</div>
      ${meta.notes.map(t=>' <p class="libWarn">'+esc(t)+'</p>').join('')}
      ${section==='book'?bookTools():''}
      ${section==='book'&&!meta.books.length?'':`<section class="libFinder">
      <form id="libFind">${catalogFilter()}<input type="search" id="libInput" maxlength="180" aria-label="搜索题号或知识点" placeholder="${esc(promptText)}" value="${esc(query)}"><button type="submit" class="go">搜索 ${right}</button></form></section>`}
      <div class="libStack"><div id="libList" aria-live="polite"></div>${scope()}</div></section>`
    if(section==='book'){ $('#bookPane').open=true;monitor() }
    if(section!=='book'||meta.books.length)await list()
    if(view()==='library'&&!dropId())window.scrollTo(0,savedIndex?priorScroll:0)
  }
  function unavailable(t){page.innerHTML=`<section class="box"><a href="#library" class="link">← 返回资料目录</a><p class="topgap">${esc(t)}</p></section>`}
  function pager(limit){
    if(limit<=batch)return ''
    return `<div class="libPages"><button data-step="-1" ${offset?'':'disabled'}>← 上一页</button><span>${1+offset/batch} / ${Math.ceil(limit/batch)}</span><button data-step="1" ${offset+batch<limit?'':'disabled'}>下一页 →</button></div>`
  }
  async function list(){
    const el=$('#libList'),self=++serial
    if(!el)return
    if(section==='main'&&!query){
      el.innerHTML=outline()
      return
    }
    el.innerHTML='<div class="box">正在查找…</div>'

    try{
      const result=await api('library/search',{query,group,offset,limit:batch})
      if(self!==serial||!el.isConnected)return
      const name=query?'搜索结果':group?groupName(group):'课程精选'
      const rows=result.results.map(r=>`<a class="libRow" href="${paths(r.id)}">
        <div><span>${esc(r.locator)}</span>${r.exact?'<b>精确命中</b>':r.cosine!=null?'<span>语义相似度 '+r.cosine.toFixed(3)+'</span>':''}</div>
        <h3>${esc(r.title)}</h3>${r.preview?`<p>${esc(r.preview)}${r.preview.length>=96?'…':''}</p>`:''}</a>`).join('')
      el.innerHTML=`<div class="libResults"><h2>${esc(name)}</h2><span>${esc(result.mode)}　·　${result.total} 条</span>${query?'<button data-reset="1">返回目录</button>':''}</div>
       ${query?'<p class="libQ">“'+esc(query)+'”　·　语义相似度只用于排序。</p>':''}
       ${rows?'<div class="libRows">'+rows+'</div>':'<div class="box">没有匹配的资料。可更换关键词、核对题号或清除分类筛选。</div>'}${pager(result.total)}`
    }catch(e){if(el.isConnected&&self===serial)el.textContent=e.message}
  }
  function article(r){
    const original=r.doc_info
    const raw=['comment','mitpage','book'].includes(r.group)
    const isTest=['translated','exam','zheng','section','lessonpage'].includes(r.group)
    const official=r.solution_doc_info
    const children=r.refs.filter(v=>v.group==='translated')
    const references=r.refs.filter(v=>v.group!=='translated'&&v.group!=='section'&&!(original&&v.group==='comment'))
    const chapters=r.refs.filter(v=>v.group==='section')
    const sequence=r.group==='section'?`<div class="sectionSequence">${r.prev?`<a href="${paths(r.prev)}">← 上一节 ${esc(r.prev.slice(1))}</a>`:''}${r.next?`<a href="${paths(r.next)}">下一节 ${esc(r.next.slice(1))} →</a>`:''}</div>`:''
    const isCore=['zheng','section'].includes(r.group)
    const panel=r.group==='section'?`<h3>学习目标</h3><p class="libBody">${esc(r.goal)}</p><h3>基本原理</h3><p class="libBody">${esc(r.idea)}</p><section class="exampleQ"><h3>自编例题</h3><p class="libBody">${esc(r.question)}</p></section>`:''
    const badge=r.group==='translated'?'中文题意':r.group==='exam'?'按原卷整理':r.group==='zheng'?'原创例题':'中文导读'
    const note=r.group==='mitpage'?'下方可查英文原页。习题及原解页会列出对应题号，点击可读中文题意和方法。':r.note
    page.innerHTML=`<div class="libPage">
      <div class="libCrumb"><a href="#library">← 返回资料目录</a><span>${esc(groupName(r.group))}</span>${sequence}</div>
      <div class="libGrid libDetail"><div class="libStack">
       <article class="box libArticle"><div class="libMeta">${esc(r.locator)}</div><h1>${esc(r.title)}</h1>
        ${panel?panel:!raw?`<h3>${badge}</h3><div class="libBody">${esc(r.body)}</div>`:r.group==='mitpage'?`<div class="libBody">${esc(r.note)}</div>`:''}
        ${isTest?`<div class="libActions"><button class="light" data-teach="hint">让老师提示一步</button><button class="go" data-teach="full">让老师完整讲解</button></div>`:''}
        ${r.hint?`<details class="libFold"><summary>先看一步提示</summary><div class="libBody">${esc(r.hint)}</div></details>`:''}
        ${r.method?`<details class="libFold" ${isTest&&r.group!=='lessonpage'?'':'open'}><summary>${r.group==='exam'?'查看复算与卷面差异':r.group==='lessonpage'?'本页示例与推演':'查看中文解法与核对方法'}</summary>
         ${r.verdict?'<p class="libWarn">'+esc(r.verdict)+'</p>':''}<div class="libBody">${esc(r.method)}</div></details>`:''}
        ${r.group==='section'?`<section class="selfCheck"><h3>变式自测</h3><div class="libBody">${esc(r.check)}</div><details class="libFold"><summary>核对自测答案</summary><div class="libBody">${esc(r.answer)}</div></details></section>`:''}
        ${note?`<details class="libFold" ${r.group==='opp'?'open':''}><summary>${r.group==='zheng'?'查看本章节名与版本':'资料说明'}</summary><div class="libSmall">${esc(note)}</div></details>`:''}
        ${raw?`<details class="libFold"><summary>查看原页识别文字 · 仅供检索</summary><div class="libSmall" lang="${r.group==='mitpage'?'en':'zh-CN'}">${esc(r.body)}</div></details>`:''}
       </article>
       ${chapters.length?`<section class="box"><h2>逐节讲解</h2><div class="topicRows">${chapters.map(x=>`<a href="${paths(x.id)}">${esc(x.title)}${arrow}</a>`).join('')}</div></section>`:''}
       ${children.length?`<section class="box"><h2>本讲中文习题 · ${children.length}</h2>${children.map(t=>link(t)).join('')}</section>`:''}
       ${original?`<section id="libReader" class="box"><div class="libDoc"><h2>${isCore?'第二版评注 · 主题对照':'核对原页'}</h2><div><button class="light" data-sheet="main">${official?'习题原页':'回到所引页'}</button>${official?'<button class="light" data-sheet="solution">原解答页</button>':''}</div></div><div id="reader"></div></section>`:''}
       ${scope()}</div>
       <aside class="libStack"><section class="box"><h2>对照阅读</h2>
       ${original?`<button class="libJump" data-sheet="main">${isCore?'查看评注':'查看原图'}　·　第 ${r.page}${r.end!==r.page?'–'+r.end:''} 页 ↓</button>`:''}
       ${official?`<button class="libJump" data-sheet="solution">查看原解　·　第 ${r.solution_page} 页 ↓</button>`:''}
       ${references.map(x=>link(x)).join('')}
       <a href="#ask" class="libJump">向 AI 教师提问 →</a></section>
       <section class="box libOrigin"><h3>出处与版本</h3><p>${esc(isCore?'郑君里《信号与系统》第 3 版目录':original?.title||'教材目录与主题对照')}</p><p>${esc(isCore?'自编讲解与例题。'+(original?'下方原图来自用户提供的第 2 版评注，仅按主题对照。':''):original?.origin||'按已核对的公开目录编写中文导读')}</p>
       ${r.source||original?.source?`<details><summary>查阅来源网址</summary><p class="selectUrl">${esc(r.source||original.source)}</p></details>`:''}</section></aside></div></div>`
    const previous=positions.get(r.id)
    if(original&&previous?.read)displayPage(previous.read.sheet,previous.read.n,previous.read.zoom)
    else if(original)displayPage('main',r.page)
    if(previous)page.querySelectorAll('details').forEach((el,i)=>el.open=previous.expanded[i]??el.open)
    if(previous&&original){
      const img=$('.libImage')
      img.addEventListener('load',()=>{
        if(!img.isConnected)return
        img.closest('.libSheet').scrollTo(previous.left,previous.top)
        window.scrollTo(0,previous.scroll)
      },{once:true})
    }
    window.scrollTo(0,previous?.scroll||0)
  }
  function displayPage(sheet,n,zoom=1){
    const r=record,solution=sheet==='solution',doc=solution?r.solution_doc:r.doc,inf=solution?r.solution_doc_info:r.doc_info
    if(!doc||!inf||!Number.isInteger(n)||n<1||n>inf.pages)return notify('请输入 1 至 '+(inf?.pages||0)+' 之间的页码。')
    reader={sheet,n,zoom}
    const target=$('#reader')
    const onPage=r.reading?.[doc]?.[n]||[]
    const zh=onPage.find(t=>t.group==='lessonpage')
    const help=zh&&r.group==='lessonpage'&&r.id===zh.id?'':zh?`<section class="readingHelp" aria-live="polite">
      <div class="libMeta">本页中文导读　·　第 ${n} 页</div>
      <h3>${esc(zh.title)}</h3><p class="libBody">${esc(zh.intro)}</p>
      ${zh.example?`<p class="libBody"><b>示例与推演　</b>${esc(zh.example)}</p>`:''}
      <a href="${paths(zh.id)}">单独阅读本页 →</a></section>`:
      onPage.length?`<section class="readingHelp"><b>${solution?'本页开始的题解':'本页涉及的题目'} · 中文版</b>
      ${onPage.map(t=>`<a href="${paths(t.id)}">${esc(t.title)} →</a>`).join('')}</section>`:''
    
    target.innerHTML=`<p class="libSmall">${esc(inf.title)}　·　PDF 物理页</p>
      <div class="readerBar"><button data-turn="-1" ${n===1?'disabled':''}>← 上一页</button>
      <form id="pageJump"><input id="pageNum" type="number" value="${n}" required min="1" max="${inf.pages}" aria-label="跳转到页码"> / ${inf.pages}<button type="submit">跳转</button></form>
      <button data-turn="1" ${n>=inf.pages?'disabled':''}>下一页 →</button>
      <button data-enlarge="1">${zoom>1?'适应宽度':'放大原图'}</button></div>
      ${help}<div class="libSheet"><img class="libImage" style="width:${zoom*100}%" alt="${esc(inf.title)} 第 ${n} 页"></div>`
    const img=target.querySelector('img')
    img.onerror=()=>{if(img.isConnected)img.parentNode.textContent='原页读取或校验失败。请检查资料文件。'}
    img.src='/api/library/image/'+encodeURIComponent(doc)+'/'+n
  }
  async function jump(action,id){
    const obj=record
    if(!obj||streaming)return notify('请等老师回答完上一问。')
    remember()
    depth=action;usePrior=useCard=false;useRecording=false
    history.pushState({},'','#ask')
    window.scrollTo(0,0)
    await send((action==='hint'?'只提示一步，':'完整讲解，')+obj.title,false,true,id)
  }
  function start(q,g=''){
    query=q.trim();offset=priorScroll=0;group=g;if($('#libInput'))$('#libInput').value=query;list()
    $('.libFinder')?.scrollIntoView({block:'nearest'})
  }
  document.addEventListener('click',e=>{
    if(view()==='library'&&e.target.closest('a'))remember()
  },true)
  document.addEventListener('change',e=>{
    if(view()==='library'&&e.target.id==='scopePick')start($('#libInput').value,e.target.value)
  })
  document.addEventListener('toggle',e=>{
    if(view()!=='library'||!e.target.dataset.chapter)return
    const n=Number(e.target.dataset.chapter)
    if(e.target.open){
      chapter=n
      for(const part of page.querySelectorAll('[data-chapter]'))if(part!==e.target)part.open=false
    }else if(chapter===n)chapter=0
  },true)
  document.addEventListener('submit',e=>{
    if(view()!=='library')return
    if(e.target.id==='addBook'){e.preventDefault();submitPdf();return}
    if(e.target.id==='libFind'){e.preventDefault();start($('#libInput').value,group)}
    if(e.target.id==='pageJump'){e.preventDefault();displayPage(reader.sheet,$('#pageNum').valueAsNumber,reader.zoom)}
  })
  document.addEventListener('click',e=>{
    if(view()!=='library')return
    if(e.target.closest('.libRow'))priorScroll=window.scrollY
    const b=e.target.closest('button')
    if(!b)return
    const d=b.dataset
    if(d.shelf!=null)return changeShelf(d.shelf)
    if(d.volume){volume=Number(d.volume);chapter=0;return list()}
    if(d.ex!=null)return start(d.ex)
    if(d.group!=null)return start('',d.group)
    if(d.reset)return start('',group)
    if(d.step){offset=Math.max(0,offset+batch*Number(d.step));list();$('#libList').scrollIntoView({block:'start'});return}
    if(d.teach)return jump(d.teach,record.id).catch(e=>notify(e.message))
    if(d.sheet){
      displayPage(d.sheet,d.sheet==='solution'?record.solution_page:record.page)
      $('#libReader').scrollIntoView({block:'start'})
    }
    if(d.turn){displayPage(reader.sheet,reader.n+Number(d.turn),reader.zoom);$('#libReader').scrollIntoView({block:'start'})}
    if(d.enlarge)displayPage(reader.sheet,reader.n,reader.zoom>1?1:1.7)
  })
  let poll=0
  function leave(){++serial;clearTimeout(poll)}
  function bookTools(){
    return `<details class="importBook" id="bookPane"><summary>添加本机教材 PDF${meta.books.length?'　·　已补入 '+meta.books.length+' 份':''}</summary>
      <p>有授权使用的电子教材时，在这里加入。会在本机 data/books 中保存原 PDF、页图、文字和向量。请使用无密码 PDF，最多 256 MiB、1,500 页。大文件需要几分钟，请保持 SIPL 打开。</p>
      <p>自动识别用于找页。新增 PDF 中的公式请核对原图，外文原页不会自动翻译。内置 MIT 习题已另配中文题解。</p>
      <form id="addBook"><label>本机书名<input required type="text" maxlength="60" placeholder="例如，信号与系统上册" id="localTitle"></label>
      <label>选择 PDF<input type="file" id="localPdf" accept=".pdf,application/pdf" required></label>
      <button class="go" type="submit" id="importStart">保存到本机并建立索引</button></form>
      <p id="importMessage" role="status"></p><div id="localShelf">${meta.books.map(b=>link({id:b.id,title:b.name,locator:b.pages+' 页 · 查看整本'})).join('')}</div></details>`
  }
  function reportBook(x){
    const message=$('#importMessage')
    if(!message)return
    $('#importStart').disabled=!!x.running||!x.available
    if(!x.available){message.textContent='本机 PDF 组件未就绪。其他课程内容仍可使用。';return}
    if(x.running){
      $('#bookPane').open=true
      message.textContent=(x.title||'')+'　'+x.stage+(x.total?'　'+x.done+' / '+x.total+' 页':'')+'…'
      clearTimeout(poll);poll=setTimeout(monitor,1200)
    }else{
      message.innerHTML=esc(x.message||'')+(x.first?`　<a class="link" href="${paths(x.first)}">查看本书 →</a>`:'')
      if(x.first&&!meta.books.find(b=>b.id===x.first)){
        api('library').then(status=>{
          if($('#importMessage')!==message)return
          meta=status
          $('#localShelf').innerHTML=meta.books.map(b=>link({id:b.id,title:b.name,locator:b.pages+' 页 · 查看整本'})).join('')
          if(section==='book'&&!$('#libInput')){
            const note=message.textContent
            render().then(()=>{if($('#importMessage'))$('#importMessage').textContent=note})
          }else if(group==='book')start('','book')
        }).catch(()=>{})
      }
    }
  }
  async function monitor(){
    clearTimeout(poll)
    const old=$('#importMessage')
    if(!old)return
    try{
      const x=await api('library/import')
      if(old===$('#importMessage'))reportBook(x)
    }catch{if(old?.isConnected)old.textContent='暂时无法读取导入进度。请重新打开资料库。'}
  }
  async function submitPdf(){
    const file=$('#localPdf').files[0],name=$('#localTitle').value.trim(),btn=$('#importStart'),info=$('#importMessage')
    if(!name||!file||!file.size||file.size>256*1024**2){info.textContent='请输入书名并选择有效的 PDF，最大 256 MiB。';return}
    btn.disabled=true;info.textContent='正在本地接收 PDF…'
    try{
      const r=await fetch('/api/library/import',{method:'POST',headers:{'X-Classroom':'1','X-Personal-Library':'keep-local-pdf','X-Book-Title':encodeURIComponent(name),'Content-Type':'application/pdf'},body:file,redirect:'error',credentials:'omit'})
      const obj=await r.json()
      if(!r.ok)throw Error(typeof obj.detail==='string'?obj.detail:'导入没有完成，请检查文件。')
      if(info.isConnected){$('#addBook').reset();reportBook(obj)}
    }catch(e){if(info.isConnected){info.textContent=e.message;btn.disabled=false}}
  }

  return {render,leave,remember}
})()

