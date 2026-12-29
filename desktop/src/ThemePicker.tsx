// SPDX-License-Identifier: Apache-2.0
import {useEffect,useRef,useState} from 'react'
import * as m from 'motion/react-m'
import {Icon} from './art'
import {transitionFor} from './motion'
import {usePointerPrism} from './optics'
import {useStill} from './transition'
import {THEMES,themeSpec} from './workspace'
import type {Theme} from './workspace'

export function ThemeGrid({theme,compact=false,onPicked}:{theme:Theme;compact?:boolean;onPicked?:()=>void}){
  const isSystem=theme.mode==='system'
  const systemTarget=theme.systemDark?'曜石黑':'极光白'
  const cardPrism=usePointerPrism<HTMLButtonElement>({ripple:true})
  // Roving tabindex: one Tab stop on the checked card (or the effective/first card when following the system).
  const checkedIdx=THEMES.findIndex(s=>s.id===theme.mode)
  const effectiveIdx=THEMES.findIndex(s=>s.id===theme.theme)
  const tabIdx=checkedIdx>=0?checkedIdx:effectiveIdx>=0?effectiveIdx:0
  function onRadioKey(e:React.KeyboardEvent<HTMLButtonElement>,i:number){
    const n=THEMES.length
    let next:number
    switch(e.key){
      case 'ArrowRight':case 'ArrowDown':next=(i+1)%n;break
      case 'ArrowLeft':case 'ArrowUp':next=(i-1+n)%n;break
      case 'Home':next=0;break
      case 'End':next=n-1;break
      default:return
    }
    e.preventDefault()
    e.stopPropagation()
    const id=THEMES[next].id
    theme.choose(id)
    e.currentTarget.parentElement?.querySelector<HTMLButtonElement>('[data-theme-choice="'+id+'"]')?.focus()
  }
  return <div className={'theme-picker-body'+(compact?' is-compact':'')} data-testid="theme-grid">
    <div className="theme-picker-head row between">
      <span>外观主题</span>
      <button type="button" className={'theme-system-pill'+(isSystem?' active':'')}
        aria-pressed={isSystem}
        title={'跟随操作系统明暗（当前将切换为'+systemTarget+'）'}
        onClick={()=>{theme.choose('system');onPicked?.()}}>
        <Icon name="monitor" size={13}/>
        <span>跟随系统</span>
      </button>
    </div>
    <div className="theme-cards" role="radiogroup" aria-label="NaiWa 主题家族">
      {THEMES.map((spec,i)=>{
        const selected=theme.mode===spec.id
        const active=theme.theme===spec.id
        return <button type="button" key={spec.id} role="radio"
          className={'theme-card prism-surface prism-ripple'+(selected?' selected':'')+(active&&isSystem?' system-match':'')}
          aria-checked={selected}
          tabIndex={i===tabIdx?0:-1}
          data-theme-choice={spec.id}
          {...cardPrism}
          onKeyDown={e=>onRadioKey(e,i)}
          onClick={()=>{theme.choose(spec.id);onPicked?.()}}>
          <span className="theme-preview" style={{background:spec.swatches[0]}} aria-hidden="true">
            <span className="theme-preview-bar" style={{background:spec.swatches[1]}}/>
            <span className="theme-preview-body">
              <span className="theme-preview-phone" style={{background:spec.swatches[1],borderColor:spec.swatches[2]}}/>
              <span className="theme-preview-pill" style={{background:spec.swatches[2]}}/>
            </span>
          </span>
          <span className="theme-card-meta">
            <span className="row between">
              <b>{spec.label}</b>
              {(selected||(active&&isSystem))&&<Icon name="check" size={13}/>}
            </span>
            <small>{compact?spec.english:spec.desc}</small>
          </span>
        </button>
      })}
    </div>
    {isSystem&&<small className="theme-system-note">已跟随系统 · 当前为{systemTarget}</small>}
  </div>
}

export function ThemePopoverButton({theme}:{theme:Theme}){
  const [open,setOpen]=useState(false)
  const still=useStill()
  const host=useRef<HTMLDivElement>(null)
  const popoverPrism=usePointerPrism<HTMLDivElement>()
  const current=themeSpec(theme.theme)
  useEffect(()=>{
    if(!open)return
    const onPointer=(e:PointerEvent)=>{
      if(!host.current?.contains(e.target as Node))setOpen(false)
    }
    const onKey=(e:KeyboardEvent)=>{
      if(e.key==='Escape')setOpen(false)
    }
    const onBlur=()=>setOpen(false)
    window.addEventListener('pointerdown',onPointer,true)
    window.addEventListener('keydown',onKey)
    window.addEventListener('blur',onBlur)
    return ()=>{
      window.removeEventListener('pointerdown',onPointer,true)
      window.removeEventListener('keydown',onKey)
      window.removeEventListener('blur',onBlur)
    }
  },[open])
  return <div className="theme-popover-host" ref={host} onPointerDown={e=>e.stopPropagation()}>
    <button type="button" className="icon-btn theme-trigger" data-testid="theme-trigger"
      aria-haspopup="dialog" aria-expanded={open}
      aria-label={'切换主题 · 当前 '+current.label}
      title={'主题外观 · '+current.label+(theme.mode==='system'?'（跟随系统）':'')}
      onClick={()=>setOpen(v=>!v)}>
      <span className="theme-swatch-ring" aria-hidden="true">
        <i style={{background:current.swatches[0]}}/>
        <i style={{background:current.swatches[2]}}/>
      </span>
    </button>
    {open&&<m.div className="theme-popover frost prism-surface" role="dialog" aria-label="选择主题外观"
      data-testid="theme-popover"
      initial={still?false:{opacity:0,transform:'translateY(-6px) scale(.97)'}}
      animate={{opacity:1,transform:'translateY(0px) scale(1)'}}
      transition={transitionFor(still)}
      {...popoverPrism}>
      <ThemeGrid theme={theme}/>
    </m.div>}
  </div>
}
