// SPDX-License-Identifier: Apache-2.0
import {useEffect,useRef,useState} from 'react'
import type {MouseEvent} from 'react'
import {call,display,message,same,targetOf} from './api'
import type {Application,Bound,Task} from './api'
import {Icon} from './art'
import {get,navigate,refresh,toast,useDesk} from './desk'
import type {State} from './desk'
import type {Book,Library,Run,Step} from './playbookTypes'
import './playbooks.css'

const placeholders:Record<string,string>={
  'org.example.notes':'便签','org.example.reader':'阅读器','org.example.calculator':'计算器'
}
const screens={current:'当前屏幕',main:'仅限主屏',virtual:'仅限独立屏'}
const criteria={foreground:'应用在前台',focused:'输入框获得焦点',changed:'界面发生变化',matches:'回读与输入一致',confirmed:'机主确认'}
const actions={launch:'打开应用',focus:'定位输入框',click:'点击控件',text:'写入空输入框',confirm:'暂停核对',verify:'核对前台应用'}
const states={ready:'等待执行',working:'正在核验',confirm:'等待本人确认',paused:'已暂停',uncertain:'待核对结果',done:'已完成'}
const problems:Record<string,string>={
  invalid_playbook:'无法识别此剧本，请核对 JSON 版本、权限和步骤。',
  invalid_parameters:'请核对每个参数的类型和范围，移除空白值或敏感内容。',
  playbook_limit:'本地剧本已达上限。',playbook_storage:'无法访问本地剧本库，请检查文件权限和可用空间。',
  playbook_busy:'请先完成或结束当前剧本。',stale_playbook:'运行进度已变化，请重新读取。',
  confirmation_required:'请由本人核对并确认当前步骤。',app_mismatch:'前台应用或所选应用与声明不符，请核对手机。',
  screen_mismatch:'当前设备或屏幕与剧本不符，请在工作台选择原屏幕。',
  no_reusable_task:'本次任务没有可安全复用的完整步骤。',
  control_not_unique:'未能定位唯一的目标控件，请检查当前页面。',editor_not_empty:'请在手机上选用空输入框，保留现有内容。',
  checkpoint_unverified:'尚未核实成功条件，请先查看手机画面。',
  screen_protected:'屏幕受保护，请由本人在手机上操作。',
  tool_disabled:'机主已停用这项操作。',blocked_app:'此应用受保护或已被机主排除。',
  approval_denied:'机主已拒绝本次操作。',stale_session:'原租约已失效，请先核对设备和屏幕。'
}
function explain(error:unknown){
  const code=error instanceof Error?error.message:String(error)
  return Object.hasOwn(problems,code)?problems[code]:message(error)
}

export function SavePlaybook({task}:{task?:Task}){
  const [busy,set]=useState(false)
  const saving=useRef(false)
  if(!task||task.storage_failed||task.phase!=='done')return null
  async function save(e:MouseEvent,id:string){
    if(!e.isTrusted||e.detail>1||saving.current)return
    const button=e.currentTarget
    saving.current=true
    set(true)
    try{
      const book=await call('playbook_save',{task:id})
      toast('已保存到本地剧本库')
      if(get().page==='audit'&&button.isConnected)await navigate('playbooks',book.id)
    }catch(error){toast(explain(error))}
    finally{saving.current=false;set(false)}
  }
  return <button className={busy?'soft turning':'soft'} aria-busy={busy} disabled={busy} onClick={e=>save(e,task.task)}
    title="保留可复用的动作，输入内容需重新填写"><Icon name={busy?'refresh':'book'} size={14}/>{busy?'保存剧本中':'保存为剧本'}</button>
}

