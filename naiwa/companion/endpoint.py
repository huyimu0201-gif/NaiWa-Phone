# SPDX-License-Identifier: Apache-2.0
"""One main-display lease, one ordered control channel and one independent video channel."""

from __future__ import annotations

import math
import re
import ssl
import threading
import time
from contextlib import contextmanager
from typing import Literal, Protocol

from ..engine.apps import launcher_rows
from ..engine.input import InputGuardRejected, agent_target
from .transport import (
    MAX_CHUNK,
    PACKET,
    Peer,
    disconnect,
    integer,
    pointer_request,
    read_exact,
    request,
)

_PACKAGE = re.compile(r"[A-Za-z][\w]*(?:\.[\w]+)+", re.ASCII)
_TOKEN = re.compile(r"[a-f0-9]{32}")
_KEYS = {
    "back",
    "home",
    "recent",
    "enter",
    "delete",
    "tab",
    "up",
    "down",
    "left",
    "right",
    "space",
    "escape",
}


class Video(Protocol):
    def configure(self, codec: str, width: int, height: int) -> object: ...
    def publish(self, data: bytes, pts: int, *, config: bool, key: bool) -> object: ...
    def set_reset(self, callback: object) -> object: ...


ControlStatus = Literal["available", "blocked", "unknown"]


class ControlHint:
    """Last authenticated observation for one peer. Never a grant to send input."""

    def __init__(self):
        self._lock = threading.Lock()
        self._owner: object | None = None
        self._observed = float("-inf")
        self._state: ControlStatus = "unknown"

    def info(self, started: float, data: dict, *, owner: object | None = None) -> ControlStatus:
        # On API 34+ the phone needs a capture-size callback before it can
        # distinguish a ready whole-display projection from a read-only one.
        with self._lock:
            if started < self._observed or (owner is not None and self._owner is not owner):
                # Never return an obsolete positive result to a concurrent
                # checkup, even though the endpoint cache is already newer.
                return "unknown"
            api = data.get("api")
            attached = self._owner is not None
            access = data.get("access") if data.get("active") is True else None
            state: ControlStatus = "unknown"
            if access is True:
                state = "available"
            elif access is False and (attached or (type(api) is int and 29 <= api < 34)):
                state = "blocked"
            self._observed, self._state = started, state
            return state

    def bind(self, owner: object, *, granted_at: float | None = None) -> None:
        with self._lock:
            now = time.monotonic()
            # A fresh inventory normally precedes open. Never carry evidence
            # from an old lease or an old inventory into a reconnect.
            if granted_at is not None and granted_at >= self._observed and now - granted_at <= 5:
                self._state = "available"
            elif self._owner is not None or now - self._observed > 5:
                self._state = "unknown"
            self._owner, self._observed = owner, now

    def release(self, owner: object) -> None:
        with self._lock:
            if self._owner is owner:
                self._owner, self._observed, self._state = None, time.monotonic(), "unknown"

    def observe(self, owner: object, started: float, confirmed: bool) -> None:
        with self._lock:
            if self._owner is owner and started >= self._observed:
                self._observed = started
                if confirmed:
                    self._state = "available"
                elif self._state != "blocked":
                    # A protected page or an incomplete tree cannot establish
                    # the user's choice of viewing vs. control.
                    self._state = "unknown"

    def status(self, owner: object) -> ControlStatus:
        with self._lock:
            return self._state if self._owner is owner else "unknown"


def _identifier(data: object) -> str:
    if not isinstance(data, str) or not _TOKEN.fullmatch(data):
        raise ValueError("invalid companion proof")
    return data


def _package(name: object) -> str:
    if not isinstance(name, str) or len(name) > 255 or not _PACKAGE.fullmatch(name):
        raise ValueError("invalid package")
    return name


def _box(value: object, width: int, height: int) -> list[int]:
    if not isinstance(value, list) or len(value) != 4:
        raise ValueError("invalid companion bounds")
    left, top, right, bottom = value
    integer(left, 0, width - 1)
    integer(top, 0, height - 1)
    integer(right, left + 1, width)
    integer(bottom, top + 1, height)
    return value


