# SPDX-License-Identifier: Apache-2.0
"""Annex B video fan-out. The producer never waits for a desktop or a decoder."""

from __future__ import annotations

import secrets
import struct
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

VIDEO_HEADER = struct.Struct(">4sBBHIIQHHI")
MAX_FRAME = 16 * 1024 * 1024
_START = b"\x00\x00\x00\x01"
_CODE = {"h264": 1, "h265": 2}
_PARAMS = {"h264": (7, 8), "h265": (32, 33, 34)}
_RANDOM_ACCESS = {"h264": (5,), "h265": (16, 17, 18, 19, 20, 21)}
# At 60 fps, absorb ~100 ms of browser scheduling jitter and ~67 ms of
# sender jitter. These are ceilings, not a target playback delay.
_IN_FLIGHT = 6
_PENDING = 4


def _units(data: bytes, codec: str):
    """Start codes are unescaped within Annex B. Preserve encoded payload bytes."""
    pos = data.find(b"\x00\x00\x01")
    if pos not in (0, 1) or pos == 1 and data[0]:
        raise ValueError("annex_b_required")
    while pos >= 0:
        start = pos + 3
        pos = data.find(b"\x00\x00\x01", start)
        end = len(data) if pos < 0 else pos - int(data[pos - 1] == 0)
        if end - start < (1 if codec == "h264" else 2):
            raise ValueError("empty_nal")
        kind = data[start] & 31 if codec == "h264" else (data[start] >> 1) & 63
        yield kind, start, end


class Lag:
    """Minimum clock difference over 30 seconds, in microseconds. No wall-clock sync."""

    def __init__(self):
        self.samples = deque()
        self.last: tuple[int, int] | None = None
        self.us = 0

    def update(self, pts: int, received: int):
        if self.last and (pts <= self.last[0] or received - self.last[1] > 2_000_000):
            self.samples.clear()
        self.last = pts, received
        delta = received - pts
        while self.samples and self.samples[0][0] < received - 30_000_000:
            self.samples.popleft()
        while self.samples and self.samples[-1][1] >= delta:
            self.samples.pop()
        self.samples.append((received, delta))
        self.us = min(0xFFFFFFFF, max(0, delta - self.samples[0][1]))
        return self.us


@dataclass(frozen=True, slots=True, repr=False)
class Frame:
    codec: str
    generation: int
    sequence: int
    pts: int
    width: int
    height: int
    lag_us: int
    key: bool
    payload: bytes

    def binary(self, discontinuity: bool) -> bytes:
        flags = int(self.key) | (2 if discontinuity else 0)
        return (
            VIDEO_HEADER.pack(
                b"NWV1",
                _CODE[self.codec],
                flags,
                VIDEO_HEADER.size,
                self.generation,
                self.sequence,
                self.pts,
                self.width,
                self.height,
                self.lag_us,
            )
            + self.payload
        )