// Tool pages have no video subscriber. Bind the owner's explicit gesture to
// the selected mirror's status and let the daemon freshly inspect its scene.
function blocked(d:State,book:Book,run?:Run){
  const s=d.surface
  if(!d.live||!d.visible||!d.pane||!s?.online||s.child||!same(s,d.pane)||!s.video.generation)
    return '请在工作台连接并查看目标屏幕。'
  if(run&&!same(s,run))return problems.screen_mismatch
  if(s.human||d.snapshot.handoffs.includes(s.device))return '机主正在接管，请先在工作台恢复 Agent。'
  if(s.capabilities?.control==='blocked')return '请先在手机上授权 Companion 操控主屏。'
  if((!run&&s.busy)||d.reviewing||d.busy||d.moving)return '请先结束当前操作，再继续。'
  const pref=book.permissions.screen
  if(pref!=='current'&&s.virtual!==(pref==='virtual'))return '请在工作台切换到'+display(pref==='virtual')+'。'
  return ''
}
function bound(d:State,book:Book,run?:Run):Bound|undefined{
  const current=get(),s=d.surface,live=current.surface
  if(current.page!=='playbooks'||!s||!live||blocked(current,book,run)||!same(s,live)||
    current.pane?.pane!==d.pane?.pane||s.epoch!==live.epoch||s.video.stream!==live.video.stream||
    s.video.generation!==live.video.generation)return
  return {...targetOf(s),epoch:s.epoch,stream:s.video.stream,generation:s.video.generation}
}

type Fields=Record<string,string>
function valuesOf(book:Book,fields:Fields){
  const values:[string,string|number][]=[]
  for(const [name,param] of Object.entries(book.parameters)){
    const value=Object.hasOwn(fields,name)?fields[name]:String(param.default)
    if(param.type==='integer'){
      if(!/^(0|[1-9]\d{0,2})$/.test(value))return
      values.push([name,Number(value)])
    }else{
      if(!value.trim()||[...value].length>256||/[\p{C}\p{Zl}\p{Zp}]/u.test(value))return
      values.push([name,value])
    }
  }
  return Object.fromEntries(values)
}

function Plan({book,apps,run}:{book:Book;apps:string[];run?:Run}){
  const active=useRef<HTMLLIElement>(null)
  useEffect(()=>{
    const options={block:'nearest',container:'nearest'} as const
    active.current?.scrollIntoView(options)
  },[run?.index])
  function app(step:Step){return apps[book.permissions.apps.indexOf(step.app)]||step.app}
  return <ol className="book-plan scroll" aria-label="操作和成功条件">
    {book.steps.map((step,index)=>{
      const current=run?.index===index,done=!!run&&index<run.index
      return <li key={step.checkpoint} ref={current?active:undefined} aria-current={current?'step':undefined}>
        <span className={done?'verified':''} role={done?'img':undefined} aria-label={done?'第 '+(index+1)+' 步已核验':undefined}>
          <span aria-hidden={done}>{index+1}</span><Icon name="check" size={15}/>
        </span>
        <div><span><b>{actions[step.action]}</b>
          {step.parameter&&<> · <bdi>{book.parameters[step.parameter].label}</bdi></>}
          {step.selector&&<> · <code>{step.selector}</code></>}</span>
          <small><bdi>{app(step)}</bdi> · {criteria[step.success]}</small>
          {step.note&&<p>剧本说明「<bdi>{step.note}</bdi>」</p>}
        </div>
      </li>
    })}
  </ol>
}

