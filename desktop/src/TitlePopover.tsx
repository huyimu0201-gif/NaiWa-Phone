// SPDX-License-Identifier: Apache-2.0
import {useEffect,useLayoutEffect,useRef,useState} from 'react'
import type {ReactNode} from 'react'
import {useDesk} from './desk'
import {usePointerPrism} from './optics'
import {useStill} from './transition'

type Phase='open'|'closing'|'closed'

export function useTitlePopover(){
  const {visible,reviewing,tutorial}=useDesk()
  const still=useStill()
  const host=useRef<HTMLDivElement>(null)
  const trigger=useRef<HTMLButtonElement>(null)
  const [phase,setPhase]=useState<Phase>('closed')
  const blocked=!visible||!!reviewing||tutorial
  const open=!blocked&&phase==='open'
  const close=()=>setPhase(value=>value==='closed'||still?'closed':'closing')
  const toggle=()=>open?close():setPhase('open')
  useEffect(()=>{
    if(blocked||still&&phase==='closing')setPhase('closed')
    if(!open)return
    const outside=(e:Event)=>{
      if(!host.current?.contains(e.target as Node))close()
    }
    const escape=(e:KeyboardEvent)=>{
      if(e.key!=='Escape'||e.isComposing)return
      e.preventDefault()
      trigger.current?.focus({preventScroll:true})
      close()
    }
    window.addEventListener('pointerdown',outside,true)
    window.addEventListener('focusin',outside)
    window.addEventListener('keydown',escape)
    window.addEventListener('blur',close)
    return ()=>{
      window.removeEventListener('pointerdown',outside,true)
      window.removeEventListener('focusin',outside)
      window.removeEventListener('keydown',escape)
      window.removeEventListener('blur',close)
    }
  },[phase,blocked,still])
  const present=open||!blocked&&!still&&phase==='closing'
  return {host,trigger,open,present,close,toggle,setPhase}
}

export function TitlePopover({state,name,label,children}:{
  state:ReturnType<typeof useTitlePopover>
  name:'island-popover'|'theme-popover'
  label:string
  children:ReactNode
}){
  const prism=usePointerPrism<HTMLDivElement>({disabled:!state.open})
  const panel=useRef<HTMLDivElement>(null)
  const {open,setPhase}=state
  useLayoutEffect(()=>{
    if(open)return
    const transitions=panel.current!.getAnimations().filter(a=>a instanceof CSSTransition)
    let exiting=true
    void Promise.allSettled(transitions.map(a=>a.finished)).then(()=>{
      if(exiting)setPhase('closed')
    })
    return ()=>{exiting=false}
  },[open,setPhase])
  return <div ref={panel} className={name+' frost prism-surface'} role="dialog" aria-label={label}
    data-testid={name} aria-hidden={state.open?undefined:true}
    style={{transformOrigin:name==='theme-popover'?'top right':'top center'}}
    {...prism}>
    <div style={{display:'contents'}} {...(state.open?{}:{inert:''})}>{children}</div>
  </div>
}
