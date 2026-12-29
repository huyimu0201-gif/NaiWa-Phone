# SPDX-License-Identifier: Apache-2.0
"""Desktop ownership, distinct displays and scoped approvals on in-memory devices."""

from __future__ import annotations

import json
import queue
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from types import SimpleNamespace

import pytest

from naiwa.audit import Journal, load_report
from naiwa.contract import Fault
from naiwa.demo import CALCULATOR, NOTES, READER, DemoProvider
from naiwa.desktop import Desktop
from naiwa.engine import EngineError
from naiwa.gateway import Gateway
from naiwa.pool import Pool
from naiwa.safety import SafetyError
from naiwa.safety.mode import ApprovalMode

MAIN = {"device": "demo-1", "virtual": False}
SIDE = {**MAIN, "virtual": True}
OTHER = {"device": "demo-2", "virtual": False}
DETAILS = dict(width=360, height=640, x=105, y=253)


@pytest.fixture
def rig(tmp_path):
    provider = DemoProvider(2)
    prompts = queue.Queue()
    pool = Pool([provider], notify=lambda p: prompts.put(p) if p else None)
    gateway = Gateway(pool, audit_dir=tmp_path / "logs")
    desktop = Desktop(gateway)
    run = desktop.command
    pane = run(dict(op="open", options=MAIN))
    clients = []

    def connect(target=MAIN):
        client = gateway.client()
        clients.append(client)
        client.identify("Codex CLI")
        client.call("phone_connect", target)
        return client

    def binding(target=MAIN):
        state = pool.device(target["device"])
        video = state.surfaces[target["virtual"]].video
        return dict(
            **target, epoch=state.desktop_epoch, stream=video.stream, generation=video.generation
        )

    def manual(action, arguments, target=MAIN):
        return run(dict(op="input", action=action, arguments=arguments, **binding(target)))

    try:
        yield SimpleNamespace(
            provider=provider,
            pool=pool,
            gateway=gateway,
            desk=desktop,
            run=run,
            status=desktop.status,
            pane=pane,
            main=provider.opened[0],
            connect=connect,
            bind=binding,
            manual=manual,
            prompts=prompts,
        )
    finally:
        for client in clients:
            client.disconnect()
        desktop.close()
        pool.close()


def click(client, page, label):
    (ref,) = [c["ref"] for c in page["controls"] if c["label"] == label]
    return client.call(
        "phone_step", dict(session=page["session"], action="click", target=ref, wait_ms=0)
    )


def decide(rig, event, allow):
    return rig.run(dict(op="decide", device=event["device"], id=event["id"], allow=allow))


@pytest.mark.parametrize("outcome", ["done", "unverified", "unknown"])
def test_stop_wireless_requires_one_exclusive_wireless_owner(rig, outcome):
    calls = []

    def stop():
        calls.append(True)
        if outcome != "done":
            raise EngineError("wireless_stop_" + outcome)

    def request(pane):
        return dict(
            op="stop_wireless", **rig.bind(), pane=pane["pane"], confirmed=True, route="wifi"
        )

    rig.main.stop_wireless = stop
    with pytest.raises(Fault, match="wireless_stop_unverified"):
        rig.run(request(rig.pane))
    rig.run(dict(op="close", pane=rig.pane["pane"]))
    rig.provider.rows[0]["route"] = "wifi"
    pane = rig.run(dict(op="open", options=MAIN))
    wireless = rig.provider.opened[-1]
    wireless.stop_wireless = stop
    side = rig.run(dict(op="open", options=SIDE))
    with pytest.raises(Fault, match="wireless_in_use"):
        rig.run(request(pane))
    rig.run(dict(op="close", pane=side["pane"]))
    client = rig.connect()
    with pytest.raises(Fault, match="takeover_required"):
        rig.run(request(pane))
    rig.run(dict(op="takeover", **MAIN))
    with pytest.raises(Fault, match="wireless_in_use"):
        rig.run(request(pane))
    stale = request(pane)
    client.disconnect()
    with pytest.raises(Fault, match="stale_epoch"):
        rig.run(stale)
    assert calls == []
    if outcome == "unverified":
        with pytest.raises(Fault, match="wireless_stop_unverified"):
            rig.run(request(pane))
        assert wireless.alive() and rig.status()["panes"] == [pane]
        rig.run(dict(op="close", pane=pane["pane"]))
    else:
        assert rig.run(request(pane)) == {"closed": True, "stopping": outcome == "done"}
    rig.pool.maintain()
    assert not wireless.alive() and not rig.status()["panes"]
    assert calls == [True]


@pytest.mark.parametrize(
    "action,arguments",
    [
        ("tap", DETAILS),
        ("swipe", {**DETAILS, "x2": 105, "y2": 100, "ms": 120}),
        ("key", {"name": "tab"}),
        ("text", {"text": "中文首击"}),
    ],
)
def test_first_idle_input_needs_neither_a_handoff_nor_a_retry(rig, action, arguments):
    rig.main.focused = action == "text"
    assert rig.manual(action, arguments) == {"dispatched": True}
    assert rig.main.actions == [action]
    if action == "text":
        assert rig.main.value == arguments["text"]
    if action in ("swipe", "tap"):
        assert rig.main.selected
    status = rig.status()
    assert not status["agents"] and not status["handoffs"]
    assert not status["surfaces"][0]["busy"] and not status["surfaces"][0]["human"]
    assert "中文首击" not in json.dumps(status, ensure_ascii=False)


def test_intervening_agent_consumes_press_across_displays_only_on_its_device(rig):
    before = dict(op="input", action="tap", arguments=DETAILS, **rig.bind())
    side_agent, second_phone = rig.connect(SIDE), rig.connect(OTHER)
    screen = side_agent.call("phone_step")
    assert [s["busy"] for s in rig.status()["surfaces"]] == [True, True, True]
    with pytest.raises(Fault, match="auto_takeover"):
        rig.run(before)
    state = rig.status()
    assert state["handoffs"] == ["demo-1"]
    assert [a["phase"] for a in state["agents"]] == ["handoff", "working"]
    assert not rig.main.selected and not rig.main.actions
    with pytest.raises(Fault, match="stale_epoch"):
        rig.run(before)
    with pytest.raises(Fault, match="human_control"):
        click(side_agent, screen, "Details")
    assert click(second_phone, second_phone.call("phone_step"), "Details")["ready"]
    assert rig.manual("tap", DETAILS)["dispatched"] and rig.main.selected
    rig.run(dict(op="resume", **state["handoff_controls"][0]))
    with pytest.raises(Fault, match="stale_epoch"):
        rig.run(before)
    assert rig.main.actions == ["tap"]
    for tool in ("desktop_takeover", "desktop_resume"):
        assert [r["tool"] for r in side_agent.audit.rows].count(tool) == 1
        assert tool not in second_phone.audit.report()
    assert "已恢复" in side_agent.audit.report()
    assert rig.status()["agents"][0]["phase"] == "working"


