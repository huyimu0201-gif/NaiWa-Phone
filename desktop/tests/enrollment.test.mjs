// SPDX-License-Identifier: Apache-2.0
import test from 'node:test'
import assert from 'node:assert/strict'
import {readFile} from 'node:fs/promises'
import {runInNewContext} from 'node:vm'
import {build,transform} from 'esbuild'

const {outputFiles}=await build({entryPoints:['src/enrollment.ts'],write:false,bundle:true,
  platform:'browser',format:'esm',target:'es2022'})
const {unlock,showPin,isPin,enrollmentMessage}=await import('data:text/javascript;base64,'+
  Buffer.from(outputFiles[0].contents).toString('base64'))

test('the bridge sees only a challenge-bound ciphertext, never the passphrase',async()=>{
  const pair=await crypto.subtle.generateKey({name:'RSA-OAEP',modulusLength:2048,
    publicExponent:Uint8Array.of(1,0,1),hash:'SHA-256'},true,['encrypt','decrypt'])
  const spki=Buffer.from(await crypto.subtle.exportKey('spki',pair.publicKey)).toString('base64')
  const id='7'.repeat(64)
  const sample=crypto.randomUUID()
  const bytes=new TextEncoder().encode(sample)
  const result={id:'a'.repeat(64),desktop:'1'.repeat(64)}
  const calls=[]
  globalThis.window={__TAURI_INTERNALS__:{invoke:async(cmd,body)=>{
    assert.equal(cmd,'desktop')
    assert.equal(body.request.op,'enroll_companion')
    assert.ok(!JSON.stringify(body).includes(sample))
    const request=body.request.request
    calls.push(request.action)
    if(request.action==='challenge'){
      assert.deepEqual(request,{action:'challenge',alias:'phone-1',create:true})
      return {id,spki}
    }
    assert.deepEqual(Object.keys(request).sort(),['action','id','sealed'])
    assert.equal(request.id,id)
    assert.ok(bytes.every(byte=>byte===0))
    const clear=await crypto.subtle.decrypt({name:'RSA-OAEP',label:new TextEncoder().encode(id)},
      pair.privateKey,Buffer.from(request.sealed,'base64'))
    assert.equal(new TextDecoder().decode(clear),sample)
    return result
  }}}
  assert.deepEqual(await unlock('phone-1',true,bytes,()=>true),result)
  assert.deepEqual(calls,['challenge','unlock'])
  const cancelled=new TextEncoder().encode(sample)
  await assert.rejects(unlock('phone-1',true,cancelled,()=>false),/native_cancelled/)
  assert.ok(cancelled.every(byte=>byte===0))
  assert.deepEqual(calls,['challenge','unlock','challenge'])
})

test('eight full groups of SHA-256 are shown and invalid local input fails closed',async()=>{
  const pin='abcdef12'.repeat(8)
  assert.ok(isPin(pin))
  assert.equal(showPin(pin).split(' ').length,8)
  assert.equal(showPin(pin).split(' ').join(''),pin)
  for(const bad of [undefined,pin.slice(1),pin+'0','zz'+pin.slice(2)])assert.equal(isPin(bad),false)
  let calls=0
  globalThis.window={__TAURI_INTERNALS__:{invoke:async()=>{calls++}}}
  for(const [alias,size] of [['../phone-1',30],['phone-1',15],['phone-1',129]]){
    const bytes=new Uint8Array(size).fill(97)
    await assert.rejects(unlock(alias,true,bytes,()=>true))
    assert.ok(bytes.every(b=>b===0))
  }
  assert.equal(calls,0)
  assert.doesNotMatch(enrollmentMessage(Error('untrusted detail')),/untrusted detail/)
})

test('the wizard needs both owner checks, then saves before opening only the secure main screen',async()=>{
  const {code}=await transform(await readFile(new URL('../src/CompanionWizard.tsx',import.meta.url),'utf8'),
    {loader:'tsx',format:'cjs',jsx:'automatic'})
  const desk={host:{},visible:true,snapshot:{surfaces:[]}}
  const slots=[],requests=[],connections=[]
  const jsx=(type,props)=>typeof type==='function'?type(props):({type,props})
  const desktop='d'.repeat(64),phone='e'.repeat(64)
  let index=0
  const modules={
    react:{useState:init=>{
      const n=index++
      if(!(n in slots))slots[n]=init
      return [slots[n],value=>{slots[n]=value}]
    },useRef:current=>({current}),useEffect:fn=>fn()},
    'react/jsx-runtime':{jsx,jsxs:jsx,Fragment:'fragment'},
    './api':{defaults:{profile:'balanced',codec:'h264',fps:60}},
    './desk':{useDesk:()=>desk,get:()=>desk,discover:()=>{},connect:opts=>connections.push({...opts})},
    './enrollment':{showPin,isPin,enrollmentMessage,unlock:async()=>({id:'a'.repeat(64),desktop}),
      enroll:async req=>{requests.push({...req})
        return req.action==='inspect'?{phone}:{saved:true,device:'phone-1'}}}
  }
  const module={exports:{}}
  runInNewContext(code,{module,TextEncoder,require:name=>modules[name]||{}})
  function render(){
    index=0
    const nodes=[]
    function walk(node){
      if(Array.isArray(node))return node.forEach(walk)
      if(!node?.props)return
      nodes.push(node.props)
      if(node.props.ref)node.props.ref.current={value:''}
      walk(node.props.children)
    }
    walk(module.exports.CompanionWizard())
    return nodes
  }
  const button=label=>render().find(p=>p.onClick&&p.children===label)
  const click=async(label,isTrusted=true)=>{
    button(label).onClick({isTrusted})
    await new Promise(resolve=>setImmediate(resolve))
  }
  await click('生成加密电脑证书')
  await click('导入 phone.crt')
  const advance='两组指纹均已核对，继续'
  assert.equal(button(advance).disabled,true)
  for(const checkbox of render().filter(p=>p.type==='checkbox')){
    assert.equal(button(advance).disabled,true)
    checkbox.onChange({isTrusted:true,currentTarget:{checked:true}})
  }
  assert.equal(button(advance).disabled,false)
  await click(advance)
  render().find(p=>p.inputMode==='decimal').onChange({target:{value:'10.2.3.4'}})
  await click('保存并校验配置',false)
  assert.equal(requests.length,1)
  await click('保存并校验配置')
  assert.deepEqual(requests[1],{action:'save',id:'a'.repeat(64),desktop,phone,confirmed:true,host:'10.2.3.4',port:42961})
  assert.deepEqual(connections,[])
  await click('连接加密主屏')
  assert.deepEqual(connections,[{...modules['./api'].defaults,route:'secure',device:'phone-1',virtual:false}])
})
