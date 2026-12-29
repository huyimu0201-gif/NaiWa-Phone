# SPDX-License-Identifier: Apache-2.0
"""Desktop capabilities with isolated fixtures. No OS clipboard, phone or client paths."""

import json
import queue
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from naiwa.config import CLIENTS, inject, source_command
from naiwa.contract import CATALOG, Fault
from naiwa.demo import DemoProvider
from naiwa.desktop import Desktop
from naiwa.gateway import Gateway
from naiwa.pool import Pool
from naiwa.safety import Policy
from naiwa.studio import COMMANDS, operation

DISPLAY = {"device": "demo-1", "virtual": True}
EDITOR = {"width": 360, "height": 640, "x": 126, "y": 178}


@pytest.fixture
def studio():
    provider = DemoProvider(2)
    events = queue.Queue()
    pool = Pool([provider], notify=lambda row: events.put(row) if row else None, approval_seconds=2)
    desktop = Desktop(Gateway(pool, Policy(["org.example.hidden"])))
    try:
        yield desktop, provider, events
    finally:
        desktop.close()
        pool.close()


def manual(studio):
    desktop, provider, _ = studio
    pane = desktop.command({"op": "open", "options": DISPLAY})
    epoch = desktop.command({"op": "takeover", **DISPLAY})["epoch"]
    surface = desktop.status()["surfaces"][0]
    video = surface["video"]
    binding = {
        **DISPLAY,
        "epoch": epoch,
        "stream": video["stream"],
        "generation": video["generation"],
    }
    return desktop, provider.opened[0], pane["pane"], binding


def submit(desktop, binding, action, **arguments):
    return desktop.command({"op": "input", **binding, "action": action, "arguments": arguments})


def test_schema_is_closed_for_every_desktop_operation():
    assert "phone_checkup" in CATALOG
    assert {f"phone_{op}" for op in COMMANDS} & CATALOG.keys() == {"phone_close", "phone_checkup"}
    for op, (required, optional) in COMMANDS.items():
        fields = {
            key: kind() if kind is not str else "x"
            for key, kind in {**required, **optional}.items()
        }
        if op == "input":
            # An optional touch reference is valid only for the just-tapped editor.
            with pytest.raises(Fault, match="invalid_local_request"):
                operation({"op": op, **fields})
            fields.update(action="key", arguments={"name": "space"}, after_touch="press-0001")
            assert operation({"op": op, **{k: fields[k] for k in required}}) == op
        if op == "resume":
            fields["takeover_seq"] = 1
        assert operation({"op": op, **fields}) == op
        with pytest.raises(Fault, match="invalid_local_request"):
            operation({"op": op, **fields, "extra": False})
        for key in required:
            with pytest.raises(Fault, match="invalid_local_request"):
                operation({"op": op, **{k: v for k, v in fields.items() if k != key}})
        for key, value in fields.items():
            wrong = True if type(value) is int else 1
            with pytest.raises(Fault, match="invalid_local_request"):
                operation({"op": op, **fields, key: wrong})
    for data in [None, [], {}, {"op": []}, {"op": "guide", "brand": "\udfff"}, {"op": "shell"}]:
        with pytest.raises(Fault, match="invalid_local_request"):
            operation(data)


def test_six_checks_and_brand_guidance(studio):
    desktop, provider, _ = studio
    result = desktop.command({"op": "checkup", **DISPLAY})
    assert result["virtual"] and result["guide"]["steps"] == ["Offline demo"]
    assert [row["name"] for row in result["checks"]] == [
        "adb",
        "video",
        "virtual_display",
        "touch",
        "unicode",
        "accessibility",
    ]
    assert provider.opened == []
    for brand in ("xiaomi", "oplus", "vivo", "honor", "huawei", "samsung", "pixel", "generic"):
        guide = desktop.command({"op": "guide", "brand": brand, "api": 29})
        assert set(guide) == {"name", "developer_options", "troubleshooting", "wireless", "usb"}
        assert "USB" in guide["wireless"]
        assert "Wi-Fi" in desktop.command({"op": "guide", "brand": brand, "api": 33})["wireless"]
    with pytest.raises(Fault, match="invalid_brand"):
        desktop.command({"op": "guide", "brand": "other"})
    with pytest.raises(Fault, match="invalid_api"):
        desktop.command({"op": "guide", "brand": "pixel", "api": -1})
    manual(studio)
    with pytest.raises(Fault):
        desktop.command({"op": "checkup", **DISPLAY})
    assert provider.opened[0].actions == []


