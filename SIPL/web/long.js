'use strict'
// 先给整段做概览。每个样本恰归属一个片段。每段仍按课程的 8 kHz 副本独立定位。
// 此文件不持久化路径、名称、音频或模型密钥。
function partitionFrames(frames,rate){
  if(!Number.isInteger(frames)||!Number.isInteger(rate)||rate<8000||rate>48000||frames<Math.ceil(rate/4)||frames>rate*601)throw Error('音频范围不支持。')
  const count=Math.ceil(frames/(30*rate))
  return Array.from({length:count},(_,i)=>[Math.floor(frames*i/count),Math.floor(frames*(i+1)/count)])
}
function surveySource(s,i){
  const [start,finish]=s.bounds[i],rate=s.buffer.sampleRate
  const channels=Array.from({length:s.buffer.numberOfChannels},(_,ch)=>s.buffer.getChannelData(ch))
  const clip=analysisPCM(channels,rate,start,finish)
  return {survey:s,part:i,converted:true,demo:false,label:s.label,wav:new File([clip],'analysis.wav',{type:'audio/wav'}),ref:null,
          tag:'片段 '+(i+1)+' / '+s.bounds.length+'　'+(start/rate).toFixed(3)+'–'+(finish/rate).toFixed(3)+' 秒'}
}
function surveyStats(s){
  const fs=s.buffer.sampleRate,n=s.buffer.length
  let power=0,points=0,peak=null,clip=0,voiced=0,spans=[],events=[],known=true
  if(s.bounds.length!==s.rows.length)throw Error('录音尚未全部分析。')
  for(const [i,p] of s.rows.entries()){
    const [l,r]=s.bounds[i],origin=l/fs
    if(r-l!==p.samples||p.fs!==fs||l!==points||p.index!==i)throw Error('片段与时间轴不符，本次汇总已停止。')
    points+=p.samples
    if(p.rms!=null)power+=p.samples*Math.pow(10,p.rms/10)
    if(p.peak!=null)peak=peak==null?p.peak:Math.max(peak,p.peak)
    clip+=p.clip
    if(p.status==='unavailable'||p.status==='course')known=false
    for(const [a,b] of p.intervals){
      const t0=Math.max(0,a)+origin,t1=Math.min((r-l)/fs,b)+origin
      if(t1<=t0)continue
      voiced+=t1-t0
      if(spans.length&&t0-spans.at(-1)[1]<=1e-8)spans.at(-1)[1]=t1
      else spans.push([t0,t1])
    }
    for(const [a,b] of p.events)events.push([a+origin,Math.min((r-l)/fs,b)+origin])
  }
  if(points!==n)throw Error('没有覆盖整段录音，请重新分析。')
  const gaps=spans.slice(1).map((p,i)=>p[0]-spans[i][1])
  return {fs,samples:n,seconds:n/fs,rms:power?10*Math.log10(power/n):null,peak,near_full:clip,
    speech_seconds:known?voiced:null,voice_ratio:known?Math.min(1,voiced*fs/n):null,
    longest_pause_s:known&&gaps.length?Math.max(...gaps):null,voice_intervals:known?spans:null,course_events:events}
}
function surveyHTML(s,focus=-1,offline=false){
  const a=s.stats,n=s.rows.length
  const val=(num,unit='',digits=1)=>num==null?'—':num.toFixed(digits)+unit
  const band=(ranges,y,h,fill)=>ranges.map(([t,z])=>'<rect x="'+(t/a.seconds*1000)+'" y="'+y+'" width="'+((z-t)/a.seconds*1000)+'" height="'+h+'" fill="'+fill+'"/>').join('')
  const dividers=s.bounds.slice(1).map(([t])=>'<path d="M'+(1000*t/a.samples)+' 0v94" stroke="#4e5b72" stroke-dasharray="3 4"/>').join('')
  const strips=s.rows.map((p,i)=>{
    const [l,r]=s.bounds[i],h=p.rms==null?0:Math.max(0,Math.min(1,1+p.rms/80))*37
    return '<rect x="'+(1000*l/a.samples+1)+'" y="'+(93-h)+'" height="'+h+'" width="'+(1000*(r-l)/a.samples-2)+'" fill="#8184c0"/>'
  }).join('')
  const title='录音全程　'+val(a.seconds,' 秒',3)+'　·　'+n+' 个片段'
  const details=s.rows.map((p,i)=>{
    const [l,r]=s.bounds[i]
    const focusLink=offline?(i+1):'<button type="button" class="bare" data-part="'+i+'">'+(i===focus?'当前片段 ':'查看 ')+(i+1)+' →</button>'
    const method=p.channel||'单声道'
    return '<tr'+(!offline&&i===focus?' class="here"':'')+'><td>'+focusLink+'</td><td>'+val(l/a.fs,'',3)+'–'+val(r/a.fs,'',3)+'</td><td>'+val(p.duration,'',2)+'</td><td>'+val(p.rms)+'</td><td>'+val(p.peak_hz)+'</td><td>'+val(p.f0)+'</td><td>'+p.threshold+'</td><td>'+p.events.length+'</td><td>'+esc(method)+'</td></tr>'
  }).join('')
  const rows=s.rows.map((p,i)=>{
    const [l,r]=s.bounds[i]
    const link=offline?String(i+1):'<button type="button" class="bare" data-part="'+i+'">'+(i===focus?'当前片段 ':'查看 ')+(i+1)+' →</button>'
    return '<tr'+(!offline&&i===focus?' class="here"':'')+'><td>'+link+'</td><td>'+val(l/a.fs,'',2)+'–'+val(r/a.fs,'',2)+'</td><td>'+esc(p.advice?.label||'—')+'</td><td>'+val(p.duration,' 秒',2)+'</td><td>'+esc(p.advice?.name||'—')+'</td></tr>'
  }).join('')
  const changed=s.rows.filter(row=>row.advice&&row.advice.selected!=='original').length
  const summary=changed?'建议处理其中 '+changed+' 段，其余保留原声。':'各片段均建议保留原声。'
  const stats=[['候选人声',val(a.speech_seconds,' 秒',2)],['人声占比',val(a.voice_ratio==null?null:a.voice_ratio*100,'%')],['最长段间停顿',val(a.longest_pause_s,' 秒',2)],['平均电平',val(a.rms,' dBFS')],['峰值电平',val(a.peak,' dBFS')],['近满幅点',a.near_full+' 个']]
  return '<div class="surveyTitle"><h2>'+title+'</h2>'+(offline?'':'<div><button class="bare" data-all="html">全程报告</button><button class="bare" data-all="audio">全程推荐 WAV</button><button class="bare" data-all="insight" data-survey-insight>智能解读 →</button></div>')+'</div>'+
    '<p class="surveySummary">'+summary+' 每段按各自的背景和人声条件选轨。分段处的音色和电平可能变化。</p>'+
    '<div class="surveyMetrics">'+stats.map(([k,v])=>'<div><span>'+k+'</span><b>'+v+'</b></div>').join('')+'</div>'+
    '<div class="surveyGraph"><div>候选人声<br>课程有声<br>分段电平</div><svg viewBox="0 0 1000 94" role="img" aria-label="全程语音、课程检测和片段平均电平对照" preserveAspectRatio="none"><rect width="1000" height="94" fill="#ebeef4"/>'+
    band(a.voice_intervals||[],3,19,'#266bdb')+band(a.course_events,32,19,'#b76b29')+strips+dividers+'</svg></div>'+
    '<div class="surveyScale">'+Array.from({length:6},(_,i)=>'<span>'+val(a.seconds*i/5,' s',1)+'</span>').join('')+'</div>'+
    '<p>虚线表示分析片段的边界。蓝紫色柱表示各片段的均方根电平，柱底为 −80 dBFS，柱顶最高为 0 dBFS。人声由本机模型估计，课程有声按频带能量计算。两者可以不同。</p>'+
    (a.voice_intervals===null?'<p>部分时段无法运行人声模型，全程人声数据留空。空白不代表静音。</p>':'')+
    '<div class="surveyRows"><table><thead><tr><th>片段</th><th>起止时间（秒）</th><th>声音线索</th><th>候选人声</th><th>推荐音轨</th></tr></thead><tbody>'+rows+'</tbody></table></div>'+
    '<details class="partDetails"><summary>各段频谱、门限与测量数据</summary>'+(offline?'':'<button class="bare" data-all="json">保存全程数据 JSON</button>')+
    '<div class="surveyRows"><table><thead><tr><th>片段</th><th>起止时间（秒）</th><th>人声（秒）</th><th>电平 dBFS</th><th>最强谱线 Hz</th><th>基频中位数 Hz</th><th>门限</th><th>课程段数</th><th>分析声道</th></tr></thead><tbody>'+details+'</tbody></table></div>'+
    '<p>全程按 '+a.fs+' Hz 的解码副本逐段运行，无遗漏、无重复采样。'+(s.mode==='blind'?'门限按各片段独立估计。':'课程门限固定为 0.18。')+'总电平按各片段的采样点数和均方值计算。独立分析可能把一句话切开，只有首尾相接的人声区间会合并。停顿只算相邻人声段之间的空隙。没有同源参考，不给课程分。破折号表示本次无法确定。</p></details>'+
    (offline?'':'<p><b>分析总览、AI 教师与“导出本段”仅对应所选片段。</b> 片内从 0 秒起算。切换片段会恢复全程分析时的参数。单独调整片段门限不会改写全程概览。</p>')
}
function surveyRender(){
  const target=$('longResult'),s=sources.survey
  target.hidden=!s
  if(!s){target.replaceChildren();return}
  target.innerHTML=surveyHTML(s,sources.part)
}
async function scanRecording(src,params){
  const dlg=$('importDialog'),output=$('scanMessage'),stop=$('scanStop')
  const s={buffer:src.entire,label:src.label,mode:params.mode,rows:[],group:crypto.randomUUID().replaceAll('-','')}
  s.bounds=partitionFrames(s.buffer.length,s.buffer.sampleRate)
  const original=Array.from(dlg.querySelectorAll('button,input,select')).filter(b=>b!==stop).map(el=>[el,el.disabled])
  const canceled=()=>{throw Error('本次整段分析已停止。已保留原来的录音和结果。')}
  let cancel=false
  stop.onclick=()=>{cancel=true;stop.disabled=true;output.textContent='正在完成当前片段，然后停止…'}
  stop.disabled=false;$('scanBox').hidden=false
  for(const [el] of original)el.disabled=true
  try{
    $('importError').textContent=''
    for(let i=0;i<s.bounds.length;i++){
      if(cancel)canceled()
      output.textContent='本机整段分析　'+(i+1)+' / '+s.bounds.length+'　请保持应用打开'
      const part=surveySource(s,i)
      const p=await api('survey?index='+i+'&mode='+encodeURIComponent(s.mode)+'&group='+s.group,part.wav)
      if(p.index!==i)throw Error('片段编号不符，请重新导入长录音。')
      s.rows.push(p)
      if(cancel)canceled()
    }
    s.stats=surveyStats(s)
    const pick=s.rows.findIndex(r=>r.duration>0)
    return surveySource(s,Math.max(0,pick))
  }finally{
    for(const [el,disabled] of original)el.disabled=disabled
    stop.onclick=null;$('scanBox').hidden=true
  }
}
function surveyClick(e){
  const s=sources.survey,b=e.target.closest('button')
  if(!b||!s||busy||asking||checking||exporting||localBusy)return
  if(b.dataset.part!=null){
    if(modified())return say('参数待应用，请先重新分析或撤销参数改动。')
    if(Number(b.dataset.part)===sources.part){openPage('overview');return}
    run(surveySource(s,Number(b.dataset.part)),defaults(s.mode),true)
  }else if(b.dataset.all==='audio'){
    void saveEntire(s,b)
  }else if(b.dataset.all==='insight'){
    openPage('agent')
  }else if(b.dataset.all==='json'){
    const parts=s.rows.map((p,i)=>({...p,start_sample:s.bounds[i][0],end_sample_exclusive:s.bounds[i][1]}))
    save(new Blob([JSON.stringify({schema:1,mode:s.mode,global:s.stats,parts,note:'global 采用全程时间，parts 中的 intervals 和 events 从片内 0 秒起算。'},null,2)],{type:'application/json'}),'-全程.json')
  }else if(b.dataset.all==='html'){
    const html=fullReport(s)
    save(new Blob([html],{type:'text/html;charset=utf-8'}),'-全程.html')
  }
}
function fullReport(s){
  const css='body{margin:30px auto;padding:0 5%;max-width:1140px;font:16px/1.8 "Microsoft YaHei",sans-serif;color:#182338}h1{font-size:18px}table{width:100%;text-align:left;border-collapse:collapse}th,td{padding:8px;border-bottom:1px solid #dbe0e9}'+document.getElementById('surveyStyle').textContent
  const html='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\';style-src \'unsafe-inline\'"><title>SIPL · 全程分析</title><style>'+css+'</style><body><h1>SIPL · Signal Intelligence &amp; Processing Learning Agent</h1><main class="longResult">'+surveyHTML(s,-1,true)+'</main></body></html>'
  const detail=s.rows.map((p,i)=>`<li><b>第 ${i+1} 段　${esc(p.advice?.name||'原声')}</b>　${esc(p.advice?.reason||'')}</li>`).join('')
  return html.replace('</main>',()=>'<h2>各段的处理依据</h2><ol>'+detail+'</ol></main>')
}
