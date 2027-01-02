// SPDX-License-Identifier: Apache-2.0
import {useSyncExternalStore} from 'react'
import {agents, call, defaults, direct, display, empty, message, planReconnect, same, screenKey, targetOf, verifyReconnect} from './api'
import type {Authority, Bound, Device, Edge, Host, Input, Key, Options, Pane, Point, Prompt, ReconnectPlan, Scenario, Status, Target, WindowAction, Surface, WirelessStop} from './api'
import type {PaintedFrame} from './video'
import {mapPoint} from './video'
import {beforeResize, finishResize, prepareResize} from './motion'

export type Page = 'overview'|'playbooks'|'pair'|'config'|'audit'|'guide'|'settings'
export type Sheet = 'apps'|'files'|'connect'|'activity'|'keys'|''
export type Choice = 'hidden'|'reduce'
export interface ReconnectRecovery {
  device:string
  virtual:boolean
  previous:Options
  attempted:Options
  reason:string
  destroyedVirtual:boolean
}
export interface State {
  host:Host
  visible:boolean
  live:boolean
  initialized:boolean
  tutorial:boolean
  devices:Device[]
  discovery:'idle'|'scanning'|'complete'|'error'
  disconnected:ReadonlySet<string>
  target?:Target
  snapshot:Status
  surface?:Surface
  pane?:Pane
  reviewing?:Prompt
  reconnectRecovery?:ReconnectRecovery
  page:Page
  sheet:Sheet
  busy:boolean
  moving:boolean
  presented:boolean
  ratio:number
  notice:string
  fault:string
  task?:string
  hidden:boolean
  keepPets:boolean
  reduce:boolean
  poweredOff:boolean
  liveDrag:boolean
}

