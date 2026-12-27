// SPDX-License-Identifier: Apache-2.0
// NWV1 carries video only. Each connection requires a fresh ticket from its owner.

export type Codec = 'h264' | 'h265'

export interface PaintedFrame {
  stream: string
  generation: number
  sequence: number
  width: number
  height: number
  codec: string
  timestamp: number
  ptsUs: string
  lagUs: number
  decoded: number
}

export interface VideoState {
  type: 'hello' | 'stats' | 'reset' | 'closed'
  stream?: string
  codec?: Codec
  width?: number
  height?: number
  generation?: number
  frame?: number
  age_ms?: number | null
  lag_ms?: number
  subscribers?: number
  dropped?: number
  client_dropped?: number
}

export interface VideoMetrics {
  sourceWidth: number
  sourceHeight: number
  received: number
  acknowledged: number
  statsReplies: number
  decoded: number
  painted: number
  replaced: number
  released: number
  outstanding: number
  queued: number
  maxQueue: number
  resyncs: number
  transportDropped: number
  lagMs: number
  maxLagMs: number
  decodeMs: number
  maxDecodeMs: number
  // This records the selected decoding hint. Only platform diagnostics can identify a GPU.
  hardware: HardwareAcceleration
}

export interface Mirror {
  close(): void
  stats(): void
  resync(): void
  metrics(): VideoMetrics
}

export interface MirrorOptions {
  port: number
  ticket: string
  canvas: HTMLCanvasElement
  /** File-backed demo only. Return playback credit on submission to the canvas. */
  cue?: boolean
  /** The mirror has a fixed CSS box independent of canvas intrinsic dimensions. */
  fitDisplay?: boolean
  onFrame?: (frame: PaintedFrame) => void
  onState?: (state: VideoState) => void
  onError?: (reason: string) => void
}

interface Packet {
  codec: Codec
  key: boolean
  reset: boolean
  generation: number
  sequence: number
  pts: bigint
  width: number
  height: number
  lagUs: number
  payload: Uint8Array<ArrayBuffer>
}

interface Stamp {
  sequence: number
  timestamp: number
  lagUs: number
  entered: number
}

function invalid(): never {
  throw new Error('invalid_video')
}

export function parseFrame(data: ArrayBuffer): Packet {
  // An access unit may be prefixed with up to three cached parameter sets.
  const limit = 32 + (16 << 20) + 3 * (65536 + 4)
  if (!(data instanceof ArrayBuffer) || data.byteLength <= 32 || data.byteLength > limit) invalid()
  const v = new DataView(data)
  const kind = v.getUint8(4)
  const flags = v.getUint8(5)
  const width = v.getUint16(24)
  const height = v.getUint16(26)
  const generation = v.getUint32(8)
  if (
    v.getUint32(0) !== 0x4e575631 || v.getUint16(6) !== 32 ||
    (kind !== 1 && kind !== 2) || flags === 2 || flags > 3 || generation === 0 ||
    width === 0 || height === 0 || width > 16384 || height > 16384
  ) invalid()
  return {
    codec: kind === 1 ? 'h264' : 'h265', key: !!(flags & 1), reset: !!(flags & 2),
    generation, sequence: v.getUint32(12), pts: v.getBigUint64(16),
    width, height, lagUs: v.getUint32(28), payload: new Uint8Array(data, 32),
  }
}

// SPS fields in the Annex B prefix. Skip H.26x emulation-prevention bytes, never the next NAL.
function readSps(bytes: Uint8Array, avc: boolean): number[] {
  for (let i = 2; i + 1 < bytes.length; i++) {
    if (bytes[i] !== 1 || bytes[i - 1] || bytes[i - 2]) continue
    const kind = avc ? bytes[i + 1] & 31 : (bytes[i + 1] >> 1) & 63
    if (kind !== (avc ? 7 : 33)) continue
    const prefix: number[] = []
    for (let j = i + (avc ? 2 : 3); j < bytes.length; j++) {
      if (!bytes[j - 2] && !bytes[j - 1]) {
        if (bytes[j] === 1) invalid()
        if (bytes[j] === 3) continue
      }
      prefix.push(bytes[j])
      if (prefix.length === (avc ? 3 : 13)) return prefix
    }
  }
  return invalid()
}

