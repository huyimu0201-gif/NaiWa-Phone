// SPDX-License-Identifier: Apache-2.0
import {createRoot} from 'react-dom/client'
import {useEffect} from 'react'
import {Grips,Handset} from './Handset'
import {Approval} from './Review'
import {Inspector,Sidebar,StageIdleHeatmap,Titlebar,WorkspaceFooter,WorkspaceHeader,StudioTools} from './Studio'
import {Guide} from './Guide'
import {Tools} from './Tools'
import {refresh,showTutorial,start,useDesk} from './desk'
import {MotionRoot,Notifications,useStill} from './transition'
import {layoutStyle,ThemeContext,useLayout,useTheme} from './workspace'
import './base.css'
import './phone.css'
import './studio.css'
import './pets.css'
import './guide.css'

function App(){
  const d=useDesk(),studio=d.host.studio
  const layout=useLayout(),theme=useTheme()
  const still=useStill()
  const overview=!studio||d.page==='overview'
  useEffect(()=>{void start()},[])
  useEffect(()=>{
    if(studio&&overview&&d.live&&!d.moving&&d.visible&&!d.busy)void showTutorial(true)
  },[studio,overview,d.live,d.moving,d.visible,d.busy])
  return <ThemeContext.Provider value={theme}><main className={(studio?'studio':'compact')+(still?' reduce':'')+(d.moving?' moving':'')+(d.host.child?' child':'')}
    style={studio?layoutStyle(layout):undefined} data-rail={layout.rail} data-page={d.page}
    data-engine={d.host.demo?'demo':'local'} data-live={d.live} data-playing={d.presented}>
    {studio&&<><Titlebar layout={layout} theme={theme}/><Sidebar layout={layout}/><Grips/></>}
    <div className="stage" hidden={!overview} data-idle={studio&&!d.pane&&!d.presented?'true':undefined}>
      {studio&&<WorkspaceHeader/>}
      <div className="stage-body">
        {!d.initialized&&d.fault?<section className="panel connection-status" role="alert">
          <h3>本机服务未就绪</h3>
          <p>{d.fault}</p>
          <button className="primary" onClick={refresh}>重试连接</button>
        </section>:<Handset/>}
        {studio&&<StageIdleHeatmap/>}
      </div>
      {studio&&<><StudioTools/><WorkspaceFooter/></>}
    </div>
    {studio&&(overview?<Inspector layout={layout}/>:<Tools/>)}
    {d.tutorial&&d.visible&&<Guide layout={layout}/>}
    <Notifications/>
    {studio&&d.reviewing&&<Approval key={d.reviewing.id} request={d.reviewing}/>}
  </main></ThemeContext.Provider>
}
createRoot(document.getElementById('root')!).render(<MotionRoot><App/></MotionRoot>)
