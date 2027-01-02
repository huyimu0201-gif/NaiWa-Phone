// SPDX-License-Identifier: Apache-2.0
import test from 'node:test'
import assert from 'node:assert/strict'
import {readFile} from 'node:fs/promises'
import {runInNewContext} from 'node:vm'
import {transform} from 'esbuild'

const {code}=await transform(await readFile(new URL('../src/LanPair.tsx',import.meta.url),'utf8'),
  {loader:'tsx',format:'cjs',jsx:'automatic'})
const flush=()=>new Promise(resolve=>setImmediate(resolve))

function fixture(){
  const hooks=[],requests=[],timers=new Set(),effects=[]
  let index=0,success=0,reply
  const jsx=(type,props)=>({type,props})
  const modules={
    react:{
      useState:init=>{
        const n=index++
        if(!(n in hooks))hooks[n]=init
        return [hooks[n],v=>{hooks[n]=typeof v==='function'?v(hooks[n]):v}]
      },
      useRef:init=>hooks[index++]??={current:init},
      useEffect:(fn,deps)=>{
        const n=index++
        if(hooks[n]?.deps.every((v,i)=>v===deps[i]))return
        effects.push(()=>{hooks[n]?.dispose?.();hooks[n]={deps,dispose:fn()}})
      }
    },
    'react/jsx-runtime':{jsx,jsxs:jsx,Fragment:'fragment'},
    './enrollment':{
      enrollmentMessage:()=> 'error',
      enroll:async req=>{
        requests.push({...req})
        if(req.action==='networks')return {networks:[
          {name:'switch',virtual:true,key:'b'.repeat(64),host:'192.168.1.2'},
          {name:'LAN',virtual:false,key:'c'.repeat(64),host:'10.0.0.1'}]}
        return reply
      }
    }
  }
  const module={exports:{}}
  runInNewContext(code,{module,require:name=>modules[name],
    setTimeout:fn=>{timers.add(fn);return fn},clearTimeout:fn=>timers.delete(fn)})
  function render(visible=true){
    index=0
    const tree=module.exports.LanPair({identity:{id:'a'.repeat(64)},alias:'phone-1',
      visible,active:()=>{},complete:()=>{success++}})
    effects.splice(0).forEach(fn=>fn())
    const nodes=[]
    function visit(node){
      if(Array.isArray(node))return node.forEach(visit)
      if(node?.props){nodes.push(node);visit(node.props.children)}
    }
    visit(tree)
    return nodes
  }
  const tick=async value=>{
    reply=value
    render()
    const [timer]=timers
    assert.ok(timer)
    timers.delete(timer)
    await timer()
    return render()
  }
  async function click(title,value,trusted=true){
    reply=value
    const node=render().find(n=>n.type==='button'&&n.props.children===title)
    assert.equal(node.props.disabled,false)
    node.props.onClick({isTrusted:trusted})
    await flush()
    return render()
  }
  return {render,requests,click,tick,success:()=>success,stream:module.exports.streamReceipt}
}

const waiting={session:'d'.repeat(64),phase:'waiting',seconds:90,matrix:Array(41).fill('1'.repeat(41))}
const compare={session:waiting.session,phase:'compare',seconds:60,code:'012345',phone:'abcdef1234',approved:false}
test('one scan uses a physical NIC, trusted confirmation and a terminal mutual receipt',async()=>{
  const ui=fixture()
  ui.render()
  await flush()
  await ui.click('生成 Companion 码',waiting,false)
  assert.equal(ui.requests.length,1)
  const shown=await ui.click('生成 Companion 码',waiting)
  assert.equal(ui.requests.at(-1).network,'c'.repeat(64))
  assert.equal(shown.filter(n=>n.type==='svg').length,1)
  assert.equal((await ui.tick(compare)).some(n=>n.type==='svg'),false)
  await ui.click('核对码一致，确认配对',{...compare,approved:true})
  assert.deepEqual(ui.requests.at(-1),{action:'approve',session:waiting.session,code:'012345'})
  for(const phase of ['verifying','committing','paired']){
    await ui.tick({phase,session:waiting.session,seconds:25})
    assert.equal(ui.success(),phase==='paired'?1:0)
  }
  assert.equal(ui.requests.some(r=>'host' in r||'pem' in r||'matrix' in r),false)
})

test('pending, stale and hidden invites cannot register success',async()=>{
  for(const phase of ['pending','expired','stale','hidden']){
    const ui=fixture()
    ui.render()
    await flush()
    await ui.click('生成 Companion 码',waiting)
    if(phase==='hidden')ui.render(false)
    else await ui.tick(phase==='stale'?{session:'x'.repeat(64),phase:'paired'}:{session:waiting.session,phase})
    assert.ok(ui.requests.some(r=>r.action==='cancel'&&r.session===waiting.session))
    assert.equal(ui.success(),0)
  }
})

test('authorized listener, attached transport, accepted video and control are distinct',()=>{
  const {stream}=fixture()
  const live={online:true,virtual:false,route:'secure',video:{frame:0,age_ms:null},capabilities:{control:'available'}}
  assert.match(stream(undefined,false),/等待手机授权/)
  assert.match(stream(undefined,true),/等待电脑连接/)
  assert.match(stream(live,true),/等待首帧/)
  live.video={frame:1,age_ms:90}
  assert.match(stream(live,true),/首帧已到 · 可操控/)
  live.capabilities.control='blocked'
  assert.match(stream(live,true),/仅观看/)
  live.online=false
  assert.doesNotMatch(stream(live,false),/首帧已到|可操控/)
})
