# SPDX-License-Identifier: Apache-2.0
"""Loopback only. A fake adb and a framed UiAutomation process exercise the real endpoint."""

from __future__ import annotations

import base64
import hashlib
import importlib
import json
import re
import select
import socket
import struct
import threading
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

import pytest

from naiwa.engine import Adb, AndroidProvider, EngineError
from naiwa.engine.adb import receive, shutdown
from naiwa.engine.input import _check_launch
from naiwa.engine.scrcpy import session_size
from naiwa.video import VideoHub

_CODES = {
    "h264": (b"\0\0\0\1\x67fixture\0\0\0\1\x68fixture", b"\0\0\0\1\x65fixture"),
    "h265": (b"\0\0\0\1\x40\x01a\0\0\0\1\x42\x01b\0\0\0\1\x44\x01c", b"\0\0\0\1\x26\x01d"),
}


def session(width=720, height=1440, resized=False):
    return struct.pack(">III", 0x80000000 + int(resized), width, height)


def packet(flags, data):
    return struct.pack(">QI", flags, len(data)) + data


def frame(codec="h264", pts=401):
    config, key = _CODES[codec]
    return packet(1 << 62, config) + packet((1 << 61) | pts, key)


class Lab(Adb):
    def __init__(self):
        self.devices = "phoneA device usb:fake transport_id:1"
        self.calls = []
        self.files = {}
        self.channels = {}
        self.commands = []
        self.received = []
        self.workers = []
        self.sockets = []
        self.lock = threading.Lock()
        self.api = 35
        self.dummy = b"\0"
        self.video_codec = None
        self.first_session = session()
        self.control_failure = False
        self.refuse = False
        self.sensitive = False
        self.visual_jpeg = None
        self.online = True
        self.revision = 7
        self.node = {
            "box": [0, 100, 300, 200],
            "id": "field",
            "enabled": True,
            "editable": True,
            "focused": True,
            "text": "",
            "window": 1,
            "class": "android.widget.EditText",
            "inputType": 1,
        }
        self.read_hook = None
        self.edit_lost = False
        self.edit_verified = True
        self.access_count = 0
        self.access_errors = []
        self.ud = False
        self.registered = None
        self.tasks = (
            "RootTask id=1 bounds=[0,0][1080,2160] displayId=0 userId=0\n"
            "  taskId=1: org.example.notes/.Main bounds=[0,0][1080,2160] userId=0\n"
            "Stack id=42 bounds=[0,0][1080,2160] displayId=42 userId=0\n"
            "  taskId=42: org.example.calendar/.Main bounds=[0,0][1080,2160] userId=0\n"
        )

    def run(self, *args, stdin=None, timeout=1):
        self.calls.append(args)
        if args == ("devices", "-l"):
            return self.devices if self.online else ""
        assert args[0] == "-t"
        if args[2] == "push":
            assert args[4].startswith("/data/local/tmp/naiwa-")
            self.files[args[4]] = hashlib.sha256(Path(args[3]).read_bytes()).hexdigest()
            return ""
        assert args[2] == "shell"
        command = args[3]
        if command.startswith("sha256sum "):
            path = command.split()[1]
            return self.files[path] + "  " + path
        if command.startswith("rm -f "):
            del self.files[command.split()[2]]
            return ""
        if "wm size" in command:
            identity = "sample-main" if args[1] != "3" else "sample-other"
            return (
                f"ro.serialno={identity}\nro.build.version.sdk={self.api}\n"
                "ro.product.brand=OnePlus\nPhysical size: 1080x2160\nPhysical density: 360"
            )
        if "list_encoders=true" in command:
            return "List of video encoders:\n --video-codec=h264 --video-encoder=fixture (hw)"
        if "list_apps=true" in command:
            return "List of apps:\n - 日历              org.example.calendar\n * 其他   org.example.invalid\n"
        if command == "pm list packages":
            return "package:org.example.calendar\npackage:org.example.notes\npackage:invalid;bad"
        if command == "cmd activity stack list":
            return self.tasks
        if "android.permission.INJECT_EVENTS" in command:
            return "android.permission.INJECT_EVENTS: granted=true"
        if command == "test -w /dev/uhid && echo ready":
            return "ready" if self.ud else ""
        if command.startswith("dumpsys input | grep -A 20 -F "):
            uid = next(reversed(self.channels))
            return f"Device 8: NaiWa-{uid}\n  AssociatedDisplayId: {self.registered}\n"
        raise AssertionError("unsupported test command")

    def open_service(self, transport, service, timeout):
        assert transport in {1, 2, 3}
        client, peer = socket.socketpair()
        self.sockets += [client, peer]
        client.settimeout(timeout)
        peer.settimeout(3)
        if service.startswith("exec:"):
            self.access_count += 1
            assert service.endswith("app_process / io.naiwa.access.Main")
            thread = threading.Thread(target=self._access, args=(peer,), daemon=True)
            self.workers.append(thread)
            thread.start()
            return client
        if service.startswith("shell:"):
            assert "com.genymobile.scrcpy.Server 5.2 " in service
            uid = re.search(r" scid=([0-7][0-9a-f]{7}) ", service)[1]
            with self.lock:
                self.commands.append(service)
                self.channels[uid] = {
                    "log": peer,
                    "codec": re.search("video_codec=(h26[45])", service)[1],
                }
            if "new_display=" in service:
                peer.sendall(b"[server] INFO: Device: [test] New display: 20x80/80 (id=101)\n")
                peer.sendall(b"[server] INFO: New display: 1080x2160/360 (id=42)\n")
            return client
        assert service.startswith("localabstract:scrcpy_")
        group = self.channels[service.split("_")[-1]]
        if "video" not in group:
            if self.refuse:
                self.refuse = False
                shutdown(client)
                shutdown(peer)
                raise EngineError("adb_service_unavailable")
            group["video"] = peer
            peer.sendall(self.dummy)
        else:
            if self.control_failure:
                shutdown(client)
                shutdown(peer)
                raise EngineError("adb_stream_lost")
            group["control"] = peer
            # Upstream waits for the second socket before sending stream metadata.
            group["video"].sendall(
                (self.video_codec or group["codec"]).encode() + self.first_session
            )
        return client

    def _access(self, peer):
        try:
            while True:
                size = int.from_bytes(receive(peer, 4), "big")
                req = json.loads(receive(peer, size))
                self.received.append(req)
                display = req.get("display")
                response = {"id": req["id"], "ok": True, "display": display}
                if req["op"] == "wait":
                    response["changed"] = self.revision != req["revision"]
                elif req["op"] in {"observe", "input_guard"}:
                    if req["op"] == "observe":
                        response["editor"] = "opaque-editor"
                    else:
                        response["verified"] = True
                    response["snapshot"] = {
                        "display": display,
                        "width": 1080,
                        "height": 2160,
                        "sensitive": self.sensitive,
                        "complete": True,
                        "revision": self.revision,
                        "package": "org.example.calendar",
                        "nodes": [self.node.copy()],
                        "input_context": [1, True, 12 if self.node["focused"] else None, []],
                    }
                    if self.read_hook:
                        self.read_hook(req, response)
                    if self.visual_jpeg is not None:
                        response.pop("editor")
                        response["snapshot"].update(
                            nodes=[], window=17, visual_verified=True, masks=[]
                        )
                elif req["op"] == "frame":
                    assert req["display"] == 0 and req["window"] == 17
                    assert req["revision"] == self.revision
                    assert req["package"] == "org.example.calendar"
                    response["frame"] = base64.b64encode(self.visual_jpeg).decode()
                elif req["op"] == "edit":
                    if self.edit_lost:
                        shutdown(peer)
                        return
                    assert req["editor"] == "opaque-editor"
                    response.update(dispatched=True, verified=self.edit_verified)
                else:
                    raise AssertionError("unexpected helper operation")
                payload = json.dumps(response).encode()
                peer.sendall(struct.pack(">I", len(payload)) + payload)
        except (OSError, EOFError):
            pass
        except BaseException as exc:
            self.access_errors.append(exc)

    def peers(self, ep):
        return self.channels[ep.stream.identifier]

    def stop(self):
        for sock in self.sockets:
            shutdown(sock)
        for worker in self.workers:
            worker.join(1)
            assert not worker.is_alive()
        assert not self.access_errors


