# SPDX-License-Identifier: Apache-2.0
"""Offline device inventory, passive checkup and version-pinned Platform Tools tests."""

from __future__ import annotations

import hashlib
import json
import socket
import subprocess
import threading
from types import SimpleNamespace

import pytest

from naiwa.engine import (
    PUBLIC_ERRORS,
    Adb,
    AndroidProvider,
    EngineError,
    Geometry,
    brand_for,
    brand_guide,
    parse_geometry,
)
from naiwa.engine import adb as adb_module
from naiwa.engine.adb import Device, Transport, parse_devices, receive
from naiwa.engine.registry import DeviceRegistry
from naiwa.engine.scrcpy import Settings


class Inventory(Adb):
    def __init__(self):
        self.devices = "example-row device usb:fixture transport_id:1"
        self.raw = {
            1: (
                "ro.serialno=fake-a\nro.product.manufacturer=Google\nro.build.version.sdk=35\n"
                "Physical size: 1080x2250\nPhysical density: 390\n"
            )
        }
        self.calls = []

    def run(self, *args, stdin=None, timeout=5):
        self.calls.append(args)
        if args == ("devices", "-l"):
            return self.devices
        assert args[0] == "-t"
        assert args[2] == "shell"
        if "wm size" in args[3]:
            return self.raw[int(args[1])]
        if args[3].startswith("dumpsys package com.android.shell"):
            return "android.permission.INJECT_EVENTS: granted=true"
        raise AssertionError("non-passive diagnostic")


def test_inventory_pseudonyms_are_run_scoped_and_fail_closed_for_reassigned_addresses():
    adb = Inventory()
    adb.devices += (
        "\nadb-remote._adb-tls-connect._tcp device transport_id:2"
        "\nsecond device usb:fixture transport_id:3\nlocked unauthorized transport_id:4"
    )
    adb.raw[2] = adb.raw[1]
    adb.raw[3] = adb.raw[1].replace("fake-a", "fake-b")
    registry = DeviceRegistry(adb)
    first, wireless, second, locked = registry.refresh()
    assert first["physical"] == wireless["physical"] != second["physical"]
    assert first["device"] != wireless["device"]
    assert first["route"] == "usb" and wireless["route"] == "wifi"
    assert locked["state"] == "unauthorized"
    assert locked["brand"] == "generic"
    assert registry.refresh()[0] == first
    assert DeviceRegistry(adb).refresh()[0]["physical"] != first["physical"]
    assert all(s not in json.dumps(first) for s in ["fake-a", "example-row"])
    assert all(args[:2] != ("-t", "4") for args in adb.calls)
    adb.raw[2] = adb.raw[1].replace("fake-a", "fake-c")
    assert registry.refresh()[1]["device"] != wireless["device"]
    with pytest.raises(EngineError, match="device_not_found"):
        registry.resolve(wireless["device"])
    adb.devices = ""
    assert registry.refresh() == []
    with pytest.raises(EngineError):
        registry.resolve(first["device"])


def test_missing_serial_does_not_persist_a_network_identity_across_transports():
    adb = Inventory()
    adb.raw[1] = adb.raw[1].replace("fake-a", "unknown")
    adb.raw[2] = adb.raw[1]
    adb.devices = "edge._adb-tls-connect._tcp device transport_id:1"
    registry = DeviceRegistry(adb)
    alias = registry.refresh()[0]["device"]
    adb.devices = adb.devices.replace("id:1", "id:2")
    assert registry.refresh()[0]["device"] != alias


def test_transport_ambiguity_missing_id_and_unauthorized_are_not_writable():
    entries = parse_devices(
        "* daemon started successfully *\nList of devices attached\n"
        "u device\nv no permissions (missing rules)\nw unauthorized transport_id:1\n"
        "b bootloader transport_id:2\n"
    )
    assert [e.state for e in entries] == [
        "unsupported_transport",
        "no_permissions",
        "unauthorized",
        "bootloader",
    ]
    for entry in entries:
        with pytest.raises(EngineError, match="device_not_authorized"):
            Device(Inventory(), entry)
    with pytest.raises(EngineError, match="ambiguous_transport"):
        parse_devices("a device transport_id:3\nb device transport_id:3")
    assert parse_devices("bad;input device transport_id:99\nadb: missing") == []


def test_duplicate_identity_only_quarantines_conflicting_routes():
    adb = Inventory()
    adb.devices += "\nother device usb:fake transport_id:2\nthird device usb:fake transport_id:3"
    adb.raw[2] = adb.raw[1]
    adb.raw[3] = adb.raw[1].replace("fake-a", "fake-c")
    registry = DeviceRegistry(adb)
    conflict, other = registry.refresh()
    assert conflict["state"] == "ambiguous_transport" and other["state"] == "device"
    with pytest.raises(EngineError, match="device_not_authorized"):
        Device(adb, registry.resolve(conflict["device"]).entry)