def test_agent_handoff_and_resume_are_correlated_once_for_each_active_device_task(rig):
    owner, peer, other = rig.connect(), rig.connect(SIDE), rig.connect(OTHER)
    finished = rig.connect()
    saved = finished.audit
    finished.call("phone_close")
    session = owner.call("phone_step")["session"]
    owner.call("phone_handoff", {"session": session})
    assert rig.status()["handoffs"] == ["demo-1"]
    rig.run(dict(op="resume", **rig.status()["handoff_controls"][0]))
    for journal, tool in ((owner.audit, "phone_handoff"), (peer.audit, "peer_handoff")):
        captured = [
            (r["tool"], r["outcome"]) for r in journal.rows if r["action"] in ("handoff", "resume")
        ]
        assert captured == [(tool, "handoff"), ("desktop_resume", "resumed")]
        markup = journal.report()
        assert tool in markup and "交接本设备" in markup and "恢复本设备" in markup
    for journal in (other.audit, saved):
        assert not any(row["action"] in ("handoff", "resume") for row in journal.rows)


def test_intercept_is_bound_to_a_current_desktop_view_and_never_carries_input(rig):
    intent = dict(op="intercept", **rig.bind())
    idle = dict(human=False, busy=False, epoch=intent["epoch"], takeover_seq=0)
    assert rig.run(intent) == idle
    rig.connect(SIDE)
    busy = {**idle, "busy": True}
    with pytest.raises(Fault, match="display_unavailable"):
        rig.run(dict(op="intercept", **rig.bind(SIDE)))  # Agent only, no desktop pane
    for invalid in (dict(epoch=True), dict(arguments=DETAILS), dict(action="tap")):
        with pytest.raises(Fault, match="invalid_local_request"):
            rig.run({**intent, **invalid})
    for stale in (dict(stream="retired"), dict(generation=0), dict(epoch=idle["epoch"] + 1)):
        assert rig.run({**intent, **stale}) == busy
    assert not rig.status()["handoffs"]
    assert rig.run(intent) == dict(human=True, busy=True, epoch=idle["epoch"] + 1, takeover_seq=1)
    assert not rig.main.actions


def test_two_intercepts_take_once_but_explicit_f8_always_advances(rig):
    rig.run(dict(op="open", options=SIDE))
    intents = [dict(op="intercept", **rig.bind(screen)) for screen in (MAIN, SIDE)]
    before = intents[0]["epoch"]
    agent = rig.connect(SIDE)
    taken = dict(human=True, busy=True, epoch=before + 1, takeover_seq=1)
    with ThreadPoolExecutor(2) as jobs:
        assert list(jobs.map(rig.run, intents)) == [taken, taken]
    assert rig.run(dict(op="intercept", **rig.bind())) == taken
    taken = dict(human=True, busy=True, epoch=before + 2, takeover_seq=2)
    assert rig.run(dict(op="takeover", **SIDE)) == taken
    for surface in rig.status()["surfaces"]:
        assert {key: surface[key] for key in taken} == taken
    assert [r["tool"] for r in agent.audit.rows].count("desktop_takeover") == 1
    resumed = dict(human=False, busy=True, epoch=before + 3, takeover_seq=2)
    assert rig.run(dict(op="resume", takeover_seq=taken["takeover_seq"], **MAIN)) == resumed
    for old in intents:
        assert rig.run(old) == resumed
    assert not rig.status()["handoffs"] and not any(ep.actions for ep in rig.provider.opened)


@pytest.mark.parametrize("other", [MAIN, SIDE], ids=["same-window", "sibling-window"])
@pytest.mark.parametrize("delayed", ["before-command", "behind-io"])
def test_later_f8_wins_against_every_earlier_resume(rig, monkeypatch, other, delayed):
    rig.run(dict(op="open", options=SIDE))
    agent = rig.connect()
    page = agent.call("phone_step")
    state = rig.pool.device(MAIN["device"])
    first = rig.run(dict(op="takeover", **MAIN))
    old = dict(op="resume", takeover_seq=first["takeover_seq"], **MAIN)
    assert first["human"] and first["busy"]
    # Hold the first intent either on the way in or after the precheck.
    arrived, release = threading.Barrier(2, timeout=3), threading.Event()
    original = state.gate.check_resume

    def check(seq):
        original(seq)
        if delayed == "behind-io" and seq == old["takeover_seq"]:
            arrived.wait()

    def early_resume():
        if delayed == "before-command":
            arrived.wait()
            assert release.wait(3)
        return rig.run(old)

    monkeypatch.setattr(state.gate, "check_resume", check)
    with ThreadPoolExecutor(2) as jobs:
        with state.io:
            pending = jobs.submit(early_resume)
            try:
                arrived.wait()
                for i in range(1, 4):
                    latest = jobs.submit(rig.run, dict(op="takeover", **other)).result(timeout=1)
                    assert latest["human"] and latest["takeover_seq"] == first["takeover_seq"] + i
                    assert not agent.can_publish(page["session"])
            finally:
                release.set()
        with pytest.raises(Fault, match="stale_takeover"):
            pending.result(timeout=1)
    assert state.control_snapshot() == latest
    assert not any(row["tool"] == "desktop_resume" for row in agent.audit.rows)
    with pytest.raises(Fault, match="human_control"):
        click(agent, page, "Details")
    current = rig.run({**old, "takeover_seq": latest["takeover_seq"]})
    assert not current["human"] and current["takeover_seq"] == latest["takeover_seq"]
    with pytest.raises(Fault, match="no_active_handoff"):
        rig.run({**old, "takeover_seq": latest["takeover_seq"]})
    with pytest.raises(Fault):
        click(agent, page, "Details")
    assert not rig.main.actions
    assert click(agent, agent.call("phone_step"), "Details")["dispatched"]