@pytest.fixture
def lab(tmp_path, monkeypatch):
    transport = Lab()
    server = tmp_path / "scrcpy-server"
    access = tmp_path / "access.jar"
    server.write_bytes(b"synthetic video server")
    access.write_bytes(b"synthetic helper")
    digest = hashlib.sha256(server.read_bytes()).hexdigest()
    for module in ("adb", "provider", "checkup"):
        monkeypatch.setattr(
            importlib.import_module("naiwa.engine." + module), "SERVER_SHA256", digest
        )
    owner = AndroidProvider(transport=transport, server=server, access_jar=access)
    alias = owner.list_devices()[0]["device"]
    try:
        yield owner, alias, transport
    finally:
        owner.close()
        transport.stop()
        assert not transport.files


@pytest.mark.parametrize("codec", ["h264", "h265"])
def test_stream_receives_config_key_reset_rotation_and_stale_input(lab, codec):
    owner, alias, bus = lab
    bus.refuse = True
    video = VideoHub()
    pending = threading.Event()
    sub = video.subscribe(pending.set)
    endpoint = owner.open(alias, True, "balanced", codec, 120, video)
    assert (endpoint.display, endpoint.width, endpoint.height) == (42, 720, 1440)
    peer = bus.peers(endpoint)
    assert "new_display=1080x2160/360" in bus.commands[0]
    assert "max_fps=120" in bus.commands[0] and "audio=false" in bus.commands[0]
    assert "tunnel_forward=true" in bus.commands[0] and "send_device_meta=false" in bus.commands[0]
    # Device-to-host UHID output, ack, and a stray disabled clipboard packet are drained.
    peer["control"].sendall(b"\2\0\1\0\2ab" + b"\1" + bytes(8) + b"\0\0\0\0\3abc")
    peer["video"].sendall(frame(codec))
    assert pending.wait(2)
    candidate, reset = sub.take()
    assert candidate.pts == 401 and candidate.key and reset
    assert candidate.payload == b"".join(_CODES[codec])
    assert sub.ack(candidate.generation, candidate.sequence)
    pending.clear()
    endpoint.stream.request_reset()
    assert receive(peer["control"], 1) == b"\x11"
    snap = endpoint.snapshot()
    assert snap["width"] == 1080 and snap["height"] == 2160
    assert not endpoint.wait_change(snap["revision"], 0.015)
    assert bus.received[-1]["revision"] == bus.revision
    # A second session on the same service resets configuration and revokes the old observation.
    peer["video"].sendall(session(1440, 720, True) + frame(codec, 700))
    assert pending.wait(2)
    viewed, reset = sub.take()
    assert reset and viewed.width == 1440 and viewed.generation > candidate.generation
    assert endpoint.wait_change(snap["revision"], 0.01)
    with pytest.raises(PermissionError, match="fresh_observation"):
        endpoint.dispatch("tap", {"width": 720, "height": 1440, "x": 40, "y": 50})
    assert not select.select([peer["control"]], [], [], 0)[0]
    endpoint.close()
    endpoint.close()
    assert not endpoint.alive()
    sub.close()
    video.close()


def test_usb_unverified_chinese_input_is_reported_once(lab):
    owner, alias, bus = lab
    bus.edit_verified = False
    video = VideoHub()
    endpoint = owner.open(alias, False, "balanced", "h264", 60, video)
    try:
        endpoint.snapshot()
        assert endpoint.dispatch("text", {"text": "主屏选词🙂"}) == {
            "dispatched": True,
            "verified": False,
            "input_route": "accessibility",
        }
        with pytest.raises(PermissionError, match="fresh_observation"):
            endpoint.dispatch("text", {"text": "主屏选词🙂"})
        edits = [req for req in bus.received if req["op"] == "edit"]
        assert len(edits) == 1 and edits[0]["display"] == 0 and edits[0]["text"] == "主屏选词🙂"
    finally:
        endpoint.close()
        video.close()


def test_launcher_explicit_refresh_replaces_cache_and_invalidates_failed_scan(lab, monkeypatch):
    owner, alias, bus = lab
    ep = owner.open(alias, False, "quick", "h264", 60, VideoHub())
    shell = bus.run
    labels = iter(["日历", "Calendar+（工作）", None, "日程"])

    def read(*args, **kwargs):
        if "list_apps=true" in args[-1]:
            label = next(labels)
            if label is None:
                raise TimeoutError
            return f"List of apps:\n - {label}      org.example.calendar\n"
        return shell(*args, **kwargs)

    monkeypatch.setattr(bus, "run", read)
    try:
        assert ep.applications("")[0]["name"] == "日历"
        assert not ep.applications("（工作）")
        assert ep.applications("（工作）", refresh=True)[0]["name"] == "Calendar+（工作）"
        assert not ep.applications("日历")
        with pytest.raises(TimeoutError):
            ep.applications("", refresh=True)
        assert ep.applications("")[0]["name"] == "日程"
        assert not ep.applications("（工作）")
        assert all("（工作）" not in str(args) for args in bus.calls)
    finally:
        ep.close()