def _pixel(position: int, source: int, target: int) -> int:
    # Policy rounds a logical edge at a half pixel upward. The exact inverse must
    # choose the lower logical pixel when a center lies on such a boundary.
    return ((2 * position + 1) * target - 1) // (2 * source)


def _window_package(name: object) -> str:
    return "android" if name == "android" else _package(name)


def _input_context(value: object) -> list:
    if type(value) is not list or len(value) != 4:
        raise ValueError("invalid companion input_context")
    window, active, focus, imes = value
    integer(window, 0, 2**31 - 1)
    if type(active) is not bool:
        raise ValueError("invalid companion input_context")
    if focus is not None:
        integer(focus, -(2**31), 2**31 - 1)
    if type(imes) is not list or len(imes) > 64:
        raise ValueError("invalid companion input_context")
    for ime in imes:
        integer(ime, 0, 2**31 - 1)
    return [window, active, focus, list(imes)]


def _tree(data: dict, width: int, height: int) -> tuple[dict, str | None]:
    if (
        integer(data.get("display"), 0, 0) != 0
        or integer(data.get("width"), 1, 16384) != width
        or integer(data.get("height"), 1, 16384) != height
    ):
        raise ValueError("companion display changed")
    out = {
        "package": "",
        "display": 0,
        "width": width,
        "height": height,
        "revision": integer(data.get("revision"), 0, 2**63 - 1),
        "complete": False,
        "sensitive": True,
        "nodes": [],
    }
    if (
        data.get("sensitive") is False
        and data.get("complete") is False
        and data.get("nodes") == []
        and not data.get("proof")
    ):
        return {**out, "sensitive": False}, None
    if (
        data.get("sensitive") is not False
        or data.get("complete") is not True
        or any(data.get(key) for key in ("secure", "overlay", "limited", "truncated", "stale"))
    ):
        return out, None
    raw = data.get("nodes")
    masks = data.get("masks", [])
    titles = data.get("window_titles", [])
    if (
        not isinstance(raw, list)
        or len(raw) > 512
        or not isinstance(masks, list)
        or len(masks) > 16
        or not isinstance(titles, list)
        or len(titles) > 64
        or any(not isinstance(item, str) or len(item) > 4096 for item in titles)
    ):
        raise ValueError("invalid companion tree size")
    nodes = []
    for row in raw:
        if (
            not isinstance(row, dict)
            or row.get("password") is not False
            or any(row.get(key) for key in ("sensitive", "secure", "isPassword"))
        ):
            return out, None
        node = {"box": _box(row.get("box"), width, height)}
        if "package" in row:
            node["package"] = _window_package(row["package"])
        node["window"] = integer(row.get("window"), 0, 2**31 - 1)
        for flag in (
            "clickable",
            "editable",
            "scrollable",
            "enabled",
            "focused",
            "password",
            "selected",
        ):
            if type(row.get(flag)) is not bool:
                raise ValueError("invalid node state")
            node[flag] = row[flag]
        for flag in ("checked", "long_clickable"):
            if type(row.get(flag, False)) is not bool:
                raise ValueError("invalid node state")
            node[flag] = row.get(flag, False)
        # Older peers don't report these. Missing evidence cannot prove a passive page.
        for flag in ("focusable", "interactive"):
            if flag in row:
                if type(row[flag]) is not bool:
                    raise ValueError("invalid node state")
                node[flag] = row[flag]
        node["input_type"] = integer(row.get("input_type", 0), 0, 2**31 - 1)
        if node["input_type"] & 0xFFF in (0x81, 0x91, 0xE1, 0x12):
            return out, None
        for label in (
            "text",
            "id",
            "desc",
            "hint",
            "class",
            "error",
            "state_description",
            "tooltip",
        ):
            default = "" if label in ("error", "state_description", "tooltip") else None
            value = row.get(label, default)
            if not isinstance(value, str) or len(value) > 4096:
                raise ValueError("invalid node label")
            node[label] = value
        if node["editable"] and node["focused"]:
            units = len(node["text"].encode("utf-16-le")) // 2
            for label in ("selection_start", "selection_end"):
                node[label] = integer(row.get(label, -1), -1, units)
        nodes.append(node)
    out.update(
        package=_window_package(data.get("package")),
        guarded=data.get("guarded", False) is not False,
        complete=True,
        sensitive=False,
        system_bars_only=data.get("system_bars_only", not masks) is True,
        masks=[_box(box, width, height) for box in masks],
        window_titles=titles,
        nodes=nodes,
    )
    if "input_context" in data:
        out["input_context"] = _input_context(data["input_context"])
    return out, _identifier(data.get("proof"))