function setting(name:Choice|'keepPets'){
  try {return localStorage.getItem('naiwa.ui.'+name)==='1'}catch{return false}
}
const listeners=new Set<()=>void>()
let explicitReviewId:string|undefined
let returnTarget:Target|undefined
let state:State={
  host:{demo:false,pinned:false,studio:false},visible:!document.hidden,live:false,initialized:false,tutorial:false,
  devices:[],discovery:'idle',disconnected:new Set(),snapshot:empty,page:'overview',sheet:'',busy:false,moving:false,
  presented:false,ratio:9/16,notice:'',fault:'',hidden:setting('hidden'),keepPets:setting('keepPets'),reduce:setting('reduce'),poweredOff:false,liveDrag:false,
}
export function supportsLiveDrag(d:State){
  const s=d.surface
  return !!(d.live&&d.pane&&s?.online&&s.video.stream&&s.route==='secure'&&s.capabilities?.touch)
}
function sameConnection(a:State,b:State){
  return same(a.surface,b.surface)&&a.pane?.pane===b.pane?.pane&&
    a.surface?.video.stream===b.surface?.video.stream
}
export function setLiveDrag(enabled:boolean,shown=state){
  if(!supportsLiveDrag(state)||!sameConnection(shown,state))return
  publish({liveDrag:enabled})
}
function publish(change:Partial<State>){
  const next={...state,...change}
  if(next.snapshot.panes!==state.snapshot.panes){
    const closed=new Set(next.disconnected)
    for(const p of state.snapshot.panes)closed.add(screenKey(p))
    for(const p of next.snapshot.panes)closed.delete(screenKey(p))
    // Don't keep an unbounded history of devices that have left this session.
    next.disconnected=new Set([...closed].slice(-64))
  }
  // Keep background device approvals decoupled from the currently viewed device's
  // active manual control. Only promote a request to `reviewing` when it belongs
  // to the active device or was explicitly opened by the owner.
  if(explicitReviewId&&!next.snapshot.pending.some(p=>p.id===explicitReviewId)){
    explicitReviewId=undefined
    returnTarget=undefined
  }
  const activeDevice=next.host.child?.device??next.target?.device
  const localPending=activeDevice?next.snapshot.pending.filter(p=>p.device===activeDevice):[]
  const explicit=explicitReviewId?next.snapshot.pending.find(p=>p.id===explicitReviewId):undefined
  if(explicit){
    next.reviewing=explicit
  }else if(localPending.length){
    // Keep the same request selected until it goes away. Never reuse a press on the next one.
    next.reviewing=localPending.find(p=>p.id===state.reviewing?.id)
      ??localPending.find(p=>same(p,next.target))
      ??localPending[0]
  }else{
    next.reviewing=undefined
  }
  if(next.reviewing||!next.host.studio||next.page!=='overview'||next.sheet)next.tutorial=false
  if(next.reviewing){
    next.sheet=''
    if(next.snapshot.panes.some(p=>same(p,next.reviewing))){
      next.target=targetOf(next.reviewing)
      next.page='overview'
    }
  }
  if(next.reconnectRecovery&&next.snapshot.panes.some(p=>same(p,next.reconnectRecovery)))
    next.reconnectRecovery=undefined
  next.pane=next.snapshot.panes.find(p=>same(p,next.target))
  next.surface=next.snapshot.surfaces.find(p=>same(p,next.target))
  const previous=state.surface
  if(!next.visible||!next.live||!next.pane||!next.surface?.online||
      previous?.video.stream!==next.surface?.video.stream||
      (frame&&frame.generation<next.surface.video.generation)){
    next.presented=false
    frame=undefined
  }else if(frame){
    // A new keyframe and its matching status can arrive in either order. Do
    // not label fresh pixels with a previous app or expose a stale review.
    next.presented=frame.generation===next.surface.video.generation
  }
  if(previous?.video.stream!==next.surface?.video.stream) next.poweredOff=false
  if(next.liveDrag&&(!supportsLiveDrag(next)||!sameConnection(state,next)))next.liveDrag=false
  if(!next.presented || next.reviewing || previous?.epoch!==next.surface?.epoch ||
      previous?.busy!==next.surface?.busy || state.pane?.pane!==next.pane?.pane ||
      previous?.display!==next.surface?.display || previous?.route!==next.surface?.route ||
      previous?.video.generation!==next.surface?.video.generation ||
      state.sheet!==next.sheet || state.tutorial!==next.tutorial ||
      state.page!==next.page || state.host.studio!==next.host.studio) invalidateInput()
  if(state.pane?.pane!==next.pane?.pane){typingPausedUntil=0;truncated=false}
  state=next
  if(typing&&!sameEditor(typing))stopTyping()
  for(const update of listeners) update()
}
export const get=()=>state
export const useDesk=()=>useSyncExternalStore(cb=>{listeners.add(cb);return ()=>{listeners.delete(cb)}},get)
export function backgroundPending(d:State=state){
  const activeId=d.reviewing?.id
  return d.snapshot.pending.filter(p=>p.id!==activeId)
}
export function canDeferReview(d:State,q?:Prompt){
  if(!q||d.host.child||!explicitReviewId||explicitReviewId!==q.id)return false
  return !!returnTarget&&returnTarget.device!==q.device
}
export function openReview(request:Prompt){
  if(state.busy||state.host.child)return
  const live=state.snapshot.pending.find(p=>p.id===request.id&&p.device===request.device)
  if(!live){refresh();return toast('此请求已失效')}
  const previous=state.target&&state.target.device!==live.device?targetOf(state.target):undefined
  const hasPane=state.snapshot.panes.some(p=>same(p,live))
  const surface=state.snapshot.surfaces.find(s=>same(s,live)&&s.display===live.display)
  explicitReviewId=live.id
  returnTarget=previous
  if(hasPane||!surface?.child){
    const video=surface?.video
    const ratio=video?.height?video.width/video.height:state.ratio
    publish({target:targetOf(live),page:'overview',sheet:'',tutorial:false,ratio})
  }else{
    publish({sheet:'',tutorial:false})
  }
}
export function deferReview(){
  const q=state.reviewing
  if(!canDeferReview(state,q))return
  const back=returnTarget
  explicitReviewId=undefined
  returnTarget=undefined
  publish(back?{target:back}:{target:state.target})
}
export function clearRecovery(){
  if(state.reconnectRecovery)publish({reconnectRecovery:undefined})
}
// A denied action can leave an agent connected. Conversely, completed lanes
// may stay in the inspector after their physical lease is gone.
function occupied(snapshot:Status,device?:string){
  return snapshot.surfaces.some(s=>s.busy&&(!device||s.device===device))
}
// A remote lease can exist before the owner has discovered a device or opened a pane.
export function agentScreens(d:State){
  if(d.pane||d.host.child||d.reviewing||!d.live)return []
  return d.snapshot.surfaces.filter(s=>s.busy&&!s.child&&(!d.target||same(d.target,s))&&
    d.snapshot.agents.some(a=>a.phase!=='done'&&same(a,s)))
}
export function watchAgent(s:Surface){
  const matches=agentScreens(state)
  const current=matches[0]
  if(matches.length!==1||!current.online||!same(current,s)||current.route!==s.route||
    current.epoch!==s.epoch||current.video.stream!==s.video.stream)return
  const {device,virtual,profile,codec,fps,route}=current
  return connect({device,virtual,profile,codec,fps,route})
}
export function agentName(snapshot:Status,device:string,withScreen=false){
  if(!occupied(snapshot,device))return ''
  // Control is locked across the device. Label the actual leases, even when
  // this window shows the other screen, and count separate sessions of one client.
  const active=snapshot.agents.filter(a=>a.device===device&&a.phase!=='done')
  if(!active.length)return ''
  const names=new Set(active.map(a=>agents[a.client]||'Agent'))
  const label=names.size===1?[...names][0]+(active.length>1?' ×'+active.length:''):
    active.length===2?[...names].join('、'):active.length+' 个 Agent'
  if(!withScreen)return label
  const both=active.some(a=>a.virtual!==active[0].virtual)
  return label+' · '+(both?'主屏和独立屏':display(active[0].virtual))
}
export function disconnected(d:State,t=d.target){
  return !!t&&(d.disconnected.has(screenKey(t))||d.snapshot.surfaces.some(s=>same(s,t)&&!s.online))
}
export function showPets(d:State){
  return d.visible&&!d.host.child&&!d.hidden&&(d.keepPets||occupied(d.snapshot))
}
export function petMode(mode:'auto'|'always'|'never'){
  const hidden=mode==='never',keepPets=mode==='always'
  try{
    localStorage.setItem('naiwa.ui.hidden',hidden?'1':'0')
    localStorage.setItem('naiwa.ui.keepPets',keepPets?'1':'0')
  }catch{ /* Session only. */ }
  publish({hidden,keepPets})
}
export function preference(key:Choice){
  if(key==='hidden'){
    const active=occupied(state.snapshot)
    return petMode(showPets(state)?(active?'never':'auto'):(active?'auto':'always'))
  }
  const value=!state[key]
  try{localStorage.setItem('naiwa.ui.'+key,value?'1':'0')}catch{ /* Session only. */ }
  publish({[key]:value})
}
export function toast(text:string){
  publish({notice:text})
}
export const warn=(e:unknown)=>toast(message(e))
export const sheet=(sheet:Sheet)=>{if(!state.reviewing) publish({sheet})}

let introduced=false
export async function showTutorial(auto=false){
  if(state.reviewing||state.moving||state.host.child||state.tutorial)return
  if(auto){
    if(introduced||state.sheet||state.page!=='overview'||occupied(state.snapshot))return
    try{if(localStorage.getItem('naiwa.ui.introduced')==='1')return}catch{ /* Session only. */ }
  }
  if(!state.host.studio||state.page!=='overview')await navigate('overview')
  if(!state.host.studio||state.reviewing||state.page!=='overview')return
  introduced=true
  publish({tutorial:true,sheet:''})
}
export function dismissTutorial(){
  if(!state.tutorial)return
  try{localStorage.setItem('naiwa.ui.introduced','1')}catch{ /* Session only. */ }
  publish({tutorial:false})
}