def test_access_sharing_chinese_edits_package_lookup_and_no_replay(lab):
    owner, alias, bus = lab
    a = owner.open(alias, True, "quick", "h264", 60, VideoHub())
    b = owner.open(alias, False, "quick", "h264", 60, VideoHub())
    assert a.display == 42 and b.display == 0
    assert "display_id=0" in bus.commands[1] and "new_display" not in bus.commands[1]
    assert a.snapshot()["display"] == 42
    assert b.snapshot()["display"] == 0
    assert bus.access_count == 1
    phrase = "中文、Emoji 🥭\nRésumé"
    # A newer observation on another display invalidates the helper's edit ticket.
    with pytest.raises(PermissionError, match="fresh_focus"):
        a.dispatch("text", {"text": phrase})
    a.snapshot()
    assert a.dispatch("text", {"text": phrase, "mode": "replace"}) == {
        "dispatched": True,
        "verified": True,
        "input_route": "accessibility",
    }
    assert bus.received[-1]["text"] == phrase and bus.received[-1]["display"] == 42
    with pytest.raises(PermissionError, match="fresh_observation"):
        a.dispatch("text", {"text": phrase})
    assert a.packages("日历") == ["org.example.calendar"]
    assert a.packages("notes") == ["org.example.notes"]
    apps = [{"name": "日历", "package": "org.example.calendar"}]
    assert a.applications("") == a.applications("日历") == a.applications("CALENDAR") == apps
    assert a.applications("notes") == []
    assert sum("list_apps" in args[-1] for args in bus.calls) == 1
    assert a.packages("x;rejected") == []
    assert all(
        "日历" not in str(args) and phrase not in str(args) and "x;rejected" not in str(args)
        for args in bus.calls
    )
    a.close()
    b.snapshot()
    assert bus.access_count == 1
    bus.edit_lost = True
    with pytest.raises(EngineError, match="edit_outcome_unknown"):
        b.dispatch("text", {"text": phrase})
    assert len([req for req in bus.received if req["op"] == "edit"]) == 2
    b.snapshot()
    assert bus.access_count == 2
    assert len([req for req in bus.received if req["op"] == "edit"]) == 2


@pytest.mark.parametrize("api", [29, 35])
def test_unavailable_tree_still_allows_mirroring_but_never_writes(lab, api):
    owner, alias, bus = lab
    bus.api = api
    if api != 29:
        owner.access_jar = None
    ep = owner.open(alias, True, "lite", "h264", 60, VideoHub())
    snap = ep.snapshot()
    assert ep.alive() and snap["sensitive"] and not snap["complete"] and not snap["nodes"]
    with pytest.raises(PermissionError):
        ep.dispatch("key", {"name": "enter"})
    assert bus.access_count == 0
    assert not select.select([bus.peers(ep)["control"]], [], [], 0)[0]


def test_guarded_launch_and_scoped_injection_wire_format(lab):
    owner, alias, bus = lab
    bus.api = 33
    ep = owner.open(alias, True, "lite", "h264", 60, VideoHub())
    control = bus.peers(ep)["control"]
    ep.snapshot()
    with pytest.raises(PermissionError, match="package_active_on_another_display"):
        ep.dispatch("launch", {"package": "org.example.notes"})
    ep.snapshot()
    with pytest.raises(ValueError):
        ep.dispatch("launch", {"package": "+org.example.calendar"})
    assert not select.select([control], [], [], 0)[0]
    ep.snapshot()
    package = "org.example.calendar"
    assert ep.dispatch("launch", {"package": package})["dispatched"]
    assert receive(control, 2 + len(package)) == bytes((16, len(package))) + package.encode()
    ep.snapshot()
    assert ep.dispatch("key", {"name": "enter"})["input_route"] == "sdk"
    assert receive(control, 28) == struct.pack(">BBIIIBBIII", 0, 0, 66, 0, 0, 0, 1, 66, 0, 0)
    bus.node.update(box=[0, 0, 1080, 2160], scrollable=True)
    ep.snapshot()
    params = {"width": 720, "height": 1440, "x": 350, "y": 140, "ms": 10}
    ep.dispatch("tap", params)
    down, up = [struct.unpack(">BBqiiHHHII", receive(control, 32)) for _ in range(2)]
    assert down == (2, 0, -2, 350, 140, 720, 1440, 65535, 0, 0)
    assert up == (2, 1, -2, 350, 140, 720, 1440, 0, 0, 0)
    ep.snapshot()
    ep.dispatch("swipe", {**params, "x2": 1, "y2": 100, "ms": 20})
    gesture = [struct.unpack(">BBqiiHHHII", receive(control, 32)) for _ in range(4)]
    assert [part[1] for part in gesture] == [0, 2, 2, 1]
    assert gesture[-1][3:5] == (1, 100)
    for invalid in ({"x": -1}, {"width": 1080}, {"x": True}, {"ms": 0}, {"y": 1440}):
        ep.snapshot()
        with pytest.raises((ValueError, EngineError)):
            ep.dispatch("tap", {**params, **invalid})
    assert not select.select([control], [], [], 0)[0]
    bus.sensitive = True
    assert ep.snapshot()["sensitive"]
    with pytest.raises(PermissionError):
        ep.dispatch("key", {"name": "back"})


def test_hid_is_used_only_after_positive_display_association(lab):
    owner, alias, bus = lab
    bus.ud = True
    bus.registered = 42
    ep = owner.open(alias, True, "detail", "h264", 90, VideoHub())
    ep.snapshot()
    assert ep.dispatch("key", {"name": "tab"})["input_route"] == "sdk"
    control = bus.peers(ep)["control"]
    assert receive(control, 28) == struct.pack(">BBIIIBBIII", 0, 0, 61, 0, 0, 0, 1, 61, 0, 0)
    assert (
        ep.manual_dispatch("key", {"name": "tab", "_live": lambda: True})["input_route"] == "uhid"
    )
    kind, ident, vendor, product, n = struct.unpack(">BHHHB", receive(control, 8))
    assert (kind, ident, vendor, product) == (12, 1, 0, 0)
    assert receive(control, n).decode() == "NaiWa-" + ep.stream.identifier
    descriptor = receive(control, int.from_bytes(receive(control, 2), "big"))
    assert descriptor.startswith(b"\x05\x01\x09\x06") and descriptor[-1] == 0xC0
    for expected in (43, 0):
        assert struct.unpack(">BHH", receive(control, 5)) == (13, 1, 8)
        assert receive(control, 8) == bytes((0, 0, expected)) + bytes(5)


