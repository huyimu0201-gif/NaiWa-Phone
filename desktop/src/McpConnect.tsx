// SPDX-License-Identifier: Apache-2.0
import {useEffect,useRef,useState,useSyncExternalStore} from 'react'
import {call,clients,message,same} from './api'
import type {AgentName,Client,Status} from './api'
import {Icon} from './art'
import {useDesk} from './desk'
import './connectMcp.css'

type Row=Awaited<ReturnType<typeof call<'mcp_scan'>>>['clients'][number]
type Preview=Awaited<ReturnType<typeof call<'mcp_preview'>>>
type Receipt={backup:string}
const labels={registered:'已注册',detected:'已检测到未接入',missing:'未检测到'}
// The daemon intentionally collapses both Claude products to one name.
// It cannot attribute a task to either of their individual registrations.
const names:Partial<Record<Client,AgentName>>={codex:'codex',cursor:'cursor',agy:'agy',dsh:'dsh','muse-code':'muse'}
export function inUse(client:Client,snapshot:Status){
  const name=names[client]
  return !!name&&snapshot.agents.some(a=>a.client===name&&a.task&&a.action&&a.steps>0&&
    (a.phase==='working'||a.phase==='approval_pending')&&
    snapshot.surfaces.some(s=>same(a,s)&&s.online&&s.busy&&!s.human))
}
const watchers=new Set<()=>void>()
let receipts:Partial<Record<Client,Receipt>>={}
function subscribe(fn:()=>void){
  watchers.add(fn)
  return ()=>{watchers.delete(fn)}
}
function record(client:Client,receipt?:Receipt){
  receipts={...receipts,[client]:receipt}
  if(receipt)window.setTimeout(()=>{if(receipts[client]===receipt)record(client)},300000)
  for(const notify of watchers)notify()
}

export function McpRow({row,receipt,locked,preview,undo,verify,in_use}:{
  row:Row;receipt?:Receipt;locked:boolean;preview:()=>void;undo:()=>void;verify:()=>void;in_use:boolean
}){
  const {client,status,blocked}=row
  const current=status==='registered'&&row.current&&!blocked
  const check=current?row.verification:undefined
  const verified=current&&row.bridge_verified&&check?.stage==='ok'
  const used=verified&&in_use
  return <li>
    <b>{clients[client]}</b>
    <span className={verified?'mcp-ok':''}>{labels[status]}{verified?' · 桥自检通过':''}{used?' · 正在使用':''}</span>
    <div>
      {blocked?<small className="amber">需手动核对</small>:
        status==='detected'&&!receipt&&<button className="soft" disabled={locked}
          aria-label={'接入 '+clients[client]} onClick={e=>{if(e.isTrusted)preview()}}>接入</button>}
      {current&&<button className="soft" disabled={locked}
        aria-label={'自检 '+clients[client]+' 的本机桥'} onClick={e=>{if(e.isTrusted)verify()}}>自检</button>}
      {receipt&&<button className="text-btn" disabled={locked}
        aria-label={'撤销 '+clients[client]+' 写入并恢复备份'} onClick={e=>{if(e.isTrusted)undo()}}>撤销</button>}
    </div>
    {status==='registered'&&<small className={verified?'state-in':'amber state-in'} role="status">
      {!current?'启动路径或参数与当前版本不符，请手动核对配置。':
        !check?'尚无当前配置的有效自检记录，请运行自检。':
        <>{check.version} · {new Date(check.checked_at*1000).toLocaleString()} · {verified?
          used?'已观察到该名称的客户端调用手机工具。':'stdio 握手和工具清单验证通过。请重载客户端。':
          <>自检未通过（{check.stage}），请检查工作台后重试。</>}</>}
    </small>}
  </li>
}

export function McpReview({data,locked,apply,cancel}:{
  data:Preview;locked:boolean;apply:()=>void;cancel:()=>void
}){
  const [expanded,set]=useState(false)
  return <div className="mcp-review state-in">
    <h3>{clients[data.client]} · 变更预览</h3>
    <code>{data.path}</code>
    <pre className="scroll" tabIndex={0}>{data.diff}</pre>
    <details onToggle={e=>set(e.currentTarget.open)}>
      <summary>查看完整新增片段与实际启动路径</summary>
      {expanded&&<pre className="scroll" tabIndex={0}>{data.addition}</pre>}
    </details>
    <p>仅添加 naiwa_phone。确认后先在同目录创建独立 .bak，再写入并验证 stdio 握手与工具清单。不会操作手机。</p>
    <div className="row">
      <button className="soft" disabled={locked} onClick={cancel}>取消</button>
      <button className="primary" disabled={locked} onClick={e=>{if(e.isTrusted)apply()}}>
        {locked?'写入并验证中…':'确认备份并接入'}
      </button>
    </div>
  </div>
}

