// SPDX-License-Identifier: Apache-2.0
// Standalone artwork for design review. Never bundle the large master in the app.
import {mkdir, readFile, writeFile} from 'node:fs/promises'
const local = path => new URL(path, import.meta.url)
const svg = await readFile(local('pets/dragon-pearl.svg'), 'utf8')
const png = await readFile(local('../brand/pets/dragon.png'))
const art = svg.replace('<defs>', '<image width="1254" height="1254" href="data:image/png;base64,' +
  png.toString('base64') + '"/>\n  <defs>')
await mkdir(local('../dist/'), {recursive:true})
await writeFile(local('../dist/dragon-naiwa.svg'), art)
