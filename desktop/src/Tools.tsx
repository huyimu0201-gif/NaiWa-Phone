// SPDX-License-Identifier: Apache-2.0
import {cloneElement,useEffect,useLayoutEffect,useMemo,useRef,useState,useSyncExternalStore} from 'react'
import type {ReactNode} from 'react'
import {agents,brands,call,clients,label,localTime,message,phases} from './api'
import type {Client,Guide,Pair,Preview} from './api'
import {Action,Icon} from './art'
import {discover,get,navigate,showTutorial,useDesk} from './desk'
import {Choices,Settings,Shortcuts,Switch} from './Drawer'
import {checkLabels,good,outcomes,useCheck} from './Studio'
import {describeStep,reportSteps,type Step} from './report'
import {RollingNumber} from './NumberRoll'
import {ExportGif} from './ExportGif'
import {Playbooks,SavePlaybook} from './Playbooks'
import {CompanionWizard} from './CompanionWizard'
import {McpConnect} from './McpConnect'
import {ConfigLocation} from './GuideRoutes'
import {ActivityHeatmap} from './ActivityHeatmap'

function Page({title,note,children}:{title:string;note:string;children:ReactNode}){
  return <article className="tool-page scroll state-in">
    <header className="tool-top">
      <button className="text-btn" onClick={()=>navigate('overview')}><Icon name="back" size={14}/>工作台</button>
      <h2>{title}</h2><p>{note}</p>
    </header>
    {children}
  </article>
}
export function CheckPage(){
  const d=useDesk()
  const {result,loading,error,paused,run}=useCheck(d.target)
  const current=d.devices.find(row=>row.device===d.target?.device)
  const [brand,set]=useState(current&&Object.hasOwn(brands,current.brand)?current.brand:'generic')
  const [guide,show]=useState<Guide>()
  useEffect(()=>{
    let active=true
    call('guide',{brand,api:current?.brand===brand?current.api:undefined})
      .then(g=>{if(active)show(g)},()=>{if(active)show(undefined)})
    return ()=>{active=false}
  },[brand,current?.api])
  const selected=result&&result.brand===brand?result.guide:guide
  const next:Record<string,string>={
    adb:'核对设备授权，重新发现后复查。',
    video:'以 H.264 打开镜像，看到首帧后复查。',
    virtual_display:'先完成连接并确认系统版本，再复查独立屏能力。',
    touch:'在手机上核对操控授权后复查。体检不会模拟按键。',
    unicode:'先在非敏感编辑框中放置光标，再复查输入焦点。',
    accessibility:'请切到普通应用，等待页面稳定后复查。',
  }
  useEffect(()=>{
    if(result&&d.task)document.querySelector('.check-row.emphasis')?.scrollIntoView({block:'nearest'})
  },[result,d.task])
  return <Page title="设备体检" note="检查当前屏幕的连接与操作能力。体检不会向手机发送触控或文字。">
    <div className="tool-split">
      <section className="panel">
        <div className="row between"><h3>{label(current)}</h3>
          <button className={loading?'primary turning':'primary'} onClick={run} aria-busy={loading}
            disabled={paused||!d.target||loading}><Icon name="refresh" size={15}/>{loading?'体检中…':result?'重新体检':'开始体检'}</button>
        </div>
        {paused?<p role="status" className="state-in">请先由本人恢复 Agent，再进行体检。</p>:error?<p className="amber" role="alert">{error}</p>:
          !result?<p>{d.target?'点击开始体检，获取当前检查结果。':'请在左侧发现并选择设备。'}</p>:
          <div className="results state-in" aria-busy={loading}>{result.checks.map(c=>{
            const skip=result.route==='secure'&&c.name==='adb'
            const unknown=!skip&&c.status==='unknown'
            const name=checkLabels[c.name]||c.name
            return <div key={c.name} className={'check-row '+c.status+(c.name===d.task?' emphasis':'')}>
              <Icon key={c.status} name={good(c.status)?'check':c.status==='unknown'?'minus':'alert'}/>
              <div><b>{name}</b><p>{c.detail}</p>
                {unknown&&next[c.name]&&!/复查|核对输入焦点/.test(c.detail)&&<p>{next[c.name]}</p>}
              </div>
              <div className="recheck">
                <small>{skip?'无需 ADB':outcomes[c.status]||c.status}</small>
                {unknown&&<button className="text-btn" disabled={loading} aria-label={'复查'+name} onClick={run}>复查</button>}
              </div>
            </div>
          })}</div>}
      </section>
      <section className="panel">
        <div className="row between"><h3>品牌引导</h3>
          <select aria-label="选择品牌" value={brand} onChange={e=>{show(undefined);set(e.target.value)}}>
            {Object.entries(brands).map(([key,name])=><option key={key} value={key}>{name}</option>)}
          </select>
        </div>
        {selected&&<><h4>{selected.name}</h4>
          <ol className="steps state-in" key={brand}>
            {[[ '找到开发者选项',selected.developer_options],['授权 USB 调试',selected.usb],
              ['无线调试',selected.wireless],['排查限制',selected.troubleshooting]].map(([key,text])=>
              text&&<li key={key}><b>{key}</b><p>{text}</p></li>)}
          </ol>{selected.steps?.map(step=><p key={step}>{step}</p>)}</>}
        <button className="soft" onClick={()=>navigate('pair')}><Icon name="qr" size={16}/>进入无线配对</button>
      </section>
    </div>
  </Page>
}