def test_agent_lanes_follow_actual_leases_and_single_reviews(studio):
    desktop, provider, events = studio
    desktop.command({"op": "approval_mode", "mode": "strict"})
    first, second = desktop.gateway.client(), desktop.gateway.client()
    first.identify("codex_cli_rs")
    second.identify("some private client name")
    try:
        with pytest.raises(Fault):
            second.call("phone_connect", {"device": "unknown-device"})
        assert not desktop.status()["agents"]
        one = first.call("phone_connect", DISPLAY)
        two = second.call("phone_connect", {"device": "demo-2", "virtual": False})
        screen = first.call("phone_step")
        rows = desktop.status()["agents"]
        assert [(row["client"], row["device"], row["virtual"]) for row in rows] == [
            ("codex", "demo-1", True),
            ("agent", "demo-2", False),
        ]
        assert all(row["phase"] == "working" for row in rows)
        assert rows[0]["steps"] == 2
        assert not any(
            v in str(rows) for v in [one["session"], two["session"], "private", "unknown-device"]
        )
        with ThreadPoolExecutor() as executor:
            future = executor.submit(
                first.call,
                "phone_step",
                {
                    "session": one["session"],
                    "action": "click",
                    "target": screen["controls"][2]["ref"],
                },
            )
            event = events.get(timeout=2)
            status = desktop.status()
            assert event["task"] == rows[0]["task"]
            assert status["pending"][0]["task"] == event["task"]
            assert [row["phase"] for row in status["agents"]] == ["approval_pending", "working"]
            decision = {"op": "decide", "device": "demo-1", "id": event["id"], "allow": False}
            assert desktop.command(decision)["accepted"]
            with pytest.raises(Fault):
                future.result(timeout=2)
            with pytest.raises(Fault, match="expired_review"):
                desktop.command({**decision, "allow": True})
        assert provider.opened[0].actions == []
        assert desktop.status()["agents"][0]["phase"] == "denied"
        second.call("phone_handoff", {"session": two["session"]})
        assert desktop.status()["agents"][1]["phase"] == "handoff"
        desktop.command({"op": "resume", "takeover_seq": 1, "device": "demo-2"})
        assert desktop.status()["agents"][1]["phase"] == "working"
        second.call("phone_close")
        assert desktop.status()["agents"][1]["phase"] == "done"
        task = rows[1]["task"]
        desktop.gateway._lanes[task] = desktop.gateway._lanes[task][0], 0.1
        assert [row["task"] for row in desktop.status()["agents"]] == [rows[0]["task"]]
    finally:
        first.disconnect()
        second.disconnect()


def test_apps_manual_power_and_permissions(studio, monkeypatch):
    desktop, ep, _, binding = manual(studio)
    caps = desktop.status()["surfaces"][0]["capabilities"]
    assert caps == dict(files=True, power=True, shortcuts=True, touch=False)
    apps = {"op": "apps", **DISPLAY}
    assert desktop.command({**apps, "query": "Notes"}) == {
        "packages": ["org.example.notes"],
        "apps": [{"name": "Notes", "package": "org.example.notes"}],
    }
    with pytest.raises(Fault, match="invalid_query"):
        desktop.command({**apps, "query": "*"})
    monkeypatch.setattr(
        ep, "packages", lambda _: ["org.example.hidden", "org.example.reader", "bad"]
    )
    assert desktop.command({**apps, "query": ""}) == {
        "packages": ["org.example.reader"],
        "apps": [{"name": "Reader", "package": "org.example.reader"}],
    }
    # A local Agent deny list never filters the owner's launcher or input.
    desktop.gateway.policy = Policy(["org.example.reader"])
    assert desktop.command({**apps, "query": ""})["packages"] == ["org.example.reader"]
    assert submit(desktop, binding, "launch", package="org.example.reader") == {"dispatched": True}
    assert ep.package == "org.example.reader"
    with pytest.raises(Fault, match="display_changed"):
        submit(desktop, binding, "power", on=False)
    binding["generation"] = ep.video.generation
    assert submit(desktop, binding, "power", on=False)["dispatched"] and not ep.screen_on
    for action, args in [
        ("power", {"on": 1}),
        ("shortcut", {"name": "paste"}),
        ("text", {"text": "x", "wait_ms": 0}),
        ("tap", {**EDITOR, "session": "x"}),
        ("", {}),
        ("shell", {}),
    ]:
        with pytest.raises(Fault):
            submit(desktop, binding, action, **args)
    ep.sensitive = True
    assert submit(desktop, binding, "power", on=True)["dispatched"]
    desktop.command({"op": "resume", "takeover_seq": 1, **DISPLAY})
    with pytest.raises(Fault, match="stale_epoch"):
        submit(desktop, binding, "power", on=True)
    assert ep.actions == ["launch", "power", "power"]