def test_six_probes_advance_from_candidates_to_observations(lab):
    owner, alias, bus = lab
    before = owner.checkup(alias, True)
    assert [r["status"] for r in before["checks"]] == [
        "observed",
        "available",
        "available",
        "available",
        "unknown",
        "unknown",
    ]
    assert not bus.received
    ep = owner.open(alias, True, "balanced", "h264", 90, VideoHub())
    pending = threading.Event()
    subscription = ep.stream.sink.subscribe(pending.set)
    bus.peers(ep)["video"].sendall(frame())
    assert pending.wait(2)
    report = owner.checkup(alias, True)
    assert [r["status"] for r in report["checks"]] == [
        "observed",
        "observed",
        "observed",
        "available",
        "available",
        "observed",
    ]
    assert {req["op"] for req in bus.received} == {"observe"}
    assert not select.select([bus.peers(ep)["control"]], [], [], 0)[0]
    subscription.close()


def test_multidevice_and_second_route_do_not_double_attach(lab):
    owner, alias, bus = lab
    bus.devices += (
        "\nfixture._adb-tls-connect._tcp device transport_id:2"
        "\nphoneB device usb:fixture transport_id:3"
    )
    first, wifi, other = owner.list_devices()
    assert first["physical"] == wifi["physical"] != other["physical"]

    def open_one(label):
        endpoint = owner.open(label, True, "balanced", "h264", 60, VideoHub())
        return endpoint, endpoint.snapshot()

    with ThreadPoolExecutor(2) as workers:
        (a, sa), (b, sb) = workers.map(open_one, [alias, other["device"]])
    assert a is not b and sa["display"] == sb["display"] == 42 and bus.access_count == 2
    with pytest.raises(EngineError, match="close_previous_route"):
        open_one(wifi["device"])
    a.close()
    assert not a.alive() and b.alive()
    c, _ = open_one(wifi["device"])
    assert c.alive() and bus.access_count == 3
    owner.close()
    assert not b.alive() and not c.alive()


@pytest.mark.parametrize("bad", ["dummy", "codec", "header", "control"])
def test_handshake_failure_cleans_every_resource_without_main_fallback(lab, bad):
    owner, alias, bus = lab
    if bad == "dummy":
        bus.dummy = b"\1"
    if bad == "codec":
        bus.video_codec = "h265"
    if bad == "header":
        bus.first_session = session(0, 800)
    if bad == "control":
        bus.control_failure = True
    with pytest.raises(EngineError):
        owner.open(alias, True, "balanced", "h264", 60, VideoHub())
    assert not bus.files and len(bus.commands) == 1
    assert "new_display" in bus.commands[0]


@pytest.mark.parametrize(
    "bad",
    [
        struct.pack(">QI", 0, 0),
        struct.pack(">QI", 0, 16 * 1024 * 1024 + 1),
        struct.pack(">QI", (1 << 62) | 1, 12),
        session(16385, 30),
        struct.pack(">III", 0x80000002, 3, 4),
    ],
)
def test_untrusted_video_headers_cannot_allocate_or_keep_the_session_live(lab, bad):
    owner, alias, bus = lab
    ep = owner.open(alias, True, "balanced", "h264", 60, VideoHub())
    bus.peers(ep)["video"].sendall(bad)
    assert ep.stream.interrupted(2)
    with pytest.raises(EngineError, match="device_disconnected"):
        ep.snapshot()


@pytest.mark.parametrize("header", ["Stack", "RootTask"])
def test_package_only_task_reports_keep_ownership_on_the_right_display(lab, header):
    owner, alias, bus = lab
    ep = owner.open(alias, True, "lite", "h264", 60, VideoHub())
    control = bus.peers(ep)["control"]
    bus.tasks = (
        f"{header} id=1 displayId=0 userId=0\n"
        "  taskId=1: org.example.notes bounds=[0,0][720,1440] userId=0 visible=true\n"
        "  taskId=2: org.example.launcher topActivity=ComponentInfo{org.example.mail/.Inbox}\n"
        f"{header} id=42 displayId=42 userId=0\n"
        "  taskId=42: org.example.calendar userId=0\n"
    )
    for taken in ("org.example.notes", "org.example.mail"):
        ep.snapshot()
        with pytest.raises(PermissionError, match="package_active_on_another_display"):
            ep.dispatch("launch", {"package": taken})
    assert not select.select([control], [], [], 0)[0]
    for package in ("org.example.calendar", "org.example.notespro"):
        ep.snapshot()
        assert ep.dispatch("launch", {"package": package})["dispatched"]
        assert receive(control, 2 + len(package)) == bytes((16, len(package))) + package.encode()


@pytest.mark.parametrize("header", ["Stack", "RootTask"])
def test_launch_rechecks_display_after_target_even_with_tab_headers(header):
    first = f"{header} id=42 displayId=42\n"
    other = f"{header}\tid=1 displayId=0\n taskId=1: org.example.notes"
    with pytest.raises(PermissionError, match="package_active_on_another_display"):
        _check_launch(first + other, "org.example.notes", 42)
    with pytest.raises(EngineError, match="display_tasks_unverified"):
        _check_launch(
            first + f"{header}\tid=1\n taskId=1: org.example.notes", "org.example.notes", 42
        )


def test_strict_display_and_activity_formats():
    assert session_size((1 << 63) | (1 << 32) | 1280, 800) == (1280, 800)
    for report in (
        "",
        "permission denied",
        "RootTask id=4",
        "Stack id=1 displayId=3\n taskId=8: null",
        "RootTask id=2 displayId=3\n taskId=8: unknown userId=0",
        "RootTask id=2 displayId=3\n taskId=8: org..notes",
        "RootTask id=2 displayId=3\n taskId=8: org.notes/",
        "RootTask id=2 displayId=3 displayId=0\n taskId=8: org.notes/.Main",
        "RootTask id=2 displayId=3\n taskId=8: org.notes/.Main/extra",
    ):
        with pytest.raises(EngineError, match="display_tasks_unverified"):
            _check_launch(report, "org.example.app", 0)


class VisualFixture:
    def __init__(self, device, jar):
        self.captures = []
        self.options = {}
        self.on_capture = lambda: None

    def snapshot(self, display):
        return {
            "display": display,
            "width": 1080,
            "height": 2160,
            "window": 13,
            "package": "org.example.reader",
            "revision": 73,
            "nodes": [],
            "complete": True,
            "sensitive": False,
            "visual_verified": True,
            **self.options,
        }

    def visual_frame(self, *args):
        self.captures.append(args)
        self.on_capture()
        return b"\xff\xd8test-only\xff\xd9"

    def close(self):
        pass


