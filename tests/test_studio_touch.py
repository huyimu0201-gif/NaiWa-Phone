# SPDX-License-Identifier: Apache-2.0
"""Real scrcpy control framing over the synthetic ADB socketpair, never a USB device."""

import select
import struct
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from test_engine_stream import frame, session
from test_engine_stream import lab as adb_fixture  # noqa: F401

from naiwa.contract import Fault
from naiwa.desktop import Desktop
from naiwa.engine.adb import receive
from naiwa.gateway import Gateway
from naiwa.pool import Pool


@pytest.fixture
def mirror(adb_fixture, request):  # noqa: F811
    owner, alias, bus = adb_fixture
    pool = Pool([owner])
    desk = Desktop(Gateway(pool))
    pane = desk.command({"op": "open", "options": {"device": alias}})["pane"]
    surface = pool.device(alias).surfaces[True]
    peer = bus.peers(surface.endpoint)
    event = threading.Event()
    sub = surface.video.subscribe(event.set)
    peer["video"].sendall(frame())
    assert event.wait(2)
    epoch = (
        desk.command({"op": "takeover", "device": alias})["epoch"]
        if getattr(request, "param", True)
        else surface.device.desktop_epoch
    )
    binding = dict(
        device=alias,
        virtual=True,
        epoch=epoch,
        stream=surface.video.stream,
        generation=surface.video.generation,
    )

    def build(phase, **updates):
        args = dict(phase=phase, pane=pane, id="contact-A", width=720, height=1440, x=101, y=1200)
        args.update(updates)
        return dict(op="input", **binding, action="touch", arguments=args)

    def read():
        return struct.unpack(">BBqiiHHHII", receive(peer["control"], 32))

    try:
        yield SimpleNamespace(
            surface=surface,
            desk=desk,
            pane=pane,
            alias=alias,
            bus=bus,
            peer=peer,
            ctrl=peer["control"],
            request=build,
            read=read,
            binding=binding,
            sub=sub,
        )
    finally:
        sub.close()
        desk.close()
        pool.close()


@pytest.mark.parametrize("mirror", [False], indirect=True)
@pytest.mark.parametrize("intent", [False, True])
def test_intervening_long_agent_press_is_cancelled_before_up_even_with_stale_idle_ui(
    mirror, intent
):
    m = mirror
    before = dict(op="intercept", **m.binding) if intent else m.request("down")
    agent = m.desk.gateway.client()
    try:
        lease = agent.call("phone_connect", {"device": m.alias, "virtual": True})
        with ThreadPoolExecutor(2) as executor:
            press = executor.submit(
                agent.call,
                "phone_tap",
                dict(session=lease["session"], width=720, height=1440, x=20, y=100, ms=5000),
            )
            assert m.read()[1] == 0
            # No prior status refresh or explicit takeover. The request was
            # prepared while idle. The writer is holding device.io during DOWN.
            intercepted = executor.submit(m.desk.command, before)
            assert select.select([m.ctrl], [], [], 1)[0]
            assert m.read()[1] == 3
            if intent:
                assert intercepted.result(timeout=1) == dict(
                    human=True, busy=True, epoch=m.binding["epoch"] + 1, takeover_seq=1
                )
            else:
                with pytest.raises(Fault, match="auto_takeover"):
                    intercepted.result(timeout=1)
            with pytest.raises(Fault, match="dispatch_outcome_unknown"):
                press.result(timeout=1)
        assert not select.select([m.ctrl], [], [], 0)[0]
        m.binding["epoch"] = m.surface.device.desktop_epoch
        for phase, code in (("down", 0), ("up", 1)):
            m.desk.command(m.request(phase, id="contact-B"))
            assert m.read()[1] == code
    finally:
        agent.disconnect()


@pytest.mark.parametrize("mirror", [False], indirect=True)
def test_last_agent_departure_cancels_a_handoff_contact_and_retires_its_up(mirror):
    m = mirror
    agent = m.desk.gateway.client()
    try:
        agent.call("phone_connect", {"device": m.alias, "virtual": True})
        initial = dict(op="intercept", **m.binding)
        handoff = m.desk.command(initial)
        assert handoff["human"] and handoff["busy"]
        assert m.desk.command(initial) == handoff
        assert not select.select([m.ctrl], [], [], 0)[0]
        m.binding["epoch"] = handoff["epoch"]
        m.desk.command(m.request("down"))
        assert m.read()[1] == 0
        agent.disconnect()
        assert select.select([m.ctrl], [], [], 1)[0] and m.read()[1] == 3
        with pytest.raises(Fault, match="stale_epoch"):
            m.desk.command(m.request("up"))
        idle = m.desk.command(initial)
        assert idle == dict(human=True, busy=False, epoch=handoff["epoch"] + 1, takeover_seq=1)
        m.binding["epoch"] = idle["epoch"]
        for phase, code in (("down", 0), ("up", 1)):
            m.desk.command(m.request(phase, id="contact-B"))
            assert m.read()[1] == code
        assert not select.select([m.ctrl], [], [], 0)[0]
    finally:
        agent.disconnect()


