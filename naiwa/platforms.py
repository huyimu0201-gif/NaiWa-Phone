# SPDX-License-Identifier: Apache-2.0
"""OS boundary for the local agent rendezvous and future desktop integrations."""

from __future__ import annotations

import ctypes
import json
import os
import re
import secrets
import stat
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


class HelloUnlock(Protocol):
    """Future user-presence check. Implementations must never accept a PIN from MCP."""

    def verify_local_presence(self, reason: str) -> bool: ...


class RemoteRoute(Protocol):
    """Future opt-in, authenticated route for an already enrolled Companion."""

    def resolve_peer(self, alias: str) -> str: ...


class Notifications(Protocol):
    """Future desktop-only observer for explicitly allowed notification categories."""

    def publish(self, alias: str, category: str) -> None: ...


@dataclass(frozen=True, slots=True)
class Extensions:
    hello: HelloUnlock | None = None
    tailscale: RemoteRoute | None = None
    notifications: Notifications | None = None


def state_dir() -> Path:
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / "NaiWaPhone" / "run"
    root = Path(os.environ.get("XDG_RUNTIME_DIR") or Path.home() / ".local" / "state")
    return root / "naiwa-phone"


def _dpapi(data: bytes, protect: bool) -> bytes:
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]

    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.addressof(buffer))
    result = Blob()
    api = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    fn = api.CryptProtectData if protect else api.CryptUnprotectData
    fn.argtypes = [
        ctypes.POINTER(Blob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(Blob),
    ]
    fn.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise OSError("user_protection_failed")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel.LocalFree(result.data)


def _private(path: Path, *, directory=False):
    info = path.lstat()
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not valid or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise PermissionError("unsafe_rendezvous")
    if os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise PermissionError("rendezvous_permissions")


@dataclass(frozen=True)
class Address:
    port: int
    token: str = field(repr=False)

    def __post_init__(self):
        if (
            type(self.port) is not int
            or not 1 <= self.port <= 65535
            or not re.fullmatch(r"[A-Za-z0-9_.~-]{32,256}", self.token)
        ):
            raise ValueError("invalid_local_address")

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"


def locate(directory: Path) -> Address:
    _private(directory, directory=True)
    path = directory / "agent.ipc"
    _private(path)
    if path.stat().st_size > 4096:
        raise ValueError("invalid_rendezvous")
    raw = path.read_bytes()
    value = json.loads(_dpapi(raw, False) if os.name == "nt" else raw)
    return Address(value["port"], value["token"])


@contextmanager
def announce(directory: Path, address: Address):
    """One owner per state directory. Advertise only the agent's capability."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    _private(directory, directory=True)
    lock = directory / "owner.lock"
    if lock.exists():
        _private(lock)
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path = directory / "agent.ipc"
        if path.exists():
            _private(path)
        raw = json.dumps({"port": address.port, "token": address.token}).encode()
        protected = _dpapi(raw, True) if os.name == "nt" else raw
        temp = directory / ("agent-" + secrets.token_hex(8) + ".tmp")
        try:
            with os.fdopen(os.open(temp, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600), "wb") as f:
                f.write(protected)
                f.flush()
                os.fsync(f.fileno())
            temp.replace(path)
            if locate(directory) != address:
                raise OSError("rendezvous_verification_failed")
            yield
        finally:
            with suppress(FileNotFoundError):
                temp.unlink()
            with suppress(FileNotFoundError):
                if path.read_bytes() == protected:
                    path.unlink()
    finally:
        os.close(fd)
