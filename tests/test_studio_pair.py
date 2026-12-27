# SPDX-License-Identifier: Apache-2.0
"""Interactive pairing uses in-process transcripts only, even in the Android branch."""

import re
import threading

import pytest
from test_engine_pairing import _CODE, _CONNECT, _GUID, _HOST, _PAIR, PairingAdb

from naiwa.contract import Fault
from naiwa.demo import DemoProvider
from naiwa.desktop import Desktop
from naiwa.engine import AndroidProvider, qr_matrix
from naiwa.gateway import Gateway
from naiwa.pool import Pool

CODE = {"op": "pair_code", "address": _PAIR, "code": _CODE}
CONNECT = {"op": "pair_connect", "address": _CONNECT}


@pytest.fixture
def android():
    fake = PairingAdb()
    pool = Pool([AndroidProvider(transport=fake)])
    desktop = Desktop(Gateway(pool))
    try:
        yield desktop, fake
    finally:
        desktop.close()
        if worker := desktop.pairing._worker:
            worker.join(3)
            assert not worker.is_alive()
        pool.close()


def poll(desktop, request, cancel=False):
    return desktop.command({"op": "pair_cancel" if cancel else "pair_status", "id": request["id"]})


def completed(desktop, request):
    worker = desktop.pairing._worker
    worker.join(3)
    assert not worker.is_alive()
    result = poll(desktop, request)
    assert result["expires_in"] == 0 and not result["demo"]
    assert "matrix" not in result
    assert all(value not in str(result) for value in (_HOST, _GUID, _CODE))
    return result


def test_demo_cannot_pair_a_phone_or_replay_qr(monkeypatch):
    pool = Pool([DemoProvider()])
    desktop = Desktop(Gateway(pool))
    shown = []

    def matrix(value):
        shown.append(value)
        return qr_matrix(value)

    monkeypatch.setattr("naiwa.studio_pair.qr_matrix", matrix)
    try:
        first = desktop.command({"op": "pair_qr"})
        assert first["demo"] and first["phase"] == "waiting" and 0 < first["expires_in"] <= 90
        assert len(first["matrix"]) == 29
        assert all(re.fullmatch("[01]{29}", row) for row in first["matrix"])
        assert shown[0].startswith("NAIWA-OFFLINE-DEMO-")
        assert "matrix" not in poll(desktop, first)
        assert "matrix" not in desktop.status()
        with pytest.raises(Fault, match="pairing_busy"):
            desktop.command(CODE)
        for bad in ["x", "", "错误"]:
            with pytest.raises(Fault, match="unknown_pairing"):
                poll(desktop, {"id": bad}, cancel=True)
        assert poll(desktop, first, cancel=True)["phase"] == "cancelled"
        second = desktop.command({"op": "pair_qr"})
        assert first["id"] != second["id"] and first["matrix"] != second["matrix"]
        with pytest.raises(Fault, match="unknown_pairing"):
            poll(desktop, first)
        desktop.pairing._attempt.cancel.deadline = 0
        assert poll(desktop, second)["phase"] == "expired"
        third = desktop.command({"op": "pair_qr"})
        desktop.pairing._attempt.cancel.last_seen -= 13
        desktop.pairing.sweep()
        assert poll(desktop, third)["phase"] == "expired"
        for request in (CODE, CONNECT):
            result = desktop.command(request)
            assert (
                result["demo"] and result["device"] == "demo-1" and result["phase"] == "connected"
            )
            assert _HOST not in str(result) and _CODE not in str(result)
        assert desktop.pairing._worker is None
    finally:
        desktop.close()
        pool.close()


@pytest.mark.parametrize(
    "data",
    [
        {**CODE, "code": "１２３４５６"},
        {**CODE, "code": "123"},
        {**CODE, "code": " 123456"},
        {**CODE, "connect": _PAIR},
        {**CODE, "connect": "192.0.2.34:50001"},
        {**CODE, "address": "127.0.0.1:1"},
        {**CONNECT, "address": "example.invalid:2"},
        {**CONNECT, "address": "0.0.0.0:0"},
        {**CONNECT, "address": "192.0.2.24:70000"},
    ],
)
def test_invalid_pair_fields_do_not_start_provider(android, data):
    desktop, fake = android
    with pytest.raises(Fault):
        desktop.command(data)
    assert not fake.calls and desktop.pairing._worker is None


def test_code_and_connect_only_return_public_aliases(android):
    desktop, fake = android
    for request in (CODE, CONNECT, {**CODE, "connect": _CONNECT}):
        fake.device = ""
        result = completed(desktop, desktop.command(request))
        assert result["phase"] == "connected" and result["device"].startswith("wifi-")
    assert fake.pair_inputs == [_CODE.encode() + b"\n"] * 2
    assert _CODE not in str(fake.calls)


