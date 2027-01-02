# SPDX-License-Identifier: Apache-2.0
"""Multi-device provider and a display-specific endpoint for the common gateway."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
from contextlib import contextmanager
from pathlib import Path
from threading import Lock, local
from typing import Callable

from ..access import Access
from ..safety import Policy, SafetyError
from .adb import SERVER_SHA256, Adb, Device, EngineError, artifact_digest
from .apps import launcher_rows, scrcpy_rows
from .checkup import checkup
from .input import (
    PACKAGE,
    WINDOW_KEYS,
    Controls,
    InputGuardRejected,
    agent_target,
    require_live,
)
from .pairing import Wireless
from .registry import DeviceRegistry, Record
from .scrcpy import Settings, Stream, VideoSink, server_command

_REVISION_BITS = 40


def _snapshot_digest(snapshot: dict) -> bytes:
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, allow_nan=False).encode()).digest()


def _confirmed_input(snapshot: dict) -> bool:
    """Only the guard-capable helper supplies window, active focus and IME evidence."""
    context = snapshot.get("input_context")
    if type(context) is not list or len(context) != 4:
        return False
    window, active, focus, imes = context
    if (
        type(window) is not int
        or window < 0
        or active is not True
        or (focus is not None and type(focus) is not int)
        or type(imes) is not list
        or any(type(ime) is not int or ime < 0 for ime in imes)
    ):
        return False
    focused = 0
    for node in snapshot.get("nodes", ()):
        if not isinstance(node, dict) or node.get("window") != window:
            return False
        if node.get("focused"):
            if not node.get("enabled") or (node.get("editable") and not node.get("inputType")):
                return False
            focused += 1
    return focused == 1 if focus is not None else not focused and not imes


def _contact_digest(snapshot: dict, swipe: bool) -> bytes:
    # Pressing a control may advance the revision. Scrolling changes labels,
    # but never authorizes a new window, focused control, IME or mask.
    bound = {k: v for k, v in snapshot.items() if k not in ("nodes", "revision")}
    bound["nodes"] = [n for n in snapshot["nodes"] if not swipe or n.get("focused")]
    return _snapshot_digest(bound)


def _server_path() -> Path | None:
    if configured := os.environ.get("NAIWA_SCRCPY_SERVER"):
        return Path(configured)
    if program := shutil.which("scrcpy"):
        folder = Path(program).parent
        for path in (
            folder / "scrcpy-server",
            folder / "scrcpy-server-v5.2",
            folder.parent / "share/scrcpy/scrcpy-server",
        ):
            if path.is_file():
                return path
    return None


class _Shared:
    """One UiAutomation process and one write lock per physical phone."""

    def __init__(self, adb: Adb, record: Record, jar: Path | None, factory: Callable):
        self.device = Device(adb, record.entry)
        self.jar = jar
        self.factory = factory
        self._lock = Lock()
        self.write_lock = Lock()
        self._access: Access | None = None
        self._closed = False
        self.users = 0
        self.stopping = False

    def access(self, create: bool) -> Access | None:
        with self._lock:
            if self._closed:
                raise EngineError("access_closed")
            if self._access is None and create and self.jar and self.jar.is_file():
                try:
                    self._access = self.factory(self.device, self.jar)
                except BaseException:
                    self.device.close()
                    raise
            return self._access

    def retire(self, access: Access) -> None:
        with self._lock:
            if access is self._access:
                self._access = None
                access.close()
                self.device.close()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            if self._access is not None:
                self._access.close()
                self._access = None


class Endpoint:
    """A verified display. Agent policy and local approval live above this layer."""

    def __init__(
        self, owner: AndroidProvider, record: Record, shared: _Shared, stream: Stream, server: Path
    ):
        self._owner = owner
        self.record = record
        self._shared = shared
        self.stream = stream
        self._server = server
        self._controls = Controls(stream, record.api)
        self._seen = local()
        self._lifecycle = Lock()
        self._apps_lock = Lock()
        self._apps_until = 0.0
        self._apps: list[dict[str, str]] = []
        self._closed = False
        self._wireless_stopped = False
        self.display = stream.display
        # A presentation hint only. Never substitute this for an empty_virtual
        # attestation, and never start UiAutomation from a desktop status poll.
        self.waiting_for_app = self.display > 0

    @property
    def width(self) -> int:
        return self.stream.shape[0]

    @property
    def height(self) -> int:
        return self.stream.shape[1]

    def alive(self) -> bool:
        return not self._closed and not self._wireless_stopped and self.stream.alive()

    def _ensure(self) -> None:
        if not self.alive():
            raise EngineError("device_disconnected")

    def focus_snapshot(self) -> dict:
        """A desktop-only read of the focused editor without unrelated launcher nodes."""
        try:
            self._seen.focus_only = True
            return self.snapshot()
        finally:
            self._seen.focus_only = False

    def snapshot(self) -> dict:
        """Keep logical coordinates intact. The safety projector maps to video pixels."""
        self._ensure()
        self._seen.generation = None
        self._seen.visual = None
        self._seen.input = None
        width, height, generation = self.stream.shape
        video = getattr(self.stream.sink, "generation", 0)
        restricted = {
            "display": self.display,
            "package": "",
            "width": width,
            "height": height,
            "complete": False,
            "sensitive": True,
            "nodes": [],
            "revision": generation << _REVISION_BITS,
        }
        if self.display and self.record.api == 29:
            return restricted
        access = None
        try:
            access = self._shared.access(create=True)
            if access is None:
                return restricted
            if getattr(self._seen, "focus_only", False):
                snap = access.snapshot(self.display, focus_only=True)
            else:
                snap = access.snapshot(self.display)
        except PermissionError:
            return restricted
        except (OSError, EngineError, EOFError):
            if access:
                self._shared.retire(access)
            return restricted
        self._ensure()
        revision = snap.get("revision")
        if (
            type(revision) is not int
            or not 0 <= revision < 1 << _REVISION_BITS
            or type(snap.get("display")) is not int
            or snap.get("display") != self.display
            or self.stream.shape[2] != generation
            or video != getattr(self.stream.sink, "generation", 0)
        ):
            return restricted
        result = {**snap, "revision": (generation << _REVISION_BITS) | revision}
        if snap.get("complete") is True and snap.get("sensitive") is False:
            if self.display > 0 and not snap.get("stale"):
                if snap.get("package"):
                    self.waiting_for_app = False
                elif snap.get("empty_virtual") is True:
                    self.waiting_for_app = True
            self._seen.generation = generation
            self._seen.video = video
            if not getattr(self._seen, "focus_only", False) and _confirmed_input(snap):
                # Retain no raw labels, editor values or nodes between reads.
                self._seen.input = access, _snapshot_digest(snap)
            if (
                self.display == 0
                and snap.get("visual_verified") is True
                and snap.get("nodes") == []
                and not any(snap.get(key) for key in ("masks", "ime", "cached", "frame"))
                and type(snap.get("window")) is int
                and 0 <= snap["window"] < 2**31
                and type(snap.get("package")) is str
                and PACKAGE.fullmatch(snap["package"])
            ):
                request = (0, revision, snap["window"], snap["package"])
                self._seen.visual = (
                    result,
                    _snapshot_digest(result),
                    access,
                    generation,
                    video,
                    request,
                )
        return result

    def visual_frame(self, snapshot: dict) -> bytes:
        """One local-only visual grant for this thread's last verified empty tree."""
        self._ensure()
        proof = getattr(self._seen, "visual", None)
        self._seen.visual = None
        if not proof or snapshot is not proof[0] or _snapshot_digest(snapshot) != proof[1]:
            raise PermissionError("visual_capture_unverified")
        _, _, access, generation, video, request = proof

        def current():
            return (
                self.alive()
                and self.display == 0
                and generation == self.stream.shape[2]
                and video == getattr(self.stream.sink, "generation", 0)
                and self._shared.access(create=False) is access
                and getattr(self._seen, "generation", None) == generation
            )

        if not current():
            raise PermissionError("visual_capture_unverified")
        try:
            # The low 40 bits are the exact unmodified platform revision.
            jpeg = access.visual_frame(*request)
        except (ConnectionError, EOFError):
            self._shared.retire(access)
            raise PermissionError("visual_capture_unverified") from None
        if not current() or _snapshot_digest(snapshot) != proof[1]:
            raise PermissionError("visual_capture_unverified")
        return jpeg

    def wait_change(self, since: int, timeout: float) -> bool:
        self._ensure()
        self._seen.visual = None
        if type(since) is not int or since < 0 or timeout <= 0:
            return False
        generation, revision = divmod(since, 1 << _REVISION_BITS)
        if self.stream.shape[2] != generation:
            return True
        access = self._shared.access(create=False)
        if access is None:
            return self.stream.interrupted(min(timeout, 0.15))
        try:
            changed = access.wait_change(revision, timeout)
        except (ConnectionError, EOFError):
            self._shared.retire(access)
            return True
        return changed or self.stream.shape[2] != generation

    def _installed(self) -> set[str]:
        output = self.stream.device.shell("pm list packages")
        return {
            line[8:]
            for line in output.splitlines()
            if line.startswith("package:") and PACKAGE.fullmatch(line[8:])
        }

    def _labels(
        self, installed: set[str] | None = None, *, refresh: bool = False
    ) -> list[dict[str, str]]:
        with self._apps_lock:
            self._ensure()
            if self._shared.stopping:
                raise EngineError("device_disconnected")
            if refresh:
                # A failed explicit reload must not silently restore stale labels.
                self._apps_until = 0
                self._apps = []
            if time.monotonic() >= self._apps_until:
                if installed is None:
                    installed = self._installed()
                device = self.stream.device
                path = device.stage(self._server, "scrcpy")
                try:
                    raw = device.shell(
                        server_command(path, "list_apps=true cleanup=true"), timeout=12
                    )
                finally:
                    device.remove(path)
                self._ensure()
                self._apps = scrcpy_rows(raw, installed)
                self._apps_until = time.monotonic() + 15
            return self._apps

    def applications(self, query: str, *, refresh: bool = False) -> list[dict[str, str]]:
        """Desktop only. Never interpolate the query or label into shell commands."""
        if not isinstance(query, str) or len(query) > 80:
            raise ValueError("invalid_app_query")
        return launcher_rows(self._labels(refresh=refresh), query)

    @contextmanager
    def folder_connection(self, deadline: float):
        """Short-lived, address-bound ADB stream. No user path or text in the command."""
        self._ensure()
        if self._shared.jar is None:
            raise PermissionError("file helper missing")
        device = self.stream.device
        path = device.stage(self._shared.jar, "access")
        try:
            self._ensure()
            if not re.fullmatch(r"/data/local/tmp/naiwa-access-[0-9a-f]{24}\.jar", path):
                raise EngineError("invalid_helper_location")
            if time.monotonic() >= deadline:
                raise TimeoutError("file helper unavailable")
            service = f"exec:CLASSPATH={path} app_process / io.naiwa.access.FolderService"
            with device.open_service(service, timeout=5.0) as channel:
                self._ensure()
                yield channel
        finally:
            device.remove(path)

    def packages(self, query: str) -> list[str]:
        self._ensure()
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 80:
            raise ValueError("invalid_app_query")
        needle = query.strip().casefold()
        installed = self._installed()
        matches = {package for package in installed if needle in package.casefold()}
        if not matches:
            matches = {
                app["package"]
                for app in self._labels(installed)
                if app["package"] in installed and needle in app["name"].casefold()
            }
        self._ensure()
        return sorted(matches)[:32]

    def can_guard_input(self, scene, op, args):
        """Avoid requesting approval if the observed target cannot be reverified."""
        return bool(getattr(self._seen, "input", None)) and agent_target(scene, op, args)

    def _input_guard(self, proof, op, args, generation):
        """Obtain fresh Android evidence inside tx, before each Agent packet."""
        policy = Policy()
        width, height, _ = self.stream.shape
        video = self._seen.video
        needs_focus = op == "key" and args.get("name") not in WINDOW_KEYS
        contact = None

        def guard(x, y, first):
            nonlocal contact
            if not proof:
                return False
            access, digest = proof
            point = {} if x is None else dict(x=x, y=y, width=width, height=height)
            try:
                if self._shared.access(create=False) is not access:
                    return False
                fresh = access.input_guard(self.display, needs_focus=needs_focus, **point)
                if not _confirmed_input(fresh) or (first and _snapshot_digest(fresh) != digest):
                    return False
                # Reapply the same raw-label, web password and shuffled PIN-pad
                # redline to the live sample, including during a scrolling swipe.
                scene = policy.agent_scene(
                    fresh, display=self.display, width=width, height=height, strict=False
                )
                if not agent_target(scene, op, args):
                    return False
                risk = policy.classify(scene, op, args, strict=False)
                if op != "key":
                    current = risk, _contact_digest(fresh, op == "swipe")
                    if not first and contact != current:
                        return False
                    contact = current
                return (
                    self._shared.access(create=False) is access
                    and self.stream.shape == (width, height, generation)
                    and getattr(self.stream.sink, "generation", 0) == video
                    and self.alive()
                )
            except (ConnectionError, EOFError):
                self._shared.retire(access)
                return False
            except (
                OSError,
                EngineError,
                SafetyError,
                AttributeError,
                KeyError,
                TypeError,
                ValueError,
            ):
                return False

        return guard

    def dispatch(self, op: str, args: dict) -> dict:
        """The preceding verified observation authorizes at most one low-level operation."""
        return self._dispatch(op, args, manual=False)

    def _dispatch(self, op: str, args: dict, *, manual: bool) -> dict:
        with self._shared.write_lock:
            self._ensure()
            generation = getattr(self._seen, "generation", None)
            proof = getattr(self._seen, "input", None)
            self._seen.input = None
            self._seen.generation = None
            self._seen.visual = None
            if generation != self.stream.shape[2] or self._seen.video != getattr(
                self.stream.sink, "generation", 0
            ):
                raise PermissionError("fresh_observation_required")
            live = args.get("_live")
            require_live(live)
            guard = None
            if not manual:
                if op in {"shortcut", "power", "touch"}:
                    raise PermissionError("owner_only")
                if op in {"tap", "key", "swipe"}:
                    guard = self._input_guard(proof, op, args, generation)
            if op == "text":
                access = self._shared.access(create=False)
                if not access:
                    raise PermissionError("unicode_input_unavailable")
                if not manual and (not proof or proof[0] is not access):
                    raise InputGuardRejected("screen_protected")
                try:
                    require_live(live)
                    text, mode = args.get("text"), args.get("mode", "insert")
                    if manual and self.record.entry.route == "usb" and self.display != 0:
                        return access.text(self.display, text, mode, owner=True)
                    return access.text(self.display, text, mode)
                except (ConnectionError, EOFError):
                    self._shared.retire(access)
                    raise EngineError("edit_outcome_unknown") from None
            if op == "launch":
                route = self._controls.launch(args.get("package"), generation, live)
            elif op == "shortcut":
                route = self._controls.shortcut(args.get("name"), generation, live)
            elif op == "power":
                route = self._controls.power(args.get("on"), generation, live)
            elif op == "touch":
                route = self._controls.contact(args, generation, live)
            elif op == "key":
                route = self._controls.key(args.get("name"), generation, live, guard=guard)
            elif op in {"tap", "swipe"}:
                route = self._controls.gesture(args, op == "swipe", generation, live, guard=guard)
            else:
                raise ValueError("unsupported_operation")
            return {"dispatched": True, "input_route": route}

    @staticmethod
    def direct_text(text: str) -> bool:
        return text.isascii() and text.isprintable() and 0 < len(text) <= 300

    def _owner_text(self, args: dict) -> dict:
        """Send a manual insertion once, without an Accessibility completeness gate."""
        live, text = args["_live"], args["text"]
        generation = self.stream.shape[2]
        self._seen.generation = self._seen.visual = None
        require_live(live)
        if self.direct_text(text):
            # Physical keyboard input does not require an editor or the Companion.
            payload = text.encode("ascii")
            with self.stream.tx:
                require_live(live)
                self.stream.send(b"\x01" + len(payload).to_bytes(4, "big") + payload, generation)
            return {"dispatched": True, "input_route": "scrcpy"}
        # A bound burst must still point at the editor verified after UP.
        # Unbound custom editors can have an InputConnection but no UI tree.
        focus = self.focus_snapshot()
        expected = args.get("_editor_session")
        if expected is not None and focus.get("editor_session") != expected:
            self._seen.generation = None
            raise PermissionError("target_changed")
        access = self._shared.access(create=False)
        fallback = None
        if access and self._seen.generation == generation:
            try:
                require_live(live)
                result = access.text(0, text, "insert", owner=True)
                if result["dispatched"]:
                    return result
                fallback = result["fallback"]
            except PermissionError as exc:
                if str(exc) != "fresh_focus_required":
                    raise
                if expected is not None:
                    raise PermissionError("target_changed") from None
            except (ConnectionError, EOFError):
                self._shared.retire(access)
                raise EngineError("edit_outcome_unknown") from None
            finally:
                self._seen.generation = None
        device = self.stream.device
        if not access or device.entry != self.record.entry or device.entry.route != "usb":
            raise PermissionError("owner_keyboard_required")
        metadata = device.shell("cmd package list packages -U io.naiwa.companion", timeout=2)
        uids = re.findall(r"(?m)^package:io\.naiwa\.companion uid:(\d+)$", metadata)
        if len(uids) != 1:
            raise PermissionError("owner_keyboard_required")
        require_live(live)
        if generation != self.stream.shape[2] or access is not self._shared.access(create=False):
            raise EngineError("stale_video_session")
        try:
            access.owner_insert(int(uids[0]), text, fallback=fallback)
        except (ConnectionError, EOFError):
            self._shared.retire(access)
            raise EngineError("edit_outcome_unknown") from None
        return {"dispatched": True, "input_route": "owner_ime"}

    def manual_dispatch(self, op: str, args: dict) -> dict:
        """Local pane only. Bind one write to its live video, never to an OEM UI tree."""
        self._ensure()
        if not callable(args.get("_live")):
            raise PermissionError("manual_frame_required")
        # Not a flag in the control payload. Only Desktop has this entry point.
        if (
            op == "text"
            and args.get("mode", "insert") == "insert"
            and self.record.entry.route == "usb"
            and (self.display == 0 or self.direct_text(args["text"]))
        ):
            with self._shared.write_lock:
                return self._owner_text(args)
        self._seen.generation = self.stream.shape[2]
        self._seen.video = getattr(self.stream.sink, "generation", 0)
        try:
            return self._dispatch(op, args, manual=True)
        finally:
            self._seen.generation = None

    def foreground_on_display(self, package: str) -> bool:
        """Confirm the top activity on this display if UiAutomation is unavailable."""
        self._ensure()
        if self.display <= 0 or not PACKAGE.fullmatch(package):
            return False
        try:
            tasks = self.stream.device.shell("cmd activity stack list", timeout=1.0)
        except EngineError as exc:
            if str(exc) != "adb_request_failed":
                raise
            tasks = ""
        active = False
        for line in tasks.splitlines():
            if re.match(r"^\s*(?:RootTask|Stack)\b", line):
                active = bool(re.search(rf"\bdisplayId={self.display}\b", line))
                active &= "visible=false" not in line
            if (
                active
                and "visible=false" not in line
                and re.search(
                    r"\btopActivity=(?:ComponentInfo\{)?" + re.escape(package) + r"/", line
                )
            ):
                return True
        if not re.search(r"\bdisplayId=" + str(self.display) + r"\b", tasks):
            rows = self.stream.device.shell(
                "dumpsys activity activities | grep -E 'Display #[0-9]+|ResumedActivity|topResumedActivity'",
                timeout=1.0,
            )
            for row in rows.splitlines():
                if match := re.match(r"\s*Display #([0-9]{1,10})\b", row):
                    active = int(match[1]) == self.display
                elif active and re.match(
                    r"\s*(?:mResumedActivity|topResumedActivity)[:=]\s*ActivityRecord\{"
                    r"[^}]*\bu\d+\s+" + re.escape(package) + "/",
                    row,
                ):
                    return True
        return False

    def stop_wireless(self) -> None:
        """Stop one confirmed wireless transport. Never change a phone setting."""
        owner, shared, record = self._owner, self._shared, self.record
        with self._lifecycle, shared.write_lock, owner._lock:
            with owner._pool_lock:
                if (
                    record.entry.route != "wifi"
                    or not self.alive()
                    or owner._closed
                    or self not in owner._active
                    or owner._pool.get(record.physical) is not shared
                    or shared.users != 1
                    or shared.stopping
                    or shared.device.entry != record.entry
                    or self.stream.device.entry != record.entry
                    or (record.guid and owner._guids.get(record.device, record.guid) != record.guid)
                ):
                    raise EngineError("wireless_stop_unverified")
                shared.stopping = True

            def prepare():
                # Remove only this session's tracked temporary helpers while
                # the original, revalidated transport can still reach them.
                if self._apps_lock.locked() or not self.alive():
                    raise EngineError("wireless_stop_unverified")
                self.stream.device.close()
                shared.device.close()

            def commit():
                if not self.alive() or owner._closed:
                    raise EngineError("wireless_stop_unverified")
                # Even an uncertain reply consumes the one-shot intent. The
                # caller must release its pane rather than reconnect or retry.
                owner._guids.pop(record.device, None)
                self._wireless_stopped = True

            try:
                owner.registry._stop_wireless(record, prepare, commit)
            finally:
                if not self._wireless_stopped:
                    with owner._pool_lock:
                        shared.stopping = False

    def close(self):
        with self._lifecycle:
            if self._closed:
                return
            self._closed = True
        self.stream.close()
        self._apps = []
        self._owner._release(self.record, self._shared, self)
        self.stream.device.close()


