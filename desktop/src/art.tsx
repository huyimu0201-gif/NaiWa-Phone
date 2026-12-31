// SPDX-License-Identifier: Apache-2.0
import type {ButtonHTMLAttributes} from 'react'

const paths = {
  help:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M9.4 9a2.7 2.7 0 1 1 4.1 2.4c-1 .6-1.5 1-1.5 2.1M12 16.8v.1',
  moon:'M20.8 14.1a9.1 9.1 0 0 1-10.9-11 9 9 0 1 0 10.9 11Z',
  sun:'M16.4 12a4.4 4.4 0 1 1-8.8 0 4.4 4.4 0 0 1 8.8 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5',
  cloud:'M7 18.5h11a4 4 0 0 0 .5-8 6.6 6.6 0 0 0-12.9-.7A4.5 4.5 0 0 0 7 18.5Z',
  bolt:'m13.5 2-10 12h7L10 22l10-12h-7Z',
  book:'M12 6c-3-2-6-2-10-1v14c4-1 7-1 10 1 3-2 6-2 10-1V5c-4-1-7-1-10 1Zm0 0v14',
  close:'M6 6l12 12M18 6 6 18',minus:'M5 12h14',plus:'M12 5v14M5 12h14',
  collapse:'M9 3v6H3m18 0h-6V3M3 15h6v6m6 0v-6h6',
  expand:'M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5',
  pin:'M9 3h6l-1 2 1 5 3 3v2H6v-2l3-3 1-5zM12 15v6',
  window:'M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2ZM9 4v16M6 8h.1M6 11h.1',
  home:'M4 10l8-7 8 7v9a1 1 0 0 1-1 1h-5v-7h-4v7H5a1 1 0 0 1-1-1z',
  recent:'M6 5v14M12 5v14M18 5v14',
  back:'M15.5 5 8 12l7.5 7',right:'M9 5l7 7-7 7',down:'m6 9 6 6 6-6',
  next:'M4 12h15m-6-6 6 6-6 6',power:'M12 3v9M7 5.5a8.5 8.5 0 1 0 10 0',
  drawer:'M4 4h16v16H4zM4 13h16m-10 3h4', keyboard:'M3 5h18v14H3zM6 9h.5M10 9h.5M14 9h.5M18 9h.1M6 12h.5m3.5 0h.5m3.5 0h.5m3.5 0h.1M9 15h6',
  phone:'M8 2.5h8a2 2 0 0 1 2 2v15a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2v-15a2 2 0 0 1 2-2zM11 18.5h2',
  studio:'M3 4h7v7H3zM14 4h7v4h-7zM3 15h7v5H3zM14 12h7v8h-7z',
  apps:'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM17 14v6m-3-3h6',
  layers:'m3 8 9-5 9 5-9 5zM3 12l9 5 9-5M3 16l9 5 9-5',
  refresh:'M20 10a8 8 0 0 0-14-4L4 8m0-5v5h5m-5 6a8 8 0 0 0 14 4l2-2m0 5v-5h-5',
  settings:'M5 6h3m4 0h7M5 12h9m4 0h1M5 18h2m4 0h8M12 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0m6 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0m-7 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
  usb:'M8 8h8v5a4 4 0 0 1-8 0zM10 8V4m4 4V4m-2 13v4',
  wifi:'M2.5 8a15 15 0 0 1 19 0M6 12a9.5 9.5 0 0 1 12 0m-9 4a4.6 4.6 0 0 1 6 0m-3 3h.01',
  link:'M10 14l4-4M8 10l-3 3a4.24 4.24 0 0 0 6 6l3-3M10 8l3-3a4.24 4.24 0 0 1 6 6l-3 3',
  qr:'M3 3h6v6H3zM15 3h6v6h-6zM3 15h6v6H3zM14 14h2v2h-2zM21 14v3m-3 4h3m-7-1v1',
  replay:'M4 10a8 8 0 1 1 .5 6M4 4v6h5m1.5-.5v6l5-3z',
  play:'m7 4 12 8-12 8z',pause:'M8 5v14M16 5v14',
  shield:'M12 3 4 6v5c0 5 4 8 8 10 4-2 8-5 8-10V6zM8.5 11.5l2.5 2.5 4.5-5',
  check:'m5 12 5 5 9-10',health:'M3 12h4l3-8 4 16 3-8h4',
  activity:'M4 18v-6m5 6V5m6 13V9m5 9V4',
  agent:'M5 7h14a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2zM9 12v2m6-2v2m-3-7V3m-1 0h2',
  hand:'M8 13V4.8a1.5 1.5 0 0 1 3 0V11 3.4a1.5 1.5 0 1 1 3 0V11 5a1.5 1.5 0 0 1 3 0v7-4a1.5 1.5 0 1 1 3 0v7a7 7 0 0 1-13 4L3 13q-.7-2.4 1.7-2l3.3 3',
  lock:'M6 10h12v10H6zM8 10V7a4 4 0 1 1 8 0v3m-4 4v2',
  folder:'M3 5h7l2 2h9v12H3zM3 10h18',
  upload:'M5 15v5h14v-5M12 16V4m-5 5 5-5 5 5',
  download:'M5 15v5h14v-5M12 4v12m-5-5 5 5 5-5',
  terminal:'M3 5h18v14H3zM7 9l3 3-3 3m6 0h4',
  mcp:'M4 8l4-4a3.5 3.5 0 0 1 5 5L8 14m-4-2 5-5m-1 9 8-8a3.5 3.5 0 0 1 5 5l-7 7 2 2M6 17l10-10m-4 9 5-5',
  info:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M12 8h.01M12 12v4',
  alert:'M12 8v5m0 3.5h.01M10.3 4.5 2.8 18a2 2 0 0 0 1.7 3h15a2 2 0 0 0 1.7-3L13.7 4.5a2 2 0 0 0-3.4 0z',
  search:'M17 10.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 1 1 13 0M16 16l5 5',
  send:'m4 4 17 8-17 8 3-8zm3 8h8',
  open:'M13 4h7v7m0-7-9 9M9 5H5v14h14v-4',
  more:'M5 12h.4m6.4 0h.4m6.4 0h.4',
  document:'M6 3h8l4 4v14H6zM13 3v5h5m-9 4h6m-6 4h4',
  eye:'M2 12c4-9 16-9 20 0-4 9-16 9-20 0m13 0a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  palette:'M12 3a9 9 0 1 0 0 18h1.5a2.5 2.5 0 0 0 0-5H12a2 2 0 0 1 0-4h4.5A4.5 4.5 0 0 0 21 7.5 4.5 4.5 0 0 0 16.5 3ZM7.5 10.5h.01M10.5 7.5h.01M14.5 7.5h.01',
  monitor:'M4 5h16a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1Zm4 16h8m-4-4v4',
  sparkles:'M12 3l1.7 4.7L18.5 9.5l-4.8 1.8L12 16l-1.7-4.7-4.8-1.8 4.8-1.8ZM19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8Z',
  flame:'M12 3c2.5 3.1 6 5.8 6 10a6 6 0 1 1-12 0c0-2.5 1.3-4.7 3-6.4 0 1.8.8 3 2 3.4-.3-2.5.1-4.8 1-7Z',
}
export type Glyph=keyof typeof paths
export function Icon({name,size=18}:{name:Glyph;size?:number}){
  return <svg className="glyph" width={size} height={size} viewBox="0 0 24 24" aria-hidden="true"
    fill="none" stroke="currentColor" strokeWidth={name==='more'?3:1.7} strokeLinecap="round" strokeLinejoin="round">
    <path key={name} d={paths[name]} data-glyph={name}/>
  </svg>
}

export function Action({name,hint,size,className='',...props}:ButtonHTMLAttributes<HTMLButtonElement>&{name:Glyph;hint:string;size?:number}){
  return <button type="button" title={hint} aria-label={hint} className={'icon-btn '+className} {...props}><Icon name={name} size={size}/></button>
}

// The app mark is always the owner's original PC icon. The animated mascot is separate.
export function AppMark({size}:{size:number}){
  return <img alt="" className="app-mark" src="./pc_logo.png" width={size} height={size} draggable={false}/>
}
