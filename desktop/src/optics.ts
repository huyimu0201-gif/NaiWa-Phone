// SPDX-License-Identifier: Apache-2.0
import {useEffect,useMemo} from 'react'
import type {PointerEvent as ReactPointerEvent} from 'react'
import {useStill} from './transition'

export interface RectBox{
  left:number
  top:number
  width:number
  height:number
}

export interface PointerOptics{
  x:number
  y:number
  rx:number
  ry:number
  angle:number
}

export const PRISM_SURFACE_SELECTOR=[
  '.prism-surface',
  '.island-shell',
  '.island-popover',
  '.theme-popover',
  '.theme-card',
  '.theme-system-pill',
  '.heatmap-card',
  '.heatmap-stat',
  '.sidebar nav button',
  '.sidebar-foot button',
  '.add-device',
  '.device',
  '.lane',
  '.recent',
  '.safety-card',
  '.safety-key',
  '.studio-welcome',
  '.studio-tools',
  '.studio-tools button',
  '.preview-foot-dock',
  '.primary',
  '.soft',
  '.choices',
  '.island-chip',
  '.capsule',
  '.pet-dock',
  '.approval-card',
  '.local-confirm',
  '.client-list button',
].join(',')

export const RIPPLE_SURFACE_SELECTOR=[
  '.prism-ripple',
  '.primary',
  '.soft',
  '.island-cta',
  '.bar-action',
  '.theme-card',
  '.island-chip',
  '.choices button',
  '.sidebar nav button',
  '.device',
  '.lane',
  '.recent',
].join(',')

const rippleTimers=new WeakMap<HTMLElement,number>()

export function computePointerOptics(rect:RectBox,clientX:number,clientY:number):PointerOptics{
  const width=Math.max(1,rect.width)
  const height=Math.max(1,rect.height)
  const x=clientX-rect.left
  const y=clientY-rect.top
  const rx=Math.max(-1,Math.min(1,(x/width-.5)*2))
  const ry=Math.max(-1,Math.min(1,(y/height-.5)*2))
  const angle=((Math.atan2(y-height/2,x-width/2)*180)/Math.PI+450)%360
  return {x,y,rx,ry,angle}
}

export function applyPointerOptics(el:HTMLElement,clientX:number,clientY:number):PointerOptics{
  const optics=computePointerOptics(el.getBoundingClientRect(),clientX,clientY)
  el.style.setProperty('--mx',optics.x.toFixed(1)+'px')
  el.style.setProperty('--my',optics.y.toFixed(1)+'px')
  el.style.setProperty('--prism-angle',optics.angle.toFixed(1)+'deg')
  el.style.setProperty('--glow-alpha','1')
  return optics
}

export function clearPointerOptics(el:HTMLElement):void{
  el.style.setProperty('--glow-alpha','0')
}

export function triggerPressRipple(el:HTMLElement,clientX:number,clientY:number,still:boolean):void{
  if(still)return
  if('disabled' in el&&(el as HTMLButtonElement).disabled)return
  const rect=el.getBoundingClientRect()
  if(!rect.width||!rect.height)return
  const x=Math.max(0,Math.min(rect.width,clientX-rect.left))
  const y=Math.max(0,Math.min(rect.height,clientY-rect.top))
  el.style.setProperty('--ripple-x',x.toFixed(1)+'px')
  el.style.setProperty('--ripple-y',y.toFixed(1)+'px')
  const prev=rippleTimers.get(el)
  if(prev)window.clearTimeout(prev)
  el.dataset.ripple='1'
  const tid=window.setTimeout(()=>{
    delete el.dataset.ripple
    rippleTimers.delete(el)
  },160)
  rippleTimers.set(el,tid)
}

export interface PointerPrismOptions{
  disabled?:boolean
  ripple?:boolean
}

export function usePointerPrism<T extends HTMLElement=HTMLElement>(options?:PointerPrismOptions){
  const still=useStill()
  const disabled=!!options?.disabled
  const ripple=!!options?.ripple
  return useMemo(()=>({
    'data-prism-managed':'1' as const,
    onPointerMove:(e:ReactPointerEvent<T>)=>{
      if(disabled||still||e.buttons||e.pointerType==='touch')return
      applyPointerOptics(e.currentTarget,e.clientX,e.clientY)
    },
    onPointerLeave:(e:ReactPointerEvent<T>)=>{
      clearPointerOptics(e.currentTarget)
    },
    onPointerDown:(e:ReactPointerEvent<T>)=>{
      if(disabled||!ripple||still||e.button!==0||!e.isPrimary)return
      triggerPressRipple(e.currentTarget,e.clientX,e.clientY,still)
    },
  }),[disabled,ripple,still])
}

// Single passive delegated tracker for all interactive glass surfaces.
// Strictly event-driven on pointermove / pointerleave / pointerdown with zero rAF loops.
export function useDocumentOptics(still:boolean){
  useEffect(()=>{
    const active=new Set<HTMLElement>()
    const clearAll=()=>{
      for(const el of active){
        if(!el.dataset.prismManaged)clearPointerOptics(el)
      }
      active.clear()
    }
    if(still){
      document.querySelectorAll<HTMLElement>(PRISM_SURFACE_SELECTOR).forEach(el=>{
        if(el.style.getPropertyValue('--glow-alpha'))clearPointerOptics(el)
      })
      return
    }
    const onMove=(e:PointerEvent)=>{
      if(e.buttons||e.pointerType==='touch')return clearAll()
      const matched=new Set<HTMLElement>()
      let cur=e.target instanceof Element?e.target:null
      while(cur){
        if(cur instanceof HTMLElement&&cur.matches(PRISM_SURFACE_SELECTOR)){
          matched.add(cur)
          if(!cur.dataset.prismManaged)applyPointerOptics(cur,e.clientX,e.clientY)
          break
        }
        cur=cur.parentElement
      }
      for(const prev of active){
        if(!matched.has(prev)){
          if(!prev.dataset.prismManaged)clearPointerOptics(prev)
          active.delete(prev)
        }
      }
      for(const el of matched)active.add(el)
    }
    const onDown=(e:PointerEvent)=>{
      if(e.button!==0||!e.isPrimary)return
      const origin=e.target instanceof Element?e.target.closest<HTMLElement>(RIPPLE_SURFACE_SELECTOR):null
      if(!origin||origin.dataset.prismManaged)return
      triggerPressRipple(origin,e.clientX,e.clientY,false)
    }
    document.addEventListener('pointermove',onMove,{passive:true})
    document.addEventListener('pointerdown',onDown,{passive:true})
    document.addEventListener('pointerleave',clearAll,{passive:true})
    window.addEventListener('blur',clearAll)
    return ()=>{
      clearAll()
      document.removeEventListener('pointermove',onMove)
      document.removeEventListener('pointerdown',onDown)
      document.removeEventListener('pointerleave',clearAll)
      window.removeEventListener('blur',clearAll)
    }
  },[still])
}
