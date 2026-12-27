# SPDX-License-Identifier: Apache-2.0
"""USB owner-only input against the real Access client and scrcpy socketpair."""

import select
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_engine_stream import frame
from test_engine_stream import lab as adb_fixture  # noqa: F401

from naiwa.access import Access
from naiwa.contract import Fault
from naiwa.desktop import Desktop
from naiwa.engine.adb import EngineError, receive
from naiwa.gateway import Gateway
from naiwa.pool import Pool
from naiwa.safety import SafetyError

APP = "org.example.web"
WINDOW = f"mCurrentFocus=Window{{dc3 u0 {APP}/.SearchWebView}}"
META = "package:io.naiwa.companion uid:10001\n" + WINDOW
VIEW = dict(
    display=0,
    width=1080,
    height=2160,
    complete=True,
    sensitive=False,
    package=APP,
    revision=17,
    nodes=[],
    masks=[[0, 2080, 1080, 2160]],
)
NODE = dict(
    box=[4, 100, 160, 200],
    window=1,
    enabled=True,
    editable=False,
    focused=True,
    password=False,
    text="",
    inputType=1,
)


@pytest.fixture
def custom(adb_fixture, monkeypatch):  # noqa: F811
    owner, device, bus = adb_fixture
    pool = Pool([owner])
    desk = Desktop(Gateway(pool))
    target = dict(device=device, virtual=False)
    desk.command(dict(op="open", options=target))
    surface = pool.device(device).surfaces[False]
    ep = surface.require()
    peer = bus.peers(ep)
    peer["video"].sendall(frame())
    m = SimpleNamespace(
        ep=ep,
        control=peer["control"],
        meta=META,
        calls=[],
        focus=VIEW,
        full=VIEW,
        status=None,
        token=None,
        surface=surface,
        desk=desk,
    )
    shell = ep.stream.device.shell

    def metadata(script, **kw):
        if script.startswith("cmd package list packages -U"):
            assert "input " not in script
            return m.meta
        return shell(script, **kw)

    def respond(self, op, **kw):
        m.calls.append((op, kw))
        if op == "observe":
            return dict(snapshot=m.focus if kw["focus_only"] else m.full, editor=m.token)
        if op == "owner_insert":
            return dict(status=m.status or ("sent" if kw["text"] else "ready"))
        if op == "edit":
            return dict(dispatched=True, verified=True)
        raise AssertionError(op)

    def insert(text, mode="insert"):
        return desk._manual(
            dict(op="input", action="text", arguments=dict(text=text, mode=mode)),
            surface,
            ep,
            lambda: True,
        )

    monkeypatch.setattr(ep.stream.device, "shell", metadata)
    monkeypatch.setattr(Access, "_send", respond)
    m.insert = insert
    try:
        yield m
    finally:
        desk.close()
        pool.close()


def test_ascii_checks_ime_then_sends_one_scrcpy_packet(custom):
    m = custom
    assert m.insert("a b!") == {"dispatched": True}
    assert m.calls == [
        ("observe", dict(display=0, focus_only=True)),
        ("observe", dict(display=0, focus_only=False)),
        ("owner_insert", dict(display=0, package=APP, revision=17, uid=10001, text="")),
    ]
    assert receive(m.control, 9) == b"\x01\x00\x00\x00\x04a b!"
    with pytest.raises(PermissionError):
        m.ep.owner_insert(VIEW, "again", lambda: True)


@pytest.mark.parametrize("value", ["测试", "中文abc🌙", "a" * 301])
def test_custom_commit_is_atomic_and_uses_no_scrcpy_packet(custom, value):
    m = custom
    m.focus = m.full = {**VIEW, "nodes": [NODE]}
    assert m.insert(value) == {"dispatched": True}
    assert m.calls[-1] == (
        "owner_insert",
        dict(display=0, package=APP, revision=17, uid=10001, text=value),
    )
    assert not select.select([m.control], [], [], 0)[0]


