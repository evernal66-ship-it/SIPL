
'use strict'
const $=id=>document.getElementById(id)
const all=sel=>Array.from(document.querySelectorAll(sel))
const icon=name=>`<svg aria-hidden="true"><use href="#i-${name}"/></svg>`
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const pct=n=>n.toFixed(2)+'%'
const signed=n=>(n<0?'':'+')+n.toFixed(2)
const unitSec=t=>t===Number(t.toFixed(2))?t.toFixed(2):(Math.floor(t*1000)/1000).toFixed(3)
const period=([a,z])=>`${unitSec(a)}–${unitSec(z)} s`
const defaults=mode=>({mode,threshold:.18,q:30,window:256})
const demo=()=>({demo:true,wav:null,ref:null})
const titleFor={fixed:'固定门限',blind:'盲测估计',compare:'对照调参'}
const labels={
 analyze_spectrum_tool:'找干扰',design_and_apply_notch_filter_tool:'压低干扰',
 detect_speech_events_stft_tool:'标记时间',evaluate_events:'核对标准答案',compare_threshold:'对照门限',quality:'测量音量和频带',vad:'估计人声时段',enhance:'人声增强',pitch:'测量音高',sound_search:'原声分类与向量检索',advisor:'方案复核'
}
const modeNotes={
 fixed:'按你填的门限检查一次。想复现老师的示例，使用 0.18、Q = 30 和 256 点窗。',
 compare:'先用指定门限。只有去噪通过且定位未通过时，才根据同源参考的评分调整，最多检测 3 次。包含评分反馈。',
 blind:'先根据这段录音的背景强弱估计门限，再核对可用的答案。底噪不断或没有停顿时，结果可能不可靠。'
}
let current=null,sources=demo(),mode='compare',track=1,view='wave'
let busy=false,asking=false,exporting=false,checking=false,config={online:false,model:'',efforts:[]}
let toastTimer=null,stopAt=null,playWatch=0,trackVersion=0,clipIndex=-1
const audio=$('audio')
const desktopBridge=window.chrome?.webview
let localBusy=false
const plot=new SignalPlots(seek)
function sync(name,value){
  all(`[data-${name}]`).forEach(b=>{
    const hit=b.dataset[name]===String(value)
    b.classList.toggle('selected',hit);b.setAttribute('aria-pressed',String(hit))
  })
}
function say(msg){
  clearTimeout(toastTimer);$('toast').textContent=msg;$('toast').hidden=false
  toastTimer=setTimeout(()=>{$('toast').hidden=true},3800)
}
function alertUser(msg){
  $('problem').textContent=msg;$('problem').hidden=!msg
  if(msg)$('problem').scrollIntoView({block:'nearest'})
}
function closeMenu(){
  $('exports').hidden=true;$('download').setAttribute('aria-expanded','false')
}
function params(){
  return {mode,threshold:mode==='blind' ? 0.18 : $('threshold').valueAsNumber,
          q:$('q').valueAsNumber,window:Number($('window').value)}
}
function modified(){
  if(!current)return false
  const p=params()
  return Object.keys(p).some(k=>p[k]!==current.report.options[k])
}
function lockUI(){
  const changed=modified(),running=busy||asking||exporting||checking||localBusy
  for(const btn of all('#longResult button'))btn.disabled=running
  studioLock(changed,running)
  $('loading').hidden=!busy
  $('zipFile').disabled=checking
  for(const el of all('#checkDialog [data-close]'))el.disabled=checking
  for(const id of ['import','resetDemo','readSample','runFile','rerun','defaults','undo','threshold','q','window','checkNow'])$(id).disabled=running
  for(const b of all('[data-mode]'))b.disabled=running
  if(mode==='blind')$('threshold').disabled=true
  $('askOpen').disabled=running||!current||changed
  document.querySelector('.toTeacher')?.setAttribute('aria-disabled',String(running||changed))
  $('taskPanel').hidden=!current
  for (const el of all('#taskPanel button, #taskPanel input, #taskDepth')) el.disabled=running||changed
  $('taskGo').textContent=localBusy?'执行中…':'本机执行'
  for (const el of all('.appSettings')) el.disabled=asking
  $('verify').disabled=running||!current||changed
  $('download').disabled=running||!current||changed
  if($('download').disabled)closeMenu()
  $('goDetail').disabled=busy||!current
  lockDetails(running,changed)
  lockWorkbench(changed,running)
  $('send').disabled=insightBusy()||!config.online||!$('question').value.trim()||running||changed
}
function setMode(next){
  mode=next;sync('mode',mode)
  $('thresholdName').textContent=mode==='compare'?'起始门限':mode==='fixed'?'能量门限':'门限（自动估计）'
  if(mode==='blind'){$('threshold').value='';$('threshold').placeholder='自动估计'}
  else if(!$('threshold').value)$('threshold').value='0.18'
  $('modehelp').textContent=modeNotes[mode]
  lockUI()
}
function fill(p){
  $('q').value=p.q;$('threshold').value=p.threshold;$('window').value=p.window
  setMode(p.mode)
}
function payload(src,more={},zip=null){
  const fields={demo:src.demo,wav_size:src.wav?.size||0,ref_size:src.ref?.size||0,...more}
  const bytes=new Blob([src.wav,src.ref,zip].filter(Boolean),{type:'application/octet-stream'})
  return ['?'+new URLSearchParams(fields).toString(),bytes]
}
async function api(path,data,asBlob=false){
  const binary=data instanceof Blob
  const cfg=data===undefined?{}:{
    method:'POST',headers:{'X-Classroom':'1','Content-Type':binary?'application/octet-stream':'application/json'},
    body:binary?data:JSON.stringify(data)
  }
  let res
  try{res=await fetch('/speech/'+path,{...cfg,cache:'no-store',credentials:'omit',redirect:'error'})}
  catch{throw new Error(desktopBridge?'计算服务没有响应。请重新打开 SIPL。':'没有连到本机工作台。请确认启动窗口仍在运行，使用本次启动显示的地址。')}
  if(!res.ok){
    let detail
    try{detail=(await res.json()).detail}catch{}
    throw new Error(typeof detail==='string'?detail:res.status===422?'输入格式不符。请检查参数范围。':'本机处理失败，请检查文件与参数后重试。')
  }
  if(asBlob)return res.blob()
  return res.json()
}
function acceptRun(data,src,dialog=false){
  const previous=current?.report.run_id
  const priorDigest=current?.report.input_sha256
  const resetView=!current||dialog||src.demo!==sources.demo||!$('entry').hidden
  const firstFull=!!src.survey&&src.survey!==sources.survey
  sources=src;current=data
  surveyRender()
  if(dialog){
    retainImport=false
    if($('importDialog').open)$('importDialog').close()
  }
  $('workspace').hidden=false;$('taskResult').hidden=true
  const sameInput=data.report.input_sha256&&data.report.input_sha256===priorDigest
  if(!sameInput)$('instruction').value=''
  $('taskChoices').replaceChildren()
  if(resetView)view='wave'
  track=defaultTrack(data)
  prepareBench(src,data)
  fill(data.report.options)
  renderAll();setTrack(track,true)
  if(!sameInput)$('question').value=''
  $('apiAnswer').replaceChildren()
  acceptView(dialog,firstFull)
  paintBench()
  if(previous&&previous!==data.report.run_id)void api('forget',{run_id:previous}).catch(()=>{})
}
async function run(src,p,dialog=false){
  if(busy||asking||checking||exporting||localBusy)return
  const modal=dialog&&$('importDialog').open
  const fresh=modal&&!src.demo&&!src.reading&&!src.survey
  const start=fresh?{connection:config.connection||'',model:config.model,effort:voiceEffort,channel:config.channel,automatic:config.automatic}:null
  const frozen=modal?all('#importDialog button,#importDialog input,#importDialog select').filter(e=>e.id!=='scanStop').map(e=>[e,e.disabled]):[]
  busy=true;lockUI();alertUser('');stopPlayback()
  for(const [e] of frozen)e.disabled=true
  $('importError').textContent=modal?'正在本机分析，请稍候…':''
  try{
    if(src.entire){
      src=await scanRecording(src,p)
      $('importError').textContent='全程计算已完成，正在生成首个片段的详细分析…'
    }
    const requestOptions=fresh?{...p,fresh:true,connection:start.connection}:{...p}
    if(src.survey)Object.assign(requestOptions,{survey:src.survey.group,parts:src.survey.rows.length})
    const [suffix,body]=payload(src,requestOptions)
    const data=await api('run'+suffix,body)
    if(src.survey&&src.survey.rows[src.part].source_sha256!==data.report.input_sha256){
      await api('forget',{run_id:data.report.run_id});throw Error('片段来源发生变化，请重新导入原始音频。')
    }
    acceptRun(data,src,dialog)
    if(fresh&&start.automatic)autoInsight(data,start)
  }catch(e){
    if(dialog&&$('importDialog').open)$('importError').textContent=e.message
    else alertUser(e.message)
    if(!current){$('metadata').textContent='示例暂时无法载入，可以重试或导入文件。';$('resetDemo').hidden=false}
  }finally{
    busy=false
    for(const [e,disabled] of frozen)e.disabled=disabled
    lockUI()
    if(modal)inputMedia.controls()
  }
}

