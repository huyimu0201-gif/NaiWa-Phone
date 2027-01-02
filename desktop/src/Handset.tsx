// SPDX-License-Identifier: Apache-2.0
import {useEffect,useLayoutEffect,useRef,useState} from 'react'
import {createPortal} from 'react-dom'
import type {CSSProperties,PointerEvent} from 'react'
import {display,label,operable,routes} from './api'
import {useAnimationControls} from 'motion/react'
import * as m from 'motion/react-m'
import type {Edge} from './api'
import {Action,Icon} from './art'
import {Dock} from './Pets'
import {agentName,backgroundPending,compact,emergencyStop,get,input,keypress,navigate,openReview,preference,resume,resumeKey,sheet,transfer,useDesk,windowOp} from './desk'
import {Drawer} from './Drawer'
import {Screen} from './Screen'
import {Review} from './Review'
import {handsetStart,spring,surfaceAtRest,transitionFor} from './motion'
import {usePointerPrism} from './optics'
import {cancelLocal,LocalConfirmation,useConfirmation,useStill} from './transition'

const sides:Edge[]=['n','s','e','w','ne','sw','nw','se']
export function Grips(){
  return sides.map(edge=><div aria-hidden="true" key={edge} className={'grip grip-'+edge}
    onPointerDown={e=>{e.stopPropagation();if(e.button===0)void windowOp('resize',edge)}}
    onWheel={e=>windowOp(e.deltaY>0?'zoom_out':'zoom_in')}/>)
}

export const move=(e:PointerEvent)=>{
  if(e.button===0&&!(e.target as HTMLElement).closest('button,input,select,textarea,a'))void windowOp('drag')
}

export function AgentBar({low=false,relocate}:{low?:boolean;relocate?:(low:boolean)=>void}){
  const d=useDesk(),s=d.surface
  const still=useStill()
  const drag=useRef<{id:number;mount:HTMLElement;start:number;y:number;limit:number}>()
  function release(id:number,y?:number){
    const held=drag.current
    if(!held||held.id!==id)return
    drag.current=undefined
    if(y!==undefined&&Math.abs(y-held.start)>20)relocate?.(y>held.start)
    delete held.mount.dataset.dragging
    held.mount.style.transform=''
  }
  useLayoutEffect(()=>()=>{if(drag.current)release(drag.current.id)},[s?.device,d.presented,d.sheet,!!d.reviewing])
  if(!s||!d.presented||d.reviewing||d.sheet||(!s.busy&&!s.human))return null
  const name=agentName(d.snapshot,s.device,!s.human)
  const title=s.human?'已接管本设备':name||'Agent · 本设备'
  const hint=s.human?(name?name+' 已暂停 · 恢复后重新观察':'可直接操控'):'点画面或按 F8 接管'
  return <div className={'agent-bar'+(low?' low':'')+(s.human?' human':'')} data-testid="agent-bar"
    title={title+' · '+s.device+' · '+hint+(relocate?' · 上下拖动可移开':'')}
    onPointerDown={e=>{
      if(!relocate||!e.isPrimary||e.button!==0||(e.target as Element).closest('button'))return
      const pill=e.currentTarget.closest<HTMLElement>('.capsule-origin')
      const mount=pill?.parentElement,slot=mount?.parentElement
      if(!mount||!slot||!pill)return
      const y=pill.getBoundingClientRect().top-slot.getBoundingClientRect().top
      drag.current={id:e.pointerId,mount,start:e.clientY,y,limit:Math.max(0,slot.clientHeight-pill.offsetHeight)}
      mount.dataset.dragging='true'
      mount.style.transform='translateY('+y+'px)'
      e.currentTarget.setPointerCapture(e.pointerId)
    }} onPointerMove={e=>{
      const held=drag.current
      if(held?.id!==e.pointerId)return
      const y=Math.min(held.limit,Math.max(0,held.y+e.clientY-held.start))
      held.mount.style.transform='translateY('+y+'px)'
    }} onPointerUp={e=>release(e.pointerId,e.clientY)} onPointerCancel={e=>release(e.pointerId)}
    onLostPointerCapture={e=>release(e.pointerId)}>
    <span className="bar-icon state-change" key={'icon-'+s.human}><Icon name={s.human?'hand':name?'agent':'eye'} size={17}/></span>
    {d.host.studio?<span>{title}{s.human&&' · '+s.device}<em>{hint}</em></span>:
      <m.span key={String(s.human)} initial={still?false:{opacity:0}} animate={{opacity:1}} transition={transitionFor(still)}>
        {s.human?'你已接管':title}
        {s.human&&name&&<em>{name} 已暂停</em>}</m.span>}
    <button key={resumeKey(s.device,d.snapshot)} className="bar-action" disabled={d.busy} onClick={e=>{
      if(e.isTrusted)void (s.human?resume(s.device,d.snapshot):transfer(s.device,true))
    }}
      title={s.human?'允许 Agent 继续':'接管 '+s.device+' · F8'} aria-label={s.human?'允许 Agent 继续':'接管设备'}>
      {s.human?'继续':<>{!d.host.studio&&<kbd>F8</kbd>}接管</>}</button>
  </div>
}

