'use strict'
// 语音轨和课程算法共用同一份输入。试听与高清图都绑定当前批次。
let clipKind='course', activePicture=null, pictureURL=null, pictureBlob=null, picRequest=0
const fmt=(v,unit='',n=1,missing='—')=>v==null?missing:Number(v).toFixed(n)+unit
const dbText=(v,unit=' dBFS')=>fmt(v,unit,1,'静音')
function voiceSummary(r){
  const a=r.acoustic,v=a.voice,m=a.tracks.original
  const msg=v.status==='detected'?`估计有 ${v.intervals.length} 段候选人声，共 ${v.duration_s.toFixed(3)} 秒，占 ${fmt(v.percent,'%')}。`+
    (v.pauses.length?`中间有 ${v.pauses.length} 次停顿，最长 ${v.max_pause_s.toFixed(3)} 秒。`:''):v.note
  return msg+`\n原声平均电平 ${dbText(m.rms_dbfs)}，峰值 ${dbText(m.peak_dbfs)}。`+
    (m.peak_hz==null?'':`最强谱线约为 ${fmt(m.peak_hz,' Hz')}。`)+
    (a.pitch.median_hz==null?'':`估出的基频中位数约为 ${fmt(a.pitch.median_hz,' Hz')}。`)+
    `\n${a.enhancement.detail}\n按课程门限 ${r.threshold} 检查 ${r.frame_count} 帧，保留 ${r.events.length} 段。这是按能量判断，持续的噪声也可能超过门限。`
}

