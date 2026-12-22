// 评价信息只在复核页使用，和练习成绩、模型输入、训练文件分开。
const choices={
 student:{unknown:'还没反馈',clear:'讲得清楚',stuck:'有一步没跟上',style:'讲法不适合我'},
 review:{unknown:'还没核对',verified:'核对通过',doubt:'有疑点，需再查',wrong:'已确认有错'},
 source:{manual:'自己或老师验算',ai:'AI 复核意见（手录）',both:'AI 意见与人工验算'},
 transfer:{unknown:'还没做变式',guided:'提示后才会',guess:'猜对或只写答案',miss:'仍有卡点',independent:'独立做对并解释',later:'隔天换题也能解释'}
}
const demoFacts={student:'clear',review:'verified',source:'manual',transfer:'guided'}
function suggest(f){
 if(f.review==='wrong')return ['先改正错误','找出第一处错误，修正后再核对。即使学生觉得清楚，这一版也不导出。']
 if(f.review==='doubt')return ['先解决分歧','用定义或一个能手算的小例子复查有疑点的步骤。单次答对不能证明讲解里的每一步都成立。']
 if(f.student==='stuck'||f.student==='style')return ['保留解法，调整讲法',f.transfer==='independent'||f.transfer==='later'?'学生能做题，仍可能觉得节奏不合适。让学生指出哪一步希望换个讲法。':'先问学生是看不懂符号，还是不知道为什么要做这一步。选更小的例子再试。']
 if(f.review==='unknown')return ['先核对依据','检查题设、公式约定和每一步推导。学生喜欢这个例子，可以先把它留下。']
 if(f.transfer==='guided')return ['再试一道，先不给提示','这次能跟上讲解。先换一组数，让学生自己说出第一步，再决定是否需要提示。']
 if(f.transfer==='guess')return ['核实思路','先肯定答对的部分，再请学生说明为什么这样算。猜对和独立推导分开记。']
 if(f.transfer==='miss')return ['找到卡住的那一步','先查题目难度和先修知识。一次做错，还不能说明教法无效。']
 if(f.transfer==='unknown')return ['补一道变式','换个情境，保留相同原理。等学生自己说出第一步，再判断方法能否迁移。']
 if(f.student==='unknown')return ['听听学生的体验','已经有独立作答的证据。再了解哪个解释最有帮助，哪些地方仍然绕。']
 if(f.source==='ai')return ['再用定义验一次','AI 复核提供了依据，学生也能独立讲清。对关键公式再手算一次，防止重复同一种错误。']
 if(f.transfer==='independent')return ['值得保留，稍后再测','学生能当场迁移。隔天换一种问法，看看能否在没有提示时再找出解法。']
 return ['建议列为训练候选','三类证据互相支持。保留有效的提问和解释，去掉个人信息，再由你决定是否采用。']
}
function makePick(k,title,v){
 return `<label>${title}<select class="rating" data-field="${k}">${Object.entries(choices[k]).map(([id,t])=>`<option value="${id}" ${v===id?'selected':''}>${t}</option>`).join('')}</select></label>`
}
function verdictBox(f){
 const [t,d]=suggest(f)
 return `<strong>${t}</strong><p>${d}</p>`
}
function readFacts(el){
 const facts={comment:el.querySelector('.eval-note')?.value||''}
 el.querySelectorAll('[data-field]').forEach(control=>facts[control.dataset.field]=control.value)
 return facts
}
function reviewBlock(r){
 const demo=!r, f=demo?demoFacts:r.feedback
 const recent=demo?null:state.cards[r.topic]?.last?.slice().reverse().find(t=>t.date>r.since&&!r.question.includes(t.question)&&t.status!=='shown')
 return `<div class="ratings" data-kind="${demo?'demo':'real'}"><div class="rgrid">
 ${makePick('student','学生感受',f.student)}
 ${makePick('review','讲解核对',f.review)}
 ${demo?'':makePick('source','复核来源',f.source)}
 ${makePick('transfer','换题表现',f.transfer)}</div>
 ${recent?`<div class="follow"><b>可参考的后续练习</b><p>${esc(recent.question)}</p><span>${esc(recent.label)}${recent.with_hint?' · 用过提示':''}</span><p>只有方法相同、难度相近，才适合对照。请自行确认换题表现。</p></div>`:''}
 <div class="advice" role="status">${verdictBox(f)}</div>
 ${demo?`<p class="small">改变任意一项，观察建议如何变化。模拟数据不会写入学习卡。</p>`:
 `<label class="small">复核笔记（可选）<textarea rows="2" class="eval-note" maxlength="220" placeholder="哪一步最有帮助？哪一处公式需要再核对？">${esc(f.comment)}</textarea></label>
 <details><summary>怎样请另一位老师或 AI 复核？</summary><p class="description">去掉个人信息，再附上题目和讲解。复核时先独立解题，逐步检查条件、公式和推理，指出第一处问题并给出验证办法。无法确定时保留疑点。</p></details>
 <p class="small topgap">这里只记录你填入的意见，不会自动发送给其他 AI。评价不进训练文件。</p>`}
 </div>`
}
function demoText(f){
 const lesson=f.review==='wrong'?'老师把 −1 和 +1 相加写成了 2。独立验算确认，这一步应当等于 0。':'第 1 拍有两项贡献，−1 和 +1 正好抵消。老师把两项分别列了出来。'
 const feedback={unknown:'学生还没说听课感受。',clear:'学生觉得很清楚。',stuck:'学生不懂为什么要相加。',style:'学生希望能先画时间轴。'}[f.student]
 const next={unknown:'还没有尝试变式。',guided:'提醒后才想到相加，得到 −1。',guess:'学生猜了 −1，还没说出依据。',miss:'学生算出了 1，暂时还不清楚原因。',independent:'学生独立写出 −2 + 1 = −1，并解释了为什么要相加。',later:'隔天再试，学生依然能独立算出 −1，并解释同一拍的贡献要相加。'}[f.transfer]
 return '<p>'+lesson+feedback+'</p><p>换一题，回声变成 −2，新声仍是 +1。'+next+'</p>'
}
function reviewDemo(){
 return `<div class="box demo"><div class="row between"><span class="subject-name">练习判断 · 离散卷积</span><span class="small">模拟示例</span></div>
 <h2>这段讲解值得拿去训练吗？</h2>
 <div class="demotext">${demoText(demoFacts)}</div>
 ${reviewBlock(null)}
 </div>`
}
function markReview(box){
 const body=box.querySelector('.ratings')
 if(!body)return
 const f=readFacts(body)
 if(body.dataset.kind==="demo")box.querySelector(".demotext").innerHTML=demoText(f)
 const record=box.dataset.edit?pool.find(r=>r.id===Number(box.dataset.edit)):null
 const edited=record&&(record.question!==box.querySelector('.editQ').value.trim()||record.response!==box.querySelector('.editA').value.trim())
 body.querySelector('.advice').innerHTML=edited?'<strong>这是修改后的讲解</strong><p>先暂存新版本，再重新评价。旧版的三项反馈会清空。</p>':verdictBox(f)
 body.querySelectorAll('select,textarea').forEach(s=>s.disabled=!!edited)
 box.querySelectorAll('[data-act=train],[data-act=eval]').forEach(el=>el.disabled=!!edited||f.review==='wrong')
}
document.addEventListener('input',event=>{
 const box=event.target.closest('.demo,article[data-edit]')
 if(box)markReview(box)
})
document.addEventListener('change',event=>{
 const box=event.target.closest('.demo,article[data-edit]')
 if(box)markReview(box)
})
