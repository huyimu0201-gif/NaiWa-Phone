// SPDX-License-Identifier: Apache-2.0
import {useEffect,useRef,useState,useSyncExternalStore} from 'react'
import type {PointerEvent} from 'react'
import {call,message} from './api'
import type {Entry,FileResult} from './api'
import {Action,Icon} from './art'
import {binding,context,get,singleFileFailure,toast,transfer,transferFile,useDesk,warn} from './desk'

const roots=['Download','Pictures','DCIM','Documents']
const root=(name:string)=>'/sdcard/'+name
const bytes=(n:number)=>n>=1048576?(n/1048576).toFixed(1)+' MiB':n>=1024?(n/1024).toFixed(1)+' KiB':n+' B'
export function dropIds(event:Event):string[]{
  const v=(event as CustomEvent<{id?:string;ids?:string[]}>).detail
  const ids=Array.isArray(v?.ids)?v.ids:v?.id?[v.id]:[]
  return [...new Set(ids.filter(id=>typeof id==='string'&&/^[\w-]{1,128}$/.test(id)))]
}

// Shared by the mirror, drawer and single-file controls, even across a drawer remount.
// Only a fresh directory read can wait. Never queue a gesture, picker or upload.
let pending:{done:Promise<void>;dragging?:Entry}|undefined
const watchers=new Set<()=>void>()
function subscribe(update:()=>void){
  watchers.add(update)
  return ()=>{watchers.delete(update)}
}
const operation=()=>pending
async function exclusive(task:()=>Promise<void>,dragging?:Entry){
  if(pending){warn('transfer_busy');return false}
  let release!:()=>void
  pending={done:new Promise<void>(done=>{release=done}),dragging}
  try{
    for(const update of watchers)update()
    await task()
    return true
  }catch(e){warn(e);return false}
  finally{
    pending=undefined
    release()
    for(const update of watchers)update()
  }
}

type Outcome={ok:boolean;label:string}
type Batch={items:Outcome[];progress?:string}
type DrawerBatch={show:(batch:Batch)=>void;active:()=>boolean}
export async function sendBatch(ids:string[],directory:string,drawer?:DrawerBatch){
  const b=context(),stamp=binding()
  if(!b||!stamp||!get().surface?.capabilities?.files)return toast('当前画面不支持传输')
  const batch=ids.length?ids:[undefined]
  const items:Outcome[]=[]
  const current=()=>stamp===binding()&&(!drawer||(get().sheet==='files'&&drawer.active()))
  return exclusive(async()=>{
    for(const [i,id] of batch.entries()){
      if(!current())break
      drawer?.show({items:[...items],progress:'发送中 · '+(i+1)+' / '+batch.length})
      try{
        const r=await call('file_push',{...b,directory,id})
        items.push({ok:true,label:(r.name||'已发送')+' · '+bytes(r.bytes)})
      }catch(e){
        items.push({ok:false,label:'第 '+(i+1)+' 项 · '+message(e)})
        // Only a known, file-specific rejection permits the next item.
        const code=e instanceof Error?e.message:String(e)
        if(!id||!['invalid_file','file_size_limit','destination_exists'].includes(code))break
      }
    }
    const n=items.filter(i=>i.ok).length
    if(!current())return toast('画面已变化，已停止后续传输')
    drawer?.show({items})
    if(!drawer||n===batch.length)toast(n===batch.length?'已发送 '+n+' 个文件':n+' / '+batch.length+' 已发送 · '+items.find(i=>!i.ok)?.label)
  })
}

