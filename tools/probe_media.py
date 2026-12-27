# SPDX-License-Identifier: Apache-2.0
"""Optional offline codec validation with an existing PyAV install. Generates only test patterns."""

from __future__ import annotations

import argparse
import struct
import sys
from fractions import Fraction
from pathlib import Path

import av
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from naiwa.video import VideoHub, _units  # noqa: E402


def pattern(index: int, selected: bool = False):
    image = Image.new("RGB", (360, 640), "#0b151d")
    draw = ImageDraw.Draw(image)

    def label(x, y, text, size=14, color="#e4f1f0"):
        draw.text((x, y), text, font=ImageFont.load_default(size=size), fill=color)

    label(24, 32, "NAIWA    /    LOCAL PREVIEW", 13, "#83bdb4")
    label(24, 78, "Notes", 39)
    draw.ellipse((280, 75, 332, 127), fill="#ffd646")
    draw.ellipse((293, 92, 300, 100), fill="#17232b")
    draw.ellipse((312, 92, 319, 100), fill="#17232b")
    draw.line((301, 109, 311, 109), "#17232b", 2)
    for top, name in [(158, "Search notes"), (236, "Details"), (314, "Send")]:
        active = selected and top == 236
        draw.rounded_rectangle(
            (24, top, 335, top + 60), 13, fill="#274b47" if active else "#172731"
        )
        label(42, top + 20, name, 17, "#a3f6d5" if active else "#e4f1f0")
        label(298, top + 20, "ON" if active else ">", 16, "#83bdb4")
    draw.line((24, 542, 335, 542), "#27404a", 1)
    label(24, 562, "Synthetic screen", 16)
    label(24, 586, "No phone is connected.", 13, "#83bdb4")
    draw.rectangle((24, 540, 24 + index % 311, 543), fill="#ffd646")
    return image


def encode(codec: str, fps: int, count: int, selected=False):
    encoder = av.CodecContext.create("libx264" if codec == "h264" else "libx265", "w")
    encoder.width = 360
    encoder.height = 640
    encoder.pix_fmt = "yuv420p"
    encoder.time_base = Fraction(1, fps)
    encoder.framerate = Fraction(fps, 1)
    encoder.max_b_frames = 0
    encoder.thread_count = 1
    options = {"tune": "zerolatency", "preset": "ultrafast", "crf": "18"}
    common = "bframes=0:keyint=30:scenecut=0:repeat-headers=1"
    if codec == "h265":
        options["x265-params"] = common + ":pools=none:frame-threads=1:log-level=error:info=0"
    else:
        options["x264-params"] = common
    encoder.options = options
    for n in range(count):
        frame = av.VideoFrame.from_image(pattern(n, selected)).reformat(format="yuv420p")
        frame.pts = n
        yield from encoder.encode(frame)
    yield from encoder.encode(None)


def clean(packet, codec):
    raw = bytes(packet)
    # Omit encoder metadata (SEI). Only parameter sets and slices belong in demo assets.
    keep = {1, 5, 7, 8} if codec == "h264" else set(range(22)) | {32, 33, 34}
    return b"".join(
        b"\x00\x00\x00\x01" + raw[a:b] for kind, a, b in _units(raw, codec) if kind in keep
    )


def check(codec: str, fps: int):
    hub = VideoHub()
    hub.configure(codec, 360, 640)
    subscriber = hub.subscribe()
    driver = "h264" if codec == "h264" else "hevc"
    decoder = av.CodecContext.create(driver, "r")
    decoder.thread_count = 1
    delivered = 0
    lost = 0
    count = 91
    samples = list(encode(codec, fps, count))
    assert len(samples) == count
    for n, packet in enumerate(samples):
        assert packet.pts == packet.dts == n
        payload = clean(packet, codec)
        hub.publish(payload, n * 1_000_000 // fps, config=False, key=packet.is_keyframe)
        if n in (10, 11):
            continue
        picked = subscriber.take()
        if not picked:
            continue
        record, reset = picked
        if reset:
            assert record.key
            decoder = av.CodecContext.create(driver, "r")
            decoder.thread_count = 1
            if n:
                assert n == 30
                lost += 1
        frames = decoder.decode(av.Packet(record.payload))
        assert len(frames) == 1
        assert (frames[0].width, frames[0].height) == (360, 640)
        assert int(frames[0].pict_type) != 3  # No B frames.
        delivered += 1
        assert subscriber.ack(record.generation, record.sequence)
    assert not decoder.decode(None)
    assert lost == 1 and delivered == count - 20 and subscriber.dropped == 20
    print(
        f"{codec} {fps} fps time base: {count} encoded, {delivered} decoded,"
        " 20 dropped, 1 clean IDR recovery, 0 B frames, 0 decoder backlog"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--build-demo", action="store_true")
    parser.add_argument(
        "--stream", choices=("h264", "h265"), help="Emit 121 framed test packets to a pipe"
    )
    parser.add_argument("--fps", type=int, choices=(60, 120), default=60)
    opts = parser.parse_args()
    if opts.stream:
        if sys.stdout.isatty() or opts.build_demo:
            parser.error("An output pipe is required for --stream")
        for n, packet in enumerate(encode(opts.stream, opts.fps, 121)):
            assert packet.pts == packet.dts == n
            data = clean(packet, opts.stream)
            sys.stdout.buffer.write(struct.pack(">I", len(data)) + data)
        sys.exit(0)
    for codec_name in ("h264", "h265"):
        for rate in (60, 120):
            check(codec_name, rate)
        if opts.build_demo:
            for choice in (False, True):
                sample = next(encode(codec_name, 60, 1, choice))
                path = ROOT / "naiwa" / "data" / f"demo-{int(choice)}.{codec_name}"
                path.write_bytes(clean(sample, codec_name))