def test_resume_never_infers_sequence_and_detached_handoff_survives(rig):
    held = rig.run(dict(op="takeover", **MAIN))
    rig.run(dict(op="close", pane=rig.pane["pane"]))
    state = rig.status()
    assert not state["surfaces"]
    assert state["handoff_controls"] == [dict(device="demo-1", takeover_seq=held["takeover_seq"])]
    for invalid in [None, True, 0, "1", 1.0, 1 << 53]:
        data = {} if invalid is None else dict(takeover_seq=invalid)
        with pytest.raises(Fault, match="invalid_local_request"):
            rig.run(dict(op="resume", **MAIN, **data))
    renewed = rig.run(dict(op="takeover", **MAIN))
    assert renewed["takeover_seq"] == held["takeover_seq"] + 1
    with pytest.raises(Fault, match="stale_takeover"):
        rig.run(dict(op="resume", **state["handoff_controls"][0]))
    assert not rig.run(dict(op="resume", **rig.status()["handoff_controls"][0]))["human"]


def test_simultaneous_f8_returns_distinct_commit_receipts(rig, monkeypatch):
    rig.connect()
    entered, release = threading.Event(), threading.Event()
    original = rig.gateway.local_transfer

    def slow_audit(*args):
        entered.set()
        assert release.wait(3)
        original(*args)

    monkeypatch.setattr(rig.gateway, "local_transfer", slow_audit)
    with ThreadPoolExecutor(2) as jobs:
        first = jobs.submit(rig.run, dict(op="takeover", **MAIN))
        try:
            assert entered.wait(2)
            last = jobs.submit(rig.run, dict(op="takeover", **SIDE)).result(timeout=1)
            assert last["takeover_seq"] == 2
        finally:
            release.set()
        assert first.result(timeout=1)["takeover_seq"] == 1


@pytest.mark.parametrize("sent", [False, True], ids=["approved", "already-sent"])
def test_takeover_after_approval_never_replays_or_claims_recall(rig, monkeypatch, sent):
    agent = rig.connect()
    page = agent.call("phone_step")
    target, name = (rig.main, "dispatch") if sent else (agent, "_dispatch")
    original = getattr(target, name)
    stalled, release = threading.Event(), threading.Event()

    def dispatch(*args, **kwargs):
        if sent:
            result = original(*args, **kwargs)
        stalled.set()
        assert release.wait(3)
        return result if sent else original(*args, **kwargs)

    monkeypatch.setattr(target, name, dispatch)
    with ThreadPoolExecutor(2) as jobs:
        action = jobs.submit(click, agent, page, "Allow camera")
        ticket = rig.prompts.get(timeout=2)
        try:
            assert decide(rig, ticket, True)["accepted"]
            assert stalled.wait(2)
            assert jobs.submit(rig.run, dict(op="takeover", **MAIN)).result(timeout=1)["human"]
            assert not agent.can_publish(page["session"])
            assert not rig.pool.device("demo-1").gate.decide(ticket["id"], True)
        finally:
            release.set()
        with pytest.raises(Fault, match="dispatch_outcome_unknown" if sent else "human_control"):
            action.result(timeout=2)
    assert rig.main.actions == (["tap"] if sent else [])
    assert agent.audit.rows[-1]["outcome"] == ("unknown" if sent else "blocked")


def test_last_agent_exit_retires_pointer_without_advancing_mcp_epoch(rig):
    state = rig.pool.device(MAIN["device"])
    original = state.gate.epoch
    first = rig.connect()
    second = rig.connect(SIDE)
    before = rig.bind()
    intent = dict(op="intercept", **before)
    up = dict(op="input", action="tap", arguments=DETAILS, **before)
    first.disconnect()
    assert rig.bind() == before
    second.disconnect()
    assert state.gate.epoch == original
    idle = dict(human=False, busy=False, epoch=before["epoch"] + 1, takeover_seq=0)
    assert rig.run(intent) == idle
    with pytest.raises(Fault, match="stale_epoch"):
        rig.run(up)
    next_intent = dict(op="intercept", **rig.bind())
    rig.connect()
    assert rig.run(intent) == {**idle, "busy": True}
    with pytest.raises(Fault, match="stale_epoch"):
        rig.run(up)
    assert not state.gate.taken_over and not rig.main.actions
    assert rig.run(next_intent) == dict(
        human=True, busy=True, epoch=idle["epoch"] + 1, takeover_seq=1
    )
    assert state.gate.epoch == original + 1
    assert rig.manual("tap", DETAILS) == {"dispatched": True}
    assert rig.main.actions == ["tap"]


def test_agent_exit_between_busy_observation_and_intercept_cannot_dispatch(rig, monkeypatch):
    agent = rig.connect()
    intercept = rig.desk._intercept

    def leaving(state, data, connected):
        agent.disconnect()
        return intercept(state, data, connected)

    monkeypatch.setattr(rig.desk, "_intercept", leaving)
    with pytest.raises(Fault, match="stale_epoch"):
        rig.manual("tap", DETAILS)
    assert not rig.main.actions and not rig.status()["handoffs"]
    assert rig.manual("tap", DETAILS)["dispatched"]
    assert rig.main.actions == ["tap"]


def test_invalid_or_missing_frame_never_changes_control_or_replays(rig):
    first = rig.connect()
    second = rig.connect()
    for invalid in (dict(epoch=5), dict(generation=44), dict(stream="stale")):
        with pytest.raises(Fault, match="stale_epoch|display_changed"):
            rig.run(dict(op="input", action="tap", arguments=DETAILS, **{**rig.bind(), **invalid}))
    assert not rig.status()["handoffs"]
    first.call("phone_close")
    assert rig.status()["surfaces"][0]["busy"]
    second.disconnect()
    snapshot = rig.status()
    assert all(a["phase"] == "done" for a in snapshot["agents"])
    assert not snapshot["surfaces"][0]["busy"]
    assert rig.manual("tap", DETAILS)["dispatched"]
    assert rig.main.actions == ["tap"] and not rig.status()["handoffs"]


