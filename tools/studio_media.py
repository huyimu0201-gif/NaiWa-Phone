# SPDX-License-Identifier: Apache-2.0
"""Build Notes, Reader and Calculator test streams from the same geometry as their input."""

from __future__ import annotations

import argparse
import hashlib
import math
import random
import sys
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

import av
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from naiwa.demo_calculator import BUTTONS  # noqa: E402
from naiwa.video import _units  # noqa: E402

S = 3
W, H = 360, 640
RATE, LENGTH = 60, 180


def box(*coords):
    return tuple(round(value * S) for value in coords)


def points(vertices):
    return [box(*point) for point in vertices]


@lru_cache
def font(size, bold):
    # System text is rasterized into the synthetic screen. No fonts are packaged.
    try:
        return ImageFont.truetype("seguisb.ttf" if bold else "segoeui.ttf", round(size * S))
    except OSError:
        return ImageFont.load_default(size=round(size * S))


def label(draw, x, y, text, size, color="#f8fcff", *, bold=False):
    draw.text(box(x, y), text, font=font(size, bold), fill=color, anchor="lm")


def colors(coords, stops):
    positions, palette = zip(*stops)
    rgb = [bytes.fromhex(c) for c in palette]
    return np.stack([np.interp(coords, positions, channel) for channel in zip(*rgb)], axis=-1)


def atmosphere():
    y, x = np.mgrid[0 : H * S, 0 : W * S].astype(np.float32) / S
    sky = colors(
        y,
        [
            (0, "071322"),
            (118, "0b283b"),
            (240, "16425c"),
            (340, "458190"),
            (395, "ffa580"),
            (433, "ffd998"),
            (467, "ffa66c"),
            (491, "ffa876"),
            (507, "e8946e"),
            (538, "426c80"),
            (593, "163c51"),
            (640, "0b2030"),
        ],
    )
    # A cool, curved wash across the upper sky, warm atmospheric scattering at the horizon.
    distance = np.hypot((x - 250) * 0.8, y - 100)
    sky += np.exp(-np.square(distance / 150))[..., None] * [1, 17, 18]
    sky += np.exp(-np.square((y - 260 + 28 * np.cos(x / 94)) / 70))[..., None] * [0, 12, 7]
    sun = np.hypot(x - 237, y - 429)
    sky += np.exp(-np.square(sun / 83))[..., None] * [54, 24, 9]
    sky += np.exp(-np.square(sun / 33))[..., None] * [19, 26, 35]
    water = y >= 490
    shine = np.exp(-np.square((x - 237) / (26 + np.maximum(0, y - 490) * 0.29)))
    shine *= water * np.exp(-np.square((y - 490) / 76))
    sky += shine[..., None] * [95, 37, 4]
    # Small fixed dither prevents visible bands across the gradients.
    sky += np.random.default_rng(716).normal(0, 2.5, y.shape)[..., None]
    return Image.fromarray(np.uint8(np.clip(sky, 0, 255)))


def ridgeline(rng, vertices):
    """Midpoint displacement in screen space, with smaller crags near each peak."""

    def split(a, b):
        x, y = a
        u, v = b
        if u - x < 1:
            yield a
            return
        middle = ((x + u) / 2, (y + v) / 2 + rng.uniform(-0.11, 0.11) * (u - x))
        yield from split(a, middle)
        yield from split(middle, b)

    for a, b in zip(vertices, vertices[1:]):
        yield from split(a, b)
    yield vertices[-1]


def pine(draw, x, base, height, color, rng):
    draw.line(box(x, base - height, x, base), fill=color, width=max(1, round(height * 0.07)))
    for i in range(9):
        span = height * (0.035 + 0.017 * i)
        y = base - height + height * i / 11
        for direction in (-1, 1):
            tip = x + direction * span * rng.uniform(0.75, 1.15)
            draw.polygon(points([(x, y), (tip, y + height * 0.2), (x, y + height * 0.17)]), color)


