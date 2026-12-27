// SPDX-License-Identifier: Apache-2.0
import type {Bound,Target} from './api'

export type Parameter={label:string} & (
  {type:'string';default:string}|{type:'integer';default:number}
)
export type Step={
  action:'launch'|'focus'|'click'|'text'|'confirm'|'verify'
  app:string
  success:'foreground'|'focused'|'changed'|'matches'|'confirmed'
  checkpoint:string
  parameter?:string
  selector?:string
  note?:string
}
export type Book={
  id:string
  official:boolean
  version:1
  goal:string
  parameters:Record<string,Parameter>
  permissions:{screen:'current'|'main'|'virtual';apps:string[];confirmation:boolean}
  steps:Step[]
}
export type Run=Target & {
  id:string
  book:string
  index:number
  revision:number
  state:'ready'|'working'|'confirm'|'paused'|'uncertain'|'done'
  error?:string
  apps:string[]
}
export type Library={books:Book[];run?:Run}
export type PlaybookOps={
  playbook_list:[{},Library]
  playbook_import:[{},{id:string}]
  playbook_export:[{id:string},{created:true}]
  playbook_save:[{task:string},{id:string}]
  playbook_start:[Bound & {
    id:string;values:Record<string,string|number>;mappings:Record<string,string>;confirm:true
  },Run]
  playbook_advance:[Bound & {id:string;revision:number;confirm:boolean},Run]
  playbook_status:[{id:string},Run]
  playbook_cancel:[{id:string},{cancelled:true}]
}
