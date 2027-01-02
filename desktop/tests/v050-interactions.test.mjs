// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {createRequire} from 'node:module'
import test from 'node:test'
import {fileURLToPath} from 'node:url'
import {runInNewContext} from 'node:vm'
import {build} from 'esbuild'
import {createElement} from 'react'
import {renderToStaticMarkup} from 'react-dom/server'

const srcDir=fileURLToPath(new URL('../src',import.meta.url))
const {outputFiles}=await build({
  stdin:{
    contents:[
      "export * from './optics'",
      "export {Approval,Review} from './Review'",
      "export {Sidebar,Titlebar} from './Studio'",
      "export {cycleDesktopFocus} from './Handset'",
      "export {ActivityHeatmap,tooltipPlacement} from './ActivityHeatmap'",
      "export {Dock,Pet,StudioPetPerch,computePetProximity,members} from './Pets'",
      "export {Drawer} from './Drawer'",
      "export {ThemeContext} from './workspace'",
      "export {get} from './desk'",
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

function fixture({onElement,reduced=false}={}){
  const module={exports:{}}
  let rafCalls=0
  const timers=[]
  const win=Object.assign(new EventTarget(),{
    matchMedia:()=>({matches:reduced,addEventListener(){},removeEventListener(){}}),
    requestAnimationFrame:()=>{rafCalls++;return rafCalls},
    setTimeout:(fn,ms)=>{const id=timers.length+1;timers.push({id,fn,ms,cleared:false});return id},
    clearTimeout:id=>{const item=timers.find(t=>t.id===id);if(item)item.cleared=true},
    setInterval:()=>1,
    clearInterval:()=>{},
    performance:{now:()=>1000},
  })
  const doc=Object.assign(new EventTarget(),{
    hidden:false,
    documentElement:{dataset:{},style:{setProperty(){}}},
  })
  runInNewContext(outputFiles[0].text,{
    module,
    window:win,
    document:doc,
    matchMedia:win.matchMedia,
    ...Object.fromEntries(['requestAnimationFrame','setTimeout','clearTimeout','setInterval','clearInterval','performance']
      .map(name=>[name,win[name]])),
    CSS:{supports:()=>false},
    require:id=>{
      const mod=require(id)
      if(id==='react')return {...mod,useSyncExternalStore:(_,get)=>get()}
      if(id==='react/jsx-runtime'&&onElement){
        const wrap=jsx=>(type,props,key)=>{
          onElement(type,props)
          return jsx(type,props,key)
        }
        return {...mod,jsx:wrap(mod.jsx),jsxs:wrap(mod.jsxs)}
      }
      return mod
    },
  })
  return {exports:module.exports,getRafCalls:()=>rafCalls,timers}
}

function mockElement(rect={left:100,top:50,width:200,height:100}){
  const props=new Map()
  const dataset={}
  return {
    props,
    dataset,
    disabled:false,
    offsetWidth:rect.width,
    getBoundingClientRect:()=>rect,
    style:{
      setProperty:(k,v)=>props.set(k,v),
      getPropertyValue:(k)=>props.get(k)||'',
    },
  }
}

function baseState(overrides={}){
  return {
    host:{demo:false,pinned:false,studio:true},
    visible:true,
    live:true,
    initialized:true,
    tutorial:false,
    devices:[{device:'pixel-9',brand:'pixel',route:'usb',state:'device'}],
    disconnected:new Set(),
    target:{device:'pixel-9',virtual:false},
    snapshot:{
      approval_mode:'strict',
      panes:[{device:'pixel-9',virtual:false,pane:'p1'}],
      surfaces:[{
        device:'pixel-9',virtual:false,route:'usb',profile:'balanced',codec:'h264',fps:60,
        display:0,epoch:1,online:true,human:false,busy:true,owners:1,
        video:{codec:'h264',width:1080,height:2400,lag_ms:4,stream:'s1',generation:1,frame:10,dropped:0,subscribers:1,age_ms:8},
      }],
      handoffs:[],
      pending:[],
      tasks:[],
      agents:[],
    },
    surface:{
      device:'pixel-9',virtual:false,route:'usb',profile:'balanced',codec:'h264',fps:60,
      display:0,epoch:1,online:true,human:false,busy:true,owners:1,
      video:{codec:'h264',width:1080,height:2400,lag_ms:4,stream:'s1',generation:1,frame:10,dropped:0,subscribers:1,age_ms:8},
    },
    pane:{device:'pixel-9',virtual:false,pane:'p1'},
    reviewing:undefined,
    page:'overview',
    sheet:'',
    busy:false,
    moving:false,
    presented:true,
    ratio:9/16,
    notice:'',
    fault:'',
    hidden:false,
    keepPets:true,
    reduce:false,
    poweredOff:false,
    ...overrides,
  }
}

test('pointer-tracking optics compute coordinates, update CSS vars with 0 rAF, and settle press ripples cleanly',()=>{
  const {exports,getRafCalls,timers}=fixture()
  const {computePointerOptics,applyPointerOptics,clearPointerOptics,triggerPressRipple,
    usePointerPrism,PRISM_SURFACE_SELECTOR,RIPPLE_SURFACE_SELECTOR}=exports

  const center=computePointerOptics({left:10,top:20,width:200,height:100},110,70)
  assert.equal(center.x,100)
  assert.equal(center.y,50)
  assert.equal(center.rx,0)
  assert.equal(center.ry,0)

  const rightEdge=computePointerOptics({left:10,top:20,width:200,height:100},210,70)
  assert.equal(rightEdge.rx,1)
  assert.equal(rightEdge.ry,0)
  assert.equal(Math.round(rightEdge.angle),90)

  const el=mockElement({left:40,top:80,width:200,height:100})
  applyPointerOptics(el,190,105)
  assert.equal(el.props.get('--mx'),'150.0px')
  assert.equal(el.props.get('--my'),'25.0px')
  assert.equal(el.props.get('--glow-alpha'),'1')
  assert.match(el.props.get('--prism-angle'),/deg$/)

  clearPointerOptics(el)
  assert.equal(el.props.get('--glow-alpha'),'0')

  triggerPressRipple(el,90,110,false)
  assert.equal(el.props.get('--ripple-x'),'50.0px')
  assert.equal(el.props.get('--ripple-y'),'30.0px')
  assert.equal(el.dataset.ripple,'1')
  assert.equal(timers.length,1)
  timers[0].fn()
  assert.equal(el.dataset.ripple,undefined)

  // Reduced motion skips click ripple cleanly.
  triggerPressRipple(el,90,110,true)
  assert.equal(el.dataset.ripple,undefined)

  // Exercise the React hook directly in a lightweight probe component.
  let capturedHandlers
  function Probe(){
    capturedHandlers=usePointerPrism({ripple:true})
    return createElement('div',capturedHandlers,'probe')
  }
  const html=renderToStaticMarkup(createElement(Probe))
  assert.match(html,/data-prism-managed="1"/)
  capturedHandlers.onPointerMove({currentTarget:el,clientX:140,clientY:130})
  assert.equal(el.props.get('--mx'),'100.0px')
  assert.equal(el.props.get('--glow-alpha'),'1')
  capturedHandlers.onPointerDown({currentTarget:el,clientX:120,clientY:100,button:0,isPrimary:true})
  assert.equal(el.dataset.ripple,'1')
  capturedHandlers.onPointerLeave({currentTarget:el})
  assert.equal(el.props.get('--glow-alpha'),'0')

  // Verify zero requestAnimationFrame calls across all optical interactions.
  assert.equal(getRafCalls(),0)

  // Verify selector coverage for all key interactive glass surfaces.
  for(const sel of ['.island-shell','.island-popover','.theme-card','.heatmap-card','.heatmap-stat',
    '.sidebar nav button','.device','.lane','.recent','.safety-card','.safety-key','.primary','.soft',
    '.choices','.capsule','.pet-dock','.approval-card']){
    assert.ok(PRISM_SURFACE_SELECTOR.includes(sel),'missing prism surface selector: '+sel)
  }
  for(const sel of ['.primary','.soft','.theme-card','.choices button','.sidebar nav button','.device']){
    assert.ok(RIPPLE_SURFACE_SELECTOR.includes(sel),'missing ripple selector: '+sel)
  }
})

test('frosted-glass Dynamic Island approval popup renders complete action states and defines 4-theme tokens',()=>{
  const {exports}=fixture()
  const {Approval,Review,get}=exports

  const req={
    id:'req-42',task:'task-abcdef12',device:'pixel-9',virtual:false,current:true,display:0,
    operation:'tap',target:'发送消息',package:'com.chat.app',reason:'send',expires_in:28,
  }
  const store=Object.assign(get(),baseState({reviewing:req}))
  store.snapshot.pending=[req,{...req,id:'req-43'}]
  store.snapshot.agents=[{task:req.task,client:'codex',phase:'approval_pending',action:'tap',steps:6,device:'pixel-9',virtual:false}]

  const studioHtml=renderToStaticMarkup(createElement(Approval,{request:req}))
  assert.match(studioHtml,/data-testid="approval-dialog"/)
  assert.match(studioHtml,/data-testid="approval-island"/)
  assert.match(studioHtml,/approval-card frost prism-surface/)
  assert.match(studioHtml,/class="prism-rim" data-tone="warn"/)
  assert.match(studioHtml,/approval-island-bar/)
  assert.match(studioHtml,/approval-countdown/)
  assert.match(studioHtml,/dragon pose-approval_pending/)
  assert.match(studioHtml,/Codex 请求发送内容/)
  assert.match(studioHtml,/com\.chat\.app/)
  assert.match(studioHtml,/发送消息/)
  assert.match(studioHtml,/aria-label="接管"/)
  assert.match(studioHtml,/<kbd class="review-kbd" aria-hidden="true">F8<\/kbd>/)
  assert.match(studioHtml,/data-testid="approval-f8-escape"/)
  assert.match(studioHtml,/另有 1 项待确认/)
  assert.match(studioHtml,/复核并允许/)
  assert.match(studioHtml,/拒绝/)

  // Mismatched / stale request blocks approval while keeping deny & F8 takeover available.
  const staleReq={...req,current:false}
  const staleHtml=renderToStaticMarkup(createElement(Review,{request:staleReq,peeking:false,peek(){}}))
  assert.match(staleHtml,/审批目标已变化，已阻止放行/)
  assert.match(staleHtml,/class="primary prism-ripple" disabled=""/)

  // Child display request shows "前往独立窗口" CTA.
  store.snapshot.surfaces=[{...store.surface,display:5,virtual:true,child:true}]
  const childReq={...req,virtual:true,display:5,current:true}
  const childHtml=renderToStaticMarkup(createElement(Review,{request:childReq,peeking:false,peek(){}}))
  assert.match(childHtml,/前往独立窗口/)

  // Verify 4-theme CSS tokens cover frosted approval glass, prism sheen, and backdrop across all 4 themes.
  const baseCss=readFileSync(new URL('../src/base.css',import.meta.url),'utf8')
  const phoneCss=readFileSync(new URL('../src/phone.css',import.meta.url),'utf8')
  for(const theme of ['crystal','parchment','obsidian','clay']){
    const idx=baseCss.indexOf('data-theme='+theme)
    assert.ok(idx>=0,'missing theme block: '+theme)
    const slice=baseCss.slice(idx,idx+3200)
    for(const token of ['--approval-bg:','--approval-filter:blur(','--approval-backdrop:','--approval-well:','--prism-sheen-core:','--prism-sheen-mid:','--rim-a:','--rim-spark:']){
      assert.ok(slice.includes(token),'missing '+token+' in theme '+theme)
    }
  }
  assert.match(phoneCss,/\.approval-card\{[\s\S]*backdrop-filter:(?:blur\(|var\(--approval-filter\))/)
  assert.match(phoneCss,/\.capsule-dialog \.capsule\{[\s\S]*backdrop-filter:(?:blur\(|var\(--approval-filter\))/)
  assert.doesNotMatch(phoneCss,/\.capsule-dialog \.capsule,\.capsule\[data-state=protection\]\{background-color:var\(--surface\)\}/)
})

test('session activity card keeps stage free of 30-day grid and renders frosted hover tooltip on audit view',()=>{
  const {exports}=fixture()
  const {ActivityHeatmap,tooltipPlacement}=exports

  assert.equal(tooltipPlacement(0,10).align,'left')
  assert.equal(tooltipPlacement(5,10).align,'center')
  assert.equal(tooltipPlacement(9,10).align,'right')
  assert.equal(tooltipPlacement(0,30).align,'left')
  assert.equal(tooltipPlacement(14,30).align,'center')
  assert.equal(tooltipPlacement(29,30).align,'right')

  const today=new Date()
  const key=[today.getFullYear(),String(today.getMonth()+1).padStart(2,'0'),String(today.getDate()).padStart(2,'0')].join('-')
  const tasks=[
    {task:'t1',steps:9,storage_failed:false,device:'pixel-9',time:today.toISOString(),client:'codex',phase:'done'},
    {task:'t2',steps:5,storage_failed:false,device:'pixel-9',time:today.toISOString(),client:'muse',phase:'done'},
  ]

  // CUT-01: stage variant renders honest session counts with zero 30-day grid or tooltip.
  const idleHtml=renderToStaticMarkup(createElement(ActivityHeatmap,{tasks,variant:'stage'}))
  assert.doesNotMatch(idleHtml,/data-testid="heatmap-tooltip"/)
  assert.doesNotMatch(idleHtml,/30\s*天|完成率/)
  assert.match(idleHtml,/本次服务任务/)
  assert.match(idleHtml,/heatmap-card frost prism-surface/)
  assert.equal((idleHtml.match(/heatmap-stat prism-surface/g)||[]).length,4)
  assert.equal((idleHtml.match(/class="heat-cell/g)||[]).length,0)

  // Audit variant renders the session date distribution grid and frosted hover tooltip.
  const hoveredHtml=renderToStaticMarkup(createElement(ActivityHeatmap,{tasks,variant:'audit',initialHoverKey:key}))
  assert.match(hoveredHtml,/data-testid="heatmap-tooltip"/)
  assert.match(hoveredHtml,/heat-tooltip-inner frost/)
  assert.ok(hoveredHtml.includes(key))
  assert.match(hoveredHtml,/2 次任务 · 14 步/)
  assert.match(hoveredHtml,/Codex \/ Muse/)
})

test('cursor-aware 6-pet dock computes smooth proximity lean/lift, renders flourish for all 6 pets, and hops without rAF',()=>{
  const clicked=[]
  const {exports,getRafCalls}=fixture({
    onElement:(type,props)=>{
      if(type==='button'&&props?.['data-client'])clicked.push(props)
    },
  })
  const {StudioPetPerch,Dock,computePetProximity,members,get}=exports

  assert.deepEqual([...members],['codex','claude','dsh','agy','cursor','muse'])
  const centers=members.map((_,i)=>({x:100+i*42,y:60}))
  const weights=computePetProximity(centers,142,60,136)
  // Direct hit on pet index 1 (x=142) peaks near=1, negative lift, scale>1, zero lean.
  assert.equal(weights[1].near,1)
  assert.ok(weights[1].lift<-5)
  assert.ok(weights[1].scale>1.12)
  assert.equal(weights[1].lean,0)
  // Left neighbor leans right (+), right neighbor leans left (-).
  assert.ok(weights[0].near>0&&weights[0].lean>0)
  assert.ok(weights[2].near>0&&weights[2].lean<0)
  // Distant pet outside radius rests at 0.
  assert.equal(weights[5].near,0)
  assert.equal(weights[5].lift,0)
  assert.equal(weights[5].scale,1)

  const store=Object.assign(get(),baseState())
  store.snapshot.agents=[]
  store.snapshot.surfaces=[]
  const studioHtml=renderToStaticMarkup(createElement(StudioPetPerch))
  assert.equal((studioHtml.match(/class="pet-flourish"/g)||[]).length,6)
  assert.equal((studioHtml.match(/class="pet-bubble frost"/g)||[]).length,6)
  assert.equal((studioHtml.match(/class="pet-bubble-dot"/g)||[]).length,6)

  // Compact dock renders all 6 interactive pets inside a prism-surface dock.
  store.host={demo:false,pinned:false,studio:false}
  const compactHtml=renderToStaticMarkup(createElement(Dock))
  assert.match(compactHtml,/pet-dock prism-surface/)
  for(const client of members){
    assert.ok(compactHtml.includes('data-client="'+client+'"'))
  }
  assert.equal((compactHtml.match(/class="pet-flourish"/g)||[]).length,6)

  // Clicking any pet handler runs cleanly with 0 rAF.
  assert.ok(clicked.length>=6)
  clicked[0].onClick()
  assert.equal(getRafCalls(),0)
})

test('embedded idle phone-frame connect drawer renders compact controls and tight typography rules',()=>{
  const {exports}=fixture()
  const {Drawer,ThemeContext,get}=exports

  const store=Object.assign(get(),baseState({sheet:'connect',pane:undefined,presented:false}))
  store.snapshot.panes=[]
  const theme={dark:true,theme:'obsidian',mode:'obsidian',systemDark:true,choose(){},toggle(){}}
  const html=renderToStaticMarkup(
    createElement(ThemeContext.Provider,{value:theme},createElement(Drawer))
  )
  assert.match(html,/data-testid="phone-drawer"/)
  assert.match(html,/data-sheet="connect"/)
  assert.match(html,/width="20" height="20"/)
  assert.match(html,/连接设备/)
  for(const label of ['自动','USB','无线调试','双向 TLS','均衡','流畅','省流','清晰']){
    assert.ok(html.includes(label),'missing connect drawer label: '+label)
  }

  const phoneCss=readFileSync(new URL('../src/phone.css',import.meta.url),'utf8')
  const studioCss=readFileSync(new URL('../src/studio.css',import.meta.url),'utf8')
  assert.match(phoneCss,/\.drawer-content\{[^}]*font-size:11\.5px;line-height:1\.45/)
  assert.match(phoneCss,/\.drawer-content \.choices button\{[^}]*font-size:11px/)
  assert.match(phoneCss,/@container drawer \(max-width:256px\)/)
  assert.match(studioCss,/\.studio \.stage\[data-idle=true\] \.drawer-content\{[^}]*font-size:11px;line-height:1\.4/)
})

test('P1-04, P2-02, ZERO-01: side-by-side approval cues, F6/Esc/IME focus controls, and responsive quickstart card',()=>{
  const {exports}=fixture()
  const {Approval,Review,Sidebar,Titlebar,get}=exports

  // P1-04: explicit "未提供任务意图" when absent, trusted intent + source when present, safe text-mode cue, lockable preview.
  const noIntentReq={
    id:'req-p104-a',task:'task-12345678',device:'pixel-9',virtual:false,current:true,display:0,
    operation:'text',detail:'插入文字 · 6 字符（内容不展示）',package:'com.chat.app',reason:'overwrite',expires_in:28,
  }
  const store=Object.assign(get(),baseState({reviewing:noIntentReq}))
  store.snapshot.pending=[noIntentReq]
  store.snapshot.agents=[{task:noIntentReq.task,client:'codex',phase:'approval_pending',action:'text',steps:3,device:'pixel-9',virtual:false}]
  const noIntentHtml=renderToStaticMarkup(createElement(Approval,{request:noIntentReq}))
  assert.match(noIntentHtml,/data-testid="review-intent"/)
  assert.match(noIntentHtml,/未提供任务意图/)
  assert.match(noIntentHtml,/输入文字/)
  assert.match(noIntentHtml,/插入文字 · 6 字符（内容不展示）/)
  assert.doesNotMatch(noIntentHtml,/批量允许|全部允许/)

  const intentReq={
    ...noIntentReq,id:'req-p104-b',operation:'swipe',target:'180,500',
    detail:'向上滑动 · (180,500) → (180,200) · 300 ms',intent:'下滑查看日程列表',intent_source:'playbook',reason:'unverified_swipe',
  }
  store.reviewing=intentReq
  store.snapshot.pending=[intentReq]
  const intentHtml=renderToStaticMarkup(createElement(Review,{request:intentReq,peeking:false,peek(){},preview:false,setPreview(){}}))
  assert.match(intentHtml,/本机剧本/)
  assert.match(intentHtml,/下滑查看日程列表/)
  assert.match(intentHtml,/向上滑动 · \(180,500\) → \(180,200\)/)
  assert.doesNotMatch(intentHtml,/未提供任务意图/)

  const previewHtml=renderToStaticMarkup(createElement(Review,{request:intentReq,peeking:false,peek(){},preview:true,setPreview(){}}))
  assert.match(previewHtml,/data-testid="review-preview-bar"/)
  assert.match(previewHtml,/画面预览已锁定/)
  assert.match(previewHtml,/返回审批/)

  // P2-02: Titlebar menu button exposes aria-expanded/aria-controls="studio-sidebar".
  const layout={rail:true,overlay:true,peek:true,side:0,inspector:340,limit:400,toggle(){},show(){},save(){}}
  const theme={dark:true,theme:'obsidian',mode:'obsidian',systemDark:true,choose(){},toggle(){}}
  const barHtml=renderToStaticMarkup(createElement(Titlebar,{layout,theme}))
  assert.match(barHtml,/aria-expanded="true"/)
  assert.match(barHtml,/aria-controls="studio-sidebar"/)
  const sideHtml=renderToStaticMarkup(createElement(Sidebar,{layout}))
  assert.match(sideHtml,/id="studio-sidebar"/)

  // P2-02: Screen renders "键盘正发往手机" cue class & Handset exports cycleDesktopFocus.
  assert.equal(typeof exports.cycleDesktopFocus,'function')
  const screenSrc=readFileSync(new URL('../src/Screen.tsx',import.meta.url),'utf8')
  assert.match(screenSrc,/键盘正发往手机/)
  assert.match(screenSrc,/data-testid="ime-active-cue"/)

  // CSS contracts for P1-04 (side-by-side wide/medium, lockable narrow), P2-02 (.ime-cue), ZERO-01 (container query).
  const phoneCss=readFileSync(new URL('../src/phone.css',import.meta.url),'utf8')
  const studioCss=readFileSync(new URL('../src/studio.css',import.meta.url),'utf8')
  assert.match(phoneCss,/\.studio \.approval\{[^}]*inset:66px 12px auto auto/)
  assert.match(phoneCss,/@media\(max-width:820px\)\{[\s\S]*\.studio \.approval\.is-preview/)
  assert.match(phoneCss,/\.ime-cue\{/)
  assert.match(studioCss,/\.stage-idle-card\{[^}]*container:idle-card \/ inline-size/)
  assert.match(studioCss,/@container idle-card \(max-width:318px\)\{[\s\S]*\.quickstart-actions\{grid-template-columns:repeat\(2,minmax\(0,1fr\)\)/)
})
