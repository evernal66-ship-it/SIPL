'use strict'
// 所有分区只显示同一份已接收的结果。在首页选择其他录音前仍能返回。
let studioPage='overview',studioInput='file',retainImport=false,routeChange=0
function closeOverlays(){
  for(const d of all('dialog[open]')){
    if(d.id==='importDialog')retainImport=true
    d.close()
  }
}
function locationView(place){
  document.body.classList.toggle('atPortal',place==='home')
  $('portal').hidden=place!=='home'
  $('entry').hidden=place!=='entry'
  $('analysisApp').hidden=place!=='workspace'
  const title=place==='home'?'主页':'信号处理'
  document.title='SIPL · '+title
  desktopBridge?.postMessage('title:'+title)
}
function showPortal(){
  ++routeChange
  closeOverlays()
  stopPlayback();closeMenu()
  locationView('home')
  $('dirty').hidden=true
  $('processAction').firstChild.textContent=current?'继续分析 ':'开始分析 '
  window.scrollTo(0,0)
}
function enterAudio(){
  siplAccount.visit('audio')
  ++routeChange
  closeOverlays()
  if(current)openPage(studioPage)
  else showEntry()
}
function stopPlayback(){
  stopLine()
  ++trackVersion
  stopAt=null;clipIndex=-1
  cancelAnimationFrame(playWatch)
  audio.pause()
  syncPlayer()
}
function showEntry(){
  if(busy||checking||exporting||localBusy||asking){say('请稍候，手头的任务还在进行。');return}
  stopPlayback()
  closeMenu()
  $('resumeBar').hidden=!current
  $('resumeName').textContent=current?$('filename').textContent:''
  locationView('entry')
  $('dirty').hidden=true
  window.scrollTo(0,0)
}
function studioLock(changed,running){
  for(const id of ['micEntry','newSession','resume'])$(id).disabled=running
  $('paramsAlert').hidden=!changed||studioPage==='lab'
  $('dirty').hidden=!changed||!$('entry').hidden||studioPage!=='lab'
  $('analysisRail').querySelector('[data-viewpage=survey]').hidden=!sources.survey
  $('askOpen').disabled=running||!current||changed
}
function openPage(page,scroll=true){
  if(!current)return
  if(page==='survey'&&!sources.survey)page='overview'
  if(!all('[data-zone]').some(s=>s.dataset.zone===page))return
  if(page!==studioPage)stopPlayback()
  if(studioPage!==page)++routeChange
  studioPage=page
  locationView('workspace')
  $('workspace').hidden=false
  for(const item of all('[data-viewpage]')){
    if(item.dataset.viewpage===page)item.setAttribute('aria-current','page')
    else item.removeAttribute('aria-current')
  }
  for(const section of all('[data-zone]'))section.hidden=section.dataset.zone!==page
  if(page==='plots'&&activePicture&&!pictureBlob&&$('imgState').dataset.loading!=='1')void showPicture(activePicture)
  const allParts=page==='survey'
  $('source').textContent=allParts?'整段录音':sources.demo?'课程示例':sources.reading?'合成示例':sources.tag||'本机 WAV'
  $('metadata').textContent=allParts?'选择下方任意片段，查看它的波形、图表和人声。':$('metadata').dataset.original
  $('download').parentElement.hidden=allParts
  document.querySelector('.foot').hidden=allParts
  document.querySelector('.toTeacher').hidden=allParts
  $('openSurvey').hidden=!sources.survey||allParts
  $('download').title=sources.survey?'仅导出当前片段，在“全程概览”导出整段报告':'导出当前分析'
  $('exportLabel').textContent=sources.survey?'导出本段':'导出结果'
  closeMenu()
  lockUI()
  if(scroll)window.scrollTo(0,0)
  requestAnimationFrame(()=>plot.refresh())
}
function headlineStats(r){
  const a=r.acoustic,v=a.voice,o=a.tracks.original,detected=v.status==='detected'
  const levels=o.rms_dbfs==null?['静音','']:[fmt(o.rms_dbfs),'dBFS']
  const metrics=r.node2?[
    ['候选口令',r.events.length,'段'],['去噪提升',signed(r.node1.delta_snr),'dB'],
    ['交并比',pct(r.node2.iou),''],['定位综合分',pct(r.node2.score),'']
  ]:v.status==='course'?[
    ['候选口令',r.events.length,'段'],['检查次数',r.frame_count,'帧'],['能量门限',r.threshold,''],['课程评分','无参考','']
  ]:!detected?[
    ['候选人声',v.status==='none'?'未检出':'无法确定',''],
    ['最强谱线',fmt(o.peak_hz),o.peak_hz==null?'':'Hz'],
    ['峰值电平',o.peak_dbfs==null?'静音':fmt(o.peak_dbfs),o.peak_dbfs==null?'':'dBFS'],
    ['原声平均电平',...levels]
  ]:[
    ['候选人声',detected?v.intervals.length:v.status==='none'?'未检出':'模型不可用',detected?'段':''],
    ['人声时长',detected?fmt(v.duration_s,'',3):v.status==='none'?'0':'—',detected||v.status==='none'?'秒':''],
    ['基频中位数',fmt(a.pitch.median_hz),a.pitch.median_hz!=null?'Hz':''],
    ['原声平均电平',...levels]
  ]
  $('snap').innerHTML=metrics.map(([name,value,u])=>'<div><span>'+esc(name)+'</span><b>'+esc(value)+'<small>'+esc(u)+'</small></b></div>').join('')
  const btn=$('openAssessment')
  btn.firstChild.textContent=r.node2?'查看课程评分 ':v.status==='course'?'查看课程检测 ':'查看人声与转写 '
  btn.onclick=()=>{const lab=!!r.node2||v.status==='course';openPage(lab?'lab':'voice');if(lab)$('resultTitle').scrollIntoView({block:'start'})}
  $('metadata').dataset.original=$('metadata').textContent
  $('filename').title=$('filename').textContent
}
function acceptView(dialog,firstFull){
  const id=current.report.run_id
  if(desktopBridge)desktopBridge.postMessage('accepted-run:'+id)
  else try{sessionStorage.setItem('sipl-active',id)}catch{}
  headlineStats(current.report)
  const fresh=dialog||!$('entry').hidden||!$('portal').hidden
  const dest=firstFull?'survey':fresh?'overview':studioPage
  if(!$('portal').hidden){
    studioPage=dest
    $('processAction').firstChild.textContent='继续分析 '
    say('已完成本机分析，点击“信号处理”查看结果。')
  }else openPage(dest,!localBusy)
}
function chooseMode(k,initial=false){
  if(busy||inputMedia.capturing()||(!initial&&k===studioInput))return
  studioInput=k
  const file=k==='file'
  choose('wav',null);choose('ref',null)
  $('importMode').value='blind';$('extraImport').open=false
  $('importDialog').querySelector('.micRow').hidden=file
  $('wavDrop').hidden=!file
  $('refDrop').closest('.files').hidden=!file
  $('importDialog').querySelector('.dialogTitle h2').textContent=file?'导入录音':'现场录音'
  $('importError').textContent=''
  sync('inputmode',k)
  inputMedia.controls()
}
function openImport(k){
  if(busy||asking||localBusy||exporting||checking)return
  stopPlayback()
  if(!retainImport||k!==studioInput)chooseMode(k,true)
  retainImport=false
  $('importDialog').showModal()
}
function relatedTheory(){
  const jump=(id,s)=>'<a href="/classroom#library/z'+id+'">'+id+'　'+s+' →</a>'
  const group=links=>'<div class="linkChapter"><b>郑君里《信号与系统》</b>'+links.map(x=>jump(...x)).join('')+'</div>'
  $('plotBook').innerHTML=group([['3.4','傅里叶变换'],['3.11','抽样定理']])
  $('speechLink').innerHTML=group([['3.4','傅里叶变换'],['3.11','抽样定理']])
}
function initStudio(){
  relatedTheory()
  $('resume').onclick=()=>openPage(studioPage)
  $('newSession').onclick=showEntry
  $('import').onclick=()=>openImport('file')
  $('micEntry').onclick=()=>openImport('mic')
  $('openSurvey').onclick=()=>openPage('survey')
  $('paramsAlert').querySelector('[data-to]').onclick=()=>openPage('lab')
  for(const btn of all('[data-inputmode]'))btn.onclick=()=>chooseMode(btn.dataset.inputmode)
  for(const btn of all('[data-viewpage]'))btn.onclick=()=>openPage(btn.dataset.viewpage)
  $('processPath').onclick=enterAudio
  for(const a of all('.siplLogo,.homeLink'))a.onclick=e=>{e.preventDefault();showPortal()}
  document.querySelector('[data-primary=audio]').onclick=e=>{e.preventDefault();enterAudio()}
  const initial=()=>{if(location.hash==='#audio')enterAudio();else showPortal()}
  window.addEventListener('hashchange',initial)
  initial()
  document.addEventListener('visibilitychange',()=>{if(document.hidden)stopPlayback()})
}
