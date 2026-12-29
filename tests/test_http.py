# SPDX-License-Identifier: Apache-2.0
"""Private MCP tunnel origins use the same gateway, never the Studio router."""

import asyncio
import os
import secrets
import socket
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from aiohttp import web
from test_mcp import admin, api, auth, connect, packet, rpc, tool

from naiwa.cli import _parser, _serve
from naiwa.contract import CATALOG, Fault
from naiwa.demo import DemoProvider
from naiwa.gateway import Gateway
from naiwa.http import RemoteOrigin, Server
from naiwa.mcp import Session, init_params
from naiwa.platforms import Address, announce
from naiwa.pool import Pool
from naiwa.stdio import Bridge

pytestmark = pytest.mark.integration


def origin():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return RemoteOrigin(sock.getsockname()[1], secrets.token_urlsafe(36), "phone.example.org")


def test_f8_has_capacity_when_all_ordinary_http_workers_are_busy(monkeypatch):
    async def run():
        async with api() as (http, address, operator, _, server, _):
            loop = asyncio.get_running_loop()
            loop.set_default_executor(ThreadPoolExecutor(max_workers=2))
            await admin(http, address, operator, op="open")
            command = server.desktop.command
            saturated, release = asyncio.Event(), threading.Event()
            barrier = threading.Barrier(2, action=lambda: loop.call_soon_threadsafe(saturated.set))

            def delayed(data, **kwargs):
                if data["op"] == "status":
                    barrier.wait(timeout=3)
                    assert release.wait(4)
                return command(data, **kwargs)

            monkeypatch.setattr(server.desktop, "command", delayed)
            reads = asyncio.gather(*(admin(http, address, operator, op="status") for _ in range(2)))
            try:
                await asyncio.wait_for(saturated.wait(), 2)
                for seq in (1, 2):
                    take = admin(http, address, operator, op="takeover", device="demo-1")
                    held = await asyncio.wait_for(take, 1)
                    assert held["human"] and held["takeover_seq"] == seq
                    assert not reads.done()
            finally:
                release.set()
                await reads

    asyncio.run(run())


def test_origin_is_off_by_default():
    async def run():
        async with api() as (http, local, operator, _, server, _):
            assert server._remote_runner is None
            async with http.get(local.url + "/status", headers=auth(local.token)) as r:
                assert r.status == 404
            status = await admin(http, local, operator, op="status")
            assert status["remote"] == {"enabled": False, "port": None, "verified": False}
            assert not status["disabled_tools"]

    asyncio.run(run())


def test_private_origin_enforces_authority_domain_session_and_route_isolation():
    remote = origin()
    cloud = Address(remote.port, remote.token)
    assert remote.token not in repr(remote)

    async def run():
        async with api(remote=remote) as (http, local, operator, provider, _, _):
            status = await admin(http, local, operator, op="status")
            assert status["remote"] == {"enabled": True, "port": remote.port, "verified": True}
            assert remote.token not in str(status) and remote.host not in str(status)
            for headers, expected in (
                ({}, 401),
                (auth(operator), 401),
                (auth(local.token), 401),
                ({**auth(cloud.token), "Host": "wrong.example.org"}, 403),
                ({**auth(cloud.token), "Origin": "https://phone.example.org"}, 403),
                ({**auth(cloud.token), "Host": remote.host}, 200),
                ({**auth(cloud.token), "Host": remote.host + ":443"}, 200),
            ):
                async with http.get(cloud.url + "/status", headers=headers) as r:
                    assert r.status == expected
                    if expected == 200:
                        assert set(await r.json()) == {"service", "transport"}
                        assert r.headers["Cache-Control"] == "no-store"
            for path in ("/v1/desktop", "/v1/video", "/v1/publish"):
                async with http.post(cloud.url + path, headers=auth(operator), json={}) as r:
                    assert r.status == 404
            for address, wrong in ((cloud, local), (local, cloud)):
                async with http.post(address.url + "/mcp", headers=auth(wrong.token)) as r:
                    assert r.status == 401
            local_headers = await connect(http, local)
            cloud_headers = await connect(http, cloud)
            for address, other in ((cloud, local_headers), (local, cloud_headers)):
                headers = {**other, **auth(address.token)}
                async with http.delete(address.url + "/mcp", headers=headers) as r:
                    assert r.status == 404
            for address, headers in ((local, local_headers), (cloud, cloud_headers)):
                result = await rpc(http, address, headers, tool(2, "phone_step"))
                assert result["result"]["structuredContent"]["controls"]
            assert len(provider.opened) == 1
            await admin(http, local, operator, op="takeover", device="demo-1")
            blocked = await rpc(http, cloud, cloud_headers, tool(3, "phone_see"))
            assert blocked["result"]["isError"] and "image/jpeg" not in str(blocked)

    asyncio.run(run())