@pytest.mark.parametrize("mirror", [False], indirect=True)
def test_idle_adb_down_immediately_reaches_socket_agent_entry_sends_only_cancel(mirror):
    m = mirror
    assert not m.desk.status()["handoffs"]
    m.desk.command(m.request("down"))
    assert m.read()[1] == 0
    m.desk.command(m.request("move", y=1100))
    assert m.read()[1] == 2
    agent = m.desk.gateway.client()
    try:
        agent.call("phone_connect", {"device": m.alias, "virtual": True})
        assert m.read()[1] == 3
        with pytest.raises(Fault, match="stale_touch"):
            m.desk.command(m.request("up"))
        with pytest.raises(Fault, match="invalid_coordinates"):
            m.desk.command(m.request("down", id="invalid-1", x=720))
        with pytest.raises(Fault, match="size_mismatch"):
            m.desk.command(m.request("down", id="invalid-2", height=640))
        with pytest.raises(Fault, match="stale_touch"):
            m.desk.command(m.request("down"))
        assert not m.desk.status()["handoffs"]
        with pytest.raises(Fault, match="auto_takeover"):
            m.desk.command(m.request("down", id="contact-B"))
        assert not select.select([m.ctrl], [], [], 0)[0]
        m.binding["epoch"] = m.surface.device.desktop_epoch
        for phase in ("down", "move", "up"):
            with pytest.raises(Fault, match="stale_touch"):
                m.desk.command(m.request(phase, id="contact-B"))
        for phase, code in (("down", 0), ("up", 1)):
            m.desk.command(m.request(phase, id="contact-C"))
            assert m.read()[1] == code
    finally:
        agent.disconnect()


def test_press_is_immediate_and_bound_to_one_pane(mirror):
    m = mirror
    caps = m.desk.status()["surfaces"][0]["capabilities"]
    assert caps == dict(files=True, power=False, shortcuts=True, touch=True)
    for bad in (
        m.request("move"),
        m.request("down", x=True),
        m.request("down", y=1440),
        m.request("down", id="bad"),
        m.request("down", pane="bad"),
        m.request("down", extra=1),
    ):
        with pytest.raises(Fault):
            m.desk.command(bad)
    assert not select.select([m.ctrl], [], [], 0)[0]
    assert m.desk.command(m.request("down", id="contact-B")) == {"dispatched": True}
    assert m.read() == (2, 0, -2, 101, 1200, 720, 1440, 65535, 0, 0)
    with pytest.raises(Fault, match="stale_touch"):
        m.desk.command(m.request("up"))
    m.desk.command(m.request("move", id="contact-B", x=10))
    assert m.read()[1:5] == (2, -2, 10, 1200)
    m.desk.command(m.request("up", id="contact-B", x=9))
    assert m.read() == (2, 1, -2, 9, 1200, 720, 1440, 0, 0, 0)
    for phase in ("down", "up", "move", "cancel"):
        with pytest.raises(Fault, match="stale_touch"):
            m.desk.command(m.request(phase, id="contact-B"))
    assert not select.select([m.ctrl], [], [], 0)[0]