type DragOnly={x:number;y:number;pointer:number;stamp:string;started:boolean}
function FileRow({item,folder,open,locked,dragging}:{
  item:Entry;folder:string;open:(dir:string)=>void;locked:boolean;dragging:boolean
}){
  const gesture=useRef<DragOnly>()
  useEffect(()=>()=>{gesture.current=undefined},[])
  function pull(){
    const b=context()
    if(!b||locked)return
    void exclusive(async()=>{
      const r=await call('file_pull',{...b,directory:folder,name:item.name})
      toast('已另存 '+(r.name||item.name)+' · '+bytes(r.bytes))
    })
  }
  function down(e:PointerEvent<HTMLButtonElement>){
    const stamp=binding()
    if(!stamp||locked||pending||item.dir||e.button!==0||!e.isTrusted||!e.isPrimary)return
    e.preventDefault()
    e.currentTarget.setPointerCapture(e.pointerId)
    gesture.current={x:e.clientX,y:e.clientY,pointer:e.pointerId,stamp,started:false}
  }
  function stop(e:PointerEvent<HTMLButtonElement>){
    if(gesture.current?.pointer===e.pointerId)gesture.current=undefined
  }
  async function move(e:PointerEvent<HTMLButtonElement>){
    const g=gesture.current
    if(!g||g.pointer!==e.pointerId||!e.isTrusted)return
    if(!(e.buttons&1))return stop(e)
    if(g.started||Math.hypot(e.clientX-g.x,e.clientY-g.y)<5)return
    const b=context()
    const current=()=>gesture.current===g&&g.stamp===binding()&&get().sheet==='files'
    if(!b||locked||pending||!current())return stop(e)
    g.started=true
    try{
      await exclusive(async()=>{
        const staged=await call('file_stage',{...b,directory:folder,name:item.name})
        if(!current())return
        gesture.current=undefined
        const r=await call('file_drag',{...b,id:staged.id})
        toast(r.dropped?'文件已拖出':'已取消拖出')
      },item)
    }finally{
      if(gesture.current===g)gesture.current=undefined
    }
  }
  return <div className="file-row">
    <button className={item.dir?'':'drag-file'} title={item.dir?item.name:'按住拖到电脑 · '+item.name} aria-busy={dragging}
      disabled={locked&&!dragging} onClick={()=>{if(item.dir)open(folder+'/'+item.name)}}
      onPointerDown={down} onPointerUp={stop} onPointerCancel={stop} onLostPointerCapture={stop}
      onPointerMove={move}>
      <Icon name={item.dir?'folder':'document'} size={17}/>
      <span><bdi>{item.name}</bdi>{!item.dir&&<small>{dragging?'正在准备…':bytes(item.size)}</small>}</span>
      {item.dir&&<Icon name="right" size={14}/>}
    </button>
    {!item.dir&&<Action name="download" hint={'另存 '+item.name} disabled={locked} onClick={pull} size={16}/>}
  </div>
}

function Single({busy}:{busy:boolean}){
  const [ready,stage]=useState<(FileResult & {id:string;stamp:string})>()
  const stamp=binding()
  useEffect(()=>{
    if(!ready||stamp!==ready.stamp){stage(undefined);return}
    const timer=setTimeout(()=>stage(undefined),60000)
    return ()=>clearTimeout(timer)
  },[ready,stamp])
  function prepare(){
    const b=context()
    if(!b||busy)return
    void exclusive(async()=>{
      try{
        const file=await call('file_stage',b)
        if(binding()===stamp)stage({...file,stamp})
      }catch(e){toast(singleFileFailure(e,false))}
    })
  }
  function drag(){
    const b=context()
    if(!b||!ready||stamp!==ready.stamp||busy)return
    void exclusive(async()=>{
      stage(undefined)
      const r=await call('file_drag',{...b,id:ready.id})
      toast(r.dropped?'文件已拖出':'已取消拖出')
    })
  }
  return <details className="single">
    <summary>单次文件授权 · 32 MiB</summary>
    <p>{get().host.demo?'内存副本保留 90 秒，可取回一次。':<>
      每次在手机 Companion 单独授权，90 秒内使用一次。<br/>
      发送到手机 · 点「允许电脑传入一个文件」，文件将存入 Download/NaiWa。<br/>
      取回或拖出 · 点「选择发往电脑的文件」，选好后再在电脑操作。
    </>}</p>
    <div className="row">
      <button className="soft" disabled={busy} onClick={()=>exclusive(()=>transferFile(true))}>发送文件</button>
      <button className="soft" disabled={busy} onClick={()=>exclusive(()=>transferFile(false))}>取回文件</button>
    </div>
    {ready?<button className="primary wide drag-file" disabled={busy} onPointerDown={e=>{
      if(e.isTrusted&&e.button===0){e.preventDefault();void drag()}
    }}><span className="state-change"><Icon name="check" size={15}/></span>按住拖到电脑 · {bytes(ready.bytes)}</button>:
      <button className="soft wide" disabled={busy} onClick={prepare}>准备拖出单个文件</button>}
    <p>拖出副本保留 60 秒，文件名附带独立编号。</p>
  </details>
}