def _action(op: str, args: dict, width: int, height: int) -> dict:
    if op == "launch":
        return {"package": _package(args.get("package"))}
    if op == "key" and args.get("name") in _KEYS:
        return {"name": args["name"]}
    if op == "shortcut" and args.get("name") in ("newline", "select_all"):
        return {"name": args["name"]}
    if op == "text":
        mode, text = args.get("mode", "insert"), args.get("text")
        if (
            mode not in ("insert", "replace", "clear")
            or not isinstance(text, str)
            or len(text.encode()) > 16384
            or "\0" in text
            or (mode == "clear") != (text == "")
        ):
            raise ValueError("invalid text request")
        return {"mode": mode, "text": text}
    if op in ("tap", "swipe"):
        for key, expected in (("width", width), ("height", height)):
            integer(args.get(key, expected), expected, expected)
        points = {
            "x": integer(args.get("x"), 0, width - 1),
            "y": integer(args.get("y"), 0, height - 1),
            "ms": integer(args.get("ms", 35 if op == "tap" else 300), 10, 5000),
        }
        if op == "swipe":
            points.update(
                x2=integer(args.get("x2"), 0, width - 1),
                y2=integer(args.get("y2"), 0, height - 1),
            )
        return points
    raise ValueError("unsupported companion action")


