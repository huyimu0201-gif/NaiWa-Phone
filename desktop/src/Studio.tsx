// SPDX-License-Identifier: Apache-2.0
import {useEffect,useId,useLayoutEffect,useRef,useState} from 'react'
import {agents,brands,call,defaults,display,label,localTime,message,operable,phases,profiles,routes,same,screenKey,targetOf} from './api'
import type {Layout,Theme} from './workspace'
import * as m from 'motion/react-m'
import {Segments,useStill} from './transition'
import {transitionFor} from './motion'
import type {Agent,Checkup,Device,Target} from './api'
import {Action,AppMark,Icon} from './art'
import {ActivityHeatmap} from './ActivityHeatmap'
import {DynamicIsland} from './DynamicIsland'
import {RollingNumber} from './NumberRoll'
import {usePointerPrism} from './optics'
import {Pet,StudioPetPerch} from './Pets'
import {ThemePopoverButton} from './ThemePicker'
import type {Glyph} from './art'
import {backgroundPending,compact,connect,disconnected,discover,discoveryLabel,emergencyDevice,get,keypress,navigate,openReview,select,sheet,showTutorial,useDesk,windowOp} from './desk'
import type {Page,Sheet} from './desk'
import {DemoControls,ResumeUnit} from './Drawer'
import {AgentBar,move} from './Handset'
import {VideoReadout} from './Screen'


