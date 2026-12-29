// SPDX-License-Identifier: Apache-2.0
import {useEffect,useRef,useState} from 'react'
import * as m from 'motion/react-m'
import {agents,defaults,describeQuality,display,phases,planReconnect,profiles,routes,targetOf,verifyReconnect} from './api'
import type {Agent,AgentName,Options,Phase,Profile,ReconnectPlan} from './api'
import {Icon} from './art'
import {agentName,backgroundPending,clearRecovery,compact,connect,emergencyDevice,emergencyStop,get,navigate,openReview,resume,resumeKey,sheet,useDesk,warn} from './desk'
import type {State} from './desk'
import {transitionFor} from './motion'
import {RollingText,useRollingNumber} from './NumberRoll'
import {usePointerPrism} from './optics'
import {Pet} from './Pets'
import {ThemeGrid} from './ThemePicker'
import {useStill} from './transition'
import type {VideoMetrics} from './video'
import type {Theme} from './workspace'

export type IslandMode='approval'|'handoff'|'working'|'resting'

export interface IslandModel{
  mode:IslandMode
  expanded:boolean
  title:string
  subtitle:string
  client?:AgentName
  device?:string
  steps?:number
  /** Real Playbook step total when the agent record reports one; never inferred. */
  total?:number
  progress:number
  pendingCount:number
  backgroundPendingCount:number
  backgroundPendingDevice?:string
  activeCount:number
  canTakeover:boolean
  canResume:boolean
  routeLabel:string
  live:boolean
  demo:boolean
}

const phasePriority:Record<Phase,number>={
  approval_pending:0,handoff:1,working:2,error:3,denied:4,done:5,
}

function primaryAgent(list:Agent[]):Agent|undefined{
  return [...list].sort((a,b)=>phasePriority[a.phase]-phasePriority[b.phase])[0]
}

// Only trust an explicit, positive total reported on the agent record.
function knownTotal(a?:Agent):number|undefined{
  const rec=a as (Agent&{total_steps?:unknown,total?:unknown})|undefined
  const raw=typeof rec?.total_steps==='number'?rec.total_steps:typeof rec?.total==='number'?rec.total:undefined
  return raw!==undefined&&Number.isFinite(raw)&&raw>0?Math.round(raw):undefined
}

