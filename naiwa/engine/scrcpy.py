# SPDX-License-Identifier: Apache-2.0
"""The scrcpy 5.2 data and control contracts. No host decoder or clipboard."""

from __future__ import annotations

import re
import secrets
import select
import socket
import struct
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Lock, RLock, Thread
from typing import Callable, Protocol

from .adb import Device, EngineError, receive, shutdown
from .registry import Record

_PROFILES = {
    "lite": (960, 3_000_000),
    "quick": (1280, 6_000_000),
    "balanced": (1920, 10_000_000),
    "detail": (0, 18_000_000),
}
_SERVER_CLASS = "com.genymobile.scrcpy.Server 5.2"
_HEADER = struct.Struct(">QI")
_CONFIG = 1 << 62
_KEY = 1 << 61
_SESSION = 1 << 63
_DISPLAY = re.compile(
    rb"^\[server\] INFO: New display: [0-9]+x[0-9]+/[0-9]+ \(id=([1-9][0-9]{0,8})\)\r?\n$"
)


class VideoSink(Protocol):
    def configure(self, codec: str, width: int, height: int) -> None: ...

    def publish(self, data: bytes, pts: int, *, config: bool, key: bool) -> bool: ...

    def set_reset(self, callback: Callable[[], None]) -> None: ...


@dataclass(frozen=True, slots=True)
class Settings:
    virtual: bool = True
    profile: str = "balanced"
    codec: str = "h264"
    fps: int = 60

    def __post_init__(self):
        if (
            type(self.virtual) is not bool
            or self.profile not in _PROFILES
            or self.codec not in {"h264", "h265"}
            or type(self.fps) is not int
            or self.fps not in {60, 90, 120}
        ):
            raise ValueError("invalid_stream_settings")

    def options(self, record: Record) -> str:
        if not record.api or record.api < 29:
            raise EngineError("android_10_or_later_required")
        size, rate = _PROFILES[self.profile]
        if self.codec == "h264":
            size, rate = {"balanced": (1600, 6_000_000), "detail": (1920, 7_500_000)}.get(
                self.profile, (size, rate)
            )
        options = [
            "tunnel_forward=true",
            "audio=false",
            "power_on=false",
            "control=true",
            "clipboard_autosync=false",
            "cleanup=true",
            "send_device_meta=false",
            "send_dummy_byte=true",
            "send_stream_meta=true",
            "send_frame_meta=true",
            "log_level=info",
            f"video_codec={self.codec}",
            f"max_fps={self.fps}",
            f"max_size={size}",
            f"video_bit_rate={rate * self.fps // 60}",
            "video_codec_options=max-bframes=0,i-frame-interval=1",
        ]
        if self.virtual:
            if not record.geometry:
                raise EngineError("virtual_display_geometry_required")
            options.extend(
                [
                    "new_display=" + record.geometry.spec(),
                    "vd_destroy_content=true",
                    "vd_system_decorations=true",
                    "display_ime_policy=local",
                    "vd_name=NaiWa",
                ]
            )
            if record.api >= 37:
                options.append("vd_desktop_mode=true")
        else:
            options.append("display_id=0")
        return " ".join(options)


def server_command(remote: str, options: str) -> str:
    if not re.fullmatch(r"/data/local/tmp/naiwa-scrcpy-[0-9a-f]{24}\.jar", remote):
        raise EngineError("invalid_server_path")
    return f"CLASSPATH={remote} app_process / {_SERVER_CLASS} {options}"


def encoders(device: Device, server: Path) -> set[str]:
    """Hardware capabilities, without opening a display or generating an input event."""
    path = device.stage(server, "scrcpy")
    try:
        out = device.shell(server_command(path, "list_encoders=true cleanup=true"), timeout=8)
        if "List of video encoders:" not in out:
            raise EngineError("encoder_probe_unavailable")
        return set(re.findall(r"--video-codec=(h26[45])\s+--video-encoder=", out))
    finally:
        device.remove(path)


def session_size(flags: int, value: int) -> tuple[int, int]:
    width, height = flags & 0xFFFFFFFF, value
    if flags >> 32 not in {0x80000000, 0x80000001} or not (
        1 <= width <= 16384 and 1 <= height <= 16384
    ):
        raise EngineError("invalid_video_session")
    return width, height


