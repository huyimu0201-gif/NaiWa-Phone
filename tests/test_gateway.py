# SPDX-License-Identifier: Apache-2.0
import io
import json
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from PIL import Image

from naiwa.audit import Journal, load_report
from naiwa.contract import CATALOG, Fault, validated
from naiwa.demo import DemoProvider
from naiwa.desktop import Desktop
from naiwa.gateway import Gateway
from naiwa.pool import Pool
from naiwa.safety import Policy


@pytest.fixture
def lab(tmp_path):
    events = queue.Queue()
    provider = DemoProvider()
    pool = Pool([provider], notify=lambda d: events.put(d) if d else None, approval_seconds=1)
    gateway = Gateway(pool, audit_dir=tmp_path)
    desktop = Desktop(gateway)
    client = gateway.client()
    try:
        yield provider, gateway, desktop, client, events
    finally:
        client.disconnect()
        desktop.close()
        pool.close()


def click(page, i=1, **extra):
    return {
        "session": page["session"],
        "action": "click",
        "target": page["controls"][i]["ref"],
        "wait_ms": 0,
        **extra,
    }


def test_compact_step_and_full_projection(lab):
    p, _, _, c, _ = lab
    session = c.call("phone_connect")
    assert session["virtual"] and session["display"] != 0
    before = c.call("phone_step")
    assert len(before["controls"]) == 4 and len(json.dumps(before)) < 650
    assert "jpeg" not in before and "items" not in before
    reads = p.opened[0].ops
    after = c.call("phone_step", click(before))
    assert p.opened[0].ops == reads + 2  # One fresh proof and one read-back.
    assert after["controls"][1]["selected"] and after["ready"]
    assert after["pageChanged"] and after["newTitle"] == "Notes"
    assert p.opened[0].actions == ["tap"]
    with pytest.raises(Fault, match="stale_reference"):
        c.call("phone_step", click(before))
    assert p.opened[0].actions == ["tap"]
    seen = c.call("phone_see")
    assert seen["projection"] == "controls"
    assert Image.open(io.BytesIO(seen["jpeg"])).size == (seen["width"], seen["height"])
    items = c.call("phone_elements", {"mode": "ocr", "query": "DETAILS"})["items"]
    assert len(items) == 1 and items[0]["box"] == [24, 236, 336, 296]
    result = c.call("phone_click", {"session": session["session"], "ref": items[0]["ref"]})
    assert result["ready"] and len(result["jpeg"]) > 100


def test_heading_change_alone_cannot_confirm_a_click(lab, monkeypatch):
    provider, _, _, client, _ = lab
    page = client.call("phone_step")
    endpoint = provider.opened[0]
    snapshot = endpoint.snapshot

    def heading_only():
        result = snapshot()
        if endpoint.actions:
            result["nodes"][0]["text"] = "Loading"
            result["nodes"][2]["selected"] = False
        return result

    monkeypatch.setattr(endpoint, "snapshot", heading_only)
    result = client.call("phone_step", click(page))
    assert result["pageChanged"] and result["newTitle"] == "Loading"
    assert not result["ready"] and result["refreshing"]
    assert not result["replay_safe"] and result["controls"] == []
    assert endpoint.actions == ["tap"]


def test_one_dispatch_and_verified_unicode_without_echo(lab):
    p, _, _, c, _ = lab
    page = c.call("phone_step")
    focus = c.call("phone_step", click(page, 0))
    assert focus["controls"][0]["editor"] == "focused"
    text = "奶蛙 🐸 你好，世界"
    written = c.call("phone_step", {"session": page["session"], "action": "text", "target": text})
    assert written["verified"] is True and written["write_status"] == "verified"
    assert p.opened[0].value == text
    assert text not in json.dumps(written, ensure_ascii=False)
    assert text not in json.dumps(c.call("phone_elements"), ensure_ascii=False)
    assert text not in c.audit.path.read_text()
    assert c.call("phone_find_package", {"query": "note"}) == ["org.example.notes"]
    new = c.call("phone_launch", {"session": page["session"], "package": "org.example.reader"})
    assert new["ready"] and new["launch_confirmed"]
    assert p.opened[0].actions == ["tap", "text", "launch"]