export function deriveIsland(d:State,fps?:number):IslandModel{
  const s=d.surface
  const pendingCount=d.snapshot.pending.length
  const bgPending=backgroundPending(d)
  const backgroundPendingCount=bgPending.length
  const backgroundPendingDevice=bgPending[0]?.device
  const device=emergencyDevice(d)
  const activeAgents=d.snapshot.agents.filter(a=>a.device===device&&a.phase!=='done')
  const lead=primaryAgent(activeAgents)
  const routeLabel=d.presented&&s
    ? routes[s.route]+' · '+(fps!==undefined?fps:s.fps)+' fps'
    : d.busy ? '正在连接…'
    : !d.live ? '服务已断开'
    : d.host.demo ? '就绪'
    : s?.online ? routes[s.route]+' · 在线'
    : '本机回环 · 待连接'

  if(d.reviewing){
    const req=d.reviewing
    const matched=activeAgents.find(a=>a.task===req.task)
    const who=matched?agents[matched.client]:'Agent'
    return {
      mode:'approval',
      expanded:true,
      title:pendingCount>1?pendingCount+' 项操作待审批':'等待单次审批',
      subtitle:[who,device].filter(Boolean).join(' · '),
      client:matched?.client??'agent',
      device,
      steps:matched?.steps,
      progress:1,
      pendingCount,
      backgroundPendingCount,
      backgroundPendingDevice,
      activeCount:activeAgents.length,
      canTakeover:!!device,
      canResume:false,
      routeLabel,
      live:d.live,
      demo:d.host.demo,
    }
  }

  if(device&&(s?.human||d.snapshot.handoffs.includes(device))){
    const paused=agentName(d.snapshot,device)
    return {
      mode:'handoff',
      expanded:true,
      title:'F8 已接管',
      subtitle:paused?paused+' 已暂停 · '+device:device+' · 人工操控中',
      client:lead?.client,
      device,
      steps:lead?.steps,
      progress:1,
      pendingCount:0,
      backgroundPendingCount,
      backgroundPendingDevice,
      activeCount:activeAgents.length,
      canTakeover:false,
      canResume:!!device,
      routeLabel,
      live:d.live,
      demo:d.host.demo,
    }
  }

  if(device&&(s?.busy||d.snapshot.surfaces.some(row=>row.device===device&&row.busy))){
    const steps=lead?.steps??0
    const total=knownTotal(lead)
    const who=lead?agents[lead.client]:'Agent'
    const stepText=steps>0?'第 '+steps+' 步':lead?phases[lead.phase]:'协作中'
    return {
      mode:'working',
      expanded:true,
      title:activeAgents.length>1?activeAgents.length+' 个 Agent 协作中':who+' 执行中',
      subtitle:[device,stepText].filter(Boolean).join(' · '),
      client:lead?.client??'agent',
      device,
      steps,
      total,
      progress:total?Math.min(1,Math.max(0,steps/total)):0,
      pendingCount:0,
      backgroundPendingCount,
      backgroundPendingDevice,
      activeCount:Math.max(1,activeAgents.length),
      canTakeover:!!device,
      canResume:false,
      routeLabel,
      live:d.live,
      demo:d.host.demo,
    }
  }

  return {
    mode:'resting',
    expanded:false,
    title:!d.live?'服务已断开':d.presented&&s?(d.host.demo?'演示镜像':'实时镜像'):d.host.demo?'离线演示':'本机连接',
    subtitle:routeLabel,
    client:undefined,
    device:s?.device??d.target?.device,
    steps:undefined,
    progress:0,
    pendingCount:0,
    backgroundPendingCount,
    backgroundPendingDevice,
    activeCount:0,
    canTakeover:false,
    canResume:false,
    routeLabel,
    live:d.live,
    demo:d.host.demo,
  }
}

const profileList=Object.entries(profiles) as [Profile,string][]
const fpsList:(60|90|120)[]=[60,90,120]

