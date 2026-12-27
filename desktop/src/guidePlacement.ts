// SPDX-License-Identifier: Apache-2.0
type Span=Pick<DOMRect,'left'|'right'>

// Prefer the unused column across from the highlighted control. If a landscape
// mirror needs that space, the note uses a static material instead of live blur.
export function placeNote(width:number,video:Span,anchor?:Span){
  const leftSide=!!anchor&&anchor.left+anchor.right>=width
  const margin=width>=1100?36:24
  const outside=(leftSide?video.left:width-video.right)-margin-32
  const space=anchor?(leftSide?anchor.left:width-anchor.right)-margin-44:width-2*margin
  const full=Math.min(468,width-2*margin,Math.max(320,space))
  const size=outside>=408?Math.min(full,Math.floor(outside)):full
  const left=!anchor&&outside<408?(width-size)/2:leftSide?margin:width-size-margin
  const frost=left>=video.right+32||left+size<=video.left-32
  return {left,size,frost,leftSide}
}
