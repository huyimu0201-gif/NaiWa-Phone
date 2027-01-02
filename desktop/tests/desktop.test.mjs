// SPDX-License-Identifier: Apache-2.0
// Pure controllers plus an in-memory NWV1 transport. No daemon, native files or clipboard.
import test from 'node:test'
import assert from 'node:assert/strict'
import { setImmediate as flush } from 'node:timers/promises'
import { build } from 'esbuild'

let serial = 0
const compiled = new Map()
async function controller(name) {
  if (!compiled.has(name)) {
    const result = await build({
      entryPoints: ['src/' + name + '.ts'],
      write: false, bundle: true, format: 'esm', platform: 'browser',
      define: { 'process.env.NODE_ENV': '"production"' }
    })
    compiled.set(name, Buffer.from(result.outputFiles[0].contents).toString('base64'))
  }
  return import('data:text/javascript;base64,' + compiled.get(name) + '#' + ++serial)
}
const video = await controller('video')
const target = { device: 'demo-1', virtual: true }
const point = { width: 360, height: 640, x: 8, y: 16 }
const frame = { ...point, stream: 'cur', generation: 1 }

test('theme defaults to obsidian, migrates legacy keys, retains 4-theme preferences and follows live OS changes in system mode', async()=>{
  const {appearance,darkTheme,resolveTheme,THEMES}=await controller('workspace')
  assert.deepEqual(THEMES.map(t=>t.id),['obsidian','clay','crystal','parchment'])
  assert.equal(appearance(null),'obsidian')
  assert.equal(appearance('unknown'),'obsidian')
  assert.equal(appearance('graphite'),'obsidian')
  assert.equal(appearance('light'),'crystal')
  assert.equal(appearance('warm'),'clay')
  assert.equal(appearance('alabaster'),'parchment')
  for (const systemDark of [true,false,true]){
    assert.equal(resolveTheme(appearance('system'),systemDark),systemDark?'obsidian':'crystal')
    assert.equal(darkTheme(appearance('system'),systemDark),systemDark)
    assert.equal(darkTheme(appearance('crystal'),systemDark),false)
    assert.equal(darkTheme(appearance('parchment'),systemDark),false)
    assert.equal(darkTheme(appearance('obsidian'),systemDark),true)
    assert.equal(darkTheme(appearance('clay'),systemDark),true)
  }
})

test('spring response permits subtle travel but no opacity or colour overshoot', async()=>{
  const {spring,effectSpring,transitionFor}=await controller('motion')
  const {spring:sample}=await import('motion/react')
  const samples=options=>{
    const g=sample({...options,keyframes:[0,1]})
    return Array.from({length:601},(_,i)=>g.next(i).value)
  }
  const positions=samples(spring),light=samples(effectSpring)
  assert.ok(Math.max(...positions)>1 && Math.max(...positions)<1.02)
  assert.ok(light.every((v,i)=>v>=0&&v<=1&&(!i||v>=light[i-1])))
  assert.ok(light[200]>.98&&positions[300]>.99)
  assert.equal(transitionFor(false).opacity,effectSpring)
  assert.deepEqual(transitionFor(true),{duration:0})
})

function environment() {
  const jobs = []
  const win = Object.assign(new EventTarget(), {
    setTimeout(fn) { jobs.push(fn); return jobs.length },
    clearTimeout() {},
  })
  globalThis.document = Object.assign(new EventTarget(), { hidden: false })
  globalThis.window = win
  return { win, jobs }
}

test('a failed initial status retries once at a time, resumes polling and never auto-scans USB', async()=>{
  const {win,jobs}=environment()
  const ui=await controller('desk'), calls=[]
  const {empty}=await controller('api')
  let first=true, rows=[]
  win.__TAURI_INTERNALS__={async invoke(_, {request:{op}}){
    calls.push(op)
    if(op==='host')return {studio:true,demo:false,pinned:false}
    if(op==='devices')return {devices:rows}
    if(first){first=false;return {error:'lost_connection'}}
    return empty
  }}
  await Promise.all([ui.start(),ui.start()])
  assert.deepEqual(calls,['host','status'])
  assert.equal(ui.get().initialized,false)
  assert.ok(ui.get().fault)
  assert.equal(jobs.length,1)
  await jobs.shift()()
  await flush()
  assert.equal(ui.get().live,true)
  assert.equal(ui.get().initialized,true)
  assert.equal(ui.get().fault,'')
  assert.equal(jobs.length,1)
  await jobs.shift()()
  assert.deepEqual(calls,['host','status','host','status','status','status'])
  assert.equal(ui.discoveryLabel(ui.get()),'尚未扫描')
  await ui.discover()
  assert.equal(ui.discoveryLabel(ui.get()),'未发现设备')
  for(const [state,label] of [['offline','设备离线'],['unauthorized','等待手机授权'],['authorizing','等待手机授权'],['device','设备在线']]){
    rows=[{state,device:'usb-1',route:'usb',brand:'generic'}]
    await ui.discover()
    assert.equal(ui.discoveryLabel(ui.get(),ui.get().devices[0]),label)
  }
})

test('startup retry budget, manual recovery, hide and close', async()=>{
  const {win,jobs}=environment()
  const ui=await controller('desk'),{empty}=await controller('api')
  let calls=0,available=false
  win.__TAURI_INTERNALS__={async invoke(_, {request:{op}}){
    calls++
    if(op==='host')return available?{studio:false,demo:false}:{error:'lost_connection'}
    return empty
  }}
  await ui.start()
  document.hidden=true
  document.dispatchEvent(new Event('visibilitychange'))
  assert.ok(jobs.length)
  await jobs.shift()()
  assert.equal(calls,1)
  document.hidden=false
  document.dispatchEvent(new Event('visibilitychange'))
  await flush()
  for(let n=0;n<10&&jobs.length;n++)await jobs.shift()()
  assert.equal(jobs.length,0)
  assert.ok(calls>1&&calls<10)
  available=true
  ui.refresh()
  await flush()
  assert.equal(ui.get().live,true)
  win.dispatchEvent(new Event('pagehide'))
  const before=calls
  await jobs.shift()()
  ui.refresh()
  assert.equal(calls,before)
})

async function session(noMirror=false) {
  const { win, jobs } = environment()
  const ui = await controller('desk')
  const calls = []
  const state = {
    pending: [], agents: [], tasks: [], handoffs: ['demo-1'], panes: [{...target, pane: 'this-pane'}],
    surfaces: [{...target, online: true, epoch: 1, takeover_seq: 1, human: true, video: frame, capabilities: {touch:true}}]
  }
  if(noMirror){
    state.panes=[]
    state.handoffs=[]
    state.agents=[{...target,client:'agy',phase:'working'}]
    Object.assign(state.surfaces[0],{busy:true,human:false,profile:'detail',route:'usb',codec:'h265',fps:90})
  }
  const ctx = { ui, state, calls, win, override: undefined,
    async poll() {
      const timer = jobs.findLast(f => f.name === 'poll')
      assert.ok(timer)
      await timer()
    }
  }
  win.__TAURI_INTERNALS__ = { async invoke(cmd, { request }) {
    assert.equal(cmd, 'desktop')
    if (request.op === 'host') return { studio: true, demo: false, pinned: false }
    if (request.op === 'status') return structuredClone(state)
    calls.push(request)
    return ctx.override ? ctx.override(request) : { dispatched: true }
  }}
  await ui.start()
  await flush()
  ui.paint(frame)
  return ctx
}

test('first-run notes never forward an input or outlive an approval or emergency takeover', async () => {
  const {ui, state, calls, poll} = await session()
  assert.ok(ui.context())
  await ui.showTutorial(true)
  assert.equal(ui.get().tutorial, true)
  assert.equal(ui.context(), undefined)
  ui.keypress('home')
  await flush()
  assert.equal(calls.length, 0)
  state.pending = [{...target, id:'approval'}]
  await poll()
  assert.equal(ui.get().tutorial, false)
  await ui.showTutorial()
  assert.equal(ui.get().tutorial, false)
  state.pending = []
  await poll()
  await ui.showTutorial()
  assert.equal(ui.get().tutorial, true)
  await ui.emergencyStop()
  assert.equal(ui.get().tutorial, false)
  assert.deepEqual(calls, [{op:'takeover', device:target.device}])
  await ui.showTutorial(true)
  assert.equal(ui.get().tutorial, false)
})