@pytest.mark.parametrize(
    "bad",
    [
        {"sensitive": True},
        {"complete": False},
        {"payment": True},
        {"window_titles": ["确认支付"]},
        {"nodes": [dict(NODE, password=True)]},
        {"nodes": [dict(NODE, inputType=0x800E1)]},
        {"nodes": [dict(NODE, text="付款金额")]},
        {"nodes": [dict(NODE, text="密码")]},
        {"nodes": [NODE, NODE]},
        {"package": "org.example.wallet"},
        {"stale": True},
    ],
)
def test_never_fall_back_from_protected_or_ambiguous_evidence(custom, bad):
    m = custom
    for side in ("focus", "full"):
        m.focus = m.full = VIEW
        setattr(m, side, {**VIEW, **bad})
        with pytest.raises((Fault, SafetyError)):
            m.insert("abc")
        assert all(op == "observe" for op, _ in m.calls)
        assert not select.select([m.control], [], [], 0)[0]


@pytest.mark.parametrize(
    ("status", "code"),
    [
        ("unavailable", "owner_keyboard_required"),
        ("denied", "screen_protected"),
        ("unknown", "dispatch_outcome_unknown"),
    ],
)
def test_no_retry_or_optimistic_ascii_on_ime_failure(custom, status, code):
    m = custom
    m.status = status
    with pytest.raises(Fault, match=code):
        m.insert("abc")
    assert [op for op, _ in m.calls].count("owner_insert") == 1
    assert not select.select([m.control], [], [], 0)[0]


def test_missing_ime_and_payment_activity(custom):
    m = custom
    m.meta = WINDOW
    with pytest.raises(Fault, match="owner_keyboard_required"):
        m.insert("中文")
    m.meta = META.replace("SearchWebView", "WalletPayUI")
    with pytest.raises(Fault, match="screen_protected"):
        m.insert("abc")
    assert all(op == "observe" for op, _ in m.calls)


def test_ime_preflight_cannot_outlive_local_authority(custom):
    m = custom
    snap = m.ep.snapshot()
    with pytest.raises(EngineError, match="gesture_cancelled"):
        m.ep.owner_insert(snap, "abc", lambda: m.calls[-1][0] != "owner_insert")
    assert m.calls[-1][0] == "owner_insert"
    assert not select.select([m.control], [], [], 0)[0]


def test_wireless_transport_never_reaches_owner_ime(custom, monkeypatch):
    ep = custom.ep
    wifi = replace(ep.record.entry, route="wifi")
    monkeypatch.setattr(ep, "record", replace(ep.record, entry=wifi))
    monkeypatch.setattr(ep.stream.device, "entry", wifi)
    with pytest.raises(PermissionError, match="screen_protected"):
        ep.owner_insert(ep.snapshot(), "abc", lambda: True)
    assert all(op == "observe" for op, _ in custom.calls)


def test_unknown_unicode_commit_never_replays(custom):
    custom.status = "unknown"
    with pytest.raises(Fault, match="dispatch_outcome_unknown"):
        custom.insert("测试")
    assert [op for op, _ in custom.calls] == ["observe", "observe", "owner_insert"]
    assert not select.select([custom.control], [], [], 0)[0]


def test_no_custom_route_for_agent_replace_or_regular_editor(custom):
    m = custom
    m.ep.snapshot()
    with pytest.raises(PermissionError, match="fresh_focus_required"):
        m.ep.dispatch("text", dict(text="abc", owner_insert=True))
    with pytest.raises(Fault, match="editor_unverified"):
        m.insert("abc", "replace")
    m.focus = {**VIEW, "nodes": [dict(NODE, editable=True)]}
    m.token = "one-use"
    assert m.insert("中文") == {"dispatched": True}
    assert m.calls[-1][0] == "edit"
    with pytest.raises(PermissionError, match="fresh_focus_required"):
        m.ep._shared.access(False).text(0, "again")
    assert not any(op == "owner_insert" for op, _ in m.calls)
