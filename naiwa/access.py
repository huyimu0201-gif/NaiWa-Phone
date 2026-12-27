# SPDX-License-Identifier: Apache-2.0
"""Short-lived Android UiAutomation connection over one authenticated adb transport."""

from __future__ import annotations

import base64
import json
import re
import socket
import struct
import threading
from contextlib import suppress
from pathlib import Path
from typing import Protocol

_LIMIT = 2 * 1024 * 1024
_HEADER = struct.Struct(">I")


class DeviceChannel(Protocol):
    def stage(self, artifact: Path, kind: str) -> str: ...
    def open_service(self, service: str, *, timeout: float) -> socket.socket: ...


def _read(channel: socket.socket, size: int) -> bytes:
    if not 0 < size <= _LIMIT:
        raise ValueError("access_length")
    data = bytearray(size)
    tail = memoryview(data)
    while tail:
        n = channel.recv_into(tail)
        if not n:
            raise EOFError
        tail = tail[n:]
    return bytes(data)


class Access:
    """One instance per device. A fresh read grants at most one edit on its own thread."""

    def __init__(self, device: DeviceChannel, access_jar: Path):
        remote = device.stage(access_jar, "access")
        if not re.fullmatch(r"/data/local/tmp/naiwa-access-[0-9a-f]{12,64}\.jar", remote):
            raise ValueError("invalid_helper_location")
        self._socket = device.open_service(
            f"exec:CLASSPATH={remote} app_process / io.naiwa.access.Main", timeout=5.0
        )
        self._lock = threading.Lock()
        self._edit = threading.local()
        self._sequence = 0
        self._closed = threading.Event()

    def _send(self, op: str, **fields) -> dict:
        with self._lock:
            if self._closed.is_set():
                raise ConnectionError("access_closed")
            self._sequence += 1
            payload = json.dumps(
                dict(id=self._sequence, op=op, **fields), ensure_ascii=False, allow_nan=False
            ).encode()
            if len(payload) > 32768:
                raise ValueError("access_request_size")
            try:
                self._socket.sendall(_HEADER.pack(len(payload)) + payload)
                length = _HEADER.unpack(_read(self._socket, _HEADER.size))[0]
                result = json.loads(_read(self._socket, length))
                if (
                    not isinstance(result, dict)
                    or type(result.get("id")) is not int
                    or result["id"] != self._sequence
                    or "display" in fields
                    and result.get("display") != fields["display"]
                ):
                    raise ValueError
            except (ValueError, RecursionError, OSError, EOFError):
                # The request might have already reached Android. Never retry it.
                self.close()
                raise ConnectionError("access_lost") from None
            if result.get("ok") is not True:
                raise PermissionError("access_denied")
            return result

    def snapshot(self, display: int, *, focus_only: bool = False) -> dict:
        self._edit.token = None
        result = self._send("observe", display=display, focus_only=focus_only)
        snap = result.get("snapshot")
        if (
            not isinstance(snap, dict)
            or type(snap.get("display")) is not int
            or snap["display"] != display
            or type(snap.get("revision")) is not int
            or not isinstance(snap.get("nodes"), list)
            or len(snap["nodes"]) > 1500
        ):
            raise PermissionError("access_unverified")
        token = result.get("editor")
        if (
            isinstance(token, str)
            and snap.get("complete") is True
            and snap.get("sensitive") is False
        ):
            self._edit.token = (display, token)
        return snap

    def visual_frame(self, display: int, revision: int, window: int, package: str) -> bytes:
        self._edit.token = None
        if display != 0 or type(revision) is not int or type(window) is not int:
            raise PermissionError("visual_unverified")
        data = self._send("frame", display=0, revision=revision, window=window, package=package)
        try:
            frame = base64.b64decode(data["frame"], validate=True)
            if not frame.startswith(b"\xff\xd8") or not frame.endswith(b"\xff\xd9"):
                raise ValueError
            return frame
        except (ValueError, TypeError, KeyError):
            raise PermissionError("visual_unverified") from None

    def text(self, display: int, text: str, mode: str = "insert") -> dict:
        ticket = getattr(self._edit, "token", None)
        self._edit.token = None
        if not ticket or ticket[0] != display:
            raise PermissionError("fresh_focus_required")
        if (
            mode not in ("insert", "replace", "clear")
            or type(text) is not str
            or len(text.encode()) > 16384
            or bool(text) == (mode == "clear")
        ):
            raise ValueError("invalid_edit")
        result = self._send("edit", display=display, editor=ticket[1], text=text, mode=mode)
        if result.get("dispatched") is not True:
            raise PermissionError("edit_not_accepted")
        receipt = {
            "dispatched": True,
            "verified": result.get("verified") is True,
            "input_route": "accessibility",
        }
        bounds = result.get("resized_search")
        if (
            receipt["verified"]
            and isinstance(bounds, list)
            and len(bounds) == 4
            and all(type(c) is int for c in bounds)
        ):
            receipt["resized_search"] = tuple(bounds)
        return receipt

    def owner_insert(self, package: str, revision: int, uid: int, text: str) -> None:
        """USB owner only. An empty payload checks the IME before a scrcpy write."""
        self._edit.token = None
        result = self._send(
            "owner_insert", display=0, package=package, revision=revision, uid=uid, text=text
        )
        status = result.get("status")
        if status == "unavailable":
            raise PermissionError("owner_keyboard_required")
        if status == "denied":
            raise PermissionError("screen_protected")
        if status != ("sent" if text else "ready"):
            raise ConnectionError("edit_outcome_unknown")

    def wait_change(self, since: int, timeout: float) -> bool:
        if timeout <= 0:
            return False
        # Cap a single waiter so another display can acquire the device channel.
        result = self._send("wait", revision=since, ms=max(1, min(150, int(timeout * 1000))))
        return result.get("changed") is True

    def close(self):
        self._closed.set()
        with suppress(OSError):
            self._socket.shutdown(socket.SHUT_RDWR)
        self._socket.close()