test('guide blur stays away from the moving image at desktop, minimum and landscape sizes', async () => {
  const {placeNote} = await controller('guidePlacement')
  const video = {left:425,right:775}
  const desktop = placeNote(1320,video,{left:24,right:220})
  assert.equal(desktop.frost,true)
  assert.ok(desktop.left >= video.right+32)
  for(const width of [900,932,1116,1320,1680]){
    for(const image of [video,{left:100,right:width-210},{left:width/2-100,right:width/2+100}]){
      for(const anchor of [undefined,{left:24,right:220},{left:width-280,right:width-36}]){
        const n=placeNote(width,image,anchor)
        assert.ok(n.left>=24 && n.left+n.size<=width-24)
        if(anchor)assert.ok(n.left>anchor.right || n.left+n.size<anchor.left)
        if(n.frost)assert.ok(n.left>=image.right+32 || n.left+n.size<=image.left-32)
      }
    }
  }
  assert.equal(placeNote(900,{left:90,right:580}).frost,false)
})

test('object-fit contain rejects side and top letterboxes and both exclusive boundaries', () => {
  const rect = { left: 5, top: 10, width: 400, height: 400 }
  assert.equal(video.mapPoint(rect,200,400,104.99,10), null)
  assert.deepEqual(video.mapPoint(rect,200,400,105,10), {x:0,y:0,width:200,height:400})
  assert.equal(video.mapPoint(rect,200,400,305,409), null)
  assert.equal(video.mapPoint(rect,400,200,14,109), null)
  assert.equal(video.mapPoint(rect,400,200,14,310), null)
  assert.equal(video.mapPoint(rect,0,200,14,120), null)
  assert.equal(video.mapPoint(rect,400,200,NaN,110), null)
  assert.deepEqual(video.mapPoint(rect,400,200,404.99,309.99), {x:399,y:199,width:400,height:200})
})

test('only an exact device-pixel match may shrink the video buffer', () => {
  for(const dpr of [1,1.25,1.5,1.75,2]){
    const box = {inlineSize:360*dpr,blockSize:640*dpr}
    assert.deepEqual(video.rasterSize(1080,1920,box),[box.inlineSize,box.blockSize])
    assert.deepEqual(video.rasterSize(360,640,box),[360,640])
  }
  for(const dims of [[500,888],[423,751],[0,0],[-9,-16],[360.45,640.8],[1920,1080],[1170,2080]]){
    assert.deepEqual(video.rasterSize(1080,1920,{inlineSize:dims[0],blockSize:dims[1]}),[1080,1920])
  }
  assert.deepEqual(video.rasterSize(1080,1920),[1080,1920])
  assert.deepEqual(video.rasterSize(2400,1080,{inlineSize:1200,blockSize:540}),[1200,540])
})

test('pointer coordinates always refer to source pixels, even with a smaller backing store', async () => {
  const {ui,state,poll}=await session()
  const rect={left:0,top:0,width:360,height:640}
  const hd={...frame,width:1080,height:1920,generation:2}
  ui.paint(hd)
  assert.equal(ui.screenPoint(rect,180,320),null)
  await flush()
  state.surfaces[0].video=hd
  await poll()
  assert.deepEqual(ui.screenPoint(rect,180,320),{x:540,y:960,width:1080,height:1920})
  assert.deepEqual(ui.screenPoint(rect,359.9,639.9),{x:1079,y:1919,width:1080,height:1920})
  assert.equal(ui.screenPoint(rect,360,1),null)
  ui.paint()
  assert.equal(ui.screenPoint(rect,1,1),null)
})

function packet(sequence=7) {
  const bytes = new Uint8Array(40)
  const view = new DataView(bytes.buffer)
  bytes.set([78,87,86,49,1,3,0,32])
  view.setUint32(8,1)
  view.setUint32(12,sequence)
  view.setBigUint64(16,2n ** 57n + BigInt(sequence))
  view.setUint16(24,360)
  view.setUint16(26,640)
  bytes.set([0,0,0,1,103,100,0,31],32)
  return bytes
}

test('NWV1 preserves 64-bit PTS and validates flags, magic, sizes, dimensions and generation', () => {
  const valid=video.parseFrame(packet().buffer)
  assert.equal(valid.pts,2n ** 57n + 7n)
  assert.equal(video.codecString(valid),'avc1.64001F')
  for (const [offset,value] of [[0,0],[4,3],[5,2],[5,4],[7,33],[11,0],[24,255],[26,255]]) {
    const bad=packet()
    bad[offset]=value
    assert.throws(()=>video.parseFrame(bad.buffer),/invalid_video/)
  }
  assert.throws(()=>video.parseFrame(packet().slice(0,32).buffer),/invalid_video/)
})

test('video ack order, broken-chain resync, close during decode, and late frame release', async () => {
  environment()
  const sent = []
  let ws, decoder, clears=0, drawn=0, returned=0
  globalThis.WebSocket = class {
    static OPEN = 1
    readyState = 1
    constructor(url){ assert.equal(url,'ws://127.0.0.1:3141/v1/video'); ws=this }
    send(msg){ sent.push(JSON.parse(msg)) }
    close(){ this.readyState=3 }
  }
  globalThis.EncodedVideoChunk = class { constructor(x){Object.assign(this,x)} }
  globalThis.VideoDecoder = class {
    static async isConfigSupported(){ return {supported:true} }
    constructor(options){ decoder=this; this.events=options; this.decodeQueueSize=0 }
    configure(config){ assert.equal(config.hardwareAcceleration,'prefer-hardware'); assert.ok(config.optimizeForLatency) }
    decode(chunk){ this.chunk=chunk }
    close(){ this.state='closed' }
    release(){
      this.events.output({ timestamp:this.chunk.timestamp, displayWidth:360, displayHeight:640, close(){returned++} })
    }
  }
  const canvas = Object.assign(new EventTarget(), {
    getContext(){return {drawImage(){drawn++},clearRect(){clears++}}}
  })
  const view=video.mirror({canvas,port:3141,ticket:'x'.repeat(32)})
  ws.onopen()
  ws.onmessage({data:JSON.stringify({type:'hello',protocol:'NWV1',stream:'s'})})
  ws.onmessage({data:packet(7).buffer})
  await flush()
  decoder.release()
  const broken=packet(9)
  broken[5]=0
  ws.onmessage({data:broken.buffer})
  await flush()
  assert.deepEqual(sent.slice(1).map(x=>x.op),['ack','ack','resync'])
  assert.deepEqual(sent.slice(1,3).map(x=>x.sequence),[7,9])
  ws.onmessage({data:packet(12).buffer})
  await flush()
  view.close()
  view.close()
  decoder.release()
  assert.equal(returned,2)
  assert.equal(drawn,1)
  assert.ok(clears>=3)
  assert.equal(view.metrics().outstanding,0)
  assert.equal(ws.readyState,3)
})