const hex = (n: number) => n.toString(16).padStart(2, '0').toUpperCase()

export function codecString(packet: Pick<Packet, 'codec' | 'payload'>): string {
  const avc = packet.codec === 'h264'
  const s = readSps(packet.payload, avc)
  if (avc) return 'avc1.' + s.map(hex).join('')
  const profile = ['', 'A', 'B', 'C'][s[1] >> 6] + (s[1] & 31)
  const tier = ((s[1] & 32) ? 'H' : 'L') + s[12]
  let compatibility = 0
  for (let i = 0; i < 32; i++) {
    if (s[2 + (i >> 3)] & (128 >> (i & 7))) compatibility += 2 ** i
  }
  const constraints = s.slice(6, 12)
  while (constraints.length && !constraints.at(-1)) constraints.pop()
  return ['hev1', profile, compatibility.toString(16).toUpperCase(), tier,
    ...constraints.map(hex)].join('.')
}

// Only pixels inside the centered, object-fit:contain content box are addressable.
export function mapPoint(
  rect: Pick<DOMRectReadOnly, 'left' | 'top' | 'width' | 'height'>,
  width: number, height: number, clientX: number, clientY: number,
) {
  if (!Number.isInteger(width) || !Number.isInteger(height) || width < 1 || height < 1) return null
  const sx = rect.width / width, sy = rect.height / height
  const scale = Math.min(sx, sy)
  if (!(scale > 0) || !Number.isFinite(scale)) return null
  const w = sx <= sy ? rect.width : width * scale
  const h = sy <= sx ? rect.height : height * scale
  const left = rect.left + (rect.width - w) / 2
  const top = rect.top + (rect.height - h) / 2
  // Reject the exact right and bottom boundaries before any floating-point rounding.
  if (!(clientX >= left && clientX < left + w && clientY >= top && clientY < top + h)) return null
  const x = Math.min(width - 1, Math.floor((clientX - left) / scale))
  const y = Math.min(height - 1, Math.floor((clientY - top) / scale))
  return { x, y, width, height }
}

const hints: HardwareAcceleration[] = ['prefer-hardware', 'no-preference', 'prefer-software']
// Allow one six-packet transport burst atop two queued D3D submissions.
// Drivers can accept work without emitting images, so bound that backlog too.
const maxDecodeQueue = 8
const maxPendingPictures = 12

// Avoid a second, fractional resampling of text. Only a strictly proportional
// integer device grid can replace a full source texture. Never scale up here.
export function rasterSize(width: number, height: number, box?: ResizeObserverSize): [number,number] {
  if (box) {
    const {inlineSize: w, blockSize: h} = box
    if (Number.isInteger(w) && Number.isInteger(h) && w > 0 && h > 0 &&
        w < width && h < height && w * height === h * width) return [w,h]
  }
  return [width,height]
}