let timer=0, latest=0, pending=false, pollAgain=false, retiring=false
let failures=0, lastStatus='', activeReview=0, reviewVersion=0
// No video or approval queries on the animation clock. Preserve stable trees on idle snapshots.
async function poll(){
  clearTimeout(timer)
  if(retiring || !state.visible || !state.initialized)return
  if(pending){pollAgain=true;return}
  pending=true
  const request=latest
  try{
    const snapshot=await call('status')
    if(retiring||request!==latest)return
    failures=0
    const stamp=JSON.stringify(snapshot,(key,value)=>
      key==='expires_in'?Math.ceil(value):
        ['frame','age_ms','lag_ms'].includes(key)?undefined:value)
    if(!state.live||stamp!==lastStatus){
      lastStatus=stamp
      publish({snapshot,live:true,fault:''})
    }
  }catch(e){
    if(!retiring&&request===latest){
      failures++
      publish({snapshot:empty,live:false,fault:message(e)})
    }
  }finally{
    pending=false
    if(!retiring&&state.visible){
      const delay=pollAgain?0:failures?Math.min(8000,500*2**failures):
        state.reviewing||state.snapshot.pending.length?350:occupied(state.snapshot)?450:state.surface?1500:2400
      pollAgain=false
      timer=window.setTimeout(poll,delay)
    }
  }
}
export function refresh(){
  if(!state.initialized){
    startupFailures=0
    void start()
    return
  }
  latest++
  void poll()
}

export function discoveryLabel(d:State,row?:Device){
  if(!d.live)return '本机服务未就绪'
  if(row){
    if(row.state==='device')return '设备在线'
    if(row.state==='offline')return '设备离线'
    if(row.state==='unauthorized'||row.state==='authorizing')return '等待手机授权'
    return '设备暂不可用'
  }
  return {idle:'尚未扫描',scanning:'正在查找',complete:'未发现设备',error:'扫描失败'}[d.discovery]
}

export async function discover(){
  if(!state.live||state.discovery==='scanning')return state.devices
  publish({discovery:'scanning'})
  try{
    const {devices}=await call('devices')
    const current=state.target
    const target=current&&(state.pane||devices.some(d=>d.device===current.device))?current:
      devices[0]?{device:devices[0].device,virtual:false}:undefined
    publish({devices,target,discovery:'complete'})
    return devices
  }catch(e){publish({discovery:'error'});warn(e);return state.devices}
}

let starting=false, startupFailures=0
export async function start(){
  if(starting||retiring||!state.visible||state.initialized)return
  starting=true
  window.clearTimeout(timer)
  try{
    const host=await call('host')
    if(retiring||!state.visible)return
    const snapshot=await call('status')
    if(retiring||!state.visible)return
    const firstPane=host.child??snapshot.panes[0]
    publish({host,initialized:true,snapshot,live:true,fault:'',target:firstPane&&targetOf(firstPane)})
    // A production startup must not enumerate ADB devices or open a display implicitly.
    if(host.demo&&!host.child){
      const devices=await discover()
      if(!snapshot.panes.length&&devices.length){
        // Avoid enlarging the small synthetic stream on high DPI displays.
        // Never change a real screen's profile or reconnect on a monitor change.
        const profile=window.devicePixelRatio>1?'detail':defaults.profile
        await connect({...defaults,profile,route:'auto',device:devices[0].device,virtual:false})
      }
    }
    refresh()
  }catch(e){
    if(retiring||!state.visible)return
    publish({fault:message(e),live:false})
    if(startupFailures<3)timer=window.setTimeout(start,500*2**startupFailures++)
  }finally{starting=false}
}

let hostVisible=true
let activeClose:(()=>void)|undefined
export function bindVideo(close?:()=>void){activeClose=close}
function visible(show:boolean){
  if(retiring||state.visible===show)return
  if(!show){
    latest++
    clearTimeout(timer)
    invalidateInput()
    activeClose?.()
    publish({visible:false,snapshot:empty,live:false})
  }else{
    publish({visible:true})
    refresh()
  }
}
function shutdown(){
  retiring=true
  explicitReviewId=undefined
  returnTarget=undefined
  latest++
  clearTimeout(timer)
  invalidateInput()
  frame=undefined
  activeClose?.()
}
window.addEventListener('pagehide',shutdown)
window.addEventListener('naiwa-close',shutdown)
window.addEventListener('naiwa-visibility',e=>{
  hostVisible=(e as CustomEvent<boolean>).detail
  visible(hostVisible&&!document.hidden)
})
window.addEventListener('naiwa-peer',e=>{
  if(retiring||!state.visible||!state.initialized)return
  const detail=(e as CustomEvent<{device:string;authority?:Authority}>).detail
  if(detail?.authority)commitAuthority(detail.device,detail.authority)
  refresh()
})
document.addEventListener('visibilitychange',()=>visible(hostVisible&&!document.hidden))
window.addEventListener('blur',()=>invalidateInput())

