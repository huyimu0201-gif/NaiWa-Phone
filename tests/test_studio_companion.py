# SPDX-License-Identifier: Apache-2.0
"""Only the temporary, mutually authenticated loopback Companion fixture is used."""

import queue
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest
from test_companion import ALIAS
from test_companion import phone as local_peer  # noqa: F401

from naiwa.contract import Fault
from naiwa.desktop import Desktop
from naiwa.gateway import Gateway
from naiwa.pool import Pool


@contextmanager
def _drag_mirror(phone, enabled=True):
    phone.live_drag = enabled
    pool = Pool([phone.load()])
    desk = Desktop(Gateway(pool))
    target = dict(device=ALIAS, virtual=False)
    try:
        pane = desk.command({"op": "open", "options": target})["pane"]
        surface = pool.device(ALIAS).surfaces[False]
        ready = threading.Event()
        sub = surface.video.subscribe(ready.set)
        try:
            assert ready.wait(3)
            binding = dict(
                **target,
                op="input",
                stream=surface.video.stream,
                epoch=surface.device.desktop_epoch,
                generation=surface.video.generation,
            )

            def send(phase, **updates):
                args = dict(
                    pane=pane, id="contact-A", phase=phase, width=864, height=1920, x=100, y=100
                )
                args.update(updates)
                return desk.command(dict(binding, action="touch", arguments=args))

            yield desk, send, binding
        finally:
            sub.close()
    finally:
        desk.close()
        pool.close()


@pytest.mark.integration
def test_refused_drag_does_not_disconnect_viewer(local_peer):  # noqa: F811
    with _drag_mirror(local_peer) as (desk, send, _):
        local_peer.access = False
        with pytest.raises(Fault, match="dispatch_outcome_unknown"):
            send("down", x2=180, y2=240)
        assert desk.status()["surfaces"][0]["online"]
        local_peer.access = True
        assert send("down", id="contact-B", x2=180, y2=240)["dispatched"]
        assert send("up", id="contact-B")["dispatched"]


@pytest.mark.integration
def test_long_secure_hold_does_not_block_video_status(local_peer, monkeypatch):  # noqa: F811
    with _drag_mirror(local_peer) as (desk, _, binding):
        endpoint = desk.gateway.pool.device(ALIAS).surfaces[False].endpoint
        dispatch = endpoint.manual_dispatch
        sent, release = threading.Event(), threading.Event()

        def held(*args):
            sent.set()
            assert release.wait(3)
            return dispatch(*args)

        monkeypatch.setattr(endpoint, "manual_dispatch", held)
        with ThreadPoolExecutor(max_workers=2) as executor:
            request = dict(
                binding, action="tap", arguments=dict(x=10, y=20, width=864, height=1920, ms=5000)
            )
            hold = executor.submit(desk.command, request)
            try:
                assert sent.wait(1)
                status = executor.submit(desk.status).result(1)
                assert status["surfaces"][0]["video"]["stream"] == binding["stream"]
            finally:
                release.set()
            assert hold.result(2)["dispatched"]


@pytest.mark.integration
def test_secure_drag_uses_live_lease_and_physical_coordinates(local_peer):  # noqa: F811
    with _drag_mirror(local_peer) as (desk, send, binding):
        assert desk.status()["surfaces"][0]["capabilities"]["touch"]
        start = len(local_peer.received)
        assert send("down", x2=180, y2=240)["dispatched"]
        send("move", x=340, y=240)
        send("up")
        requests = local_peer.received[start:]
        assert [r["args"]["phase"] for r in requests] == ["down", "move", "up"]
        assert all(
            r["op"] == "manual"
            and r["action"] == "touch"
            and r["lease"] == local_peer.lease
            and "proof" not in r
            for r in requests
        )
        assert requests[0]["args"] == dict(
            phase="down", id="contact-A", x=125, y=125, x2=225, y2=300
        )
        assert requests[1]["args"]["x"] == 425
        for phase in ("up", "move", "down"):
            with pytest.raises(Fault, match="stale_touch"):
                send(phase, **({"x2": 220, "y2": 320} if phase == "down" else {}))
        with pytest.raises(Fault, match="stale_touch"):
            desk.command(
                dict(binding, action="text", arguments={"text": "x"}, after_touch="contact-A")
            )
        assert len(local_peer.received) == start + 3


