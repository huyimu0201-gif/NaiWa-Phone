// SPDX-License-Identifier: Apache-2.0
import {useState} from 'react'
import {useStill} from './transition'

export interface RollSnapshot{
  text:string
  dir:'up'|'down'|null
  changed:readonly boolean[]
  seq:number
  previous?:string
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

export function useRollingNumber(value:number|undefined,decimals=0,minDelta=1):RollSnapshot{
  const still=useStill()
  const text=value!==undefined&&Number.isFinite(value)?formatNumber(value,decimals):''
  const [last,update]=useState<RollSnapshot>({text,dir:null,changed:[],seq:0})
  if(last.text===text&&(!still||!last.dir))return last

  const delta=Number(text)-Number(last.text)
  const roll=!still&&!!text&&!!last.text&&Math.abs(delta)>=minDelta
  const next:RollSnapshot={
    text,dir:roll?(delta>0?'up':'down'):null,seq:last.seq+1,
    changed:roll?diffDigits(last.text,text):[],previous:roll?last.text:undefined,
  }
  update(next)
  return next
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
  const previous=snapshot.previous?.padStart(snapshot.text.length).slice(-snapshot.text.length)
  return <span className={cls} aria-label={snapshot.text+suffix}>
    {[...snapshot.text].map((ch,i)=>snapshot.changed[i]
      ? <span key={i+'-'+snapshot.seq} className="num-roll-digit" data-roll={snapshot.dir} data-old={previous?.[i]} aria-hidden="true">{ch}</span>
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
