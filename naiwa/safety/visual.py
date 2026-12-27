# SPDX-License-Identifier: Apache-2.0
"""Adapters for user-supplied, trusted local visual grounding. No model imports."""

from __future__ import annotations

import base64
import math
from collections.abc import Callable, Sequence
from io import BytesIO

from .text import SafetyError

Visual = Callable[[bytes], Sequence[dict]]


def frame_size(data: bytes) -> tuple[int, int]:
    from PIL import Image

    if type(data) is not bytes or not 0 < len(data) <= 16 * 1024 * 1024:
        raise SafetyError("visual_unverified")
    with Image.open(BytesIO(data), formats=("PNG", "JPEG")) as image:
        width, height = image.size
        if (
            width * height > 16_777_216
            or max(width, height) > 8192
            or getattr(image, "is_animated", False)
        ):
            raise SafetyError("visual_unverified")
        image.verify()
    with Image.open(BytesIO(data), formats=("PNG", "JPEG")) as image:
        if image.getexif().get(274, 1) != 1:
            raise SafetyError("visual_unverified")
        image.load()
        return width, height


class OmniParserV3:
    """Adapt a provisioned local icon_detect_v3 parser. No auto-download or model lookup.

    Supply the bound parse(base64_image) method from the trusted local provider.
    Discard its annotated image and re-check every detection in the main policy.
    """

    def __init__(self, parse: Callable[[str], tuple[object, list[dict]]]):
        self._parse = parse

    def __call__(self, frame: bytes) -> list[dict]:
        width, height = frame_size(frame)
        _, detections = self._parse(base64.b64encode(frame).decode("ascii"))
        if not isinstance(detections, list) or len(detections) > 1500:
            raise SafetyError("visual_unverified")
        result = []
        for d in detections:
            if not isinstance(d, dict):
                raise SafetyError("visual_unverified")
            box = d.get("bbox")
            if (
                not isinstance(box, (list, tuple))
                or len(box) != 4
                or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in box)
                or box[0] >= box[2]
                or box[1] >= box[3]
                or type(d.get("interactivity")) is not bool
                or not (d.get("content") is None or type(d["content"]) is str)
            ):
                raise SafetyError("visual_unverified")
            result.append(
                {
                    "box": (
                        math.floor(box[0] * width),
                        math.floor(box[1] * height),
                        math.ceil(box[2] * width),
                        math.ceil(box[3] * height),
                    ),
                    "clickable": d["interactivity"],
                    "text": d.get("content") or "",
                }
            )
        return result
