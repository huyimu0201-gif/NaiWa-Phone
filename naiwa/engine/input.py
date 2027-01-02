# SPDX-License-Identifier: Apache-2.0
"""Display-bound input. Never use the clipboard, a global IME, or adb shell input."""

from __future__ import annotations

import re
import struct
import time
from collections.abc import Callable
from contextlib import suppress

from ..safety import Scene
from ..safety.scene import inside
from .adb import EngineError
from .scrcpy import Stream

PACKAGE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+")
_KEYCODES = {
    "back": 4,
    "home": 3,
    "recent": 187,
    "enter": 66,
    "delete": 67,
    "tab": 61,
    "up": 19,
    "down": 20,
    "left": 21,
    "right": 22,
    "space": 62,
    "escape": 111,
}
_USAGE = {
    "enter": 40,
    "escape": 41,
    "delete": 42,
    "tab": 43,
    "space": 44,
    "right": 79,
    "left": 80,
    "down": 81,
    "up": 82,
}
# USB HID boot keyboard, eight modifier bits, one reserved byte and six usages.
_DESCRIPTOR = bytes.fromhex(
    "05 01 09 06 a1 01 05 07 19 e0 29 e7 15 00 25 01 75 01 95 08 81 02 "
    "95 01 75 08 81 01 95 06 75 08 15 00 25 65 05 07 19 00 29 65 81 00 c0"
)
_KEY = struct.Struct(">BBIII")
_POINTER = struct.Struct(">BBqiiHHHII")
Live = Callable[[], bool] | None
InputGuard = Callable[[int | None, int | None, bool], bool] | None
WINDOW_KEYS = frozenset({"home", "back", "recent", "escape"})
_BUTTONS = frozenset({"Button", "ImageButton", "CheckBox", "Switch", "RadioButton", "ToggleButton"})


class InputGuardRejected(PermissionError):
    """The device guard denied the first event. No control packet was written."""


def agent_target(scene: Scene, op: str, args: dict) -> bool:
    """A visual candidate or unlabelled canvas is not an Android input target."""
    if scene.protected or scene.source != "access":
        return False

    def identified(node):
        if node["editable"]:
            return True
        if not node["clickable"]:
            return False
        if node["text"] or node["class"] in _BUTTONS:
            return True
        # Some Android controls expose the label on a child of the hit region.
        return any(
            child["text"]
            and child["window"] == node["window"]
            and inside(child["box"], node["box"])
            for child in scene.nodes
        )

    if op == "key":
        if args["name"] in WINDOW_KEYS:
            return any(n["text"] or n["scrollable"] or identified(n) for n in scene.nodes)
        focused = [n for n in scene.nodes if n["focused"]]
        return len(focused) == 1 and focused[0]["enabled"] and identified(focused[0])
    if op == "text":
        focused = [n for n in scene.nodes if n["focused"]]
        return (
            scene._editor is not None
            and len(focused) == 1
            and focused[0]["enabled"]
            and focused[0]["editable"]
        )
    if op not in ("click", "tap", "swipe"):
        return False
    for node in scene.nodes:
        if op == "click" and node != args["node"]:
            continue
        left, top, right, bottom = node["box"]
        if not node["enabled"] or not (left <= args["x"] < right and top <= args["y"] < bottom):
            continue
        if op == "swipe":
            if node["scrollable"] and left <= args["x2"] < right and top <= args["y2"] < bottom:
                return True
        elif identified(node):
            return True
    return False


def _send(
    stream: Stream,
    packet: bytes,
    generation: int,
    check: InputGuard,
    live: Live,
    x: int | None = None,
    y: int | None = None,
    *,
    first=True,
) -> None:
    if check is None:
        require_live(live)
        stream.send(packet, generation)
        return

    def verified():
        require_live(live)
        return check(x, y, first) is True

    if not stream.send_guarded(packet, generation, verified, live):
        if first:
            raise InputGuardRejected("screen_protected")
        # DOWN already reached Android. Only CANCEL may follow.
        raise EngineError("gesture_cancelled")


