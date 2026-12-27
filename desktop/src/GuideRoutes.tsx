// SPDX-License-Identifier: Apache-2.0
import {useEffect,useRef,useState} from 'react'
import type {ReactNode} from 'react'
import * as m from 'motion/react-m'
import {clients} from './api'
import type {Client} from './api'
import {Icon} from './art'
import {transitionFor} from './motion'
import {Segments,useStill} from './transition'

export type Route = 'mirror'|'local'|'cloud'|'dev'

const agentRequest='请把 NaiWa Phone 以 stdio 方式注册为当前客户端的 MCP 服务 naiwa_phone。默认安装在 %LOCALAPPDATA%\\Programs\\NaiWa Phone，便携版先问我解压位置。用该目录的 runtime\\python.exe 运行 -I -B -X utf8 "<安装目录>\\app\\run.py" config <客户端标识> --source 生成注册片段，按当前客户端格式选择标识（codex、claude-code、claude-desktop、cursor、agy、dsh 或 muse-code）。先给我看目标文件路径和新增字段，隐藏原配置与密钥。经我确认后再备份原文件为新 .bak 并合并，保留其他设置。提醒我重载或重启客户端，之后只用 phone_list_devices 验证。'

// The release ships the launcher and pyproject under app/. The CLI resolves both
// absolute paths itself, including spaces and non-ASCII user profile names.
export function configCommand(client:Client,portable:boolean){
  const root=portable?'(Get-Location).Path':String.raw`(Join-Path $env:LOCALAPPDATA 'Programs\NaiWa Phone')`
  return String.raw`& { $dir = ${root}
& "$dir\runtime\python.exe" -I -B -X utf8 "$dir\app\run.py" config ${client} --source }`
}
const tools=[
  'phone_list_devices','phone_checkup','phone_connect','phone_step','phone_elements',
  'phone_see','phone_find_package','phone_launch','phone_click','phone_tap',
  'phone_swipe','phone_key','phone_text','phone_handoff','phone_close',
]

// Replace the old step immediately. No exit queue, retained canvases or stale
// controls while the next page settles.
export function GuideTurn({children,immediate=false}:{children:ReactNode;immediate?:boolean}){
  const still=useStill()
  return <m.div className="guide-turn" initial={still||immediate?false:{opacity:0,y:6}}
    animate={{opacity:1,y:0}} transition={transitionFor(still)}>
    {children}
  </m.div>
}

function Disclosure({className,label,children}:{className:string;label:string;children:ReactNode}){
  const [open,setOpen]=useState(false)
  const still=useStill()
  return <details className={className} onToggle={e=>setOpen(e.currentTarget.open)}>
    <summary>{label}</summary>
    <m.div initial={false} animate={{opacity:open?1:0,y:open?0:-4}}
      transition={transitionFor(still||!open)}>{children}</m.div>
  </details>
}

// The only clipboard payloads here are visible, static examples. No clipboard reads.
function Snippet({text,label,prose=false}:{text:string;label:string;prose?:boolean}){
  const content=useRef<HTMLDivElement>(null)
  const [status,set]=useState('')
  useEffect(()=>{
    if(!status)return
    const timer=window.setTimeout(()=>set(''),3000)
    return ()=>clearTimeout(timer)
  },[status])
  async function copy(){
    try{
      await navigator.clipboard.writeText(text)
      set('已复制')
    }catch{
      // Some WebView hosts deny clipboard APIs. Keep the example selectable.
      const block=content.current
      if(!block)return
      const selection=window.getSelection()
      selection?.selectAllChildren(block)
      set('请按 Ctrl + C')
    }
  }
  return <div className="route-snippet">
    <div ref={content}>{prose?<p>{text}</p>:<pre>{text}</pre>}</div>
    <button type="button" className="text-btn" aria-live="polite" onClick={e=>{if(e.isTrusted)void copy()}}>
      <Icon name={status==='已复制'?'check':'document'} size={15}/>{status||label}
    </button>
  </div>
}