test('a live D3D pipeline absorbs an ACK burst but recovers from queue and output stalls', async () => {
  environment()
  let ws, decoder, submitted=0, released=0
  const sent=[]
  globalThis.WebSocket=class {
    static OPEN=1
    readyState=1
    constructor(){ws=this}
    send(msg){sent.push(JSON.parse(msg))}
    close(){this.readyState=3}
  }
  globalThis.EncodedVideoChunk=class {constructor(x){Object.assign(this,x)}}
  globalThis.VideoDecoder=class {
    static async isConfigSupported(){return {supported:true}}
    constructor(events){decoder=this;this.events=events;this.decodeQueueSize=0;this.timestamps=[]}
    configure(){}
    decode(chunk){this.timestamps.push(chunk.timestamp);this.decodeQueueSize++;submitted++}
    close(){this.state='closed'}
    output(){
      this.decodeQueueSize--
      this.events.output({timestamp:this.timestamps.shift(),displayWidth:360,displayHeight:640,close(){released++}})
    }
  }
  const canvas=Object.assign(new EventTarget(),{
    getContext(){return {drawImage(){},clearRect(){}}}
  })
  const view=video.mirror({canvas,port:3141,ticket:'x'.repeat(32)})
  ws.onopen()
  ws.onmessage({data:JSON.stringify({type:'hello',protocol:'NWV1',stream:'s'})})
  function delta(seq){
    const bytes=packet(seq)
    bytes[5]=0
    ws.onmessage({data:bytes.buffer})
  }
  ws.onmessage({data:packet(1).buffer})
  await flush()
  decoder.output()
  const first=decoder
  for(let i=2;i<=9;i++)delta(i)
  await flush()
  assert.equal(view.metrics().queued,8)
  assert.equal(view.metrics().resyncs,0)
  assert.equal(view.metrics().acknowledged,9)
  for(let i=0;i<8;i++)decoder.output()
  assert.equal(view.metrics().painted,9)
  assert.equal(released,9)
  for(let i=10;i<=19;i++)delta(i)
  await flush()
  assert.equal(first.state,'closed')
  assert.equal(submitted,17)
  assert.equal(view.metrics().resyncs,1)
  assert.equal(view.metrics().acknowledged,19)
  assert.deepEqual(sent.slice(-3).map(x=>x.op),['ack','resync','ack'])

  ws.onmessage({data:packet(20).buffer})
  await flush()
  decoder.output()
  for(let i=21;i<=33;i++){
    decoder.decodeQueueSize=0 // Driver accepts submissions but emits no more pictures.
    delta(i)
    await flush()
  }
  assert.equal(view.metrics().resyncs,2)
  assert.equal(decoder.state,'closed')
  assert.equal(view.metrics().acknowledged,33)
  ws.onmessage({data:packet(34).buffer})
  await flush()
  decoder.output()
  assert.equal(view.metrics().painted,11)
  view.close()
})

test('a static screen refits once after a DPI change, preserving pixels and cancelling on close', async t => {
  const {win}=environment()
  const sent=[], timers=new Map(), resets=[]
  let now=100, next=0, ws, decoder, observe, disconnected=false, cleared=0, closed=0
  const original={ResizeObserver:globalThis.ResizeObserver,devicePixelRatio:globalThis.devicePixelRatio}
  t.after(()=>Object.assign(globalThis,original))
  t.mock.method(performance,'now',()=>now)
  win.setTimeout=(fn,ms)=>{timers.set(++next,{fn,at:now+ms});return next}
  win.clearTimeout=id=>timers.delete(id)
  function elapse(ms){
    now+=ms
    for(const [id,job] of timers)if(job.at<=now){timers.delete(id);job.fn()}
  }
  globalThis.ResizeObserver=class {
    constructor(f){observe=f}
    observe(){}
    disconnect(){disconnected=true}
  }
  function zoom(dpr){
    globalThis.devicePixelRatio=dpr
    observe([{contentRect:{width:180,height:320},
      devicePixelContentBoxSize:[{inlineSize:180*dpr,blockSize:320*dpr}]}])
  }
  globalThis.WebSocket=class {
    static OPEN=1
    readyState=1
    constructor(){ws=this}
    send(msg){sent.push(JSON.parse(msg))}
    close(){this.readyState=3}
  }
  globalThis.EncodedVideoChunk=class {constructor(x){Object.assign(this,x)}}
  globalThis.VideoDecoder=class {
    static async isConfigSupported(){return {supported:true}}
    constructor(events){decoder=this;this.events=events;this.decodeQueueSize=0}
    configure(){}
    decode(chunk){this.chunk=chunk}
    close(){this.state='closed'}
    output(){this.events.output({timestamp:this.chunk.timestamp,displayWidth:360,displayHeight:640,close(){closed++}})}
  }
  const canvas=Object.assign(new EventTarget(),{
    getContext(){return {drawImage(){},clearRect(){cleared++}}}
  })
  const view=video.mirror({canvas,port:3141,ticket:'x'.repeat(32),fitDisplay:true,
    onState:e=>{if(e.type==='reset')resets.push(e.generation)}})
  const size=()=>[canvas.width,canvas.height]
  const requests=()=>sent.filter(v=>v.op==='resync').length
  ws.onopen()
  ws.onmessage({data:JSON.stringify({type:'hello',protocol:'NWV1',stream:'s'})})
  zoom(1)
  ws.onmessage({data:packet().buffer})
  await flush()
  decoder.output()
  assert.deepEqual(size(),[180,320])
  const before=cleared
  zoom(1.5)
  elapse(100)
  zoom(2)
  elapse(1100)
  assert.equal(requests(),0)
  elapse(1500)
  assert.equal(requests(),1)
  assert.equal(timers.size,0)
  assert.deepEqual(size(),[180,320])
  ws.onmessage({data:packet().buffer}) // latest IDR can safely seed this subscription
  await flush()
  assert.deepEqual(resets,[1])
  assert.equal(cleared,before)
  decoder.output()
  assert.deepEqual(size(),[360,640])
  zoom(1.5)
  elapse(250)
  const delta=packet(8)
  delta[5]=0
  ws.onmessage({data:delta.buffer})
  await flush()
  decoder.output()
  assert.deepEqual(size(),[270,480])
  elapse(2000)
  assert.equal(requests(),1)
  zoom(2)
  elapse(2000)
  assert.equal(requests(),2)
  const rotated=packet(9)
  new DataView(rotated.buffer).setUint32(8,2)
  ws.onmessage({data:rotated.buffer})
  await flush()
  assert.deepEqual(resets,[1,2])
  assert.ok(cleared>before)
  decoder.output()
  zoom(1)
  view.close()
  assert.ok(disconnected)
  assert.equal(closed,4)
  assert.equal(timers.size,0)
  assert.deepEqual(size(),[1,1])
  assert.equal(view.metrics().sourceWidth,0)
  assert.equal(view.metrics().sourceHeight,0)
})

test('a new generation can paint before status, but cannot accept input until status agrees', async () => {
  const {ui,state,poll}=await session()
  const next={...frame,generation:2}
  const old=ui.get()
  ui.paint(next)
  assert.notEqual(ui.get(),old)
  assert.equal(ui.get().presented,false)
  assert.equal(ui.context(),undefined)
  await flush()
  state.surfaces[0].video=next
  await poll()
  assert.ok(ui.get().presented)
  assert.equal(ui.context().generation,2)
  state.surfaces[0].video={...next,generation:3}
  await poll()
  assert.equal(ui.get().presented,false)
  assert.equal(ui.context(),undefined)
})

test('a delayed rotation status must not erase a newer static first frame', async () => {
  const {ui,state,poll}=await session()
  const newest={...frame,generation:3}
  ui.paint(newest)
  await flush()
  state.surfaces[0].video={...frame,generation:2,width:640,height:360}
  await poll()
  assert.equal(ui.get().presented,false)
  assert.equal(ui.context(),undefined)
  state.surfaces[0].video=newest
  await poll()
  assert.ok(ui.get().presented)
  assert.equal(ui.context().generation,3)
  state.surfaces[0].video={...frame,generation:4}
  await poll()
  state.surfaces[0].video=newest
  await poll()
  assert.equal(ui.context(),undefined)
})

test('bounded contact sends first and last moves and one UP even during a slow dispatch', async () => {
  const {ui,calls}=await session()
  assert.ok(ui.beginContact(point))
  for(let x=11;x<=200;x++)ui.moveContact({...point,x})
  ui.moveContact({...point,x:201},true)
  await flush()
  assert.deepEqual(calls.map(c=>c.arguments.phase),['down','move','move','up'])
  assert.deepEqual(calls.map(c=>c.arguments.x),[8,11,200,201])
  assert.equal(new Set(calls.map(c=>c.arguments.id)).size,1)
  assert.equal(ui.inputTimes().count,4)
})

test('on blur send CANCEL to the original pane and discard pending moves', async () => {
  const {ui,calls,win}=await session()
  ui.beginContact(point)
  ui.moveContact({...point,x:9})
  win.dispatchEvent(new Event('blur'))
  ui.moveContact(point,true)
  await flush()
  assert.deepEqual(calls.map(c=>[c.arguments.phase,c.arguments.pane]),[['down','this-pane'],['cancel','this-pane']])
})

