# SPDX-License-Identifier: Apache-2.0
"""A socketpair mirror and simulated package manager, never an installation on a phone."""

from dataclasses import replace
from zipfile import ZipFile

import pytest
from test_engine_stream import lab as adb_fixture  # noqa: F401

from companion import build
from naiwa import studio_install as install
from naiwa.contract import CATALOG, Fault
from naiwa.desktop import Desktop
from naiwa.engine import EngineError
from naiwa.gateway import Gateway
from naiwa.pool import Pool


def test_signed_file_is_required_and_the_release_payload_is_pinned(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    with pytest.raises(Fault, match="companion_apk_missing"):
        install._signed_apk()
    destination = tmp_path / install.APK_NAME
    destination.write_bytes(b"not an APK")
    with pytest.raises(Fault, match="companion_apk_invalid"):
        install._signed_apk()
    if build.APK.exists():
        with ZipFile(build.APK) as apk:
            assert install._payload_digest(apk) == install.PAYLOAD_SHA256
        destination.write_bytes(build.APK.read_bytes())
        with pytest.raises(Fault, match="companion_apk_invalid"):
            install._signed_apk()


@pytest.fixture
def usb(adb_fixture, monkeypatch):  # noqa: F811
    provider, alias, bus = adb_fixture
    pool = Pool([provider])
    desk = Desktop(Gateway(pool))
    try:
        target = {"device": alias, "virtual": False}
        desk.command({"op": "open", "options": target})
        surface = pool.device(alias).surfaces[False]
        command = dict(
            op="install_companion",
            **target,
            stream=surface.video.stream,
            generation=surface.video.generation,
            epoch=surface.device.desktop_epoch,
        )
        monkeypatch.setattr(install, "_signed_apk", lambda: b"signed")
        yield desk, command, surface, bus
    finally:
        desk.close()
        pool.close()


@pytest.mark.parametrize("reply", ["Success\n", "denied", "lost"])
def test_studio_installs_only_current_usb_payload_once(usb, monkeypatch, reply):
    desk, command, surface, bus = usb
    run = bus.run
    attempts = []

    def fake(*args, **kwargs):
        if "install" not in args:
            return run(*args, **kwargs)
        assert args == ("-t", "1", "shell", "-T", "cmd", "package", "install", "-r", "-S", "6")
        assert kwargs["stdin"] == b"signed"
        attempts.append(1)
        if reply == "lost":
            raise EngineError("adb_timeout")
        return reply

    monkeypatch.setattr(bus, "run", fake)
    if reply.startswith("Success"):
        assert desk.command(command) == {"installed": True}
    else:
        with pytest.raises(Fault, match="companion_install_unknown"):
            desk.command(command)
    assert attempts == [1] and not surface.device.installing


def test_studio_install_rejects_changed_binding_path_injection_and_revocation(usb):
    desk, command, surface, bus = usb
    assert all("install" not in name for name in CATALOG)
    with pytest.raises(Fault, match="invalid_local_request"):
        desk.command({**command, "path": "other.apk"})
    with pytest.raises(Fault, match="stale_epoch"):
        desk.command({**command, "epoch": -1})
    surface.device.installing = True
    with pytest.raises(Fault, match="device_busy"):
        desk.command(command)
    surface.device.installing = False
    with pytest.raises(Fault, match="display_changed"):
        install.install_companion(surface, live=lambda: False)
    original = surface.target
    for target in (
        replace(original, route="wifi"),
        replace(original, virtual=True),
        replace(original, physical="other"),
    ):
        surface.target = target
        with pytest.raises(Fault, match="companion_usb_required"):
            install.install_companion(surface)
    surface.target = original
    bus.devices = "phoneA device usb:fake transport_id:2"
    with pytest.raises(Fault, match="companion_usb_required"):
        desk.command(command)
    assert not surface.device.installing
    assert not any("install" in args for args in bus.calls)
