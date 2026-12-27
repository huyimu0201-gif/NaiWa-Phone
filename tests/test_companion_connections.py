# SPDX-License-Identifier: Apache-2.0
"""Companion connection errors across the desktop and Agent paths."""

import asyncio

import pytest
import test_companion as peer
from test_companion import phone as local_peer  # noqa: F401
from test_mcp import packet, tool

from naiwa.contract import Fault
from naiwa.demo import DemoProvider
from naiwa.desktop import Desktop
from naiwa.gateway import Gateway
from naiwa.mcp import Session, init_params
from naiwa.pool import Pool


@pytest.mark.parametrize("route", ["secure", "auto"])
def test_companion_default_virtual_never_opens_main(route):
    provider = DemoProvider()
    provider.rows[0]["route"] = "secure"
    pool = Pool([provider])
    gateway = Gateway(pool)
    desktop = Desktop(gateway)
    client = gateway.client()
    try:
        with pytest.raises(Fault, match="^companion_main_only$"):
            client.call("phone_connect", {"route": route})
        with pytest.raises(Fault, match="^companion_main_only$"):
            desktop.command({"op": "open", "options": {"route": route, "virtual": True}})
        assert not provider.opened and not pool.states()
    finally:
        client.disconnect()
        desktop.close()
        pool.close()


@pytest.mark.integration
def test_mtls_open_busy_keeps_the_original_mirror(local_peer, monkeypatch):  # noqa: F811
    first = Pool([local_peer.load()])
    second = Pool([local_peer.load()])
    owner = Desktop(Gateway(first))
    gateway = Gateway(second)
    contender = Desktop(gateway)
    options = {"route": "secure", "device": peer.ALIAS, "virtual": False}
    reply = peer._reply

    def single_slot(sock, seq, **data):
        # CompanionServer rejects a second open with a bare negative receipt.
        if "video_width" in data:
            return reply(sock, seq, ok=False, detail="private-marker")
        return reply(sock, seq, **data)

    async def connect():
        session = Session(gateway.client())
        try:
            await session.handle(packet(1, "initialize", **init_params()))
            await session.handle(packet(None, "notifications/initialized"))
            response = await session.handle(tool(2, "phone_connect", **options))
            assert response["result"] == {
                "isError": True,
                "content": [{"type": "text", "text": "companion_busy"}],
            }
        finally:
            session.close()

    try:
        pane = owner.command({"op": "open", "options": options})
        with monkeypatch.context() as patch:
            patch.setattr(peer, "_reply", single_slot)
            with pytest.raises(Fault, match="^companion_busy$"):
                contender.command({"op": "open", "options": options})
            asyncio.run(connect())
        assert not contender.status()["surfaces"] and not contender.status()["agents"]
        assert owner.status()["surfaces"][0]["online"]
        ops = [row["op"] for row in local_peer.received]
        assert ops.count("open") == 3 and ops.count("video") == 1
        assert "act" not in ops and "stop_wireless" not in ops
        owner.command({"op": "close", "pane": pane["pane"]})
        assert contender.command({"op": "open", "options": options})["virtual"] is False
    finally:
        contender.close()
        owner.close()
        second.close()
        first.close()


@pytest.mark.integration
def test_mtls_virtual_checkup_survives_main_only_connection_guard(local_peer):  # noqa: F811
    pool = Pool([local_peer.load()])
    client = Gateway(pool).client()
    try:
        with pytest.raises(Fault, match="^companion_main_only$"):
            client.call("phone_step")
        checkup = client.call("phone_checkup")
        assert (
            next(c for c in checkup["checks"] if c["name"] == "virtual_display")["status"]
            == "blocked"
        )
        assert {row["op"] for row in local_peer.received} == {"info"}
    finally:
        client.disconnect()
        pool.close()