const nav:[Page,Glyph,string][]=[['overview','studio','工作台'],['playbooks','book','任务剧本'],['guide','health','设备体检'],['pair','qr','无线配对'],['config','mcp','MCP 配置'],['audit','replay','审计回放']]
export function Titlebar({layout,theme}:{layout:Layout;theme:Theme}){
  const {host,live,page,presented,sheet,reviewing,surface}=useDesk()
  const primary=page==='overview'&&presented&&!sheet&&!reviewing&&!surface?.busy&&!surface?.human
  return <header className="titlebar" onPointerDown={move}>
    <div className="titlebar-left row">
      <Action name="window" data-guide="menu" hint={layout.rail?'展开侧栏':'折叠侧栏'} onClick={layout.toggle}
        aria-pressed={!layout.rail||layout.peek} aria-expanded={layout.overlay?layout.peek:!layout.rail} aria-controls="studio-sidebar"/>
      <AppMark size={26}/><h1>NaiWa <span>Studio</span></h1>
      <span className="demo-label">{host.demo?'离线演示':'真机模式'}</span>
    </div>
    <DynamicIsland theme={theme}/>
    <div className="titlebar-right row">
      <span className="secure"><Icon name="lock" size={13}/>{live?'本机连接':'服务已断开'}</span>
      <ThemePopoverButton theme={theme}/>
      <Action name="help" hint="帮助与新手教程" onClick={()=>showTutorial()}/>
      <button className={'to-compact '+(primary?'primary':'soft')} data-guide="compact" title="收起工作台 · Alt + S" onClick={compact}><Icon name="phone" size={16}/><span>收起工作台</span></button>
      <i className="rule"/>
      <Action name="pin" hint="窗口置顶" aria-pressed={host.pinned} onClick={()=>windowOp('pin')}/>
      <Action name="minus" hint="最小化窗口" onClick={()=>windowOp('minimize')}/>
      <Action name="close" hint="隐藏到系统托盘" className="danger" onClick={()=>windowOp('close')}/>
    </div>
  </header>
}
function Unit({row,i,leave,hovered,hoverId,onHover}:{row:Device;i:number;leave:()=>void;hovered:boolean;hoverId:string;onHover:(id:string)=>void}){
  const d=useDesk()
  const still=useStill()
  const panes=d.snapshot.panes.filter(p=>p.device===row.device)
  const surface=d.snapshot.surfaces.find(s=>s.device===row.device&&s.online&&!s.child)
  const pending=d.snapshot.pending.find(p=>p.device===row.device)
  const handoff=d.snapshot.handoffs.includes(row.device)
  const selected=d.target?.device===row.device
  const viewing=panes.some(p=>d.snapshot.surfaces.some(s=>same(s,p)&&s.online))
  const closed=selected?disconnected(d):[true,false].some(virtual=>disconnected(d,{device:row.device,virtual}))
  const text=pending?'待审批':handoff?'已接管':viewing?'可观看':row.state!=='device'?discoveryLabel(d,row):closed?'镜像已断开':surface?'在线 · 可连接':'设备在线'
  function choose(){
    leave()
    if(pending){openReview(pending);return}
    const target=panes.find(p=>same(p,d.target))??panes[0]
    if(!target&&surface&&d.host.demo){
      const {codec,profile,fps,route}=surface
      void connect({...targetOf(surface),codec,profile,fps,route})
    }else select(target??(surface?targetOf(surface):{device:row.device,virtual:false}))
  }
  return <button className={'device prism-surface prism-ripple tone-'+i%4+(pending?' has-pending':'')} aria-pressed={selected} disabled={d.busy}
    title={label(row)+' · '+text} aria-label={label(row)+' · '+text}
    onPointerEnter={e=>{if(!still&&e.pointerType!=='touch')onHover(row.device)}}
    onFocus={e=>{if(!still&&e.currentTarget.matches(':focus-visible'))onHover(row.device)}}
    onClick={choose}>
    {!still&&hovered&&!selected&&<m.i aria-hidden="true" className="device-hover-spot" layoutId={hoverId}
      style={{borderRadius:12}} transition={transitionFor(still)}/>}
    <span className="device-case"><i/>{i+1}</span>
    <span className="device-id"><b>{brands[row.brand]||'Android'} <span>{row.device}</span></b>
      <small className="state-in" key={text}>{routes[row.route]} · {text}</small>
    </span>
    {pending&&<span className="device-pending-badge" data-testid={'sidebar-pending-'+row.device}>待批</span>}
    <i className={'online-dot '+(pending||handoff?'hold':viewing?'on':'')} title={text}/>
  </button>
}
export function Sidebar({layout}:{layout:Layout}){
  const d=useDesk()
  const still=useStill()
  const navId=useId()
  const navHoverId=useId()
  const devHoverId=useId()
  const looking=d.discovery==='scanning'
  const [hoveredNav,setHoveredNav]=useState<Page|null>(null)
  const [hoveredDev,setHoveredDev]=useState<string|null>(null)
  const rows=d.devices.slice()
  for(const s of d.snapshot.surfaces)
    if(!rows.some(r=>s.device===r.device))rows.push({device:s.device,brand:'generic',route:s.route,state:'device'})
  const held=d.snapshot.handoffs
  const opener=useRef<HTMLElement|null>(null)
  const restoreFocus=useRef(false)
  const wasPeeking=useRef(false)
  useLayoutEffect(()=>{
    if(layout.peek&&!wasPeeking.current){
      const active=document.activeElement
      opener.current=active instanceof HTMLElement&&!active.classList.contains('phone-ime')
        ? active
        : document.querySelector<HTMLElement>('.titlebar [data-guide="menu"]')
    }else if(!layout.peek&&wasPeeking.current&&restoreFocus.current){
      restoreFocus.current=false
      const target=opener.current?.isConnected&&!opener.current.closest('[inert]')
        ? opener.current
        : document.querySelector<HTMLElement>('.titlebar [data-guide="menu"]')
      target?.focus({preventScroll:true})
    }
    wasPeeking.current=layout.peek
  },[layout.peek])
  useEffect(()=>{
    if(!layout.peek)return
    const onKey=(e:KeyboardEvent)=>{
      if(!e.isTrusted||e.isComposing||e.key!=='Escape'||e.altKey||e.ctrlKey||e.metaKey)return
      if(document.querySelector('.titlebar [aria-haspopup=dialog][aria-expanded=true]'))return
      const now=get()
      if(now.reviewing||now.tutorial||now.sheet||document.querySelector('.local-confirm[open]'))return
      e.preventDefault()
      e.stopPropagation()
      restoreFocus.current=true
      layout.show(false)
    }
    window.addEventListener('keydown',onKey,true)
    return ()=>window.removeEventListener('keydown',onKey,true)
  },[layout.peek,layout.show])
  const leave=()=>layout.show(false)
  function go(page:Page){leave();void navigate(page)}
  return <>
    {(layout.peek||layout.overlay)&&<button aria-label="收起浮动侧栏" className="side-shade" aria-hidden={!layout.peek} disabled={!layout.peek} onClick={leave}/>}
    <m.aside id="studio-sidebar" className={'sidebar'+(layout.peek?' peek':layout.overlay?' absent':layout.rail?' folded':'')}
      {...(layout.overlay&&!layout.peek?{inert:''}:{})}
      layout={!still&&!layout.overlay} layoutDependency={layout.rail} style={{originX:0}}
      initial={still?false:{opacity:0}}
      animate={{opacity:1}} transition={transitionFor(still)}>
      <nav onPointerLeave={()=>setHoveredNav(null)}
        onBlur={e=>{if(!e.currentTarget.contains(e.relatedTarget as Node|null))setHoveredNav(null)}}>
        {nav.map(([page,icon,title])=><button key={page} title={title} aria-label={title} data-guide={page}
          className="prism-surface prism-ripple"
          aria-current={page===d.page?'page':undefined}
          onPointerEnter={e=>{if(!still&&e.pointerType!=='touch')setHoveredNav(page)}}
          onFocus={e=>{if(!still&&e.currentTarget.matches(':focus-visible'))setHoveredNav(page)}}
          onClick={()=>go(page)}>
          {!still&&hoveredNav===page&&page!==d.page&&<m.i aria-hidden="true" className="nav-hover-spot" layoutId={navHoverId}
            style={{borderRadius:12}} transition={transitionFor(still)}/>}
          {page===d.page&&<m.i aria-hidden="true" className="nav-selection" layoutId={still?undefined:navId}
            style={{borderRadius:12}} transition={transitionFor(still)}/>}
          <Icon name={icon} size={18}/><span>{title}</span></button>)}
      </nav>
      <div className="device-head row"><span>设备</span><small>{!rows.length&&d.discovery!=='complete'?discoveryLabel(d):<RollingNumber value={rows.length}/>}</small><div className="spring"/>
        <Action name="refresh" data-guide="devices" hint="刷新设备列表" size={15} disabled={!d.live||looking} className={looking?'turning':''}
          onClick={discover}/></div>
      <div className="devices scroll" onPointerLeave={()=>setHoveredDev(null)}
        onBlur={e=>{if(!e.currentTarget.contains(e.relatedTarget as Node|null))setHoveredDev(null)}}>
        {rows.map((row,i)=><Unit key={row.device} row={row} i={i} leave={leave}
          hovered={hoveredDev===row.device} hoverId={devHoverId} onHover={setHoveredDev}/>)}
        {!rows.length&&<button className="soft wide" disabled={!d.live||looking} onClick={discover} aria-label="发现本机设备"><Icon name="search"/><span>发现本机设备</span></button>}
        {held.map(device=><ResumeUnit key={device} device={device}/>)}
      </div>
      <button className="add-device" aria-label="添加无线设备" onClick={()=>go('pair')}><Icon name="plus" size={16}/><span>添加无线设备</span></button>
      {(!layout.rail||layout.peek)&&d.page==='overview'&&<Health key={d.target&&screenKey(d.target)} target={d.target}/>}
      <div className="sidebar-foot"><button data-guide="settings" title="偏好设置" aria-label="偏好设置" aria-current={d.page==='settings'?'page':undefined} onClick={()=>go('settings')}>
        <Icon name="settings" size={17}/><span>偏好设置</span></button></div>
    </m.aside>
  </>
}

