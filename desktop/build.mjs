// SPDX-License-Identifier: Apache-2.0
import {build} from "esbuild"
import {copyFile, mkdir, readdir, readFile, writeFile} from "node:fs/promises"

const pets = ["dragon.png", "dragon-pearl.svg", "clawd.png", "whale.png", "cat.png"]
const scenes = [
  "studio", "guide-welcome", "guide-mirror", "guide-local", "guide-cloud", "guide-dev",
  "stage-aurora-dark", "stage-aurora-light", "naiwa-hero-idle", "naiwa-badge",
  "pet-codex", "pet-claude", "pet-dsh", "pet-agy", "pet-gemini", "pet-agent",
].map(s=>s+".webp")
const allowed = new Set(["app.js", "audit-worker.js", "app.css", "pc_logo.png", "index.html", "THIRD_PARTY.txt", ...pets, ...scenes])
await mkdir("dist",{recursive:true})
for (const file of await readdir("dist",{withFileTypes:true})) {
  if (!file.isFile() || !allowed.has(file.name)) throw Error("Unexpected desktop output: "+file.name)
}
for (const pet of pets) await copyFile("pets/"+pet,"dist/"+pet)
for (const scene of scenes) await copyFile("scenes/"+scene,"dist/"+scene)
await build({
  entryPoints: {app:"src/main.tsx", "audit-worker":"src/audit-worker.ts"}, outdir:"dist",
  bundle:true, minify:true, sourcemap:false, platform:"browser", external:["./*.webp"],
  // Match the WebView document so bundled Chinese prompts remain readable during review.
  jsx:"automatic", target:"chrome110", charset:"utf8", legalComments:"inline",
  define: {"process.env.NODE_ENV": '"production"'}, logLevel:"info",
})
await copyFile("index.html","dist/index.html")
// These are the byte-identical PNG layers of the application icon used by Windows.
await copyFile("src-tauri/icons/icon.png","dist/pc_logo.png")
const md = ["motion","framer-motion","motion-dom","motion-utils","gifenc"]
const notices = await Promise.all(["react","react-dom","scheduler",...md].map(async name =>
  name + "\n" + await readFile("node_modules/" + name + "/LICENSE"+(md.includes(name)?".md":""),"utf8")))
await writeFile("dist/THIRD_PARTY.txt", notices.join("\n"))
