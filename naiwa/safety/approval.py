# SPDX-License-Identifier: Apache-2.0
"""One local review per action. This object belongs to a device, never a client."""

from __future__ import annotations

import hashlib
import math
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from .text import SafetyError

Publish = Callable[[dict], None]
Connected = Callable[[], bool]


@dataclass(slots=True, repr=False)
class _Review:
    reason: str
    binding: str
    deadline: float
    alive: Connected
    ticket: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    changed: threading.Event = field(default_factory=threading.Event)
    # Only decide() sets this. Revocation can prevent dispatch but cannot
    # manufacture or erase a human refusal.
    answer: bool | None = None
    disconnected: bool = False
    target_changed: bool = False

    def notification(self) -> dict:
        return {
            "id": self.ticket,
            "binding": self.binding,
            "reason": self.reason,
            "expires_in": max(0.0, self.deadline - time.monotonic()),
        }


def _connected(alive: Connected) -> bool:
    try:
        return alive() is True
    except Exception:
        return False


class ApprovalGate:
    """Local-only decision and resume authority. A ticket never crosses the MCP boundary.

    The operator callback receives immutable-by-copy data and should enqueue it
    without waiting for a human. Bind every operation to a fresh opaque nonce.
    """

    def __init__(self, push: Publish | None = None, timeout: float = 30) -> None:
        if (
            type(timeout) not in (int, float)
            or not 0 < timeout <= 300
            or not math.isfinite(timeout)
        ):
            raise ValueError("invalid_approval_timeout")
        self._timeout = timeout
        self._push = push
        self._lock = threading.RLock()
        self._epoch = 0
        self._takeover_seq = 0
        self._taken_over = False
        self._current: _Review | None = None
        self._retired: set[bytes] = set()

    @property
    def epoch(self) -> int:
        with self._lock:
            return self._epoch

    @property
    def takeover_seq(self) -> int:
        with self._lock:
            return self._takeover_seq

    @property
    def taken_over(self) -> bool:
        with self._lock:
            return self._taken_over

    @property
    def pending(self) -> dict | None:
        """Read from the local operator process only."""
        q = self._live_review()
        with self._lock:
            return q.notification() if q and self._open(q) else None

    def _open(self, q: _Review) -> bool:
        """Called under the gate lock, including after an out-of-lock liveness check."""
        return self._current is q and not q.changed.is_set() and time.monotonic() < q.deadline

    def _live_review(self, ticket: str | None = None) -> _Review | None:
        with self._lock:
            q = self._current
            if not q or not self._open(q):
                return None
            if ticket is not None and not secrets.compare_digest(ticket, q.ticket):
                return None
        # Client EOF and transport cancellation can arrive between polls. Never
        # publish or accept a ticket solely because the waiter has not woken yet.
        if _connected(q.alive):
            return q
        with self._lock:
            if self._current is q:
                q.disconnected = True
                q.changed.set()
        return None

    def check(self, epoch: int) -> None:
        with self._lock:
            if self._taken_over:
                raise SafetyError("human_control")
            if type(epoch) is not int or self._epoch != epoch:
                raise SafetyError("stale_epoch")

    def _invalidate(self, human: bool | None) -> None:
        with self._lock:
            self._epoch += 1
            self._retired.clear()
            if human is not None:
                self._taken_over = human
            if self._current is not None:
                self._current.changed.set()

    def takeover(self, epoch: int | None = None) -> None:
        with self._lock:
            if epoch is not None:
                self.check(epoch)
            # Separate from lease epochs (disconnects, resumes) and desktop
            # epochs (last Agent leaving). Even a repeated explicit F8 counts.
            self._takeover_seq += 1
            self._invalidate(True)

    def check_resume(self, takeover_seq: int) -> None:
        with self._lock:
            if type(takeover_seq) is not int or takeover_seq != self._takeover_seq:
                raise SafetyError("stale_takeover")
            if not self._taken_over:
                raise SafetyError("no_active_handoff")

    def resume(self, takeover_seq: int) -> None:
        with self._lock:
            self.check_resume(takeover_seq)
            self._invalidate(False)

    def disconnect(self) -> None:
        # Reconnection cannot restore the authority a human took away.
        self._invalidate(None)

    def decide(self, ticket_id: str, allow: bool) -> bool:
        """Acknowledge at most one local answer. Acceptance is not dispatch."""
        if type(ticket_id) is not str or not ticket_id.isascii() or type(allow) is not bool:
            return False
        q = self._live_review(ticket_id)
        with self._lock:
            if not q or not self._open(q):
                return False
            q.answer = allow
            q.changed.set()
            return True

    def changed_target(self, ticket_id: str) -> None:
        """Retire only the request whose fresh evidence failed the approval check."""
        with self._lock:
            q = self._current
            if q and q.ticket == ticket_id and self._open(q):
                q.target_changed = True
                q.changed.set()

    def approve(self, reason: str, *, epoch: int, binding: str, alive: Connected) -> None:
        """Block only this action. Revalidate its exact target after this returns."""
        if self._push is None:
            raise SafetyError("approval_unavailable")
        if not isinstance(binding, str) or not 1 <= len(binding) <= 512:
            raise SafetyError("invalid_binding")
        if not _connected(alive):
            raise SafetyError("client_disconnected")
        key = hashlib.sha256(binding.encode("utf-8")).digest()
        with self._lock:
            self.check(epoch)
            if self._current is not None:
                raise SafetyError("approval_busy")
            if key in self._retired:
                raise SafetyError("approval_replay")
            self._retired.add(key)
            q = self._current = _Review(reason, binding, time.monotonic() + self._timeout, alive)
        failure = None
        try:
            try:
                self._push(q.notification())
            except Exception:
                raise SafetyError("approval_unavailable") from None
            while True:
                with self._lock:
                    if q.answer is False:
                        break
                if not _connected(alive):
                    raise SafetyError("client_disconnected")
                with self._lock:
                    self.check(epoch)
                    remaining = q.deadline - time.monotonic()
                    if remaining <= 0:
                        raise SafetyError("approval_expired")
                    if q.changed.is_set():
                        if q.disconnected:
                            raise SafetyError("client_disconnected")
                        if q.target_changed:
                            raise SafetyError("target_changed")
                        break
                # A local decision or revocation wakes immediately. When the
                # caller only provides a liveness predicate, sample it as well.
                q.changed.wait(min(remaining, 0.05))
        except SafetyError as exc:
            failure = exc.code
        finally:
            # Prevent an old dismissal clearing a newer prompt. No external
            # callback runs under the device lock, including the dismissal.
            with self._lock:
                q.changed.set()
            try:
                self._push({})
            except Exception:
                failure = "approval_unavailable"
            finally:
                with self._lock:
                    self._current = None
        # A negative answer was accepted while the ticket was live. It remains
        # final even if the waiter woke late or dismissing the prompt failed.
        if q.answer is False:
            raise SafetyError("approval_denied")
        if failure or q.answer is not True:
            raise SafetyError(failure or "approval_unavailable")
        if q.disconnected or not _connected(alive):
            raise SafetyError("client_disconnected")
        self.check(epoch)
        if time.monotonic() >= q.deadline:
            raise SafetyError("approval_expired")
