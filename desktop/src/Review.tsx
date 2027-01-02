// SPDX-License-Identifier: Apache-2.0
import {useEffect,useLayoutEffect,useRef,useState} from 'react'
import * as m from 'motion/react-m'
import {agents,label,same} from './api'
import type {Prompt} from './api'
import {Icon} from './art'
import {canDeferReview,decide,deferReview,get,revealRequest,reviewMatches,transfer,useDesk} from './desk'
import {Pet} from './Pets'
import {transitionFor} from './motion'
import {RollingNumber} from './NumberRoll'
import {usePointerPrism} from './optics'
import {useStill} from './transition'

const reasons:Record<string,string>={widget:'操作跨应用组件',guarded:'操作受保护页面',send:'发送内容',payment:'支付或交易',verification:'获取验证码',permission:'更改权限',delete:'删除内容',
  overwrite:'覆盖内容',submit:'提交表单',ambiguous:'目标不明',edit_key:'编辑操作',long_press:'长按操作',visual:'视觉候选',unverified_swipe:'滑动操作'}
const verbs:Record<string,string>={click:'点击控件',tap:'点击坐标',swipe:'滑动屏幕',key:'发送按键',text:'输入文字',launch:'打开应用'}
const intentSources:Record<string,string>={playbook:'本机剧本',local:'本机操作'}

function describeCue(q:Prompt):string{
  if(q.detail)return q.detail
  if(q.operation==='text')return '文字编辑（内容不展示）'
  if(q.operation==='swipe')return q.target?'起点 '+q.target:'滑动轨迹'
  if(q.operation==='tap')return q.target?'坐标 '+q.target:'触控坐标'
  if(q.operation==='key')return q.target?'按键 '+q.target:'系统按键'
  if(q.operation==='launch')return q.target?'启动 '+q.target:'打开应用'
  return ''
}

export function Approval({request:q}:{request:Prompt}){
  const modal=useRef<HTMLDialogElement>(null)
  const still=useStill()
  const [peeking,peek]=useState(false)
  const [preview,setPreview]=useState(false)
  const prism=usePointerPrism<HTMLDivElement>()
  useLayoutEffect(()=>{
    const el=modal.current!
    el.showModal()
    // Ensure native <dialog>.showModal() never steals initial focus to a header button.
    el.querySelector<HTMLButtonElement>('.review-deny')?.focus({preventScroll:true})
    return ()=>el.close()
  },[])
  return <dialog ref={modal} className={'approval'+(peeking?' peeking':'')+(preview?' is-preview':'')} data-testid="approval-dialog"
    aria-labelledby="review-title" onCancel={e=>{
      e.preventDefault()
      if(preview)setPreview(false)
      else peek(false)
    }}>
    <m.div className="approval-card frost prism-surface" data-testid="approval-island" data-beam="active" {...prism}
      initial={still?false:{opacity:0,transform:'translateY(-14px) scale(.96)'}}
      animate={{opacity:1,transform:'translateY(0px) scale(1)'}} transition={transitionFor(still)}>
      <i className="prism-rim" data-tone="warn" aria-hidden="true"/>
      <i className="prism-border-beam" data-tone="warn" aria-hidden="true"/>
      <Review request={q} peeking={peeking} peek={peek} preview={preview} setPreview={setPreview}/>
    </m.div>
  </dialog>
}