type PairMode='qr'|'code'|'connect'
function Matrix({rows}:{rows:string[]}){
  const size=rows.length+8
  return <svg className="matrix" viewBox={'0 0 '+size+' '+size} shapeRendering="crispEdges" role="img" aria-label="单次配对二维码">
    <rect fill="white" width={size} height={size}/>
    <path fill="#080d11" d={rows.map((row,y)=>Array.from(row,(b,x)=>b==='1'?'M'+(x+4)+' '+(y+4)+'h1v1h-1z':'').join('')).join('')}/>
  </svg>
}
const pairingText={waiting:'等待配对',paired:'已配对，请输入连接地址',connected:'已连接',error:'连接失败',cancelled:'已取消',expired:'已过期'}
export function Pairing(){
  const {host,visible}=useDesk()
  const [companion,track]=useState(false)
  const [mode,pick]=useState<PairMode>('qr')
  const [job,update]=useState<Pair>()
  const [pending,busy]=useState(false)
  const [error,fail]=useState('')
  const id=useRef<string>()
  const gen=useRef(0)
  const starting=useRef(false)
  const form=useRef<HTMLFormElement>(null)
  const retiring=useRef<Promise<unknown>>(Promise.resolve())
  const qr=mode==='qr',code=mode==='code'
  function cancel(){
    gen.current++
    if(id.current)retiring.current=call('pair_cancel',{id:id.current}).catch(()=>{})
    starting.current=false
    id.current=undefined
    form.current?.reset()
  }
  function choose(mode:PairMode){
    cancel();busy(false);fail('');update(undefined);pick(mode)
  }
  useEffect(()=>{
    if(!visible)choose('qr')
    return cancel
  },[visible])
  function result(r:Pair,n:number){
    if(n!==gen.current)return
    id.current=r.phase==='waiting'?r.id:undefined
    update(prev=>({...r,matrix:r.phase==='waiting'?(r.matrix||prev?.matrix):undefined}))
    if(r.phase==='connected')void discover()
  }
  useEffect(()=>{
    if(job?.phase!=='waiting')return
    const n=gen.current
    const timer=setTimeout(()=>call('pair_status',{id:job.id}).then(r=>result(r,n),e=>{
      if(n===gen.current){cancel();update(undefined);fail(message(e))}
    }),900)
    return ()=>clearTimeout(timer)
  },[job])
  async function start(el:HTMLFormElement){
    if(!visible||pending||starting.current||id.current||job?.phase==='waiting')return
    starting.current=true
    const n=++gen.current
    const fields=new FormData(el)
    const address=String(fields.get('address')||'').trim()
    const connect=String(fields.get('connect')||'').trim()||undefined
    el.reset()
    fail('');busy(true);update(undefined)
    try{
      await retiring.current
      if(n!==gen.current)return
      const request=qr?call('pair_qr'):code?call('pair_code',{address,code:String(fields.get('code')||''),connect}):call('pair_connect',{address})
      // Cancel a late grant before a new user-initiated creation can start.
      retiring.current=request.then(async r=>{
        if(n!==gen.current&&r.phase==='waiting')await call('pair_cancel',{id:r.id})
      }).catch(()=>{})
      result(await request,n)
    }catch(e){if(n===gen.current)fail(message(e))}
    finally{if(n===gen.current){starting.current=false;busy(false)}}
  }
  return <Page title="无线配对" note={companion?'请用 Companion 扫码。只配对，不授予操控。':'Android 11 及以上 · 电脑和手机需连接同一个可信 Wi-Fi。'}>
    <div className="pair-track"><Choices label="连接方式" values={[[false,'无线调试'],[true,'Companion']]} value={companion}
      change={v=>{choose('qr');track(v)}}/></div>
    {companion?<CompanionWizard/>:<div className="tool-split pair-content">
      <section className="panel">
        <Choices values={[['qr','二维码'],['code','配对码'],['connect','已配对']]} value={mode} change={choose} label="配对方式"/>
        <form ref={form} className="pair-form state-in" key={mode} aria-busy={pending} autoComplete="off" onSubmit={e=>{
          e.preventDefault()
          if((e.nativeEvent as SubmitEvent).submitter?.id==='pair-start')void start(e.currentTarget)
        }}>
          {qr?<div className="qr-wrap">{job?.matrix?<Matrix rows={job.matrix}/>:<div className="qr-placeholder"><Icon name="qr" size={86}/></div>}</div>:
            <><label>{code?'配对地址':'连接地址'}<input required type="text" name="address" maxLength={80} placeholder="IP 地址:端口" spellCheck="false"/></label>
            {code&&<>
              <label>六位配对码<input required type="password" name="code" autoComplete="new-password" maxLength={6} pattern="[0-9]{6}" inputMode="numeric" placeholder="• • • • • •"/></label>
              <label>连接地址（可选）<input name="connect" maxLength={80} placeholder="无线调试主页的 IP 地址:端口" spellCheck="false"/></label>
            </>}</>}
          <div className="pair-status">
            {pending?<p role="status">{qr?'正在生成二维码…':code?'正在配对…':'正在连接…'}</p>:
              job?<p key={job.phase} className={job.phase==='error'?'amber state-in':'mint state-in'} role="status">
                {pairingText[job.phase]} {job.phase==='waiting'?<RollingNumber value={Math.ceil(job.expires_in)} suffix=" 秒"/>:job.device||''}
                {job.error&&' · '+message(job.error)}
              </p>:error&&<p role="alert" className="amber">{error}</p>}
          </div>
          {!pending&&job?.phase!=='waiting'&&job?.phase!=='paired'&&
            <button id="pair-start" type="submit" className="primary">{qr?job?'重新生成':'生成单次二维码':code?'配对设备':'连接设备'}</button>}
        </form>
        {(job?.phase==='waiting'||pending)&&
          <button key="pair-cancel" type="button" className="soft wide cancel-pair"
            onClick={e=>{e.preventDefault();e.stopPropagation();choose(mode)}}>取消配对</button>}
        {job?.phase==='paired'&&<button type="button" className="primary wide" onClick={()=>choose('connect')}>填写连接地址</button>}
      </section>
      <section className="panel">
        <h3>在手机上完成连接</h3>
        <ol className="steps">
          <li><b>打开无线调试</b><p>在手机开发者选项中开启。华为等手机若没有「无线调试」开关，扫码和配对码都不可用。请改用 USB 数据线并开启 USB 调试。</p></li>
          <li key={mode} className="state-in"><b>{qr?'使用二维码配对':code?'使用配对码配对':'查看连接端口'}</b>
            <p>{qr?'在电脑上生成二维码，使用手机的无线调试扫码入口。':code?'使用配对弹窗内的地址与六位数字。关闭弹窗后请重新获取。':'使用无线调试主页的 IP 地址和端口。'}</p></li>
          <li><b>连接与重连</b><p>配对端口与连接端口不同。配对后若未连接或中途掉线，选择「已配对」，填写无线调试主页当前的地址和端口。连接成功后返回工作台，核对并选择手机。</p></li>
        </ol>
        {host.demo&&<p className="callout">离线演示只生成无效样码，不联系手机。请勿输入真实配对信息。</p>}
        <button className="text-btn" onClick={()=>navigate('guide')}>查找品牌设置入口 <Icon name="right" size={14}/></button>
      </section>
    </div>}
  </Page>
}

