// SPDX-License-Identifier: Apache-2.0
import type {PlaybookOps} from './playbookTypes'
import type { Codec } from './video'

export type Route = 'auto' | 'usb' | 'wifi' | 'secure'
export type Profile = 'balanced' | 'quick' | 'detail' | 'lite'
export type Edge = 'n' | 's' | 'e' | 'w' | 'ne' | 'nw' | 'se' | 'sw'
export type WindowAction = 'drag' | 'minimize' | 'close' | 'pin' | 'studio' | 'compact' |
  'zoom_in' | 'zoom_out' | 'zoom_reset' | 'dock_left' | 'dock_right' | 'aspect' | 'resize' | 'painted'
export type Client = 'codex' | 'claude-code' | 'claude-desktop' | 'muse-code' | 'dsh' | 'cursor' | 'agy'
export type AgentName = 'codex' | 'claude' | 'dsh' | 'agy' | 'cursor' | 'muse' | 'agent'
export type Phase = 'working' | 'approval_pending' | 'handoff' | 'done' | 'error' | 'denied'
export type ApprovalMode = 'payments-only' | 'strict'
export type Scenario = 'team' | 'review' | 'handoff' | 'stop'
export type Agent = Target & {task:string; client:AgentName; phase:Phase; action:string; steps:number}
export type Task = {task:string; steps:number; storage_failed:boolean; device:string; brand?:string; time:string; client:AgentName; phase:Phase}
export type Prompt = Target & {id:string; task:string; current:boolean; display:number; operation:string;
  package:string; target?:string; detail?:string; intent?:string; intent_source?:string; reason:string; expires_in:number}
export type Device = {device:string;physical?:string;route:Route;state:string;api?:number;brand:string}
export type Target = {device:string;virtual:boolean}
export type Quality = {profile:Profile;codec:Codec;fps:60|90|120}
export type Options = Target & Quality & {route:Route}
export type Pane = Target & {pane:string}
export type Application = {package:string;name:string}
export type Entry = {name:string;dir:boolean;size:number}
export type FileRef = Bound & {directory?:string;name?:string}
export type FileResult = {bytes:number;name?:string}
export interface Surface extends Options {
  display:number|null
  epoch:number
  takeover_seq:number
  online:boolean
  human:boolean
  busy:boolean
  child?:boolean
  waiting_for_app?:boolean
  demo_view?:{package:string;readout:string;focused:boolean;count:number}
  owners:number
  capabilities?:{files:boolean;power:boolean;shortcuts:boolean;copy?:boolean;touch?:boolean;control?:'available'|'blocked'|'unknown'}
  video:{codec:Codec;width:number;height:number;lag_ms:number;stream:string;
    generation:number;frame:number;dropped:number;subscribers:number;age_ms:number|null}
}
export interface Status {
  approval_mode:ApprovalMode
  remote?:{enabled:boolean;port:number|null;verified:boolean}
  disabled_tools?:string[]
  panes:Pane[]
  agents:Agent[]
  surfaces:Surface[]
  pending:Prompt[]
  tasks:Task[]
  handoffs:string[]
  handoff_controls:{device:string;takeover_seq:number}[]
}
export type Host = {demo:boolean;studio:boolean;pinned:boolean;child?:Pane & {package:string}}
export type Guide = {name:string;developer_options?:string;troubleshooting?:string;usb?:string;wireless?:string;steps?:string[]}
export type Check = {name:string;detail:string;status:'observed'|'available'|'unknown'|'blocked'}
export type Checkup = Target & {route:Route;brand:string;guide:Guide;checks:Check[]}
export type Pair = {id:string;phase:'waiting'|'paired'|'connected'|'error'|'cancelled'|'expired';
  expires_in:number;demo:boolean;matrix?:string[];error?:string;device?:string}
