// SIPL public distribution, private daily counts. No account, device or content fields.
const chapters=[1,2,3,4,5,7,8]
const fields=['audio','teacher','guide','practice','library','helpful','unclear']
const answers=['right','wrong','written']
const columns=[...fields,...chapters.flatMap(c=>answers.map(a=>'c'+c+'_'+a))]
const sql=`INSERT INTO days (day,batches,${columns.join(',')})
  VALUES (?,1,${columns.map(()=>'?').join(',')})
  ON CONFLICT(day) DO UPDATE SET batches=batches+1,${columns.map(x=>x+'='+x+'+excluded.'+x).join(',')}`
const headers={'Cache-Control':'private, no-store','Content-Type':'application/json; charset=utf-8','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; frame-ancestors 'none'",'Referrer-Policy':'no-referrer'}
const answer=(code,body)=>new Response(body?JSON.stringify(body):null,{status:code,headers})
function day(offset=0){return new Date(Date.now()+8*3600000-offset*86400000).toISOString().slice(0,10)}
const plain=x=>x!==null&&typeof x==='object'&&!Array.isArray(x)
const hex=b=>[...new Uint8Array(b)].map(x=>x.toString(16).padStart(2,'0')).join('')
async function authorized(req,env){
  const token=req.headers.get('authorization')||''
  if(!/^Bearer [A-Za-z0-9_-]{32,128}$/.test(token)||!/^[a-f0-9]{64}$/.test(env.ADMIN_SHA256||''))return false
  const digest=hex(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(token.slice(7))))
  let diff=0
  for(let i=0;i<64;i++)diff|=digest.charCodeAt(i)^env.ADMIN_SHA256.charCodeAt(i)
  return diff===0
}
async function accept(req,env){
  const len=Number(req.headers.get('content-length'))
  if(!Number.isInteger(len)||len<10||len>1024)return answer(413)
  if(req.headers.has('content-encoding')||req.headers.has('authorization')||req.headers.has('cookie')||
     (req.headers.get('content-type')||'').split(';')[0].trim()!=='application/json')return answer(415)
  let obj
  try{obj=await req.json()}catch{return answer(400)}
  if(!plain(obj)||Object.keys(obj).length!==2||obj.v!==1||!plain(obj.counts))return answer(400)
  const counts=obj.counts
  if(!Object.keys(counts).length||!Object.entries(counts).every(([k,v])=>columns.includes(k)&&Number.isSafeInteger(v)&&v>0&&v<=500))return answer(400)
  const values=columns.map(k=>counts[k]||0)
  if(values.reduce((a,b)=>a+b,0)>1500)return answer(400)
  // Only one rolling total per UTC+8 date. Never write a raw request or network address.
  await env.DB.prepare(sql).bind(day(),...values).run()
  return answer(204)
}
async function summary(req,env,url){
  if(!(await authorized(req,env)))return answer(401)
  if(!/^\?days=(7|30|90)$/.test(url.search))return answer(400)
  const days=Number(url.searchParams.get('days'))
  const {results}=await env.DB.prepare('SELECT * FROM days WHERE day>=? AND day<=? ORDER BY day').bind(day(days-1),day()).all()
  const rows=results.map(r=>{
    const data={day:r.day,batches:r.batches,chapters:{}}
    for(const f of fields)data[f]=r[f]
    for(const ch of chapters)data.chapters[String(ch)]=Object.fromEntries(answers.map(f=>[f,r['c'+ch+'_'+f]]))
    return data
  })
  return answer(200,{schema:'sipl-summary-v1',days,rows})
}
export default {
  async fetch(req,env){
    try{
      const url=new URL(req.url)
      if(url.pathname==='/v1/health'&&req.method==='GET')return answer(200,{service:'sipl-counts-v1'})
      if(!['/v1/counts','/v1/summary'].includes(url.pathname))return answer(404)
      if(req.headers.has('origin'))return answer(403)
      // Cloudflare rate-limits per connection address at the edge. It never enters D1.
      if(env.LIMITER){
        const limit=await env.LIMITER.limit({key:req.headers.get('CF-Connecting-IP')||'development'})
        if(!limit.success)return answer(429)
      }
      if(url.pathname==='/v1/counts'&&req.method==='POST'&&!url.search)return await accept(req,env)
      if(url.pathname==='/v1/summary'&&req.method==='GET')return await summary(req,env,url)
      return answer(405)
    }catch{return answer(503)}
  },
  async scheduled(controller,env){
    await env.DB.prepare('DELETE FROM days WHERE day<?').bind(day(89)).run()
  }
}

