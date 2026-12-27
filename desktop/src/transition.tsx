// SPDX-License-Identifier: Apache-2.0
import {Children,cloneElement,createContext,isValidElement,useContext,useEffect,useId,useLayoutEffect,useRef,useState,useSyncExternalStore} from 'react'
import type {ButtonHTMLAttributes,HTMLAttributes,ReactNode} from 'react'
import {LazyMotion,MotionConfig,domMax,spring as physics} from 'motion/react'
import * as m from 'motion/react-m'
import {toast,useDesk,warn} from './desk'
import {call} from './api'
import {AppMark} from './art'
import {spring,effectSpring,transitionFor} from './motion'

const media=matchMedia('(prefers-reduced-motion: reduce)')
const subscribe=(listener:()=>void)=>{
  media.addEventListener('change',listener)
  return ()=>media.removeEventListener('change',listener)
}
const Still=createContext(false)
export const useStill=()=>useContext(Still)
type LocalRequest={id:string;title:string;detail:string;action:string}
const Confirmation=createContext<LocalRequest|undefined>(undefined)
export const useConfirmation=()=>useContext(Confirmation)

// Use Motion's sampled physical response for CSS feedback too. No per-frame
// JS, inherited property animation, or always-running animation scheduler.
for(const [key,config] of [['space',spring],['effect',effectSpring]] as const){
  const curve=physics({...config,keyframes:[0,1]}).toString()
  if(CSS.supports('transition','transform '+curve))
    document.documentElement.style.setProperty('--'+key+'-motion',curve)
}

export function MotionRoot({children}:{children:ReactNode}){
  const d=useDesk()
  const reduced=useSyncExternalStore(subscribe,()=>media.matches)
  const still=reduced||d.reduce||!d.visible
  const [prompt,show]=useState<LocalRequest>()
  useLayoutEffect(()=>{
    if(!still)return
    // End in-flight compositor work on a live preference or visibility change.
    for(const a of document.getAnimations()){
      if(a.playState==='running'&&a.effect?.getTiming().iterations!==Infinity)a.finish()
    }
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
export function Segments({children,className='',as:Group='div',...props}:HTMLAttributes<HTMLElement>&{as?:'nav'|'div'}){
  const id=useId(),still=useStill()
  return <Group className={'choices '+className} {...props}>{Children.map(children,child=>{
    if(!isValidElement<ButtonHTMLAttributes<HTMLButtonElement>>(child)||child.props['aria-pressed']!==true)return child
    return cloneElement(child,{},<m.span aria-hidden="true" className="selection" layoutId={still?undefined:id}
      initial={false} transition={transitionFor(still)} style={{borderRadius:24}}/>,child.props.children)
  })}</Group>
}

function Notice({text,display}:{text:string;display:boolean}){
  const {visible}=useDesk()
  const left=useRef(3100)
  const still=useStill()
  useEffect(()=>{
    if(!visible)return
    const start=performance.now()
    const timer=window.setTimeout(()=>toast(''),left.current)
    return ()=>{clearTimeout(timer);left.current=Math.max(0,left.current-performance.now()+start)}
  },[visible])
  if(!display)return null
  return <div className="toast" role="status">
    <m.div initial={still?false:{opacity:0,transform:'translateY(-6px) scale(.98)'}}
      animate={{opacity:1,transform:'translateY(0px) scale(1)'}} transition={transitionFor(still)}>{text}</m.div>
  </div>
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
  useLayoutEffect(()=>{
    const dialog=ref.current!
    dialog.showModal()
    return ()=>dialog.close()
  },[])
  return <dialog className="local-confirm" ref={ref} aria-labelledby="local-title" aria-describedby="local-detail"
    onCancel={e=>{e.preventDefault();cancelLocal(e.currentTarget)}}>
    <m.div initial={still?false:{opacity:0,transform:'scale(.98)'}}
      animate={{opacity:1,transform:'scale(1)'}} transition={transitionFor(still)}>
      <LocalConfirmation request={q}/>
    </m.div>
  </dialog>
}

export function Notifications(){
  const {notice,host,reviewing}=useDesk()
  const prompt=useConfirmation()
  return <>
    {notice&&<Notice key={notice} text={notice} display={host.studio&&!reviewing&&!prompt}/>}
    {host.studio&&prompt&&<LocalDialog key={prompt.id} request={prompt}/>}
  </>
}
