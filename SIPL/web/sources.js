'use strict'
/* 只渲染本机回复附带的文字和本机来源，不执行资料中的指令。 */
function sourcePanel(data,local=[],available=true){
  if(!data)return ''
  const safe=s=>String(s??'').replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]))
  const hits=data.entries||[]
  const model=safe(data.mode)
  const heading=hits.length?hits.map(h=>safe(h.title)).join('、'):local.length?'查阅下方原页和中文导读。':'未命中内置讲义'
  const items=hits.map((h,i)=>{
    const link=/^\/guide#[a-z][a-z0-9-]*$/.test(h.url)?`<a href="${safe(h.url)}">查看讲解 →</a>`:''
    return `<div class="srcPiece"><strong>${i+1}　${safe(h.title)}</strong><div>${safe(h.source)}　·　${safe(h.reason)}${h.cosine!=null?'　·　余弦 '+h.cosine.toFixed(3):''}　${link}</div><p>${safe(h.note)}</p></div>`
  }).join('')
  const personal=available?local.map(t=>`<a class="materialRef" href="/classroom#library/${encodeURIComponent(t.id)}">${safe(t.title)}　·　${safe(t.locator)} →</a>`).join(''):''
  return `<details class="sourcePanel"><summary>查看依据　·　${model}　·　${hits.length} 条内置资料${personal?'　·　'+local.length+' 条本机资料':''}</summary>
    <p>${heading}</p>
    ${items}
    ${personal?`<div class="srcPiece"><strong>课程资料库 · 仅在本机匹配</strong>${personal}</div>`:''}
    <p class="sourceFoot">${data.vector?'用 BGE 将问题编码，再结合知识点、上下文和源码位置筛选。余弦表示意思的接近程度，不能当作正确率。':'向量检索未能运行，当前仅利用关键词。'}
    共 ${data.size} 条内置资料。${safe(data.teacher)}。在线讲解使用完整教师提示词，本机讲解通过规则、讲义和验算完成。</p></details>`
}