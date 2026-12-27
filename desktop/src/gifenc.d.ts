// SPDX-License-Identifier: Apache-2.0
declare module 'gifenc' {
  type Palette = number[][]
  export function applyPalette(data:Uint8ClampedArray,palette:Palette):Uint8Array
  export function GIFEncoder():{
    writeFrame(pixels:Uint8Array,width:number,height:number,settings:{palette?:Palette;delay:number;repeat:number}):void
    finish():void
    bytesView():Uint8Array
  }
}