def test_title_draft_and_foreground_must_still_match(lab):
    p, _, _, c, _ = lab
    page = c.call("phone_step")
    c.call("phone_step", click(page, 0))
    with pytest.raises(Fault, match="title_mismatch"):
        c.call(
            "phone_text", {"session": page["session"], "text": "你好", "expected_title": "Other"}
        )
    assert p.opened[0].actions == ["tap"]
    p.opened[0].package = "org.example.reader"
    with pytest.raises(Fault, match="observe_again"):
        c.call("phone_step", {"action": "key", "session": page["session"], "target": "back"})


@pytest.mark.parametrize("change", ["new_tree", "resize", "other_client", "new_refs"])
def test_references_are_observation_specific(lab, change):
    p, gateway, _, c, _ = lab
    page = c.call("phone_step")
    ep = p.opened[0]
    if change == "new_tree":
        ep.selected = True
    elif change == "resize":
        ep.video.configure("h264", 640, 360)
    elif change == "other_client":
        second = gateway.client()
        fresh = second.call("phone_step")
        second.call("phone_step", click(fresh))
        assert len(p.opened) == 1
        second.disconnect()
    else:
        c.call("phone_elements")
    prior = list(ep.actions)
    with pytest.raises(Fault, match="observe_again|stale_reference"):
        c.call("phone_step", click(page))
    assert ep.actions == prior


@pytest.mark.parametrize(
    "attack",
    ["reject", "change", "disconnect", "client_eof", "close", "handoff", "cancel", "approve"],
)
def test_local_approval_race_no_replay(lab, attack):
    provider, gateway, desktop, c, events = lab
    desktop.command({"op": "approval_mode", "mode": "strict"})
    page = c.call("phone_step")
    ep = provider.opened[0]
    journal = c.audit
    cancelled = threading.Event()
    with ThreadPoolExecutor() as executor:
        action = executor.submit(c.call, "phone_step", click(page, 2), cancelled)
        prompt = events.get(timeout=1.5)
        assert prompt["reason"] == "send"
        assert "session" not in prompt and ep.actions == []
        state = gateway.pool.device(prompt["device"])
        assert not state.gate.decide("invalid", True)
        assert desktop.status()["pending"][0]["id"] == prompt["id"]
        if attack == "change":
            ep.selected = True
        if attack == "disconnect":
            ep.close()
        if attack == "client_eof":
            c.disconnect()
        if attack == "close":
            assert c.call("phone_close") == "Closed"
        if attack == "handoff":
            assert c.call("phone_handoff", {"session": page["session"]})["human"]
        if attack == "cancel":
            cancelled.set()
        if attack in {"approve", "change", "reject"}:
            request = {
                "op": "decide",
                "device": prompt["device"],
                "id": prompt["id"],
                "allow": attack != "reject",
            }
            if attack == "change":
                with pytest.raises(Fault, match="target_changed"):
                    desktop.command(request)
            else:
                assert desktop.command(request)["accepted"]
        assert not state.gate.decide(prompt["id"], True)
        if attack == "approve":
            result = action.result(timeout=2)
            assert result["dispatched"] and not result["ready"] and result["refreshing"]
            # Initial read, proof, in-memory status, allow, dispatch proof, read-back.
            assert ep.ops == 6
            with pytest.raises(Fault):
                c.call("phone_step", click(page, 2))
        else:
            with pytest.raises(Fault):
                action.result(timeout=2)
        assert not state.gate.decide(prompt["id"], True)
        assert not desktop.status()["pending"]
    assert len(ep.actions) == (1 if attack == "approve" else 0)
    assert any(row["risk"] == "send" for row in journal.rows)
    assert prompt["id"] not in journal.report()
    if attack in {"close", "client_eof"}:
        assert not ep.alive()
        assert not desktop.status()["surfaces"]


def test_a_pending_write_does_not_block_observation(lab):
    p, g, _, c, events = lab
    g.approval.select("strict")
    other = g.client()
    trigger = c.call("phone_step")
    with ThreadPoolExecutor() as executor:
        review = executor.submit(c.call, "phone_step", click(trigger, 2))
        event = events.get(timeout=1)
        page = other.call("phone_step")
        with pytest.raises(Fault, match="device_busy"):
            other.call("phone_step", click(page))
        g.pool.device(event["device"]).gate.decide(event["id"], False)
        with pytest.raises(Fault, match="approval_denied"):
            review.result(timeout=2)
    assert not p.opened[0].actions
    other.disconnect()