def landscape(base):
    draw = ImageDraw.Draw(base, "RGBA")
    rng = random.Random(8401)
    for _ in range(104):
        x = rng.uniform(1, 359)
        y = rng.uniform(22, 364)
        r = rng.uniform(0.13, 0.68)
        draw.ellipse(box(x - r, y - r, x + r, y + r), (208, 235, 245, rng.randint(45, 149)))
    for x, y, r in ((35, 54, 1.8), (212, 124, 2.4), (143, 63, 1.1), (320, 62, 1.4)):
        draw.polygon(
            points(
                [
                    (x, y - r),
                    (x + 0.32, y - 0.32),
                    (x + r, y),
                    (x + 0.32, y + 0.32),
                    (x, y + r),
                    (x - 0.32, y + 0.32),
                    (x - r, y),
                    (x - 0.32, y - 0.32),
                ]
            ),
            (251, 241, 218, 183),
        )
    for _ in range(32):
        x, y = rng.uniform(0, 360), rng.uniform(364, 448)
        length, height = rng.uniform(11, 88), rng.uniform(0.35, 2.1)
        draw.polygon(
            points([(x - length, y), (x, y - height), (x + length * 0.4, y)]),
            (255, 219, 165, rng.randint(18, 90)),
        )
    draw.ellipse(box(215, 407, 259, 451), "#fff5bd")
    draw.ellipse(box(217, 409, 257, 449), "#fff9d5")
    layers = [
        (
            "#d78369",
            [
                (0, 412),
                (53, 392),
                (71, 405),
                (87, 399),
                (109, 413),
                (129, 412),
                (177, 443),
                (193, 435),
                (234, 454),
                (277, 441),
                (313, 421),
                (360, 425),
            ],
        ),
        (
            "#995c65",
            [
                (0, 395),
                (22, 414),
                (45, 420),
                (74, 449),
                (111, 421),
                (136, 432),
                (163, 444),
                (216, 460),
                (240, 466),
                (305, 419),
                (332, 404),
                (360, 386),
            ],
        ),
        (
            "#5f5165",
            [
                (0, 418),
                (15, 416),
                (74, 451),
                (113, 444),
                (167, 467),
                (219, 474),
                (250, 463),
                (287, 453),
                (321, 420),
                (332, 427),
                (360, 413),
            ],
        ),
        (
            "#39495d",
            [
                (0, 423),
                (41, 435),
                (71, 448),
                (111, 456),
                (168, 475),
                (201, 482),
                (228, 479),
                (250, 481),
                (307, 462),
                (330, 451),
                (360, 429),
            ],
        ),
        (
            "#213c51",
            [
                (0, 442),
                (44, 452),
                (69, 466),
                (99, 461),
                (130, 482),
                (166, 486),
                (197, 489),
                (253, 489),
                (284, 484),
                (317, 471),
                (360, 460),
            ],
        ),
    ]
    for index, (color, vertices) in enumerate(layers):
        ridge = list(ridgeline(rng, vertices))
        draw.polygon(points([(0, 490), *ridge, (360, 490)]), color)
        if index >= 3:
            for x, y in ridge:
                if x < 131 or x > 292:
                    height = rng.uniform(1, 6) * (index - 2) * (abs(x - 225) / 205)
                    pine(draw, x, y + 1, height, color, rng)
    # Broken bands of reflected sky on the lake.
    for _ in range(780):
        x, y = rng.uniform(0, 360), rng.uniform(490, 612)
        width = rng.uniform(0.5, 8) * (1 + (y - 490) / 80)
        ink = (24, 54, 76) if rng.random() < 0.63 else (226, 183, 156)
        draw.line(box(x - width, y, x + width, y), (*ink, rng.randint(11, 49)), rng.randint(1, 3))
    for color, vertices in [
        ("#132e42", [(0, 457), (50, 478), (80, 484), (111, 496), (144, 500), (152, 502), (0, 502)]),
        ("#123147", [(275, 513), (296, 505), (317, 498), (360, 492), (360, 514)]),
        ("#081d2e", [(0, 512), (13, 527), (33, 531), (58, 547), (87, 550), (121, 561), (0, 562)]),
        ("#081c2c", [(245, 573), (290, 560), (317, 543), (360, 532), (360, 577)]),
    ]:
        draw.polygon(points(vertices), color)
        # Derive the local reflection from the length of open shoreline.
        shore = min(vertices[-1][1], vertices[-2][1])
        left = min(x for x, _ in vertices)
        right = max(x for x, _ in vertices)
        for _ in range(136):
            x = rng.uniform(left, right)
            edge = (right - x if left == 0 else x - left) / (right - left)
            y = shore + rng.uniform(0, 4 + edge * 20)
            width = rng.uniform(1, 7)
            draw.line(box(x - width, y, x + width, y), (8, 26, 44, rng.randrange(32, 117)), 2)
        for (x, y), (u, v) in zip(vertices[:-2], vertices[1:-1]):
            for _ in range(int((u - x) * 1.7)):
                t = rng.random()
                tx, ty = x + t * (u - x), y + t * (v - y)
                size = rng.uniform(1.8, 17) * (1.6 if y > 520 else 1)
                pine(draw, tx, ty + 2, size * (1 - tx / 360 if tx < 180 else tx / 360), color, rng)
    rim = [(0, 548), (53, 573), (94, 593), (140, 604), (248, 593), (337, 565), (360, 556)]
    coast = list(ridgeline(rng, rim))
    draw.polygon(points([*coast, (360, 640), (0, 640)]), "#061624")
    for x, y in coast:
        height = rng.uniform(0, 9)
        draw.line(box(x, y + 1, x + rng.uniform(-3, 3), y - height), "#061624", rng.randint(1, 4))
    for x, y, h in [
        (1, 579, 160),
        (10, 572, 96),
        (28, 584, 128),
        (40, 586, 58),
        (64, 602, 63),
        (85, 604, 28),
        (326, 578, 68),
        (341, 588, 106),
        (358, 587, 143),
    ]:
        pine(draw, x, y, h, "#061624", rng)


