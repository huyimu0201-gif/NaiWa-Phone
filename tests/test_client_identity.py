# SPDX-License-Identifier: Apache-2.0
"""Display hints survive MCP transport and lease transitions without granting rights."""

import asyncio

import pytest
from test_mcp import admin, api, packet, tool

from naiwa.contract import Fault
from naiwa.demo import DemoProvider
from naiwa.gateway import Gateway, client_kind
from naiwa.mcp import Session, init_params
from naiwa.platforms import announce
from naiwa.pool import Pool
from naiwa.stdio import Bridge


@pytest.mark.parametrize(
    "kind, names",
    [
        ("agy", ["AGY", "antigravity-agent", "Google Antigravity", "google-antigravity-ide"]),
        ("codex", ["Codex CLI RS", "codex_mcp_client", "@openai/codex", "codex-vscode/1.2"]),
        ("claude", ["Claude Desktop", "ClaudeAI", "ClaudeCode", "@anthropic-ai/claude-code"]),
        ("dsh", ["DSH", "deepseek", "DeepSeek Shell", "@deepseek-ai/dsh-mcp-client"]),
        ("cursor", ["Cursor IDE", "cursor-vscode", "cursor-agent", " CursorAgent/2.0 "]),
        ("muse", ["Muse Code CLI", "musecode", "MuseLink", "muse_code_desktop"]),
        (
            "agent",
            ["not-codex", "agyish", "my-antigravity", "codex\n", "agy-" + "x" * 61, None, {}],
        ),
    ],
)
def test_whole_product_prefixes_and_idempotent_forwarding(kind, names):
    assert client_kind(kind) == kind
    for name in names:
        assert client_kind(name) == kind


@pytest.mark.integration
def test_parallel_bridges_preserve_each_role_and_lease_through_takeover(tmp_path):
    async def run():
        async with api() as (http, address, token, provider, _, _):
            with announce(tmp_path, address):
                sessions = []
                expected = {}
                try:
                    for name, kind in [
                        ("google-antigravity-private", "agy"),
                        ("antigravity-private", "agy"),
                        ("openai-codex-private", "codex"),
                        ("Claude Desktop private", "claude"),
                        ("@deepseek-ai/dsh-mcp-client-private", "dsh"),
                        ("cursor-agent-private", "cursor"),
                        ("MuseCode-private", "muse"),
                        ("private", "agent"),
                    ]:
                        proxy = Bridge(tmp_path)
                        session = Session(None, proxy=proxy)
                        sessions.append(session)
                        init = init_params()
                        init["clientInfo"].update(name=name, version="private")
                        await session.handle(packet(1, "initialize", **init))
                        await session.handle(packet(None, "notifications/initialized"))
                        assert proxy._kind == kind
                        reply = await session.handle(tool(2, "phone_connect"))
                        lease = reply["result"]["structuredContent"]
                        expected[lease["task"]] = kind
                    assert len(expected) == len(sessions) and len(provider.opened) == 1
                    status = await admin(http, address, token, op="status")
                    for group in ("agents", "tasks"):
                        assert {a["task"]: a["client"] for a in status[group]} == expected
                    assert "private" not in str(status)
                    await admin(http, address, token, op="takeover", device="demo-1")
                    paused = await admin(http, address, token, op="status")
                    assert all(a["phase"] == "handoff" for a in paused["agents"])
                    await admin(http, address, token, op="resume", **paused["handoff_controls"][0])
                    await sessions[0].handle(tool(3, "phone_close"))
                    rows = (await admin(http, address, token, op="status"))["agents"]
                    assert rows[0]["phase"] == "done" and rows[1]["phase"] == "working"
                    assert {a["task"]: a["client"] for a in rows} == expected
                    assert not provider.opened[0].actions
                finally:
                    for session in sessions:
                        session.close()
                        await session.proxy.close()

    asyncio.run(run())