def test_explicit_copy_and_ime_use_exact_utf16_selection(studio, monkeypatch):
    desktop, ep, _, binding = manual(studio)
    copy = {"op": "copy", **binding}
    with pytest.raises(Fault, match="editor_unverified"):
        desktop.command(copy)
    submit(desktop, binding, "tap", **EDITOR)
    draft = "你好🌙 世界"
    submit(desktop, binding, "text", text=draft)
    with pytest.raises(Fault, match="selection_unverified"):
        desktop.command(copy)
    submit(desktop, binding, "shortcut", name="select_all")
    assert desktop.command(copy) == {"text": draft}
    assert draft not in json.dumps(desktop.status(), ensure_ascii=False)
    raw = ep.snapshot()
    raw["nodes"][1].update(selection_start=2, selection_end=4)
    with monkeypatch.context() as m:
        m.setattr(ep, "snapshot", lambda: raw)
        assert desktop.command(copy) == {"text": "🌙"}
        for change in [
            {"selection_end": 3},
            {"selection_end": 90},
            {"selection_end": True},
            {"password": True},
            {"enabled": False},
            {"focused": False},
            {"text": "password"},
        ]:
            old = raw["nodes"][1].copy()
            raw["nodes"][1].update(change)
            with pytest.raises(Fault):
                desktop.command(copy)
            raw["nodes"][1] = old
    submit(desktop, binding, "text", text="雨")
    assert ep.value == "雨"
    submit(desktop, binding, "shortcut", name="newline")
    assert ep.value == "雨\n"
    assert submit(desktop, binding, "text", text="password")["dispatched"]
    assert ep.actions == ["tap", "text", "shortcut", "text", "shortcut", "text"]


def test_owner_typing_ignores_split_keyword_but_rejects_stale_editor(studio):
    desktop, ep, _, binding = manual(studio)
    submit(desktop, binding, "tap", **EDITOR)
    submit(desktop, binding, "text", text="pa")
    ep.value = ""  # device dropped the old write before the next observation
    assert submit(desktop, binding, "text", text="ssword")["dispatched"]
    for stale in [{"stream": "other"}, {"generation": 0}, {"epoch": binding["epoch"] + 1}]:
        with pytest.raises(Fault, match="stale_epoch|display_changed"):
            submit(desktop, {**binding, **stale}, "text", text="hello")
    assert ep.actions == ["tap", "text", "text"]


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize("source", [False, True])
def test_native_merge_is_lossless_ui_preview_is_independent(studio, client, source):
    desktop = studio[0]
    doc = {
        "codex": '# private marker\r\n[project]\r\nkey = "private value"\r\n',
        "dsh": "- id: old-plugin\r\n  name: private-marker\r\n",
    }.get(client, '{\r\n // private marker\r\n "setting":"private value",\r\n}\r\n')
    data = {"op": "config_preview", "client": client, "source": source, "original": "\ufeff" + doc}
    result = desktop.command(data)
    command, prefix = source_command() if source else ("naiwa-phone", ())
    assert result["merged"].encode() == inject(
        data["original"].encode(), client, command=command, prefix=prefix
    )
    assert (
        result["changed"] and "private" in result["merged"] and "private" not in result["preview"]
    )
    assert result["preview"] == desktop.command({**data, "original": ""})["preview"]
    assert "+ " in result["diff"] and "private" not in result["diff"]
    assert "naiwa_phone" in result["preview"] and "stdio" in result["preview"]
    if source:
        assert command not in result["preview"] and prefix[-1] not in result["preview"]
        assert "<Python>" in result["preview"] and "<checkout>/run.py" in result["preview"]
        assert command not in result["diff"] and prefix[-1] not in result["diff"]
    identical = desktop.command({**data, "original": result["merged"]})
    assert not identical["changed"] and identical["diff"] == ""