def test_device_scope_close_and_human_authority(lab):
    p, g, desktop, c, _ = lab
    other = g.client()
    page = c.call("phone_step")
    another = other.call("phone_step")
    assert page["session"] != another["session"]
    assert len(p.opened) == 1
    with pytest.raises(Fault, match="stale_session"):
        c.call("phone_step", click(another))
    c.call("phone_handoff", {"session": page["session"]})
    with pytest.raises(Fault, match="human_control"):
        other.call("phone_step")
    assert desktop.status()["handoffs"] == ["demo-1"]
    with pytest.raises(Fault, match="human_control"):
        other.call("phone_checkup")
    with pytest.raises(Fault):
        c.call("phone_handoff", {"session": page["session"], "resume": True})
    with pytest.raises(Fault):
        c.call("phone_approve", {"approve": True})
    desktop.command({"op": "resume", "takeover_seq": 1, "device": "demo-1"})
    with pytest.raises(Fault):
        other.call("phone_step", click(another))
    renewed = other.call("phone_step")
    assert renewed["session"] != another["session"]
    c.call("phone_close")
    assert p.opened[0].alive()
    other.call("phone_close")
    assert not p.opened[0].alive()


def test_recovery_never_replays_a_write_or_changes_devices(lab):
    p, g, _, c, _ = lab
    page = c.call("phone_step")
    ep = p.opened[0]
    ep.close()
    p.rows[0]["physical"] = "unexpected"
    g.pool.maintain()
    assert len(p.opened) == 1
    p.rows[0]["physical"] = "sample-1"
    surf = g.pool.device("demo-1").surfaces[True]
    surf.next_attempt = 0
    g.pool.maintain()
    assert len(p.opened) == 2 and not p.opened[1].actions
    with pytest.raises(Fault, match="stale_epoch"):
        c.call("phone_step", click(page))
    rebound = c.call("phone_step")
    assert rebound["session"] != page["session"]
    assert not p.opened[1].actions


def test_multi_device_selection_and_track_interlock(lab):
    p, gateway, desktop, c, _ = lab
    p.rows.append({**p.rows[0], "physical": "b", "device": "demo-2"})
    with pytest.raises(Fault, match="select_device"):
        c.call("phone_connect")
    c.call("phone_connect", {"device": "demo-1"})
    second = gateway.client()
    second.call(
        "phone_connect", {"device": "demo-2", "virtual": False, "fps": 120, "codec": "h265"}
    )
    assert p.opened[1].display == 0 and p.opened[1].video.codec == "h265"
    third = gateway.client()
    p.rows.append({**p.rows[0], "physical": "c", "device": "secure-1", "route": "secure"})
    with pytest.raises(Fault, match="close_other_track_first"):
        third.call("phone_connect", {"device": "secure-1", "virtual": False})
    desktop.command({"op": "takeover", "device": "demo-1"})
    c.call("phone_close")
    second.call("phone_close")
    with pytest.raises(Fault, match="close_other_track_first"):
        third.call("phone_connect", {"device": "secure-1", "virtual": False})
    desktop.command({"op": "resume", "takeover_seq": 1, "device": "demo-1"})
    assert third.call("phone_connect", {"device": "secure-1", "virtual": False})["encrypted"]
    third.disconnect()


def test_protected_observation_and_custom_blocks(lab):
    p, g, d, c, events = lab
    g.policy = Policy(blocked_apps=["org.example.reader"])
    page = c.call("phone_step")
    assert c.call("phone_find_package", {"query": "reader"}) == []
    with ThreadPoolExecutor(1) as workers:
        action = workers.submit(
            c.call, "phone_launch", {"session": page["session"], "package": "org.example.reader"}
        )
        prompt = events.get(timeout=1)
        assert prompt["reason"] == "guarded" and not p.opened[0].actions
        assert d.command(dict(op="decide", id=prompt["id"], device=prompt["device"], allow=False))[
            "accepted"
        ]
        with pytest.raises(Fault, match="approval_denied"):
            action.result(timeout=1)
    p.opened[0].sensitive = True
    assert c.call("phone_step")["controls"] == []
    shot = c.call("phone_see")
    assert shot["projection"] == "blocked" and not shot["buttons"]
    assert c.call("phone_elements")["items"] == []
    with pytest.raises(Fault):
        c.call("phone_step", click(page))
    assert not p.opened[0].actions


