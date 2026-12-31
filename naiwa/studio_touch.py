# SPDX-License-Identifier: Apache-2.0
"""A single short-lived pointer bound to a pane, live stream and manual authority."""

from __future__ import annotations

import hashlib
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from .companion import Endpoint as CompanionEndpoint
from .contract import Fault
from .engine import Endpoint
from .pool import Surface
from .safety.scene import Box, overlaps
from .studio import focused_editor

_LIFETIME = 5.0
_AFTER_UP = 1.0


def window_changed(snapshot, window=None):
    # Android can flag a higher, full-window overlay without a partial mask.
    # Older helpers may have no window context at all.
    context = snapshot.get("input_context")
    return context is not None and (
        not isinstance(context, list)
        or len(context) != 4
        or (window is not None and context[0] != window)
        or context[1] is not True
    )


@dataclass(frozen=True, slots=True, repr=False)
class _Editor:
    identity: bytes
    package: str
    window: int
    session: str | None
    box: Box
    empty: bool
    identifiable: bool

    def follows(self, old: _Editor) -> bool:
        if (
            self.identity != old.identity
            or self.package != old.package
            or self.window != old.window
            or self.session != old.session
        ):
            return False
        if self.box == old.box:
            return True
        # The first/last character toggles a trailing clear button. Never
        # infer view identity from a similar-looking rectangle alone.
        left, top, right, bottom = self.box
        return (
            self.identifiable
            and old.identifiable
            and (left, top, bottom) == (old.box[0], old.box[1], old.box[3])
            and 0 < abs(right - old.box[2]) <= 2 * (bottom - top)
            and self.empty != old.empty
            and old.empty == (right < old.box[2])
        )

    def veto_change(self, snapshot):
        """A partial tree cannot grant a target, but can still disprove one."""

        def valid_box(box):
            return (
                isinstance(box, (list, tuple))
                and len(box) == 4
                and all(type(c) is int for c in box)
            )

        masks = snapshot.get("masks", ())
        if (
            snapshot.get("package") not in (None, "", self.package)
            or snapshot.get("window", self.window) != self.window
            or window_changed(snapshot, self.window)
            or (self.session and snapshot.get("editor_session", self.session) != self.session)
            or snapshot.get("overlay")
            or snapshot.get("system_overlay")
            or not isinstance(masks, (tuple, list))
            or any(valid_box(mask) and overlaps(mask, self.box) for mask in masks)
        ):
            raise Fault("target_changed")
        for row in snapshot.get("nodes", ()):
            if not isinstance(row, dict):
                continue
            foreign = row.get("package", self.package) != self.package
            box = row.get("box")
            if row.get("focused") and (
                foreign
                or row.get("window", self.window) != self.window
                or row.get("editable") is False
                or row.get("enabled") is False
                or row.get("password")
                or _view_identity(snapshot, row) != self.identity
                or (valid_box(box) and any(box[i] != self.box[i] for i in (0, 1, 3)))
            ):
                raise Fault("target_changed")
            if (
                valid_box(box)
                and overlaps(box, self.box)
                and (
                    foreign
                    or (row.get("editable") and row.get("focused") is False)
                    or (
                        not row.get("editable")
                        and not row.get("scrollable")
                        and (row.get("clickable") or row.get("long_clickable"))
                    )
                )
            ):
                raise Fault("target_changed")


def _view_identity(snapshot, row):
    # Never retain the snapshot, entered value, selection, hint or request callback.
    identity = (
        snapshot.get("display"),
        snapshot.get("width"),
        snapshot.get("height"),
        row.get("id") or row.get("resource_id"),
        row.get("class"),
        row.get("inputType", row.get("input_type")),
    )
    return hashlib.sha256(repr(identity).encode()).digest()


