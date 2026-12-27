// SPDX-License-Identifier: Apache-2.0
// Run the actual pointer handlers with isolated hooks and a deferred native bridge.
import assert from 'node:assert/strict'
import {readFile} from 'node:fs/promises'
import test from 'node:test'
import {setImmediate as flush} from 'node:timers/promises'
import {runInNewContext} from 'node:vm'
import {transform} from 'esbuild'

const source=await readFile(new URL('../src/Files.tsx',import.meta.url),'utf8')
const {code}=await transform(source+'\nexport {FileRow,Single}',{
  loader:'tsx',jsx:'automatic',format:'cjs',target:'es2022'
})
const folder='/sdcard/Pictures'

function fixture(){
  const calls=[],alerts=[],cleanup=[]
  const window=new EventTarget()
  const screen={surface:{capabilities:{files:true}},sheet:'files',host:{demo:true}}
  const bridge={stamp:'a',reply:async()=>({bytes:4,id:'prepared',dropped:true,entries:[]})}
  const call=(op,args)=>{
    calls.push({op,...args})
    return bridge.reply(op,args)
  }
  const jsx=(type,props)=>({type,props})
  const modules={
    'react/jsx-runtime':{jsx,jsxs:jsx},
    react:{
      useRef:value=>({current:value}),useState:value=>[value,()=>{}],
      useEffect:effect=>cleanup.push(effect()),
      useSyncExternalStore:(_,snapshot)=>snapshot()
    },
    './api':{call,message:String},
    './art':{Action:'action',Icon:'icon'},
    './desk':{
      context:()=>({device:'demo-1',stream:bridge.stamp}),binding:()=>bridge.stamp,
      get:()=>screen,useDesk:()=>screen,toast:t=>alerts.push(t),warn:e=>alerts.push(String(e)),
      transferFile:push=>call(push?'single_push':'single_pull')
    }
  }
  const module={exports:{}}
  runInNewContext(code,{module,require:id=>modules[id],window,Error})
  const files=module.exports
  function row(){
    const {props:{children}}=files.FileRow({
      item:{name:'课堂.txt',size:4,dir:false},folder,locked:false,dragging:false
    })
    return {button:children[0].props,save:children[1].props.onClick}
  }
  const event=(x=0,fields={})=>({
    pointerId:9,clientX:x,clientY:0,button:0,buttons:1,isTrusted:true,isPrimary:true,
    currentTarget:{setPointerCapture(){}},preventDefault(){},...fields
  })
  const drop=ids=>window.dispatchEvent(Object.assign(new Event('naiwa-drop'),{detail:{ids}}))
  return {files,bridge,event,row,drop,alerts,screen,ops:()=>calls.map(c=>c.op),cleanup:()=>{
    for(const release of cleanup.splice(0))release?.()
  }}
}

test('click and subthreshold movement do not read phone files',async()=>{
  const {row,event,ops}=fixture()
  const {button}=row()
  button.onPointerDown(event())
  await button.onPointerMove(event(4))
  button.onPointerUp(event())
  await button.onPointerMove(event(10))
  button.onPointerDown(event(0,{isTrusted:false}))
  await button.onPointerMove(event(10))
  assert.deepEqual(ops(),[])
  button.onPointerDown(event())
  await button.onPointerMove(event(7,{pointerId:12}))
  assert.deepEqual(ops(),[])
  await button.onPointerMove(event(5))
  assert.deepEqual(ops(),['file_stage','file_drag'])
})

test('one outbound drag reserves the window through native completion',async()=>{
  const {files,row,event,ops,bridge}=fixture()
  let ready,drop
  bridge.reply=op=>new Promise(done=>{if(op==='file_stage')ready=done;else drop=done})
  const {button,save}=row()
  const single=files.Single({busy:false}).props.children[2].props.children[0].props
  button.onPointerDown(event())
  const drag=button.onPointerMove(event(9))
  await button.onPointerMove(event(20))
  save()
  await single.onClick()
  await files.sendBatch(['in1'],folder)
  assert.deepEqual(ops(),['file_stage'])
  ready({id:'prepared'})
  await flush()
  await files.sendBatch(['in2'],folder)
  assert.deepEqual(ops(),['file_stage','file_drag'])
  drop({dropped:true})
  await drag
  bridge.reply=async()=>({bytes:4})
  await files.sendBatch(['fresh'],folder)
  assert.deepEqual(ops(),['file_stage','file_drag','file_push'])
})

test('release, lost capture, unmount or a changed view discards late staging',async()=>{
  for(const cause of ['onPointerUp','onPointerCancel','onLostPointerCapture','unmount','stream','sheet']){
    const {row,event,ops,bridge,screen,cleanup}=fixture()
    let ready
    bridge.reply=()=>new Promise(done=>{ready=done})
    const {button}=row()
    button.onPointerDown(event())
    const drag=button.onPointerMove(event(10))
    if(cause==='stream')bridge.stamp='b'
    else if(cause==='sheet')screen.sheet='apps'
    else if(cause==='unmount')cleanup()
    else button[cause](event())
    ready({id:'old'})
    await drag
    assert.deepEqual(ops(),['file_stage'],cause)
  }
})

test('mirror uploads exclude other drops and fresh reads wait without reviving a closed drawer',async()=>{
  const {files,bridge,ops,cleanup}=fixture()
  let finish
  bridge.reply=op=>op==='file_push'?new Promise(done=>{finish=done}):{entries:[]}
  const sending=files.sendBatch(['a'],folder)
  await files.sendBatch(['b'],folder)
  files.Files()
  cleanup()
  files.Files()
  assert.deepEqual(ops(),['file_push'])
  finish({bytes:4})
  await sending
  await flush()
  assert.deepEqual(ops(),['file_push','file_list'])
  cleanup()
})

test('closing and reopening the drawer retires remaining drop handles',async()=>{
  const {files,bridge,ops,cleanup,drop}=fixture()
  let finish
  bridge.reply=op=>op==='file_push'?new Promise(done=>{finish=done}):{entries:[]}
  files.Files()
  await flush()
  drop(['a','b'])
  assert.deepEqual(ops(),['file_list','file_push'])
  cleanup()
  files.Files()
  finish({bytes:4})
  await flush()
  assert.deepEqual(ops(),['file_list','file_push','file_list'])
  cleanup()
})

test('revoked access and uncertain results end a batch, isolated bad files do not',async()=>{
  for(const reason of ['file_permission_required','transfer_cancelled','transfer_outcome_unknown','stale_epoch','invalid_file']){
    const {files,bridge,ops}=fixture()
    bridge.reply=async()=>{throw Error(reason)}
    await files.sendBatch(['a','b'],folder)
    assert.equal(ops().length,reason==='invalid_file'?2:1,reason)
  }
})
