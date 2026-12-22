'use strict'
// A model change is performed locally. A question always requires its own submit button.
const siplPicker=(()=>{
  const bridge=window.chrome?.webview
  const {caption,names}=siplAccount
  const icon='<svg viewBox="0 0 16 16" width="15" height="15" aria-hidden="true"><path d="m4 6 4 4 4-4" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.5"/></svg>'
  function button(label,kind){
    const b=document.createElement('button')
    b.type='button';b.className=kind;b.textContent=label
    return b
  }
  function label(text,kind=''){
    const block=document.createElement('span')
    block.className=kind;block.textContent=text
    return block
  }
  let current=null
  function hide(){
    if(!current)return
    const {box,opener}=current
    current=null
    opener.setAttribute('aria-expanded','false')
    if(box.matches(':popover-open'))box.hidePopover()
    box.remove()
  }
  function locate(){
    if(!current)return
    const {box,opener}=current
    if(!opener.isConnected)return hide()
    const p=opener.getBoundingClientRect()
    if(p.bottom<0||p.top>innerHeight)return hide()
    const h=box.offsetHeight,w=box.offsetWidth
    const top=p.bottom+h+14<=innerHeight?p.bottom+7:p.top>h+12?p.top-h-7:Math.max(9,innerHeight-h-10)
    box.style.left=Math.max(9,Math.min(p.left,innerWidth-w-10))+'px'
    box.style.top=top+'px'
  }
  function make(opener,role,title){
    if(current?.opener===opener){hide();return null}
    hide()
    const box=document.createElement('div')
    box.className='siplPop '+(role==='menu'?'spList':'spStrength')
    box.popover='manual';box.setAttribute('role',role);box.setAttribute('aria-label',title)
    opener.setAttribute('aria-expanded','true')
    opener.closest('.siplPicker').append(box)
    current={box,opener}
    box.addEventListener('toggle',e=>{if(e.newState==='closed'&&current?.box===box)hide()})
    box.onkeydown=e=>{
      if(e.key==='Escape'){e.preventDefault();e.stopPropagation();hide();opener.focus();return}
      if(e.key==='Enter'&&e.target.tagName==='INPUT'){e.preventDefault();hide();opener.focus();return}
      if(role!=='menu'||!['ArrowDown','ArrowUp','Home','End'].includes(e.key))return
      e.preventDefault()
      const values=[...box.querySelectorAll('button:not(:disabled)')]
      const pos=values.indexOf(document.activeElement)
      const n=e.key==='Home'?0:e.key==='End'?values.length-1:(pos+(e.key==='ArrowDown'?1:-1)+values.length)%values.length
      values[n]?.focus()
    }
    box.showPopover()
    return box
  }
  function bind(root,config,level,setEffort,warn,isBusy){
    if(!root)return
    hide()
    const saved=config.default_effort||'default'
    const modes=config.efforts||[]
    let value=modes.includes(level)?level:saved
    const bar=document.createElement('div')
    bar.className='siplPicker'
    const model=button(config.model?caption(config.model):'选择模型','spModel')
    if(config.model){const value=model.textContent;model.replaceChildren(label(value,'spEllipsis'));model.title=value}
    const power=button('','spLevel')
    const powerName=label('')
    const bars=document.createElement('i')
    bars.setAttribute('aria-hidden','true')
    bars.innerHTML='<b></b><b></b><b></b><b></b>'
    power.append(bars,powerName)
    for(const [b,title] of [[model,'选择模型'],[power,'推理强度']]){
      b.insertAdjacentHTML('beforeend',icon)
      b.setAttribute('aria-expanded','false');b.title=title
      bar.append(b)
    }
    model.setAttribute('aria-haspopup','menu')
    model.setAttribute('aria-label','选择模型，当前'+(config.model?caption(config.model):'本机模式'))
    const strength=modes.includes('enabled')?'思考模式':'推理强度'
    const paint=()=>{
      power.title=strength
      powerName.textContent=value==='default'?(modes.includes('enabled')?'默认思考':'默认强度'):names[value]||value
      power.setAttribute('aria-label',strength+'，当前'+(names[value]||value))
      const count=!value||value==='default'?2:value==='none'?0:Math.max(1,Math.round(modes.indexOf(value)*4/(modes.length-1)))
      ;[...bars.children].forEach((b,i)=>b.classList.toggle('active',i<count))
    }
    const lock=flag=>{
      model.disabled=flag||!bridge||isBusy()
      power.disabled=flag||!config.online||modes.length<2||isBusy()
      power.hidden=!config.online||modes.length<2
      bar.setAttribute('aria-busy',String(!!flag))
    }
    paint();lock(false)
    root.replaceChildren(bar)
    async function apply(action,profile,effort,slug,service){
      if(isBusy())return
      hide();lock(true)
      try{
        const d=await siplAccount.call(action,profile,effort,slug,config.connection,service)
        if(d.connection!==config.connection)bridge.postMessage(d.channel==='api'?'effort-changed':'account-changed')
        else lock(false)
        if(d.error)throw Error(d.error)
      }catch(error){lock(false);warn(error.message||'模型切换未完成。')}
    }
    model.onclick=async()=>{
      if(isBusy())return
      const menu=make(model,'menu','选择模型')
      if(!menu)return
      menu.append(label('正在读取本机列表…','spTitle'));locate()
      const option=(target,online,sub,selected,fn)=>{
        const b=button('','spOption')
        b.setAttribute('role','menuitemradio')
        b.setAttribute('aria-checked',String(selected))
        const block=label(target,'spCaption')
        if(sub)block.append(label(sub,'spNote'))
        b.append(block)
        if(selected)b.append(label('✓','spCheck'))
        b.onclick=()=>{if(current?.box!==menu||isBusy())return;hide();model.focus({preventScroll:true});if(!selected||!online)fn()}
        return b
      }
      try{
        const d=await siplAccount.call('status')
        if(current?.box!==menu||!model.isConnected)return
        if(d.connection!==config.connection){hide();bridge.postMessage(d.channel==='api'?'effort-changed':'account-changed');return}
        menu.replaceChildren(label('选择模型','spTitle'))
        const list=document.createElement('div')
        list.className='spScroll msPickerList'
        for(const [id,rec] of Object.entries(siplAccount.platforms)){
          if(id==='chatgpt')continue
          const existing=d.providers?.[id]
          const active=d.channel===id
          list.append(option(rec.name,!!existing&&(!active||d.online),
            active&&!d.online?'检查密钥和权限':existing?caption(existing.model):'去配置',active,
            ()=>existing&&!active?apply('use',0,undefined,undefined,id):siplAccount.open(id)))
        }
        if(d.catalog?.length){
          list.append(label('ChatGPT 套餐','spGroup'))
          for(const t of d.catalog){
            const active=d.channel==='chatgpt'&&t.id===d.model
            list.append(option(t.label||caption(t.id),!active||d.online,active&&!d.online?'核对账号权限':'',active,
              ()=>active?siplAccount.open('chatgpt'):apply('astra',d.recent,undefined,t.id)))
          }
        }else list.append(option('ChatGPT',false,'使用账号登录',false,()=>siplAccount.open('chatgpt')))
        list.append(option('仅用本机',true,'基础功能与内置题解',d.channel==='offline',()=>apply('offline',0)))
        menu.append(list)
        const settings=button('账号与模型设置','spFooter')
        settings.setAttribute('role','menuitem');settings.onclick=()=>{hide();siplAccount.open()}
        menu.append(settings);locate()
        const selected=menu.querySelector('[aria-checked=true]')||menu.querySelector('button')
        selected.focus({preventScroll:true})
        if(selected.parentElement===list)list.scrollTop=Math.max(0,selected.offsetTop-list.offsetTop-list.clientHeight/2)
      }catch(error){if(current?.box===menu){hide();warn(error.message)}}
    }
    power.onclick=()=>{
      if(isBusy())return
      const popup=make(power,'group',strength)
      if(!popup)return
      const row=label(strength,'spHead'), readout=label('','spRead')
      const reset=button('↺','spReset')
      reset.title='恢复模型默认强度';reset.setAttribute('aria-label',reset.title)
      row.append(readout,reset)
      const slider=document.createElement('input')
      slider.type='range';slider.className='spRange';slider.min='0';slider.max=String(modes.length-1);slider.step='1'
      slider.setAttribute('aria-label',strength)
      const ticks=label('','spTicks')
      const change=next=>{
        value=next
        slider.value=String(modes.indexOf(next))
        slider.style.setProperty('--portion',Number(slider.value)*100/(modes.length-1)+'%')
        slider.setAttribute('aria-valuetext',names[next])
        readout.textContent=names[next]
        ;[...ticks.children].forEach((b,i)=>b.setAttribute('aria-pressed',String(modes[i]===next)))
        paint()
        if(pin)pin.disabled=value===saved
      }
      const choose=next=>{if(!isBusy()){change(next);setEffort(next)}}
      slider.oninput=()=>choose(modes[Number(slider.value)])
      reset.onclick=()=>choose('default')
      for(const key of modes){
        const b=button(key==='default'?'默认':names[key],'spTick')
        b.onclick=()=>choose(key)
        ticks.append(b)
      }
      popup.append(row,slider,ticks)
      const pin=bridge&&config.online?button('设为此模型的默认强度','spFooter'):null
      popup.append(label(modes.includes('enabled')?'仅调整本页。不支持思考模式的接入点请保留默认。':'仅调整本页。强度越高，通常越慢、消耗越多。','spHint'))
      if(pin){pin.onclick=()=>apply('effort',0,value);popup.append(pin)}
      change(value);locate();slider.focus({preventScroll:true})
    }
  }
  window.addEventListener('resize',locate)
  document.addEventListener('scroll',e=>{if(!current?.box.contains(e.target))locate()},true)
  document.addEventListener('pointerdown',e=>{if(current&&!current.box.contains(e.target)&&!current.opener.contains(e.target))hide()},true)
  document.addEventListener('focusin',e=>{if(current&&!current.box.contains(e.target)&&!current.opener.contains(e.target))hide()},true)
  return {bind,hide}
})()
