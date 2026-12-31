// SPDX-License-Identifier: Apache-2.0
// Drive the mirror's real handlers and input queue with a deferred native bridge.
import test from 'node:test'
import assert from 'node:assert/strict'
import {setImmediate as flush} from 'node:timers/promises'
import {build} from 'esbuild'
import React from 'react'

const {outputFiles:[{text}]}=await build({
  stdin:{contents:"export {Screen} from './src/Screen';export {Shortcuts,Switch} from './src/Drawer';export * as ui from './src/desk'",
    resolveDir:process.cwd(),loader:'tsx'},
  write:false,bundle:true,format:'cjs',platform:'browser',jsx:'automatic',
  external:['react','react/jsx-runtime'],define:{'process.env.NODE_ENV':'"production"'}
})

async function mirror(touch=true,route='secure'){
  const effects=[],calls=[]
  let toggle
  const jsx=(type,props)=>{
    if(type&&type===mod.exports.Switch)toggle=type(props).props
    return {type,props}
  }
  const modules={
    'react/jsx-runtime':{jsx,jsxs:jsx},
    react:{...React,useRef:current=>({current}),useState:v=>[v,()=>{}],useSyncExternalStore:(_,get)=>get(),
      useEffect:f=>effects.push(f),useLayoutEffect(){}}
  }
  let now=0
  const target={device:'demo-1',virtual:false}
  const frame={width:360,height:800,stream:'cur',generation:1}
  const state={pending:[],agents:[],tasks:[],handoffs:[],panes:[{...target,pane:'p'}],
    surfaces:[{...target,online:true,epoch:1,takeover_seq:0,human:false,busy:false,video:frame,route,
      capabilities:{touch,control:'available'}}]}
  const ctx={calls,state}
  const win=Object.assign(new EventTarget(),{setTimeout:()=>0,clearTimeout(){}})
  win.__TAURI_INTERNALS__={async invoke(_, {request:r}){
    if(r.op==='host')return {studio:true,demo:false,pinned:false}
    if(r.op==='status')return structuredClone(state)
    if(r.op==='input'){calls.push(r);await ctx.hold}
    return {dispatched:true}
  }}
  const doc=Object.assign(new EventTarget(),{hidden:false,hasFocus:()=>true})
  const mod={exports:{}}
  Function('module','require','window','document','performance','devicePixelRatio',text)(
    mod,id=>modules[id],win,doc,{now:()=>now},1)
  const {Screen,Shortcuts,ui}=mod.exports
  await ui.start()
  await flush()
  ui.paint(frame)
  const el=Object.assign(new EventTarget(),{
    getBoundingClientRect:()=>({left:0,top:0,width:360,height:800}),setPointerCapture(){}
  })
  const children=Screen().props.children
  const {props}=children[0]
  const ime=children.find(child=>child?.type==='textarea').props
  ctx.enter=(overrides={})=>ime.onKeyDown({
    key:'Enter',keyCode:13,isTrusted:true,nativeEvent:{},currentTarget:ime.ref.current,
    preventDefault(){},...overrides
  })
  props.ref.current=el
  for(const f of effects)f()
  ctx.ui=ui
  ctx.dragSwitch=()=>{toggle=undefined;Shortcuts();return toggle}
  ctx.pointer=(name,ms,x=180)=>{
    now=ms
    props['onPointer'+name]({isPrimary:true,button:0,pointerId:1,currentTarget:el,
      clientX:x,clientY:410,preventDefault(){}})
  }
  ctx.wheel=(ms,dy=10,altKey=false)=>{
    now=ms
    el.dispatchEvent(Object.assign(new Event('wheel'),{clientX:180,clientY:410,
      deltaX:0,deltaY:dy,altKey,deltaMode:0}))
  }
  return ctx
}