def test_idle_takeover_and_resume_do_not_invent_tasks_or_reactivate_closed_lanes(rig):
    for op in ("takeover", "resume"):
        before = rig.bind()["epoch"]
        seq = {} if op == "takeover" else {"takeover_seq": 1}
        assert rig.run(dict(op=op, device="demo-1", **seq)) == dict(
            human=op == "takeover", busy=False, epoch=before + 1, takeover_seq=1
        )
        state = rig.status()
        assert not state["agents"] and not state["tasks"]
        assert not state["surfaces"][0]["busy"]
    agent = rig.connect()
    rig.run(dict(op="takeover", device="demo-1"))
    agent.disconnect()
    rig.run(dict(op="resume", device="demo-1", takeover_seq=2))
    state = rig.status()
    assert not state["handoffs"] and not state["surfaces"][0]["busy"]
    assert [row["phase"] for row in state["agents"]] == ["done"]
    assert rig.manual("tap", DETAILS)["dispatched"]


def test_running_desktop_transfer_cannot_renew_authority_across_agent_lease(rig, monkeypatch):
    def transfer(surface, data, live):
        assert live()
        intervening = rig.connect()
        assert not live()
        intervening.disconnect()
        assert not live()
        raise Fault("transfer_cancelled")

    monkeypatch.setattr(rig.desk.transfers, "run", transfer)
    with pytest.raises(Fault, match="transfer_cancelled"):
        rig.run(dict(op="file_list", directory="/sdcard/Download", **rig.bind()))


def test_apps_are_localized_filtered_and_not_package_suffixes(rig, monkeypatch):
    apps = rig.run(dict(op="apps", query="计算", **MAIN))
    assert apps["apps"] == [dict(package=CALCULATOR, name="计算器")]
    assert rig.run(dict(op="apps", query="reader", **MAIN))["packages"] == [READER]
    rows = [
        dict(package="org.wallet", name="Sensitive"),
        dict(package="org.example.pkg", name="本地应用"),
        dict(package="org.example.pkg", name="本地应用"),
        dict(package="org.example.different", name="列表一"),
        dict(package="org.example.different", name="列表二"),
        dict(package="org.example.unlabelled", name="org.example.unlabelled"),
        dict(package="invalid", name="无效"),
        dict(package="org.example.opaque", name="\u202e\u0001"),
        "malformed",
    ]
    monkeypatch.setattr(rig.main, "applications", lambda _, *, refresh: rows)
    answer = rig.run(dict(op="apps", query="", **MAIN))
    assert {r["name"] for r in answer["apps"]} == {"本地应用", "Sensitive"}
    assert sorted(answer["packages"]) == ["org.example.pkg", "org.wallet"]


def test_launcher_query_matches_localized_punctuation_and_explicit_refresh(rig, monkeypatch):
    calls = []

    def read(query, *, refresh):
        calls.append((query, refresh))
        return [dict(package="org.example.pkg", name="笔记+（工作）")]

    monkeypatch.setattr(rig.main, "applications", read)
    name = "笔记+（工作）"
    lookup = dict(op="apps", query=name, **MAIN)
    assert rig.run(lookup)["packages"] == ["org.example.pkg"]
    assert rig.run({**lookup, "refresh": True})["apps"][0]["name"] == name
    assert rig.run({**lookup, "query": "（工作）"})["apps"][0]["name"] == name
    for query in ("*", "A\nB", "A\u202eB", "案" * 81):
        with pytest.raises(Fault, match="invalid_query"):
            rig.run({**lookup, "query": query})
    for refresh in (1, "yes", None):
        with pytest.raises(Fault, match="invalid_local_request"):
            rig.run({**lookup, "refresh": refresh})
    assert calls == [(name, False), (name, True), ("（工作）", False)]


def test_launcher_scan_never_stalls_status_or_returns_labels_for_a_closed_pane(rig, monkeypatch):
    started, finish = threading.Event(), threading.Event()

    def slow_labels(_, *, refresh):
        started.set()
        assert finish.wait(3)
        return [dict(package=CALCULATOR, name="计算器")]

    monkeypatch.setattr(rig.main, "applications", slow_labels)
    with ThreadPoolExecutor(2) as executor:
        query = executor.submit(rig.run, dict(op="apps", query="", **MAIN))
        try:
            assert started.wait(1)
            assert executor.submit(rig.status).result(timeout=1)["surfaces"][0]["online"]
            close = executor.submit(rig.run, dict(op="close", pane=rig.pane["pane"]))
            assert close.result(timeout=1)["closed"]
        finally:
            finish.set()
        with pytest.raises(Fault, match="display_changed"):
            query.result(timeout=1)


def test_side_application_is_independent_and_disposal_keeps_main_stream(rig, monkeypatch):
    source = rig.bind()
    rig.manual("tap", DETAILS)
    original = rig.main.snapshot()
    monkeypatch.setattr(
        rig.provider, "list_devices", lambda: pytest.fail("unrelated device discovery")
    )
    task = rig.run(dict(op="open_app", package=CALCULATOR, **source))
    assert task["virtual"] and task["pane"] != rig.pane["pane"]
    main, side = rig.provider.opened
    assert main.snapshot() == original
    assert main.display == 0 and side.display > 0 and side.package == CALCULATOR
    assert rig.bind() == source and rig.bind(SIDE)["stream"] != source["stream"]
    assert rig.manual("text", {"text": "7"}, SIDE)["dispatched"]
    assert side.demo_view()["readout"] == "7"
    rig.manual("key", {"name": "delete"}, SIDE)
    assert side.demo_view()["readout"] == "0"
    for value in "7*9=":
        rig.manual("text", {"text": value}, SIDE)
    assert side.demo_view()["readout"] == "63"
    assert main.snapshot() == original
    with pytest.raises(Fault, match="virtual_display_busy"):
        rig.run(dict(op="open_app", package=READER, **source))
    with pytest.raises(Fault, match="main_display_required"):
        rig.run(dict(op="open_app", package=READER, **rig.bind(SIDE)))
    rig.run(dict(op="close", pane=task["pane"]))
    assert not side.alive() and main.alive() and main.selected
    assert rig.status()["panes"] == [rig.pane]
    assert rig.manual("tap", DETAILS)["dispatched"] and not main.selected