@pytest.mark.parametrize("explicit", [True, False])
@pytest.mark.parametrize("uncertain", [True, False])
def test_failed_lease_does_not_turn_successful_on_close(explicit, uncertain):
    provider = DemoProvider()
    gateway = Gateway(Pool([provider]))
    client = gateway.client()
    try:
        client.identify("google-antigravity")
        page = client.call("phone_step")
        if uncertain:

            def interrupted(op, args):
                provider.opened[0].actions.append(op)
                raise ConnectionError

            provider.opened[0].dispatch = interrupted
            with pytest.raises(Fault, match="dispatch_outcome_unknown"):
                client.call(
                    "phone_click", {"session": page["session"], "ref": page["controls"][1]["ref"]}
                )
            assert provider.opened[0].actions == ["tap"]
        else:
            with pytest.raises(Fault, match="stale_session"):
                client.call("phone_key", {"session": "old", "name": "home"})
        assert gateway.agents([], [])[0]["phase"] == "error"
        if explicit:
            client.call("phone_close")
        else:
            client.disconnect()
        assert not gateway.agents([], [])
        (task,) = gateway.audit_index()
        assert task["client"] == "agy" and task["phase"] == "error"
    finally:
        client.disconnect()
        gateway.pool.close()


@pytest.mark.parametrize("explicit", [True, False])
def test_takeover_blocks_four_old_sessions_without_turning_the_audit_red(explicit):
    from naiwa.desktop import Desktop

    provider = DemoProvider()
    gateway = Gateway(Pool([provider]))
    desk = Desktop(gateway)
    clients = []
    try:
        for name in ("google-antigravity", "codex-mcp-client", "claude-code", "Cursor IDE"):
            client = gateway.client()
            client.identify(name)
            page = client.call("phone_connect")
            clients.append((client, page["session"], client.audit))
        desk.command({"op": "takeover", "device": "demo-1"})
        for client, session, journal in clients:
            with pytest.raises(Fault, match="^human_control$"):
                client.call("phone_step", {"session": session})
            assert not client.can_publish(session)
            assert journal.rows[-1]["outcome"] == "blocked"
            if explicit:
                client.call("phone_close")
            else:
                client.disconnect()
            assert [r["outcome"] for r in journal.rows] == (
                ["connected", "handoff", "blocked"] + (["closed"] if explicit else [])
            )
            assert "已拦截" in journal.report()
        state = desk.status()
        assert not state["agents"]
        assert {t["client"]: t["phase"] for t in state["tasks"]} == dict.fromkeys(
            ("agy", "codex", "claude", "cursor"), "handoff"
        )
        assert not provider.opened[0].actions
    finally:
        for client, _, _ in clients:
            client.disconnect()
        desk.close()
        gateway.pool.close()


def test_takeover_does_not_relabel_unrelated_block_or_survive_resume():
    from naiwa.desktop import Desktop

    gateway = Gateway(Pool([DemoProvider()]))
    desk = Desktop(gateway)
    client = gateway.client()
    other = gateway.client()
    try:
        page = client.call("phone_connect")
        stale = other.call("phone_connect")
        desk.command({"op": "takeover", "device": "demo-1"})
        with pytest.raises(Fault, match="human_control"):
            client.call("phone_key", {"name": "home", "session": page["session"]})
        with pytest.raises(Fault, match="stale_session"):
            other.call("phone_key", {"name": "home", "session": "wrong"})
        other.call("phone_close")
        desk.command({"op": "resume", **desk.status()["handoff_controls"][0]})
        new_page = client.call("phone_step")
        assert new_page["session"] != page["session"]
        client.call("phone_close")
        assert {t["task"]: t["phase"] for t in desk.status()["tasks"]} == {
            page["task"]: "done",
            stale["task"]: "error",
        }
    finally:
        client.disconnect()
        other.disconnect()
        desk.close()
        gateway.pool.close()
