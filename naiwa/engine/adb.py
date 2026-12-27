# SPDX-License-Identifier: Apache-2.0
"""Small, explicitly addressed ADB transport. No shell, SDK or daemon is started on import."""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import socket
import subprocess
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock


class EngineError(RuntimeError):
    """Safe to relay locally. Never include a serial, command, stdout or stderr."""


def receive(sock: socket.socket, size: int) -> bytes:
    if not 0 <= size <= 16 * 1024 * 1024:
        raise EngineError("invalid_frame_size")
    data = sock.recv(size) if size else b""
    if len(data) == size:
        return data
    if not data:
        raise EOFError("stream_closed")
    result = bytearray(size)
    result[: len(data)] = data
    view = memoryview(result)[len(data) :]
    while view:
        count = sock.recv_into(view)
        if not count:
            raise EOFError("stream_truncated")
        view = view[count:]
    return bytes(result)


def shutdown(sock: socket.socket | None) -> None:
    if sock is not None:
        with suppress(OSError):
            sock.shutdown(socket.SHUT_RDWR)
        with suppress(OSError):
            sock.close()


def _request(sock: socket.socket, service: str) -> None:
    body = service.encode("ascii")
    if not 0 < len(body) <= 65535 or b"\0" in body:
        raise ValueError("invalid_adb_service")
    sock.sendall(f"{len(body):04x}".encode("ascii") + body)
    if receive(sock, 4) != b"OKAY":
        # FAIL may contain arbitrary device output. Do not log or forward it.
        raise EngineError("adb_service_unavailable")


class Adb:
    """One local Platform Tools server. Inject a fake instead for tests."""

    def __init__(self, executable: str = "adb"):
        self.executable = executable

    def run(self, *args: str, stdin: bytes | None = None, timeout: float = 6.0) -> str:
        # ADB can spawn a long-lived server. Never let it inherit local daemon credentials.
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("NAIWA_")}
        for key in (
            "ADB_SERVER_SOCKET",
            "ANDROID_ADB_SERVER_ADDRESS",
            "ANDROID_ADB_SERVER_PORT",
            "ANDROID_SERIAL",
            "ADB_TRACE",
        ):
            env.pop(key, None)
        try:
            proc = subprocess.run(
                [self.executable, *args],
                env=env,
                shell=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                input=stdin if stdin is not None else b"",
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=timeout,
                check=False,
            )
        except FileNotFoundError:
            raise EngineError("platform_tools_missing") from None
        except subprocess.TimeoutExpired:
            raise EngineError("adb_timeout") from None
        except OSError:
            raise EngineError("adb_unavailable") from None
        if proc.returncode or len(proc.stdout) > 8 * 1024 * 1024:
            raise EngineError("adb_request_failed")
        return proc.stdout.decode("utf-8", "replace").replace("\r", "")

    def open_service(self, transport: int, service: str, timeout: float) -> socket.socket:
        """Use ADB's existing local smart socket, without another listening port."""
        try:
            sock = socket.create_connection(("127.0.0.1", 5037), timeout=timeout)
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                _request(sock, f"host:transport-id:{transport}")
                _request(sock, service)
                return sock
            except BaseException:
                shutdown(sock)
                raise
        except (OSError, EOFError):
            raise EngineError("adb_stream_lost") from None


@dataclass(frozen=True, slots=True)
class Transport:
    serial: str = field(repr=False)
    transport_id: int
    route: str
    state: str


def parse_devices(raw: str) -> list[Transport]:
    """Only accept unambiguous transport ids for writing to real devices."""
    rows = []
    seen = set()
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) < 2 or parts[0] in {"*", "List", "adb:"}:
            continue
        serial, state = parts[:2]
        if not re.fullmatch(r"[\w.:/%[\]-]{1,255}", serial, re.ASCII):
            continue
        if state == "no" and parts[2:3] == ["permissions"]:
            state = "no_permissions"
        if state not in {
            "device",
            "offline",
            "unauthorized",
            "authorizing",
            "connecting",
            "no_permissions",
            "recovery",
            "bootloader",
            "sideload",
            "rescue",
        }:
            continue
        fields = dict(part.split(":", 1) for part in parts[2:] if ":" in part)
        tid = fields.get("transport_id", "")
        number = int(tid) if re.fullmatch(r"[1-9][0-9]{0,17}", tid) else 0
        if number in seen:
            raise EngineError("ambiguous_transport")
        if number:
            seen.add(number)
        elif state == "device":
            state = "unsupported_transport"
        route = "wifi" if "usb" not in fields and (":" in serial or "._adb" in serial) else "usb"
        rows.append(Transport(serial, number, route, state))
    return rows


class Device:
    """An open operation never silently follows a new USB or network transport."""

    def __init__(self, adb: Adb, entry: Transport):
        if entry.state != "device" or not entry.transport_id:
            raise EngineError("device_not_authorized")
        self.adb = adb
        self.entry = entry
        self._paths: set[str] = set()
        self._lock = Lock()

    def command(self, *args: str, timeout: float = 6.0) -> str:
        return self.adb.run("-t", str(self.entry.transport_id), *args, timeout=timeout)

    def shell(self, script: str, timeout: float = 6.0) -> str:
        # Only internal, fixed commands and validated paths may enter this method.
        return self.command("shell", script, timeout=timeout)

    def open_service(self, service: str, *, timeout: float = 5.0) -> socket.socket:
        return self.adb.open_service(self.entry.transport_id, service, timeout)

    def stage(self, artifact: Path, kind: str) -> str:
        """Push an ephemeral DEX container, never install an APK."""
        if kind not in {"scrcpy", "access"}:
            raise ValueError("unknown_artifact_kind")
        digest = artifact_digest(artifact)
        if kind == "scrcpy" and digest != SERVER_SHA256:
            raise EngineError("scrcpy_5_2_checksum_mismatch")
        remote = f"/data/local/tmp/naiwa-{kind}-{secrets.token_hex(12)}.jar"
        with self._lock:
            self._paths.add(remote)
        try:
            self.command("push", str(artifact.resolve()), remote, timeout=25.0)
            reported = self.shell("sha256sum " + remote).split()
            if not reported or not secrets.compare_digest(reported[0], digest):
                raise EngineError("device_copy_not_verified")
        except BaseException:
            self.remove(remote)
            raise
        return remote

    def remove(self, path: str) -> None:
        """Only remove files allocated by this Device instance."""
        with self._lock:
            if path not in self._paths:
                return
            self._paths.remove(path)
        with suppress(EngineError, OSError):
            self.shell("rm -f " + path, timeout=2)

    def close(self) -> None:
        with self._lock:
            paths = tuple(self._paths)
        for path in paths:
            self.remove(path)


# Published by Genymobile in scrcpy v5.2 install_release.sh.
SERVER_SHA256 = "24c077cb675b72adfa759e9d46a561585201a999fba172e196de85c71aae7e56"


def artifact_digest(path: Path | None) -> str:
    if path is None:
        raise EngineError("artifact_missing")
    try:
        if not path.is_file() or not 1 <= path.stat().st_size <= 32 * 1024 * 1024:
            raise EngineError("invalid_artifact")
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError:
        raise EngineError("artifact_unreadable") from None