class Endpoint:
    display = 0

    def __init__(
        self,
        peer: Peer,
        profile: str,
        codec: str,
        fps: int,
        video: Video,
        *,
        hint: ControlHint | None = None,
    ):
        if profile not in ("balanced", "quick", "lite", "detail") or codec not in ("h264", "h265"):
            raise ValueError("invalid companion stream profile")
        integer(fps, 1, 120)
        self._lock = threading.RLock()
        self._stop: Literal["ready", "waiting", "finished"] = "ready"
        self._closed = threading.Event()
        self._reset = threading.Event()
        self._observation = threading.local()
        self._proof: str | None = None
        self._contact: tuple[str, int] | None = None  # Pane contact ID and accepted down sequence.
        self._stream: ssl.SSLSocket | None = None
        self._seq = 1
        self._video = video
        self._peer = peer
        deadline = time.monotonic() + 8
        self._control = peer.connect(deadline)
        self._hint = hint or ControlHint()
        self._owner = object()
        try:
            started = time.monotonic()
            lease = request(
                self._control, 1, "open", deadline, profile=profile, codec=codec, fps=fps
            )
            self.logical_width = integer(lease.get("width"), 1, 16384)
            # A v1 peer that omits the extension still receives release-only gestures.
            self.live_drag = lease.get("touch") is True
            self.logical_height = integer(lease.get("height"), 1, 16384)
            self.width = integer(lease.get("video_width"), 1, 8192)
            self.height = integer(lease.get("video_height"), 1, 8192)
            integer(lease.get("display"), 0, 0)
            if lease.get("codec") != codec:
                raise ValueError("unexpected companion codec")
            self._stream = peer.connect(deadline)
            self._lease = _identifier(lease.get("lease"))
            request(self._stream, 1, "video", deadline, lease=self._lease)
            self._receipt_due = lease.get("frame_receipt") is True
            version = lease.get("pointer_v")
            self.compact_pointer = self.live_drag and type(version) is int and version == 1
            self._hint.bind(
                self._owner, granted_at=started if lease.get("access") is True else None
            )
            video.configure(codec, self.width, self.height)
            video.set_reset(self._reset.set)
            for callback in (self._pump, self._request_keys):
                threading.Thread(target=callback, daemon=True, name="NaiWa Companion").start()
        except BaseException:
            self.close()
            raise

    def _pump(self) -> None:
        sock = self._stream
        assert sock is not None
        try:
            while not self._closed.is_set():
                deadline = time.monotonic() + 10
                kind, pts, size = PACKET.unpack(read_exact(sock, PACKET.size, deadline))
                if kind == 3 and pts == size == 0:
                    continue
                if kind not in (0, 1, 2) or not 0 < size <= MAX_CHUNK or pts >= 2**61:
                    raise ConnectionError("invalid companion packet")
                data = read_exact(sock, size, deadline)
                if not self._closed.is_set():
                    accepted = self._video.publish(data, pts, config=kind == 2, key=kind == 1)
                    if accepted and self._receipt_due:
                        self._receipt_due = False
                        started = time.monotonic()
                        reply = self._call("first_frame", lease=self._lease)
                        if (
                            reply.get("lease") != self._lease
                            or type(reply.get("access")) is not bool
                        ):
                            raise ConnectionError("invalid frame receipt")
                        self._hint.info(
                            started, {"active": True, "access": reply["access"]}, owner=self._owner
                        )
        except (OSError, ValueError, RuntimeError):
            pass
        finally:
            # Video and control use separate TLS sockets. A successful stop can
            # close video before the last control receipt arrives.
            if self._stop == "waiting":
                with self._lock:
                    self.close()
            else:
                self.close()

    def _request_keys(self) -> None:
        while not self._closed.is_set():
            key_needed = self._reset.wait(25)
            self._reset.clear()
            if self._closed.is_set():
                return
            try:
                started = time.monotonic()
                reply = self._call("idr" if key_needed else "ping")
                if type(reply.get("access")) is bool:
                    self._hint.info(
                        started, {"active": True, "access": reply["access"]}, owner=self._owner
                    )
            except (OSError, ValueError):
                self.close()
                return

    def _call(self, op: str, *, timeout: float = 4, **kwargs: object) -> dict:
        with self._lock:
            if self._closed.is_set():
                raise ConnectionError("companion disconnected")
            self._seq += 1
            started = time.monotonic()
            try:
                if (
                    op == "manual"
                    and self.compact_pointer
                    # Keep taps on the completion-aware JSON path. On-device paired
                    # trials showed higher click latency with compact tap frames.
                    and kwargs["action"] in ("swipe", "touch")
                ):
                    return pointer_request(
                        self._control, self._seq, started + timeout, kwargs, self._contact
                    )
                return request(self._control, self._seq, op, started + timeout, **kwargs)
            except PermissionError:
                if op in {"snapshot", "applications", "packages", "act"}:
                    self._hint.observe(self._owner, started, False)
                raise
            except (OSError, ValueError):
                self.close()
                raise ConnectionError("companion outcome unknown") from None

    def alive(self) -> bool:
        return not self._closed.is_set()

    def stop_wireless(self) -> None:
        """Explicit desktop revocation of this lease. Never used by close or dispatch."""
        with self._lock:
            if self._closed.is_set():
                raise ConnectionError("companion disconnected")
            if self._stop != "ready":
                raise PermissionError("stop already requested for this lease")
            self._stop = "waiting"
            self._proof = None
            # Old peers return an explicit refusal and may continue mirroring.
            # A lost or malformed receipt is ambiguous. Never reconnect or retry.
            try:
                reply = self._call("stop_wireless", lease=self._lease)
            finally:
                self._stop = "finished"
            self.close()
            if reply.get("stopping") is not True or reply.get("lease") != self._lease:
                raise ConnectionError("companion outcome unknown")

    @property
    def control_status(self) -> ControlStatus:
        """Read without I/O. File permission is independent of this input hint."""
        return self._hint.status(self._owner) if self.alive() else "unknown"

    @property
    def can_control(self) -> bool:
        return self.control_status == "available"

    def snapshot(self) -> dict:
        with self._lock:
            self._proof = None
            self._observation.input_context = None
            self._observation.generation = getattr(self._video, "generation", 0)
            started = time.monotonic()
            data = self._call("snapshot")
            try:
                tree, self._proof = _tree(data, self.logical_width, self.logical_height)
                self._observation.proof = self._proof
                self._observation.input_context = tree.get("input_context")
                self._hint.observe(self._owner, started, self._proof is not None)
            except ValueError:
                self.close()
                raise ConnectionError("invalid companion snapshot") from None
            return tree

    def can_guard_input(self, scene, op: str, args: dict) -> bool:
        """Fail closed on unverified targets, obscured windows, or hidden focus."""
        if not agent_target(scene, op, args):
            return False
        context = getattr(self._observation, "input_context", None)
        if context is None:
            return False
        window, active, focus, imes = context
        if active is not True or any(node["window"] != window for node in scene.nodes):
            return False
        focused = [node for node in scene.nodes if node["focused"]]
        if any(not node["enabled"] for node in focused):
            return False
        return len(focused) == 1 if focus is not None else not focused and not imes

    def wait_change(self, since: int, timeout: float) -> bool:
        integer(since, 0, 2**63 - 1)
        if timeout <= 0:
            return False
        reply = self._call("wait", since=since, ms=min(150, math.ceil(timeout * 1000)))
        return integer(reply.get("revision"), 0, 2**63 - 1) != since

    def packages(self, query: str) -> list[str]:
        if not isinstance(query, str) or len(query) > 100:
            raise ValueError("invalid package query")
        started = time.monotonic()
        names = self._call("packages", query=query).get("packages")
        if not isinstance(names, list) or len(names) > 200:
            raise ValueError("invalid package list")
        result = [_package(name) for name in names]
        self._hint.observe(self._owner, started, True)
        return result

    def applications(self, query: str, *, refresh: bool = False) -> list[dict[str, str]]:
        if not isinstance(query, str) or len(query) > 80:
            raise ValueError("invalid_app_query")
        # Never send the user's search to the phone. Only the local desktop sees the labels.
        started = time.monotonic()
        apps = self._call("applications").get("apps")
        if not isinstance(apps, list) or len(apps) > 1024:
            raise ValueError("invalid launcher list")
        result = launcher_rows(apps, query)
        self._hint.observe(self._owner, started, True)
        return result

    @contextmanager
    def folder_connection(self, deadline: float):
        """Bind a separate, mutually authenticated socket to this precise video session."""
        if not self.alive():
            raise ConnectionError("companion disconnected")
        stop = min(deadline, time.monotonic() + 5)
        with self._peer.connect(stop) as channel:
            request(channel, 1, "directory", stop, lease=self._lease)
            if not self.alive():
                raise ConnectionError("companion disconnected")
            yield channel

    def _arguments(self, op: str, args: dict) -> dict:
        values = _action(op, args, self.width, self.height)
        if op in ("tap", "swipe"):
            for axis, source, target in (
                ("x", self.width, self.logical_width),
                ("y", self.height, self.logical_height),
            ):
                for key in (axis, axis + "2"):
                    if key in values:
                        values[key] = _pixel(values[key], source, target)
        return values

    def _drag(self, args: dict) -> dict:
        phase, key = args.get("phase"), args.get("id")
        if (
            not self.live_drag
            or phase not in ("down", "move", "up")
            or not isinstance(key, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", key)
        ):
            raise ValueError("invalid drag")
        points = self._arguments("swipe" if phase == "down" else "tap", args)
        del points["ms"]
        if phase == "down" and (points["x"], points["y"]) == (points["x2"], points["y2"]):
            raise ValueError("empty drag")
        return dict(points, id=key, phase=phase)

    def cancel_contact(self, key: str) -> None:
        # An old window can only end its own drag. Do not turn cancellation into a tap.
        with self._lock:
            if self._contact is not None and self._contact[0] == key:
                self._observation.proof = self._proof = None
                if not self._closed.is_set() and self._stop == "ready":
                    try:
                        self._call(
                            "manual",
                            action="touch",
                            lease=self._lease,
                            args=dict(id=key, phase="cancel", x=0, y=0),
                        )
                    except PermissionError:
                        # The phone may already have revoked control. Viewing remains valid.
                        pass
                    except (OSError, ValueError):
                        self.close()
                self._contact = None

    def manual_dispatch(self, op: str, args: dict) -> dict:
        """A local pane's live, paired projection. Never called from an Agent lease."""
        with self._lock:
            self._observation.proof = self._proof = None
            values = self._drag(args) if op == "touch" else self._arguments(op, args)
            live = args.get("_live")
            if not callable(live) or live() is not True or self._stop != "ready":
                raise PermissionError("companion action cancelled")
            started = time.monotonic()
            if op == "touch":
                if values["phase"] == "down":
                    if self._contact is not None:
                        raise PermissionError("drag in progress")
                elif self._contact is None or self._contact[0] != values["id"]:
                    raise PermissionError("stale drag")
            finish = self.live_drag and op in ("tap", "swipe")
            options = {"finish": True, "timeout": max(4, values["ms"] / 1000 + 2)} if finish else {}
            result = self._call("manual", action=op, args=values, lease=self._lease, **options)
            if result.get("dispatched") is not True or (
                finish and result.get("completed") is not True
            ):
                raise PermissionError("companion refused input")
            if op == "touch":
                if values["phase"] == "down":
                    self._contact = values["id"], self._seq
                elif values["phase"] == "up":
                    self._contact = None
            self._hint.observe(self._owner, started, True)
            return {"dispatched": True}

    def dispatch(self, op: str, args: dict) -> dict:
        with self._lock:
            proof = getattr(self._observation, "proof", None)
            context = getattr(self._observation, "input_context", None)
            self._observation.proof = None
            self._observation.input_context = None
            if proof is None or proof != self._proof:
                raise PermissionError("a fresh safe observation is required")
            self._proof = None
            if op in ("tap", "swipe", "key", "text") and (
                context is None or context[1] is not True
            ):
                raise InputGuardRejected("screen_protected")
            values = self._arguments(op, args)
            live = args.get("_live")
            try:
                active = live is None or (callable(live) and live() is True)
            except Exception:
                active = False
            if not active or self._observation.generation != getattr(self._video, "generation", 0):
                raise PermissionError("companion action cancelled")
            result = self._call("act", action=op, args=values, proof=proof)
            if result.get("dispatched") is not True:
                raise PermissionError("companion refused input")
            receipt = {"dispatched": True}
            if op == "text" or "verified" in result:
                # Dispatch does not imply that the resulting text and caret
                # were read back. A missing receipt is equally indeterminate.
                receipt["verified"] = result.get("verified") is True
            if result.get("input_route") in ("accessibility", "ime"):
                receipt["input_route"] = result["input_route"]
                if op == "text" and receipt["verified"] and "resized_search" in result:
                    # Optional post-edit evidence. Older clients omit it. A malformed
                    # extension must not turn an already sent action into a retry.
                    try:
                        bounds = _box(
                            result["resized_search"], self.logical_width, self.logical_height
                        )
                    except ValueError:
                        pass
                    else:
                        receipt["resized_search"] = tuple(bounds)
            return receipt

    def close(self) -> None:
        self._closed.set()
        self._hint.release(self._owner)
        self._reset.set()
        disconnect(self._stream)
        disconnect(self._control)