// The picker also supports non-default locations. These hints never become
// native path arguments. The host owns its independent fixed allowlist.
const locations:Record<Client,[string,string]>={
  codex:['%USERPROFILE%\\.codex\\config.toml','如设置了 CODEX_HOME，请选该目录的 config.toml。'],
  'claude-code':['%USERPROFILE%\\.claude.json','这是用户级配置。若只用于当前项目，选项目内的 .mcp.json。'],
  'claude-desktop':['%APPDATA%\\Claude\\claude_desktop_config.json','可从 Claude Desktop 的「设置 → 开发者 → 编辑配置」核实位置。'],
  cursor:['%USERPROFILE%\\.cursor\\mcp.json','仅用于当前项目时，选项目内的 .cursor\\mcp.json。'],
  agy:['%USERPROFILE%\\.gemini\\config\\mcp_config.json','这是新版 Antigravity CLI 的用户配置。其他版本请以客户端的 MCP 设置为准。'],
  dsh:['%USERPROFILE%\\.dsh\\profiles\\web\\cordis.patch.yml','这里以 web 为例。请选当前使用的配置目录下的 cordis.patch.yml。'],
  'muse-code':['%USERPROFILE%\\.config\\muse\\settings.json','如设置了 XDG_CONFIG_HOME，请选该目录的 muse\\settings.json。'],
}

export function ConfigLocation({client}:{client:Client}){
  const [path,hint]=locations[client]
  const code=useRef<HTMLElement>(null)
  const [status,set]=useState('')
  useEffect(()=>{set('')},[client])
  useEffect(()=>{
    if(!status)return
    const timer=window.setTimeout(()=>set(''),3000)
    return ()=>clearTimeout(timer)
  },[status])
  async function copy(){
    try{
      await navigator.clipboard.writeText(path)
      set('已复制')
    }catch{
      const el=code.current
      if(!el)return
      const selection=window.getSelection()
      selection?.selectAllChildren(el)
      set('请按 Ctrl + C')
    }
  }
  return <div className="config-location">
    <div className="config-location-head">
      <span>默认配置文件路径</span>
    </div>
    <div className="config-path-row">
      <code ref={code}>{path}</code>
      <button type="button" className="text-btn" aria-live="polite" onClick={e=>{if(e.isTrusted)void copy()}}>
        <Icon name={status==='已复制'?'check':'document'} size={14}/>{status||'复制路径'}
      </button>
    </div>
    <p className="config-location-hint">常用位置 · {hint}</p>
    <p className="config-location-step">点「选择配置文件」，把路径粘贴到「文件名」后打开。找不到文件时，先从客户端核实位置。确认尚无文件，才用「空白模板」另存到该位置。</p>
  </div>
}

function Options({label,items,value,choose}:{
  label:string;items:[string,string];value:boolean;choose:(value:boolean)=>void
}){
  return <Segments className="route-choices" role="group" aria-label={label}>
    {items.map((title,i)=><button key={title} type="button" aria-pressed={value===!!i}
      onClick={()=>choose(!!i)}>{title}</button>)}
  </Segments>
}

type Branch={alternate:boolean;choose:(v:boolean)=>void}
function Mirror({alternate:wireless}:Branch){
  return <>
    <ol className="route-steps">
      {wireless?<><li>需要 Android 11 及以上，手机和电脑连同一可信 Wi-Fi。打开手机开发者选项里的「无线调试」。</li>
        <li>华为等手机若没有这个开关，无法扫码或用配对码。请切到上方「USB 免装」。</li>
        <li>电脑点「无线配对」生成二维码，用手机「无线调试」扫码。已配对但断线时，选「已配对」填写无线调试主页的新地址和端口。</li></>:
        <><li>手机打开「设置 → 关于手机」，通常连点「版本号」7 次。华为可在「系统和更新 → 开发人员选项」里找「USB 调试」。</li>
          <li>开启 USB 调试，用支持传数据的线连接电脑。解锁手机，核对电脑指纹后允许调试。无需装手机应用。</li></>}
      <li>在「连接」点「发现设备」，选中手机和「手机主屏」，点「连接主屏」。</li>
    </ol>
    <Disclosure className="route-more" label="没找到手机或一直显示待授权？">
      <p>确认顶部显示「真机模式」。安装版请从开始菜单打开 NaiWa Phone，便携版双击 naiwa-phone-desktop.exe。</p>
      <p>拔插数据线，换能传文件的线或 USB 口，再次解锁授权并刷新设备。可在「设备体检」按品牌查看步骤。系统须支持 Android 调试接口（ADB）。</p>
    </Disclosure>
  </>
}