class Subscription:
    """A bounded FIFO of contiguous access units with ordered browser credits."""

    def __init__(self, hub: VideoHub, notify: Callable[[], None]):
        self._hub = hub
        self._notify = notify
        self._pending: deque[Frame] = deque()
        self._sent: deque[tuple[int, int]] = deque()
        self._needs_key = True
        self._discontinuity = True
        self.dropped = 0
        self.closed = False

    def _invalidate(self):
        self.dropped += len(self._pending)
        self._pending.clear()
        self._needs_key = self._discontinuity = True

    def _offer(self, frame: Frame):
        if self._needs_key and not frame.key:
            self.dropped += 1
            return
        self._needs_key = False
        self._pending.append(frame)
        if len(self._pending) > _PENDING:
            # The oldest picture must go. Keep the newest independently
            # decodable suffix if one fits, never forward an orphaned delta.
            skip = max((i for i, item in enumerate(self._pending) if item.key), default=0)
            if not skip:
                self._invalidate()
                if len(self._sent) < _IN_FLIGHT:
                    self._hub._request_locked()
                return
            self._discontinuity = True
            for _ in range(skip):
                self._pending.popleft()
            self.dropped += skip
            return
        if len(self._pending) == 1 and len(self._sent) < _IN_FLIGHT:
            self._notify()

    def key_pending(self) -> bool:
        """Scheduling hint only. Leave the queue replaceable until take()."""
        with self._hub._lock:
            return bool(self._pending) and self._pending[0].key and len(self._sent) < _IN_FLIGHT

    def take(self) -> tuple[Frame, bool] | None:
        with self._hub._lock:
            if self.closed or not self._pending or len(self._sent) >= _IN_FLIGHT:
                return None
            frame, reset = self._pending.popleft(), self._discontinuity
            self._discontinuity = False
            self._sent.append((frame.generation, frame.sequence))
            return frame, reset

    def ack(self, generation: int, sequence: int) -> bool:
        with self._hub._lock:
            if (
                self.closed
                or type(generation) is not int
                or type(sequence) is not int
                or not self._sent
                or self._sent[0] != (generation, sequence)
            ):
                return False
            self._sent.popleft()
            if self._hub._playback is not None:
                self._hub._playback.notify()
            if self._pending and len(self._sent) == _IN_FLIGHT - 1:
                self._notify()
            elif self._needs_key:
                self._hub._request_locked()
            return True

    def resync(self):
        with self._hub._lock:
            if self.closed:
                return
            self._invalidate()
            self._hub._seed(self)
            if self._hub._playback is not None:
                self._hub._playback.notify()

    def close(self):
        with self._hub._lock:
            if not self.closed:
                self._hub._clients.discard(self)
                if not any(client._needs_key for client in self._hub._clients):
                    self._hub._cancel_request_locked()
                self.closed = True
                self._pending.clear()
                self._sent.clear()
                self._notify()