async function waitingUp(delayed='up'){
  const ctx=await session()
  const {ui,state,win,poll}=ctx
  Object.assign(state.surfaces[0],{route:'usb',busy:false,human:false,display:3})
  await poll()
  const editor=Object.assign(new EventTarget(),{isConnected:true,readOnly:false})
  document.activeElement=editor
  document.hasFocus=()=>true
  let reply,expire
  const schedule=win.setTimeout
  win.setTimeout=(fn,ms)=>{
    if(ms>0&&ms<=1000&&fn.name!=='poll')expire=fn
    return schedule(fn,ms)
  }
  ctx.override=req=>req.arguments?.phase===delayed?
    new Promise(resolve=>{reply=resolve}):{dispatched:true}
  assert.ok(ui.beginContact(point))
  ui.moveContact(point,true)
  await flush()
  assert.equal(typeof reply,'function')
  return Object.assign(ctx,{editor,reply,expire:()=>expire()})
}

test('typing behind UP commits in order, bound to the original contact for the whole burst',async()=>{
  const ctx=await waitingUp()
  const {ui,editor,calls,reply}=ctx
  let finish
  ctx.override=req=>req.action==='text'&&!finish?new Promise(resolve=>{finish=resolve}):{dispatched:true}
  ui.sendText('你',editor)
  ui.keypress('space',editor)
  ui.input({action:'shortcut',arguments:{name:'newline'}},editor)
  await flush()
  assert.deepEqual(calls.map(c=>c.arguments.phase),['down','up'])
  reply({dispatched:true})
  await flush()
  ui.sendText('好',editor)
  assert.deepEqual(calls.slice(2).map(c=>c.action),['text'])
  finish({dispatched:true})
  await flush()
  ui.keypress('delete',editor)
  await flush()
  assert.deepEqual(calls.slice(2).map(c=>c.arguments.text??c.arguments.name),['你','space','newline','好','delete'])
  for(const key of calls.slice(2)){
    assert.equal(key.after_touch,calls[0].arguments.id)
    assert.deepEqual([key.device,key.virtual,key.stream,key.generation,key.epoch],['demo-1',true,'cur',1,1])
  }
  assert.ok(ui.beginContact(point))
  ui.cancelContact()
})

test('cancelled, expired, unfocused or rebound UP never releases pending keys',async()=>{
  for(const reason of ['cancel','timeout','blur','focus','hidden','detached','readonly','pane',
    'epoch','display','route','stream','generation','approval','busy','touch','blocked','drawer','window']){
    const {ui,editor,reply,calls,state,poll,win,expire}=await waitingUp()
    ui.sendText('待确认',editor)
    ui.keypress('enter',editor)
    const s=state.surfaces[0]
    switch(reason){
      case 'cancel':ui.cancelContact();break
      case 'timeout':expire();break
      case 'blur':editor.dispatchEvent(new Event('blur'));document.activeElement=editor;break
      case 'focus':document.hasFocus=()=>false;break
      case 'hidden':document.hidden=true;document.dispatchEvent(new Event('visibilitychange'));break
      case 'detached':editor.isConnected=false;break
      case 'readonly':editor.readOnly=true;break
      case 'pane':state.panes[0].pane='other';break
      case 'epoch':s.epoch++;break
      case 'display':s.display++;break
      case 'route':s.route='wifi';break
      case 'stream':s.video={...frame,stream:'other'};break
      case 'generation':ui.paint({...frame,generation:2});break
      case 'approval':state.pending=[{...target,id:'review'}];break
      case 'busy':s.busy=true;break
      case 'touch':s.capabilities.touch=false;break
      case 'blocked':s.capabilities.control='blocked';break
      case 'drawer':ui.sheet('apps');ui.sheet('');break
      case 'window':win.dispatchEvent(new Event('blur'));break
    }
    await poll()
    reply({dispatched:true})
    await flush()
    assert.deepEqual(calls.map(c=>c.arguments.phase),['down','up'],reason)
    assert.doesNotMatch(JSON.stringify(ui.get()),/待确认/)
  }
})

test('an intercepted DOWN or unknown UP cannot replay the touch or bridge typing',async()=>{
  for(const [phase,result] of [['down',{error:'auto_takeover'}],['up',{}],
    ['up',{dispatched:false}],['up',{error:'target_changed'}],['up',{error:'stale_touch'}]]){
    const {ui,editor,calls,reply}=await waitingUp(phase)
    ui.sendText('x',editor)
    ui.keypress('enter',editor)
    reply(result)
    await flush()
    assert.deepEqual(calls.map(c=>c.arguments.phase),phase==='down'?['down']:['down','up'])
    assert.ok(ui.get().notice)
  }
})

test('a failed or expired first guarded key never releases the remaining keys',async()=>{
  for(const outcome of ['changed','unknown','timeout','blur']){
    const ctx=await waitingUp()
    const {ui,editor,calls,reply,expire}=ctx
    let finish
    ctx.override=()=>new Promise(resolve=>{finish=resolve})
    ui.sendText('x',editor)
    ui.keypress('enter',editor)
    reply({dispatched:true})
    await flush()
    if(outcome==='timeout')expire()
    if(outcome==='blur')editor.dispatchEvent(new Event('blur'))
    finish(outcome==='changed'?{error:'target_changed'}:outcome==='unknown'?{}:{dispatched:true})
    await flush()
    if(outcome==='changed'||outcome==='unknown'){
      ui.sendText('y',editor)
      await flush()
    }
    assert.deepEqual(calls.map(c=>c.action),['touch','touch','text'])
    assert.equal(calls[2].after_touch,calls[0].arguments.id)
    assert.ok(ui.get().notice)
  }
})

test('a late old UP cannot release or cancel typing for a new editor click',async()=>{
  const ctx=await waitingUp()
  const {ui,calls,editor,reply}=ctx
  ui.sendText('old',editor)
  ui.cancelContact()
  let newer
  ctx.override=req=>req.arguments.phase==='up'?new Promise(resolve=>{newer=resolve}):{dispatched:true}
  assert.ok(ui.beginContact(point))
  ui.moveContact(point,true)
  ui.sendText('new',editor)
  await flush()
  reply({dispatched:true})
  await flush()
  assert.deepEqual(calls.map(c=>c.arguments.phase),['down','up','down','up'])
  newer({dispatched:true})
  await flush()
  assert.equal(calls.length,5)
  assert.equal(calls[4].after_touch,calls[2].arguments.id)
  assert.notEqual(calls[4].after_touch,calls[0].arguments.id)
  assert.equal(calls[4].arguments.text,'new')
})

test('no pointer, clipboard or unrelated key joins a pending release',async()=>{
  for(const operation of ['paste','copy','tap','swipe','home','other-editor','overflow','another-press']){
    const {ui,editor,calls,reply}=await waitingUp()
    ui.sendText('x',editor)
    switch(operation){
      case 'paste':case 'copy':ui.input(operation);break
      case 'tap':ui.input({action:'tap',arguments:{...point,ms:35}});break
      case 'swipe':ui.input({action:'swipe',arguments:{...point,x2:45,y2:150,ms:80}});break
      case 'home':ui.keypress('home');break
      case 'other-editor':ui.sendText('y',new EventTarget());break
      case 'overflow':for(let i=0;i<12;i++)ui.keypress('enter',editor);break
      case 'another-press':assert.equal(ui.beginContact(point),false);break
    }
    reply({dispatched:true})
    await flush()
    assert.deepEqual(calls.map(c=>c.arguments.phase),['down','up'],operation)
  }
})

test('clipboard serialization rejects a concurrent paste, drops Enter after failure', async () => {
  const ctx=await session()
  const {ui,calls}=ctx
  ctx.override = req=>req.op==='paste'?{error:'clipboard_stale'}:{copied:true}
  ui.input({action:'shortcut',arguments:{name:'select_all'}})
  ui.input('copy')
  ui.input('paste')
  await flush()
  assert.deepEqual(calls.map(c=>c.op),['input','copy'])
  ui.input('paste')
  ui.keypress('enter')
  await flush()
  assert.deepEqual(calls.map(c=>c.op),['input','copy','paste'])
  assert.ok(!('text' in calls[2]))
})

