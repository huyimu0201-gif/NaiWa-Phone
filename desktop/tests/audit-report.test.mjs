// SPDX-License-Identifier: Apache-2.0
// Public journal fields only. Exercise the actual worker without a WebView,
// a recording surface, a native save dialog or access to a device.
import test from 'node:test'
import assert from 'node:assert/strict'
import {build} from 'esbuild'

async function load(name){
  const result=await build({entryPoints:['src/'+name+'.ts'],write:false,bundle:true,format:'esm',platform:'browser'})
  return import('data:text/javascript;base64,'+Buffer.from(result.outputFiles[0].contents).toString('base64'))
}
const {describeStep,replayFrames,reportSteps}=await load('report')
const step=(i,outcome='已就绪',decision='已允许')=>({
  number:String(i),utc:'2026-01-01 10:00:00.000',tool:'phone_step',action:'点击',
  outcome,risk:decision==='—'?'—':'权限',decision,ms:'8'
})

test('timeline distinguishes execution from authorization and denies only once',()=>{
  for(const outcome of ['未确认','等待刷新','异常','隐私保护','已拦截']){
    assert.deepEqual(describeStep(step(1,outcome)),{result:outcome,detail:'权限 · 已允许',caution:true})
    assert.deepEqual(describeStep(step(1,outcome,'—')),{result:outcome,detail:'',caution:true})
  }
  assert.deepEqual(describeStep(step(1)),{result:'已就绪',detail:'权限 · 已允许',caution:false})
  assert.deepEqual(describeStep(step(2,'已拦截','已拒绝')),{result:'已拒绝',detail:'权限',caution:true})
  assert.deepEqual(describeStep(step(3,'已拒绝','已拒绝')),{result:'已拒绝',detail:'权限',caution:true})
})

test('rare interruptions and control changes survive two dense approval sampling passes',()=>{
  const rows=Array.from({length:4096},(_,i)=>step(i+1))
  rows[15]=step(16,'已拒绝','已拒绝')
  rows[16]=step(17,'未确认','—')
  rows[17]=step(18,'已拦截')
  rows[18]=step(19,'人工接管','—')
  rows[19]=step(20,'已恢复','—')
  const html='<tbody>'+rows.map(row=>'<tr>'+Object.entries(row).map(([k,v])=>
    '<td class="'+k+'" title="field">'+v+'</td>').join('')+'</tr>').join('')+'</tbody>'
  const selected=reportSteps(html)
  assert.equal(selected.length,1024)
  const numbers=replayFrames(selected).map(s=>Number(s.number))
  assert.equal(numbers.length,48)
  assert.deepEqual(numbers,[...new Set(numbers)].sort((a,b)=>a-b))
  for(const i of [1,16,17,18,19,20,4096])assert.ok(numbers.includes(i))
  assert.deepEqual(replayFrames([step(1),step(2,'已观察','—'),step(3,'等待刷新','—'),step(4)],3)
    .map(s=>s.number),['1','3','4'])
})

test('GIF worker draws the actual result as the headline, in amber for uncertain outcomes',async()=>{
  const captions=[]
  const image=new Uint8ClampedArray(720*400*4)
  const ctx={
    fillRect(){},
    fillText(text,x,y){captions.push({text,x,y,color:this.fillStyle})},
    getImageData(){return {data:image}}
  }
  let reply
  const originalSelf=globalThis.self,originalCanvas=globalThis.OffscreenCanvas
  globalThis.self={postMessage(data){reply=data}}
  globalThis.OffscreenCanvas=class {
    getContext(){return ctx}
  }
  try{
    await load('audit-worker')
    self.onmessage({data:[step(1,'未确认'),step(2,'已拦截'),step(3,'等待刷新','—'),
      step(4,'已拒绝','已拒绝'),step(5)]})
    assert.equal(Buffer.from(reply.data,'base64').toString('ascii',0,6),'GIF89a')
    const headline=captions.filter(c=>c.y===187)
    assert.deepEqual(headline.map(c=>c.text),['未确认','已拦截','等待刷新','已拒绝','已就绪'])
    assert.ok(headline.slice(0,4).every(c=>c.color==='#f5ce8d'))
    assert.equal(headline.at(-1).color,'#97ddc6')
    assert.equal(captions.filter(c=>c.text==='权限 · 已允许').length,3)
    self.onmessage({data:Array(1025).fill(step(1))})
    assert.deepEqual(reply,{error:'gif_failed'})
  }finally{
    if(originalSelf===undefined)delete globalThis.self
    else globalThis.self=originalSelf
    if(originalCanvas===undefined)delete globalThis.OffscreenCanvas
    else globalThis.OffscreenCanvas=originalCanvas
  }
})