export function Review({request:q,peeking,peek,preview=false,setPreview}:{
  request:Prompt;peeking:boolean;peek:(value:boolean)=>void;preview?:boolean;setPreview?:(value:boolean)=>void
}){
  const d=useDesk()
  const [busy,set]=useState(false)
  const denyRef=useRef<HTMLButtonElement>(null)
  const still=useStill()
  const matches=reviewMatches(q)
  const inChild=!d.host.child&&d.snapshot.surfaces.some(s=>same(s,q)&&s.display===q.display&&s.child)
  useEffect(()=>{if(!matches){peek(false);setPreview?.(false)}},[matches,peek,setPreview])
  useEffect(()=>{
    const restore=()=>peek(false)
    window.addEventListener('blur',restore)
    return ()=>window.removeEventListener('blur',restore)
  },[peek])
  useLayoutEffect(()=>{
    if(!peeking&&!preview)denyRef.current?.focus({preventScroll:true})
  },[q.id,preview])
  const total=useRef(Math.max(1,Math.ceil(q.expires_in)))
  const [seconds,tick]=useState(Math.ceil(q.expires_in))
  useEffect(()=>{
    total.current=Math.max(total.current,Math.ceil(q.expires_in),1)
    const until=performance.now()+q.expires_in*1000
    const update=()=>tick(Math.max(0,Math.ceil((until-performance.now())/1000)))
    update()
    const timer=setInterval(update,500)
    return ()=>clearInterval(timer)
  },[q.expires_in])
  async function answer(e:React.MouseEvent,value:boolean|'hold'){
    if(busy||peeking||preview||!e.isTrusted||!seconds||get().reviewing?.id!==q.id)return
    if(value===true&&!matches)return
    set(true)
    try{if(value==='hold')await transfer(q.device,true,undefined,true);else await decide(q,value)}
    finally{set(false)}
  }
  const deferrable=canDeferReview(d,q)
  const a=d.snapshot.agents.find(row=>row.task===q.task)
  const device=d.devices.find(row=>row.device===q.device)
  const ratio=Math.max(0,Math.min(1,seconds/Math.max(1,total.current)))
  const reasonLabel=reasons[q.reason]||'执行操作'
  const verb=verbs[q.operation]||q.operation
  const cue=describeCue(q)
  const compactMode=!d.host.studio
  return <m.div className={'approval-content'+(preview?' is-preview':'')} data-testid="approval-content"
    layout={still?false:'position'} layoutDependency={q.id+'/'+String(preview)}
    initial={still?false:{opacity:0}} animate={{opacity:1}} transition={transitionFor(still)}>
    <div className="approval-island-bar">
      <div className="row between review-meta">
        <span className="approval-badge">
          <span className="naiwa-emblem approval-emblem" aria-hidden="true"><img src="./naiwa-badge.webp" alt="" width="15" height="15" draggable={false}/></span>
          <i className="prism-orb prism-orb--xs" data-orb-state={seconds>0?'warn':'idle'} aria-hidden="true"/>
          {preview?'预览画面':'单次审批'}
        </span>
        {matches&&compactMode&&!preview&&<button type="button" className="inspect-target"
          onPointerDown={e=>{if(e.isPrimary&&e.button===0){e.currentTarget.setPointerCapture(e.pointerId);peek(true)}}}
          onLostPointerCapture={()=>peek(false)} onPointerCancel={()=>peek(false)} onPointerUp={()=>peek(false)}
          onKeyDown={e=>{if(e.key===' '&&!e.repeat){e.preventDefault();peek(true)}}}
          onKeyUp={e=>{if(e.key===' ')peek(false)}} onBlur={()=>peek(false)}>
          <Icon name="eye" size={13}/>按住看画面</button>}
        {matches&&setPreview&&<button type="button" className={'inspect-target review-preview-toggle'+(preview?' is-locked':'')}
          data-testid="review-preview-toggle" aria-pressed={preview}
          title={preview?'返回审批卡片 · Esc':'锁定画面预览，松手不遮挡'}
          onClick={()=>{peek(false);setPreview(!preview)}}>
          <Icon name="eye" size={13}/>{preview?'返回审批':'锁定看画面'}</button>}
        <span className={'approval-timer'+(seconds<=8?' is-urgent':'')}><RollingNumber value={seconds} suffix=" s"/></span>
      </div>
      <span className="approval-countdown" aria-hidden="true"><i style={{transform:'scaleX('+ratio+')'}}/></span>
    </div>
    {preview?<div className="review-preview-bar row between" data-testid="review-preview-bar">
      <small>画面预览已锁定 · 按 Esc 返回审批，随时按 F8 接管</small>
      <button type="button" className="soft mint review-preview-takeover" disabled={busy||!seconds}
        onClick={e=>{
          if(!e.isTrusted||busy||!seconds||get().reviewing?.id!==q.id)return
          set(true)
          void transfer(q.device,true,undefined,true).finally(()=>set(false))
        }}><kbd className="review-kbd" aria-hidden="true">F8</kbd><span>接管</span></button>
    </div>:<>
    <div className="review-title row">
      <span className="approval-pet-halo"><Pet client={a?.client ?? 'agent'} phase="approval_pending" size={38}/></span>
      <div className="review-headline">
        <span className="approval-reason-chip">{reasonLabel}</span>
        <h2 id="review-title">{a?agents[a.client]:'Agent'} 请求{reasonLabel}</h2>
      </div>
    </div>
    {matches?<m.p className="review-note"
      initial={still?false:{opacity:0,transform:'translateY(4px)'}}
      animate={{opacity:1,transform:'translateY(0px)'}} transition={transitionFor(still)}>
      请核对画面和动作。允许后立即执行一次，密码输入始终禁止。</m.p>:
      !q.current?<p role="alert" className="review-alert amber">审批目标已变化，已阻止放行。请拒绝后让 Agent 刷新并重新申请。</p>:
      inChild?<p className="review-note">请在独立窗口核对画面并完成复核。此处可直接拒绝。</p>:
      <p className="review-alert amber" role="alert">画面与审批目标不一致，已阻止放行。
        <button className="text-btn" disabled={busy||d.busy} onClick={revealRequest}>刷新画面</button></p>}
    <dl className="approval-dl">
      <dt>设备</dt><dd>{device?label(device):q.device} · {q.display===0?'主屏':'独立屏 '+q.display}</dd>
      <dt>应用</dt><dd><code>{q.package}</code></dd>
      <dt>动作</dt><dd>{verb} <code>{q.operation}</code>{q.target&&<> · <bdi>{q.target}</bdi></>}</dd>
      {cue&&<><dt>细节</dt><dd data-testid="review-cue"><bdi>{cue}</bdi></dd></>}
      <dt>意图</dt><dd data-testid="review-intent">{q.intent
        ? <><span className="review-intent-source">{intentSources[q.intent_source??'']||'可信来源'}</span> <bdi>{q.intent}</bdi></>
        : <span className="review-no-intent">未提供任务意图</span>}</dd>
      <dt>任务</dt><dd><code>{q.task.slice(-8)}</code></dd>
    </dl>
    <div className="review-actions">
      <button ref={denyRef} autoFocus className="soft review-deny prism-ripple" disabled={busy||!seconds} onClick={e=>answer(e,false)}>拒绝</button>
      <button className="soft mint review-takeover prism-ripple" aria-label="接管" title={'立即接管 '+q.device+' · F8'} disabled={busy||!seconds} onClick={e=>answer(e,'hold')}>
        <kbd className="review-kbd" aria-hidden="true">F8</kbd><span>接管</span>
      </button>
      {inChild&&q.current?<button className="primary prism-ripple" disabled={busy||d.busy||!seconds} onClick={revealRequest}>前往独立窗口</button>:
        <button className="primary prism-ripple" disabled={busy||!seconds||!matches} onClick={e=>answer(e,true)}>复核并允许</button>}
    </div>
    <div className="approval-escape row between" data-testid="approval-f8-escape">
      <span className="row"><Icon name="hand" size={13}/><span>随时按 <kbd>F8</kbd> 立即接管 {q.device}</span></span>
      <span className="row">
        {deferrable&&<button type="button" className="text-btn review-defer" onClick={deferReview}>稍后处理</button>}
        {d.snapshot.pending.length>1&&<small>另有 {d.snapshot.pending.length-1} 项待确认</small>}
      </span>
    </div>
    </>}
  </m.div>
}