export function DynamicIsland({theme}:{theme:Theme}){
  const d=useDesk()
  const still=useStill()
  const [open,setOpen]=useState(false)
  const [fps,setFps]=useState<number|undefined>(undefined)
  const [confirmPlan,setConfirmPlan]=useState<ReconnectPlan|undefined>(undefined)
  const host=useRef<HTMLDivElement>(null)
  const transition=transitionFor(still)
  const shellPrism=usePointerPrism<HTMLDivElement>()
  const popoverPrism=usePointerPrism<HTMLDivElement>()

  // Sample canvas FPS once per second strictly while a live mirror is presented.
  // Zero timers and zero rAF when resting/idle.
  useEffect(()=>{
    if(!d.presented||!d.surface||!d.visible){
      setFps(undefined)
      return
    }
    let painted=0,then=0
    const sample=()=>{
      const el=document.querySelector<HTMLCanvasElement & {performanceCounters?:VideoMetrics}>('canvas[data-testid="mirror"]')
      const stats=el?.performanceCounters
      if(!stats)return
      const now=performance.now()
      if(then&&stats.painted>=painted){
        setFps(Math.round((stats.painted-painted)*1000/(now-then)))
      }
      then=now;painted=stats.painted
    }
    sample()
    const timer=window.setInterval(sample,1000)
    return ()=>window.clearInterval(timer)
  },[d.presented,d.surface?.video.stream,d.visible])

  useEffect(()=>{
    if(d.reviewing)setOpen(false)
  },[!!d.reviewing])

  useEffect(()=>{
    if(!open)return
    const onPointer=(e:PointerEvent)=>{
      if(!host.current?.contains(e.target as Node))setOpen(false)
    }
    const onKey=(e:KeyboardEvent)=>{
      if(e.key==='Escape')setOpen(false)
    }
    const onBlur=()=>setOpen(false)
    window.addEventListener('pointerdown',onPointer,true)
    window.addEventListener('keydown',onKey)
    window.addEventListener('blur',onBlur)
    return ()=>{
      window.removeEventListener('pointerdown',onPointer,true)
      window.removeEventListener('keydown',onKey)
      window.removeEventListener('blur',onBlur)
    }
  },[open])

  const model=deriveIsland(d,fps)
  const bgPending=backgroundPending(d)
  const activeConfirm=confirmPlan&&verifyReconnect(d.snapshot,confirmPlan)?confirmPlan:undefined
  const s=d.surface
  const showRim=model.expanded||open||bgPending.length>0
  const showBeam=model.mode==='working'||model.mode==='approval'
  const rimTone=model.mode==='approval'||bgPending.length>0?'warn':model.mode==='handoff'?'handoff':'accent'
  const orbState=!model.live?'danger':model.mode==='approval'?'warn':model.mode==='handoff'?'handoff':model.mode==='working'?'active':d.presented?'ready':'idle'
  const fpsRoll=useRollingNumber(d.presented&&s?(fps!==undefined?fps:s.fps):undefined,0,10)
  const stepRoll=useRollingNumber(model.mode==='working'?(model.steps??0):undefined)
  const meterRoll=useRollingNumber(model.mode==='working'&&model.total!==undefined?Math.min(model.steps??0,model.total):undefined)

  useEffect(()=>{
    if(confirmPlan&&(!open||!activeConfirm))setConfirmPlan(undefined)
  },[confirmPlan,open,activeConfirm])

  function applyStream(patch:Partial<Pick<Options,'profile'|'codec'|'fps'>>){
    if(d.busy||d.reviewing||d.host.child)return
    if(s&&d.pane){
      const next:Options={
        ...targetOf(s),
        route:s.route,
        codec:patch.codec??s.codec,
        profile:patch.profile??s.profile,
        fps:patch.fps??s.fps,
      }
      const decision=planReconnect(d.snapshot,next)
      if(decision.kind==='noop'){
        setConfirmPlan(undefined)
        return
      }
      if(decision.kind==='blocked'){
        setConfirmPlan(undefined)
        warn(Error(decision.reason))
        return
      }
      if(decision.kind==='confirm'){
        setConfirmPlan(decision.plan)
        return
      }
      setConfirmPlan(undefined)
      void connect(next)
    }else{
      setConfirmPlan(undefined)
      setOpen(false)
      if(d.page!=='overview')void navigate('overview')
      sheet('connect')
    }
  }

  function handleTakeover(e:React.MouseEvent){
    e.stopPropagation()
    if(e.isTrusted)void emergencyStop()
  }

  function handleResume(e:React.MouseEvent){
    e.stopPropagation()
    if(!e.isTrusted||d.busy||!model.device)return
    void resume(model.device,d.snapshot)
  }

  const shape=[model.mode,open,model.steps,model.pendingCount,bgPending.length,d.presented].join('/')

  return <div className="island-anchor" ref={host} onPointerDown={e=>e.stopPropagation()}>
    <m.div className={'island-shell frost prism-surface'+(model.expanded?' is-expanded':'')+(open?' is-open':'')}
      data-testid="dynamic-island"
      data-state={model.mode}
      data-expanded={String(model.expanded||open)}
      layout={!still}
      layoutDependency={shape}
      style={{borderRadius:999}}
      transition={transition}
      {...shellPrism}>
      {showRim&&<i className="prism-rim" data-tone={rimTone} aria-hidden="true"/>}
      {showBeam&&<i className="prism-border-beam" data-tone={rimTone} aria-hidden="true"/>}
      <button type="button" className="island-trigger"
        aria-expanded={open}
        aria-haspopup="dialog"
        aria-label={'灵动岛 · '+model.title+' · '+model.subtitle}
        onClick={()=>setOpen(v=>!v)}>
        <span className="island-lead">
          {model.client
            ? <span className="island-pet-badge"><Pet client={model.client} phase={model.mode==='approval'?'approval_pending':model.mode==='handoff'?'handoff':'working'} size={22}/></span>
            : <>
                <span className="naiwa-emblem island-emblem" aria-hidden="true"><img src="./naiwa-badge.webp" alt="" width="16" height="16" draggable={false}/></span>
                <i className="prism-orb prism-orb--xs" data-orb-state={orbState} aria-hidden="true"/>
              </>}
        </span>
        <span className="island-copy">
          <b>{model.title}</b>
          <span className="island-sep" aria-hidden="true">·</span>
          <small>{model.mode==='resting'&&d.presented&&s
            ? <>{routes[s.route]} · <RollingText snapshot={fpsRoll} suffix=" fps"/></>
            : model.mode==='working'&&(model.steps??0)>0
            ? <>{model.device?model.device+' · ':''}第 <RollingText snapshot={stepRoll}/> 步</>
            : model.subtitle}</small>
        </span>
        {model.mode==='working'&&<span className="island-status" data-known={model.total?'true':'false'} aria-hidden="true">
          <i className="prism-orb prism-orb--xs" data-orb-state="active"/>
          {model.total!==undefined&&<span className="island-status-meter">
            <span className="island-status-count"><RollingText snapshot={meterRoll}/>/{model.total}</span>
            <span className="island-progress"><i style={{transform:'scaleX('+model.progress+')'}}/></span>
          </span>}
        </span>}
        <Icon name="down" size={13}/>
      </button>
      {!d.reviewing&&bgPending.length>0&&<button type="button" className="island-pending-btn"
        data-testid="island-bg-pending"
        title={bgPending[0].device+' 有待审批操作 · 点击切换复核'}
        onClick={e=>{e.stopPropagation();setOpen(false);openReview(bgPending[0])}}>
        <Icon name="shield" size={12}/>
        <span>{bgPending.length>1?bgPending.length+' 项待批':bgPending[0].device+' 待批'}</span>
      </button>}
      {model.canTakeover&&<button type="button" className="island-cta"
        title={'立即接管 '+(model.device||'当前设备')+' · F8'}
        onClick={handleTakeover}>
        <kbd>F8</kbd><span>接管</span>
      </button>}
      {model.canResume&&<button key={resumeKey(model.device,d.snapshot)} type="button" className="island-cta is-resume" disabled={d.busy}
        title="允许 Agent 恢复运行"
        onClick={handleResume}>
        <Icon name="play" size={12}/><span>恢复</span>
      </button>}
    </m.div>

    {open&&<m.div className="island-popover frost prism-surface" role="dialog" aria-label="灵动岛快捷控制台"
      data-testid="island-popover"
      initial={still?false:{opacity:0,transform:'translateY(-8px) scale(.97)'}}
      animate={{opacity:1,transform:'translateY(0px) scale(1)'}}
      transition={transition}
      {...popoverPrism}>
      <i className="prism-rim" data-tone={rimTone} aria-hidden="true"/>
      <div className="island-pop-head row between">
        <div className="row">
          <span className="naiwa-emblem island-pop-emblem" aria-hidden="true"><img src="./naiwa-badge.webp" alt="" width="18" height="18" draggable={false}/></span>
          <Icon name="lock" size={14}/>
          <b>{model.live?'本机回环安全连接':'本机服务已断开'}</b>
        </div>
        <span className={'island-mode-chip'+(model.demo?' is-demo':'')}>
          {model.demo?'离线演示':'真机模式'}
        </span>
      </div>

      {bgPending.length>0&&<div className="island-pop-pending" data-testid="island-pop-pending">
        <div className="row between island-sec-head">
          <span>其他设备待审批</span>
          <small>{bgPending.length} 项</small>
        </div>
        {bgPending.map(req=><div key={req.id} className="island-pending-item row between">
          <div>
            <b>{req.device} · {display(req.virtual)}</b>
            <small>{req.operation}{req.target?' · '+req.target:''}</small>
          </div>
          <button type="button" className="soft" disabled={d.busy} onClick={()=>{
            setOpen(false)
            openReview(req)
          }}>切换复核</button>
        </div>)}
      </div>}

      {(model.canTakeover||model.canResume)&&<div className="island-pop-alert row between">
        <div>
          <b>{model.title}</b>
          <small>{model.subtitle}</small>
        </div>
        {model.canTakeover
          ? <button type="button" className="primary" onClick={handleTakeover}>F8 接管</button>
          : <button key={resumeKey(model.device,d.snapshot)} type="button" className="primary" disabled={d.busy} onClick={handleResume}>恢复 Agent</button>}
      </div>}

      <div className="island-pop-section">
        <div className="row between island-sec-head">
          <span>镜像画质与帧率</span>
          <small>{s?routes[s.route]+' · '+(s.codec==='h265'?'H.265':'H.264'):'未连接镜像'}</small>
        </div>
        <div className="island-pill-grid" role="group" aria-label="画质档位">
          {profileList.map(([id,text])=>{
            const active=(s?.profile??defaults.profile)===id
            return <button type="button" key={id} className={'island-chip'+(active?' active':'')}
              aria-pressed={active} disabled={d.busy}
              onClick={()=>applyStream({profile:id})}>{text}</button>
          })}
        </div>
        <div className="island-pill-grid is-fps" role="group" aria-label="帧率上限">
          {fpsList.map(rate=>{
            const active=(s?.fps??defaults.fps)===rate
            return <button type="button" key={rate} className={'island-chip'+(active?' active':'')}
              aria-pressed={active} disabled={d.busy}
              onClick={()=>applyStream({fps:rate})}>{rate} fps</button>
          })}
        </div>
        {activeConfirm&&<div className="confirm island-pop-confirm" role="alert" data-testid="island-reconnect-confirm">
          <p>{activeConfirm.pane.device} · {display(activeConfirm.pane.virtual)}<br/>
            {describeQuality(activeConfirm.previous)} → {describeQuality(activeConfirm.options)}<br/>
            更换画质或帧率需要断开并重新连接此屏幕。
            {activeConfirm.destroysVirtual&&'此独立屏由当前窗口独占，关闭后独立屏应用可能退出，请先保存进度。'}</p>
          <div className="row">
            <button type="button" className="soft" onClick={()=>setConfirmPlan(undefined)}>取消</button>
            <button type="button" className="primary" disabled={d.busy} onClick={e=>{
              if(!e.isTrusted)return
              const plan=activeConfirm
              setConfirmPlan(undefined)
              if(!verifyReconnect(get().snapshot,plan)){
                warn(Error('target_changed'))
                return
              }
              void connect(plan.options,plan)
            }}>确认重连</button>
          </div>
        </div>}
        {d.reconnectRecovery&&<div className="confirm island-pop-recovery" role="alert" data-testid="island-reconnect-recovery">
          <p>{d.reconnectRecovery.device} · {display(d.reconnectRecovery.virtual)} 重连失败<br/>
            {d.reconnectRecovery.reason}{d.reconnectRecovery.destroyedVirtual?'（原独立屏已关闭）':''}<br/>
            原配置：{describeQuality(d.reconnectRecovery.previous)}</p>
          <div className="row">
            <button type="button" className="primary" disabled={d.busy} onClick={()=>{
              const prev=d.reconnectRecovery!.previous
              clearRecovery()
              void connect(prev)
            }}>按原配置重连</button>
            {d.reconnectRecovery.virtual&&<button type="button" className="soft" disabled={d.busy} onClick={()=>{
              const prev=d.reconnectRecovery!.previous
              clearRecovery()
              void connect({...prev,virtual:false})
            }}>查看主屏</button>}
            <button type="button" className="text-btn" onClick={clearRecovery}>知道了</button>
          </div>
        </div>}
      </div>

      <div className="island-pop-section">
        <ThemeGrid theme={theme} compact/>
      </div>

      <div className="island-pop-foot row between">
        <button type="button" className="soft" onClick={()=>{setOpen(false);void compact()}}>
          <Icon name="phone" size={14}/>收起为悬浮机身
        </button>
        <button type="button" className="text-btn" onClick={()=>{
          setOpen(false)
          if(d.page!=='overview')void navigate('overview')
          sheet('connect')
        }}>
          <Icon name="settings" size={14}/>连接设置
        </button>
      </div>
    </m.div>}
  </div>
}