def _drain_control(control: socket.socket) -> None:
    # Clipboard sync is disabled. No content from a device message enters a projection.
    kind = receive(control, 1)[0]
    if kind == 0:
        length = int.from_bytes(receive(control, 4), "big")
        if length > 262144:
            raise EngineError("invalid_device_message")
        receive(control, length)
    elif kind == 1:
        receive(control, 8)
    elif kind == 2:
        _, length = struct.unpack(">HH", receive(control, 4))
        receive(control, length)
    else:
        raise EngineError("unknown_device_message")


class Stream:
    """A video/control pair bound to one ADB transport and one Android display."""

    def __init__(self, device: Device, record: Record, settings: Settings, sink: VideoSink):
        self.device = device
        self.settings = settings
        self.sink = sink
        self._options = settings.options(record)
        self._scid = f"{secrets.randbits(31):08x}"
        self._sockets: list[socket.socket] = []
        self._stop = Event()
        self._ready = Event()
        self._state = Lock()
        self.tx = RLock()
        # tx may cover a timed gesture. Only an individual socket write is
        # serialized with a format change, never the whole gesture.
        self._wire = RLock()
        self._contact: tuple[str, int, Callable[[int, int], bytes]] | None = None
        self._shape = (0, 0, 0)  # video width, height, generation
        self.display = -1 if settings.virtual else 0
        self._control: socket.socket | None = None
        self._threads: list[Thread] = []
        self.touch_denied = False
        self.encoded = False

    @property
    def shape(self) -> tuple[int, int, int]:
        with self._state:
            return self._shape

    @property
    def identifier(self) -> str:
        return self._scid

    def _keep(self, sock: socket.socket) -> socket.socket:
        with self._state:
            if self._stop.is_set():
                shutdown(sock)
                raise EngineError("stream_closed")
            self._sockets.append(sock)
            return sock

    def _worker(self, task: Callable, sock: socket.socket) -> None:
        def run():
            try:
                task(sock)
            except (OSError, EOFError, ValueError, EngineError, RuntimeError):
                pass
            finally:
                self.close()

        thread = Thread(target=run, name="naiwa-" + task.__name__.strip("_"), daemon=True)
        self._threads.append(thread)
        thread.start()

    def _channel(self, deadline: float) -> socket.socket:
        delay = 0.015
        while not self._stop.is_set() and time.monotonic() < deadline:
            try:
                return self._keep(
                    self.device.open_service(
                        "localabstract:scrcpy_" + self._scid,
                        timeout=max(0.05, deadline - time.monotonic()),
                    )
                )
            except EngineError as exc:
                if str(exc) != "adb_service_unavailable":
                    raise
                # app_process has not opened its abstract socket yet.
                self._stop.wait(min(delay, max(0, deadline - time.monotonic())))
                delay = min(0.12, delay * 1.6)
        raise EngineError("scrcpy_server_unavailable")

    def start(self, server: Path) -> None:
        remote = self.device.stage(server, "scrcpy")
        try:
            launch = server_command(remote, f"scid={self._scid} {self._options}")
            logs = self._keep(self.device.open_service("shell:" + launch))
            logs.settimeout(None)
            self._worker(self._logs, logs)
            deadline = time.monotonic() + 10
            video = self._channel(deadline)
            if receive(video, 1) != b"\0":
                raise EngineError("invalid_scrcpy_handshake")
            control = self._channel(deadline)
            control.settimeout(3)
            self._control = control
            if receive(video, 4) != self.settings.codec.encode("ascii"):
                raise EngineError("unexpected_video_codec")
            self._configure(*_HEADER.unpack(receive(video, _HEADER.size)))
            if self.settings.virtual:
                self._ready.wait(max(0, deadline - time.monotonic()))
            if self.display < 0 or self._stop.is_set():
                raise EngineError("display_not_confirmed")
            self.sink.set_reset(self.request_reset)
            # Idle displays need not emit packets. Only bound an in-progress read.
            video.settimeout(5)
            self._worker(self._pump, video)
            self._worker(self._responses, control)
        except (OSError, EOFError):
            self.close()
            raise EngineError("scrcpy_handshake_failed") from None
        except BaseException:
            self.close()
            raise

    def _logs(self, sock: socket.socket) -> None:
        with sock.makefile("rb") as source:
            while not self._stop.is_set():
                line = source.readline(8192)
                if not line:
                    return
                if self.display < 0 and (match := _DISPLAY.search(line)):
                    self.display = int(match[1])
                    self._ready.set()
                if b"INJECT_EVENTS" in line or b"Injecting to another application" in line:
                    self.touch_denied = True
                # All other output is untrusted, including app names and device identifiers.

    def _configure(self, flags: int, value: int) -> None:
        width, height = session_size(flags, value)
        with self._wire:
            with self._state:
                self._shape = (width, height, self._shape[2] + 1)
                self.encoded = False
            # Android already expects the new dimensions. Only CANCEL may
            # cross this boundary, before the next generation is exposed.
            self.cancel_contact()
            self.sink.configure(self.settings.codec, width, height)

    def _pump(self, video: socket.socket) -> None:
        while not self._stop.is_set():
            if not select.select([video], [], [], 1.0)[0]:
                continue
            flags, length = _HEADER.unpack(receive(video, _HEADER.size))
            if flags & _SESSION:
                self._configure(flags, length)
                continue
            if length == 0 or flags & _CONFIG and flags != _CONFIG:
                raise EngineError("invalid_video_packet")
            payload = receive(video, length)
            # Parameter sets and PTS discontinuities can change the generation
            # without a session header. Keep publication atomic with the final
            # liveness check + write of a pointer packet. No blocking read here.
            with self._wire:
                before = getattr(self.sink, "generation", 0)
                accepted = self.sink.publish(
                    payload,
                    flags & (_KEY - 1),
                    config=bool(flags & _CONFIG),
                    key=bool(flags & _KEY),
                )
                if before != getattr(self.sink, "generation", 0):
                    self.cancel_contact(video=before)
                if accepted:
                    self.encoded = True

    def _responses(self, control: socket.socket) -> None:
        while not self._stop.is_set():
            if select.select([control], [], [], 1.0)[0]:
                _drain_control(control)

    def alive(self) -> bool:
        return not self._stop.is_set() and self.display >= 0 and self._control is not None

    def interrupted(self, timeout: float) -> bool:
        return self._stop.wait(max(0, timeout))

    def send_guarded(
        self,
        packet: bytes,
        generation: int,
        verify: Callable[[], bool],
        live: Callable[[], bool] | None,
    ) -> bool:
        # Device reads must not freeze video publication. Never queue a verified
        # packet behind a format change or send it twice. Only the read may repeat.
        with self.tx:
            for attempt in range(2):
                if attempt:
                    with self._wire:
                        pass  # Wait out contention before sampling Android again.
                if not verify():
                    return False
                if self._wire.acquire(blocking=False):
                    try:
                        self.send(packet, generation, live=live)
                        return True
                    finally:
                        self._wire.release()
        return False

    def send(
        self,
        packet: bytes,
        generation: int | None = None,
        *,
        live: Callable[[], bool] | None = None,
    ) -> None:
        with self.tx, self._wire:
            if not self.alive():
                raise EngineError("stream_closed")
            if generation is not None and generation != self.shape[2]:
                raise EngineError("stale_video_session")
            if live is not None and live() is not True:
                raise EngineError("gesture_cancelled")
            try:
                self._control.sendall(packet)
            except OSError:
                # The write may already have reached Android. Do not send it again.
                self.close()
                raise EngineError("dispatch_outcome_unknown") from None

    def contact(
        self,
        key: str,
        phase: str,
        packet: bytes,
        generation: int,
        live: Callable[[], bool],
        cancel: Callable[[int, int], bytes],
    ):
        with self.tx, self._wire:
            current = self._contact
            video = getattr(self.sink, "generation", 0)
            if phase == "down":
                if current:
                    raise EngineError("gesture_cancelled")
            elif not current or current[:2] != (key, video):
                raise EngineError("gesture_cancelled")
            if live() is not True:
                raise EngineError("gesture_cancelled")
            self.send(packet, generation)
            self._contact = None if phase == "up" else (key, video, cancel)

    def cancel_contact(self, key: str | None = None, *, video: int | None = None):
        """Cancel only the original pointer on this exact control socket. Never replay UP."""
        with self._wire:
            current = self._contact
            if not current or key is not None and current[0] != key:
                return
            if video is not None and current[1] != video:
                return
            self._contact = None
            if self.alive():
                try:
                    self._control.sendall(current[2](*self.shape[:2]))
                except OSError:
                    self.close()

    def request_reset(self) -> None:
        if self.alive():
            self.send(b"\x11")

    def close(self) -> None:
        with self._wire:
            self.cancel_contact()
            with self._state:
                if self._stop.is_set():
                    return
                self._stop.set()
                self._ready.set()
                sockets, self._sockets = self._sockets, []
        for sock in sockets:
            shutdown(sock)
