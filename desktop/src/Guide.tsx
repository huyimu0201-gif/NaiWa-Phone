// SPDX-License-Identifier: Apache-2.0
import {useLayoutEffect,useRef,useState} from 'react'
import * as m from 'motion/react-m'
import {Icon} from './art'
import type {Glyph} from './art'
import {dismissTutorial,navigate,sheet,useDesk} from './desk'
import {GuideRoute,GuideTurn} from './GuideRoutes'
import type {Route} from './GuideRoutes'
import type {Layout} from './workspace'
import {placeNote} from './guidePlacement'
import {effectSpring,exitTransition,transitionFor} from './motion'
import {RollingNumber} from './NumberRoll'
import {useStill} from './transition'

type Scene=Route|'welcome'
type Point='devices'|'pair'|'config'|'settings'|'guide'|'audit'|'apps'|'files'|'connect'|'keys'|'compact'|'policy'|'handoff'
const labels:Record<Point,string>={
  devices:'刷新设备',pair:'无线配对',config:'MCP 配置',settings:'偏好设置',guide:'设备体检',audit:'审计回放',
  apps:'应用',files:'文件',connect:'连接',keys:'快捷键',compact:'收起工作台',policy:'审批模式',handoff:'F8 接管',
}
const routes:{route:Route;icon:Glyph;name:string;example:string;title:string}[]=[
  {route:'mirror',icon:'phone',name:'我只想免费投屏',example:'无需 AI，USB 免装或无线扫码',title:'把手机投到电脑'},
  {route:'local',icon:'mcp',name:'我有本机 AI 客户端',example:'Codex、Claude、Cursor、agy、DSH、Muse Code',title:'一句话接入 Agent'},
  {route:'cloud',icon:'cloud',name:'我用网页或手机上的 AI',example:'Meta Muse、MuseLink 与云端直连',title:'让 Muse 连接手机'},
  {route:'dev',icon:'terminal',name:'我是开发者',example:'命令行、双模式 MCP 和工具清单',title:'从命令行开始'},
]
function firstPoint(route:Route,alternate:boolean):Point{
  if(route==='mirror')return alternate?'pair':'devices'
  if(route==='cloud'&&alternate)return 'settings'
  return 'config'
}

type Tip={point:Point;key?:string;heading:string;body:string}
type Note={title:string;tips:Tip[]}
const basics:Note={title:'用鼠标和键盘操控',tips:[
  {point:'keys',heading:'在电脑上回消息',key:'Alt + K',body:'点输入框后直接打字。滚轮滑动，右键返回，中键回主页。快捷键表里还有复制和粘贴。'},
  {point:'compact',heading:'只留下悬浮手机',key:'Alt + S',body:'按住 Alt 拖动机身，Ctrl 加滚轮缩放。鼠标靠近顶边可呼出胶囊，Alt + P 切换置顶。'},
  {point:'guide',heading:'有画面却点不动',body:'选中设备，打开体检核对触控权限和文字输入。按手机品牌查看授权步骤。'},
]}
const apps:Note={title:'让两个应用并排用',tips:[
  {point:'apps',heading:'开一个独立副窗',key:'Alt + D',body:'在 USB 主屏或演示主屏打开「应用」，点应用旁的「独立窗口」。例如主屏看笔记，副窗用计算器。'},
  {point:'files',heading:'传照片和文档',body:'打开「文件」选目录，再把文件拖入。直接拖到镜像会发往 Download。需要授权时先在手机上确认。'},
  {point:'connect',heading:'切换主屏与独立屏',body:'独立屏刚连接时可能是空的，点「应用」选择要打开的应用。若已在主屏使用，请先保存并关闭它，或手动切回主屏。Companion 只支持主屏。'},
]}
const companion:Note={title:'用好 Companion',tips:[
  {point:'connect',heading:'从 USB 主屏安装',body:'普通投屏无需安装。使用含签名 APK 的发布版时，连接 USB 主屏，结束该手机上的 Agent 任务，在「连接」点「一键安装 Companion」。'},
  {point:'connect',heading:'局域网三步配对',body:'在「无线配对」选择 Companion，生成电脑证书。手机导入 desktop.crt，导出 phone.crt 给电脑。逐位核对双方指纹，再保存配置并连接主屏。'},
  {point:'guide',heading:'授权操控与投屏',body:'需要操控时，先开启无障碍权限并勾选本次操控。点「开始加密投屏」，确认共享后切到普通应用。需要中文直写时启用并切换到 NaiWa 电脑键盘。'},
]}
const control:Note={title:'随时把手机接回来',tips:[
  {point:'handoff',heading:'接管当前设备',key:'F8',body:'前台按 F8 立即冻结新派发并作废旧租约。已发出的动作可能完成。协作时首次点画面只接管，点「继续」交还。'},
  {point:'policy',heading:'默认审批与严格模式',body:'受保护页面由你确认一次后执行。密码与支付 PIN 始终禁止。打开「严格模式」可逐次复核更多操作。'},
  {point:'audit',heading:'回看刚才做了什么',body:'在审计回放选择任务，逐步查看动作与决定，也能导出复盘 GIF。回放不会操作手机。'},
]}