export function Files(){
  const d=useDesk(),s=d.surface
  const [dir,open]=useState(root(roots[0])),[page,more]=useState(1)
  const [entries,list]=useState<Entry[]>([]),[problem,fail]=useState<string>()
  const [updates,update]=useState(0)
  const task=useSyncExternalStore(subscribe,operation),busy=!!task
  const visitId=useRef(0)
  const [batch,show]=useState<Batch>()
  const stamp=binding(),caps=s?.capabilities?.files
  const canList=stamp&&caps&&d.sheet==='files'
  const companion=s?.route==='secure'
  function visit(next:string){open(next);show(undefined)}
  useEffect(()=>{
    const b=context()
    if(!b||!canList)return
    let live=true
    list([]);fail(undefined);more(1)
    const current=()=>live&&binding()===stamp&&get().sheet==='files'
    const read=async()=>{
      while(current()&&pending)await pending.done
      if(!current())return
      await exclusive(async()=>{
        try{
          const r=await call('file_list',{...b,directory:dir})
          if(current()){list(r.entries);fail(r.entries.length?'':'文件夹为空')}
        }catch(e){if(current())fail(message(e))}
      })
    }
    void read()
    return ()=>{live=false;visitId.current++}
  },[dir,stamp,canList,updates])
  async function push(ids:string[]){
    const visit=visitId.current
    const active=()=>visit===visitId.current
    if(await sendBatch(ids,dir,{show,active})&&active())update(v=>v+1)
  }
  useEffect(()=>{
    if(!canList)return
    const drop=(event:Event)=>{
      const ids=dropIds(event)
      if(ids.length&&get().sheet==='files'&&stamp===binding())void push(ids)
    }
    window.addEventListener('naiwa-drop',drop)
    return ()=>window.removeEventListener('naiwa-drop',drop)
  },[dir,stamp,canList])
  if(!s||!caps)return <p>请使用已授权的 USB 或 Companion 连接。</p>
  if(!stamp)return <button className="soft wide" onClick={()=>transfer(s.device,true)}>接管本设备后传输</button>
  const subdir=dir.split('/').length>3
  const reading=problem===undefined
  return <section className="file-options">
    <div className="row">
      <select aria-label="手机目录" disabled={busy} value={dir.split('/')[2]} onChange={e=>visit(root(e.target.value))}>
        {roots.map(name=><option key={name}>{name}</option>)}
      </select>
      <Action name="refresh" hint="刷新目录" className={reading?'turning':''} aria-busy={reading}
        disabled={busy} size={16} onClick={()=>update(v=>v+1)}/>
      <button className="soft" disabled={busy} onClick={()=>push([])}><Icon name="upload" size={15}/>发送</button>
    </div>
    {subdir&&<button className="path-up" disabled={busy} onClick={()=>visit(dir.slice(0,dir.lastIndexOf('/')))}>
      <Icon name="back" size={13}/><bdi>{dir.slice(8)}</bdi>
    </button>}
    <p>每项最多 256 MiB。拖入和另存时重名自动编号，拖到电脑的副本自带唯一编号。</p>
    {companion&&<p className="callout">投屏时，在手机 Companion 点「文件互传与授权」，或向下滑到「本次投屏共享目录」。浏览和批量传输请点「选择授权目录」。Download 可选子目录或「允许本应用的下载项互传」。只传一个文件可用下方「单次文件授权」。</p>}
    {batch&&<div role="status" className="state-in">
      {batch.progress&&<p>{batch.progress}</p>}
      <div className="batch scroll">{batch.items.map((r,i)=>
        <p key={i} className={r.ok?'mint':'amber'}><bdi>{r.label}</bdi></p>)}</div>
    </div>}
    {reading||problem?<p role="status" className={reading?'muted-box':'muted-box state-in'}>{problem??'正在读取…'}</p>:
      <div className="files state-in" aria-busy={busy} data-dragging={task?.dragging?true:undefined}>
      {entries.slice(0,page*60).map(entry=><FileRow key={dir+'/'+entry.name} item={entry} folder={dir}
        open={visit} locked={busy} dragging={task?.dragging===entry}/>)}
      {entries.length>page*60&&<button className="soft wide" onClick={()=>more(n=>n+1)}>更多文件</button>}
    </div>}
    {(companion||d.host.demo)&&<Single busy={busy}/>}
  </section>
}