// Keep the native one-shot handle only in memory. Expire it even if the user
// navigates away, and deliver a late write receipt to a newly mounted page.
type Receipt={client:Client;name:string;when:string}
type WriteGrant={backup:string;receipt:Receipt}
type Confirmation={kind:'write';preview:Preview}|{kind:'rollback';receipt:Receipt}
let lastWrite:WriteGrant|undefined,expiry=0
const watchers=new Set<()=>void>()
function watchWrites(notify:()=>void){
  watchers.add(notify)
  return ()=>{watchers.delete(notify)}
}
function receipt(){return lastWrite?.receipt}
function recordWrite(value?:WriteGrant){
  clearTimeout(expiry)
  lastWrite=value
  if(value)expiry=window.setTimeout(()=>{if(lastWrite===value)recordWrite()},300000)
  for(const notify of watchers)notify()
}
const configType=(client:Client)=>client==='codex'?'TOML':client==='dsh'?'Cordis YAML':'JSONC'
function tintValue(value:string){
  const parts:ReactNode[]=[]
  const re=/"(?:\\.|[^"\\])*"|\b(?:true|false|null|\d+)\b|[\[\]{},]/g
  let last=0,match:RegExpExecArray|null
  while((match=re.exec(value))){
    if(match.index>last)parts.push(value.slice(last,match.index))
    const token=match[0]
    const cls=token[0]==='"'?'tok-str':/^[\[\]{},]$/.test(token)?'tok-punct':'tok-num'
    parts.push(<span key={match.index} className={cls}>{token}</span>)
    last=match.index+token.length
  }
  if(last<value.length)parts.push(value.slice(last))
  return parts
}
function PreviewLine({line,diff}:{line:string;diff:boolean}){
  if(diff){
    const cls=line.startsWith('+')?'mint diff-add':line.startsWith('-')?'amber diff-del':''
    return <span className={cls}>{line+'\n'}</span>
  }
  const trimmed=line.trim()
  if(!trimmed)return '\n'
  if(trimmed.startsWith('#')||trimmed.startsWith('//'))return <span className="tok-comment">{line+'\n'}</span>
  if(/^\[[^\]]+\]$/.test(trimmed))return <span className="tok-section">{line+'\n'}</span>
  const kv=/^(\s*)("(?:\\.|[^"\\])*"|[A-Za-z0-9_.-]+)(\s*[:=]\s*)(.*)$/.exec(line)
  if(kv){
    return <>{kv[1]}<span className="tok-key">{kv[2]}</span><span className="tok-punct">{kv[3]}</span>{tintValue(kv[4])}{'\n'}</>
  }
  return <>{tintValue(line)}{'\n'}</>
}
export function Config(){
  const [client,set]=useState<Client>('codex')
  const [replace,allow]=useState(false),[source,local]=useState(true),[legacy,alias]=useState(false)
  const [data,show]=useState<Preview>()
  const [error,fail]=useState('')
  const [busy,lock]=useState(false),[saved,done]=useState(false),[picked,copy]=useState(false)
  const revision=useRef(0)
  const [confirm,review]=useState<Confirmation>()
  const latest=useSyncExternalStore(watchWrites,receipt)
  const [restored,restore]=useState(false)
  const locked=busy||!!confirm
  const rollback=confirm?.kind==='rollback'
  // A late result or an expired grant must never retarget an open confirmation.
  const undo=rollback&&confirm.receipt!==latest?undefined:latest
  async function preview(pick:boolean){
    const n=++revision.current
    show(undefined);fail('');lock(true);done(false);copy(pick);review(undefined);restore(false)
    try{
      const r=await call('config_preview',{client,name:legacy?'nova_phone':'naiwa_phone',replace,source,pick})
      if(revision.current===n)show(r)
    }catch(e){if(revision.current===n)fail(message(e))}
    finally{if(revision.current===n)lock(false)}
  }
  useEffect(()=>{
    review(undefined);restore(false)
    if(picked){
      // Never silently replace the user's file with a template after a switch change.
      show(undefined);done(false);lock(false);fail('选项已更改，请重新选择配置文件以校验合并结果。')
    }else void preview(false)
    return ()=>{revision.current++}
  },[client,source,legacy,replace])
  async function apply(action:'write'|'rollback'|'copy'){
    if(busy||(action==='copy'?!!confirm:confirm?.kind!==action))return
    const grant=lastWrite
    if(confirm?.kind==='rollback'&&confirm.receipt!==grant?.receipt)return
    if(confirm?.kind==='write'&&confirm.preview!==data)return
    lock(true);fail('');restore(false)
    try{
      if(action==='rollback'&&grant){
        const {restored}=await call('config_rollback',{backup:grant.backup,confirm:true})
        restore(restored);show(undefined);done(false)
      }else if(action==='write'&&data?.writable&&data.changed){
        const {backup}=await call('config_write',{id:data.id,confirm:true})
        recordWrite({backup,receipt:{client:data.client,name:data.name,when:localTime(new Date().toISOString())}})
        show(undefined)
      }else if(action==='copy'&&data?.changed){
        const {created}=await call('config_apply',{id:data.id})
        done(created);show(undefined)
      }
    }catch(e){
      fail(message(e))
      if(action!=='rollback')show(undefined)
    }finally{
      review(undefined);lock(false)
      if(action==='rollback'&&grant===lastWrite)recordWrite()
    }
  }
  const type=configType(client)
  return <Page title="MCP 配置" note="仅在本机检查常用配置位置。逐个核对变更并确认后，才会备份和写入。">
    <McpConnect/>
    <div className="tool-split config">
      <section className="panel">
        <h3>客户端</h3>
        <div className="client-list">{(Object.keys(clients) as Client[]).map(key=>
          <button key={key} disabled={locked} aria-pressed={client===key} onClick={()=>set(key)}>{clients[key]}<span className="client-check"><Icon name="check" size={15}/></span></button>)}</div>
        <div className="config-switches">
          <Switch on={source} disabled={locked} change={()=>local(!source)}>使用当前 NaiWa 的 Python 和启动脚本</Switch>
          {!source&&<p className="amber state-in">仅在已单独安装 naiwa-phone 命令时关闭。安装版和便携版请保持开启。</p>}
          <Switch on={legacy} disabled={locked} change={()=>alias(!legacy)}>兼容名称 nova_phone</Switch>
          <Switch on={replace} disabled={locked} change={()=>allow(!replace)}>允许更新已有的同名注册</Switch>
        </div>
        <ConfigLocation client={client}/>
        <div className="row"><button className="soft" disabled={locked} onClick={()=>preview(true)}><Icon name="folder" size={16}/>选择配置文件</button>
          <button disabled={locked} className="soft" onClick={()=>preview(false)}>空白模板</button></div>
        <p>预览隐藏旧值和实际路径。保存后保持真机工作台运行，重启客户端，请它只调用 phone_list_devices 验证连接。</p>
      </section>
      <section className="panel code-panel">
        {rollback?<div className="row between"><h3>回滚上次写入</h3>
          {undo&&<code className="code-badge">{clients[undo.client]} · {configType(undo.client)}</code>}</div>:
          <div className="row between"><h3>{picked?'变更预览':'注册预览'}</h3><code className="code-badge">{type} · {picked?'合并':'新建'}</code></div>}
        {!rollback&&data&&<div className="code-frame state-in">
          <div className="code-frame-head">
            <code>{clients[client]} · {type}</code>
            <span>{picked?'合并差异':'仅本机预览 · 隐藏旧值'}</span>
          </div>
          <pre className="scroll">{(picked?data.diff:data.preview).split('\n').map((line,i)=>
            <PreviewLine key={i} line={line} diff={picked}/>)}</pre>
        </div>}
        {error&&<p className="amber" role="alert">{error}</p>}
        {busy&&(!rollback&&!data?<div className="code-frame" aria-busy="true"><p role="status">正在读取配置…</p></div>:<p role="status">正在处理…</p>)}
        {!rollback&&data&&!data.changed&&<p className="mint state-in">已有相同注册，无需修改。</p>}
        {!rollback&&picked&&data?.changed&&!data.writable&&<p className="amber state-in">合并结果超出原位写入上限，请另存配置副本。</p>}
        {!rollback&&saved&&<p role="status" className="mint state-in">已另存配置副本，原文件保持不变。请在 {clients[client]} 中启用新配置。</p>}
        {restored&&<p role="status" className="mint state-in">已回滚，原始文件已恢复。</p>}
        {confirm?<div className="confirm-write" key={confirm.kind}>
          {rollback?(undo?<p>将撤销 {undo.when} 写入 {clients[undo.client]} 的 {undo.name} 注册，从备份恢复原始文件。若文件或备份有改动，将停止回滚。{data&&'当前预览不会写入。'}</p>:
            <p className="amber" role="alert">此回滚请求已失效。可查看原文件同目录下的 .bak 备份。</p>):
            <p>将先在同目录创建 .bak 备份，再把以上变更写入所选的 {clients[client]} {type} 配置。
              {undo&&'写入成功后，仅可在此回滚本次写入。上一次备份仍会保留。'}</p>}
          <div className="row"><button className="soft" disabled={busy} onClick={()=>review(undefined)}>取消</button>
            <button className="primary" disabled={busy||(rollback&&!undo)}
              onClick={e=>{if(e.isTrusted)void apply(confirm.kind)}}>{rollback?'确认回滚':'确认备份并写入'}</button></div>
        </div>:data?.changed&&<div className="row state-in">
          <button className={data.writable?'soft':'primary'} disabled={busy} onClick={()=>apply('copy')}><Icon name="download" size={16}/>另存配置副本</button>
          {data.writable&&<button className="primary" disabled={busy} onClick={()=>review({kind:'write',preview:data})}>写入所选文件</button>}
        </div>}
        {!confirm&&undo&&<div className="callout">
          <p role="status">{undo.when} 已写入 {clients[undo.client]} 的 {undo.name} 注册并创建 .bak 备份。写入后 5 分钟内可回滚。</p>
          <button className="text-btn" disabled={busy} onClick={()=>{fail('');review({kind:'rollback',receipt:undo})}}>回滚上次写入</button>
        </div>}
        {!rollback&&!confirm&&<p className="code-note">写入前会在原文件同目录生成独立 .bak 备份，合并时保留原有注释与其他 MCP 服务。</p>}
      </section>
    </div>
  </Page>
}