export async function windowOp(action:WindowAction,edge?:Edge,aspect?:number){
  const resizing=action==='compact'||action==='studio'
  if(resizing&&state.host.child)return false
  if(resizing)beforeResize()
  try{
    if(action==='studio')await prepareResize()
    const theme=action==='studio'?document.documentElement.dataset.theme as import('./workspace').ThemeId:undefined
    const host=await call('window',{action,edge,aspect,theme})
    if(action==='pin')publish({host:{...state.host,pinned:host.pinned}})
    else if(resizing)
      publish({host,sheet:'',page:'overview'})
    return true
  }catch(e){warn(e);return false}
  finally{
    if(resizing)void finishResize().then(()=>call('window',{action:'painted'})).catch(warn)
  }
}
export async function navigate(page:Page,task?:string){
  if(state.reviewing||state.moving||state.host.child)return
  if(!state.host.studio){
    publish({moving:true,sheet:''})
    const ok=await windowOp('studio')
    publish({moving:false})
    if(!ok)return
  }
  publish({page,sheet:'',task})
}
export async function compact(){
  if(state.reviewing||state.moving)return
  publish({moving:true})
  await windowOp('compact',undefined,state.ratio)
  publish({moving:false})
}
export function select(target:Target){
  if(state.busy||state.reviewing||state.host.child)return
  const screen=state.snapshot.surfaces.find(s=>same(s,target))
  if(screen?.child)return warn(Error('virtual_display_busy'))
  explicitReviewId=undefined
  returnTarget=undefined
  const video=screen?.video
  const ratio=video?.height ? video.width/video.height : state.ratio
  publish({target:targetOf(target),sheet:'',ratio,page:'overview'})
}
export async function connect(options:Options,verified?:ReconnectPlan){
  if(state.busy||state.reviewing||state.host.child)return false
  const old=state.snapshot.panes.find(p=>same(p,options))
  const existing=state.snapshot.surfaces.find(s=>same(s,options))
  const change=!!existing&&(['profile','codec','fps'] as const).some(k=>options[k]!==existing[k])
  if(verified){
    if(!verifyReconnect(state.snapshot,verified)||!same(verified.options,options)||
        verified.options.profile!==options.profile||verified.options.codec!==options.codec||
        verified.options.fps!==options.fps||verified.options.route!==options.route){
      warn(Error('target_changed'))
      return false
    }
  }else if(old&&change){
    const decision=planReconnect(state.snapshot,options)
    if(decision.kind==='blocked'){warn(Error(decision.reason));return false}
    if(decision.kind==='confirm'){warn(Error('target_changed'));return false}
  }
  const previousOptions:Options|undefined=verified?.previous??(existing?{
    ...targetOf(existing),route:existing.route,profile:existing.profile,codec:existing.codec,fps:existing.fps
  }:undefined)
  const destroysVirtual=!!(old&&change&&old.virtual&&(existing?.owners??1)<=1)
  let closedOld=false
  publish({busy:true,reconnectRecovery:state.reconnectRecovery&&same(state.reconnectRecovery,options)?undefined:state.reconnectRecovery})
  try {
    if(old&&change){
      // The confirmation may outlive a video restart or an owner joining
      // between two polls. A failed read must leave the original pane intact.
      const fresh=await call('status')
      if(!verified||!verifyReconnect(fresh,verified)||!verifyReconnect(state.snapshot,verified)||
          !state.live||state.reviewing||retiring)throw Error('target_changed')
      await call('close',{pane:old.pane})
      closedOld=true
      if(same(old,state.target))activeClose?.()
      publish({
        presented:same(old,state.target)?false:state.presented,
        snapshot:{
          ...state.snapshot,
          panes:state.snapshot.panes.filter(p=>p.pane!==old.pane),
          surfaces:(existing?.owners??1)<=1
            ?state.snapshot.surfaces.filter(s=>!same(s,old))
            :state.snapshot.surfaces.map(s=>same(s,old)?{...s,owners:Math.max(0,s.owners-1)}:s),
        },
      })
    }
    const pane=old&&!change?old:await call('open',{options})
    publish({target:targetOf(pane),sheet:'',page:'overview',reconnectRecovery:undefined})
    return true
  }catch(e){
    if(closedOld&&previousOptions){
      publish({
        reconnectRecovery:{
          device:options.device,
          virtual:options.virtual,
          previous:previousOptions,
          attempted:options,
          reason:message(e),
          destroyedVirtual:destroysVirtual,
        },
      })
    }
    warn(e)
    return false
  }
  finally{publish({busy:false});refresh()}
}

export type StopReview = Omit<WirelessStop,'confirmed'>
export function wirelessReview():StopReview|undefined{
  const s=state.surface,bound=context()
  if(!s||!state.pane||!bound||state.host.child||state.page!=='overview'||
     (s.route!=='wifi'&&s.route!=='secure'))return
  if(s.busy||s.owners!==1||state.snapshot.surfaces.some(x=>x.device===s.device&&!same(x,s)))return
  return {...bound,pane:state.pane.pane,route:s.route}
}
export async function release(pane:Pane,review?:StopReview){
  if(state.busy||state.reviewing)return
  if(review){
    const active=wirelessReview()
    if(!active||!same(active,pane)||!same(active,review)||active.pane!==pane.pane||
        active.pane!==review.pane||active.route!==review.route||active.epoch!==review.epoch||
        active.stream!==review.stream||active.generation!==review.generation)
      return toast('连接或占用状态已变化，未发送停止请求')
  }
  publish({busy:true})
  try{
    if(review){
      const reply=await call('stop_wireless',{...review,confirmed:true})
      if(reply.closed!==true)throw Error('dispatch_outcome_unknown')
      toast(reply.stopping!==true?'已关闭镜像，停止结果未确认，请在手机上核对':
        review.route==='secure'?'已请求手机停止本次投屏，配对保留':'已断开本机的无线调试连接，配对保留')
    }else await call('close',{pane:pane.pane})
    if(same(pane,state.target)){
      activeClose?.()
      publish({snapshot:{...state.snapshot,panes:state.snapshot.panes.filter(p=>p.pane!==pane.pane)},sheet:''})
    }
  }catch(e){warn(e)}
  finally{publish({busy:false});refresh()}
}

// A deliberate owner gesture opens only a mirror. Never carry a package,
// pending input, or Agent lease across the display boundary.
export function viewMain(){
  const s=state.surface
  if(!s?.virtual||!s.online||state.host.child||state.busy||state.reviewing||!state.live)return
  const main={device:s.device,virtual:false}
  const active=state.snapshot.surfaces.find(row=>same(row,main))
  if(state.snapshot.panes.some(row=>same(row,main)))return select(main)
  const {profile,codec,fps}=active??s
  return connect({...main,route:s.route,profile,codec,fps})
}

