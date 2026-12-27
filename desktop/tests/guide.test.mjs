// SPDX-License-Identifier: Apache-2.0
import test from 'node:test'
import assert from 'node:assert/strict'
import {build} from 'esbuild'

// Render the real guide without a WebView, host bridge or clipboard access.
const output=await build({
  stdin:{loader:'tsx',resolveDir:process.cwd(),contents:`
    import {renderToStaticMarkup} from 'react-dom/server.browser'
    import {ConfigLocation,GuideRoute} from './src/GuideRoutes'
    export {configCommand} from './src/GuideRoutes'
    export {clients} from './src/api'
    export const locationFor=client=>renderToStaticMarkup(<ConfigLocation client={client}/>)
    export const guide=(route,alternate=false)=>renderToStaticMarkup(<GuideRoute route={route} alternate={alternate} choose={()=>{}}/>)
  `},
  write:false,bundle:true,format:'esm',jsx:'automatic',platform:'browser',
  define:{'process.env.NODE_ENV':'"production"'},
})
globalThis.document=Object.assign(new EventTarget(),{hidden:false})
globalThis.window=new EventTarget()
globalThis.CSS={supports:()=>false}
globalThis.matchMedia=()=>({matches:false})
const {clients,guide,locationFor,configCommand}=await import('data:text/javascript;base64,'+Buffer.from(output.outputFiles[0].contents).toString('base64'))

test('setup and portable MCP preview use only the bundled launcher, for every client',()=>{
  const paths={codex:'config.toml','claude-code':'.claude.json','claude-desktop':'claude_desktop_config.json',
    cursor:'mcp.json',agy:'mcp_config.json',dsh:'cordis.patch.yml','muse-code':'settings.json'}
  assert.deepEqual(Object.keys(paths).sort(),Object.keys(clients).sort())
  for(const [client,file] of Object.entries(paths)){
    const rendered=locationFor(client)
    assert.ok(rendered.includes('\\'+file))
    assert.match(rendered,/%(?:APPDATA|USERPROFILE)%\\/)
    assert.match(rendered,/复制路径/)
    for(const portable of [false,true]){
      const cmd=configCommand(client,portable)
      assert.ok(cmd.includes(portable?'(Get-Location).Path':String.raw`Join-Path $env:LOCALAPPDATA 'Programs\NaiWa Phone'`))
      assert.ok(cmd.endsWith(String.raw`& "$dir\runtime\python.exe" -I -B -X utf8 "$dir\app\run.py" config ${client} --source }`))
      assert.doesNotMatch(cmd,/naiwa\.ps1|--output|--input|--replace/)
    }
  }
})

test('first run gives an explicit USB fallback and a non-writing verification step',()=>{
  const wifi=guide('mirror',true)
  assert.match(wifi,/华为.*没有.*开关.*USB/)
  assert.match(wifi,/已配对.*地址和端口/)
  assert.match(guide('mirror'),/版本号.*USB 调试.*发现设备.*连接主屏/)
  assert.match(guide('local'),/确认后.*备份.*phone_list_devices/)
  for(const route of ['mirror','local','dev'])assert.doesNotMatch(guide(route),/naiwa\.ps1|launch\.ps1/)
})
