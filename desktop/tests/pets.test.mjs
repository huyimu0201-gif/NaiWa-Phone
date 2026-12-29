// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict'
import {createRequire} from 'node:module'
import test from 'node:test'
import {fileURLToPath} from 'node:url'
import {runInNewContext} from 'node:vm'
import {build} from 'esbuild'
import {createElement} from 'react'
import {renderToStaticMarkup} from 'react-dom/server'

// Render the real dock and its controller with an isolated snapshot, without a WebView.
const {outputFiles}=await build({
  stdin:{contents:"export * from './Pets'; export {get,agentName} from './desk'",
    resolveDir:fileURLToPath(new URL('../src',import.meta.url))},
  bundle:true,packages:'external',platform:'node',format:'cjs',jsx:'automatic',write:false
})
const require=createRequire(import.meta.url)
function fixture(){
  const module={exports:{}}
  runInNewContext(outputFiles[0].text,{
    module,window:new EventTarget(),document:new EventTarget(),
    require:id=>id==='react'?{...require(id),useSyncExternalStore:(_,get)=>get()}:require(id)
  })
  return module.exports
}
const render=(type,props)=>renderToStaticMarkup(createElement(type,props))
const task=(client,phase='working',virtual=true)=>({task:client+phase,client,phase,device:'demo-1',virtual})

test('each supported client gets a distinct local portrait and phase badge',()=>{
  const {Pet,Family}=fixture()
  const family=render(Family)
  const species={
    codex:['dragon','./pet-codex.webp'],
    claude:['clawd','./pet-claude.webp'],
    dsh:['whale','./pet-dsh.webp'],
    agy:['cat','./pet-agy.webp'],
    cursor:['fox','./pet-gemini.webp'],
    muse:['rabbit','./pet-agent.webp'],
  }
  for(const [client,[kind,sprite]] of Object.entries(species)){
    assert.ok(family.includes('data-species="'+kind+'"'))
    for(const phase of ['working','approval_pending','denied','handoff','done','error']){
      const html=render(Pet,{client,phase})
      assert.ok(html.includes('naiwa '+kind+' pose-'+phase))
      assert.match(html,/class="pet-signal"/)
      assert.doesNotMatch(html,/pet-guest/)
      assert.ok(html.includes('src="'+sprite+'"'))
    }
  }
  assert.match(render(Pet,{client:'agent'}),/pet-guest/)
})

test('dock prioritizes active requests and distinguishes device occupancy from the leased screen',()=>{
  const {Dock,get,agentName}=fixture()
  const state=get()
  const {snapshot}=state
  snapshot.surfaces=[{device:'demo-1',virtual:false,busy:true}]
  snapshot.agents=[task('agy'),task('codex','done',false)]
  assert.equal(agentName(snapshot,'demo-1',true),'agy · 独立屏')
  assert.equal(agentName(snapshot,'other'),'')
  assert.match(render(Dock),/cat pose-working/)
  snapshot.agents.push(task('agy','approval_pending',false))
  assert.equal(agentName(snapshot,'demo-1',true),'agy ×2 · 主屏和独立屏')
  const dock=render(Dock)
  assert.match(dock,/cat pose-approval_pending/)
  assert.doesNotMatch(dock,/pose-working|dragon/)
  snapshot.agents=[task('agy'),task('codex')]
  assert.equal(agentName(snapshot,'demo-1'),'agy、Codex')
  state.hidden=true
  assert.equal(render(Dock),'')
})