// Only mounted scenes decode. Transfer ownership of one bitmap, drop the source
// immediately, and release the surface on route change, hide or dialog teardown.
function Artwork({scene}:{scene:Scene}){
  const ref=useRef<HTMLCanvasElement>(null)
  const still=useStill()
  const [painted,ready]=useState<Scene>()
  useLayoutEffect(()=>{
    const canvas=ref.current!,image=new Image()
    const surface=canvas.getContext('bitmaprenderer')
    let active=true
    image.decoding='async'
    image.src='./guide-'+scene+'.webp'
    void image.decode().then(async()=>{
      if(!active)return
      const bitmap=await createImageBitmap(image)
      try{
        if(!active)return
        canvas.width=bitmap.width
        canvas.height=bitmap.height
        if(surface)surface.transferFromImageBitmap(bitmap)
        else canvas.getContext('2d')?.drawImage(bitmap,0,0)
        ready(scene)
      }finally{bitmap.close()}
    }).catch(()=>{/* The heading remains usable if artwork cannot be decoded. */})
      .finally(()=>image.removeAttribute('src'))
    return ()=>{
      active=false
      image.removeAttribute('src')
      surface?.transferFromImageBitmap(null)
      canvas.width=canvas.height=0
    }
  },[scene])
  return <m.canvas className="guide-art" data-scene={scene} ref={ref} aria-hidden="true" width="0" height="0"
    initial={false} animate={{opacity:painted===scene?1:0}}
    transition={still||painted!==scene?{duration:0}:effectSpring}/>
}

