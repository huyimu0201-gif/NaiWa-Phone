// SPDX-License-Identifier: Apache-2.0
import {useEffect, useLayoutEffect, useRef, useState} from 'react'
import type {PointerEvent as ReactPointer} from 'react'
import {call, describeQuality, display, message, operable, same, targetOf} from './api'
import type {Key, Point} from './api'
import {agentScreens, watchAgent, beginContact,binding, bindVideo, cancelContact, clearRecovery, connect, context, disconnected, get, input, inputTimes, keypress, moveContact, paint, resetWheel, screenPoint, scrollAt, sendText, sheet, toast, takeOnPress, useDesk, viewMain, windowOp} from './desk'
import {dropIds, sendBatch} from './Files'
import {mirror} from './video'
import type {Mirror, VideoMetrics} from './video'
import {AppMark, Icon} from './art'
import {RollingNumber} from './NumberRoll'

type Touch={start:Point;id:number;stamp:string;pane:string;since:number;continuous:boolean;box:DOMRectReadOnly;dpr:number}
const keys:Record<string,Key>={' ':'space',Enter:'enter',Delete:'delete',Backspace:'delete',Tab:'tab',
  ArrowUp:'up',ArrowDown:'down',ArrowLeft:'left',ArrowRight:'right',Escape:'back'}

function accepts(){
  const d=get()
  return !!context()&&operable(d.surface)&&!d.sheet&&d.page==='overview'
}
function sameGeometry(t:Touch,el:HTMLCanvasElement){
  const b=el.getBoundingClientRect()
  return t.dpr===devicePixelRatio&&b.left===t.box.left&&b.top===t.box.top&&
    b.width===t.box.width&&b.height===t.box.height
}

// Release-only presses can outlive a change of ownership. A status update can
// reveal Agent ownership while this press is still held. Never replay it.
function interruptHeld(touch?:Touch){
  if(touch&&!touch.continuous&&performance.now()-touch.since<=5000)takeOnPress(touch)
}

