# SPDX-License-Identifier: Apache-2.0
"""Real subprocess pipes, real Streamable HTTP clients, and a shared mock phone."""

import asyncio
import base64
import json
import os
import secrets
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import aiohttp
import pytest
from mcp import ClientSession, StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client

from naiwa.contract import CATALOG
from naiwa.demo import DemoProvider
from naiwa.gateway import Gateway
from naiwa.http import Server
from naiwa.mcp import Session, decode, init_params
from naiwa.platforms import Address, announce, locate
from naiwa.pool import Pool
from naiwa.video import VIDEO_HEADER

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.integration


def packet(rid, method, **params):
    value = {"jsonrpc": "2.0", "method": method, "params": params}
    if rid is not None:
        value["id"] = rid
    return value


def tool(rid, tool_name, **fields):
    return packet(rid, "tools/call", name=tool_name, arguments=fields)


def field(value, name):
    return getattr(
        value,
        name,
        getattr(value, name.split("_")[0] + "".join(a.title() for a in name.split("_")[1:]), None),
    )


def stdio(*options):
    return stdio_client(
        StdioServerParameters(
            command=sys.executable,
            args=["-I", "-B", "-X", "utf8", str(ROOT / "run.py"), "stdio", *options],
        )
    )


@asynccontextmanager
async def api(*, approval_mode=None, disabled_tools=(), **opts):
    provider = DemoProvider()
    reviews = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def notify(event):
        if event:
            loop.call_soon_threadsafe(reviews.put_nowait, event)

    secret = secrets.token_urlsafe(36)
    server = Server(
        Gateway(
            Pool([provider], notify=notify, approval_seconds=4),
            approval_mode=approval_mode,
            disabled_tools=disabled_tools,
        ),
        desktop_token=secret,
        **opts,
    )
    address = await server.start()
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as http:
            yield (http, address, secret, provider, server, reviews)
    finally:
        await server.close()


def auth(key):
    return {"Authorization": "Bearer " + key}


async def connect(http, address):
    url = address.url + "/mcp"
    headers = {**auth(address.token), "Accept": "application/json, text/event-stream"}
    async with http.post(url, headers=headers, json=packet(1, "initialize", **init_params())) as r:
        assert r.status == 200
        assert (await r.json())["result"]["serverInfo"]["name"] == "naiwa_phone"
        headers["Mcp-Session-Id"] = r.headers["Mcp-Session-Id"]
        headers["Mcp-Protocol-Version"] = "2025-11-25"
    async with http.post(url, headers=headers, json=packet(None, "notifications/initialized")) as r:
        assert r.status == 202 and not await r.read()
    return headers


async def rpc(http, address, headers, body):
    async with http.post(address.url + "/mcp", headers=headers, json=body) as response:
        assert response.status == 200
        return await response.json()


async def admin(http, address, token, **params):
    async with http.post(address.url + "/v1/desktop", headers=auth(token), json=params) as response:
        assert response.status == 200
        return await response.json()


def test_real_stdio_mcp_sdk_and_legacy_name():
    async def run():
        async with stdio("--demo", "--name", "nova_phone") as streams:
            async with ClientSession(*streams[:2]) as session:
                info = await session.initialize()
                assert field(info, "server_info").name == "nova_phone"
                assert {t.name for t in (await session.list_tools()).tools} == set(CATALOG)
                for tool_name in (
                    "phone_list_devices",
                    "phone_checkup",
                    "phone_connect",
                    "phone_step",
                ):
                    reply = await session.call_tool(tool_name, {})
                    assert not field(reply, "is_error")
                page = json.loads(reply.content[0].text)
                clicked = await session.call_tool(
                    "phone_step",
                    {
                        "action": "click",
                        "target": page["controls"][0]["ref"],
                        "session": page["session"],
                    },
                )
                assert json.loads(clicked.content[0].text)["ready"]
                written = await session.call_tool(
                    "phone_text", {"session": page["session"], "text": "你好，奶蛙 🐸"}
                )
                assert json.loads(written.content[0].text)["verified"]
                assert base64.b64decode(written.content[1].data).startswith(b"\xff\xd8")
                closed = await session.call_tool("phone_close", {})
                assert closed.content[0].text == "Closed"

    asyncio.run(run())