// 本机任务与可选在线问答分开。试算阶段不替换图表和可导出的记录。
async function executeLocal(instruction,manual=false){
  if(!current||busy||asking||checking||exporting||localBusy||modified()||!instruction.trim())return
  const run_id=current.report.run_id
  const locationBefore=routeChange
  localBusy=true;lockUI();alertUser('');stopPlayback()
  $('taskChoices').replaceChildren();$('taskSources').replaceChildren()
  $('taskResult').hidden=false;$('taskHeading').textContent='正在本机处理…';$('taskText').textContent=''
  try{
    const result=await api('task',{run_id,instruction,depth:$('taskDepth').value})
    if(result.source_id!==current.report.run_id)throw new Error('录音已切换，请针对当前录音重新执行。')
    if(result.updated)acceptRun(result.updated,sources)
    $('taskHeading').textContent=result.title
    $('taskText').textContent=result.text
    $('taskSources').innerHTML=sourcePanel(result.rag,result.materials)
    if($('taskDepth').value==='hint'){
      const explain=document.createElement('button')
      explain.className='outlined';explain.textContent='接着完整讲解'
      explain.onclick=()=>{$('taskDepth').value='full';executeLocal(instruction.replace(/只提示一步|只给一个提示|给个提示/g,''))}
      $('taskChoices').appendChild(explain)
    }
    if(manual&&$('instruction').value===instruction)$('instruction').value=''
    if(locationBefore===routeChange&&$('portal').hidden&&$('entry').hidden){
      if(result.similar){$('soundDetails').open=true;openPage('voice');$('soundDetails').scrollIntoView({block:'start'})}
      if(result.figure){openPage('plots');void showPicture(result.figure)}
    }
    for(const v of result.choices){
      const b=document.createElement('button')
      b.className='outlined';b.textContent=`采用门限 ${v} 重新分析`
      b.onclick=()=>executeLocal(`用门限 ${v} 重新分析`)
      $('taskChoices').appendChild(b)
    }
  }catch(e){
    $('taskHeading').textContent='当前分析未改动'
    $('taskText').textContent=e.message
    if(manual&&/sk-|密钥|密码/i.test(instruction)&&$('instruction').value===instruction)$('instruction').value=''
  }finally{
    $('taskResult').hidden=false;localBusy=false;lockUI()
  }
}
$('taskForm').onsubmit=e=>{e.preventDefault();executeLocal($('instruction').value,true)}
$('taskHide').onclick=()=>{$('taskResult').hidden=true}
for(const b of all('[data-job]'))b.onclick=()=>executeLocal(b.dataset.job)