@pytest.mark.integration
@pytest.mark.parametrize("enabled", [False, True])
def test_secure_gestures_negotiate_completion_without_replay(local_peer, enabled):  # noqa: F811
    with _drag_mirror(local_peer, enabled) as (desk, send, binding):
        if not enabled:
            with pytest.raises(Fault, match="touch_stream_unavailable"):
                send("down", x2=150, y2=300)
        tap = dict(binding, action="tap", arguments=dict(x=10, y=20, width=864, height=1920))
        assert desk.command(tap)["dispatched"]
        assert ("finish" in local_peer.received[-1]) is enabled
        if enabled:
            local_peer.problem = "cancelled"
            before = len(local_peer.received)
            with pytest.raises(Fault, match="dispatch_outcome_unknown"):
                desk.command(tap)
            assert len(local_peer.received) == before + 1


@pytest.mark.integration
def test_secure_drag_cancels_on_invalid_segment_and_never_retaps(local_peer):  # noqa: F811
    with _drag_mirror(local_peer) as (_, send, _binding):
        start = len(local_peer.received)
        for change in (dict(x2=1), dict(x2=100, y2=100), dict(x2=False, y2=0), dict(x2=900, y2=20)):
            with pytest.raises(Fault):
                send("down", **change)
        assert len(local_peer.received) == start
        send("down", id="contact-B", x2=220, y2=320)
        with pytest.raises(Fault):
            send("move", id="contact-B", x=True)
        with pytest.raises(Fault):
            send("up", id="contact-B")
        assert [r["args"]["phase"] for r in local_peer.received[start:]] == ["down", "cancel"]


@pytest.mark.integration
@pytest.mark.parametrize("problem", ["", "stop-lost", "stop-refused"])
def test_stop_bound_to_exclusive_desktop_mtls_session(local_peer, problem):  # noqa: F811
    phone = local_peer
    phone.access = False
    target = {"device": ALIAS, "virtual": False}
    pool = Pool([phone.load()])
    desk = Desktop(Gateway(pool))
    try:
        pane = desk.command({"op": "open", "options": target})
        item = pool.device(ALIAS).surfaces[False]
        ready = threading.Event()
        sub = item.video.subscribe(ready.set)
        try:
            assert ready.wait(3)
            stop = dict(
                op="stop_wireless",
                **pane,
                route="secure",
                confirmed=True,
                stream=item.video.stream,
                epoch=item.device.desktop_epoch,
                generation=item.video.generation,
            )
            for field, value, fault in (
                ("confirmed", False, "wireless_stop_unverified"),
                ("route", "wifi", "wireless_stop_unverified"),
                ("route", "usb", "wireless_stop_unverified"),
                ("epoch", -1, "stale_epoch"),
                ("stream", "old", "display_changed"),
                ("generation", 0, "display_changed"),
                ("pane", "other", "display_changed"),
            ):
                with pytest.raises(Fault, match=fault):
                    desk.command({**stop, field: value})
            other = desk.command({"op": "open", "options": target})
            with pytest.raises(Fault, match="wireless_in_use"):
                desk.command(stop)
            desk.command({"op": "close", "pane": other["pane"]})
            with (
                desk.transfers.reserve(item, scoped=True),
                pytest.raises(Fault, match="transfer_busy"),
            ):
                desk.command(stop)
            assert not any(r["op"] == "stop_wireless" for r in phone.received)
            phone.problem = problem
            if problem == "stop-refused":
                with pytest.raises(Fault, match="wireless_stop_denied"):
                    desk.command(stop)
                assert item.online() and desk.status()["panes"] == [pane]
                desk.command({"op": "close", "pane": pane["pane"]})
            else:
                assert desk.command(stop) == {"closed": True, "stopping": not problem}
                assert phone.stop_accepted.is_set()
            pool.maintain()
            assert desk.status()["panes"] == desk.status()["surfaces"] == []
            with pytest.raises(Fault, match="display_unavailable"):
                desk.command(stop)
            assert sum(r["op"] == "stop_wireless" for r in phone.received) == 1
        finally:
            sub.close()
    finally:
        desk.close()
        pool.close()


