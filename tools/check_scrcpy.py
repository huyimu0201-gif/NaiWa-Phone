# SPDX-License-Identifier: Apache-2.0
"""Check the host's protocol assumptions against a local, unexecuted scrcpy source checkout."""

import argparse
import itertools
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from naiwa.engine import SERVER_SHA256, Geometry  # noqa: E402
from naiwa.engine.adb import Transport  # noqa: E402
from naiwa.engine.registry import Record  # noqa: E402
from naiwa.engine.scrcpy import _CONFIG, _HEADER, _KEY, _SESSION, Settings  # noqa: E402


def verify(source: Path):
    folder = source / "server/src/main/java/com/genymobile/scrcpy"
    release = (source / "install_release.sh").read_text(encoding="utf8")
    assert "/v5.2/scrcpy-server-v5.2" in release
    assert f"PREBUILT_SERVER_SHA256={SERVER_SHA256}" in release
    supported = set(
        re.findall(r'case "(\w+)"\s*:', (folder / "Options.java").read_text(encoding="utf8"))
    )
    flags = {"scid", "list_encoders", "list_apps"}
    profiles = ("quick", "lite", "balanced", "detail")
    fixture = Transport("synthetic", 1, "usb", "device")
    settings = itertools.product(
        range(29, 38), (False, True), profiles, ("h264", "h265"), (60, 90, 120)
    )
    total = 0
    for api, virtual, profile, codec, fps in settings:
        record = Record(fixture, "sample", "sample", "generic", api, Geometry(1080, 2160, 420))
        args = Settings(virtual, profile, codec, fps).options(record).split()
        values = dict(field.split("=", 1) for field in args)
        assert len(values) == len(args)
        assert values["video_codec"] == codec and int(values["max_fps"]) == fps
        assert ("new_display" in values) == virtual
        assert ("display_id" in values) != virtual
        assert "max-bframes=0" in values["video_codec_options"]
        assert (values.get("vd_desktop_mode") == "true") == (virtual and api >= 37)
        flags.update(values)
        total += 1
    assert not flags - supported, sorted(flags - supported)
    packet = (folder / "device/Streamer.java").read_text(encoding="utf8")
    markers = dict(re.findall(r"PACKET_FLAG_(\w+)\s*=\s*1L\s*<<\s*(\d+)", packet))
    for name, host in (("SESSION", _SESSION), ("CONFIG", _CONFIG), ("KEY_FRAME", _KEY)):
        assert 1 << int(markers[name]) == host
    assert _HEADER.size == 12
    assert re.findall(r"headerBuffer\.put(?:Int|Long)\((\w+)\)", packet) == [
        "flags",
        "width",
        "height",
        "ptsAndFlags",
        "packetSize",
    ]
    controls = (folder / "control/ControlMessage.java").read_text(encoding="utf8")
    available = dict(re.findall(r"int TYPE_(\w+)\s*=\s*(\d+);", controls))
    for name, number in {
        "INJECT_KEYCODE": 0,
        "INJECT_TOUCH_EVENT": 2,
        "UHID_CREATE": 12,
        "UHID_INPUT": 13,
        "UHID_DESTROY": 14,
        "START_APP": 16,
        "RESET_VIDEO": 17,
    }.items():
        assert int(available[name]) == number
    print(f"scrcpy 5.2: {total} configurations, {len(flags)} options, 0 unknown.")
    print("Server digest, 12-byte headers, packet flags and 7 control IDs agree.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    verify(parser.parse_args().source)
