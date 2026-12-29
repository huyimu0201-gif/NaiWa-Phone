# SPDX-License-Identifier: Apache-2.0
"""Check the decoded Prism artwork and the shared Android resource."""

from pathlib import Path
from zipfile import ZipFile

import pytest
from PIL import Image

from companion import build

SCENES = Path(__file__).resolve().parents[1] / "desktop/scenes"
PETS = ("codex", "claude", "dsh", "agy", "gemini", "agent")


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_ambient_stage(theme):
    path = SCENES / f"stage-aurora-{theme}.webp"
    assert path.stat().st_size <= 65_000
    with Image.open(path, formats=["WEBP"]) as image:
        image.load()
        assert image.size == (1600, 900) and image.mode == "RGB"


@pytest.mark.parametrize(
    "stem,side,limit",
    [
        ("naiwa-hero-idle", 512, 40_000),
        ("naiwa-badge", 256, 16_000),
        *((f"pet-{client}", 192, 12_000) for client in PETS),
    ],
)
def test_transparent_prism_artwork(stem, side, limit):
    path = SCENES / f"{stem}.webp"
    assert path.stat().st_size < limit
    with Image.open(path, formats=["WEBP"]) as image:
        assert image.size == (side, side) and image.mode == "RGBA"
        alpha = image.getchannel("A")
        left, top, right, bottom = alpha.getbbox()
        assert min(left, top, side - right, side - bottom) >= 4
        counts = alpha.histogram()
        assert counts[0] > side * side // 4 and counts[255] > side * side // 4
        assert sum(counts[1:255]) > 0  # antialiased contour


def test_companion_shares_desktop_badge():
    badge = (SCENES / "naiwa-badge.webp").read_bytes()
    assert (build.ROOT / "res/drawable-nodpi/naiwa_badge.webp").read_bytes() == badge
    if build.APK.is_file():
        with ZipFile(build.APK) as apk:
            (entry,) = [n for n in apk.namelist() if n.endswith("/naiwa_badge.webp")]
            assert apk.read(entry) == badge
