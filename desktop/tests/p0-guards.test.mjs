// SPDX-License-Identifier: Apache-2.0
// Component and controller regression tests for P0-02 and P0-05.
import assert from 'node:assert/strict'
import {createRequire} from 'node:module'
import test from 'node:test'
import {setImmediate as flush} from 'node:timers/promises'
import {fileURLToPath} from 'node:url'
import {runInNewContext} from 'node:vm'
import {build} from 'esbuild'
import {createElement} from 'react'
import {renderToStaticMarkup} from 'react-dom/server'

const srcDir=fileURLToPath(new URL('../src',import.meta.url))
const {outputFiles}=await build({
  stdin:{
    contents:[
      "export * from './api'",
      "export * from './desk'",
      "export {DynamicIsland,deriveIsland} from './DynamicIsland'",
      "export {Settings} from './Drawer'",
      "export {Screen} from './Screen'",
      "export {Sidebar,Inspector} from './Studio'",
      "export {Handset} from './Handset'",
      "export {ThemeContext} from './workspace'",
    ].join('\n'),
    resolveDir:srcDir,
  },
  bundle:true,
  packages:'external',
  platform:'node',
  format:'cjs',
  jsx:'automatic',
  write:false,
})

const require=createRequire(import.meta.url)

// Interactive hook-slot harness for exercising real stateful React components
// (DynamicIsland, Screen) in Node without needing a browser runtime.
function mountStateful({invoke}={}){
  const module={exports:{}}
  let rafCalls=0
  const slots=[]
  const effectDeps=[]
  const layoutDeps=[]
  const pendingEffects=[]
  const pendingLayouts=[]
  let hookIdx=0
  const win=Object.assign(new EventTarget(),{
    __TAURI_INTERNALS__:{invoke},
    matchMedia:()=>({matches:true,addEventListener(){},removeEventListener(){}}),
    requestAnimationFrame:()=>{rafCalls++;return rafCalls},
    // Polling belongs to the simulated window, not the Node worker lifetime.
    setTimeout:(...args)=>setTimeout(...args).unref(),
    clearTimeout,
    setInterval:()=>1,
    clearInterval:()=>{},
    performance:{now:()=>1000},
    devicePixelRatio:1,
  })
  const doc=Object.assign(new EventTarget(),{
    hidden:false,
    hasFocus:()=>true,
    activeElement:null,
    querySelector:()=>null,
    querySelectorAll:()=>[],
    createElement:()=>({className:'',inert:false,appendChild(){},remove(){},querySelector:()=>null}),
    documentElement:{dataset:{},style:{setProperty(){}}},
  })
  const jsx=(type,props)=>({type,props})
  const reactMod=require('react')
  const fakeReact={
    ...reactMod,
    useState:init=>{
      const i=hookIdx++
      if(!(i in slots))slots[i]=typeof init==='function'?init():init
      return [slots[i],v=>{slots[i]=typeof v==='function'?v(slots[i]):v}]
    },
    useRef:init=>{
      const i=hookIdx++
      if(!(i in slots))slots[i]={current:init}
      return slots[i]
    },
    useMemo:(fn,deps)=>{
      const i=hookIdx++
      const prev=slots[i]
      if(!prev||!deps||deps.some((d,k)=>!Object.is(d,prev.deps[k]))){
        slots[i]={value:fn(),deps}
      }
      return slots[i].value
    },
    useEffect:(fn,deps)=>{
      const i=hookIdx++
      const prev=effectDeps[i]
      if(!prev||!deps||deps.some((d,k)=>!Object.is(d,prev[k]))){
        effectDeps[i]=deps
        pendingEffects.push(fn)
      }
    },
    useLayoutEffect:(fn,deps)=>{
      const i=hookIdx++
      const prev=layoutDeps[i]
      if(!prev||!deps||deps.some((d,k)=>!Object.is(d,prev[k]))){
        layoutDeps[i]=deps
        pendingLayouts.push(fn)
      }
    },
    useContext:()=>true,
    useSyncExternalStore:(_,get)=>get(),
  }
  const fakeMotion=new Proxy({},{
    get:(_,tag)=>(props)=>({type:String(tag),props}),
  })
  runInNewContext(outputFiles[0].text,{
    module,
    window:win,
    document:doc,
    matchMedia:win.matchMedia,
    requestAnimationFrame:win.requestAnimationFrame,
    setTimeout,
    clearTimeout,
    setInterval:win.setInterval,
    clearInterval:win.clearInterval,
    performance:win.performance,
    devicePixelRatio:1,
    crypto:globalThis.crypto,
    CSS:{supports:()=>false},
    require:id=>{
      if(id==='react')return fakeReact
      if(id==='react/jsx-runtime')return {jsx,jsxs:jsx,Fragment:Symbol.for('react.fragment')}
      if(id==='motion/react-m')return fakeMotion
      return require(id)
    },
  })
  function renderTree(Component,props={}){
    hookIdx=0
    pendingEffects.length=0
    pendingLayouts.length=0
    const tree=Component(props)
    const nodes=[]
    function visit(node){
      if(!node)return
      if(Array.isArray(node))return node.forEach(visit)
      if(typeof node==='object'&&'props' in node){
        if(typeof node.type==='function'){
          return visit(node.type(node.props))
        }
        nodes.push(node)
        visit(node.props?.children)
      }
    }
    visit(tree)
    return {
      nodes,
      runLayouts:()=>{const list=pendingLayouts.splice(0);list.forEach(fn=>fn())},
      runEffects:()=>{const list=pendingEffects.splice(0);list.forEach(fn=>fn())},
    }
  }
  function textOf(node){
    if(node==null||typeof node==='boolean')return ''
    if(typeof node==='string'||typeof node==='number')return String(node)
    if(Array.isArray(node))return node.map(textOf).join('')
    if(typeof node==='object'&&'props' in node)return textOf(node.props?.children)
    return ''
  }
  return {exports:module.exports,renderTree,textOf,win,doc,getRafCalls:()=>rafCalls}
}

