# SPDX-License-Identifier: Apache-2.0
"""Exercise the real native-parent lifecycle against an isolated demo daemon."""

import asyncio
import os
import secrets
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import aiohttp
import pytest
from test_mcp import admin, auth, packet, tool

from naiwa.cli import _parser, _providers
from naiwa.contract import Fault
from naiwa.demo import CALCULATOR, NOTES, READER
from naiwa.mcp import Session, init_params
from naiwa.platforms import locate
from naiwa.stdio import Bridge

ROOT = Path(__file__).resolve().parents[1]
DISPLAY = {"device": "demo-1", "virtual": True}


def test_demo_motion_requires_demo_even_when_companion_is_configured():
    args = _parser("naiwa_phone").parse_args(["serve", "--demo-motion", "--companion", "unused"])
    with pytest.raises(Fault, match="demo_motion_requires_demo"):
        _providers(args)


@asynccontextmanager
async def native_parent(runtime):
    agent, desktop = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    env = {**os.environ, "NAIWA_MCP_TOKEN": agent, "NAIWA_DESKTOP_TOKEN": desktop}
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-B",
        "-X",
        "utf8",
        str(ROOT / "run.py"),
        "serve",
        "--demo",
        "--demo-count",
        "2",
        "--demo-motion",
        "--no-console",
        "--parent-stdin",
        "--runtime-dir",
        str(runtime),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        startup = (await asyncio.wait_for(proc.stderr.readline(), timeout=12)).decode()
        assert "offline demo" in startup and agent not in startup and desktop not in startup
        address = locate(runtime)
        assert address.url + "/mcp" in startup and address.token == agent
        assert desktop.encode() not in (runtime / "agent.ipc").read_bytes()
        async with aiohttp.ClientSession(
            trust_env=False, timeout=aiohttp.ClientTimeout(total=8)
        ) as http:
            yield http, address, desktop, proc
    finally:
        proc.stdin.close()
        try:
            code = await asyncio.wait_for(proc.wait(), timeout=8)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise
        assert code == 0
        assert not (runtime / "agent.ipc").exists()
        assert not await proc.stdout.read()
        assert not await proc.stderr.read()


@pytest.mark.integration
def test_demo_http_role_isolation_and_parent_eof(tmp_path):
    runtime = tmp_path / "runtime"

    async def run():
        async with native_parent(runtime) as (http, address, secret, proc):
            local = address.url + "/v1/desktop"
            for headers, status in [
                ({}, 401),
                (auth(address.token), 401),
                ({**auth(secret), "Origin": "https://tauri.localhost"}, 403),
            ]:
                async with http.post(local, headers=headers, json={"op": "pair_qr"}) as r:
                    assert r.status == status
            for body in [
                {"op": "execute"},
                {"op": "config_preview", "client": "codex", "path": "x"},
                {"op": "decide", "device": "demo-1", "id": "x", "allow": 1},
                {"op": "checkup", "device": "demo-1", "virtual": "false"},
            ]:
                async with http.post(local, headers=auth(secret), json=body) as r:
                    assert r.status == 400 and r.headers["Cache-Control"] == "no-store"
                    assert await r.json() == {"error": "invalid_local_request"}
            qr = await admin(http, address, secret, op="pair_qr")
            assert qr["demo"] and len(qr["matrix"]) == 29
            result = await admin(http, address, secret, op="pair_cancel", id=qr["id"])
            assert result["phase"] == "cancelled" and "matrix" not in result
            config = await admin(
                http,
                address,
                secret,
                op="config_preview",
                client="codex",
                original="# private marker\r\n",
                source=True,
            )
            assert (
                "private marker" in config["merged"] and "private marker" not in config["preview"]
            )
            assert "<checkout>/run.py" in config["preview"]
            assert "<checkout>/run.py" in config["diff"] and "private marker" not in config["diff"]
            devices = await admin(http, address, secret, op="devices")
            assert [row["brand"] for row in devices["devices"]] == ["pixel", "xiaomi"]
            report = await admin(http, address, secret, op="checkup", **DISPLAY)
            assert len(report["checks"]) == 6
            assert {row["status"] for row in report["checks"]} == {
                "observed",
                "available",
                "unknown",
            }
            pane = await admin(http, address, secret, op="open", options=DISPLAY)
            grant = await admin(http, address, secret, op="video_ticket", **DISPLAY)
            async with http.ws_connect(
                address.url + grant["path"], origin="https://tauri.localhost"
            ) as ws:
                await ws.send_json({"ticket": grant["ticket"]})
                hello = await ws.receive_json(timeout=3)
                assert hello["protocol"] == "NWV1" and "ticket" not in hello
                assert (await ws.receive_bytes(timeout=3)).startswith(b"NWV1")
                status = await admin(http, address, secret, op="status")
                assert status["panes"] == [pane] and status["surfaces"][0]["video"]["frame"] >= 1
                # Parent input is a lifetime only. Its contents cannot grant a decision.
                proc.stdin.write(b'{"op":"takeover","device":"demo-1"}\n')
                await proc.stdin.drain()
                assert not (await admin(http, address, secret, op="status"))["handoffs"]
                proc.stdin.close()
                while not ws.closed:
                    await ws.receive(timeout=4)
                assert ws.close_code == aiohttp.WSCloseCode.GOING_AWAY

    asyncio.run(run())