// 播放与候选段。可切换同一位置的处理前后音频。
function syncPlayer(){
  if(!current)return
  const act=!audio.paused&&!audio.ended
  $('play').setAttribute('aria-label',act?'暂停':'播放');$('play').innerHTML=icon(act?'pause':'play')
  all('[data-clip]').forEach(b=>{
    const playing=act&&Number(b.dataset.clip)===clipIndex
    b.classList.toggle('playing',playing)
    b.querySelector('i').innerHTML=icon(playing?'pause':'play')
    b.setAttribute('aria-pressed',String(playing))
  })
}
function position(t){
  if(!current)return
  t=Math.max(0,Math.min(current.report.seconds,t||0))
  $('elapsed').textContent=t.toFixed(2);$('seek').value=t
  $('seek').setAttribute('aria-valuetext',t.toFixed(3)+' 秒')
  plot.cursor(t)
}
function seek(t){
  if(!current)return
  stopAt=null;clipIndex=-1
  audio.currentTime=Math.min(t,current.report.seconds);position(audio.currentTime);syncPlayer()
}
function tick(){
  cancelAnimationFrame(playWatch)
  if(stopAt!=null&&audio.currentTime>=stopAt){
    const end=stopAt;stopAt=null;clipIndex=-1;audio.pause();audio.currentTime=end
  }
  position(audio.currentTime)
  if(!audio.paused&&!audio.ended)playWatch=requestAnimationFrame(tick)
}
function playAudio(){
  stopLine()
  audio.play().catch(err=>{if(err.name!=='AbortError')say('浏览器无法播放当前音频。请尝试导出 WAV 试听。')})
}
function setTrack(n,reset=false,forcePlay=false){
  if(!current)return
  if(!current.charts.tracks[n])return
  stopLine()
  const v=++trackVersion,t=reset||audio.ended?0:audio.currentTime,again=forcePlay||(!reset&&!audio.paused)
  track=n;audio.pause();stopAt=null;clipIndex=-1
  audio.onloadedmetadata=()=>{
    if(v!==trackVersion)return
    audio.currentTime=Math.min(t,current.report.seconds)
    position(t)
    if(again)playAudio()
  }
  audio.src='data:audio/wav;base64,'+current.charts[trackKeys(current)[track]]
  audio.volume=Number($('volume').value)
  sync('track',track);syncPlayer();sync('view',view)
  plot.update(current,track,view);position(t)
  syncTrackControls()
  setClipHint()
}
function playSegment(i){
  stopLine()
  if(!audio.paused&&clipIndex===i){audio.pause();return}
  const [a,z]=current.charts.visibleEvents[i]
  audio.currentTime=a;stopAt=z;clipIndex=i
  playAudio();syncPlayer()
}
audio.onplay=()=>{syncPlayer();tick()}
audio.onpause=()=>{cancelAnimationFrame(playWatch);syncPlayer();position(audio.currentTime)}
audio.onended=()=>{stopAt=null;clipIndex=-1;syncPlayer();position(current.report.seconds)}
audio.onseeked=()=>position(audio.currentTime)
audio.ontimeupdate=()=>{if(stopAt!=null&&audio.currentTime>=stopAt)tick()}
$('play').onclick=()=>{
  if(!audio.paused){audio.pause();return}
  stopAt=null;clipIndex=-1
  if(audio.ended||audio.currentTime>=current.report.seconds-.001)audio.currentTime=0
  playAudio()
}
$('restart').onclick=()=>seek(0)
$('seek').oninput=e=>seek(+e.target.value)
$('volume').oninput=e=>audio.volume=+e.target.value
all('[data-track]').forEach(b=>b.onclick=()=>{if(track!==+b.dataset.track)setTrack(+b.dataset.track)})
all('[data-view]').forEach(b=>b.onclick=()=>{view=b.dataset.view;sync('view',view);plot.update(current,track,view)})