@pytest.mark.parametrize(
    "cause",
    [
        "cancel",
        "resume",
        "takeover",
        "pane",
        "host",
        "socket",
        "subscriber",
        "bad-move",
        "request",
        "deadline",
        "next",
        "key",
        "rotation",
        "pts",
        "switch",
    ],
)
def test_live_contact_terminal_paths_never_synthesize_up(mirror, cause, monkeypatch):
    m = mirror
    if cause == "deadline":
        monkeypatch.setattr("naiwa.studio_touch._LIFETIME", 0.18)
    m.desk.command(m.request("down"))
    assert m.read()[1] == 0
    if cause == "cancel":
        m.desk.command(m.request("cancel"))
    elif cause in ("takeover", "resume"):
        seq = {"takeover_seq": 1} if cause == "resume" else {}
        m.desk.command(dict(op=cause, device=m.alias, **seq))
    elif cause == "pane":
        m.desk.command(dict(op="close", pane=m.pane))
    elif cause == "host":
        m.desk.close()
    elif cause == "socket":
        m.desk.video_lost(m.surface.video)
    elif cause == "subscriber":
        m.sub.close()
        with pytest.raises(Fault, match="stale_touch"):
            m.desk.command(m.request("up"))
    elif cause == "bad-move":
        with pytest.raises(Fault, match="invalid_arguments"):
            m.desk.command(m.request("move", x=False))
    elif cause == "request":
        m.desk.input_lost(m.request("down"))
    elif cause == "next":
        m.desk.command(m.request("down", id="contact-B"))
    elif cause == "key":
        m.desk.command(dict(op="input", **m.binding, action="key", arguments={"name": "back"}))
    elif cause == "rotation":
        m.peer["video"].sendall(session(1440, 720, True))
    elif cause == "pts":
        m.peer["video"].sendall(frame(pts=1))
    elif cause == "switch":
        m.desk.command({"op": "open", "options": {"device": m.alias, "virtual": False}})
    packet = m.read()
    assert packet[1] == 3 and packet[7] == 0
    if cause == "rotation":
        assert packet[4:7] == (719, 1440, 720)
    if cause == "next":
        assert m.read()[1] == 0
    if cause == "key":
        assert receive(m.ctrl, 28)[:2] == bytes((0, 0))
    with pytest.raises(Fault):
        m.desk.command(m.request("up"))
    if cause not in ("host", "pane"):
        assert not select.select([m.ctrl], [], [], 0)[0]


def test_oem_pointer_path_never_waits_for_accessibility(mirror, monkeypatch):
    m = mirror
    m.bus.sensitive = True
    monkeypatch.setattr(m.surface.endpoint, "snapshot", lambda: pytest.fail("owner tree read"))
    for phase, y in (("down", 1200), ("move", 200), ("up", 100)):
        assert m.desk.command(m.request(phase, y=y))["dispatched"]
    assert [m.read()[1] for _ in range(3)] == [0, 2, 1]
    assert not m.bus.received


def test_f8_revokes_without_waiting_for_the_pointer_wire(mirror):
    m = mirror
    m.desk.command(m.request("down"))
    assert m.read()[1] == 0
    with ThreadPoolExecutor(1) as executor:
        with m.surface.endpoint.stream._wire:
            take = executor.submit(m.desk.command, dict(op="takeover", device=m.alias))
            assert take.result(timeout=1)["takeover_seq"] == 2
            assert not m.surface.device.contact.current()
        assert m.read()[1] == 3
    with pytest.raises(Fault, match="stale_epoch"):
        m.desk.command(m.request("up"))
    assert not select.select([m.ctrl], [], [], 0)[0]


def test_pending_move_revoked_before_wire_write(mirror, monkeypatch):
    m = mirror
    m.desk.command(m.request("down"))
    assert m.read()[1] == 0
    dispatch = m.surface.endpoint.manual_dispatch
    observed, unblock = threading.Event(), threading.Event()

    def stalled(op, args):
        observed.set()
        assert unblock.wait(3)
        return dispatch(op, args)

    monkeypatch.setattr(m.surface.endpoint, "manual_dispatch", stalled)
    with ThreadPoolExecutor(2) as executor:
        action = executor.submit(m.desk.command, m.request("move"))
        try:
            assert observed.wait(2)
            resume = executor.submit(
                m.desk.command, dict(op="resume", device=m.alias, takeover_seq=1)
            )
            assert m.read()[1] == 3
        finally:
            unblock.set()
        with pytest.raises(Fault, match="stale_touch"):
            action.result(timeout=2)
        assert resume.result(timeout=2)["human"] is False
    assert not select.select([m.ctrl], [], [], 0)[0]


def test_no_unobserved_stream_or_virtual_panel_power(mirror):
    m = mirror
    m.sub.close()
    with pytest.raises(Fault, match="video_required"):
        m.desk.command(m.request("down"))
    with pytest.raises(Fault, match="main_display_required"):
        m.desk.command(dict(op="input", **m.binding, action="power", arguments={"on": False}))
    assert not select.select([m.ctrl], [], [], 0)[0]