function Replay({steps,html,raw,visible}:{steps:Step[];html:string;raw:boolean;visible:boolean}){
  const [pos,seek]=useState(0),[playing,play]=useState(false)
  const active=useRef<HTMLButtonElement>(null)
  useEffect(()=>{
    if(raw){play(false);return}
    if(!playing||!visible)return
    const t=setTimeout(()=>{if(pos>=steps.length-1)play(false);else seek(pos+1)},1250)
    return ()=>clearTimeout(t)
  },[pos,playing,steps.length,visible,raw])
  useLayoutEffect(()=>{
    const options={block:'nearest',container:'nearest',behavior:'instant'} as const
    active.current?.scrollIntoView(options)
  },[pos,raw])
  // The report is immutable. Dragging only changes the previous and next selections.
  const rows=useMemo(()=>steps.map((step,i)=>{
    const summary=describeStep(step)
    return <button key={i} onClick={()=>{play(false);seek(i)}}>
      <span>{step.number}</span><div><b>{step.action} · {step.tool}</b><small>{step.utc} UTC · {step.ms} ms</small></div>
      <span className={summary.caution?'amber':''}>{summary.result}
        {summary.detail&&<small>{summary.detail}</small>}</span>
    </button>
  }),[steps])
  if(raw)return <iframe className="state-in" title="HTML 审计报告" sandbox="" referrerPolicy="no-referrer" srcDoc={html}/>
  if(!rows.length)return <p role="status" className="state-in">本次任务没有可回放的步骤。</p>
  const timeline=rows.slice()
  timeline[pos]=cloneElement(rows[pos],{className:'selected','aria-current':'step',ref:active})
  return <>
    <div className="player">
      <Action name="back" hint="上一步" disabled={pos===0} onClick={()=>{play(false);seek(pos-1)}}/>
      <Action name={playing?'pause':'play'} hint={playing?'暂停':'播放'} onClick={()=>{if(pos===steps.length-1)seek(0);play(!playing)}}/>
      <Action name="right" hint="下一步" disabled={pos===steps.length-1} onClick={()=>{play(false);seek(pos+1)}}/>
      <input aria-label="回放进度" type="range" min="0" max={steps.length-1} value={pos}
        onChange={e=>{play(false);seek(+e.target.value)}}/>
      <small>{pos+1} / {steps.length}</small>
    </div>
    <div className="timeline scroll state-in">{timeline}</div>
  </>
}

