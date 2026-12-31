# SPDX-License-Identifier: Apache-2.0
"""One local Studio command. Never accept an APK path or device serial from the caller."""

from __future__ import annotations

import hashlib
import io
import os
import stat
import sys
from collections.abc import Callable
from pathlib import Path
from zipfile import ZIP_STORED, BadZipFile, ZipFile

from .contract import Fault
from .engine import AndroidProvider, Endpoint, EngineError
from .engine.adb import parse_devices
from .pool import Surface

APK_NAME = "NaiWa-Companion-0.6.0.apk"
MAX_APK = 4 * 1024 * 1024
# Pin the exact release contents, independent of the owner's v2/v3 signing block.
PAYLOAD_SHA256 = "c4240707e699998dfb207b7d50abbc8b746c84c5bfff11bb33a088c99783a5fe"


def _payload_digest(archive: ZipFile) -> str:
    """Release APKs are stored verbatim. Never unpack to disk or inflate untrusted data."""
    items = archive.infolist()
    if (
        len(items) > 128
        or any(item.compress_type != ZIP_STORED or item.flag_bits & 1 for item in items)
        or sum(item.file_size for item in items) > MAX_APK
        or len(set(archive.namelist())) != len(items)
    ):
        raise Fault("companion_apk_invalid")
    digest = hashlib.sha256()
    for item in sorted(items, key=lambda i: i.filename):
        digest.update(item.filename.encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(archive.read(item)).digest())
    return digest.hexdigest()


def _package_path() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        raise Fault("companion_apk_missing")
    folder = Path(local)
    if not folder.is_absolute() or folder.drive.startswith("\\\\") or ".." in folder.parts:
        raise Fault("companion_apk_invalid")
    override = folder / APK_NAME
    # A developer identity must continue to receive its own upgrades. An invalid
    # override fails closed, even when the distribution includes a valid APK.
    app = Path(__file__).absolute().parents[1]
    if (
        not os.path.lexists(override)
        and app.name == "app"
        and Path(sys.executable) == app.parent / "runtime/python.exe"
    ):
        return app / APK_NAME
    return override


def _signed_apk() -> bytes:
    path = _package_path()
    try:
        for part in (*reversed(path.parents), path):
            info = part.lstat()
            if stat.S_ISLNK(info.st_mode) or (
                getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            ):
                raise Fault("companion_apk_invalid")
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= MAX_APK:
            raise Fault("companion_apk_invalid")
        with path.open("rb") as source:
            package = source.read(MAX_APK + 1)
        with ZipFile(io.BytesIO(package)) as archive:
            # The local sign.py script verifies the v3 signature using apksig. Reject
            # unsigned builds here. Android verifies signatures and upgrade identity.
            end = archive.start_dir
            if (
                len(package) != info.st_size
                or package[end - 16 : end] != b"APK Sig Block 42"
                or _payload_digest(archive) != PAYLOAD_SHA256
            ):
                raise Fault("companion_apk_invalid")
        return package
    except FileNotFoundError:
        raise Fault("companion_apk_missing") from None
    except (BadZipFile, OSError, ValueError, RuntimeError, EOFError):
        raise Fault("companion_apk_invalid") from None


def install_companion(surface: Surface, *, live: Callable[[], bool] = lambda: True) -> dict:
    """Stream the bytes already inspected to this pane's USB transport exactly once."""
    target = surface.target
    endpoint = surface.endpoint
    if (
        target.route != "usb"
        or target.virtual
        or not isinstance(target.provider, AndroidProvider)
        or not isinstance(endpoint, Endpoint)
        or endpoint.display != 0
        or not endpoint.alive()
        or target.device != endpoint.record.device
        or target.physical != endpoint.record.physical
    ):
        raise Fault("companion_usb_required")
    device = endpoint.stream.device
    bound = endpoint.record.entry
    if (
        device.entry != bound
        or bound.route != "usb"
        or bound.state != "device"
        or not bound.transport_id
        or bound.serial.startswith("emulator-")
        or ":" in bound.serial
        or "._adb" in bound.serial
    ):
        raise Fault("companion_usb_required")
    package = _signed_apk()
    try:
        entries = parse_devices(device.adb.run("devices", "-l", timeout=2))
    except EngineError:
        raise Fault("companion_usb_required") from None
    if [row for row in entries if row.serial == bound.serial] != [bound]:
        raise Fault("companion_usb_required")
    if surface.endpoint is not endpoint or not endpoint.alive() or not live():
        raise Fault("display_changed")
    try:
        reply = device.adb.run(
            "-t",
            str(bound.transport_id),
            "shell",
            "-T",
            "cmd",
            "package",
            "install",
            "-r",
            "-S",
            str(len(package)),
            stdin=package,
            timeout=45,
        )
    except EngineError:
        raise Fault("companion_install_unknown") from None
    if reply.strip() != "Success":
        raise Fault("companion_install_unknown")
    return {"installed": True}