function ssrFixture({invoke}={}){
  const module={exports:{}}
  const win=Object.assign(new EventTarget(),{
    __TAURI_INTERNALS__:{invoke},
    matchMedia:()=>({matches:true,addEventListener(){},removeEventListener(){}}),
    setTimeout,
    clearTimeout,
    setInterval:()=>1,
    clearInterval:()=>{},
    performance:{now:()=>1000},
  })
  const doc=Object.assign(new EventTarget(),{
    hidden:false,
    createElement:()=>({className:'',inert:false,appendChild(){},remove(){},querySelector:()=>null}),
    documentElement:{dataset:{},style:{setProperty(){}}},
  })
  runInNewContext(outputFiles[0].text,{
    module,
    window:win,
    document:doc,
    matchMedia:win.matchMedia,
    setTimeout,
    clearTimeout,
    setInterval:win.setInterval,
    clearInterval:win.clearInterval,
    performance:win.performance,
    CSS:{supports:()=>false},
    require:id=>{
      const mod=require(id)
      if(id==='react')return {...mod,useSyncExternalStore:(_,get)=>get()}
      // Static markup has no browser portal container. Render its children inline.
      if(id==='react-dom')return {...mod,createPortal:children=>children}
      return mod
    },
  })
  return module.exports
}

const dummyTheme={dark:true,theme:'obsidian',mode:'obsidian',systemDark:true,choose(){},toggle(){}}

