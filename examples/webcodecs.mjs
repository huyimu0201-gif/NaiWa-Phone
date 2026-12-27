// SPDX-License-Identifier: Apache-2.0
// Phase 2 reference consumer. Native IPC supplies only a port and a one-shot video grant.
// No bearer token, agent session, third-party script, or persistent browser storage.

const invalid = () => { throw new Error("invalid_video"); };
const byteHex = b => b.toString(16).padStart(2, "0").toUpperCase();

export function parseFrame(buffer) {
  if (!(buffer instanceof ArrayBuffer) || buffer.byteLength <= 32) invalid();
  const v = new DataView(buffer);
  const kind = v.getUint8(4);
  const flags = v.getUint8(5);
  const width = v.getUint16(24);
  const height = v.getUint16(26);
  if (v.getUint32(0) !== 0x4e575631 || v.getUint16(6) !== 32 ||
      (kind !== 1 && kind !== 2) || flags > 3 || flags === 2 ||
      !width || !height || width > 16384 || height > 16384) invalid();
  return {
    codec: kind === 1 ? "h264" : "h265",
    key: !!(flags & 1), reset: !!(flags & 2),
    generation: v.getUint32(8), sequence: v.getUint32(12),
    pts: v.getBigUint64(16), width, height, lagUs: v.getUint32(28),
    payload: new Uint8Array(buffer, 32),
  };
}

function spsBytes(bytes, avc) {
  // Read the SPS prefix only. Accept either Annex B start-code length.
  for (let i = 2; i + 1 < bytes.length; i++) {
    if (bytes[i] !== 1 || bytes[i - 1] || bytes[i - 2]) continue;
    const header = bytes[i + 1];
    if (avc ? (header & 31) !== 7 : ((header >> 1) & 63) !== 33) continue;
    const prefix = [];
    for (let j = i + (avc ? 2 : 3); j < bytes.length; j++) {
      if (!bytes[j - 2] && !bytes[j - 1]) {
        if (bytes[j] === 1) invalid();
        if (bytes[j] === 3) continue; // Remove emulation-prevention byte.
      }
      prefix.push(bytes[j]);
      if (prefix.length === (avc ? 3 : 13)) return prefix;
    }
  }
  invalid();
}

export function codecString(frame) {
  const avc = frame.codec === "h264";
  const sps = spsBytes(frame.payload, avc);
  if (avc) return "avc1." + sps.map(byteHex).join("");
  const profile = ["", "A", "B", "C"][sps[1] >> 6] + (sps[1] & 31);
  const tierLevel = ((sps[1] & 32) ? "H" : "L") + sps[12];
  let compatibility = 0;
  for (let i = 0; i < 32; i++) {
    if (sps[2 + (i >> 3)] & (128 >> (i & 7))) compatibility += 2 ** i;
  }
  const constraints = sps.slice(6, 12);
  while (constraints.length && !constraints.at(-1)) constraints.pop();
  return ["hev1", profile, compatibility.toString(16).toUpperCase(), tierLevel,
    ...constraints.map(byteHex)].join(".");
}

// Return null in letterbox/pillarbox regions. CSS object-fit: contain, centered.
export function mapPoint(rect, width, height, clientX, clientY) {
  const scale = Math.min(rect.width / width, rect.height / height);
  if (!(scale > 0) || !Number.isFinite(scale)) return null;
  const x = Math.floor((clientX - rect.left - (rect.width - width * scale) / 2) / scale);
  const y = Math.floor((clientY - rect.top - (rect.height - height * scale) / 2) / scale);
  return x >= 0 && y >= 0 && x < width && y < height ? {x, y, width, height} : null;
}

