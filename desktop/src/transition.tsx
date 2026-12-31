// SPDX-License-Identifier: Apache-2.0
import {Children,cloneElement,createContext,isValidElement,useContext,useEffect,useId,useLayoutEffect,useRef,useState,useSyncExternalStore} from 'react'
import type {ButtonHTMLAttributes,HTMLAttributes,ReactNode} from 'react'
import {AnimatePresence,LazyMotion,MotionConfig,domMax,spring as physics} from 'motion/react'
import * as m from 'motion/react-m'
import {toast,useDesk,warn} from './desk'
import {call} from './api'
import {AppMark} from './art'
import {spring,effectSpring,exitTransition,transitionFor} from './motion'
import {useDocumentOptics,usePointerPrism} from './optics'

const media=typeof matchMedia==='function'?matchMedia('(prefers-reduced-motion: reduce)'):undefined
const subscribe=(listener:()=>void)=>{
  media?.addEventListener('change',listener)
  return ()=>{media?.removeEventListener('change',listener)}
}
const Still=createContext(false)
export const useStill=()=>useContext(Still)
type LocalRequest={id:string;title:string;detail:string;action:string}
const Confirmation=createContext<LocalRequest|undefined>(undefined)
export const useConfirmation=()=>useContext(Confirmation)

// Use Motion's sampled physical response for CSS feedback too. No per-frame
// JS, inherited property animation, or always-running animation scheduler.
if(typeof CSS!=='undefined'&&typeof CSS.supports==='function'&&typeof document!=='undefined'&&document.documentElement?.style){
  for(const [key,config] of [['space',spring],['effect',effectSpring]] as const){
    const curve=physics({...config,keyframes:[0,1]}).toString()
    if(CSS.supports('transition','transform '+curve))
      document.documentElement.style.setProperty('--'+key+'-motion',curve)
  }
}

export function MotionRoot({children}:{children:ReactNode}){
  const d=useDesk()
  const reduced=useSyncExternalStore(subscribe,()=>!!media?.matches)
  const still=reduced||d.reduce||!d.visible
  const [prompt,show]=useState<LocalRequest>()
  useDocumentOptics(still)
  useLayoutEffect(()=>{
    if(!still)return
    // Motion can enqueue the first compositor keyframes after the React commit.
    const finish=()=>{
      for(const a of document.getAnimations()){
        if((a.pending||a.playState==='running')&&a.playbackRate&&a.effect?.getTiming().iterations!==Infinity)a.finish()
      }
    }
    finish()
    if(document.hidden)return
    let id=requestAnimationFrame(()=>{
      finish()
      id=requestAnimationFrame(finish)
    })
    return ()=>cancelAnimationFrame(id)
  },[still])
  useEffect(()=>{
    const open=(e:Event)=>show((e as CustomEvent<LocalRequest>).detail)
    const dismiss=(e:Event)=>show(current=>current?.id===(e as CustomEvent<string>).detail?undefined:current)
    window.addEventListener('naiwa-confirm',open)
    window.addEventListener('naiwa-dismiss',dismiss)
    return ()=>{
      window.removeEventListener('naiwa-confirm',open)
      window.removeEventListener('naiwa-dismiss',dismiss)
    }
  },[])
  return <LazyMotion features={domMax} strict>
    <MotionConfig reducedMotion={still?'always':'never'} transition={transitionFor(still)}>
      <Still.Provider value={still}><Confirmation.Provider value={prompt}>{children}</Confirmation.Provider></Still.Provider>
    </MotionConfig>
  </LazyMotion>
}

