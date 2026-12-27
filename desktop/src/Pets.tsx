// SPDX-License-Identifier: Apache-2.0
import {memo, useId} from 'react'
import {agents, display, label, phases} from './api'
import type {Agent, AgentName, Phase} from './api'
import {Action, Icon} from './art'
import {navigate, preference, sheet, showPets, showTutorial, useDesk} from './desk'

const family = {
  codex:  {species:'dragon', name:'小龙'},
  claude: {species:'clawd',  name:'小钳'},
  dsh:    {species:'whale',  name:'小鲸'},
  agy:    {species:'cat',    name:'小猫'},
  cursor: {species:'fox',    name:'小狐'},
  muse:   {species:'rabbit', name:'小兔'},
} as const satisfies Record<Exclude<AgentName,'agent'>,{species:string;name:string}>

type Member = keyof typeof family
const members = Object.keys(family) as Member[]
const resting:Member[]=['codex','claude','dsh','agy']
const priority: Record<Phase, number> = {approval_pending:0, handoff:1, error:2, denied:3, working:4, done:5}

// A single client can own several leases. Show its most urgent one in Compact.
// Never use this grouping to address, route, or authorize a request.
function featured(tasks: Agent[]) {
  const best = new Map<AgentName, Agent>()
  for (const task of tasks) {
    const current = best.get(task.client)
    if (!current || priority[task.phase] < priority[current.phase]) best.set(task.client, task)
  }
  return [...best.values()].sort((a,b) => priority[a.phase] - priority[b.phase]).slice(0, 4)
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

function VectorPet({fox}:{fox:boolean}){
  const id=useId()
  const hood='url(#hood'+id+')',face='url(#face'+id+')'
  return <svg className="pet-portrait" viewBox="0 0 64 64" strokeLinejoin="round">
    <defs>
      <radialGradient id={'hood'+id} cx=".4" cy=".24" r=".7">
        <stop stopColor={fox?'#d4fdff':'#ffe0fc'}/><stop offset=".6" stopColor={fox?'#63ccff':'#d3a0ff'}/>
        <stop offset="1" stopColor={fox?'#256bcd':'#7242bc'}/>
      </radialGradient>
      <radialGradient id={'face'+id} cx=".45" cy=".3" r=".7">
        <stop stopColor="#fff997"/><stop offset=".65" stopColor="#ffdf48"/><stop offset="1" stopColor="#ee9429"/>
      </radialGradient>
    </defs>
    <ellipse cx="32" cy="48" rx="20" ry="15" fill={hood}/>
    <ellipse cx="32" cy="51" rx="15" ry="11" fill="#fff2c9"/>
    <g stroke={fox?'#acebff':'#eccaff'} strokeWidth="1.2" fill={hood}>
      {fox?<path d="M8 24Q3 13 6 3Q16 5 23 14Q32 11 41 14Q48 5 58 3Q61 13 56 24L62 35 55 36Q49 46 32 46Q15 46 9 36L2 35Z"/>:
        <path d="M17 19C5-3 26-8 28 16H36C38-8 59-3 47 19C67 31 54 47 32 47S-3 31 17 19Z"/>}
    </g>
    <path fill="#ffb5cd" d={fox?'M9 8l10 9-8 5zm46 0-10 9 8 5Z':'M19 17Q12 0 21 6L25 16Zm26 0Q52 0 43 6L39 16Z'}/>
    <path fill={face} d="M10 33Q11 12 26 20Q32 22 38 20Q53 12 54 33C54 49 10 49 10 33Z"/>
    {[0,1].map(side=><g key={side} transform={side?'translate(64) scale(-1 1)':undefined}>
      <circle cx="20" cy="29" r="6" stroke="#94b817" strokeWidth="2" fill="#26132a"/>
      <circle cx={side?22:18} cy="27" r="1.7" fill="white"/>
      <ellipse cx="16" cy="36" rx="4" ry="2" fill="#ff9178"/>
      <ellipse cx="14" cy="47" rx="6" ry="5" fill={face}/>
      <ellipse cx="20" cy="57" rx="7" ry="5" fill={face}/>
    </g>)}
    <path d="M26 35q6 6 12 0" fill="none" stroke="#723124" strokeWidth="1.7" strokeLinecap="round"/>
  </svg>
}

type Portrait = {client: AgentName; phase?: Phase; size?: number}
function Silhouette({member}:{member:Member}){
  if(member==='codex')return <svg className="silhouette" viewBox="0 0 64 64" fill="#ad80e5" stroke="#f5ecff" strokeWidth="1.5" strokeLinejoin="round">
    <path d="M20 22C12 12 6 12-4 14c7 3 6 7 2 12 6-1 8 2 7 8 5-2 7 1 8 6l8-9Z"/>
    <path d="M44 22c8-10 14-10 24-8-7 3-6 7-2 12-6-1-8 2-7 8-5-2-7 1-8 6l-8-9Z"/>
    <path d="M-1 15Q10 17 15 33M65 15Q54 17 49 33" fill="none"/>
    <path d="M19 15Q16 9 21-2q1 7 7 12m17 5q3-6-2-17-1 7-7 12" fill="#dac2ff"/>
  </svg>
  if(member==='dsh')return <svg className="silhouette" viewBox="0 0 64 64" fill="#37cafa" stroke="#91e2ff" strokeWidth="1.4">
    <path d="M45 27Q57 20 57 10C49 13 43 7 43 0q11 0 15 7 4-8 13-8 0 9-10 12c1 10-3 16-11 22Z"/>
    <path d="M54 18Q50 21 48 26" fill="none" stroke="#1389d9" strokeWidth="3"/>
  </svg>
  return null
}
export const Pet = memo(function Pet({client, phase, size}: Portrait) {
  const member = members.find(key => key === client)
  const species = member ? family[member].species : client
  return <span className={'naiwa '+species+' pose-'+(phase ?? 'idle')} aria-hidden="true"
    data-species={species} style={{width:size, height:size}}>
    {member
      ? <>
          <Silhouette member={member}/>
          {member==='cursor'||member==='muse'?<VectorPet fox={member==='cursor'}/>:
            <img className="pet-figure" src={'./'+species+'.png'} alt="" draggable={false} width="256" height="256"/>}
          {member==='codex' && <img className="dragon-pearl" src="./dragon-pearl.svg" alt="" draggable={false}/>}
        </>
      : <span className="pet-guest"><Icon name="agent" size={23}/></span>}
    {phase==='working' && member && <Flourish member={member}/>}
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

export function Dock() {
  const d = useDesk()
  const rows = featured(d.snapshot.agents.filter(a=>a.phase!=='done'))
  const pets=showPets(d)
  const name=d.devices.find(row=>row.device===d.target?.device)
  // Idle demo shortcuts are revealed only in the reserved area below the screen.
  if(!d.visible||!pets&&(d.host.studio||!d.host.demo))return null
  const child=d.host.child
  const application=d.surface?.demo_view?.package??child?.package
  const alias=d.host.demo&&application==='org.example.calculator'?'计算器':application
  const identity=(d.host.demo?'离线演示':'真机')+' · '+(child?'独立屏 · '+alias:name?label(name):d.target?.device||'未连接')
  if(child)return <div className="pet-dock collapsed child-caption" role="status" title={identity} aria-label={identity}>
    <Icon name="layers" size={16}/>
  </div>
  return <div className={'pet-dock'+(!pets?' collapsed':'')} data-testid="operator-dock">
    {!pets ? <>
      <button className="quick-label icon-btn" title={identity+' · 演示控制'} aria-label="演示控制" onClick={()=>sheet('activity')}><Icon name="play" size={15}/></button>
      <Action name="help" hint="新手教程" size={17} onClick={()=>showTutorial()}/>
      <Action name="agent" hint="显示奶蛙 · Alt + M" size={16} onClick={()=>preference('hidden')}/>
    </> : <>
      {rows.length ? <div className="pet-row" data-count={rows.length}>{rows.map(a => {
        const title = [agents[a.client], a.device, phases[a.phase], display(a.virtual)].join(' · ')
        return <div key={a.task} className={'pet '+a.phase+' role-'+a.client} role="img" title={title} aria-label={title}>
          <Pet client={a.client} phase={a.phase}/>
          <span className="pet-label"><b>{agents[a.client]}</b><small>{phases[a.phase]}</small></span>
        </div>
      })}</div> : <div className="pet-row resting">
        {resting.map(client => <div className="pet" key={client} role="img" aria-label={agents[client]+' · 待机'}
          title={agents[client]+' · '+family[client].name+' · 待机'}><Pet client={client}/></div>)}
        <span className="pet-label"><b>奶蛙</b><small>{d.surface?.human?'已接管':'待机中'}</small></span>
      </div>}
      <Action name="minus" hint="隐藏奶蛙" size={15} onClick={()=>preference('hidden')}/>
    </>}
    {!d.host.studio && <button className="studio-link" title="展开 NaiWa Studio · Alt + S" aria-label="展开 Studio" onClick={()=>navigate('overview')}>
      <Icon name="studio" size={16}/></button>}
  </div>
}