function naturalScores(r){
  const a=r.acoustic,v=a.voice,t=a.tracks,source=t.original
  const human=v.status==='detected'
  const title=human?`${v.intervals.length} 段 <em>·　${v.duration_s.toFixed(3)} 秒</em>`:
      v.status==='course'?'课程合成信号':v.status==='none'?'未检出连续人声':'人声模型未就绪'
  const explain=human?`候选人声占 ${fmt(v.percent,'%')}。${v.pauses.length?`中间停顿 ${v.pauses.length} 次，最长 ${fmt(v.max_pause_s,' 秒',3)}。`:'只有一段，未统计中间停顿。'}`:v.note
  const noise=a.enhancement.applied&&t.filtered.pause_dbfs!=null&&t.enhanced.pause_dbfs!=null
  const diff=noise?t.enhanced.pause_dbfs-t.filtered.pause_dbfs:0
  $('scores').innerHTML=`<div class="node">
   <div class="row">人声活动 <span class="pill unknown">本机估计</span></div>
   <strong class="big ${human?'good':'dim'}">${title}</strong><p>${esc(explain)}</p>
   <div class="splitNums"><div><small>原声平均电平</small><strong>${dbText(source.rms_dbfs)}</strong></div>
   <div><small>基频中位数</small><strong>${fmt(a.pitch.median_hz,' Hz')}</strong></div></div>
  </div><div class="node"><div class="row">${esc(a.enhancement.method)}</div>
   ${noise?`<strong class="big good">${signed(diff)} <em>dB</em></strong><p>增强后人声段外的平均电平变化。用相同的时间区间计算，不等于信噪比变化。</p>`:`<p class="analysisReason">${esc(a.enhancement.detail)}</p>`}
   <button class="bare statsBtn">查看测量和处理方法 →</button>
  </div>
  <div class="trials"><div class="row"><h3>课程基础检测</h3><small>门限 ${r.threshold}</small></div>
  <div class="trial selected"><span>${r.frame_count} 帧</span><span>标出 ${r.trials[r.selected].active} 帧</span><b>${r.events.length} 段</b><small>能量法</small></div>
  <p class="tip">${esc(r.issue)}</p></div>`
  $('scores').querySelector('.statsBtn').onclick=()=>{
    openPage('plots');const block=$('analysisDetails').closest('details')
    block.open=true;block.scrollIntoView({block:'start'})
  }
}
function setClipHint(){
  $('cliphint').textContent=current.charts.visibleEvents.length?`点击试听 · ${trackName(trackKeys(current)[track])}`:''
}
function showClips(kind){
  const {report:r,charts:c}=current
  const v=r.acoustic.voice
  clipKind=kind
  const list=kind==='voice'?v.intervals:r.events
  c.visibleEvents=list
  c.isVoice=kind==='voice'
  sync('list',kind)
  $('cliptitle').textContent=kind==='voice'?'候选人声':v.status==='course'?'候选口令':'课程有声段'
  $('clipcount').textContent=list.length+' 段'
  const empty=kind==='voice'?'未检出连续人声。可切换到课程能量法，查看其他声音。':'没有达到最短时长的能量片段。'
  $('clips').innerHTML=list.length?list.map((e,i)=>`<button class="clip" data-clip="${i}" aria-label="试听第 ${i+1} 段，${period(e)}"><i>${icon('play')}</i><span>第 ${String(i+1).padStart(2,'0')} 段<strong>${period(e)}</strong></span></button>`).join(''):`<p class="empty">${empty}</p>`
  all('[data-clip]').forEach(b=>b.onclick=()=>playSegment(Number(b.dataset.clip)))
  setClipHint()
}
function table(head,rows){
  const cells=(items,tag)=>items.map(item=>`<${tag}>${esc(item)}</${tag}>`).join('')
  return `<div class="statScroll"><table><thead><tr>${cells(head,'th')}</tr></thead><tbody>${rows.map(row=>`<tr>${cells(row,'td')}</tr>`).join('')}</tbody></table></div>`
}
function displaySound(r){
  const a=r.acoustic,env=a.environment,sim=a.similarity,rows=env.windows,block=$('soundDetails'),box=$('soundTable')
  block.hidden=env.status==='course';block.open=false;box.replaceChildren()
  if(block.hidden)return
  const counts=new Map()
  rows.forEach(w=>counts.set(w.label,1+(counts.get(w.label)||0)))
  const heading=[...counts.entries()].sort((a,b)=>b[1]-a[1]).map(([s,n])=>esc(s)+' '+n+' 窗').join('，')
  const soundLink=(w,s)=>w?`<button class="bare rangePlay" data-time="${w.start_s}" data-to="${w.end_s}" aria-label="播放原声 ${s}">${icon('play')} ${s}</button>`:'—'
  box.innerHTML=`<h3>原声的短窗 · Google YAMNet</h3>
  ${rows.length?`<p>${heading}。不同窗口会重叠，不能按窗口数计算时长。分值表示某类声音的线索有多强，不能当作正确率。</p>`:''}
  <p>${esc(env.note)}</p>
  ${rows.length?`<div class="statScroll compareRows"><table><thead><tr><th>窗号</th><th>原声范围（秒）</th><th>声音线索</th><th>模型分值</th><th>最相近的另一窗</th><th>余弦</th></tr></thead><tbody>
  ${rows.map(w=>`<tr><td>${w.index}</td><td>${soundLink(w,fmt(w.start_s,'',3)+'–'+fmt(w.end_s,'',3))}</td><td>${esc(w.label)}</td><td>${fmt(w.score,'',3)}</td><td>${soundLink(rows[w.other-1],'第 '+w.other+' 窗')}</td><td>${fmt(w.cosine,'',3)}</td></tr>`).join('')}</tbody></table></div>`:''}
  ${sim.matches.length?`<h3>候选人声的整段对照 · ${sim.dimension} 维声学特征</h3><p>取课程输出的${esc(sim.method)}特征做比较。${esc(sim.note)}下方按钮播放原声对应的时段。</p>
   <div class="statScroll"><table><thead><tr><th>候选段</th><th>最相近的另一段</th><th>余弦</th></tr></thead><tbody>
    ${sim.matches.map(m=>`<tr><td>${soundLink(a.segments[m.index-1],'第 '+m.index+' 段')}</td><td>${soundLink(a.segments[m.other-1],'第 '+m.other+' 段')}</td><td>${fmt(m.cosine,'',3)}</td></tr>`).join('')}</tbody></table></div>`:''}`
  for(const b of box.querySelectorAll('.rangePlay'))b.onclick=()=>{
    if(!current||r.run_id!==current.report.run_id||busy)return
    const begin=Number(b.dataset.time),end=Number(b.dataset.to)
    audio.pause();clipIndex=-1;stopAt=null
    if(track!==0)setTrack(0)
    const token=trackVersion
    const play=()=>{
      if(token!==trackVersion||r.run_id!==current?.report.run_id)return
      audio.currentTime=begin;stopAt=end;playAudio();syncPlayer()
    }
    if(audio.readyState>=1)play()
    else audio.addEventListener('loadedmetadata',play,{once:true})
  }
}
function displayStats(r){
  const a=r.acoustic,v=a.voice,keys=Object.keys(a.tracks),tr=Object.values(a.tracks)
  const names=keys.map(k=>({original:'原始录音',filtered:'课程输出',enhanced:'人声增强'})[k])
  const rows=[
    ['平均电平 · RMS','rms_dbfs',' dBFS'],['峰值电平','peak_dbfs',' dBFS'],
    ['安静窗口 · P10','low_dbfs',' dBFS'],['较响窗口 · P90','high_dbfs',' dBFS'],
    ['近满幅采样点','near_full',' 点',0],['最强谱线','peak_hz',' Hz',2],
    ['能量加权的频谱中心','centroid_hz',' Hz'],['直流偏置','dc','',5],['过零率','zcr_percent','%',2]]
  if(v.intervals.length)rows.splice(2,0,['人声段内平均电平','speech_dbfs',' dBFS'],['人声段外平均电平','pause_dbfs',' dBFS'])
  const note=v.status==='course'?`课程输出${r.notches.length?'已对 '+r.notches.join('、')+' Hz 做陷波。':'没有执行陷波。'}合成口令按课程规则定位。`:a.enhancement.detail
  $('qualitySummary').innerHTML=`<div><h3>${esc(v.status==='course'?'本轮课程处理':a.enhancement.method)}</h3><p>${esc(note)}</p></div>
   <div><h3>怎样判断效果</h3><p>${a.notes.filter(t=>t!==v.note).map(esc).join(' ')||'切换音轨试听同一时刻，检查停顿处的背景和字头是否同时保留。'}</p></div>`
  $('metricsTable').innerHTML=table(['测量项目',...names],rows.map(([label,key,unit,n])=>[label,...tr.map(m=>fmt(m[key],unit,n,['peak_dbfs','rms_dbfs','high_dbfs','low_dbfs'].includes(key)?'静音':'—'))]))+
   '<p>数字电平用 dBFS 表示，越接近 0 越响。RMS 是均方根，反映这段声音的平均强度。双声道通常取均值。若两路相消使平均信号比强声道低超过 20 分贝，就保留强声道。本次使用'+esc(r.analysis_channel)+'。横线表示缺少可用数据。</p>'
  $('bandTable').innerHTML=table(['频带',...names],tr[0].bands.map((b,i)=>[`${b.lo}–${b.hi} Hz`,...tr.map(t=>fmt(t.bands[i].percent,'%',2))]))+
  `<p>把录音每 20 毫秒分成一小段，按强弱排序。P10 代表较安静的一端，P90 代表较响的一端。P10 只能帮助估计背景，持续说话会影响它。</p>
   <p>直流偏置是波形的平均值，过零率是相邻采样点穿过零点的比例。近满幅按绝对值达到 0.999 计数，出现这些点提示可能失真，仍需试听。</p>
   <p>用输入采样率做频谱分析，频率格距 ${Number(a.bins_hz.toPrecision(5))} Hz。最强谱线看哪个频率最突出，频谱中心按各频率能量加权求平均。频带占比不含直流分量，边界归入较高频带。每一列按自身总能量计算。</p>
   <p>课程输出会单独检查 48–52 Hz 和 850–1650 Hz 内的强峰，再按门限标出能量足够强的帧。人声增强还会检查稳定工频、过强的低频和可从人声段外估计的底噪，证据不足时保留课程输出。</p>`
  if(a.mel){
    const f=a.mel
    $('bandTable').insertAdjacentHTML('beforeend','<h3>梅尔谱与音色变化</h3><p>原声每 '+fmt(f.hop_ms,' 毫秒',2)+' 检查一次，共 '+f.frames+' 帧。用 40 个频带分别衡量功率，再用 13 个系数概括各频带的变化。和课程定位采用不同的分析窗口。</p>'+
      (f.usable?'<p>有效帧的频谱重心中位数为 '+fmt(f.centroid_median_hz,' Hz')+'。从低频往上累计到总功率的 85%，首次达到的频率叫滚降频率，中位数为 '+fmt(f.rolloff85_median_hz,' Hz')+'。</p>':'<p>没有功率足够的帧，不估计频谱重心和滚降频率。</p>')+
      '<details><summary>核对本轮的梅尔谱算法</summary><p>'+esc(f.note)+' 逐帧数据在完整结果包的 mel.csv 中。</p></details>')
  }
  $('voiceDetails').hidden=!v.intervals.length
  $('segmentsTable').replaceChildren()
  if(v.intervals.length){
    $('segmentsTable').innerHTML=table(['段','起点 (s)','终点 (s)','时长 (s)','平均电平 (dBFS)','基频中位数 (Hz)','之后的停顿 (s)'],
     a.segments.map((s,i)=>[s.index,s.start_s.toFixed(3),s.end_s.toFixed(3),s.duration_s.toFixed(3),fmt(s.rms_dbfs),fmt(s.pitch_hz),v.pauses[i]?(v.pauses[i][1]-v.pauses[i][0]).toFixed(3):'—']))+
     `<p>本机模型 Silero VAD 每 32 毫秒判断一次像不像说话。达到 0.50 开始，低于 0.35 结束。先合并小于 0.20 秒的间隙，剔除短于 0.15 秒的段，两端各留最多 30 毫秒。停顿只算相邻人声段之间的空隙。音乐可能误报为人声，音高也可能来自伴奏。</p>
      <p>表中电平来自课程输出。基频表示声音规律振动的快慢，影响听到的音高。用${a.enhancement.applied?'人声增强后的信号':'课程输出'}估计，至少有三个稳定窗口才报告中位数。${esc(a.pitch.note)}</p>`
  }
}
function lockDetails(running,changed){
  const hold=running||changed||!current
  for(const id of ['savePic','saveZoom'])$(id).disabled=hold||!pictureBlob
  $('reportHere').disabled=hold
  $('zoom').disabled=!pictureBlob
}
function clearDetail(){
  if(pictureURL)URL.revokeObjectURL(pictureURL)
  pictureURL=pictureBlob=null
  $('detailPic').hidden=true;$('detailPic').removeAttribute('src')
  $('largePic').removeAttribute('src')
}
async function showPicture(name){
  const r=current.report
  const row=r.figures.find(f=>f.id===name)
  if(!row)return
  activePicture=name;sync('pic',name);$('chartSelect').value=name
  $('imgState').dataset.loading='1'
  const ticket=++picRequest
  clearDetail()
  $('imgState').textContent='正在本机绘图…';$('imgState').hidden=false
  $('readName').textContent=row.title;$('readNote').textContent=row.caption
  $('zoomTitle').textContent=row.title;$('zoomNote').textContent=row.caption
  lockUI()
  try{
    const result=await api('figure/'+name,{run_id:r.run_id},true)
    if(ticket!==picRequest||current.report.run_id!==r.run_id)return
    if(result.type!=='image/png')throw new Error('返回的图像格式无效。')
    pictureBlob=result;pictureURL=URL.createObjectURL(result)
    $('detailPic').src=pictureURL;$('detailPic').alt=row.title+'。'+row.caption
    $('largePic').src=pictureURL;$('largePic').alt=$('detailPic').alt
    $('detailPic').hidden=false;$('imgState').hidden=true
    $('zoomPane').scrollTo(0,0)
  }catch(e){
    if(ticket!==picRequest||current.report.run_id!==r.run_id)return
    $('imgState').textContent=e.message+' 可重新点选图名。'
    $('zoomNote').textContent=e.message
  }finally{if(ticket===picRequest){$('imgState').dataset.loading='';lockUI()}}
}
function renderDetails(r,c){
  const v=r.acoustic.voice
  $('enhancedAudio').hidden=!c.enhanced
  $('clipsAudio').hidden=!v.intervals.length
  $('sourceAudio').hidden=!(sources.reading||sources.converted||sources.recorded)
  $('altAudio').hidden=!c.adaptive
  $('clipSwitch').hidden=!['detected','none'].includes(v.status)
  $('voiceQuery').hidden=$('clipSwitch').hidden
  $('similarQuery').hidden=v.status==='course'
  displaySound(r)
  $('instruction').placeholder=v.status==='course'?'输入本机任务，例如“比较门限 0.18 和 0.02”':'试试“人声有几段”“音高如何”“分析噪声”“查看频谱图”'
  showClips($('clipSwitch').hidden?'course':'voice')
  displayStats(r)
  $('piccount').textContent=`${r.figures.length} 张 · 1920 × 1080`
  $('chartSelect').innerHTML=r.figures.map((p,i)=>`<option value="${esc(p.id)}">${String(i+1).padStart(2,'0')}　${esc(p.title)}</option>`).join('')
  ++picRequest;clearDetail();$('imgState').dataset.loading=''
  activePicture='spectrum';$('chartSelect').value=activePicture;sync('pic',activePicture)
  if(studioPage==='plots')void showPicture(activePicture)
}
async function exportPart(endpoint,ext){
  closeMenu()
  if(!current||busy||localBusy||asking||exporting||checking||modified())return
  const run_id=current.report.run_id
  exporting=true;lockUI()
  try{
    const blob=await api(endpoint,{run_id},true)
    if(run_id===current.report.run_id)save(blob,ext)
  }catch(e){alertUser(e.message)}
  finally{exporting=false;lockUI()}
}
function initAnalysis(){
  $('goDetail').onclick=()=>openPage('plots')
  $('readSample').onclick=async()=>{
    if(busy||localBusy||asking||exporting||checking)return
    stopPlayback();busy=true;lockUI()
    try{
      const blob=await api('reading',undefined,true)
      const wav=new File([blob],'中文朗读示例.wav',{type:'audio/wav'})
      busy=false
      await run({demo:false,reading:true,wav,ref:null},defaults('blind'))
    }catch(e){alertUser(e.message)}
    finally{busy=false;lockUI()}
  }
  for(const b of all('[data-list]'))b.onclick=()=>{
    audio.pause();clipIndex=-1;stopAt=null
    showClips(b.dataset.list);plot.update(current,track,view)
  }
  $('saveReport').onclick=$('reportHere').onclick=()=>exportPart('html','-report.html')
  $('saveFigures').onclick=()=>exportPart('pictures','-figures.zip')
  $('clipsAudio').onclick=()=>exportPart('clips','-speech-clips.wav')
  $('sourceAudio').onclick=()=>{closeMenu();if(sources.wav)save(sources.wav,'-source.wav')}
  $('enhancedAudio').onclick=()=>{
    closeMenu()
    if(current?.charts.enhanced)save(new Blob([Uint8Array.from(atob(current.charts.enhanced),ch=>ch.charCodeAt(0))],{type:'audio/wav'}),'-enhanced.wav')
  }
  $('savePic').onclick=$('saveZoom').onclick=()=>{if(pictureBlob)save(pictureBlob,'-'+activePicture+'.png')}
  const step=amount=>{
    const list=current.report.figures
    const index=(list.findIndex(p=>p.id===activePicture)+list.length+amount)%list.length
    void showPicture(list[index].id)
  }
  $('chartBack').onclick=$('prevImg').onclick=()=>step(-1)
  $('chartNext').onclick=$('nextImg').onclick=()=>step(1)
  $('chartSelect').onchange=e=>showPicture(e.target.value)
  all('[data-pic]').forEach(b=>b.onclick=()=>showPicture(b.dataset.pic))
  $('zoomSize').onclick=()=>{
    const full=$('zoomPane').classList.toggle('pixel')
    $('zoomSize').textContent=full?'适应窗口':'原始大小'
  }
  $('zoomDialog').onkeydown=e=>{
    if(['ArrowLeft','ArrowRight'].includes(e.key)&&!$('zoomPane').classList.contains('pixel')){
      e.preventDefault();step(e.key==='ArrowLeft'?-1:1)
    }
  }
  $('zoom').onclick=$('imgClick').onclick=()=>{
    if(!pictureBlob)return
    $('zoomPane').classList.remove('pixel');$('zoomSize').textContent='原始大小'
    $('zoomDialog').showModal()
  }
}
