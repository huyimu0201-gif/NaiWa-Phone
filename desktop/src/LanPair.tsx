// SPDX-License-Identifier: Apache-2.0
import {useEffect,useRef,useState} from 'react'
import type {Surface} from './api'
import {enroll,enrollmentMessage} from './enrollment'
import type {Identity,Lan,PairReceipt,EnrollmentReply} from './enrollment'

function receipt(value:EnrollmentReply,session?:string):PairReceipt{
  if(!('session' in value)||session&&session!==value.session)throw Error('invalid_daemon_response')
  return value
}

export function LanPair({identity,alias,visible,complete,active,discarded}:{
  identity:Identity;alias:string;visible:boolean;complete:()=>void;discarded:()=>void;active:(value:boolean)=>void
}){
  const [rows,setRows]=useState<Lan[]>([])
  const [network,select]=useState('')
  const [job,show]=useState<PairReceipt>()
  const [error,fail]=useState('')
  const [pending,recover]=useState(!!identity.pending)
  const [busy,setBusy]=useState(false)
  const generation=useRef(0),session=useRef(''),lock=useRef(false)
  const id=identity.id

  function retire(){
    generation.current++
    const old=session.current
    session.current=''
    if(old)void enroll({action:'cancel',session:old}).catch(()=>{})
  }
  async function networks(){
    const n=generation.current
    try{
      const result=await enroll({action:'networks',id})
      if(n!==generation.current||!('networks' in result))return
      setRows(result.networks)
      select(result.networks.find(row=>!row.virtual)?.key??'')
      if(!result.networks.length)fail('未找到可用的局域网 IPv4。仅 IPv6 或隔离网络请改用 USB。')
    }catch(e){if(n===generation.current)fail(enrollmentMessage(e))}
  }
  useEffect(()=>{
    if(visible)void networks()
    else{show(undefined);active(false);setBusy(false);lock.current=false}
    return retire
  },[visible,id])
  function update(next:PairReceipt){
    if(next.session!==session.current)return
    if(['paired','pending','cancelled','failed','expired'].includes(next.phase)){
      retire()
      active(false)
      if(next.phase==='paired'){complete();return}
      if(next.phase==='pending')recover(true)
      show(undefined)
      fail(next.error?enrollmentMessage(next.error):'本次配对已取消。')
      void networks()
      return
    }
    show(prev=>next.phase==='waiting'&&prev?.phase==='waiting'?{...next,matrix:prev.matrix}:next)
  }
  useEffect(()=>{
    if(!job||!visible||busy)return
    let live=true
    const timer=setTimeout(async()=>{
      try{
        const result=await enroll({action:'poll',session:job.session})
        if(live)update(receipt(result,job.session))
      }catch(e){
        if(live){
          retire();active(false);show(undefined)
          fail('未收到完整回执，请重新解锁查看配对状态。'+enrollmentMessage(e))
        }
      }
    },650)
    return ()=>{live=false;clearTimeout(timer)}
  },[job,visible,busy])

  async function run(event:{isTrusted:boolean},work:(n:number)=>Promise<void>){
    if(!event.isTrusted||!visible||lock.current)return
    lock.current=true;setBusy(true);fail('')
    try{await work(generation.current)}catch(e){fail(enrollmentMessage(e))}
    finally{lock.current=false;setBusy(false)}
  }

  async function start(n:number){
    if(!network||session.current)return
    const next=receipt(await enroll({action:pending?'resume':'invite',id,network}))
    if(n!==generation.current){void enroll({action:'cancel',session:next.session}).catch(()=>{});return}
    session.current=next.session
    active(true);update(next)
  }
  const selected=rows.find(row=>row.key===network)
  const disabled=busy||!visible
  return <div className="companion-form">
    <h3>{pending?'配对待完成':'用手机扫码'} · {alias}</h3>
    {!job?<div className="companion-grid">
      <div className="companion-form">
        {identity.verified&&!pending&&<button className="primary" disabled={disabled}
          onClick={e=>void run(e,async n=>{
            const value=await enroll({action:'reconnect',id})
            if(!('saved' in value)||value.device!==alias)throw Error('invalid_daemon_response')
            if(n===generation.current)complete()
          })}>使用已核验的配对</button>}
        <label>电脑局域网网卡
          <select disabled={disabled} value={network} onChange={e=>{select(e.target.value);fail('')}}>
            <option value="">请选择 Wi-Fi 或以太网</option>
            {rows.map(row=><option value={row.key} key={row.key}>
              {row.name} · {row.host}{row.virtual?' · 虚拟网卡':''}
            </option>)}
          </select>
        </label>
        <button className="primary" disabled={!selected||disabled} onClick={e=>void run(e,start)}>
          {pending?'恢复双向回执':'生成 Companion 码'}</button>
        <button className="text-btn" disabled={disabled} onClick={e=>void run(e,networks)}>刷新网卡</button>
      </div>
      <div>
        <p>{pending?'在原网络打开手机「恢复双向回执」，再点电脑的恢复按钮。只核验之前的事务。':
          '打开手机「配对电脑」，点「扫电脑上的 Companion 码」。两端显示相同核对码后，分别确认。'}</p>
        <p>只配对，不授予操控。请使用可互通的可信局域网，无需系统无线调试。</p>
        {pending&&<button className="text-btn" disabled={disabled} onClick={e=>void run(e,async n=>{
          const value=await enroll({action:'discard',id})
          if(n===generation.current&&'discarded' in value)discarded()
        })}>取消待完成的配对</button>}
      </div>
    </div>:<>
      <div className="companion-grid">
        {job.phase==='waiting'&&job.matrix&&<svg className="companion-qr" role="img" aria-label="Companion 一次性二维码"
          viewBox="0 0 49 49" shapeRendering="crispEdges" onContextMenu={e=>e.preventDefault()}>
          <rect width="49" height="49" fill="white"/>
          <path fill="black" d={job.matrix.map((row,y)=>Array.from(row,(b,x)=>
            b==='1'?'M'+(x+4)+' '+(y+4)+'h1v1h-1z':'').join('')).join('')}/>
        </svg>}
        <div className="companion-form">
          <b>{selected?.name} · {selected?.host} · 剩余 {job.seconds} 秒</b>
          {job.phase==='waiting'&&<p>用 Companion 0.6.0 扫码版扫描。请勿用系统无线调试扫码器，也不要分享此码。</p>}
          {job.phase==='claimed'&&<p>已有手机占用本次邀请。若非本人，请取消。</p>}
          {job.phase==='compare'&&<>
            <p>Companion · {job.phone}　只配对，不授予操控</p>
            <strong className="companion-code">{job.code}</strong>
            <button className="primary" disabled={disabled||job.approved} onClick={e=>void run(e,async()=>{
              if(!job.approved)update(receipt(await enroll({action:'approve',session:job.session,code:job.code}),job.session))
            })}>{job.approved?'等待手机确认':'核对码一致，确认配对'}</button>
          </>}
          {job.phase==='verifying'&&<p>电脑正回连手机，核验双方证书…</p>}
          {job.phase==='committing'&&<p>正在保存双向回执，请保持网络连接。</p>}
        </div>
      </div>
      <button className="soft" disabled={disabled} onClick={e=>void run(e,async()=>{
        update(receipt(await enroll({action:'cancel',session:job.session}),job.session))
      })}>取消本次配对或换网络</button>
    </>}
    {error&&<p className="amber" role="alert">{error}</p>}
  </div>
}