function Local(){
  const still=useStill()
  const [tab,show]=useState<number>()
  const [client,select]=useState<Client>('codex')
  const [portable,choose]=useState(false)
  return <>
    <p>保持真机工作台运行。点下方「打开 MCP 配置」，在检测到的客户端旁点「接入」，核对变更后确认备份和写入。重启客户端后可请它调用 phone_list_devices。也可把下面这段发给能编辑本机配置的 Agent。</p>
    <Snippet label="复制给 Agent" text={agentRequest} prose/>
    <Segments className="route-tabs" role="group" aria-label="其他接入方式">
      {['PowerShell 预览','手动设置'].map((title,i)=>
        <button type="button" key={title} aria-expanded={tab===i} aria-pressed={tab===i}
          onClick={()=>show(tab===i?undefined:i)}>{title}
          <m.span initial={false} animate={{rotate:tab===i?180:0}} transition={transitionFor(still)}>
            <Icon name="down" size={14}/>
          </m.span>
        </button>)}
    </Segments>
    {tab===0&&<GuideTurn key="powershell">
      <label className="row between">目标客户端
        <select value={client} onChange={e=>select(e.target.value as Client)}>
          {Object.entries(clients).map(([id,name])=><option value={id} key={id}>{name}</option>)}
        </select>
      </label>
      <Options label="安装方式" items={['安装版','便携版']} value={portable} choose={choose}/>
      <p>{portable?'在解压目录（含 naiwa-phone-desktop.exe）打开 PowerShell。':'从开始菜单打开 PowerShell。'}运行后只显示注册片段，不改文件。核对后合并到客户端配置并重载。</p>
      <Snippet key={client+portable} label="复制命令" text={configCommand(client,portable)}/>
    </GuideTurn>}
    {tab===1&&<GuideTurn key="manual">
      <p>点「打开 MCP 配置」，选择客户端，按提示找到配置文件。核对预览，确认备份并写入。若其他客户端明确支持 mcpServers 格式，可在 PowerShell 预览中选 Cursor 生成 JSON，再按客户端说明合并。</p>
      <p>重启客户端，请它只调用 phone_list_devices。看到设备列表就已接通，列表为空时先在工作台连接手机。</p>
    </GuideTurn>}
  </>
}

function Cloud({alternate:direct}:Branch){
  return direct?<ol className="route-steps">
      <li>此方式需要可用域名和支持静态令牌的连接器。若不熟悉隧道，请选「已装 MuseLink」。高级设置见项目仓库的 <code>docs/MUSE.md</code> 通道 B，使用独立的 <code>NAIWA_REMOTE_TOKEN</code>。</li>
      <li>用 Tailscale 或 Cloudflare 将 HTTPS 域名仅转到专用端口（如 8787）。不要转发工作台端口。</li>
      <li>在 Custom Connector 选 Streamable HTTP，填域名下的 <code>mcp</code> 路径。认证选「Bearer」，令牌只填入凭据栏，勿发到聊天。</li>
    </ol>:<>
      <p>让 Meta Muse 派单给电脑上的 Agent，无需开启远程端口或隧道。</p>
      <ol className="route-steps">
        <li>启动真机工作台，在「MCP 配置」给接单的本机客户端接入 <code>naiwa_phone</code>。</li>
        <li>通过 MuseLink 派单，让本机 Agent 先用 <code>phone_list_devices</code> 核对设备，再处理你指定的手机任务。</li>
      </ol>
    </>
}

function Developer(){
  return <>
    <p>在包含 naiwa-phone-desktop.exe 的目录打开 PowerShell。安装版可把以下位置粘贴到资源管理器地址栏。</p>
    <Snippet label="复制安装目录" text={String.raw`%LOCALAPPDATA%\Programs\NaiWa Phone`}/>
    <Snippet label="复制帮助命令" text={String.raw`.\runtime\python.exe -I -B -X utf8 .\app\run.py --help`}/>
    <p>将 <code>--help</code> 换成 <code>skill</code> 查看使用说明，换成 <code>stdio --demo</code> 启动离线演示并等待 MCP 握手。真机用工作台启动，<code>stdio</code> 可自动发现服务。</p>
    <Disclosure className="route-tools" label={`查看默认 ${tools.length} 个 MCP 工具`}>
      <div className="route-list">{tools.map(name=><code key={name}>{name}</code>)}</div>
      <small>可用工具以当前连接的 tools/list 为准。</small>
    </Disclosure>
  </>
}

const routes={mirror:Mirror,local:Local,cloud:Cloud,dev:Developer}
export function GuideRoute({route,...branch}:{route:Route}&Branch){
  const Content=routes[route]
  return <div className="route-body">
    {route==='mirror'&&<Options label="投屏方式" items={['USB 免装','无线扫码']} value={branch.alternate} choose={branch.choose}/>}
    {route==='cloud'&&<Options label="连接 Muse 的方式" items={['已装 MuseLink','直连云端 Muse']} value={branch.alternate} choose={branch.choose}/>}
    <GuideTurn key={String(branch.alternate)}><Content {...branch}/></GuideTurn>
  </div>
}
