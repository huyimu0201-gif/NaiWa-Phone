# SPDX-License-Identifier: Apache-2.0
"""A lease holds only redacted evidence, never a screenshot or an input string."""

from __future__ import annotations

import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from .contract import Fault
from .pool import Surface
from .safety import Policy, Scene
from .safety.payment import password_screen


@dataclass(frozen=True, slots=True)
class View:
    scene: Scene = field(repr=False)
    stamp: tuple
    revision: int
    frame: int


@dataclass(slots=True)
class Lease:
    surface: Surface
    policy: Policy
    epoch: int
    session: str = field(default_factory=lambda: secrets.token_urlsafe(18), repr=False)
    latest: View | None = field(default=None, repr=False)
    refs: dict[str, int] = field(default_factory=dict, repr=False)

    strict: Callable[[], bool] = field(default=lambda: True, repr=False)
    active: Callable[[], bool] = field(default=lambda: True, repr=False)
    failures: int = 0

    def validate(self, session: str = ""):
        if not self.active():
            raise Fault("client_disconnected")
        if session and (not session.isascii() or not secrets.compare_digest(session, self.session)):
            raise Fault("stale_session")
        self.surface.device.gate.check(self.epoch)
        self.surface.require()

    def inspect(self) -> View:
        """Caller holds device.io so no other request can consume the device focus proof."""
        self.validate()
        surface = self.surface
        stamp = surface.stamp()
        ep = surface.require()
        snap = ep.snapshot()
        self.validate()
        dimensions = {"display": ep.display, "width": ep.width, "height": ep.height}
        strict = self.strict()
        frame_reader = getattr(ep, "visual_frame", None)
        if (
            frame_reader
            and snap.get("visual_verified")
            and not password_screen(snap)
            and self.policy.can_visual(snap, **dimensions)
        ):
            try:
                frame = frame_reader(snap)
                try:
                    self.validate()
                    scene = self.policy.agent_scene(
                        {**snap, "frame": frame}, strict=strict, **dimensions
                    )
                finally:
                    del frame
                self.validate()
                # A slow model cannot authorize a screen that has since changed.
                again = ep.snapshot()
                fields = (
                    "revision",
                    "window",
                    "package",
                    "display",
                    "width",
                    "height",
                    "window_titles",
                    "visual_markers",
                )
                if (
                    password_screen(again)
                    or not self.policy.can_visual(again, **dimensions)
                    or any(snap.get(k) != again.get(k) for k in fields)
                ):
                    raise Fault("observe_again")
            except (OSError, ValueError):
                scene = self.policy.agent_scene(snap, strict=strict, **dimensions)
        else:
            scene = self.policy.agent_scene(snap, strict=strict, **dimensions)
        self.validate()
        if strict != self.strict():
            raise Fault("observe_again")
        if stamp != surface.stamp():
            raise Fault("display_changed")
        return View(scene, stamp, snap.get("revision", 0), surface.video.sequence)

    def evidence(self, view: View):
        if (
            self.latest is None
            or view.stamp != self.latest.stamp
            or view.scene.fingerprint != self.latest.scene.fingerprint
            or view.scene.protected
            or self.latest.scene.protected
        ):
            raise Fault("observe_again")

    def reference(self, index: int) -> str:
        token = secrets.token_urlsafe(8)
        self.refs[token] = index
        return token

    def target(self, arguments: dict, view: View):
        index = self.refs.get(arguments["ref"])
        if index is None or index >= len(view.scene.nodes):
            raise Fault("stale_reference")
        node = view.scene.nodes[index]
        left, top, right, bottom = node["box"]
        return dict(
            arguments,
            node=node,
            width=view.scene.width,
            height=view.scene.height,
            x=(left + right - 1) // 2,
            y=(top + bottom - 1) // 2,
            ms=35,
        )

    def expose(self, view: View, mode: str, *, query="", refreshing=False) -> dict:
        self.validate()
        if view.stamp != self.surface.stamp():
            raise Fault("observe_again")
        self.refs.clear()
        scene = view.scene
        surface = self.surface
        self.latest = None if scene.protected or refreshing else view
        result = {
            "session": self.session,
            "width": scene.width,
            "height": scene.height,
            "display": scene.display,
            "virtual": surface.target.virtual,
            "source": scene.source,
            "protected": scene.protected,
            "refreshing": refreshing,
        }
        if scene.reason != "ok":
            result["reason_code"] = scene.reason
        if mode == "compact":
            controls = []
            if self.latest:
                rows = scene.controls(limit=37)
                for row in rows[:36]:
                    controls.append({"ref": self.reference(row.pop("index")), **row})
                if len(rows) > 36:
                    result["truncated"] = True
            return {**result, "controls": controls}
        meta = surface.video.stats()
        result.update(
            device=surface.target.device,
            route=surface.target.route,
            profile=surface.target.profile,
            codec=surface.target.codec,
            encrypted=surface.target.route in {"secure", "wifi"},
            frame=view.frame,
            age_ms=meta["age_ms"],
            lag_ms=meta["lag_ms"],
        )
        if mode == "elements":
            items = []
            needle = query.casefold()
            for i, node in enumerate(scene.nodes if self.latest else ()):
                if needle and needle not in (node["text"] + " " + node["id"]).casefold():
                    continue
                if len(items) >= 100:
                    result["truncated"] = True
                    break
                export = {
                    k: node[k]
                    for k in (
                        "text",
                        "id",
                        "box",
                        "clickable",
                        "editable",
                        "focused",
                        "scrollable",
                        "selected",
                        "enabled",
                    )
                }
                export["box"] = list(export["box"])
                items.append({"ref": self.reference(i), **export})
            result["items"] = items
        if mode == "image":
            result["projection"] = (
                "blocked" if scene.protected else ("refreshing" if refreshing else "controls")
            )
            # Rendering can finish after mouse takeover. Never store the
            # resulting bytes as lease state, even when publication is vetoed.
            jpeg = scene.jpeg()
            self.validate()
            if view.stamp != surface.stamp():
                raise Fault("observe_again")
            result["jpeg"] = jpeg
            result["buttons"] = []
            if self.latest:
                buttons = [
                    {"ref": self.reference(i), "text": n["text"] or n["id"]}
                    for i, n in enumerate(scene.nodes[:100])
                    if n["enabled"] and n["clickable"] and not n["editable"]
                ]
                result["buttons"] = buttons[:32]
        return result

    def packages(self, query: str):
        if not re.fullmatch(r"[\w .-]{1,80}", query) or not query.strip():
            raise Fault("invalid_query")
        self.validate()
        values = self.surface.require().packages(query)
        self.validate()
        return [p for p in values if not self.policy.excluded(p) and "." in p][:50]

    def wait(self, since: int, deadline: float, live) -> bool:
        """Wait for an accessibility event, with bounded cancellation and a hard deadline."""
        while (remaining := deadline - time.monotonic()) > 0:
            self.validate()
            if not live():
                raise Fault("client_disconnected")
            if self.surface.require().wait_change(since, min(remaining, 0.15)):
                return True
        return False

    def feedback(
        self, before: View, action: str, args: dict, dispatch: dict, mode: str, wait_ms: int, live
    ) -> dict:
        start = time.monotonic()
        deadline = start + wait_ms / 1000
        before_actions = None
        while True:
            with self.surface.device.io:
                if not live():
                    raise Fault("client_disconnected")
                view = self.inspect()
                scene = view.scene
                actions_changed = None
                if action == "launch":
                    ready = scene.package == args["package"] and scene.source == "access"
                elif action == "text":
                    ready = scene.matches_edit(
                        before.scene,
                        args["text"],
                        args["mode"],
                        resized_search=dispatch.get("resized_search")
                        if dispatch.get("verified") is True
                        and (
                            dispatch.get("input_route") == "accessibility"
                            or (
                                self.surface.target.route == "secure"
                                and dispatch.get("input_route") == "ime"
                            )
                        )
                        else None,
                    )
                    # A device acknowledgement can precede an intervening focus change.
                    # Require an exact read-back of the same editor for confirmation.
                else:
                    if before_actions is None:
                        before_actions = before.scene.action_fingerprint
                    actions_changed = scene.action_fingerprint != before_actions
                    ready = actions_changed
                ready = ready and not scene.protected and scene.source != "empty"
                expired = time.monotonic() >= deadline
                if ready or expired or (scene.protected and scene.reason != "tree_incomplete"):
                    result = self.expose(view, mode, refreshing=not ready and not scene.protected)
                    result.update(
                        ready=ready,
                        dispatched=True,
                        replay_safe=False,
                        new_frame=view.frame != before.frame,
                        control_ready_ms=round((time.monotonic() - start) * 1000, 2)
                        if ready
                        else None,
                    )
                    if actions_changed is None and not scene.protected:
                        actions_changed = (
                            scene.action_fingerprint != before.scene.action_fingerprint
                        )
                    title = scene.title
                    result["pageChanged"] = not scene.protected and (
                        actions_changed or title != before.scene.title
                    )
                    result["newTitle"] = title if result["pageChanged"] else None
                    if action == "text":
                        result["verified"] = ready
                        result["write_status"] = "verified" if ready else "unknown"
                    if action == "launch":
                        result["launch_confirmed"] = ready
                    route = dispatch.get("input_route")
                    if route in {
                        "accessibility",
                        "uhid",
                        "sdk",
                        "scrcpy",
                        "ime",
                        "fixture",
                        "companion",
                        "touch",
                        "keyboard",
                    }:
                        result["input_route"] = route
                    return result
            # The first probe is immediate. Wait only when there is no application evidence yet.
            self.wait(view.revision, deadline, live)
