// SPDX-License-Identifier: Apache-2.0
import {useEffect,useId,useRef,useState} from 'react'
import {agents,brands,call,defaults,display,label,localTime,message,operable,phases,profiles,routes,same,screenKey,targetOf} from './api'
import type {Layout,Theme} from './workspace'
import * as m from 'motion/react-m'
import {Segments,useStill} from './transition'
import {transitionFor} from './motion'
import type {Agent,Checkup,Device,Target} from './api'
import {Action,AppMark,Icon} from './art'
import {Pet} from './Pets'
import type {Glyph} from './art'
import {compact,connect,disconnected,discover,get,keypress,navigate,select,sheet,showTutorial,useDesk,windowOp} from './desk'
import type {Page,Sheet} from './desk'
import {DemoControls,ResumeUnit} from './Drawer'
import {AgentBar,move} from './Handset'
import {VideoReadout} from './Screen'


const nav:[Page,Glyph,string][]=[['overview','studio','工作台'],['guide','health','设备体检'],['pair','qr','无线配对'],['config','mcp','MCP 配置'],['audit','replay','审计回放']]
export function Titlebar({layout,theme}:{layout:Layout;theme:Theme}){
  const {host,live,page,presented,sheet,reviewing,surface}=useDesk()
  const primary=page==='overview'&&presented&&!sheet&&!reviewing&&!surface?.busy&&!surface?.human
  return <header className="titlebar" onPointerDown={move}>
    <Action name="window" data-guide="menu" hint={layout.rail?'展开侧栏':'折叠侧栏'} onClick={layout.toggle} aria-pressed={!layout.rail||layout.peek}/>
    <AppMark size={28}/><h1>NaiWa <span>Studio</span></h1>
    <span className="demo-label">{host.demo?'离线演示':'真机模式'}</span>
    <div className="spring"/>
    <span className="secure"><Icon name="lock" size={14}/>{live?'本机连接':'服务已断开'}</span>
    <Action name={theme.dark?'sun':'moon'} hint={theme.dark?'切换至浅色':'切换至曜石深色'} onClick={theme.toggle}/>
    <Action name="help" hint="帮助与新手教程" onClick={()=>showTutorial()}/>
    <button className={'to-compact '+(primary?'primary':'soft')} data-guide="compact" title="收起工作台 · Alt + S" onClick={compact}><Icon name="phone" size={16}/>收起工作台</button>
    <i className="rule"/>
    <Action name="pin" hint="窗口置顶" aria-pressed={host.pinned} onClick={()=>windowOp('pin')}/>
    <Action name="minus" hint="最小化窗口" onClick={()=>windowOp('minimize')}/>
    <Action name="close" hint="关闭应用" className="danger" onClick={()=>windowOp('close')}/>
  </header>
}
function Unit({row,i,leave}:{row:Device;i:number;leave:()=>void}){
  const d=useDesk()
  const panes=d.snapshot.panes.filter(p=>p.device===row.device)
  const surface=d.snapshot.surfaces.find(s=>s.device===row.device&&s.online&&!s.child)
  const hasChild=d.snapshot.surfaces.some(s=>s.device===row.device&&s.child)
  const handoff=d.snapshot.handoffs.includes(row.device)
  const selected=d.target?.device===row.device
  const viewing=panes.some(p=>d.snapshot.surfaces.some(s=>same(s,p)&&s.online))
  const closed=selected?disconnected(d):[true,false].some(virtual=>disconnected(d,{device:row.device,virtual}))
  const text=handoff?'已接管':viewing?'可观看':row.state!=='device'?'待授权':closed?'镜像已断开':surface?'在线 · 可连接':'设备在线'
  function choose(){
    leave()
    const target=panes.find(p=>same(p,d.target))??panes[0]
    if(!target&&surface&&d.host.demo){
      const {codec,profile,fps,route}=surface
      void connect({...targetOf(surface),codec,profile,fps,route})
    }else select(target??(surface?targetOf(surface):{device:row.device,virtual:!hasChild&&row.route!=='secure'}))
  }
  return <button className={'device tone-'+i%4} aria-pressed={selected} disabled={d.busy}
    title={label(row)+' · '+text} aria-label={label(row)+' · '+text} onClick={choose}>
    <span className="device-case"><i/>{i+1}</span>
    <span className="device-id"><b>{brands[row.brand]||'Android'} <span>{row.device}</span></b>
      <small>{routes[row.route]} · {text}</small>
    </span>
    <i className={'online-dot '+(handoff?'hold':viewing?'on':'')} title={text}/>
  </button>
}
export function Sidebar({layout}:{layout:Layout}){
  const d=useDesk()
  const still=useStill()
  const navId=useId()
  const [looking,busy]=useState(false)
  const rows=d.devices.slice()
  for(const s of d.snapshot.surfaces)
    if(!rows.some(r=>s.device===r.device))rows.push({device:s.device,brand:'generic',route:s.route,state:'device'})
  const held=d.snapshot.handoffs
  const leave=()=>layout.show(false)
  function go(page:Page){leave();void navigate(page)}
  return <>
    {layout.peek&&<button aria-label="收起浮动侧栏" className="side-shade" onClick={leave}/>}
    <m.aside className={'sidebar'+(layout.peek?' peek':layout.overlay?' absent':layout.rail?' folded':'')}
      layout={!still&&!layout.overlay} layoutDependency={layout.rail} style={{originX:0}}
      initial={still?false:{opacity:0}}
      animate={{opacity:1}} transition={transitionFor(still)}>
      <nav>
        {nav.map(([page,icon,title])=><button key={page} title={title} aria-label={title} data-guide={page}
          aria-current={page===d.page?'page':undefined}
          onClick={()=>go(page)}>
          {page===d.page&&<m.i aria-hidden="true" className="nav-selection" layoutId={still?undefined:navId}
            style={{borderRadius:20}} transition={transitionFor(still)}/>}
          <Icon name={icon} size={18}/><span>{title}</span></button>)}
      </nav>
      <div className="device-head row"><span>设备</span><small>{rows.length}</small><div className="spring"/>
        <Action name="refresh" data-guide="devices" hint="刷新设备列表" size={15} disabled={looking} className={looking?'turning':''}
          onClick={async()=>{busy(true);await discover();busy(false)}}/></div>
      <div className="devices scroll">
        {rows.map((row,i)=><Unit key={row.device} row={row} i={i} leave={leave}/>)}
        {!rows.length&&<button className="soft wide" onClick={discover} aria-label="发现本机设备"><Icon name="search"/><span>发现本机设备</span></button>}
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
  return <div role="group" aria-label="镜像工具" className="studio-tools frost">
    {actions.map(([id,icon,title,keys])=><button key={id} data-guide={id} aria-pressed={id===current}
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
  return <div className="preview-heading row">
    <i className={'online-dot '+(d.presented?'on':'')}/>
    <strong>{device?brands[device.brand]||'Android':'设备预览'}</strong>
    <span>{d.target?.device}</span>
    {d.presented&&(s?.busy||s?.human)&&!d.reviewing&&!d.sheet?<AgentBar/>:<span className="live-label">{d.presented?(s?.human?'已接管':s?.busy?'协作中':controls):
      d.busy?'连接中':disconnected(d)?'镜像已断开':d.pane?'等待视频':device?.state==='device'?'设备在线':device?'待授权':'未连接'}</span>}
    <div className="spring"/>
    {s&&<span className="profile">{s.codec==='h265'?'H.265':'H.264'} · {profiles[s.profile]}</span>}
    <Action name="more" hint="镜像设置" onClick={()=>sheet('connect')} size={18}/>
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
    {target&&<div className="preview-commands row between">
      <Segments data-guide="screens" role="group" aria-label="镜像屏幕">
        {[false,true].map(v=><button key={String(v)} disabled={d.busy||v&&(primaryOnly||inChild)}
          title={v&&primaryOnly?'Companion 仅支持主屏':v&&inChild?'独立屏已在应用窗口中打开':display(v)}
          aria-pressed={v===target.virtual} onClick={()=>pick(v)}>{display(v)}</button>)}
      </Segments>
      {d.pane?<div className="system-keys row frost" data-guide="navigation">
        <Action name="back" hint="返回" disabled={!interactive} onClick={()=>keypress('back')}/>
        <Action name="home" hint="主页" disabled={!interactive} onClick={()=>keypress('home')}/>
        <Action name="recent" hint="最近任务" disabled={!interactive} onClick={()=>keypress('recent')}/>
      </div>:<button className="primary" disabled={d.busy||device&&device.state!=='device'||target.virtual&&(primaryOnly||inChild)}
        onClick={()=>open(target)}>{disconnected(d)?'重新连接':'查看'}{display(target.virtual)}</button>}
      {d.presented&&s?<VideoReadout key={s.video.stream}/>:<small>{d.busy?'正在连接':'待连接'}</small>}
    </div>}
    {!target&&<div className="preview-empty row">
      <button className="primary" onClick={discover}><Icon name="usb" size={16}/>发现设备</button>
      <button className="soft" onClick={()=>navigate('pair')}><Icon name="qr" size={16}/>无线配对</button>
    </div>}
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
        <div><b>{loading?'正在体检':!rows.length?'连接前体检':n+' / 6 项可用'}</b>
          <small>{rows.length?rows.some(r=>r.status==='blocked')?'存在受限项目':(6-n)+' 项待核验':'只读检查'}</small>
        </div>
        <div className="spring"/>
        <button className="soft" disabled={!target||loading} onClick={run}><Icon name="refresh" size={14}/>{rows.length?'重新体检':'开始体检'}</button>
      </div>
      {error&&<p role="alert" className="amber">{error}</p>}
      <div className="check-grid">{rows.map(r=><button key={r.name} title={r.detail} onClick={()=>navigate('guide',r.name)} className={r.status}>
        <Icon name={good(r.status)?'check':r.status==='unknown'?'minus':'alert'} size={15}/>{checkLabels[r.name]||r.name}
      </button>)}</div>
    </>}
  </section>
}

function Lane({agent:a}:{agent:Agent}){
  const steps=Array.from({length:Math.min(a.steps,12)},(_,i)=>a.steps-Math.min(a.steps,12)+i+1)
  return <button className={'lane '+a.phase} onClick={()=>navigate('audit',a.task)} title="查看该任务的审计记录">
    <Pet client={a.client} size={36}/>
    <span className="lane-data">
      <span className="row"><b>{agents[a.client]}</b><small>{a.device} · {display(a.virtual)}</small><span className="spring"/><em>{phases[a.phase]}</em></span>
      <span className="progress">{steps.map(step=><span title={step===a.steps?a.action:'步骤 '+step} key={step}/>)}
        <small>{a.steps} 步</small></span>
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
      d.next=Math.max(300,Math.min(layout.limit,Math.round(d.width+d.x-e.clientX)))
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
  return <>
    <Divider layout={layout}/>
    <m.aside className="inspector scroll" initial={still?false:{transform:'translateX(12px)',opacity:0}}
        animate={{transform:'translateX(0px)',opacity:1}} transition={transitionFor(still)}>
      <section className="inspector-part lanes">
        <div className="row between part-title"><h2>协作任务 <span>{d.snapshot.agents.length}</span></h2>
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
          <button className="text-btn" data-guide="policy" onClick={()=>navigate('settings')}>{d.snapshot.approval_mode==='strict'?'严格模式':'极速直通'}<Icon name="right" size={13}/></button>
        </div>
        <div className="row"><span className="safe-mark"><Icon name="shield" size={18}/></span>
          <div><b>{d.surface?.human?'本设备由你接管':d.snapshot.pending.length?d.snapshot.pending.length+' 项待审批':'没有待审批的操作'}</b>
            <small>{d.snapshot.approval_mode==='strict'?'新请求将在这里显示，30 秒内有效':'支付页对 Agent 黑屏并禁止操作'}</small></div>
        </div>
        <div className="safety-key row between" data-guide="handoff"><span><Icon name="hand" size={16}/>随时接管当前设备</span><kbd>F8</kbd></div>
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