export type Preview = {client:Client;id:string;name:string;changed:boolean;preview:string;diff:string;writable:boolean}
export type Bound = Target & {stream:string;generation:number;epoch:number}
export type WirelessStop = Bound & {pane:string;route:'wifi'|'secure';confirmed:true}
export type Authority = {human:boolean;epoch:number;busy:boolean;takeover_seq:number}
export type Point = {width:number;height:number;x:number;y:number}
export type Key = 'back'|'home'|'recent'|'delete'|'tab'|'space'|'enter'|'up'|'down'|'left'|'right'|'escape'
export type Input =
  | {action:'key';arguments:{name:Key}}
  | {action:'text';arguments:{text:string;mode:'insert'|'replace'|'clear'}}
  | {action:'tap';arguments:Point & {ms:number}}
  | {action:'touch';arguments:Point & {id:string;pane:string;phase:'down'|'move'|'up'|'cancel';x2?:number;y2?:number}}
  | {action:'swipe';arguments:Point & {ms:number;x2:number;y2:number}}
  | {action:'launch';arguments:{package:string}}
  | {action:'shortcut';arguments:{name:'select_all'|'newline'}}
  | {action:'power';arguments:{on:boolean}}

type McpCheck={stage:'ok'|'pending'|'launch'|'initialize'|'tools_list'|'transport'|'exit'|'timeout';version:string;checked_at:number}
export type McpClient={client:Client;blocked:boolean}&(
  {status:'missing'|'detected'}|
  {status:'registered';current:boolean;bridge_verified:boolean;verification?:McpCheck}
)
type Ops = {
  enroll_companion:[{request:import('./enrollment').EnrollmentRequest},import('./enrollment').EnrollmentReply]
  mcp_scan:[{},{clients:McpClient[]}]
  mcp_verify:[{client:Client},{verified:boolean}]
  mcp_preview:[{client:Client},{client:Client;id:string;diff:string;path:string;addition:string}]
  mcp_write:[{id:string;confirm:true},{backup:string;verified:boolean}]
  mcp_undo:[{backup:string;confirm:true},{restored:true}]
  playbook_list:PlaybookOps['playbook_list']
  playbook_save:PlaybookOps['playbook_save']
  playbook_import:PlaybookOps['playbook_import']
  playbook_export:PlaybookOps['playbook_export']
  playbook_start:PlaybookOps['playbook_start']
  playbook_advance:PlaybookOps['playbook_advance']
  playbook_status:PlaybookOps['playbook_status']
  playbook_cancel:PlaybookOps['playbook_cancel']
  host:[{},Host]
  confirm_local:[{id:string;allow:boolean},{accepted:true}]
  window:[{action:WindowAction;edge?:Edge;aspect?:number;theme?:import('./workspace').ThemeId},Host]
  status:[{},Status]
  devices:[{},{devices:Device[]}]
  open:[{options:Options},Pane]
  open_app:[Bound & {package:string},Pane]
  close:[{pane:string},{closed:true}]
  stop_wireless:[WirelessStop,{closed:true;stopping:boolean}]
  install_companion:[Bound,{installed:true}]
  video_ticket:[Target,{port:number;ticket:string}]
  takeover:[{device:string},Authority]
  intercept:[Bound,Authority]
  resume:[{device:string;takeover_seq:number},Authority]
  decide:[{device:string;id:string;allow:boolean},{accepted:boolean}]
  show_review:[{device:string;id:string},{shown:true}]
  approval_mode:[{mode:ApprovalMode},{approval_mode:ApprovalMode}]
  input:[Bound & Input & {after_touch?:string},{dispatched:true}]
  copy:[Bound,{copied:true}]
  paste:[Bound,{dispatched:true}]
  file_list:[Bound & {directory:string},{entries:Entry[]}]
  file_push:[Bound & {id?:string;directory?:string},FileResult]
  file_pull:[FileRef,FileResult]
  file_stage:[FileRef,FileResult & {id:string}]
  file_drag:[Bound & {id:string},{dropped:boolean}]
  apps:[Target & {query:string;refresh?:boolean},{packages:string[];apps:Application[]}]
  report:[{task:string},{html:string}]
  checkup:[Target,Checkup]
  guide:[{brand:string;api?:number},Guide]
  pair_qr:[{},Pair]
  pair_code:[{address:string;code:string;connect?:string},Pair]
  pair_connect:[{address:string},Pair]
  pair_status:[{id:string},Pair]
  pair_cancel:[{id:string},Pair]
  config_preview:[{client:Client;name:'naiwa_phone'|'nova_phone';source:boolean;replace:boolean;pick:boolean},Preview]
  config_apply:[{id:string},{created:true}]
  config_write:[{id:string;confirm:true},{backup:string}]
  config_rollback:[{backup:string;confirm:true},{restored:true}]
  gif_save:[{data:string},{created:true}]
  rehearse:[{scenario:Scenario} & Partial<Target>,{started:true}]
}

