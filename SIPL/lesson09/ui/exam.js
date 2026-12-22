'use strict'
/* A single classroom. Raw student text is always escaped, never sent to the math renderer. */
const exerciseRoom=(()=>{
 const kinds={exam:'考研真题',homework:'课后习题',book:'课本例题',original:'自编题',basic:'基础练习'}
 const chapters={1:'信号与系统基础',2:'连续时间与卷积',3:'傅里叶变换',4:'拉普拉斯变换',5:'频域分析',7:'离散时间系统',8:'Z 变换'}
 const modes={'':'全部进度',todo:'还没作答',again:'需要再练',error:'上次答错',guess:'猜过的题'}
 const drafts=new Map(),saved={exam:'',original:'',book:'',homework:''},settings={exam:initial(),original:initial(),book:initial(),homework:initial()}
 let tab='exam',catalog=null,request=null,current=null,loading=false,revision=0
 let rolled=[],activeFilter=[],needle='',pinned='',moving=0
 function initial(){return {chapter:'',school:'',year:'',kind:'',status:''}}
 function typeset(value){
   const str=String(value??'')
   return str.split(/(\$\$[^$]+\$\$|\$[^$]+\$)/g).map((token,i)=>{
     if(!(i%2))return esc(token).replace(/\n/g,'<br>')
     const block=token.startsWith('$$'),n=block?2:1
     const formula=token.slice(n,-n)
     try{
       const html=katex.renderToString(formula,{displayMode:block,trust:false,strict:'error',throwOnError:true,output:'htmlAndMathml',maxSize:20,maxExpand:250})
       return `<span class="${block?'eqBlock':'eqInline'}">${html}</span>`
     }catch{return `<span class="mathFallback">${esc(formula)}</span>`}
   }).join('')
 }
 const button=(task,caption,cls='link',value='',disabled=false)=>`<button type="button" class="${cls}" data-room="${task}" data-value="${esc(value)}" ${disabled?'disabled':''}>${caption}</button>`
 const letter=i=>String.fromCharCode(i+65)
 const fmt=(s,n=2)=>String(s).padStart(n,'0')
 const group=q=>catalog.sources[q.src].group
 const school=q=>catalog.sources[q.src].name
 const year=q=>catalog.sources[q.src].caption.slice(0,4)
 const stat=q=>catalog.records[q.id]||{}
 const topicList=()=>catalog.items.filter(q=>group(q)===tab)
 const hits=(q,f)=>{
   if(f.chapter&&'ch'+q.section.split('.')[0]!==f.chapter||f.school&&school(q)!==f.school||f.year&&year(q)!==f.year||f.kind&&q.kind!==f.kind)return false
   const a=stat(q)
   return !f.status||({todo:!a.tries,again:a.revisit,error:['wrong','missed'].includes(a.status)||a.probe==='wrong',guess:a.guessed||a.probe==='guess'})[f.status]
 }
 function filter(){pinned='';rolled=[];activeFilter=topicList().filter(q=>hits(q,settings[tab])).map(q=>q.id)}
 function reconcile(q){
   if(!settings[tab]?.status)return
   const pool=topicList().filter(row=>hits(row,settings[tab])).map(row=>row.id)
   if(activeFilter.length===pool.length&&pool.every((v,i)=>v===activeFilter[i]))return
   activeFilter=pool
   rolled=rolled.filter(id=>pool.includes(id))
   pinned=pool.includes(q.id)?'':q.id
 }
 const canAdvance=()=>activeFilter.some(id=>id!==current?.id)
 const lookup=id=>catalog.items.find(q=>q.id===id)
 const setRecord=q=>{
   const {id,status,label,tries,updated,step,probe,probe_retry,guessed,seen,revisit,earlier,guided,version}=q
   if(version)catalog.records[id]={id,status,label,tries,updated,step,probe,probe_retry,guessed,seen,revisit,earlier,guided,version}
 }
 function basic(){tab='basic';current=null;activeFilter=[];revision++;pinned=''}
 async function prepare(v){
   if(!request)request=api('problems').then(data=>{
     catalog=data
     for(const t of Object.keys(settings)){
       const previous=Object.values(data.records).filter(k=>(k.tries||k.probe)&&group(lookup(k.id))===t).sort((a,b)=>b.updated.localeCompare(a.updated))
       if(!saved[t])saved[t]=previous[0]?.id||''
     }
   }).catch(e=>{request=null;throw e})
   await request
   if(v!=='learn'||view()!=='learn'||tab==='basic')return
   if(pinned&&current?.id===pinned&&saved[tab]===pinned)return
   if(!activeFilter.length)filter()
   if(!activeFilter.includes(saved[tab]))saved[tab]=activeFilter[0]||''
   const id=saved[tab]
   if(!id){current=null;return}
   if(current?.id===id)return
   const rev=++revision
   const res=await api('problems',{id})
   if(rev!==revision||tab==='basic'||saved[tab]!==id)return
   setRecord(res);current=res;reconcile(res)
 }
 function header(){
   const pool=catalog?topicList():[]
   const scope=tab==='exam'?`${new Set(pool.map(school)).size} 所高校 · ${pool.length} 个真题小问`:
     tab==='basic'?'基础概念自测':kinds[tab]+' '+pool.length+' 题'+(tab==='original'?'（含变式）':'')
   return `<div class="xpHead"><div><h1>练习室</h1><p class="xpCount">共 ${catalog?.items.length.toLocaleString('zh-CN')||'…'} 个作答单元 · ${scope}</p></div><div class="xpTabs" role="group" aria-label="题目来源">${Object.entries(kinds).map(([k,v])=>`<button type="button" data-room="tab" data-value="${k}" aria-pressed="${tab===k}">${v}</button>`).join('')}</div></div>`
 }
 function drop(k,label,choices){
   const value=settings[tab][k]
   const rows=Array.isArray(choices)?choices:Object.entries(choices)
   return `<select class="xpDrop" aria-label="${label}" data-filter="${k}">${rows.map(([v,t])=>`<option value="${esc(v)}" ${value===v?'selected':''}>${esc(t)}</option>`).join('')}</select>`
 }
 function filters(){
   const data=topicList(),sources=Array.from(new Set(data.map(school)))
   const types=Array.from(new Set(data.map(q=>q.kind)))
   const options=(label,rows)=>Object.fromEntries([['',label],...rows.map(s=>[s,s])])
   const ch=Object.fromEntries(Object.entries(chapters).filter(([n])=>data.some(q=>q.section.startsWith(n+'.'))).map(([n,t])=>['ch'+n,'第 '+n+' 章 · '+t]))
   const chapter=drop('chapter','切换章节',{'':'全部章节',...ch})
   const exam=tab==='exam',selected=settings[tab].school
   const years=exam?[...new Set(data.filter(q=>!selected||school(q)===selected).map(year))].sort().reverse():[]
   const source=exam?drop('school','筛选院校',options('全部院校',sources))+
     drop('year','筛选年份',[['','全部年份'],...years.map(y=>[y,y+' 年'])]):
     sources.length>1?drop('school','筛选来源',options('全部来源',sources)):''
   return `<div class="xpFilter ${exam?'xpExam':''}"><div class="xpFilters">${exam?source+chapter:chapter+source}
     ${drop('kind','筛选题型',options('全部题型',types))}${drop('status','筛选进度',modes)}
     </div>${button('random',icon('M3 6h3c5 0 6 12 11 12h4m-3-3 3 3-3 3M3 18h3c1.5 0 2.8-1.4 4-3.2M14 8.6C15 7 16 6 17 6h4m-3-3 3 3-3 3',16)+'随机一题','link xpRandom','',!canAdvance())}</div>`
 }
 function picture(ref){
   if(!ref||!/^[a-z0-9_-]+\.svg$/.test(ref[0]))return ''
   return `<div class="xpImage"><img alt="${esc(ref[1])}" src="/ui/fig/${ref[0]}"></div>`
 }
 function source(q){
   const s=catalog.sources[q.src]
   return `<details class="xpCite"><summary>查看出处</summary><div>
     <b>${esc(s.name)}</b>　${esc(s.caption)}　${esc(q.loc)}
     <p>${esc(s.note)}讲解由 SIPL 整理，供核对思路。${s.group==='exam'?'未采用校方评分标准。':''}</p>
     ${q.localRef?`<a class="link" href="#library/${esc(q.localRef)}">对照资料原页 ${arrow}</a>`:''}
     ${s.url?`<div class="xpUrl"><input type="text" readonly aria-label="原始资料网址" value="${esc(s.url)}">${button('copy','复制网址')}</div>`:''}</div></details>`
 }
 const guess=(probe=false)=>`<label class="check"><input type="checkbox" id="${probe?'xpProbeGuess':'xpGuess'}">我是猜的</label>`
 function optionRows(options,marked,key){
   return `<div class="xpChoices ${options.some(x=>x.length>80)?'xpWide':''}" role="radiogroup" aria-label="选择答案">${options.map((v,i)=>{
     const l=letter(i)
     return `<label class="xpOpt ${key?(l===key?'isRight':l===marked?'isWrong':''):''}">
       <input type="radio" name="xpOption" value="${l}" ${l===marked?'checked':''} ${key?'disabled':''}>
       <span class="xpLetter">${l}</span><span>${typeset(v)}</span></label>`
   }).join('')}</div>`
 }
 function inputPanel(q){
   const opts=q.options.length>0,d=drafts.get(q.id)
   const answer=q.lesson?q.last.choice||d?.choice:d?.choice||(!q.retrying&&q.error?q.last.choice:'')
   let out=opts?optionRows(q.options,answer,q.lesson?.key):''
   if(q.lesson){
     const text=q.last.text||d?.text
     return out+(text?`<div class="xpTyped"><span>${q.last.text?'你的思路':'未提交的草稿 · 本次窗口保留'}</span><p>${esc(text)}</p></div>`:'')
   }
   if(!opts)out+=`<label class="xpLabel" for="xpText">你的思路</label><textarea id="xpText" maxlength="1500" rows="3" placeholder="写下第一步或最后结果，也可以在纸上计算后直接看讲解。">${esc(d?.text||'')}</textarea>`
   if(q.error)out+=`<div class="xpFlag fix" id="xpReview" role="status"><b>${q.kind==='判断'?'这个判断再想一步':'先查选项 '+esc(q.last.choice)+' 里的这一步'}</b><div>${typeset(q.error)}</div></div>`
   if(q.hints.length)out+=`<div class="xpHint" id="xpHint" role="status">${q.hints.map((h,i)=>`<div><b>提示 ${i+1}</b><span>${typeset(h)}</span></div>`).join('')}</div>`
   return out+`<div class="xpActions"><div class="xpHelp">${q.hints.length<2?button('hint',bulb+(q.hints.length?'再提示一步':'提示一步')):''}${button('show','完整讲解','link xpExplain')}</div>
      <div class="xpSubmit">${guess()}${button('answer',(opts?q.error?'重新提交':'提交答案':'提交后对照')+right,'go')}</div></div>`
 }
 const verifiedVariant=q=>!q.probe_retry&&['right','fix'].includes(q.probe)
 const recap={
   right:'答对了。你没有使用提示，接下来核对理由。',
   guess:'答对了。谢谢你说出这是猜的。看完推导，再用下面的变式验证一次。',
   guided:'答对了。这次用过提示，下一题试着自己找第一步。',
   fix:'订正正确。对比刚才的想法，找出哪一个条件改变了判断。',
   wrong:'你的选择还需要订正。先看下面哪一步和你的推断不同。',
   pending:'已保留你的作答。逐步核对后，再标记是否相符。',
   matched:'已记录为自核相符。没有自动判定掌握。',
   missed:'已记录有差异的步骤，可以在“需要再练”里找到它。'
 }
 function probe(q,l){
   const [text,opts]=l.probe,r=l.probeResult
   return `<section class="xpTrial" id="xpTrial"><div class="xpPair"><h3>换一个条件再试</h3><span class="tag">自编题</span></div>
     <p>${typeset(text)}</p>
     <div class="xpProbe">${opts.map((v,i)=>button('probe',`<span class="xpLetter">${letter(i)}</span><span>${typeset(v)}</span>`,'xpOpt '+(r?.key===letter(i)?'isRight':r?.choice===letter(i)?'isWrong':''),letter(i),!!r)).join('')}</div>
     ${r?`<div class="xpReply" role="status"><b>${r.status==='right'?'这次变式选对了。':r.status==='fix'?'订正正确。':r.status==='guess'?'猜对了，再核对依据。':'这次选项还要调整。'}正确选项为 ${r.key}。</b>${typeset(r.why)}<div>${button('probe_retry','重做变式')}</div></div>`:guess(true)}
     </section>`
 }
 function solution(q){
   const l=q.lesson
   if(!l)return ''
   const submitted=q.last.status&& !q.retrying,manual=!q.options.length&&submitted
   const name=l.key==='-'?'参考结果':'答案 '+l.key
   const compare=manual?`<div class="xpCompare"><label for="xpMismatch">和你的解法对照</label>
    <div><select id="xpMismatch" aria-label="选择最先有差异的步骤"><option value="">哪一步开始不一样？</option><option value="0" ${q.status==='matched'?'selected':''}>各步都能对上</option>
    ${l.steps.map(([h],i)=>`<option value="${i+1}" ${q.step===i+1?'selected':''}>第 ${i+1} 步 · ${esc(h)}</option>`).join('')}</select>${button('assess','记录自核','light')}</div></div>`:''
   return `<section class="xpLesson box" id="xpLesson"><div class="xpPair"><h2>完整讲解</h2>${button('top','回看题目 ↑','link xpSub')}</div>
    <div class="xpFlag ${submitted&&(q.status==='wrong'||q.status==='missed')?'fix':''}"><p>${esc(submitted?verifiedVariant(q)&&q.status==='guess'?'原题当时是猜对的。'+(q.probe==='right'?'这次变式已选对。':'这次变式已订正。'):q.last.after_view&&q.status==='fix'?'这次选对了。之前看过解法。'+(verifiedVariant(q)?'变式已完成。':'建议再独立做一道变式。'):recap[q.status]:'先看一次示范。只看讲解不会记作答对。')}</p>
    <div><strong>${name}</strong>　${typeset(l.answer)}</div></div>
    <p class="xpFocus">${typeset(l.focus)}</p>
    <ol>${l.steps.map(([h,t],i)=>`<li ${submitted&&q.step===i+1?'class="xpMismatch"':''}><span>${i+1}</span><div><h3>${typeset(h)}</h3><p>${typeset(t)}</p></div></li>`).join('')}</ol>
    ${picture(l.solutionImage)}
    <div class="xpCheck"><h3>怎样检查结果</h3><p>${typeset(l.check)}</p></div>
    <details class="xpMore"><summary>${typeset(l.more[0])}</summary><div>${typeset(l.more[1])}</div></details>
    ${compare}
    <div class="xpLinks"><a class="link" href="#library/z${esc(q.section)}">郑君里 ${esc(q.section)} · ${esc(q.sectionName)} ↗</a>
    ${button('ask',talk+' 追问这道题')}</div>${probe(q,l)}
    <div class="xpActions xpEnd">${button('retry','重新做这题','light')}${pinned&&!activeFilter.length?button('reset','回到全部题目','go'):button('next','下一题 '+right,'go','',!canAdvance())}</div>
   </section>`
 }
 function render(basicPractice){
   const start=header()+'<div id="practicePicks"></div>'
   if(tab==='basic')return start+basicPractice()
   const q=current,base=start+filters()
   if(!q)return base+`<div class="box empty"><h2>这个范围里还没有题目</h2><p>可以放宽筛选条件，回到全部${kinds[tab]}。</p>${button('reset','重置筛选','light topgap')}</div>`
   const i=activeFilter.indexOf(q.id)
   const position=i>=0?fmt(i+1)+' / '+activeFilter.length:'进度已更新 · 还剩 '+activeFilter.length+' 题'
   const meta=`<div class="xpMeta"><div class="xpPair">${button('choose',icon('M9 5h12M9 12h12M9 19h12M3 5h1M3 12h1M3 19h1',16)+'选题','link xpSelect','',!activeFilter.length)}<span>${position}</span></div>
     <div class="xpPair">${i<0?button('reset','回到全部','link xpSub'):button('back','上一题','link xpSub','',i===0)}${button('next','下一题 '+arrow,'link','',!canAdvance())}</div></div>`
   return base+`<div class="xpRoom" data-problem="${q.id}"><article class="xpProblem box" id="xpProblem">${meta}
    <div class="xpQ"><div class="xpName"><span class="tag">${esc(q.kind)}</span><h2>${esc(q.title)}</h2></div>
      <div class="xpStem">${typeset(q.stem)}</div>${picture(q.image)}
      ${inputPanel(q)}</div></article>
    <div class="xpSubline">${source(q)}<div class="xpPair">${q.undo?button('undo','撤销上次作答','link xpSub'):''}${q.tries||q.hints.length?`<span>${esc(q.retrying?'正在重做':q.label)}</span>`:''}</div></div>
    ${solution(q)}${q.lesson?siplAccount.evaluate("practice-"+q.id+"-"+q.version):""}</div>`
 }
 function restore(){
   const d=current&&drafts.get(current.id)
   if(d&&$('#xpGuess'))$('#xpGuess').checked=d.guess
   if(d&&$('#xpProbeGuess'))$('#xpProbeGuess').checked=d.probeGuess
   if(loading)setDisabled(true)
 }
 function row(q){
   const a=stat(q)
   const origin=group(q)==='exam'?`<small class="xpOrigin">${esc(school(q))} · ${esc(year(q))} 年 · ${esc(q.loc)}</small>`:''
   return button('open',`<span><b>${esc(q.title)}</b>${origin}</span><small>${esc(q.kind)}　·　${esc(q.section)}</small><small>${esc(a.label||'未作答')}</small>`,'xpPickRow',q.id)
 }
 const normalize=s=>s.normalize('NFKC').toLowerCase().replace(/[‐‑−–—]/g,'-')
 function chooserRows(){
   const keys=normalize(needle).trim().split(/\s+/).filter(Boolean)
   const names=activeFilter.map(lookup).filter(q=>{
     if(!keys.length)return true
     const text=normalize([q.title,q.kind,q.section,'第'+q.section.split('.')[0]+'章',q.sectionName,school(q),catalog.sources[q.src].caption,q.loc,q.stem].join(' '))
     return keys.every(k=>text.includes(k))
   })
   $('#xpCount').textContent=names.length+' 题'
   $('#xpList').innerHTML=names.map(row).join('')||'<p class="small">没有匹配的题目，换个词试试。</p>'
 }
 function chooseDialog(){
   const dialog=document.createElement('dialog')
   dialog.id='xpDialog';dialog.setAttribute('aria-labelledby','xpPickName')
   dialog.innerHTML=`<div class="xpMeta"><h2 id="xpPickName">选题</h2>${button('close','关闭','light')}</div>
   <div class="xpFind"><input type="search" id="xpSearch" maxlength="100" placeholder="搜题干、题号、章节或来源，多个词用空格分开" aria-label="搜索练习题"><span id="xpCount"></span></div>
   <div id="xpList"></div>`
   needle=''
   dialog.onclose=()=>dialog.remove()
   page.append(dialog)
   chooserRows();dialog.showModal();$('#xpSearch').focus()
 }
 const progress=q=>{
    const r=stat(q)
    return `<div class="xpTrail"><div>${button('jump',esc(q.title),'link',q.id)}
      <small>${kinds[group(q)]} · ${q.section}　${esc(r.tries?r.label:'原题未提交')}${r.probe_retry?' · 变式待重做':r.probe?' · 变式'+({right:'选对',wrong:'待订正',guess:'猜对',fix:'已订正'})[r.probe]:''}${r.step?' · 第 '+r.step+' 步需核对':''}</small></div>
      ${button('jump','回练 '+arrow,'link xpSub',q.id)}</div>`
 }
 async function recommend(version){
   const node=document.getElementById('practicePicks')
   if(!node)return
   try{
     const {recommendations:rows,attempted,review}=await api('local-learning')
     if(!rows?.length||version!==showRevision||!node.isConnected)return
     const details=document.createElement('details')
     details.className='recs'
     details.open=view()==='memory'
     const count=attempted?'已练 '+attempted+' 道 · '+review+' 道待复习':'从 3 道入门题开始'
     details.innerHTML='<summary>为你推荐<span>'+count+'</span></summary><div>'+rows.map(q=>
       '<button type="button" data-room="open" data-value="'+esc(q.id)+'"><em>'+esc(q.label)+' · '+esc(q.section)+'</em><b>'+esc(q.title)+'</b><span>'+esc(q.reason)+'</span></button>'
       ).join('')+'</div>'
     node.replaceChildren(details)
   }catch{}
 }
 function card(){
   if(!catalog)return ''
   const tried=catalog.items.filter(q=>stat(q).tries||stat(q).probe).sort((a,b)=>stat(b).updated.localeCompare(stat(a).updated))
   if(!tried.length)return '<div id="practicePicks"></div>' 
   const again=tried.filter(q=>stat(q).revisit)
   return `<div id="practicePicks"></div><section class="box xpRecord"><div class="xpPair"><h2>练习室记录</h2><span class="small">原题 ${tried.filter(q=>stat(q).tries).length} 道 · 变式 ${tried.filter(q=>stat(q).probe).length} 道 · 需要再练 ${again.length} 组</span></div>
    ${tried.slice(0,3).map(progress).join('')}${tried.length>3?`<details><summary>查看全部记录</summary>${tried.slice(3).map(progress).join('')}</details>`:''}</section>`
 }
 function setDisabled(on){
   for(const el of page.querySelectorAll('.xpRoom button,.xpRoom textarea,.xpRoom input,.xpRoom select,.xpFilter button,.xpFilter select,.xpTabs button')){
     if(on){if(!el.disabled){el.dataset.frozen='yes';el.disabled=true}}
     else if(el.dataset.frozen){el.disabled=false;delete el.dataset.frozen}
   }
 }
 async function go(id='',scroll=true){
   if(loading||practicePending)return
   if(!catalog)await prepare('memory')
   pinned=''
   const q=lookup(id)
   if(q){
     if(tab!==group(q)||!activeFilter.includes(id)){
       tab=group(q);settings[tab]=initial();filter()
     }
     saved[tab]=id
   }
   if(view()!=='learn'){location.hash='learn';return}
   const serial=++moving
   const room=$('.xpRoom')
   if(room)room.inert=true
   try{
     await show()
     if(scroll&&view()==='learn'&&serial===moving)window.scrollTo(0,0)
   }catch(err){
     if(serial===moving&&view()==='learn'){
        page.innerHTML=header()+`<div class="box empty"><p>这次没有加载到题目，草稿仍保留在本窗口。</p>${button('reload','重新加载','light')}</div>`
     }
     throw err
   }finally{if(room)room.inert=false}
 }
 async function submit(task,extra={}){
   if(loading||!current)return
   const from=current
   loading=true;setDisabled(true)
   try{
     const q=await api('problems',{action:task,id:from.id,version:from.version,...extra})
     setRecord(q)
     if(task==='answer'||task==='undo')drafts.delete(q.id)
     if(task==='probe'||task==='probe_retry'){
       const d=drafts.get(q.id)
       if(d)d.probeGuess=false
     }
     if(current?.id===q.id){current=q;reconcile(q)}
     if(view()==='memory')await show()
     if(view()!=='learn'||current!==q)return
     await show()
     const target=task==='hint'?'#xpHint':task.startsWith('probe')?'#xpTrial':task==='assess'?'.xpCompare':q.error?'#xpReview':q.lesson?'#xpLesson':'#xpProblem'
     $(target)?.scrollIntoView({block:target==='#xpLesson'?'start':'nearest'})
     if(task==='undo')notify('已撤销上次提交。看过的提示或解答仍按看过记录。')
     if(task==='assess')notify(q.step?'已记下需要重看的步骤。':'已记录为自核相符。')
   }catch(err){
     if(err.message.includes('进度已有变化')){current=null;await show()}
     throw err
   }finally{loading=false;setDisabled(false)}
 }
 function chatLinks(info){
   if(info.review_id)return `<div class="xpLinks">${button('jump','打开推荐练习 '+arrow,'link',info.review_id)}</div>`
   return `<div class="xpLinks">${button('jump','返回这道题','link',info.exercise_id)}
     ${button('follow','分步追问','link',info.exercise_id)}</div>`
 }
 async function explain(q,value){
   if(streaming)return notify('请等上一轮讲解完成。')
   const task=value||q.lesson.more[0]
   useRecording=false;depth='auto';useCard=usePrior=false
   history.pushState({},'','#ask')
   await send(task,false,true,'',true,q.id)
 }
 async function directAsk(id){
   if(!catalog)await prepare('memory')
   const q=lookup(id)
   if(!q)return
   const dialog=document.createElement('dialog')
   dialog.id='xpAsk'
   const revisionAtOpen=showRevision
   const item=current?.id===q.id?current:await api('problems',{id})
   if(revisionAtOpen!==showRevision||$('#xpAsk'))return
   if(!item?.lesson)return go(q.id)
   dialog.setAttribute('aria-label','分步追问')
   dialog.dataset.id=id
   dialog.innerHTML=`<div class="xpMeta"><h2>想追问哪一步？</h2>${button('dismiss','关闭','light')}</div>
     <p class="small">${esc(item.title)} · 本机讲解</p>
     ${button('question',typeset(item.lesson.more[0]),'quick','more')}
     ${item.lesson.steps.map(([h],i)=>button('question','第 '+(i+1)+' 步 · '+typeset(h),'quick',i+1)).join('')}
     ${button('question','怎样检查结果？','quick','check')}
     ${button('question','再看完整讲解','quick','full')}`
   dialog.onclose=()=>dialog.remove()
   page.append(dialog);dialog.showModal()
 }
 async function action(task,value,el){
   if(loading||practicePending)return
   if(task==='close')return $('#xpDialog')?.close()
   if(task==='dismiss')return $('#xpAsk')?.close()
   if(task==='ask'||task==='follow')return directAsk(value||current.id)
   if(task==='question'){
     const id=$('#xpAsk').dataset.id
     $('#xpAsk').close()
     const item=current?.id===id?current:await api('problems',{id})
     if(!item?.lesson)return go(id)
     return explain(item,value==='more'?'':value==='check'?'怎样检查这道题的结果？':value==='full'?'请给出这道题的完整讲解。':'再解释第 '+value+' 步，为什么这样做？')
   }
   if(task==='jump'||task==='open'){
     $('#xpDialog')?.close()
     return go(value)
   }
   if(task==='tab'){
     if(value===tab)return
     tab=value;activeFilter=[];current=null;revision++;rolled=[];pinned=''
     return go()
   }
   if(task==='reload')return go()
   if(task==='reset'){settings[tab]=initial();filter();return go()}
   if(task==='choose')return chooseDialog()
   const q=current
   if(!q||el.closest('.xpRoom')?.inert)return
   if(task==='next'||task==='back'){
     let i=activeFilter.indexOf(q.id)
     if(i<0){
        const all=topicList().map(k=>k.id)
        return go(activeFilter.find(id=>all.indexOf(id)>all.indexOf(q.id))||activeFilter[0])
     }
     return go(activeFilter[(i+(task==='next'?1:-1)+activeFilter.length)%activeFilter.length])
   }
   if(task==='random'){
     rolled=rolled.filter(k=>k!==q.id)
     if(!rolled.length)rolled=activeFilter.filter(k=>k!==q.id)
     if(!rolled.length)return
     const index=Math.floor(Math.random()*rolled.length)
     return go(rolled.splice(index,1)[0])
   }
   if(task==='answer'){
     const choice=$('input[name="xpOption"]:checked')?.value||''
     const text=$('#xpText')?.value.trim()||''
     if(!choice&&!text)return notify(q.options.length?'先选一个答案。':'请先写下思路。也可以直接看完整讲解。')
     if(text&&siplAccount.sensitive(text))return notify('请不要把密钥写进练习。')
     return submit('answer',{choice,text,guess:$('#xpGuess').checked})
   }
   if(task==='assess'){
     const step=$('#xpMismatch').value
     if(!step)return notify('请选出最先有差异的一步，或选“各步都能对上”。')
     return submit('assess',{step:Number(step)})
   }
   if(task==='probe')return submit('probe',{choice:value,guess:$('#xpProbeGuess')?.checked||false})
   if(['hint','retry','probe_retry','undo','show'].includes(task))return submit(task)
   if(task==='top')return window.scrollTo(0,0)
   if(task==='copy'){
     const field=el.parentElement.querySelector('input')
     field.select()
     try{await navigator.clipboard.writeText(field.value);notify('原始资料网址已复制。')}
     catch{notify('已选中网址，按 Ctrl+C 即可复制。')}
   }
 }
 function keep(e){
   if(e.target.id==='xpSearch'){needle=e.target.value;chooserRows();return}
   if(!current||e.target.closest('.xpRoom')?.dataset.problem!==current.id)return
   if(!e.target.matches('#xpGuess,#xpProbeGuess,#xpText,[name=xpOption]'))return
   const d=drafts.get(current.id)||{}
   if(e.target.id==='xpProbeGuess')d.probeGuess=e.target.checked
   else Object.assign(d,{choice:$('input[name="xpOption"]:checked')?.value||'',text:$('#xpText')?.value||'',guess:!!$('#xpGuess')?.checked})
   drafts.set(current.id,d)
 }
 window.addEventListener('DOMContentLoaded',()=>{
   page.addEventListener('input',keep)
   page.addEventListener('change',e=>{
     const k=e.target.dataset.filter
     if(!k){keep(e);return}
     if(loading||tab==='basic')return
     const f=settings[tab]
     f[k]=e.target.value
     if(tab==='exam'&&k==='school'&&f.school&&f.year&&!topicList().some(q=>school(q)===f.school&&year(q)===f.year))f.year=''
     filter()
     go().catch(err=>notify(err.message))
   })
   page.addEventListener('click',ev=>{
     const el=ev.target.closest('[data-room]')
     if(!el||el.disabled)return
     action(el.dataset.room,el.dataset.value,el).catch(e=>notify(e.message))
   })
 })
 return {basic,prepare,render,restore,card,typeset,chatLinks,recommend}
})()
