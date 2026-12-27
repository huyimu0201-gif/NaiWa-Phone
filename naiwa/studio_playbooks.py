# SPDX-License-Identifier: Apache-2.0
"""Operator-only, single-step execution on the exact pane approved at start."""

from __future__ import annotations

import secrets
import threading
from copy import deepcopy

from .contract import Fault
from .demo import DemoProvider
from .gateway import Client, Gateway, _error
from .lease import Lease
from .playbooks import Library, bind
from .pool import Surface
from .studio import applications


class _Player(Client):
    """A normal audited client, restricted to an existing Studio mirror and strict reviews."""

    def __init__(self, gateway, surface, attached):
        super().__init__(gateway)
        self.local_playbook = True
        self.surface = surface
        self.attached = attached
        self.epoch = surface.device.desktop_epoch
        self.connected = lambda: True

    def live(self):
        state = self.surface.device
        return (
            super().live()
            and self.connected()
            and self.attached(self.surface)
            and self.epoch == state.desktop_epoch
            and not state.gate.taken_over
            and not state.agents.difference({(self.owner, self.surface.target.virtual)})
        )

    def _connect(self, fields=None):
        # Never discover or acquire another display. Bind and check the current
        # operator gesture under the device lock, including after a takeover.
        surface, state = self.surface, self.surface.device
        with state.io:
            if not self.live() or state.surfaces.get(surface.target.virtual) is not surface:
                raise Fault("stale_epoch")
            if not self._lease:
                self.gateway.pool.join(self.owner, surface)
            if not self._lease or self._lease.epoch != state.gate.epoch:
                self._lease = Lease(
                    surface,
                    self.gateway.policy,
                    state.gate.epoch,
                    strict=lambda: True,
                    active=self.live,
                )
            self._lease.validate()
            self.audit.bind(surface.target.device, "agent", surface.target.brand)
            return self._lease

    def read(self):
        self.call("phone_step")
        if not self._lease.latest:
            raise Fault("screen_protected")
        return self._lease.latest.scene

    def forget(self):
        if self._lease:
            self._lease.latest = None
            self._lease.refs.clear()


def _node(scene, step):
    focus = step["action"] in ("focus", "text")
    matches = [
        (i, node)
        for i, node in enumerate(scene.nodes)
        if node["enabled"]
        and (node["editable"] if focus else node["clickable"] and not node["editable"])
        and ("selector" not in step or step["selector"] == node["id"])
    ]
    if len(matches) != 1:
        raise Fault("control_not_unique")
    return matches[0]


class _Run:
    def __init__(self, player, key, book, apps, values):
        self.player = player
        self.id = secrets.token_hex(16)
        self.key = key
        self.apps = apps
        self.book = book
        self.steps = book["steps"]
        # A cancelled execution is not a new task. A completed execution
        # keeps the original checkpoints and never saves bound values.
        player.audit.trace.invalid = True
        self.values = values.copy()
        self.index = self.revision = 0
        self.state = self.next_state()
        self.error = ""
        self.cancelled = threading.Event()
        self.sent = False
        self.before = self.editor = None

    def next_state(self):
        if self.index == len(self.steps):
            return "done"
        return "confirm" if self.steps[self.index]["action"] == "confirm" else "ready"

    def snapshot(self):
        t = self.player.surface.target
        row = dict(
            id=self.id,
            book=self.key,
            device=t.device,
            virtual=t.virtual,
            index=self.index,
            revision=self.revision,
            state=self.state,
            apps=list(self.apps.values()),
        )
        if self.error:
            row["error"] = self.error
        return row

    def step(self, data, connected, frame):
        player = self.player
        surface = player.surface
        step = self.steps[self.index]
        op = step["action"]
        app = self.apps[step["app"]]
        value = str(self.values[step["parameter"]]) if op == "text" else None
        with surface.device.io:
            frame(data, surface)
            player.epoch = data["epoch"]
            player.connected = connected
            if surface.device.gate.taken_over:
                raise Fault("human_control")
            if not player.live():
                raise Fault("device_busy")
            scene = player.read()
            frame(data, surface)
            if scene.source != "access" and not (scene.source == "empty" and op == "launch"):
                raise Fault("screen_protected")
            if op != "launch" and scene.package != app:
                raise Fault("app_mismatch")
            if op in ("confirm", "verify"):
                return
            if not self.sent:
                # Bind the ref to a unique freshly projected node, never a stored position.
                if op == "launch":
                    action, target = "launch", app
                else:
                    i, node = _node(scene, step)
                    if op == "text":
                        if not node["focused"] or not scene.matches_text(""):
                            raise Fault(
                                "editor_not_empty" if node["focused"] else "editor_unverified"
                            )
                        if self.editor and self.editor != scene._editor.identity:
                            raise Fault("target_changed")
                        self.editor = scene._editor.identity
                        action, target = "text", value
                    else:
                        if op == "focus" and node["focused"] and scene._editor:
                            self.editor = scene._editor.identity
                            return
                        action, target = "click", player._lease.reference(i)
                self.before = scene.action_fingerprint
        if not self.sent:
            # Client._act reacquires io, compares full scene evidence, applies
            # policy and waits for any local approval without holding io.
            try:
                receipt = player.call(
                    "phone_step",
                    dict(
                        session=player._lease.session,
                        action=action,
                        target=target,
                        wait_ms=2000,
                    ),
                )
                if op == "text" and receipt.get("verified") is True:
                    # Lease.feedback has already proved the exact edit, including
                    # any phone-verified search field resizing. Pin that identity.
                    verified = player._lease.latest
                    if verified and verified.scene._editor:
                        self.editor = verified.scene._editor.identity
            finally:
                self.sent = player._sent
        # Once a write may have occurred every further attempt is read-only.
        current = player.read()
        if current.package != app or current.source != "access":
            raise Fault("app_mismatch")
        if op == "focus":
            if not _node(current, step)[1]["focused"] or not current._editor:
                raise Fault("checkpoint_unverified")
            self.editor = current._editor.identity
        elif op == "click":
            if self.before == current.action_fingerprint:
                raise Fault("checkpoint_unverified")
        elif op == "text":
            if not current.matches_text(value) or current._editor.identity != self.editor:
                raise Fault("checkpoint_unverified")