test('P0-05: Dynamic Island 60->90 fps on single-holder USB independent display prompts first and emits zero close calls on cancel',async()=>{
  const calls=[]
  const surface={
    device:'pixel-8',virtual:true,route:'usb',profile:'balanced',codec:'h264',fps:60,
    display:2,epoch:1,takeover_seq:0,online:true,human:false,busy:false,owners:1,
    video:{codec:'h264',width:1080,height:2400,lag_ms:4,stream:'s1',generation:1,frame:10,dropped:0,subscribers:1,age_ms:8},
  }
  const status={
    approval_mode:'payments-only',
    panes:[{device:'pixel-8',virtual:true,pane:'p1'}],
    surfaces:[surface],
    handoffs:[],handoff_controls:[],pending:[],tasks:[],agents:[],
  }
  let openShouldFail=true
  const {exports,renderTree,textOf,getRafCalls}=mountStateful({
    invoke:async(_,{request})=>{
      if(request.op==='host')return {studio:true,demo:false,pinned:false}
      if(request.op==='status')return structuredClone(status)
      calls.push(request)
      if(request.op==='close'){
        status.panes=status.panes.filter(p=>p.pane!==request.pane)
        status.surfaces=status.surfaces.filter(s=>!(s.device==='pixel-8'&&s.virtual))
        return {closed:true}
      }
      if(request.op==='open'){
        if(openShouldFail)throw Error('scrcpy_handshake_failed')
        const pane={device:request.options.device,virtual:request.options.virtual,pane:'p2'}
        status.panes.push(pane)
        status.surfaces.push({...surface,...request.options,epoch:2,video:{...surface.video,stream:'s2'}})
        return pane
      }
      return {dispatched:true}
    },
  })
  const {start,paint,get,DynamicIsland}=exports
  await start()
  await flush()
  paint({width:1080,height:2400,x:0,y:0,stream:'s1',generation:1})
  assert.deepEqual(calls.map(r=>r.action),['aspect'])
  calls.length=0

  // Open the Dynamic Island popover.
  let view=renderTree(DynamicIsland,{theme:dummyTheme})
  const trigger=view.nodes.find(n=>n.type==='button'&&n.props?.className==='island-trigger')
  assert.ok(trigger)
  trigger.props.onClick()
  view=renderTree(DynamicIsland,{theme:dummyTheme})
  assert.ok(view.nodes.some(n=>n.props?.['data-testid']==='island-popover'))

  // Click 90 fps: MUST prompt before closing and emit ZERO close/open calls.
  const fps90=view.nodes.find(n=>n.type==='button'&&textOf(n)==='90 fps')
  assert.ok(fps90)
  fps90.props.onClick()
  view=renderTree(DynamicIsland,{theme:dummyTheme})
  const confirmBox=view.nodes.find(n=>n.props?.['data-testid']==='island-reconnect-confirm')
  assert.ok(confirmBox,'expected reconnect confirmation before closing single-holder virtual display')
  const confirmText=textOf(confirmBox)
  assert.match(confirmText,/pixel-8 · 独立屏/)
  assert.match(confirmText,/60 fps → .*90 fps/)
  assert.match(confirmText,/独立屏应用可能退出/)
  assert.deepEqual(calls,[])

  // Click 取消: dismisses confirmation and emits ZERO close calls.
  const cancelBtn=view.nodes.find(n=>n.type==='button'&&textOf(n)==='取消')
  assert.ok(cancelBtn)
  cancelBtn.props.onClick()
  view=renderTree(DynamicIsland,{theme:dummyTheme})
  assert.equal(view.nodes.find(n=>n.props?.['data-testid']==='island-reconnect-confirm'),undefined)
  assert.deepEqual(calls,[])

  // Re-open confirmation and verify untrusted click or changed epoch/owners/pane/stream cancels with zero close calls.
  view.nodes.find(n=>n.type==='button'&&textOf(n)==='90 fps').props.onClick()
  view=renderTree(DynamicIsland,{theme:dummyTheme})
  const confirmBtn=view.nodes.find(n=>n.type==='button'&&textOf(n)==='确认重连')
  assert.ok(confirmBtn)
  confirmBtn.props.onClick({isTrusted:false})
  assert.deepEqual(calls,[])

  // Stale epoch cancels confirmation without closing.
  get().snapshot.surfaces[0].epoch=9
  confirmBtn.props.onClick({isTrusted:true})
  await flush()
  assert.deepEqual(calls,[])
  get().snapshot.surfaces[0].epoch=1

  // Stale owners (multi-holder joined) cancels confirmation without closing.
  view=renderTree(DynamicIsland,{theme:dummyTheme})
  view.nodes.find(n=>n.type==='button'&&textOf(n)==='90 fps').props.onClick()
  view=renderTree(DynamicIsland,{theme:dummyTheme})
  const confirmBtn2=view.nodes.find(n=>n.type==='button'&&textOf(n)==='确认重连')
  get().snapshot.surfaces[0].owners=2
  confirmBtn2.props.onClick({isTrusted:true})
  await flush()
  assert.deepEqual(calls,[])
  get().snapshot.surfaces[0].owners=1

  // Now perform a genuine trusted confirmation where open(90) fails:
  // must close old pane, NOT pretend old display survived, and expose recovery with old 60 fps config.
  view=renderTree(DynamicIsland,{theme:dummyTheme})
  view.nodes.find(n=>n.type==='button'&&textOf(n)==='90 fps').props.onClick()
  view=renderTree(DynamicIsland,{theme:dummyTheme})
  const confirmBtn3=view.nodes.find(n=>n.type==='button'&&textOf(n)==='确认重连')
  confirmBtn3.props.onClick({isTrusted:true})
  await flush()
  await flush()

  assert.deepEqual(calls.map(c=>c.op),['close','open'])
  assert.equal(calls[0].pane,'p1')
  assert.equal(calls[1].options.fps,90)
  assert.equal(get().pane,undefined,'must not pretend closed virtual display survived')
  assert.equal(get().presented,false)
  assert.equal(get().reconnectRecovery?.previous.fps,60)
  assert.equal(get().reconnectRecovery?.destroyedVirtual,true)

  // Recovery card renders exact old config and restores old 60 fps config on click.
  view=renderTree(DynamicIsland,{theme:dummyTheme})
  const recoveryBox=view.nodes.find(n=>n.props?.['data-testid']==='island-reconnect-recovery')
  assert.ok(recoveryBox)
  assert.match(textOf(recoveryBox),/pixel-8 · 独立屏 重连失败/)
  assert.match(textOf(recoveryBox),/原独立屏已关闭/)
  assert.match(textOf(recoveryBox),/原配置：均衡 · H\.264 · 60 fps/)

  openShouldFail=false
  const restoreBtn=view.nodes.find(n=>n.type==='button'&&textOf(n)==='按原配置重连')
  assert.ok(restoreBtn)
  restoreBtn.props.onClick()
  await flush()
  await flush()
  assert.equal(calls.at(-1).op,'open')
  assert.equal(calls.at(-1).options.fps,60)
  assert.equal(get().reconnectRecovery,undefined)
  assert.equal(getRafCalls(),0)
})