def test_visual_fallback_requires_original_single_use_bound_primary_snapshot(lab):
    owner, alias, _ = lab
    owner._access_factory = VisualFixture
    stream = VideoHub()
    endpoint = owner.open(alias, False, "lite", "h264", 60, stream)
    candidate = endpoint.snapshot()
    helper = endpoint._shared.access(create=False)
    assert not helper.captures
    with ThreadPoolExecutor(1) as workers:
        with pytest.raises(PermissionError):
            workers.submit(endpoint.visual_frame, candidate).result(timeout=2)
    assert endpoint.visual_frame(candidate) == b"\xff\xd8test-only\xff\xd9"
    assert helper.captures == [(0, 73, 13, "org.example.reader")]
    with pytest.raises(PermissionError):
        endpoint.visual_frame(candidate)
    for wrong in (
        {"nodes": [{"text": "visible"}]},
        {"sensitive": True},
        {"complete": False},
        {"masks": [[0, 0, 20, 30]]},
        {"ime": True},
        {"cached": True},
        {"visual_verified": False},
        {"window": False},
        {"package": ""},
    ):
        helper.options = wrong
        with pytest.raises(PermissionError):
            endpoint.visual_frame(endpoint.snapshot())
    helper.options = {}
    candidate = endpoint.snapshot()
    candidate["package"] = "org.example.other"
    with pytest.raises(PermissionError):
        endpoint.visual_frame(candidate)
    with pytest.raises(PermissionError):
        endpoint.visual_frame(dict(endpoint.snapshot()))
    candidate = endpoint.snapshot()
    stream.configure("h264", 720, 1440)
    with pytest.raises(PermissionError):
        endpoint.visual_frame(candidate)
    second = owner.open(alias, True, "lite", "h264", 60, VideoHub())
    with pytest.raises(PermissionError):
        second.visual_frame(second.snapshot())
    assert len(helper.captures) == 1
    helper.on_capture = lambda: stream.configure("h264", 1440, 720)
    with pytest.raises(PermissionError):
        endpoint.visual_frame(endpoint.snapshot())
    assert len(helper.captures) == 2


def test_gateway_only_captures_visual_evidence_after_explicit_local_plugin_opt_in(lab):
    from PIL import Image

    from naiwa.gateway import Gateway
    from naiwa.pool import Pool
    from naiwa.safety import Policy

    owner, alias, bus = lab
    source = BytesIO()
    Image.new("RGB", (1080, 2160), "navy").save(source, format="JPEG")
    bus.visual_jpeg = source.getvalue()
    processed = []

    def ground(jpeg):
        assert jpeg == bus.visual_jpeg
        processed.append(len(jpeg))
        return [{"text": "Next", "box": [150, 300, 300, 600], "clickable": True, "enabled": True}]

    pool = Pool([owner])
    disabled = Gateway(pool).client()
    enabled = Gateway(pool, Policy(visual=ground)).client()
    try:
        args = {"device": alias, "virtual": False}
        assert disabled.call("phone_connect", args)["protected"]
        assert not any(r["op"] == "frame" for r in bus.received)
        active = enabled.call("phone_connect", args)
        assert active["source"] == "visual" and not active["protected"]
        elements = enabled.call("phone_elements")
        assert elements["items"][0]["box"] == [100, 200, 200, 400]
        assert len(processed) == 2
        assert all("frame" not in node for node in elements["items"])
        bus.sensitive = True
        assert enabled.call("phone_step")["protected"]
        assert len(processed) == 2
        assert [r["op"] for r in bus.received].count("frame") == 2
    finally:
        enabled.disconnect()
        disabled.disconnect()
        pool.close()


def test_gateway_pool_recovers_only_observation_on_a_new_transport(lab):
    from naiwa.contract import Fault
    from naiwa.gateway import Gateway
    from naiwa.pool import Pool

    owner, alias, bus = lab
    pool = Pool([owner])
    client = Gateway(pool).client()
    try:
        first = client.call("phone_connect", {"device": alias})
        assert not first["protected"] and first["display"] == 42
        observed = client.call("phone_elements")
        assert observed["items"][0]["box"] == [0, 67, 200, 133]
        send = {"action": "key", "target": "back", "session": first["session"], "wait_ms": 0}
        old = next(iter(owner._active))
        client.call("phone_step", send)
        assert receive(bus.peers(old)["control"], 28) == struct.pack(
            ">BBIIIBBIII", 0, 0, 4, 0, 0, 0, 1, 4, 0, 0
        )
        shutdown(bus.peers(old)["video"])
        assert old.stream.interrupted(2)
        bus.devices = "phoneA device usb:fake transport_id:2"
        pool.maintain()
        new = next(iter(owner._active))
        assert old is not new and new.alive()
        with pytest.raises(Fault):
            client.call("phone_step", send)
        current = client.call("phone_step", {})
        assert current["session"] != first["session"]
        assert not select.select([bus.peers(new)["control"]], [], [], 0)[0]
    finally:
        client.disconnect()
        pool.close()


def test_gateway_takeover_interrupts_an_approved_press_before_the_release(lab):
    from naiwa.contract import Fault
    from naiwa.gateway import Gateway
    from naiwa.pool import Pool

    owner, alias, bus = lab
    reviews = []

    def approve_local_fixture(event):
        if event:
            reviews.append(event["id"])
            assert pool.device(alias).gate.decide(event["id"], True)

    pool = Pool([owner], notify=approve_local_fixture, approval_seconds=3)
    client = Gateway(pool, approval_mode="strict").client()
    try:
        session_id = client.call("phone_connect", {"device": alias})["session"]
        ep = next(iter(owner._active))
        control = bus.peers(ep)["control"]
        with ThreadPoolExecutor(1) as worker:
            action = worker.submit(
                client.call,
                "phone_tap",
                {
                    "session": session_id,
                    "x": 20,
                    "y": 100,
                    "width": 720,
                    "height": 1440,
                    "ms": 5000,
                },
            )
            assert receive(control, 32)[:2] == bytes((2, 0))
            client.call("phone_handoff", {"session": session_id})
            assert receive(control, 32)[:2] == bytes((2, 3))
            with pytest.raises(Fault):
                action.result(timeout=1)
        assert pool.device(alias).gate.taken_over
        assert len(reviews) == 1 and not pool.device(alias).gate.decide(reviews[0], True)
        assert not select.select([control], [], [], 0)[0]
    finally:
        client.disconnect()
        pool.close()


