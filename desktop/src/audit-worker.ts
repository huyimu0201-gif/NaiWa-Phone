// SPDX-License-Identifier: Apache-2.0
// Separate entry point, no desktop IPC. Only the eight public, localized audit
// fields cross into this worker. The video canvas is never read or cloned.
import {applyPalette,GIFEncoder} from 'gifenc'
import {describeStep,replayFrames} from './report'
import type {Step} from './report'

const width=720,height=400
const paper='#151719',ink='#f4f5f6',muted='#abb1ba',mint='#97ddc6',gold='#f5ce8d',rule='#383d43'
// Flat colors and fixed antialiasing ramps. No dithering or per-frame palette
// changes, so a static heading remains identical throughout the animation.
const palette=[ink,muted,mint,gold,rule].flatMap(hex=>Array.from({length:16},(_,i)=>
  [1,3,5].map(start=>{
    const channel=(color:string)=>parseInt(color.slice(start,start+2),16)
    return Math.round(channel(paper)+(channel(hex)-channel(paper))*i/15)
  })))
function encode(steps:Step[]){
  if(!steps.length||steps.length>1024)throw Error('gif_failed')
  const ctx=new OffscreenCanvas(width,height).getContext('2d',{alpha:false,willReadFrequently:true})
  if(!ctx)throw Error('gif_failed')
  const gif=GIFEncoder(),frames=replayFrames(steps)
  const text=(s:string,x:number,y:number,size:number,color=ink,weight=400,right=false)=>{
    ctx.fillStyle=color
    ctx.font=weight+' '+size+'px "Segoe UI","Microsoft YaHei UI",sans-serif'
    ctx.textAlign=right?'right':'left'
    ctx.fillText(s,x,y)
  }
  frames.forEach((s,i)=>{
    const {result,detail,caution}=describeStep(s)
    const accent=caution?gold:mint
    ctx.fillStyle=paper;ctx.fillRect(0,0,width,height)
    text('NaiWa',32,48,24,ink,650)
    text('操作复盘',128,47,17,muted)
    text(s.utc+' UTC',688,47,16,muted,400,true)
    ctx.fillStyle=rule;ctx.fillRect(32,72,656,1)
    text('第 '+s.number+' 步',32,124,18,muted)
    text(s.action,32,188,44,ink,600)
    text(result,688,187,34,accent,600,true)
    text(s.tool+'   ·   '+s.ms+' ms',32,232,19,muted)
    if(detail)text(detail,688,232,19,muted,400,true)
    ctx.fillStyle=rule;ctx.fillRect(32,304,656,5)
    ctx.fillStyle=accent;ctx.fillRect(32,304,Math.round(656*Number(s.number)/Number(steps.at(-1)?.number)),5)
    text('本地审计   /   仅含动作摘要',32,360,17,muted)
    text((frames.length===Number(steps.at(-1)?.number)?'':'抽帧   ·   ')+steps.at(-1)?.number+' 步',688,360,17,muted,400,true)
    const pixels=applyPalette(ctx.getImageData(0,0,width,height).data,palette)
    const delay=i===frames.length-1?2000:(caution||s.decision!=='—')?1600:980
    gif.writeFrame(pixels,width,height,{palette:i===0?palette:undefined,delay,repeat:0})
  })
  gif.finish()
  const bytes=gif.bytesView()
  if(bytes.length>8*1024*1024)throw Error('gif_failed')
  let encoded=''
  for(let i=0;i<bytes.length;i+=24576)
    encoded+=btoa(String.fromCharCode(...bytes.subarray(i,i+24576)))
  return encoded
}
self.onmessage=({data}:MessageEvent<Step[]>)=>{
  try{self.postMessage({data:encode(data)})}
  catch{self.postMessage({error:'gif_failed'})}
}