@pytest.mark.integration
def test_demo_parent_independent_app_current_decision_and_profile_restart(tmp_path):
    runtime = tmp_path / "runtime"
    main = {"device": "demo-1", "virtual": False}

    def binding(screen):
        return dict(
            device=screen["device"],
            virtual=screen["virtual"],
            epoch=screen["epoch"],
            stream=screen["video"]["stream"],
            generation=screen["video"]["generation"],
        )

    async def run():
        async with native_parent(runtime) as (http, address, secret, proc):

            async def local(op, **data):
                return await admin(http, address, secret, op=op, **data)

            original = await local("open", options=main)
            state = await local("status")
            (first,) = state["surfaces"]
            assert state["approval_mode"] == "payments-only" and not first["busy"]
            assert first["demo_view"]["package"] == NOTES
            assert (
                await local(
                    "input", action="launch", arguments={"package": READER}, **binding(first)
                )
            )["dispatched"]
            (reader,) = (await local("status"))["surfaces"]
            assert reader["demo_view"]["package"] == READER
            assert binding(reader)["generation"] > binding(first)["generation"]
            side = await local("open_app", package=CALCULATOR, **binding(reader))
            saved, calc = (await local("status"))["surfaces"]
            assert binding(saved) == binding(reader)
            assert calc["virtual"] and calc["demo_view"]["package"] == CALCULATOR
            assert (await local("input", action="text", arguments={"text": "7"}, **binding(calc)))[
                "dispatched"
            ]
            assert (await local("status"))["surfaces"][1]["demo_view"]["readout"] == "7"
            assert (await local("close", pane=side["pane"]))["closed"]
            assert (await local("status"))["panes"] == [original]
            await local("rehearse", scenario="review", **main)
            async with asyncio.timeout(3):
                while not (pending := (await local("status"))["pending"]):
                    await asyncio.sleep(0.01)
            assert await asyncio.wait_for(proc.stdout.readexactly(1), timeout=2) == b"R"
            (review,) = pending
            assert review["current"] and not review["virtual"] and review["package"] == READER
            assert (await local("decide", device=review["device"], id=review["id"], allow=False))[
                "accepted"
            ]
            state = await local("status")
            assert not state["pending"]
            for collection in ("tasks", "agents"):
                (task,) = [r for r in state[collection] if r["task"] == review["task"]]
                assert task["phase"] == "denied" and task["device"] == "demo-1"
                if collection == "tasks":
                    assert task["brand"] == "pixel"
            report = (await local("report", task=review["task"]))["html"]
            assert "已拒绝" in report and READER not in report and review["id"] not in report
            assert "Pixel · demo-1" in report
            await local("rehearse", scenario="stop")
            assert (await local("approval_mode", mode="strict"))["approval_mode"] == "strict"
        assert (runtime / "approval-mode.txt").read_bytes() == b"strict"
        async with native_parent(runtime) as (http, address, secret, _):
            restarted = await admin(http, address, secret, op="status")
            assert restarted["approval_mode"] == "strict" and not restarted["panes"]

    asyncio.run(run())


@pytest.mark.integration
def test_stdio_role_projection_survives_real_bridge_and_cannot_call_desktop(tmp_path):
    runtime = tmp_path / "runtime"

    async def run():
        async with native_parent(runtime) as (http, address, secret, _):
            for name, hint in [("Claude Code", "claude"), ("private marker", "agent")]:
                proxy = Bridge(runtime)
                session = Session(None, proxy=proxy)
                try:
                    init = init_params()
                    init["clientInfo"].update(name=name, version="private build")
                    await session.handle(packet(1, "initialize", **init))
                    await session.handle(packet(None, "notifications/initialized"))
                    assert proxy._kind == hint
                    response = await session.handle(tool(2, "phone_connect", **DISPLAY))
                    lease = response["result"]["structuredContent"]
                    status = await admin(http, address, secret, op="status")
                    lane = status["agents"][-1]
                    assert lane["client"] == hint and lane["device"] == "demo-1" and lane["virtual"]
                    assert all(v not in str(status) for v in [lease["session"], "private", name])
                    for i, op in enumerate(
                        ("decide", "resume", "copy", "pair_code", "config_preview"), 3
                    ):
                        denied = await session.handle(tool(i, "phone_" + op))
                        assert denied["error"]["code"] == -32602
                    result = await session.handle(
                        tool(10, "phone_handoff", session=lease["session"])
                    )
                    assert result["result"]["structuredContent"]["human"]
                    held = await admin(http, address, secret, op="status")
                    assert held["agents"][-1]["phase"] == "handoff"
                    await admin(http, address, secret, op="resume", **held["handoff_controls"][0])
                finally:
                    session.close()
                    await proxy.close()
                assert (await admin(http, address, secret, op="status"))["agents"][-1][
                    "phase"
                ] == "done"

    asyncio.run(run())