for(const field of ['generation','display','owners','epoch','takeover_seq','pane','fps','unavailable']){
  test('P0-05: confirmation checks server state between polls before closing: '+field,async()=>{
    const target={device:'pixel-8',virtual:true}
    const surface={...target,route:'usb',profile:'balanced',codec:'h264',fps:60,display:2,
      epoch:1,takeover_seq:0,online:true,human:false,busy:false,owners:1,video:{stream:'s',generation:1}}
    const status={panes:[{...target,pane:'p1'}],surfaces:[surface],approval_mode:'payments-only',
      handoffs:[],handoff_controls:[],pending:[],tasks:[],agents:[]}
    const writes=[]
    let unavailable=false
    const {exports:{start,get,planReconnect,connect}}=mountStateful({invoke:async(_,{request})=>{
      if(request.op==='host')return {studio:true,demo:false,pinned:false}
      if(request.op==='status'){
        if(unavailable)throw Error('disconnected')
        return structuredClone(status)
      }
      writes.push(request.op)
    }})
    await start()
    await flush()
    const {plan}=planReconnect(get().snapshot,{...target,route:'usb',profile:'balanced',codec:'h264',fps:90})
    if(field==='unavailable')unavailable=true
    else if(field==='generation')surface.video.generation++
    else if(field==='pane')status.panes[0].pane='p2'
    else surface[field]++
    assert.equal(await connect(plan.options,plan),false)
    assert.deepEqual(writes,[])
  })
}