export function Screen(){
  const d=useDesk()
  const canvas=useRef<HTMLCanvasElement>(null)
  const ime=useRef<HTMLTextAreaElement>(null)
  const down=useRef<Touch>()
  const draft=useRef<{key:string;trustedValue:string}>()
  const [problem,problemSet]=useState('')
  const [composing,compose]=useState('')
  const [retry,restart]=useState(0)
  const [dismissed,dismiss]=useState('')
  const [drag,setDrag]=useState(false)
  const [imeActive,setImeActive]=useState(false)
  const stream=d.live&&d.visible&&d.pane&&d.surface?.online&&d.page==='overview'?d.surface.video.stream:''
  const real=d.presented&&!!stream
  const active=agentScreens(d)
  const shared=active.length===1?active[0]:undefined
  const connectionLabel=real?'':d.fault||problem||(
    d.busy?'正在连接…':
    stream?(d.surface?.virtual?'独立屏已连接，正在等待首帧':'正在等待首帧'):
    d.pane?(d.surface?.human?'已接管，自动重连暂停。请先检查连接，确认可交还控制后再恢复 Agent。':'镜像已断开，正在等待同一台手机恢复'):
    shared?((shared.human?'你已接管':shared.online?'Agent 已连接':'Agent 连接已中断')+' · '+display(shared.virtual)):
    active.length?'多个屏幕有 Agent 任务，请选择设备和屏幕':
    disconnected(d)?'镜像已断开':d.surface?.online||d.devices.some(row=>row.device===d.target?.device&&row.state==='device')?
      '设备在线，可连接镜像':'请连接设备')
  useLayoutEffect(()=>{
    const el=canvas.current!,s=get().surface
    if(!s||!stream)return
    let view:Mirror|undefined,stop=false,id=0,attempts=0
    const close=()=>{
      stop=true
      clearTimeout(id)
      view?.close()
      paint()
    }
    // Read-only aggregate counters. No ticket or callable video client leaves this closure.
    Object.defineProperty(el,'performanceCounters',{configurable:true,get:()=>view?.metrics()})
    const error=(code:string)=>{
      if(stop)return
      paint()
      problemSet(message(Error(code)))
      if(code.startsWith('transport_')||code==='invalid_grant'){
        id=window.setTimeout(start,Math.min(8000,450*2**attempts++))
      }
    }
    async function start(){
      if(stop||!s)return
      try{
        const grant=await call('video_ticket',targetOf(s))
        if(stop)return
        view=mirror({...grant,canvas:el,cue:get().host.demo,fitDisplay:true,
          onState:msg=>{if(msg.type==='reset'||msg.type==='closed')paint()},
          onFrame:f=>{
            if(stop)return
            if(!get().presented){problemSet('');attempts=0}
            paint(f)
          },
          onError:error})
      }catch(e){
        error(String(e instanceof Error?e.message:e))
      }
    }
    problemSet('')
    bindVideo(close)
    void start()
    return ()=>{close();bindVideo()}
  },[stream,retry])

  useEffect(()=>{
    const el=canvas.current!
    // A moving viewport is not a swipe. Abort the original pointer even
    // if a second resize restores the bounds before pointerup.
    function cancelPress(){
      resetWheel()
      if(!down.current)return
      down.current=undefined
      cancelContact()
    }
    const wheel=(e:WheelEvent)=>{
      e.preventDefault()
      if(e.ctrlKey){cancelPress();void windowOp(e.deltaY>0?'zoom_out':'zoom_in');return}
      if(!accepts()||down.current?.continuous)return resetWheel()
      scrollAt(el,e)
    }
    function drop(event:Event){
      setDrag(false)
      const now=get(),ids=dropIds(event)
      if(!ids.length||now.host.child||now.sheet||now.tutorial||now.page!=='overview'||now.reviewing)return
      if(!context())return toast('本设备正在协作，请先接管')
      void sendBatch(ids,'/sdcard/Download')
    }
    function hovering(event:Event){setDrag(Boolean((event as CustomEvent<boolean>).detail)&&!get().host.child&&!get().sheet)}
    function cancel(){down.current=undefined;cancelContact();draft.current=undefined;compose('');if(ime.current)ime.current.value=''}
    window.addEventListener('naiwa-drag',hovering)
    window.addEventListener('naiwa-drop',drop)
    window.addEventListener('blur',cancel)
    window.addEventListener('resize',cancelPress)
    el.addEventListener('wheel',wheel,{passive:false})
    return ()=>{
      el.removeEventListener('wheel',wheel)
      window.removeEventListener('naiwa-drag',hovering)
      window.removeEventListener('naiwa-drop',drop)
      window.removeEventListener('blur',cancel)
      window.removeEventListener('resize',cancelPress)
    }
  },[])

  const interactive=real&&operable(d.surface)&&!d.reviewing&&!d.sheet&&!d.tutorial
  useLayoutEffect(()=>{
    const touch=down.current
    down.current=undefined
    if(touch&&canvas.current&&sameGeometry(touch,canvas.current))interruptHeld(touch)
    cancelContact()
    draft.current=undefined
    compose('')
    if(ime.current)ime.current.value=''
    if(interactive){
      ime.current?.focus({preventScroll:true})
      setImeActive(document.activeElement===ime.current)
    }else{
      ime.current?.blur()
      setImeActive(false)
    }
  },[interactive,d.surface?.epoch,stream,d.pane?.pane])

  function press(e:ReactPointer<HTMLCanvasElement>){
    resetWheel()
    if(e.altKey){void windowOp('drag');return}
    if(!e.isPrimary||down.current||!real||d.reviewing)return
    const box=e.currentTarget.getBoundingClientRect()
    const p=screenPoint(box,e.clientX,e.clientY)
    if(!p)return
    if(d.surface?.capabilities?.control==='blocked'){
      toast('仅可观看 · 请在手机上允许 Companion 操控主屏后复查')
      return
    }
    if(e.button===0&&takeOnPress()){
      e.preventDefault()
      down.current=undefined
      return
    }
    const pane=get().pane
    if(!pane||!accepts())return
    e.preventDefault()
    if(ime.current){
      ime.current.style.left=Math.floor(e.clientX-box.left)+'px'
      ime.current.style.top=Math.floor(e.clientY-box.top)+'px'
      ime.current.focus({preventScroll:true})
    }
    if(e.button===2||e.button===1){keypress(e.button===2?'back':'home');return}
    if(e.button!==0)return
    const continuous=!!d.surface?.capabilities?.touch&&d.surface.route!=='secure'
    if(continuous&&!beginContact(p)){toast('上次输入尚未完成');return}
    down.current={id:e.pointerId,start:p,since:performance.now(),stamp:binding(),pane:pane.pane,continuous,
      box,dpr:devicePixelRatio}
    e.currentTarget.setPointerCapture(e.pointerId)
  }
  function release(e:ReactPointer<HTMLCanvasElement>){
    const touch=down.current
    if(!touch||touch.id!==e.pointerId)return
    down.current=undefined
    if(!sameGeometry(touch,e.currentTarget))return cancelContact()
    if(!accepts()||binding()!==touch.stamp||get().pane?.pane!==touch.pane){
      // Pointer-up can run before React commits the new busy snapshot.
      interruptHeld(touch)
      return cancelContact()
    }
    const p=screenPoint(touch.box,e.clientX,e.clientY)
    if(!p)return cancelContact()
    if(touch.continuous)return moveContact(p,true)
    const time=Math.round(performance.now()-touch.since)
    if(time>5000)return
    const start=touch.start
    if(Math.hypot(p.x-start.x,p.y-start.y)<Math.max(4,p.width*.008)){
      // Companion reports completion before the next gesture. A short click
      // only needs the minimum accepted stroke after the physical release.
      const surface=get().surface
      const short=surface?.route==='secure'&&surface.capabilities?.touch?10:35
      input({action:'tap',arguments:{...start,ms:time<150?short:time}})
    }else input({action:'swipe',arguments:{...start,x2:p.x,y2:p.y,ms:Math.max(30,time)}})
  }
  return <>
    <canvas data-testid="mirror" aria-label="实时镜像" ref={canvas}
      data-app={d.host.demo&&real?d.surface?.demo_view?.package:undefined}
      onPointerDown={press} onPointerUp={release}
      onPointerMove={e=>{
        const gesture=down.current
        if(!gesture||gesture.id!==e.pointerId)return
        if(!sameGeometry(gesture,e.currentTarget)){down.current=undefined;cancelContact();return}
        if(!gesture.continuous&&!get().liveDrag)return
        const p=screenPoint(gesture.box,e.clientX,e.clientY)
        if(!p){down.current=undefined;cancelContact();return}
        if(gesture.continuous)return moveContact(p)
        // A Companion stroke cannot be withdrawn like a scrcpy DOWN. Keep taps
        // local until release, and start a real stroke only after drag intent.
        const start=gesture.start
        if(Math.hypot(p.x-start.x,p.y-start.y)<Math.max(4,p.width*.008))return
        if(!accepts()||binding()!==gesture.stamp||get().pane?.pane!==gesture.pane||
          performance.now()-gesture.since>5000){
          down.current=undefined
          interruptHeld(gesture)
          return
        }
        if(!beginContact(start,p)){
          down.current=undefined
          toast('上次输入尚未完成')
          return
        }
        gesture.continuous=true
      }}
      onLostPointerCapture={e=>{if(down.current?.id===e.pointerId){down.current=undefined;cancelContact()}}}
      onPointerCancel={e=>{if(down.current?.id===e.pointerId){down.current=undefined;cancelContact()}}}
      onContextMenu={e=>e.preventDefault()}/>
    {real&&d.surface?.virtual&&d.surface.waiting_for_app&&dismissed!==stream&&
      !d.sheet&&!d.host.child&&!d.reviewing&&!d.tutorial&&(!d.surface.busy||d.surface.human)&&
      <section className="virtual-welcome scroll" aria-label="独立屏使用提示">
        <button className="icon-btn" aria-label="收起独立屏提示" onClick={()=>{dismiss(stream);ime.current?.focus()}}><Icon name="close" size={16}/></button>
        <h3>独立屏已连接</h3>
        <p>部分手机没有副屏桌面，打开应用前会显示黑色背景。</p>
        <button className="primary" disabled={d.busy} onClick={()=>sheet('apps')}><Icon name="apps" size={16}/>选择应用</button>
        <button className="text-btn" disabled={d.busy} onClick={viewMain}>查看手机主屏</button>
      </section>}
    {real&&d.host.demo&&d.surface?.demo_view&&<>
      {d.surface.demo_view.readout&&<output className="demo-readout" aria-label="计算结果"
        style={{fontSize:Math.min(13,137/d.surface.demo_view.readout.length)+'cqw'}}>{d.surface.demo_view.readout}</output>}
      {d.surface.demo_view.focused&&<div className="demo-editor" aria-label="演示编辑框">
        {d.surface.demo_view.count?'•'.repeat(Math.min(d.surface.demo_view.count,14)):'输入文字'}
        <i/>{d.surface.demo_view.count>0&&<small>{d.surface.demo_view.count} 字符</small>}
      </div>}
    </>}
    <textarea aria-label="手机输入法" autoCorrect="off" autoCapitalize="off" autoComplete="off"
      readOnly={!interactive} spellCheck="false" tabIndex={-1} ref={ime} rows={1} className="phone-ime"
      onFocus={()=>{if(interactive)setImeActive(true)}}
      onKeyDown={e=>{
        if(e.key==='F6'||e.key==='F8')return
        if(!accepts()||!e.isTrusted||e.nativeEvent.isComposing||e.keyCode===229||e.altKey||e.metaKey||draft.current)return
        if(e.ctrlKey){
          const k=e.key.toLowerCase()
          if(k==='c'||k==='v'||k==='a'){
            e.preventDefault()
            if(e.repeat||e.shiftKey)return
            if(k==='a')input({action:'shortcut',arguments:{name:'select_all'}},e.currentTarget)
            else input(k==='c'?'copy':'paste')
          }
          return
        }
        if(keys[e.key]){
          e.preventDefault()
          if(e.key==='Enter'&&e.repeat)return
          if(e.key==='Enter'&&e.shiftKey)input({action:'shortcut',arguments:{name:'newline'}},e.currentTarget)
          else keypress(keys[e.key],e.currentTarget)
        }
      }}
      onBlur={e=>{setImeActive(false);draft.current=undefined;compose('');e.currentTarget.value=''}}
      onCompositionStart={e=>{if(e.isTrusted&&accepts())draft.current={key:binding(),trustedValue:''}}}
      onCompositionUpdate={e=>{if(e.isTrusted&&draft.current?.key===binding())compose(e.data)}}
      onCompositionEnd={e=>{
        // Chromium's final insertCompositionText input still has isComposing=true.
        const commit=draft.current
        draft.current=undefined
        compose('')
        e.currentTarget.value=''
        // Windows IMEs can commit the converted phrase before an input event
        // updates the last pre-edit syllables. Accept a trusted final commit or
        // the exact last trusted composing input, never a cancelled composition.
        if(commit&&commit.key===binding()&&accepts()&&document.activeElement===e.currentTarget&&
           e.data&&(e.isTrusted||commit.trustedValue===e.data))sendText(e.data,e.currentTarget)
      }}
      onInput={e=>{
        const event=e.nativeEvent as InputEvent
        if(event.isComposing||draft.current){
          if(draft.current&&e.isTrusted&&['insertCompositionText','insertFromComposition','insertText'].includes(event.inputType))
            draft.current.trustedValue=e.currentTarget.value
          return
        }
        const value=e.currentTarget.value
        e.currentTarget.value=''
        compose('')
        if(event.inputType==='insertText'&&accepts()&&e.isTrusted)sendText(value,e.currentTarget)
      }}
      onPaste={e=>e.preventDefault()} onDrop={e=>e.preventDefault()} onContextMenu={e=>e.preventDefault()}/>
    {composing&&interactive&&<div className="preedit">{composing}</div>}
    {interactive&&imeActive&&<div className="ime-cue" role="status" data-testid="ime-active-cue">
      <Icon name="keyboard" size={12}/><span>键盘正发往手机</span><kbd>F6</kbd><span>返回桌面</span>
    </div>}
    {!real&&<div className="offline">
      <AppMark size={86}/>
      <h2>NaiWa Phone</h2>
      {d.reconnectRecovery&&(!d.target||same(d.reconnectRecovery,d.target))&&!stream&&!d.pane?<>
        <p role="alert">{d.reconnectRecovery.device} · {display(d.reconnectRecovery.virtual)} 重连失败：{d.reconnectRecovery.reason}
          {d.reconnectRecovery.destroyedVirtual?'（原独立屏已关闭）':''}</p>
        <small className="offline-recovery">原配置：{describeQuality(d.reconnectRecovery.previous)}</small>
        <div className="row">
          <button className="primary" disabled={d.busy} onClick={()=>{
            const prev=d.reconnectRecovery!.previous
            clearRecovery()
            void connect(prev)
          }}>按原配置重连</button>
          {d.reconnectRecovery.virtual&&!d.host.child&&<button className="soft" disabled={d.busy} onClick={()=>{
            const prev=d.reconnectRecovery!.previous
            clearRecovery()
            void connect({...prev,virtual:false})
          }}>查看手机主屏</button>}
        </div>
        {!d.host.child&&<button className="text-btn" onClick={()=>sheet('connect')}>连接设置</button>}
      </>:<>
        <p className="state-in" key={connectionLabel}>{connectionLabel}</p>
        {shared&&!problem&&!shared.human&&<small>按 F8 接管本设备，暂停 Agent</small>}
        {shared?.online&&!problem&&<button className="primary" disabled={d.busy} onClick={()=>watchAgent(shared)}>
          查看{display(shared.virtual)}画面</button>}
        {problem&&stream?<button className="soft" onClick={()=>restart(v=>v+1)}>重新订阅</button>:
          !d.host.child&&<button className="soft" disabled={d.busy} onClick={()=>sheet('connect')}><Icon name="settings"/>连接设置</button>}
        {problem&&stream&&!d.host.child&&<button className="text-btn" onClick={()=>sheet('connect')}>连接设置</button>}
        {problem&&stream&&d.surface?.virtual&&!d.host.child&&<button className="text-btn" onClick={viewMain}>查看手机主屏</button>}
        {d.snapshot.handoffs.length>0&&<button className="text-btn" onClick={()=>sheet('activity')}>查看接管设备</button>}
      </>}
    </div>}
    {drag&&d.presented&&<div className="drop-mask"><Icon name="upload" size={32}/>{d.surface?.capabilities?.files?'松开后发送到 Download':'当前连接不支持文件传输'}</div>}
  </>
}

export function VideoReadout(){
  const [sample,set]=useState<{fps:number;stats:VideoMetrics}>()
  useEffect(()=>{
    let num=0,then=0
    const update=()=>{
      const el=document.querySelector<HTMLCanvasElement & {performanceCounters?:VideoMetrics}>('canvas[data-testid="mirror"]')
      const stats=el?.performanceCounters
      if(!stats)return
      const now=performance.now()
      if(then&&stats.painted>=num)set({fps:Math.round((stats.painted-num)*1000/(now-then)),stats})
      then=now;num=stats.painted
    }
    update()
    const timer=setInterval(update,1000)
    return ()=>clearInterval(timer)
  },[])
  const times=inputTimes()
  const title=times?'输入往返 '+times.count+' 次 · P50 '+times.median+' ms · P95 '+times.p95+' ms':'每秒画布提交次数与相对积压'
  return <span className="readout" title={title}>
    <Icon name="activity" size={14}/><span>{sample?<RollingNumber value={sample.fps} minDelta={10} suffix=" fps"/>:'– fps'}</span>
    <i/><span>{sample?sample.stats.lagMs.toFixed(1):'–'} ms</span>
  </span>
}