def test_streamable_http_official_sdk_end_to_end():
    async def run():
        async with api() as (_, address, _, p, server, _):
            # MCP 2.x uses the httpx2 transport, earlier SDKs use httpx.
            import httpx
            from mcp.client import streamable_http as transport

            http = getattr(transport, "httpx2", httpx)
            async with http.AsyncClient(trust_env=False, headers=auth(address.token)) as client:
                async with streamable_http_client(
                    address.url + "/mcp", http_client=client
                ) as streams:
                    async with ClientSession(*streams[:2]) as session:
                        info = await session.initialize()
                        assert field(info, "server_info").name == "naiwa_phone"
                        assert len((await session.list_tools()).tools) == 15 and not p.opened
                        reply = await session.call_tool("phone_step", {})
                        assert not field(reply, "is_error")
                        assert len(json.loads(reply.content[0].text)["controls"]) == 4
                        assert len(p.opened) == 1
            assert not server.sessions and not p.opened[0].alive()

    asyncio.run(run())


def test_stdio_and_http_share_daemon_and_revocation(tmp_path):
    async def run():
        async with api() as (http, a, secret, p, server, _):
            with announce(tmp_path / "state", a):
                headers = await connect(http, a)
                req = await rpc(http, a, headers, tool(2, "phone_step"))
                page = req["result"]["structuredContent"]
                async with stdio("--runtime-dir", str(tmp_path / "state")) as streams:
                    async with ClientSession(*streams[:2]) as session:
                        await session.initialize()
                        result = await session.call_tool("phone_step", {})
                        assert not field(result, "is_error")
                        page2 = json.loads(result.content[0].text)
                        assert len(p.opened) == 1 and page["session"] != page2["session"]
                        assert len(server.sessions) == 2
                        await session.call_tool("phone_handoff", {"session": page2["session"]})
                        denied = await rpc(http, a, headers, tool(3, "phone_step"))
                        assert denied["result"]["isError"]
                        held = await admin(http, a, secret, op="status")
                        assert held["handoffs"] == ["demo-1"]
                        await admin(http, a, secret, op="resume", **held["handoff_controls"][0])
                        stale = await rpc(
                            http,
                            a,
                            headers,
                            tool(4, "phone_key", session=page["session"], name="back"),
                        )
                        assert stale["result"]["isError"]
                assert p.opened[0].alive() and len(server.sessions) == 1
                async with http.delete(a.url + "/mcp", headers=headers) as r:
                    assert r.status == 204
                assert not p.opened[0].alive()

    asyncio.run(run())


def test_transport_restrictions_streaming_and_anti_replay():
    async def run():
        async with api() as (http, a, secret, p, _, _):
            url = a.url + "/mcp"
            for headers, expected in (
                ({}, 401),
                (auth(secret), 401),
                ({**auth(a.token), "Origin": "https://example.invalid"}, 403),
                ({**auth(a.token), "Host": "outside.invalid"}, 403),
                ({**auth(a.token), "Accept": "image/png"}, 406),
            ):
                async with http.post(url, headers=headers, json={}) as r:
                    assert r.status == expected
            async with http.post(
                a.url + "/v1/desktop", headers=auth(a.token), json={"op": "status"}
            ) as r:
                assert r.status == 401
            async with http.post(url, headers=auth(a.token), json=tool(2, "phone_step")) as r:
                assert r.status == 400
            h = await connect(http, a)
            async with http.get(url, headers=h) as r:
                assert r.status == 405
            async with http.post(
                url, headers={**h, "Mcp-Protocol-Version": "other"}, json=tool(2, "phone_step")
            ) as r:
                assert r.status == 400
            async with http.post(
                url, headers={**h, "Accept": "text/event-stream"}, json=packet(2, "tools/list")
            ) as r:
                assert r.content_type == "text/event-stream"
                data = await r.text()
                assert data.startswith("event: message\ndata: ")
                assert len(json.loads(data.split("data: ", 1)[1])["result"]["tools"]) == 15
            assert not p.opened
            reply = await rpc(http, a, h, tool(3, "phone_step"))
            page = reply["result"]["structuredContent"]
            command = tool(
                4,
                "phone_step",
                session=page["session"],
                target=page["controls"][1]["ref"],
                action="click",
            )
            assert (await rpc(http, a, h, command))["result"]["structuredContent"]["ready"]
            assert (await rpc(http, a, h, command))["error"]["code"] == -32600
            assert p.opened[0].actions == ["tap"]
            assert (await rpc(http, a, h, tool(5, "phone_approve")))["error"]["code"] == -32602
            async with http.delete(url, headers=h) as r:
                assert r.status == 204
            async with http.post(url, headers=h, json=packet(6, "tools/list")) as r:
                assert r.status == 404

    asyncio.run(run())