export function mirror({ port, ticket, canvas, cue = false, fitDisplay = false, onFrame, onState, onError }: MirrorOptions): Mirror {
  if (!Number.isInteger(port) || port < 1 || port > 65535 ||
      !/^[A-Za-z0-9_-]{32}$/.test(ticket)) invalid()
  if (!globalThis.VideoDecoder || !globalThis.EncodedVideoChunk) {
    throw new Error('webcodecs_unavailable')
  }
  const context = canvas.getContext('2d', { alpha: false })
  if (!context) throw new Error('canvas_unavailable')
  const ctx = context
  const ws = new WebSocket('ws://127.0.0.1:' + port + '/v1/video')
  ws.binaryType = 'arraybuffer'
  const counters: VideoMetrics = {
    sourceWidth: 0, sourceHeight: 0,
    received: 0, acknowledged: 0, statsReplies: 0, decoded: 0, painted: 0,
    replaced: 0, released: 0, outstanding: 0,
    queued: 0, maxQueue: 0, resyncs: 0, transportDropped: 0, lagMs: 0, maxLagMs: 0,
    decodeMs: 0, maxDecodeMs: 0, hardware: 'no-preference',
  }
  let stream = ''
  let decoder: VideoDecoder | undefined
  let stopped = false
  let startSequence = 0
  let hintIndex = 0
  let format = ''
  let generation = 0
  let sequence = 0
  let width = 0
  let height = 0
  let origin = 0n
  let lastTimestamp = -1
  let desc = ''
  let primed: (() => void) | undefined
  let nextStats = performance.now() + 1000
  const pending: Stamp[] = []
  let chain = Promise.resolve()
  const handshake = window.setTimeout(() => fail('transport_timeout'), 6000)
  // The handshake proves only that a ticket was accepted. A decoder may
  // never produce an image. Bound each blank interval, never a static picture.
  let frameTimer:number|undefined
  function awaitPicture(){
    frameTimer ??= window.setTimeout(()=>fail('frame_timeout'),8000)
  }
  function gotPicture(){
    if(frameTimer!==undefined)window.clearTimeout(frameTimer)
    frameTimer=undefined
  }
  let pixels: ResizeObserverSize | undefined
  let observer: ResizeObserver | undefined
  let target = rasterSize(0,0)
  let stableAt = 0
  let refitTimer = 0
  let refitting = false
  function cancelRefit() {
    if (refitTimer) window.clearTimeout(refitTimer)
    refitTimer = 0
  }
  function scheduleRefit() {
    cancelRefit()
    if (cue || !counters.sourceWidth || refitting) return
    // Real encoders can stop completely on a static screen. Let ordinary
    // frames (including the encoder's repeat) satisfy the new grid first.
    // One deferred resync, never a polling loop or a retained VideoFrame.
    refitTimer = window.setTimeout(() => {
      refitTimer = 0
      if (stopped || !decoder || pending.length || lastTimestamp < 0 ||
          (canvas.width === target[0] && canvas.height === target[1])) return
      refitting = true
      counters.resyncs++
      send({ op: 'resync' })
    }, 1400)
  }
  if (fitDisplay && typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(([entry]) => {
      if (stopped || !entry) return
      const grid = entry.devicePixelContentBoxSize?.[0]
      const rect = entry.contentRect
      pixels = grid && grid.inlineSize === rect.width * devicePixelRatio &&
        grid.blockSize === rect.height * devicePixelRatio ? grid : undefined
      target = rasterSize(width,height,pixels)
      // Resizing must not allocate one GPU texture per pointer event. Stay at
      // source size until the new physical bounds have settled.
      stableAt = counters.painted ? performance.now() + 160 : 0
      scheduleRefit()
    })
    try {
      observer.observe(canvas, {box:'device-pixel-content-box'})
    } catch {
      observer.disconnect()
    }
  }

  function send(msg: { op?: string } | { ticket: string }) {
    if (stopped || ws.readyState !== WebSocket.OPEN) return
    ws.send(JSON.stringify(msg))
    if ('op' in msg && msg.op === 'ack') counters.acknowledged++
  }

  function stats() {
    if (!stream || stopped) return
    nextStats = performance.now() + 1000
    send({ op: 'stats' })
  }

  function clear(keepPixels = false) {
    cancelRefit()
    refitting = false
    primed?.()
    startSequence++
    const previous = decoder
    decoder = undefined
    if (previous && previous.state !== 'closed') previous.close()
    pending.length = 0
    lastTimestamp = -1
    if (!keepPixels) {
      counters.sourceWidth = counters.sourceHeight = 0
      ctx.clearRect(0, 0, canvas.width, canvas.height)
    }
  }

  function close() {
    if (stopped) return
    stopped = true
    observer?.disconnect()
    ticket = ''
    window.clearTimeout(handshake)
    gotPicture()
    window.removeEventListener('pagehide', close)
    canvas.removeEventListener('contextlost', lost)
    ws.onmessage = ws.onerror = ws.onclose = null
    clear()
    // clearRect alone keeps a full-size accelerated backing store alive.
    canvas.width = canvas.height = 1
    // A socket still opening can be closed without sending the grant in its onopen handler.
    if (ws.readyState === WebSocket.OPEN) ws.close()
    onState?.({ type: 'closed' })
  }

  function fail(reason: string) {
    if (stopped) return
    close()
    onError?.(reason)
  }

  function lost() {
    fail('canvas_unavailable')
  }

  function resync() {
    if (stopped || !stream) return
    clear()
    awaitPicture()
    counters.resyncs++
    send({ op: 'resync' })
    onState?.({ type: 'reset', stream })
  }

  function decodeFailure(active: VideoDecoder) {
    if (decoder !== active || stopped) return
    if (++hintIndex >= hints.length) fail('decode_failed')
    else resync()
  }

  // Submit on output, without an extra animation-frame of latency. There is no JS-side
  // image queue. Never replace a displayed picture with an older, late decoder output.
  function present(active: VideoDecoder, image: VideoFrame) {
    let frame: PaintedFrame | undefined
    counters.decoded++
    counters.outstanding++
    try {
      if (decoder !== active || stopped) return
      const index = pending.findIndex(item => item.timestamp === image.timestamp)
      if (index < 0) return resync()
      const stamp = pending.splice(index, 1)[0]
      const now = performance.now()
      counters.decodeMs = now - stamp.entered
      counters.maxDecodeMs = Math.max(counters.maxDecodeMs, counters.decodeMs)
      if (stamp.timestamp < lastTimestamp) {
        counters.replaced++
        return
      }
      if (image.displayWidth !== width || image.displayHeight !== height) {
        return fail('display_changed')
      }
      const w = now >= stableAt ? target[0] : width
      const h = now >= stableAt ? target[1] : height
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w
        canvas.height = h
      }
      ctx.drawImage(image, 0, 0, w, h)
      counters.sourceWidth = width
      counters.sourceHeight = height
      if (refitTimer && now >= stableAt) cancelRefit()
      if (!refitTimer && now < stableAt && (w !== target[0] || h !== target[1])) scheduleRefit()
      gotPicture()
      counters.painted++
      lastTimestamp = stamp.timestamp
      frame = {
        stream, generation, width, height, codec: desc, sequence: stamp.sequence,
        timestamp: stamp.timestamp, ptsUs: (origin + BigInt(stamp.timestamp)).toString(),
        lagUs: stamp.lagUs, decoded: counters.decoded,
      }
    } catch {
      fail('paint_failed')
    } finally {
      image.close()
      counters.released++
      counters.outstanding--
      if (decoder === active) primed?.()
    }
    // Release the native surface before notifying React or other observers.
    if (frame && !stopped) {
      try {
        onFrame?.(frame)
      } catch {
        fail('paint_failed')
      }
    }
  }

  async function start(f: Packet) {
    const codec = codecString(f)
    // Preserve the last image only for a same-stream, same-format resize.
    // A new generation, a broken chain, a hidden window or a close clears it.
    const keep = refitting && f.generation === generation && f.width === width &&
      f.height === height && desc === codec && f.pts >= origin + BigInt(lastTimestamp)
    clear(keep)
    const attempt = startSequence
    generation = f.generation
    width = f.width
    height = f.height
    target = rasterSize(width,height,pixels)
    origin = f.pts
    desc = codec
    const nextFormat = desc + '/' + width + '/' + height
    if (nextFormat !== format) hintIndex = 0
    format = nextFormat
    if (!keep) awaitPicture()
    if (!keep) onState?.({ type: 'reset', stream, generation, width, height, codec: f.codec })
    for (; hintIndex < hints.length; hintIndex++) {
      const config: VideoDecoderConfig = {
        codec: desc, optimizeForLatency: true, codedWidth: width, codedHeight: height,
        hardwareAcceleration: hints[hintIndex],
      }
      const support = await VideoDecoder.isConfigSupported(config).catch(() => null)
      if (stopped || attempt !== startSequence) return
      if (!support?.supported) continue
      const active: VideoDecoder = new VideoDecoder({
        output: image => present(active, image),
        error: () => decodeFailure(active),
      })
      try {
        active.configure(config)
      } catch {
        if (active.state !== 'closed') active.close()
        continue
      }
      decoder = active
      counters.hardware = hints[hintIndex]
      return
    }
    fail('codec_unsupported')
  }

  async function receive(data: string | ArrayBuffer) {
    if (stopped) return
    if (typeof data === 'string') {
      const msg = JSON.parse(data) as VideoState & { protocol?: string }
      if (!stream) {
        if (msg.type !== 'hello' || msg.protocol !== 'NWV1' ||
            typeof msg.stream !== 'string' || !msg.stream) invalid()
        stream = msg.stream
        window.clearTimeout(handshake)
        awaitPicture()
      } else {
        if (msg.type !== 'stats' || msg.stream !== stream ||
            !Number.isSafeInteger(msg.client_dropped) || (msg.client_dropped ?? -1) < 0) invalid()
        counters.transportDropped = msg.client_dropped ?? 0
        counters.statsReplies++
      }
      onState?.(msg)
      return
    }
    if (!stream) invalid()
    const f = parseFrame(data)
    counters.received++
    counters.lagMs = f.lagUs / 1000
    counters.maxLagMs = Math.max(counters.maxLagMs, counters.lagMs)
    const ack = { op: 'ack', generation: f.generation, sequence: f.sequence }
    if (f.reset) {
      await start(f)
    } else if (decoder && (
      f.generation !== generation || f.sequence !== ((sequence + 1) >>> 0) ||
      f.width !== width || f.height !== height || (f.codec === 'h264') !== desc.startsWith('avc1.') ||
      decoder.decodeQueueSize >= maxDecodeQueue || pending.length >= maxPendingPictures
    )) {
      // Return credit even for an abandoned packet; never feed a broken P-chain.
      send(ack)
      resync()
      return
    }
    if (!decoder || stopped) {
      send(ack)
      return
    }
    const timestamp = Number(f.pts - origin)
    if (!Number.isSafeInteger(timestamp) || timestamp < 0) invalid()
    sequence = f.sequence
    pending.push({ sequence, timestamp, lagUs: f.lagUs, entered: performance.now() })
    try {
      decoder.decode(new EncodedVideoChunk({
        type: f.key ? 'key' : 'delta', timestamp, data: f.payload,
      }))
      counters.maxQueue = Math.max(counters.maxQueue, decoder.decodeQueueSize)
    } catch {
      send(ack)
      decodeFailure(decoder)
      return
    }
    if (cue) {
      // A file may wait while the GPU warms up. Do not put decode latency on
      // live video ACKs, and never use this option with a reordered GOP.
      await new Promise<void>(resolve => {
        const timer = window.setTimeout(() => primed?.(), 1500)
        primed = () => {
          window.clearTimeout(timer)
          primed = undefined
          resolve()
        }
      })
    }
    send(ack)
    if (performance.now() >= nextStats) stats()
  }

  window.addEventListener('pagehide', close)
  canvas.addEventListener('contextlost', lost)
  ws.onopen = () => {
    if (stopped) return ws.close()
    send({ ticket })
    ticket = ''
  }
  ws.onmessage = event => {
    chain = chain.then(() => receive(event.data)).catch(() => fail('video_protocol_failed'))
  }
  ws.onerror = () => fail('transport_failed')
  ws.onclose = () => fail('transport_closed')
  return {
    close, stats, resync,
    metrics: () => ({ ...counters, queued: decoder?.decodeQueueSize ?? 0 }),
  }
}