def test_pair_succeeded_but_manual_connect_port_needed(android):
    desktop, fake = android
    fake.mdns_enabled = False
    result = completed(desktop, desktop.command(CODE))
    assert result["phase"] == "paired" and "device" not in result
    assert not any(call[0] == "connect" for call in fake.calls)


def test_raw_transport_errors_are_never_returned(android, monkeypatch):
    desktop, fake = android

    def fail(*_, **__):
        raise RuntimeError("untrusted " + _PAIR + _CODE)

    monkeypatch.setattr(fake, "run", fail)
    result = completed(desktop, desktop.command(CODE))
    assert result["phase"] == "error" and result["error"] == "pairing_failed"
    assert "untrusted" not in str(result)


@pytest.mark.parametrize("cancel", ["none", "cancel", "expire", "no-sweep", "close"])
def test_qr_cancelled_during_discovery_never_pairs(android, cancel, monkeypatch):
    desktop, fake = android
    started, resume = threading.Event(), threading.Event()
    secret = []
    original = fake.run

    def capture(value):
        match = re.fullmatch(r"WIFI:T:ADB;S:([^;]+);P:([^;]+);;", value)
        fake.name = match[1]
        secret.append(match[2])
        return qr_matrix(value)

    def wait(*args, **kwargs):
        if args[0] == "mdns":
            started.set()
            assert resume.wait(3)
        return original(*args, **kwargs)

    monkeypatch.setattr("naiwa.studio_pair.qr_matrix", capture)
    monkeypatch.setattr(fake, "run", wait)
    try:
        qr = desktop.command({"op": "pair_qr"})
        assert started.wait(2) and qr["phase"] == "waiting" and len(qr["matrix"]) == 29
        assert secret[0] not in str(qr) and fake.name not in str(qr)
        assert "matrix" not in poll(desktop, qr)
        if cancel == "cancel":
            assert poll(desktop, qr, cancel=True)["phase"] == "cancelled"
        elif cancel in ("expire", "no-sweep"):
            desktop.pairing._attempt.cancel.last_seen -= 13
            if cancel == "expire":
                desktop.pairing.sweep()
        elif cancel == "close":
            desktop.pairing.close()
        if cancel not in ("none", "no-sweep"):
            with pytest.raises(Fault, match="pairing_busy|client_disconnected"):
                desktop.command(CODE)
    finally:
        resume.set()
    result = completed(desktop, qr)
    if cancel == "none":
        assert result["phase"] == "connected"
        assert secret[0] not in str(fake.calls) and secret[0] not in str(result)
        assert fake.pair_inputs == [secret[0].encode() + b"\n"]
    else:
        assert result["phase"] == ("expired" if cancel in ("expire", "no-sweep") else "cancelled")
        assert not fake.pair_inputs and not fake.device


def test_ten_consecutive_cancellations_during_discovery_do_not_regenerate(android, monkeypatch):
    desktop, fake = android
    original = fake.run
    entered, finish = threading.Event(), threading.Event()
    ids, matrices = set(), set()

    def delayed(*args, **kwargs):
        if args == ("mdns", "services"):
            entered.set()
            assert finish.wait(3)
        return original(*args, **kwargs)

    monkeypatch.setattr(fake, "run", delayed)
    for _ in range(10):
        finish.clear()
        entered.clear()
        try:
            qr = desktop.command({"op": "pair_qr"})
            assert qr["phase"] == "waiting" and entered.wait(2)
            assert qr["id"] not in ids and tuple(qr["matrix"]) not in matrices
            ids.add(qr["id"])
            matrices.add(tuple(qr["matrix"]))
            cancelled = poll(desktop, qr, cancel=True)
            assert cancelled["phase"] == "cancelled" and cancelled["expires_in"] == 0
            assert "matrix" not in cancelled
        finally:
            finish.set()
        assert completed(desktop, qr) == cancelled
        desktop.pairing.sweep()
        assert poll(desktop, qr) == cancelled
    assert sum(call == ("mdns", "services") for call in fake.calls) == 10
    assert not fake.pair_inputs and not fake.device


def test_cancel_after_pair_dispatch_never_auto_connects(android, monkeypatch):
    desktop, fake = android
    original = fake.run
    sent, resume = threading.Event(), threading.Event()

    def hold_reply(*args, **kwargs):
        result = original(*args, **kwargs)
        if args[0] == "pair":
            sent.set()
            assert resume.wait(3)
        return result

    monkeypatch.setattr(fake, "run", hold_reply)
    try:
        request = desktop.command({**CODE, "connect": _CONNECT})
        assert sent.wait(2)
        assert poll(desktop, request, cancel=True)["phase"] == "cancelled"
    finally:
        resume.set()
    assert completed(desktop, request)["phase"] == "cancelled"
    assert fake.calls == [("pair", _PAIR)]