test('P0-05: unified reconnect guard covers main screen, multi-holder, child display, and rejects unconfirmed virtual destroy',async()=>{
  const calls=[]
  const status={
    approval_mode:'payments-only',
    panes:[
      {device:'pixel-8',virtual:false,pane:'p-main'},
      {device:'pixel-8',virtual:true,pane:'p-virt'},
    ],
    surfaces:[
      {device:'pixel-8',virtual:false,route:'usb',profile:'balanced',codec:'h264',fps:60,display:0,epoch:1,takeover_seq:0,online:true,human:false,busy:false,owners:1,video:{codec:'h264',width:1080,height:2400,lag_ms:4,stream:'sm',generation:1,frame:5,dropped:0,subscribers:1,age_ms:8}},
      {device:'pixel-8',virtual:true,route:'usb',profile:'balanced',codec:'h264',fps:60,display:2,epoch:3,takeover_seq:0,online:true,human:false,busy:false,owners:2,video:{codec:'h264',width:1080,height:2400,lag_ms:4,stream:'sv',generation:1,frame:5,dropped:0,subscribers:1,age_ms:8}},
    ],
    handoffs:[],handoff_controls:[],pending:[],tasks:[],agents:[],
  }
  const {exports}=mountStateful({
    invoke:async(_,{request})=>{
      if(request.op==='host')return {studio:true,demo:false,pinned:false}
      if(request.op==='status')return structuredClone(status)
      calls.push(request)
      return {closed:true}
    },
  })
  const {start,planReconnect,verifyReconnect,connect,get}=exports
  await start()
  await flush()

  // Main screen single holder -> confirm with destroysVirtual=false.
  const mainDecision=planReconnect(get().snapshot,{device:'pixel-8',virtual:false,route:'usb',profile:'detail',codec:'h264',fps:60})
  assert.equal(mainDecision.kind,'confirm')
  assert.equal(mainDecision.plan.destroysVirtual,false)
  assert.equal(verifyReconnect(get().snapshot,mainDecision.plan),true)
  assert.equal(await connect(mainDecision.plan.options),false)
  assert.equal(calls.length,0)

  // Multi-holder virtual display -> blocked with profile_in_use and zero close calls.
  const multiDecision=planReconnect(get().snapshot,{device:'pixel-8',virtual:true,route:'usb',profile:'balanced',codec:'h264',fps:90})
  assert.deepEqual({...multiDecision},{kind:'blocked',reason:'profile_in_use'})
  const okMulti=await connect({device:'pixel-8',virtual:true,route:'usb',profile:'balanced',codec:'h264',fps:90})
  assert.equal(okMulti,false)
  assert.deepEqual(calls,[])

  // Child window surface -> blocked with virtual_display_busy.
  get().snapshot.surfaces[1].owners=1
  get().snapshot.surfaces[1].child=true
  assert.deepEqual(
    {...planReconnect(get().snapshot,{device:'pixel-8',virtual:true,route:'usb',profile:'balanced',codec:'h264',fps:90})},
    {kind:'blocked',reason:'virtual_display_busy'},
  )

  // Unconfirmed programmatic connect() on single-holder virtual display refuses to destroy it.
  get().snapshot.surfaces[1].child=false
  const okUnconfirmed=await connect({device:'pixel-8',virtual:true,route:'usb',profile:'balanced',codec:'h264',fps:90})
  assert.equal(okUnconfirmed,false)
  assert.deepEqual(calls,[])
})

