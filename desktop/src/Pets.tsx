// SPDX-License-Identifier: Apache-2.0
import {memo,useEffect,useRef,useState} from 'react'
import type {PointerEvent as ReactPointerEvent} from 'react'
import {agents,display,label,phases} from './api'
import type {Agent,AgentName,Phase} from './api'
import {Action,Icon} from './art'
import {navigate,preference,sheet,showPets,showTutorial,useDesk} from './desk'
import {usePointerPrism} from './optics'
import {useStill} from './transition'

export interface PetProximity{
  near:number
  lift:number
  lean:number
  scale:number
}

export function computePetProximity(
  centers:readonly {x:number;y:number}[],
  pointerX:number,
  pointerY:number,
  radius=136,
):PetProximity[]{
  const span=Math.max(1,radius)
  return centers.map(center=>{
    const dx=pointerX-center.x
    const dy=pointerY-center.y
    const dist=Math.hypot(dx,dy)
    const raw=Math.max(0,1-dist/span)
    const near=raw*raw*(3-2*raw)
    const lift=near?-(near*6):0
    const lean=near?Math.max(-1,Math.min(1,dx/(span*.65)))*7.5*near:0
    const scale=1+near*.14
    return {near,lift,lean,scale}
  })
}

function applyPetProximity(container:HTMLElement,pointerX:number,pointerY:number){
  const nodes=[...container.querySelectorAll<HTMLElement>('.pet-perched')]
  if(!nodes.length)return
  const centers=nodes.map(el=>{
    const r=el.getBoundingClientRect()
    return {x:r.left+r.width/2,y:r.top+r.height/2}
  })
  const weights=computePetProximity(centers,pointerX,pointerY)
  for(let i=0;i<nodes.length;i++){
    const el=nodes[i],w=weights[i]
    el.style.setProperty('--pet-near',w.near.toFixed(3))
    el.style.setProperty('--pet-lift',w.lift.toFixed(2)+'px')
    el.style.setProperty('--pet-lean',w.lean.toFixed(2)+'deg')
    el.style.setProperty('--pet-scale',w.scale.toFixed(3))
  }
}

function clearPetProximity(container:HTMLElement){
  for(const el of container.querySelectorAll<HTMLElement>('.pet-perched')){
    el.style.setProperty('--pet-near','0')
    el.style.setProperty('--pet-lift','0px')
    el.style.setProperty('--pet-lean','0deg')
    el.style.setProperty('--pet-scale','1')
  }
}

const family = {
  codex:  {species:'dragon', name:'小龙', chirp:'代码就位', sprite:'./pet-codex.webp'},
  claude: {species:'clawd',  name:'小钳', chirp:'逻辑清晰', sprite:'./pet-claude.webp'},
  dsh:    {species:'whale',  name:'小鲸', chirp:'稳健巡航', sprite:'./pet-dsh.webp'},
  agy:    {species:'cat',    name:'小猫', chirp:'随时待命', sprite:'./pet-agy.webp'},
  cursor: {species:'fox',    name:'小狐', chirp:'疾速响应', sprite:'./pet-gemini.webp'},
  muse:   {species:'rabbit', name:'小兔', chirp:'灵感在线', sprite:'./pet-agent.webp'},
} as const satisfies Record<Exclude<AgentName,'agent'>,{species:string;name:string;chirp:string;sprite:string}>

type Member = keyof typeof family
export const members = Object.keys(family) as Member[]
const priority: Record<Phase, number> = {approval_pending:0, handoff:1, error:2, denied:3, working:4, done:5}

// A single client can own several leases. Show its most urgent one in Compact.
// Never use this grouping to address, route, or authorize a request.
function featured(tasks: Agent[]) {
  const best = new Map<AgentName, Agent>()
  for (const task of tasks) {
    const current = best.get(task.client)
    if (!current || priority[task.phase] < priority[current.phase]) best.set(task.client, task)
  }
  return [...best.values()].sort((a,b) => priority[a.phase] - priority[b.phase]).slice(0, 6)
}

// Badges stay fixed to the glass while each portrait moves independently.
// The silhouettes distinguish the events even without motion or color.
function Signal({phase}: {phase: Phase}) {
  return <svg className="pet-signal" viewBox="0 0 24 24" fill="none">
    <circle cx="12" cy="12" r="11.1" fill="#0a111b" stroke="#101923" strokeWidth="1.8"/>
    <circle cx="12" cy="12" r="9.7" fill="currentColor" fillOpacity=".16" stroke="currentColor" strokeWidth="1.3"/>
    <g stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      {phase==='working' && <>
        <path d="M6.8 17h10.6" opacity=".55"/>
        <path className="quill" d="m7 14.6.7-3 6.1-6.1a1.8 1.8 0 0 1 2.6 2.6l-6.2 6.1-3.2.4z" fill="currentColor" strokeWidth=".8"/>
      </>}
      {phase==='approval_pending' && <g className="bell">
        <path d="M7 14.7C9.7 12 6.1 8 12 7c5.9 1 2.3 5 5 7.7ZM12 6v1m-.6 10.2h1.2"/>
      </g>}
      {phase==='done' && <path d="m6.7 12.1 3.8 3.8 6.9-7.5" strokeWidth="2.6"/>}
      {phase==='error' && <path d="M12 6.6v6.2m0 4.3v-.2" strokeWidth="2.9"/>}
      {phase==='handoff' && <path d="M9.5 8v8m5-8v8" strokeWidth="3.2"/>}
      {phase==='denied' && <path d="M7 12h10" strokeWidth="2.7"/>}
    </g>
  </svg>
}