def test_main_only_power_and_scoped_modifier_pairs(mirror, monkeypatch):
    m = mirror
    m.desk.command({"op": "open", "options": {"device": m.alias, "virtual": False}})
    surface = m.surface.device.surfaces[False]
    endpoint = surface.endpoint
    ctrl = m.bus.peers(endpoint)["control"]
    original = endpoint.snapshot

    def verified():
        value = original()
        value["nodes"][0]["password"] = False
        return value

    monkeypatch.setattr(endpoint, "snapshot", verified)
    binding = dict(
        op="input",
        device=m.alias,
        virtual=False,
        epoch=m.binding["epoch"],
        stream=surface.video.stream,
        generation=surface.video.generation,
    )
    for flag in (True, False):
        m.desk.command(dict(**binding, action="power", arguments={"on": flag}))
        assert receive(ctrl, 2) == bytes((10, int(flag)))
    for name, key, meta in (("select_all", 29, 0x3000), ("newline", 66, 0x41)):
        m.desk.command(dict(**binding, action="shortcut", arguments={"name": name}))
        assert receive(ctrl, 28) == struct.pack(
            ">BBIIIBBIII", 0, 0, key, 0, meta, 0, 1, key, 0, meta
        )
    assert not select.select([m.ctrl, ctrl], [], [], 0)[0]


@pytest.fixture
def editor(mirror, monkeypatch):
    m = mirror
    snapshot = m.surface.endpoint.snapshot
    m.field = {
        "class": "android.widget.EditText",
        "password": False,
        "inputType": 1,
        "focused": False,
    }
    m.page = {}
    m.other = []

    def observe():
        value = snapshot()
        value["nodes"][0].update(m.field)
        value["nodes"].extend(m.other)
        value.update(m.page)
        return value

    def contact(phase, **updates):
        m.desk.command(m.request(phase, **{"y": 110, **updates}))
        assert m.read()[1] == {"down": 0, "up": 1, "move": 2, "cancel": 3}[phase]

    def click(**updates):
        contact("down", **updates)
        contact("up", **updates)
        m.field["focused"] = True

    monkeypatch.setattr(m.surface.endpoint, "snapshot", observe)
    m.contact = contact
    m.click = click
    m.edit = dict(
        op="input", **m.binding, action="text", arguments={"text": "春"}, after_touch="contact-A"
    )
    m.edits = lambda: [call for call in m.bus.received if call["op"] == "edit"]
    return m


@pytest.mark.parametrize("mirror", [False, True], indirect=True)
def test_after_up_rechecks_each_key_and_never_replays_early_input(editor):
    m = editor
    m.contact("down")
    with pytest.raises(Fault, match="stale_touch"):
        m.desk.command(m.edit)
    m.contact("up", x=102)
    assert not m.edits()
    m.field["focused"] = True
    receipt = m.surface.device.after_touch
    deadline = receipt.expires
    for value in ("春", "风"):
        assert m.desk.command({**m.edit, "arguments": {"text": value}}) == {"dispatched": True}
        m.field["text"] = m.field.get("text", "") + value
    assert len(m.edits()) == 2
    assert all("after_touch" not in req for req in m.bus.received)
    for action, name in (("key", "left"), ("shortcut", "select_all")):
        m.desk.command({**m.edit, "action": action, "arguments": {"name": name}})
        assert receive(m.ctrl, 28)[:2] == bytes((0, 0))
    assert receipt.expires == deadline and receipt is m.surface.device.after_touch


@pytest.mark.parametrize("identity", ["id", "session", "both"])
def test_burst_follows_same_editor_when_first_character_reveals_clear_button(editor, identity):
    m = editor
    if identity != "id":
        m.page["editor_session"] = "focused-view"
    if identity == "session":
        m.field["id"] = ""
    m.click(x=190)  # This point belongs to the clear button after resizing.
    assert m.desk.command(m.edit)["dispatched"]
    m.field.update(text="春", box=[0, 100, 260, 200])
    m.other.append(dict(window=1, box=[260, 100, 300, 200], clickable=True))
    assert m.desk.command({**m.edit, "arguments": {"text": "风🌙"}})["dispatched"]
    assert [e["text"] for e in m.edits()] == ["春", "风🌙"]
    assert all(e["owner"] is True for e in m.edits())
    assert not select.select([m.ctrl], [], [], 0)[0]


