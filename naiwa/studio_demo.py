# SPDX-License-Identifier: Apache-2.0
"""Opt-in rehearsals against the same gateway as MCP. No reviewer authority."""

from __future__ import annotations

import threading

from .contract import Fault
from .demo import NOTES, READER, DemoEndpoint, DemoProvider
from .gateway import Client, Gateway
from .pool import Target


class Rehearsal:
    """One bounded group per daemon. Never register these actions as MCP tools."""

    def __init__(self, gateway: Gateway):
        self.gateway = gateway
        self._guard = threading.Lock()
        self._group: list[Client] = []
        self._joined: dict[str, dict] = {}
        self._worker: threading.Thread | None = None
        self._closed = False

    def _release(self):
        for client in self._group:
            client.disconnect()
        self._group.clear()
        self._joined.clear()
        if self._worker is not None:
            self._worker.join(timeout=1)
            self._worker = None

    def close(self):
        with self._guard:
            self._closed = True
            self._release()

    @staticmethod
    def _screen(device: str, screens: list[Target], selected: bool | None) -> dict:
        # Only the pure in-memory provider can reach this branch. Join the
        # selected desktop pane at its actual quality, then prefer the main
        # mirror. Devices without a desktop pane retain isolated defaults.
        candidates = [t for t in screens if t.device == device]
        if selected is not None:
            candidates = [t for t in candidates if t.virtual == selected]
            if not candidates:
                raise Fault("display_unavailable")
        if not candidates:
            return {"device": device, "virtual": True}
        t = min(candidates, key=lambda item: item.virtual)
        return dict(device=device, virtual=t.virtual, codec=t.codec, profile=t.profile, fps=t.fps)

    def _start(self, screens: list[Target], device: str, virtual: bool | None):
        rows = self.gateway.pool.providers[0].list_devices()
        for index, name in enumerate(("codex", "claude", "dsh", "agy")[: len(rows)]):
            client = self.gateway.client()
            self._group.append(client)
            client.identify(name)
            alias = f"demo-{index + 1}"
            target = self._screen(alias, screens, virtual if alias == device else None)
            client.call("phone_connect", target)
            self._joined[alias] = target
            client.call("phone_step")
            if index != 1:
                client.call("phone_find_package", {"query": "notes"})
            if not index:
                client.call("phone_elements")

    @staticmethod
    def _request(client: Client, session: str, ref: str):
        # The user explicitly requested a synthetic review. Never change a
        # real device's mode or persist a preference for the rehearsal.
        client.rehearsal_review = True
        try:
            client.call(
                "phone_step",
                {
                    "session": session,
                    "action": "click",
                    "target": ref,
                    "wait_ms": 0,
                },
            )
        except Fault:
            # Denials, expirations and disconnects are terminal and in the journal.
            pass
        finally:
            client.rehearsal_review = False

    def run(
        self,
        scenario: str,
        screens: list[Target] | None = None,
        device: str | None = None,
        virtual: bool | None = None,
    ):
        providers = self.gateway.pool.providers
        if len(providers) != 1 or type(providers[0]) is not DemoProvider:
            raise Fault("demo_only")
        if scenario not in ("team", "review", "handoff", "stop") or (
            (device is None) != (virtual is None)
        ):
            raise Fault("invalid_local_request")
        screens = screens or []
        device = device or "demo-1"
        if device not in {f"demo-{i + 1}" for i in range(min(4, len(providers[0].rows)))}:
            raise Fault("display_unavailable")
        with self._guard:
            if self._closed:
                raise Fault("client_disconnected")
            if scenario == "stop":
                self._release()
                return {"started": True}
            if self._worker and self._worker.is_alive():
                raise Fault("client_busy")
            target = self._screen(device, screens, virtual)
            if scenario == "review" and any(
                t.device == device and t.virtual == target["virtual"] for t in screens
            ):
                # A calculator pane has no camera action. Reject before joining
                # any lanes or redirecting a rehearsal already in progress.
                state = self.gateway.pool.device(device)
                with state.io:
                    surface = state.surfaces.get(target["virtual"])
                    ep = surface.endpoint if surface else None
                    if not isinstance(ep, DemoEndpoint) or ep.demo_view()["package"] not in (
                        NOTES,
                        READER,
                    ):
                        raise Fault("target_changed")
            fresh = not self._group
            if fresh:
                try:
                    self._start(screens, device, virtual)
                except Exception:
                    self._release()
                    raise
            if scenario != "team":
                client = self._group[int(device.split("-")[1]) - 1]
                if self._joined[device] != target:
                    # Never steer a live lease to the other display. An
                    # explicitly selected demo pane starts a new task.
                    if self.gateway.pool.device(device).gate.taken_over:
                        raise Fault("human_control")
                    client.call("phone_close")
                    self._joined[device] = target
                # Acquire a fresh observation, including after a local resume.
                client.call("phone_connect", target)
                page = client.call("phone_step")
                if scenario == "handoff":
                    client.call("phone_handoff", {"session": page["session"]})
                else:
                    candidates = [
                        c["ref"] for c in page["controls"] if c["label"] == "Allow camera"
                    ]
                    if len(candidates) != 1:
                        if fresh:
                            self._release()
                        raise Fault("target_changed")
                    self._worker = threading.Thread(
                        name="naiwa-demo-action",
                        target=self._request,
                        args=(client, page["session"], candidates[0]),
                        daemon=True,
                    )
                    self._worker.start()
            return {"started": True}