const sidebarPoints:Point[]=['devices','pair','config','settings','audit','guide']
function usePosition(point:Point|undefined,layout:Layout){
  const note=useRef<HTMLElement>(null)
  const marker=useRef<HTMLDivElement>(null)
  const sidebar=point&&sidebarPoints.includes(point)
  useLayoutEffect(()=>{
    if(!sidebar||!layout.overlay)return
    layout.show(true)
    return ()=>layout.show(false)
  },[sidebar,layout.overlay,layout.show])
  useLayoutEffect(()=>{
    const card=note.current!,ring=marker.current
    const video=document.querySelector<HTMLCanvasElement>('[data-testid=mirror]')!
    const anchor=point&&document.querySelector<HTMLElement>('[data-guide="'+point+'"]')
    if(anchor)anchor.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'})
    function position(){
      const bounds=anchor?.getBoundingClientRect()
      const r=bounds&&bounds.width>0&&bounds.height>0&&bounds.left>=0&&bounds.right<=innerWidth
        &&bounds.top>=0&&bounds.bottom<=innerHeight?bounds:undefined
      // The card is laid out against the final slot, never the animated FLIP rect.
      const slot=stage.querySelector('.handset-space')!.getBoundingClientRect()
      const center=(slot.left+slot.right)/2
      const half=Math.ceil(video.offsetWidth/2)
      const {left,size,leftSide}=placeNote(innerWidth,{left:center-half,right:center+half},r)
      let shift=0,highlight=!!r
      if(r&&r.right+8>left&&r.left-8<left+size){
        const height=card.offsetHeight
        const top=(innerHeight-height)/2
        const above=r.top-height-16,below=r.bottom+16
        if(above>=16)shift=Math.min(0,above-top)
        else if(below+height<=innerHeight-16)shift=Math.max(0,below-top)
        else highlight=false
      }
      card.style.left=left+'px'
      card.style.width=size+'px'
      card.style.translate=shift?'0 '+shift+'px':'none'
      if(!ring)return
      ring.hidden=!highlight
      if(!r)return
      Object.assign(ring.style,{left:r.left-4+'px',top:r.top-4+'px',width:r.width+8+'px',height:r.height+8+'px'})
      ring.classList.toggle('point-left',leftSide)
      const gap=leftSide?r.left-left-size:left-r.right
      ring.classList.toggle('pin-only',gap<144)
    }
    const stage=document.querySelector<HTMLElement>('.stage')!
    position()
    // Layout notifications only. Never remeasure the video on the frame clock.
    const observer=new ResizeObserver(position)
    observer.observe(card)
    observer.observe(video)
    if(anchor)observer.observe(anchor)
    observer.observe(stage)
    for(const part of document.querySelectorAll('.inspector-part,.sidebar,.handset-space'))observer.observe(part)
    const sidebar=document.querySelector('.sidebar')
    const animations=sidebar?.getAnimations()??[]
    for(const animation of animations)animation.addEventListener('finish',position)
    window.addEventListener('resize',position)
    function scroll(e:Event){
      if(anchor&&e.target instanceof Element&&e.target.contains(anchor))position()
    }
    document.addEventListener('scroll',scroll,true)
    return ()=>{
      observer.disconnect()
      for(const animation of animations)animation.removeEventListener('finish',position)
      window.removeEventListener('resize',position)
      document.removeEventListener('scroll',scroll,true)
    }
  },[point,layout.peek,layout.rail,layout.inspector])
  return {note,marker}
}

function openPoint(point:Point){
  dismissTutorial()
  if(point==='apps'||point==='files'||point==='connect'||point==='keys')sheet(point)
  else if(point==='devices')sheet('connect')
  else if(point==='policy')void navigate('settings')
  else if(point!=='handoff'&&point!=='compact')void navigate(point)
}