export async function openApp(pkg:string,separate=true){
  const bound=context()
  const owner=state.pane?.pane
  if(!bound||state.host.child||state.surface?.capabilities?.control==='blocked'||(separate&&bound.virtual))return
  if(queued||contact||typing)return '请等待上次输入完成'
  publish({busy:true})
  try{
    if(separate){
      const pane=await call('open_app',{...bound,package:pkg})
      if(!pane.virtual||pane.device!==bound.device)throw Error('display_changed')
    }else{
      const receipt=await call('input',{...bound,action:'launch',arguments:{package:pkg}})
      if(receipt.dispatched!==true)throw Error('dispatch_outcome_unknown')
    }
    if(owner===state.pane?.pane&&state.sheet==='apps')sheet('')
    if(separate)toast('已在独立窗口打开，主屏保持不变')
  }catch(e){
    const text=message(e)
    if(owner===state.pane?.pane&&state.sheet==='apps')return text
    toast(text)
  }
  finally{publish({busy:false});refresh()}
}

// During review the only navigation allowed is to the exact requested surface.
export async function revealRequest(){
  const q=state.reviewing
  if(!q||state.busy)return
  const surface=state.snapshot.surfaces.find(s=>same(s,q)&&s.display===q.display)
  if(surface?.child&&!state.host.child){
    publish({busy:true})
    try{await call('show_review',{device:q.device,id:q.id})}catch(e){warn(e)}
    finally{publish({busy:false});refresh()}
    return
  }
  if(state.host.child){refresh();return}
  if(surface?.online&&!state.snapshot.panes.some(p=>same(p,q))){
    publish({busy:true})
    try{
      const {codec,profile,fps,route}=surface
      await call('open',{options:{...targetOf(q),codec,profile,fps,route}})
    }catch(e){warn(e)}
    finally{publish({busy:false})}
  }
  refresh()
}

export function reviewMatches(q:Prompt){
  const s=state.surface
  return state.reviewing?.id===q.id&&q.current===true&&same(s,q)&&s?.display===q.display&&
    s.online&&state.live&&state.visible&&state.presented&&state.page==='overview'&&!!state.pane&&
    frame?.stream===s.video.stream&&frame.generation===s.video.generation&&
    (!state.host.demo||s.demo_view?.package===q.package)
}

function commitAuthority(device:string,result:Authority){
  if(!state.live||!Number.isSafeInteger(result.epoch)||typeof result.human!=='boolean'||
     typeof result.busy!=='boolean'||!Number.isSafeInteger(result.takeover_seq)||result.takeover_seq<0||
     state.snapshot.surfaces.some(s=>s.device===device&&(s.epoch>result.epoch||s.takeover_seq>result.takeover_seq))||
     state.snapshot.handoff_controls?.some(c=>c.device===device&&c.takeover_seq>result.takeover_seq))return false
  latest++
  lastStatus=''
  const held=new Set(state.snapshot.handoffs)
  const handoff_controls=(state.snapshot.handoff_controls??[]).filter(c=>c.device!==device)
  if(result.human)handoff_controls.push({device,takeover_seq:result.takeover_seq})
  if(result.human)held.add(device);else held.delete(device)
  publish({snapshot:{...state.snapshot,handoffs:[...held],handoff_controls,surfaces:state.snapshot.surfaces.map(s=>
    s.device===device?{...s,human:result.human,epoch:result.epoch,busy:result.busy,takeover_seq:result.takeover_seq}:s)}})
  return true
}
function observedTakeover(device:string,observed:Status){
  const surface=observed.surfaces.find(s=>s.device===device)
  return surface?(surface.human?surface.takeover_seq:undefined):
    observed.handoff_controls?.find(c=>c.device===device)?.takeover_seq
}
// Retire the old button even if F8 arrives between pointer-down and pointer-up.
export function resumeKey(device:string|undefined,snapshot:Status){
  return device+'/'+(device?observedTakeover(device,snapshot):undefined)
}
// Bind the rendered intent, including when a peer event beats this handler.
// Never refresh and retry a stale resume with a newer sequence.
export function resume(device:string,snapshot:Status){
  return transfer(device,false,undefined,false,snapshot)
}
export async function transfer(device:string,human:boolean,press?:Bound,urgent=false,observed=state.snapshot){
  if(activeReview&&!(urgent&&human))return
  const takeover_seq=observedTakeover(device,observed)
  if(!human&&(!Number.isSafeInteger(takeover_seq)||!takeover_seq||takeover_seq<1)){
    refresh()
    return warn(Error('stale_takeover'))
  }
  const request=activeReview=++reviewVersion
  const reviewDisplay=state.reviewing?.device===device?state.reviewing.display:undefined
  invalidateInput()
  try{
    const result=press?await call('intercept',press):human?await call('takeover',{device}):
      await call('resume',{device,takeover_seq:takeover_seq!})
    if(request!==activeReview)return
    // Commit the confirmed epoch before the next pointer-down. Never replay its trigger.
    if(!commitAuthority(device,result))return
    if(!press&&result.human!==human)return warn(Error('stale_takeover'))
    if(press&&!result.human)return toast(result.busy?'控制权已变化，请重新点击':'本设备已空闲，可直接操控')
    if(human&&!press){
      if(explicitReviewId&&state.reviewing?.device===device)returnTarget=undefined
      const local=state.snapshot.surfaces.filter(s=>s.device===device&&state.snapshot.panes.some(p=>same(s,p)))
      const target=local.find(s=>s.display===reviewDisplay)??local.find(s=>same(s,state.target))??local[0]
      if(target)publish({target:targetOf(target),sheet:same(target,state.target)?state.sheet:'',page:'overview'})
    }
    const name=agentName(state.snapshot,device)
    toast(human?(name?'已接管 '+device+'，Agent 已暂停':'已接管 '+device):
      name?device+' 已交还，'+name+' 需重新观察':'已结束 '+device+' 的接管')
  }catch(e){if(request===activeReview)warn(e)}
  finally{if(request===activeReview){activeReview=0;refresh()}}
}