declare global {
  interface Window {
    __TAURI_INTERNALS__?: {
      invoke:(command:'desktop', payload:{request:unknown})=>Promise<unknown>
    }
  }
}

// One IPC entry point. No fallback to HTTP, browser credentials or an eval bridge.
export async function call<K extends keyof Ops>(
  op:K,...args: keyof Ops[K][0] extends never ? [] : [Ops[K][0]]
): Promise<Ops[K][1]> {
  const ipc=window.__TAURI_INTERNALS__
  if (!ipc) throw new Error('native_required')
  const data=await ipc.invoke('desktop',{request:{...args[0], op}})
  if (!data || typeof data !== 'object' || 'error' in data)
    throw new Error(data && typeof data==='object' && 'error' in data?String(data.error):'lost_connection')
  return data as Ops[K][1]
}

export const empty:Status={panes:[],surfaces:[],handoffs:[],handoff_controls:[],pending:[],tasks:[],agents:[],approval_mode:'payments-only'}
export const defaults:Quality={profile:'balanced',codec:'h264',fps:60}
export const clients:Record<Client,string>={codex:'Codex','claude-code':'Claude Code','claude-desktop':'Claude Desktop','muse-code':'Muse Code',cursor:'Cursor',dsh:'DSH',agy:'agy'}
export const agents:Record<AgentName,string>={codex:'Codex',claude:'Claude',dsh:'DSH',agy:'agy',cursor:'Cursor',muse:'Muse',agent:'Agent'}
export const phases:Record<Phase,string>={working:'工作中',approval_pending:'待确认',handoff:'已交接',done:'已完成',error:'出错',denied:'已拒绝'}
export const routes:Record<Route,string>={auto:'自动',usb:'USB',wifi:'无线调试',secure:'双向 TLS'}
export const profiles:Record<Profile,string>={balanced:'均衡',quick:'流畅',lite:'省流',detail:'清晰'}
export const brands:Record<string,string>={pixel:'Pixel',xiaomi:'小米',oplus:'OPPO',vivo:'vivo',honor:'荣耀',huawei:'华为',samsung:'Samsung',generic:'Android'}
export const display=(virtual:boolean)=>virtual?'独立屏':'主屏'
export const screenKey=(t:Target)=> t.device+'/' + Number(t.virtual)
export const targetOf=(t:Target):Target=>({device:t.device,virtual:t.virtual})
export const same=(a?:Target,b?:Target)=>!!a&&!!b&&a.device===b.device&&a.virtual===b.virtual
export const label=(d?:Device)=> d ? (brands[d.brand]||'Android') + ' · ' + d.device : '未选择设备'
export const localTime=(time?:string)=>time&&!isNaN(Date.parse(time))?
  new Date(time).toLocaleTimeString('zh-CN',{hour12:false}):'—'
