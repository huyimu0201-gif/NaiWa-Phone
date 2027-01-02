# SPDX-License-Identifier: Apache-2.0
"""Release gates include the native host, browser sources, locks and offline evidence."""

import io
import json
import struct
import xml.etree.ElementTree as ET

import pytest
from PIL import Image

from tools import desktop_icons
from tools.audit_release import (
    CODE_TAG,
    DRAGON_PEARL,
    MANIFEST,
    MANIFEST25,
    PET_DIGESTS,
    REPLAY,
    ROOT,
    SHOTS,
    SHOTS25,
    Failure,
    check_replay,
    check_screenshots,
    check_source,
    desktop_contract,
    media_leaks,
    pet_metadata,
    sources,
)


def test_four_pets_are_distinct_reviewed_alpha_textures(tree):
    assert len(PET_DIGESTS) == len(set(PET_DIGESTS.values())) == 8
    for name in PET_DIGESTS:
        raw = tree[name]
        check_source(name, raw)
        with pytest.raises(Failure, match="review_digest"):
            check_source(name, raw[:-1])
        with pytest.raises(Failure, match="pet_trailing_data"):
            pet_metadata(name, raw + b"extra")
        with pytest.raises(Failure, match="pet_metadata"):
            pet_metadata(name, raw[:8] + b"\0\0\0\0iTXt" + raw[16:])
    for species in ("dragon", "clawd", "whale", "cat"):
        assert f"desktop/pets/{species}.png" in PET_DIGESTS
        assert f"brand/pets/{species}.png" in PET_DIGESTS


def test_dragon_pearl_and_palette(tree):
    raw = tree[DRAGON_PEARL]
    check_source(DRAGON_PEARL, raw)
    with pytest.raises(Failure, match="review_digest"):
        check_source(DRAGON_PEARL, raw + b" ")
    layer = ET.fromstring(raw)
    assert layer.get("viewBox") == "0 0 1254 1254"
    for node in layer.iter():
        kind = node.tag.split("}")[-1]
        assert kind in {"svg", "defs", "linearGradient", "stop", "path", "g", "use"}
        if kind == "use":
            assert node.get("href") == "#wing"
    with Image.open(io.BytesIO(tree["desktop/pets/dragon.png"])) as pet:
        # Sample both horns, both wings, forehead, back and tail in the shipped texture.
        for point in [(76, 51), (173, 52), (23, 76), (224, 76), (124, 70), (123, 50), (224, 133)]:
            r, g, b, a = pet.getpixel(point)
            assert a > 240 and b > r > g
        for point in [(68, 93), (179, 93)]:
            r, g, b, a = pet.getpixel(point)
            assert a > 240 and g > r > b


@pytest.fixture(scope="module")
def tree():
    return {name: path.read_bytes() for name, path in sources()}


@pytest.mark.parametrize(
    "name", ["ui.ts", "panel.tsx", "layout.css", "app.rs", "desktop/index.html"]
)
def test_desktop_requires_code_license(name):
    with pytest.raises(Failure, match="missing_spdx"):
        check_source(name, b"untagged")
    for disallowed in (b"A" + b"GP" + b"L", b"Commons" + b"-Clause"):
        with pytest.raises(Failure, match="unexpected_license"):
            check_source(name, CODE_TAG + b"\n" + disallowed + b"-3.0")


@pytest.mark.parametrize(
    "value",
    [
        b"NAIWA_DESKTOP_TOKEN",
        b"NAIWA_MCP_TOKEN",
        b"/v1/desktop",
        b"Authorization",
        b"fetch('/anything')",
        b"https://example.invalid/remote",
        b"wss://example.invalid",
    ],
)
def test_no_renderer_control_channel(value):
    with pytest.raises(Failure, match="renderer_authority"):
        check_source("desktop/src/panel.tsx", CODE_TAG + b"\n" + value)


def test_scan_covers_sources_and_generated_inputs_are_not_deliverables(tree):
    assert desktop_contract(tree) == 54
    assert b"mcp_verify" not in tree["naiwa/studio.py"]
    assert {
        "desktop/src/main.tsx",
        "desktop/src/phone.css",
        "desktop/src-tauri/src/host.rs",
        "desktop/tests/desktop.test.mjs",
        "desktop/src-tauri/Cargo.lock",
    } <= tree.keys()
    assert not any(
        key.startswith(("desktop/node_modules/", "desktop/src-tauri/target/")) for key in tree
    )