@pytest.mark.integration
def test_desktop_companion_bound_checks_selection_and_granted_file(local_peer, tmp_path):  # noqa: F811
    phone = local_peer
    target = {"device": ALIAS, "virtual": False}
    pool = Pool([phone.load()])
    desk = Desktop(Gateway(pool))
    try:
        with pytest.raises(Fault, match="wireless_pairing_unavailable"):
            desk.command({"op": "pair_qr"})
        report = desk.command({"op": "checkup", **target})
        assert report["brand"] == "samsung" and len(report["checks"]) == 6
        assert report["guide"]["steps"] and report["guide"]["developer_options"]
        assert all(row["op"] == "info" for row in phone.received)
        pane = desk.command({"op": "open", "options": target})
        surface = pool.device(ALIAS).surfaces[False]
        ready = threading.Event()
        sub = surface.video.subscribe(ready.set)
        try:
            assert ready.wait(3)
            caps = desk.status()["surfaces"][0]["capabilities"]
            assert caps == dict(
                files=True, power=False, shortcuts=True, touch=False, control="available"
            )
            assert desk.command({"op": "apps", "query": "example", **target}) == {
                "packages": ["io.example.app"],
                "apps": [{"name": "示例笔记", "package": "io.example.app"}],
            }
            assert (
                desk.command({"op": "apps", "query": "笔记", **target})["apps"][0]["name"]
                == "示例笔记"
            )
            source = tmp_path / "sample.bin"
            source.write_bytes(b"single use grant")
            dest = tmp_path / "new.bin"
            binding = {
                **target,
                "stream": surface.video.stream,
                "generation": surface.video.generation,
            }
            with pytest.raises(Fault, match="stale_epoch"):
                desk.command({**binding, "epoch": -1, "op": "file_push", "path": str(source)})
            assert not any(r["op"] in ("put", "get") for r in phone.received)
            binding["epoch"] = surface.device.desktop_epoch
            assert not surface.device.gate.taken_over
            phone.node.update(selection_start=2, selection_end=4)
            assert desk.command({"op": "copy", **binding}) == {"text": "🙂"}
            assert "🙂" not in str(desk.status())
            for shortcut in ("select_all", "newline"):
                assert desk.command(
                    {
                        **binding,
                        "op": "input",
                        "action": "shortcut",
                        "arguments": {"name": shortcut},
                    }
                ) == {"dispatched": True}
                assert phone.received[-1]["args"] == {"name": shortcut}
            assert desk.command(
                {
                    **binding,
                    "op": "input",
                    "action": "text",
                    "arguments": {"text": "中文选词🙂", "mode": "insert"},
                }
            ) == {"dispatched": True}
            assert phone.received[-1]["args"]["text"] == "中文选词🙂"
            assert "中文选词" not in str(desk.status())
            push = {**binding, "op": "file_push", "path": str(source)}
            pull = {**binding, "op": "file_pull", "path": str(dest)}
            with pytest.raises(Fault, match="file_permission_required"):
                desk.command(push)
            phone.grant = True
            assert desk.command(push) == {"bytes": source.stat().st_size}
            assert phone.sent == source.read_bytes() and not phone.grant
            with pytest.raises(Fault, match="file_permission_required"):
                desk.command(push)
            phone.problem = "corrupted"
            with pytest.raises(Fault, match="transfer_outcome_unknown"):
                desk.command(pull)
            assert not dest.exists()
            phone.problem = ""
            assert desk.command(pull) == {"bytes": source.stat().st_size}
            assert source.read_bytes() == dest.read_bytes()
            with pytest.raises(Fault, match="destination_exists"):
                desk.command(pull)
            assert str(tmp_path) not in str(phone.received)
            agent = desk.gateway.client()
            try:
                agent.call("phone_connect", target)
                with pytest.raises(Fault, match="takeover_required"):
                    desk.command(pull)
                held = desk.command({"op": "takeover", **target})
                epoch = held["epoch"]
                desk.command({"op": "resume", **target, "takeover_seq": held["takeover_seq"]})
                with pytest.raises(Fault, match="stale_epoch"):
                    desk.command({**pull, "epoch": epoch})
            finally:
                agent.disconnect()
        finally:
            sub.close()
        desk.command({"op": "close", "pane": pane["pane"]})
    finally:
        desk.close()
        pool.close()