def test_verified_android_calculator_pad_default_and_strict_side_window(rig, monkeypatch):
    from test_safety_calculator import arithmetic_pad

    package = "com.huawei.calculator"
    original = rig.provider.open
    taps = []

    def open_side(*args):
        ep = original(*args)
        initial = ep.snapshot

        def keypad():
            if ep.package != package:
                return initial()
            return dict(
                display=ep.display,
                width=400,
                height=700,
                complete=True,
                sensitive=False,
                nodes=arithmetic_pad(),
                package=package,
            )

        def launch_or_tap(op, fields):
            if op == "launch":
                ep.package = fields["package"]
            elif op == "tap":
                taps.append((fields["x"], fields["y"]))
            else:
                pytest.fail("unexpected desktop action")
            return {"dispatched": True}

        ep.snapshot = keypad
        ep.dispatch = launch_or_tap
        return ep

    monkeypatch.setattr(rig.provider, "open", open_side)
    app = rig.run(dict(op="open_app", package=package, **rig.bind()))
    assert app["virtual"] and not rig.main.actions
    assert rig.manual("text", {"text": "7"}, SIDE)["dispatched"]
    assert len(taps) == 1 and 10 < taps[0][0] < 76 and 182 < taps[0][1] < 249
    client = rig.connect(SIDE)
    assert not client.call("phone_step")["protected"]
    rig.gateway.approval.select("strict")
    page = client.call("phone_step")
    assert not page["protected"] and page["controls"]


@pytest.mark.parametrize("problem", ["display", "dispatch", "cancel", "blocked", "transition"])
def test_side_window_failure_has_no_main_screen_fallback(rig, monkeypatch, problem):
    original = rig.provider.open
    cancel = threading.Event()
    launches = []

    def open_side(*args):
        ep = original(*args)
        if problem == "display":
            ep.display = 0
        if problem == "cancel":
            cancel.set()
        if problem == "transition":
            rig.main.video.configure("h264", 360, 640)

        def fail(action, args):
            launches.append((ep.display, action))
            raise ConnectionError

        ep.dispatch = fail
        return ep

    monkeypatch.setattr(rig.provider, "open", open_side)
    package = "invalid" if problem == "blocked" else CALCULATOR
    with pytest.raises(Fault):
        rig.run(dict(op="open_app", package=package, **rig.bind()), cancel=cancel)
    assert not rig.main.actions and rig.main.package == NOTES and rig.main.alive()
    assert launches == ([(3, "launch")] if problem == "dispatch" else [])
    assert all(not p.alive() for p in rig.provider.opened[1:])
    assert list(rig.pool.device("demo-1").surfaces) == [False]
    assert rig.status()["panes"] == [rig.pane]


def test_slow_secondary_start_preserves_primary_and_other_status(rig, monkeypatch):
    rig.run(dict(op="open", options=OTHER))
    start, release = threading.Event(), threading.Event()
    original = rig.provider.open
    before = rig.status()

    def slow(*args):
        start.set()
        assert release.wait(4)
        return original(*args)

    monkeypatch.setattr(rig.provider, "open", slow)
    request = dict(op="open_app", package=CALCULATOR, **rig.bind())
    with ThreadPoolExecutor(2) as executor:
        opening = executor.submit(rig.run, request)
        try:
            assert start.wait(1)
            during = executor.submit(rig.status).result(timeout=1)
            assert during["panes"] == before["panes"]
            assert len(during["surfaces"]) == len(before["surfaces"]) == 2
            for left, right in zip(before["surfaces"], during["surfaces"], strict=True):
                assert left["video"]["stream"] == right["video"]["stream"]
                assert right["online"] and not right["virtual"]
            assert not during["pending"]
        finally:
            release.set()
        assert opening.result(timeout=2)["virtual"]
    assert len(rig.status()["panes"]) == 3


@pytest.mark.parametrize("code", ["package_active_on_another_display", "display_tasks_unverified"])
def test_secondary_preflight_explains_block_without_main_dispatch(rig, monkeypatch, code):
    from naiwa.engine import EngineError

    original = rig.provider.open

    def guarded(*args):
        ep = original(*args)

        def refuse(action, fields):
            assert action == "launch"
            if code == "display_tasks_unverified":
                raise EngineError(code)
            raise PermissionError(code)

        ep.dispatch = refuse
        return ep

    monkeypatch.setattr(rig.provider, "open", guarded)
    with pytest.raises(Fault, match=code):
        rig.run(dict(op="open_app", package=CALCULATOR, **rig.bind()))
    assert rig.status()["panes"] == [rig.pane]
    assert rig.main.package == NOTES and not rig.main.actions
    assert not rig.provider.opened[-1].alive()


def test_same_display_application_switch_invalidates_old_video_binding(rig):
    old = rig.bind()
    assert rig.manual("launch", {"package": READER})["dispatched"]
    assert rig.main.snapshot()["nodes"][0]["text"] == "Reader"
    assert rig.bind()["generation"] > old["generation"]
    with pytest.raises(Fault, match="display_changed"):
        rig.run(dict(op="input", action="tap", arguments=DETAILS, **old))
    assert rig.status()["surfaces"][0]["demo_view"]["package"] == READER
    assert rig.manual("key", {"name": "home"})["dispatched"]
    assert rig.main.snapshot()["nodes"][0]["text"] == "Notes"


def test_mode_is_local_one_action_only_and_does_not_auto_accept_pending(rig):
    c = rig.connect()
    assert rig.status()["approval_mode"] == "payments-only"
    with ThreadPoolExecutor(1) as executor:
        action = executor.submit(click, c, c.call("phone_step"), "Send")
        event = rig.prompts.get(timeout=2)
        assert event["reason"] == "send" and not rig.main.actions
        assert decide(rig, event, True)["accepted"]
        assert action.result(timeout=2)["dispatched"]
    assert rig.prompts.empty() and rig.main.actions == ["tap"]
    assert rig.run({"op": "approval_mode", "mode": "strict"}) == {"approval_mode": "strict"}
    with ThreadPoolExecutor(1) as executor:
        action = executor.submit(click, c, c.call("phone_step"), "Send")
        event = rig.prompts.get(timeout=2)
        assert event["reason"] == "send" and 28 < event["expires_in"] <= 30
        rig.run(dict(op="approval_mode", mode="payments-only"))
        assert not action.done() and rig.main.actions == ["tap"]
        assert decide(rig, event, True)["accepted"]
        assert action.result(timeout=2)["dispatched"]
        with pytest.raises(Fault, match="expired_review"):
            decide(rig, event, True)
        assert rig.main.actions == ["tap", "tap"]
    with pytest.raises(Fault, match="invalid_approval_mode"):
        rig.run(dict(op="approval_mode", mode="off"))
    with pytest.raises(Fault):
        c.call("phone_approval_mode", {"mode": "payments-only"})