// 自测和本地解释均从同一批次的数字生成，不复用上一份文件。
function badge(grade){
  return grade?`<span class="pill ${grade.passed?'pass':'fail'}">${grade.passed?'通过':'未通过'}</span>`:'<span class="pill unknown">无法判定</span>'
}
const why=g=>g?.reasons.length?`<p class="reason">${esc(g.reasons.join('，'))}。</p>`:''
const radius=r=>r.radius===null?'没有可检查的极点':`${r.poles} 个极点，最大模 ${r.radius.toFixed(8)}`
function scores(r){
  const a=r.node1,b=r.node2
  $('resultTitle').textContent=b?'本轮自测':'本轮录音分析'
  if(!a||!b){naturalScores(r);return}
  const first=a?`<strong class="big ${a.passed?'good':'bad'}">${signed(a.delta_snr)} <em>dB</em></strong>
     <p>信噪比从 ${signed(a.snr_in)} 到 ${signed(a.snr_out)} dB</p>`:'<strong class="big dim">信号测量</strong>'
  const second=b?`<strong class="big ${b.passed?'good':'bad'}">${pct(b.score)}</strong>
     <div class="scorebar" aria-hidden="true"><span style="width:${.6*b.iou}%"></span><span style="width:${.4*b.accuracy}%"></span></div>
     <div class="splitNums"><div><small>交并比 · 占六成</small><strong>${pct(b.iou)}</strong></div>
     <div><small>帧一致率 · 占四成</small><strong>${pct(b.accuracy)}</strong></div></div>
     <p>找到 ${b.count} 段，标准 ${b.expected_count} 段　·　漏 ${b.false_negative} 帧，多报 ${b.false_positive} 帧</p>`:
     `<strong class="big dim">无同源自测</strong><p>${esc(r.issue)}</p>`
  $('scores').innerHTML=`<div class="node"><div class="row">节点一　去噪效果${badge(a)}</div>${first}
    <p>${esc(radius(r))}</p>${why(a)}</div>
    <div class="node"><div class="row">节点二　口令定位${badge(b)}</div>${second}${why(b)}</div>
    <div class="trials"><div class="row"><h3>${titleFor[r.options.mode]}</h3><small>采用门限 ${r.threshold}</small></div>
      ${r.trials.map((t,i)=>`<div class="trial ${i===r.selected?'selected':''}"><span>门限 ${t.threshold}</span><span>${t.active} 帧</span>
      <b>${t.grade?pct(t.grade.score):'未评分'}</b><small>${i===r.selected?'已选':'试算'}</small></div>`).join('')}
      <p class="tip">${esc(r.trials.length>1?'用了本段参考的反馈。此结果仅供调参对照。':r.stop)}</p>
    </div>`
}
function grades(r){
  const a=r.node1,b=r.node2
  let doc=`<p>${titleFor[r.options.mode]}　·　采用门限 ${r.threshold}　·　${r.frame_count} 帧</p>
   <h3>1　声音有没有更接近干净版本？</h3><p>比较滤波前后的信号与误差之比。信噪比至少提高 8 分贝，还要至少有四个极点，每个极点到原点的距离都小于 1。</p>`
  if(!a||!b){
    doc+=`<p>${esc(radius(r))}。</p><h3>2　标记和答案重合吗？</h3><p>你可以先听候选段。两个检查点都要用到同一份录音生成的标准答案。</p><div class="calcNote">${esc(r.issue)}</div>`
  }else{
    const yes=b.intersection,no=b.correct-yes
    doc+=`<div class="math">${a.snr_out.toFixed(2)} − (${a.snr_in.toFixed(2)}) ≈ <strong>${signed(a.delta_snr)} dB</strong><br>${esc(radius(r))}。${a.passed?'本项通过。':'本项未通过。'}</div>${why(a)}
      <h3>2　把 ${b.total} 帧当成 ${b.total} 道判断题</h3>
      <p>每帧的中心落在标准口令时间内，答案就是“有”。老师标了 ${b.actual} 个“有”，电脑标了 ${b.predicted} 个“有”。其中 ${yes} 个位置重合，漏检 ${b.false_negative} 帧，多报 ${b.false_positive} 帧。还有 ${no} 个位置，两边都答“没有”。</p>
      <div class="math">交并比只看一方或双方标为有的地方<br>${yes} ÷ (${b.actual} ＋ ${b.predicted} − ${yes}) ≈ <strong>${pct(b.iou)}</strong><br><br>帧一致率还要算上双方都没标的空隙<br>(${yes} ＋ ${no}) ÷ ${b.total} ≈ <strong>${pct(b.accuracy)}</strong></div>
      <h3>3　按两项的原始数值算综合分</h3>
      <div class="math">0.6 × (${yes} ÷ ${b.union||'0.00000001'}) ＋ 0.4 × (${b.correct} ÷ ${b.total}) ≈ <strong>${pct(b.score)}</strong></div>
      <p>综合分至少 80%，并且段数相同才通过。标准 ${b.expected_count} 段，电脑保留 ${b.count} 段。${b.passed?'本项通过。':'本项未通过。'}</p>${why(b)}
      <p class="calcNote">假设全答“没有”，普通正确率仍有 ${b.total-b.actual} ÷ ${b.total} ≈ ${pct((b.total-b.actual)/b.total*100)}，交并比为 0%。这样就能看出交并比的作用。实际代码在交并比分母多加了 0.00000001，避免除零。判分前不取整。</p>`
  }
  $('grades').innerHTML=doc
}
function renderAll(){
  const {report:r,charts:c}=current
  $('filename').textContent=sources.demo?'三声合成口令':sources.reading?'中文朗读与背景声':sources.label||sources.wav.name
  $('source').textContent=sources.demo?'DEMO':sources.reading?'合成示例':sources.tag||'本机 WAV'
  $('readSample').hidden=false
  $('resetDemo').hidden=false
  $('metadata').textContent=`${r.seconds.toFixed(3)} 秒　·　${r.fs.toLocaleString('zh-CN')} Hz　·　${r.analysis_channel}　·　${r.frame_count} 帧`
  $('seek').max=r.seconds;$('duration').textContent=r.seconds.toFixed(2)+' s'
  renderDetails(r,c)
  $('warnings').textContent=r.warnings.map(x=>(r.acoustic.voice.status==='course'?'':'课程检测 · ')+x).join(' ')
  scores(r);grades(r)
  $('res').textContent=`频率格距 ${Number((r.fs/r.samples).toPrecision(5))} Hz`
  $('peakTable').innerHTML=c.peak_levels.map(p=>`<div class="peakLine"><b>${p.hz} Hz · ${p.hz>800?'疑似哨声':'疑似工频'}</b><span>${p.before.toFixed(5)} → ${p.after.toFixed(5)}</span></div>`).join('')||'<p class="empty">课程条件未匹配，课程音轨直通。人声增强的处理结果单独显示。</p>'
  $('trace').innerHTML=r.trace.map((item,i)=>`<li><i>${i+1}</i><div><b>${esc(labels[item.tool]||item.tool)}</b><p>${esc(item.result)}</p></div></li>`).join('')+`<li><i>✓</i><div><b>结束本轮</b><p>${esc(r.stop)}</p></div></li>`
  const jump=document.createElement('button');jump.className='bare';jump.textContent='返回上方调整门限、Q 和窗长 ↑'
  jump.onclick=()=>$('parameters').scrollIntoView({block:'start'})
  $('scores').appendChild(jump)
  $('batch').textContent='本机批次　'+r.run_id.slice(0,12)+'　·　'+titleFor[r.options.mode]
}
$('rules').onclick=()=>$('scoreDialog').showModal()
$('undo').onclick=()=>fill(current.report.options)
$('defaults').onclick=()=>fill(defaults('fixed'))
all('[data-mode]').forEach(b=>b.onclick=()=>setMode(b.dataset.mode))
for(const id of ['q','threshold','window'])$(id).oninput=lockUI
$('rerun').onclick=()=>{
  if(!$('threshold').reportValidity()||!$('q').reportValidity())return
  run(sources,params())
}
$('resetDemo').onclick=()=>run(demo(),defaults('compare'))