class Playbooks:
    """At most one active run per daemon. A revision admits one request and no queued retries."""

    def __init__(self, gateway: Gateway, attached):
        self.gateway = gateway
        self.attached = attached
        self._guard = threading.Lock()
        self._library = None
        self._run = None
        self._closed = False

    def _start(self, data, connected, frame):
        if not data["confirm"]:
            raise Fault("confirmation_required")
        if self._run and self._run.state != "done":
            raise Fault("playbook_busy")
        book = self._library.get(data["id"])
        screen = book["permissions"]["screen"]
        if screen != "current" and data["virtual"] != (screen == "virtual"):
            raise Fault("screen_mismatch")
        tools = {"phone_step", "phone_connect"}
        for step in book["steps"]:
            action = step["action"]
            if action not in ("confirm", "verify"):
                tools.add("phone_click" if action == "focus" else "phone_" + action)
        if tools & self.gateway.disabled_tools:
            raise Fault("tool_disabled")
        state = self.gateway.pool.device(data["device"])
        with state.io:
            surface: Surface | None = state.surfaces.get(data["virtual"])
            if not surface or surface.target.device != data["device"] or not self.attached(surface):
                raise Fault("display_unavailable")
            frame(data, surface)
            if state.gate.taken_over:
                raise Fault("human_control")
            if state.agents or state.contact or state.installing:
                raise Fault("device_busy")
            selected = bind(
                book,
                data["values"],
                data["mappings"],
                demo=type(surface.target.provider) is DemoProvider,
            )
            if any(self.gateway.policy.is_blocked(app) for app in selected.values()):
                raise Fault("blocked_app")
            available = applications("", surface.require())["packages"]
            if not set(selected.values()) <= set(available):
                raise Fault("app_mismatch")
            frame(data, surface)
            if not connected() or not self.attached(surface):
                raise Fault("client_disconnected")
            self._run = _Run(
                _Player(self.gateway, surface, self.attached),
                data["id"],
                book,
                selected,
                data["values"],
            )
            return self._run.snapshot()

    def _work(self, run, data, connected, frame):
        failure = ""
        try:
            run.step(data, connected, frame)
        except Exception as exc:
            failure = _error(exc).code
        finally:
            run.player.forget()
        with self._guard:
            if run.cancelled.is_set():
                return
            if failure:
                run.error = failure
                run.state = "uncertain" if run.sent else "paused"
                if run.steps[run.index]["action"] == "confirm":
                    run.state = "confirm"
            else:
                if run.steps[run.index]["action"] != "focus":
                    run.editor = None
                run.index += 1
                run.sent = False
                run.before = None
                run.state = run.next_state()
                if run.state == "done":
                    run.player.audit.trace.original = run.book
                    run.player.audit.trace.invalid = False
                    run.values.clear()
                    run.player.disconnect()
            run.revision += 1

    def _advance(self, run, data, connected, frame):
        if run.state in ("working", "done") or data["revision"] != run.revision:
            raise Fault("stale_playbook")
        if data["confirm"] != (run.state == "confirm"):
            raise Fault("confirmation_required")
        t = run.player.surface.target
        if (data["device"], data["virtual"]) != (t.device, t.virtual):
            raise Fault("screen_mismatch")
        frame(data, run.player.surface)
        run.state, run.error = "working", ""
        run.revision += 1
        thread = threading.Thread(
            target=self._work, args=(run, data, connected, frame), daemon=True
        )
        thread.start()
        return run.snapshot()

    def handle(self, data, connected, frame):
        op = data["op"]
        with self._guard:
            if self._closed or not connected():
                raise Fault("client_disconnected")
            try:
                if self._library is None:
                    directory = self.gateway.audit_dir
                    self._library = Library(directory.parent / "playbooks" if directory else None)
                library = self._library
                if op == "playbook_import":
                    return library.save(data["content"])
                if op == "playbook_save":
                    return library.record(self.gateway.reusable(data["task"]))
                if op == "playbook_export":
                    return library.export(data["id"])
            except OSError:
                raise Fault("playbook_storage") from None
            run = self._run
            if op == "playbook_list":
                result = {"books": deepcopy(list(library.books.values()))}
                if run:
                    result["run"] = run.snapshot()
                return result
            if op == "playbook_start":
                try:
                    return self._start(data, connected, frame)
                except Exception as exc:
                    raise _error(exc) from None
            if not run or run.id != data["id"]:
                raise Fault("stale_playbook")
            if op == "playbook_status":
                return run.snapshot()
            if op == "playbook_cancel":
                self._cancel()
                return {"cancelled": True}
            return self._advance(run, data, connected, frame)

    def _cancel(self):
        if self._run:
            self._run.cancelled.set()
            self._run.player.disconnect()
            self._run.values.clear()
            self._run = None

    def detached(self, surface):
        with self._guard:
            if self._run and self._run.player.surface is surface and not self.attached(surface):
                self._cancel()

    def close(self):
        with self._guard:
            self._closed = True
            self._cancel()