test('P0-02: Screen IME composition & pointer focus on device A survive device B pending approval without blur or reset',async()=>{
  const calls=[]
  const frameA={width:360,height:640,x:0,y:0,stream:'sA',generation:1}
  const status={
    approval_mode:'payments-only',
    panes:[{device:'phone-A',virtual:false,pane:'pA'}],
    surfaces:[
      {device:'phone-A',virtual:false,route:'usb',profile:'balanced',codec:'h264',fps:60,display:0,epoch:1,takeover_seq:0,online:true,human:false,busy:false,owners:1,video:frameA,capabilities:{touch:true}},
      {device:'phone-B',virtual:false,route:'usb',profile:'balanced',codec:'h264',fps:60,display:0,epoch:1,takeover_seq:0,online:true,human:false,busy:true,owners:1,video:{...frameA,stream:'sB'}},
    ],
    handoffs:[],handoff_controls:[],pending:[],tasks:[],agents:[],
  }
  const {exports,renderTree,doc,getRafCalls}=mountStateful({
    invoke:async(_,{request})=>{
      if(request.op==='host')return {studio:true,demo:false,pinned:false}
      if(request.op==='status')return structuredClone(status)
      // paint(frameA) supplies the live mirror. Do not start a real WebSocket
      // in this DOM fixture, whose transport error would revoke that frame.
      if(request.op==='video_ticket')return new Promise(()=>{})
      calls.push(request)
      return {dispatched:true}
    },
  })
  const {start,paint,refresh,Screen}=exports
  await start()
  await flush()
  paint(frameA)

  let blurs=0,focuses=0
  const imeEl={
    isConnected:true,
    readOnly:false,
    value:'',
    style:{},
    focus(){focuses++;doc.activeElement=imeEl},
    blur(){blurs++;if(doc.activeElement===imeEl)doc.activeElement=null},
    addEventListener(){},
    removeEventListener(){},
  }
  const canvasEl={
    getBoundingClientRect:()=>({left:0,top:0,width:360,height:640}),
    setPointerCapture(){},
  }

  let view=renderTree(Screen)
  const textarea=view.nodes.find(n=>n.type==='textarea')
  const canvas=view.nodes.find(n=>n.type==='canvas')
  textarea.props.ref.current=imeEl
  canvas.props.ref.current=canvasEl
  view.runLayouts()
  assert.equal(focuses,1)
  assert.equal(blurs,0)

  // Begin Chinese IME composition on Device A.
  textarea.props.onCompositionStart({isTrusted:true})
  textarea.props.onCompositionUpdate({isTrusted:true,data:'nihao'})
  view=renderTree(Screen)
  assert.ok(view.nodes.some(n=>n.props?.className==='preedit'&&n.props?.children==='nihao'))

  // Device B raises a pending approval while user is mid-composition on Device A.
  status.pending=[{device:'phone-B',virtual:false,id:'req-B',task:'tb',current:true,display:0,operation:'send',package:'com.b',reason:'send',expires_in:30}]
  refresh()
  await flush()

  // Re-render Screen: layout effect must NOT rerun, IME must NOT blur or clear composition.
  view=renderTree(Screen)
  view.runLayouts()
  assert.equal(blurs,0,'background device B approval must not blur Device A IME')
  assert.ok(view.nodes.some(n=>n.props?.className==='preedit'&&n.props?.children==='nihao'))

  // Commit Chinese IME text on Device A: must dispatch to phone-A!
  const textarea2=view.nodes.find(n=>n.type==='textarea')
  textarea2.props.onCompositionEnd({isTrusted:true,data:'你好',currentTarget:imeEl})
  await flush()
  assert.equal(calls.length,1)
  assert.equal(calls[0].device,'phone-A')
  assert.equal(calls[0].action,'text')
  assert.equal(calls[0].arguments.text,'你好')
  assert.equal(getRafCalls(),0)
})

