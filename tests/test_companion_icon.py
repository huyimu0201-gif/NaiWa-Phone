# SPDX-License-Identifier: Apache-2.0
"""The Android launcher must be the owner's phone mark at each density."""

import io
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import pytest
from PIL import Image

from companion import build

ANDROID = "{http://schemas.android.com/apk/res/android}"
SIZES = [
    ("mdpi", 48, 74),
    ("hdpi", 72, 112),
    ("xhdpi", 96, 148),
    ("xxhdpi", 144, 222),
    ("xxxhdpi", 192, 296),
]


def test_launcher_and_round_icon_follow_original_phone_asset():
    assert build.digest(build.LOGO) == (
        "bb506588615476cd7105c43005318c80144bb962d7eff8198f6c2067352ecab3"
    )
    app = ET.parse(build.ROOT / "AndroidManifest.xml").find("application")
    assert app.get(ANDROID + "icon") == app.get(ANDROID + "roundIcon") == "@mipmap/ic_launcher"
    activity = app.find("activity")
    assert not activity.get(ANDROID + "icon")
    assert activity.get(ANDROID + "label", app.get(ANDROID + "label")) == "@string/app_name"
    strings = ET.parse(build.ROOT / "res/values/strings.xml")
    assert strings.findtext("string[@name='app_name']") == "NaiWa 伴侣"
    adaptive = ET.parse(build.ROOT / build.ADAPTIVE_ICON).getroot()
    assert adaptive.tag == "adaptive-icon"
    assert adaptive.find("foreground").get(ANDROID + "drawable") == "@mipmap/ic_launcher_foreground"
    assert adaptive.find("background").get(ANDROID + "drawable") == "@color/launcher_background"


@pytest.fixture(scope="module")
def resources(tmp_path_factory):
    folder = tmp_path_factory.mktemp("android-icon")
    return build.prepare_resources(folder)


@pytest.mark.parametrize("density,side,art", SIZES)
def test_legacy_icon_and_centered_adaptive_foreground(resources, density, side, art):
    directory = resources / ("mipmap-" + density)
    with (
        Image.open(build.LOGO) as source,
        Image.open(directory / "ic_launcher.png") as tile,
        Image.open(directory / "ic_launcher_foreground.png") as layer,
    ):
        assert tile.size == (side, side) and tile.mode == "RGBA"
        assert tile.tobytes() == source.resize(tile.size, Image.Resampling.LANCZOS).tobytes()
        extent = side * 108 // 48
        assert layer.size == (extent, extent) and layer.mode == "RGBA"
        assert 0.68 <= art / extent <= 0.70
        inset = (extent - art) // 2
        bounds = (inset, inset, extent - inset, extent - inset)
        expected = source.resize((art, art), Image.Resampling.LANCZOS)
        assert layer.crop(bounds).tobytes() == expected.tobytes()
        alpha = layer.getchannel("A")
        alpha.paste(0, bounds)
        assert alpha.getbbox() is None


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
