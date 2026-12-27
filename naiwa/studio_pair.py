# SPDX-License-Identifier: Apache-2.0
"""One foreground Android wireless pairing attempt, never an MCP capability."""

from __future__ import annotations

import math
import re
import secrets
import threading
import time
from dataclasses import dataclass, field

from .contract import Fault
from .demo import DemoProvider
from .engine import PUBLIC_ERRORS, AndroidProvider, qr_matrix
from .engine.pairing import address
from .pool import Pool

_TIMEOUT = {"pair_qr": 90, "pair_code": 20, "pair_connect": 12}
_HEARTBEAT = 12


def _matrix(text: str) -> list[str]:
    return ["".join("1" if cell else "0" for cell in row) for row in qr_matrix(text)]


def _validate(data: dict):
    if data["op"] == "pair_qr":
        return
    try:
        target = address(data["address"])
        if data["op"] == "pair_code":
            if not re.fullmatch(r"[0-9]{6}", data["code"]):
                raise Fault("six_digit_pairing_code_required")
            if "connect" in data:
                other = address(data["connect"])
                if target == other or target.rsplit(":", 1)[0] != other.rsplit(":", 1)[0]:
                    raise Fault("separate_connect_port_on_same_phone_required")
    except ValueError as exc:
        raise Fault(str(exc) if str(exc) in PUBLIC_ERRORS else "invalid_wireless_address") from None


class _Lifetime(threading.Event):
    """Check the UI heartbeat again at each ADB boundary, even during a slow sweep."""

    def __init__(self, timeout: int):
        super().__init__()
        self.last_seen = time.monotonic()
        self.deadline = self.last_seen + timeout

    def is_set(self):
        now = time.monotonic()
        return super().is_set() or now >= self.deadline or now - self.last_seen >= _HEARTBEAT


@dataclass(slots=True, repr=False)
class _Attempt:
    cancel: _Lifetime
    demo: bool
    id: str = field(default_factory=lambda: secrets.token_urlsafe(18))
    phase: str = "waiting"
    error: str = ""
    device: str = ""

    def stop(self, phase: str):
        if self.phase == "waiting":
            self.cancel.set()
            self.phase = phase

    def expire(self):
        if self.cancel.is_set():
            self.stop("expired")

    def public(self):
        remaining = self.cancel.deadline - time.monotonic() if self.phase == "waiting" else 0
        result = dict(
            id=self.id,
            phase=self.phase,
            demo=self.demo,
            expires_in=max(0, math.ceil(remaining)),
        )
        if self.device:
            result["device"] = self.device
        if self.error:
            result["error"] = self.error
        return result


class Pairing:
    """Only one in-flight exchange. No address, GUID, code or QR bytes in the status cache."""

    def __init__(self, pool: Pool):
        self._demo = len(pool.providers) == 1 and isinstance(pool.providers[0], DemoProvider)
        providers = [p for p in pool.providers if isinstance(p, AndroidProvider)]
        self._provider = providers[0] if len(providers) == 1 else None
        self._lock = threading.Lock()
        self._attempt: _Attempt | None = None
        self._worker: threading.Thread | None = None
        self._closed = False

    def sweep(self):
        with self._lock:
            if self._attempt:
                self._attempt.expire()

    def close(self):
        with self._lock:
            self._closed = True
            if self._attempt:
                self._attempt.stop("cancelled")

    def status(self, key: str, *, cancel=False):
        with self._lock:
            job = self._attempt
            if not job or not key.isascii() or not secrets.compare_digest(job.id, key):
                raise Fault("unknown_pairing")
            job.expire()
            if cancel:
                job.stop("cancelled")
            job.cancel.last_seen = time.monotonic()
            return job.public()

    def start(self, data: dict, connected):
        _validate(data)
        provider = self._provider
        if not self._demo and not provider:
            raise Fault("wireless_pairing_unavailable")
        op = data["op"]
        job = _Attempt(_Lifetime(_TIMEOUT[op]), self._demo)
        # The matrix lives only until the first reply. Neither polling nor
        # application restarts may recover or replay an old invitation.
        matrix = []
        ready = threading.Event()

        def show(payload):
            matrix.extend(_matrix(payload))
            ready.set()

        def run():
            try:
                if job.cancel.is_set() or not connected():
                    with self._lock:
                        job.stop("cancelled")
                    return
                # Let the engine report "paired, enter the connect port" before
                # the outer lifetime ends, even when discovery runs to timeout.
                timeout = _TIMEOUT[op] - 0.5
                if op == "pair_qr":
                    result = provider.pair_qr(show, timeout=timeout, cancel=job.cancel)
                elif op == "pair_code":
                    result = provider.pair_code(
                        data["address"],
                        data["code"],
                        connect=data.get("connect"),
                        timeout=timeout,
                        cancel=job.cancel,
                    )
                else:
                    result = provider.connect_wifi(
                        data["address"], timeout=timeout, cancel=job.cancel
                    )
                with self._lock:
                    job.expire()
                    if job.phase == "waiting":
                        job.phase = "connected" if result.get("connected") is True else "paired"
                        job.device = result.get("device", "")
            except Exception as exc:
                with self._lock:
                    job.expire()
                    if job.phase == "waiting":
                        code = str(exc)
                        if code in ("qr_pairing_expired", "pairing_expired"):
                            job.stop("expired")
                        else:
                            job.phase = "error"
                            job.error = code if code in PUBLIC_ERRORS else "pairing_failed"
            finally:
                ready.set()

        with self._lock:
            if self._closed or not connected():
                raise Fault("client_disconnected")
            if self._attempt:
                self._attempt.expire()
                if self._attempt.phase == "waiting" or (self._worker and self._worker.is_alive()):
                    raise Fault("pairing_busy")
            self._attempt = job
            if self._demo:
                if op == "pair_qr":
                    # Never give a physical phone a working ADB QR in demo mode.
                    show("NAIWA-OFFLINE-DEMO-" + secrets.token_hex(8))
                else:
                    job.phase = "connected"
                    job.device = "demo-1"
            else:
                self._worker = threading.Thread(target=run, daemon=True, name="naiwa-pair")
                self._worker.start()
        if op == "pair_qr" and not ready.wait(2):
            self.status(job.id, cancel=True)
            raise Fault("pairing_unavailable")
        with self._lock:
            if not connected():
                job.stop("cancelled")
                raise Fault("client_disconnected")
            answer = job.public()
            if matrix and job.phase == "waiting":
                answer["matrix"] = matrix.copy()
            matrix.clear()
            return answer