def test_unknown_dispatch_is_never_replayed(lab):
    p, _, _, c, _ = lab
    page = c.call("phone_step")
    ep = p.opened[0]

    def interrupted(op, args):
        ep.actions.append(op)
        raise ConnectionError("private untrusted upstream detail")

    ep.dispatch = interrupted
    with pytest.raises(Fault, match="^dispatch_outcome_unknown$"):
        c.call("phone_step", click(page))
    with pytest.raises(Fault, match="observe_again"):
        c.call("phone_step", click(page))
    assert ep.actions == ["tap"]


def test_smart_wait_uses_observation_not_a_clock_tick(lab):
    p, _, _, c, _ = lab
    page = c.call("phone_step")
    ep = p.opened[0]
    old = ep.snapshot

    def snap():
        result = old()
        result["nodes"][0]["text"] = "12:31" if ep.actions else "Notes"
        return result

    ep.snapshot = snap
    waits = []

    def event(since, timeout):
        waits.append((since, timeout))
        ep.selected = True
        ep.change()
        return True

    def nothing(op, _args):
        ep.actions.append(op)
        return {"dispatched": True}

    ep.wait_change = event
    ep.dispatch = nothing
    start = time.monotonic()
    result = c.call("phone_step", click(page, wait_ms=5000))
    assert result["ready"] and result["controls"][1]["selected"]
    assert len(waits) == 1 and time.monotonic() - start < 1


def test_rejects_bad_input_before_access(lab):
    p, _, _, c, _ = lab
    assert len(CATALOG) == 15
    for name, args in [
        ("phone_connect", {"virtual": 1}),
        ("phone_key", {"name": "power", "session": "x"}),
        ("phone_step", {"action": "launch", "target": "pkg.name"}),
        ("phone_step", {"action": "text", "session": "x", "target": "\ud800"}),
        ("phone_step", {"wait_ms": False}),
        ("phone_step", {"approved": True}),
        ("phone_step", {"action": "read", "target": "unexpected"}),
        ("phone_text", {"session": "x", "text": "a" * 4097}),
        ("phone_swipe", {"session": "x", "x": 1, "y": 1}),
    ]:
        with pytest.raises(Fault):
            c.call(name, args)
    assert not p.opened
    assert validated("phone_connect", {})["virtual"] is True


def test_audit_export_filters_all_parameters_and_refuses_tampering(lab, tmp_path):
    _, _, _, c, _ = lab
    page = c.call("phone_step")
    c.call("phone_step", click(page, 0))
    untrusted = "<img src=x onerror=alert('x')>"
    c.call("phone_step", {"action": "text", "target": untrusted, "session": page["session"]})
    journal = c.audit
    c.call("phone_close")
    assert journal.task != c.audit.task
    html = load_report(journal.path)
    assert "default-src 'none'" in html and "<table>" in html
    for sensitive in (untrusted, page["session"], page["controls"][0]["ref"], "org.example.notes"):
        assert sensitive not in html + journal.path.read_text(encoding="utf-8")
    with journal.path.open("a", encoding="utf-8") as out:
        out.write(json.dumps({**journal.rows[0], "action": "<script>"}) + "\n")
    with pytest.raises(ValueError):
        load_report(journal.path)
    assert "本地任务记录" in Journal(tmp_path).report()


def test_human_input_bound_to_video_and_control_epoch(lab):
    provider, gateway, desktop, client, _ = lab
    page = client.call("phone_connect")
    ep = provider.opened[0]
    command = {
        "op": "input",
        "device": page["device"],
        "virtual": True,
        "action": "tap",
        "arguments": {"width": 360, "height": 640, "x": 100, "y": 252},
        "stream": ep.video.stream,
        "generation": ep.video.generation,
        "epoch": 0,
    }
    with pytest.raises(Fault):
        desktop.command(command)
    client.call("phone_handoff", {"session": page["session"]})
    desktop.command({"op": "open", "options": {"device": page["device"], "virtual": True}})
    command["epoch"] = desktop.status()["surfaces"][0]["epoch"]
    for invalid in ({"epoch": True}, {"generation": True}, {"stream": "stale"}, {"generation": 2}):
        with pytest.raises(Fault):
            desktop.command({**command, **invalid})
    assert not ep.actions
    assert desktop.command(command)["dispatched"]
    assert ep.selected
    desktop.command({"op": "resume", "takeover_seq": 1, "device": page["device"]})
    reentered = desktop.command({"op": "takeover", "device": page["device"]})
    with pytest.raises(Fault, match="stale_epoch"):
        desktop.command(command)
    command["epoch"] = reentered["epoch"]
    ep.sensitive = True
    assert desktop.command(command)["dispatched"]
    ep.sensitive = False
    old_snapshot = ep.snapshot

    def rotated():
        ep.video.configure("h264", 640, 360)
        return old_snapshot()

    ep.snapshot = rotated
    with pytest.raises(Fault, match="display_changed"):
        desktop.command(command)
    assert ep.actions == ["tap", "tap"]