def chrome(base, variant):
    draw = ImageDraw.Draw(base, "RGBA")
    selected = variant in (1, 3)
    reader = variant in (2, 3)
    label(draw, 24, 22, "9:41", 14, bold=True)
    draw.ellipse(box(175, 15, 185, 25), "#030a10")
    draw.ellipse(box(178, 17, 181, 20), "#0d1e2c")
    for i in range(4):
        x = 272 + i * 3.8
        draw.rounded_rectangle(box(x, 23 - i * 2, x + 2.2, 26), 2, "#f7fcff")
    for radius in (4.4, 7.5, 10.5):
        draw.arc(
            box(297 - radius, 26 - radius, 297 + radius, 26 + radius),
            225,
            315,
            fill="#f7fcff",
            width=5,
        )
    draw.ellipse(box(296, 24, 298, 26), "#ffffff")
    draw.rounded_rectangle(box(311, 16, 331, 26), 7, outline="#dce8eb", width=3)
    draw.rounded_rectangle(box(313, 18, 328, 24), 4, fill="#f4ffff")
    draw.rounded_rectangle(box(332, 19, 333.5, 23), 2, fill="#dce8eb")
    draw.rounded_rectangle(box(129, 626, 231, 630), 6, "#eaf4f6")
    if variant == 4:
        label(draw, 24, 81, "Calculator", 29, bold=True)
        label(draw, 26, 111, "Standard", 13, "#a9bac1")
        draw.rounded_rectangle(box(278, 67, 335, 94), 13 * S, fill="#283434")
        label(draw, 288, 80, "DEMO", 12, "#abdace", bold=True)
        draw.line(box(24, 212, 336, 212), "#33393d", 2)
        for text, (x, y, right, bottom) in BUTTONS:
            symbol = "AC" if text == "Clear" else text
            color = "#2b343b" if text in ("Clear", "Backspace", "%") else "#22262b"
            ink = "#f0f3f6"
            if text in ("+", "−", "×", "÷"):
                color, ink = "#243d3c", "#94e8d6"
            elif text == "=":
                color, ink = "#92e2cc", "#102823"
            draw.rounded_rectangle(box(x, y, right, bottom), 23 * S, fill=color)
            if text == "Backspace":
                # A geometric glyph works even where the selected UI font
                # lacks the erase-left character.
                cx, cy = (x + right) / 2, (y + bottom) / 2
                draw.line(
                    points(
                        [
                            (cx - 14, cy),
                            (cx - 6, cy - 9),
                            (cx + 12, cy - 9),
                            (cx + 12, cy + 9),
                            (cx - 6, cy + 9),
                            (cx - 14, cy),
                        ]
                    ),
                    ink,
                    2 * S,
                    joint="curve",
                )
                for offset in (-4, 4):
                    draw.line(box(cx - 2, cy + offset, cx + 6, cy - offset), ink, 2 * S)
                continue
            draw.text(
                box((x + right) / 2, (y + bottom) / 2 - 2),
                symbol,
                font=font(22 if text in ("Clear", "Backspace") else 27, False),
                fill=ink,
                anchor="mm",
            )
        return
    label(draw, 24, 99, "Reader" if reader else "Notes", 41, bold=True)
    label(draw, 26, 136, "My reading list" if reader else "My field journal", 14, "#c6d8df")
    # A removable paper tab marks the local notebook.
    draw.rounded_rectangle(box(287, 83, 331, 134), 27, fill="#ffcf82")
    draw.rounded_rectangle(box(290, 87, 334, 138), 27, fill="#ffe5a9")
    draw.rounded_rectangle(box(295, 91, 333, 135), 20, fill="#ffdb8c")
    draw.polygon(points([(317, 91), (325, 91), (325, 107), (321, 104), (317, 107)]), "#e3735f")
    for y in (100, 112, 124):
        draw.rounded_rectangle(box(284, y - 1.2, 298, y + 1.2), 4, fill="#b0d4dc")
    draw.line(box(304, 117, 322, 117), "#b87742", 4)
    draw.line(box(304, 122, 316, 122), "#b87742", 4)
    if reader:
        draw.rounded_rectangle(box(277, 77, 337, 143), 16 * S, fill="#295560")
        for x in (284, 307):
            draw.rounded_rectangle(box(x, 92, x + 21, 126), 4 * S, fill="#fff0cd")
            for y in (100, 106, 112, 118):
                draw.line(box(x + 5, y, x + 16, y), "#b3916b", 3)
        draw.polygon(points([(314, 92), (321, 92), (321, 110), (317, 107), (314, 110)]), "#ce624e")
    draw.rounded_rectangle(
        box(24, 165, 336, 211),
        23 * S,
        fill=(214, 247, 255, 33),
        outline=(213, 239, 255, 69),
        width=2,
    )
    draw.ellipse(box(44, 179, 58, 193), outline="#c4dce6", width=5)
    draw.line(box(56, 191, 62, 197), "#c4dce6", 5)
    label(draw, 75, 187, "Search books" if reader else "Search notes", 15, "#c7dce4")
    draw.rounded_rectangle(
        box(24, 229, 336, 373), 23 * S, fill=(7, 31, 48, 160), outline=(196, 234, 248, 76), width=3
    )
    draw.line(box(42, 304, 318, 304), (221, 240, 255, 49), 2)
    if selected:
        draw.rounded_rectangle(box(29, 234, 331, 299), 18 * S, fill=(100, 233, 189, 52))
    # Tiny note thumbnail, drawn with its own framing.
    draw.rounded_rectangle(box(41, 246, 82, 287), 12 * S, fill="#fac290")
    draw.ellipse(box(60, 251, 74, 265), "#fff6cc")
    draw.polygon(
        points([(41, 262), (50, 256), (65, 271), (82, 264), (82, 275), (41, 275)]), "#9a6163"
    )
    draw.rounded_rectangle(box(41, 261, 82, 287), 12 * S, fill="#264d60")
    draw.rectangle(box(41, 261, 82, 266), fill="#264d60")
    draw.polygon(
        points([(41, 262), (51, 267), (66, 271), (82, 266), (82, 260), (41, 260)]), "#9a6163"
    )
    draw.line(box(59, 275, 72, 275), "#ffbd8c", 3)
    draw.line(box(54, 279, 68, 279), "#f9d7a0", 3)
    label(draw, 96, 256, "Details", 17, bold=True)
    if reader:
        draw.rounded_rectangle(box(40, 245, 83, 288), 8 * S, fill="#bc7454")
        draw.line(box(49, 246, 49, 287), "#f6d6ad", 4)
        for y in (256, 262, 268):
            draw.line(box(55, y, 74, y), "#ffe6be", 4)
    label(draw, 96, 277, "The midnight library" if reader else "Evening at the lake", 13, "#c2d4df")
    if selected:
        draw.ellipse(box(291, 255, 313, 277), "#95f4d2")
        draw.line(points([(296, 266), (300, 270), (308, 261)]), "#153e42", 6, joint="curve")
    else:
        draw.line(points([(301, 260), (307, 266), (301, 272)]), "#c0d7de", 5, joint="curve")
    draw.rounded_rectangle(box(41, 318, 82, 359), 12 * S, fill=(136, 243, 217, 47))
    draw.line(
        points([(50, 337), (73, 328), (65, 349), (60, 341), (50, 337)]), "#a9ffea", 5, joint="curve"
    )
    draw.line(box(60, 341, 72, 329), "#a9ffea", 5)
    label(draw, 96, 338, "Send", 17, bold=True)
    draw.line(points([(301, 332), (307, 338), (301, 344)]), "#c0d7de", 5, joint="curve")
    draw.rounded_rectangle(
        box(24, 506, 157, 542), 18 * S, fill=(9, 21, 32, 220), outline=(232, 241, 246, 82), width=2
    )
    draw.rounded_rectangle(box(38, 519, 54, 530), 3 * S, outline="#deebe9", width=4)
    draw.line(box(43, 516, 49, 516), "#deebe9", 4)
    draw.ellipse(box(43, 521, 49, 527), outline="#deebe9", width=3)
    label(draw, 61, 523, "Allow camera", 12, "#e2f3f5", bold=True)


