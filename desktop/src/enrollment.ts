// SPDX-License-Identifier: Apache-2.0
import {call,message} from './api'

export type EnrollmentRequest=
  |{action:'challenge';alias:string;create:boolean}
  |{action:'unlock';id:string;sealed:string}
  |{action:'export'|'inspect'|'networks'|'reconnect'|'discard';id:string}
  |{action:'invite'|'resume';id:string;network:string}
  |{action:'probe';alias:string}
  |{action:'forget';id:string;confirmed:true}
  |{action:'approve';session:string;code:string}
  |{action:'poll'|'cancel';session:string}
  |{action:'save';id:string;desktop:string;phone:string;confirmed:true;host:string;port:number}
export type Identity={id:string;desktop:string;phone?:string;host?:string;port?:number;pending?:true;verified?:true;renew?:true}
export type Lan={name:string;host:string;key:string;virtual:boolean}
export type PairReceipt={session:string;seconds:number;error?:string}&(
  |{phase:'waiting';matrix?:string[]}
  |{phase:'compare';code:string;phone:string;approved:boolean}
  |{phase:'claimed'|'verifying'|'committing'|'pending'|'cancelled'|'expired'|'failed'|'paired'}
)
export type EnrollmentReply=Identity|PairReceipt|{forgotten:true}|{networks:Lan[]}|{discarded:true}|{listening:boolean}|{id:string;spki:string}|{phone:string}|{exported:true}|{saved:true;device:string}

export const enroll=(request:EnrollmentRequest)=>call('enroll_companion',{request})
export const isPin=(value?:string):value is string=>!!value&&/^[a-f0-9]{64}$/.test(value)
export const showPin=(value:string)=>value.match(/.{1,8}/g)?.join(' ')

// WebCrypto wraps the UTF-8 bytes for one challenge. The renderer never
// serializes a cleartext password into a bridge request or React state.
export async function unlock(alias:string,create:boolean,secret:Uint8Array<ArrayBuffer>,active:()=>boolean){
  try{
    if(!/^(phone|tablet)-[1-9][0-9]{0,2}$/.test(alias))throw Error('invalid_companion_alias')
    if(secret.length<16||secret.length>128||secret.includes(0))throw Error('companion_password_length')
    if(!globalThis.crypto?.subtle)throw Error('companion_crypto_required')
    const challenge=await enroll({action:'challenge',alias,create})
    if(!('spki' in challenge)||!isPin(challenge.id))throw Error('invalid_daemon_response')
    const spki=Uint8Array.from(atob(challenge.spki),c=>c.charCodeAt(0))
    const key=await crypto.subtle.importKey('spki',spki,{name:'RSA-OAEP',hash:'SHA-256'},false,['encrypt'])
    const wrapped=await crypto.subtle.encrypt({name:'RSA-OAEP',label:new TextEncoder().encode(challenge.id)},key,secret)
    secret.fill(0)
    if(!active())throw Error('native_cancelled')
    const result=await enroll({action:'unlock',id:challenge.id,sealed:btoa(String.fromCharCode(...new Uint8Array(wrapped)))})
    if(!('desktop' in result)||!isPin(result.id)||!isPin(result.desktop)||
      (result.phone!==undefined&&(!isPin(result.phone)||result.phone===result.desktop)))throw Error('invalid_daemon_response')
    return result
  }finally{secret.fill(0)}
}

export function enrollmentMessage(error:unknown){
  const code=String(error instanceof Error?error.message:error)
  const messages:Record<string,string>={
    companion_screen_unprotected:'无法开启窗口截图保护。请检查系统支持或使用手工证书。',
    companion_network_changed:'网卡或地址已改变。请重新选择局域网并生成新码。',
    companion_route_conflict:'当前回程走虚拟网卡或另一接口。请检查 VPN、TUN 并切换网卡。',
    companion_expired:'二维码已过期或向导已关闭。请重新生成。',
    companion_cancelled:'本次扫码已取消。请重新生成。',
    companion_recovery_required:'回执待完成。请解锁原身份，恢复这笔配对。',
    companion_scan_failed:'手机到电脑的连接已中断。请检查网络隔离和防火墙，再生成新码。',
    companion_reverse_failed:'电脑无法回连手机。请检查网卡、防火墙和手机的验证页面。',
    invalid_companion_alias:'请使用中性别名，例如 phone-1 或 tablet-2，编号为 1 至 999。',
    invalid_companion_address:'请填写手机显示的私网 IPv4 地址，端口为 1024 至 65535。',
    companion_password_length:'请使用 16 至 128 个 UTF-8 字节的专用口令。',
    companion_alias_exists:'这个别名或手机证书已登记。请解锁对应配对，或使用新编号。',
    companion_cert_name:'只接受 phone.crt 和 desktop.crt 原文件名。请勿选择私钥。',
    companion_crypto_required:'缺少加密组件，请使用完整桌面发行包。',
    companion_profile_limit:'本次服务已登记 16 台手机。',
    companion_enroll_expired:'本次向导已过期。请返回第一步，解锁已生成的证书。',
    companion_enroll_invalid:'无法验证口令、证书或配对目录。请核对别名、有效期与文件来源。',
    companion_identity_changed:'本机证书或配置已变化。请停止配对并核对文件。换手机请使用新编号。',
    companion_pin_mismatch:'指纹不一致。请停止配对，检查两端的公开证书。',
    invalid_arguments:'请检查别名、指纹、局域网地址与端口。',
  }
  return Object.hasOwn(messages,code)?messages[code]:message(error)
}