@pytest.mark.parametrize("end", ["socket", "delete", "cancel", "approve", "deny"])
def test_network_approval_liveness(end):
    async def run():
        async with api(approval_mode="strict") as (http, a, secret, p, server, events):
            headers = await connect(http, a)
            page = (await rpc(http, a, headers, tool(2, "phone_step")))["result"][
                "structuredContent"
            ]
            msg = tool(
                3,
                "phone_step",
                action="click",
                session=page["session"],
                wait_ms=0,
                target=next(c["ref"] for c in page["controls"] if c["label"] == "Allow camera"),
            )
            action = asyncio.create_task(rpc(http, a, headers, msg))
            event = await asyncio.wait_for(events.get(), 2)
            assert (
                "binding" in event and event["reason"] == "permission" and not p.opened[0].actions
            )
            decide = {"op": "decide", "device": event["device"], "id": event["id"], "allow": True}
            if end == "socket":
                action.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await action
            if end == "cancel":
                async with http.post(
                    a.url + "/mcp",
                    headers=headers,
                    json=packet(None, "notifications/cancelled", requestId=3),
                ) as r:
                    assert r.status == 202
            if end == "delete":
                async with http.delete(a.url + "/mcp", headers=headers) as r:
                    assert r.status == 204
            if end in ("approve", "deny"):
                decide["allow"] = end == "approve"
                assert (await admin(http, a, secret, **decide))["accepted"]
            if end != "socket":
                result = await asyncio.wait_for(action, 2)
                if end == "approve":
                    assert result["result"]["structuredContent"]["dispatched"]
                else:
                    assert "error" in result or result["result"]["isError"]
            async with asyncio.timeout(2):
                while (await admin(http, a, secret, op="status"))["pending"]:
                    await asyncio.sleep(0.01)
            assert not server.desktop.status()["pending"]
            assert p.opened[0].actions == (["tap"] if end == "approve" else [])
            async with http.post(a.url + "/v1/desktop", headers=auth(secret), json=decide) as r:
                assert r.status == 409 or not (await r.json())["accepted"]

    asyncio.run(run())