function Flourish({member}: {member: Member}) {
  return <svg className="pet-flourish" viewBox="0 0 64 64" fill="currentColor">
    {member==='codex' && <>
      <path d="M5 8Q6 13 10 14Q6 15 5 20Q4 15 0 14Q4 13 5 8Z"/>
      <path fill="#fffaff" d="M12 3Q13 6 16 7Q13 8 12 11Q11 8 8 7Q11 6 12 3Z"/>
    </>}
    {member==='claude' && <path d="M29 10 26 3m7 6 3-7m1 10 5-4" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round"/>}
    {member==='dsh' && <g fill="none" stroke="currentColor" strokeWidth="1.8">
      <circle cx="7" cy="17" r="3.7"/><circle cx="13" cy="8" r="2"/>
    </g>}
    {member==='agy' && <path d="M53 19c2-6 10-2 5 4l-5 4-5-5c-3-5 4-8 5-3Z" transform="translate(6 -13)"/>}
    {member==='cursor' && <path d="M7 4l11 9-6 1-3 5z"/>}
    {member==='muse' && <path d="M54 4l2 6 6 2-6 2-2 6-2-6-6-2 6-2Z"/>}
  </svg>
}

type Portrait = {client: AgentName; phase?: Phase; size?: number}

export const Pet = memo(function Pet({client, phase, size}: Portrait) {
  const member = members.find(key => key === client)
  const species = member ? family[member].species : client
  return <span className={'naiwa '+species+' pose-'+(phase ?? 'idle')} aria-hidden="true"
    data-species={species} style={{width:size, height:size}}>
    {member
      ? <img className="pet-figure" src={family[member].sprite} alt="" draggable={false} width="192" height="192"/>
      : <span className="pet-guest"><Icon name="agent" size={23}/></span>}
    {member && <Flourish member={member}/>}
    {phase==='done' && <svg className="pet-confetti" viewBox="0 0 64 64" fill="currentColor">
      <path d="m8 6 2 6 5 2-5 2-2 6-2-6-5-2 5-2zM52 0l1.7 5.3L59 7l-5.3 1.7L52 14l-1.7-5.3L45 7l5.3-1.7z"/>
    </svg>}
    {phase && <Signal phase={phase}/>}
  </span>
})

// This key is static. It never fabricates a lease, permission, or task.
export function Family() {
  return <div className="pet-family">{members.map(client =>
    <div key={client} title={agents[client]+' · '+family[client].name}>
      <Pet client={client}/><small>{agents[client]}</small>
    </div>)}</div>
}

function InteractivePet({client,agent,showLabel,studio}:{
  client:AgentName;agent?:Agent;showLabel?:boolean;studio?:boolean
}){
  const [hop,setHop]=useState(false)
  const [chirp,setChirp]=useState(false)
  const [hopSeq,setHopSeq]=useState(0)
  const still=useStill()
  const btn=useRef<HTMLButtonElement>(null)
  const timer=useRef<number>()
  useEffect(()=>()=>{clearTimeout(timer.current)},[])
  const member=members.find(key=>key===client)
  const info=member?family[member]:undefined
  const statusText=agent?phases[agent.phase]:'待机'
  const title=agent
    ? [agents[agent.client],agent.device,phases[agent.phase],display(agent.virtual)].join(' · ')
    : agents[client]+(info?' · '+info.name:'')+' · 待机'
  const bubbleText=agent
    ? agents[agent.client]+' · '+phases[agent.phase]+(agent.steps?' · '+agent.steps+' 步':'')
    : (info?info.name+' · '+info.chirp:agents[client])

  function tap(){
    clearTimeout(timer.current)
    // Pure CSS keyframe spring hop triggered via state toggle; zero rAF loop.
    if(!still){
      const el=btn.current
      if(el&&hop){
        el.classList.remove('hopping')
        void el.offsetWidth
        el.classList.add('hopping')
      }
      setHop(true)
      setHopSeq(n=>n+1)
    }
    setChirp(true)
    timer.current=window.setTimeout(()=>{setHop(false);setChirp(false)},1300)
    if(studio&&agent)void navigate('audit',agent.task)
  }

  return <button type="button" ref={btn}
    className={'pet pet-perched '+(agent?agent.phase+' role-'+agent.client:'resting-pet role-'+client)+(hop?' hopping':'')}
    data-client={client}
    data-chirp={chirp?'1':undefined}
    data-hops={hopSeq||undefined}
    title={title}
    aria-label={title}
    onClick={tap}>
    <span className="pet-bubble frost" aria-hidden="true"><i className="pet-bubble-dot"/>{bubbleText}</span>
    <Pet client={client} phase={agent?.phase}/>
    {showLabel&&<span className="pet-label"><b>{agents[client]}</b><small>{statusText}</small></span>}
  </button>
}

// Perched along the top edge of Studio's main control dock (WorkspaceFooter).
export function StudioPetPerch(){
  const d=useDesk()
  const still=useStill()
  if(!d.visible||d.host.child||d.hidden)return null
  const activeByClient=new Map<AgentName,Agent>()
  for(const task of featured(d.snapshot.agents.filter(a=>a.phase!=='done'))){
    activeByClient.set(task.client,task)
  }
  const hasActive=activeByClient.size>0
  const onMove=(e:ReactPointerEvent<HTMLDivElement>)=>{
    if(!still)applyPetProximity(e.currentTarget,e.clientX,e.clientY)
  }
  const onLeave=(e:ReactPointerEvent<HTMLDivElement>)=>{
    clearPetProximity(e.currentTarget)
  }
  return <div className={'studio-pet-perch'+(hasActive?' has-active':'')} data-testid="studio-pet-perch"
    role="group" aria-label="AI 助手栖息栏" onPointerMove={onMove} onPointerLeave={onLeave}>
    {members.map(client=><InteractivePet key={client} client={client} agent={activeByClient.get(client)} studio/>)}
  </div>
}

export function Dock() {
  const d = useDesk()
  const still = useStill()
  const dockPrism = usePointerPrism<HTMLDivElement>()
  const rows = featured(d.snapshot.agents.filter(a=>a.phase!=='done'))
  const pets=showPets(d)
  const name=d.devices.find(row=>row.device===d.target?.device)
  // Idle demo shortcuts are revealed only in the reserved area below the screen.
  if(!d.visible||!pets&&(d.host.studio||!d.host.demo))return null
  const child=d.host.child
  const application=d.surface?.demo_view?.package??child?.package
  const alias=d.host.demo&&application==='org.example.calculator'?'计算器':application
  const identity=(d.host.demo?'离线演示':'真机')+' · '+(child?'独立屏 · '+alias:name?label(name):d.target?.device||'未连接')
  if(child)return <div className="pet-dock collapsed child-caption prism-surface" role="status" title={identity} aria-label={identity} {...dockPrism}>
    <Icon name="layers" size={16}/>
  </div>
  const onRowMove=(e:ReactPointerEvent<HTMLDivElement>)=>{
    if(!still)applyPetProximity(e.currentTarget,e.clientX,e.clientY)
  }
  const onRowLeave=(e:ReactPointerEvent<HTMLDivElement>)=>{
    clearPetProximity(e.currentTarget)
  }
  return <div className={'pet-dock prism-surface'+(!pets?' collapsed':'')+(rows.length?' active-dock':'')} data-testid="operator-dock" {...dockPrism}>
    {!pets ? <>
      <button className="quick-label icon-btn" title={identity+' · 演示控制'} aria-label="演示控制" onClick={()=>sheet('activity')}><Icon name="play" size={15}/></button>
      <Action name="help" hint="新手教程" size={17} onClick={()=>showTutorial()}/>
      <Action name="agent" hint="显示奶蛙 · Alt + M" size={16} onClick={()=>preference('hidden')}/>
    </> : <>
      {rows.length ? <div className="pet-row" data-count={rows.length} onPointerMove={onRowMove} onPointerLeave={onRowLeave}>{rows.map(a =>
        <InteractivePet key={a.task} client={a.client} agent={a} showLabel studio={d.host.studio}/>
      )}</div> : <div className="pet-row resting" data-count={members.length} onPointerMove={onRowMove} onPointerLeave={onRowLeave}>
        {members.map(client => <InteractivePet key={client} client={client} studio={d.host.studio}/>)}
        <span className="pet-label"><b>奶蛙</b><small>{d.surface?.human?'已接管':'待机中'}</small></span>
      </div>}
      <Action name="minus" hint="隐藏奶蛙" size={15} onClick={()=>preference('hidden')}/>
    </>}
    {!d.host.studio && <button className="studio-link" title="展开 NaiWa Studio · Alt + S" aria-label="展开 Studio" onClick={()=>navigate('overview')}>
      <Icon name="studio" size={16}/></button>}
  </div>
}
