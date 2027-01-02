// SPDX-License-Identifier: Apache-2.0
import test from 'node:test'
import assert from 'node:assert/strict'
import {build} from 'esbuild'

const out=await build({
  stdin:{loader:'tsx',resolveDir:process.cwd(),contents:`
    import {renderToStaticMarkup as render} from 'react-dom/server.browser'
    import {McpReview,McpRow,inUse} from './src/McpConnect'
    export {inUse}
    export const row=(status,blocked=false,receipt,extra={},used=false)=>render(<McpRow row={{client:'cursor',status,blocked,...extra}} in_use={used} receipt={receipt}/>)
    export const review=data=>render(<McpReview data={data}/>)
  `},
  loader:{'.css':'empty'},write:false,bundle:true,format:'esm',jsx:'automatic',platform:'browser',
  define:{'process.env.NODE_ENV':'"production"'},
})
globalThis.document=Object.assign(new EventTarget(),{hidden:false})
globalThis.window=new EventTarget()
globalThis.CSS={supports:()=>false}
globalThis.matchMedia=()=>({matches:false})
const {row,review,inUse}=await import('data:text/javascript;base64,'+Buffer.from(out.outputFiles[0].contents).toString('base64'))

test('MCP actions require a detected, unambiguous client and a separate review',()=>{
  assert.match(row('detected'),/已检测到未接入.*接入 Cursor/)
  assert.match(row('registered'),/已注册/)
  assert.match(row('missing'),/未检测到/)
  for(const html of [row('detected',true),row('registered'),row('missing')])assert.doesNotMatch(html,/<button/)
  assert.doesNotMatch(row('detected'),/确认备份/)
  const html=review({client:'cursor',path:'%USERPROFILE%\\example',id:'private-id',
    diff:'+ command = <Python>',original:'hidden-before',merged:'hidden-after',addition:'local-launcher'})
  assert.match(html,/Cursor.*变更预览.*%USERPROFILE%.*\+ command = &lt;Python&gt;.*\.bak.*确认备份并接入/)
  assert.match(html,/查看完整新增片段与实际启动路径/)
  assert.doesNotMatch(html,/private-id|hidden-before|hidden-after|local-launcher/)
})

test('undo expiration cannot promote a registration or failed check to verified',()=>{
  const verification={version:'0.6.0',checked_at:100,stage:'ok'}
  const pass={current:true,bridge_verified:true,verification}
  for(const receipt of [{backup:'private-id'},undefined]){
    const html=row('registered',false,receipt,{...pass,bridge_verified:false,verification:{...verification,stage:'tools_list'}},true)
    assert.match(html,/自检未通过.*tools_list/)
    assert.equal(html.includes('撤销 Cursor'),!!receipt)
    assert.doesNotMatch(html,/mcp-ok|正在使用|private-id/)
    for(const extra of [{current:true},{...pass,current:false},{...pass,verification:undefined}])
      assert.doesNotMatch(row('registered',false,receipt,extra,true),/mcp-ok|正在使用/)
    const ok=row('registered',false,receipt,pass)
    assert.match(ok,/已注册 · 桥自检通过.*0.6.0.*握手和工具清单验证通过/)
    assert.doesNotMatch(ok,/正在使用/)
    assert.match(row('registered',false,receipt,pass,true),/正在使用/)
  }
})

test('usage needs an actual active task, matching live lease and unambiguous client',()=>{
  const target={device:'usb-1',virtual:false}
  const agent={...target,client:'codex',task:'one',action:'connect',steps:1,phase:'working'}
  const surface={...target,online:true,busy:true,human:false}
  const status={agents:[agent],surfaces:[surface]}
  assert.ok(inUse('codex',status))
  assert.ok(!inUse('cursor',status))
  for(const change of [{steps:0},{phase:'done'},{phase:'error'},{device:'usb-2'},{task:''}])
    assert.ok(!inUse('codex',{...status,agents:[{...agent,...change}]}))
  for(const change of [{human:true},{online:false},{busy:false}])
    assert.ok(!inUse('codex',{...status,surfaces:[{...surface,...change}]}))
  for(const client of ['claude-code','claude-desktop'])
    assert.ok(!inUse(client,{...status,agents:[{...agent,client:'claude'}]}))
})