class AndroidProvider(Wireless):
    """Physical device access is opt-in. Constructing the provider performs no I/O on ADB."""

    def __init__(
        self,
        adb: str = "adb",
        server: Path | None = None,
        access_jar: Path | None = None,
        *,
        transport: Adb | None = None,
        access_factory: Callable = Access,
    ):
        super().__init__(DeviceRegistry(transport or Adb(adb)))
        self.server = Path(server) if server is not None else _server_path()
        self.access_jar = (
            Path(access_jar)
            if access_jar is not None
            else Path(__file__).resolve().parents[1] / "data/naiwa-access.jar"
        )
        self._access_factory = access_factory
        self._pool_lock = Lock()
        self._pool: dict[str, _Shared] = {}
        self._active: set[Endpoint] = set()
        self._closed = False

    def list_devices(self) -> list[dict]:
        return self.registry.refresh()

    def _resolve(self, device: str, *, recover: bool = False) -> Record:
        if self._closed:
            raise EngineError("provider_closed")
        current = self.registry.refresh()
        ready = any(row["device"] == device and row["state"] == "device" for row in current)
        if recover and not ready and device.startswith("wifi-"):
            self.reconnect(device)
        return self.registry.resolve(device)

    def checkup(self, device: str, virtual: bool = True) -> dict:
        record = self._resolve(device)
        with self._pool_lock:
            active = next(
                (
                    ep
                    for ep in self._active
                    if ep.record.entry == record.entry
                    and bool(ep.display) == virtual
                    and ep.alive()
                ),
                None,
            )
        return checkup(self._adb, record, virtual, self.server, self.access_jar, active)

    def _acquire(self, record: Record) -> _Shared:
        with self._pool_lock:
            if self._closed:
                raise EngineError("provider_closed")
            shared = self._pool.get(record.physical)
            if not shared:
                shared = _Shared(self._adb, record, self.access_jar, self._access_factory)
                self._pool[record.physical] = shared
            elif shared.device.entry != record.entry:
                raise EngineError("close_previous_route_first")
            elif shared.stopping:
                raise EngineError("device_disconnected")
            shared.users += 1
            return shared

    def _release(self, record: Record, shared: _Shared, endpoint: Endpoint | None):
        with self._pool_lock:
            if endpoint:
                self._active.discard(endpoint)
            shared.users -= 1
            if shared.users:
                return
            self._pool.pop(record.physical, None)
            shared.close()
        shared.device.close()

    def open(
        self, device: str, virtual: bool, profile: str, codec: str, fps: int, video: VideoSink
    ) -> Endpoint:
        settings = Settings(virtual, profile, codec, fps)
        if self.server is None:
            raise EngineError("scrcpy_5_2_server_required")
        if artifact_digest(self.server) != SERVER_SHA256:
            raise EngineError("scrcpy_5_2_checksum_mismatch")
        record = self._resolve(device, recover=True)
        target = Device(self._adb, record.entry)
        stream = Stream(target, record, settings, video)
        shared = self._acquire(record)
        try:
            stream.start(self.server)
            endpoint = Endpoint(self, record, shared, stream, self.server)
            with self._pool_lock:
                if self._closed:
                    raise EngineError("provider_closed")
                self._active.add(endpoint)
            self._remember(record)
            return endpoint
        except BaseException:
            stream.close()
            self._release(record, shared, None)
            target.close()
            raise

    def close(self):
        with self._pool_lock:
            self._closed = True
            endpoints = tuple(self._active)
        for endpoint in endpoints:
            endpoint.close()