@pytest.mark.parametrize(
    ("vendor", "expected"),
    [
        ("XIAOMI", "xiaomi"),
        ("Redmi", "xiaomi"),
        ("POCO", "xiaomi"),
        ("OPPO", "oplus"),
        ("OnePlus", "oplus"),
        ("realme", "oplus"),
        ("vivo", "vivo"),
        ("iQOO", "vivo"),
        ("HONOR", "honor"),
        ("Huawei", "huawei"),
        ("Samsung", "samsung"),
        ("Google", "pixel"),
        ("Pixel", "pixel"),
        ("untrusted arbitrary text", "generic"),
    ],
)
def test_brand_guides_only_contain_trusted_data(vendor, expected):
    brand = brand_for({"ro.product.brand": vendor})
    assert brand == expected
    assert all(brand_guide(brand).values())
    assert "Android 11" in brand_guide(brand, 29)["wireless"]
    assert "Wi-Fi" in brand_guide(brand, 30)["wireless"]
    assert "untrusted" not in str(brand_guide(brand))


def test_rom_signals_and_override_geometry_are_independently_parsed():
    assert brand_for({"ro.mi.os.version.name": "OS2"}) == "xiaomi"
    assert brand_for({"ro.build.version.opporom": "V12"}) == "oplus"
    assert brand_for({"ro.vivo.os.version": "sample"}) == "vivo"
    assert brand_for({"ro.build.version.oneui": "fixture"}) == "samsung"
    assert parse_geometry(
        "Override size: 888x1768\nPhysical size: 1200x2400\n"
        "Physical density: 440\nOverride density: 330\n"
    ) == Geometry(888, 1768, 330)
    for malformed in [
        "Physical size: 22x45",
        "Physical size: 0x400\nPhysical density: 320",
        "Physical size: 17000x400\nPhysical density: 320",
        "Override size: 700x400\nOverride density: 0",
    ]:
        with pytest.raises(ValueError):
            parse_geometry(malformed)


def test_checkup_has_six_rows_and_never_controls_or_installs(tmp_path):
    adb = Inventory()
    provider = AndroidProvider(
        transport=adb, server=tmp_path / "absent.jar", access_jar=tmp_path / "absent.jar"
    )
    alias = provider.list_devices()[0]["device"]
    report = provider.checkup(alias)
    assert [row["name"] for row in report["checks"]] == [
        "adb",
        "video",
        "virtual_display",
        "touch",
        "unicode",
        "accessibility",
    ]
    assert [row["status"] for row in report["checks"]] == [
        "observed",
        "blocked",
        "available",
        "available",
        "blocked",
        "blocked",
    ]
    assert "1080x2250/390" in report["checks"][2]["detail"]
    assert "fake-a" not in str(report)
    adb.raw[1] += "ro.mi.os.version.name=OS1\npersist.security.adbinput=0\n"
    assert provider.checkup(alias)["checks"][3]["status"] == "blocked"
    adb.devices = "demo unauthorized transport_id:1"
    locked = provider.list_devices()[0]["device"]
    assert [c["status"] for c in provider.checkup(locked)["checks"]] == ["blocked"] + [
        "unknown"
    ] * 5


def test_checked_server_and_complete_scrcpy_options(tmp_path):
    adb = Inventory()
    invalid = tmp_path / "wrong.jar"
    invalid.write_bytes(b"synthetic")
    provider = AndroidProvider(transport=adb, server=invalid)
    alias = provider.list_devices()[0]["device"]
    with pytest.raises(EngineError, match="checksum"):
        provider.open(alias, True, "detail", "h265", 120, None)
    assert not any("push" in args for args in adb.calls)
    record = provider.registry.resolve(alias)
    for profile in ("balanced", "quick", "lite", "detail"):
        for fps in (60, 90, 120):
            opts = Settings(True, profile, "h265", fps).options(record)
            assert f"max_fps={fps}" in opts and "new_display=1080x2250/390" in opts
            assert "max-bframes=0" in opts and "video_codec=h265" in opts
            assert "clipboard_autosync=false" in opts and "power_on=false" in opts
            assert "display_id=" not in opts
    main = Settings(virtual=False).options(record)
    assert "display_id=0" in main and "new_display=" not in main
    for args in [
        (True, "lite", "av1", 60),
        (True, "fast", "h264", 60),
        (1, "lite", "h264", 60),
        (True, "lite", "h264", True),
        (True, "lite", "h264", 240),
    ]:
        with pytest.raises(ValueError):
            Settings(*args)
    adb.raw[1] = adb.raw[1].replace("sdk=35", "sdk=37")
    provider.list_devices()
    assert "vd_desktop_mode=true" in Settings().options(provider.registry.resolve(alias))
    adb.raw[1] = adb.raw[1].replace("sdk=37", "sdk=28")
    provider.list_devices()
    with pytest.raises(EngineError, match="android_10_or_later"):
        Settings().options(provider.registry.resolve(alias))