test('one decision per current request, no implicit approval of the next item', async () => {
  const {ui,calls,state,poll}=await session()
  const a={id:'first',device:target.device},b={...a,id:'second'}
  state.pending=[a,b]
  await poll()
  assert.equal(ui.context(),undefined)
  await Promise.all([ui.decide(b,true),ui.decide(a,false),ui.decide(a,true)])
  await flush()
  assert.deepEqual(calls,[{op:'decide',device:target.device,id:'first',allow:false}])
})

test('pinning preserves the page and the current drawer',async()=>{
  const ctx=await session()
  ctx.override=()=>({studio:true,pinned:true,demo:false})
  await ctx.ui.navigate('pair')
  await ctx.ui.windowOp('pin')
  assert.equal(ctx.ui.get().page,'pair')
  await ctx.ui.navigate('overview')
  ctx.ui.sheet('connect')
  await ctx.ui.windowOp('pin')
  assert.equal(ctx.ui.get().sheet,'connect')
})

test('idle direct input and automatic handoff discard the triggering press',async()=>{
  const ctx=await session()
  const {state,ui,calls,poll}=ctx
  const live=state.surfaces[0]
  Object.assign(live,{human:false,busy:false})
  state.handoffs=[]
  await poll()
  assert.equal(ui.takeOnPress(),false)
  assert.equal(ui.showPets(ui.get()),false)
  ui.input({action:'tap',arguments:{...point,ms:35}})
  await flush()
  assert.deepEqual(calls.map(c=>c.op),['input'])
  state.agents=[{...target,phase:'working'}]
  live.busy=true
  await poll()
  assert.ok(ui.showPets(ui.get()))
  let confirm
  ctx.override=req=>req.op==='intercept'?new Promise(resolve=>{confirm=resolve}):{dispatched:true}
  assert.equal(ui.context(),undefined)
  assert.equal(ui.takeOnPress(),true)
  assert.equal(ui.takeOnPress(),true)
  assert.deepEqual(calls.map(c=>c.op),['input','intercept'])
  assert.deepEqual(calls[1],{op:'intercept',...target,stream:'cur',generation:frame.generation,epoch:1})
  Object.assign(live,{human:true,epoch:2})
  confirm({human:true,epoch:2,busy:true,takeover_seq:2})
  await flush()
  assert.deepEqual(calls.map(c=>c.op),['input','intercept'])
  assert.equal(ui.takeOnPress(),false)
  ui.input({action:'tap',arguments:{...point,ms:35}})
  await flush()
  assert.deepEqual(calls.map(c=>c.op),['input','intercept','input'])
  assert.equal(calls[2].epoch,2)
  live.busy=false
  state.agents=[{...target,phase:'done'}]
  await poll()
  assert.equal(ui.showPets(ui.get()),false)
})

test('a queued paste never follows the user to a different device, stream or editor',async()=>{
  const ctx=await session()
  const {state,ui,calls,poll}=ctx
  const other={device:'demo-2',virtual:true}
  const next={...frame,stream:'separate'}
  state.panes.push({...other,pane:'other-pane'})
  state.surfaces.push({...state.surfaces[0],...other,video:next})
  await poll()
  let resolve
  ctx.override=()=>new Promise(r=>{resolve=r})
  ui.sendText('中文')
  await flush()
  ui.input('paste')
  ui.input({action:'shortcut',arguments:{name:'newline'}})
  ui.select(other)
  ui.paint(next)
  resolve({dispatched:true})
  await flush()
  assert.deepEqual(calls.map(c=>[c.device,c.op]),[['demo-1','input']])
  ctx.override=()=>({dispatched:true})
  ui.input('paste')
  await flush()
  assert.equal(calls.length,2)
  assert.deepEqual([calls[1].device,calls[1].stream,calls[1].op],['demo-2','separate','paste'])
})

test('a peer window commits the takeover epoch before the next press and discards stale updates',async()=>{
  const {win,state,ui,poll,calls}=await session()
  const live=state.surfaces[0]
  Object.assign(live,{human:false,busy:true})
  await poll()
  const peer=(epoch,human)=>win.dispatchEvent(new CustomEvent('naiwa-peer',{detail:{
    device:target.device,authority:{human,epoch,busy:true,takeover_seq:epoch}}}))
  Object.assign(live,{human:true,epoch:3,takeover_seq:3})
  peer(3,true)
  assert.equal(ui.context().epoch,3)
  peer(2,false)
  assert.equal(ui.context().epoch,3)
  assert.equal(ui.takeOnPress(),false)
  ui.input({action:'tap',arguments:{...point,ms:35}})
  await flush()
  assert.deepEqual(calls.map(c=>[c.op,c.epoch]),[['input',3]])
})

for(const peer of [false,true])test('an earlier resume cannot outlive '+(peer?'a peer':'a local')+' F8',async()=>{
  const ctx=await session()
  const {ui,state,calls,win}=ctx
  const observed=ui.get().snapshot
  let complete
  const held={human:true,busy:true,epoch:3,takeover_seq:2}
  ctx.override=req=>{
    if(req.op==='resume')return new Promise(resolve=>{complete=resolve})
    return held
  }
  const pending=ui.resume(target.device,observed)
  assert.deepEqual(calls,[{op:'resume',device:target.device,takeover_seq:1}])
  Object.assign(state.surfaces[0],held)
  if(peer)win.dispatchEvent(new CustomEvent('naiwa-peer',{detail:{device:target.device,authority:held}}))
  else await ui.emergencyStop()
  complete({human:false,busy:true,epoch:2,takeover_seq:1})
  await pending
  await flush()
  assert.equal(ui.get().surface.human,true)
  assert.equal(ui.get().surface.takeover_seq,2)
  assert.doesNotMatch(ui.get().notice,/已交还|已结束/)
  ctx.override=()=>({error:'stale_takeover'})
  await ui.resume(target.device,observed)
  assert.equal(calls.at(-1).takeover_seq,1)
  assert.match(ui.get().notice,/已再次接管/)
  assert.equal(calls.filter(c=>c.op==='resume').length,2)
  await ui.resume(target.device,ui.get().snapshot)
  assert.equal(calls.at(-1).takeover_seq,2)
})

test('a detached handoff can only resume with the sequence on its own row',async()=>{
  const ctx=await session()
  const {ui,state,calls,poll}=ctx
  state.surfaces=[]
  state.panes=[]
  state.handoff_controls=[{device:'other',takeover_seq:7}]
  await poll()
  await ui.resume(target.device,ui.get().snapshot)
  assert.equal(calls.length,0)
  state.handoff_controls.push({device:target.device,takeover_seq:9})
  await flush()
  await poll()
  ctx.override=()=>({human:false,busy:false,epoch:17,takeover_seq:9})
  await ui.resume(target.device,ui.get().snapshot)
  assert.deepEqual(calls,[{op:'resume',device:target.device,takeover_seq:9}])
})

test('when a busy screen turns idle the intercepted gesture cannot turn into a click',async()=>{
  const ctx=await session()
  const {ui,state,poll,calls}=ctx
  const live=state.surfaces[0]
  Object.assign(live,{busy:true,human:false})
  await poll()
  ctx.override=()=>Object.assign(live,{human:false,busy:false,epoch:2})
  assert.ok(ui.takeOnPress())
  await flush()
  assert.deepEqual(calls.map(c=>c.op),['intercept'])
  assert.equal(ui.takeOnPress(),false)
  assert.equal(ui.context()?.epoch,2)
  assert.doesNotMatch(ui.get().notice,/已暂停/)
})

