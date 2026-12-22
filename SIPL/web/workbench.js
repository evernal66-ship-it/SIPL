'use strict'
// 同一导入操作共享一次解读和转写。重算与切换片段只刷新本机测量。
const benchRecords=new WeakMap()
let benchRecord=null,onlineJob=null,lineURL=null,lineUntil=0,lineMark=-1,lineFrame=0
const trackKeys=data=>data.charts.track_keys||['original','filtered',...(data.charts.enhanced?['enhanced']:[])]
const defaultTrack=data=>Math.max(0,trackKeys(data).indexOf(data.report.advice?.selected||'filtered'))
const trackName=key=>current.report.advice?.trials.find(x=>x.key===key)?.name||({original:'原声',filtered:'课程输出',enhanced:'人声增强',adaptive:'备选处理'})[key]
const insightBusy=()=>!!onlineJob
const billingLabel=c=>c.channel==='chatgpt'?'使用 ChatGPT 套餐或已授权点数':c.channel&&c.channel!=='offline'?siplAccount.label(c)+' 按量计费':'本机模式'
function prepareBench(src,data){
  const owner=src.survey||src
  if(!benchRecords.has(owner))benchRecords.set(owner,{result:null,notice:'',asr:null,working:false,progress:'',sent:false,hash:data.report.binding})
  const rec=benchRecords.get(owner)
  if(rec!==benchRecord){
    clearTimeout(toastTimer);$('toast').hidden=true
    if(benchRecord)benchRecord.cancel=true
    stopLine()
    $('scriptLines').replaceChildren()
    $('insightText').replaceChildren()
    $('planContent').replaceChildren()
  }
  benchRecord=rec
  if(src.survey)rec.full=src.survey
}
function lockWorkbench(changed,running){
  const disabled=running||changed||!current
  $('downloadPlan').disabled=disabled
  $('generateInsight').disabled=disabled||insightBusy()||!config.online||config.startup==='connecting'
  $('saveInsight').disabled=disabled||!benchRecord?.result||insightBusy()
  $('withInsight').disabled=$('saveInsight').disabled
  $('askOpen').disabled=disabled||insightBusy()
  $('transcribe').disabled=!benchRecord?.working&&(disabled||current?.report?.acoustic?.voice?.status==='course')
  $('newSession').title=''
  if(onlineJob){
    $('newSession').disabled=true
    $('newSession').title='正在生成本次录音的解读，请稍后再导入。'
    for(const b of all('.appSettings'))b.disabled=true
  }
}
function paintPolicy(){
  const label=siplAccount.caption(config.model)
  const enabled=config.automatic&&config.online&&config.startup!=='failed'
  const msg=config.startup==='connecting'?(config.automatic?'正在连接，成功后每条新录音会自动使用一次模型额度。':'正在连接所选模型，本机分析随时可用。'):
    enabled?label+' · 新录音自动解读一次，使用当前模型额度。':
    config.startup==='failed'?(config.automatic?'连接暂未确认，新录音会重新核对。成功后自动使用一次模型额度。':'暂时无法连接。可在设置中重新核对。'):
    config.online?'本机分析完成后，可按需生成在线解读。':'当前仅使用本机功能。智能解读和模型追问需要先在设置中配置。'
  $('startPolicy').textContent=msg
  $('importPolicy').textContent=msg+(config.automatic&&config.channel!=='offline'?' 只发必要测量值和教学提示，录音和转写留在本机。':'')
  if(benchRecord)paintInsight()
}
function paintBench(){
  const r=current.report,d=r.advice
  if(!d)return
  $('soundKind').textContent=d.label
  $('findingStatus').textContent=sources.survey?'片段 '+(sources.part+1)+'　·　本机分析完成':'本机分析完成'
  $('findingTitle').textContent=d.headline
  $('findingReason').textContent=d.reason
  const q=$('quickTrack'),keys=trackKeys(current)
  const other=d.selected==='original'?d.trials.find(t=>t.key!=='original'):null
  q.hidden=d.selected==='original'&&!other
  q.dataset.track=String(other?keys.indexOf(other.key):defaultTrack(current))
  q.textContent=other?other.name:'推荐 · '+d.name
  const extra=keys.map((k,i)=>({k,i})).filter(o=>o.i>0&&(q.hidden||o.i!==Number(q.dataset.track)))
  $('trackSelect').innerHTML='<option value="" disabled>其他音轨</option>'+extra.map(({k,i})=>`<option value="${i}">${esc(trackName(k))}</option>`).join('')
  $('trackSelect').hidden=!extra.length
  $('track').hidden=false
  syncTrackControls()
  $('comparePlan').textContent=d.trials.length>1?'比较处理方案':'查看处理依据'
  $('moreExports').open=false
  $('planContent').replaceChildren()
  $('analysisDetails').closest('details').open=false
  $('voiceDetails').parentElement.hidden=$('voiceDetails').hidden
  $('voiceDetails').open=false
  $('clipScope').textContent=sources.survey?'下方试听与测量仅对应第 '+(sources.part+1)+' 个片段，片内时间从 0 秒起算。':''
  $('scopeHint').textContent=sources.survey?'本机任务与追问只针对第 '+(sources.part+1)+' 个片段。上方在线解读覆盖原始全程。':'查询当前录音、试算参数或查看讲义。本机任务不消耗在线额度。'
  $('altAudio').innerHTML=esc(trackName('adaptive'))+' <small>WAV</small>'
  $('transcribe').hidden=r.acoustic.voice.status==='course'
  $('scriptTitle').textContent=r.acoustic.voice.status==='course'?'课程口令':sources.survey?'普通话转写 · 整段录音':'普通话转写'
  $('scriptIntro').textContent=r.acoustic.voice.status==='course'?'课程口令按时段检测和评分。合成音没有需要转写的语句。':
    (sources.survey?'按原录音时间分段，点击文字可回听。':'按停顿分行，点击文字可回听。')+' 只在本机运行，不使用在线额度。'
  paintScript()
  paintInsight()
  lockUI()
}
function syncTrackControls(){
  sync('track',track)
  const extra=track!==0&&($('quickTrack').hidden||track!==Number($('quickTrack').dataset.track))
  $('trackSelect').value=extra?String(track):''
  $('trackSelect').classList.toggle('extraSelected',extra)
}
function openComparison(){
  const d=current.report.advice
  const number=n=>n==null?'—':(n>0?'+':'')+n.toFixed(1)
  const rows=d.trials.map(t=>`<div class="planRow">
    <div><b>${esc(t.name)}</b>${t.key===d.selected?'<span>推荐</span>':''}</div>
    <div>${number(t.change_db)}</div><div>${number(t.voice_delta_db)}</div>
    <button class="bare" data-listen="${esc(t.key)}">试听</button>
    <p>${esc(t.reason)}</p></div>`).join('')
  $('planContent').innerHTML=`<p class="planNext">${esc(d.next)}</p>
    <div class="planRow planHead"><div>方案</div><div>段外下降 dB</div><div>段内变化 dB</div><span></span></div>${rows}
    <p class="policyLine">固定同一组候选人声时段。段外下降为正，表示背景更轻。段内变化为负，表示人声段也变轻了。无法比较的位置显示“—”。</p>
    <details open><summary>本机如何做出选择</summary><ol>${d.steps.map(s=>`<li><b>${esc(s.title)}</b>　${esc(s.detail)}</li>`).join('')}</ol>
    ${d.cautions.map(s=>`<p class="policyLine">${esc(s)}</p>`).join('')}</details>`
  $('planDialog').showModal()
}
function saveTrack(key,ext){
  closeMenu()
  if(!current?.charts[key]||modified()||busy)return
  const bytes=Uint8Array.from(atob(current.charts[key]),ch=>ch.charCodeAt(0))
  save(new Blob([bytes],{type:'audio/wav'}),ext)
}
function paintInsight(){
  const a=benchRecord
  if(!a)return
  const thinking=onlineJob===a
  const old=a.result&&!a.full&&a.hash!==current.report.binding
  const sample=sources.demo||sources.reading||current.report.sample==='DEMO'
  const enabled=config.automatic&&config.channel!=='offline'
  $('aiMode').textContent=sample?'示例 · 手动生成':enabled?'新录音自动解读':'按需生成'
  $('aiBadge').textContent=a.result?siplAccount.caption(a.result.model):'智能解读'
  $('insightTitle').textContent=a.full?'整段录音 · '+a.full.stats.seconds.toFixed(1)+' 秒':'本次录音 · '+current.report.seconds.toFixed(2)+' 秒'
  $('insightLink').textContent=thinking?'正在解读':a.result?'查看智能解读':'智能解读'
  $('generateInsight').textContent=thinking?'正在生成…':a.result?'重新生成':'生成解读'
  $('generateInsight').hidden=!config.online
  $('saveInsight').hidden=!a.result
  $('withInsight').hidden=!a.result||old
  $('withInsight').textContent=a.full?'导出含解读的全程报告 ↓':'导出含解读的图文报告 ↓'
  $('insightNote').textContent=config.online?billingLabel(config)+'。每次生成只发送一次测量摘要与内置教学提示。':'在设置中选择可以使用的账号与模型，即可生成解读。'
  $('insightState').textContent=thinking?'正在用 '+siplAccount.caption(a.target.model)+' 解读'+(a.full?'全程汇总':'测量结果')+'，可先查看本机图表。':
    a.notice||(!a.result?(sample?'内置示例不会自动使用额度。':config.online?'根据录音的实际测量，解释处理选择、结果和复听重点。':'已完成本机分析。可在下方提问或查看处理依据。'):'')
  $('insightText').replaceChildren()
  if(a.result){
    const title=document.createElement('p')
    title.className='aiSource'
    title.textContent=(old?'此解读来自改参前的结果，未重新发送。 ':'')+(a.full?'原始全程分析 · '+a.full.rows.length+' 段汇总':'分析批次 '+a.result.run_id.slice(0,8))+'　·　'+siplAccount.names[a.result.effort]+'　·　1 次请求'
    $('insightText').append(title)
    for(const line of a.result.text.split(/\r?\n/).map(l=>l.trim()).filter(Boolean)){
      const strong=/^(?:#{1,5}\s+|\*\*[^*]+\*\*$)/.test(line)
      const el=document.createElement(strong?'h3':'p')
      el.textContent=line.replace(/^#{1,5}\s+/,'').replace(/\*\*([^*]+)\*\*/g,'$1')
      $('insightText').append(el)
    }
    const foot=document.createElement('small')
    foot.textContent='模型依据数值解读，可能有误。可在图表与处理对比中核对。'
    $('insightText').append(foot)
  }
  document.querySelectorAll('[data-survey-insight]').forEach(b=>b.textContent=$('insightLink').textContent+' →')
}
function autoInsight(data,start){
  const a=benchRecord
  if(!a||a.sent)return
  a.sent=true
  if(!data.auto_eligible||!start.connection||!start.model){
    if(!sources.demo&&!sources.reading)a.notice='本次未自动解读。可在设置中核对所选模型后手动生成。'
    paintInsight();return
  }
  void requestInsight(true,start)
}
async function requestInsight(automatic=false,target=null){
  const a=benchRecord
  if(!a||onlineJob||asking||(!automatic&&$('generateInsight').disabled))return
  const r=current.report
  const {connection,channel,model,effort}=target||{...config,effort:voiceEffort}
  onlineJob=a;a.notice='';a.target={channel,model,effort}
  paintInsight();voiceControls();lockUI()
  try{
    const reply=await api('insight',{run_id:r.run_id,automatic,connection,channel,model,effort,
      survey:a.full?.group||'',parts:a.full?.rows.length||0})
    if(reply.run_id!==r.run_id||reply.model!==model||reply.effort!==effort||reply.parts!==(a.full?.rows.length||0))throw Error('响应与录音或模型不匹配，未展示。')
    a.result=reply;a.hash=r.binding
    if(config.startup==='failed'){
      try{config=await api('status');ready()}catch{}
    }
    if(a===benchRecord&&studioPage!=='agent'&&!$('analysisApp').hidden)say('解读完成，在“智能解读”中查看。')
  }catch(e){
    a.notice=e.message+' 已保留本机分析，没有自动重试。'
    if(a===benchRecord){
      try{
        const latest=await api('status')
        if(!latest.online||latest.startup!==config.startup){config=latest;ready();desktopBridge?.postMessage('account-changed')}
      }catch{}
    }
  }finally{
    onlineJob=null
    paintInsight();voiceControls();lockUI()
  }
}
async function saveCombined(){
  const a=benchRecord,r=current?.report,answer=a?.result
  if(!answer||!r||$('withInsight').disabled||(!a.full&&a.hash!==r.binding))return
  exporting=true;lockUI()
  try{
    const source=a.full?fullReport(a.full):await (await api('html',{run_id:r.run_id},true)).text()
    const key=a.full?'<main class="longResult">':'</header>'
    if(!source.includes(key)||a!==benchRecord||r!==current?.report||answer!==a.result)throw Error('录音已改变，未合并报告。')
    const section=`<section><h2>智能解读</h2><p>${esc(siplAccount.caption(answer.model))}　·　${esc(siplAccount.names[answer.effort])}　·　${a.full?'原始全程汇总':'以本批次测量为依据'}</p><div style="white-space:pre-wrap;overflow-wrap:anywhere">${esc(answer.text)}</div><p>模型只读取测量值，可能出错。请对照本机数据核实。</p></section>`
    const html=source.replace(key,()=>key+section)
    save(new Blob([html],{type:'text/html;charset=utf-8'}),a.full?'-全程与解读.html':'-图文与解读.html')
  }catch(e){alertUser(e.message)}
  finally{exporting=false;lockUI()}
}
function saveWritten(){
  const a=benchRecord,result=a?.result
  if(!result)return
  const desc=a.full?'全程分析 · '+a.full.rows.length+' 个片段':'分析批次 '+result.run_id
  const title='SIPL　'+desc+'\r\n'+siplAccount.caption(result.model)+'　·　'+siplAccount.names[result.effort]+'　·　测量值解读\r\n\r\n'
  save(new Blob(['\ufeff',title,result.text,'\r\n\r\n模型仅根据数值解读，可能有误，请与本机报告对照。'],{type:'text/plain;charset=utf-8'}),'-解读.txt',result.run_id)
}

// 转写与整段处理在本机独立运行。时间轴始终使用原始采样点，不累加取整后的片长。
function stopLine(){
  const p=$('linePlayer')
  if(!p)return
  p.pause();p.onloadedmetadata=null
  if(lineURL){URL.revokeObjectURL(lineURL);lineURL=null;p.removeAttribute('src')}
  cancelAnimationFrame(lineFrame)
  lineMark=-1
  for(const b of all('[data-sentence]'))b.setAttribute('aria-pressed','false')
}
function playLine(i){
  if(lineMark===i){stopLine();return}
  stopPlayback()
  const a=benchRecord,row=a.asr.lines[i],p=$('linePlayer')
  const source=a.full?surveySource(a.full,row.part).wav:
    new Blob([Uint8Array.from(atob(current.charts.original),ch=>ch.charCodeAt(0))],{type:'audio/wav'})
  lineMark=i;lineUntil=row.localEnd
  const url=lineURL=URL.createObjectURL(source)
  const tickLine=()=>{
    if(lineURL!==url)return
    if(p.currentTime>=lineUntil||p.ended){stopLine();return}
    lineFrame=requestAnimationFrame(tickLine)
  }
  p.onloadedmetadata=()=>{
    if(lineURL!==url)return
    p.currentTime=row.localStart;p.volume=Number($('volume').value)
    p.play().then(()=>{if(lineURL===url)tickLine()}).catch(()=>{if(lineURL===url){stopLine();say('未能播放这句，请检查本机音频设备。')}})
  }
  p.onerror=()=>{if(lineURL===url){stopLine();say('未能载入这段原声。')}}
  p.onended=()=>{if(lineURL===url)stopLine()}
  p.src=url
  document.querySelector('[data-sentence="'+i+'"]')?.setAttribute('aria-pressed','true')
}
function timestamp(t,subtitle=false){
  const ms=Math.max(0,Math.round(t*1000))
  const two=n=>String(n).padStart(2,'0')
  const time=two(Math.floor(ms/60000)%60)+':'+two(Math.floor(ms/1000)%60)
  return subtitle?two(Math.floor(ms/3600000))+':'+time+','+String(ms%1000).padStart(3,'0'):time+'.'+Math.floor(ms%1000/100)
}
function saveScript(srt){
  const lines=benchRecord?.asr?.lines
  if(!lines?.length)return
  const text=lines.map((r,i)=>srt?`${i+1}\r\n${timestamp(r.start,true)} --> ${timestamp(r.end,true)}\r\n${r.text}\r\n`:r.text).join('\r\n')
  save(new Blob(['\ufeff',text,'\r\n'],{type:'text/plain;charset=utf-8'}),srt?'-转写.srt':'-转写.txt')
}
function paintScript(){
  const a=benchRecord
  if(!a)return
  const lines=a.asr?.lines||[]
  $('transcribe').textContent=a.working?(a.full?'停止转写':'转写中…'):a.asr?'重新转写':a.full?'全程转写':'本机转写'
  $('scriptState').textContent=a.progress||a.asr?.note||''
  $('saveTxt').hidden=$('saveSrt').hidden=!lines.length
  $('scriptLines').innerHTML=lines.map((row,i)=>`<button data-sentence="${i}" aria-pressed="false"><span>${icon('play')}${timestamp(row.start)}</span><span>${esc(row.text)}</span></button>`).join('')
}
async function processTranscript(){
  const a=benchRecord
  if(!a)return
  if(a.working){
    if(a.full){a.cancel=true;$('scriptState').textContent='正在完成当前片段，然后停止。'}
    return
  }
  if($('transcribe').disabled)return
  stopPlayback()
  const total=a.full?.rows.length||1,run_id=current.report.run_id
  const lines=[],notes=new Set()
  let uncertain=0
  a.working=true;a.cancel=false;a.progress='正在加载本机普通话模型…'
  paintScript()
  try{
    for(let i=0;i<total;i++){
      if(benchRecord!==a||a.cancel)break
      if(a.full)$('scriptState').textContent=`正在本机转写第 ${i+1} / ${total} 段…`
      const result=a.full?await api(partEndpoint(a.full,i,'transcribe'),surveySource(a.full,i).wav):
        await api('transcribe',{run_id})
      if(benchRecord!==a||a.cancel)break
      if(a.full?result.index!==i||result.source_sha256!==a.full.rows[i].source_sha256:result.run_id!==run_id)throw Error('转写与当前录音不匹配。')
      if(result.status==='unavailable')throw Error(result.note)
      if(result.status==='uncertain'||/略过/.test(result.note))uncertain++
      const offset=a.full?a.full.bounds[i][0]/a.full.buffer.sampleRate:0
      const span=a.full?(a.full.bounds[i][1]-a.full.bounds[i][0])/a.full.buffer.sampleRate:current.report.seconds
      for(const line of result.segments){
        const start=Math.max(0,line.start),end=Math.min(span,line.end)
        if(!line.text||!(end>start))continue
        lines.push({part:i,start:offset+start,end:offset+end,localStart:start,localEnd:end,text:line.text})
      }
      notes.add(result.note)
    }
    if(benchRecord!==a)return
    if(a.cancel){a.progress='已停止转写，未保存本次未完成的结果。';return}
    a.asr={lines,note:!a.full?[...notes][0]:(lines.length?`整段转出 ${lines.length} 行。分段边界可能切开词语，时间仅供回听。请核对数字、同音字和术语。`:'未得到可靠的普通话文字。')+(uncertain?` 有 ${uncertain} 个片段的部分内容未能确定。`:'')}
    a.progress=''
  }catch(e){a.progress=e.message}
  finally{
    a.working=false
    if(benchRecord===a){paintScript();lockUI()}
  }
}
function partEndpoint(s,i,action){
  return 'part/'+action+'?'+new URLSearchParams({index:i,digest:s.rows[i].source_sha256,mode:s.mode})
}
async function saveEntire(s,button){
  if(exporting||busy||!s||s!==sources.survey)return
  exporting=true;lockUI()
  const previous=button.textContent
  try{
    const blocks=[]
    let header,bytes=0
    for(let i=0;i<s.bounds.length;i++){
      button.textContent=`合成音轨 ${i+1} / ${s.bounds.length}`
      const wav=await api(partEndpoint(s,i,'audio'),surveySource(s,i).wav,true)
      const buf=await wav.arrayBuffer(),m=wavMeta(buf,wav.size)
      if(!m||m.rate!==s.buffer.sampleRate||m.channels!==1||buf.byteLength!==44+2*s.rows[i].samples||new DataView(buf).getUint32(36)!==0x64617461)throw Error('音轨格式与当前录音不符。')
      if(!header)header=buf.slice(0,44)
      bytes+=buf.byteLength-44;blocks.push(buf.slice(44))
    }
    if(bytes!==s.buffer.length*2)throw Error('整段音轨没有完整覆盖录音。')
    const view=new DataView(header)
    view.setUint32(4,bytes+36,true);view.setUint32(40,bytes,true)
    save(new Blob([header,...blocks],{type:'audio/wav'}),'-全程推荐.wav')
  }catch(e){alertUser(e.message)}
  finally{button.textContent=previous;exporting=false;lockUI()}
}
function initBench(){
  $('comparePlan').onclick=openComparison
  $('planContent').onclick=e=>{
    const b=e.target.closest('[data-listen]')
    if(!b)return
    const n=trackKeys(current).indexOf(b.dataset.listen)
    $('planDialog').close()
    const resume=audio.paused
    if(n!==track)setTrack(n,false,resume)
    else if(resume){if(audio.ended)seek(0);playAudio()}
  }
  $('saveRecommendation').onclick=$('downloadPlan').onclick=()=>saveTrack(current.report.advice.selected,'-推荐.wav')
  $('altAudio').onclick=()=>saveTrack('adaptive','-备选.wav')
  $('trackSelect').onchange=e=>{if(e.target.value!=='')setTrack(Number(e.target.value))}
  $('readInsight').onclick=()=>openPage('agent')
  $('transcribe').onclick=processTranscript
  $('scriptLines').onclick=e=>{
    const el=e.target.closest('[data-sentence]')
    if(el)playLine(Number(el.dataset.sentence))
  }
  $('saveTxt').onclick=()=>saveScript(false)
  $('saveSrt').onclick=()=>saveScript(true)
  $('generateInsight').onclick=()=>requestInsight()
  $('saveInsight').onclick=saveWritten
  $('withInsight').onclick=saveCombined
  const area=$('welcome')
  area.ondragover=e=>{e.preventDefault();area.classList.add('dropHere')}
  area.ondragleave=()=>area.classList.remove('dropHere')
  area.ondrop=e=>{
    e.preventDefault();area.classList.remove('dropHere')
    if(busy||inputMedia.capturing()||onlineJob)return
    const files=e.dataTransfer.files
    if(files.length!==1){say('请一次拖入一个音频文件。');return}
    openImport('file')
    choose('wav',files[0])
  }
}