def require_live(live: Live) -> None:
    if live is not None and (not callable(live) or live() is not True):
        raise EngineError("gesture_cancelled")


def _integer(value, lower: int, upper: int) -> int:
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError("invalid_control_coordinate_or_duration")
    return value


class LaunchConflict(PermissionError):
    """A known task on another display. No launch packet has been written."""


class LaunchUnverified(EngineError):
    """The device could not attest task ownership before launch."""


def _check_launch(tasks: str, package: str, display: int) -> None:
    """Do not move an existing task off a different display, including the main one."""
    current = None
    incomplete = False
    main = False
    component = re.compile(r"(?<![A-Za-z0-9_.])" + re.escape(package) + r"(?=/|[\s}])")
    for line in tasks.splitlines():
        stripped = line.strip()
        if re.match(r"^(?:RootTask|Stack)\b", stripped):
            displays = re.findall(r"(?:^|\s)displayId=([0-9]+)(?=\s|$)", stripped)
            if len(displays) != 1 or len(displays[0]) > 10:
                raise EngineError("display_tasks_unverified")
            current = int(displays[0])
            main |= current == 0
        if current != display:
            if component.search(stripped + " "):
                raise LaunchConflict("package_active_on_another_display")
            if stripped.startswith("taskId="):
                # RootWindowContainer also reports just the top package when
                # neither the original nor the real activity is available.
                task = re.match(r"taskId=[0-9]+:\s+(\S+)", stripped)
                if current is None or not task:
                    raise EngineError("display_tasks_unverified")
                owner, slash, activity = task[1].partition("/")
                if (owner != "android" and not PACKAGE.fullmatch(owner)) or (
                    slash and (not activity or "/" in activity)
                ):
                    # EMUI includes hidden placeholder tasks named "unknown".
                    # Keep checking later tasks for positive conflicts before
                    # asking for a second, independent activity inventory.
                    incomplete = True
    if not main or incomplete:
        raise EngineError("display_tasks_unverified")


def _display_tasks(device, package: str, display: int) -> None:
    """Verify foreground ownership if an OEM omits root-task metadata."""
    try:
        _check_launch(device.shell("cmd activity stack list", timeout=2.0), package, display)
        return
    except EngineError as exc:
        if str(exc) not in ("display_tasks_unverified", "adb_request_failed"):
            raise
    # No launch was attempted. Only consult display headers and activity records.
    records = device.shell(
        "dumpsys activity activities | grep -E 'Display #[0-9]+|ActivityRecord\\{'",
        timeout=2.0,
    )
    current = None
    main = False
    malformed = False
    target = re.compile(r"(?<![a-zA-Z0-9_.])" + re.escape(package) + r"/")
    for line in records.splitlines():
        if match := re.match(r"\s*Display #([0-9]{1,10})\b", line):
            current = int(match[1])
        elif "ActivityRecord{" in line:
            if current != display and target.search(line):
                raise LaunchConflict("package_active_on_another_display")
            for record in line.split("ActivityRecord{")[1:]:
                component = re.search(r"\bu\d+\s+([^\s/}]+)/[^\s/}]+", record.partition("}")[0])
                if (
                    current is None
                    or not component
                    or not (component[1] == "android" or PACKAGE.fullmatch(component[1]))
                ):
                    malformed = True
                elif current == 0:
                    main = True
    if malformed or not main:
        raise EngineError("display_tasks_unverified")


def _hid_registered(devices: str, name: str, display: int) -> bool:
    """Use HID only after Android maps this exact keyboard to the intended screen."""
    for block in re.split(r"(?m)^\s*Device -?\d+:\s*", devices)[1:]:
        if block.split("\n", 1)[0].strip().strip("'\"") != name:
            continue
        match = re.search(r"\bAssociatedDisplayId:\s*(-?[0-9]+)\b", block)
        if match:
            return int(match[1]) == display
        # An unassociated keyboard on the primary screen can follow focus to a
        # different display. Use the explicitly addressed SDK event in that case.
    return False


