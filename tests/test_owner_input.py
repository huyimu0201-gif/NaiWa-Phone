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
    input_context=[1, True, None, []],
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
        edit_result=dict(dispatched=True, verified=True),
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
            if isinstance(m.edit_result, Exception):
                raise m.edit_result
            return m.edit_result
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


def test_physical_ascii_uses_one_scrcpy_packet_without_tree_or_ime(custom):
    m = custom
    m.meta = ""
    assert m.insert("a b!") == {"dispatched": True}
    assert not m.calls
    assert receive(m.control, 9) == b"\x01\x00\x00\x00\x04a b!"
    with pytest.raises(PermissionError, match="manual_frame_required"):
        m.ep.manual_dispatch("text", {"text": "bad"})


@pytest.mark.parametrize("value", ["测试", "中文abc🌙", "a" * 301])
def test_custom_commit_is_atomic_and_uses_no_scrcpy_packet(custom, value):
    m = custom
    m.focus = m.full = {**VIEW, "nodes": [NODE]}
    assert m.insert(value) == {"dispatched": True}
    assert m.calls[-1] == (
        "owner_insert",
        dict(display=0, uid=10001, text=value),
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
        {"package": "com.android.launcher", "nodes": [dict(NODE, package="com.taobao.taobao")]},
        {"package": "com.android.systemui", "complete": False, "nodes": []},
        {"nodes": [dict(NODE, **{"class": "org.xwalk.core.XWalkView"})]},
    ],
)
def test_usb_owner_can_type_even_without_usable_accessibility(custom, bad):
    m = custom
    m.focus = m.full = {**VIEW, **bad}
    assert m.insert("abc")["dispatched"]
    assert receive(m.control, 8) == b"\x01\x00\x00\x00\x03abc"
    assert m.insert("机主输入")["dispatched"]
    assert [op for op, _ in m.calls] == ["observe", "owner_insert"]
    assert m.calls[-1][1] == dict(display=0, uid=10001, text="机主输入")
    assert not select.select([m.control], [], [], 0)[0]


@pytest.mark.parametrize(
    ("status", "code"),
    [
        ("unavailable", "owner_keyboard_required"),
        ("denied", "owner_keyboard_required"),
        ("unknown", "dispatch_outcome_unknown"),
    ],
)
def test_no_retry_on_ime_failure(custom, status, code):
    m = custom
    m.status = status
    with pytest.raises(Fault, match=code):
        m.insert("中文")
    assert [op for op, _ in m.calls].count("owner_insert") == 1
    assert not select.select([m.control], [], [], 0)[0]


def test_missing_ime_and_payment_activity(custom):
    m = custom
    m.meta = WINDOW
    with pytest.raises(Fault, match="owner_keyboard_required"):
        m.insert("中文")
    m.meta = META.replace("SearchWebView", "WalletPayUI")
    assert m.insert("机主")["dispatched"]
    assert [op for op, _ in m.calls] == ["observe", "observe", "owner_insert"]


def test_ime_preflight_cannot_outlive_local_authority(custom, monkeypatch):
    m = custom
    live = True
    original = m.ep.stream.device.shell

    def lose_authority(*args, **kwargs):
        nonlocal live
        live = False
        return original(*args, **kwargs)

    monkeypatch.setattr(m.ep.stream.device, "shell", lose_authority)
    with pytest.raises(EngineError, match="gesture_cancelled"):
        m.ep.manual_dispatch("text", {"text": "机主", "_live": lambda: live})
    assert [op for op, _ in m.calls] == ["observe"]
    assert not select.select([m.control], [], [], 0)[0]


def test_wireless_transport_never_reaches_usb_owner_ime(custom, monkeypatch):
    ep = custom.ep
    wifi = replace(ep.record.entry, route="wifi")
    monkeypatch.setattr(ep, "record", replace(ep.record, entry=wifi))
    monkeypatch.setattr(ep.stream.device, "entry", wifi)
    with pytest.raises(PermissionError, match="unicode_input_unavailable"):
        ep.manual_dispatch("text", {"text": "机主", "_live": lambda: True})
    assert not custom.calls


def test_unknown_unicode_commit_never_replays(custom):
    custom.status = "unknown"
    with pytest.raises(Fault, match="dispatch_outcome_unknown"):
        custom.insert("测试")
    assert [op for op, _ in custom.calls] == ["observe", "owner_insert"]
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


@pytest.fixture
def missing_action(custom):
    m = custom
    m.token = "one-use"
    m.full = m.focus = {
        **VIEW,
        "nodes": [dict(NODE, editable=True, selection_start=-1, selection_end=-1)],
        "input_context": [1, True, 12, []],
        "editor_session": "view-1",
    }
    m.edit_result = dict(dispatched=False, status="missing_set_text", fallback=m.token)
    return m