export function streamReceipt(surface:Surface|undefined,listening:boolean){
  if(!surface?.online||surface.route!=='secure'||surface.virtual)
    return listening?'录屏已授权，等待电脑连接':'等待手机授权录屏或恢复局域网连接'
  if(!surface.video.frame||surface.video.age_ms===null)return '已连接，等待首帧'
  const access=surface.capabilities?.control
  return '首帧已到 · '+(access==='available'?'可操控':access==='blocked'?'仅观看':'操控权限待确认')
}

export function Paired({alias,surface,visible}:{alias:string;surface?:Surface;visible:boolean}){
  const [listening,ready]=useState(false)
  useEffect(()=>{
    if(!visible||surface?.online)return
    let live=true,timer:ReturnType<typeof setTimeout>
    async function probe(){
      try{
        const r=await enroll({action:'probe',alias})
        if(live)ready('listening' in r&&r.listening)
      }catch{if(live)ready(false)}
      if(live)timer=setTimeout(probe,2500)
    }
    void probe()
    return ()=>{live=false;clearTimeout(timer)}
  },[alias,visible,surface?.online])
  return <div role="status"><h3>{alias} · 已配对</h3>
    <p>{streamReceipt(surface,listening)}</p>
    <p>在手机点「开始加密投屏」并通过系统录屏许可。默认仅观看，操控还需无障碍、本次允许操控和整屏共享。</p>
  </div>
}
