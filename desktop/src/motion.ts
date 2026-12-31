// SPDX-License-Identifier: Apache-2.0
// One live canvas throughout the resize. Only transform the existing shell.
type Anchor = {x:number;y:number;w:number}
let anchor:Anchor|undefined
function origin(el:HTMLElement):Anchor{
  const r=el.getBoundingClientRect()
  return {x:window.screenX+r.left+r.width/2,y:window.screenY+r.top+r.height/2,w:r.width}
}
export function beforeResize(){
  const el=document.querySelector<HTMLElement>('.handset')
  anchor=el&&el.clientWidth?origin(el):undefined
}
// Neutral paint on both sides of the native resize. The WebView itself stays transparent
// again after the first complete Studio frame. No screenshot of a private device is taken.
const cycle = () => new Promise<void>(resolve => {
  if (document.hidden || typeof requestAnimationFrame !== 'function')return resolve()
  const timeout=setTimeout(resolve,150)
  requestAnimationFrame(()=>requestAnimationFrame(()=>{clearTimeout(timeout);resolve()}))
})
let pass=0
export async function prepareResize(){
  pass++
  document.documentElement.dataset.resize='studio'
  await cycle()
}
export async function finishResize(){
  const id=pass
  await cycle()
  if(id===pass&&document.documentElement)delete document.documentElement.dataset.resize
}

// Slight rebound for geometry, critical damping for light and opacity.
export const spring={type:'spring',stiffness:1440,damping:63,mass:1,restDelta:.003} as const
export const effectSpring={type:'spring',stiffness:2500,damping:100,mass:1,restDelta:.003,velocity:0} as const
export const exitTransition={type:'tween',duration:.12,ease:[.23,1,.32,1]} as const
export const transitionFor=(still:boolean)=>still?{duration:0}:
  {default:spring,layout:spring,opacity:effectSpring,backgroundColor:effectSpring,color:effectSpring}
export const surfaceAtRest='translate3d(0px, 0px, 0px) scale(1)'

export function handsetStart(el:HTMLElement,reduce:boolean){
  const first=anchor
  anchor=undefined
  if(!first||!el.clientWidth||reduce)return
  const end=origin(el)
  const clamp=(x:number,max:number)=>Math.max(-max,Math.min(max,x))
  // The window moves between work areas. Limit travel to the actual phone stage.
  const studio=!!el.closest('.studio')
  const x=clamp(first.x-end.x,studio?Math.min(116,window.innerWidth*.09):12)
  const y=clamp(first.y-end.y,studio?Math.min(48,window.innerHeight*.065):4)
  const scale=1+clamp(first.w/end.w-1,studio ? .12 : .04)
  return 'translate3d('+x+'px, '+y+'px, 0px) scale('+scale+')'
}