def _editor_at(snapshot, scene, x, y, *, bound: bool) -> _Editor | None:
    """Use the tap to acquire focus once, then follow that unobstructed view."""
    if scene.source != "access" or scene.protected:
        return None
    try:
        row = focused_editor(snapshot, scene)
    except Fault:
        return None
    hit = next((n for n in scene.nodes if n["editable"] and n["focused"]), None)
    if not hit or row.get("window") != hit["window"] or tuple(row["box"]) != hit["logical_box"]:
        return None
    if window_changed(snapshot, hit["window"]):
        return None
    left, top, right, bottom = hit["box"]
    if not bound and not (left <= x < right and top <= y < bottom):
        return None
    for node in scene.nodes:
        if node is hit or not overlaps(node["box"], hit["box"]):
            continue
        if node["editable"] or (
            (node["clickable"] or node["long_clickable"]) and not node["scrollable"]
        ):
            return None
    provider = row.get("package", scene.package)
    if any(
        other.get("package", scene.package) != provider
        and overlaps(other["box"], hit["logical_box"])
        for other in snapshot["nodes"]
    ):
        return None
    resource = row.get("id") or row.get("resource_id")
    session = snapshot.get("editor_session")
    if session is not None and (type(session) is not str or not 0 < len(session) <= 128):
        return None
    unique = bool(resource) and not any(
        other is not row
        and other.get("editable")
        and other.get("window") == hit["window"]
        and other.get("package", scene.package) == provider
        and (other.get("id") or other.get("resource_id")) == resource
        for other in snapshot["nodes"]
    )
    return _Editor(
        _view_identity(snapshot, row),
        provider,
        hit["window"],
        session,
        hit["logical_box"],
        row["text"] == "",
        bool(session) or unique,
    )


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
    editor: _Editor | None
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
        current = _editor_at(snapshot, scene, self.x, self.y, bound=self.editor is not None)
        if not current or (self.editor is not None and not current.follows(self.editor)):
            raise Fault("target_changed")
        self.editor = current


class Contact:
    def __init__(
        self,
        args: dict,
        surface: Surface,
        endpoint: Endpoint | CompanionEndpoint,
        attached: Callable,
    ):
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
        # Companion enforces the same deadline on the phone's existing looper.
        # The pool also expires stale contacts. Only scrcpy needs a local watchdog.
        self._timer = None
        if isinstance(endpoint, Endpoint):
            self._timer = threading.Timer(_LIFETIME, self.cancel)
            self._timer.daemon = True
        self.x, self.y = args["x"], args["y"]
        self.origin = (self.x, self.y)
        # A Companion down already contains motion. It cannot mint an editor receipt.
        self.tap = not isinstance(endpoint, CompanionEndpoint)

    def current(self):
        return (
            not self._cancelled.is_set()
            and time.monotonic() < self.deadline
            and self._attached()
            and self.video.generation == self.generation
            and self.video.stats()["subscribers"] > 0
            and self.endpoint.alive()
        )

    def revoke(self):
        # F8 must not wait behind a blocked scrcpy send. Retire the live
        # predicate synchronously, then cancel only this pointer on the wire.
        if not self._cancelled.is_set():
            self._cancelled.set()
            if self._timer:
                self._timer.cancel()
            threading.Thread(target=self.cancel, daemon=True).start()

    def cancel(self):
        # May also run from the deadline thread or from the window-loss path.
        self._cancelled.set()
        if self._timer:
            self._timer.cancel()
        if isinstance(self.endpoint, CompanionEndpoint):
            self.endpoint.cancel_contact(self.key)
        else:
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
        if phase == "down" and self._timer:
            self._timer.interval = max(0, self.deadline - time.monotonic())
            self._timer.start()
        if phase == "up":
            if self._timer:
                self._timer.cancel()
        elif not active():
            raise Fault("stale_touch")


def prepare_touch(
    args: dict,
    surface: Surface,
    endpoint: Endpoint | CompanionEndpoint,
    owns: Callable[[str], bool],
    *,
    down_only: bool = False,
) -> None:
    """Validate the contact and spend its id even when takeover swallows DOWN."""
    secure = isinstance(endpoint, CompanionEndpoint) and endpoint.live_drag
    if not isinstance(endpoint, Endpoint) and not secure:
        raise Fault("touch_stream_unavailable")
    state = surface.device
    phase = args.get("phase")
    key, pane = args.get("id"), args.get("pane")
    coords = ("width", "height", "x", "y")
    if secure and phase == "down":
        coords += ("x2", "y2")
    if (
        set(args) != {"id", "pane", "phase", *coords}
        or type(key) is not str
        or not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", key)
        or type(pane) is not str
        or phase not in ("down", "move", "up", "cancel")
        or any(type(args[k]) is not int for k in coords)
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
        if secure and (
            not (0 <= args["x2"] < endpoint.width and 0 <= args["y2"] < endpoint.height)
            or (args["x2"], args["y2"]) == (args["x"], args["y"])
        ):
            raise Fault("invalid_coordinates")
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
    endpoint: Endpoint | CompanionEndpoint,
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
