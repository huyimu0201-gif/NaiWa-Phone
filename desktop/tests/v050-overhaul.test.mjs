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

const {outputFiles}=await build({
  stdin:{
    contents:[
      "export * from './workspace'",
      "export {deriveIsland,DynamicIsland} from './DynamicIsland'",
      "export {ResumeUnit} from './Drawer'",
      "export {AgentBar} from './Handset'",
      "export {ThemeGrid,ThemePopoverButton} from './ThemePicker'",
      "export {buildActivitySummary,ActivityHeatmap} from './ActivityHeatmap'",
      "export {StageIdleHeatmap,WorkspaceHeader} from './Studio'",
      "export {StudioPetPerch} from './Pets'",
      "export {diffDigits,RollingNumber} from './NumberRoll'",
      "export {get,decide,emergencyDevice} from './desk'",
    ].join('\n'),
    resolveDir:fileURLToPath(new URL('../src',import.meta.url)),
  },
  bundle:true,
  packages:'external',
  platform:'node',
  format:'cjs',
  jsx:'automatic',
  write:false,
})

const require=createRequire(import.meta.url)

function fixture({invoke,onButton}={}){
  const module={exports:{}}
  const win=Object.assign(new EventTarget(),{
    __TAURI_INTERNALS__:{invoke},
    matchMedia:()=>({matches:true,addEventListener(){},removeEventListener(){}}),
    setTimeout,
    clearTimeout,
    setInterval,
    clearInterval,
  })
  const doc=Object.assign(new EventTarget(),{
    hidden:false,
    documentElement:{dataset:{},style:{setProperty(){}}},
  })
  runInNewContext(outputFiles[0].text,{
    module,
    clearTimeout,
    window:win,
    document:doc,
    matchMedia:win.matchMedia,
    CSS:{supports:()=>false},
    require:id=>{
      const mod=require(id)
      if(id==='react')return {...mod,useSyncExternalStore:(_,get)=>get()}
      if(id==='react/jsx-runtime'&&onButton){
        const capture=jsx=>(type,props,key)=>{
          if(type==='button')onButton(props,key)
          return jsx(type,props,key)
        }
        return {...mod,jsx:capture(mod.jsx),jsxs:capture(mod.jsxs)}
      }
      return mod
    },
  })
  return module.exports
}

const render=(type,props)=>renderToStaticMarkup(createElement(type,props))

test('resume buttons remount on another F8 or a device change, including detached holds',()=>{
  const keys=new Map()
  const {get,AgentBar,ResumeUnit,DynamicIsland}=fixture({onButton:(p,k)=>keys.set(p.className,k)})
  const d=Object.assign(get(),baseState())
  d.surface=d.snapshot.surfaces[0]
  function buttons(device,seq){
    keys.clear()
    Object.assign(d.surface,{device,human:true,takeover_seq:seq})
    d.target.device=device
    d.snapshot.handoffs=[device]
    render(AgentBar)
    render(ResumeUnit,{device})
    render(DynamicIsland,{theme:{dark:true,theme:'obsidian'}})
    for(const name of ['bar-action','soft wide resume-unit','island-cta is-resume']){
      assert.equal(keys.get(name),device+'/'+seq,name)
    }
  }
  buttons('pixel-8',1)
  buttons('pixel-8',2)
  buttons('pixel-9',2)
  d.snapshot.surfaces=[]
  for(const takeover_seq of [3,4]){
    d.snapshot.handoff_controls=[{device:'pixel-9',takeover_seq}]
    render(ResumeUnit,{device:'pixel-9'})
    assert.equal(keys.get('soft wide resume-unit'),'pixel-9/'+takeover_seq)
  }
})