const actions:[Sheet,Glyph,string,string][]=[
  ['apps','apps','应用','Alt + D'],['files','folder','文件',''],
  ['connect','settings','连接',''],['keys','keyboard','快捷键','Alt + K'],
]
export function StudioTools(){
  const {sheet:current}=useDesk()
  return <div role="group" aria-label="镜像工具" className="studio-tools frost prism-surface">
    {actions.map(([id,icon,title,keys])=><button key={id} data-guide={id} className="prism-surface" aria-pressed={id===current}
      aria-label={'打开'+title} title={title+(keys?' · '+keys:'')}
      onClick={()=>sheet(id===current?'':id)}>
      <Icon name={icon} size={19}/><span>{title}</span>
    </button>)}
  </div>
}

export function WorkspaceHeader(){
  const d=useDesk(),s=d.surface
  const device=d.devices.find(x=>x.device===d.target?.device)
  const controls=s?.route==='secure'&&s.capabilities?.control!=='available'
    ?s.capabilities?.control==='blocked'?'仅可观看 · 手机未授权操控':'可观看 · 操控待核验':'可直接操控'
  const orbState=d.presented?(s?.busy&&!s?.human?'active':s?.human?'handoff':'ready'):'idle'
  const status=d.presented?(s?.human?'已接管':s?.busy?'协作中':controls):
    d.busy?'连接中':disconnected(d)?'镜像已断开':d.pane?'等待视频':
      discoveryLabel(d,device)
  return <div className="preview-heading row">
    <i className="prism-orb prism-orb--sm" data-orb-state={orbState} aria-hidden="true"/>
    <strong>{device?brands[device.brand]||'Android':'设备预览'}</strong>
    <span className="state-in" key={d.target?.device}>{d.target?.device}</span>
    {d.presented&&(s?.busy||s?.human)&&!d.reviewing&&!d.sheet?<AgentBar/>:
      <span className="live-label state-in" key={'status-'+status}>{status}</span>}
    <div className="spring"/>
    {s&&<span className="profile">{s.codec==='h265'?'H.265':'H.264'} · {profiles[s.profile]}</span>}
    <Action name="more" hint="镜像设置" onClick={()=>sheet('connect')} size={18}/>
  </div>
}
function StageQuickStart(){
  const d=useDesk()
  const prism=usePointerPrism<HTMLElement>()
  const device=d.devices.find(row=>row.device===d.target?.device)
  const ready=d.live&&device?.state==='device'
  return <div className="quickstart-wrap">
    <div className="quickstart-mascot" aria-hidden="true">
      <img src="./naiwa-hero-idle.webp" alt="" width="112" height="112" draggable={false}/>
    </div>
    <section className="quickstart-card frost prism-surface" data-testid="stage-quickstart" aria-label="快速连接" {...prism}>
      <div className="quickstart-head">
        <span className="quickstart-icon" aria-hidden="true"><Icon name="phone" size={16}/></span>
        <div>
          <h3>{ready?'设备已就绪':device?discoveryLabel(d,device):'连接一台 Android 设备'}</h3>
          <small>USB 或局域网无线 · 仅本机回环</small>
        </div>
      </div>
      <ol className="quickstart-steps">
        <li><b>1</b><span>手机开启「USB 调试」，用数据线连接电脑</span></li>
        <li><b>2</b><span>在手机上允许本机的调试授权</span></li>
        <li><b>3</b><span>选择设备，打开镜像</span></li>
      </ol>
      <div className="quickstart-actions">
        {ready
          ? <button type="button" className="primary" disabled={d.busy} onClick={()=>sheet('connect')}><Icon name="settings" size={15}/>连接设置</button>
          : <button type="button" className="primary" disabled={d.busy} onClick={discover}><Icon name="usb" size={15}/>发现设备</button>}
        <button type="button" className="soft" onClick={()=>navigate('pair')}><Icon name="qr" size={15}/>无线配对</button>
        <button type="button" className="soft" onClick={()=>navigate('guide')}><Icon name="health" size={15}/>设备体检</button>
      </div>
      <small className="quickstart-note">本次服务有任务后，这里会改为显示任务记录。</small>
    </section>
  </div>
}
export function StageIdleHeatmap(){
  const d=useDesk()
  if(!d.host.studio||d.pane||d.presented)return null
  if(d.snapshot.tasks.length===0)return <div className="stage-idle-card is-quickstart">
    <StageQuickStart/>
  </div>
  return <div className="stage-idle-card">
    <ActivityHeatmap tasks={d.snapshot.tasks} variant="stage"/>
  </div>
}
export function WorkspaceFooter(){
  const d=useDesk(),s=d.surface
  const target=d.target
  const device=d.devices.find(row=>row.device===target?.device)
  const primaryOnly=(s?.route??device?.route)==='secure'
  const inChild=d.snapshot.surfaces.some(row=>row.device===target?.device&&row.virtual&&row.child)
  function pick(virtual:boolean){
    if(!target)return
    select({device:target.device,virtual})
  }
  function open(t:Target){
    const active=get().snapshot.surfaces.find(s=>same(s,t))
    void connect({...defaults,...(active&&{codec:active.codec,profile:active.profile,fps:active.fps}),...targetOf(t),route:'auto'})
  }
  const interactive=operable(s)&&d.presented
  return <div className="preview-foot">
    <div className="preview-foot-dock frost prism-surface">
      <StudioPetPerch/>
      {target?<div className="preview-commands row between">
        <Segments data-guide="screens" role="group" aria-label="镜像屏幕">
          {[false,true].map(v=><button key={String(v)} disabled={d.busy||v&&(primaryOnly||inChild)}
            title={v&&primaryOnly?'Companion 仅支持主屏':v&&inChild?'独立屏已在应用窗口中打开':display(v)}
            aria-pressed={v===target.virtual} onClick={()=>pick(v)}>{display(v)}</button>)}
        </Segments>
        {d.pane?<div className="system-keys row" data-guide="navigation">
          <Action name="back" hint="返回" disabled={!interactive} onClick={()=>keypress('back')}/>
          <Action name="home" hint="主页" disabled={!interactive} onClick={()=>keypress('home')}/>
          <Action name="recent" hint="最近任务" disabled={!interactive} onClick={()=>keypress('recent')}/>
        </div>:<button className="primary" disabled={d.busy||device&&device.state!=='device'||target.virtual&&(primaryOnly||inChild)}
          onClick={()=>open(target)}>{disconnected(d)?'重新连接':'查看'}{display(target.virtual)}</button>}
        {d.presented&&s?<VideoReadout key={s.video.stream}/>:<small>{d.busy?'正在连接':'待连接'}</small>}
      </div>:<div className="preview-empty row">
        <button className="primary" onClick={discover}><Icon name="usb" size={16}/>发现设备</button>
        <button className="soft" onClick={()=>navigate('pair')}><Icon name="qr" size={16}/>无线配对</button>
      </div>}
    </div>
  </div>
}
export const checkLabels:Record<string,string>={adb:'设备连接',video:'视频编码',virtual_display:'独立屏',touch:'触控权限',unicode:'文字输入',accessibility:'控件读取',secure:'加密连接',transport:'传输通道'}
export const outcomes={observed:'已验证',available:'可用',unknown:'待核验',blocked:'受限'}
export const good=(value:string)=>value==='available'||value==='observed'
export function useCheck(target?:Target){
  const d=useDesk()
  const [result,set]=useState<Checkup>()
  const [loading,load]=useState(false)
  const [error,fail]=useState('')
  const [count,inc]=useState(0)
  const requestFor=useRef<string>()
  const id=target&&screenKey(target)
  const paused=!!target&&d.snapshot.handoffs.includes(target.device)
  useEffect(()=>{
    const byUser=requestFor.current===id
    requestFor.current=undefined
    if(!target||paused||(!d.host.demo&&!byUser)||!d.live){load(false);return}
    let current=true
    load(true);fail('')
    call('checkup',targetOf(target)).then(r=>{if(current)set(r)},e=>{if(current)fail(message(e))})
      .finally(()=>{if(current)load(false)})
    return ()=>{current=false}
  },[id,paused,count,d.live,d.host.demo])
  return {result:same(result,target)?result:undefined,loading:loading&&!paused,error,paused,
    run:()=>{requestFor.current=id;inc(n=>n+1)}}
}
function Health({target}:{target?:Target}){
  const {result,loading,error,paused,run}=useCheck(target)
  const rows=result?.checks||[]
  const n=rows.filter(x=>good(x.status)).length
  return <section className="health">
    <div className="row between part-title"><h2>设备能力</h2><button className="text-btn" onClick={()=>navigate('guide')}>体检详情<Icon name="right" size={13}/></button></div>
    {paused?<div className="muted-box">人工接管中，体检已暂停</div>:<>
      <div className="summary row">
        <div><b>{loading?'正在体检':!rows.length?'连接前体检':<><RollingNumber value={n}/> / {rows.length} 项可用</>}</b>
          <small>{rows.length?rows.some(r=>r.status==='blocked')?'存在受限项目':(rows.length-n)+' 项待核验':'只读检查'}</small>
        </div>
        <div className="spring"/>
        <button className={loading?'soft turning':'soft'} aria-busy={loading} disabled={!target||loading} onClick={run}><Icon name="refresh" size={14}/>{rows.length?'重新体检':'开始体检'}</button>
      </div>
      {error&&<p role="alert" className="amber">{error}</p>}
      <div className="check-grid">{rows.map(r=><button key={r.name} title={r.detail} onClick={()=>navigate('guide',r.name)} className={r.status}>
        <Icon key={r.status} name={good(r.status)?'check':r.status==='unknown'?'minus':'alert'} size={15}/>{checkLabels[r.name]||r.name}
      </button>)}</div>
    </>}
  </section>
}