@lru_cache(maxsize=1)
def background(variant):
    if variant == 4:
        image = Image.new("RGB", (W * S, H * S), "#14171b")
    else:
        image = atmosphere()
        landscape(image)
        if variant in (2, 3):
            # A distinct nocturne for the reading list. Text is rendered after the wash.
            gray = image.convert("L")
            image = Image.merge(
                "RGB",
                tuple(
                    gray.point(lambda x: int(x * m + c))
                    for m, c in ((0.48, 5), (0.73, 15), (0.86, 23))
                ),
            )
    chrome(image, variant)
    return image


def render(index, selected, scale=1):
    image = background(selected).copy()
    draw = ImageDraw.Draw(image, "RGBA")
    phase = math.tau * index / LENGTH
    if selected == 4:
        return (
            image if scale == S else image.resize((W * scale, H * scale), Image.Resampling.LANCZOS)
        )
    rng = random.Random(302)
    for n in range(90):
        y = rng.uniform(492, 569)
        x = 237 + rng.gauss(0, 10 + (y - 490) * 0.18)
        if (x > 270 and y < 516) or (x > 240 and y > 548):
            continue
        offset = phase * (n % 3 + 1) + n
        x += 5 * math.sin(offset)
        half = rng.uniform(2, 10) * (1 + 0.37 * math.cos(offset))
        brightness = int((140 + 105 * math.cos(offset)) * (1 - (y - 490) / 103))
        draw.line(box(x - half, y, x + half, y), (255, 236, 167, brightness), rng.randint(1, 4))
    for n, (x, y, r) in enumerate(((148, 408, 4), (159, 402, 5), (166, 412, 3), (182, 407, 3.5))):
        flap = (0.47 + 0.39 * math.sin(phase * (3 + n % 2) + n * 1.42)) * r
        x += 9 * math.sin(phase + n * 0.06)
        y += 3 * math.cos(phase + n * 1.4)
        draw.line(
            points(
                [
                    (x - r, y - flap),
                    (x - 0.34 * r, y - flap * 0.64),
                    (x, y),
                    (x + 0.48 * r, y - flap * 0.83),
                    (x + r, y - flap),
                ]
            ),
            "#394354",
            3,
        )
    x, y = 169 + 2 * math.sin(phase), 536 + 0.62 * math.cos(2 * phase)
    for i in range(15):
        offset = math.sin(i + 3 * phase) * 1.9
        span = (15 - i) * rng.uniform(0.33, 0.82)
        draw.line(
            box(x + offset - span, y + 5 + i * 1.65, x + offset + span, y + 5 + i * 1.65),
            (255, 222, 158, 135 - 7 * i),
            rng.randint(1, 3),
        )
    for i in range(18):
        fx = rng.choice((rng.uniform(8, 94), rng.uniform(270, 350)))
        fy = rng.uniform(551, 614)
        glow = 0.5 + 0.5 * math.cos(phase * rng.choice((1, 2)) + i * 1.8)
        fx += 3 * math.sin(phase + i)
        fy += 2 * math.cos(phase + i * 0.74)
        for r, weight in ((2, 31), (0.75, 184)):
            draw.ellipse(box(fx - r, fy - r, fx + r, fy + r), (255, 231, 126, int(weight * glow)))
    draw.line(box(x - 15, y + 4, x + 14, y + 4), (19, 42, 54, 160), 4)
    draw.polygon(
        points([(x - 14, y - 2), (x + 16, y - 2), (x + 12, y + 2), (x - 11, y + 2)]), "#102b41"
    )
    draw.line(box(x, y - 36, x, y), "#0b2935", 3)
    draw.polygon(points([(x - 1, y - 32), (x - 1, y - 4), (x - 13, y - 4)]), "#ffda99")
    draw.polygon(points([(x + 2, y - 27), (x + 2, y - 5), (x + 11, y - 5)]), "#fff4c2")
    if scale == S:
        return image
    return image.resize((W * scale, H * scale), Image.Resampling.LANCZOS)