// 导入只传本机文件内容到本机服务，真实文件名留在当前浏览器。
const staged={wav:null,ref:null}
const inputMedia=localInput()
document.querySelector('.toTeacher').addEventListener('click',e=>{
  if(e.currentTarget.getAttribute('aria-disabled')==='true'){e.preventDefault();say('请先完成当前分析或撤销参数改动。')}
})
$('longResult').onclick=surveyClick
for(const a of all('a[href="/"]'))a.addEventListener('click',e=>{e.preventDefault();window.scrollTo(0,0)})
const emptyName={wav:'点击选择或拖入录音',ref:'选择同源 ref.npz（可选）'}
function choose(kind,file){
  staged[kind]=file||null
  $(kind+'Name').textContent=file?file.name:emptyName[kind]
  $('removeRef').hidden=!staged.ref;$('importError').textContent=''
  if(!file)$(kind+'File').value=''
  if(kind==='wav')inputMedia.select(file)
}
for(const kind of ['wav','ref']){
  const target=$(kind+'Drop')
  $(kind+'File').onchange=e=>choose(kind,e.target.files[0])
  target.ondragover=e=>{e.preventDefault();target.classList.add('drag')}
  target.ondragleave=()=>target.classList.remove('drag')
  target.ondrop=e=>{
    e.preventDefault();target.classList.remove('drag')
    if(busy||inputMedia.capturing()||$(kind+'File').disabled)return
    if(e.dataTransfer.files.length!==1){$('importError').textContent='每个位置一次请选择一个文件。';return}
    $(kind+'File').value='';choose(kind,e.dataTransfer.files[0])
  }
}
$('removeRef').onclick=()=>choose('ref',null)
$('runFile').onclick=()=>{
  try{
    const src=inputMedia.input()
    if(src)run(src,defaults($('importMode').value),true)
  }catch(e){$('importError').textContent=e.message}
}
$('importDialog').onclose=()=>{if(!retainImport){choose('wav',null);choose('ref',null)}}
all('[data-close]').forEach(b=>b.onclick=()=>b.closest('dialog').close())
all('dialog').forEach(d=>{
  d.oncancel=e=>{if(d.id==='importDialog'&&busy||d.id==='checkDialog'&&checking)e.preventDefault()}
})

