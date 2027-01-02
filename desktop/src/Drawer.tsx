// SPDX-License-Identifier: Apache-2.0
import {useEffect,useLayoutEffect,useRef,useState} from 'react'
import type {ReactNode} from 'react'
import {agents,call,defaults,describeQuality,direct,display,label,localTime,message,operable,phases,planReconnect,profiles,routes,same,screenKey,targetOf,verifyReconnect} from './api'
import * as m from 'motion/react-m'
import {exitTransition,transitionFor} from './motion'
import {Segments,useStill} from './transition'
import {useAppearance} from './workspace'
import {Files} from './Files'
import type {Application,Options,Pane,ReconnectPlan,Route,Scenario} from './api'
import {Action,AppMark,Icon} from './art'
import {Family} from './Pets'
import {ThemeGrid} from './ThemePicker'
import type {Glyph} from './art'
import {agentName,clearRecovery,connect,context,discover,discoveryLabel,get,inputTimes,navigate,openApp,petMode,preference,refresh,rehearse,release,resume,resumeKey,setLiveDrag,sheet,supportsLiveDrag,toast,transfer,useDesk,viewMain,warn,windowOp,wirelessReview} from './desk'
import type {Sheet,StopReview} from './desk'

export function Switch({on,change,children,disabled}:{on:boolean;change:()=>void;children:ReactNode;disabled?:boolean}){
  return <button type="button" role="switch" disabled={disabled} aria-checked={on} className="switch" onClick={change}>{children}<span/></button>
}
export function Choices<T extends string|boolean|number>({values,value,change,label,unavailable}:{values:[T,string][];value:T;change:(v:T)=>void;label:string;unavailable?:T}){
  return <Segments role="group" aria-label={label}>{values.map(([v,text])=>
    <button type="button" key={String(v)} disabled={v===unavailable} aria-pressed={v===value} onClick={()=>change(v)}>{text}</button>)}</Segments>
}
export function DemoControls(){
  const d=useDesk()
  const team=d.snapshot.surfaces.some(s=>s.busy)
  const noRequest=d.surface?.demo_view?.package==='org.example.calculator'
  const options:[Scenario,Glyph,string][]=[
    team?['stop','pause','停止演示']:['team','agent','多机协作'],
    ['review','shield','发起审批'],['handoff','hand','交给我'],
  ]
  return <><div className="demo-controls">
    {options.map(([action,icon,text])=><button key={action} className="soft"
      disabled={d.busy||!!d.reviewing||action==='review'&&noRequest||action!=='stop'&&d.snapshot.handoffs.includes(d.target?.device||'')}
      onClick={()=>rehearse(action)}><Icon name={icon} size={15}/>{text}</button>)}
  </div>{noRequest&&<p>演示审批请先打开 Notes 或 Reader。</p>}</>
}
type ConnectionReview={kind:'close';pane:Pane;epoch?:number;owners:number;stream?:string}|{kind:'change';plan:ReconnectPlan}|{kind:'stop';target:StopReview}