def test_native_merge_conflicts_never_echo_or_choose_a_file(studio):
    desktop = studio[0]
    data = {
        "op": "config_preview",
        "client": "cursor",
        "original": '{"mcpServers":{"naiwa_phone":{"command":"private value","disabled":true}}}',
    }
    with pytest.raises(Fault, match="^existing_registration$"):
        desktop.command(data)
    fixed = desktop.command({**data, "replace": True})
    assert '"disabled":true' in fixed["merged"] and "disabled" not in fixed["preview"]
    assert all(term not in fixed["diff"] for term in ["private value", "disabled"])
    assert "- command = <已隐藏原值>" in fixed["diff"]
    assert '+ command = "naiwa-phone"' in fixed["diff"] and "+ args" in fixed["diff"]
    for extra in [{"path": "x"}, {"command": "x"}, {"client": "x"}, {"name": "x"}]:
        with pytest.raises(Fault):
            desktop.command({**data, **extra})


def test_demo_file_push_pull_single_use_and_no_overwrite(studio, tmp_path):
    desktop, _, _, binding = manual(studio)
    source, dest = tmp_path / "fixture.bin", tmp_path / "copy.bin"
    content = b"single-file fixture"
    source.write_bytes(content)
    push = {**binding, "op": "file_push", "path": str(source)}
    pull = {**binding, "op": "file_pull", "path": str(dest)}
    with pytest.raises(Fault, match="invalid_file"):
        desktop.command({**push, "path": source.name})
    with pytest.raises(Fault, match="invalid_file"):
        desktop.command({**push, "path": str(tmp_path / ".." / source.name)})
    assert desktop.command(push) == {"bytes": len(content)}
    with pytest.raises(Fault, match="shared_file_pending"):
        desktop.command(push)
    assert source.name not in str(desktop.status())
    with pytest.raises(Fault, match="destination_exists"):
        desktop.command({**pull, "path": str(source)})
    assert desktop.command(pull) == {"bytes": len(content)}
    assert dest.read_bytes() == source.read_bytes() == content
    with pytest.raises(Fault, match="no_shared_file"):
        desktop.command({**pull, "path": str(tmp_path / "other.bin")})


@pytest.mark.parametrize("invalidate", ["resume", "close", "switch", "rotate", "expire"])
def test_pending_file_revoked(studio, tmp_path, invalidate):
    desktop, ep, pane, binding = manual(studio)
    source = tmp_path / "sample.txt"
    source.write_text("offline", encoding="utf-8")
    desktop.command({**binding, "op": "file_push", "path": str(source)})
    if invalidate == "resume":
        desktop.command({"op": "resume", "takeover_seq": 1, **DISPLAY})
    elif invalidate == "close":
        desktop.command({"op": "close", "pane": pane})
    elif invalidate == "switch":
        desktop.command({"op": "open", "options": {"device": "demo-2"}})
    elif invalidate == "rotate":
        ep.video.configure("h264", 640, 360)
    else:
        item, stamp, _, data = desktop.transfers._demo
        desktop.transfers._demo = (item, stamp, 0, data)
    desktop.transfers.sweep()
    assert desktop.transfers._demo is None
    dest = tmp_path / "result.txt"
    with pytest.raises(Fault):
        desktop.command({**binding, "op": "file_pull", "path": str(dest)})
    assert not dest.exists()


def test_handoff_cancels_slow_file_without_blocking_device_io(studio, monkeypatch, tmp_path):
    desktop, _, _, binding = manual(studio)
    source = tmp_path / "fixture.bin"
    source.write_bytes(b"test")
    started, finish = threading.Event(), threading.Event()

    def delayed(path):
        started.set()
        assert finish.wait(2)
        return path.read_bytes()

    monkeypatch.setattr("naiwa.studio_files.read_local", delayed)
    request = {**binding, "op": "file_push", "path": str(source)}
    with ThreadPoolExecutor() as executor:
        future = executor.submit(desktop.command, request)
        assert started.wait(2)
        try:
            with pytest.raises(Fault, match="transfer_busy"):
                desktop.command(request)
            desktop.command({"op": "resume", "takeover_seq": 1, **DISPLAY})
        finally:
            finish.set()
        with pytest.raises(Fault, match="transfer_cancelled"):
            future.result(timeout=2)
    assert desktop.transfers._demo is None
