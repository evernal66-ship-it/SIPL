import assert from 'node:assert/strict'
import worker from './index.mjs'
import {DatabaseSync} from 'node:sqlite'
import {readFileSync} from 'node:fs'
import {randomBytes, createHash} from 'node:crypto'
const db=new DatabaseSync(':memory:')
db.exec(readFileSync(new URL('./schema.sql',import.meta.url),'utf8'))
const key=randomBytes(36).toString('base64url'),url='https://worker.example/'
const env={ADMIN_SHA256:createHash('sha256').update(key).digest('hex'),DB:{
  prepare(statement){
    const sql=db.prepare(statement)
    return {bind(...args){return {run:()=>sql.run(...args),all:()=>({results:sql.all(...args)})}}}
  }
}}
const call=(p,config)=>worker.fetch(new Request(new URL(p,url),config),env)
function write(counts,headers={},extra={}){
 const body=JSON.stringify({v:1,counts,...extra})
 return call('/v1/counts',{method:'POST',headers:{'Content-Type':'application/json','Content-Length':String(Buffer.byteLength(body)),...headers},body})
}
const read=(n=7,token=key)=>call('/v1/summary?days='+n,{headers:{Authorization:'Bearer '+token}})
assert.equal((await read(7,randomBytes(32).toString('hex'))).status,401)
assert.equal((await call('/v1/summary?days=30')).status,401)
assert.equal((await read('90&days=7')).status,400)
assert.equal((await read(0)).status,400)
assert.equal((await read(30)).status,200)
assert.deepEqual((await (await read()).json()).rows,[])
for(const bad of [[],{},true,'',null,{audio:'1'},{c6_right:4},{teacher:0},{helpful:-2},{unclear:0.3},{c1_written:501},{audio:1,user:1},{model:1},{filename:1},{date:1},{ip:1},{key:12},{teacher:1,ask:'raw'},{audio:1,c1_question:3},{wrong:2},{batches:1},{teacher:500,audio:500,c1_right:500,guide:1}])assert.equal((await write(bad)).status,400)
assert.equal((await write({audio:1},{},{machine:1})).status,400)
assert.equal((await write({audio:1},{Origin:'https://bad.example'})).status,403)
assert.equal((await write({audio:1},{'content-length':'2048'})).status,413)
assert.equal((await write({audio:1},{Authorization:'Bearer '+key})).status,415)
assert.equal((await write({audio:1},{cookie:'anything'})).status,415)
assert.equal((await write({audio:1},{'content-type':'text/plain'})).status,415)
assert.equal((await call('/v1/counts')).status,405)
assert.equal((await call('/notfound')).status,404)
assert.equal((await call('/v1/health')).status,200)
assert.equal((await write({teacher:2,helpful:1,c2_wrong:1})).status,204)
assert.equal((await write({audio:3,teacher:1,unclear:1,c8_right:1,c2_wrong:2,c3_written:4})).status,204)
assert.equal(db.prepare('select count(*) n from days').get().n,1)
for(const n of [7,30,90]){
 const body=await (await read(n)).json()
 assert.equal(body.days,n)
 assert.equal(body.schema,'sipl-summary-v1')
 assert.equal(body.rows.length,1)
 const row=body.rows[0]
 assert.equal(row.batches,2)
 assert.equal(row.teacher,3)
 assert.equal(row.audio,3)
 assert.equal(row.helpful,1)
 assert.equal(row.unclear,1)
 assert.equal(row.chapters[2].wrong,3)
 assert.equal(row.chapters[3].written,4)
 assert.equal(row.chapters[8].right,1)
 assert.equal(row.chapters[6],undefined)
 assert(!JSON.stringify(body).includes(key))
}
db.exec("INSERT INTO days(day) VALUES ('1999-01-01')")
await worker.scheduled(null,env)
assert.equal(db.prepare('select count(*) n from days').get().n,1)
env.LIMITER={limit:async()=>({success:false})}
assert.equal((await write({teacher:1})).status,429)
console.log('SIPL Worker OK: schema, authentication, strict counts, rate limit, retention, 7/30/90 day reports')