// The island and the keyboard must always name the same physical device.
export function emergencyDevice(d:State){
  const selected=d.reviewing?.device??d.surface?.device??d.target?.device
  if(selected!==undefined||d.host.child)return selected
  const busy=new Set(d.snapshot.surfaces.filter(s=>s.busy).map(s=>s.device))
  return busy.size===1?[...busy][0]:undefined
}

// Emergency handoff never waits for a pending decision or active input stream.
export function emergencyStop(){
  dismissTutorial()
  if(retiring||!state.visible||!state.initialized)return
  const device=emergencyDevice(state)
  if(!device)return toast('请先选择要接管的设备')
  return transfer(device,true,undefined,true)
}
export async function decide(request:Prompt,allow:boolean){
  if(activeReview||state.reviewing?.id!==request.id||!state.live)return
  if(allow&&!reviewMatches(state.reviewing)){refresh();return toast('目标已变化，请刷新画面')}
  const version=activeReview=++reviewVersion
  try{
    const result=await call('decide',{id:request.id,device:request.device,allow})
    if(version!==activeReview)return
    toast(!result.accepted?'此请求已失效':allow?'本次操作已通过复核':'已拒绝本次请求')
  }catch(e){if(version===activeReview)warn(e)}
  finally{if(version===activeReview){activeReview=0;refresh()}}
}
export async function rehearse(scenario:Scenario){
  if(!state.host.demo||state.busy||state.reviewing)return
  publish({busy:true})
  try{
    const target=state.target??{device:'demo-1',virtual:false}
    if(scenario!=='stop'&&!state.snapshot.panes.some(p=>same(p,target))){
      const current=state.snapshot.surfaces.find(s=>same(s,target))
      const quality=current?{codec:current.codec,profile:current.profile,fps:current.fps}:defaults
      await call('open',{options:{...target,...quality,route:'auto'}})
    }
    await call('rehearse',{scenario,...(scenario==='stop'?{}:targetOf(target))})
    if(scenario!=='stop') publish({target,sheet:'',page:'overview'})
    else toast('演示会话已停止')
  }catch(e){warn(e)}
  finally{publish({busy:false});refresh()}
}

let frame:PaintedFrame|undefined
export function screenPoint(rect:Pick<DOMRectReadOnly,'left'|'top'|'width'|'height'>,x:number,y:number){
  return state.presented&&frame?mapPoint(rect,frame.width,frame.height,x,y):null
}
export function paint(f?:PaintedFrame){
  if(!f){
    frame=undefined
    if(state.presented)publish({presented:false})
    return
  }
  if(f.stream!==state.surface?.video.stream||!state.visible||!state.live)return
  const changed=frame?.generation!==f.generation
  frame=f
  if(changed||state.ratio!==f.width/f.height){
    const ratio=f.width/f.height
    if(ratio!==state.ratio)void windowOp('aspect',undefined,ratio)
    publish({ratio})
    if(changed&&!state.presented)refresh()
  }
}

export function context():Bound|undefined{
  const s=state.surface
  if(!s?.online||!state.pane||!state.presented||!frame||!state.live||!state.visible||state.reviewing||state.tutorial||
      !direct(s)||activeReview||s.video.stream!==frame.stream||
      s.video.generation!==frame.generation||state.busy||state.moving)return
  return {...targetOf(s),generation:frame.generation,stream:frame.stream,epoch:s.epoch}
}
function inputStamp(b:Bound){
  return screenKey(b)+'/'+b.stream+'/'+b.generation+'/'+b.epoch
}
export function takeOnPress(held?:{pane:string;stamp:string}){
  const s=state.surface
  if(!s?.busy||s.human||state.reviewing||!state.visible||!state.live||!state.presented||
     state.sheet||state.page!=='overview'||s.capabilities?.control==='blocked'||
     state.busy||state.moving||!state.pane||!s.online||s.video.stream!==frame?.stream||
     s.video.generation!==frame.generation)return false
  const bound={...targetOf(s),generation:frame.generation,stream:frame.stream,epoch:s.epoch}
  if(held&&(held.pane!==state.pane.pane||held.stamp!==inputStamp(bound)))return false
  if(!activeReview)void transfer(s.device,true,bound)
  return true
}
function inputFailure(e:unknown){
  warn(e)
  refresh()
}
export function binding(){
  const b=context()
  return b?inputStamp(b):''
}

// Aggregate device round trips only. Never retain keys, coordinates or clipboard content.
let elapsed:number[]=[]
let measuredStream=''
function measure(stamp:string,start:number){
  if(binding()!==stamp)return
  if(measuredStream!==stamp){measuredStream=stamp;elapsed=[]}
  if(elapsed.length===120)elapsed.shift()
  elapsed.push(performance.now()-start)
}
export function inputTimes(){
  if(measuredStream!==binding()||!elapsed.length)return null
  const samples=[...elapsed].sort((a,b)=>a-b)
  const percentile=(q:number)=>samples[Math.ceil(samples.length*q)-1].toFixed(1)
  return {count:samples.length,median:percentile(.5),p95:percentile(.95)}
}

let inputEpoch=0,queued=0
let copying=false
let tail:Promise<unknown>=Promise.resolve()
function invalidateInput(){
  cancelContact()
  resetWheel()
  wheelDue=0
  inputEpoch++
  queued=0
  copying=false
  tail=Promise.resolve()
}