def test_partial_control_send_marks_the_display_lost_without_retry(lab):
    owner, alias, bus = lab
    ep = owner.open(alias, True, "lite", "h264", 60, VideoHub())
    seen = []

    class BrokenControl:
        def sendall(self, packet):
            seen.append(packet[:2])
            raise OSError("simulated loss")

    ep.stream._control = BrokenControl()
    ep.snapshot()
    with pytest.raises(EngineError, match="dispatch_outcome_unknown"):
        ep.dispatch("key", {"name": "back"})
    assert not ep.alive() and seen == [b"\0\0"]
    assert len(bus.commands) == 1


@pytest.mark.parametrize("api", range(29, 38))
def test_os_band_limits_leave_main_explicit_and_never_switch_displays(lab, api):
    owner, alias, bus = lab
    bus.api = api
    secondary = owner.open(alias, True, "quick", "h264", 90, VideoHub())
    assert bool(secondary.snapshot()["complete"]) == (api >= 30)
    assert ("vd_desktop_mode=true" in bus.commands[0]) == (api == 37)
    assert len(bus.commands) == 1 and secondary.display > 0
    if 30 <= api < 35:
        assert secondary.dispatch("key", {"name": "tab"})["input_route"] == "sdk"
        assert not any("/dev/uhid" in cmd[-1] for cmd in bus.calls)
    primary = owner.open(alias, False, "quick", "h264", 90, VideoHub())
    assert primary.display == 0 and primary.snapshot()["complete"]
    assert "new_display=" not in bus.commands[1]


def test_guarded_handoff_cancels_a_long_press_without_releasing_or_retrying(lab):
    owner, alias, bus = lab
    bus.node.update(box=[0, 0, 1080, 2160])
    ep = owner.open(alias, True, "balanced", "h264", 60, VideoHub())
    control = bus.peers(ep)["control"]
    cancel = threading.Event()

    def action():
        ep.snapshot()
        return ep.dispatch(
            "tap",
            {
                "width": 720,
                "height": 1440,
                "x": 14,
                "y": 15,
                "ms": 5000,
                "_live": lambda: not cancel.is_set(),
            },
        )

    with ThreadPoolExecutor(1) as worker:
        future = worker.submit(action)
        assert receive(control, 32)[:2] == bytes((2, 0))
        cancel.set()
        assert receive(control, 32)[:2] == bytes((2, 3))
        with pytest.raises(EngineError, match="gesture_cancelled"):
            future.result(timeout=1)
    assert not select.select([control], [], [], 0)[0]


@pytest.mark.parametrize(
    ("op", "args"),
    [
        ("launch", {"package": "org.example.calendar"}),
        ("key", {"name": "back"}),
        ("text", {"text": "not dispatched"}),
        ("swipe", {"x": 8, "y": 4, "x2": 8, "y2": 9, "width": 720, "height": 1440, "ms": 10}),
    ],
)
def test_cancelled_before_first_input_byte_never_reaches_control(lab, op, args):
    owner, alias, bus = lab
    ep = owner.open(alias, True, "balanced", "h264", 60, VideoHub())
    ep.snapshot()
    with pytest.raises(EngineError, match="gesture_cancelled"):
        ep.dispatch(op, {**args, "_live": lambda: False})
    assert [r["op"] for r in bus.received] == ["observe"]
    assert not select.select([bus.peers(ep)["control"]], [], [], 0)[0]


def test_rotating_in_the_middle_of_a_press_cancels_in_the_new_coordinate_system(lab):
    owner, alias, bus = lab
    bus.node.update(box=[0, 0, 1080, 2160])
    ep = owner.open(alias, True, "balanced", "h264", 60, VideoHub())
    peer = bus.peers(ep)

    def action():
        ep.snapshot()
        ep.dispatch("tap", {"width": 720, "height": 1440, "x": 15, "y": 1100, "ms": 180})

    with ThreadPoolExecutor(1) as worker:
        future = worker.submit(action)
        assert receive(peer["control"], 32)[:2] == bytes((2, 0))
        peer["video"].sendall(session(1440, 720, True))
        cancel = struct.unpack(">BBqiiHHHII", receive(peer["control"], 32))
        assert cancel[1] == 3 and cancel[4:7] == (719, 1440, 720)
        with pytest.raises(EngineError, match="stale_video_session"):
            future.result(timeout=1)
    assert not select.select([peer["control"]], [], [], 0)[0]


_TAP = {"x": 100, "y": 100, "width": 720, "height": 1440, "ms": 10}


@pytest.mark.parametrize(
    ("op", "args"),
    [
        ("key", {"name": "enter"}),
        ("tap", _TAP),
        ("swipe", {**_TAP, "x2": 100, "y2": 120}),
    ],
)
@pytest.mark.parametrize("protected", [True, False])
def test_agent_must_refresh_proof_after_waiting_for_the_wire(lab, monkeypatch, op, args, protected):
    owner, alias, bus = lab
    bus.node.update(scrollable=True, password=False)
    ep = owner.open(alias, False, "balanced", "h264", 60, VideoHub())
    control = bus.peers(ep)["control"]
    lock = ep.stream._wire
    busy = threading.Event()

    class ObservedWire:
        def acquire(self, blocking=True):
            acquired = lock.acquire(blocking)
            if not acquired:
                busy.set()
            return acquired

        def release(self):
            lock.release()

        def __enter__(self):
            lock.acquire()

        def __exit__(self, *_):
            lock.release()

    def dispatch():
        ep.snapshot()
        return ep.dispatch(op, args)

    monkeypatch.setattr(ep.stream, "_wire", ObservedWire())
    with ThreadPoolExecutor(1) as executor:
        with lock:
            future = executor.submit(dispatch)
            assert busy.wait(3)
            assert [r["op"] for r in bus.received] == ["observe", "input_guard"]
            bus.node["password"] = protected
        if protected:
            with pytest.raises(PermissionError, match="screen_protected"):
                future.result(3)
        else:
            assert future.result(3)["dispatched"]
            events = {"key": 28, "tap": 64, "swipe": 96}[op]
            assert len(receive(control, events)) == events
    assert bus.received[2]["op"] == "input_guard"
    assert not select.select([control], [], [], 0)[0]