@pytest.mark.integration
def test_owner_direct_wireless_gestures_keyboard_and_shortcuts_without_tree(local_peer):  # noqa: F811
    phone = local_peer
    target = {"device": ALIAS, "virtual": False}
    pool = Pool([phone.load()])
    desk = Desktop(Gateway(pool))
    try:
        desk.command({"op": "open", "options": target})
        surface = pool.device(ALIAS).surfaces[False]
        command = dict(
            target,
            op="input",
            stream=surface.video.stream,
            generation=surface.video.generation,
            epoch=surface.device.desktop_epoch,
            action="text",
            arguments={"text": "🙂", "mode": "insert"},
        )
        for problem in ("moving", "sensitive", "truncated", "password", "widget", "xweb"):
            phone.problem = problem
            phone.node["package"] = "com.taobao.taobao" if problem == "widget" else "io.example.app"
            phone.node["class"] = "XWeb" if problem == "xweb" else "EditText"
            phone.node["password"] = problem == "password"
            first = len(phone.received)
            point = dict(width=surface.endpoint.width, height=surface.endpoint.height, x=100, y=100)
            actions = [
                ("tap", point),
                ("swipe", dict(point, x2=156, y2=200, ms=115)),
                ("key", {"name": "home"}),
                ("key", {"name": "back"}),
                ("key", {"name": "recent"}),
                ("shortcut", {"name": "newline"}),
                ("text", {"text": "机主🙂", "mode": "insert"}),
            ]
            for action, args in actions:
                assert desk.command({**command, "action": action, "arguments": args})["dispatched"]
            sent = phone.received[first:]
            assert [row["op"] for row in sent] == ["manual"] * len(actions)
            assert sent[0]["args"]["x"] == ((201 * 1080 - 1) // (2 * point["width"]))
            assert all(row["lease"] == phone.lease and "proof" not in row for row in sent)
        assert phone.node["text"].endswith("机主🙂" * 6)
        phone.problem = "sensitive"
        with pytest.raises(Fault, match="editor_unverified"):
            desk.command(
                {
                    k: v
                    for k, v in dict(command, op="copy").items()
                    if k not in ("action", "arguments")
                }
            )
        # A manual write never refreshes or preserves an Agent proof.
        phone.problem = ""
        phone.node["password"] = False
        surface.endpoint.snapshot()
        desk.command(command)
        with pytest.raises(PermissionError, match="fresh safe"):
            surface.endpoint.dispatch("key", {"name": "home", "manual": True})
        phone.access = False
        with pytest.raises(Fault):
            desk.command(command)
    finally:
        desk.close()
        pool.close()


@pytest.mark.integration
@pytest.mark.parametrize("problem", ["unverified", "no-readback"])
def test_control_hint_manual_ime_does_not_depend_on_accessibility_readback(local_peer, problem):  # noqa: F811
    phone = local_peer
    phone.access = False
    target = {"device": ALIAS, "virtual": False}
    pool = Pool([phone.load()])
    desk = Desktop(Gateway(pool))

    def control():
        return desk.status()["surfaces"][0]["capabilities"]["control"]

    try:
        desk.command({"op": "open", "options": target})
        assert control() == "unknown"
        desk.command({"op": "checkup", **target})
        before = list(phone.received)
        assert control() == "blocked" and phone.received == before
        phone.access = True
        desk.command({"op": "checkup", **target})
        assert control() == "available"
        surface = pool.device(ALIAS).surfaces[False]
        phone.problem = problem
        command = dict(
            target,
            op="input",
            stream=surface.video.stream,
            generation=surface.video.generation,
            epoch=surface.device.desktop_epoch,
            action="text",
            arguments={"text": "电脑选词🙂", "mode": "insert"},
        )
        assert desk.command(command)["dispatched"]
        assert phone.node["text"] == "你好🙂电脑选词🙂"
        assert "电脑选词" not in str(desk.status())
        assert sum(item["op"] == "manual" for item in phone.received) == 1
    finally:
        desk.close()
        pool.close()


@pytest.mark.integration
def test_live_companion_directory_requires_grant_and_tls_lease(local_peer, tmp_path):  # noqa: F811
    phone = local_peer
    target = {"device": ALIAS, "virtual": False}
    pool = Pool([phone.load()])
    desk = Desktop(Gateway(pool))
    try:
        desk.command({"op": "open", "options": target})
        surface = pool.device(ALIAS).surfaces[False]
        bound = dict(
            target,
            stream=surface.video.stream,
            generation=surface.video.generation,
            epoch=surface.device.desktop_epoch,
            directory="/sdcard/Download/示例",
        )
        listing = {**bound, "op": "file_list"}
        with pytest.raises(Fault, match="file_permission_required"):
            desk.command(listing)
        phone.directory_grant = True
        assert desk.command(listing) == {"entries": []}
        source = tmp_path / "预览文档.txt"
        source.write_bytes(("无线双向传输\n" * 8192).encode())
        size = source.stat().st_size
        result = desk.command({**bound, "op": "file_push", "path": str(source)})
        assert result == {"bytes": size, "name": source.name}
        assert desk.command(listing)["entries"] == [
            {"name": source.name, "dir": False, "size": size}
        ]
        target_path = tmp_path / "接收.txt"
        pull = {**bound, "op": "file_pull", "name": source.name, "path": str(target_path)}
        phone.problem = "corrupted"
        with pytest.raises(Fault, match="transfer_outcome_unknown"):
            desk.command(pull)
        assert not target_path.exists() and list(tmp_path.glob("接收*")) == []
        phone.problem = ""
        assert desk.command(pull) == {"bytes": size, "name": "接收.txt"}
        assert target_path.read_bytes() == source.read_bytes()
        assert desk.command(pull)["name"] == "接收 (1).txt"
        assert (tmp_path / "接收 (1).txt").read_bytes() == source.read_bytes()
        phone.directory_grant = False
        with pytest.raises(Fault, match="file_permission_required"):
            desk.command(pull)
        assert set(phone.versions) == {"TLSv1.3"}
        assert len([r for r in phone.received if r["op"] == "directory"]) == 8
        assert source.name not in str(desk.status()) and phone.lease not in str(desk.status())
        assert str(tmp_path) not in str(phone.received)
    finally:
        desk.close()
        pool.close()


@pytest.mark.integration
@pytest.mark.parametrize(
    "case",
    [
        "ime",
        "accessibility",
        "missing",
        "wrong_box",
        "window",
        "unverified",
        "invalid",
        "wide",
        "other",
        "wrong_value",
    ],
)
def test_secure_search_resize_is_only_post_edit_evidence(local_peer, monkeypatch, case):  # noqa: F811
    import test_companion as peer

    phone = local_peer
    phone.node.update(
        id="io.example.app:id/search_src_text", text="", selection_start=0, selection_end=0
    )
    original = peer._reply

    def reply(sock, seq, **data):
        if data.get("dispatched"):
            box = [100, 400, 700, 640] if case != "wide" else [100, 400, 200, 640]
            phone.node.update(box=box)
            if case == "window":
                phone.node["window"] += 1
            if case == "wrong_value":
                phone.node["text"] = "他处"
            data["input_route"] = case if case in ("accessibility", "other") else "ime"
            data["verified"] = case != "unverified"
            if case != "missing":
                data["resized_search"] = {
                    "wrong_box": [100, 400, 701, 640],
                    "invalid": [True, 0, 1, 1],
                }.get(case, box)
        return original(sock, seq, **data)

    monkeypatch.setattr(peer, "_reply", reply)
    pool = Pool([phone.load()])
    client = Gateway(pool).client()
    try:
        start = client.call("phone_connect", {"device": ALIAS, "virtual": False, "route": "secure"})
        result = client.call(
            "phone_text", dict(session=start["session"], text="奶蛙", mode="insert", wait_ms=0)
        )
        success = case in ("ime", "accessibility")
        assert result["verified"] is success and result["ready"] is success
        assert result["write_status"] == ("verified" if success else "unknown")
        assert "resized_search" not in result and not result["replay_safe"]
        assert sum(row["op"] == "act" for row in phone.received) == 1
    finally:
        client.disconnect()
        pool.close()


@pytest.mark.integration
@pytest.mark.parametrize("secret", [False, True])
def test_wireless_widget_review_requires_fresh_agent_proof(local_peer, secret):  # noqa: F811
    phone = local_peer
    phone.node.update(package="com.taobao.taobao", password=secret)
    prompts = queue.Queue()
    pool = Pool(
        [phone.load()],
        notify=lambda event: prompts.put(event) if event else None,
        approval_seconds=3,
    )
    desk = Desktop(Gateway(pool))
    client = desk.gateway.client()
    try:
        page = client.call("phone_connect", dict(device=ALIAS, virtual=False, route="secure"))
        args = dict(session=page["session"], name="enter", wait_ms=0)
        assert page["protected"] is secret
        if secret:
            # The handset suppresses the whole tree and withholds its proof.
            with pytest.raises(Fault, match="observe_again"):
                client.call("phone_key", args)
            assert prompts.empty()
        else:
            with ThreadPoolExecutor(1) as worker:
                future = worker.submit(client.call, "phone_key", args)
                event = prompts.get(timeout=2)
                assert event["reason"] == "widget" and not future.done()
                assert not any(r["op"] in ("act", "manual") for r in phone.received)
                desk.command(dict(op="decide", device=ALIAS, id=event["id"], allow=True))
                assert future.result(timeout=2)["dispatched"]
        writes = [r for r in phone.received if r["op"] in ("manual", "act")]
        assert len(writes) == (0 if secret else 1)
        assert all(r["op"] == "act" and r["proof"] and "lease" not in r for r in writes)
    finally:
        client.disconnect()
        desk.close()
        pool.close()