@pytest.mark.parametrize(
    "label,reason",
    [
        ("转账", "payment"),
        ("Confirm purchase", "payment"),
        ("获取验证码", "verification"),
        ("Send OTP", "verification"),
        ("Allow camera", "permission"),
        ("授权定位", "permission"),
    ],
)
def test_high_risk_one_click_denial_has_consistent_task_lane_and_report(
    rig, monkeypatch, label, reason
):
    rig.gateway.approval.select("strict")
    snapshot = rig.main.snapshot

    def high_risk():
        view = snapshot()
        view["nodes"][3].update(text=label, id="send")
        view["nodes"] = view["nodes"][:4]
        return view

    monkeypatch.setattr(rig.main, "snapshot", high_risk)
    c = rig.connect()
    with ThreadPoolExecutor(1) as executor:
        action = executor.submit(click, c, c.call("phone_step"), label)
        prompt = rig.prompts.get(timeout=2)
        assert prompt["reason"] == reason
        assert rig.status()["pending"][0]["current"]
        assert decide(rig, prompt, False) == {"accepted": True}
        # Check exactly what the first UI refresh receives, before waiting for MCP.
        state = rig.status()
        assert not state["pending"]
        lane, task = state["agents"][0], state["tasks"][0]
        assert lane["phase"] == task["phase"] == "denied"
        assert lane["steps"] == task["steps"] == c.audit.total
        assert task["device"] == "demo-1" and task["client"] == "codex"
        assert datetime.fromisoformat(task["time"]).tzinfo is not None
        report = rig.run(dict(op="report", task=task["task"]))["html"]
        assert report == load_report(c.audit.path)
        assert "已拒绝" in report and "color-scheme:dark" in report and "demo-1" in report
        assert all(
            v not in report for v in [NOTES, prompt["id"], prompt["binding"], label, "<script"]
        )
        with pytest.raises(Fault, match="approval_denied"):
            action.result(timeout=2)
    assert not rig.main.actions
    assert c.audit.rows[-1]["outcome"] == c.audit.rows[-1]["decision"] == "denied"


@pytest.mark.parametrize("explicit_close", [False, True], ids=["transport", "phone_close"])
def test_disconnected_refusal_retires_lane_without_changing_task_result(rig, explicit_close):
    rig.gateway.approval.select("strict")
    client = rig.connect()
    journal = client.audit
    with ThreadPoolExecutor(1) as executor:
        action = executor.submit(click, client, client.call("phone_step"), "Allow camera")
        assert decide(rig, rig.prompts.get(timeout=2), False) == {"accepted": True}
        with pytest.raises(Fault, match="approval_denied"):
            action.result(timeout=2)
    assert rig.status()["agents"][0]["phase"] == "denied"
    if explicit_close:
        assert client.call("phone_close") == "Closed"
    client.disconnect()
    state = rig.status()
    assert not state["agents"] and not state["surfaces"][0]["busy"]
    (task,) = state["tasks"]
    assert task["task"] == journal.task and task["phase"] == "denied"
    assert task["steps"] == journal.total
    outcomes = [r["outcome"] for r in journal.rows]
    assert outcomes[-2:] == (["denied", "closed"] if explicit_close else ["observed", "denied"])
    report = rig.run(dict(op="report", task=journal.task))["html"]
    assert "已拒绝" in report and "已允许" not in report
    assert ("已关闭" in report) == explicit_close
    assert not rig.main.actions

    # Taking over a subsequent lease on the same phone cannot resurrect this lane.
    next_client = rig.connect()
    rig.run(dict(op="takeover", device=MAIN["device"]))
    state = rig.status()
    assert [a["task"] for a in state["agents"]] == [next_client.audit.task]
    assert state["tasks"][0] == task


@pytest.mark.parametrize("mode", ["payments-only", "strict"])
@pytest.mark.parametrize(
    "sensitive", ["付款金额", "密码", "OTP 123456", "信用卡号", "请输入验证码"]
)
def test_owner_always_controls_while_agent_privacy_follows_mode(rig, monkeypatch, mode, sensitive):
    original = rig.main.snapshot

    def blocked():
        page = original()
        page["nodes"][0]["text"] = sensitive
        return page

    monkeypatch.setattr(rig.main, "snapshot", blocked)
    rig.run(dict(op="approval_mode", mode=mode))
    assert rig.manual("tap", DETAILS)["dispatched"]
    side = rig.run(dict(op="open_app", package=CALCULATOR, **rig.bind()))
    assert side["virtual"]
    rig.run(dict(op="close", pane=side["pane"]))
    c = rig.connect()
    page = c.call("phone_step")
    assert page["protected"] is (sensitive == "密码")
    assert sensitive not in str(page["controls"])
    assert rig.prompts.empty() and rig.main.actions == ["tap"]
    assert sensitive not in c.audit.report()


def test_calculator_cannot_start_a_phantom_rehearsal(rig):
    rig.run(dict(op="open_app", package=CALCULATOR, **rig.bind()))
    with pytest.raises(Fault, match="target_changed"):
        rig.run(dict(op="rehearse", scenario="review", **SIDE))
    state = rig.status()
    assert not state["agents"] and not state["pending"] and rig.prompts.empty()
    assert not any(s["busy"] for s in state["surfaces"])
    assert rig.main.package == NOTES


