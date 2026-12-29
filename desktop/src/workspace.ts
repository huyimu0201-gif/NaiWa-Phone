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

export type ThemeId='obsidian'|'clay'|'crystal'|'parchment'
export type Appearance=ThemeId|'system'

export interface ThemeSpec{
  readonly id:ThemeId
  readonly label:string
  readonly english:string
  readonly desc:string
  readonly dark:boolean
  readonly swatches:readonly [string,string,string]
}

export const THEMES:readonly ThemeSpec[]=[
  {id:'obsidian',label:'曜石黑',english:'Obsidian',desc:'深邃暗玻 · 翡翠棱光',dark:true,swatches:['#0c1114','#172125','#7ed4c0']},
  {id:'clay',label:'暖陶砂',english:'Clay',desc:'温润陶影 · 琥珀柔辉',dark:true,swatches:['#161310','#25201b','#f1c17d']},
  {id:'crystal',label:'极光白',english:'Crystal',desc:'清透冰玻 · 钴蓝折光',dark:false,swatches:['#ecf2fc','#ffffff','#2557b0']},
  {id:'parchment',label:'羊皮纸',english:'Parchment',desc:'素笺温雅 · 黛绿微光',dark:false,swatches:['#f2f1e8','#fffefa','#0f6253']},
]

const LEGACY_THEMES:Record<string,ThemeId>={
  graphite:'obsidian',
  light:'crystal',
  warm:'clay',
  alabaster:'parchment',
}

const VALID_THEMES=new Set<ThemeId>(['obsidian','clay','crystal','parchment'])

export const appearance=(choice:string|null):Appearance=>{
  if(!choice)return 'obsidian'
  if(choice==='system')return 'system'
  if(VALID_THEMES.has(choice as ThemeId))return choice as ThemeId
  return LEGACY_THEMES[choice]??'obsidian'
}

export const resolveTheme=(choice:Appearance,systemDark:boolean):ThemeId=>
  choice==='system'?(systemDark?'obsidian':'crystal'):choice

export const darkTheme=(choice:Appearance,systemDark:boolean)=>{
  const resolved=resolveTheme(choice,systemDark)
  return resolved==='obsidian'||resolved==='clay'
}

export const themeSpec=(id:ThemeId):ThemeSpec=>
  THEMES.find(item=>item.id===id)??THEMES[0]

export function useTheme(){
  const [mode,set]=useState<Appearance>(()=>{
    const raw=stored('theme')
    const normalized=appearance(raw)
    if(raw&&raw!==normalized&&Object.hasOwn(LEGACY_THEMES,raw))remember('theme',normalized)
    return normalized
  })
  const [media]=useState(()=>matchMedia('(prefers-color-scheme: dark)'))
  const [systemDark,update]=useState(media.matches)
  const theme=resolveTheme(mode,systemDark)
  const dark=darkTheme(mode,systemDark)
  useLayoutEffect(()=>{
    const root=document.documentElement
    root.dataset.theme=theme
    root.dataset.tone=dark?'dark':'light'
  },[theme,dark])
  useEffect(()=>{
    const sync=(e:StorageEvent)=>{
      if(e.key===ROOT+'theme'||e.key===null){
        set(appearance(e.key===null?stored('theme'):e.newValue))
      }
    }
    const changed=()=>update(media.matches)
    media.addEventListener('change',changed)
    changed()
    window.addEventListener('storage',sync)
    return ()=>{
      media.removeEventListener('change',changed)
      window.removeEventListener('storage',sync)
    }
  },[media])
  function choose(value:Appearance){
    const normalized=appearance(value)
    remember('theme',normalized)
    set(normalized)
  }
  return {
    dark,
    theme,
    mode,
    systemDark,
    choose,
    toggle:()=>choose(dark?'crystal':'obsidian'),
  }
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