def test_dex_staging_checks_remote_integrity_and_cleans_owned_files(monkeypatch, tmp_path):
    artifact = tmp_path / "my helper.jar"
    artifact.write_bytes(b"not an apk")
    adb = Inventory()
    target = Device(adb, Transport("example", 5, "usb", "device"))
    checksum = hashlib.sha256(artifact.read_bytes()).hexdigest()
    digest = checksum
    calls = []

    def execute(*args, **kwargs):
        calls.append(args)
        return digest + "  " + args[-1] if args[-1].startswith("sha256sum ") else ""

    monkeypatch.setattr(adb, "run", execute)
    path = target.stage(artifact, "access")
    assert path.startswith("/data/local/tmp/naiwa-access-")
    target.remove("/not-ours")
    target.close()
    target.close()
    assert calls[0][:3] == ("-t", "5", "push")
    assert calls[-1] == ("-t", "5", "shell", "rm -f " + path)
    assert len(calls) == 3
    digest = "wrong"
    with pytest.raises(EngineError, match="device_copy_not_verified"):
        target.stage(artifact, "access")
    assert len(calls) == 6 and calls[-1][-1].startswith("rm -f /data/local/tmp/naiwa-access-")
    with pytest.raises(ValueError):
        target.stage(artifact, "../unexpected")
    assert not any("install" in args for args in calls)


def test_runner_is_local_redacts_platform_errors_and_uses_no_shell(monkeypatch):
    seen = []
    monkeypatch.setenv("ADB_SERVER_SOCKET", "tcp:remote:1")
    monkeypatch.setenv("ANDROID_SERIAL", "private-device")
    monkeypatch.setenv("NAIWA_DESKTOP_TOKEN", "should-never-propagate")
    monkeypatch.setenv("naiwa_future_capability", "should-never-propagate")

    def mock_run(argv, **kwargs):
        seen.append((argv, kwargs))
        return SimpleNamespace(returncode=1, stdout=b"private phone error")

    monkeypatch.setattr(adb_module.subprocess, "run", mock_run)
    with pytest.raises(EngineError) as caught:
        Adb("custom-adb").run("devices", "-l")
    assert str(caught.value) in PUBLIC_ERRORS
    assert "private" not in str(caught.value)
    argv, options = seen.pop()
    assert argv == ["custom-adb", "devices", "-l"] and options["shell"] is False
    assert "ANDROID_SERIAL" not in options["env"] and "ADB_SERVER_SOCKET" not in options["env"]
    assert not any(k.upper().startswith("NAIWA_") for k in options["env"])

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(["secret"], 2)

    monkeypatch.setattr(adb_module.subprocess, "run", timeout)
    with pytest.raises(EngineError, match="^adb_timeout$"):
        Adb().run("pair", "example")


@pytest.mark.parametrize("accepted", [True, False])
def test_real_smart_socket_frames_and_pinned_transport(monkeypatch, accepted):
    # Redirect the *sole* client connect to our ephemeral loopback listener.
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    listener.settimeout(3)
    original = socket.create_connection

    def connect(endpoint, timeout):
        assert endpoint == ("127.0.0.1", 5037)
        return original(listener.getsockname(), timeout=timeout)

    monkeypatch.setattr(adb_module.socket, "create_connection", connect)
    requests = []

    def serve():
        with listener.accept()[0] as peer:
            peer.settimeout(2)
            for part in range(2):
                length = int(receive(peer, 4), 16)
                requests.append(receive(peer, length))
                if not accepted and part == 1:
                    peer.sendall(b"FAIL0007private")
                else:
                    peer.sendall(b"OK")
                    peer.sendall(b"AY")
            if accepted:
                peer.sendall(b"stream")

    thread = threading.Thread(target=serve)
    thread.start()
    try:
        if accepted:
            with Adb().open_service(41, "localabstract:scrcpy_fixture", 2) as stream:
                assert receive(stream, 6) == b"stream"
                with pytest.raises(EOFError):
                    receive(stream, 1)
        else:
            with pytest.raises(EngineError, match="^adb_service_unavailable$"):
                Adb().open_service(41, "localabstract:scrcpy_fixture", 2)
    finally:
        thread.join(3)
        listener.close()
    assert not thread.is_alive()
    assert requests == [b"host:transport-id:41", b"localabstract:scrcpy_fixture"]