def test_reopen_same_size_invalidates_grant_and_old_manual_input(lab):
    p, _, desktop, _, _ = lab
    first = desktop.command({"op": "open"})
    target = {"device": first["device"], "virtual": True}
    initial = desktop.command({"op": "takeover", **target})
    token = desktop.command({"op": "video_ticket", **target})["ticket"]
    before = p.opened[0].video
    desktop.command({"op": "close", "pane": first["pane"]})
    desktop.command({"op": "open"})
    after = p.opened[1].video
    assert before.generation == after.generation and before.stream != after.stream
    with pytest.raises(Fault, match="invalid_grant"):
        desktop.redeem(token)
    with pytest.raises(Fault, match="display_changed"):
        desktop.command(
            {
                "op": "input",
                **target,
                "stream": before.stream,
                "generation": before.generation,
                "epoch": initial["epoch"],
                "action": "key",
                "arguments": {"name": "back"},
            }
        )
    assert not p.opened[1].actions


def test_inactive_alias_cannot_take_over_a_different_track(lab):
    provider, gateway, desktop, c, _ = lab
    provider.rows.append(
        {**provider.rows[0], "physical": "second", "device": "secure-2", "route": "secure"}
    )
    c.call("phone_checkup", {"device": "demo-1"})
    active = gateway.client()
    active.call("phone_connect", {"device": "secure-2", "virtual": False})
    with pytest.raises(Fault, match="display_unavailable"):
        desktop.command({"op": "takeover", "device": "demo-1"})
    desktop.command({"op": "takeover", "device": "secure-2"})
    active.call("phone_close")
    with pytest.raises(Fault, match="close_other_track_first"):
        c.call("phone_checkup", {"device": "demo-1"})
    desktop.command({"op": "resume", "takeover_seq": 1, "device": "secure-2"})
    assert len(c.call("phone_checkup", {"device": "demo-1"})["checks"]) == 6


def test_manual_disconnect_during_focus_check_cannot_dispatch(lab):
    provider, _, desktop, _, _ = lab
    pane = desktop.command({"op": "open"})
    ep = provider.opened[0]
    assert desktop.status()["panes"] == [pane]
    epoch = desktop.command({"op": "takeover", "device": pane["device"]})["epoch"]
    cancel = threading.Event()
    snapshot = ep.snapshot

    def interrupt():
        cancel.set()
        return snapshot()

    ep.snapshot = interrupt
    with pytest.raises(Fault):
        desktop.command(
            {
                "op": "input",
                "device": pane["device"],
                "epoch": epoch,
                "virtual": True,
                "stream": ep.video.stream,
                "generation": ep.video.generation,
                "action": "key",
                "arguments": {"name": "back"},
            },
            cancel=cancel,
        )
    assert not ep.actions
    desktop.command({"op": "close", "pane": pane["pane"]})
    assert not desktop.status()["panes"]


def test_takeover_keeps_route_reserved_until_the_gate_is_set(lab):
    provider, gateway, desktop, c, _ = lab
    provider.rows.append(
        {**provider.rows[0], "physical": "second", "device": "secure-2", "route": "secure"}
    )
    c.call("phone_connect", {"device": "demo-1"})
    device = gateway.pool.device("demo-1")
    started, finish = threading.Event(), threading.Event()
    transfer = device.transfer

    def delayed(take, epoch=None):
        started.set()
        assert finish.wait(2)
        return transfer(take, epoch)

    device.transfer = delayed
    with ThreadPoolExecutor() as executor:
        pending = executor.submit(desktop.command, {"op": "takeover", "device": "demo-1"})
        assert started.wait(1)
        try:
            c.call("phone_close")
            with pytest.raises(Fault, match="close_other_track_first"):
                c.call("phone_connect", {"device": "secure-2", "virtual": False})
        finally:
            finish.set()
        assert pending.result(timeout=2)["human"]
    with pytest.raises(Fault, match="close_other_track_first"):
        c.call("phone_connect", {"device": "secure-2", "virtual": False})