// 导出与复核均绑定当前批次。下载的文件不包含模型问答或本机文件名。
$('download').onclick=()=>{
  const open=$('exports').hidden
  $('exports').hidden=!open;$('download').setAttribute('aria-expanded',String(open))
}
document.addEventListener('click',e=>{if(!e.target.closest('.download'))closeMenu()})
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!$('exports').hidden){closeMenu();$('download').focus()}})
function save(blob,ext,id=current.report.run_id){
  const url=URL.createObjectURL(blob),a=document.createElement('a')
  a.href=url;a.download=`SIPL-${id.slice(0,12)}${ext}`
  document.body.appendChild(a);a.click();a.remove()
  setTimeout(()=>URL.revokeObjectURL(url),30000)
}
$('onlyAudio').onclick=()=>{
  closeMenu()
  const bytes=Uint8Array.from(atob(current.charts.filtered),ch=>ch.charCodeAt(0))
  save(new Blob([bytes],{type:'audio/wav'}),'-filtered.wav')
}
$('onlyJson').onclick=()=>{
  closeMenu();save(new Blob([JSON.stringify(current.report,null,2)+'\n'],{type:'application/json'}),'.json')
}
$('allFiles').onclick=async()=>{
  closeMenu();exporting=true;lockUI()
  try{save(await api('export',{run_id:current.report.run_id},true),'.zip')}
  catch(e){alertUser(e.message)}
  finally{exporting=false;lockUI()}
}
$('verify').onclick=()=>{
  $('checked').textContent='';$('zipFile').value='';$('zipName').textContent='选择本版本导出的完整 ZIP'
  $('against').textContent=`用${sources.demo?'内置示例':sources.wav.name}和${sources.demo||sources.ref?'所选参考':'无参考设置'}重算，文件上限 64 MiB。`
  $('checkDialog').showModal()
}
$('zipFile').onchange=()=>{
  $('zipName').textContent=$('zipFile').files[0]?.name||'选择本版本导出的完整 ZIP'
  $('checked').textContent=''
}
$('checkNow').onclick=async()=>{
  const file=$('zipFile').files[0]
  $('checked').className=''
  if(!file||!file.size||file.size>64*1024**2){$('checked').textContent='请先选择不超过 64 MiB 的完整结果包。';return}
  checking=true;lockUI();$('checked').textContent='本机正在重算并核对文件…'
  try{
    const [suffix,body]=payload(sources,{},file)
    const v=await api('verify'+suffix,body)
    if($('zipFile').files[0]!==file||!$('checkDialog').open)return
    $('checked').className='success'
    $('checked').textContent=`重算一致。批次 ${v.run_id.slice(0,12)}，采用门限 ${v.threshold}。${v.node2?'定位综合分 '+pct(v.node2.score)+'。':v.issue}复核一致只表示能复现这次结果。`
  }catch(e){if($('zipFile').files[0]===file&&$('checkDialog').open)$('checked').textContent=e.message}
  finally{checking=false;lockUI()}
}

