// SPDX-License-Identifier: Apache-2.0
// Render only the eight text cells in the gateway's bounded journal format.
// DOMParser is deliberately avoided for arbitrary, potentially network-bearing HTML.
export interface Step {number:string;utc:string;tool:string;action:string;outcome:string;risk:string;decision:string;ms:string}

// Approval authorizes an attempt. What happened afterwards takes precedence
// in both the player and the GIF, particularly when a retry could duplicate it.
const interrupted=new Set(['未确认','结果待核对','已拦截','隐私保护','异常','已拒绝'])
const control=new Set(['人工接管','已恢复'])
export function describeStep(step:Step){
  const {risk,outcome,decision}=step
  const result=decision==='已拒绝'?'已拒绝':outcome
  const caution=interrupted.has(result)||result==='等待刷新'||decision==='已撤销'||decision==='待确认'
  const detail=[risk,decision].filter(v=>v!=='—'&&v!==result).join(' · ')
  return {result,detail,caution}
}
export function reportSteps(html:string):Step[]{
  const result:Step[]=[]
  const rows=html.split('<tbody>')[1]?.split('</tbody>')[0]||''
  for(const row of rows.split('</tr>')){
    const cells=Array.from(row.matchAll(/<td class="\w+" title="[^"<>]*">([^<>]*)<\/td>/g),m=>m[1])
    if(cells.length!==8)continue
    const [number,utc,tool,action,outcome,risk,decision,ms]=cells
    result.push({number,utc,tool,action,outcome,risk,decision,ms})
  }
  return sample(result,1024)
}

// Keep the same order of priorities as the gateway's bounded HTML preview.
// A long sequence of approved actions must not crowd out a single failure.
export function replayFrames(steps:Step[],limit=48){
  if(limit<2||limit>48||!Number.isInteger(limit))throw Error('invalid_limit')
  return sample(steps,limit)
}
function sample(steps:Step[],limit:number){
  if(steps.length<=limit)return steps
  const alerts:Step[]=[],reviews:Step[]=[],refreshing:Step[]=[],regular:Step[]=[]
  for(const step of steps.slice(1,-1)){
    if(interrupted.has(step.outcome)||control.has(step.outcome)||step.decision==='已拒绝'||step.decision==='已撤销')alerts.push(step)
    else if(step.decision!=='—')reviews.push(step)
    else if(step.outcome==='等待刷新')refreshing.push(step)
    else regular.push(step)
  }
  const keep=new Set([steps[0],steps[steps.length-1]])
  for(const group of [alerts,reviews,refreshing,regular]){
    const n=Math.min(limit-keep.size,group.length)
    for(let i=0;i<n;i++)keep.add(group[Math.floor((i+.5)*group.length/n)])
  }
  return steps.filter(s=>keep.has(s))
}
