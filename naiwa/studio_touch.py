# SPDX-License-Identifier: Apache-2.0
"""A single short-lived ADB pointer bound to a pane, live stream and manual authority."""

from __future__ import annotations

import hashlib
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from .contract import Fault
from .engine import Endpoint
from .pool import Surface
from .studio import focused_editor

_LIFETIME = 5.0
_AFTER_UP = 1.0


def _editor_at(snapshot, scene, x, y, *, focused=False) -> bytes | None:
    """Identify one ordinary editor in the safe projection, even before it gains focus."""
    if scene.source != "access" or scene.protected:
        return None
    hit = None
    for node in scene.nodes:
        left, top, right, bottom = node["box"]
        if not (left <= x < right and top <= y < bottom):
            continue
        if not node["editable"]:
            if (node["clickable"] or node["long_clickable"]) and not node["scrollable"]:
                return None
            continue
        if hit or not node["enabled"]:
            return None
        hit = node
    if not hit:
        return None
    rows = [
        row
        for row in snapshot["nodes"]
        if row.get("editable") is True
        and row.get("window") == hit["window"]
        and tuple(row["box"]) == hit["logical_box"]
    ]
    if len(rows) != 1:
        return None
    row = rows[0]
    resource = row.get("id") or row.get("resource_id")
    if (
        row.get("password", False) is not False
        or row.get("enabled") is not True
        or (focused and (not hit["focused"] or focused_editor(snapshot, scene) is not row))
    ):
        return None
    # Never retain the snapshot, entered value, selection, hint or request callback.
    identity = (
        scene.package,
        scene.display,
        snapshot["width"],
        snapshot["height"],
        hit["window"],
        hit["logical_box"],
        resource,
        row.get("class"),
        row.get("inputType", row.get("input_type")),
    )
    return hashlib.sha256(repr(identity).encode()).digest()


@dataclass(slots=True, repr=False)
class TouchReceipt:
    key: str
    pane: str
    stream: str
    generation: int
    epoch: int
    occupancy: int
    x: int
    y: int
    editor: bytes | None
    expires: float

    def cancel(self):
        # A lost socket or a handoff must be able to veto an in-flight observation.
        self.expires = 0

    def current(self, surface: Surface) -> bool:
        state, video = surface.device, surface.video
        return (
            time.monotonic() < self.expires
            and state.after_touch is self
            and state.contact is None
            and state.occupancy == self.occupancy
            and state.desktop_epoch == self.epoch
            and self.pane in surface.owners
            and self.stream == video.stream
            and self.generation == video.generation
            and not video.closed
            and video.stats()["subscribers"] > 0
        )

    def verify(self, snapshot, scene):
        # A tap need not be an editor. Resolve only when a key overtakes UP,
        # then bind the full remaining burst to that one focused editor.
        current = _editor_at(snapshot, scene, self.x, self.y, focused=True)
        if not current or (self.editor is not None and current != self.editor):
            raise Fault("target_changed")
        self.editor = current


class Contact:
    def __init__(self, args: dict, surface: Surface, endpoint: Endpoint, attached: Callable):
        self.key = args["id"]
        self.pane = args["pane"]
        self.video = surface.video
        self.stream = self.video.stream
        self.generation = self.video.generation
        self.epoch = surface.device.desktop_epoch
        self.endpoint = endpoint
        self._attached = attached
        self._cancelled = threading.Event()
        self.deadline = time.monotonic() + _LIFETIME
        self._timer = threading.Timer(_LIFETIME, self.cancel)
        self._timer.daemon = True
        self.x, self.y = args["x"], args["y"]
        self.origin = (self.x, self.y)
        self.tap = True

    def current(self):
        return (
            not self._cancelled.is_set()
            and time.monotonic() < self.deadline
            and self._attached()
            and self.video.generation == self.generation
            and self.video.stats()["subscribers"] > 0
            and self.endpoint.alive()
        )

    def cancel(self):
        # May also run from the deadline thread or from the window-loss path.
        self._cancelled.set()
        self._timer.cancel()
        self.endpoint.stream.cancel_contact(self.key)

    def send(self, args, live: Callable):
        phase = args["phase"]
        endpoint = self.endpoint

        def active():
            return self.current() and live()

        if not active():
            raise Fault("stale_touch")
        if (args["width"], args["height"]) != (endpoint.width, endpoint.height):
            raise Fault("size_mismatch")
        if not (0 <= args["x"] < endpoint.width and 0 <= args["y"] < endpoint.height):
            raise Fault("invalid_coordinates")
        if (args["x"] - self.origin[0]) ** 2 + (args["y"] - self.origin[1]) ** 2 > 8**2:
            self.tap = False
        try:
            result = endpoint.manual_dispatch("touch", {**args, "_live": active})
            if result.get("dispatched") is not True:
                raise Fault("dispatch_outcome_unknown")
        except Exception as exc:
            if not active():
                raise Fault("stale_touch") from None
            if isinstance(exc, PermissionError) and str(exc) == "touch_unavailable":
                raise Fault("touch_unavailable") from None
            raise Fault("dispatch_outcome_unknown") from None
        self.x, self.y = args["x"], args["y"]
        if phase == "down":
            self._timer.interval = max(0, self.deadline - time.monotonic())
            self._timer.start()
        if phase == "up":
            self._timer.cancel()
        elif not active():
            raise Fault("stale_touch")