type Perform=(event:MouseEvent,work:()=>Promise<void>)=>void
type Values=Record<string,string|number>
type DetailProps={
  book:Book;run?:Run;review?:Values;other:boolean;locked:boolean
  perform:Perform;update:(run?:Run,values?:Values)=>void
}
function Detail({book,run,review,other,locked,perform,update}:DetailProps){
  const d=useDesk()
  const [fields,edit]=useState<Fields>({})
  const [mappings,bind]=useState<Fields>({})
  const [inventory,load]=useState<Application[]>()
  const [error,fail]=useState('')
  const [version,reload]=useState(0)
  const [ending,ask]=useState(false)
  const {permissions,steps}=book
  const required=d.host.demo||run?[]:permissions.apps.filter(app=>Object.hasOwn(placeholders,app))
  const apps=run?.apps??permissions.apps.map(pkg=>mappings[pkg]||pkg)
  const missing=required.some(pkg=>!inventory?.some(a=>a.package===mappings[pkg]))
  const distinct=new Set(apps).size===apps.length
  const issue=blocked(d,book,run)
  const listApps=!!required.length&&!issue&&!other
  const target=run??d.pane
  const values=valuesOf(book,fields)
  const params=Object.entries(book.parameters)
  const confirm=run?.state==='confirm'
  const unknown=run?.state==='uncertain'
  const done=run?.state==='done'
  const working=run?.state==='working'
  const progress=run?run.index+' / '+steps.length:steps.length+' 步'
  useEffect(()=>{
    if(!listApps||!d.pane)return
    let live=true
    load(undefined);fail('')
    call('apps',{...targetOf(d.pane),query:'',refresh:version>0}).then(
      r=>{if(live)load(r.apps)},e=>{if(live)fail(explain(e))})
    return ()=>{live=false}
  },[listApps,version,d.pane?.pane])

  function execute(event:MouseEvent){
    if(locked||working||other||issue||done||ending||!run&&(!values||missing||!distinct))return
    perform(event,async()=>{
      const frame=bound(d,book,run)
      if(!frame)throw Error('target_changed')
      if(run){
        update(await call('playbook_advance',{...frame,id:run.id,revision:run.revision,confirm}))
      }else if(values){
        const started=await call('playbook_start',{...frame,id:book.id,values,mappings,confirm:true})
        update(started,values)
      }
      refresh()
    })
  }
  return <section className="panel book-detail state-in">
    <div className="row between">
      <h3><bdi>{book.goal}</bdi></h3>
      <button className="text-btn" disabled={locked} onClick={e=>perform(e,async()=>{
        await call('playbook_export',{id:book.id})
        toast('已导出剧本 JSON，参数仅保留默认值')
      })}><Icon name="download" size={14}/>导出 JSON</button>
    </div>
    <dl className="book-scope">
      <dt>设备与屏幕</dt><dd>{target?<><bdi>{target.device}</bdi> · <b>{display(target.virtual)}</b></>:'未连接'} · {screens[permissions.screen]}</dd>
      <dt>涉及应用</dt><dd>{apps.map((app,index)=><code key={index}>{app}</code>)}</dd>
      <dt>本人确认</dt><dd>{permissions.confirmation?steps.filter(s=>s.action==='confirm').length+' 个停靠点':'无预设停靠点'} · 风险操作仍需单次复核</dd>
    </dl>
    {listApps&&<div className="book-fields">
      <div className="row between"><b>为示例选择本机应用</b>
        <button className={!inventory&&!error?'text-btn turning':'text-btn'} disabled={locked||!inventory&&!error} onClick={()=>reload(v=>v+1)}><Icon name="refresh" size={14}/>刷新</button></div>
      {required.map(pkg=><label key={pkg}><span>{placeholders[pkg]}</span>
        <select disabled={locked||!inventory?.length} value={mappings[pkg]||''} onChange={e=>bind({...mappings,[pkg]:e.target.value})}>
          <option value="">{!inventory&&!error?'正在读取应用…':'请选择应用'}</option>
          {inventory?.map(a=><option value={a.package} key={a.package}>{a.name} · {a.package}</option>)}
        </select></label>)}
      {error?<p role="alert" className="amber">{error}</p>:inventory&&!inventory.length?<p>暂无可用应用，请检查手机授权。</p>:
        !distinct?<p className="amber state-in">请为每项选择不同的应用。</p>:
        <small>请核对包名。需要输入时，请先准备空白输入框。</small>}
    </div>}
    {!done&&params.length>0&&(!run||review)&&<div className="book-fields">
      <b>本次参数</b>
      {params.map(([name,p])=><label key={name}>
        <span><bdi>{p.label}</bdi><small>{p.type==='integer'?'整数 0–999':'文本 1–256 字符'}</small></span>
        {run?<bdi>{review?.[name]}</bdi>:<input autoComplete="off" spellCheck={false} disabled={locked||other}
          inputMode={p.type==='integer'?'numeric':'text'} value={Object.hasOwn(fields,name)?fields[name]:String(p.default)}
          placeholder="本次填写" onChange={e=>edit({...fields,[name]:e.target.value})}/>}
      </label>)}
      {!run&&<small className={values?'':'amber'}>{values?'请勿填写口令、验证码或其他敏感信息。':'请按标注填写所有参数，文字不能全为空白。'}</small>}
    </div>}
    <div className="row between book-progress">
      <b>{run?'执行进度':'步骤与成功条件'}</b>
      <small role="status"><span key={run?.state} className="state-in">{run&&states[run.state]+' · '}{progress}</span></small>
      {run&&<i aria-hidden="true" style={{transform:'scaleX('+run.index/steps.length+')'}}/>}
    </div>
    <Plan book={book} apps={apps} run={run}/>
    {other?<p>已有剧本在运行。请在左侧选择当前剧本，完成或结束后再开始。</p>:done?
      <div className="row between state-in"><b role="status" className="book-success">所有步骤均已核验</b>
        <button className="soft" disabled={locked} onClick={()=>update()}>再次使用</button></div>:
      <>
        {run?.error&&<p className="amber" role="alert">{explain(run.error)}</p>}
        {issue?<p className="amber state-in">{issue} <button className="text-btn" onClick={()=>navigate('overview')}>去工作台</button></p>:
          run&&<p key={working?'ready':run.state} className={unknown||confirm?'callout':'state-in'}>{unknown?'此步可能已派发。请先查看手机，只重新核验结果，不重发操作。':
            confirm?'请核对当前应用和上方剧本说明，仅在本人确认后继续。':
            run.state==='paused'?'此步尚未派发，请核对画面后从此步继续。':
            '每步核验后保留进度，本次服务退出后失效。F8 可接管设备。'}</p>}
        {ending&&run?<div key="end" className="row between state-in">
          <span>结束后将放弃本次进度。</span>
          <button className="soft" disabled={locked} onClick={()=>ask(false)}>返回</button>
          <button className="primary" disabled={locked} onClick={e=>perform(e,async()=>{
            await call('playbook_cancel',{id:run.id});update();refresh()
          })}>确认结束</button>
        </div>:<div key="continue" className="row book-controls state-in">
          {!run&&!issue&&<p>本次授权后逐步执行。F8 立即冻结新派发并作废旧租约。</p>}
          {run&&<><button className="text-btn" disabled={locked} onClick={()=>ask(true)}>结束运行</button>
            <button className="soft" onClick={()=>navigate('overview')}><Icon name="phone" size={15}/>查看手机</button></>}
          <button className="primary" key={run?.revision} aria-busy={working} disabled={locked||!!issue||working||!run&&(!values||missing||!distinct)} onClick={execute}>
            {!run?'确认授权并开始':working?'正在核验…':unknown?'只核验结果':confirm?'本人确认此步':
              run.state==='paused'?'从第 '+(run.index+1)+' 步继续':'执行第 '+(run.index+1)+' 步'}
          </button>
        </div>}
      </>}
  </section>
}