test('F8 immediately takes over the current device even when a decision response is pending',async()=>{
  const ctx=await session()
  const {ui,state,poll,calls}=ctx
  const q={...target,current:true,display:1,id:'pending',package:'org.example.reader'}
  const live=state.surfaces[0]
  Object.assign(live,{human:false,busy:true,display:1})
  state.pending=[q]
  await poll()
  let answer
  ctx.override=req=>{
    if(req.op==='decide')return new Promise(resolve=>{answer=resolve})
    state.pending=[]
    return Object.assign(live,{human:true,busy:true,epoch:2,takeover_seq:2})
  }
  const decision=ui.decide(q,false)
  const stop=ui.emergencyStop()
  assert.deepEqual(calls.map(r=>r.op),['decide','takeover'])
  assert.equal(calls[1].device,q.device)
  await stop
  await flush()
  assert.equal(ui.context()?.epoch,2)
  answer({accepted:true})
  await decision
  assert.match(ui.get().notice,/已接管/)
})

test('a child review can be located or denied from main, never approved or auto-opened there',async()=>{
  const ctx=await session()
  const {ui,state,poll,calls}=ctx
  const child={device:target.device,virtual:true}
  const q={...child,current:true,display:5,id:'child-review',package:'org.example.reader'}
  state.surfaces[0].virtual=state.panes[0].virtual=false
  ui.select({...child,virtual:false})
  state.surfaces.push({...child,online:true,display:5,child:true,video:{...frame,stream:'child'}})
  state.pending=[q]
  await poll()
  await ui.decide(q,true)
  await ui.revealRequest()
  await flush()
  assert.deepEqual(calls,[{op:'show_review',device:child.device,id:q.id}])
  ctx.override=()=>({human:true,busy:true,epoch:2,takeover_seq:2})
  await ui.transfer(q.device,true)
  assert.equal(ui.get().target.virtual,false)
  assert.equal(ui.get().pane.pane,'this-pane')
  ctx.override=()=>({accepted:true})
  await ui.decide(q,false)
  assert.equal(calls.at(-1).allow,false)
})

test('wireless stop never migrates to a different pane or an occupied route',async()=>{
  const ctx=await session()
  const {ui,state,poll,calls}=ctx
  const live=state.surfaces[0]
  Object.assign(live,{route:'usb',owners:1,busy:false})
  await poll()
  assert.equal(ui.wirelessReview(),undefined)
  live.route='wifi'
  await poll()
  const review=ui.wirelessReview()
  assert.equal(review.pane,'this-pane')
  for(const patch of [{route:'secure'},{owners:2},{busy:true},{epoch:2}]){
    Object.assign(live,{route:'wifi',owners:1,busy:false,epoch:1},patch)
    await poll()
    await ui.release(ui.get().pane,review)
    assert.equal(calls.length,0)
  }
  live.epoch=1
  state.panes[0].pane='replacement'
  await poll()
  await ui.release(ui.get().pane,review)
  assert.equal(calls.length,0)
  ctx.override=()=>({closed:true})
  await ui.release(ui.get().pane)
  assert.deepEqual(calls,[{op:'close',pane:'replacement'}])
})

test('explicit wireless revocation sends one request even when its outcome is uncertain',async()=>{
  for(const [route,stopping] of [['secure',true],['wifi',true],['secure',false]]){
    const ctx=await session()
    const {ui,state,poll,calls}=ctx
    Object.assign(state.surfaces[0],{route,busy:false,owners:1,capabilities:{control:'blocked'}})
    await poll()
    const review=ui.wirelessReview()
    ctx.override=()=>{
      state.surfaces=[];state.panes=[]
      return {closed:true,stopping}
    }
    const pane=ui.get().pane
    await Promise.all([ui.release(pane,review),ui.release(pane,review)])
    await flush()
    assert.deepEqual(calls,[{op:'stop_wireless',...review,confirmed:true}])
    assert.equal(ui.get().pane,undefined)
    assert.match(ui.get().notice,stopping?/配对保留/:/未确认/)
  }
})

test('a read-only Companion may transfer files but cannot send input',async()=>{
  const ctx=await session()
  const {ui,state,poll,calls}=ctx
  ctx.override=()=>({bytes:32})
  state.surfaces[0].route='secure'
  state.surfaces[0].capabilities={files:true,control:'blocked'}
  await poll()
  ui.sendText('测试')
  assert.equal(calls.length,0)
  assert.match(ui.get().notice,/操控/)
  assert.ok(ui.context())
  await ui.transferFile(true)
  assert.deepEqual(calls.map(c=>c.op),['file_push'])
  assert.equal(ui.get().notice,'已发送 · 32 B')
})

test('a non-verifiable text response cancels queued Enter and does not attempt to type twice',async()=>{
  const ctx=await session()
  const {ui,calls}=ctx
  ctx.override=()=>{throw Error('input_unverified')}
  ui.sendText('测试')
  ui.keypress('enter')
  await flush()
  assert.deepEqual(calls.map(c=>c.action),['text'])
  assert.match(ui.get().notice,/未核实输入/)
})

test('independent application reserves the child display and cannot redirect the main screen', async()=>{
  const ctx=await session()
  const {state,ui,calls,poll}=ctx
  state.panes[0].virtual=state.surfaces[0].virtual=false
  state.panes[0].pane='main'
  state.surfaces[0].human=false
  state.surfaces[0].busy=false
  ui.select({...target,virtual:false})
  await poll()
  ui.paint(frame)
  ctx.override=()=>({...target,pane:'child'})
  await ui.openApp('org.example.calculator')
  await flush()
  assert.deepEqual(calls.map(c=>c.op),['open_app'])
  assert.equal(calls[0].virtual,false)
  state.surfaces.push({...target,child:true,video:{...frame,stream:'child'}})
  await poll()
  ui.select(target)
  assert.equal(ui.get().target.virtual,false)
  assert.equal(ui.get().pane.pane,'main')
  assert.match(ui.get().notice,/独立屏已被占用/)
  assert.equal(ui.context().stream,'cur')
})

test('approval checks live display and stream, mismatch blocks only allowance', async()=>{
  const ctx=await session()
  const {state,ui,calls,poll}=ctx
  const q={...target,current:true,display:3,id:'old',package:'org.example.notes'}
  state.pending=[q]
  state.surfaces[0].display=3
  await poll()
  assert.equal(ui.reviewMatches(q),true)
  assert.equal(ui.reviewMatches({...q,current:false}),false)
  assert.equal(ui.reviewMatches({...q,display:0}),false)
  ui.paint({...frame,generation:2})
  assert.equal(ui.get().presented,false)
  assert.equal(ui.reviewMatches(q),false)
  await ui.decide(q,true)
  await flush()
  assert.equal(calls.length,0)
  ctx.override=()=>({accepted:true})
  await ui.decide(q,false)
  assert.deepEqual(calls,[{op:'decide',device:target.device,id:q.id,allow:false}])
  assert.match(ui.get().notice,/已拒绝/)
})

test('columns preserve a 560px stage, clamp the inspector, and reserve both safe edges', async()=>{
  const {columns}=await controller('workspace')
  for(const w of [900,932,990,1115,1116,1320,1600]){
    for(const desired of [0,304,360,502,NaN]){
      const {side,inspector,limit}=columns(w,false,desired)
      assert.ok([0,56,240].includes(side))
      assert.ok(inspector>=300&&inspector<=limit&&limit<=400)
      assert.ok(w-16-side-inspector>=560)
    }
  }
  assert.equal(columns(1320,true,360).side,56)
  assert.equal(columns(1320,false,360).side,240)
  assert.equal(columns(1320,false,Infinity).inspector,360)
})

test('audit sampler keeps first, last, denial, recovery and handoff while limiting frame count',async()=>{
  const {replayFrames,reportSteps}=await controller('report')
  const rows=Array.from({length:1050},(_,i)=>{
    const cells=[i+1,'00:00:00','phone_step','点击',i===998?'已恢复':i===432?'人工接管':'已观察','—',i===2?'已拒绝':'—','12']
    return '<tr>'+cells.map(c=>'<td class="i" title="x">'+c+'</td>').join('')+'</tr>'
  })
  const parsed=reportSteps('<tbody>'+rows.join('')+'</tbody>')
  assert.equal(parsed.length,1024)
  const frames=replayFrames(parsed)
  assert.equal(frames.length,48)
  assert.equal(frames.at(0).number,'1')
  assert.equal(frames.at(-1).number,'1050')
  assert.equal(new Set(frames).size,48)
  assert.ok(frames.some(f=>f.decision==='已拒绝'&&f.number==='3'))
  assert.ok(frames.some(f=>f.outcome==='已恢复'))
  assert.ok(frames.some(f=>f.outcome==='人工接管'))
  assert.deepEqual(replayFrames([]),[])
  assert.throws(()=>replayFrames(parsed,49),/invalid_limit/)
  assert.deepEqual(reportSteps('<tbody><tr><img src=invalid></tr></tbody>'),[])
})


