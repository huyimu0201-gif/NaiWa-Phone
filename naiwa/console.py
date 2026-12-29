# SPDX-License-Identifier: Apache-2.0
"""Operator-only decisions on an attached terminal. Never read decisions from an MCP pipe."""

from __future__ import annotations

import json
import secrets
import sys
import threading
from collections.abc import Callable

from .desktop import Desktop


class Console:
    def __init__(self):
        self._lock = threading.Lock()
        self._reviews = {}

    @staticmethod
    def _print(line):
        print(line, file=sys.stderr, flush=True)

    def notify(self, event):
        if not event:
            return
        challenge = secrets.token_hex(4)
        with self._lock:
            self._reviews[event["device"]] = (challenge, event["id"])
        # Keep ordinary Unicode legible, but never interpret terminal control
        # or bidi formatting characters supplied by an app.
        public = {k: v for k, v in event.items() if k not in {"id", "binding", "expires_in"}}
        label = "".join(
            ch if ch.isprintable() else ascii(ch)[1:-1]
            for ch in json.dumps(public, ensure_ascii=False)
        )
        self._print(
            f"Local decision · {label}\n"
            f"Once only: approve {challenge}   or   deny {challenge}   (30 s)"
        )

    def read(self, desktop: Desktop, stop: Callable[[], None]):
        self._print(
            "NaiWa operator console · status | approve/deny <code> | "
            "takeover <device> | resume <device> <takeover_seq> | quit"
        )
        while True:
            try:
                parts = input().split()
            except (EOFError, KeyboardInterrupt):
                stop()
                return
            try:
                match parts:
                    case ["quit"]:
                        stop()
                        return
                    case ["status"]:
                        state = desktop.status()
                        state["pending"] = len(state["pending"])
                        state["panes"] = len(state["panes"])
                        self._print(json.dumps(state))
                    case ["takeover", alias]:
                        self._print(desktop.command({"op": "takeover", "device": alias}))
                    case ["resume", alias, seq]:
                        self._print(
                            desktop.command(
                                {"op": "resume", "device": alias, "takeover_seq": int(seq)}
                            )
                        )
                    case [("approve" | "deny") as op, code]:
                        with self._lock:
                            matches = [
                                (device, ticket)
                                for device, (challenge, ticket) in self._reviews.items()
                                if code == challenge
                            ]
                            if len(matches) != 1:
                                raise ValueError
                            device, ticket = matches[0]
                            del self._reviews[device]
                        self._print(
                            desktop.command(
                                {
                                    "op": "decide",
                                    "device": device,
                                    "id": ticket,
                                    "allow": op == "approve",
                                }
                            )
                        )
                    case _:
                        self._print("Unknown command")
            except Exception:
                self._print("Expired or invalid local request")