test('live drag is opt-in for the current secure connection, never a persistent preference',async()=>{
  const {pointer,calls,dragSwitch,ui}=await mirror()
  assert.equal(dragSwitch()['aria-checked'],false)
  for(const ms of [0,100]){
    pointer('Down',ms)
    pointer('Move',ms+10,220)
    pointer('Up',ms+40,240)
    await flush()
    assert.equal(calls.at(-1).action,'swipe')
    ui.sheet('keys')
    dragSwitch().onClick()
    assert.equal(dragSwitch()['aria-checked'],true)
    dragSwitch().onClick()
    assert.equal(dragSwitch()['aria-checked'],false)
    ui.sheet('')
  }
  for(const ctx of [await mirror(false),await mirror(true,'usb')]){
    assert.equal(ctx.dragSwitch(),undefined)
    ctx.ui.setLiveDrag(true)
    assert.equal(ctx.ui.get().liveDrag,false)
  }
})

test('replacing the pane or the stream resets drag and invalidates stale switch callbacks',async()=>{
  for(const replacement of ['pane','stream']){
    const {state,ui,dragSwitch}=await mirror()
    const old=dragSwitch()
    old.onClick()
    assert.equal(ui.get().liveDrag,true)
    if(replacement==='pane')state.panes[0].pane='another-pane'
    else state.surfaces[0].video.stream='another-stream'
    ui.refresh()
    await flush()
    assert.equal(ui.get().liveDrag,false)
    old.onClick()
    assert.equal(ui.get().liveDrag,false)
  }
})

test('secure drag starts at threshold and coalesces to the latest pending move, then one UP',async()=>{
  const {pointer,calls,dragSwitch}=await mirror()
  dragSwitch().onClick()
  pointer('Down',0)
  pointer('Move',10,182)
  assert.equal(calls.length,0)
  for(let x=190;x<=300;x++)pointer('Move',x,x)
  pointer('Up',310,310)
  await flush()
  assert.deepEqual(calls.map(c=>[c.arguments.phase,c.arguments.x,c.arguments.x2]),
    [['down',180,190],['move',300,undefined],['up',310,undefined]])
  assert.equal(new Set(calls.map(c=>c.arguments.id)).size,1)
})

test('secure tap remains local until release and legacy peers only receive swipes',async()=>{
  for(const live of [true,false]){
    const {pointer,calls,ui}=await mirror(live)
    if(live)ui.setLiveDrag(true)
    pointer('Down',0)
    pointer('Move',10,live?182:210)
    assert.equal(calls.length,0)
    pointer('Up',80,live?182:220)
    await flush()
    assert.deepEqual(calls.map(c=>c.action),[live?'tap':'swipe'])
  }
})

test('only completion-aware secure short clicks use the minimum stroke, even with live drag off',async()=>{
  for(const [touch,route,short] of [[true,'secure',10],[false,'secure',35],[false,'usb',35]]){
    const {pointer,calls}=await mirror(touch,route)
    for(const duration of [0,80,149,150,650,5000,5001]){
      pointer('Down',0)
      const sent=calls.length
      await flush()
      assert.equal(calls.length,sent)
      pointer('Up',duration)
      await flush()
    }
    assert.deepEqual(calls.map(c=>[c.action,c.arguments.ms]),
      [short,short,short,150,650,5000].map(ms=>['tap',ms]))
  }
})

test('USB touch presses still go straight through and finish on release',async()=>{
  const {pointer,calls}=await mirror(true,'usb')
  pointer('Down',0)
  await flush()
  assert.deepEqual(calls.map(c=>[c.action,c.arguments.phase]),[['touch','down']])
  pointer('Up',80)
  await flush()
  assert.deepEqual(calls.map(c=>[c.action,c.arguments.phase]),[['touch','down'],['touch','up']])
})

test('queued short clicks wait for the preceding receipt and keep their own coordinates',async()=>{
  const ctx=await mirror()
  let release
  ctx.hold=new Promise(resolve=>{release=resolve})
  for(const x of [90,180,270]){
    ctx.pointer('Down',x,x)
    ctx.pointer('Up',x+80,x)
    await flush()
  }
  assert.equal(ctx.calls.length,1)
  release()
  await flush()
  assert.deepEqual(ctx.calls.map(c=>[c.action,c.arguments.x,c.arguments.ms]),
    [90,180,270].map(x=>['tap',x,10]))
})

