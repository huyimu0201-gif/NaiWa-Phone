// SPDX-License-Identifier: Apache-2.0
import {useEffect,useRef,useState} from 'react'
import type {ReactNode} from 'react'
import * as m from 'motion/react-m'
import {clients} from './api'
import {Icon} from './art'
import {transitionFor} from './motion'
import {Segments,useStill} from './transition'

export type Route = 'mirror'|'local'|'cloud'|'dev'

const agentRequest='请帮我把本机已安装的 NaiWa Phone 以 stdio 方式注册为你当前客户端的 MCP 服务（服务名 naiwa_phone）：启动命令为本机 NaiWa Phone 目录（默认 %LOCALAPPDATA%\\Programs\\NaiWa Phone，若是便携解压版请先向我确认路径）下的 runtime\\python.exe，参数为 ["-I", "-B", "-X", "utf8", "<安装目录>\\app\\run.py", "stdio"]。请先展示目标配置文件路径与变更预览，经我确认后再备份原文件（.bak）并合并写入；完成后提醒我重载/重启你，重载后只调用 phone_list_devices 验证连接。'
const registration=JSON.stringify({mcpServers:{naiwa_phone:{
  command:'naiwa-phone',args:['stdio','--name','naiwa_phone'],
}}},null,2)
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
      {wireless?<><li>Android 11 及以上，手机与电脑接入同一可信 Wi-Fi。</li>
        <li>在「无线配对」生成单次二维码，打开手机开发者选项里的「无线调试」，选择扫码配对。</li></>:
        <><li>在手机的开发者选项里开启「USB 调试」，用数据线连接电脑。</li>
          <li>解锁手机，核对电脑指纹并允许调试。手机无需装应用。</li></>}
      <li>在工作台刷新设备，选中手机，点「主屏」再点「查看主屏」。</li>
    </ol>
    <Disclosure className="route-more" label="约 30 秒上手 · 如何进入真机模式">
      <p>Windows 发布版双击即可进入真机模式。离线演示只连接模拟设备。从源码启动时，准备好 ADB 和官方 scrcpy-server v5.2，完成 Release 构建后运行以下命令。</p>
      <Snippet label="复制启动命令" text={String.raw`.\desktop\launch.ps1 -Real -Release -NoBuild -Server .\scrcpy-server-v5.2`}/>
    </Disclosure>
  </>
}

function Local(){
  const still=useStill()
  const [tab,show]=useState<number>()
  const [client,select]=useState('codex')
  return <>
    <p>保持真机工作台运行，在任意本机 AI 客户端发给 Agent 这句话即可，无需打开源码目录。</p>
    <Snippet label="复制给 Agent" text={agentRequest} prose/>
    <Segments className="route-tabs" role="group" aria-label="其他接入方式">
      {['PowerShell 一键命令','标准 JSON / 源码'].map((title,i)=>
        <button type="button" key={title} aria-expanded={tab===i} aria-pressed={tab===i}
          onClick={()=>show(tab===i?undefined:i)}>{title}
          <m.span initial={false} animate={{rotate:tab===i?180:0}} transition={transitionFor(still)}>
            <Icon name="down" size={14}/>
          </m.span>
        </button>)}
    </Segments>
    {tab===0&&<GuideTurn key="powershell">
      <label className="row between">目标客户端
        <select value={client} onChange={e=>select(e.target.value)}>
          {Object.entries(clients).map(([id,name])=><option value={id} key={id}>{name}</option>)}
        </select>
      </label>
      <p>在项目根目录运行，只生成注册片段。核对后合并到客户端配置并重载。</p>
      <Snippet key={client} label="复制命令" text={String.raw`.\naiwa.ps1 config ${client} --source`}/>
    </GuideTurn>}
    {tab===1&&<GuideTurn key="source">
      <p>已安装 naiwa-phone 时，若 Windsurf、Cherry Studio 等客户端支持 mcpServers，可合并以下 JSON。Codex 用 TOML，请改选 PowerShell。</p>
      <Snippet label="复制 JSON" text={registration}/>
      <p>使用源码时，进入「MCP 配置」，选择客户端并开启「从当前源码目录运行」，预览后另存配置副本。重载后用 phone_list_devices 验证。</p>
    </GuideTurn>}
  </>
}

function Cloud({alternate:direct}:Branch){
  return direct?<ol className="route-steps">
      <li>仅在支持静态令牌时使用。按 <code>docs/MUSE.md</code> 通道 B 为本次启动设置独立的 <code>NAIWA_REMOTE_TOKEN</code>，指定远程端口和域名。</li>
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
    <p>在项目根目录运行 CLI。以下命令启动离线演示，等待 MCP 客户端通过标准输入输出握手。</p>
    <Snippet label="复制演示命令" text={String.raw`.\naiwa.ps1 stdio --demo`}/>
    <p>真机用工作台或 <code>serve</code> 启动。<code>stdio</code> 可自动发现服务，Streamable HTTP 需独立凭据。用 <code>.\naiwa.ps1 --help</code> 查看命令。</p>
    <p>技能文件 <code>skills/naiwa-phone/SKILL.md</code></p>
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