// 本机给出数字和原理。用户主动追问可让模型调用测量工具。
function help(topic){
  const r=current.report,b=r.node2
  const gap=(r.options.window-r.noverlap)*1000/r.analysis_fs,width=r.options.window*1000/r.analysis_fs
  const replies={
    records:`WAV 是能播放的录音。NPZ 把一组组数据按名字存起来。完整结果包中的 stage2_result.npz 保存去噪波形和滤波器数据，stage3_result.npz 保存本次 ${r.frame_count} 帧的检查时刻、每帧的 0 或 1、最终 ${r.events.length} 段时间和门限 ${r.threshold}。\n评分需要核对原始判断。显示的秒数会四舍五入，短段也可能消失，所以不能拿起止时间反推。两份文件和报告共用批次号 ${r.run_id.slice(0,8)}…，可在 frames.csv 里读每一帧。`,
    summary:`这一轮找到了 ${r.events.length} 个候选声段。${r.events.slice(0,6).map(period).join('、')}${r.events.length>6?' 等，完整列表见工作台。':''}\n${r.notches.length?'程序尝试压低 '+r.notches.join(' 和 ')+' Hz 的干扰。':'没有发现符合课程条件的突出干扰峰。'}这只能说明哪里像在发声，无法识别说了什么。${r.warnings.join('')}`,
    frames:`把整段声音算成一个数，很难知道哪一刻开始响。本次一次看 ${width} 毫秒，往右挪 ${gap} 毫秒，一共检查 ${r.frame_count} 次。这样上一帧边缘的声音会来到下一帧中间，轻声更容易被检查到。两头临时补零，移动半窗是本例的选择。`,
    iou:'交并比看时间有没有圈准。两边都圈到的格子除以至少一边圈过的格子。漏掉口令和多圈噪声都会让它变小。'+
       (b?`\n本次正确圈到 ${b.intersection} 帧，漏了 ${b.false_negative} 帧，多圈 ${b.false_positive} 帧。交并比约为 ${b.intersection} ÷ ${b.union||'0.00000001'} ＝ ${pct(b.iou)}。双方都没圈的 ${b.correct-b.intersection} 帧不会抬高交并比。`:'\n没有同一次生成的标准答案，本次不能计算交并比。'),
    score:b?`电脑和标准答案都说“有”的有 ${b.intersection} 帧，都说“没有”的有 ${b.correct-b.intersection} 帧。这两类加起来是 ${b.correct} 帧。普通正确率为 ${b.correct} ÷ ${b.total} ≈ ${pct(b.accuracy)}。\n交并比单独算，为 ${pct(b.iou)}。老师让交并比占六成、普通正确率占四成，综合分为 ${pct(b.score)}。还要检查段数，本轮保留 ${b.count} 段，标准 ${b.expected_count} 段。${b.passed?'定位通过。':'定位未通过。'}`:r.issue
  }
  if(topic==='summary'&&r.acoustic.voice.status!=='course')replies.summary=voiceSummary(r)
  $('localAnswer').textContent=replies[topic];sync('help',topic)
}
all('[data-help]').forEach(b=>b.onclick=()=>help(b.dataset.help))
let voiceEffort='default'
function voiceControls(){
  for(const id of ['voicePicker','insightPicker']){
    siplPicker.bind($(id),config,voiceEffort,next=>{
      voiceEffort=next;voiceControls();lockUI()
    },say,()=>asking||insightBusy())
  }
  $('budget').disabled=asking
  $('budgetLabel').hidden=!config.online
}
function ready(){
  const plan=config.channel==='chatgpt'
  const provider=siplAccount.label(config)
  $('apiState').innerHTML='<i></i>'+(config.startup==='connecting'?'连接中':config.startup==='failed'?'连接未确认':config.online?provider:config.channel&&config.channel!=='offline'?'待核对权限':'本机模式')
  const localNote=$('offlinePortal')
  if(localNote)localNote.hidden=!!config.online||!desktopBridge
  $('askForm').hidden=!config.online
  $('quickHelp').open=!config.online
  voiceEffort=config.default_effort||'default'
  paintPolicy()
  voiceControls()
  $('usage').hidden=!plan
  $('billing').textContent=billingLabel(config)+'。点击发送会使用所选模型额度。'
  $('apiNote').textContent=config.online?
    plan?siplAccount.caption(config.model)+' · 使用 ChatGPT 套餐。模型会按问题调用本机测量工具，每次返回测量值后可能继续请求。':
    provider+' · '+config.model+'。工具追问可能产生多次按量计费请求。'+(config.model_checked?'':'密钥与模型权限尚未验证。'):
    desktopBridge?plan?(config.paused?'已暂停在线请求。请在设置中核对权限。':'请在设置中核对 ChatGPT 账号权限。'):'本机模式仅提供内置讲解。配置模型后，可根据本次录音继续追问并调用分析工具。':
    '浏览器离线模式仅提供本机讲解。需要在线答疑时，请打开 SIPL 公用版。'
  lockUI()
}
if(desktopBridge){
  for(const b of all('.appSettings')){
    b.hidden=false
    b.onclick=()=>{if(!asking)siplAccount.open()}
  }
  desktopBridge.addEventListener('message',async event=>{
    if(event.data==='show-home'){showPortal();return}
    if(event.data==='show-audio'){enterAudio();return}
    if(event.data==='desk-hidden'){++routeChange;siplPicker.hide();stopPlayback();inputMedia.hide();lockUI();return}
    if(event.data==='saved')say('文件已保存。')
    if(event.data==='save-failed')say('未能保存文件，请检查保存位置。')
    if(event.data!=='settings-updated')return
    try{
      config=await api('status');ready()
      say(config.online?'模型设置已更新，尚未发送问题。':config.channel==='chatgpt'?'请查看 ChatGPT 账号的模型权限。':config.channel!=='offline'?'请核对密钥和模型权限。':'已切换为本机模式。')
    }catch(e){config={online:false,model:'',efforts:[]};ready();say(e.message)}
  })
}
$('askOpen').onclick=()=>{
  const r=current.report
  help('summary')
  $('quickHelp').open=!config.online
  $('trialLabel').hidden=!(r.options.mode==='compare'&&r.node1?.passed)
  $('allowTrials').checked=false
  lockUI();$('askDialog').showModal()
}
$('askDialog').onclose=()=>{siplPicker.hide();lockUI()}
for(const id of ['question','budget','allowTrials']){
  $(id).oninput=()=>{lockUI()}
}
$('askForm').onsubmit=async e=>{
  e.preventDefault()
  if($('send').disabled||!config.online||!current)return
  if(siplAccount.sensitive($('question').value)){
    lockUI()
    $('apiAnswer').textContent='问题中含疑似密钥，请先移除。没有发送。'
    return
  }
  const data={run_id:current.report.run_id,question:$('question').value.trim(),effort:voiceEffort,
      budget:Number($('budget').value),allow_trials:!$('trialLabel').hidden&&$('allowTrials').checked,
      model:config.model,connection:config.connection,consent:({doubao:'send-using-doubao-api',glm:'send-using-glm-api',deepseek:'send-using-deepseek-api',chatgpt:'send-using-chatgpt-plan',api:'send-using-openai-api'})[config.channel]}
  asking=true;lockUI();voiceControls()
  all('#askForm input,#askForm textarea,#askForm select').forEach(el=>el.disabled=true)
  const area=$('apiAnswer')
  area.textContent='等待 '+siplAccount.caption(config.model)+' 返回解释。关闭此对话框不会撤销已经发出的请求。'
  area.scrollIntoView({block:'nearest'})
  try{
    const reply=await api('ask',data)
    area.replaceChildren()
    const heading=document.createElement('strong')
    heading.textContent=`${siplAccount.caption(reply.model)}　·　${siplAccount.names[data.effort]}　·　${reply.requests} 次请求`
    area.append(heading)
    const body=document.createElement('p');body.textContent=reply.text;area.append(body)
    area.insertAdjacentHTML('beforeend',sourcePanel(reply.rag))
    for(const call of reply.calls){
      const details=document.createElement('details'),title=document.createElement('summary'),pre=document.createElement('pre')
      title.textContent='查看本机工具记录　'+(labels[call.name]||call.name);pre.textContent=JSON.stringify(call.result,null,2)
      details.append(title,pre);area.append(details)
    }
    const note=document.createElement('small');note.textContent='以本机自测为准。额外对照没有覆盖当前选定的结果。';area.append(note)
  }catch(e){
    area.textContent=e.message+' 本机测量保留。'
    if(config.channel!=='offline'){
      try{
        const latest=await api('status')
        if(!latest.online){config=latest;ready();desktopBridge?.postMessage('account-changed')}
      }catch{}
    }
  }
  finally{
    asking=false;voiceControls();all('#askForm input,#askForm textarea,#askForm select').forEach(el=>el.disabled=false)
    lockUI()
    if($('askDialog').open)area.scrollIntoView({block:'nearest'})
    else say('本次问答已结束，在“提问与讲解”中查看答复。')
  }
}
async function boot(){
  lockUI();sync('view',view);sync('track',track)
  try{config=await api('status')}catch{}
  ready()
  if(desktopBridge&&!config.online&&config.channel==='offline')void siplAccount.start()
  while(config.startup==='connecting'){
    await new Promise(done=>setTimeout(done,600))
    const version=config.connection
    try{
      const next=await api('status')
      if(config.connection!==version)break
      if(next.startup!=='connecting'){
        config=next;ready()
      }
    }catch{break}
  }
}
initAnalysis()
initStudio()
initBench()
boot()