export const direct=(s?:Surface)=>!!s?.online&&(s.human||s.busy===false)
// File grants are independent of the phone's "allow control" checkbox.
export const operable=(s?:Surface)=>direct(s)&&s?.capabilities?.control!=='blocked'

export interface ReconnectPlan {
  pane:Pane
  options:Options
  previous:Options
  epoch:number
  takeover_seq:number
  display:number|null
  generation:number
  owners:number
  stream:string
  busy:boolean
  human:boolean
  destroysVirtual:boolean
}
export type ReconnectDecision =
  | {kind:'open'}
  | {kind:'noop'}
  | {kind:'blocked';reason:'profile_in_use'|'virtual_display_busy'|'takeover_required'}
  | {kind:'confirm';plan:ReconnectPlan}

export function describeQuality(q:Pick<Options,'profile'|'codec'|'fps'>){
  return profiles[q.profile]+' · '+(q.codec==='h265'?'H.265':'H.264')+' · '+q.fps+' fps'
}

export function planReconnect(snapshot:Status,options:Options):ReconnectDecision{
  const pane=snapshot.panes.find(p=>same(p,options))
  const surface=snapshot.surfaces.find(s=>same(s,options))
  if(surface?.child)return {kind:'blocked',reason:'virtual_display_busy'}
  if(!pane)return {kind:'open'}
  const changed=!!surface&&(surface.profile!==options.profile||surface.codec!==options.codec||surface.fps!==options.fps)
  if(!changed)return {kind:'noop'}
  const owners=surface.owners
  if(owners!==1)return {kind:'blocked',reason:'profile_in_use'}
  if(surface.busy&&!surface.human)return {kind:'blocked',reason:'takeover_required'}
  return {
    kind:'confirm',
    plan:{
      pane:{...pane},
      options:{...options},
      previous:{
        ...targetOf(surface),
        route:surface.route,
        profile:surface.profile,
        codec:surface.codec,
        fps:surface.fps,
      },
      epoch:surface.epoch,
      takeover_seq:surface.takeover_seq,
      display:surface.display,
      generation:surface.video.generation,
      owners,
      stream:surface.video?.stream,
      busy:surface.busy,
      human:surface.human,
      destroysVirtual:pane.virtual&&owners<=1,
    },
  }
}