function Controls({policy,toggle}:{policy:boolean;toggle:()=>void}){
  const d=useDesk(),s=d.surface
  const still=useStill()
  const active=operable(s)&&d.presented
  const device=d.devices.find(row=>row.device===s?.device)
  const detail=s?[device?label(device):s.device,routes[s.route],display(s.virtual),
    d.host.child?.package,!d.presented?'等待画面':s.human?'已接管':s.busy?'协作中 · F8 接管':
      active?'可操控':'仅可观看'].filter(Boolean).join(' · '):'未连接'
  return <>
    <m.div className="capsule-controls" role="group" aria-label="悬浮控制" onPointerDown={move}
      initial={still?false:{opacity:0}} animate={{opacity:1}} transition={transitionFor(still)}>
      <button className="icon-btn capsule-device" aria-pressed={policy} aria-label="设备与支付保护" title={detail+' · 支付保护'}
        onClick={toggle}><Icon name="shield" size={17}/><i className="prism-orb prism-orb--xs" data-orb-state={d.presented?(s?.busy&&!s?.human?'active':'ready'):'idle'} aria-hidden="true"/></button>
      {!d.host.child&&s?.capabilities?.power&&<Action name="power" size={17} hint={d.poweredOff?'亮屏 · Alt + Shift + O':'熄屏 · Alt + O'}
        className="power" disabled={!active} onClick={()=>input({action:'power',arguments:{on:d.poweredOff}})}/>}
      <Action name="home" hint="主屏 · Alt + H" disabled={!active} onClick={()=>keypress('home')}/>
      <Action name="pin" hint={d.host.pinned?'取消置顶':'置顶 · Alt + P'} aria-pressed={d.host.pinned} onClick={()=>windowOp('pin')}/>
      {!d.host.child&&<>
        <Action name="keyboard" className="extra" hint="快捷键 · Alt + K" onClick={()=>sheet('keys')}/>
        <Action name="drawer" hint="打开抽屉 · Alt + D" onClick={()=>sheet(d.presented?'apps':'connect')}/>
        <Action name={d.host.studio?'collapse':'expand'} hint={d.host.studio?'收起工作台':'展开工作台'} onClick={()=>d.host.studio?compact():navigate('overview')}/>
      </>}
      <i className="rule"/>
      <Action name="minus" hint="最小化" onClick={()=>windowOp('minimize')}/>
      <Action name="close" hint={d.host.child?'关闭窗口':'隐藏到系统托盘'} className="danger" onClick={()=>windowOp('close')}/>
    </m.div>
    {policy&&<m.div className="policy-summary" initial={still?false:{opacity:0}} animate={{opacity:1}} transition={transitionFor(still)}>
      <small>{d.host.demo?'离线演示':'真机'} · {detail}</small>
      <div className="row"><Icon name="lock" size={16}/><b>密码与支付保护</b>
        <span>{d.snapshot.approval_mode==='strict'?'严格审批':'默认审批'}</span></div>
      <p>支付等敏感操作需你确认。密码和支付 PIN 仅限你本人输入。</p>
    </m.div>}
  </>
}