test('drag release cannot authorize a delayed editor key, and cancel drops its pending moves',async()=>{
  for(const end of ['Cancel','Up']){
    const {pointer,calls,ui}=await mirror()
    ui.setLiveDrag(true)
    pointer('Down',0)
    pointer('Move',10,210)
    pointer('Move',20,210)
    pointer('Move',30,230)
    pointer(end,40,250)
    if(end==='Up'){
      ui.sendText('x',new EventTarget())
      assert.match(ui.get().notice,/按键未发送/)
    }
    await flush()
    assert.deepEqual(calls.map(c=>c.arguments.phase),end==='Up'?['down','move','up']:['down','cancel'])
  }
})

test('high-rate scrolling preserves distance at the original rate, without crossing direction or keys',async()=>{
  const {wheel,calls,ui}=await mirror()
  for(let i=0;i<=10;i++){wheel(i*10);await flush()}
  assert.deepEqual(calls.map(c=>c.arguments.y-c.arguments.y2),[36,155])
  wheel(150)
  wheel(200,-10)
  await flush()
  assert.equal(calls.at(-1).arguments.y-calls.at(-1).arguments.y2,-36)
  wheel(230,50)
  ui.keypress('back')
  wheel(300)
  await flush()
  assert.equal(calls.at(-1).arguments.y-calls.at(-1).arguments.y2,36)
})

test('slow acknowledgements bound wheel backlog and legacy routes retain their existing scaling',async()=>{
  for(const [touch,route] of [[true,'secure'],[false,'secure'],[true,'usb']]){
    const ctx=await mirror(touch,route)
    let release
    ctx.hold=new Promise(resolve=>{release=resolve})
    for(let i=0;i<100;i++){ctx.wheel(i*10);await flush()}
    assert.equal(ctx.calls.length,1)
    release()
    await flush()
    const live=touch&&route==='secure'
    assert.deepEqual(ctx.calls.map(c=>c.arguments.y-c.arguments.y2),live?[36,155]:Array(10).fill(36))
    ctx.wheel(1200)
    await flush()
    assert.equal(ctx.calls.at(-1).arguments.y-ctx.calls.at(-1).arguments.y2,36)
  }
})

test('Enter follows pending text once, ignores IME selection and repeat, Shift+Enter inserts a line',async()=>{
  const ctx=await mirror()
  let release
  ctx.hold=new Promise(resolve=>{release=resolve})
  ctx.ui.sendText('草稿')
  ctx.enter({nativeEvent:{isComposing:true}})
  ctx.enter({keyCode:229})
  ctx.enter()
  for(let i=0;i<30;i++)ctx.enter({repeat:true})
  await flush()
  assert.equal(ctx.calls.length,1)
  release()
  await flush()
  ctx.enter({shiftKey:true})
  await flush()
  assert.deepEqual(ctx.calls.map(r=>[r.action,r.arguments.name??r.arguments.text]),[
    ['text','草稿'],['key','enter'],['shortcut','newline']
  ])
})

test('overflow preserves accepted characters but never submits incomplete text',async()=>{
  const ctx=await mirror()
  const {ui,calls,pointer}=ctx
  let release
  ctx.hold=new Promise(resolve=>{release=resolve})
  for(const c of 'ABCDEFGHIJKLM'){ui.sendText(c);await flush()}
  assert.equal(calls.length,1)
  release()
  await flush()
  ui.sendText('N')
  ui.keypress('enter')
  await flush()
  assert.deepEqual(calls.map(c=>c.arguments.text),'ABCDEFGHIJKL'.split(''))
  pointer('Down',100)
  pointer('Up',140)
  ui.sendText('x')
  await flush()
  assert.deepEqual(calls.slice(12).map(c=>c.action),['tap','text'])
})