def test_rehearsal_review_follows_selected_phone_and_page_or_fails_closed(rig):
    rig.run(dict(op="open", options=OTHER))
    rig.manual("launch", {"package": READER}, OTHER)
    rig.run(dict(op="rehearse", scenario="review", **OTHER))
    prompt = rig.prompts.get(timeout=2)
    assert prompt["device"] == "demo-2" and prompt["display"] == 0 and prompt["package"] == READER
    assert not prompt["virtual"] and prompt["target"] == "Allow camera"
    assert rig.status()["pending"][0]["current"]
    other = rig.pool.device("demo-2").surfaces[False].require()
    other.package = NOTES
    assert not rig.status()["pending"][0]["current"]
    other.package = READER
    assert not rig.status()["pending"][0]["current"]
    with pytest.raises(Fault, match="target_changed"):
        decide(rig, prompt, True)
    assert other.actions == ["launch"] and not rig.main.actions
    assert not rig.status()["pending"]


def test_allow_reports_target_change_even_if_only_dispatch_thread_sees_it(rig, monkeypatch):
    rig.gateway.approval.select("strict")
    client = rig.connect()
    caller = threading.get_ident()
    with ThreadPoolExecutor(1) as executor:
        action = executor.submit(click, client, client.call("phone_step"), "Allow camera")
        event = rig.prompts.get(timeout=2)
        original = rig.main.snapshot
        checks = []

        def change_at_dispatch():
            checks.append("desktop" if threading.get_ident() == caller else "worker")
            if checks[-1] == "worker":
                rig.main.package = READER
            return original()

        monkeypatch.setattr(rig.main, "snapshot", change_at_dispatch)
        with pytest.raises(Fault, match="target_changed"):
            decide(rig, event, True)
        with pytest.raises(Fault, match="target_changed"):
            action.result(timeout=2)
    assert checks == ["desktop", "worker"]
    assert not rig.main.actions and client.audit.rows[-1]["decision"] == "revoked"


def test_takeover_during_agent_open_does_not_leave_a_phantom_busy_lease(rig, monkeypatch):
    client = rig.gateway.client()
    old = rig.provider.open

    def interrupted(*args):
        endpoint = old(*args)
        rig.pool.device("demo-1").gate.takeover()
        return endpoint

    monkeypatch.setattr(rig.provider, "open", interrupted)
    try:
        with pytest.raises(Fault, match="human_control"):
            client.call("phone_connect", SIDE)
        assert not rig.status()["agents"]
        assert not rig.status()["surfaces"][0]["busy"]
        assert not rig.provider.opened[1].alive()
        rig.run(dict(op="resume", device="demo-1", takeover_seq=1))
        assert rig.manual("tap", DETAILS)["dispatched"]
    finally:
        client.disconnect()


def test_approval_mode_persists_in_explicit_private_fixture_only(tmp_path):
    path = tmp_path / "approval-mode.txt"
    pref = ApprovalMode(path=path)
    assert pref.mode == "payments-only" and not path.exists()
    pref.select("strict")
    assert path.read_bytes() == b"strict" and ApprovalMode(path=path).mode == "strict"
    with pytest.raises(SafetyError, match="invalid_approval_mode"):
        pref.select("invalid")
    assert path.read_bytes() == b"strict"
    for malformed in (b"unrecognized", b"payments-only" + b" " * 30 + b"invalid", b"\xff", b""):
        path.write_bytes(malformed)
        assert ApprovalMode(path=path).mode == "strict"
    assert ApprovalMode("payments-only", path).mode == "payments-only"
    assert not list(tmp_path.glob("*.tmp"))


def test_history_is_bounded_branded_and_compatible_with_the_original_audit_rows(tmp_path):
    journal = Journal(tmp_path)
    journal.bind("demo-1", "codex", "huawei")
    journal.record("phone_step", "read", "observed", 0)
    assert journal.summary()["brand"] == "huawei"
    assert "华为 · demo-1" in journal.report()
    old_keys = {"i", "utc", "tool", "action", "outcome", "risk", "decision", "ms"}
    old_row = {key: value for key, value in journal.rows[0].items() if key in old_keys}
    journal.path.write_text(json.dumps(old_row) + "\n", encoding="utf-8")
    assert "phone_step" in load_report(journal.path)

    volatile = Journal()
    volatile.bind("a private marker", "private", "private")
    for i in range(1026):
        volatile.record("phone_step", "read", "observed", i)
    rows = volatile.rows
    assert len(rows) == 1024 and rows[0]["i"] == 3 and rows[-1]["i"] == 1026
    assert "private" not in str(rows) + volatile.report() + str(volatile.summary())
    rows[-1]["tool"] = "mutated"
    assert volatile.rows[-1]["tool"] == "phone_step"


def test_persisted_report_keeps_early_decisions_after_memory_rollover(tmp_path):
    audit = Journal(tmp_path)
    audit.bind("demo-1", "codex", "huawei")
    audit.record("phone_step", "click", "denied", 12, risk="permission", decision="denied")
    for _ in range(1024):
        audit.record("phone_step", "read", "observed", 0)
    audit.record("desktop_resume", "resume", "resumed", 0)
    assert not audit.failed
    rows = audit.rows
    assert len(rows) == 1024 and rows[0]["i"] == 3
    assert rows[-1]["outcome"] == "resumed" and rows[-1]["brand"] == "huawei"
    assert audit.summary()["steps"] == 1026 and audit.summary()["time"] == rows[-1]["utc"]
    full = audit.report()
    assert full == load_report(audit.path) and full.count("<tr class=") == 1026
    assert "已拒绝" in full and "已恢复" in full and "华为 · demo-1" in full
    assert full.index("已拒绝") < full.index("已恢复")


def test_long_desktop_report_stays_within_ipc_budget_without_losing_decisions(tmp_path):
    audit = Journal(tmp_path)
    audit.bind("demo-1", "codex")
    audit.record("phone_step", "read", "observed", 0)
    audit.record("phone_step", "click", "denied", 12, risk="permission", decision="denied")
    for _ in range(4100):
        audit.record("phone_step", "read", "observed", 0)
    audit.record("desktop_resume", "resume", "resumed", 0)
    desktop = audit.report(desktop=True)
    assert "共 4103 条记录" in desktop and "桌面节选 4096 条" in desktop
    assert desktop.count("<tr class=") == 4096
    assert desktop.index("已拒绝") < desktop.index("已恢复")
    assert len(json.dumps({"html": desktop}).encode()) < 4 * 1024 * 1024
    assert audit.report().count("<tr class=") == 4103