// This single DOM surface keeps its layout history even when promoted to
// the native dialog top layer. A real modal keeps focus and pointer isolation
// while the user holds the preview control or a second request arrives.
function Capsule({hot,keep}:{hot:boolean;keep:(value:boolean)=>void}){
  const d=useDesk(),s=d.surface,compact=!d.host.studio
  const local=useConfirmation()
  const prompt=compact?local:undefined
  const q=compact?d.reviewing:undefined
  const modal=prompt||q
  const still=useStill(),transition=transitionFor(still)
  const capsulePrism=usePointerPrism<HTMLDivElement>()
  const [mount]=useState(()=>document.createElement('div'))
  const slot=useRef<HTMLDivElement>(null)
  const dialog=useRef<HTMLDialogElement>(null)
  const [peeking,peek]=useState(false)
  const [preview,setPreview]=useState(false)
  const [policy,showPolicy]=useState(false)
  const [low,relocate]=useState(false)
  const [connected,announce]=useState(false)
  const stream=d.presented?s?.video.stream:undefined
  const last=useRef<string>()
  const active=compact&&!d.sheet&&!!s&&d.presented&&(s.busy||s.human)
  const connecting=compact&&!d.sheet&&!d.presented&&!!(d.live&&s?.online&&d.pane)
  const bgPending=compact&&!d.host.child&&!modal&&!d.sheet?backgroundPending(d):[]
  const notice=compact&&d.notice&&!(active&&/^已接管/.test(d.notice))?d.notice:''
  const controls=hot&&!d.sheet&&!d.reviewing&&!prompt
  const view=prompt?'confirm':q?'approval':controls&&policy?'protection':
    active?s.human?'handoff':'agent':controls?'controls':bgPending.length?'bg-pending':notice?'notice':connecting?'connecting':connected?'connected':'idle'
  const shown=d.visible&&view!=='idle'
  const statusOnly=!!(!controls&&!modal&&!active&&!bgPending.length)
  const lower=low&&active&&!controls&&!modal
  const showRim=view==='approval'||view==='handoff'||view==='agent'||view==='confirm'||bgPending.length>0
  const showBeam=view==='approval'||view==='agent'
  const rimTone=view==='approval'||bgPending.length>0?'warn':view==='handoff'?'handoff':'accent'
  const shape=[view,controls,notice,bgPending.length,modal?.id].join('/')
  useLayoutEffect(()=>{
    const home=slot.current!,top=dialog.current
    mount.className='capsule-mount'
    const parent=top??home
    parent.appendChild(mount)
    if(top){
      mount.inert=false
      peek(false)
      setPreview(false)
      top.showModal()
      top.querySelector<HTMLButtonElement>('.review-deny,.review-actions button,[data-cancel]')?.focus({preventScroll:true})
    }
    return ()=>{
      top?.close()
      if(mount.parentElement===parent)mount.remove()
    }
  },[mount,modal?.id,!!prompt])
  useLayoutEffect(()=>{mount.inert=!shown},[shown,mount])
  useEffect(()=>{
    if(!controls)showPolicy(false)
    if(!active)relocate(false)
  },[active,controls])
  useEffect(()=>{
    if(!compact||!stream||d.sheet||active||modal||hot){
      announce(false)
      if(stream)last.current=stream
      return
    }
    if(last.current===stream)return
    last.current=stream
    announce(true)
    const id=window.setTimeout(()=>announce(false),1350)
    return ()=>clearTimeout(id)
  },[compact,stream,d.sheet,active,modal?.id,hot])
  return <>
    <div className="capsule-slot" ref={slot}/>
    {modal&&<dialog ref={dialog} className={'capsule-dialog '+(prompt?'local-confirm':'approval')+(peeking?' peeking':'')+(preview?' is-preview':'')}
      aria-labelledby={prompt?'local-title':'review-title'} aria-describedby={prompt?'local-detail':undefined}
      onCancel={e=>{e.preventDefault();if(prompt)cancelLocal(e.currentTarget);else{peek(false);setPreview(false)}}} />}
    {createPortal(
      <m.div className="capsule-origin" initial={false} animate={{opacity:shown?1:0,
        transform:shown?'translateY(0px) scale(1)':'translateY(-12px) scale(.94)'}} transition={transition}
        data-low={lower} aria-hidden={!shown}>
        <m.div className={'capsule prism-surface'+(modal?' approval-card frost':'')+(controls?' shown':'')+(statusOnly?' passive':'')}
          layout={!still} layoutDependency={shape}
          style={{borderRadius:24}} transition={transition} data-testid="capsule" data-state={view}
          {...capsulePrism}
          onFocus={e=>{if(controls&&e.target.matches(':focus-visible'))keep(true)}}
          onBlur={e=>{if(controls&&!e.currentTarget.contains(e.relatedTarget))keep(false)}}>
          {showRim&&<i className="prism-rim" data-tone={rimTone} aria-hidden="true"/>}
          {showBeam&&<i className="prism-border-beam" data-tone={rimTone} aria-hidden="true"/>}
          <m.div className="capsule-body" layout={still?false:'position'} layoutDependency={shape} transition={transition}>
            {prompt?<LocalConfirmation key={prompt.id} request={prompt}/>:
             q?<Review key={q.id} request={q} peeking={peeking} peek={peek} preview={preview} setPreview={setPreview}/>:<>
              {controls&&<Controls policy={policy} toggle={()=>showPolicy(v=>!v)}/>}
              {active&&<AgentBar low={lower} relocate={relocate}/>}
              {bgPending.length>0&&<div className="bg-pending-bar row between" data-testid="capsule-bg-pending">
                <span className="row"><Icon name="shield" size={14}/><span>{bgPending.length>1?bgPending.length+' 项其他设备待批':bgPending[0].device+' 待审批'}</span></span>
                <button type="button" className="bar-action" disabled={d.busy} onClick={()=>openReview(bgPending[0])}>查看</button>
              </div>}
              {notice?<div role="status" className="capsule-notice">{notice}</div>:
                (view==='connecting'||view==='connected')&&<div role="status" className="connection-status row">
                  <Icon name={connecting?'link':'check'} size={16}/>{connecting?'正在连接':'已连接'}<b>{s?.device}</b>
                </div>}
            </>}
          </m.div>
        </m.div>
      </m.div>,mount)}
  </>
}
function focusableIn(root:ParentNode|null,selector:string):HTMLElement|null{
  if(!root)return null
  const nodes=root.querySelectorAll<HTMLElement>(selector)
  for(const el of nodes){
    if(el.hasAttribute('disabled')||el.getAttribute('aria-hidden')==='true')continue
    if(el.closest('[inert],[hidden],.absent'))continue
    if(typeof getComputedStyle==='function'){
      const style=getComputedStyle(el)
      if(style.display==='none'||style.visibility==='hidden')continue
    }
    return el
  }
  return null
}

