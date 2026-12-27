// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict'
import test from 'node:test'
import {readFile} from 'node:fs/promises'
import {setImmediate as flush} from 'node:timers/promises'
import {runInNewContext} from 'node:vm'
import {transform} from 'esbuild'

const source=await readFile(new URL('../src/Playbooks.tsx',import.meta.url),'utf8')
const {code}=await transform(source,{loader:'tsx',format:'cjs',target:'es2022',jsx:'automatic'})
const app='org.example.notes'
const book={id:'book',goal:'试写便签',version:1,official:false,
  parameters:{body:{type:'string',default:'',label:'标题'},count:{type:'integer',default:0,label:'数量'}},
  permissions:{apps:[app],screen:'current',confirmation:true},
  steps:[{app,action:'launch',success:'foreground',checkpoint:'open'},
    {app,action:'confirm',success:'confirmed',checkpoint:'inspect',note:'核对输入框'},
    {app,action:'text',success:'matches',parameter:'body',checkpoint:'draft'}]}
const target={device:'device-1',virtual:false}
const frame={...target,epoch:3,stream:'video',generation:5}
const run={...target,book:book.id,id:'run',index:1,revision:7,apps:[app],state:'confirm'}
const click={isTrusted:true,detail:1,currentTarget:{isConnected:true}}

// Exercise the real components against an isolated IPC bridge. Keep hook state
// across renders and explicitly advance timers, without driving any desktop.
async function fixture(active,demo=true){
  let cursor=0
  const slots=[],timers=new Set(),calls=[],navigation=[]
  const state={page:'playbooks',visible:true,live:true,host:{demo},snapshot:{handoffs:[]},
    pane:{...target,pane:'original'},surface:{...target,online:true,epoch:3,video:{stream:'video',generation:5}}}
  const bridge={active,reply:()=>({})}
  async function call(op,args){
    calls.push(structuredClone({op,...args}))
    if(op==='playbook_list')return {books:[book],run:bridge.active}
    if(op==='apps')return {apps:[{name:'便签',package:'com.sample.notes'}]}
    return bridge.reply(op,args)
  }
  const jsx=(type,props)=>({type,props})
  const mods={
    'react/jsx-runtime':{jsx,jsxs:jsx},
    react:{
      useRef:current=>slots[cursor++]??={current},
      useState:initial=>{
        const i=cursor++
        if(!(i in slots))slots[i]=initial
        return [slots[i],v=>{slots[i]=typeof v==='function'?v(slots[i]):v}]
      },
      useEffect:(effect,deps)=>{
        const i=cursor++,old=slots[i]
        if(old&&deps.every((v,n)=>v===old.deps[n]))return
        old?.cleanup?.()
        slots[i]={deps,cleanup:effect()}
      }
    },
    './api':{call,message:String,display:v=>v?'独立屏':'主屏',
      targetOf:({device,virtual})=>({device,virtual}),same:(a,b)=>a.device===b.device&&a.virtual===b.virtual},
    './desk':{get:()=>state,useDesk:()=>({...state}),navigate:(...args)=>navigation.push(args),refresh(){},toast(){}}
  }
  const module={exports:{}}
  runInNewContext(code,{module,require:id=>mods[id]||{},Error,
    setTimeout:cb=>{timers.add(cb);return cb},clearTimeout:cb=>timers.delete(cb)})
  const {Playbooks,SavePlaybook}=module.exports
  function render(){
    cursor=0
    const nodes=[]
    function visit(node){
      if(Array.isArray(node))return node.forEach(visit)
      if(!node?.props)return
      if(typeof node.type==='function')return visit(node.type(node.props))
      nodes.push(node)
      visit(node.props.children)
    }
    visit(Playbooks())
    return nodes
  }
  function button(label){
    const found=render().find(n=>n.type==='button'&&[n.props.children].flat().join('').includes(label))
    assert.ok(found,label)
    return found.props
  }
  function edit(type,index,value){render().filter(n=>n.type===type)[index].props.onChange({target:{value}})}
  render();await flush();render();await flush()
  return {state,calls,bridge,render,button,edit,navigation,SavePlaybook,tick:async()=>{
    render()
    for(const cb of [...timers]){timers.delete(cb);await cb()}
  }}
}