function baseState(overrides={}){
  return {
    host:{demo:false,pinned:false,studio:true},
    visible:true,
    live:true,
    initialized:true,
    tutorial:false,
    devices:[{device:'pixel-8',brand:'pixel',route:'usb',state:'device'}],
    disconnected:new Set(),
    target:{device:'pixel-8',virtual:false},
    snapshot:{
      approval_mode:'payments-only',
      panes:[{device:'pixel-8',virtual:false,pane:'p1'}],
      surfaces:[{
        device:'pixel-8',virtual:false,route:'usb',profile:'balanced',codec:'h264',fps:60,
        display:0,epoch:1,online:true,human:false,busy:false,owners:1,
        video:{codec:'h264',width:1080,height:2400,lag_ms:4,stream:'s1',generation:1,frame:10,dropped:0,subscribers:1,age_ms:8},
      }],
      handoffs:[],
      pending:[],
      tasks:[],
      agents:[],
    },
    surface:{
      device:'pixel-8',virtual:false,route:'usb',profile:'balanced',codec:'h264',fps:60,
      display:0,epoch:1,online:true,human:false,busy:false,owners:1,
      video:{codec:'h264',width:1080,height:2400,lag_ms:4,stream:'s1',generation:1,frame:10,dropped:0,subscribers:1,age_ms:8},
    },
    pane:{device:'pixel-8',virtual:false,pane:'p1'},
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
    keepPets:false,
    reduce:false,
    poweredOff:false,
    ...overrides,
  }
}

test('4-theme NaiWa family catalog, legacy migration, and ThemeGrid rendering',()=>{
  const {THEMES,appearance,resolveTheme,darkTheme,ThemeGrid}=fixture()
  assert.deepEqual(Array.from(THEMES,t=>t.id),['obsidian','clay','crystal','parchment'])
  assert.equal(appearance('graphite'),'obsidian')
  assert.equal(appearance('light'),'crystal')
  assert.equal(appearance('warm'),'clay')
  assert.equal(appearance('alabaster'),'parchment')
  assert.equal(appearance('obsidian'),'obsidian')
  assert.equal(appearance('clay'),'clay')
  assert.equal(appearance('crystal'),'crystal')
  assert.equal(appearance('parchment'),'parchment')
  assert.equal(appearance('system'),'system')
  assert.equal(resolveTheme('system',true),'obsidian')
  assert.equal(resolveTheme('system',false),'crystal')
  assert.equal(darkTheme('clay',false),true)
  assert.equal(darkTheme('parchment',true),false)

  const html=render(ThemeGrid,{
    theme:{dark:true,theme:'obsidian',mode:'obsidian',systemDark:true,choose(){},toggle(){}},
  })
  for(const id of ['obsidian','clay','crystal','parchment']){
    assert.ok(html.includes('data-theme-choice="'+id+'"'))
  }
  assert.match(html,/跟随系统/)
  // Roving tabindex: exactly one radio tab stop.
  assert.equal((html.match(/tabindex="0"/gi)||[]).length,1)
  assert.equal((html.match(/tabindex="-1"/gi)||[]).length,3)
})

test('Dynamic Island transitions cleanly across resting, working, handoff, and approval states',()=>{
  const {deriveIsland,DynamicIsland,get}=fixture()
  const resting=deriveIsland(baseState(),60)
  assert.equal(resting.mode,'resting')
  assert.equal(resting.expanded,false)
  assert.equal(resting.canTakeover,false)
  assert.equal(resting.canResume,false)
  assert.match(resting.subtitle,/USB · 60 fps/)

  const workingState=baseState()
  workingState.surface.busy=true
  workingState.snapshot.agents=[{
    task:'t-work',client:'codex',phase:'working',action:'tap',steps:5,device:'pixel-8',virtual:false,
  }]
  const working=deriveIsland(workingState,60)
  assert.equal(working.mode,'working')
  assert.equal(working.expanded,true)
  assert.equal(working.client,'codex')
  assert.equal(working.canTakeover,true)
  assert.equal(working.canResume,false)
  assert.equal(working.total,undefined)
  assert.equal(working.progress,0)
  assert.match(working.title,/Codex/)
  assert.match(working.subtitle,/第 5 步/)

  // CUT-02: only display ratio when the agent record reports a real positive total.
  const knownTotalState=baseState()
  knownTotalState.surface.busy=true
  knownTotalState.snapshot.agents=[{
    task:'t-book',client:'codex',phase:'working',action:'tap',steps:3,total_steps:6,device:'pixel-8',virtual:false,
  }]
  const known=deriveIsland(knownTotalState,60)
  assert.equal(known.total,6)
  assert.equal(known.progress,0.5)

  const handoffState=baseState()
  handoffState.surface.human=true
  handoffState.surface.busy=true
  handoffState.snapshot.handoffs=['pixel-8']
  handoffState.snapshot.agents=[{
    task:'t-hand',client:'claude',phase:'handoff',action:'pause',steps:3,device:'pixel-8',virtual:false,
  }]
  const handoff=deriveIsland(handoffState)
  assert.equal(handoff.mode,'handoff')
  assert.equal(handoff.expanded,true)
  assert.equal(handoff.canTakeover,false)
  assert.equal(handoff.canResume,true)
  assert.match(handoff.title,/F8 已接管/)

  const approvalState=baseState()
  approvalState.reviewing={
    id:'req-1',task:'t-app',device:'pixel-8',virtual:false,current:true,display:0,
    operation:'send',package:'com.chat',reason:'send',expires_in:25,
  }
  approvalState.snapshot.pending=[approvalState.reviewing]
  approvalState.snapshot.agents=[{
    task:'t-app',client:'agy',phase:'approval_pending',action:'send',steps:7,device:'pixel-8',virtual:false,
  }]
  const approval=deriveIsland(approvalState)
  assert.equal(approval.mode,'approval')
  assert.equal(approval.expanded,true)
  assert.equal(approval.pendingCount,1)
  assert.equal(approval.client,'agy')
  assert.equal(approval.canTakeover,true)

  // Verify live SSR output for working state includes F8 takeover control and Prism rim.
  const store=get()
  store.host={demo:false,pinned:false,studio:true}
  store.live=true
  store.presented=true
  store.surface=workingState.surface
  store.snapshot=workingState.snapshot
  const html=render(DynamicIsland,{
    theme:{dark:true,theme:'obsidian',mode:'obsidian',systemDark:true,choose(){},toggle(){}},
  })
  assert.match(html,/data-testid="dynamic-island"/)
  assert.match(html,/data-state="working"/)
  assert.match(html,/class="prism-rim"/)
  assert.match(html,/<kbd>F8<\/kbd>/)
})