export function cycleDesktopFocus(reverse=false):HTMLElement|null{
  const regions:{root:ParentNode|null;selector:string;isIme?:boolean}[]=[
    {root:document.querySelector('header.titlebar'),selector:'[data-guide="menu"],button:not(:disabled)'},
    {root:document.querySelector('aside.sidebar:not(.absent):not([inert])'),selector:'button[aria-current="page"],button:not(:disabled)'},
    {root:document.querySelector('.stage'),selector:'.preview-heading button:not(:disabled),.studio-tools button:not(:disabled),.preview-foot button:not(:disabled),.edge-tab:not(:disabled),.capsule-trigger'},
    {root:document.querySelector('.inspector,.tool-page'),selector:'button:not(:disabled),input:not(:disabled),select:not(:disabled),[tabindex="0"]'},
    {root:document,selector:'textarea.phone-ime:not([readonly])',isIme:true},
  ]
  const stops=regions.map(r=>({el:focusableIn(r.root,r.selector),isIme:!!r.isIme,root:r.root}))
    .filter((s):s is {el:HTMLElement;isIme:boolean;root:ParentNode}=>!!s.el)
  if(!stops.length)return null
  const active=document.activeElement as HTMLElement|null
  const onIme=!!active?.classList.contains('phone-ime')
  if(onIme){
    const desktop=stops.filter(s=>!s.isIme)
    const target=desktop.length?(reverse?desktop[desktop.length-1].el:desktop[0].el):null
    target?.focus({preventScroll:false})
    return target
  }
  const idx=stops.findIndex(s=>s.el===active||(s.root instanceof Element&&active&&s.root.contains(active)&&!s.isIme))
  const next=idx<0?(reverse?stops.length-1:0):(idx+(reverse?-1:1)+stops.length)%stops.length
  const target=stops[next].el
  target.focus({preventScroll:false})
  return target
}

