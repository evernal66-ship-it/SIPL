'use strict'
// 原始录音和最近的提问仅用于本机展示。课程出题接口只接收当前模型和强度。
function classroomSuggestions(random=Math.random){
  const recordings=[
    '这段录音有几段人声，最长停顿多久？','这段录音的频谱图怎么看？','能把这次分析的结果讲一遍吗？',
    '这一轮是按什么门限找出声段的？','这段录音可以做语音增强吗？','这段录音的平均电平是多少？',
    '为什么分析这段声音要分帧？','这段声音的基频能测出来吗？','这轮的课程评分依据是什么？',
    '这段录音的语谱图怎么看？','哪两段声音最相似？','这次逐帧检测做了多少次判断？'
  ].map(q=>({q}))
  const backup=[
    ['1.3','时间翻转和延迟放在一起，先算哪一步？'],['1.7','怎样判断系统是不是线性时不变的？'],
    ['2.5','零输入响应和零状态响应怎么分开求？'],['2.7','卷积积分的上下限怎么确定？'],
    ['3.2','一条周期信号怎么拆成不同的频率？'],['3.8','什么时候时域卷积可以变成频域相乘？'],
    ['3.11','采样率刚好是最高频率的两倍，够吗？'],['4.2','为什么做拉普拉斯变换还要写收敛域？'],
    ['4.8','能从零极点的位置看出哪些频率被压低吗？'],['4.11','怎么从极点判断系统是否稳定？'],
    ['5.3','什么条件下信号能无失真地传输？'],['5.4','理想低通滤波器能严格因果实现吗？'],
    ['7.4','如何求解二阶常系数线性差分方程？'],['7.6','如何逐项计算两个序列的卷积？'],
    ['8.3','同一个 Z 变换表达式能对应不同序列吗？'],['8.4','如何用部分分式法求逆 Z 变换？']
  ].map(([n,q])=>({id:'z'+n,q,section:n}))
  let recent=[],batch=[],audio=false,outline=[],source='local'
  function load(data){
    outline=(data||[]).flatMap(item=>item.sections||[])
     .filter(s=>/^z[1234578]\.\d+$/.test(s.id)&&!s.title.includes('引言'))
     .map(s=>({id:s.id,q:'能用一道例题讲讲“'+s.title.replace(/^[0-9.]+\s*/,'')+'”吗？',section:s.id.slice(1)}))
  }
  function refresh(live,asked=[]){
    audio=!!live
    source='local'
    const pool=audio?recordings:outline.length>25?outline:backup
    const chosen=[]
    for(const avoid of [[...recent,...asked],recent.slice(-3),[]]){
      while(chosen.length<3){
        const options=pool.filter(x=>!avoid.includes(x.id||x.q)&&!avoid.includes(x.q)
          &&!chosen.some(y=>y.q===x.q||(!audio&&y.section[0]===x.section[0])))
        if(!options.length)break
        chosen.push(options[Math.floor(random()*options.length)])
      }
    }
    batch=chosen
    recent=[...recent,...batch.map(x=>x.id||x.q)].slice(-9)
    return batch
  }
  function accept(result){
    if(audio||!Array.isArray(result.items)||result.items.length!==3||
       !result.items.every(x=>typeof x.q==='string'&&/^[1234578]\.\d+$/.test(x.section)))return false
    batch=result.items
    source=result.source
    recent=[...recent,...batch.map(x=>'z'+x.section)].slice(-9)
    return true
  }
  return {load,refresh,accept,items:()=>batch,forAudio:()=>audio,source:()=>source}
}