export function Guide({layout}:{layout:Layout}){
  const {host}=useDesk()
  const still=useStill()
  const dialog=useRef<HTMLDialogElement>(null)
  const [closing,close]=useState(false)
  const [route,pick]=useState<Route>()
  const [step,move]=useState(0)
  const [alternate,choose]=useState(false)
  const [tip,select]=useState(0)
  const profile=routes.find(item=>item.route===route)
  const notes=route==='mirror'?[basics,apps,companion]:[control,basics,apps,companion]
  const current=step?notes[step-1]:undefined
  const point=route?current?.tips[tip].point??firstPoint(route,alternate):undefined
  const {note,marker}=usePosition(point,layout)
  const title=useRef<HTMLHeadingElement>(null)
  const scroll=useRef<HTMLDivElement>(null)
  const last=step===notes.length
  const page=(route??'start')+step
  const resize=page+String(alternate)+point
  const transition=still?transitionFor(true):{...transitionFor(false),layout:effectSpring}
  useLayoutEffect(()=>{
    const modal=dialog.current!
    modal.showModal()
    return ()=>modal.close()
  },[])
  useLayoutEffect(()=>{
    if(scroll.current)scroll.current.scrollTop=0
    title.current?.focus({preventScroll:true})
  },[step,route])
  useLayoutEffect(()=>{
    if(still&&closing)dismissTutorial()
  },[still,closing])
  function dismiss(){
    if(still)dismissTutorial()
    else close(true)
  }
  function back(){
    select(0)
    if(step)move(step-1)
    else{pick(undefined);choose(false)}
  }
  function next(){
    if(last)return dismiss()
    select(0);move(step+1)
  }
  return <dialog ref={dialog} aria-labelledby="note-title" className="guide-dialog"
    onCancel={e=>{e.preventDefault();dismiss()}}
    onClick={e=>{if(e.target===e.currentTarget)dismiss()}}
    onKeyDown={e=>{
      if(closing||!route||e.target instanceof HTMLSelectElement||e.altKey||e.metaKey||e.ctrlKey||e.repeat)return
      if(e.key==='ArrowLeft')back()
      if(e.key==='ArrowRight')next()
    }}>
    <m.div className="guide-shade" aria-hidden="true" initial={still?false:{opacity:0}}
      animate={{opacity:closing?0:1}} transition={still?{duration:0}:closing?exitTransition:effectSpring}>
      {point?<div key={point} ref={marker} className="guide-ring" data-point={point}>
        <m.span initial={still?false:{opacity:0,transform:'scale(.96)'}} animate={{opacity:1,transform:'scale(1)'}}
          transition={transition}><i/>{labels[point]}</m.span>
      </div>:<div className="guide-dim"/>}
    </m.div>
    <m.article ref={note} data-route={route??'welcome'} className="guide-note"
      layout={!still} layoutDependency={resize} style={{borderRadius:24}} {...(closing?{inert:''}:{})}
      variants={{open:{opacity:1,transform:'translateY(0px) scale(1)'},closed:{opacity:0,transform:'translateY(5px) scale(.985)'}}}
      initial={still?false:'closed'} animate={closing?'closed':'open'} transition={closing?exitTransition:transition}
      onAnimationComplete={target=>{if(target==='closed')dismissTutorial()}}>
      <m.header className="guide-hero" layout={still?false:'position'} layoutDependency={resize} transition={transition}>
        <Artwork scene={route??'welcome'}/>
        <div key={page} className="guide-heading state-in">
          <small>{route?profile?.name:'NaiWa Phone'}</small>
          <h2 tabIndex={-1} id="note-title" ref={title}>{current?.title??profile?.title??'想怎么用手机？'}</h2>
          {!route&&<p>选一种，跟奶蛙走一遍。</p>}
        </div>
        <button className="guide-skip" title="关闭教程 · Esc" aria-keyshortcuts="Escape" onClick={dismiss}>跳过</button>
      </m.header>
      <m.div ref={scroll} className="guide-body scroll" layoutScroll
        layout={still?false:'position'} layoutDependency={resize} transition={transition}>
        <GuideTurn key={page} immediate={!current}>
          {!route?<div className="guide-paths">{routes.map(r=>
            <button key={r.route} data-path={r.route} onClick={()=>pick(r.route)}>
              <span className="route-icon"><Icon name={r.icon} size={21}/></span>
              <span><b>{r.name}</b><small>{r.example}</small></span>
              <Icon name="right" size={16}/>
            </button>)}</div>:current?<div className="guide-tips">
            {current.tips.map((t,i)=><button key={t.heading} className="tour-tip" aria-pressed={i===tip} onClick={()=>select(i)}>
              {i===tip&&<m.i aria-hidden="true" layoutId={still?undefined:'tour-pointer-'+page} transition={transition}/>}
              <span className="row"><b>{t.heading}</b>{t.key&&<kbd>{t.key}</kbd>}</span>
              <span>{t.body}</span>
            </button>)}
          </div>:<GuideRoute route={route} alternate={alternate} choose={choose}/>}
        </GuideTurn>
      </m.div>
      {!route?<footer className="guide-caption">
        <Icon name="help" size={15}/>{host.demo?'当前是离线演示。':''}随时从帮助或偏好设置重新打开
      </footer>:<m.footer className="row guide-foot" layout={still?false:'position'} layoutDependency={resize} transition={transition}>
        <button className="text-btn" onClick={back}><Icon name="back" size={14}/>{step?'上一步':'重选'}</button>
        <small aria-live="polite"><RollingNumber value={step+1}/> / {notes.length+1}</small>
        <span className="spring"/>
        {point&&point!=='handoff'&&point!=='compact'&&
          <button className="soft jump" onClick={()=>openPoint(point)}>打开{point==='devices'?'连接':point==='config'?' MCP 配置':labels[point]}<Icon name="open" size={14}/></button>}
        <button className="primary" onClick={next}>{last?'完成':'下一步'}<Icon name={last?'check':'next'} size={15}/></button>
      </m.footer>}
    </m.article>
  </dialog>
}
