// SPDX-License-Identifier: Apache-2.0
// node tools/release_media.mjs [path-to-chromium] [--check]
// Windows, Node 24.4+, Segoe UI and the desktop's locked gifenc dependency.
// Use the same local Chromium and fonts to reproduce the reviewed raster output.
import {execFileSync} from 'node:child_process'
import {createHash} from 'node:crypto'
import {mkdir, mkdtempDisposable, readFile, writeFile} from 'node:fs/promises'
import {join} from 'node:path'
import {fileURLToPath, pathToFileURL} from 'node:url'

const root = fileURLToPath(new URL('../', import.meta.url))
const read = path => readFile(join(root, path))
const sha = data => createHash('sha256').update(data).digest('hex')
const uri = (type, data) => 'data:' + type + ';base64,' + data.toString('base64')
const clips = {
  mirroring: [[12, 1050], [13, 1600], [14, 1950], [15, 1800], [16, 2600]],
  handoff: [[21, 2300], [22, 2450], [23, 1950], [24, 2300]],
}
const used = new Set(Object.values(clips).flat().map(([id]) => id))
const shots = 'docs/screenshots/phase3b/'
const list = (await read(shots + 'SHA256SUMS.sha256')).toString().trim().replaceAll('\r', '')
if (sha(list) !== 'daed7df9e9d55027feb3f59fac1eb24dc18a2d81f5cb40be5e5f6b0e5bdcdf02') {
  throw Error('Review the updated capture manifest before re-rendering')
}
const images = []
for (const line of list.split('\n')) {
  const [expected, name] = line.split('  ')
  const png = await read(shots + name)
  if (sha(png) !== expected) throw Error('Capture mismatch: ' + name)
  const id = Number(name.slice(0, 2))
  if (used.has(id)) images.push(`<img id="frame${id}" src="${uri('image/png', png)}">`)
}
const banner = await read('desktop/scenes/guide-welcome.webp')
if (sha(banner) !== '9a6b68401bf6b4d6fcc3d81e087da92ec0503922fa84ed130ed6c31723ee59b4') {
  throw Error('Welcome artwork mismatch')
}
images.push(`<img id="banner" src="${uri('image/webp', banner)}">`)
const gifenc = await read('desktop/node_modules/gifenc/dist/gifenc.esm.js')

// Compose a cover and encode full frames in capture order. The UI is never
// painted over, interpolated, cropped or redrawn. Both loops last nine seconds.
function render({GIFEncoder, quantize, applyPalette}, clips) {
  const frame = id => document.getElementById('frame' + id)
  const canvas = document.createElement('canvas')
  const ctx = canvas.getContext('2d', {willReadFrequently: true})
  canvas.width = 2160
  canvas.height = 720
  ctx.drawImage(document.getElementById('banner'), 0, 0, canvas.width, canvas.height)
  ctx.fillStyle = '#2d251f'
  ctx.font = 'bold 149px "Segoe UI"'
  ctx.letterSpacing = '-8px'
  ctx.fillText('NaiWa Phone', 112, 342)
  ctx.letterSpacing = '-1px'
  ctx.font = '500 43px "Segoe UI"'
  ctx.fillStyle = '#584334'
  ctx.fillText('Android mirroring & multi-agent control', 118, 425)
  ctx.shadowColor = 'rgba(64,36,9,0.20)'
  ctx.shadowOffsetY = 15
  ctx.shadowBlur = 28
  ctx.imageSmoothingQuality = 'high'
  ctx.drawImage(frame(21), 1012, 55, 360, 602)
  const out = {'hero.png': canvas.toDataURL().split(',')[1]}

  const w = canvas.width = 432
  const h = canvas.height = 722
  ctx.imageSmoothingQuality = 'high'
  for (const [name, sequence] of Object.entries(clips)) {
    const frames = new Uint8Array(w * h * 4 * sequence.length)
    for (const [i, [id]] of sequence.entries()) {
      const img = frame(id)
      if (img.naturalWidth !== 648 || img.naturalHeight !== 1083) throw Error('Invalid frame')
      ctx.fillStyle = '#141519'
      ctx.fillRect(0, 0, w, h)
      ctx.drawImage(img, 0, 0, w, h)
      frames.set(ctx.getImageData(0, 0, w, h).data, i * w * h * 4)
    }
    const palette = quantize(frames, 256)
    const encoder = GIFEncoder()
    const pixels = applyPalette(frames, palette)
    for (const [i, [, delay]] of sequence.entries()) {
      const indices = pixels.subarray(i * w * h, (i + 1) * w * h)
      encoder.writeFrame(indices, w, h, {delay, palette: i ? null : palette})
    }
    encoder.finish()
    const data = encoder.bytesView()
    let binary = ''
    for (let i = 0; i < data.length; i += 16384) {
      binary += String.fromCharCode(...data.subarray(i, i + 16384))
    }
    out[name + '.gif'] = btoa(binary)
  }
  document.body.textContent = JSON.stringify(out)
}

const check = process.argv.includes('--check')
const browser = process.argv.slice(2).find(arg => arg !== '--check')
  || join(process.env['ProgramFiles(x86)'], 'Microsoft/Edge/Application/msedge.exe')
const scratch = join(root, 'dist/phase3c/media')
await mkdir(scratch, {recursive: true})
await using job = await mkdtempDisposable(join(scratch, 'render-'))
const folder = job.path
const page = join(folder, 'index.html')
await writeFile(page, `<!doctype html><meta charset="utf-8"><body>${images.join('')}
<script type="module">
import * as encoder from '${uri('text/javascript', gifenc)}'
window.addEventListener('load', () => (${render})(encoder, ${JSON.stringify(clips)}))
</script></body>`)
const dom = execFileSync(browser, [
  '--headless', '--dump-dom', '--disable-background-networking', '--disable-extensions',
  '--disable-gpu', '--no-first-run', '--no-default-browser-check',
  '--user-data-dir=' + join(folder, 'profile'), pathToFileURL(page).href,
], {encoding: 'utf8', maxBuffer: 16 << 20, windowsHide: true, timeout: 60000})
const match = dom.match(/<body>(\{[^<]+\})<\/body>/)
if (!match) throw Error('Chromium did not finish rendering the cover and clips')
const result = JSON.parse(match[1])
const dest = join(root, 'docs/media')
if (!check) await mkdir(dest, {recursive: true})
for (const file of ['hero.png', 'mirroring.gif', 'handoff.gif']) {
  const data = Buffer.from(result[file], 'base64')
  if (check) {
    if (!data.equals(await readFile(join(dest, file)))) throw Error('Rendered output differs: ' + file)
  } else await writeFile(join(dest, file), data)
  console.log(sha(data), file, data.length)
}
