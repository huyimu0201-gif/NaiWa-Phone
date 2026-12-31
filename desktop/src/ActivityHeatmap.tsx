// SPDX-License-Identifier: Apache-2.0
import {useMemo,useState} from 'react'
import * as m from 'motion/react-m'
import {agents} from './api'
import type {AgentName,Task} from './api'
import {Icon} from './art'
import {navigate} from './desk'
import {transitionFor} from './motion'
import {usePointerPrism} from './optics'
import {Pet} from './Pets'
import {RollingNumber} from './NumberRoll'
import {useStill} from './transition'

export interface DayBucket{
  key:string
  short:string
  tasks:number
  steps:number
  done:number
  level:0|1|2|3|4
  clients:AgentName[]
}

export interface ActivitySummary{
  days:DayBucket[]
  totalTasks:number
  totalSteps:number
  activeDays:number
  streakDays:number
  completionRate:number|null
  /** Count of tasks that reached `done` in the visible session window. */
  doneTasks:number
  /** Count of tasks that ended in `error` or `denied`. */
  stoppedTasks:number
  topClients:{client:AgentName;tasks:number}[]
}

function localDateKey(date:Date){
  const y=date.getFullYear()
  const m=String(date.getMonth()+1).padStart(2,'0')
  const d=String(date.getDate()).padStart(2,'0')
  return y+'-'+m+'-'+d
}

export function buildActivitySummary(tasks:readonly Task[],now:Date=new Date()):ActivitySummary{
  const anchor=new Date(now.getFullYear(),now.getMonth(),now.getDate())
  const days:DayBucket[]=[]
  const byKey=new Map<string,DayBucket>()
  const clientSets=new Map<string,Set<AgentName>>()

  for(let offset=29;offset>=0;offset--){
    const dt=new Date(anchor)
    dt.setDate(anchor.getDate()-offset)
    const key=localDateKey(dt)
    const bucket:DayBucket={
      key,
      short:(dt.getMonth()+1)+'/'+dt.getDate(),
      tasks:0,
      steps:0,
      done:0,
      level:0,
      clients:[],
    }
    days.push(bucket)
    byKey.set(key,bucket)
    clientSets.set(key,new Set())
  }

  let totalTasks=0,totalSteps=0,doneCount=0,terminalCount=0
  const clientTotals=new Map<AgentName,number>()

  for(const task of tasks){
    const parsed=new Date(task.time)
    if(Number.isNaN(parsed.getTime()))continue
    const key=localDateKey(parsed)
    const bucket=byKey.get(key)
    if(!bucket)continue
    const steps=Math.max(0,Math.round(Number(task.steps)||0))
    bucket.tasks+=1
    bucket.steps+=steps
    totalTasks+=1
    totalSteps+=steps
    if(task.phase==='done'){
      bucket.done+=1
      doneCount+=1
      terminalCount+=1
    }else if(task.phase==='error'||task.phase==='denied'){
      terminalCount+=1
    }
    const client:AgentName=task.client||'agent'
    clientSets.get(key)!.add(client)
    clientTotals.set(client,(clientTotals.get(client)||0)+1)
  }

  let maxWeight=0
  for(const bucket of days){
    const weight=bucket.tasks*3+bucket.steps
    if(weight>maxWeight)maxWeight=weight
    bucket.clients=[...(clientSets.get(bucket.key)??[])]
  }

  let activeDays=0
  for(const bucket of days){
    if(bucket.tasks===0){
      bucket.level=0
      continue
    }
    activeDays+=1
    const ratio=(bucket.tasks*3+bucket.steps)/Math.max(1,maxWeight)
    bucket.level=ratio>=.76?4:ratio>=.46?3:ratio>=.20?2:1
  }

  let streakDays=0
  const startIndex=days[days.length-1].tasks>0?days.length-1:days.length-2
  for(let i=startIndex;i>=0;i--){
    if(days[i].tasks>0)streakDays+=1
    else break
  }

  const topClients=[...clientTotals.entries()]
    .sort((a,b)=>b[1]-a[1])
    .slice(0,3)
    .map(([client,count])=>({client,tasks:count}))

  return {
    days,
    totalTasks,
    totalSteps,
    activeDays,
    streakDays,
    completionRate:terminalCount>0?Math.round(doneCount*100/terminalCount):null,
    doneTasks:doneCount,
    stoppedTasks:terminalCount-doneCount,
    topClients,
  }
}

export interface HeatmapTooltipState{
  day:DayBucket
  leftPct:number
  topPx:number
  align:'left'|'center'|'right'
}

export function tooltipPlacement(index:number,cols:number,topPx=0):Omit<HeatmapTooltipState,'day'>{
  const col=index%cols
  const align=col<=1?'left':col>=cols-2?'right':'center'
  const leftPct=((col+.5)/cols)*100
  return {leftPct,topPx,align}
}

