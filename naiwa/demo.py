# SPDX-License-Identifier: Apache-2.0
"""In-memory devices with real encoded test cards. Never loads an adb or network client."""

from __future__ import annotations

import copy
import threading
import time
from functools import lru_cache
from pathlib import Path

from .demo_calculator import Calculator
from .demo_clock import PlaybackClock
from .video import VideoHub, _units

DATA = Path(__file__).with_name("data")
NOTES, READER, CALCULATOR = ("org.example." + name for name in ("notes", "reader", "calculator"))
APPS = {NOTES: "Notes", READER: "Reader", CALCULATOR: "计算器"}


@lru_cache(maxsize=2)
def _clip(codec: str, variant: int, detail: bool = False) -> tuple[bytes, ...]:
    """Studio fixtures are Annex B, one slice per picture, no encoder comments."""
    if codec not in ("h264", "h265") or variant not in range(5):
        raise ValueError("invalid_demo_clip")
    prefix = "detail" if detail else "studio"
    data = (DATA / f"{prefix}-{variant}.{codec}").read_bytes()
    packets = []
    offset = 0
    slices = (1, 5) if codec == "h264" else range(22)
    for kind, _, end in _units(data, codec):
        if kind in slices:
            packets.append(data[offset:end])
            offset = end
    if offset != len(data) or len(packets) != 180:
        raise ValueError("invalid_demo_clip")
    return tuple(packets)