@pytest.mark.parametrize("value", ["中文", "🌙春风", "abc测试🙂"])
def test_missing_set_text_exchanges_owner_grant_once_without_clipboard(missing_action, value):
    m = missing_action
    assert m.insert(value) == {"dispatched": True}
    assert [op for op, _ in m.calls] == ["observe", "edit", "owner_insert"]
    assert m.calls[1][1]["owner"] is True
    assert m.calls[2][1] == dict(display=0, uid=10001, text=value, fallback=m.token)
    with pytest.raises(PermissionError, match="fresh_focus_required"):
        m.ep._shared.access(False).text(0, "again", owner=True)
    assert not select.select([m.control], [], [], 0)[0]


@pytest.mark.parametrize("status", ["changed", "unavailable", "denied", "unknown"])
def test_fallback_rejection_or_unknown_never_replays(missing_action, status):
    m = missing_action
    m.status = status
    code = {
        "changed": "target_changed",
        "unknown": "dispatch_outcome_unknown",
    }.get(status, "owner_keyboard_required")
    with pytest.raises(Fault, match=code):
        m.insert("中文")
    assert [op for op, _ in m.calls] == ["observe", "edit", "owner_insert"]
    assert not select.select([m.control], [], [], 0)[0]


@pytest.mark.parametrize(
    "reply",
    [
        {},
        dict(dispatched=False, verified=False),
        dict(dispatched=False, status="missing_set_text"),
        dict(dispatched=False, status="missing_set_text", fallback="another"),
        dict(dispatched=True, verified=False, status="missing_set_text", fallback="one-use"),
        PermissionError("access_denied"),
        ConnectionError("access_lost"),
    ],
)
def test_no_ime_replay_after_rejected_unverified_or_lost_access_edit(missing_action, reply):
    m = missing_action
    m.edit_result = reply
    with pytest.raises(Fault, match="dispatch_outcome_unknown|input_unverified"):
        m.insert("中文")
    assert [op for op, _ in m.calls] == ["observe", "edit"]
    assert not select.select([m.control], [], [], 0)[0]


def test_agent_never_receives_missing_action_fallback_even_with_forged_flags(missing_action):
    m = missing_action
    m.ep.snapshot()
    with pytest.raises(PermissionError, match="edit_not_accepted"):
        m.ep.dispatch("text", dict(text="测试", owner=True, fallback=m.token))
    assert [op for op, _ in m.calls] == ["observe", "edit"]
    assert "owner" not in m.calls[1][1]
    assert not select.select([m.control], [], [], 0)[0]


def test_queued_owner_unicode_rechecks_same_view_before_edit_or_ime(missing_action):
    from naiwa.studio_touch import TouchReceipt

    m = missing_action
    receipt = TouchReceipt("tap", "pane", "screen", 1, 1, 0, 80, 90, None, 1)
    fields = dict(op="input", action="text", arguments=dict(text="你好"))
    m.focus = {**m.full, "editor_session": "view-2"}
    with pytest.raises(Fault, match="target_changed"):
        m.desk._manual(fields, m.surface, m.ep, lambda: True, receipt)
    assert [op for op, _ in m.calls] == ["observe", "observe"]
    assert not select.select([m.control], [], [], 0)[0]


def test_physical_owner_tap_swipe_and_navigation_ignore_unreadable_widgets(custom):
    from naiwa.engine.input import _KEY, _POINTER

    m = custom
    m.full = m.focus = {
        **VIEW,
        "complete": False,
        "package": "com.android.launcher",
        "nodes": [dict(NODE, package="com.taobao.taobao")],
    }
    surface = m.surface

    def send(action, arguments):
        return m.desk.command(
            dict(
                op="input",
                action=action,
                arguments=arguments,
                device=surface.target.device,
                virtual=False,
                stream=surface.video.stream,
                generation=surface.video.generation,
                epoch=surface.device.desktop_epoch,
            )
        )

    point = dict(width=m.ep.width, height=m.ep.height, x=37, y=69, ms=20)
    m.control.settimeout(2)
    assert send("tap", point)["dispatched"]
    assert [_POINTER.unpack(receive(m.control, _POINTER.size))[1] for _ in range(2)] == [0, 1]
    assert send("swipe", dict(point, x2=49, y2=128))["dispatched"]
    assert [_POINTER.unpack(receive(m.control, _POINTER.size))[1] for _ in range(4)] == [0, 2, 2, 1]
    for key, code in (("home", 3), ("back", 4), ("recent", 187)):
        assert send("key", dict(name=key))["dispatched"]
        assert [_KEY.unpack(receive(m.control, _KEY.size))[1:3] for _ in range(2)] == [
            (0, code),
            (1, code),
        ]
    assert not m.calls