@pytest.mark.parametrize("mode", ["payments-only", "strict"])
@pytest.mark.parametrize("guard", ["widget", "payment", "guarded"])
def test_guarded_agent_requires_exactly_one_desktop_approval(rig, monkeypatch, mode, guard):
    rig.gateway.approval.select(mode)
    original = rig.main.snapshot

    def guarded():
        data = original()
        if guard == "widget":
            data["package"] = "com.android.launcher"
            data["nodes"][1]["package"] = "com.taobao.taobao"
        elif guard == "payment":
            data["window_titles"] = ["收银台 · 确认付款"]
        else:
            data["package"] = "org.example.wallet"
        return data

    monkeypatch.setattr(rig.main, "snapshot", guarded)
    c = rig.connect()
    page = c.call("phone_step")
    assert not page["protected"] and page["controls"]
    with ThreadPoolExecutor(1) as executor:
        action = executor.submit(
            c.call, "phone_tap", {**DETAILS, "session": page["session"], "wait_ms": 0}
        )
        event = rig.prompts.get(timeout=2)
        assert event["reason"] == guard and rig.status()["pending"][0]["current"]
        assert not action.done() and not rig.main.actions
        assert decide(rig, event, True)["accepted"]
        assert action.result(timeout=2)["dispatched"] and rig.main.actions == ["tap"]
        with pytest.raises(Fault, match="expired_review"):
            decide(rig, event, True)
        assert not rig.status()["pending"]


@pytest.mark.parametrize("mode", ["payments-only", "strict"])
@pytest.mark.parametrize(
    "field",
    [
        {"password": True},
        {"isPassword": True},
        {"inputType": 0x80081},
        {"input_type": 0x91},
        {"input_type": "0xe1"},
        {"inputType": 0x12},
        {"hint": "输入支付密码"},
        {"hint": "Enter PIN"},
        {"id": "bank:id/pay_pwd"},
        {"class": "com.example.PinEntryView"},
        {"desc": "交易密碼"},
        {"class": "keypad"},
        {"class": "split"},
        {"class": "idpad"},
        {"class": "spokenpad"},
    ],
)
def test_password_pin_never_gets_approval_or_public_values(rig, monkeypatch, mode, field):
    from io import BytesIO

    from PIL import Image

    rig.gateway.approval.select(mode)
    original = rig.main.snapshot

    def secret():
        page = original()
        editor = page["nodes"][0]
        editor.update(editable=True, focused=True, text="NEVER_EXPORT", **field)
        if field.get("class") == "keypad":
            page["nodes"].extend(
                dict(text=str(i), clickable=True, box=[30 * i, 400, 30 * i + 20, 430])
                for i in (4, 1, 8, 0, 3, 7, 2, 6, 9, 5)
            )
        if field.get("class") in ("idpad", "spokenpad"):
            for i in range(10):
                key = (
                    {"id": f"bank:id/key_{i}"}
                    if field["class"] == "idpad"
                    else {"desc": f"Digit {i}"}
                )
                page["nodes"].append(
                    dict(clickable=True, box=[30 * i, 400, 30 * i + 20, 430], **key)
                )
        if field.get("class") == "split":
            page["nodes"].extend(
                [dict(text="支付密", box=[1, 1, 65, 20]), dict(text="码", box=[67, 1, 83, 20])]
            )
        return page

    monkeypatch.setattr(rig.main, "snapshot", secret)
    client = rig.connect()
    page = client.call("phone_step")
    assert page["protected"] and not page["controls"]
    assert not client.call("phone_elements")["items"]
    pic = client.call("phone_see")
    assert Image.open(BytesIO(pic["jpeg"])).getbbox() is None
    for op, args in [
        ("text", {"text": "7"}),
        ("key", {"name": "enter"}),
        ("tap", DETAILS),
        ("click", {"ref": "expired1"}),
        ("swipe", dict(DETAILS, x2=190, y2=400)),
    ]:
        with pytest.raises(Fault):
            client.call("phone_" + op, {"session": page["session"], **args})
    assert rig.prompts.empty() and not rig.main.actions and not rig.status()["pending"]
    assert "NEVER_EXPORT" not in str(rig.status()) + client.audit.report()


@pytest.mark.parametrize("change", ["password", "payment_pin", "provider", "takeover"])
def test_guarded_approval_cannot_be_reused_after_change_or_takeover(rig, monkeypatch, change):
    original = rig.main.snapshot
    extra = {"package": "com.example.widget"}

    def guarded():
        view = original()
        view["nodes"][1].update(extra)
        return view

    monkeypatch.setattr(rig.main, "snapshot", guarded)
    client = rig.connect()
    page = client.call("phone_step")
    with ThreadPoolExecutor(1) as executor:
        action = executor.submit(
            client.call, "phone_tap", {**DETAILS, "session": page["session"], "wait_ms": 0}
        )
        event = rig.prompts.get(timeout=2)
        if change == "takeover":
            rig.run(dict(op="takeover", device=event["device"]))
            assert not client.can_publish(page["session"])
        elif change == "provider":
            extra["package"] = "com.example.other"
        elif change == "payment_pin":
            extra["hint"] = "Enter payment PIN"
        else:
            extra["password"] = True
        with pytest.raises(Fault, match="target_changed|expired_review"):
            decide(rig, event, True)
        with pytest.raises(Fault):
            action.result(timeout=2)
    assert not rig.main.actions and not rig.status()["pending"]


def test_strict_non_password_numeric_input_can_be_reviewed_but_never_echoed(rig):
    rig.gateway.approval.select("strict")
    rig.main.focused = True
    client = rig.connect()
    page = client.call("phone_step")
    assert not page["protected"]
    with ThreadPoolExecutor(1) as executor:
        action = executor.submit(
            client.call, "phone_text", dict(session=page["session"], text="2031", wait_ms=0)
        )
        prompt = rig.prompts.get(timeout=2)
        assert prompt["reason"] == "guarded" and "2031" not in repr(prompt)
        assert not rig.main.actions
        assert decide(rig, prompt, True)["accepted"]
        assert action.result(timeout=2)["dispatched"]
    assert rig.main.value == "2031" and rig.main.actions == ["text"]
    assert "2031" not in client.audit.report()