class VideoHub:
    """One encoded stream, many independent desktop consumers. No raw frame API for MCP."""

    def __init__(self):
        self._lock = threading.RLock()
        self.stream = secrets.token_urlsafe(12)
        self._clients: set[Subscription] = set()
        self._playback: threading.Condition | None = None
        self._sets: dict[int, bytes] = {}
        self._reset: Callable[[], None] | None = None
        self._resetting = False
        self._reset_pending = False
        self._reset_timer: threading.Timer | None = None
        self._last_reset = -1.0
        self._last_key: Frame | None = None
        self._lag = Lag()
        self._last_at = 0
        self._ready = False
        self.closed = False
        self.width = self.height = self.generation = self.sequence = 0
        self.codec = ""

    def set_reset(self, callback: Callable[[], None]):
        with self._lock:
            self._reset = callback

    def playback_credit(self) -> bool:
        """Cue a file-backed demo until any viewer has returned its credits.

        Returns whether a fresh key picture is required. This is never used by
        live encoders. An unresponsive viewer cannot block another viewer.
        """
        with self._lock:
            if self._playback is None:
                self._playback = threading.Condition(self._lock)
            while not self.closed:
                ready = [c._needs_key for c in self._clients if not c._pending and not c._sent]
                if ready:
                    return all(ready)
                self._playback.wait()
            raise ConnectionError("video_closed")

    def _cancel_request_locked(self):
        self._reset_pending = False
        if self._reset_timer is not None:
            self._reset_timer.cancel()
            self._reset_timer = None

    def _request_locked(self):
        """Coalesce requests even when a static display stops producing packets."""
        if self.closed or not self._reset or self._reset_timer is not None:
            return
        if self._resetting:
            self._reset_pending = True
            return

        def request():
            with self._lock:
                # A cancelled timer can already be waiting for this lock.
                if self._reset_timer is not timer:
                    return
                self._reset_timer = None
                now = time.monotonic()
                if now < self._last_reset + 1.0:
                    self._request_locked()
                    return
                self._last_reset = now
                self._resetting = True
                callback = self._reset
            try:
                callback()
            except Exception:
                # The next independent key frame is still admissible.
                pass
            finally:
                with self._lock:
                    self._resetting = False
                    if self._reset_pending:
                        self._reset_pending = False
                        self._request_locked()

        delay = max(0.0, self._last_reset + 1.0 - time.monotonic())
        timer = self._reset_timer = threading.Timer(delay, request)
        timer.name = "video-keyframe"
        timer.daemon = True
        timer.start()

    def _invalidate(self):
        self._last_key = None
        self._ready = False
        for client in self._clients:
            client._invalidate()

    def configure(self, codec: str, width: int, height: int):
        if codec not in _CODE or not all(
            type(n) is int and 1 <= n <= 16384 for n in (width, height)
        ):
            raise ValueError("invalid_video_format")
        with self._lock:
            if self.closed:
                raise ConnectionError("video_closed")
            self._invalidate()
            self.codec, self.width, self.height = codec, width, height
            self.generation += 1
            self._sets.clear()
            self._lag = Lag()
            self._last_at = 0

    def publish(self, data: bytes, pts: int, *, config: bool, key: bool) -> bool:
        if (
            type(data) is not bytes
            or not 0 < len(data) <= MAX_FRAME
            or type(pts) is not int
            or not 0 <= pts < 2**61
        ):
            raise ValueError("invalid_video_packet")
        received = time.monotonic_ns() // 1000
        with self._lock:
            if not self.codec or self.closed:
                raise ConnectionError("video_unavailable")
            required = _PARAMS[self.codec]
            updates = {}
            random_access = False
            # Inspect the NAL headers, not the encoder's sometimes inaccurate sync flag.
            for i, (kind, start, end) in enumerate(_units(data, self.codec)):
                if i >= 4096:
                    raise ValueError("too_many_units")
                if kind in required:
                    if end - start > 65536:
                        raise ValueError("oversize_parameter_set")
                    updates[kind] = _START + data[start:end]
                elif kind in _RANDOM_ACCESS[self.codec]:
                    random_access = True
            if any(self._sets.get(k) != v for k, v in updates.items()):
                if self._ready:
                    self._invalidate()
                    self.generation += 1
                self._sets.update(updates)
            if config and not random_access:
                return False
            if self._lag.last and pts < self._lag.last[0]:
                self._invalidate()
                self._lag = Lag()
                self.generation += 1
            if not self._ready and not random_access:
                if self._clients:
                    self._request_locked()
                return False
            if random_access:
                if not all(k in self._sets for k in required):
                    self._request_locked()
                    return False
                if not all(k in updates for k in required):
                    data = b"".join(self._sets[k] for k in required) + data
                self._ready = True
            self.sequence = (self.sequence + 1) & 0xFFFFFFFF
            self._last_at = received
            frame = Frame(
                self.codec,
                self.generation,
                self.sequence,
                pts,
                self.width,
                self.height,
                self._lag.update(pts, received),
                random_access,
                data,
            )
            # A key followed by even one unbuffered delta cannot seed a client.
            self._last_key = frame if random_access else None
            if random_access:
                self._cancel_request_locked()
            for client in self._clients:
                client._offer(frame)
            return True

    def _seed(self, client: Subscription):
        if self._last_key and self._last_key.sequence == self.sequence:
            client._offer(self._last_key)
        elif self._ready:
            # A stale IDR without its intervening deltas cannot initialize a new listener.
            self._request_locked()

    def subscribe(self, notify: Callable[[], None] = lambda: None) -> Subscription:
        with self._lock:
            if self.closed or len(self._clients) >= 8:
                raise ConnectionError("video_unavailable")
            client = Subscription(self, notify)
            self._clients.add(client)
            self._seed(client)
            if self._playback is not None:
                self._playback.notify()
            return client

    def stats(self) -> dict:
        with self._lock:
            return {
                "stream": self.stream,
                "codec": self.codec,
                "width": self.width,
                "height": self.height,
                "generation": self.generation,
                "frame": self.sequence,
                "age_ms": (time.monotonic_ns() // 1000 - self._last_at) // 1000
                if self._last_at
                else None,
                "lag_ms": self._lag.us / 1000,
                "subscribers": len(self._clients),
                "dropped": sum(c.dropped for c in self._clients),
            }

    def close(self):
        with self._lock:
            self.closed = True
            self._cancel_request_locked()
            self._last_key = self._reset = None
            self._sets.clear()
            for client in list(self._clients):
                client.close()
            if self._playback is not None:
                self._playback.notify_all()
