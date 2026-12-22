'use strict'
const siplAccount=(()=>{
  const bridge=window.chrome?.webview
  const names={default:'模型默认',none:'关闭',minimal:'最低',low:'低',medium:'中',high:'高',xhigh:'很高',max:'最高',enabled:'开启'}
  const platforms={
    doubao:{name:'豆包',hint:'火山方舟',id:'',model:'模型 ID 或推理接入点 ID',placeholder:'doubao-… 或 ep-…',host:'ark.cn-beijing.volces.com',desc:'使用北京区域的火山方舟 API Key。模型 ID 或 ep- 开头的接入点 ID 请从方舟控制台复制。'},
    glm:{name:'GLM',hint:'智谱开放平台',id:'glm-5.4',host:'open.bigmodel.cn',desc:'使用智谱开放平台的通用 API 密钥，填写账户已开通的模型 ID。不使用 Coding Plan 专用接口。',examples:['glm-5.4','glm-5.3-flash','glm-5.2','glm-4.7-flash']},
    deepseek:{name:'DeepSeek',hint:'DeepSeek 开放平台',id:'deepseek-flash',host:'api.deepseek.com',desc:'填写 DeepSeek 开放平台的 API 密钥。可按账户权限更换模型 ID，官方别名会随版本更新。',examples:['deepseek-flash','deepseek-pro','deepseek-v4-flash','deepseek-v4-pro']},
    api:{name:'OpenAI API',hint:'开发者平台',host:'api.openai.com',id:'gpt-6.3-astra',desc:'使用支持 Responses API 的模型。API 额度和 ChatGPT 订阅分别计费。',examples:['gpt-6.3-astra','gpt-5-mini','gpt-4.1-mini']},
    chatgpt:{name:'ChatGPT',hint:'账号授权',desc:'使用浏览器完成授权。可用模型与用量取决于账号权限。'}
  }
  const esc=value=>String(value??'').replace(/[&<>"']/g,t=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[t]))
  const short=name=>String(name||'').replace(/^gpt-([\d.]+)-([a-z])([a-z]*)$/i,(_,v,a,b)=>'GPT-'+v+' '+a.toUpperCase()+b)
  const caption=name=>name==='deepseek-flash'?'DeepSeek Flash':/^ep-/.test(name)?'豆包 · '+(name.length>17?name.slice(0,7)+'…'+name.slice(-5):name):short(name)
  const label=c=>platforms[c.channel]?.name||'本机模式'
  const usage=()=>bridge?.postMessage('chatgpt-usage')
  const sensitive=text=>/sk-[a-z0-9_-]{8,}|(?:^|[^a-f0-9])[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}(?![a-f0-9])|Bearer\s+\S{12,}|[a-f0-9]{24,}\.[a-z0-9_-]{6,}/i.test(text)
  let courseModel=true
  let dialog,state,scope,chosen=0,selected='doubao',tab='models',busy=false,pending=false,edge=true,armed='',fromWelcome=false
  function setScope(handler){scope=handler}
  const glyph=path=>`<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${path}"/></svg>`
  const icons={
    model:glyph('M12 2 3 7v10l9 5 9-5V7l-9-5ZM3 7l9 5 9-5M12 12v10M7.5 4.5l9 5'),
    check:glyph('M20 12a8 8 0 1 1-8-8h2m-6 8 3 3 9-10'),
    lock:glyph('M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3m-4 5v2'),
    forward:glyph('M4 12h16m-6-6 6 6-6 6'),
    close:glyph('m6 6 12 12M6 18 18 6')
  }
  async function post(path,payload){
    const res=await fetch(path,{method:'POST',cache:'no-store',redirect:'error',credentials:'same-origin',
      headers:{'Content-Type':'application/json','X-Classroom':'1'},body:JSON.stringify(payload)})
    const data=await res.json()
    if(!res.ok)throw Error(typeof data.detail==='string'?data.detail:'未能更新设置，请稍后再试。')
    return data
  }
  const call=(action,profile,effort,model,connection,service,confirm=false)=>
    post('/api/connection',{action,profile,edge,effort,model,connection,service,confirm})
  function notify(){
    bridge?.postMessage('account-changed')
  }
  const visit=feature=>post('/api/local-learning',{action:'visit',feature}).catch(()=>{})
  const ratings=new Map()
  function evaluate(key){
    const old=ratings.get(key)
    return '<div class="exRate" data-review="'+esc(key)+'">'+(old?'<small>已记录评价</small>':'<span>这次讲解</span><button type="button" data-vote="helpful">有帮助</button><button type="button" data-vote="unclear">仍不懂</button>')+'</div>'
  }
  document.addEventListener('click',async e=>{
    const vote=e.target.closest('[data-vote]')
    if(e.target.closest('a[href^="/guide"]'))visit('guide')
    if(!vote)return
    const slot=vote.closest('.exRate')
    if(!slot||ratings.has(slot.dataset.review))return
    const key=slot.dataset.review
    ratings.set(key,true)
    try{
      await post('/api/local-learning',{action:'rate',rating:vote.dataset.vote})
      slot.textContent='已记录评价'
    }catch{ratings.delete(key);slot.textContent='本机保存失败，请稍后重试。'}
  })
  const privacyPost=(action,enabled,connection)=>post('/api/public-privacy',{action,enabled,connection})
  function welcome(initial){
    const intro=document.createElement('dialog')
    intro.id='siplWelcome'
    intro.setAttribute('aria-labelledby','setupHeading')
    intro.setAttribute('aria-describedby','setupWhy setupOptions')
    intro.innerHTML=`<div class="mwBrand"><img src="/assets/mark.svg" alt="" width="31" height="31">SIPL</div>
      <h2 id="setupHeading">请配置您的模型</h2>
      <p id="setupWhy">跳过配置后，<strong>大部分 AI 讲解功能将不可用</strong>。</p>
      <div id="setupOptions">
        <div class="mwRow"><span>${icons.model}</span><div><b>配置后可使用</b><p>分步讲题、连续追问、智能解读录音和调用分析工具。</p></div></div>
        <div class="mwRow"><span>${icons.check}</span><div><b>跳过后仍可使用</b><p>频谱分析、降噪、普通话转写、资料检索和题库详解。</p></div></div>
      </div>
      <div class="mwPrivate">

        ${initial.privacy?.available?'<label><input type="checkbox" id="joinImprovement" checked><span>我同意参与 SIPL 改进计划<small>确认后自动发送功能次数、分章答题统计和讲解评价，仅用于改进 SIPL。不收集问答、录音、文件、密钥等隐私内容。可取消勾选或随时在设置中关闭。</small></span></label>':''}
      </div>
      <p class="mwFoot">配置后，在线讲解与 AI 课程推荐使用您的额度，可在设置中调整。</p>
      <div class="mwActions"><button type="button" id="setupSkip">先跳过</button><button type="button" id="setupChoose" autofocus>去配置 ${icons.forward}</button></div>`
    const join=intro.querySelector('#joinImprovement')
    function updateChoice(){
      const agree=!!join?.checked
      intro.querySelector('#setupSkip').textContent=agree?'同意并跳过配置':'先跳过'
      intro.querySelector('#setupChoose').innerHTML=(agree?'同意并去配置':'去配置')+' '+icons.forward
    }
    if(join){join.onchange=updateChoice;updateChoice()}
    let saving=false
    async function finish(configure){
      if(saving)return
      saving=true
      const yes=!!intro.querySelector('#joinImprovement')?.checked
      intro.querySelectorAll('button,input').forEach(b=>b.disabled=true)
      try{
        await privacyPost('intro',yes,initial.connection)
      }catch{
        if(yes){
          intro.querySelector('.mwFoot').textContent='未保存选择，未开启统计。请先取消勾选，稍后可在设置里调整。'
          intro.querySelectorAll('button,input').forEach(b=>b.disabled=false)
          saving=false;return
        }
        await call('skip').catch(()=>{})
      }
      intro.close()
      if(configure)void open('welcome')
    }
    intro.querySelector('#setupSkip').onclick=()=>finish(false)
    intro.querySelector('#setupChoose').onclick=()=>finish(true)
    intro.oncancel=e=>{e.preventDefault();if(!saving){const join=intro.querySelector('#joinImprovement');if(join)join.checked=false;void finish(false)}}
    intro.onclose=()=>intro.remove()
    document.body.append(intro)
    intro.showModal()
  }
  async function start(){
    if(!bridge||location.pathname!=='/')return
    try{
      const d=await call('status')
      if(d.needs_setup&&!d.privacy?.intro_seen&&!document.querySelector('dialog[open]'))welcome(d)
    }catch{
      return
    }
  }
  const btn=(key,text,cls='')=>`<button type="button" data-connect="${key}" class="${cls}">${text}</button>`
  const isSelected=k=>state.channel===k
  const title=()=>`<div class="acTitle"><h2 id="siplAccountTitle">设置</h2><button type="button" data-connect="close" aria-label="关闭设置">${icons.close}</button></div>
    <div class="acTabs" role="group" aria-label="设置栏目">
    <button type="button" data-connect="tab-models" aria-pressed="${tab==='models'}">账号与模型</button>
    <button type="button" data-connect="tab-privacy" aria-pressed="${tab==='privacy'}">隐私与用量</button></div>`
  function privacy(){
    const info=scope?.read(),ok=info?.eligible&&info.revision===state.connection
    const priv=state.privacy||{}
    const toggle=(key,label,on,blocked=false)=>'<button type="button" class="voiceSwitch" data-privacy="'+key+'" aria-label="'+label+'" role="switch" aria-checked="'+!!on+'" '+(blocked?'disabled':'')+'><i></i></button>'
    return `<div class="msPrivacy">
      <div class="privacyBox">
        <div class="msTop"><h3>保密模式</h3>${toggle('protected','保密模式',priv.protected)}</div>
        <p>仅用本机功能。在线模型、自动解读和使用统计会关闭，退出保密模式后可手动重新启用。</p>
        <div class="msTop"><h3>AI 课程推荐</h3>${toggle('course','AI 课程推荐',!priv.protected&&courseModel,priv.protected)}</div>
        <p>有可用模型时，每次进入教学提问页或换一批会用一次额度生成三道题。只发送内置课程主题与出题要求。关闭后在本机随机选题。</p>
        <div class="msTop"><h3>参与 SIPL 改进计划</h3>${toggle('improve','参与 SIPL 改进计划',priv.improve,priv.protected||!priv.available)}</div>
        <p>${priv.available?'首次确认后启用，可随时关闭。仅汇总功能使用次数、分章答题次数和选择题正误、讲解评价，供作者持续改进 SIPL。':'此版本尚未连接统计服务，所有学习统计留在本机。'}</p>
        <details><summary>统计范围和保存期限</summary>
          <p>统计不含账号、设备标识、题号、录音、转写、原始问答、密钥、文档或文件路径。不会用于广告、出售或用户画像。练习推荐依据本机作答，与是否参与无关。</p>
          <p>数据接收端仅保存近 90 天按日汇总的计数。Cloudflare 为建立连接会处理 IP 地址，SIPL 统计库不记录 IP。关闭会丢弃待发送计数，已汇总的数字无法单独识别或撤回。${priv.receiver?'接收地址为 '+esc(priv.receiver)+'。':''}</p>
        </details>
      </div>
      ${notice()}
      <details class="providerScope"><summary>在线服务说明</summary><p><b>保护个人隐私与商业机密</b>。在线提问会发给所选服务商，涉密内容请用保密模式。</p><h3>教学提问</h3>
      <p>本机提问和练习不调用在线模型。点击在线发送时，将问题、教师提示词和相关的内置讲义发送给所选服务商。导入的教材不会自动发送。</p>
      ${scope?`<div class="acScope">
        <label><input type="checkbox" data-share="prior" ${ok&&info.canPrior?'':'disabled'} ${ok&&info.canPrior&&info.prior?'checked':''}>附上最近一轮对话，最多 480 个字符</label>
        <label><input type="checkbox" data-share="card" ${ok?'':'disabled'} ${ok&&info.card?'checked':''}>附上教学偏好和该知识点的学习摘要</label>
        <p class="acFine">${!ok?'选择可用模型后，在 AI 教学的提问页设置。':!info.canPrior?'没有可附带的在线问答。':''}只对下一次提问生效，切换模型后会重置。</p></div>`:'<p>在 AI 教学的提问页，可选择附上最近一轮对话或学习摘要。默认不附带。</p>'}
      <h3>语音分析</h3>
      <p>生成智能解读时发送必要的测量值与教学提示。在线追问还会附上你的问题、工具说明和相关讲义。音频、转写文字、文件路径和参考文件留在本机。请勿在问题中粘贴隐私信息。</p>
      </details><h3>用量与密钥</h3>
      <p>ChatGPT 按获准的套餐或点数结算，API 由各平台单独计费。主动测试会发送一次简短请求。语音工具追问可能多次调用。失败时不会自动切换平台。</p>
      <p>密钥由当前 Windows 账户加密保存。共用电脑请分别登录自己的 Windows 账户，或使用完毕后在设置中移除密钥并退出授权。</p>
      <div class="msFooter">${btn('usage','管理 ChatGPT 用量 ↗','acText')}${btn('close','完成','acMain')}</div></div>`
  }
  function chatgpt(){
    const profiles=state.profiles||[],p=profiles.find(t=>t.number===chosen)
    const choices=profiles.map(t=>`<option value="${t.number}" ${t.number===chosen?'selected':''}>${esc(t.label)}${t.connected?'':'（已退出）'}</option>`).join('')
    const available=!!p?.connected&&p.granted
    const catalog=available&&chosen===state.recent?state.catalog||[]:[]
    return `<h3>使用 ChatGPT 登录</h3><p>通过浏览器授权。可用模型和额度由账号决定，不会读取网页聊天记录。</p>
      ${choices?`<label class="msLabel" for="profilePick">选择账号</label><select id="profilePick">${choices}<option value="0" ${!chosen?'selected':''}>添加账号或工作区</option></select>`:''}
      ${available?'':`<label class="msLabel" for="browserPick">登录浏览器</label><select id="browserPick"><option value="edge" ${edge?'selected':''}>Microsoft Edge</option><option value="default" ${edge?'':'selected'}>系统默认浏览器</option></select>`}
      ${catalog.length?`<label class="msLabel" for="chatModel">可用模型</label><select id="chatModel"><option disabled ${isSelected('chatgpt')?'':'selected'}>选择并启用模型</option>${catalog.map(row=>`<option value="${esc(row.id)}" ${isSelected('chatgpt')&&row.id===state.model?'selected':''}>${esc(row.label||row.id)}</option>`).join('')}</select>`:''}
      <div class="msButtons">${available?btn('select',p.paused?'核对并恢复':'切换并核对权限','acMain')+btn('login','重新授权'):'<button type="button" class="acMain" data-connect="login" data-oai-siwc-button>Continue with ChatGPT</button>'}
      ${p?.connected?btn('logout','退出账号','msDelete'):''}</div>
      ${state.welcome&&isSelected('chatgpt')?'<p class="msInfo">已启用 ChatGPT。在线发送会使用套餐或获准的点数。</p>':''}
      ${btn('usage','管理 ChatGPT 用量 ↗','acText')}`
  }
  function apiForm(){
    const x=platforms[selected],record=state.providers?.[selected],active=isSelected(selected),id=record?.model||x.id
    const verified=active&&state.model_checked&&state.online
    return `<div class="msTop"><h3>${x.hint}</h3>${btn('keys','获取密钥 ↗','acText')}</div>
      <p>${x.desc}</p>
      <div class="msForm">
      <div class="msTop"><label class="msLabel" for="modelId">${x.model||'模型 ID'}</label>${selected==='doubao'?btn('endpoints','查看接入点 ↗','acText'):''}</div>
      <input id="modelId" aria-label="模型 ID" type="text" autocomplete="off" autocapitalize="off" spellcheck="false" maxlength="128" value="${esc(id)}" placeholder="${x.placeholder||'输入模型 ID'}" ${x.examples?'list="modelExamples"':''}>
      ${x.examples?`<datalist id="modelExamples">${x.examples.map(t=>`<option value="${esc(t)}"></option>`).join('')}</datalist>`:''}
      <div class="msTop"><label class="msLabel" for="modelKey">API 密钥</label>${record?'<small>已加密保存</small>':''}</div>
      <input id="modelKey" type="password" autocomplete="new-password" autocapitalize="off" spellcheck="false" maxlength="1024" placeholder="${record?'保留原密钥可留空，粘贴新密钥可更换':'粘贴您自己的 API Key'}">
      <p class="msHost">${icons.lock}<span>仅在本机加密保存，密钥只发送至 ${x.host}</span></p>
      <div class="msButtons">
       ${btn('save',record?active?'保存修改':'保存并启用':'保存并启用','acMain')}
       ${record&&active&&state.online?btn('test',verified?'重新测试':'测试连接'):''}
       ${record?btn('remove','移除密钥','msDelete'):''}
      </div></div>
      <p class="acFine">${record&&active?(verified?'文字连接测试或请求已成功。':state.online?'已启用，尚未验证。':'密钥未通过验证，请更换。'):'进入教学提问页及换一批时，默认使用模型推荐课程问题。'}在线提问由该平台按用量计费。</p>`
  }
  function behavior(){
    if(!isSelected(selected)||!state.online)return ''
    const levels=state.efforts||['default'],thinking=levels.includes('enabled')
    const choices=levels.map(v=>`<option value="${v}" ${state.default_effort===v?'selected':''}>${names[v]}</option>`).join('')
    return `<div class="msBehavior">
      ${levels.length>1?`<div class="msTop"><label for="accountEffort">${thinking?'思考模式':'默认推理强度'}</label><select id="accountEffort">${choices}</select></div>`:''}
      <div class="msTop"><span>新录音自动解读</span><button type="button" role="switch" aria-checked="${!!state.automatic}" aria-label="新录音自动解读" class="voiceSwitch" data-connect="${state.automatic?'auto-off':'auto-on'}"><i></i></button></div>
      <p class="acFine">${state.automatic?'每次导入新录音会使用一次当前模型额度，只发测量摘要和提示词。':'默认关闭。需要时可在分析页手动生成解读。'}</p></div>`
  }
  const confirmText={test:['只发送一句“只回复 OK。”来测试当前模型，可能产生少量费用。不会发送课程资料或录音。','发送测试'],remove:['仅移除这台电脑保存的密钥。平台端密钥不会被撤销。','确认移除'],logout:['确认退出此 ChatGPT 账号？重新使用时需要再次授权。','确认退出'],'auto-on':['每条新录音会向当前模型发送一次测量摘要和内置提示，使用您的额度。不会上传原声或转写。','开启自动解读']}
  function notice(){
    const why=state.error||state.message||''
    return `<div class="acNotice ${state.error?'acError':''}" role="status" ${why?'':'hidden'}>${esc(why)}</div>`
  }
  function paint(){
    if(!state||!dialog)return
    const entries=Object.entries(platforms).map(([key,d])=>{
      const saved=key==='chatgpt'?state.profiles.some(t=>t.connected):!!state.providers?.[key]
      const on=isSelected(key)
      return `<button type="button" class="msProvider" data-provider="${key}" aria-pressed="${key===selected}"><span class="msName">${d.name}${on?'<i aria-label="当前选择"></i>':''}</span><small>${on?state.online?'使用中':'待核对':saved?'已配置':d.hint}</small></button>`
    }).join('')
    const current=state.online?label(state)+' · '+caption(state.model):state.channel==='offline'?'本机模式':'待核对模型权限'
    const block=`<div class="msLayout"><nav class="msNav" aria-label="模型服务商">${entries}</nav><section class="msSection">
       ${state.privacy?.protected?'<div class="msSecure"><h3>保密模式已开启</h3><p>在线模型和使用统计均已关闭。本机练习、资料与录音分析可用。</p>'+btn('tab-privacy','管理保密模式','acMain')+(state.providers?.[selected]?btn('remove','移除密钥','msDelete'):'')+'</div>':selected==='chatgpt'?chatgpt():apiForm()}
       ${notice()}${behavior()}
       <div class="msConfirm" role="alert" hidden></div></section></div>
       <div class="msFooter"><span title="${esc(current)}">${esc(current)}</span>
       ${state.channel!=='offline'?btn('offline','仅用本机','acText'):''}
       ${btn('close',state.online?'完成':fromWelcome?'先跳过':'关闭',state.online?'acMain':'')}</div>`
    dialog.innerHTML=title()+(tab==='privacy'?privacy():block)
    refreshSave()
  }
  function refreshSave(){
    const b=dialog.querySelector('[data-connect="save"]')
    if(!b)return
    const saved=state.providers?.[selected]
    const changed=!!dialog.querySelector('#modelKey').value||dialog.querySelector('#modelId').value.trim()!==saved?.model
    b.textContent=saved&&!isSelected(selected)&&!changed?'启用此模型':isSelected(selected)&&state.online?'保存修改':'保存并启用'
    b.disabled=!!(saved&&isSelected(selected)&&!changed&&state.online)||busy
    const test=dialog.querySelector('[data-connect="test"]')
    if(test)test.disabled=changed||busy
  }
  function warn(text,isError=true){
    const n=dialog.querySelector('.acNotice')
    if(!n)return
    n.hidden=false;n.textContent=text;n.classList.toggle('acError',isError)
    n.scrollIntoView({block:'nearest'})
  }
  function disarm(){armed='';const n=dialog.querySelector('.msConfirm');if(n){n.hidden=true;n.replaceChildren()}}
  function arm(action){
    if(busy)return
    const c=dialog.querySelector('.msConfirm')
    const [desc,label]=confirmText[action]
    armed=action
    c.innerHTML=`<p>${desc}</p><div class="msButtons">${btn('disarm','取消')}${btn('confirm',label,'acMain')}</div>`
    c.hidden=false
    c.querySelector('button').focus({preventScroll:true})
    c.scrollIntoView({block:'nearest'})
  }
  function fields(){return {service:selected,key:dialog.querySelector('#modelKey')?.value.trim()||'',model:dialog.querySelector('#modelId')?.value.trim()||'',revision:state?.connection}}
  async function run(action,effort,model,confirmed=false){
    if(busy)return
    const data=action==='save'?fields():null
    if(data){
      if(!data.model||sensitive(data.model)||!/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/.test(data.model)){
        if(sensitive(data.model))dialog.querySelector('#modelId').value=''
        dialog.querySelector('#modelId').focus();return warn('请填写正确的模型 ID，密钥只填在下方的密码框中。')
      }
      if(!data.key&&!state.providers?.[selected]||data.key&&!/^[!-~]{12,1024}$/.test(data.key)){
        dialog.querySelector('#modelKey').focus();return warn('请填写有效的 API 密钥，不要包含空格或换行。')
      }
    }
    busy=true;pending=action==='login'
    const prev=state?.connection
    disarm()
    dialog.querySelectorAll('button,select,input').forEach(el=>el.disabled=true)
    if(action!=='status'){
      warn(pending?'请在浏览器中完成授权。最长等候 5 分钟。':action==='test'?'正在等待当前模型回复…':'正在更新设置…',false)
      if(pending)dialog.querySelector('.acNotice')?.insertAdjacentHTML('beforeend',btn('cancel','取消登录'))
    }
    try{
      const result=data?await post('/api/local-credential',data):await call(action,chosen,effort,model,action==='status'?undefined:prev,selected==='chatgpt'?'':selected,confirmed)
      state=result
      if(['effort','save','auto-on','auto-off','offline','remove'].includes(action)&&!state.error)state.message=''
      if(action==='status'||action==='select'||action==='login'||action==='logout'){
        chosen=state.active||state.recent||state.profiles.find(t=>t.connected)?.number||0
      }
      if(prev&&state.connection!==prev||['test','auto-on','auto-off'].includes(action))notify()
      if(state.online)fromWelcome=false
      if(action!=='status')paint()
      if(state.error)dialog.querySelector('.acNotice')?.scrollIntoView({block:'nearest'})
      if(action==='save'&&!state.error)dialog.querySelector('.msFooter [data-connect=close]')?.focus({preventScroll:true})
    }catch(e){
      if(state)paint()
      else dialog.innerHTML='<h2 id="siplAccountTitle">设置</h2><div class="acNotice"></div>'+btn('close','关闭')
      warn(e.message||'连接失败，请重新打开设置。')
    }finally{
      if(data)data.key=''
      pending=busy=false;refreshSave()
      const close=dialog.querySelector('[data-connect="close"]')
      if(close)close.disabled=false
    }
  }
  async function changePrivacy(toggle){
    if(busy)return
    const key=toggle.dataset.privacy,enabled=toggle.getAttribute('aria-checked')!=='true'
    busy=true
    dialog.querySelectorAll('button,select,input').forEach(b=>b.disabled=true)
    const top=dialog.scrollTop
    try{
      if(key==='course'){
        const next=await post('/api/course-preference',{enabled,connection:state.connection})
        courseModel=next.enabled;notify()
      }else state=await privacyPost(key,enabled,state.connection)
      if(key==='protected')notify()
    }catch(e){state.error=e.message||'请重新打开设置。'}
    finally{
      busy=false;paint();dialog.scrollTop=top
      dialog.querySelector('[data-privacy="'+key+'"]')?.focus({preventScroll:true})
      if(state.error)warn(state.error)
    }
  }
  async function open(target){
    if(!bridge||busy)return
    if(!dialog){
      dialog=document.createElement('dialog');dialog.id='siplConnection'
      dialog.setAttribute('aria-labelledby','siplAccountTitle')
      document.body.append(dialog)
      dialog.oncancel=e=>{if(busy||armed){e.preventDefault();if(armed)disarm()}}
      dialog.onclose=()=>{
        if(state?.welcome&&isSelected('chatgpt'))call('welcome',chosen,undefined,undefined,state.connection).catch(()=>{})
        if(fromWelcome&&!state?.has_config)call('skip').catch(()=>{})
        dialog.replaceChildren()
        state=null;armed='';fromWelcome=false
      }
      dialog.oninput=e=>{if(!busy&&['modelKey','modelId'].includes(e.target.id)){disarm();refreshSave()}}
      dialog.onchange=e=>{
        if(busy)return
        if(e.target.dataset.share)scope?.change(e.target.dataset.share,e.target.checked)
        if(e.target.id==='profilePick'){chosen=Number(e.target.value);paint()}
        if(e.target.id==='browserPick')edge=e.target.value==='edge'
        if(e.target.id==='accountEffort')void run('effort',e.target.value)
        if(e.target.id==='chatModel')void run('astra',undefined,e.target.value)
      }
      dialog.onkeydown=e=>{
        if(e.key==='Enter'&&!busy&&['modelId','modelKey'].includes(e.target.id)){
          e.preventDefault()
          if(e.target.id==='modelId')dialog.querySelector('#modelKey')?.focus()
          else dialog.querySelector('[data-connect="save"]')?.click()
        }
      }
      dialog.onclick=e=>{
        const b=e.target.closest('button')
        if(!b)return
        const action=b.dataset.connect
        if(action==='cancel'&&pending){b.disabled=true;call('cancel',0).catch(()=>{});return}
        if(busy)return
        if(b.dataset.privacy)return void changePrivacy(b)
        if(action==='close'){dialog.close();return}
        if(action==='usage')return usage()
        if(action==='keys')return bridge.postMessage('keys-'+selected)
        if(action==='endpoints')return bridge.postMessage('models-doubao')
        if(action==='disarm')return disarm()
        if(action==='confirm'&&armed)return void run(armed,undefined,undefined,true)
        if(confirmText[action])return arm(action)
        if(action==='tab-models'||action==='tab-privacy'||b.dataset.provider){
          if(b.dataset.provider===selected||action==='tab-'+tab)return
          disarm()
          if(b.dataset.provider)selected=b.dataset.provider
          tab=action==='tab-privacy'?'privacy':'models'
          state.message=state.error='';paint();dialog.scrollTop=0
          dialog.querySelector(b.dataset.provider?'[data-provider="'+selected+'"]':'[data-connect="'+action+'"]')?.focus({preventScroll:true})
          return
        }
        if(action)void run(action)
      }
    }
    fromWelcome=target==='welcome';tab='models';state=null
    dialog.innerHTML='<h2 id="siplAccountTitle">设置</h2><div class="acNotice">正在读取本机设置…</div>'+btn('close','关闭')
    if(!dialog.open)dialog.showModal()
    await run('status')
    if(!state)return
    try{courseModel=(await (await fetch('/api/course-preference',{cache:'no-store'})).json()).enabled===true}catch{courseModel=false}
    if(!state||!dialog.open)return
    selected=Object.hasOwn(platforms,target)?target:Object.hasOwn(platforms,state.channel)?state.channel:Object.keys(state.providers||{})[0]||'doubao'
    paint()
    dialog.scrollTop=0
    dialog.querySelector('[data-provider="'+selected+'"]')?.focus({preventScroll:true})
  }
  document.addEventListener('click',e=>{if(e.target.closest('[data-manage-usage]'))usage()})
  return {open,usage,visit,evaluate,names,caption,sensitive,call,setScope,start,platforms,label}
})()