class Controls:
    def __init__(self, stream: Stream, api: int):
        self.stream = stream
        self._hid = None if api >= 35 or stream.display == 0 else False

    def _keyboard(self, generation: int, live: Live) -> bool:
        if self._hid is not None:
            return self._hid
        self._hid = False
        name = "NaiWa-" + self.stream.identifier
        try:
            if (
                self.stream.device.shell("test -w /dev/uhid && echo ready", timeout=0.5).strip()
                != "ready"
            ):
                return False
        except EngineError:
            return False
        require_live(live)
        create = struct.pack(">BHHHB", 12, 1, 0, 0, len(name)) + name.encode("ascii")
        self.stream.send(create + struct.pack(">H", len(_DESCRIPTOR)) + _DESCRIPTOR, generation)
        # No user keystroke has been sent. Fall back to scoped SDK keys if the
        # registration cannot be confirmed. Never retry after the first report.
        deadline = time.monotonic() + 0.5
        while time.monotonic() < deadline:
            if live is not None and not live():
                break
            try:
                devices = self.stream.device.shell(
                    f"dumpsys input | grep -A 20 -F '{name}'", timeout=0.5
                )
            except EngineError:
                break
            if _hid_registered(devices, name, self.stream.display):
                self._hid = True
                return True
            if self.stream.interrupted(0.02):
                raise EngineError("stream_closed")
        self.stream.send(struct.pack(">BH", 14, 1))
        return False

    def key(self, name: str, generation: int, live: Live, *, guard: InputGuard) -> str:
        if name not in _KEYCODES:
            raise ValueError("unsupported_key")
        with self.stream.tx:
            # HID registration can itself change focus. Only the owner may use
            # that path. An Agent check is immediately followed by a scoped key.
            use_hid = guard is None and name in _USAGE and self._keyboard(generation, live)
            if use_hid:
                require_live(live)
                header = struct.pack(">BHH", 13, 1, 8)
                down = header + bytes((0, 0, _USAGE[name])) + bytes(5)
                self.stream.send(down + header + bytes(8), generation)
                return "uhid"
            code = _KEYCODES[name]
            packet = _KEY.pack(0, 0, code, 0, 0) + _KEY.pack(0, 1, code, 0, 0)
            _send(self.stream, packet, generation, guard, live)
            return "sdk"

    def shortcut(self, name: str, generation: int, live: Live = None) -> str:
        """Desktop only. Keep both events on this scrcpy display, never a global HID."""
        if name == "select_all":
            keycode, modifiers = 29, 0x3000  # KEYCODE_A, CTRL_ON | CTRL_LEFT_ON
        elif name == "newline":
            keycode, modifiers = 66, 0x41  # KEYCODE_ENTER, SHIFT_ON | SHIFT_LEFT_ON
        else:
            raise ValueError("unsupported_shortcut")
        with self.stream.tx:
            require_live(live)
            events = b"".join(_KEY.pack(0, action, keycode, 0, modifiers) for action in (0, 1))
            self.stream.send(events, generation)
        return "sdk"

    def power(self, on: bool, generation: int, live: Live = None) -> str:
        # Control message 10 on a virtual screen would affect the physical
        # display. Accept this operation only on the explicitly opened main screen.
        if type(on) is not bool or self.stream.display != 0:
            raise PermissionError("main_display_required")
        with self.stream.tx:
            require_live(live)
            self.stream.send(bytes((10, int(on))), generation)
        return "scrcpy"

    def contact(self, args: dict, generation: int, live: Live) -> str:
        phase = args.get("phase")
        key = args.get("id")
        width, height, current = self.stream.shape
        if (
            generation != current
            or _integer(args.get("width"), 1, 16384) != width
            or _integer(args.get("height"), 1, 16384) != height
        ):
            raise EngineError("stale_video_session")
        if phase not in ("down", "move", "up") or not isinstance(key, str) or not callable(live):
            raise ValueError("invalid_touch")
        if self.stream.touch_denied:
            raise PermissionError("touch_unavailable")
        x = _integer(args.get("x"), 0, width - 1)
        y = _integer(args.get("y"), 0, height - 1)
        action = {"down": 0, "move": 2, "up": 1}[phase]
        pressure = 0 if phase == "up" else 65535
        packet = _POINTER.pack(2, action, -2, x, y, width, height, pressure, 0, 0)

        def cancel(w, h):
            return _POINTER.pack(2, 3, -2, min(x, w - 1), min(y, h - 1), w, h, 0, 0, 0)

        self.stream.contact(key, phase, packet, generation, live, cancel)
        return "scrcpy"

    def launch(self, package: str, generation: int, live: Live = None) -> str:
        if type(package) is not str or len(package) > 255 or not PACKAGE.fullmatch(package):
            raise ValueError("invalid_package")
        with self.stream.tx:
            try:
                _display_tasks(self.stream.device, package, self.stream.display)
            except EngineError as exc:
                raise LaunchUnverified("display_tasks_unverified") from exc
            require_live(live)
            self.stream.send(bytes((16, len(package))) + package.encode("ascii"), generation)
        return "scrcpy"

    def gesture(
        self, args: dict, swipe: bool, generation: int, live: Live, *, guard: InputGuard
    ) -> str:
        width, height, current = self.stream.shape
        if (
            generation != current
            or _integer(args.get("width"), 1, 16384) != width
            or _integer(args.get("height"), 1, 16384) != height
        ):
            raise EngineError("stale_video_session")
        x = _integer(args.get("x"), 0, width - 1)
        y = _integer(args.get("y"), 0, height - 1)
        x2 = _integer(args.get("x2"), 0, width - 1) if swipe else x
        y2 = _integer(args.get("y2"), 0, height - 1) if swipe else y
        ms = _integer(args.get("ms", 300 if swipe else 35), 10, 5000)
        if self.stream.touch_denied:
            raise PermissionError("touch_unavailable")

        def pointer(action: int, px: int, py: int):
            pressure = 65535 if action in (0, 2) else 0
            packet = _POINTER.pack(2, action, -2, px, py, width, height, pressure, 0, 0)
            _send(self.stream, packet, generation, guard, live, px, py, first=action == 0)

        with self.stream.tx:
            steps = min(300, max(1, ms // 10)) if swipe else 1
            pointer(0, x, y)
            start = time.monotonic()
            try:
                i = 1
                while i <= steps:
                    due = start + ms * i / (steps * 1000)
                    while (remaining := due - time.monotonic()) > 0:
                        if self.stream.interrupted(min(0.01, remaining)):
                            raise EngineError("gesture_cancelled")
                        require_live(live)
                        if self.stream.shape[2] != generation:
                            raise EngineError("stale_video_session")
                    if swipe:
                        if guard is not None and i > 1:
                            # Skip obsolete waypoints after a slow device read.
                            elapsed = (time.monotonic() - start) * 1000
                            i = min(steps, max(i, int(elapsed * steps / ms)))
                        pointer(2, round(x + (x2 - x) * i / steps), round(y + (y2 - y) * i / steps))
                    i += 1
                pointer(1, x2, y2)
            except BaseException:
                with suppress(EngineError, OSError):
                    w, h, active = self.stream.shape
                    # The original contact belongs to this display. Even after
                    # rotation cancel its pointer id instead of committing UP.
                    self.stream.send(
                        _POINTER.pack(2, 3, -2, min(x, w - 1), min(y, h - 1), w, h, 0, 0, 0),
                        active,
                    )
                raise
        return "scrcpy"