@pytest.mark.parametrize(
    ("op", "args"),
    [
        ("key", {"name": "enter"}),
        ("tap", _TAP),
        ("swipe", {**_TAP, "x2": 100, "y2": 120}),
    ],
)
@pytest.mark.parametrize(
    "change",
    ["password", "web", "pin", "window", "ime", "focus", "unverified", "denied", "truncated"],
)
def test_agent_device_guard_refuses_last_instant_changes_even_without_new_revision(
    lab, op, args, change
):
    owner, alias, bus = lab
    bus.ud, bus.registered = True, 0
    bus.node["scrollable"] = True
    ep = owner.open(alias, False, "balanced", "h264", 60, VideoHub())
    ep.snapshot()

    def changed(req, reply):
        assert req["op"] == "input_guard" and req["display"] == 0
        assert req["needs_focus"] == (op == "key")
        snap = reply["snapshot"]
        node = snap["nodes"][0]
        if change == "password":
            node["password"] = True
        elif change == "web":
            node.update({"class": "android.webkit.WebView", "inputType": 0x800E1})
        elif change == "pin":
            node["inputType"] = 0x12
        elif change == "window":
            node["window"] = snap["input_context"][0] = 2
        elif change == "ime":
            snap["input_context"][3] = [49]
        elif change == "focus":
            snap["input_context"][2] = 99
        elif change == "unverified":
            reply.pop("verified")
        elif change == "denied":
            reply["ok"] = False
        else:
            snap["complete"] = False

    bus.read_hook = changed
    with pytest.raises(PermissionError, match="screen_protected"):
        ep.dispatch(op, {**args, "manual": True, "owner": True, "_live": lambda: True})
    with pytest.raises(PermissionError, match="fresh_observation"):
        ep.dispatch(op, args)
    assert [r["op"] for r in bus.received] == ["observe", "input_guard"]
    assert not select.select([bus.peers(ep)["control"]], [], [], 0)[0]


@pytest.mark.parametrize("mode", ["payments-only", "strict"])
@pytest.mark.parametrize(
    "field",
    [
        {"password": True},
        {"inputType": 0x81},
        {"inputType": 0x91},
        {"inputType": 0xE1},
        {"inputType": 0x12},
        {"hint": "支付密码"},
        {"id": "pin_entry"},
    ],
)
def test_protected_fields_have_no_events_tickets_or_echo_even_for_direct_dispatch(lab, mode, field):
    from naiwa.contract import Fault
    from naiwa.gateway import Gateway
    from naiwa.pool import Pool

    owner, alias, bus = lab
    bus.node.update(field, text="synthetic-private-value")
    prompts = []
    pool = Pool([owner], notify=prompts.append, approval_seconds=1)
    client = Gateway(pool, approval_mode=mode).client()
    try:
        page = client.call("phone_step")
        assert page["protected"] and page["controls"] == []
        assert "synthetic-private-value" not in str(page)
        code = "payment_blocked" if field.get("hint") == "支付密码" else "screen_protected"
        with pytest.raises(Fault, match=code):
            client.call("phone_key", {"session": page["session"], "name": "enter"})
        assert not any(prompts)
        ep = next(iter(owner._active))
        ep.snapshot()
        with pytest.raises(PermissionError, match="screen_protected"):
            ep.dispatch("tap", _TAP)
        assert not select.select([bus.peers(ep)["control"]], [], [], 0)[0]
    finally:
        client.disconnect()
        pool.close()


@pytest.mark.parametrize("mode", ["payments-only", "strict"])
@pytest.mark.parametrize("playbook", [False, True])
def test_payment_review_cannot_bypass_device_recheck_or_replay_then_fresh_review_works(
    lab, mode, playbook
):
    from naiwa.contract import Fault
    from naiwa.gateway import Gateway
    from naiwa.pool import Pool

    owner, alias, bus = lab
    bus.node.update(
        {
            "class": "android.widget.Button",
            "clickable": True,
            "editable": False,
            "focused": False,
            "inputType": 0,
            "text": "确认付款",
        }
    )
    reviews = []

    def allow(event):
        if event:
            reviews.append(event["id"])
            assert pool.device(alias).gate.decide(event["id"], True)

    def switch_after_approval(req, reply):
        if req["op"] == "input_guard":
            assert len(reviews) == 1
            snap = reply["snapshot"]
            snap["nodes"][0]["window"] = snap["input_context"][0] = 2

    pool = Pool([owner], notify=allow, approval_seconds=2)
    client = Gateway(pool, approval_mode=mode).client()
    client.local_playbook = playbook
    try:
        bus.read_hook = switch_after_approval
        page = client.call("phone_step")
        ep = next(iter(owner._active))
        control = bus.peers(ep)["control"]
        action = dict(
            action="click", session=page["session"], target=page["controls"][0]["ref"], wait_ms=0
        )
        with pytest.raises(Fault, match="screen_protected"):
            client.call("phone_step", action)
        assert len(reviews) == 1 and not pool.device(alias).gate.decide(reviews[0], True)
        bus.read_hook = None
        with pytest.raises(Fault, match="observe_again|stale_reference"):
            client.call("phone_step", action)
        assert not select.select([control], [], [], 0)[0]
        action["target"] = client.call("phone_step")["controls"][0]["ref"]
        assert client.call("phone_step", action)["dispatched"]
        assert len(set(reviews)) == 2
        assert [receive(control, 32)[:2] for _ in range(2)] == [b"\x02\x00", b"\x02\x01"]
        assert not select.select([control], [], [], 0)[0]
    finally:
        client.disconnect()
        pool.close()


def test_opaque_canvas_hands_off_and_owner_still_has_no_guard_or_clipboard(lab):
    owner, alias, bus = lab
    bus.node.update(
        {
            "class": "Canvas",
            "id": "",
            "text": "",
            "focused": False,
            "inputType": 0,
            "editable": False,
            "clickable": True,
        }
    )
    ep = owner.open(alias, False, "balanced", "h264", 60, VideoHub())
    ep.snapshot()
    control = bus.peers(ep)["control"]
    with pytest.raises(PermissionError, match="screen_protected"):
        ep.dispatch("tap", _TAP)
    assert not select.select([control], [], [], 0)[0]
    bus.sensitive = True
    assert ep.manual_dispatch("tap", {**_TAP, "_live": lambda: True})["dispatched"]
    assert ep.manual_dispatch("key", {"name": "enter", "_live": lambda: True})["dispatched"]
    assert [receive(control, 32)[:2] for _ in range(2)] == [b"\x02\x00", b"\x02\x01"]
    assert receive(control, 28)[:2] == b"\x00\x00"
    assert [r["op"] for r in bus.received] == ["observe", "input_guard"]
    assert not select.select([control], [], [], 0)[0]


