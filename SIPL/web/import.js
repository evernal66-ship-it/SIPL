'use strict'
/* 有配套答案的 WAV 直接使用原字节。其余格式在本机生成明确标注的分析副本。 */
function analysisPCM(channels,rate,first=0,last=channels[0].length) {
  const frames=last-first,n=channels.length
  if(!(rate>=8000&&rate<=48000&&frames>=rate/4&&frames<=rate*30&&n>=1&&n<=2&&Number.isInteger(first)&&Number.isInteger(last)&&first>=0&&channels.every(x=>x.length>=last)))throw Error('所选范围必须为 0.25 至 30 秒。')
  const buffer=new ArrayBuffer(44+frames*n*2)
  const sample=new DataView(buffer)
  const label=(i,s)=>{for(let j=0;j<s.length;j++)sample.setUint8(i+j,s.charCodeAt(j))}
  label(0,'RIFF');sample.setUint32(4,buffer.byteLength-8,true);label(8,'WAVE');label(12,'fmt ')
  sample.setUint32(16,16,true);sample.setUint16(20,1,true);sample.setUint16(22,n,true)
  sample.setUint32(24,rate,true);sample.setUint32(28,rate*n*2,true)
  sample.setUint16(32,2*n,true);sample.setUint16(34,16,true);label(36,'data');sample.setUint32(40,frames*n*2,true)
  let i=44
  for(let frame=first;frame<last;frame++)for(let ch=0;ch<n;ch++){
    const v=channels[ch][frame]
    if(!Number.isFinite(v))throw Error('解码结果包含无效采样点。')
    sample.setInt16(i,Math.max(-32768,Math.min(32767,Math.round(v*32768))),true);i+=2
  }
  return new Blob([buffer],{type:'audio/wav'})
}
function wavMeta(header,size){
  const v=new DataView(header)
  if(v.byteLength<44||v.getUint32(0)!==0x52494646||v.getUint32(8)!==0x57415645)return
  let rate,channels,frame
  for(let j=12;j+8<=v.byteLength;){
    const tag=v.getUint32(j),bytes=v.getUint32(j+4,true)
    if(tag===0x666d7420&&bytes>=16&&j+24<=v.byteLength){
      channels=v.getUint16(j+10,true);rate=v.getUint32(j+12,true);frame=v.getUint16(j+20,true)
    }
    if(tag===0x64617461&&frame&&rate&&channels&&bytes<=size-j-8)return {rate,channels,duration:bytes/(frame*rate)}
    j+=8+bytes+(bytes%2)
  }
}
function localInput(){
  const el=x=>document.getElementById(x)
  let seq=0,decoded=null,recorded=null,loading=false,mic=null,failed=false,initialLabel=''
  const info=t=>{el('fileInfo').textContent=t;el('fileInfo').hidden=!t}
  const fail=t=>{el('importError').textContent=t}
  const range=el('crop')
  el('scanMode').onchange=()=>{range.hidden=el('scanMode').value!=='part'}
  function controls(){
    el('runFile').disabled=busy||!!mic||loading||failed||!staged.wav
    for(const b of document.querySelectorAll('[data-inputmode]'))b.disabled=busy||!!mic
    el('recordNow').disabled=busy||loading||!!mic
    el('recordEnd').hidden=!mic
    el('recordNow').hidden=!!mic
    el('wavFile').disabled=!!mic||busy
    el('refFile').disabled=!!mic||busy||!!decoded||!!recorded
    el('refDrop').hidden=!!decoded||!!recorded||!!mic
    el('importMode').querySelector('[value="compare"]').disabled=!!decoded||!!recorded
    if(el('refDrop').hidden&&el('importMode').value==='compare')el('importMode').value='blind'
  }
  function reset(){
    seq++;decoded=recorded=null;loading=failed=false;el('scanSettings').hidden=true;el('scanMode').value='all';range.hidden=true;info('');initialLabel=''
    if(mic)end(true)
    controls()
  }
  const clean=()=>{if(staged.ref)choose('ref',null)}
  async function select(file){
    reset()
    if(!file)return
    const mine=seq
    loading=true;controls();info('正在本机读取音频…')
    try{
      if(!file.size||file.size>48*1024**2)throw Error('请选择非空且不超过 48 MiB 的录音。')
      const head=await file.slice(0,65536).arrayBuffer()
      if(seq!==mine)return
      // 大块封面或 JUNK 可能在 data 之前，先判断真实时长再决定是否保留课程原始字节。
      let meta=wavMeta(head,file.size)
      if(!meta && file.size>head.byteLength && head.byteLength>=12 &&
        new DataView(head).getUint32(0)===0x52494646 && new DataView(head).getUint32(8)===0x57415645){
        meta=wavMeta(await file.arrayBuffer(),file.size)
        if(mine!==seq)return
      }
      if(meta&&meta.duration<=30&&meta.rate>=8000&&meta.rate<=48000&&meta.channels<=2&&file.size<=12*1024**2){
        if(meta.duration<.25)throw Error('音频不足 0.25 秒，请选择更长的录音。')
        info(`原始 WAV　·　${meta.duration.toFixed(3)} 秒　·　${meta.rate} Hz　·　保留原始字节。`)
        return
      }
      if(!meta&&/\.wav$/i.test(file.name)&&file.size<=12*1024**2){
        info('按原始 WAV 读取。采样格式和时长将在分析前复核。');return
      }
      if(!/\.(wav|m4a|mp3|flac|aac|ogg|opus|webm)$/i.test(file.name))throw Error('请选 WAV、MP3、M4A、FLAC、AAC、OGG、Opus 或 WebM 音频。')
      const media=document.createElement('audio'),address=URL.createObjectURL(file)
      try{
        const seconds=await new Promise((res,rej)=>{
          let timer=setTimeout(()=>rej(Error('未能读出文件时长，请转换成 WAV 再试。')),12000)
          media.onloadedmetadata=()=>{clearTimeout(timer);res(media.duration)}
          media.onerror=()=>{clearTimeout(timer);rej(Error('本机无法解码这个格式，请改用 PCM WAV。'))}
          media.preload='metadata';media.src=address
        })
        if(mine!==seq)return
        if(!Number.isFinite(seconds)||seconds>600.1||seconds<.245)throw Error('请选择 0.25 秒至 10 分钟的文件。可整段分析或手动选段。')
      }finally{
        media.onloadedmetadata=media.onerror=null;media.removeAttribute('src');URL.revokeObjectURL(address)
      }
      if(mine!==seq)return
      const rate=meta?.rate>=8000&&meta.rate<=48000?meta.rate:48000
      const off=new OfflineAudioContext(1,1,rate)
      const data=await off.decodeAudioData(await file.arrayBuffer()).catch(()=>{throw Error('此文件的编码暂不支持，请另存为未压缩的 PCM WAV。')})
      if(mine!==seq)return
      if(data.numberOfChannels>2||data.duration<.25||data.duration>601)throw Error('请使用单声道或立体声音频，时长 0.25 秒至 10 分钟。')
      clean();decoded=data;initialLabel=file.name
      const limit=data.duration
      el('scanSettings').hidden=limit<=30;range.hidden=true
      el('fromSec').max=String(Math.floor((limit-.25)*1000)/1000)
      el('fromSec').value='0';el('takeSec').value='30'
      info(`原长 ${limit.toFixed(3)} 秒。${limit>30?'默认覆盖全程，每个片段不超过 30 秒。':''}本机解码为 ${data.sampleRate} Hz、16 位 WAV。转换可能改变幅度和时间边界，不能用于课程评分。可导出分析用 WAV。`)
    }catch(e){
      if(mine!==seq)return
      info('');failed=true;fail(e.message||'无法读取录音，请选择有效文件。')
    }finally{
      if(mine===seq){loading=false;controls()}
    }
  }
  function input(){
    if(mic||loading||failed)return
    const {wav,ref}=staged
    if(recorded)return {wav:recorded,ref:null,recorded:true,demo:false,label:'本机录音',tag:'麦克风'}
    if(!wav||!wav.size)throw Error('请先选择一段录音，或点击“开始录音”。')
    if(!decoded){
      if(ref&&(!ref.size||ref.size>3*1024**2))throw Error('参考文件不能为空或超过 3 MiB。')
      return {wav,ref,demo:false}
    }
    const a=decoded,fs=a.sampleRate,all=a.duration<=30
    if(!all&&el('scanMode').value==='all')return {entire:a,label:initialLabel}
    if(!all&&(!el('fromSec').reportValidity()||!el('takeSec').reportValidity()))return
    const start=all?0:Math.round(el('fromSec').valueAsNumber*fs)
    const finish=all?a.length:start+Math.max(Math.ceil(fs/4),Math.round(el('takeSec').valueAsNumber*fs))
    if(finish>a.length)throw Error(`选段超过录音结尾。当前位置最多可取 ${(Math.floor((a.length-start)*1000/fs)/1000).toFixed(3)} 秒。`)
    const channels=Array.from({length:a.numberOfChannels},(_,i)=>a.getChannelData(i))
    const clip=analysisPCM(channels,fs,start,finish)
    return {demo:false,converted:true,wav:new File([clip],'analysis.wav',{type:'audio/wav'}),ref:null,label:initialLabel,
      tag:all?'解码副本':`选段 ${(start/fs).toFixed(3)}–${(finish/fs).toFixed(3)} 秒`}
  }
  function release(m){
    clearInterval(m.timer)
    if(m.node){m.node.port.onmessage=null;m.node.disconnect();m.node.port.close()}
    if(m.source)m.source.disconnect()
    if(m.stream)m.stream.getTracks().forEach(x=>x.stop())
    if(m.ctx)m.ctx.close().catch(()=>{})
  }
  function end(cancel=false){
    if(!mic)return
    const m=mic;mic=null;release(m);controls()
    if(cancel){info('');return}
    if(!m.ctx||m.samples<m.ctx.sampleRate*.25){info('');fail('录音不足 0.25 秒，未保存。');return}
    const rate=m.ctx.sampleRate,x=new Float32Array(m.samples)
    let n=0
    for(const part of m.chunks){x.set(part,n);n+=part.length}
    try{
      recorded=new File([analysisPCM([x],rate)],'recording.wav',{type:'audio/wav'})
      staged.wav=recorded;el('wavName').textContent='已录制本机语音，点击可改选文件'
      info(`录音已停止。${(x.length/rate).toFixed(3)} 秒，${rate} Hz。点击“开始分析”继续，也可以重新录音。`)
      controls()
    }catch(e){fail(e.message)}
  }
  async function start(){
    if(loading||mic||busy)return
    choose('wav',null);clean();fail('')
    const m={samples:0,chunks:[]};mic=m;controls()
    info('请在系统提示中允许这一次使用麦克风。不允许时仍可选择文件。')
    try{
      if(!navigator.mediaDevices?.getUserMedia||!window.AudioWorkletNode)throw Error()
      const stream=await navigator.mediaDevices.getUserMedia({video:false,audio:{channelCount:1,noiseSuppression:false,autoGainControl:false,echoCancellation:false}})
      if(mic!==m){stream.getTracks().forEach(t=>t.stop());return}
      m.stream=stream
      m.ctx=new AudioContext({sampleRate:48000})
      await m.ctx.audioWorklet.addModule('/assets/capture.js')
      if(mic!==m)return
      m.source=m.ctx.createMediaStreamSource(stream)
      m.node=new AudioWorkletNode(m.ctx,'sipl-samples',{numberOfInputs:1,numberOfOutputs:1,channelCount:1,channelCountMode:'explicit',outputChannelCount:[1]})
      m.node.port.onmessage=e=>{
        if(mic!==m)return
        const part=e.data.subarray(0,Math.min(e.data.length,m.ctx.sampleRate*30-m.samples))
        m.chunks.push(part);m.samples+=part.length
        if(m.samples>=m.ctx.sampleRate*30)end()
      }
      m.source.connect(m.node);m.node.connect(m.ctx.destination)
      await m.ctx.resume()
      if(mic!==m)return
      const began=Date.now()
      m.timer=setInterval(()=>{
        if(mic!==m)return
        info(`正在本机录音　${(m.samples/m.ctx.sampleRate).toFixed(1)} / 30.0 秒　·　不会上传`)
        if(Date.now()-began>31000)end()
      },150)
      stream.getAudioTracks()[0].onended=()=>{if(mic===m)end()}
    }catch{
      if(mic===m){end(true);fail('没有启用麦克风。请检查设备、系统录音权限，或改为选择音频文件。')}
    }
  }
  el('recordNow').onclick=start;el('recordEnd').onclick=()=>end()
  window.addEventListener('pagehide',()=>end(true))
  document.addEventListener('visibilitychange',()=>{if(document.hidden&&mic)end()})
  return {input,select,reset,hide:()=>end(),controls,capturing:()=>!!mic}
}

