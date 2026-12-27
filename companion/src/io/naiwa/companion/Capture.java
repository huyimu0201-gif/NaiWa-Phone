// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaCodecList;
import android.media.MediaFormat;
import android.os.Bundle;
import android.util.DisplayMetrics;
import android.view.Surface;
import java.io.ByteArrayOutputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.concurrent.atomic.AtomicBoolean;
import org.json.JSONObject;

/** One hardware encoder per lease. Only the producer thread dequeues and releases codec buffers. */
final class Capture implements AutoCloseable {
    private final MirrorService owner;
    private final StreamWindow window = new StreamWindow();
    private final AtomicBoolean closed = new AtomicBoolean();
    private final AtomicBoolean sync = new AtomicBoolean(true);
    private final DisplayMetrics physical;
    private final int rotation;
    private final String codec;
    private MediaCodec encoder;
    private Surface surface;
    private int width, height;

    static boolean available() {
        for (MediaCodecInfo item : new MediaCodecList(MediaCodecList.REGULAR_CODECS).getCodecInfos()) {
            if (!item.isEncoder() || !item.isHardwareAccelerated()) continue;
            for (String type : item.getSupportedTypes()) {
                if ("video/avc".equals(type) || "video/hevc".equals(type)) return true;
            }
        }
        return false;
    }

    Capture(MirrorService service, JSONObject options) throws Exception {
        owner = service;
        rotation = owner.rotation();
        physical = owner.physical();
        codec = options.getString("codec");
        int fps = options.getInt("fps"), edge, bitrate;
        String mime;
        if ("h264".equals(codec)) mime = MediaFormat.MIMETYPE_VIDEO_AVC;
        else if ("h265".equals(codec)) mime = MediaFormat.MIMETYPE_VIDEO_HEVC;
        else throw new IOException();
        if (fps < 1 || fps > 120) throw new IOException();
        switch (options.getString("profile")) {
            case "lite":     edge = 1024; bitrate = 3_000_000; break;
            case "quick":    edge = 1440; bitrate = 6_000_000; break;
            case "balanced":
                edge = "h264".equals(codec) ? 1600 : 1920;
                bitrate = "h264".equals(codec) ? 6_000_000 : 10_000_000;
                break;
            case "detail":
                edge = "h264".equals(codec) ? 1920 : 3200;
                bitrate = "h264".equals(codec) ? 7_500_000 : 18_000_000;
                break;
            default: throw new IOException();
        }
        select(mime, edge, fps, bitrate);
        try {
            if (!matches(owner.physical())) throw new IOException();
            owner.attach(surface, width, height, physical.densityDpi);
            Thread drain = new Thread(this::drain, "NaiWa MediaCodec");
            drain.start();
        } catch (Exception failure) {
            owner.detach(surface);
            dispose();
            throw failure;
        }
    }

