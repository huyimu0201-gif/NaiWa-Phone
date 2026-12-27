# SPDX-License-Identifier: Apache-2.0
"""The same launch, stdio rendezvous and CLI report paths used from the README."""

import asyncio
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from naiwa import __version__
from naiwa.cli import _grounding, _parser, _serve
from naiwa.console import Console
from naiwa.contract import Fault
from naiwa.platforms import locate
from naiwa.stdio import Bridge

ROOT = Path(__file__).resolve().parents[1]


def test_skill_is_portable_and_print_only(tmp_path):
    source = (ROOT / "skills/naiwa-phone/SKILL.md").read_bytes()
    result = subprocess.run(
        [sys.executable, "-I", "-B", str(ROOT / "run.py"), "skill"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        timeout=10,
    )
    assert result.stdout == source and not result.stderr and not list(tmp_path.iterdir())
    assert source.startswith(b"---") and b"phone_handoff" in source


def test_daemon_and_command_line_report_start_to_finish(tmp_path, capsys, monkeypatch):
    runtime = tmp_path / "control"
    token = secrets.token_urlsafe(36)
    remote_token = secrets.token_urlsafe(36)
    monkeypatch.setenv("NAIWA_MCP_TOKEN", token)
    monkeypatch.setenv("NAIWA_REMOTE_TOKEN", remote_token)
    opts = _parser("naiwa_phone").parse_args(
        [
            "serve",
            "--demo",
            "--no-console",
            "--runtime-dir",
            str(runtime),
            "--approval-mode",
            "strict",
        ]
    )

    async def run():
        endpoint = asyncio.create_task(_serve(opts))
        remote = Bridge(runtime)
        event = threading.Event()
        try:
            async with asyncio.timeout(4):
                while not (runtime / "agent.ipc").exists():
                    if endpoint.done():
                        await endpoint
                        pytest.fail("Premature server exit")
                    await asyncio.sleep(0.01)
            assert locate(runtime).token == token and "NAIWA_MCP_TOKEN" not in os.environ
            assert "NAIWA_REMOTE_TOKEN" not in os.environ
            conn = (await remote("phone_connect", {}, 1, event))["structuredContent"]
            page = (await remote("phone_step", {}, 2, event))["structuredContent"]
            review = await remote(
                "phone_step",
                {
                    "action": "click",
                    "session": conn["session"],
                    "target": next(
                        c["ref"] for c in page["controls"] if c["label"] == "Allow camera"
                    ),
                },
                3,
                event,
            )
            assert review["isError"] and review["content"][0]["text"] == "approval_unavailable"
            assert (await remote("phone_close", {}, 4, event))["content"][0]["text"] == "Closed"
            return conn["task"]
        finally:
            await remote.close()
            endpoint.cancel()
            with pytest.raises(asyncio.CancelledError):
                await endpoint

    task = asyncio.run(run())
    assert not (runtime / "agent.ipc").exists()
    log = capsys.readouterr()
    assert not log.out and token not in log.err and "No local approver" in log.err
    assert remote_token not in log.err and "MCP origin verified" not in log.err
    journal = runtime / "tasks" / (task + ".jsonl")
    rows = [json.loads(line) for line in journal.read_text().splitlines()]
    assert [r["outcome"] for r in rows] == ["connected", "observed", "blocked", "closed"]
    assert rows[-2]["risk"] == "permission" and rows[-2]["decision"] == "revoked"
    destination = tmp_path / "audit.html"
    render = [
        sys.executable,
        "-I",
        "-B",
        str(ROOT / "run.py"),
        "report",
        str(journal),
        "--output",
        str(destination),
    ]
    subprocess.run(render, capture_output=True, check=True, timeout=10, cwd=tmp_path)
    html = destination.read_text(encoding="utf8")
    assert "已拦截" in html and "已撤销" in html and task in html and token not in html
    assert subprocess.run(render, capture_output=True, timeout=10, cwd=tmp_path).returncode != 0
    assert destination.read_text(encoding="utf8") == html


def test_console_shows_local_unicode_but_escapes_untrusted_controls(monkeypatch):
    console = Console()
    lines, decisions = [], []
    monkeypatch.setattr(console, "_print", lines.append)
    event = {
        "device": "demo-1",
        "target": "发送 发送\x1b[31m\u202e\u2066",
        "reason": "send",
        "id": "opaque-local-token",
        "binding": "private-binding",
        "expires_in": 30,
    }
    console.notify(event)
    assert "发送 发送" in lines[0] and "\x1b" not in lines[0] and "\u202e" not in lines[0]
    assert event["id"] not in lines[0] and event["binding"] not in lines[0]
    code = re.search("approve ([a-f0-9]+)", lines[0])[1]
    inputs = iter(["deny " + code, "approve " + code, "quit"])
    monkeypatch.setattr("builtins.input", lambda: next(inputs))
    stopped = threading.Event()
    console.read(SimpleNamespace(command=decisions.append), stopped.set)
    assert stopped.is_set() and decisions == [
        {"op": "decide", "allow": False, "id": event["id"], "device": "demo-1"}
    ]


def test_grounding_registration_is_explicit_and_unique(monkeypatch):
    import importlib.metadata

    loaded = []

    def plugins(**kwargs):
        assert kwargs == {"name": "sample", "group": "naiwa.grounding"}
        loaded.append(kwargs)
        return [SimpleNamespace(load=lambda: lambda: lambda _: [])]

    monkeypatch.setattr(importlib.metadata, "entry_points", plugins)
    assert _grounding(None) is None and not loaded
    assert _grounding("sample")(b"") == [] and len(loaded) == 1
    monkeypatch.setattr(importlib.metadata, "entry_points", lambda **_: [1, 2])
    with pytest.raises(Fault, match="grounding_plugin_unavailable"):
        _grounding("sample")


@pytest.mark.skipif(os.name != "nt", reason="Windows source launcher")
def test_powershell_launcher_respects_explicit_runtime_and_workspace(tmp_path):
    ps = shutil.which("pwsh") or shutil.which("powershell")
    base = [ps, "-NoProfile", "-NonInteractive", "-File", str(ROOT / "naiwa.ps1")]
    env = {**os.environ, "NAIWA_PYTHON": sys.executable}
    version = subprocess.run(
        [*base, "--version"], env=env, capture_output=True, check=True, cwd=tmp_path, timeout=15
    )
    assert version.stdout.decode().strip() == __version__
    launched = subprocess.run(
        [*base, "config", "cursor", "--source"],
        env=env,
        capture_output=True,
        check=True,
        cwd=tmp_path,
        timeout=15,
    )
    result = json.loads(launched.stdout)["mcpServers"]["naiwa_phone"]
    assert Path(result["command"]).samefile(sys.executable)
    assert Path(result["args"][4]).samefile(ROOT / "run.py")
    assert not list(tmp_path.iterdir())
