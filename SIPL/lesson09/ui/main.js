const page=document.querySelector('#page'), $=s=>document.querySelector(s)
const desktopBridge=window.chrome?.webview
let state, topic, result, pool=[], log=[], posting=false, streaming=false, timer
const esc=t=>String(t??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const num=i=>String(i).padStart(2,'0')
const icon=(path,n=18)=>`<svg width="${n}" height="${n}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${path}"/></svg>`
const right=icon("M4 12h15m-6-6 6 6-6 6"), arrow=icon('M9 6l6 6-6 6',16), bulb=icon('M9 21h6M8 17h8c0-4 3-4 3-9A7 7 0 0 0 5 8c0 5 3 5 3 9ZM12 10v7')
const talk=icon('M3 6a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H8l-5 4ZM8 10h8M8 14h4')
const bookmark=icon('M6 3h12v18l-6-5-6 5Z',16)
function notify(s){let n=$('#toast');n.hidden=false;n.textContent=s;clearTimeout(timer);timer=setTimeout(()=>n.hidden=true,3400)}
function view(){if(/^#library(?:$|\/)/.test(location.hash))return 'library';return ['learn','memory','pool','teaching'].includes(location.hash.slice(1))?location.hash.slice(1):'ask'}
const api=async(path,data,method)=>{
 const response=await fetch('/api/'+path,{method:method||(data?'POST':'GET'),headers:{'Content-Type':'application/json','X-Classroom':'1'},body:data?JSON.stringify(data):undefined})
 if(!response.ok){let msg=await response.json().catch(()=>({}));throw new Error(typeof msg.detail==='string'?msg.detail:'请检查填写的内容并重试')}
 return path==='ask'?response:response.json()
}
const title=(name,sub)=>`<div class="pagehead"><h1>${name}</h1><p class="description">${sub}</p></div>`
const btn=(action,name,cls='link',id='')=>`<button type="button" class="${cls}" data-act="${action}" data-id="${id}">${name}</button>`
const count=()=>Object.values(state.cards).filter(c=>c.attempts).length
async function refresh(){
 const next=await api('state')
 if(!state||state.connection!==next.connection||!next.efforts.includes(effort))effort=next.default_effort||'default'
 state=next;if(!topic)topic=state.topic
}
const sampleDrafts=new Map()
let preferenceDraft=null,showRevision=0,practicePending=false
function captureSample(box){
 const draft={question:box.querySelector('.editQ').value,response:box.querySelector('.editA').value,feedback:readFacts(box)}
 sampleDrafts.set(box.dataset.edit,draft)
}
function restoreSample(box){
 const v=sampleDrafts.get(box.dataset.edit)
 if(v){
   box.querySelector('.editQ').value=v.question
   box.querySelector('.editA').value=v.response
   box.querySelector('.eval-note').value=v.feedback.comment
   for(const field of box.querySelectorAll('[data-field]'))field.value=v.feedback[field.dataset.field]
 }
 markReview(box)
}
let lastLearningSection=""
async function show(){
 const revision=++showRevision
 const v=view()
 if(v!==lastLearningSection){
   const target=({learn:'practice',ask:'teacher',library:'library'})[v]
   if(target)siplAccount.visit(target)
   lastLearningSection=v
 }
 if(v!=='library')library.leave()
 syncNavigation(v)
 if(!state)await refresh()
 if(revision!==showRevision||v!==view())return
 if(v==='library')return library.render().catch(e=>{if(revision===showRevision&&view()==='library')page.textContent='资料库未能载入。'+e.message})
 if(v==='learn'||v==='memory'){
   await exerciseRoom.prepare(v)
   if(revision!==showRevision||v!==view())return
 }
 if(v==='pool'){
   const items=await api('samples')
   if(revision!==showRevision||v!==view())return
   pool=items
 }
 page.innerHTML=({learn,ask,memory,teaching,pool:samples}[v])()
 if(v==='learn')exerciseRoom.restore()
 if(v==='memory'||v==='learn')void exerciseRoom.recommend(revision)
 if(v==='ask')paintQuestions()
 if(v==='ask'&&$('#tutorPicker')){
   siplPicker.bind($('#tutorPicker'),state,effort,next=>{effort=next},notify,()=>streaming)
 }
 if(v==='learn'&&$('#answer')&&inProgress[topic]){
   $('#answer').value=inProgress[topic].text
   $('#guess').checked=inProgress[topic].guess
 }
 if(v==='pool')page.querySelectorAll('[data-edit]').forEach(restoreSample)
 if(v==='learn'&&practicePending)freezePractice(true)
}
function graph(e,sol){
 let [kind,a,b]=e.diagram
 if(kind!=='delay'&&kind!=='reverse'){
 let sign=n=>n<0?'−'+(-n):n
 let content={gain:`x[2] = ${a}　→　× ${b}　→　?`,scale:`x(t)　→　x(${b}t)`,conv:`x = [1, ${a}]　 h = [1, ${sign(b)}]`,shift:b?`u = t − ${a}　→　t = ?`:`x(t − ${a})　→　e^(jωk) X(ω)`,freq:`${a} Hz　→　平移 ${sign(b)} Hz`,sample:`${a} Hz　→　每秒采样 ${b} 次`}
 return `<div class="figure flexchart">${content[kind]}</div>`
 }
 const reverse=kind==='reverse',mobile=window.innerWidth<620, w=mobile?344:668,h=mobile?152:166
 const left=mobile?15:23, dx=(w-2*left)/9, x=t=>left+dx*t, base=mobile?84:92
 const text=(x,y,t,col='#c2ccde',size=mobile?12:13)=>`<text x="${x}" y="${y}" font-size="${size}" text-anchor="middle" fill="${col}">${t}</text>`
 const line=(x,y,u,v,color,more='')=>`<line x1="${x}" y1="${y}" x2="${u}" y2="${v}" stroke="${color}" ${more}/>`
 const wave=(t,c)=>{
 let out=''
 for(let j=-14;j<=14;j++){
 const z=j/14, ht=(Math.cos(j*2.68)**2*.65+.35)*Math.exp(-5*z*z)*33+1.5
 out+=line(x(t)+z*dx*.78,base-ht,x(t)+z*dx*.78,base+ht,c,`stroke-linecap="round" stroke-width="${mobile?1.15:2.2}"`)
 }
 return out}
 let chart=line(left,base,w-left,base,'#627596')
 for(let i=0;i<10;i++)chart+=line(x(i),35,x(i),base+6,'#9fadc540','stroke-dasharray="3,5"')+text(x(i),h-8,i+'s',i===a?'#9fbdf2':'#b7c3d7')
 const known=reverse?'播放':'拍手',unknown=reverse?'拍手':'播放'
 const pos=Math.max(48,Math.min(w-48,x(a)))
 chart+=text(pos,18,known+' · '+a+' 秒','#9fbdf2',mobile?12.5:14)
 chart+=line(x(a),28,x(a),base-35,'#83a5e3','stroke-dasharray="3,3"')+wave(a,'#9fbdf2')
 if(sol!=null){chart+=wave(sol,'#ffffff')+text(Math.max(45,Math.min(w-45,x(sol))),18,unknown+' · '+sol+' 秒','#fff',mobile?12:14)}
 else if(!result){
 const middle=a<5?6.85:2.1
 chart+=text(x(middle),18,'点选'+unknown+'时刻','#d0d8e7',mobile?12:13)
 if(!result){
 chart+=`<g id="pin" style="display:none">${line(0,34,0,base+15,'#fff','stroke-dasharray="4,3"')}<circle cx="0" cy="${base}" r="5" fill="#fff"/></g>`
 for(let i=0;i<10;i++)chart+=`<rect class="tick" x="${x(i)-dx/2}" y="23" width="${dx}" height="${h-18}" rx="6" data-x="${x(i)}" data-id="${i}" data-act="tick" tabindex="0" role="button" aria-label="选择第 ${i} 秒"/>`
 }
 
 }
 return `<div class="figure"><svg class="chart" viewBox="0 0 ${w} ${h}" role="group" aria-label="时间轴，${known}在第${a}秒，延迟${b}秒">${chart}</svg></div>`
}
function learn(){
 return exerciseRoom.render(basicPractice)
}
function basicPractice(){
 const names=Object.entries(state.names),k=topic,c=state.cards[k],r=result?.topic===k?result:null
 const e=r?r.exercise:c.exercise
 let i=names.findIndex(([key])=>k===key)+1
 let mobile=`<div class="exercisePick"><select id="pick" aria-label="切换练习知识点">${names.map(([key,v],j)=>`<option value="${key}" ${k===key?'selected':''}>${num(j+1)}　${v}</option>`).join('')}</select><span>已练习 ${count()} / ${names.length} 项</span></div>`
 let hero=`<div class="hero"><div class="eyebrow">练习 ${num(i)}　/　${state.names[k]}</div><h1>${e.title}</h1><p>${e.question}</p>${graph(e,r?.solution)}</div>`
 let answer=`<form class="answer" id="practice"><div class="row between"><h2><label for="answer">你的思路</label></h2>${btn('hint',bulb+' 提示一下','textlink')}</div>
 ${e.hint?`<div class="note">${esc(e.hint)}</div>`:''}
 <textarea rows="2" placeholder="先写答案，再说说你是怎么想的…" id="answer" maxlength="350" required></textarea>
 <div class="actions"><label class="check"><input type="checkbox" id="guess">我是猜的</label><button class="go">提交回答 ${right}</button></div></form>`
 if(r)answer=`<div class="answer feedback" aria-live="polite"><h2>${esc(r.label)}</h2>
 ${r.raw?`<p class="small">你的回答　${esc(r.raw)}</p>`:''}<p class="prose">${esc(r.text)}</p>
 <div class="row between">${btn('collect',bookmark+' 收藏这段教学','link','lesson')}${btn('next',(r.retry?'再试一次':'试一道变式')+right,'go')}</div></div>`
 const foot=`<div class="under row between">${btn('askLesson',talk+' 追问这道题')}${r?btn('undo','撤销这次记录'):btn('show','看完整解法')}</div>`
 const previous=c.last.at(-1)
 const detail=previous&&!r?`<div class="box"><span class="tag">上次记录</span><p class="description">${esc(previous.skill)} · ${esc(previous.label)}</p><p class="small">${previous.with_hint?'用过提示。':''}${c.hint?'先核对卡住的那一步。':e.skill===previous.skill?'换一组数，再试一次同一方法。':'这次换个角度，检验能否迁移。'}</p></div>`:''
 return `<div class="practiceBody"><div class="stack">${mobile}<article class="lesson">${hero}${answer}</article>${foot}${detail}</div></div>`
}

const prompts=['为什么延迟后，频谱里会出现负号？','为什么有重叠，卷积却可能等于零？','为什么采样太慢会混叠？',
 '交并比有什么用？','一声没找到，正确率为什么有 66.14%？','66.26% 是怎么算的？','为什么看 32 毫秒，只移动 16 毫秒？',
 'WAV 和 NPZ 是什么？','为什么评测必须读到本轮逐帧结果？','开始上课','继续学习','我的学习卡','讲解第 2 章第 7 节，举个卷积的例子','为什么要用快速傅里叶变换？','为什么采样太慢会产生混叠？','这段录音有哪些人声和停顿？','这段录音的频谱图怎么看？','本轮评分怎么算？']
let activeRun='',lastLibrary='#library'
const inProgress={}
const recommendations=classroomSuggestions()
const refreshIcon=icon('M20 8a8.6 8.6 0 0 0-15-2L2 9m0-5v5h5M4 16a8.6 8.6 0 0 0 15 2l3-3m0 5v-5h-5',16)
let newQuestions=true,questionEpoch=0,questionBusy=false,deskHidden=false
function discardQuestions(){
 questionEpoch++;questionBusy=false
}
function renderQuestions(){
 return recommendations.items().map((s,i)=>btn('suggest',esc(s.q)+arrow,'quick',i)).join('')
}
function infoQuestions(){
 if(useRecording)return ''
 if(questionBusy)return state.online_ready&&state.course_model?'模型出题中…':'正在选题…'
 return recommendations.source()==='model'?'AI 生成 · 点击填入':recommendations.source()==='fallback'?'本机推荐':''
}
function paintQuestions(){
 const target=$('#recommended')
 if(!target)return
 target.innerHTML=renderQuestions()
 const info=$('#suggestInfo')
 if(info)info.textContent=infoQuestions()
 const more=$('[data-act=shuffle]')
 if(more)more.disabled=questionBusy
}
function nextQuestions(){
 discardQuestions()
 newQuestions=false
 recommendations.refresh(useRecording,log.map(m=>m.q))
 if(useRecording||deskHidden||streaming)return
 const token=questionEpoch, current=state.connection
 questionBusy=true
 const payload={connection:current,channel:state.channel,model:state.model,effort}
 api('course-questions',payload).then(result=>{
   if(token!==questionEpoch||state.connection!==current||view()!=='ask'||useRecording||deskHidden)return
   if(result.connection===current)recommendations.accept(result)
 }).catch(()=>{}).finally(()=>{
   if(token!==questionEpoch)return
   questionBusy=false
   if(view()==='ask'&&!useRecording&&!deskHidden)paintQuestions()
 })
}
function questionRows(){
 if(newQuestions||!recommendations.items().length||useRecording!==recommendations.forAudio())nextQuestions()
 return renderQuestions()
}
function refreshQuestions(){
 if(questionBusy||streaming||deskHidden)return
 newQuestions=true
 if($('#recommended')){nextQuestions();paintQuestions()}
}
api('library').then(meta=>recommendations.load(meta.outline)).catch(()=>{})
if(!desktopBridge)try{activeRun=sessionStorage.getItem('sipl-active')||''}catch{}
function syncNavigation(v){
 const isShelf=v==='library'
 $('#teachNav').hidden=isShelf;$('#shelfNav').hidden=!isShelf
 if(isShelf)lastLibrary=location.hash
 const current=isShelf?'library':'teacher'
 const name=isShelf?'教材与题库':'AI 教学'
 document.title='SIPL · '+name
 desktopBridge?.postMessage('title:'+name)
 page.dataset.page=v
 document.querySelectorAll('[data-primary]').forEach(a=>{
  if(a.dataset.primary===current)a.setAttribute('aria-current','page')
  else a.removeAttribute('aria-current')
 })
 for(const a of document.querySelectorAll('[data-teachnav]')){
  if(a.dataset.teachnav===v)a.setAttribute('aria-current','page')
  else a.removeAttribute('aria-current')
 }
}
function openTeaching(route){
 if(!route)route='#ask'
 if(route==='#library')route=lastLibrary
 if(!/^#(?:library(?:\/[a-z0-9_.-]+)?|ask|recording|learn|memory|pool|teaching)$/.test(route))return
 if(location.hash===route){if(view()==='ask'){refreshQuestions();window.scrollTo(0,0)}return}
 library.remember()
 location.hash=route
}
for(const anchor of document.querySelectorAll('[data-primary=library],[data-open-library],[data-primary=teacher]')){
 anchor.addEventListener('click',e=>{
  e.preventDefault()
  openTeaching(anchor.dataset.primary==='teacher'?'#ask':'#library')
 })
}
if(desktopBridge){
 const settings=$('#tutorSettings')
 settings.hidden=false
 settings.onclick=()=>{if(!streaming)siplAccount.open();else notify('请等本轮回答结束后再切换设置。')}
}
let useRecording=location.hash==='#recording'
let depth='auto',draft='', effort='default', useCard=false, usePrior=false
function chatMode(){
 discardQuestions();newQuestions=true
 library.remember()
 useRecording=location.hash==='#recording';usePrior=useCard=false
 if(view()!=='library')window.scrollTo(0,0)
 show().catch(e=>notify(e.message))
}
const effortNames=siplAccount.names
function restrictedMessage(m){
  const info=m?.info
  return !info||m.connection!==state.connection||!!info.private||!!info.material_id||!!info.materials?.some(t=>['book','exam','comment'].includes(t.group))
}
const cloudMessage=m=>!!m.online||['OpenAI','DeepSeek','豆包','智谱 GLM'].includes(m.kind)
siplAccount.setScope({
 read:()=>({eligible:view()==='ask'&&!useRecording&&state?.online_ready&&!streaming,
  prior:usePrior,card:useCard,canPrior:!!log.at(-1)?.done&&!restrictedMessage(log.at(-1)),revision:state?.connection}),
 change:(tag,value)=>{
   if(tag==='prior')usePrior=value
   if(tag==='card')useCard=value
 }
})
function explanation(m){
 if(m.info?.exercise_id&&m.a)return exerciseRoom.typeset(m.a)
 const text=esc(m.a||m.error||(cloudMessage(m)?'等待 '+m.kind+' 回答…':'正在查阅讲义…'))
 if(cloudMessage(m))return text
 return text.replace(/^(学习目标|基本原理|自编例题|解法与检查|变式自测|答案与检查|推导|分段结果|自检|第一步|拉普拉斯变换|傅里叶变换|能量|复核结论)(?:　|\n)/gm,'<b class="explainStep">$1</b>')
}
function entry(m,j){
 let info=m.info
 return `<article class="box"><div class="prompt">${m.presetExercise?exerciseRoom.typeset(m.q):esc(m.q)}</div>
 <div class="row between"><span class="tag">${esc(cloudMessage(m)?siplAccount.caption(m.model)+' · '+(effortNames[m.effort]||'模型默认')+(m.channel==='chatgpt'?' · ChatGPT 套餐':' · API'):m.kind||'正在查讲义')}</span><span class="small">${esc(info?.title||'')}</span></div>
 <div class="prose tutor">${explanation(m)}</div>${m.done&&!m.error?siplAccount.evaluate('chat-'+m.ratingId):''}
 ${(m.error||m.done)&&!info?.exercise_id?`<div class="row answerActions">${btn('reuse','带回题目','link',j)}${m.done?btn('follow','继续追问','link',j):''}</div>`:''}
 ${m.error&&m.a?`<p class="description">${esc(m.error)}</p>`:''}
 ${info?.material_id?`<a class="link topgap" href="#library/${encodeURIComponent(info.material_id)}">打开对应资料 →</a>`:''}
 ${!info?.material_id&&info?.materials?.[0]?.group==='section'?`<a class="lessonRef" href="#library/${encodeURIComponent(info.materials[0].id)}">郑君里 · ${esc(info.materials[0].title)}　阅读本节和自测 →</a>`:''}
 ${info?.public_lesson?`<details><summary>本次附带的公开自编材料</summary><p class="prose">${esc(info.public_lesson)}</p></details>`:''}
 ${info?.exercise_id||info?.review_id?exerciseRoom.chatLinks(info):info?sourcePanel(info.rag,info.materials):''}
 ${info?`<details><summary>查看本题依据</summary><div class="reference"><p>${cloudMessage(m)?'已选择向 '+esc(m.kind)+' 发送问题、教师指令和参考讲义。'+(m.prior?'附上了最近一轮对话。':'未附上最近一轮对话。')+(m.personal?'另含学习摘要和教学偏好。':'未发送学习摘要和教学偏好。'):'此条使用本地功能。'}</p><b>课程讲义</b><p>${esc(info.note)}</p><p><b>学习卡</b>　${esc(info.record)}</p>${m.kind==='时移公式核对'?'<p>使用单音示范，核对了延迟前后的频率和相位。</p>':m.kind==='卷积逐项验算'?'<p>程序按下标计算，未用模型推测数值。</p>':m.kind==='讲义示范'?'<p>这一条是本地预写的示范。</p>':`<p><b>教学偏好</b>　${esc(info.style)}</p>`}</div></details>`:''}
 ${m.done&&!m.busy&&!m.error?`<div class="row between divider">${btn('collect',bookmark+' 收藏教学样本','link',j)}${info.key in state.names?btn('into','练习相关题 '+arrow,'link',info.key):''}</div>`:''}
 </article>`
}
function teaching(){
 return title('教学方法','从目标和已知条件出发，支持只提示一步或直接看完整解法。')+`
 <div class="stack strategy">
 <section class="box"><h2>讲解怎样展开</h2><ol>
 <li><b>先看问题要你求什么</b><p>从结果往前推，找出眼下缺少的条件和中间量。第一次遇到术语，会先解释它的意思。</p></li>
 <li><b>把猜想算出来</b><p>用一个小例子推理，再改变条件检查。猜对也值得肯定，接着试一道变式，看看方法是否能复用。</p></li>
 <li><b>用真实作答记录进步</b><p>分别看思路、方法掌握情况和熟练度。只有练习室里的作答形成学习依据，自由提问、查看例题不会被算作掌握。</p></li></ol>
 <a class="link" href="#memory">调整教学偏好 →</a></section>
 <section class="box"><h2>本机和在线问答</h2><p class="description">本机用中文向量和关键词定位资料，也能验算部分题型。更复杂的问题可以交给配置好的豆包、GLM、DeepSeek 或 OpenAI 模型，在线提问会使用完整教师指令。只有你点击在线发送才会使用所选套餐或独立 API。未使用教师视频训练模型。</p>
 <details class="teachRule"><summary>查看完整教师提示词</summary><pre class="teachingCopy">${esc(state.teaching||'')}</pre></details></section>
 </div>`
}
function ask(){
 const plain=!log.length
 const plan=state.channel==='chatgpt',provider=siplAccount.label(state)
 const suggestions=ids=>ids.map(i=>btn('quick',esc(prompts[i])+arrow,'quick',i)).join('')
 const recordingText=activeRun?'本机批次 '+activeRun.slice(0,12):'请先到信号处理页分析一段录音。'
 const name=useRecording?'一起读懂这段录音':plain?'信号与系统 · AI 教师':'问老师'
 const desc=useRecording?'读取你已选定的分析结果，回答时会标明批次。':!state.online_ready?'本机模式可查讲义、读题解和验算部分题型。复杂推导与自由追问需先在设置中配置模型。':'概念、公式推导和解题步骤都可以问。要解一道题，直接写出题目和已知条件。'
 return `<div class="tutorHome ${plain?'starting':''}">
 ${title(name,desc)}
 <form class="box" id="chat">
 <label class="forReader" for="question">输入要请教的问题</label>
 <textarea class="ask" maxlength="${useRecording?180:2000}" id="question" required placeholder="${useRecording?'这段录音有几段人声，最长停顿多久？':'关于信号与系统课程学习，你想问点什么？'}">${esc(draft)}</textarea>
 <div class="chatActions">
 <label class="depthPicker">讲解方式<select id="depth">${Object.entries({auto:'按需讲解',hint:'只提示一步',full:'完整讲解'}).map(([k,v])=>`<option value="${k}" ${depth===k?'selected':''}>${v}</option>`).join('')}</select></label>
 <label class="check recordingCheck"><input id="withRecording" type="checkbox" ${useRecording?'checked':''}>结合当前录音</label>
 ${log.length?btn('fresh','新话题'):''}
 </div>
 <div class="tutorPickerRow">
 ${useRecording?`<div class="recLine"><span id="recId">${esc(recordingText)}</span><a href="/#audio">返回信号处理 →</a></div>`:'<div id="tutorPicker"></div>'}
 <div class="tutorSend">
 <button id="sendLocal" type="submit" class="${!useRecording&&state.online_ready?'light':'go'}" ${streaming||useRecording&&!activeRun?'disabled':''}>${streaming&&!log.at(-1)?.online?'回答中…':useRecording?'解读录音':'本机提问'}${useRecording||!state.online_ready?right:''}</button>
 ${!useRecording&&state.online_ready?`<button type="submit" class="go" id="remote" data-model="${esc(state.model)}" data-channel="${esc(state.channel)}" data-revision="${esc(state.connection)}" title="${plan?'使用 ChatGPT 套餐或已授权点数':provider+' 按量计费'}" ${streaming?'disabled':''}>${streaming&&log.at(-1)?.online?'回答中…':(plan?'发送给 ChatGPT':'发给 '+provider+'（计费）')+right}</button>`:''}
 </div></div>
 </form>
 <div id="messages" class="stack" aria-live="polite">${log.length?entry(log.at(-1),log.length-1):''}</div>
 <section class="questionExamples" aria-label="提问推荐" ${useRecording&&!activeRun?'hidden':''}><div class="suggestTitle"><h2>你可能想问</h2><small id="suggestInfo" class="small" role="status"></small>${btn('shuffle',refreshIcon+'换一批','link')}</div><div class="box" id="recommended" aria-live="polite">${useRecording&&!activeRun?'':questionRows()}</div></section>
 ${log.length>1?`<details class="questionMore"><summary>更早的问答（${log.length-1}）</summary><div class="stack earlier">${log.slice(0,-1).map(entry).reverse().join('')}</div></details>`:''}
 ${!useRecording?`<details class="questionMore"><summary>哪些题可以在本机验算？</summary><div class="box"><p class="description">点一道题放入输入框，改一改数值，再点“本机提问”。复杂证明或未支持的表达式可选择在线提问。</p>${practiceExamples.map((q,i)=>btn('fillQuestion',esc(q)+arrow,'quick',i)).join('')}</div></details>
 <details class="questionMore"><summary>更多示例与课程问题</summary><div class="box">${suggestions([0,1,2,3,4,5,6,7,8,9,10,11])}</div></details>`:''}
 </div>`
}
function memory(){
 let rows=Object.entries(state.cards).filter(([k,c])=>c.attempts)
 return title('我的学习卡','只把实际作答作为学习依据。查看讲解不会记作答对。')+exerciseRoom.card()+
 `<div class="info"><section class="stack"><form id="preferences" class="box"><h2><label for="pref">希望老师怎样教你？</label></h2>
 <textarea id="pref" rows="3" maxlength="220" required>${esc(preferenceDraft??state.preferences)}</textarea>
 <div class="actions"><span class="small">用于后续的模型问答</span><button class="go">保存偏好</button></div></form>
 ${rows.map(([k,c])=>`<article class="box"><div class="row between"><h2>${state.names[k]}</h2>${btn('into','继续练习 '+arrow,'link',k)}</div>
 <section class="assessment">${(c.assessment||[]).map((s,i)=>`<p><strong>${['思路','方法掌握情况','熟练度'][i]}</strong>　${esc(s)}</p>`).join('')}</section>
 ${Object.entries(c.skills).map(([name,d])=>`<div class="divider"><h3>${esc(name)}</h3><p class="description">${esc(d.label)} · ${d.with_hint?'用过提示':'未用提示'}</p>
 <p class="small">最近依据　${esc(d.evidence)}</p>${d.prior?`<p class="small">以前的依据　${esc(d.prior)}</p>`:''}</div>`).join('')}
 <div class="note">下次先练　${esc(c.exercise.skill)}</div>
 <div class="row between topgap">${btn('undo','撤销最近一次','link',k)}${btn('clear','移除这项记录','erase',k)}</div>
 </article>`).join('')||'<div class="box empty"><h2>还没有自编题记录</h2><p class="description">可从练习室选择自编题，练习基础运算。</p><a href="#learn" class="link topgap">打开练习室 →</a></div>'}</section>
 <aside class="stack"><div class="box"><h2>自编题 · 已练 ${rows.length} / 7 项</h2><p class="description">每项只保留近期作答、能力摘要和一次撤销记录。数据存在本机项目目录。</p><a class="light btn topgap" href="/api/export/card" download>导出学习卡</a></div>
 <div class="box"><h3>想保留一次好讲解？</h3><p class="description">主动收藏后才进入样本库。练习记录和偏好不会自动拿去训练。</p><a class="link topgap" href="#pool">复核教学样本 ${arrow}</a></div></aside></div>`
}
const stages={pending:'待复核',train:'训练候选',eval:'留作测试'}
function samples(){
 const count=s=>pool.filter(x=>x.stage===s).length
 const display=pool.map(r=>`<article class="box" data-edit="${r.id}"><div class="row between"><h3>${state.names[r.topic]||'课程问答'}</h3><span class="tag">${stages[r.stage]}</span></div>
 <div class="sample topgap"><label>问题与必要背景<textarea rows="2" class="editQ" maxlength="2000">${esc(r.question)}</textarea></label>
 <label>理想讲解<textarea rows="6" class="editA" maxlength="3500">${esc(r.response)}</textarea></label></div>
 <h3 class="divider">这段讲解有用吗？</h3>
 ${reviewBlock(r)}
 <p class="small topgap">先去掉个人信息。建议把相近的题归到同一组，避免泄露测试答案。</p>
 <div class="row topgap">${btn('train','复核为训练候选','go',r.id)}${btn('eval','留作测试','light',r.id)}${btn('pending','暂存待复核','link',r.id)}${btn('remove','删除','erase',r.id)}</div></article>`).join('')
 return title('教学样本','先听学生的反馈，再核对讲解，最后看学生能否独立解出变式。')+
 `<div class="info"><section class="stack">${pool.length?'<details class="demo-wrap"><summary>试试卷积评价示例</summary>'+reviewDemo()+'</details>':reviewDemo()}${display||'<div class="box empty"><h2>从一次好讲解开始</h2><p class="description">练习或问答后，点“收藏”保留讲解。你可以改写老师的回复，再决定它用来教学还是检验效果。</p><a href="#ask" class="link topgap">去问老师 →</a></div>'}</section>
 <aside class="box"><h2>复核进度</h2>${Object.entries(stages).map(([s,t])=>`<div class="row between divider"><span>${t}　${count(s)}</span>${count(s)&&s!=='pending'?`<a class="link" href="/api/export/${s}" download>导出 JSONL</a>`:''}</div>`).join('')}
 <p class="description divider">这一步只准备数据。以后用同一组测试题比较微调前后的讲解，进步明确再考虑切换模型。</p></aside></div>`
}
function confirmDrop(name,why){
 const d=$('#confirm')
 $('#warn').textContent=name;$('#why').textContent=why;d.returnValue=''
 return new Promise(res=>{d.onclose=()=>res(d.returnValue==='yes');d.showModal()})
}
page.addEventListener('keydown',e=>{if(e.target.matches('.tick')&&['Enter',' '].includes(e.key)){e.preventDefault();act('tick',e.target.dataset.id,e.target)}})
function paintChat(){
 if(view()!=='ask'||!$('#messages'))return
 $('#messages').innerHTML=log.length?entry(log.at(-1),log.length-1):''
}
async function send(q,force=false,reset=false,materialId='',keepDraft=false,exerciseId=''){
 if(streaming)return notify('老师还在回答上一问。')
 if(!q.trim())return notify('先写下问题。')
 if(siplAccount.sensitive(q))return notify('请勿在问题中粘贴密钥。')
 if(force&&useRecording)return notify('请先关闭“结合工作台当前录音”。')
 if(useRecording&&!activeRun)return notify('还没有选定的录音。请先到信号处理页完成一次分析。')
 if(useRecording&&q.length>180)return notify('结合录音的问题请控制在 180 字以内。')
 if(force&&!state.online_ready)return notify(desktopBridge?'请先在设置中选择模型，核对权限。':'请重新启动并在启动窗口输入密钥。')
 let prev=(reset||(force&&!usePrior)||!log.at(-1)?.done)?null:log.at(-1)
 if(force&&restrictedMessage(prev))prev=null
 const local=!force
 const presetExercise=local&&!!exerciseId
 if(local&&!reset&&!materialId&&!useRecording&&prev?.info?.exercise_id&&
    /第\s*[一二三四五六七八九十\d]+\s*步|^((这[道个]?题|这一步)[，, ]*)?(再讲|没懂|不懂|验算|检查|完整讲解|换一题|变式|自检|提示一步|完整解法)/.test(q.trim())){
    exerciseId=prev.info.exercise_id
 }
 const settings={effort,depth,personal:force&&useCard,recording:local&&useRecording,material_id:local?materialId:'',last_material:local&&!useRecording?prev?.info?.material_id||'':''}
 if(force){
   Object.assign(settings,{connection:state.connection,channel:state.channel,model:state.model})
   if(prev?.a)settings.prior_connection=prev.connection
 }
 if(local)settings.recording_id=activeRun
 if(exerciseId){
   if(force)return notify('练习室题目只在本机讲解。')
   prev=null
   Object.assign(settings,{exercise_id:exerciseId,recording:false,recording_id:'',material_id:'',last_material:''})
 }
 if(local&&(prev?.info?.private||prev?.info?.material_id||useRecording))prev=null
 if(reset&&!materialId&&!keepDraft)log=[]
 useCard=usePrior=false
 let m={q,a:'',busy:true,online:force,connection:state.connection,presetExercise,ratingId:crypto.randomUUID()}
 if(log.length>=8)log.shift()
 log.push(m);if(!materialId&&!keepDraft)draft='';streaming=true
 try{
 await show()
 let res=await api('ask',{question:q,prior:prev?.a?(prev.q+'\n'+prev.a).slice(-480):'',last_key:prev?.info?.key||'',mode:force?'model':'auto',...settings})
 let reader=res.body.getReader(),decoder=new TextDecoder(),buf=''
 while(true){
 const chunk=await reader.read()
 if(chunk.done)break
 buf+=decoder.decode(chunk.value,{stream:true})
 let parts=buf.split('\n');buf=parts.pop()
 for(const line of parts){
 const data=JSON.parse(line)
 if(data.info)Object.assign(m,data)
 if(data.text)m.a+=data.text
 if(data.error)m.error=data.error
 if(data.done)m.done=true
 }
 paintChat()
 }
 if(!m.done&&!m.error)m.error='回答未完整接收，请核对网络连接。'
 }catch(e){m.error=e.message}
 finally{
   m.busy=streaming=false
   if(!m.error&&useRecording)newQuestions=true
   if(force&&m.error&&state.channel!=='offline'){
     try{await refresh();if(!state.online_ready)desktopBridge?.postMessage('account-changed')}catch{}
   }
   if(view()==='ask'){draft=$('#question')?.value||'';await show();$('#messages article')?.scrollIntoView({block:'start'})}
 }
}
function freezePractice(flag){
 for(const el of page.querySelectorAll('#pick,#practice input,#practice textarea,#practice button,[data-act=tick]'))el.disabled=flag
}
async function practice(action,txt='',guess=false,k=topic){
 if(practicePending)return
 practicePending=true
 freezePractice(true)
 try{
 let c=state.cards[k],e=c.exercise
 const submitted=inProgress[k]
 const data=await api('practice',{topic:k,version:c.ver,action,answer:txt,guess})
 if(data.status==='unclear'){notify(data.text);return}
 if(data.status!=='help'&&inProgress[k]===submitted)delete inProgress[k]
 if(['clear','undo'].includes(data.status))notify(data.text)
 if(k===topic)result=['help','clear','undo'].includes(data.status)?null:{...data,topic:k,exercise:e,raw:txt,guess}
 await refresh();await show()
 if(k===topic&&result)$('.feedback')?.scrollIntoView({block:'nearest'})
 }finally{practicePending=false;freezePractice(false)}
}
function choose(k){
 if(practicePending){if($('#pick'))$('#pick').value=topic;return}
 exerciseRoom.basic()
 result=null;topic=k;if(view()==='learn')show();else location.hash='learn';window.scrollTo(0,0)
}
const practiceExamples=[
 'x=[1,2,3]，h=[4,5]，求线性卷积',
 'x(t)=u(t)-u(t-2)，h(t)=u(t)-u(t-3)，求卷积',
 'x(t)=e^(-2t)u(t)，求傅里叶变换和能量',
 '因果系统 H(s)=6/[(s+2)(s+3)]，求冲激响应、阶跃响应和稳定性',
 'x[n]=cos(3πn/4)，求最小正周期',
 'x=[1,2,3,4]，求4点DFT',
 'X[k]=[4,0,0,0]，求IDFT',
 'x=[1,2,1]，h=[1,-1,2]，求4点循环卷积',
 '5kHz单音以8kHz采样，混叠到多少Hz'
]
async function act(a,id,b){
 if(['reuse','follow','fillQuestion'].includes(a)){
   const el=$('#question')
   if(!el||streaming)return
   if(a!=='follow'){
     const question=a==='reuse'?log[id]?.q:practiceExamples[id]
     if(!question)return
     if(el.value.trim()&&el.value!==question){notify('输入框中还有草稿，已保留。请先处理草稿。');el.focus();return}
     if(useRecording&&question.length>180)return notify('请先关闭“结合当前录音”。')
     el.value=draft=question
   }
   el.focus();el.scrollIntoView({block:'center'})
   if(a==='follow'&&Number(id)!==log.length-1)notify('追问默认衔接最近一轮。要问更早的问题，请先点“带回题目”。')
   return
 }
 if(a==='shuffle'){refreshQuestions();return}
 if(a==='suggest'){
   const selected=recommendations.items()[Number(id)]
   if(selected&&recommendations.source()==='model'){
     const input=$('#question')
     if(input.value.trim()&&input.value!==selected.q){input.focus();return notify('输入框里有草稿，清空后再选择推荐题。')}
     input.value=draft=selected.q;input.focus();input.scrollIntoView({block:'center'});return
   }
   if(selected)return send(selected.q,false,true,selected.id||'',true)
   return
 }
 if(a==='tick'){
 const val=$('#answer'),n=val.value.trim()
 if(n&&!/^第?\d+\s*秒?$/.test(n))return notify('已写下思路，可直接在回答框修改数值。')
 val.value='第'+id+' 秒';inProgress[topic]={text:val.value,guess:$('#guess').checked}
 $('#pin').setAttribute('transform','translate('+b.dataset.x+' 0)');$('#pin').style.display=''
 return
 }
 if(a==='topic'||a==='into')return choose(id)
 if(a==='next')return choose(topic)
 if(a==='show'||a==='hint'||a==='undo')return practice(a,'',false,id||topic)
 if(a==='clear'&&await confirmDrop('移除这项学习记录？','将清除这一项的成绩和进度，保留你的教学偏好与收藏。'))return practice('clear','',false,id)
 if(a==='askLesson'){
 if(streaming)return notify('请等老师答完上一问。')
 depth='hint';useRecording=false
 const question=(result?.exercise||state.cards[topic].exercise).question+' 请讲解这道题的第一步。'
 history.pushState({},'','#ask')
 return send(question,false,true,'',true)
 }
 if(a==='fresh'){if(streaming)return;log=[];draft='';useCard=usePrior=false;depth='auto';return show()}
 if(a==='quick'){useRecording=Number(id)>=15;history.replaceState({},'',useRecording?'#recording':'#ask');return send(prompts[id],false,true,'',true)}
 if(a==='collect'){
 const p=id==='lesson'
 const item=p?{question:result.question+(result.raw?'\n学生作答：'+result.raw+(result.guess?'（猜测）':''):''),response:result.text,topic}
 :{question:log[id].q,response:log[id].a,topic:log[id].info.key}
 await api('samples',item)
 notify('已收藏到待复核列表。');b.disabled=true;b.textContent='已收藏';return
 }
 if(a==='remove'){
 if(!await confirmDrop('删除这段教学样本？','只删除这一条收藏。'))return
 await api('samples/'+id,null,'DELETE');sampleDrafts.delete(id);notify('已删除');return show()
 }
 if(Object.keys(stages).includes(a)){
 const box=b.closest('article'),item=pool.find(r=>r.id===Number(id))
 const submitted=sampleDrafts.get(id)
 const saved=await api('samples',{id:item.id,feedback:readFacts(box),stage:a,topic:item.topic,question:box.querySelector('.editQ').value,response:box.querySelector('.editA').value})
 if(sampleDrafts.get(id)===submitted)sampleDrafts.delete(id)
 notify('已保存 · '+stages[saved.stage]);return show()
 }
}
async function safe(work){
 if(posting)return
 posting=true
 try{await work()}catch(e){notify(e.message||'操作未完成，请重试。')}
 finally{posting=false}
}
page.addEventListener('click',ev=>{
 const b=ev.target.closest('[data-act]');if(!b)return
 const {act:a,id}=b.dataset
 if(['quick','suggest','shuffle'].includes(a))act(a,id,b).catch(e=>notify(e.message));else safe(()=>act(a,id,b))
})
page.addEventListener('submit',ev=>{
 ev.preventDefault()
 if(ev.target.id==='chat'){
   const remote=ev.submitter?.id==='remote'
   if(remote){
     const d=ev.submitter.dataset
     if(d.revision!==state.connection||d.channel!==state.channel||d.model!==state.model)return notify('模型设置已变化，请核对后再发送。')
   }
   return send($('#question').value.trim(),remote)
 }
 safe(async()=>{
 if(ev.target.id==='practice')await practice('answer',$('#answer').value.trim(),$('#guess').checked)
 if(ev.target.id==='preferences'){
   const saved=$('#pref').value
   const r=await api('preferences',{text:saved.trim()})
   if(preferenceDraft===saved)preferenceDraft=null
   await refresh();notify(r.feedback)
 }
 })
})
function rememberDraft(e){
 if(e.target.id==='pref')preferenceDraft=e.target.value
 const box=e.target.closest('article[data-edit]')
 if(box)captureSample(box)
}
page.addEventListener('input',rememberDraft)
page.addEventListener('change',rememberDraft)
page.addEventListener('change',e=>{if(e.target.id==='pick')choose(e.target.value)
 if(e.target.id==='depth')depth=e.target.value
 if(e.target.id==='withRecording'){useRecording=e.target.checked;usePrior=useCard=false;history.replaceState({},'',useRecording?'#recording':'#ask');show().catch(e=>notify(e.message))}
 })
page.addEventListener('input',e=>{if(e.target.id==='question')draft=e.target.value;if(e.target.id==='answer'||e.target.id==='guess')inProgress[topic]={text:$('#answer').value,guess:$('#guess').checked};if(e.target.id==='answer'&&$('#pin'))$('#pin').style.display='none'})

page.addEventListener('keydown',e=>{
 if(e.target.id==='question'&&e.key==='Enter'&&e.ctrlKey&&!e.isComposing){e.preventDefault();if(!streaming)$('#chat').requestSubmit($('#sendLocal'))}
})
window.addEventListener('hashchange',chatMode)
if(desktopBridge)desktopBridge.addEventListener('message',async e=>{
 if(typeof e.data==='string'&&e.data.startsWith('accepted-run:')){
  const id=e.data.slice(13)
  activeRun=/^[0-9a-f]{32}$/.test(id)?id:''
  if($('#recId'))$('#recId').textContent=activeRun?'本机批次 '+activeRun.slice(0,12):'请先到信号处理页分析一段录音。'
  if(useRecording&&$('#sendLocal')){
    $('#sendLocal').disabled=streaming||!activeRun
    $('.questionExamples').hidden=!activeRun
    if(activeRun)refreshQuestions()
  }
  return
 }
 if(typeof e.data==='string'&&e.data.startsWith('route:')){deskHidden=false;openTeaching(e.data.slice(6));return}
 if(e.data==='desk-hidden'){deskHidden=true;discardQuestions();siplPicker.hide();usePrior=useCard=false;return}
 if(e.data==='saved')notify('文件已保存。')
 if(e.data==='save-failed')notify('保存失败，请检查保存位置。')
 if(e.data!=='settings-updated')return
 try{
  const priorConnection=state?.connection,priorSetting=state?.course_model
  await refresh()
  if(state.connection!==priorConnection||state.course_model!==priorSetting){
    discardQuestions()
    if(!useRecording)recommendations.refresh(false,log.map(m=>m.q))
    newQuestions=deskHidden
  }
  useCard=usePrior=false
  if(view()==='ask')await show()
  notify(state.online_ready?'模型设置已更新。':state.channel==='chatgpt'?(state.paused?'已暂停，请先查看用量。':'请查看 ChatGPT 账号的模型权限。'):state.channel!=='offline'?'请核对服务商密钥和模型权限。':'已切回本机模式。')
 }catch(error){notify('未能读取设置，请重新打开课堂。')}
})
show().catch(e=>{page.textContent='课堂暂时没有连接上，请刷新重试。'+e.message})