test('virtual launch failure keeps the drawer, never retries, explicit main view only opens a mirror',async()=>{
  const ctx=await session()
  const {ui,calls,state,poll}=ctx
  Object.assign(state.surfaces[0],{route:'usb',profile:'balanced',codec:'h264',fps:60,waiting_for_app:true})
  await poll()
  ui.sheet('apps')
  let done
  ctx.override=()=>new Promise(resolve=>done=resolve)
  const launch=ui.openApp('org.example.notes',false)
  await ui.openApp('org.example.notes',false)
  assert.equal(calls.length,1)
  assert.equal(calls[0].virtual,true)
  done({error:'package_active_on_another_display'})
  assert.match(await launch,/其他屏幕.*未启动/)
  assert.equal(ui.get().sheet,'apps')
  assert.equal(ui.get().target.virtual,true)
  assert.equal(calls.length,1)
  ctx.override=()=>({...target,virtual:false,pane:'main'})
  await ui.viewMain()
  assert.deepEqual(calls[1],{op:'open',options:{...target,virtual:false,route:'usb',profile:'balanced',codec:'h264',fps:60}})
  assert.equal(calls.length,2)
  assert.equal(ui.get().target.virtual,false)
})

test('no decoded picture after hello closes the subscription and surfaces a bounded error',async()=>{
  const {win}=environment()
  let socket
  const timers=new Map(),errors=[]
  win.setTimeout=(fn,ms)=>{timers.set(ms,fn);return ms}
  win.clearTimeout=id=>timers.delete(id)
  globalThis.WebSocket=class {
    static OPEN=1
    readyState=1
    constructor(){socket=this}
    send(){}
    close(){this.readyState=3}
  }
  globalThis.VideoDecoder=class {}
  globalThis.EncodedVideoChunk=class {}
  const canvas=Object.assign(new EventTarget(),{getContext(){return {clearRect(){}}}})
  video.mirror({canvas,port:3141,ticket:'x'.repeat(32),onError:e=>errors.push(e)})
  socket.onopen()
  socket.onmessage({data:JSON.stringify({type:'hello',protocol:'NWV1',stream:'s'})})
  await flush()
  assert.deepEqual([...timers.keys()],[8000])
  timers.get(8000)()
  assert.deepEqual(errors,['frame_timeout'])
  assert.equal(socket.readyState,3)
  assert.equal(timers.size,0)
})

test('diagnostics distinguish preflight, uncertain launch, missing frames and pairing steps',async()=>{
  const {message}=await controller('api')
  for(const [code,expected] of Object.entries({
    owner_keyboard_required:/自定义输入框.*NaiWa 电脑键盘.*手机上输入/,screen_protected:/受保护/,
    display_tasks_unverified:/未启动/,app_launch_unconfirmed:/不会重发/,frame_timeout:/重新订阅/,
    touch_unavailable:/触控/,separate_connect_port_on_same_phone_required:/配对端口/,
    wireless_identity_changed:/停止重连/,pairing_expired:/新配对码/,unmapped_private_error:/检查手机/
  })){
    assert.match(message(Error(code)),expected)
    assert.ok(!message(code).includes(code))
  }
})


test('F8 catches the sole occupied device before discovery without opening a mirror',async()=>{
  const {ui,calls,state,poll}=await session(true)
  assert.equal(ui.get().target,undefined)
  assert.equal(ui.agentScreens(ui.get()).length,1)
  assert.deepEqual(calls,[])
  state.surfaces.push({...state.surfaces[0],virtual:false})
  await poll()
  await ui.emergencyStop()
  assert.deepEqual(calls,[{op:'takeover',device:target.device}])
})

test('no guessed device or screen for a second phone or changed stream',async()=>{
  const {ui,calls,state,poll}=await session(true)
  const first=ui.agentScreens(ui.get())[0]
  state.surfaces.push({...state.surfaces[0],device:'second'})
  state.agents.push({...state.agents[0],device:'second'})
  await poll()
  await ui.emergencyStop()
  await ui.watchAgent(first)
  assert.deepEqual(calls,[])
  state.surfaces.pop()
  state.surfaces[0].video={...frame,stream:'next'}
  await poll()
  await ui.watchAgent(first)
  assert.deepEqual(calls,[])
  await ui.watchAgent(ui.agentScreens(ui.get())[0])
  assert.deepEqual(calls,[{op:'open',options:{...target,profile:'detail',route:'usb',codec:'h265',fps:90}}])
})

test('P0-02: background device B pending approval never interrupts active device A touch, wheel, or IME',async()=>{
  const ctx=await session()
  const {ui,state,calls,poll}=ctx
  const devA={device:'phone-A',virtual:false}
  const devB={device:'phone-B',virtual:false}
  const frameA={...point,stream:'stream-A',generation:1}
  state.panes=[{...devA,pane:'pane-A'}]
  state.handoffs=[]
  state.surfaces=[
    {...devA,route:'usb',profile:'balanced',codec:'h264',fps:60,display:0,online:true,epoch:1,takeover_seq:0,human:false,busy:false,owners:1,video:frameA,capabilities:{touch:true}},
    {...devB,route:'usb',profile:'balanced',codec:'h264',fps:60,display:0,online:true,epoch:1,takeover_seq:0,human:false,busy:true,owners:1,video:{...point,stream:'stream-B',generation:1}},
  ]
  state.agents=[{...devB,task:'task-B',client:'codex',phase:'approval_pending',action:'send',steps:2}]
  ui.select(devA)
  await poll()
  ui.paint(frameA)
  assert.equal(ui.get().target.device,'phone-A')
  assert.equal(ui.get().presented,true)

  // Start an active touch drag AND queued typing behind UP on Device A.
  const editor=Object.assign(new EventTarget(),{isConnected:true,readOnly:false})
  document.activeElement=editor
  document.hasFocus=()=>true
  let releaseUp
  ctx.override=req=>req.arguments?.phase==='up'?new Promise(resolve=>{releaseUp=resolve}):{dispatched:true}
  assert.equal(ui.beginContact(point),true)
  ui.moveContact({...point,x:24},true)
  ui.sendText('你好',editor)
  await flush()

  // Device B raises a pending approval while B has no local pane.
  const reqB={...devB,id:'req-B',task:'task-B',current:true,display:0,operation:'send',package:'com.chat',reason:'send',expires_in:30}
  state.pending=[reqB]
  await poll()

  // Device A MUST remain active, focused, presented, and uninterrupted.
  assert.equal(ui.get().target.device,'phone-A')
  assert.equal(ui.get().reviewing,undefined)
  assert.equal(ui.get().presented,true)
  assert.equal(ui.context()?.device,'phone-A')
  assert.equal(ui.emergencyDevice(ui.get()),'phone-A')
  assert.deepEqual(ui.backgroundPending(ui.get()).map(p=>p.id),['req-B'])

  // Pending UP + Chinese text commit cleanly to Device A (never cancelled!).
  releaseUp({dispatched:true})
  await flush()
  // Fresh touch, wheel swipe, and Chinese text on A all succeed while B stays pending.
  ctx.override=()=>({dispatched:true})
  assert.equal(ui.beginContact({...point,x:40}),true)
  ui.moveContact({...point,x:42},true)
  await flush()
  ui.sendText('世界')
  ui.input({action:'swipe',arguments:{...point,x2:8,y2:120,ms:115}})
  await flush()

  assert.ok(calls.every(c=>c.device==='phone-A'))
  assert.ok(calls.some(c=>c.action==='text'&&c.arguments.text==='你好'))
  assert.ok(calls.some(c=>c.action==='text'&&c.arguments.text==='世界'))
  assert.ok(calls.some(c=>c.action==='swipe'))
  assert.ok(!calls.some(c=>c.arguments?.phase==='cancel'))

  // Even when B also has an open pane in main, B's pending approval must NOT hijack view from A.
  state.panes.push({...devB,pane:'pane-B'})
  await poll()
  assert.equal(ui.get().target.device,'phone-A')
  assert.equal(ui.get().reviewing,undefined)
  assert.equal(ui.context()?.device,'phone-A')

  // Explicit user switch opens B's review and aligns F8 to B; deferring returns cleanly to A.
  ui.openReview(reqB)
  assert.equal(ui.get().target.device,'phone-B')
  assert.equal(ui.get().reviewing?.id,'req-B')
  assert.equal(ui.emergencyDevice(ui.get()),'phone-B')
  assert.equal(ui.canDeferReview(ui.get(),reqB),true)
  ui.deferReview()
  assert.equal(ui.get().target.device,'phone-A')
  assert.equal(ui.get().reviewing,undefined)
  assert.equal(ui.emergencyDevice(ui.get()),'phone-A')
})

