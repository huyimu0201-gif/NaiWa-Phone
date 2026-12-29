// SPDX-License-Identifier: Apache-2.0
import {useEffect,useRef,useState} from 'react'
import {useStill} from './transition'

export interface RollSnapshot{
  text:string
  dir:'up'|'down'|null
  changed:readonly boolean[]
  seq:number
}

function formatNumber(value:number,decimals:number){
  return decimals>0?value.toFixed(decimals):String(Math.round(value))
}

export function diffDigits(prev:string,next:string):boolean[]{
  const out:boolean[]=new Array(next.length).fill(false)
  const offset=next.length-prev.length
  for(let i=0;i<next.length;i++){
    const ch=next[i]
    if(ch<'0'||ch>'9')continue
    const prevIdx=i-offset
    if(prevIdx<0||prev[prevIdx]!==ch)out[i]=true
  }
  return out
}

// Unconditional hook for smooth Light-DOM numeric digit rolling.
// Zero external runtime, freezePrototype-safe, tabular-nums, 0 idle animations.
export function useRollingNumber(value:number|undefined,decimals=0,minDelta=1):RollSnapshot{
  const still=useStill()
  const text=value!==undefined&&Number.isFinite(value)?formatNumber(value,decimals):''
  const prevRef=useRef<{value:number|undefined;text:string}>({value,text})
  const seqRef=useRef(0)
  const [roll,setRoll]=useState<{dir:'up'|'down';changed:boolean[];seq:number}|null>(null)

  useEffect(()=>{
    const prev=prevRef.current
    prevRef.current={value,text}
    if(still||!text||!prev.text||prev.text===text||value===undefined||prev.value===undefined){
      setRoll(null)
      return
    }
    if(Math.abs(value-prev.value)<minDelta){
      setRoll(null)
      return
    }
    const dir:'up'|'down'=value>=prev.value?'up':'down'
    const changed=diffDigits(prev.text,text)
    if(!changed.some(Boolean)){
      setRoll(null)
      return
    }
    seqRef.current+=1
    setRoll({dir,changed,seq:seqRef.current})
    const timer=window.setTimeout(()=>setRoll(null),240)
    return ()=>window.clearTimeout(timer)
  },[value,text,still,minDelta])

  return {
    text,
    dir:still||!roll?null:roll.dir,
    changed:still||!roll?[]:roll.changed,
    seq:roll?.seq??0,
  }
}

export function RollingText({snapshot,suffix='',className=''}:{
  snapshot:RollSnapshot
  suffix?:string
  className?:string
}){
  const cls='num-roll'+(className?' '+className:'')
  if(!snapshot.dir){
    return <span className={cls}>{snapshot.text}{suffix}</span>
  }
  return <span className={cls} aria-label={snapshot.text+suffix}>
    {[...snapshot.text].map((ch,i)=>snapshot.changed[i]
      ? <span key={i+'-'+snapshot.seq} className="num-roll-digit" data-roll={snapshot.dir} aria-hidden="true">{ch}</span>
      : <span key={i} className="num-roll-digit" aria-hidden="true">{ch}</span>)}
    {suffix&&<span className="num-roll-suffix" aria-hidden="true">{suffix}</span>}
  </span>
}

export function RollingNumber({value,suffix='',decimals=0,minDelta=1,className=''}:{
  value:number
  suffix?:string
  decimals?:number
  minDelta?:number
  className?:string
}){
  const snapshot=useRollingNumber(value,decimals,minDelta)
  return <RollingText snapshot={snapshot} suffix={suffix} className={className}/>
}