export function ActivityHeatmap({tasks,variant='stage',initialHoverKey}:{tasks:readonly Task[];variant?:'stage'|'audit';initialHoverKey?:string}){
  const summary=useMemo(()=>buildActivitySummary(tasks),[tasks])
  const still=useStill()
  const cardPrism=usePointerPrism<HTMLElement>()
  const [selectedKey,setSelectedKey]=useState<string>(initialHoverKey||'')
  const [hover,setHover]=useState<HeatmapTooltipState|null>(()=>{
    if(!initialHoverKey)return null
    const idx=summary.days.findIndex(d=>d.key===initialHoverKey)
    if(idx<0)return null
    const cols=variant==='audit'?30:10
    return {day:summary.days[idx],...tooltipPlacement(idx,cols,0)}
  })
  const activeDay=summary.days.find(d=>d.key===(hover?.day.key||selectedKey))
    ?? [...summary.days].reverse().find(d=>d.tasks>0)
    ?? summary.days[summary.days.length-1]

  function inspectCell(day:DayBucket,index:number,el?:HTMLElement|null){
    const cols=variant==='audit'?30:10
    const placement=tooltipPlacement(index,cols,el?.offsetTop??0)
    if(el&&el.offsetParent){
      const parentWidth=Math.max(1,(el.offsetParent as HTMLElement).clientWidth)
      const centerPct=((el.offsetLeft+el.offsetWidth/2)/parentWidth)*100
      placement.leftPct=Math.max(4,Math.min(96,centerPct))
      placement.align=centerPct<22?'left':centerPct>78?'right':'center'
    }
    setSelectedKey(day.key)
    setHover({day,...placement})
  }

  return <section className={'heatmap-card frost prism-surface is-'+variant} data-testid={'activity-heatmap-'+variant}
    aria-label="本次服务任务" {...cardPrism}>
    <div className="heatmap-head row between">
      <div className="row">
        <span className="heatmap-icon" aria-hidden="true"><Icon name="flame" size={15}/></span>
        <div>
          <h3>本次服务任务</h3>
          <small>仅含本次服务会话内可见的任务 · 重启服务后清零</small>
        </div>
      </div>
      {variant==='stage'
        ? <button type="button" className="text-btn" onClick={()=>navigate('audit')}>审计回放<Icon name="right" size={13}/></button>
        : <span className="heatmap-pill">本次服务 · {summary.totalTasks} 项</span>}
    </div>

    <div className="heatmap-metrics">
      <div className="heatmap-stat prism-surface">
        <b><RollingNumber value={summary.totalTasks}/></b>
        <small>任务</small>
      </div>
      <div className="heatmap-stat prism-surface">
        <b><RollingNumber value={summary.totalSteps}/></b>
        <small>执行步骤</small>
      </div>
      <div className="heatmap-stat prism-surface">
        <b><RollingNumber value={summary.doneTasks}/></b>
        <small>已完成</small>
      </div>
      <div className="heatmap-stat prism-surface">
        <b><RollingNumber value={summary.stoppedTasks}/></b>
        <small>出错 / 拒绝</small>
      </div>
    </div>

    {variant==='audit'&&<div className="heatmap-grid-wrap" onPointerLeave={()=>setHover(null)}
      onBlur={e=>{if(!e.currentTarget.contains(e.relatedTarget as Node|null))setHover(null)}}>
      {hover&&<m.div className="heat-tooltip" role="tooltip" data-testid="heatmap-tooltip"
        data-align={hover.align} data-date={hover.day.key}
        style={{left:hover.leftPct.toFixed(2)+'%',top:hover.topPx+'px'}}
        initial={still?false:{opacity:0,transform:'translateY(4px) scale(.96)'}}
        animate={{opacity:1,transform:'translateY(0px) scale(1)'}}
        transition={transitionFor(still)}>
        <div className="heat-tooltip-inner frost">
          <b>{activeDay.key}</b>
          <span>{activeDay.tasks>0?activeDay.tasks+' 次任务 · '+activeDay.steps+' 步':'当日无记录'}</span>
          {activeDay.clients.length>0&&<small>{activeDay.clients.map(c=>agents[c]).join(' / ')}</small>}
        </div>
      </m.div>}
      <div className="heatmap-grid" role="grid" aria-label="本次服务任务按日期分布">
        {summary.days.map((day,index)=>{
          const picked=activeDay?.key===day.key
          const desc=day.key+' · '+(day.tasks?day.tasks+' 次任务 · '+day.steps+' 步':'无记录')
          return <button type="button" key={day.key}
            className={'heat-cell'+(picked?' is-selected':'')}
            data-level={day.level}
            data-date={day.key}
            data-tasks={day.tasks}
            data-steps={day.steps}
            aria-label={desc}
            onPointerEnter={e=>{if(e.pointerType!=='touch')inspectCell(day,index,e.currentTarget)}}
            onFocus={e=>{if(e.currentTarget.matches(':focus-visible'))inspectCell(day,index,e.currentTarget)}}
            onClick={e=>{if(hover?.day.key!==day.key)inspectCell(day,index,e.currentTarget)}}/>
        })}
      </div>
    </div>}

    <div className="heatmap-foot row between">
      <span className="heatmap-detail">
        <b>{activeDay.short}</b>
        {activeDay.tasks>0
          ? <> · {activeDay.tasks} 次任务 · {activeDay.steps} 步{activeDay.clients.length>0?' · '+activeDay.clients.map(c=>agents[c]).join(' / '):''}</>
          : ' · 当日无任务记录'}
      </span>
      {variant==='audit'&&<span className="heatmap-legend" aria-hidden="true">
        <small>少</small>
        <i data-level="0"/><i data-level="1"/><i data-level="2"/><i data-level="3"/><i data-level="4"/>
        <small>多</small>
      </span>}
    </div>

    {summary.topClients.length>0&&<div className="heatmap-clients row">
      <small>常驻助手</small>
      {summary.topClients.map(entry=><span className="heatmap-client-chip" key={entry.client}>
        <Pet client={entry.client} size={18}/>
        <span>{agents[entry.client]}</span>
        <em>{entry.tasks}</em>
      </span>)}
    </div>}
  </section>
}