export function Settings(){
  const d=useDesk()
  const theme=useAppearance()
  const s=d.surface
  const times=inputTimes()
  const [device,setDevice]=useState(d.target?.device||'')
  const [route,setRoute]=useState<Route>('auto')
  const [opts,update]=useState({...defaults,profile:s?.profile??defaults.profile,codec:s?.codec??defaults.codec,
    fps:s?.fps??defaults.fps,virtual:d.target?.virtual??false})
  const [confirm,ask]=useState<ConnectionReview>()
  const wireless=!!d.pane&&!d.host.child&&(s?.route==='secure'||s?.route==='wifi')
  const stop=confirm?.kind==='stop'?confirm.target:null
  const reviewBox=useRef<HTMLDivElement>(null)
  async function reviewStop(){
    if(d.page!=='overview'){
      await navigate('overview')
      sheet('connect')
      return
    }
    const target=wirelessReview()
    if(!target)return warn(Error(!d.presented?'no_frame':'wireless_in_use'))
    ask({kind:'stop',target})
  }
  const patch=(p:Partial<Options>)=>{ask(undefined);update(o=>({...o,...p}))}
  const searching=d.discovery==='scanning'
  const [switching,saveMode]=useState(false)
  const [installing,install]=useState(false)
  const [installStatus,showInstall]=useState('')
  const usb=s?.online&&s.route==='usb'&&!s.virtual&&!!d.pane&&direct(s)
  const {remote,disabled_tools:disabled}=d.snapshot
  async function pushCompanion(){
    if(installing||!usb||d.host.demo||d.host.child)return
    if(d.page!=='overview'){
      await navigate('overview')
      sheet('connect')
      return
    }
    const target=context()
    if(!target||!same(target,s))return warn(Error('no_frame'))
    install(true)
    showInstall('正在安装，请留意手机上的系统提示。')
    try{
      const result=await call('install_companion',target)
      if(!result.installed)throw Error('companion_install_unknown')
      showInstall('已安装。请在手机上打开 NaiWa Companion。')
      toast('Companion 已安装到 '+target.device)
    }catch(e){showInstall(message(e));warn(e)}
    finally{install(false)}
  }
  const match=d.devices.find(row=>row.device===device)
  const eligible=d.devices.filter(row=>route==='auto'||row.route===route)
  const picked=eligible.find(row=>row.device===device)??
    eligible.find(row=>row.physical&&row.physical===match?.physical)
  const selected=picked??(!device?eligible[0]:undefined)
  const destination=selected?.device||''
  const mainOnly=route==='secure'||(picked??eligible[0])?.route==='secure'
  const old=d.snapshot.panes.find(p=>p.device===destination&&p.virtual===opts.virtual)
  const options={device:destination,...opts,route}
  // A confirmation names the original pane, epoch and holder count, never the
  // current selection after a refresh, reconnect, or switch to another display.
  function matches(review:ConnectionReview){
    const live=get()
    if(review.kind==='change')return same(review.plan.pane,options)&&verifyReconnect(live.snapshot,review.plan)
    const target=review.kind==='stop'?review.target:review.pane
    const pane=live.pane
    if(!pane||pane.pane!==target.pane||!same(pane,target))return false
    if(review.kind==='close'){
      const surf=live.snapshot.surfaces.find(x=>same(x,pane))
      if(surf&&(surf.epoch!==review.epoch||(surf.owners??1)!==review.owners||surf.video?.stream!==review.stream))return false
    }
    return true
  }
  const stale=!!confirm&&!matches(confirm)
  useLayoutEffect(()=>{
    if(stale){ask(undefined);return}
    if(confirm)reviewBox.current?.scrollIntoView({block:'nearest',behavior:'instant'})
  },[confirm,stale])
  function apply(){
    const decision=planReconnect(d.snapshot,options)
    if(decision.kind==='blocked'){ask(undefined);warn(Error(decision.reason));return}
    if(decision.kind==='confirm')return ask({kind:'change',plan:decision.plan})
    ask(undefined)
    void connect(options)
  }
  async function scan(){
    ask(undefined)
    const rows=await discover()
    if(!rows.find(r=>r.device===device))setDevice(rows[0]?.device||'')
  }
  function dialog(where:'close'|'change'){
    if(confirm?.kind!==where||stale)return null
    const review=confirm
    const pane=review.kind==='change'?review.plan.pane:review.pane
    const destroysVirtual=review.kind==='change'?review.plan.destroysVirtual:pane.virtual
    return <div className="confirm" role="alert" ref={reviewBox}><p>{pane.device} · {display(pane.virtual)}<br/>
      {review.kind==='change'&&<>{describeQuality(review.plan.previous)} → {describeQuality(review.plan.options)}<br/></>}
      {where==='close'?'只断开本窗口的镜像。':'更换画质或帧率需要断开并重新连接此屏幕。'}
      {where==='close'&&wireless&&'不会请求停止无线，配对保留。'}
      {destroysVirtual&&'独立屏应用可能退出，请先保存进度。'}</p>
      <div className="row"><button className="soft" onClick={()=>ask(undefined)}>取消</button>
      <button className="primary" disabled={d.busy||searching} onClick={e=>{
        if(!e.isTrusted)return
        ask(undefined)
        if(!matches(review))return warn(Error('target_changed'))
        if(review.kind==='close')void release(review.pane)
        else void connect(review.plan.options,review.plan)
      }}>确认{where==='close'?'断开':'重连'}</button></div></div>
  }
  return <div className="settings-form">
    <section>
      <div className="row between"><h3>连接设备</h3>
        <button className="text-btn" disabled={!d.live||searching} onClick={scan}><Icon name="refresh" size={13}/>{searching?'正在查找':'发现设备'}</button>
      </div>
      {d.devices.length?<select aria-label="连接设备" value={device} onChange={e=>{setDevice(e.target.value);setRoute('auto');ask(undefined)}}>
        {d.devices.map(row=><option key={row.device} value={row.device}>{label(row)} · {routes[row.route]} · {discoveryLabel(d,row)}</option>)}
      </select>:<p role="status">{discoveryLabel(d)}。连接数据线后点击「发现设备」，或进入无线配对。</p>}
      {selected&&selected.state!=='device'&&<p className="amber" role="status">{discoveryLabel(d,selected)}。
        {selected.state==='unauthorized'||selected.state==='authorizing'?'请解锁手机并允许 USB 调试，再重新查找。':'请检查设备连接后重新查找。'}</p>}
      <Choices label="连接方式" values={Object.entries(routes) as [Route,string][]} value={route} change={v=>{setRoute(v);ask(undefined)}}/>
      {!!device&&!destination?<p className="amber">未找到对应线路，请改选设备或连接方式。</p>:
        mainOnly?<p className={opts.virtual?'amber':''}>{opts.virtual?'Companion 仅支持主屏，请选择手机主屏。':'Companion 使用双向 TLS，仅支持手机主屏。'}</p>:
        <p className="route-help">{route==='auto'?'优先使用 USB。已登记 Companion 可选双向 TLS。':
          route==='usb'?'使用已授权的数据链路。请在手机上核对电脑指纹。':'仅连接已配对的 Android 无线调试服务。'}</p>}
      <Choices label="目标屏幕" values={[[false,'手机主屏'],[true,'独立屏']]} value={opts.virtual} unavailable={mainOnly?true:undefined} change={virtual=>patch({virtual})}/>
      {!opts.virtual&&!d.host.demo&&<p className="amber">主屏会显示手机当前画面，请注意隐私。</p>}
    </section>
    <section>
      <h3>画质</h3>
      <Choices label="画质" values={Object.entries(profiles) as [Options['profile'],string][]} value={opts.profile} change={profile=>patch({profile})}/>
      <details className="advanced"><summary>高级编码参数 · {opts.codec==='h264'?'H.264':'H.265'} · {opts.fps} fps</summary>
      <div className="row quality">
        <Choices label="编码" values={[['h264','H.264'],['h265','H.265']]} value={opts.codec} change={codec=>patch({codec})}/>
        <Choices label="帧率上限" values={[[60,'60'],[90,'90'],[120,'120']]} value={opts.fps} change={fps=>patch({fps})}/>
        <small>fps</small>
      </div>
      <p>优先硬件解码。帧率为请求上限，实际值取决于设备与解码器。</p>
      {times&&<p>当前输入往返 · 最近 {times.count} 次<br/>P50 {times.median} ms · P95 {times.p95} ms</p>}
      </details>
      <button className="primary wide" disabled={!d.live||selected?.state!=='device'||d.busy||searching||(opts.virtual&&mainOnly)}
        onClick={apply}>{d.busy?'连接中…':old?'应用连接设置':'连接'+display(opts.virtual)}</button>
      {dialog('change')}
      {d.reconnectRecovery&&d.reconnectRecovery.device===destination&&<div className="confirm" role="alert" data-testid="drawer-reconnect-recovery">
        <p>{d.reconnectRecovery.device} · {display(d.reconnectRecovery.virtual)} 重连失败<br/>
          {d.reconnectRecovery.reason}{d.reconnectRecovery.destroyedVirtual?'（原独立屏已关闭）':''}<br/>
          原配置：{describeQuality(d.reconnectRecovery.previous)}</p>
        <div className="row">
          <button type="button" className="primary" disabled={d.busy} onClick={()=>{
            const prev=d.reconnectRecovery!.previous
            clearRecovery?.()
            void connect(prev)
          }}>按原配置重连</button>
          {d.reconnectRecovery.virtual&&<button type="button" className="soft" disabled={d.busy} onClick={()=>{
            const prev=d.reconnectRecovery!.previous
            clearRecovery?.()
            void connect({...prev,virtual:false})
          }}>查看主屏</button>}
        </div>
      </div>}
      <div className={wireless?'row wireless-actions':'row'}>
        <button className="soft" onClick={()=>navigate('pair')}>{!wireless&&<Icon name="qr" size={15}/>}无线配对</button>
        <button className="soft" disabled={!d.pane||d.busy||searching} onClick={()=>{
          if(!d.pane)return
          const surf=d.snapshot.surfaces.find(x=>same(x,d.pane))
          ask({kind:'close',pane:d.pane,epoch:surf?.epoch,owners:surf?.owners??1,stream:surf?.video?.stream})
        }}>{wireless?'断开镜像':'断开当前镜像'}</button>
        {wireless&&<button className="soft" disabled={d.busy||!s?.online} onClick={reviewStop}
          title={d.page==='overview'?'停止当前无线':'返回当前镜像核对并停止无线'}>停止无线</button>}
      </div>
      {dialog('close')}
      {!d.host.demo&&!d.host.child&&<div className="companion-install">
        <button className="soft wide" disabled={!usb||d.busy||installing||!same(s,old)}
          onClick={e=>{if(e.isTrusted)void pushCompanion()}}>
          <Icon name="usb" size={16}/>{installing?'正在安装…':d.page==='overview'?'一键安装 Companion':'回到镜像安装 Companion'}
        </button>
        <p role="status">{installStatus||(s&&usb&&same(s,old)?'将本机签名包安装到 '+s.device+'。':'请先连接要安装的 USB 主屏。')}</p>
      </div>}
      {wireless&&stop&&<div className="confirm" ref={reviewBox} role="alert">
        <p>停止当前无线 · {stop.device}<br/>{stop.route==='secure'
          ?'结束手机上的本次 Companion 投屏和监听，保留配对。'
          :'断开本机到这台手机的无线调试连接，使用它的其他程序也会中断。手机上的无线调试开关和配对保留。'}
          {stop.virtual&&'独立屏应用可能退出，请先保存进度。'}</p>
        <div className="row"><button className="soft" onClick={()=>ask(undefined)}>取消</button>
          <button className="primary" disabled={d.busy} onClick={e=>{
            if(!e.isTrusted)return
            ask(undefined)
            if(d.pane)void release(d.pane,stop)
          }}>确认停止</button></div>
      </div>}
    </section>
    <section>
      <h3>Agent 操作权限</h3>
      <Switch on={d.snapshot.approval_mode==='strict'} disabled={switching||!d.live} change={async()=>{
        const mode=d.snapshot.approval_mode==='strict'?'payments-only':'strict'
        saveMode(true)
        try{
          const reply=await call('approval_mode',{mode})
          refresh()
          toast(reply.approval_mode==='strict'?'已开启严格审批':'已恢复默认审批，敏感操作仍需确认')
        }catch(e){warn(e)}finally{saveMode(false)}
      }}>严格模式</Switch>
      <p>{d.snapshot.approval_mode==='strict'?'长按、编辑键和目标不明确的操作也需要逐次确认。':'发送、删除、支付等敏感操作及跨应用组件需要逐次确认。'}
        密码和支付 PIN 对 Agent 始终隐藏且禁止操作。前台按 F8 立即冻结新派发并作废旧租约。</p>
    </section>
    <section>
      <h3>外观</h3>
      <ThemeGrid theme={theme} compact/>
      <Switch on={d.reduce} change={()=>preference('reduce')}>减少动画</Switch>
    </section>
    <section>
      <h3>窗口与陪伴</h3>
      <Family/>
      <Switch on={d.host.pinned} change={()=>windowOp('pin')}>窗口置顶</Switch>
      <Choices label="奶蛙浮条" values={[['auto','跟随任务'],['always','常显'],['never','隐藏']]}
        value={d.hidden?'never':d.keepPets?'always':'auto'} change={petMode}/>
      {!d.host.studio&&<div className="row"><button className="soft" onClick={()=>windowOp('dock_left')}>贴左侧</button>
        <button className="soft" onClick={()=>windowOp('dock_right')}>贴右侧</button></div>}
    </section>
    <section>
      <h3>Muse 与 MCP</h3>
      <button className="soft wide" onClick={()=>navigate('config')}><Icon name="mcp" size={15}/>本机客户端配置</button>
      <p>本机支持 stdio 和回环 HTTP。MuseLink 可复用 Codex、Claude 或 agy 的配置。</p>
      <details className="muse-origin">
        <summary>云端直连 · {remote?.enabled?remote.verified?'自检通过 · '+remote.port:'未通过自检':'未开启'}</summary>
        <p>在启动终端提供远程密钥，使用真实模式参数 <code>-RemotePort 8787 -RemoteHost phone.example.com</code>。将专用端口经 Tailscale 或 Cloudflare 转发到你的域名，在 Muse Custom Connector 中配置同一密钥。</p>
        <p>移除远程参数后重启即可关闭。仅对外提供 Android 手机工具。</p>
      </details>
      {!!disabled?.length&&<p>已禁用工具 · {disabled.join('、')}</p>}
    </section>
    <section>
      <button className="soft wide" onClick={()=>windowOp('close')}><Icon name="power" size={15}/>隐藏到系统托盘</button>
    </section>
  </div>
}