def test_agent_cancellation_while_device_guard_is_in_flight_never_commits(lab):
    owner, alias, bus = lab
    ep = owner.open(alias, False, "balanced", "h264", 60, VideoHub())
    cancelled = threading.Event()
    ep.snapshot()
    bus.read_hook = lambda req, reply: cancelled.set()
    with pytest.raises(EngineError, match="gesture_cancelled"):
        ep.dispatch("key", {"name": "enter", "_live": lambda: not cancelled.is_set()})
    assert cancelled.is_set() and not select.select([bus.peers(ep)["control"]], [], [], 0)[0]


@pytest.mark.parametrize("change", ["missing_guard", "occluded", "no_input_type", "ambiguous"])
def test_agent_cannot_seek_approval_for_unverifiable_window_or_focus(lab, change):
    from naiwa.contract import Fault
    from naiwa.gateway import Gateway
    from naiwa.pool import Pool

    owner, _, bus = lab

    def unavailable(req, reply):
        snap = reply["snapshot"]
        if change == "missing_guard":
            snap.pop("input_context")
        elif change == "occluded":
            snap["input_context"][1] = False
        elif change == "no_input_type":
            snap["nodes"][0]["inputType"] = 0
        else:
            snap["nodes"].append({**bus.node, "id": "second", "box": [0, 300, 300, 400]})

    bus.read_hook = unavailable
    reviews = []
    pool = Pool([owner], notify=reviews.append, approval_seconds=1)
    client = Gateway(pool, approval_mode="strict").client()
    try:
        page = client.call("phone_step")
        with pytest.raises(Fault, match="screen_protected"):
            client.call("phone_key", dict(name="enter", session=page["session"]))
        ep = next(iter(owner._active))
        assert not any(reviews) and all(r["op"] == "observe" for r in bus.received)
        assert not select.select([bus.peers(ep)["control"]], [], [], 0)[0]
    finally:
        client.disconnect()
        pool.close()


@pytest.mark.parametrize("change", ["ime", "editor_session"])
def test_unchanged_geometry_does_not_restore_an_approval_after_input_switch(lab, change):
    from naiwa.contract import Fault
    from naiwa.gateway import Gateway
    from naiwa.pool import Pool

    owner, alias, bus = lab
    reviews = []

    def approve(event):
        if event:
            reviews.append(event["id"])
            assert pool.device(alias).gate.decide(event["id"], True)

    def observe(req, reply):
        snap = reply["snapshot"]
        snap["input_context"][3] = [10 if not reviews or change != "ime" else 11]
        snap["editor_session"] = "A" if not reviews or change != "editor_session" else "B"

    bus.read_hook = observe
    pool = Pool([owner], notify=approve, approval_seconds=2)
    client = Gateway(pool, approval_mode="strict").client()
    try:
        page = client.call("phone_step")
        with pytest.raises(Fault, match="target_changed"):
            client.call("phone_key", dict(name="enter", session=page["session"]))
        ep = next(iter(owner._active))
        assert len(reviews) == 1 and all(r["op"] == "observe" for r in bus.received)
        assert not select.select([bus.peers(ep)["control"]], [], [], 0)[0]
    finally:
        client.disconnect()
        pool.close()


def test_guard_detects_pin_pad_during_swipe_and_sends_cancel_without_move_or_up(lab):
    owner, alias, bus = lab
    ep = owner.open(alias, False, "balanced", "h264", 60, VideoHub())
    bus.node["scrollable"] = True
    ep.snapshot()
    checks = []

    def switch(req, reply):
        checks.append(req["op"])
        if len(checks) == 2:
            reply["snapshot"]["nodes"].extend(
                dict(window=1, box=[i * 40, 400, i * 40 + 35, 450], text=str(i), clickable=True)
                for i in range(10)
            )

    bus.read_hook = switch
    with pytest.raises(EngineError, match="gesture_cancelled"):
        ep.dispatch("swipe", {**_TAP, "x2": 100, "y2": 120})
    control = bus.peers(ep)["control"]
    assert checks == ["input_guard", "input_guard"]
    assert [receive(control, 32)[:2] for _ in range(2)] == [b"\x02\x00", b"\x02\x03"]
    assert not select.select([control], [], [], 0)[0]


@pytest.mark.parametrize("change", ["missing_guard", "occluded", "no_input_type", "ambiguous"])
def test_agent_text_fails_closed_for_unverifiable_window_or_focus(lab, change):
    from naiwa.contract import Fault
    from naiwa.gateway import Gateway
    from naiwa.pool import Pool

    owner, _, bus = lab

    def unavailable(req, reply):
        snap = reply["snapshot"]
        if change == "missing_guard":
            snap.pop("input_context")
        elif change == "occluded":
            snap["input_context"][1] = False
        elif change == "no_input_type":
            snap["nodes"][0]["inputType"] = 0
        else:
            snap["nodes"].append({**bus.node, "id": "second", "box": [0, 300, 300, 400]})

    bus.read_hook = unavailable
    reviews = []
    pool = Pool([owner], notify=reviews.append, approval_seconds=1)
    client = Gateway(pool, approval_mode="strict").client()
    try:
        page = client.call("phone_step")
        with pytest.raises(Fault, match="screen_protected"):
            client.call(
                "phone_text", dict(text="hello", mode="insert", session=page["session"])
            )
        assert not any(reviews)
        assert all(r["op"] == "observe" for r in bus.received)
    finally:
        client.disconnect()
        pool.close()


def test_provider_text_dispatch_fails_closed_without_confirmed_input_proof(lab):
    from naiwa.engine.input import InputGuardRejected

    owner, alias, bus = lab
    ep = owner.open(alias, False, "balanced", "h264", 60, VideoHub())
    bus.read_hook = lambda req, reply: reply["snapshot"].pop("input_context")
    ep.snapshot()
    with pytest.raises(InputGuardRejected, match="screen_protected"):
        ep.dispatch("text", {"text": "hello", "mode": "insert"})
    assert all(r["op"] == "observe" for r in bus.received)


def test_observation_edit_boundary_rejects_obscured_or_ambiguous_focus():
    source = (
        Path(__file__).resolve().parents[1] / "access/src/io/naiwa/access/Observation.java"
    ).read_text(encoding="utf-8")
    edit_body = source.split("void edit(", 1)[1]
    assert "!fresh.activeRoot || fresh.ambiguousFocus || fresh.inputObscured" in edit_body
    assert edit_body.index("!fresh.activeRoot || fresh.ambiguousFocus || fresh.inputObscured") < edit_body.index(
        "TextEdit.plan("
    )