@pytest.mark.parametrize("overlap", [False, True])
def test_launcher_widget_only_interrupts_bound_editor_if_it_covers_it(editor, overlap):
    m = editor
    m.page.update(package="com.android.launcher", editor_session="focused-view")
    m.click()
    assert m.desk.command(m.edit)["dispatched"]
    m.field["text"] = "春"
    m.other.append(
        dict(
            package="org.example.weather",
            window=1,
            text="晴天",
            box=[245, 120, 416, 242] if overlap else [500, 500, 900, 1100],
        )
    )
    if overlap:
        with pytest.raises(Fault, match="target_changed"):
            m.desk.command(m.edit)
        assert len(m.edits()) == 1
    else:
        assert m.desk.command({**m.edit, "arguments": {"text": "风"}})["dispatched"]
        assert len(m.edits()) == 2
    assert not select.select([m.ctrl], [], [], 0)[0]


@pytest.mark.parametrize("complete", [True, False])
@pytest.mark.parametrize("already_bound", [True, False])
def test_inactive_window_without_masks_cannot_authorize_a_queued_key(
    editor, complete, already_bound
):
    m = editor
    m.page.update(editor_session="view-one")
    m.click()
    if already_bound:
        m.desk.command(m.edit)
    m.page.update(input_context=[1, False, 12, []], complete=complete, masks=[])
    with pytest.raises(Fault, match="target_changed"):
        m.desk.command({**m.edit, "action": "key", "arguments": {"name": "left"}})
    assert m.surface.device.after_touch is None
    assert not select.select([m.ctrl], [], [], 0)[0]


@pytest.mark.parametrize("cause", ["session", "provider", "no_identity", "height", "direction"])
def test_editor_resize_requires_same_identified_session_and_anchored_bounds(editor, cause):
    m = editor
    if cause == "no_identity":
        m.field["id"] = ""
    else:
        m.page["editor_session"] = "focused-view"
    m.click()
    assert m.desk.command(m.edit)["dispatched"]
    m.field.update(text="春", box=[0, 100, 260, 200])
    if cause == "session":
        m.page["editor_session"] = "new-focus"
    elif cause == "provider":
        m.field["package"] = "org.example.other"
    elif cause == "height":
        m.field["box"][3] += 1
    elif cause == "direction":
        m.field["box"][2] = 360
    with pytest.raises(Fault, match="target_changed"):
        m.desk.command(m.edit)
    assert len(m.edits()) == 1
    assert not select.select([m.ctrl], [], [], 0)[0]


@pytest.mark.parametrize(
    "cause",
    [
        "package",
        "window",
        "id",
        "class",
        "type",
        "moved",
        "disabled",
        "blurred",
        "other",
        "covered",
        "password",
        "overlap",
    ],
)
def test_after_up_rejects_another_target_even_if_the_first_target_returns(editor, cause):
    m = editor
    m.click()
    # The first queued key resolves the editor lazily. The remainder is pinned.
    m.desk.command({**m.edit, "action": "key", "arguments": {"name": "left"}})
    assert receive(m.ctrl, 28)[:2] == bytes((0, 0))
    previous = m.field.copy()
    if cause == "package":
        m.page["package"] = "org.example.other"
    elif cause == "other":
        m.field["focused"] = False
        m.other.append(
            {
                **m.field,
                "box": [0, 230, 300, 320],
                "window": 1,
                "focused": True,
                "id": "other",
                "editable": True,
                "enabled": True,
                "text": "",
            }
        )
    elif cause == "covered":
        m.page["masks"] = [[0, 121, 300, 200]]
    elif cause == "overlap":
        m.other.append({"box": [140, 125, 208, 201], "clickable": True, "window": 1})
    else:
        m.field.update(
            {
                "window": {"window": 2},
                "id": {"id": "other"},
                "type": {"inputType": 2},
                "class": {"class": "org.example.CustomEdit"},
                "moved": {"box": [10, 100, 300, 200]},
                "blurred": {"focused": False},
                "disabled": {"enabled": False},
                "password": {"password": True},
            }[cause]
        )
    with pytest.raises(Fault, match="target_changed|use_physical_device"):
        m.desk.command(m.edit)
    m.field = previous
    m.other.clear()
    m.page.clear()
    with pytest.raises(Fault, match="stale_touch"):
        m.desk.command(m.edit)
    assert not m.edits()
    assert not select.select([m.ctrl], [], [], 0)[0]