// Only the selection moves. Labels and hit targets stay in their final slots,
// including segments with unequal widths and groups with no current selection.
export function Segments({children,className='',as:Group='div',onPointerLeave,...props}:HTMLAttributes<HTMLElement>&{as?:'nav'|'div'}){
  const id=useId(),hoverId=useId(),still=useStill()
  const [hovered,setHovered]=useState<number|null>(null)
  return <Group className={'choices '+className}
    onPointerLeave={e=>{setHovered(null);onPointerLeave?.(e)}}
    onBlur={e=>{if(!e.currentTarget.contains(e.relatedTarget as Node|null))setHovered(null)}}
    {...props}>{Children.map(children,(child,index)=>{
    if(!isValidElement<ButtonHTMLAttributes<HTMLButtonElement>>(child))return child
    const pressed=child.props['aria-pressed']===true
    const showHover=!still&&!pressed&&!child.props.disabled&&hovered===index
    const {onPointerEnter,onFocus}=child.props
    return cloneElement(child,{
      onPointerEnter:e=>{
        if(e.pointerType!=='touch'&&!still&&!child.props.disabled)setHovered(index)
        onPointerEnter?.(e)
      },
      onFocus:e=>{
        if(!still&&e.currentTarget.matches(':focus-visible')&&!child.props.disabled)setHovered(index)
        onFocus?.(e)
      },
    },
    showHover&&<m.span aria-hidden="true" className="segment-hover-spot" layoutId={hoverId}
      initial={false} transition={transitionFor(still)} style={{borderRadius:24}}/>,
    pressed&&<m.span aria-hidden="true" className="selection" layoutId={still?undefined:id}
      initial={false} transition={transitionFor(still)} style={{borderRadius:24}}/>,
    child.props.children)
  })}</Group>
}

function Notice({text,display}:{text:string;display:boolean}){
  const {visible}=useDesk()
  const left=useRef(3100)
  const still=useStill()
  useEffect(()=>{
    left.current=3100
  },[text])
  useEffect(()=>{
    if(!visible||!text)return
    const start=performance.now()
    const timer=window.setTimeout(()=>toast(''),left.current)
    return ()=>{clearTimeout(timer);left.current=Math.max(0,left.current-performance.now()+start)}
  },[visible,text])
  if(!display||!visible)return null
  const away={opacity:0,transform:'translateY(-5px) scale(.98)'}
  return <AnimatePresence>
    {text&&<div className="toast" role="status">
      <m.div initial={still?false:away} exit={{...away,transition:still?{duration:0}:exitTransition}}
        animate={{opacity:1,transform:'translateY(0px) scale(1)'}} transition={transitionFor(still)}>
        <span className="state-in" key={text}>{text}</span>
      </m.div>
    </div>}
  </AnimatePresence>
}

export function LocalConfirmation({request:q}:{request:LocalRequest}){
  const sending=useRef(false)
  async function answer(allow:boolean){
    if(sending.current)return
    sending.current=true
    try{await call('confirm_local',{id:q.id,allow})}
    catch(e){sending.current=false;warn(e)}
  }
  return <div className="local-body">
    <div className="row"><AppMark size={30}/><h2 id="local-title">{q.title}</h2></div>
    <p id="local-detail">{q.detail}</p>
    <div className="row">
      <button type="button" className="soft" data-cancel="" autoFocus onClick={()=>answer(false)}>取消</button>
      <button type="button" className="primary" onClick={e=>{if(e.isTrusted)void answer(true)}}>{q.action}</button>
    </div>
  </div>
}
export function cancelLocal(dialog:HTMLDialogElement){
  dialog.querySelector<HTMLButtonElement>('[data-cancel]')?.click()
}
function LocalDialog({request:q}:{request:LocalRequest}){
  const ref=useRef<HTMLDialogElement>(null)
  const still=useStill()
  const prism=usePointerPrism<HTMLDivElement>()
  useLayoutEffect(()=>{
    const dialog=ref.current!
    dialog.showModal()
    return ()=>dialog.close()
  },[])
  return <dialog className="local-confirm" ref={ref} aria-labelledby="local-title" aria-describedby="local-detail"
    onCancel={e=>{e.preventDefault();cancelLocal(e.currentTarget)}}>
    <m.div className="local-confirm-card frost prism-surface" {...prism}
      initial={still?false:{opacity:0,transform:'translateY(-10px) scale(.96)'}}
      animate={{opacity:1,transform:'translateY(0px) scale(1)'}} transition={transitionFor(still)}>
      <i className="prism-rim" aria-hidden="true"/>
      <LocalConfirmation request={q}/>
    </m.div>
  </dialog>
}

export function Notifications(){
  const {notice,host,reviewing}=useDesk()
  const prompt=useConfirmation()
  return <>
    <Notice text={notice} display={host.studio&&!reviewing&&!prompt}/>
    {host.studio&&prompt&&<LocalDialog key={prompt.id} request={prompt}/>}
  </>
}