export function verifyReconnect(snapshot:Status,plan:ReconnectPlan):boolean{
  const pane=snapshot.panes.find(p=>same(p,plan.pane))
  const surface=snapshot.surfaces.find(s=>same(s,plan.pane))
  if(!pane||pane.pane!==plan.pane.pane)return false
  if(!surface||surface.child)return false
  if(surface.epoch!==plan.epoch||surface.takeover_seq!==plan.takeover_seq)return false
  if(surface.owners!==plan.owners||surface.owners!==1)return false
  if(surface.display!==plan.display||surface.video?.stream!==plan.stream||
      surface.video?.generation!==plan.generation)return false
  const previous=plan.previous
  if(surface.route!==previous.route||surface.profile!==previous.profile||
      surface.codec!==previous.codec||surface.fps!==previous.fps)return false
  if(surface.busy!==plan.busy||surface.human!==plan.human)return false
  return true
}
export const message=(reason:unknown)=>{
  const code=String(reason instanceof Error?reason.message:reason)
  const errors:Record<string,string>={
    reconnecting:'连接已中断，正在等待同一台手机恢复。请检查数据线或无线调试。',
    device_disconnected:'手机已断开，请检查数据线或无线调试，再刷新设备列表',
    device_not_authorized:'请解锁手机，核对电脑并允许 USB 调试',
    device_not_found:'没有找到这台手机，请重新连接并刷新设备列表',
    platform_tools_missing:'缺少 Android 连接组件，请检查安装是否完整',
    adb_unavailable:'无法连接手机调试服务，请检查安装或重新启动 NaiWa Phone',
    adb_timeout:'手机响应超时，请检查 USB 数据线或无线网络',
    adb_request_failed:'手机未完成调试请求，请检查连接和调试授权',
    adb_service_unavailable:'手机调试服务不可用，请重新连接并核对授权',
    adb_stream_lost:'调试连接已中断，请检查数据线或无线网络',
    android_10_or_later_required:'此功能需要 Android 10 或更高版本',
    virtual_display_geometry_required:'无法读取手机屏幕尺寸，请解锁后重连，或选择主屏',
    display_not_confirmed:'手机未确认独立屏。部分系统限制多屏，可手动选择主屏。',
    display_mismatch:'屏幕与所选目标不符，已中止连接，请重新选择',
    scrcpy_5_2_server_required:'缺少投屏组件，请检查安装是否完整',
    scrcpy_5_2_checksum_mismatch:'投屏组件版本不符，已停止连接，请使用完整安装包',
    scrcpy_server_unavailable:'手机未启动投屏服务，请检查调试授权和系统限制',
    scrcpy_handshake_failed:'投屏连接未建立，请尝试 H.264 或在连接设置里选择主屏',
    invalid_scrcpy_handshake:'手机未能建立视频通道，请重新连接',
    unexpected_video_codec:'手机返回了不同的视频编码，请尝试 H.264',
    stream_closed:'视频连接已关闭，请重新连接',transport_timeout:'视频连接超时，请检查手机连接',
    frame_timeout:'已连接，但未收到可显示的画面。请重新订阅，或在连接设置里改用 H.264。',
    video_protocol_failed:'视频流异常，请重新订阅画面',paint_failed:'画面显示失败，请重新订阅',
    canvas_unavailable:'无法显示视频，请重新打开镜像',video_required:'请等待镜像画面恢复后再操作',
    main_display_required:'请由机主先切换到手机主屏',empty_display:'独立屏还没有应用，请先打开应用列表',
    stale_video_session:'画面已更新，请确认目标后再操作',gesture_cancelled:'触控已取消，请确认当前画面',
    touch_unavailable:'手机系统限制了模拟触控。请检查手机调试授权，或直接在手机上操作。',
    touch_stream_unavailable:'当前连接不支持连续触控',size_mismatch:'屏幕尺寸已变化，请等待画面更新',
    fresh_focus_required:'输入焦点已变化，请重新点按手机输入框',
    screen_protected:'当前页面或输入框受保护，请在手机上操作',
    owner_keyboard_required:'此自定义输入框需要安装或更新 Companion 0.6.0 并切换到「NaiWa 电脑键盘」，也可直接在手机上输入',
    unicode_input_unavailable:'手机未提供文字输入服务，请检查调试授权或使用手机键盘',
    edit_outcome_unknown:'未能确认输入结果，请在手机上核对，内容不会重发',
    payment_blocked:'密码输入已对 Agent 隐藏，请机主接管',
    pairing_busy:'已有配对正在进行，请先完成或取消',pairing_unavailable:'暂时无法配对，请重新开启无线调试',
    wireless_pairing_unavailable:'当前设备不支持无线配对，可使用 USB 数据线',
    pairing_failed:'配对失败，请重新打开手机的配对码窗口，核对地址和六位配对码',
    pairing_expired:'配对已过期，请在手机上获取新配对码',qr_pairing_expired:'二维码已过期，请重新生成',
    invalid_pairing_reply:'手机没有确认配对，请重新获取配对码',
    unknown_pairing:'本次配对已结束，请重新发起',six_digit_pairing_code_required:'请输入手机上显示的六位配对码',
    separate_connect_port_on_same_phone_required:'请使用同一台手机无线调试首页的连接端口，配对端口不能用于连接',
    invalid_wireless_address:'请按手机显示填写 IP 地址和端口，例如 192.168.1.8:37123',
    local_wireless_peer_required:'请填写同一局域网内的手机地址',
    wireless_connection_failed:'连接失败，请核对无线调试首页的地址和连接端口',
    wireless_connection_timeout:'连接超时，请确认手机与电脑在同一网络，并核对最新连接端口',
    wireless_identity_changed:'设备身份已变化，已停止重连，请机主重新核对配对',
    ambiguous_wireless_service:'发现多个无线调试服务，请手动填写手机的连接地址',
    ambiguous_wireless_device:'发现多台无线设备，请指定手机地址',wireless_device_offline:'手机无线调试已离线，请核对最新地址',
    wireless_debugging_not_verified:'无法核实无线调试，请检查手机开关或使用 USB',
    close_previous_route_first:'请先断开这台手机之前的连接，再更换通道',
    expected_cordis_patch_sequence:'请选择 DSH 使用的 Cordis 补丁文件，原文件未更改',
    invalid_jsonc:'配置文件格式不正确，请核对客户端和文件',invalid_server_table:'无法识别配置中的服务列表，原文件未更改',
    foreign_transport:'现有同名服务使用不同的连接方式，请另存副本后核对',
    duplicate_registration:'文件中有多个同名服务，请先核对配置',
    native_required:'请从桌面宿主启动 NaiWa Phone',lost_connection:'本机服务已断开',native_cancelled:'已取消',
    device_unavailable:'设备不可用，请刷新设备列表',discovery_unavailable:'无法发现设备，请检查本机 ADB',
    display_unavailable:'请先连接这块屏幕',select_device:'有多台候选设备，请明确选择',
    route_in_use:'请先释放当前线路',profile_in_use:'该屏幕已由其他会话占用，请使用当前画质',
    close_other_track_first:'请先恢复 Agent 并释放另一通道的连接',
    human_control:'人工接管期间已暂停此操作',no_active_handoff:'设备已经恢复',
    stale_takeover:'设备已再次接管，先前的继续请求已取消',
    takeover_required:'本设备正在协作，请先接管',stale_epoch:'控制权已变更，已取消输入',
    auto_takeover:'已接管本设备，请再次点击目标',target_changed:'目标已变化，请刷新画面',
    companion_main_only:'Companion 仅支持主屏。请由机主明确选择主屏，或用 USB 连接独立屏。',
    companion_busy:'Companion 已有镜像连接。请使用原窗口，或先断开原连接再试。',
    companion_usb_required:'请先连接已授权的 USB 主屏',
    companion_apk_missing:'请从 Release 下载并核验签名包，或用 companion/sign.py 自签，存入 %LOCALAPPDATA%\\NaiWa-Companion-0.6.0.apk',
    companion_apk_invalid:'安装包版本、内容或签名不符，请核对来源和摘要',
    companion_install_unknown:'安装结果未确认，请在手机上核对安装授权与原签名',
    input_unverified:'未核实输入结果，请查看手机。不会重发或继续发送排队内容。',
    editor_length_limit:'编辑后会超过 Companion 的 4096 个 UTF-16 单元上限，未发送',
    virtual_display_busy:'独立屏已被占用，请先关闭已有窗口',virtual_display_unavailable:'当前线路无法建立独立屏',
    package_active_on_another_display:'应用已在其他屏幕打开。请到原屏使用，或保存后从原屏最近任务中关闭再试。本次未启动。',
    display_tasks_unverified:'手机没有提供完整的多屏任务信息。为避免移动现有应用，本次未启动。',
    app_launch_unconfirmed:'未在独立屏确认应用已打开。应用可能仍在启动，或系统限制了副屏运行。请先核对画面，操作不会重发。',approval_mode_not_saved:'无法保存审批模式，未变更',
    stale_review:'审批目标已变化，请刷新画面',virtual_unavailable:'此通道不支持独立屏，主屏保持不变',
    display_in_use:'独立屏已被占用，主屏保持不变',virtual_in_use:'独立屏已被占用，主屏保持不变',
    editor_unverified:'请点按一个可核验的非密码编辑框',file_too_large:'文件超出本次传输的大小限制',
    config_changed:'原文件已改变，请重新选择并预览',backup_changed:'备份已改变，已取消回滚',
    source_changed:'原文件已改变，已停止操作，请重新预览',app_window_failed:'无法创建独立应用窗口，主屏未切换',
    expired_selection:'选择已过期，请重新预览',config_not_writable:'当前文件只支持另存副本',
    config_write_failed:'无法写入，请检查文件权限和占用情况',backup_failed:'无法创建备份，已取消写入',
    destination_exists:'目标已存在，请另选位置',invalid_file:'文件或文件类型不受支持',
    invalid_gif:'复盘文件校验失败，未保存',gesture_required:'请在当前窗口本人确认操作',
    file_exists:'存在同名文件，请另选位置',invalid_directory:'请选择已授权的用户目录',
    file_permission_required:'请在手机上授权此目录，或在 Download 选择已授权的子目录',
    directory_not_allowed:'仅可访问四个常用目录',directory_unavailable:'无法打开目录，请刷新或重新授权',
    directory_too_large:'此目录超过 4096 项，请选择更小的文件夹',file_size_limit:'文件大小须为 1 B 至 256 MiB',
    demo_storage_full:'演示存储已满',transfer_busy:'请等当前传输完成',transfer_cancelled:'传输已取消',
    transfer_outcome_unknown:'传输结果未确认，请刷新目录核对后再试',
    wireless_stop_unverified:'无法核实当前无线连接，未发送停止请求，请在手机上停止',
    wireless_stop_denied:'手机未接受停止请求，请在手机上停止投屏',
    wireless_in_use:'请先结束本设备的 Agent 任务，关闭其他镜像并等待传输结束',
    gif_failed:'无法生成 GIF，请重试',config_expired:'预览已过期，请重新选择配置文件',
    display_changed:'画面已变更，已取消输入',use_physical_device:'请在手机上本人操作',
    invalid_grant:'视频票已失效',expired_review:'此请求已失效',client_busy:'请先完成当前请求',
    clipboard_busy:'正在复制选区，完成后再粘贴',clipboard_stale:'上次复制未成功，请重新复制',
    clipboard_changed:'剪贴板已更改，请核对内容再粘贴',paste_gesture_required:'请在镜像上按 Ctrl + V',
    clipboard_unavailable:'系统剪贴板不可用',copy_cancelled:'复制已取消，请重新选择文本',
    copy_gesture_required:'请在镜像上按 Ctrl + C',selection_unverified:'请先在手机上选中非敏感文本',
    codec_unsupported:'此设备不支持当前编码，请换用 H.264',webcodecs_unavailable:'当前 WebView 不支持 WebCodecs',
    decode_failed:'视频解码失败，请尝试 H.264',transport_closed:'视频已断开',transport_failed:'视频通道不可用',
    dispatch_outcome_unknown:'操作结果未确认，请核对画面。操作不会自动重发',
    operation_denied:'当前屏幕不允许此操作',invalid_arguments:'请检查输入内容',
    existing_registration:'已存在同名服务，请确认是否更新副本',cannot_merge_without_loss:'无法无损合并，已停止',
    demo_only:'此操作仅限演示模式',bad_window:'窗口未通过核验',cancelled:'已取消',
    device_busy:'设备正在处理其他操作',review_expired:'请求已过期',not_focused:'请先在手机上选择输入框',
    input_busy:'输入过快，已停止排队。请核对画面',no_frame:'等待当前屏幕的新画面',
    invalid_query:'请输入应用名或包名，不支持通配符',
    stale_touch:'触控已结束或画面已变化，请核对当前输入框',
    file_not_authorized:'请先在手机端授权本次传输',unknown_task:'此任务已不在内存中',
  }
  return Object.hasOwn(errors,code)?errors[code]:'操作未完成，请检查手机连接和当前画面'
}