@pytest.mark.parametrize("cause", ["outside", "drag", "cancel", "unknown"])
def test_only_a_confirmed_click_on_the_same_editor_can_bind_input(editor, cause, monkeypatch):
    m = editor
    args = {"y": 350} if cause == "outside" else {}
    m.contact("down", **args)
    if cause == "drag":
        m.contact("move", x=160)
    if cause == "unknown":
        dispatch = m.surface.endpoint.manual_dispatch

        def unconfirmed(op, fields):
            dispatch(op, fields)
            raise ConnectionError

        monkeypatch.setattr(m.surface.endpoint, "manual_dispatch", unconfirmed)
        with pytest.raises(Fault, match="dispatch_outcome_unknown"):
            m.desk.command(m.request("up", y=110))
        assert m.read()[1] == 1
    else:
        m.contact("cancel" if cause == "cancel" else "up", **args)
    m.field["focused"] = True
    with pytest.raises(Fault, match="target_changed" if cause == "outside" else "stale_touch"):
        m.desk.command(m.edit)
    assert m.surface.device.after_touch is None
    assert not m.edits()
    assert not select.select([m.ctrl], [], [], 0)[0]


@pytest.mark.parametrize(
    "cause",
    [
        "cancel",
        "next",
        "expiry",
        "subscriber",
        "video",
        "lost_up",
        "lost_text",
        "key",
        "resume",
        "new_pane",
        "epoch",
        "occupancy",
        "generation",
        "stream",
    ],
)
def test_completed_up_is_not_a_standing_input_capability(editor, cause):
    m = editor
    m.click()
    receipt = m.surface.device.after_touch
    assert receipt is not None
    if cause == "cancel":
        with pytest.raises(Fault, match="stale_touch"):
            m.desk.command(m.request("cancel"))
    elif cause == "next":
        m.click(id="contact-B")
    elif cause == "expiry":
        receipt.expires = 0
        m.desk.gateway.pool.maintain()
        assert m.surface.device.after_touch is None
    elif cause == "subscriber":
        m.sub.close()
    elif cause == "video":
        m.desk.video_lost(m.surface.video)
    elif cause == "lost_up":
        m.desk.input_lost(m.request("up"))
    elif cause == "lost_text":
        m.desk.input_lost(m.edit)
    elif cause == "key":
        m.desk.command(dict(op="input", **m.binding, action="key", arguments={"name": "left"}))
        assert receive(m.ctrl, 28)[:2] == bytes((0, 0))
    elif cause == "resume":
        m.edit["epoch"] = m.desk.command(dict(op="resume", device=m.alias, takeover_seq=1))["epoch"]
    elif cause == "new_pane":
        pane = m.desk.command({"op": "open", "options": {"device": m.alias}})["pane"]
        m.desk.command({"op": "close", "pane": pane})
    elif cause == "stream":
        receipt.stream += "old"
    else:
        setattr(receipt, cause, getattr(receipt, cause) + 1)
    with pytest.raises(Fault, match="stale_touch"):
        m.desk.command(m.edit)
    assert not m.edits()
    assert not select.select([m.ctrl], [], [], 0)[0]


@pytest.mark.parametrize("mirror", [False], indirect=True)
def test_delayed_keys_cannot_interrupt_a_new_agent_or_be_sent_after_it_leaves(editor):
    m = editor
    m.click()
    agent = m.desk.gateway.client()
    try:
        agent.call("phone_connect", {"device": m.alias, "virtual": True})
        with pytest.raises(Fault, match="stale_touch"):
            m.desk.command(m.edit)
        assert not m.desk.status()["handoffs"]
    finally:
        agent.disconnect()
    with pytest.raises(Fault, match="stale_touch"):
        m.desk.command({**m.edit, "epoch": m.surface.device.desktop_epoch})
    assert not m.edits()


def test_click_cannot_identify_a_sibling_window_on_the_same_screen(editor):
    m = editor
    pane = m.desk.command({"op": "open", "options": {"device": m.alias}})["pane"]
    m.click()
    with pytest.raises(Fault, match="stale_touch"):
        m.desk.command(m.edit)
    m.desk.command({"op": "close", "pane": pane})
    with pytest.raises(Fault, match="stale_touch"):
        m.desk.command(m.edit)
    assert not m.edits()