@pytest.mark.parametrize("status", [200, 302, 401, 403, 500])
def test_startup_probe_fails_closed_on_missing_real_challenge(status, monkeypatch):
    remote = origin()
    server = Server(Gateway(Pool([DemoProvider()])), remote=remote)

    async def broken(_):
        return web.Response(status=status)

    monkeypatch.setattr(server, "_remote_status", broken)

    async def run():
        with pytest.raises(Fault, match="remote_auth_self_check_failed"):
            await server.start()
        assert not server._verified and not server._remote_runner and not server._runner
        assert not server.sessions and not server._remote_sessions

    asyncio.run(run())


def test_remote_configuration_rejects_bad_secrets_ports_and_hosts_before_discovery(monkeypatch):
    remote = origin()
    for host in ("*", "https://phone.example.org", "phone.example.org:443", "127.0.0.1"):
        with pytest.raises(Fault, match="invalid_remote_host"):
            RemoteOrigin(remote.port, remote.token, host)
    for port in (0, 1023, 65536):
        with pytest.raises(Fault, match="invalid_remote_port"):
            RemoteOrigin(port, remote.token)
    for kind in ("agent_token", "desktop_token"):
        with pytest.raises(Fault, match="remote_token_must_differ"):
            Server(Gateway(Pool([DemoProvider()])), **{kind: remote.token}, remote=remote)
    opts = _parser("naiwa_phone").parse_args(["serve", "--remote-port", str(remote.port)])
    monkeypatch.setenv("NAIWA_REMOTE_TOKEN", "short")
    with pytest.raises(Fault, match="invalid_remote_token"):
        asyncio.run(_serve(opts))
    assert "NAIWA_REMOTE_TOKEN" not in os.environ


async def proxy_for(directory):
    bridge = Bridge(directory)
    session = Session(None, proxy=bridge)
    await session.handle(packet(1, "initialize", **init_params()))
    await session.handle(packet(None, "notifications/initialized"))
    return session, bridge


def test_tool_filter_is_shared_with_stdio_and_rejects_step_aliases(tmp_path):
    remote = origin()
    cloud = Address(remote.port, remote.token)
    disabled = {"phone_text", "phone_launch"}

    def check_list(reply):
        tools = {entry["name"]: entry for entry in reply["result"]["tools"]}
        assert set(tools) == CATALOG.keys() - disabled
        actions = tools["phone_step"]["inputSchema"]["properties"]["action"]
        assert actions["enum"] == ["read", "click", "key"]

    async def run():
        async with api(remote=remote, disabled_tools=disabled) as data:
            http, local, operator, provider, _, _ = data
            assert (await admin(http, local, operator, op="status"))["disabled_tools"] == sorted(
                disabled
            )
            for address in (local, cloud):
                headers = await connect(http, address)
                check_list(await rpc(http, address, headers, packet(2, "tools/list")))
                denied = await rpc(
                    http, address, headers, tool(3, "phone_text", session="x", text="a")
                )
                assert denied["result"]["content"][0]["text"] == "tool_disabled"
            directory = tmp_path / "rendezvous"
            with announce(directory, local):
                session, bridge = await proxy_for(directory)
                try:
                    check_list(await session.handle(packet(2, "tools/list")))
                    denied = await session.handle(
                        tool(3, "phone_step", session="x", target="a", action="text")
                    )
                    assert denied["result"]["content"][0]["text"] == "tool_disabled"
                finally:
                    session.close()
                    await bridge.close()
            assert not provider.opened
            assert "text" in CATALOG["phone_step"]["inputSchema"]["properties"]["action"]["enum"]

    asyncio.run(run())


def test_cloud_image_revoked_during_http_serialization(monkeypatch):
    from naiwa import http as transport

    remote = origin()
    cloud = Address(remote.port, remote.token)

    async def run():
        async with api(remote=remote) as (http, _, _, _, server, _):
            headers = await connect(http, cloud)
            encode = transport.encode

            def revoke_after_encoding(data):
                raw = encode(data)
                if b"image/jpeg" in raw:
                    server.desktop.command({"op": "takeover", "device": "demo-1"})
                return raw

            monkeypatch.setattr(transport, "encode", revoke_after_encoding)
            reply = await rpc(http, cloud, headers, tool(2, "phone_see"))
            assert reply["result"]["content"] == [{"type": "text", "text": "authority_revoked"}]

    asyncio.run(run())


def test_stdio_drops_image_revoked_after_http_reply(tmp_path, monkeypatch):
    async def run():
        async with api() as (http, local, operator, _, _, _):
            directory = tmp_path / "rendezvous"
            with announce(directory, local):
                session, bridge = await proxy_for(directory)
                check = bridge._publish_image

                async def revoke(conn, reply):
                    assert reply["content"][1]["mimeType"] == "image/jpeg"
                    await admin(http, local, operator, op="takeover", device="demo-1")
                    await check(conn, reply)

                monkeypatch.setattr(bridge, "_publish_image", revoke)
                try:
                    reply = await session.handle(tool(2, "phone_see"))
                    assert reply["result"]["content"] == [
                        {"type": "text", "text": "authority_revoked"}
                    ]
                finally:
                    session.close()
                    await bridge.close()

    asyncio.run(run())