export function Playbooks(){
  const d=useDesk()
  const [library,set]=useState<Library>()
  const [selected,choose]=useState(d.task)
  const [busy,wait]=useState(false)
  const [error,fail]=useState('')
  const [revision,read]=useState(0)
  const [stale,freeze]=useState(false)
  // Never reconstruct a resumed draft from the book's defaults.
  const [review,remember]=useState<{id:string;values:Values}>()
  const lock=useRef(false)
  const run=library?.run
  const books=library?.books??[]
  const book=books.find(b=>b.id===selected)??books.find(b=>b.id===run?.book)??books[0]
  const locked=busy||stale||!d.visible||!d.live
  function update(next?:Run,values?:Values){
    if(!next||next.state==='done')remember(undefined)
    else if(values)remember({id:next.id,values})
    if(!next&&run)choose(run.book)
    set(prev=>prev&&{books:prev.books,run:next})
  }
  useEffect(()=>{
    if(!d.visible||!d.live){remember(undefined);return}
    let live=true
    freeze(true);fail('')
    call('playbook_list').then(result=>{
      if(!live)return
      set(result);freeze(false)
    },e=>{if(live)fail(explain(e))})
    return ()=>{live=false}
  },[revision,d.visible,d.live])

  // Only read progress in the background. A lost IPC reply must never become
  // a second start, another approval, or an automatic replay of a phone action.
  useEffect(()=>{
    if(!run||run.state!=='working'||locked)return
    let live=true
    const timer=setTimeout(async()=>{
      try{
        const result=await call('playbook_status',{id:run.id})
        if(!live||lock.current)return
        update(result)
        if(result.state!=='working')refresh()
      }catch(e){
        if(live&&!lock.current){freeze(true);fail(explain(e))}
      }
    },400)
    return ()=>{live=false;clearTimeout(timer)}
  },[run,locked])

  async function perform(e:MouseEvent,work:()=>Promise<void>){
    if(!e.isTrusted||e.detail>1||locked||lock.current||get().page!=='playbooks')return
    lock.current=true
    wait(true);fail('')
    try{await work()}
    catch(e){
      const code=e instanceof Error?e.message:String(e)
      if(['stale_playbook','playbook_busy','lost_connection','dispatch_outcome_unknown'].includes(code))freeze(true)
      if(code!=='native_cancelled')fail(explain(e))
    }finally{lock.current=false;wait(false)}
  }
  return <article className="tool-page scroll state-in">
    <header className="tool-top">
      <button className="text-btn" onClick={()=>navigate('overview')}><Icon name="back" size={14}/>工作台</button>
      <h2>任务剧本</h2>
      <p>从示例开始，或在审计回放中保存完成的任务。{d.host.demo?
        '离线演示使用临时剧本库，请在退出前导出 JSON。':'剧本保存在本机，可通过 JSON 迁移。'}</p>
    </header>
    <div className="tool-split book-columns">
      <section className="panel book-library">
        <div className="row between"><h3>剧本库</h3>
          <button className="text-btn" disabled={locked||!library} onClick={e=>perform(e,async()=>{
            const {id}=await call('playbook_import')
            choose(id);freeze(true);read(n=>n+1)
          })}><Icon name="upload" size={14}/>导入 JSON</button>
        </div>
        <div className="scroll">{books.map(b=>
          <button className="book-choice" key={b.id} disabled={busy} aria-pressed={b.id===book?.id}
            onClick={()=>{choose(b.id);if(!stale)fail('')}}>
            <bdi>{b.goal}</bdi>
            <small>{b.official?'官方示例':'本地'} · {b.steps.length} 步
              {run?.book===b.id&&<strong> · {states[run.state]}</strong>}</small>
          </button>)}</div>
        <button className="text-btn" onClick={()=>navigate('audit')}>从审计回放保存 <Icon name="right" size={14}/></button>
      </section>
      <div className="book-content">
        {error&&<div className="panel row between book-problem state-in">
          <p className="amber" role="alert">{error}</p>
          <button className="soft" disabled={busy} onClick={()=>read(n=>n+1)}>重新读取</button>
        </div>}
        {book?<Detail key={[book.id,d.pane?.pane,run?.id].join('/')} book={book} perform={perform} update={update}
          review={review?.id===run?.id?review?.values:undefined}
          locked={locked} run={run?.book===book.id?run:undefined} other={!!run&&run.state!=='done'&&run.book!==book.id}/>:
          !error&&<p role="status">{!d.live?'等待本机服务恢复…':library?'暂无本地剧本。':'正在读取本地剧本…'}</p>}
      </div>
    </div>
  </article>
}
