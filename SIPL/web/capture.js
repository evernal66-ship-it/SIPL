'use strict'
// 只有在用户点“开始录音”并允许麦克风后才加载。仅向本机页面发出样点。
class SiplSamples extends AudioWorkletProcessor {
  constructor(){
    super()
    this.left=Math.round(30*sampleRate)
  }
  process(ins){
    const x=ins[0]?.[0]
    if(!x || !x.length)return true
    const chunk=x.slice(0,Math.min(x.length,this.left))
    this.left-=chunk.length
    this.port.postMessage(chunk,[chunk.buffer])
    return this.left>0
  }
}
registerProcessor('sipl-samples',SiplSamples)