test('island actions follow the exact physical F8 target across devices and stale activity',()=>{
  const {deriveIsland,emergencyDevice}=fixture()
  const d=baseState()
  const other={...d.surface,device:'second',busy:true,human:true}
  d.snapshot.surfaces=[d.surface,other]
  d.snapshot.handoffs=[other.device]
  d.snapshot.agents=[
    {device:other.device,task:'b',phase:'handoff',client:'claude',steps:9},
    {device:d.surface.device,task:'a',phase:'denied',client:'codex',steps:3},
  ]
  assert.equal(deriveIsland(d).mode,'resting')
  d.surface.busy=true
  d.snapshot.agents[1].phase='working'
  const active=deriveIsland(d)
  assert.equal(active.device,d.surface.device)
  assert.equal(active.mode,'working')
  assert.equal(active.client,'codex')
  assert.equal(active.activeCount,1)
  assert.equal(active.canResume,false)
  d.surface=undefined
  assert.equal(deriveIsland(d).device,d.target.device)
  d.target=undefined
  assert.equal(emergencyDevice(d),undefined)
  assert.equal(deriveIsland(d).mode,'resting')
  d.snapshot.surfaces[0].busy=false
  assert.equal(deriveIsland(d).device,other.device)
  assert.equal(deriveIsland(d).canResume,true)
  d.host.child={device:'pixel-8'}
  assert.equal(deriveIsland(d).mode,'resting')
})

test('trusted island F8 interrupts an outstanding review even while the UI is busy',async()=>{
  let takeover,answer
  const calls=[]
  const {get,decide,deriveIsland,DynamicIsland}=fixture({
    onButton:props=>{if(props.className==='island-cta')takeover=props},
    invoke:(_, {request})=>{
      calls.push([request.op,request.device])
      if(request.op==='decide')return new Promise(resolve=>{answer=resolve})
      if(request.op==='takeover')return {human:true,epoch:2,busy:true,takeover_seq:1}
      return new Promise(()=>{})
    },
  })
  const q={id:'review',task:'ask',device:'second',virtual:false,current:true,display:0}
  const d=Object.assign(get(),baseState({busy:true,reviewing:q}))
  d.snapshot.pending=[q]
  d.snapshot.surfaces.push({...d.surface,device:q.device,busy:true})
  d.snapshot.agents=[{device:'pixel-8',task:'other',phase:'working',client:'muse'}]
  assert.equal(deriveIsland(d).device,q.device)
  assert.equal(deriveIsland(d).client,'agent')
  const pending=decide(q,false)
  render(DynamicIsland,{theme:{dark:true,theme:'obsidian'}})
  assert.ok(!takeover.disabled)
  takeover.onClick({isTrusted:false,stopPropagation(){}})
  assert.deepEqual(calls,[['decide','second']])
  takeover.onClick({isTrusted:true,stopPropagation(){}})
  assert.deepEqual(calls,[['decide','second'],['takeover','second']])
  answer({accepted:true})
  await pending
  assert.ok(get().snapshot.handoffs.includes('second'))
  assert.equal(get().snapshot.surfaces[0].human,false)
})

