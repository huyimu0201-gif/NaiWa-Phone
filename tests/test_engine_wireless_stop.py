# SPDX-License-Identifier: Apache-2.0
"""Synthetic ADB transcripts only. No subprocess, network, or physical device."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from naiwa.engine import AndroidProvider, EngineError, provider

PEER = "192.0.2.24:31002"
GUID = "adb-sample-alpha"
NAMED = GUID + "._adb-tls-connect._tcp"
OTHER = "192.0.2.45:31456"
SECOND = "adb-sample-beta"


class FakeStream:
    def __init__(self, device, record, settings, sink):
        self.device = device
        self.display = 9 if settings.virtual else 0
        self.online = False

    def start(self, server):
        self.online = True

    def alive(self):
        return self.online

    def close(self):
        self.online = False


class FakeAdb:
    def __init__(self):
        self.calls = []
        self.rows = {9: PEER}
        self.names = [(GUID, PEER), (SECOND, OTHER)]
        self.identity = "sample-one"
        self.port = 31002
        self.api = 35
        self.ack = "ok"
        self.reads = 0
        self.swap = False

    def run(self, *args, timeout=1):
        self.calls.append(args)
        if args == ("devices", "-l"):
            self.reads += 1
            if self.swap and self.reads > 1:
                self.rows[20] = self.rows.pop(9)
            if self.ack == "empty" and 9 not in self.rows:
                return ""
            return "List of devices attached\n" + "".join(
                f"{serial} device transport_id:{tid}\n" for tid, serial in self.rows.items()
            )
        if args == ("mdns", "services"):
            return "".join(f"{g} _adb-tls-connect._tcp. {ip}\n" for g, ip in self.names)
        if args[:1] == ("-t",):
            assert args[2] == "shell" and "wm size" in args[3]
            tid = int(args[1])
            serial = self.rows[tid]
            port = 31456 if serial == OTHER else self.port
            identity = "sample-two" if serial == OTHER else self.identity
            return (
                f"ro.serialno={identity}\nro.build.version.sdk={self.api}\n"
                f"service.adb.tls.port={port}\nservice.adb.tcp.port=5555"
            )
        if args[:1] == ("disconnect",):
            serial = self.rows[9]
            assert args == ("disconnect", serial) and serial and serial != "usb-sample"
            if self.ack == "timeout":
                raise EngineError("adb_timeout")
            if self.ack != "still_online":
                self.rows.pop(9)
            if self.ack == "replaced":
                self.rows[10] = serial
            if self.ack == "wrong":
                return "disconnected everything"
            return "disconnected " + serial + "\n"
        raise AssertionError("unexpected transport operation")


@pytest.fixture
def link(monkeypatch):
    fake = FakeAdb()
    monkeypatch.setattr(provider, "Stream", FakeStream)
    monkeypatch.setattr(provider, "artifact_digest", lambda _: provider.SERVER_SHA256)
    owner = AndroidProvider(transport=fake, server="unused")

    def connect(tid=9, virtual=False):
        rows = owner.list_devices()
        alias = next(
            r["device"]
            for r in rows
            if owner.registry.resolve(r["device"]).entry.transport_id == tid
        )
        endpoint = owner.open(alias, virtual, "balanced", "h264", 60, None)
        fake.calls.clear()
        fake.reads = 0
        return endpoint

    try:
        yield fake, owner, connect
    finally:
        owner.close()


@pytest.mark.parametrize("serial", [PEER, NAMED, NAMED + ".local.", "[fd00::9]:31002"])
def test_stop_exact_original_transport_preserves_other_links_and_forgets_only_its_guid(
    link, serial
):
    fake, owner, connect = link
    fake.rows = {9: serial, 11: "usb-sample", 12: OTHER}
    if serial.startswith("["):
        fake.names[0] = GUID, serial
    other = connect(12)
    endpoint = connect()
    assert owner._guids[endpoint.record.device] == GUID
    assert endpoint.stop_wireless() is None
    assert fake.rows == {11: "usb-sample", 12: OTHER} and other.alive()
    assert owner._guids == {other.record.device: SECOND}
    assert [args for args in fake.calls if args[0] == "disconnect"] == [("disconnect", serial)]
    assert all(args[1] == "9" for args in fake.calls if args[0] == "-t")
    assert not endpoint.alive()
    with pytest.raises(EngineError, match="device_not_found"):
        owner.registry.resolve(endpoint.record.device)
    fake.calls.clear()
    with pytest.raises(EngineError, match="^wireless_stop_unverified$"):
        endpoint.stop_wireless()
    assert not owner.reconnect(endpoint.record.device) and not fake.calls


def test_numeric_route_with_android_tls_port_needs_no_mdns(link):
    fake, owner, connect = link
    fake.names.clear()
    endpoint = connect()
    endpoint.stop_wireless()
    assert not fake.rows and not owner._guids


@pytest.mark.parametrize("serial", ["usb-sample", PEER])
def test_stop_refuses_usb_or_shared_displays_before_discovery(link, serial):
    fake, _, connect = link
    fake.rows[9] = serial
    endpoint = connect()
    if serial == PEER:
        connect(virtual=True)
    with pytest.raises(EngineError, match="^wireless_stop_unverified$"):
        endpoint.stop_wireless()
    assert endpoint.alive() and not fake.calls


@pytest.mark.parametrize(
    "change",
    ["id", "address", "identity", "port", "legacy", "guid", "duplicate", "missing", "late"],
)
def test_stop_revalidates_target_before_disconnect(link, change):
    fake, owner, connect = link
    fake.rows[9] = NAMED
    endpoint = connect()
    if change == "id":
        fake.rows[10] = fake.rows.pop(9)
    elif change == "address":
        fake.rows[9] = PEER
    elif change == "identity":
        fake.identity = "new-device"
    elif change == "port":
        fake.port += 1
    elif change == "legacy":
        fake.api = 29
    elif change == "guid":
        fake.names[0] = "unrelated", PEER
    elif change == "duplicate":
        fake.names.append((GUID, "192.0.2.90:31002"))
    elif change == "missing":
        fake.names.clear()
    else:
        fake.swap = True
    with pytest.raises(EngineError, match="^wireless_stop_unverified$"):
        endpoint.stop_wireless()
    assert endpoint.alive() and owner._guids[endpoint.record.device] == GUID
    assert all(args[0] != "disconnect" for args in fake.calls)


def test_merged_mdns_and_numeric_inventory_is_not_a_unique_transport(link):
    fake, _, connect = link
    fake.rows[9] = NAMED
    fake.rows[10] = PEER
    endpoint = connect()
    with pytest.raises(EngineError, match="^wireless_stop_unverified$"):
        endpoint.stop_wireless()
    assert fake.calls == [("devices", "-l")]


@pytest.mark.parametrize("ack", ["wrong", "timeout", "empty", "still_online", "replaced"])
def test_uncertain_disconnect_retires_grant_no_replay_and_no_auto_reconnect(link, ack):
    fake, owner, connect = link
    endpoint = connect()
    fake.ack = ack
    with pytest.raises(EngineError, match="^wireless_stop_unknown$"):
        endpoint.stop_wireless()
    assert not endpoint.alive() and not owner._guids
    with pytest.raises(EngineError, match="^wireless_stop_unverified$"):
        endpoint.stop_wireless()
    assert not owner.reconnect(endpoint.record.device)
    assert fake.calls.count(("disconnect", PEER)) == 1


def test_reconnect_queued_during_verification_cannot_replay_the_retired_guid(link):
    fake, owner, connect = link
    endpoint = connect()
    checking, reconnecting = Event(), Event()
    original = fake.run

    def pause(*args, **kwargs):
        if args == ("mdns", "services"):
            checking.set()
            assert reconnecting.wait(2)
        return original(*args, **kwargs)

    def reconnect():
        reconnecting.set()
        return owner.reconnect(endpoint.record.device)

    fake.run = pause
    with ThreadPoolExecutor(2) as pool:
        stop = pool.submit(endpoint.stop_wireless)
        assert checking.wait(2)
        resume = pool.submit(reconnect)
        assert stop.result(timeout=2) is None
        assert not resume.result(timeout=2)
    assert fake.calls.count(("mdns", "services")) == 1
    assert fake.calls.count(("disconnect", PEER)) == 1