@pytest.mark.parametrize("codec", ["h264", "h265"])
def test_desktop_only_websocket_single_use_ticket_and_ack(codec):
    async def run():
        async with api() as (http, a, secret, p, _, _):
            pane = await admin(http, a, secret, op="open", options={"codec": codec, "fps": 120})
            assert len(p.opened) == 1
            grant = await admin(
                http, a, secret, op="video_ticket", device=pane["device"], virtual=True
            )
            url = a.url + grant["path"]
            with pytest.raises(aiohttp.WSServerHandshakeError):
                await http.ws_connect(url, origin="https://outside.invalid")
            async with http.ws_connect(url, origin="https://tauri.localhost") as ws:
                await ws.send_json({"ticket": grant["ticket"]})
                hello = await ws.receive_json(timeout=2)
                assert hello["protocol"] == "NWV1" and hello["codec"] == codec
                data = await ws.receive_bytes(timeout=2)
                magic, fmt, flags, size, generation, seq, pts, w, h, lag = VIDEO_HEADER.unpack_from(
                    data
                )
                assert (magic, fmt, flags, size, w, h) == (
                    b"NWV1",
                    1 if codec == "h264" else 2,
                    3,
                    32,
                    360,
                    640,
                )
                assert data[32:].startswith(b"\x00\x00\x00\x01")
                await ws.send_json({"op": "ack", "generation": generation, "sequence": seq})
                await ws.send_json({"op": "stats"})
                stats = await ws.receive_json(timeout=2)
                assert stats["lag_ms"] >= 0 and stats["client_dropped"] == 0
                # Publish a burst before yielding to the event loop. One
                # coalesced wake must drain it without an intervening ACK.
                for _ in range(4):
                    p.opened[0].change()
                for n in range(1, 5):
                    next_packet = await ws.receive_bytes(timeout=2)
                    assert VIDEO_HEADER.unpack_from(next_packet)[5] == seq + n
                await ws.send_json({"op": "ack", "generation": generation, "sequence": seq})
                assert (await ws.receive(timeout=2)).type == aiohttp.WSMsgType.CLOSE
            async with http.ws_connect(url) as second:
                await second.send_json({"ticket": grant["ticket"]})
                assert (await second.receive(timeout=2)).type == aiohttp.WSMsgType.CLOSE
            assert (await admin(http, a, secret, op="close", pane=pane["pane"]))["closed"]

    asyncio.run(run())


def test_new_format_replaces_a_key_before_sending_without_wasting_credit(monkeypatch):
    # Reconfigure the display on the callback scheduled immediately before
    # the large video write. The stale key must not consume a decode credit.
    import naiwa.http as transport

    async def run():
        async with api() as (http, address, secret, provider, _, _):
            pane = await admin(http, address, secret, op="open", options={"codec": "h264"})
            grant = await admin(
                http, address, secret, op="video_ticket", device=pane["device"], virtual=True
            )
            endpoint = provider.opened[0]
            original = endpoint.video.generation

            class AtYield:
                def __getattr__(self, name):
                    return getattr(asyncio, name)

                async def sleep(self, delay):
                    if delay == 0 and endpoint.video.generation == original:
                        endpoint.video.configure("h264", 360, 640)
                        endpoint.change()
                    await asyncio.sleep(delay)

            monkeypatch.setattr(transport, "asyncio", AtYield())
            async with http.ws_connect(address.url + grant["path"]) as ws:
                await ws.send_json({"ticket": grant["ticket"]})
                hello = await ws.receive_json(timeout=2)
                assert hello["generation"] == original
                for step in range(1, 4):
                    data = await ws.receive_bytes(timeout=2)
                    generation, seq = VIDEO_HEADER.unpack_from(data)[4:6]
                    assert (generation, seq) == (original + 1, hello["frame"] + step)
                    await ws.send_json({"op": "ack", "generation": generation, "sequence": seq})
                    if step < 3:
                        endpoint.change()

    asyncio.run(run())


def test_state_file_lock_and_discovery_cleanup(tmp_path):
    state = tmp_path / "ipc"
    address = Address(44111, secrets.token_urlsafe(32))
    with announce(state, address):
        assert locate(state) == address and address.token not in repr(address)
        if os.name == "nt":
            assert address.token.encode() not in (state / "agent.ipc").read_bytes()
        with pytest.raises(OSError):
            with announce(state, address):
                pytest.fail("A second owner acquired the same lock")
        assert locate(state) == address
    assert not (state / "agent.ipc").exists()


def test_parser_and_schema_fail_closed():
    for raw in (b"[]", b"null", b'{"id":1,"id":2}', b'{"x":NaN}', b"X" * 140000):
        with pytest.raises(ValueError):
            decode(raw)

    async def run():
        p = DemoProvider()
        session = Session(Gateway(Pool([p])).client())
        assert (await session.handle(packet(1, "tools/list")))["error"]["code"] == -32002
        assert (await session.handle(packet(True, "initialize")))["error"]["code"] == -32600
        assert not p.opened
        session.close()

    asyncio.run(run())