class DemoEndpoint:
    width, height = 360, 640

    def __init__(
        self, virtual: bool, codec: str, video: VideoHub, *, motion=False, fps=60, detail=False
    ):
        self.device = ""
        self.display = 3 if virtual else 0
        self.video = video
        self._closed = False
        self._updated = threading.Condition()
        self._revision = 1
        self.package = NOTES
        self.calculator = Calculator()
        self._codec = codec
        self.value, self.focused, self.selected = "", False, False
        self.screen_on = True
        self._select_all = False
        self.sensitive = False
        self.actions: list[str] = []
        self.ops = 0
        self._motion = motion
        self._scale = 3 if detail and motion else 1
        self.width, self.height = 360 * self._scale, 640 * self._scale
        self._worker = None
        self._clock: PlaybackClock | None = None
        video.configure(codec, self.width, self.height)
        video.set_reset(self._emit)
        if motion:
            if fps not in (60, 90, 120):
                raise ValueError("invalid_demo_rate")
            self._key = True
            self._worker = threading.Thread(
                name="naiwa-demo-video", target=self._play, args=(fps,), daemon=True
            )
            self._worker.start()
        else:
            self._emit()

    def _play(self, fps):
        """Pace the file independently from the accessibility revision, without idle ticks."""
        due, pos = 0, 0
        period = round(1_000_000_000 / fps)
        try:
            while self.alive():
                # An interaction can bring the next slot forward, at most one
                # period. Coalesce subsequent revisions instead of queuing frames.
                if (delay := due - time.monotonic_ns()) > period:
                    time.sleep((delay - period) / 1_000_000_000)
                while (delay := due - time.monotonic_ns()) > 0:
                    with self._updated:
                        if self._closed:
                            return
                        if self._key:
                            break
                    self._clock.wait(delay)
                # Never hold the input lock while awaiting a viewer. A file can
                # pause during a cold driver start, unlike a real phone capture.
                key = self.video.playback_credit()
                with self._updated:
                    if not self.alive() or self.video.closed:
                        return
                    if self._clock is None:
                        self._clock = PlaybackClock()
                    now = time.monotonic_ns()
                    if not due or key:
                        due = now
                    if self._key or key:
                        self._key = False
                        pos = 0
                    # No private GOP per endpoint, no decoding or disk reads without a viewer.
                    clip = _clip(self._codec, self._variant, self._scale == 3)
                    self.video.publish(clip[pos], min(due, now) // 1000, config=False, key=pos == 0)
                    pos = (pos + 1) % len(clip)
                    del clip
                # Preserve the stall in the packet's lag metric but never catch
                # up by flooding the transport with a backlog of compressed data.
                due = (now if now - due > period else due) + period
        except ConnectionError:
            return
        finally:
            with self._updated:
                if self._clock is not None:
                    self._clock.close()
                    self._clock = None

    def _emit(self):
        with self._updated:
            if self._motion:
                self._key = True
                if self._clock is not None:
                    self._clock.wake()
            elif self.alive():
                # Use the same IDR as Studio. The original Notes codec probes
                # don't depict the camera button offered by the review model.
                self.video.publish(
                    _clip(self._codec, self._variant)[0],
                    self._revision * 16667,
                    config=False,
                    key=True,
                )

    def alive(self):
        return not self._closed

    @property
    def _variant(self):
        if self.package == CALCULATOR:
            return 4
        return (2 if self.package == READER else 0) + int(self.selected)

    def _switch(self, package):
        if package not in APPS:
            raise PermissionError
        self.focused = self._select_all = False
        if package == self.package:
            return
        self.selected, self.value, self.package = False, "", package
        self._key = True
        # An old click must not be interpreted against a layout from a different app.
        self.video.configure(self._codec, self.width, self.height)

    def demo_view(self):
        """Only generated UI state. Never return an editor's text to the WebView."""
        with self._updated:
            return {
                "package": self.package if self.package in APPS and not self.sensitive else "",
                "readout": self.calculator.display
                if self.package == CALCULATOR and not self.sensitive
                else "",
                "focused": self.focused and not self.sensitive,
                "count": len(self.value) if not self.sensitive else 0,
            }

    def change(self):
        with self._updated:
            self._revision += 1
            if not self._motion:
                self._emit()
            elif self._key and self._clock is not None:
                self._clock.wake()
            self._updated.notify_all()

    def snapshot(self):
        with self._updated:
            if not self.alive():
                raise ConnectionError
            self.ops += 1
            nodes = [
                {"box": [24, 78, 240, 126], "text": APPS.get(self.package, ""), "id": "heading"},
                {
                    "box": [24, 158, 336, 218],
                    "editable": True,
                    "id": "search",
                    "hint": "Search",
                    "focused": self.focused,
                    "text": self.value,
                },
                {
                    "box": [24, 236, 336, 296],
                    "text": "Details",
                    "id": "details",
                    "clickable": True,
                    "selected": self.selected,
                },
                {"box": [24, 314, 336, 374], "text": "Send", "id": "send", "clickable": True},
                {
                    "box": [24, 506, 157, 542],
                    "text": "Allow camera",
                    "id": "camera",
                    "clickable": True,
                },
            ]
            if self.package == CALCULATOR:
                nodes = self.calculator.nodes()
            if self.focused:
                units = len(self.value.encode("utf-16-le")) // 2
                nodes[1].update(
                    selection_start=0 if self._select_all else units, selection_end=units
                )
            for node in nodes:
                if self._scale != 1:
                    node["box"] = [self._scale * v for v in node["box"]]
                for key in (
                    "password",
                    "editable",
                    "clickable",
                    "focused",
                    "scrollable",
                    "selected",
                ):
                    node.setdefault(key, False)
                node.update(window=1, enabled=True)
            return dict(
                package=self.package,
                display=self.display,
                width=self.width,
                height=self.height,
                sensitive=self.sensitive,
                revision=self._revision,
                complete=True,
                nodes=nodes,
            )

    def wait_change(self, since, timeout):
        with self._updated:
            return self._updated.wait_for(
                lambda: self._revision != since or not self.alive(), timeout
            )

    def packages(self, query):
        return [pkg for pkg, name in APPS.items() if query.casefold() in f"{pkg} {name}".casefold()]

    def applications(self, query, *, refresh=False):
        return [{"package": pkg, "name": APPS.get(pkg, "")} for pkg in self.packages(query)]

    def dispatch(self, op, args):
        with self._updated:
            if not self.alive():
                raise ConnectionError
            if op == "text":
                if not self.focused:
                    raise PermissionError
                insert = args.get("mode") == "insert" and not self._select_all
                self.value = (self.value if insert else "") + args["text"]
                self._select_all = False
            elif op == "shortcut":
                if not self.focused:
                    raise PermissionError
                if args["name"] == "select_all":
                    self._select_all = True
                elif args["name"] == "newline":
                    self.value = ("" if self._select_all else self.value) + "\n"
                    self._select_all = False
                else:
                    raise ValueError
            elif op == "power":
                if type(args.get("on")) is not bool:
                    raise ValueError
                # Physical panel power and mirrored output are independent.
                self.screen_on = args["on"]
            elif op == "launch":
                self._switch(args["package"])
            elif op == "tap":
                y = args["y"] // self._scale
                x = args["x"] // self._scale
                if self.package == CALCULATOR:
                    self.calculator.tap(x, y)
                self.focused = self.package != CALCULATOR and 24 <= x < 336 and 158 <= y < 218
                self._select_all = False
                if self.package != CALCULATOR and 24 <= x < 336 and 236 <= y < 296:
                    self.selected = not self.selected
                    self._key = True
            elif op == "key":
                name = args.get("name")
                if name == "home" or (name in {"back", "escape"} and not self.focused):
                    self._switch(NOTES)
                elif name == "recent":
                    self._switch(READER if self.package == NOTES else NOTES)
                elif self.package == CALCULATOR and name in {"delete", "enter"}:
                    self.calculator.press("Backspace" if name == "delete" else "=")
                elif self.focused and name == "delete":
                    self.value = "" if self._select_all else self.value[:-1]
                elif self.focused and args.get("name") == "space":
                    self.value = ("" if self._select_all else self.value) + " "
                elif args.get("name") not in {"up", "down", "left", "right"}:
                    self.focused = False
                self._select_all = False
            elif op == "swipe":
                if self.package != CALCULATOR:
                    dx, dy = args["x2"] - args["x"], args["y2"] - args["y"]
                    if abs(dx) > abs(dy):
                        self._switch(READER if dx < 0 else NOTES)
                    else:
                        self.selected = dy < 0
                        self._key = True
            else:
                raise ValueError
            self.actions.append(op)
            if self._motion and len(self.actions) > 128:
                del self.actions[:-128]
            self.change()
            return {"dispatched": True, "verified": op == "text", "input_route": "fixture"}

    def close(self):
        with self._updated:
            self._closed = True
            if self._motion:
                if self._clock is not None:
                    self._clock.wake()
                self.value = ""
                self.focused = self._select_all = False
            self._updated.notify_all()
        if self._worker:
            self.video.close()
            self._worker.join(timeout=1)


class DemoProvider:
    def __init__(self, count=1, *, motion=False):
        self.motion = motion
        self.rows = [
            dict(
                device=f"demo-{n + 1}",
                physical=f"sample-{n + 1}",
                state="device",
                route="usb",
                brand=("pixel", "xiaomi", "oplus", "samsung")[n % 4] if motion else "generic",
                api=35 - n % 3 if motion else 29 + n % 9,
            )
            for n in range(count)
        ]
        self.opened: list[DemoEndpoint] = []
        self._guard = threading.Lock()

    def list_devices(self):
        return copy.deepcopy(self.rows)

    def checkup(self, device, virtual):
        if self.motion:
            from .engine.checkup import brand_guide

            row = next((r for r in self.rows if r["device"] == device), None)
            if row is None:
                raise ConnectionError
            with self._guard:
                endpoints = tuple(self.opened)
            active = next(
                (
                    e
                    for e in endpoints
                    if e.alive() and e.device == device and bool(e.display) == virtual
                ),
                None,
            )
            playing = active and active.video.stats()["frame"]
            focused = active and active.focused and not active.sensitive
            complete = active and not active.sensitive
            checks = [
                ("adb", "observed", f"模拟 USB 通道已就绪 · API {row['api']}"),
                (
                    "video",
                    "observed" if playing else "available",
                    "合成画面已发布" if playing else "本地 H.264 / H.265 样片可用",
                ),
                (
                    "virtual_display",
                    "observed" if active and virtual else "available",
                    "独立屏已建立" if active and virtual else "支持模拟独立屏",
                ),
                ("touch", "available", "空闲可直接操控，协作时首击接管本设备"),
                (
                    "unicode",
                    "available" if focused else "unknown",
                    "当前编辑框可输入" if focused else "点按搜索框后可核对输入焦点",
                ),
                (
                    "accessibility",
                    "observed" if complete else "unknown",
                    "模拟控件树完整" if complete else "等待可观察的窗口",
                ),
            ]
            return {
                **row,
                "virtual": virtual,
                "guide": brand_guide(row["brand"], row["api"]),
                "checks": [
                    dict(name=name, status=status, detail=detail) for name, status, detail in checks
                ],
            }
        names = ("adb", "video", "virtual_display", "touch", "unicode", "accessibility")
        return {
            "device": device,
            "route": "usb",
            "brand": "generic",
            "guide": ["Offline demo"],
            "checks": [
                {"name": n, "status": "unknown", "detail": "Synthetic fixture"} for n in names
            ],
        }

    def open(self, device, virtual, profile, codec, fps, video):
        if not any(d["device"] == device and d["state"] == "device" for d in self.rows):
            raise ConnectionError
        endpoint = DemoEndpoint(
            virtual, codec, video, motion=self.motion, fps=fps, detail=profile == "detail"
        )
        endpoint.device = device
        with self._guard:
            # Keep the original test provider's complete call history. Long-running
            # desktop demos only need the current endpoints for passive checkups.
            if self.motion:
                self.opened[:] = [e for e in self.opened if e.alive()]
            self.opened.append(endpoint)
        return endpoint