test('P0-02: simultaneous approvals prioritize viewed device A, direct F8 cancels A first without letting B hijack A',async()=>{
  const ctx=await session()
  const {ui,state,calls,poll}=ctx
  const devA={device:'phone-A',virtual:false}
  const devB={device:'phone-B',virtual:false}
  const frameA={...point,stream:'stream-A',generation:1}
  state.panes=[{...devA,pane:'pane-A'}]
  state.handoffs=[]
  state.surfaces=[
    {...devA,route:'usb',profile:'balanced',codec:'h264',fps:60,display:0,online:true,epoch:1,takeover_seq:0,human:false,busy:true,owners:2,video:frameA,capabilities:{touch:true}},
    {...devB,route:'usb',profile:'balanced',codec:'h264',fps:60,display:0,online:true,epoch:1,takeover_seq:0,human:false,busy:true,owners:1,video:{...point,stream:'stream-B',generation:1}},
  ]
  ui.select(devA)
  await poll()
  ui.paint(frameA)

  // Put B FIRST in pending queue and A second; viewed device A must still review A (not B).
  const reqB={...devB,id:'req-B',task:'task-B',current:true,display:0,operation:'send',package:'com.b',reason:'send',expires_in:30}
  const reqA={...devA,id:'req-A',task:'task-A',current:true,display:0,operation:'tap',package:'com.a',reason:'payment',expires_in:30}
  state.pending=[reqB,reqA]
  await poll()
  assert.equal(ui.get().reviewing?.id,'req-A')
  assert.equal(ui.emergencyDevice(ui.get()),'phone-A')
  assert.equal(ui.context(),undefined)
  assert.equal(ui.beginContact(point),false)

  // Direct F8 takeover cancels A's pending request on backend first and never replays stale coordinates.
  ctx.override=req=>{
    if(req.op==='takeover'){
      assert.equal(req.device,'phone-A')
      state.pending=[reqB]
      Object.assign(state.surfaces[0],{human:true,epoch:2,takeover_seq:1})
      state.handoffs=['phone-A']
      return {human:true,busy:true,epoch:2,takeover_seq:1}
    }
    return {dispatched:true}
  }
  await ui.emergencyStop()
  await flush()
  assert.deepEqual(calls,[{op:'takeover',device:'phone-A'}])
  assert.match(ui.get().notice,/已接管 phone-A/)
  // After A's request is cleared, B MUST remain in background and NEVER hijack A!
  assert.equal(ui.get().target.device,'phone-A')
  assert.equal(ui.get().reviewing,undefined)
  assert.deepEqual(ui.backgroundPending(ui.get()).map(p=>p.id),['req-B'])
  assert.equal(ui.context()?.epoch,2)
  // Fresh manual input on A works at epoch 2.
  assert.equal(ui.beginContact(point),true)
  ui.moveContact(point,true)
  await flush()
  assert.equal(calls.at(-1).device,'phone-A')
  assert.equal(calls.at(-1).epoch,2)
})

test('P0-02: Compact Handset and child window keep F8 target and approval isolation consistent',async()=>{
  // Compact Handset mode: viewing A while B is pending keeps A interactive and F8 bound to A.
  {
    const {win,jobs}=environment()
    const ui=await controller('desk')
    const calls=[]
    const frameA={...point,stream:'sA',generation:1}
    const state={
      pending:[{device:'phone-B',virtual:false,id:'req-B',task:'tb',current:true,display:0,operation:'send',package:'com.b',reason:'send',expires_in:25}],
      agents:[],tasks:[],handoffs:[],
      panes:[{device:'phone-A',virtual:false,pane:'pA'}],
      surfaces:[
        {device:'phone-A',virtual:false,route:'usb',profile:'balanced',codec:'h264',fps:60,display:0,online:true,epoch:1,takeover_seq:0,human:false,busy:false,owners:1,video:frameA,capabilities:{touch:true}},
        {device:'phone-B',virtual:false,route:'usb',profile:'balanced',codec:'h264',fps:60,display:0,online:true,epoch:1,takeover_seq:0,human:false,busy:true,owners:1,video:{...point,stream:'sB',generation:1}},
      ],
    }
    win.__TAURI_INTERNALS__={async invoke(_,{request}){
      if(request.op==='host')return {studio:false,demo:false,pinned:false}
      if(request.op==='status')return structuredClone(state)
      calls.push(request)
      if(request.op==='takeover')return {human:true,busy:false,epoch:2,takeover_seq:1}
      return {dispatched:true}
    }}
    await ui.start()
    await flush()
    ui.paint(frameA)
    assert.equal(ui.get().host.studio,false)
    assert.equal(ui.get().target.device,'phone-A')
    assert.equal(ui.get().reviewing,undefined)
    assert.equal(ui.beginContact(point),true)
    ui.moveContact(point,true)
    await flush()
    assert.equal(ui.emergencyDevice(ui.get()),'phone-A')
    await ui.emergencyStop()
    assert.equal(calls.at(-1).op,'takeover')
    assert.equal(calls.at(-1).device,'phone-A')
    assert.match(ui.get().notice,/已接管 phone-A/)
    assert.ok(jobs.length>=0)
  }

  // Child window: isolated to its own device B and F8 targets B with matching receipt.
  {
    const {win}=environment()
    const ui=await controller('desk')
    const calls=[]
    const frameB={...point,stream:'sB',generation:1}
    const reqB={device:'phone-B',virtual:true,id:'req-B',task:'tb',current:true,display:5,operation:'tap',package:'com.b',reason:'send',expires_in:25}
    const state={
      pending:[reqB],agents:[],tasks:[],handoffs:[],
      panes:[{device:'phone-B',virtual:true,pane:'child-B'}],
      surfaces:[{device:'phone-B',virtual:true,route:'usb',profile:'balanced',codec:'h264',fps:60,display:5,online:true,epoch:1,takeover_seq:0,human:false,busy:true,owners:2,video:frameB,capabilities:{touch:true}}],
    }
    win.__TAURI_INTERNALS__={async invoke(_,{request}){
      if(request.op==='host')return {studio:false,demo:false,pinned:false,child:{device:'phone-B',virtual:true,pane:'child-B',package:'com.b'}}
      if(request.op==='status')return structuredClone(state)
      calls.push(request)
      if(request.op==='takeover'){
        state.pending=[]
        Object.assign(state.surfaces[0],{human:true,epoch:2,takeover_seq:1})
        return {human:true,busy:true,epoch:2,takeover_seq:1}
      }
      return {dispatched:true}
    }}
    await ui.start()
    await flush()
    ui.paint(frameB)
    assert.equal(ui.get().reviewing?.id,'req-B')
    assert.equal(ui.emergencyDevice(ui.get()),'phone-B')
    await ui.emergencyStop()
    await flush()
    assert.deepEqual(calls,[{op:'takeover',device:'phone-B'}])
    assert.match(ui.get().notice,/已接管 phone-B/)
    assert.equal(ui.get().reviewing,undefined)
    assert.equal(ui.context()?.device,'phone-B')
  }
})