function Lane({agent:a}:{agent:Agent}){
  const steps=Array.from({length:Math.min(a.steps,12)},(_,i)=>a.steps-Math.min(a.steps,12)+i+1)
  return <button className={'lane '+a.phase} onClick={()=>navigate('audit',a.task)} title="查看该任务的审计记录">
    <Pet client={a.client} size={36}/>
    <span className="lane-data">
      <span className="row"><b>{agents[a.client]}</b><small>{a.device} · {display(a.virtual)}</small><span className="spring"/><em key={a.phase} className="state-in">{phases[a.phase]}</em></span>
      <span className="progress">{steps.map(step=><span title={step===a.steps?a.action:'步骤 '+step} key={step}/>)}
        <small><RollingNumber value={a.steps} suffix=" 步"/></small></span>
    </span>
  </button>
}

function Divider({layout}:{layout:Layout}){
  const drag=useRef<{id:number;x:number;width:number;next:number}>()
  const [active,mark]=useState(false)
  return <div className={'splitter'+(active?' dragging':'')} role="separator" aria-label="任务栏宽度" tabIndex={0}
    aria-orientation="vertical" aria-valuemin={300} aria-valuemax={layout.limit} aria-valuenow={layout.inspector}
    onKeyDown={e=>{
      if(!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return
      e.preventDefault()
      layout.save(e.key==='Home'?300:e.key==='End'?400:layout.inspector+(e.key==='ArrowLeft'?4:-4))
    }}
    onDoubleClick={()=>layout.save(360)}
    onPointerDown={e=>{
      if(e.button!==0||!e.isPrimary)return
      e.currentTarget.setPointerCapture(e.pointerId)
      drag.current={id:e.pointerId,x:e.clientX,width:layout.inspector,next:layout.inspector}
      mark(true)
    }}
    onPointerMove={e=>{
      const d=drag.current
      if(!d||d.id!==e.pointerId)return
      const width=Math.max(300,Math.min(layout.limit,Math.round(d.width+d.x-e.clientX)))
      if(width===d.next)return
      d.next=width
      e.currentTarget.closest('main')?.style.setProperty('--inspector',d.next+'px')
    }}
    onLostPointerCapture={()=>{
      const d=drag.current
      drag.current=undefined
      if(d)layout.save(d.next)
      mark(false)
    }}/>
}
export function Inspector({layout}:{layout:Layout}){
  const d=useDesk(),still=useStill()
  const tasks=[...d.snapshot.tasks].sort((a,b)=>b.time.localeCompare(a.time)).slice(0,4)
  const bgPending=backgroundPending(d)
  const f8Device=emergencyDevice(d)
  return <>
    <Divider layout={layout}/>
    <m.aside className="inspector scroll" initial={still?false:{transform:'translateX(12px)',opacity:0}}
        animate={{transform:'translateX(0px)',opacity:1}} transition={transitionFor(still)}>
      <section className="inspector-part lanes">
        <div className="row between part-title"><h2>协作任务 <span><RollingNumber value={d.snapshot.agents.length}/></span></h2>
          <button className="text-btn" onClick={()=>navigate('audit')}>查看回放<Icon name="right" size={13}/></button></div>
        {d.snapshot.agents.map(a=><Lane key={a.task} agent={a}/>)}
        {!d.snapshot.agents.length&&<div className="lane-empty">
          <span className="empty-mark"><Icon name="layers" size={22}/></span>
          <div><b>暂无活动任务</b><p>{d.host.demo?'点击「多机协作」，试用四台演示设备。':'连接 AI 客户端后，在这里查看任务进度。'}</p></div>
        </div>}
        {d.host.demo&&<div className="demos"><DemoControls/></div>}
      </section>
      <section className="inspector-part safety">
        <div className="row between part-title"><h2>操作审批</h2>
          <button className="text-btn" data-guide="policy" onClick={()=>navigate('settings')}>{d.snapshot.approval_mode==='strict'?'严格模式':'默认审批'}<Icon name="right" size={13}/></button>
        </div>
        <div className={'safety-card prism-surface row'+(d.snapshot.pending.length?' has-pending':'')}><span className="safe-mark"><Icon name="shield" size={18}/></span>
          <div><b>{d.snapshot.pending.length?<RollingNumber value={d.snapshot.pending.length} suffix=" 项待审批"/>:d.surface?.human?'本设备由你接管':'没有待审批的操作'}</b>
            <small>{bgPending.length?'其他设备待审批不会打断当前操控，点击下方切换复核':d.snapshot.approval_mode==='strict'?'新请求将在这里显示，30 秒内有效':'密码始终禁止，其余敏感操作需确认'}</small></div>
        </div>
        {bgPending.length>0&&<div className="safety-pending-list" data-testid="inspector-bg-pending">
          {bgPending.map(req=><button key={req.id} type="button" className="safety-pending-item prism-surface row between"
            disabled={d.busy} onClick={()=>openReview(req)}>
            <span><b>{req.device}</b> · {display(req.virtual)}<small>{req.operation}{req.target?' · '+req.target:''}</small></span>
            <em>切换复核</em>
          </button>)}
        </div>}
        <div className="safety-key prism-surface row between" data-guide="handoff"><span><Icon name="hand" size={16}/>{f8Device?'随时接管 '+f8Device:'随时接管当前设备'}</span><kbd>F8</kbd></div>
      </section>
      <section className="inspector-part recent-audit">
        <div className="row between part-title"><h2>最近审计</h2>
          <button className="text-btn" onClick={()=>navigate('audit')}>全部记录<Icon name="right" size={13}/></button></div>
        {!tasks.length&&<p>任务开始后，可在这里回看操作和审批记录。</p>}
        {tasks.map(t=><button className={'recent '+t.phase} key={t.task} onClick={()=>navigate('audit',t.task)}>
          <span><time>{localTime(t.time)}</time> <b>{agents[t.client]||'Agent'}</b></span>
          <span className="device-ref">{t.device}</span>
          <em>{phases[t.phase]||t.steps+' 步'}</em>
        </button>)}
      </section>
      <button className="studio-welcome" aria-label="一分钟上手" onClick={()=>showTutorial()}>
        <img src="./studio.webp" alt="" width="96" height="64" draggable={false}/>
        <span><b>一分钟上手</b><small>打开新手教程</small></span>
        <Icon name="next" size={17}/>
      </button>
    </m.aside>
  </>
}