test('audit save is a trusted one-shot action for successfully completed tasks',async()=>{
  const {SavePlaybook,state,bridge,navigation,calls}=await fixture()
  state.page='audit'
  const task={phase:'done',task:'t1'}
  for(const bad of [{...task,phase:'working'},{...task,phase:'denied'},{...task,storage_failed:true}]){
    assert.equal(SavePlaybook({task:bad}),null)
  }
  bridge.reply=()=>({id:book.id})
  const {onClick}=SavePlaybook({task}).props
  await onClick({isTrusted:false})
  await Promise.all([onClick(click),onClick(click)])
  assert.deepEqual(calls,[{op:'playbook_list'},{op:'playbook_save',task:'t1'}])
  assert.deepEqual(navigation,[['playbooks',book.id]])
})

test('real phones require a chosen launcher and typed parameters, export never receives the draft',async()=>{
  const {button,edit,calls,bridge}=await fixture(undefined,false)
  const start=()=>button('确认授权并开始')
  assert.ok(start().disabled)
  edit('input',0,'本次便签')
  assert.ok(start().disabled)
  edit('select',0,'com.sample.notes')
  for(const bad of ['','-5','1000','3.1','NaN','2e2']){
    edit('input',1,bad)
    assert.ok(start().disabled)
  }
  edit('input',1,'12')
  assert.equal(start().disabled,false)
  await button('导出 JSON').onClick(click)
  assert.deepEqual(calls.at(-1),{op:'playbook_export',id:'book'})
  bridge.reply=()=>run
  start().onClick({isTrusted:false})
  assert.equal(calls.length,3)
  start().onClick(click)
  assert.deepEqual(calls.at(-1),{op:'playbook_start',...frame,id:'book',values:{body:'本次便签',count:12},
    mappings:{[app]:'com.sample.notes'},confirm:true})
})

test('import only adds a book, a paused run needs a new gesture at its saved revision',async()=>{
  const {button,bridge,tick,calls}=await fixture({...run,index:2,state:'paused'})
  bridge.reply=()=>({id:book.id})
  await button('导入 JSON').onClick(click)
  await tick();await flush()
  assert.deepEqual(calls.map(c=>c.op),['playbook_list','playbook_import','playbook_list'])
  bridge.reply=()=>({...run,index:3,revision:8,state:'done'})
  button('从第 3 步继续').onClick(click)
  await flush();await tick()
  assert.deepEqual(calls.slice(3),[{op:'playbook_advance',...frame,id:'run',revision:7,confirm:false}])
  button('再次使用').onClick(click)
  assert.equal(calls.length,4)
})

test('a stale step cannot follow another pane, F8, a different phone, stream or screen',async()=>{
  for(const change of [{pane:{...target,pane:'new'}},{snapshot:{handoffs:['device-1']}},{epoch:5},
    {video:{generation:6,stream:'video'}},{video:{generation:5,stream:'other'}},{device:'other'},
    {virtual:true},{human:true},{capabilities:{control:'blocked'}}]){
    const {button,state,calls}=await fixture(run)
    const confirm=button('本人确认此步')
    if(change.pane||change.snapshot)Object.assign(state,change)
    else state.surface={...state.surface,...change}
    confirm.onClick(click)
    await flush()
    assert.deepEqual(calls,[{op:'playbook_list'}])
  }
})

test('restoring a checkpoint never advances it, working only polls, uncertainty only rechecks',async()=>{
  const {button,bridge,tick,calls}=await fixture(run)
  await tick()
  const confirm=button('本人确认此步')
  confirm.onClick({isTrusted:false})
  confirm.onClick({...click,detail:2})
  assert.deepEqual(calls,[{op:'playbook_list'}])
  bridge.reply=()=>({...run,state:'working',revision:8})
  confirm.onClick(click);confirm.onClick(click)
  await flush()
  assert.deepEqual(calls.slice(1),[{op:'playbook_advance',...frame,id:'run',revision:7,confirm:true}])
  bridge.reply=()=>({...run,index:2,state:'uncertain',revision:9})
  await tick();await tick()
  assert.deepEqual(calls.slice(2),[{op:'playbook_status',id:'run'}])
  bridge.reply=()=>{throw Error('lost_connection')}
  button('只核验结果').onClick(click)
  await flush();await tick()
  assert.deepEqual(calls.slice(3),[{op:'playbook_advance',...frame,id:'run',revision:9,confirm:false}])
  assert.ok(button('只核验结果').disabled)
  button('重新读取').onClick(click)
  await tick()
  assert.deepEqual(calls.slice(4),[{op:'playbook_list'}])
})