export function Audit(){
  const d=useDesk()
  const tasks=d.snapshot.tasks.slice().reverse()
  const [task,set]=useState(d.task||tasks[0]?.task)
  const [report,load]=useState<{task:string;html:string;time?:string}>(),[error,fail]=useState('')
  const [revision,read]=useState(0)
  const [raw,view]=useState(false)
  const selected=tasks.find(t=>t.task===task)
  const html=report?.task===task?report?.html||'':''
  useEffect(()=>{if(!selected&&tasks.length)set(tasks[0].task)},[tasks.length,selected])
  useEffect(()=>{
    let active=true
    // Read a stable snapshot. Incoming steps must not restart the player or
    // cancel an export, or repeatedly load the entire journal in the background.
    load(undefined);fail('')
    if(task)call('report',{task}).then(r=>{if(active)load({task,html:r.html,time:selected?.time})},e=>{if(active)fail(message(e))})
    return ()=>{active=false}
  },[task,revision])
  const steps=useMemo(()=>reportSteps(html),[html])
  const count=Number(steps.at(-1)?.number)||0
  const added=Math.max(0,(selected?.steps||0)-count)
  return <Page title="审计回放" note="按步骤回看本机任务。记录仅包含动作摘要与决定，不保存屏幕或输入内容。">
    <ActivityHeatmap tasks={d.snapshot.tasks} variant="audit"/>
    <div className="tool-split audit">
      <div className="panel task-list">
        <h3>任务记录 <RollingNumber value={tasks.length}/></h3>
        <div className="scroll">{tasks.map(t=>{
          const a=d.snapshot.agents.find(a=>a.task===t.task)
          return <button key={t.task} aria-pressed={task===t.task} onClick={()=>set(t.task)}>
            <Icon name="document" size={16}/><span><b>{agents[t.client||a?.client||'agent']} · {t.device||'本机'}</b>
            <small>{localTime(t.time)}　{t.steps} 步</small></span>
            <small className={t.phase}>{t.storage_failed?'记录异常':phases[t.phase]}</small></button>
        })}</div>
      </div>
      <section className="panel journal">
        <div className="row between"><h3>任务详情</h3><Choices label="报告样式" values={[[false,'逐步回放'],[true,'HTML 报告']]} value={raw} change={view}/></div>
        {steps.length>0&&<div className="row between replay-head">
          <small>{selected?.brand&&brands[selected.brand]} {selected?.device} · {localTime(report?.time)} · {count} 步
            {count&&count>steps.length?' · 节选 '+steps.length+' 步':''}</small>
          {added>0&&<button className="text-btn" onClick={()=>read(n=>n+1)}><Icon name="refresh" size={14}/>更新 <RollingNumber value={added} suffix=" 步"/></button>}
          <SavePlaybook key={'book-'+task} task={selected}/>
          <ExportGif key={task} steps={steps}/>
        </div>}
        {!task||!html?<p role={error?'alert':'status'} className={error?'amber':''}>{error||(!task?'还没有可回放的任务。':'正在读取…')}
          {error&&<button className="text-btn" onClick={()=>read(n=>n+1)}>重试</button>}</p>:
          <Replay key={task+'-'+revision} steps={steps} html={html} raw={raw} visible={d.visible}/>}
      </section>
    </div>
  </Page>
}

export function Tools(){
  const d=useDesk()
  return d.page==='guide'?<CheckPage key={d.target?.device}/>:d.page==='pair'?<Pairing/>:
    d.page==='playbooks'?<Playbooks/>:d.page==='config'?<Config/>:d.page==='audit'?<Audit/>:
    <Page title="偏好设置" note="镜像参数在应用连接设置后生效。显示偏好只保存在本机。">
      <div className="tool-split"><section className="panel"><Settings key={get().target?.device}/></section>
        <section className="panel">
          <button className="soft wide settings-guide" onClick={()=>showTutorial()}><Icon name="book" size={16}/>重新打开新手教程</button>
          <Shortcuts/>
        </section></div>
    </Page>
}