test('session task summary honestly labels current service tasks, hides 30-day grid on stage, and shows quick-start when empty',()=>{
  const {buildActivitySummary,ActivityHeatmap,StageIdleHeatmap,get}=fixture()
  const now=new Date(2026,11,28,15,30,0) // 2026-12-28 local
  const iso=(daysAgo,hour=10)=>new Date(2026,11,28-daysAgo,hour,0,0).toISOString()

  const empty=buildActivitySummary([],now)
  assert.equal(empty.days.length,30)
  assert.equal(empty.totalTasks,0)
  assert.equal(empty.totalSteps,0)
  assert.equal(empty.activeDays,0)
  assert.equal(empty.streakDays,0)
  assert.equal(empty.completionRate,null)
  assert.equal(empty.doneTasks,0)
  assert.equal(empty.stoppedTasks,0)
  assert.ok(empty.days.every(d=>d.level===0))

  // CUT-01: empty studio home shows connection-first quick start instead of a misleading 30-day heatmap.
  const store=Object.assign(get(),baseState({pane:undefined,presented:false}))
  store.snapshot.panes=[]
  store.snapshot.tasks=[]
  const emptyStageHtml=render(StageIdleHeatmap)
  assert.match(emptyStageHtml,/data-testid="stage-quickstart"/)
  assert.doesNotMatch(emptyStageHtml,/activity-heatmap|30\s*天|完成率/)

  const sampleTasks=[
    {task:'t1',steps:10,storage_failed:false,device:'pixel-8',time:iso(0,9),client:'codex',phase:'done'},
    {task:'t2',steps:6,storage_failed:false,device:'pixel-8',time:iso(0,11),client:'claude',phase:'done'},
    {task:'t3',steps:4,storage_failed:false,device:'pixel-8',time:iso(1,14),client:'codex',phase:'error'},
    {task:'t4',steps:12,storage_failed:false,device:'pixel-8',time:iso(2,16),client:'agy',phase:'done'},
    {task:'t5',steps:8,storage_failed:false,device:'pixel-8',time:iso(5,10),client:'cursor',phase:'done'},
    {task:'t-old',steps:99,storage_failed:false,device:'pixel-8',time:iso(45,10),client:'muse',phase:'done'},
    {task:'t-bad',steps:5,storage_failed:false,device:'pixel-8',time:'not-a-date',client:'dsh',phase:'done'},
  ]
  const summary=buildActivitySummary(sampleTasks,now)
  assert.equal(summary.days.length,30)
  assert.equal(summary.totalTasks,5)
  assert.equal(summary.totalSteps,40)
  assert.equal(summary.activeDays,4)
  assert.equal(summary.streakDays,3)
  assert.equal(summary.completionRate,80)
  assert.equal(summary.doneTasks,4)
  assert.equal(summary.stoppedTasks,1)
  assert.equal(summary.topClients[0].client,'codex')
  assert.equal(summary.topClients[0].tasks,2)
  assert.equal(summary.days[29].tasks,2)
  assert.equal(summary.days[29].level,4)

  const stageHtml=render(ActivityHeatmap,{tasks:sampleTasks,variant:'stage'})
  assert.match(stageHtml,/data-testid="activity-heatmap-stage"/)
  assert.match(stageHtml,/本次服务任务/)
  assert.doesNotMatch(stageHtml,/30\s*天|完成率/)
  assert.equal((stageHtml.match(/class="heat-cell/g)||[]).length,0)
  assert.match(stageHtml,/审计回放/)

  const auditHtml=render(ActivityHeatmap,{tasks:sampleTasks,variant:'audit'})
  assert.match(auditHtml,/data-testid="activity-heatmap-audit"/)
  assert.match(auditHtml,/本次服务 · 5 项/)
  assert.doesNotMatch(auditHtml,/30\s*天|完成率/)
  assert.equal((auditHtml.match(/class="heat-cell/g)||[]).length,30)
})

test('StudioPetPerch seats all 6 AI client pets along the control dock top edge and respects hidden preference',()=>{
  const {StudioPetPerch,get}=fixture()
  const store=get()
  store.visible=true
  store.hidden=false
  store.host={demo:false,pinned:false,studio:true}
  store.snapshot={
    ...store.snapshot,
    agents:[{task:'t-1',client:'muse',phase:'working',action:'tap',steps:2,device:'pixel-8',virtual:false}],
  }
  const html=render(StudioPetPerch)
  assert.match(html,/data-testid="studio-pet-perch"/)
  for(const client of ['codex','claude','dsh','agy','cursor','muse']){
    assert.ok(html.includes('data-client="'+client+'"'))
  }
  assert.match(html,/rabbit pose-working/)

  store.hidden=true
  assert.equal(render(StudioPetPerch),'')
})

test('Prism Visual Parity: L0 aurora, 4-tier glass tokens, refractive orbs, active-only border beam, mascots, and rolling counters',()=>{
  const {DynamicIsland,StageIdleHeatmap,WorkspaceHeader,diffDigits,RollingNumber,get}=fixture()
  const baseCss=readFileSync(new URL('../src/base.css',import.meta.url),'utf8')
  const studioCss=readFileSync(new URL('../src/studio.css',import.meta.url),'utf8')

  for(const theme of ['crystal','parchment','obsidian','clay']){
    const idx=baseCss.indexOf('data-theme='+theme)
    assert.ok(idx>=0,'missing theme block: '+theme)
    const slice=baseCss.slice(idx,idx+3200)
    for(const token of ['--glass-l1:','--glass-l2:','--glass-l3:','--control-border:','--input-border:','--focus-glow:','--stage-aurora:']){
      assert.ok(slice.includes(token),'missing '+token+' in '+theme)
    }
    const expectedAurora=theme==='obsidian'||theme==='clay'?'stage-aurora-dark.webp':'stage-aurora-light.webp'
    assert.ok(slice.includes(expectedAurora),'wrong aurora wallpaper in '+theme)
  }
  assert.match(baseCss,/\.prism-orb\{/)
  assert.match(baseCss,/\.prism-border-beam\{display:none/)
  assert.match(studioCss,/var\(--stage-aurora\)/)

  // Resting Dynamic Island renders naiwa-badge + refractive orb and omits active border beam.
  const store=Object.assign(get(),baseState())
  const restingIsland=render(DynamicIsland,{theme:{dark:true,theme:'obsidian',mode:'obsidian',systemDark:true,choose(){},toggle(){}}})
  assert.match(restingIsland,/src="\.\/naiwa-badge\.webp"/)
  assert.match(restingIsland,/class="prism-orb prism-orb--xs" data-orb-state="ready"/)
  assert.doesNotMatch(restingIsland,/class="prism-border-beam"/)

  // Working Dynamic Island activates the border beam and active orb.
  store.surface.busy=true
  store.snapshot.agents=[{task:'t-beam',client:'codex',phase:'working',action:'tap',steps:4,device:'pixel-8',virtual:false}]
  const workingIsland=render(DynamicIsland,{theme:{dark:true,theme:'obsidian',mode:'obsidian',systemDark:true,choose(){},toggle(){}}})
  assert.match(workingIsland,/class="prism-border-beam"/)
  assert.match(workingIsland,/data-orb-state="active"/)

  // Preview header uses refractive orb.
  const headerHtml=render(WorkspaceHeader)
  assert.match(headerHtml,/class="prism-orb prism-orb--sm" data-orb-state="active"/)

  // Empty idle stage integrates naiwa-hero-idle.webp behind quick-start card.
  Object.assign(store,baseState({pane:undefined,presented:false}))
  store.snapshot.panes=[]
  store.snapshot.tasks=[]
  const idleStage=render(StageIdleHeatmap)
  assert.match(idleStage,/src="\.\/naiwa-hero-idle\.webp"/)
  assert.match(idleStage,/quickstart-mascot/)

  // Rolling counter digit diff & static initial render.
  assert.deepEqual([...diffDigits('59','60')],[true,true])
  assert.deepEqual([...diffDigits('28','27')],[false,true])
  assert.equal(render(RollingNumber,{value:60,suffix:' fps'}),'<span class="num-roll">60 fps</span>')
})