function Apps(){
  const d=useDesk()
  const [query,change]=useState('')
  const [version,update]=useState(0)
  const requested=useRef(0)
  const [composing,compose]=useState(false)
  const request=useRef(Promise.resolve())
  const [failure,fail]=useState('')
  const [apps,set]=useState<Application[]>([])
  const [note,noteSet]=useState('')
  const s=d.surface
  const id=s?screenKey(s):''
  useEffect(()=>{
    if(!s?.online||!d.pane||composing)return
    let live=true
    noteSet('正在查找…')
    const timer=setTimeout(()=>{
      request.current=request.current.then(async()=>{
        if(!live)return
        try{
          const refresh=requested.current!==version
          requested.current=version
          const result=await call('apps',{...targetOf(s),query,...(refresh?{refresh:true}:{})})
          if(live){set(result.apps);noteSet(result.apps.length?'':'没有匹配的应用')}
        }catch(e){if(live){set([]);noteSet(message(e))}}
      })
    },query?210:0)
    return ()=>{live=false;clearTimeout(timer)}
  },[id,query,version,d.pane?.pane,s?.online,composing])
  if(!s?.online||!d.pane)return <button className="soft wide" onClick={()=>sheet('connect')}>连接设备后查看应用</button>
  async function launch(pkg:string,separate=false){
    if(d.busy||composing||!d.presented||!operable(s))return
    fail('')
    const error=await openApp(pkg,separate)
    if(error)fail(error)
  }
  return <>
    <div className="row"><label className="search"><Icon name="search" size={16}/><input type="search" maxLength={80} aria-label="搜索应用"
      placeholder="搜索应用或包名" value={query} onChange={e=>{fail('');change(e.target.value)}}
      onCompositionStart={()=>compose(true)} onCompositionEnd={()=>compose(false)}
      onKeyDown={e=>{if(!e.nativeEvent.isComposing&&e.key==='Enter'&&apps.length&&!note&&!failure&&!e.repeat&&operable(s))launch(apps[0].package)}}/></label>
      <Action name="refresh" hint="刷新应用" onClick={()=>update(v=>v+1)}/></div>
    <div className="row between list-heading"><small>{display(s.virtual)} · {apps.length} 个应用</small>
      {s.capabilities?.control==='blocked'?<small>仅可观看</small>:!direct(s)?<button className="text-btn" onClick={()=>transfer(s.device,true)}>接管本设备</button>:
        <small>{s.virtual?'当前独立屏':s.route==='secure'?'Companion 主屏':'点击应用在当前屏打开'}</small>}
    </div>
    {d.busy&&<p role="status">正在核对应用所在屏幕，请稍候…</p>}
    {failure&&<div className="launch-error scroll" role="alert">
      <p>{failure}</p>
      <div className="row between">
        {s.virtual&&<button className="soft" disabled={d.busy} onClick={viewMain}>仅查看手机主屏</button>}
        <button className="text-btn" onClick={()=>fail('')}>知道了</button>
      </div>
    </div>}
    <div className="app-results scroll" key={id+':'+query+':'+version}>
    {s.route==='secure'&&s.capabilities?.control!=='available'&&<p>请在手机 Companion 中允许操控主屏，确认无障碍服务已开启，再复查设备能力。文件授权可单独设置。</p>}
    {note?<p>{note}</p>:apps.map(({package:pkg,name},i)=>{
      const disabled=!operable(s)||!d.presented||d.busy
      return <div className="app-row" key={pkg}>
        <button className="launch-here" disabled={disabled} aria-label={'在当前屏打开 '+name}
          title={'在当前屏打开 '+name} onClick={()=>launch(pkg)}>
          <span className={'app-symbol tone-'+i%4}>{Array.from(name)[0]}</span>
          <span><bdi>{name}</bdi><small title={pkg}>{pkg}</small></span>
        </button>
        <button className="open-separate" disabled={disabled||s.virtual||s.route==='secure'}
          aria-label={'另开独立桌面窗口 '+name} onClick={()=>launch(pkg,true)}
          title={s.virtual?'请从主屏另开窗口':s.route==='secure'?'Companion 不支持独立屏':'另开独立桌面窗口 '+name}>
          <Icon name="open" size={14}/><span>独立窗口</span>
        </button>
      </div>
    })}
    {s.virtual&&<p>这里是独立屏。切回主屏后，可另开应用窗口。</p>}
    {s.route==='secure'&&<p>Companion 提供主屏镜像，独立窗口请用 USB。</p>}
    </div>
  </>
}
export function ResumeUnit({device}:{device:string}){
  const d=useDesk()
  const name=agentName(d.snapshot,device)
  const action=name?'恢复 '+device:'结束接管 '+device
  const next=name?name+' 将重新观察本设备':'恢复空闲直控'
  return <button key={resumeKey(device,d.snapshot)} className="soft wide resume-unit" disabled={d.busy} aria-label={action} title={action+' · '+next}
    onClick={e=>{if(e.isTrusted)void resume(device,d.snapshot)}}>
    <Icon name="play" size={14}/><span>{action}<small>{next}</small></span>
  </button>
}
function Activity(){
  const d=useDesk()
  return <div className="activity">
    <Choices label="奶蛙浮条" values={[['auto','跟随任务'],['always','常显'],['never','隐藏']]}
      value={d.hidden?'never':d.keepPets?'always':'auto'} change={petMode}/>
    {d.snapshot.handoffs.length>0&&<><h3>接管中的设备</h3>
      {d.snapshot.handoffs.map(device=><ResumeUnit key={device} device={device}/>)}</>}
    {d.host.demo&&<><h3>本机演示</h3><DemoControls/></>}
    <h3>任务记录</h3>
    {d.snapshot.tasks.length===0?<p>暂无 Agent 操作</p>:d.snapshot.tasks.slice().reverse().map(t=>
      <button className="audit-link" key={t.task} onClick={()=>navigate('audit',t.task)}>
        <Icon name="document" size={15}/><span>{agents[t.client]||'Agent'} · {t.device}<small>{localTime(t.time)} · {t.steps} 步</small></span>
        <small>{t.storage_failed?'记录失败':phases[t.phase]}</small><Icon name="right" size={13}/>
      </button>)}
  </div>
}
const shortcuts=[
  ['立即接管本设备','F8 · 协作时点屏'],
  ['手机键盘 / 桌面焦点','F6'],
  ['返回 / 主屏','Esc · 右键 / 中键'],['主屏 / 最近任务','Alt + H / R'],['熄屏 / 亮屏','Alt + O / + Shift'],
  ['复制选区 / 粘贴','Ctrl + C / V'],['全选 / 换行','Ctrl + A / Shift + Enter'],
  ['展开 / 收起 Studio','Alt + S'],['置顶 / 抽屉','Alt + P / D'],['快捷键 / 奶蛙','Alt + K / M'],
  ['缩放 / 还原','Ctrl + ± / 0'],['移动机身','Alt + 拖动'],['窗口大小','拖动边角'],
  ['缩放机身','Ctrl + 滚轮'],['快速短滑','Alt + 滚轮'],
  ['移动接管条','上下拖动'],['目录传输','拖入 / 按住拖出'],
]
export function Shortcuts(){
  const d=useDesk(),features=d.surface?.capabilities
  const available=shortcuts.filter(([key])=>{
    if(key.startsWith('熄屏'))return features?.power
    if(key.startsWith('全选'))return features?.shortcuts
    if(key.startsWith('目录'))return features?.files
    return true
  })
  return <div className="shortcuts"><h3>快捷键与手势</h3><p>空闲时可直接操控。协作时点画面接管本设备，再点目标。仅可复制已核实的选区。</p>
    {supportsLiveDrag(d)&&<>
      <Switch on={d.liveDrag} change={()=>setLiveDrag(!d.liveDrag,d)}>实时拖动（试验）</Switch>
      <p>仅本次连接有效。拖动会增加控制流量，取消时手机仍可能收到抬手动作。</p>
    </>}
    {available.map(([what,how])=><div key={what} className="row between"><span>{what}</span><kbd>{how}</kbd></div>)}
  </div>
}
const tabs:[Sheet,string,Glyph][]=[['apps','应用','apps'],['files','文件','folder'],['connect','连接','settings'],['activity','动态','activity']]
export function Drawer(){
  const d=useDesk()
  const panel=useRef<HTMLDivElement>(null)
  const still=useStill()
  const drag=useRef<{id:number;start:number}>()
  const [previous,remember]=useState<Sheet>('')
  const shown=d.sheet||previous
  useLayoutEffect(()=>{
    if(d.sheet||d.reviewing||still)remember(d.sheet)
    const el=panel.current
    drag.current=undefined
    if(!el)return
    el.inert=!d.sheet
    delete el.dataset.dragging
    if(d.sheet)el.style.transform=''
  },[d.sheet,d.reviewing,d.visible,still])
  function release(id:number,y?:number){
    const el=panel.current,held=drag.current
    if(!el||held?.id!==id)return
    drag.current=undefined
    delete el.dataset.dragging
    if(y!==undefined&&y-held.start>42)sheet('')
    else el.style.transform=''
  }
  if(!shown||d.reviewing||!d.visible)return null
  const transition=d.sheet||still?transitionFor(still):exitTransition
  return <m.div className={'drawer-shade'+(!d.sheet?' leaving':'')} onClick={e=>{if(d.sheet&&e.target===e.currentTarget)sheet('')}}
    initial={still?false:{opacity:0}} animate={{opacity:d.sheet?1:0}} transition={transition}
    onAnimationComplete={()=>{if(!get().sheet)remember('')}}>
    <m.div className={'drawer drawer-'+shown} role="dialog" aria-label="设备抽屉"
      data-testid="phone-drawer" data-sheet={shown}
      layout={still?false:'position'} layoutDependency={shown}
      initial={still?false:{transform:'translateY(56px)'}}
      animate={{transform:d.sheet?'translateY(0px)':'translateY(56px)'}}
      transition={transition}>
      <div className="drawer-inner" ref={panel}>
      <div className="drawer-top">
      <div className="pull" onPointerDown={e=>{
        const el=panel.current
        if(!el||!e.isPrimary||e.button!==0)return
        const offset=new DOMMatrixReadOnly(getComputedStyle(el).transform).m42
        drag.current={id:e.pointerId,start:e.clientY-offset}
        el.dataset.dragging='true'
        el.style.transform='translateY('+offset+'px)'
        e.currentTarget.setPointerCapture(e.pointerId)
      }} onPointerMove={e=>{
        if(drag.current?.id!==e.pointerId||!panel.current)return
        panel.current.style.transform='translateY('+Math.max(0,e.clientY-drag.current.start)+'px)'
      }} onPointerUp={e=>release(e.pointerId,e.clientY)}
        onPointerCancel={e=>release(e.pointerId)}
        onLostPointerCapture={e=>release(e.pointerId)}><i/></div>
      <div className="row drawer-head">
        <AppMark size={20}/><b>NaiWa Phone</b>
        <Action name="keyboard" hint="快捷键" onClick={()=>sheet('keys')} size={15}/>
        <Action name="close" hint="收起抽屉" onClick={()=>sheet('')} size={15}/>
      </div>
      <Segments as="nav" aria-label="设备工具">{tabs.map(([key,title,icon])=><button key={key} aria-pressed={key===shown} onClick={()=>sheet(key)}><Icon name={icon} size={13}/>{title}</button>)}</Segments>
      </div>
      <div className="drawer-content scroll" key={shown}>
        {shown==='apps'?<Apps key={d.pane?.pane}/>:shown==='connect'?<Settings/>:shown==='files'?<Files/>:shown==='activity'?<Activity/>:<Shortcuts/>}
      </div>
      </div>
    </m.div>
  </m.div>
}