    private void select(String mime, int edge, int fps, int bitrate) throws IOException {
        int longest = Math.max(physical.widthPixels, physical.heightPixels);
        float scale = Math.min(1f, (float) edge / longest);
        for (MediaCodecInfo item : new MediaCodecList(MediaCodecList.REGULAR_CODECS).getCodecInfos()) {
            if (!item.isEncoder() || item.isAlias() || !item.isHardwareAccelerated()) continue;
            MediaCodecInfo.CodecCapabilities caps;
            try { caps = item.getCapabilitiesForType(mime); }
            catch (IllegalArgumentException unsupported) { continue; }
            boolean acceptsSurface = false;
            for (int color : caps.colorFormats) {
                if (color == MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface) acceptsSurface = true;
            }
            if (!acceptsSurface) continue;
            MediaCodecInfo.VideoCapabilities video = caps.getVideoCapabilities();
            int x = Math.max(2, video.getWidthAlignment()), y = Math.max(2, video.getHeightAlignment());
            width = Math.round(physical.widthPixels * scale / x) * x;
            height = Math.round(physical.heightPixels * scale / y) * y;
            if (!video.isSizeSupported(width, height)) continue;
            for (boolean hint : new boolean[]{true, false}) {
                try {
                    MediaFormat format = MediaFormat.createVideoFormat(mime, width, height);
                    format.setInteger(MediaFormat.KEY_COLOR_FORMAT,
                            MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface);
                    format.setInteger(MediaFormat.KEY_FRAME_RATE, fps);
                    format.setFloat(MediaFormat.KEY_MAX_FPS_TO_ENCODER, fps);
                    format.setInteger(MediaFormat.KEY_BIT_RATE, video.getBitrateRange().clamp(bitrate));
                    format.setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1);
                    format.setInteger(MediaFormat.KEY_MAX_B_FRAMES, 0);
                    format.setLong(MediaFormat.KEY_REPEAT_PREVIOUS_FRAME_AFTER, 1_000_000L);
                    if (hint) {
                        format.setInteger(MediaFormat.KEY_PRIORITY, 0);
                        format.setInteger(MediaFormat.KEY_LATENCY, 0);
                    }
                    encoder = MediaCodec.createByCodecName(item.getName());
                    encoder.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
                    surface = encoder.createInputSurface();
                    encoder.start();
                    return;
                } catch (IOException | RuntimeException unavailable) {
                    dispose();
                }
            }
        }
        throw new IOException();
    }

    private static void append(ByteArrayOutputStream bytes, ByteBuffer data) throws IOException {
        int size = data.remaining();
        if (size <= 0 || size > StreamWindow.MAX - bytes.size()) throw new IOException();
        byte[] part = new byte[size];
        data.get(part);
        bytes.write(part, 0, size);
    }

    private void drain() {
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        ByteArrayOutputStream partial = null;
        long partialPts = 0;
        int flags = 0;
        try {
            while (!closed.get()) {
                if (sync.compareAndSet(true, false)) {
                    Bundle params = new Bundle();
                    params.putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0);
                    try { encoder.setParameters(params); }
                    catch (IllegalArgumentException ignored) { /* Periodic recovery remains active. */ }
                }
                int index = encoder.dequeueOutputBuffer(info, 50_000L);
                if (index == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                    MediaFormat format = encoder.getOutputFormat();
                    window.formatChanged();
                    ByteArrayOutputStream config = new ByteArrayOutputStream();
                    for (String key : new String[]{"csd-0", "csd-1", "csd-2"}) {
                        ByteBuffer data = format.getByteBuffer(key);
                        if (data != null && data.hasRemaining()) append(config, data.duplicate());
                    }
                    if (config.size() > 0) window.add(StreamWindow.CONFIG, 0, config.toByteArray());
                }
                if (index < 0) continue;
                try {
                    if ((info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) break;
                    if (info.size == 0) continue;
                    ByteBuffer data = encoder.getOutputBuffer(index);
                    if (data == null || info.size > StreamWindow.MAX) throw new IOException();
                    data.position(info.offset);
                    data.limit(info.offset + info.size);
                    if (partial != null && partialPts != info.presentationTimeUs) throw new IOException();
                    flags |= info.flags;
                    byte[] payload;
                    if (partial != null || (flags & MediaCodec.BUFFER_FLAG_PARTIAL_FRAME) != 0) {
                        if (partial == null) partial = new ByteArrayOutputStream();
                        partialPts = info.presentationTimeUs;
                        append(partial, data);
                        if ((info.flags & MediaCodec.BUFFER_FLAG_PARTIAL_FRAME) != 0) continue;
                        payload = partial.toByteArray();
                        partial = null;
                    } else {
                        payload = new byte[info.size];
                        data.get(payload);
                    }
                    if ((flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0) {
                        window.add(StreamWindow.CONFIG, 0, payload);
                    } else {
                        boolean key = (flags & MediaCodec.BUFFER_FLAG_KEY_FRAME) != 0;
                        if (window.add(key ? StreamWindow.KEY : StreamWindow.DELTA,
                                info.presentationTimeUs, payload)) sync.set(true);
                    }
                    flags = 0;
                } finally {
                    encoder.releaseOutputBuffer(index, false);
                }
            }
        } catch (IOException | RuntimeException invalid) {
            // No condition ever retries a user action or switches to another screen.
        } finally {
            close();
            dispose();
        }
    }

    JSONObject describe(JSONObject response) throws Exception {
        return response.put("display", 0).put("width", physical.widthPixels)
                .put("height", physical.heightPixels).put("codec", codec)
                .put("video_width", width).put("video_height", height);
    }

    boolean matches(DisplayMetrics metrics) {
        return !closed.get() && rotation == owner.rotation() && metrics.densityDpi == physical.densityDpi
                && metrics.widthPixels == physical.widthPixels
                && metrics.heightPixels == physical.heightPixels;
    }

    void reset() { sync.set(true); }

    void send(DataOutputStream output) throws Exception {
        StreamWindow.Unit unit;
        while ((unit = window.next()) != null && owner.usable()) unit.write(output);
    }

    private void dispose() {
        if (encoder != null) {
            try { encoder.release(); } catch (RuntimeException ignored) {}
            encoder = null;
        }
        if (surface != null) {
            surface.release();
            surface = null;
        }
    }

    @Override public synchronized void close() {
        if (closed.compareAndSet(false, true)) {
            try { owner.detach(surface); }
            finally { window.finish(); }
        }
    }
}