type Segment={phase:'down'|'move'|'up'|'cancel';point:Point;firstMove?:Point}
interface Gesture {
  bound:Bound
  pane:string
  id:string
  stamp:string
  last:Point
  drag:boolean
  waiting:Segment[]
  busy:boolean
  ending:boolean
  released?:number
  timeout:number
}
let contact:Gesture|undefined

// Only the focused mirror's own keyboard events can bridge an outstanding UP.
// A tap, clipboard request or handoff is never part of this short-lived burst.
type EditorInput=Extract<Input,{action:'text'|'key'|'shortcut'}>
interface Typing {
  id:string
  bound:Bound
  pane:string
  stamp:string
  editor:HTMLTextAreaElement
  deadline:number
  timer:number
  pending:EditorInput[]
  sending:boolean
}
let typing:Typing|undefined
let typingPausedUntil=0
let truncated=false
function sameEditor(k:Typing){
  return typing===k&&performance.now()<k.deadline&&document.hasFocus()&&!document.hidden&&
    k.editor.isConnected&&!k.editor.readOnly&&document.activeElement===k.editor&&
    !state.sheet&&state.page==='overview'&&state.pane?.pane===k.pane&&binding()===k.stamp&&
    state.surface?.capabilities?.touch===true&&state.surface.capabilities.control!=='blocked'
}
function editorBlur(){stopTyping()}
function stopTyping(notify=true){
  const k=typing
  if(!k)return
  typing=undefined
  clearTimeout(k.timer)
  k.editor.removeEventListener('blur',editorBlur)
  if(contact?.id===k.id)contact.released=undefined
  const skipped=k.pending.length
  // Never downgrade the rest of a failed burst to unbound keystrokes.
  if(skipped||k.sending||!notify)typingPausedUntil=k.deadline
  k.pending.length=0
  // May run during publication of a different pane. Do not re-enter publish.
  if(skipped&&notify)queueMicrotask(()=>{
    if(!retiring&&state.visible)toast('等待中的按键未发送，请核对手机输入框')
  })
}
async function sendTyping(k:Typing){
  if(k.sending||contact||typing!==k)return
  k.sending=true
  try{
    while(typing===k&&k.pending.length){
      if(!sameEditor(k))return stopTyping()
      const start=performance.now()
      const result=await call('input',{...k.bound,after_touch:k.id,...k.pending.shift()!})
      if(result.dispatched!==true)throw Error('dispatch_outcome_unknown')
      if(typing===k)measure(k.stamp,start)
    }
  }catch(e){
    if(typing===k){stopTyping(false);inputFailure(e)}
  }finally{k.sending=false}
}
function typeAfterUp(data:EditorInput,editor:HTMLTextAreaElement){
  let k=typing
  if(!k){
    const g=contact
    if(!g?.ending||g.drag||g.released===undefined)return toast('触控尚未确认，按键未发送')
    const deadline=g.released+1000
    k=typing={id:g.id,bound:g.bound,pane:g.pane,stamp:g.stamp,editor,deadline,
      pending:[],sending:false,timer:0}
    editor.addEventListener('blur',editorBlur)
    k.timer=window.setTimeout(()=>{
      if(!typing||typing!==k)return
      const unknown=typing.sending&&!typing.pending.length
      stopTyping()
      if(unknown)warn(Error('dispatch_outcome_unknown'))
    },Math.max(0,deadline-performance.now()))
  }
  if(k.editor!==editor||!sameEditor(k)||k.pending.length>=12){
    stopTyping(false)
    return toast('按键未发送，请核对手机输入框')
  }
  k.pending.push(data)
  if(!contact)void sendTyping(k)
}