function shortcuts(e:KeyboardEvent){
  const d=get()
  if(e.isTrusted&&e.key==='F8'&&!e.ctrlKey&&!e.altKey&&!e.metaKey&&!e.shiftKey){
    e.preventDefault()
    if(!e.repeat)void emergencyStop()
    return
  }
  if(d.tutorial||document.querySelector('.local-confirm[open]'))return
  if(!e.isTrusted||e.isComposing||d.reviewing||e.repeat)return
  if(e.key==='F6'&&!e.ctrlKey&&!e.altKey&&!e.metaKey){
    e.preventDefault()
    e.stopPropagation()
    cycleDesktopFocus(e.shiftKey)
    return
  }
  const k=e.key.toLowerCase()
  if(k==='escape'&&document.querySelector('.titlebar [aria-haspopup=dialog][aria-expanded=true]'))return
  if(k==='escape'&&d.sheet){e.preventDefault();sheet('');return}
  if(e.ctrlKey&&['=','+','-','0'].includes(k)){
    e.preventDefault()
    void windowOp(k==='-'?'zoom_out':k==='0'?'zoom_reset':'zoom_in')
    return
  }
  if(!e.altKey||e.ctrlKey)return
  if(!['k','p','s','d','h','r','o','m'].includes(k))return
  e.preventDefault()
  if(d.host.child&&['k','s','d','m'].includes(k))return
  if(k==='p')void windowOp('pin')
  if(k==='s')void (d.host.studio?compact():navigate('overview'))
  if(k==='m')preference('hidden')
  if(k==='d'||k==='k'){
    if(d.page!=='overview')void navigate('overview')
    sheet(d.sheet?'':k==='k'?'keys':d.presented?'apps':'connect')
  }
  if(!d.sheet&&d.page==='overview'&&d.surface&&operable(d.surface)){
    if(k==='h'||k==='r')keypress(k==='h'?'home':'recent')
    if(!d.host.child&&k==='o'&&d.surface.capabilities?.power)input({action:'power',arguments:{on:e.shiftKey}})
  }
}
export function Handset(){
  const d=useDesk()
  const [hot,set]=useState(false)
  const body=useRef<HTMLDivElement>(null)
  const slide=useRef<number>()
  const still=useStill()
  const motion=useAnimationControls()
  useLayoutEffect(()=>{
    const el=body.current!
    const first=handsetStart(el,still)
    motion.stop()
    if(!first){motion.set({transform:'none'});return}
    let active=true
    el.dataset.travel='true'
    motion.set({transform:first})
    void motion.start({transform:surfaceAtRest,transition:spring}).then(()=>{
      if(active){motion.set({transform:'none'});delete el.dataset.travel}
    })
    return ()=>{active=false;motion.stop();delete el.dataset.travel}
  },[d.host.studio,still,motion])
  const intent=useRef(0),settle=useRef(0),near=useRef(false),locked=useRef(false)
  function leave(){
    near.current=false
    clearTimeout(intent.current)
    clearTimeout(settle.current)
    settle.current=window.setTimeout(()=>{if(!near.current&&!locked.current)set(false)},125)
  }
  function keep(v:boolean){
    locked.current=v
    if(v)set(true);else leave()
  }
  function track(e:PointerEvent){
    if(d.host.studio||e.buttons||e.pointerType==='touch'||d.sheet||d.reviewing||!d.visible||locked.current)return
    const r=e.currentTarget.getBoundingClientRect()
    // Only user motion changes hover intent. Layout springs can generate
    // pointerenter/leave events under a stationary cursor as the pill moves.
    const edge=e.clientY-r.top<(hot?56:26)||hot&&!!(e.target as Element).closest('.capsule')
    if(edge===near.current)return
    if(edge){
      near.current=true
      clearTimeout(settle.current)
      intent.current=window.setTimeout(()=>set(true),48)
    }else leave()
  }
  useEffect(()=>{
    window.addEventListener('keydown',shortcuts,true)
    return ()=>{window.removeEventListener('keydown',shortcuts,true);clearTimeout(intent.current);clearTimeout(settle.current)}
  },[])
  useEffect(()=>{
    locked.current=false
    near.current=false
    clearTimeout(settle.current)
    clearTimeout(intent.current)
    set(false)
  },[d.sheet,d.host.studio,!!d.reviewing,d.visible,d.page])
  const ratio=d.ratio||.5625
  const agentActive=!!d.surface&&d.presented&&d.surface.busy&&!d.surface.human
  return <div className="handset-space" style={{'--ratio':ratio} as CSSProperties}>
    <m.div animate={motion} className="handset" data-testid="handset" data-agent-active={agentActive?'true':undefined} ref={body} onPointerMove={track} onPointerLeave={()=>keep(false)}>
      <div className="rim" onPointerDown={move} onWheel={e=>windowOp(e.deltaY>0?'zoom_out':'zoom_in')}>
        {agentActive&&<i className="prism-rim" aria-hidden="true"/>}
        {agentActive&&<i className="prism-border-beam" aria-hidden="true"/>}
      </div>
      {!d.host.child&&!d.sheet&&!d.reviewing&&<button aria-label="从右缘滑入抽屉" title="向左滑动打开抽屉" className="edge-tab"
        onPointerDown={e=>{
          if(e.button===0){slide.current=e.clientX;e.currentTarget.setPointerCapture(e.pointerId)}
        }}
        onPointerMove={e=>{
          if(slide.current!==undefined&&e.clientX<=slide.current-12){
            slide.current=undefined
            sheet(d.presented?'apps':'connect')
          }
        }}
        onLostPointerCapture={()=>slide.current=undefined}
        onClick={()=>sheet(d.presented?'apps':'connect')}><i/></button>}
      <div className="display">
        <Screen/>
        <Drawer/>
      </div>
      {!d.sheet&&!d.reviewing&&<button className="capsule-trigger" aria-label="显示悬浮胶囊"
        tabIndex={hot?-1:0} onFocus={()=>set(true)} onBlur={e=>{if(!(e.relatedTarget as Element|null)?.closest('.capsule'))leave()}}/>}
      <Capsule hot={hot} keep={keep}/>
      {!d.host.studio&&<Grips/>}
      {!d.host.studio&&<Dock/>}
    </m.div>
  </div>
}
