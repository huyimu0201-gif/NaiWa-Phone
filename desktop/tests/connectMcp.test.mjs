// SPDX-License-Identifier: Apache-2.0
import test from 'node:test'
import assert from 'node:assert/strict'
import {build} from 'esbuild'

const out=await build({
  stdin:{loader:'tsx',resolveDir:process.cwd(),contents:`
    import {renderToStaticMarkup as render} from 'react-dom/server.browser'
    import {McpReview,McpRow} from './src/McpConnect'
    export const row=(status,blocked=false,receipt)=>render(<McpRow row={{client:'cursor',status,blocked}} receipt={receipt}/>)
    export const review=data=>render(<McpReview data={data}/>)
  `},
  loader:{'.css':'empty'},write:false,bundle:true,format:'esm',jsx:'automatic',platform:'browser',
  define:{'process.env.NODE_ENV':'"production"'},
})
globalThis.document=Object.assign(new EventTarget(),{hidden:false})
globalThis.window=new EventTarget()
globalThis.CSS={supports:()=>false}
globalThis.matchMedia=()=>({matches:false})
const {row,review}=await import('data:text/javascript;base64,'+Buffer.from(out.outputFiles[0].contents).toString('base64'))

test('MCP actions require a detected, unambiguous client and a separate review',()=>{
  assert.match(row('detected'),/已检测到未接入.*接入 Cursor/)
  assert.match(row('connected'),/已连接/)
  assert.match(row('missing'),/未检测到/)
  for(const html of [row('detected',true),row('connected'),row('missing')])assert.doesNotMatch(html,/<button/)
  assert.doesNotMatch(row('detected'),/确认备份/)
  const html=review({client:'cursor',path:'%USERPROFILE%\\example',id:'private-id',
    diff:'+ command = <Python>',original:'hidden-before',merged:'hidden-after',addition:'local-launcher'})
  assert.match(html,/Cursor.*变更预览.*%USERPROFILE%.*\+ command = &lt;Python&gt;.*\.bak.*确认备份并接入/)
  assert.match(html,/查看完整新增片段与实际启动路径/)
  assert.doesNotMatch(html,/private-id|hidden-before|hidden-after|local-launcher/)
})

test('an unsuccessful stdio check still offers undo without claiming connection',()=>{
  const html=row('connected',false,{backup:'private-id',verified:false})
  assert.match(html,/撤销 Cursor.*stdio 验证失败/)
  assert.doesNotMatch(html,/已连接|private-id/)
  assert.match(row('connected',false,{verified:true}),/已连接.*撤销 Cursor.*握手和工具清单验证通过/)
})
