# SPDX-License-Identifier: Apache-2.0
"""Local approval preference. It selects reviews, never disables projection or hard denials."""

from __future__ import annotations

import os
import secrets
import threading
from pathlib import Path

from ..platforms import _private
from .text import SafetyError

MODES = ("payments-only", "strict")


class ApprovalMode:
    """A daemon owns one preference. A change never authorizes a pending request."""

    def __init__(self, mode: str | None = None, path: Path | None = None):
        self._path = path
        self._lock = threading.Lock()
        if mode is None:
            mode = self._load() if path else MODES[0]
        if mode not in MODES:
            raise SafetyError("invalid_approval_mode")
        self.mode = mode

    def _load(self) -> str:
        # A missing setting is a new profile. A damaged one must not silently
        # reduce protection for a person who previously selected strict mode.
        try:
            _private(self._path.parent, directory=True)
            _private(self._path)
            with self._path.open("rb") as source:
                # The writer emits only the exact mode. Read one byte past
                # the longest valid value to catch truncated or padded files.
                value = source.read(max(map(len, MODES)) + 1).decode("ascii")
            return value if value in MODES else "strict"
        except FileNotFoundError:
            return MODES[0]
        except (OSError, UnicodeError):
            return "strict"

    def select(self, mode: str) -> str:
        if mode not in MODES:
            raise SafetyError("invalid_approval_mode")
        with self._lock:
            if self._path:
                try:
                    self._save(mode)
                except OSError:
                    raise SafetyError("approval_mode_not_saved") from None
            self.mode = mode
        return mode

    def _save(self, mode: str):
        path = self._path
        _private(path.parent, directory=True)
        try:
            _private(path)
        except FileNotFoundError:
            pass
        temp = path.with_name("mode-" + secrets.token_hex(8) + ".tmp")
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(mode.encode("ascii"))
                out.flush()
                os.fsync(out.fileno())
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)

    def required(self, risk: str | None, source: str) -> bool:
        # The stored default predates single-action reviews. Never auto-allow
        # elevated requests or a guarded screen, even in that legacy mode.
        return bool(risk) and (
            self.mode == "strict"
            or source == "visual"
            or risk
            in {
                "payment",
                "permission",
                "verification",
                "guarded",
                "widget",
                "send",
                "delete",
                "submit",
                "overwrite",
            }
        )
