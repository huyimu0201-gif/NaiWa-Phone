// SPDX-License-Identifier: Apache-2.0
import {useEffect,useRef,useState} from 'react'
import {defaults} from './api'
import {connect,discover,get,useDesk} from './desk'
import {enroll,enrollmentMessage,isPin,showPin,unlock} from './enrollment'
import type {Identity} from './enrollment'
import {LanPair,Paired} from './LanPair'
import './companion.css'

function Fingerprint({name,pin,checked,change}:{
  name:string;pin?:string;checked:boolean;change:(v:boolean)=>void
}){
  return <div className="companion-pin">
    <b>{name} · SHA-256</b>
    {pin?<><code className="state-in" dir="ltr">{showPin(pin)}</code>
      <label><input type="checkbox" checked={checked} onChange={e=>{
        if(e.isTrusted)change(e.currentTarget.checked)
      }}/>已与手机逐位核对{name}指纹</label>
    </>:<p>请先导入 phone.crt</p>}
  </div>
}

export function CompanionWizard(){
  const d=useDesk()
  const [alias,setAlias]=useState('phone-1')
  const [create,setCreate]=useState(true)
  const [identity,setIdentity]=useState<Identity>()
  const [computer,checkComputer]=useState(false)
  const [phone,checkPhone]=useState(false)
  const [configure,setConfigure]=useState(false)
  const [host,setHost]=useState('')
  const [port,setPort]=useState('42961')
  const [scanning,setScanning]=useState(false)
  const [saved,setSaved]=useState(false)
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const [exported,setExported]=useState(false)
  const password=useRef<HTMLInputElement>(null),repeat=useRef<HTMLInputElement>(null)
  const lock=useRef(false),current=useRef(false)
  const available=d.visible&&!d.host.demo&&!d.host.child
  useEffect(()=>{
    current.current=available
    if(!available){
      if(password.current)password.current.value=''
      if(repeat.current)repeat.current.value=''
    }
    return ()=>{current.current=false}
  },[available])

  if(d.host.demo)return <section className="panel companion state-in">
    <h3>Companion · 加密主屏</h3>
    <p>在真机模式生成 Companion 码，扫码后在两端确认。离线演示不创建密钥，也不连接手机。</p>
  </section>

  const step=configure||saved?3:identity?2:1
  const verified=computer&&phone&&isPin(identity?.phone)&&identity.phone!==identity.desktop
  function reset(){
    setIdentity(undefined);checkComputer(false);checkPhone(false);setConfigure(false)
    setScanning(false);setSaved(false);setCreate(false);setExported(false);setError('')
  }
  async function run(event:{isTrusted:boolean},work:()=>Promise<void>){
    if(!event.isTrusted||!available||lock.current)return
    lock.current=true;setBusy(true);setError('')
    try{await work()}catch(e){setError(enrollmentMessage(e))}
    finally{lock.current=false;setBusy(false)}
  }
  async function issue(){
    const input=password.current,confirm=repeat.current
    if(!input)return
    const same=!create||input.value===confirm?.value
    const bytes=new TextEncoder().encode(input.value)
    input.value=''
    if(confirm)confirm.value=''
    if(!same){bytes.fill(0);setError('两次口令不同，请重新输入。');return}
    const next=await unlock(alias,create,bytes,()=>current.current)
    setIdentity(next);setHost(next.host??'');setPort(String(next.port??42961))
  }
  async function save(){
    if(!verified||!identity?.phone||saved)return
    const result=await enroll({action:'save',id:identity.id,desktop:identity.desktop,
      phone:identity.phone,confirmed:true,host:host.trim(),port:Number(port)})
    if(!('saved' in result)||!result.saved||result.device!==alias)throw Error('invalid_daemon_response')
    setSaved(true)
  }
  async function open(){
    if(!saved||get().busy||get().reviewing)return
    const existing=get().snapshot.surfaces.find(s=>s.device===alias&&!s.virtual)
    if(existing&&existing.route!=='secure')throw Error('ambiguous_device')
    const {profile,codec,fps}=existing??defaults
    void discover()
    await connect({profile,codec,fps,device:alias,route:'secure',virtual:false})
  }
  return <section className="panel companion" aria-label="Companion 配对向导" aria-busy={busy}>
    <ol className="companion-progress" data-step={step} aria-label="配对进度">
      {['电脑身份','扫码与核对','连接主屏'].map((title,i)=>
        <li key={title} aria-current={step===i+1?'step':undefined}>{i+1}　{title}</li>)}
    </ol>
    {step===1?<div className="companion-grid" key={step}>
      <div className="companion-form state-in" key={String(create)}>
        <label>中性别名<input autoComplete="off" spellCheck={false} value={alias} disabled={busy}
          maxLength={10} onChange={e=>setAlias(e.target.value)} placeholder="phone-1"/></label>
        <label>私钥口令<input ref={password} type="password" autoComplete="new-password"
          maxLength={128} disabled={busy} placeholder="16 至 128 个 UTF-8 字节"/></label>
        {create&&<label>确认口令<input ref={repeat} type="password" maxLength={128}
          autoComplete="new-password" disabled={busy}/></label>}
        <button className="primary" disabled={!available||busy} onClick={e=>void run(e,issue)}>
          {busy?'正在验证…':create?'生成加密电脑证书':'解锁已有配对'}</button>
        <button className="text-btn" disabled={busy} onClick={()=>{setCreate(!create);setError('')}}>
          {create?'已有证书，继续配对或重连':'首次使用，创建证书'}</button>
      </div>
      <div>
        <h3>同一可信局域网 · 无需无线调试</h3>
        <p>先在手机打开 NaiWa Companion。每台设备使用独立别名，如 phone-1、tablet-2。编号为 1 至 999，Agent 能看到别名。</p>
        <p>口令仅在内存中使用。请妥善保管，重启后需要用它解锁。加密私钥始终留在电脑上。</p>
        <p>请由机主在手机上手动确认录屏。若要操控，还需开启无障碍并允许本次操控。</p>
      </div>
    </div>:identity&&!configure&&saved?<div className="companion-form state-in" key={step}>
      <Paired alias={alias} visible={available}
        surface={d.snapshot.surfaces.find(s=>s.device===alias&&s.route==='secure'&&!s.virtual)}/>
      <button className="primary" disabled={!available||busy||d.busy||!!d.reviewing}
        onClick={e=>void run(e,open)}>{busy?'正在连接…':'连接加密主屏'}</button>
    </div>:identity&&!configure?<div className="companion-form state-in" key={step}>
      {identity.renew&&<p className="amber">证书将在 30 天内到期。请提前在两端解除旧配对，再用新别名生成证书。</p>}
      <LanPair identity={identity} alias={alias} visible={available} active={setScanning} complete={()=>setSaved(true)}
        discarded={()=>{reset();setError('已恢复本机原配置，请在手机同步取消本次事务。')}}/>
      {!scanning&&identity.phone&&<button className="text-btn" disabled={busy||!available}
        onClick={e=>void run(e,async()=>{
          const result=await enroll({action:'forget',id:identity.id,confirmed:true})
          if(!('forgotten' in result))throw Error('invalid_daemon_response')
          reset();setError('已在本机解除配对，请在手机端另行解除。')
        })}>解除本机配对 · {alias}</button>}
      {!scanning&&!identity.pending&&<details className="companion-manual"><summary>相机不可用或旧版 APK · 手工交换证书</summary>
      <div className="companion-form">
      <h3>只交换公开证书 · {alias}</h3>
      <p>将 desktop.crt 传到手机，在 Companion 点「选择电脑公开证书」。核对电脑指纹后再在手机上确认。将手机导出的 phone.crt 传回本机。若已配对，可直接核对保存的指纹。</p>
      <div className="companion-grid">
        <button className="soft" disabled={busy} onClick={e=>void run(e,async()=>{
          const result=await enroll({action:'export',id:identity.id})
          if('exported' in result)setExported(result.exported)
        })}>{exported?'已导出 · 再存一份 desktop.crt':'导出 desktop.crt'}</button>
        <button className="soft" disabled={busy} onClick={e=>void run(e,async()=>{
          checkPhone(false)
          const result=await enroll({action:'inspect',id:identity.id})
          if(!('phone' in result)||!isPin(result.phone)||result.phone===identity.desktop)throw Error('companion_pin_mismatch')
          setIdentity({...identity,phone:result.phone})
        })}>导入 phone.crt</button>
      </div>
      <div className="companion-grid">
        <Fingerprint name="电脑" pin={identity.desktop} checked={computer} change={checkComputer}/>
        <Fingerprint name="手机" pin={identity.phone} checked={phone} change={checkPhone}/>
      </div>
      <small>每组指纹共 64 位。请分别与手机显示的对应指纹核对。任何一位不符都请停止。</small>
      <button className="primary" disabled={busy||!verified} onClick={e=>{
        if(e.isTrusted&&verified){setError('');setConfigure(true)}
      }}>两组指纹均已核对，继续</button>
      </div></details>}
    </div>:<div className="companion-grid state-in" key={step}>
      <div className="companion-form">
        <h3>{alias} · 双向 TLS</h3>
        <label>手机局域网 IPv4<input autoComplete="off" inputMode="decimal" disabled={saved||busy}
          value={host} onChange={e=>setHost(e.target.value)} placeholder="手机投屏页显示的地址" maxLength={15}/></label>
        <label>端口<input inputMode="numeric" value={port} maxLength={5} disabled={saved||busy}
          onChange={e=>setPort(e.target.value.replace(/\D/g,''))}/></label>
        {saved?<><p className="state-in" role="status">已生成并校验本机 config.json。</p>
          <button className="primary" disabled={!available||busy||d.busy||!!d.reviewing}
            onClick={e=>void run(e,open)}>{busy?'正在连接…':'连接加密主屏'}</button></>:
          <button className="primary" disabled={busy||!verified||!host.trim()||!port}
            onClick={e=>void run(e,save)}>{busy?'正在校验…':'保存并校验配置'}</button>}
      </div>
      <div>
        <h3>在手机上开始加密投屏</h3>
        <p>如需操控，先在手机系统中开启无障碍并勾选本次操控。仅观看时可跳过。</p>
        <p>点「开始加密投屏」，由机主确认通知和系统录屏。操控需要共享整个屏幕。记下手机显示的地址和端口，再切换到普通应用。</p>
        <p>请先断开 USB 或无线调试镜像。Companion 只支持手机主屏。</p>
      </div>
    </div>}
    {error&&<p role="alert" className="amber">{error}</p>}
    {identity&&!scanning&&<button className="text-btn" disabled={busy} onClick={reset}>返回第一步</button>}
  </section>
}