def test_release_probe_requires_visible_motion_and_rejects_noise(monkeypatch, capsys):
    pytest.importorskip("psutil")
    from tools import probe_release_window as probe

    monkeypatch.setattr(probe.time, "sleep", lambda _: None)
    first = bytes(128 * 3)
    noise = bytes([8, 8, 8]) * 128
    change = bytes([0, 9, 0]) * 12 + bytes(116 * 3)
    with pytest.raises(RuntimeError, match="Invalid demo pixel"):
        probe.moving_pixels(first, change[:-1])
    with pytest.raises(RuntimeError, match="No visible playback"):
        probe.verify_playback("shown", iter((first, noise, first)).__next__)
    probe.verify_playback("restored", iter((first, noise, change)).__next__)
    assert "restored: demo playback verified on 12 changed pixels" in capsys.readouterr().out


@pytest.mark.parametrize("changes,expected", [(0, 1), (1, 2), (3, 3)])
def test_release_memory_probe_restarts_only_whole_intervals(monkeypatch, capsys, changes, expected):
    from types import SimpleNamespace

    pytest.importorskip("psutil")
    from tools import probe_release_window as probe

    owned = SimpleNamespace(is_running=lambda: True)
    attempts = []

    def sample(label, host, daemon, seconds, validate):
        attempts.append((label, seconds))
        if len(attempts) <= changes:
            raise probe.ProcessTreeChanged()
        return "complete"

    monkeypatch.setattr(probe, "memory_sample", sample)
    if changes < 3:
        assert probe.stable_memory("shown", owned, owned, 30) == "complete"
    else:
        with pytest.raises(probe.ProcessTreeChanged):
            probe.stable_memory("shown", owned, owned, 30)
    assert attempts == [("shown", 30)] * expected
    assert capsys.readouterr().out.count("discarded interval") == expected - 1


@pytest.mark.parametrize(
    "key,old,new",
    [
        ("desktop/src/api.ts", b"rehearse:", b"other:"),
        ("desktop/src-tauri/src/commands.rs", b"VideoTicket(Target)", b"Other(Target)"),
        ("naiwa/studio.py", b'"pair_cancel":', b'"other":'),
        ("desktop/src/video.ts", b"0x4e575631", b"0x4e575632"),
        ("naiwa/video.py", b">4sBBHIIQHHI", b">4sBBHIIQHHH"),
        ("desktop/src-tauri/src/daemon.rs", b"POST /v1/desktop", b"POST /v2/desktop"),
        ("desktop/src-tauri/tauri.conf.json", b"script-src 'self'", b"script-src *"),
        ("desktop/src-tauri/tauri.conf.json", b"worker-src 'self'", b"worker-src *"),
        ("desktop/src/ExportGif.tsx", b"new Worker(", b"makeWorker("),
        ("desktop/src/transition.tsx", b"<LazyMotion", b"<Motion"),
        ("desktop/src/api.ts", b"gif_save:", b"write_any:"),
        ("desktop/src/api.ts", b"open_app:", b"launch_app:"),
    ],
)
def test_protocol_drift_and_authority_expansion_fail(tree, key, old, new):
    assert old in tree[key]
    with pytest.raises(Failure):
        desktop_contract({**tree, key: tree[key].replace(old, new)})


def test_locked_dependencies_are_checked(tree):
    name = "desktop/package-lock.json"
    manifest = json.loads(tree[name])
    manifest["packages"]["node_modules/react"]["license"] = "LicenseRef-Unreviewed"
    with pytest.raises(Failure, match="npm_dependency"):
        desktop_contract({**tree, name: json.dumps(manifest).encode()})
    with pytest.raises(Failure, match="unreviewed_file_type"):
        check_source("desktop/private.json", b"{}")


@pytest.mark.parametrize(
    "name", ["motion", "framer-motion", "motion-dom", "motion-utils", "gifenc"]
)
def test_animation_distribution_locks_cover_transitive_integrity(tree, name):
    key = "desktop/package-lock.json"
    lock = json.loads(tree[key])
    lock["packages"]["node_modules/" + name]["integrity"] = "sha512-" + "A" * 86 + "=="
    with pytest.raises(Failure, match="npm_unreviewed_distribution"):
        desktop_contract({**tree, key: json.dumps(lock).encode()})


def test_dependency_policy_blocks_additions_even_when_license_is_allowed(tree):
    key = "desktop/package-lock.json"
    lock = json.loads(tree[key])
    lock["packages"]["node_modules/lottie-web"] = lock["packages"]["node_modules/react"]
    with pytest.raises(Failure, match="npm_forbidden_runtime"):
        desktop_contract({**tree, key: json.dumps(lock).encode()})
    key = "desktop/package.json"
    npm = json.loads(tree[key])
    npm["dependencies"]["motion"] = "^15"
    with pytest.raises(Failure, match="npm_versions"):
        desktop_contract({**tree, key: json.dumps(npm).encode()})