// Preserve the first move (already in a Companion DOWN), the latest move and one terminator.
// A CANCEL is addressed to the original pane, never to whatever is selected now.
async function pump(g:Gesture){
  if(g.busy||!g.waiting.length)return
  g.busy=true
  try{
    while(g.waiting.length){
      const segment=g.waiting.shift()!
      const phase=segment.phase==='cancel'||g.stamp===binding()?segment.phase:'cancel'
      const start=performance.now()
      const first=phase==='down'?segment.firstMove:undefined
      const result=await call('input',{...g.bound,action:'touch',
        arguments:{...segment.point,id:g.id,pane:g.pane,phase,...(first&&{x2:first.x,y2:first.y})}})
      if(result.dispatched!==true)throw Error('dispatch_outcome_unknown')
      if(phase!=='cancel')measure(g.stamp,start)
      if(phase==='up'||phase==='cancel'){
        clearTimeout(g.timeout)
        if(contact===g){
          contact=undefined
          if(phase==='up'&&typing?.id===g.id)void sendTyping(typing)
          else stopTyping()
        }
        break
      }
    }
  }catch(e){
    clearTimeout(g.timeout)
    if(contact===g){contact=undefined;stopTyping(false);inputFailure(e)}
  }finally{g.busy=false}
}
export function beginContact(point:Point,firstMove?:Point){
  const sending=typing?.sending
  stopTyping()
  const bound=context()
  if(!bound||!state.pane||contact||sending||queued||!state.surface?.capabilities?.touch)return false
  if((state.surface.route==='secure')!==!!firstMove)return false
  if(firstMove&&!state.liveDrag)return false
  typingPausedUntil=0
  if(!firstMove)truncated=false
  contact={bound,pane:state.pane.pane,id:crypto.randomUUID(),stamp:binding(),last:firstMove??point,
    drag:!!firstMove,waiting:[{phase:'down',point,firstMove}],busy:false,ending:false,timeout:window.setTimeout(cancelContact,4800)}
  void pump(contact)
  return true
}
export function moveContact(point:Point,up=false){
  const g=contact
  if(!g||g.ending)return
  if(g.stamp!==binding())return cancelContact()
  if(g.drag&&!up&&g.last.x===point.x&&g.last.y===point.y)return
  g.last=point
  g.ending=up
  if(up)g.released=performance.now()
  if(!up&&g.waiting.length===(g.drag?1:2))g.waiting.pop()
  g.waiting.push({point,phase:up?'up':'move'})
  void pump(g)
}
export function cancelContact(){
  stopTyping()
  const g=contact
  if(!g)return
  contact=undefined
  clearTimeout(g.timeout)
  g.ending=true
  g.waiting=[{phase:'cancel',point:g.last}]
  void pump(g)
}
// Accumulate only within one scroll burst. No deferred RPC can wake up after a
// pause, click or ownership change. A slow Companion gets at most one queued swipe.
let wheelDue=0
let wheelRemainder:{x:number;y:number;dx:number;dy:number;ms:number;mode:number;at:number}|undefined
export function resetWheel(){wheelRemainder=undefined}
export function scrollAt(canvas:HTMLCanvasElement,e:WheelEvent){
  const now=performance.now(),ms=e.altKey?55:115,mode=e.deltaMode
  const live=state.surface?.route==='secure'&&state.surface.capabilities?.touch
  if(!live&&now<wheelDue)return
  const {clientX:x,clientY:y,deltaX:dx,deltaY:dy}=e
  const prev=wheelRemainder
  if(live&&prev&&now-prev.at<=100&&prev.ms===ms&&prev.mode===mode&&
     prev.x===x&&prev.y===y&&Math.sign(dx)===Math.sign(prev.dx)&&Math.sign(dy)===Math.sign(prev.dy)){
    prev.dx+=dx
    prev.dy+=dy
    prev.at=now
  }else wheelRemainder={x,y,dx,dy,ms,mode,at:now}
  if(live&&(now<wheelDue||queued>=2))return
  const total=wheelRemainder!
  resetWheel()
  const p=screenPoint(canvas.getBoundingClientRect(),x,y)
  if(!p)return
  const scale=mode===1?40:1
  const delta=(v:number)=>Math.sign(v)*Math.min(p.height*.4,Math.max(36,Math.abs(v)*scale*1.55))
  const x2=Math.max(0,Math.min(p.width-1,Math.round(p.x-delta(total.dx))))
  const y2=Math.max(0,Math.min(p.height-1,Math.round(p.y-delta(total.dy))))
  if(x2===p.x&&y2===p.y)return
  input({action:'swipe',arguments:{...p,x2,y2,ms}})
  wheelDue=now+100
}
export function input(data:Exclude<Input,{action:'launch'}>|'copy'|'paste',editor?:HTMLTextAreaElement){
  resetWheel()
  if(state.surface?.capabilities?.control==='blocked')return toast('请在手机上允许 Companion 操控主屏，再复查设备能力')
  const editing=data==='paste'||typeof data!=='string'&&(data.action==='text'||data.action==='shortcut'||
    data.action==='key'&&!['back','home','recent'].includes(data.arguments.name))
  if(editing&&truncated)return toast('部分按键未发送，请核对后重新点按输入框')
  if(editor&&performance.now()<typingPausedUntil)return toast('按键未发送，请重新点按手机输入框')
  if(contact||typing){
    if(editor&&typeof data!=='string'&&(data.action==='text'||data.action==='key'||data.action==='shortcut'))
      return typeAfterUp(data,editor)
    const sending=typing?.sending
    stopTyping()
    if(contact||sending)return
  }
  if(typeof data==='string'&&copying)return warn(Error('clipboard_busy'))
  const bound=context()
  if(!bound){warn(Error(state.surface?.busy&&!state.surface.human?'takeover_required':'no_frame'));return}
  // Drain the accepted prefix. Never let a later Enter submit a truncated edit.
  if(queued>=12){
    if(editing)truncated=true
    return warn(Error('input_busy'))
  }
  if(typeof data!=='string'&&data.action==='tap')truncated=false
  const key=binding(),epoch=inputEpoch
  if(typeof data==='string')copying=true
  queued++
  tail=tail.then(async()=>{
    if(epoch!==inputEpoch||binding()!==key)return
    try{
      if(typeof data==='string'){
        await call(data,bound)
        if(data==='copy'&&epoch===inputEpoch&&binding()===key)toast('已复制手机选区')
        return
      }
      const start=performance.now()
      await call('input',{...bound,...data})
      if(epoch===inputEpoch&&binding()===key){
        measure(key,start)
        if(data.action==='power')publish({poweredOff:!data.arguments.on})
        if(state.host.demo)refresh()
      }
    }catch(e){
      if(epoch===inputEpoch){invalidateInput();inputFailure(e)}
    }
  }).finally(()=>{
    if(epoch===inputEpoch){
      queued--
      if(typeof data==='string')copying=false
    }
  })
}
export const keypress=(name:Key,editor?:HTMLTextAreaElement)=>input({action:'key',arguments:{name}},editor)
export function sendText(text:string,editor?:HTMLTextAreaElement){
  if(text.length>4096){toast('文字过长，最多 4096 个字符');return}
  if(text)input({action:'text',arguments:{text,mode:'insert'}},editor)
}
export function singleFileFailure(error:unknown,push:boolean){
  const code=error instanceof Error?error.message:String(error)
  if(code==='file_size_limit'||code==='file_too_large')return '单次授权仅支持 1 B 至 32 MiB 的文件'
  if(code==='file_permission_required'||code==='file_not_authorized')
    return push?'请在手机 Companion 点「允许电脑传入一个文件」，90 秒内再发送':
      '请在手机 Companion 点「选择发往电脑的文件」，选好后 90 秒内取回或拖出'
  return message(error)
}
export async function transferFile(push:boolean,id?:string){
  const bound=context()
  if(!bound)return toast('本设备正在协作，请先接管')
  if(!state.surface?.capabilities?.files)return toast('请连接已授权文件的 Companion')
  try{
    const r=push?await call('file_push',{...bound,id}):await call('file_pull',bound)
    toast((push?'已发送':'已取回')+' · '+r.bytes.toLocaleString()+' B')
  }catch(e){toast(singleFileFailure(e,push))}
}