export function McpConnect(){
  const {host,visible,snapshot,live}=useDesk()
  const [rows,show]=useState<Row[]>([])
  const [review,select]=useState<Preview>()
  const [busy,setBusy]=useState(false)
  const [scanning,scan]=useState(false)
  const [scanError,scanFailed]=useState(false)
  const [error,fail]=useState(''),[note,notice]=useState('')
  const pending=useRef(false)
  const active=useRef(false)
  const revision=useRef(0)
  const latest=useSyncExternalStore(subscribe,()=>receipts)
  const demo=host.demo

  async function refresh(){
    if(!active.current||pending.current)return
    const n=++revision.current
    scan(true)
    try{
      const {clients}=await call('mcp_scan')
      if(n===revision.current){show(clients);scanFailed(false)}
    }catch{
      if(n===revision.current){show([]);scanFailed(true)}
    }finally{
      if(n===revision.current)scan(false)
    }
  }
  useEffect(()=>{
    if(demo||!visible){select(undefined);return}
    active.current=true
    if(!review)void refresh()
    const onFocus=()=>{if(!review)void refresh()}
    window.addEventListener('focus',onFocus)
    return ()=>{active.current=false;revision.current++;window.removeEventListener('focus',onFocus)}
  },[demo,visible,review])

  async function run(fn:()=>Promise<void>,rescan=false){
    if(!active.current||pending.current)return
    pending.current=true
    revision.current++
    scan(false);setBusy(true);fail('');notice('')
    try{
      await fn()
    }catch(e){
      fail(message(e))
    }finally{
      pending.current=false
      setBusy(false)
      if(rescan)void refresh()
    }
  }
  function preview(client:Client){
    void run(async()=>{
      const data=await call('mcp_preview',{client})
      if(active.current&&data.client===client)select(data)
    })
  }
  function apply(data:Preview){
    if(data!==review)return
    void run(async()=>{
      try{
        const response=await call('mcp_write',{id:data.id,confirm:true})
        record(data.client,{backup:response.backup})
        if(!response.verified)fail('已写入并备份，但未能验证本机桥。可撤销或重新自检。')
      }finally{select(undefined)}
    })
  }
  function verify(client:Client){
    void run(async()=>{
      show(all=>all.map(r=>r.client===client&&r.status==='registered'?{...r,bridge_verified:false,verification:undefined}:r))
      const result=await call('mcp_verify',{client})
      if(!result.verified)fail('自检未通过，请检查工作台与客户端设置。')
    },true)
  }
  function undo(client:Client,receipt?:Receipt){
    if(!receipt||receipts[client]!==receipt)return
    void run(async()=>{
      try{
        await call('mcp_undo',{backup:receipt.backup,confirm:true})
        notice(clients[client]+' 已恢复原文件，备份保留在同目录。请重载客户端。')
        show(all=>all.map(row=>row.client===client?{...row,status:'detected',blocked:false}:row))
      }finally{if(receipts[client]===receipt)record(client)}
    },true)
  }
  return <section className="panel mcp-connect" aria-label="本机 MCP 客户端">
    <div className="row between">
      <h3>本机客户端</h3>
      {!demo&&<button className={scanning?'text-btn turning':'text-btn'} aria-busy={scanning}
        disabled={busy||!!review} onClick={()=>void refresh()}><Icon name="refresh" size={14}/>{scanning?'检测中…':'重新检测'}</button>}
    </div>
    {demo?<p>离线演示不检查本机配置。请在真机模式接入客户端，或在下方预览注册模板。</p>:<>
      <p>检测只读取默认配置与自检记录。桥自检不会操作手机。「正在使用」表示有活跃的手机工具调用记录，客户端名称由其自报。</p>
      {scanError?<p role="alert" className="amber">无法更新默认配置状态，请刷新或手动选择文件。</p>:
        !rows.length&&<p role="status">正在检查…</p>}
      <div className={review?'mcp-body reviewing':'mcp-body'}>
        <ul>{rows.map(row=><McpRow key={row.client} row={row} receipt={latest[row.client]}
          locked={busy||!!review} in_use={live&&visible&&inUse(row.client,snapshot)} verify={()=>verify(row.client)}
          preview={()=>preview(row.client)} undo={()=>undo(row.client,latest[row.client])}/>)}</ul>
        {review&&<McpReview data={review} locked={busy} cancel={()=>select(undefined)} apply={()=>apply(review)}/>}
      </div>
      {Object.values(latest).some(Boolean)&&<small>本次会话写入后 5 分钟内可撤销。文件或备份有变化时停止恢复。</small>}
      {error&&<p role="alert" className="amber">{error}</p>}
      {note&&<p role="status" className="state-in">{note}</p>}
      <small>未检测到、使用自定义路径或已有同名项时，可在下方手动选择配置文件。</small>
    </>}
  </section>
}