def test_idle_stdio_bridge_reopens_only_on_next_explicit_call(tmp_path):
    from threading import Event

    from naiwa.contract import Fault
    from naiwa.stdio import Bridge

    async def run():
        async with api() as (http, a, _, provider, server, _):
            with announce(tmp_path / "private", a):
                bridge = Bridge(tmp_path / "private")
                try:
                    page = (await bridge("phone_step", {}, 1, Event()))["structuredContent"]
                    sid = next(iter(server.sessions))
                    async with http.delete(
                        a.url + "/mcp", headers={**auth(a.token), "Mcp-Session-Id": sid}
                    ) as response:
                        assert response.status == 204
                    with pytest.raises(Fault, match="local_session_lost"):
                        await bridge(
                            "phone_key", {"session": page["session"], "name": "back"}, 2, Event()
                        )
                    assert not server.sessions
                    assert len(provider.opened) == 1 and not provider.opened[0].actions
                    newer = (await bridge("phone_step", {}, 3, Event()))["structuredContent"]
                    assert newer["session"] != page["session"]
                    assert len(provider.opened) == 2 and not provider.opened[1].actions
                finally:
                    await bridge.close()

    asyncio.run(run())


def test_delete_during_idle_session_reaping_keeps_maintenance_alive():
    import threading

    async def run():
        async with api() as (http, address, _, _, server, _):
            first = await connect(http, address)
            second = await connect(http, address)
            last = await connect(http, address)
            a, b, c = [server.sessions[h["Mcp-Session-Id"]] for h in (first, second, last)]
            started, proceed = threading.Event(), threading.Event()
            original = a.close

            def paused():
                started.set()
                assert proceed.wait(3)
                original()

            a.close = paused
            for session in (a, b, c):
                session.used -= 1200
            try:
                assert await asyncio.to_thread(started.wait, 2)
                async with http.delete(address.url + "/mcp", headers=second) as response:
                    assert response.status == 204
            finally:
                proceed.set()
            async with asyncio.timeout(2):
                while not c.closed and not server._task.done():
                    await asyncio.sleep(0.01)
            assert a.closed and b.closed and c.closed and not server.sessions
            assert not server._task.done()

    asyncio.run(run())


def test_desktop_disconnect_during_open_releases_late_pane():
    import threading

    async def run():
        async with api() as (http, address, token, provider, server, _):
            opened, unblock, complete = threading.Event(), threading.Event(), threading.Event()
            acquire = provider.open
            command = server.desktop.command
            cancellation = []

            def delayed(*args):
                result = acquire(*args)
                opened.set()
                assert unblock.wait(4)
                return result

            def observe(data, **kwargs):
                if data["op"] == "open":
                    cancellation.append(kwargs["cancel"])
                    try:
                        return command(data, **kwargs)
                    finally:
                        complete.set()
                return command(data, **kwargs)

            provider.open = delayed
            server.desktop.command = observe
            task = asyncio.create_task(admin(http, address, token, op="open"))
            try:
                assert await asyncio.to_thread(opened.wait, 2)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
                assert await asyncio.to_thread(cancellation[0].wait, 2)
            finally:
                unblock.set()
            assert await asyncio.to_thread(complete.wait, 2)
            assert not provider.opened[0].alive()
            status = await admin(http, address, token, op="status")
            assert status["surfaces"] == status["panes"] == []

    asyncio.run(run())


@pytest.mark.parametrize("kind", ["large", "media", "json", "timeout"])
def test_desktop_request_errors_preserve_http_status(kind):
    async def run():
        async with api() as (http, address, token, _, server, _):
            data = b'{"op":"status"}'
            headers = {**auth(token), "Content-Type": "application/json"}
            if kind == "large":
                data = b"x" * 131073
            elif kind == "media":
                headers["Content-Type"] = "text/plain"
            elif kind == "json":
                data = b"[]"
            elif kind == "timeout":

                async def timeout(_):
                    raise TimeoutError

                server._body = timeout
            async with http.post(
                address.url + "/v1/desktop", headers=headers, data=data
            ) as response:
                assert (
                    response.status
                    == {"large": 413, "media": 415, "json": 400, "timeout": 408}[kind]
                )

    asyncio.run(run())