def test_after_touch_is_optional_and_not_a_general_action_modifier(editor):
    m = editor
    m.click()
    for invalid in (
        {"after_touch": ""},
        {"after_touch": True},
        {"after_touch": "X" * 65},
        {"action": "tap", "arguments": {"width": 720, "height": 1440, "x": 101, "y": 110}},
        {"action": "launch", "arguments": {"package": "org.example.calendar"}},
        {"action": "touch", "arguments": m.request("down")["arguments"]},
        {"action": "power", "arguments": {"on": True}},
    ):
        with pytest.raises(Fault, match="invalid_local_request"):
            m.desk.command({**m.edit, **invalid})
    assert not m.edits()
    assert not select.select([m.ctrl], [], [], 0)[0]
    ordinary = m.edit.copy()
    del ordinary["after_touch"]
    assert m.desk.command(ordinary) == {"dispatched": True}
    with pytest.raises(Fault, match="stale_touch"):
        m.desk.command(m.edit)
    assert len(m.edits()) == 1


@pytest.mark.parametrize("loss", ["video", "up", "text"])
def test_disconnect_during_editor_observation_vetoes_the_pending_key(editor, monkeypatch, loss):
    m = editor
    m.click()
    snapshot = m.surface.endpoint.snapshot
    observed, unblock = threading.Event(), threading.Event()

    def stalled():
        value = snapshot()
        observed.set()
        assert unblock.wait(3)
        return value

    monkeypatch.setattr(m.surface.endpoint, "snapshot", stalled)
    with ThreadPoolExecutor(1) as executor:
        request = executor.submit(m.desk.command, m.edit)
        try:
            assert observed.wait(2)
            if loss == "video":
                m.desk.video_lost(m.surface.video)
            else:
                m.desk.input_lost(m.edit if loss == "text" else m.request("up"))
        finally:
            unblock.set()
        with pytest.raises(Fault, match="stale_touch"):
            request.result(timeout=2)
    assert not m.edits()


@pytest.mark.parametrize("key", ["back", "home", "recent", "tab", "escape", "enter"])
def test_navigation_ends_even_a_still_visible_editors_receipt(editor, key):
    m = editor
    m.click()
    m.desk.command({**m.edit, "action": "key", "arguments": {"name": key}})
    assert receive(m.ctrl, 28)[:2] == bytes((0, 0))
    with pytest.raises(Fault, match="stale_touch"):
        m.desk.command(m.edit)
    assert not m.edits()


def test_key_received_while_up_dispatch_waits_cannot_inherit_its_receipt(editor, monkeypatch):
    m = editor
    m.contact("down")
    dispatch = m.surface.endpoint.manual_dispatch
    sent, unblock = threading.Event(), threading.Event()

    def delayed(op, fields):
        result = dispatch(op, fields)
        if op == "touch":
            sent.set()
            assert unblock.wait(3)
        return result

    monkeypatch.setattr(m.surface.endpoint, "manual_dispatch", delayed)
    with ThreadPoolExecutor(2) as executor:
        request = executor.submit(m.desk.command, m.request("up", y=110))
        try:
            assert sent.wait(2) and m.read()[1] == 1
            m.field["focused"] = True
            with pytest.raises(Fault, match="stale_touch"):
                executor.submit(m.desk.command, m.edit).result(timeout=1)
        finally:
            unblock.set()
        assert request.result(timeout=2) == {"dispatched": True}
    assert not m.edits()


def test_oem_blank_editor_needs_no_view_id_and_commits_unicode_once(editor):
    m = editor
    m.field.update(id="", text="", selection_start=-1, selection_end=-1)
    m.click()
    assert m.desk.command({**m.edit, "arguments": {"text": "清风与山谷 17"}})["dispatched"]
    assert [e["text"] for e in m.edits()] == ["清风与山谷 17"]
    assert not any(
        "clipboard" in str(command) for command in m.bus.commands if "autosync=false" not in command
    )


@pytest.mark.parametrize("mirror", [False], indirect=True)
def test_agent_launch_conflict_is_preflight_and_does_not_consume_verify_budget(mirror):
    m = mirror
    assert m.desk.status()["surfaces"][0]["waiting_for_app"] is True
    assert not m.bus.access_count  # status did not start the helper
    client = m.desk.gateway.client()
    try:
        page = client.call("phone_connect", {"device": m.alias, "virtual": True})
        assert "waiting_for_app" not in m.desk.status()["surfaces"][0]
        m.bus.tasks = (
            "RootTask id=1 displayId=0\n"
            "  taskId=2: unknown visible=false\n"
            "  taskId=3: org.example.notes/.Main visible=false\n"
            "RootTask id=42 displayId=42\n"
        )
        for _ in range(3):
            client.call("phone_step")
            with pytest.raises(Fault, match="package_active_on_another_display"):
                client.call(
                    "phone_launch", dict(session=page["session"], package="org.example.notes")
                )
        assert client.audit.rows[-1]["outcome"] == "blocked"
        assert not select.select([m.ctrl], [], [], 0)[0]
        assert len(m.bus.commands) == 1 and "new_display" in m.bus.commands[0]
    finally:
        client.disconnect()


