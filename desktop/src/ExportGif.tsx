// SPDX-License-Identifier: Apache-2.0
import {useEffect,useRef,useState} from 'react'
import {call,message} from './api'
import {Icon} from './art'
import {toast,useDesk} from './desk'
import type {Step} from './report'

export function ExportGif({steps}:{steps:Step[]}){
  const {visible}=useDesk()
  const [busy,set]=useState(false)
  const job=useRef<Worker>()
  useEffect(()=>{
    set(false)
    return ()=>{job.current?.terminate();job.current=undefined}
  },[visible,steps])
  function save(){
    if(job.current||!visible||!steps.length)return
    set(true)
    function stop(){job.current?.terminate();job.current=undefined;set(false)}
    function fail(){stop();toast(message('gif_failed'))}
    try{
      const worker=job.current=new Worker('./audit-worker.js')
      worker.onerror=worker.onmessageerror=fail
      worker.onmessage=async({data})=>{
        if(job.current!==worker)return
        worker.terminate()
        if(!data?.data){fail();return}
        try{
          await call('gif_save',{data:data.data})
          toast('已保存操作复盘 GIF')
        }catch(e){toast(message(e))}
        finally{if(job.current===worker)stop()}
      }
      worker.postMessage(steps)
    }catch{fail()}
  }
  return <button className={busy?'soft turning':'soft'} aria-busy={busy} disabled={busy||!visible} onClick={save}
    title="只导出动作摘要与审批结果，最多 48 帧"><Icon name={busy?'refresh':'download'} size={16}/>{busy?'正在导出复盘 GIF':'导出操作复盘 GIF'}</button>
}