def prepare_touch(
    args: dict,
    surface: Surface,
    endpoint: Endpoint,
    owns: Callable[[str], bool],
    *,
    down_only: bool = False,
) -> None:
    """Validate the contact and spend its id even when takeover swallows DOWN."""
    if not isinstance(endpoint, Endpoint):
        raise Fault("touch_stream_unavailable")
    state = surface.device
    phase = args.get("phase")
    key, pane = args.get("id"), args.get("pane")
    if (
        set(args) != {"id", "pane", "phase", "width", "height", "x", "y"}
        or type(key) is not str
        or not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", key)
        or type(pane) is not str
        or phase not in ("down", "move", "up", "cancel")
        or any(type(args[k]) is not int for k in ("width", "height", "x", "y"))
    ):
        active = state.contact
        if active and active.key == key and active.pane == pane:
            state.cancel_touch()
        raise Fault("invalid_arguments")
    if not owns(pane):
        raise Fault("unknown_pane")
    if down_only and phase != "down":
        raise Fault("stale_touch")
    receipt = state.after_touch
    if receipt and receipt.key == key and receipt.pane == pane:
        state.after_touch = None
    if phase == "down":
        if key in state.recent_contacts:
            raise Fault("stale_touch")
        state.cancel_touch()
        state.recent_contacts.append(key)
        if (args["width"], args["height"]) != (endpoint.width, endpoint.height):
            raise Fault("size_mismatch")
        if not (0 <= args["x"] < endpoint.width and 0 <= args["y"] < endpoint.height):
            raise Fault("invalid_coordinates")
        video = surface.video.stats()
        if not video["frame"] or video["age_ms"] is None or not video["subscribers"]:
            raise Fault("video_required")


def touch(
    args: dict,
    surface: Surface,
    endpoint: Endpoint,
    owns: Callable[[str], bool],
    live: Callable[[], bool],
):
    """Called under the device lock. A queued or stale segment can never create a new press."""
    prepare_touch(args, surface, endpoint, owns)
    state = surface.device
    phase, key, pane = args["phase"], args["id"], args["pane"]
    if phase == "down":
        state.contact = Contact(args, surface, endpoint, lambda: owns(pane) and live())
    contact = state.contact
    if (
        not contact
        or contact.pane != pane
        or contact.key != key
        or contact.video is not surface.video
        or contact.epoch != state.desktop_epoch
    ):
        raise Fault("stale_touch")
    if phase == "cancel":
        state.cancel_touch()
    else:
        try:
            state.revision += 1
            contact.send(args, live)
            if phase == "up":
                if contact.tap and contact.current() and live():
                    state.after_touch = TouchReceipt(
                        key,
                        pane,
                        contact.stream,
                        contact.generation,
                        contact.epoch,
                        state.occupancy,
                        contact.x,
                        contact.y,
                        None,
                        time.monotonic() + _AFTER_UP,
                    )
                state.contact = None
        except BaseException:
            state.cancel_touch()
            raise
    return {"dispatched": True}