def encode(codec, selected, scale=1):
    """One closed GOP. Every AU has exactly one slice, and the IDR carries its parameter sets."""
    encoder = av.CodecContext.create("libx264" if codec == "h264" else "libx265", "w")
    encoder.width, encoder.height, encoder.pix_fmt = W * scale, H * scale, "yuv420p"
    encoder.time_base = Fraction(1, RATE)
    encoder.framerate = Fraction(RATE)
    encoder.max_b_frames = 0
    encoder.thread_count = 1
    params = f"bframes=0:keyint={LENGTH}:scenecut=0:repeat-headers=1:slices=1"
    options = {"tune": "zerolatency", "preset": "fast", "crf": "15"}
    if codec == "h265":
        options["crf"] = "14"
        options["x265-params"] = params + ":pools=none:frame-threads=1:log-level=error:info=0"
    else:
        options["x264-params"] = params
    if scale == S:
        options["crf"] = "25" if codec == "h265" else "20"
        if codec == "h265" and selected == 0:
            # Keep extra detail in the default cover. At CRF 25 a compressed
            # slice also happened to contain a drive path signature.
            options["crf"] = "24"
    encoder.options = options
    keep = {1, 5, 7, 8} if codec == "h264" else {0, 1, 19, 20, 21, 32, 33, 34}
    slices = {1, 5} if codec == "h264" else set(range(22))
    video = bytearray()
    for i in range(LENGTH):
        frame = av.VideoFrame.from_image(render(i, selected, scale)).reformat(format="yuv420p")
        frame.pts = i
        (packet,) = encoder.encode(frame)
        assert packet.pts == packet.dts == i and packet.is_keyframe == (i == 0)
        raw = bytes(packet)
        units = [(kind, start, end) for kind, start, end in _units(raw, codec) if kind in keep]
        assert sum(kind in slices for kind, _, _ in units) == 1
        for _, start, end in units:
            video.extend(b"\x00\x00\x00\x01" + raw[start:end])
    assert not encoder.encode(None)
    return bytes(video)


