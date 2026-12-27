// SPDX-License-Identifier: Apache-2.0
import {createContext,useContext,useEffect,useLayoutEffect,useState} from 'react'
import type {CSSProperties} from 'react'

const ROOT='naiwa.ui.'
function stored(key:string){
  try{return localStorage.getItem(ROOT+key)}catch{return null}
}
function remember(key:string,value:string){
  try{localStorage.setItem(ROOT+key,value)}catch{ /* Session only. */ }
}

export type Appearance='light'|'graphite'|'system'
export const appearance=(choice:string|null):Appearance=>
  choice==='light'||choice==='system'?choice:'graphite'
export const darkTheme=(choice:Appearance,systemDark:boolean)=>
  choice==='system'?systemDark:choice==='graphite'

export function useTheme(){
  const [mode,set]=useState(()=>appearance(stored('theme')))
  const [media]=useState(()=>matchMedia('(prefers-color-scheme: dark)'))
  const [systemDark,update]=useState(media.matches)
  const dark=darkTheme(mode,systemDark)
  useLayoutEffect(()=>{
    document.documentElement.dataset.theme=dark?'graphite':'light'
  },[dark])
  useEffect(()=>{
    const sync=(e:StorageEvent)=>{if(e.key===ROOT+'theme'||e.key===null)set(appearance(e.newValue))}
    const changed=()=>update(media.matches)
    media.addEventListener('change',changed)
    changed()
    window.addEventListener('storage',sync)
    return ()=>{
      media.removeEventListener('change',changed)
      window.removeEventListener('storage',sync)
    }
  },[media])
  function choose(value:Appearance){remember('theme',value);set(value)}
  return {dark,mode,choose,toggle:()=>choose(dark?'light':'graphite')}
}
export type Theme=ReturnType<typeof useTheme>
export const ThemeContext=createContext<Theme|null>(null)
export const useAppearance=()=>useContext(ThemeContext)!

export function columns(viewport:number,folded:boolean,preferred:number){
  const width=viewport-16 // two transparent 8px margins
  const rail=folded||width<240+560+300
  const overlay=width<56+560+300
  const side=overlay?0:rail?56:240
  const limit=Math.max(300,Math.min(400,width-side-560))
  const inspector=Math.min(limit,Math.max(300,Math.round(Number.isFinite(preferred)?preferred:360)))
  return {rail,overlay,side,inspector,limit}
}
export function useLayout(){
  const [folded,fold]=useState(()=>stored('folded')==='1')
  const [preferred,size]=useState(()=>Number(stored('inspector'))||360)
  const [viewport,resize]=useState(innerWidth)
  const [peek,show]=useState(false)
  useEffect(()=>{
    const update=()=>{resize(innerWidth);show(false)}
    window.addEventListener('resize',update)
    return ()=>window.removeEventListener('resize',update)
  },[])
  const layout=columns(viewport,folded,preferred)
  return {...layout,peek,show,
    toggle:()=>{
      if(layout.overlay||viewport<1116){show(!peek);return}
      fold(!folded)
      remember('folded',folded?'0':'1')
    },
    save:(px:number)=>{
      const next=columns(viewport,folded,px).inspector
      size(next);remember('inspector',String(next))
    },
  }
}
export type Layout=ReturnType<typeof useLayout>
export const layoutStyle=(d:Layout)=>({
  '--side':d.side+'px','--inspector':d.inspector+'px',
} as CSSProperties)
