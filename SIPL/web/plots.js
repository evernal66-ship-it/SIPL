
'use strict'
// 录音、频谱和能量图共用坐标换算。播放标尺单独绘制，避免重复计算静态波形。
class SignalPlots {
  constructor(seek) {
    this.panel=document.getElementById('signal')
    this.spec=document.getElementById('spectrum')
    this.tip=document.getElementById('hover')
    this.note=document.getElementById('viewnote')
    this.layer=document.createElement('canvas')
    this.where=0
    this.track=1
    this.view='wave'
    const fraction=e=>{
      const rect=this.panel.getBoundingClientRect()
      return Math.min(1,Math.max(0,(e.clientX-rect.left-this.left)/this.w))
    }
    this.panel.addEventListener('pointermove',e=>this.inspect(fraction(e)))
    this.panel.addEventListener('pointerleave',()=>this.clear())
    this.panel.addEventListener('click',e=>{
      if(!this.data)return
      if(this.view!=='fft') seek(fraction(e)*this.r.seconds)
      this.inspect(fraction(e))
    })
    this.panel.addEventListener('keydown',e=>{
      if(!this.data||this.view==='fft')return
      const times={ArrowLeft:this.where-.1,ArrowRight:this.where+.1,Home:0,End:this.r.seconds}
      if(Object.hasOwn(times,e.key)){e.preventDefault();seek(Math.max(0,Math.min(this.r.seconds,times[e.key])))}
    })
    this.obs=new ResizeObserver(()=>this.refresh())
    this.obs.observe(this.panel);this.obs.observe(this.spec)
    window.addEventListener('resize',()=>this.refresh())
  }
  clear(){this.tip.hidden=true}
  update(data,track,view){
    if(this.data!==data){
      this.where=0
      this.data=data;this.r=data.report;this.c=data.charts
      this.maps=this.c.tracks.map(t=>{
        const pic=new Image()
        pic.onload=()=>{if(this.data===data&&this.view==='heat')this.refresh()}
        pic.src='data:image/png;base64,'+t.image
        return pic
      })
    }
    this.track=track;this.view=view
    const r=this.r
    const hop=(r.options.window-r.noverlap)*1000/r.analysis_fs
    this.note.textContent=({
      wave:`竖条越高，这一小段的振动越强。浅蓝色范围标出${this.c.isVoice?'人声模型估计的说话时间':'课程能量法保留的候选时段'}。`,
      fft:'横轴是频率，竖轴是幅度。越高的尖峰越突出。橙线标出程序选择压低的频率。',
      heat:'从下往上读频率，从左往右读时间。颜色由深蓝绿到淡黄，表示幅度从 −80 到 −10 dB。持续的横线可能是干扰。',
      energy:`只按课程输出计算，每 ${hop} 毫秒检查一次。青色曲线超过橙线（门限 ${r.threshold}）就说有口令。纵轴每格相差 10 倍。${this.c.truth?'紫条是标准答案，青条是逐帧判断。':'青条是逐帧判断。'}`
    })[view]
    this.panel.setAttribute('aria-label',this.note.textContent+(view==='fft'?'':' 点击时间轴或用左右键调整播放位置。'))
    this.clear();this.refresh()
  }
  size(canvas,rect){
    const d=Math.min(3,window.devicePixelRatio||1),width=rect.width,height=rect.height
    const w=Math.max(1,Math.round(width*d)), h=Math.max(1,Math.round(height*d))
    if(canvas.width!==w)canvas.width=w
    if(canvas.height!==h)canvas.height=h
    const ctx=canvas.getContext('2d')
    ctx.setTransform(d,0,0,d,0,0)
    ctx.clearRect(0,0,width,height)
    ctx.font='12px Consolas,"Microsoft YaHei",monospace'
    ctx.textBaseline='middle'
    return ctx
  }
  text(ctx,word,x,y,color='#aac6bb',align='center'){
    ctx.fillStyle=color;ctx.textAlign=align;ctx.fillText(word,x,y)
  }
  line(ctx,x,y,x2,y2,color,width=1){
    ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(x2,y2)
    ctx.lineWidth=width;ctx.strokeStyle=color;ctx.stroke()
  }
  refresh(){
    if(!this.data)return
    this.refreshSpectrum()
    if(!this.panel.clientWidth)return
    const rect=this.panel.getBoundingClientRect()
    const g=this.size(this.layer,rect)
    this.size(this.panel,rect)
    const wave=this.view==='wave',heat=this.view==='heat',energy=this.view==='energy'
    const fft=this.view==='fft',r=this.r,c=this.c,tr=c.tracks[this.track]
    const W=this.W=rect.width,H=this.H=rect.height
    const L=this.left=wave?11:energy?49:fft?44:40
    const w=this.w=W-L-(fft?32:16), t=wave?20:14, b=H-(energy?62:32),h=b-t
    const xx=s=>L+Math.min(1,s/r.seconds)*w
    if(heat){
      const pic=this.maps[this.track]
      if(pic.complete&&pic.naturalWidth) {
        const cols=c.t.length, step=c.t[1]-c.t[0]
        const half=step*.5, yBins=r.options.window/4+1
        g.drawImage(pic,pic.width*.5/cols,pic.height*.5/yBins,pic.width*r.seconds/(step*cols),
                    pic.height*(1-1/yBins),L,t,w,h)
      }
    }
    if(wave||heat) {
      let right=-1
      ;(c.visibleEvents||r.events).forEach(([s,e],j)=>{
        const x=xx(s),end=xx(e)
        if(wave){
          g.fillStyle='#446fc849';g.fillRect(x,t,end-x,h)
          this.line(g,x,t,x,b,'#668fdf80');this.line(g,end,t,end,b,'#668fdf80')
        }
        if(wave||heat)this.line(g,x,t,end,t,'#91bbff',2)
        if(wave&&end-x>18&&x>right+4){
          this.text(g,String(j+1).padStart(2,'0'),(x+end)/2,t-10,'#c3ddff')
          right=end
        }
      })
    }
    const marks=W<500?4:8
    for(let i=0;i<=marks;i++){
      const x=L+w*i/marks
      this.line(g,x,t,x,b,heat?'#91bbaa44':'#5978ac62')
      const label=fft?(i===marks?'2k Hz':String(i*2000/marks)):String(+(r.seconds*i/marks).toFixed(r.seconds>=3?2:3))+'s'
      this.text(g,label,x,H-11,'#b3c2df',i===0?'left':i===marks?'right':'center')
    }
    if(wave){
      const mid=t+h/2
      this.line(g,L,mid,L+w,mid,'#97b5e08f')
      const n=Math.max(1,Math.min(tr.wave.length,Math.floor(w/2.6)))
      const gradient=g.createLinearGradient(0,t,0,b)
      gradient.addColorStop(0,'#dddeff');gradient.addColorStop(.5,'#84d9ff');gradient.addColorStop(1,'#9e89ff')
      g.lineCap='round'
      for(let i=0;i<n;i++){
        let mag=0
        for(let k=Math.floor(i*tr.wave.length/n);k<Math.floor((i+1)*tr.wave.length/n);k++)mag=Math.max(mag,tr.wave[k])
        const half=Math.max(.25,h*.47*mag),x=L+(i+.5)*w/n
        this.line(g,x,mid-half,x,mid+half,gradient,Math.min(2,w/n*.66))
      }
      g.lineCap='butt'
    }else if(heat){
      for(const a of [0,500,1000,1500,2000]){
        const y=b-a/2000*h
        this.line(g,L,y,L+w,y,'#91bbaa38')
        this.text(g,a===2000?'2k Hz':String(a),L-6,y,'#b5d1c5','right')
      }
    }else if(fft){
      this.fft(g,tr.fft,null,L,t,w,h,false)
    }else if(energy){
      const y=m=>b-Math.max(0,Math.min(1,(Math.log10(Math.max(.001,m))+3)/3))*h
      for(const m of [.001,.01,.1,1]){
        this.line(g,L,y(m),L+w,y(m),'#56719982')
        this.text(g,String(m),L-8,y(m),'#b0c8ea','right')
      }
      g.save();g.beginPath();g.rect(L,t-3,w,h+6);g.clip()
      g.beginPath()
      c.energy.forEach((m,i)=>{const a=L+c.t[i]*w/r.seconds;if(i)g.lineTo(a,y(m));else g.moveTo(a,y(m))})
      g.lineWidth=1.7;g.strokeStyle='#5dd9f7';g.stroke()
      g.lineTo(L+w,b);g.lineTo(L,b);g.fillStyle='#58aefd37';g.fill()
      g.setLineDash([5,4]);this.line(g,L,y(r.threshold),L+w,y(r.threshold),'#ffc47c',1.7);g.restore()
      const bar=(title,marks,top,color)=>{
        this.text(g,title,L-7,top+5,'#cfddf6','right')
        g.fillStyle='#29395b';g.fillRect(L,top,w,10)
        g.fillStyle=color
        marks.forEach((m,i)=>{
          if(!m)return
          const x=xx(Math.max(0,c.t[i]-c.t[1]/2)),end=xx(c.t[i]+c.t[1]/2)
          if(end>x)g.fillRect(x,top,Math.max(.8,end-x),10)
        })
      }
      if(c.truth)bar('答案',c.truth,b+11,'#c2a9ff')
      bar('电脑',c.active,b+28,'#5dd9f7')
    }
    this.cursor(this.where)
  }
  refreshSpectrum(){
    const c=this.c,sr=this.spec.getBoundingClientRect()
    if(sr.width>80)this.fft(this.size(this.spec,sr),c.tracks[0].fft,c.tracks[1].fft,45,20,sr.width-59,sr.height-52,true)
  }
  fft(g,a,other,L,t,w,h,light){
    const accent=light?'#536378':'#c6d6f3',rule=light?'#e7ecf4':'#364b6c'
    const maximum=Math.max(.001,...this.c.tracks.map(tr=>Math.max(...tr.fft)))*1.12
    for(let i=0;i<=4;i++) {
      const y=t+h-i*h/4,val=maximum*i/4
      this.line(g,L,y,L+w,y,rule)
      this.text(g,Number(val.toPrecision(2)).toString(),L-6,y,accent,'right')
      if(light){
        const freq=i*500
        this.text(g,i===4?'2k Hz':String(freq),L+i*w/4,t+h+18,accent,i===4?'right':i===0?'left':'center')
      }
    }
    for(const f of this.r.notches){
      const x=L+f*w/2000
      g.setLineDash([4,4]);this.line(g,x,t,x,t+h,light?'#e0b28b':'#f1a05f');g.setLineDash([])
      this.text(g,`${f} Hz`,x,t-10,light?'#994c21':'#efc593',f<350?'left':'center')
    }
    const curve=(values,color)=>{
      g.beginPath()
      values.forEach((val,i)=>{
        const x=L+i/(values.length-1)*w,y=t+h-val/maximum*h
        if(i===0)g.moveTo(x,y);else g.lineTo(x,y)
      })
      g.lineWidth=light?1.5:1.65;g.strokeStyle=color;g.stroke()
    }
    curve(a,light?'#d08445':'#7edcfe')
    if(other)curve(other,'#1765db')
  }
  cursor(t){
    this.where=t
    if(!this.data||!this.W||!this.panel.clientWidth)return
    const g=this.panel.getContext('2d')
    g.clearRect(0,0,this.W,this.H)
    g.drawImage(this.layer,0,0,this.W,this.H)
    if(this.view==='fft')return
    const x=this.left+Math.min(1,t/this.r.seconds)*this.w
    this.line(g,x,11,x,this.H-25,'#f6fff5',1.6)
    g.fillStyle='#fff';g.beginPath();g.arc(x,12,3,0,2*Math.PI);g.fill()
  }
  inspect(q){
    if(!this.data)return
    const s=q*this.r.seconds,c=this.c
    const i=Math.max(0,Math.min(c.t.length-1,Math.round(s/c.t[1])))
    let note=`${s.toFixed(3)} 秒`
    if(this.view==='fft')note=`约 ${(q*2000).toFixed(0)} Hz`
    if(this.view==='energy'){
      const a=c.active[i],real=c.truth?.[i]
      const state=real===undefined?'':(a===real?'，判对了':a?'，误报':'，漏掉了')
      note=`编号 ${i} · ${c.t[i].toFixed(3)} 秒 · 能量 ${c.energy[i].toFixed(5)} · ${a?'有':'无'}口令${state}`
    }
    this.tip.textContent=note;this.tip.hidden=false
    this.tip.style.left=Math.min(this.W-this.tip.offsetWidth,Math.max(0,this.left+q*this.w-this.tip.offsetWidth/2))+'px'
  }
}
