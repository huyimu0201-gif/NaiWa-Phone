// SPDX-License-Identifier: Apache-2.0
import {useEffect,useLayoutEffect,useRef,useState} from 'react'
import * as m from 'motion/react-m'
import {agents,label,same} from './api'
import type {Prompt} from './api'
import {Icon} from './art'
import {decide,get,revealRequest,reviewMatches,transfer,useDesk} from './desk'
import {Pet} from './Pets'
import {transitionFor} from './motion'
import {useStill} from './transition'

const reasons:Record<string,string>={send:'发送内容',payment:'支付或交易',verification:'获取验证码',permission:'更改权限',delete:'删除内容',
  overwrite:'覆盖内容',submit:'提交表单',ambiguous:'目标不明',edit_key:'编辑操作',long_press:'长按操作',visual:'视觉候选',unverified_swipe:'滑动操作'}
export function Approval({request:q}:{request:Prompt}){
  const modal=useRef<HTMLDialogElement>(null)
  const still=useStill()
  useLayoutEffect(()=>{
    const el=modal.current!
    el.showModal()
    return ()=>el.close()
  },[])
  return <dialog ref={modal} className="approval" aria-labelledby="review-title" onCancel={e=>e.preventDefault()}>
    <m.div initial={still?false:{opacity:0,transform:'translateY(-8px) scale(.98)'}}
      animate={{opacity:1,transform:'translateY(0px) scale(1)'}} transition={transitionFor(still)}>
      <Review request={q} peeking={false} peek={()=>{}}/>
    </m.div>
  </dialog>
}

export function Review({request:q,peeking,peek}:{request:Prompt;peeking:boolean;peek:(value:boolean)=>void}){
  const d=useDesk()
  const [busy,set]=useState(false)
  const [review,setReview]=useState(false)
  const still=useStill()
  const matches=reviewMatches(q)
  const inChild=!d.host.child&&d.snapshot.surfaces.some(s=>same(s,q)&&s.display===q.display&&s.child)
  useEffect(()=>{if(!matches){setReview(false);peek(false)}},[matches])
  useEffect(()=>{
    const restore=()=>peek(false)
    window.addEventListener('blur',restore)
    return ()=>window.removeEventListener('blur',restore)
  },[])
  const [seconds,tick]=useState(Math.ceil(q.expires_in))
  useEffect(()=>{
    const until=performance.now()+q.expires_in*1000
    const update=()=>tick(Math.max(0,Math.ceil((until-performance.now())/1000)))
    update()
    const timer=setInterval(update,500)
    return ()=>clearInterval(timer)
  },[q.expires_in])
  async function answer(e:React.MouseEvent,value:boolean|'hold'){
    if(busy||peeking||!e.isTrusted||!seconds||get().reviewing?.id!==q.id)return
    if(value===true&&(!matches||!review)){if(matches)setReview(true);return}
    set(true)
    try{if(value==='hold')await transfer(q.device,true);else await decide(q,value)}
    finally{set(false)}
  }
  const a=d.snapshot.agents.find(row=>row.task===q.task)
  const device=d.devices.find(row=>row.device===q.device)
  return <m.div className="approval-content" layout={still?false:'position'} layoutDependency={review}
    initial={still?false:{opacity:0}} animate={{opacity:1}} transition={transitionFor(still)}>
    <div className="row between review-meta"><span><Icon name="shield" size={16}/>单次审批</span>
      {!d.host.studio&&matches&&<button type="button" className="inspect-target"
        onPointerDown={e=>{if(e.isPrimary&&e.button===0){e.currentTarget.setPointerCapture(e.pointerId);peek(true)}}}
        onLostPointerCapture={()=>peek(false)} onPointerCancel={()=>peek(false)} onPointerUp={()=>peek(false)}
        onKeyDown={e=>{if(e.key===' '&&!e.repeat){e.preventDefault();peek(true)}}}
        onKeyUp={e=>{if(e.key===' ')peek(false)}} onBlur={()=>peek(false)}>
        <Icon name="eye" size={14}/>按住看画面</button>}
      <span>{seconds} s</span></div>
    <div className="review-title row"><Pet client={a?.client ?? 'agent'} phase="approval_pending" size={36}/>
      <h2 id="review-title">{a?agents[a.client]:'Agent'} 请求{reasons[q.reason]||'执行操作'}</h2>
    </div>
    {matches?<m.p key={String(review)} initial={still?false:{opacity:0,transform:'translateY(4px)'}}
      animate={{opacity:1,transform:'translateY(0px)'}} transition={transitionFor(still)}>
      {review?'请再次核对本设备、应用和动作，仅授权这一次。':'仅本次有效，执行前将重新核验目标。'}</m.p>:
      !q.current?<p role="alert" className="amber">审批目标已变化，已阻止放行。请拒绝后让 Agent 刷新并重新申请。</p>:
      inChild?<p>请在独立窗口核对画面并完成复核。此处可直接拒绝。</p>:
      <p className="amber" role="alert">画面与审批目标不一致，已阻止放行。
        <button className="text-btn" disabled={busy||d.busy} onClick={revealRequest}>刷新画面</button></p>}
    <dl>
      <dt>设备</dt><dd>{device?label(device):q.device} · {q.display===0?'主屏':'独立屏 '+q.display}</dd>
      <dt>应用</dt><dd>{q.package}</dd>
      <dt>动作</dt><dd>{q.operation}{q.target&&<> · <bdi>{q.target}</bdi></>}</dd>
      <dt>任务</dt><dd>{q.task.slice(-8)}</dd>
    </dl>
    <div className="review-actions">
      <button autoFocus className="soft" disabled={busy||!seconds} onClick={e=>answer(e,false)}>拒绝</button>
      <button className="soft mint" disabled={busy||!seconds} onClick={e=>answer(e,'hold')}>接管</button>
      {inChild&&q.current?<button className="primary" disabled={busy||d.busy||!seconds} onClick={revealRequest}>前往独立窗口</button>:
        <button className="primary" disabled={busy||!seconds||!matches} onClick={e=>answer(e,true)}>{review?'确认允许一次':'复核并允许'}</button>}
    </div>
    {d.snapshot.pending.length>1&&<small>另有 {d.snapshot.pending.length-1} 项请求，将分别确认</small>}
    </m.div>
}
