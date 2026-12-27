# SPDX-License-Identifier: Apache-2.0
"""The Android launcher must be the owner's phone mark at each density."""

import io
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import pytest
from PIL import Image

from companion import build

ANDROID = "{http://schemas.android.com/apk/res/android}"
SIZES = [("mdpi", 48), ("hdpi", 72), ("xhdpi", 96), ("xxhdpi", 144), ("xxxhdpi", 192)]


def test_launcher_and_round_icon_follow_original_phone_asset():
    assert build.digest(build.LOGO) == (
        "bb506588615476cd7105c43005318c80144bb962d7eff8198f6c2067352ecab3"
    )
    app = ET.parse(build.ROOT / "AndroidManifest.xml").find("application")
    assert app.get(ANDROID + "icon") == app.get(ANDROID + "roundIcon") == "@mipmap/ic_launcher"
    assert not app.find("activity").get(ANDROID + "icon")
    adaptive = ET.parse(build.ROOT / build.ADAPTIVE_ICON).getroot()
    assert adaptive.tag == "adaptive-icon"
    assert adaptive.find("foreground").get(ANDROID + "drawable") == "@mipmap/ic_launcher_foreground"
    assert adaptive.find("background").get(ANDROID + "drawable") == "@color/launcher_background"


@pytest.fixture(scope="module")
def resources(tmp_path_factory):
    folder = tmp_path_factory.mktemp("android-icon")
    return build.prepare_resources(folder)


@pytest.mark.parametrize("density,side", SIZES)
def test_no_crop_no_stretch_and_transparent_safe_area(resources, density, side):
    directory = resources / ("mipmap-" + density)
    with (
        Image.open(build.LOGO) as source,
        Image.open(directory / "ic_launcher.png") as tile,
        Image.open(directory / "ic_launcher_foreground.png") as layer,
    ):
        assert tile.size == (side, side) and tile.mode == "RGBA"
        assert tile.tobytes() == source.resize(tile.size, Image.Resampling.LANCZOS).tobytes()
        extent = side * 9 // 4
        assert layer.size == (extent, extent) and layer.mode == "RGBA"
        start = (extent - side) // 2
        bounds = start, start, start + side, start + side
        assert layer.getbbox() == bounds
        assert layer.crop(bounds).tobytes() == tile.tobytes()
        # Even a circular 66 dp safe area contains the entire nontransparent shape.
        radius = extent * 33 / 108
        center = extent / 2
        alpha = layer.getchannel("A")
        for y in range(start, start + side):
            for x in range(start, start + side):
                if alpha.getpixel((x, y)):
                    assert (x + 0.5 - center) ** 2 + (y + 0.5 - center) ** 2 <= radius**2


def test_verify_packaged_icons_rejects_swapped_density_or_missing_foreground(resources):
    # Exercise the package verifier even in source-only checkouts without an Android SDK.
    entries = {
        p.relative_to(resources.parent).as_posix(): p.read_bytes()
        for p in resources.rglob("*")
        if p.is_file()
    }

    def verify():
        package = io.BytesIO()
        with ZipFile(package, "w") as archive:
            for name, value in entries.items():
                archive.writestr(name, value)
        with ZipFile(package) as archive:
            build.verify_icons(archive)

    verify()
    if build.APK.is_file():
        build.verify(build.APK)
    key = "res/mipmap-mdpi/ic_launcher_foreground.png"
    del entries[key]
    with pytest.raises(ValueError, match="missing or ambiguous"):
        verify()
    entries[key] = entries["res/mipmap-xhdpi/ic_launcher_foreground.png"]
    with pytest.raises(ValueError, match="incorrect mdpi"):
        verify()
