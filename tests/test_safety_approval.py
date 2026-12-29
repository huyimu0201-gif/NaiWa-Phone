# SPDX-License-Identifier: Apache-2.0
"""In-process operator callbacks. No desktop interaction or RPC."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from unittest.mock import patch

import pytest

from naiwa.safety import ApprovalGate, SafetyError


@pytest.mark.parametrize("duration", [False, 0, -1, float("inf"), float("nan"), 301, None])
def test_finite_positive_deadline(duration):
    with pytest.raises(ValueError, match="invalid_approval_timeout"):
        ApprovalGate(timeout=duration)


def test_no_callback_is_never_auto_approval():
    gate = ApprovalGate()
    with pytest.raises(SafetyError, match="approval_unavailable"):
        gate.approve("payment", epoch=0, binding="request", alive=lambda: True)


@pytest.mark.parametrize("first", ["pending", "decide"])
def test_eof_rejects_local_answers_before_the_waiter_can_poll(first):
    prompt, release, online = Queue(), threading.Event(), threading.Event()
    online.set()

    def operator(data):
        if data:
            prompt.put(data)
            release.wait(timeout=3)

    gate = ApprovalGate(operator)
    with ThreadPoolExecutor(max_workers=1) as executor:
        action = executor.submit(gate.approve, "send", epoch=0, binding="op", alive=online.is_set)
        ticket = prompt.get(timeout=2)["id"]
        try:
            online.clear()
            if first == "pending":
                assert gate.pending is None
            assert not gate.decide(ticket, True)
            # A transient return of the same transport cannot restore this request.
            online.set()
            assert gate.pending is None and not gate.decide(ticket, True)
        finally:
            release.set()
        with pytest.raises(SafetyError, match="client_disconnected"):
            action.result(timeout=2)


def test_liveness_probe_does_not_hold_the_gate_lock_or_rebind_after_takeover():
    prompt, release, running = Queue(), threading.Event(), threading.Event()
    checking = threading.Event()

    def alive():
        if checking.is_set():
            running.set()
            release.wait(timeout=3)
        return True

    def operator(data):
        if data:
            prompt.put(data)
            release.wait(timeout=3)

    gate = ApprovalGate(operator)
    with ThreadPoolExecutor(max_workers=3) as executor:
        action = executor.submit(gate.approve, "send", epoch=0, binding="op", alive=alive)
        ticket = prompt.get(timeout=2)["id"]
        checking.set()
        decision = executor.submit(gate.decide, ticket, True)
        try:
            assert running.wait(timeout=2)
            executor.submit(gate.takeover).result(timeout=1)
        finally:
            release.set()
        assert not decision.result(timeout=2)
        with pytest.raises(SafetyError, match="human_control"):
            action.result(timeout=2)


@pytest.mark.parametrize("choice,expected", [(True, None), (False, "approval_denied")])
def test_desktop_decision_is_single_use_even_after_completion(choice, expected):
    updates = Queue()
    gate = ApprovalGate(push=updates.put, timeout=5)
    fields = dict(epoch=gate.epoch, binding="one-action", alive=lambda: True)
    with ThreadPoolExecutor(max_workers=1) as executor:
        result = executor.submit(gate.approve, "delete", **fields)
        view = updates.get(timeout=2)
        assert set(view) == {"reason", "binding", "expires_in", "id"}
        assert view["binding"] == "one-action" and view["reason"] == "delete"
        assert 0 < view["expires_in"] <= 5 and not result.done()
        ticket = view["id"]
        view["id"] = "other"
        assert gate.pending["id"] == ticket
        assert not gate.decide("other", True)
        assert not gate.decide("不是票据", True)
        assert not gate.decide(ticket, 1)
        with pytest.raises(SafetyError, match="approval_busy"):
            gate.approve("send", epoch=0, binding="b", alive=lambda: True)
        assert gate.decide(ticket, choice)
        assert not gate.decide(ticket, not choice)
        if expected:
            with pytest.raises(SafetyError, match=expected):
                result.result(timeout=2)
        else:
            assert result.result(timeout=2) is None
        assert updates.get(timeout=2) == {}
        assert gate.pending is None and not gate.decide(ticket, True)
    with pytest.raises(SafetyError, match="approval_replay"):
        gate.approve("delete", **fields)


@pytest.mark.parametrize(
    "event,error",
    [
        ("takeover", "human_control"),
        ("disconnect", "stale_epoch"),
        ("resume", "stale_epoch"),
        ("client", "client_disconnected"),
    ],
)
def test_revocation_wakes_a_pending_review_and_rejects_late_approval(event, error):
    updates = Queue()
    gate = ApprovalGate(push=updates.put, timeout=10)
    online = threading.Event()
    online.set()
    with ThreadPoolExecutor(max_workers=1) as executor:
        result = executor.submit(gate.approve, "payment", epoch=0, binding="b", alive=online.is_set)
        ticket = updates.get(timeout=2)["id"]
        if event == "client":
            online.clear()
        elif event == "resume":
            # Wake the blocked waiter only after both transitions.
            with gate._lock:
                gate.takeover()
                gate.resume(gate.takeover_seq)
        else:
            getattr(gate, event)()
        with pytest.raises(SafetyError, match=error):
            result.result(timeout=2)
        assert updates.get(timeout=2) == {}
        assert gate.pending is None and not gate.decide(ticket, True)
    if event == "takeover":
        gate.disconnect()
        assert gate.taken_over
        with pytest.raises(SafetyError, match="human_control"):
            gate.check(gate.epoch)
        gate.resume(gate.takeover_seq)
        assert not gate.taken_over
        with pytest.raises(SafetyError, match="stale_epoch"):
            gate.check(0)
        gate.check(gate.epoch)


def test_expiry_uses_monotonic_deadline_not_wall_clock():
    now = [13.0]

    def operator(event):
        if event:
            now[0] += event["expires_in"]
            assert not gate.decide(event["id"], True)

    gate = ApprovalGate(push=operator, timeout=5)
    with patch("naiwa.safety.approval.time.monotonic", side_effect=lambda: now[0]):
        with pytest.raises(SafetyError, match="approval_expired"):
            gate.approve("payment", epoch=0, binding="a", alive=lambda: True)
    assert gate.pending is None


def test_approval_expires_even_if_desktop_never_answers():
    events = []
    gate = ApprovalGate(push=events.append, timeout=0.01)
    with pytest.raises(SafetyError, match="approval_expired"):
        gate.approve("send", epoch=0, binding="a", alive=lambda: True)
    assert events[-1] == {}
    assert not gate.decide(events[0]["id"], True)


@pytest.mark.parametrize(
    "event,code",
    [
        ("lost", "client_disconnected"),
        ("pause", "human_control"),
        ("invalid", "client_disconnected"),
        ("broken_ui", "approval_unavailable"),
    ],
)
def test_a_positive_answer_does_not_outlive_the_client_or_handoff(event, code):
    connected = [True]

    def alive():
        if connected[0] is None:
            raise ConnectionResetError("must remain local")
        return connected[0]

    def operator(view):
        if view:
            assert gate.decide(view["id"], True)
        elif event == "pause":
            gate.takeover()
        elif event == "broken_ui":
            raise RuntimeError("client-provided data stays local")
        else:
            connected[0] = None if event == "invalid" else False

    gate = ApprovalGate(operator)
    with pytest.raises(SafetyError, match=code) as exc:
        gate.approve("send", epoch=0, binding="op-1", alive=alive)
    assert str(exc.value) == code
    assert gate.pending is None


def test_concurrent_decision_race_has_one_winner_and_no_cross_device_effects():
    updates = Queue()
    other = ApprovalGate()
    gate = ApprovalGate(updates.put)
    with ThreadPoolExecutor(max_workers=10) as executor:
        result = executor.submit(gate.approve, "send", epoch=0, binding="a", alive=lambda: True)
        ticket = updates.get(timeout=2)["id"]
        other.takeover()
        assert not other.decide(ticket, True)
        barrier = threading.Barrier(8)

        def click_once(_):
            barrier.wait(timeout=3)
            return gate.decide(ticket, True)

        assert sum(executor.map(click_once, range(8))) == 1
        assert result.result(timeout=2) is None
        assert not gate.taken_over and other.taken_over


def test_cancelling_one_prompt_cannot_approve_the_next_one():
    seen = []

    def operator(view):
        if not view:
            return
        for ticket in seen:
            assert not gate.decide(ticket, True)
        seen.append(view["id"])
        assert gate.decide(view["id"], len(seen) == 2)

    gate = ApprovalGate(operator)
    with pytest.raises(SafetyError, match="approval_denied"):
        gate.approve("send", epoch=0, binding="first", alive=lambda: True)
    gate.approve("send", epoch=0, binding="next", alive=lambda: True)
    assert len(set(seen)) == 2


def test_callback_failure_clears_state_and_never_exposes_operator_content():
    def operator(view):
        if view:
            raise ValueError("synthetic private screen label")

    gate = ApprovalGate(operator)
    with pytest.raises(SafetyError, match="approval_unavailable") as exc:
        gate.approve("send", epoch=gate.epoch, binding="req", alive=lambda: True)
    assert gate.pending is None and "private" not in str(exc.value)


@pytest.mark.parametrize("allow", [False, True])
@pytest.mark.parametrize(
    "event,error",
    [
        ("deadline", "approval_expired"),
        ("takeover", "human_control"),
        ("resume", "stale_epoch"),
        ("disconnect", "stale_epoch"),
        ("client", "client_disconnected"),
        ("publish", "approval_unavailable"),
        ("dismiss", "approval_unavailable"),
    ],
)
def test_accepted_refusal_survives_delayed_waiter_and_cleanup(allow, event, error):
    now = [10.0]
    online = threading.Event()
    online.set()
    accepted, dismissed = [], []

    def operator(prompt):
        if not prompt:
            dismissed.append(True)
            if event == "dismiss":
                raise ConnectionError("dismiss failed")
            return
        # Hold the waiter inside its callback until the decision and the racing
        # event have both happened, independent of thread scheduling.
        now[0] += prompt["expires_in"] - 0.001
        accepted.append(gate.decide(prompt["id"], allow))
        if event == "deadline":
            now[0] += 0.01
        elif event == "client":
            online.clear()
        elif event == "publish":
            raise ConnectionError("publish failed")
        elif event == "resume":
            gate.takeover()
            gate.resume(gate.takeover_seq)
        elif event != "dismiss":
            getattr(gate, event)()

    gate = ApprovalGate(operator)
    with patch("naiwa.safety.approval.time.monotonic", side_effect=lambda: now[0]):
        with pytest.raises(SafetyError) as exc:
            gate.approve("payment", epoch=0, binding="one", alive=online.is_set)
    assert exc.value.code == (error if allow else "approval_denied")
    assert accepted == [True] and dismissed == [True] and gate.pending is None


@pytest.mark.parametrize("allow", [False, True])
def test_answer_accepted_while_waiter_checks_connection(allow):
    caller = threading.get_ident()
    prompts, checking, release = Queue(), threading.Event(), threading.Event()
    published = threading.Event()

    def operator(prompt):
        if prompt:
            published.set()
            prompts.put(prompt)

    def alive():
        if published.is_set() and threading.get_ident() != caller:
            checking.set()
            release.wait(timeout=3)
            return False
        return True

    gate = ApprovalGate(operator)
    with ThreadPoolExecutor(max_workers=1) as executor:
        action = executor.submit(gate.approve, "payment", epoch=0, binding="one", alive=alive)
        try:
            prompt = prompts.get(timeout=2)
            assert checking.wait(timeout=2)
            assert gate.decide(prompt["id"], allow)
        finally:
            release.set()
        expected = "client_disconnected" if allow else "approval_denied"
        with pytest.raises(SafetyError, match=expected):
            action.result(timeout=2)
    assert gate.pending is None


@pytest.mark.parametrize("event", ["deadline", "disconnect", "changed_target"])
def test_late_refusal_is_not_recorded_as_an_accepted_decision(event):
    now = [10.0]
    attempts = []

    def operator(prompt):
        if not prompt:
            return
        if event == "deadline":
            now[0] += prompt["expires_in"]
        elif event == "changed_target":
            gate.changed_target(prompt["id"])
        else:
            gate.disconnect()
        attempts.append(gate.decide(prompt["id"], False))

    expected = {
        "deadline": "approval_expired",
        "disconnect": "stale_epoch",
        "changed_target": "target_changed",
    }
    gate = ApprovalGate(operator)
    with patch("naiwa.safety.approval.time.monotonic", side_effect=lambda: now[0]):
        with pytest.raises(SafetyError, match=expected[event]):
            gate.approve("payment", epoch=0, binding="one", alive=lambda: True)
    assert attempts == [False] and gate.pending is None