def test_only_reviewed_pixel_data_is_allowed(tree):
    assert check_screenshots(tree) >= 27
    for stem, expected in (
        ("01-compact", (864, 1444)),
        ("03-studio", (2640, 1704)),
        ("19-narrow-team", (620, 1012)),
        ("21-compact-team", (864, 1444)),
        ("22-dock-3x", (1296, 336)),
        ("26-hd-handset", (864, 1444)),
        ("27-native-compact", (648, 1083)),
    ):
        assert struct.unpack(">II", tree[SHOTS + stem + ".png"][16:24]) == expected
    name = SHOTS + "01-compact.png"
    raw = (ROOT / name).read_bytes()
    check_source(name, raw)
    with pytest.raises(Failure, match="screenshot_metadata"):
        check_source(name, raw[:8] + b"\0\0\0\0tEXt" + raw[8:])
    with pytest.raises(Failure, match="screenshot_trailing_data"):
        check_source(name, raw + b"test")
    with pytest.raises(Failure, match="review_screenshots"):
        check_screenshots({**tree, MANIFEST: b""})
    with pytest.raises(Failure, match="review_screenshots"):
        check_screenshots({**tree, name: raw[:-1]})


def test_phase25_reviewed_evidence_and_worker_export(tree):
    assert check_screenshots(tree) >= 59
    for stem, expected in (
        ("14-idle", (864, 1444)),
        ("22-dock-3x", (1296, 336)),
        ("24-denied", (2640, 1704)),
        ("29-stale-review", (2640, 1704)),
        ("31-native-main", (648, 1083)),
        ("32-native-calculator", (648, 1083)),
        ("33-native-studio", (1980, 1278)),
    ):
        name = SHOTS25 + stem + ".png"
        check_source(name, tree[name])
        assert struct.unpack(">II", tree[name][16:24]) == expected
    assert tree[SHOTS25 + "31-native-main.png"] != tree[SHOTS25 + "32-native-calculator.png"]
    with pytest.raises(Failure, match="review_screenshots"):
        check_screenshots({**tree, MANIFEST25: b""})
    raw = tree[REPLAY]
    check_source(REPLAY, raw)
    assert 2 <= check_replay(raw) <= 48
    for invalid in (
        b"GIF87a" + raw[6:],
        raw[:397] + b"!\xfe\x03abc\0" + raw[397:],
        raw.replace(b"!\xf9\x04\0", b"!\xf9\x04\x01", 1),
        raw[:480],
        raw + b"data",
    ):
        with pytest.raises(Failure, match="replay_"):
            check_source(REPLAY, invalid)
    with pytest.raises(Failure, match="review_screenshots"):
        check_screenshots({**tree, REPLAY: raw[:-1]})


def test_original_app_icons_and_all_windows_layers_match(tree):
    images = desktop_icons.verify(tree)
    assert tuple(images) == (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
    for name in desktop_icons.ORIGINAL:
        with pytest.raises(Failure, match="review_digest"):
            check_source(name, tree[name] + b"data")
    for name, size in desktop_icons.LAYERS.items():
        assert images[size] == tree[name]
        with pytest.raises(Failure, match="icon_layer_mismatch"):
            check_source(name, tree[name] + b"data")
    with pytest.raises(ValueError, match="trailing_icon_bytes"):
        desktop_icons.extract(tree[desktop_icons.ICO] + b"data")
    assert b"pc_logo.png" in tree["desktop/index.html"]


@pytest.mark.parametrize("codec", ["h264", "h265"])
def test_media_rejects_encoder_metadata_and_recognizes_valid_paths(tree, codec):
    name = "naiwa/data/detail-0." + codec
    payload = tree[name]
    assert not media_leaks(name, payload)
    with pytest.raises(Failure, match="movie_nal"):
        media_leaks(name, payload + b"\0\0\0\x01\x06unwanted metadata")
    for suffix in (b" folder", " 临时目录".encode()):
        path = b" Z" + b":/" + suffix.strip() + b"/sample "
        assert "host_path" in media_leaks(name, payload + path)
    with pytest.raises(Failure, match="review_digest"):
        check_source(name, payload + b"\xff")
    assert "local_identifier" in media_leaks(name, payload + b"marker", (b"marker",))
    assert "service_key" in media_leaks(name, payload + b"sk-" + b"Q" * 39)