test('P0-02: Dynamic Island, Sidebar, Inspector, and Compact Handset surface background B pending non-destructively',()=>{
  const {get,DynamicIsland,Sidebar,Inspector,Handset,deriveIsland}=ssrFixture()
  const reqB={device:'phone-B',virtual:false,id:'req-B',task:'tb',current:true,display:0,operation:'send',target:'确认发送',package:'com.b',reason:'send',expires_in:28}
  const frameA={codec:'h264',width:1080,height:2400,lag_ms:4,stream:'sA',generation:1,frame:10,dropped:0,subscribers:1,age_ms:8}
  const store=Object.assign(get(),{
    host:{demo:false,pinned:false,studio:true},
    visible:true,live:true,initialized:true,tutorial:false,
    devices:[
      {device:'phone-A',brand:'pixel',route:'usb',state:'device'},
      {device:'phone-B',brand:'xiaomi',route:'usb',state:'device'},
    ],
    disconnected:new Set(),
    target:{device:'phone-A',virtual:false},
    pane:{device:'phone-A',virtual:false,pane:'pA'},
    surface:{device:'phone-A',virtual:false,route:'usb',profile:'balanced',codec:'h264',fps:60,display:0,epoch:1,takeover_seq:0,online:true,human:false,busy:false,owners:1,video:frameA},
    reviewing:undefined,
    page:'overview',sheet:'',busy:false,moving:false,presented:true,ratio:9/16,notice:'',fault:'',hidden:false,keepPets:false,reduce:true,poweredOff:false,
    snapshot:{
      approval_mode:'payments-only',
      panes:[{device:'phone-A',virtual:false,pane:'pA'}],
      surfaces:[
        {device:'phone-A',virtual:false,route:'usb',profile:'balanced',codec:'h264',fps:60,display:0,epoch:1,takeover_seq:0,online:true,human:false,busy:false,owners:1,video:frameA},
        {device:'phone-B',virtual:false,route:'usb',profile:'balanced',codec:'h264',fps:60,display:0,epoch:1,takeover_seq:0,online:true,human:false,busy:true,owners:1,video:{...frameA,stream:'sB'}},
      ],
      handoffs:[],handoff_controls:[],pending:[reqB],tasks:[],
      agents:[{device:'phone-B',virtual:false,task:'tb',client:'codex',phase:'approval_pending',action:'send',steps:2}],
    },
  })

  // Dynamic Island stays on A (resting) and surfaces B's badge without changing F8 target.
  const model=deriveIsland(store,60)
  assert.equal(model.mode,'resting')
  assert.equal(model.device,'phone-A')
  assert.equal(model.backgroundPendingCount,1)
  assert.equal(model.backgroundPendingDevice,'phone-B')
  const islandHtml=renderToStaticMarkup(createElement(DynamicIsland,{theme:dummyTheme}))
  assert.match(islandHtml,/data-testid="island-bg-pending"/)
  assert.match(islandHtml,/phone-B 待批/)

  // Sidebar marks phone-B with non-destructive pending badge while keeping phone-A pressed.
  const layout={rail:false,peek:false,overlay:false,inspector:340,limit:400,toggle(){},show(){},save(){}}
  const sidebarHtml=renderToStaticMarkup(createElement(Sidebar,{layout}))
  assert.match(sidebarHtml,/data-testid="sidebar-pending-phone-B"/)
  assert.match(sidebarHtml,/待审批/)

  // Inspector surfaces background pending switch button and keeps F8 label pinned to phone-A.
  const inspectorHtml=renderToStaticMarkup(createElement(Inspector,{layout}))
  assert.match(inspectorHtml,/data-testid="inspector-bg-pending"/)
  assert.match(inspectorHtml,/随时接管 phone-A/)

  // Compact Handset renders non-modal indicator without opening approval <dialog>.
  store.host={demo:false,pinned:false,studio:false}
  const compactHtml=renderToStaticMarkup(createElement(Handset))
  assert.doesNotMatch(compactHtml,/capsule-dialog/)
  assert.doesNotMatch(compactHtml,/approval-dialog/)
})