export function mirror({port, ticket, canvas, onFrame, onState, onError}) {
  if (!Number.isInteger(port) || port < 1 || port > 65535 ||
      !/^[a-zA-Z0-9_-]{32}$/.test(ticket)) invalid();
  if (!globalThis.VideoDecoder || !globalThis.EncodedVideoChunk) {
    throw new Error("webcodecs_unavailable");
  }
  const ctx = canvas.getContext("2d", {alpha: false});
  if (!ctx) throw new Error("canvas_unavailable");
  const ws = new WebSocket("ws://127.0.0.1:" + port + "/v1/video");
  ws.binaryType = "arraybuffer";
  let stream, decoder, latest, raf, generation, seq, origin, desc, width, height;
  let decoded = 0, stopped = false;
  let pending = Promise.resolve();
  const send = data => {
    if (!stopped && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(data));
  };
  function clear() {
    if (decoder && decoder.state !== "closed") decoder.close();
    decoder = undefined;
    if (raf !== undefined) cancelAnimationFrame(raf);
    raf = undefined;
    latest?.image.close();
    latest = undefined;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
  }
  function close() {
    if (stopped) return;
    stopped = true;
    clear();
    ws.close();
    onState?.({type: "closed"});
  }
  function fail(reason) {
    if (stopped) return;
    close();
    onError?.(reason);
  }
  function paint() {
    raf = undefined;
    const item = latest;
    latest = undefined;
    if (!item) return;
    try {
      if (canvas.width !== width || canvas.height !== height) {
        canvas.width = width;
        canvas.height = height;
      }
      ctx.drawImage(item.image, 0, 0, width, height);
      const timestamp = item.image.timestamp;
      onFrame?.({stream, generation, width, height, codec: desc, timestamp, decoded,
        ptsUs: (origin + BigInt(timestamp)).toString()});
    } finally {
      item.image.close();
    }
  }
  async function start(frame) {
    clear();
    generation = frame.generation;
    width = frame.width;
    height = frame.height;
    origin = frame.pts;
    desc = codecString(frame);
    const config = {codec: desc, optimizeForLatency: true, codedWidth: width, codedHeight: height};
    const support = await VideoDecoder.isConfigSupported(config);
    if (stopped) return;
    if (!support.supported) return fail("codec_unsupported");
    const active = new VideoDecoder({
      output(image) {
        if (decoder !== active || stopped) return image.close();
        decoded++;
        latest?.image.close();
        latest = {image};
        if (raf === undefined) raf = requestAnimationFrame(paint);
      },
      error() { if (decoder === active) fail("decode_failed"); },
    });
    decoder = active;
    decoder.configure(config);
  }
  async function receive(data) {
    if (stopped) return;
    if (typeof data === "string") {
      const msg = JSON.parse(data);
      if (!stream) {
        if (msg.type !== "hello" || msg.protocol !== "NWV1" || !msg.stream) invalid();
        stream = msg.stream;
      } else if (msg.type !== "stats" || msg.stream !== stream) invalid();
      onState?.(msg);
      return;
    }
    if (!stream) invalid();
    const f = parseFrame(data);
    const acknowledgment = {op: "ack", generation: f.generation, sequence: f.sequence};
    if (f.reset) {
      await start(f);
      if (stopped) return;
    } else if (!decoder || generation !== f.generation || f.sequence !== ((seq + 1) >>> 0) ||
        f.width !== width || f.height !== height || decoder.decodeQueueSize >= 2) {
      // Return the FIFO credit even for an abandoned packet. Never feed a broken P chain.
      const needReset = !!decoder;
      clear();
      send(acknowledgment);
      if (needReset) send({op: "resync"});
      return;
    }
    seq = f.sequence;
    const timestamp = Number(f.pts - origin);
    if (!Number.isSafeInteger(timestamp) || timestamp < 0) invalid();
    decoder.decode(new EncodedVideoChunk({
      type: f.key ? "key" : "delta", timestamp, data: f.payload,
    }));
    send(acknowledgment);
  }
  ws.onopen = () => { send({ticket}); ticket = ""; };
  ws.onmessage = e => {
    pending = pending.then(() => receive(e.data)).catch(() => fail("video_protocol_failed"));
  };
  ws.onerror = () => fail("transport_failed");
  ws.onclose = () => fail("transport_closed");
  return {close, stats: () => send({op: "stats"}), resync: () => send({op: "resync"})};
}