def test_virtual_launch_ack_alone_cannot_confirm_and_does_not_repeat(mirror, monkeypatch):
    m = mirror
    ep = m.surface.endpoint
    pkg = "org.example.reader"
    m.bus.tasks += (
        f"  taskId=7: {pkg}/.Main visible=false topActivity=ComponentInfo{{{pkg}/.Main}}\n"
    )
    assert not ep.foreground_on_display(pkg)
    monkeypatch.setattr(ep, "snapshot", lambda: dict(display=42, package="", revision=0))
    monkeypatch.setattr(ep, "wait_change", lambda *_: None)
    ticks = iter((1, 5))
    monkeypatch.setattr("naiwa.desktop.time", SimpleNamespace(monotonic=lambda: next(ticks)))
    with pytest.raises(Fault, match="app_launch_unconfirmed"):
        m.desk.command(dict(op="input", action="launch", arguments=dict(package=pkg), **m.binding))
    assert receive(m.ctrl, 2 + len(pkg)) == bytes((16, len(pkg))) + pkg.encode()
    assert not select.select([m.ctrl], [], [], 0)[0]
    assert ep.alive() and ep.waiting_for_app


def test_virtual_owner_launch_requires_same_display_and_denied_touch_never_writes(mirror):
    m = mirror
    pkg = "org.example.calendar"
    assert m.desk.command(
        dict(op="input", action="launch", arguments=dict(package=pkg), **m.binding)
    ) == {"dispatched": True}
    assert receive(m.ctrl, 2 + len(pkg)) == bytes((16, len(pkg))) + pkg.encode()
    assert "waiting_for_app" not in m.desk.status()["surfaces"][0]
    m.surface.endpoint.stream.touch_denied = True
    with pytest.raises(Fault, match="touch_unavailable"):
        m.desk.command(m.request("down"))
    assert not select.select([m.ctrl], [], [], 0)[0]


@pytest.mark.parametrize("mirror", [False, True], indirect=True)
def test_owner_ascii_keeps_live_burst_when_oem_stops_reporting_nodes(editor):
    m = editor
    m.click()
    m.desk.command({**m.edit, "action": "key", "arguments": {"name": "left"}})
    assert receive(m.ctrl, 28)[:2] == bytes((0, 0))
    m.page.update(complete=False, nodes=[])
    assert m.desk.command({**m.edit, "arguments": {"text": "abc"}})["dispatched"]
    assert receive(m.ctrl, 8) == bytes([1, 0, 0, 0, 3]) + b"abc"
    assert not m.edits()


@pytest.mark.parametrize(
    "cause", ["mask", "session", "widget", "field", "moved", "window", "focus_read"]
)
@pytest.mark.parametrize("action", ["text", "key"])
def test_partial_tree_vetoes_observed_target_change_before_raw_owner_input(
    editor, cause, action, monkeypatch
):
    m = editor
    m.page["editor_session"] = "view-one"
    m.click()
    m.desk.command(m.edit)
    focused = m.surface.endpoint.snapshot()
    m.page.update(complete=False, nodes=[])
    if cause == "mask":
        m.page["masks"] = [[20, 125, 250, 160]]
    elif cause == "session":
        m.page["editor_session"] = "view-two"
    elif cause == "widget":
        m.page["nodes"] = [dict(package="org.example.weather", box=[140, 150, 220, 240])]
    elif cause == "field":
        m.page["nodes"] = [dict(focused["nodes"][0], id="other")]
    elif cause == "moved":
        m.page["nodes"] = [dict(focused["nodes"][0], box=[0, 180, 300, 280])]
    elif cause == "window":
        m.page["input_context"] = [2, True, 0, []]
    elif cause == "focus_read":
        focused["editor_session"] = "view-two"
        monkeypatch.setattr(m.surface.endpoint, "focus_snapshot", lambda: focused)
    args = {"text": "a"} if action == "text" else {"name": "delete"}
    with pytest.raises(Fault, match="target_changed"):
        m.desk.command({**m.edit, "action": action, "arguments": args})
    assert m.surface.device.after_touch is None
    assert len(m.edits()) == 1
    assert not select.select([m.ctrl], [], [], 0)[0]
