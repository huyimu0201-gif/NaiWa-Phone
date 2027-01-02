// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict'
import test from 'node:test'
import {readFile} from 'node:fs/promises'
import {runInNewContext} from 'node:vm'
import {build,transform} from 'esbuild'

const {code}=await transform(await readFile(new URL('../src/Drawer.tsx',import.meta.url),'utf8'),
  {loader:'tsx',jsx:'automatic',format:'cjs',target:'es2022'})
const {outputFiles}=await build({
  stdin:{contents:"export {singleFileFailure,discoveryLabel} from './src/desk';export * from './src/api'",resolveDir:process.cwd()},
  write:false,bundle:true,platform:'browser',format:'esm'
})
globalThis.window=new EventTarget()
globalThis.document=new EventTarget()
const api=await import('data:text/javascript;base64,'+Buffer.from(outputFiles[0].contents).toString('base64'))

// Exercise the actual Settings handlers with persistent hook slots, a scroll
// spy and an isolated native bridge. A stale click must not hit a new pane.
function fixture(virtual=false,route='secure'){
  const target={device:'test-device',virtual}
  const pane={...target,pane:'old'}
  const surface={...target,route,...api.defaults,online:true,owners:1,epoch:1,takeover_seq:0,
    display:virtual?2:0,video:{stream:'s1',generation:1},busy:false,human:false}
  const d={pane,surface,target,host:{},live:true,page:'overview',devices:[{...surface,state:'device'}],
    snapshot:{panes:[pane],surfaces:[surface]}}
  let i=0,effects=[]
  const slots=[],calls=[],scrolls=[]
  const jsx=(type,props)=>({type,props})
  const mods={
    'react/jsx-runtime':{jsx,jsxs:jsx},
    react:{
      useState:init=>{const n=i++;if(!(n in slots))slots[n]=init
        return [slots[n],v=>{slots[n]=typeof v==='function'?v(slots[n]):v}]},
      useLayoutEffect:effect=>effects.push(effect),
      useRef:()=>({current:null})
    },
    './api':api,'./workspace':{useAppearance:()=>({})},
    './desk':{discoveryLabel:api.discoveryLabel,useDesk:()=>d,get:()=>d,inputTimes:()=>null,wirelessReview:()=>({...pane,route}),
      release:(p,stop)=>calls.push([stop?'stop':'close',p.pane]),
      connect:options=>calls.push(['change',options.device,options.virtual,options.profile]),warn:()=>{}}
  }
  const module={exports:{}}
  runInNewContext(code,{module,require:id=>mods[id]||{}})
  function render(){
    i=0;effects=[]
    const nodes=[]
    function visit(node){
      if(Array.isArray(node))return node.forEach(visit)
      if(!node?.props)return
      nodes.push(node.props)
      if(node.props.ref)node.props.ref.current={scrollIntoView:opts=>scrolls.push(opts.block)}
      visit(node.props.children)
    }
    visit(module.exports.Settings())
    effects.forEach(effect=>effect())
    return nodes
  }
  function button(text){
    return render().find(p=>p.onClick&&[p.children].flat().join('')===text)
  }
  return {calls,scrolls,d,render,button}
}

test('settings distinguish empty scans from offline and pending USB authorization',()=>{
  const {d,render,button}=fixture(false,'usb')
  const [device]=d.devices
  d.devices=[]
  d.discovery='idle'
  assert.match(JSON.stringify(render()),/尚未扫描/)
  d.discovery='complete'
  assert.match(JSON.stringify(render()),/未发现设备/)
  for(const [state,label] of [['offline',/设备离线/],['unauthorized',/等待手机授权/]]){
    d.devices=[{...device,state}]
    assert.match(JSON.stringify(render()),label)
    assert.ok(button('应用连接设置').disabled)
  }
  d.devices=[device]
  assert.ok(!button('应用连接设置').disabled)
})

test('close, reconnect and stop scroll their confirmation into view without dispatch',()=>{
  for(const [start,end,action] of [['断开镜像','确认断开','close'],['应用连接设置','确认重连','change'],['停止无线','确认停止','stop']]){
    const {button,render,calls,scrolls}=fixture()
    if(action==='change')render().find(p=>p.label==='画质').change('quick')
    button(start).onClick()
    const confirm=button(end)
    assert.deepEqual(scrolls,['nearest'])
    confirm.onClick({isTrusted:false})
    assert.deepEqual(calls,[])
    confirm.onClick({isTrusted:true})
    assert.deepEqual(calls,action==='change'?[['change','test-device',false,'quick']]:[[action,'old']])
  }
})

test('review remains tied to the pane and describes only the affected screen',()=>{
  for(const change of [false,true]){
    const {d,render,button,calls}=fixture()
    if(change)render().find(p=>p.label==='画质').change('quick')
    button(change?'应用连接设置':'断开镜像').onClick()
    const confirm=button(change?'确认重连':'确认断开')
    assert.doesNotMatch(JSON.stringify(render()),/请选择手机主屏|独立屏应用可能退出/)
    d.pane=d.snapshot.panes[0]={...d.pane,pane:'replacement'}
    confirm.onClick({isTrusted:true})
    assert.deepEqual(calls,[])
  }
  const secondary=fixture(true,'usb')
  secondary.button('断开当前镜像').onClick()
  assert.match(JSON.stringify(secondary.render()),/独立屏应用可能退出/)
  secondary.button('取消').onClick()
  assert.equal(secondary.button('确认断开'),undefined)
  assert.deepEqual(secondary.calls,[])
})

test('single-file errors distinguish receiving, sending and folder grants',()=>{
  const err=Error('file_permission_required')
  assert.match(api.singleFileFailure(err,true),/允许电脑传入一个文件/)
  assert.match(api.singleFileFailure(err,false),/选择发往电脑的文件/)
  assert.match(api.singleFileFailure('file_size_limit',true),/32 MiB/)
  assert.match(api.message(err),/目录/)
  assert.equal(api.singleFileFailure('transfer_cancelled',false),api.message('transfer_cancelled'))
})