def verify(data, codec, scale=1, *, static=False):
    driver = "h264" if codec == "h264" else "hevc"
    decoder = av.CodecContext.create(driver, "r")
    decoder.thread_count = 1
    frames = []
    for packet in decoder.parse(data) + decoder.parse():
        (frame,) = decoder.decode(packet)
        assert frame.width == W * scale and frame.height == H * scale and int(frame.pict_type) != 3
        assert frame.key_frame == (not frames)
        frames.append(hashlib.sha256(bytes(frame.planes[0])).digest())
    assert len(frames) == LENGTH and not decoder.decode(None)
    if not static:
        assert len(set(frames)) == LENGTH


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true", help="Regenerate the packaged demo streams")
    parser.add_argument("--variant", type=int, choices=range(5))
    args = parser.parse_args()
    for prefix, scale in (("studio", 1), ("detail", S)):
        for variant in range(5):
            if args.variant is not None and variant != args.variant:
                continue
            for kind in ("h264", "h265"):
                path = ROOT / "naiwa" / "data" / f"{prefix}-{variant}.{kind}"
                payload = encode(kind, variant, scale) if args.build else path.read_bytes()
                verify(payload, kind, scale, static=variant == 4)
                if args.build:
                    path.write_bytes(payload)
                print(
                    path.name,
                    len(payload),
                    hashlib.sha256(payload).hexdigest(),
                    f"{W * scale}x{H * scale}, {LENGTH} frames, 0 B frames, 0 decoder backlog",
                    flush=True,
                )
