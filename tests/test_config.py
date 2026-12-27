# SPDX-License-Identifier: Apache-2.0
import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from naiwa.config import _JSONC, CLIENTS, Conflict, inject
from naiwa.studio import config_preview

ROOT = Path(__file__).resolve().parents[1]
BOM = b"\xef\xbb\xbf"
NL = b"\r\n"


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize("name", ("naiwa_phone", "nova_phone"))
def test_registration_is_idempotent_and_secret_free(client, name):
    result = inject(b"", client, name=name)
    assert inject(result, client, name=name) == result
    assert b"NAIWA_MCP_TOKEN" not in result
    assert b"NAIWA_DESKTOP_TOKEN" not in result
    if client == "dsh":
        assert b"@deepseek-ai/dsh-mcp-client" in result
        assert b"serverName: " + name.encode() in result
        return
    if client == "codex":
        spec = tomllib.loads(result.decode())["mcp_servers"][name]
        assert "LOCALAPPDATA" in spec["env_vars"]
    elif client == "muse-code":
        spec = json.loads(result)["mcp_servers"][name]
        assert spec["transport"] == "stdio" and spec["mode"] == "optional"
        variable = "LOCALAPPDATA" if sys.platform == "win32" else "XDG_RUNTIME_DIR"
        assert set(spec["env"]) == {variable}
    else:
        spec = json.loads(result)["mcpServers"][name]
    assert spec["command"] == "naiwa-phone" and spec["args"] == ["stdio", "--name", name]


def test_muse_preserves_aliases_and_environment_without_exposing_it():
    original = (
        '{"mcpServers":{"naiwa_phone":{"type":"stdio","required":true,'
        '"env":{"OTHER":"private example"}}}}'
    )
    result = config_preview({"client": "muse-code", "original": original})
    entry = json.loads(result["merged"])["mcpServers"]["naiwa_phone"]
    assert entry["type"] == "stdio" and entry["required"]
    assert "transport" not in entry and "mode" not in entry
    assert entry["env"]["OTHER"] == "private example" and len(entry["env"]) == 2
    assert "private" not in result["diff"] and "private" not in result["preview"]
    assert "env." in result["diff"]
    assert not config_preview({"client": "muse-code", "original": result["merged"]})["diff"]
    with pytest.raises(Conflict, match="ambiguous_server_table"):
        inject(b'{"mcp_servers":{},"mcpServers":{}}', "muse-code")


@pytest.mark.parametrize("client", ("cursor", "claude-code", "claude-desktop", "agy", "dsh"))
def test_jsonc_inserts_one_span_preserves_every_existing_byte(client):
    doc = (
        '{\r\n\t// unrelated settings\r\n\t"z": 1.200E+3,\r\n'
        '\t"mcpServers": {\r\n\t\t/* nested comments } */\r\n'
        '\t\t"other": {"command": "https://example.invalid/?k=/*", "args": ["a",],},\r\n'
        '\t},\r\n\t"array": [true, null, {"a":"\\u00f2"},],\r\n}\r\n'
    )
    original = BOM + doc.encode()
    result = inject(original, client, format="jsonc", command="工具目录/naiwa phone")
    assert result.startswith(BOM)
    assert b"\n" not in result.replace(NL, b"")
    boundary = original.index(b"{", original.index(b'"mcpServers"')) + 1
    assert result.startswith(original[:boundary]) and result.endswith(original[boundary:])
    body = _JSONC(result.decode("utf-8-sig")).root().value
    assert body["mcpServers"]["naiwa_phone"]["command"] == "工具目录/naiwa phone"
    assert inject(result, client, format="jsonc", command="工具目录/naiwa phone") == result


@pytest.mark.parametrize(
    "source",
    [
        b'{"mcpServers": {"other": {"args": ["}"]}}}',
        b'{"mcpServers": { /* empty */ }}',
        b'{"mcpServers": { // empty\n}}',
        b'{/* comments */ "untouched": false, }',
        b'{"nested":{"mcpServers":{"naiwa_phone":13}}}',
        b'{"mcpServers": { "naiwa_phone": {"env": {"OTHER":"1"}, "disabled":false} } }',
        b'{"mcpServers": { "naiwa_phone": {"command":"naiwa-phone","args":["stdio","--name","naiwa_phone"]}}}',
    ],
)
def test_jsonc_merge_does_not_change_user_settings(source):
    result = inject(source, "cursor")
    assert inject(result, "cursor") == result
    before = _JSONC(source.decode()).root().value
    after = _JSONC(result.decode()).root().value
    entry = before.setdefault("mcpServers", {}).setdefault("naiwa_phone", {})
    entry.update(command="naiwa-phone", args=["stdio", "--name", "naiwa_phone"])
    assert after == before


@pytest.mark.parametrize(
    "bad",
    [
        b'{"mcpServers":[]}',
        b'{"mcpServers": {"naiwa_phone": null}}',
        b'{"x":1,"x":2}',
        b'{"mcpServers": {}, "mcp\\u0053ervers":{}}',
        b'{"x":NaN}',
        b"{",
        b"[1]",
        b'{"mcpServers":{"naiwa_phone":{"url":"http://localhost"}}}',
        b"{} trailing",
        b"\xff",
        b'{"mcpServers":{"naiwa_phone":{"command":"different"}}}',
        b'{"mcpServers":{"naiwa_phone":{"transport":"http"}}}',
        b"{/* missing terminator",
    ],
)
def test_corrupt_duplicate_or_foreign_entries_are_refused(bad):
    with pytest.raises(Conflict):
        inject(bad, "cursor")


def test_explicit_jsonc_update_only_replaces_owned_values():
    old = (
        b'{"mcpServers":{"naiwa_phone":{"command": "old", /* keep */ "args": [], '
        b'"timeout":20, "env":{"EXTRA":"unchanged"}}}}'
    )
    updated = inject(old, "cursor", replace=True)
    assert updated == old.replace(b'"old"', b'"naiwa-phone"').replace(
        b"[]", b'["stdio", "--name", "naiwa_phone"]'
    )
    with pytest.raises(Conflict):
        inject(old.replace(b"[]", b"[ /* keep */ ]"), "cursor", replace=True)


@pytest.mark.parametrize("client", ["codex", "cursor"])
def test_semantic_diff_does_not_expose_nearby_settings_or_path_values(client):
    source = (
        '\ufeff[mcp_servers.naiwa_phone]\r\ncommand="private-old" # private-comment\r\n'
        'args=["private-args"]\r\nstartup_timeout_sec=139\r\n'
        '[mcp_servers.naiwa_phone.env]\r\nOTHER="private-env"\r\n'
        if client == "codex"
        else '\ufeff{"mcpServers":{"naiwa_phone":{"command":"private-old",/*private-comment*/'
        '"args":["private-args"],"disabled":true,"env":{"OTHER":"private-env"}}}}\r\n'
    )
    options = dict(client=client, original=source, replace=True, source=True)
    response = config_preview(options)
    diff = response["diff"]
    assert "private" not in diff and "139" not in diff
    assert "startup_timeout_sec" not in diff and "disabled" not in diff
    assert "<Python>" in diff and "<checkout>/run.py" in diff
    assert "- args = <已隐藏原值>" in diff and "- command = <已隐藏原值>" in diff
    result = response["merged"]
    assert result.startswith("\ufeff") and "\n" not in result.replace("\r\n", "")
    assert "private-comment" in result and "private-env" in result
    assert ("139" if client == "codex" else '"disabled":true') in result
    assert config_preview({**options, "original": result})["diff"] == ""


def test_empty_existing_registration_shows_only_added_fields():
    response = config_preview(dict(client="cursor", original='{"mcpServers":{"naiwa_phone":{}}}'))
    assert response["diff"].splitlines() == [
        "@@ mcpServers.naiwa_phone @@",
        '+ command = "naiwa-phone"',
        '+ args = ["stdio", "--name", "naiwa_phone"]',
    ]


def test_toml_preserves_bom_crlf_unicode_and_existing_comments():
    raw = (
        BOM
        + (
            '# 原有首行\r\nfeature = "a#b"\r\n\r\n[mcp_servers."other"] # keep\r\n'
            'command = "other"\r\nargs = [\r\n  "x", # a\r\n]\r\n'
        ).encode()
    )
    output = inject(raw, "codex")
    assert output.startswith(raw) and b"\n" not in output.replace(NL, b"")
    assert inject(output, "codex") == output
    assert set(tomllib.loads(output.decode("utf-8-sig"))["mcp_servers"]) == {"other", "naiwa_phone"}


@pytest.mark.parametrize(
    "text",
    [
        '[mcp_servers.naiwa_phone]\ncommand="old" # keep\nargs = []\ntool_timeout_sec=135\n',
        'mcp_servers={naiwa_phone={command="old", args = [], tool_timeout_sec=135}} # keep\n',
        'mcp_servers.naiwa_phone.command = "old" # keep\nmcp_servers.naiwa_phone.tool_timeout_sec=135\n',
        '[mcp_servers.naiwa_phone]\ncommand="old"\ntool_timeout_sec=135\n'
        '[mcp_servers.naiwa_phone.env]\nOTHER = "1" # keep\n',
    ],
)
def test_toml_update_respects_existing_timeouts_and_nested_tables(text):
    with pytest.raises(Conflict):
        inject(text.encode(), "codex")
    changed = inject(text.encode(), "codex", replace=True)
    assert b"# keep" in changed
    result = tomllib.loads(changed.decode())["mcp_servers"]["naiwa_phone"]
    assert result["command"] == "naiwa-phone" and result["tool_timeout_sec"] == 135
    assert inject(changed, "codex") == changed


@pytest.mark.parametrize(
    "source",
    [
        b"mcp_servers = []",
        b"[mcp_servers]\nx=1\nx=2",
        b'[mcp_servers.naiwa_phone]\nurl = "http://localhost"',
    ],
)
def test_toml_fails_closed(source):
    with pytest.raises(Conflict):
        inject(source, "codex", replace=True)


def test_cordis_sequence_and_conflict():
    source = b"# pre-existing\r\n- insert:\r\n    - id: test\r\n"
    merged = inject(source, "dsh")
    assert merged.startswith(source)
    assert b"\n" not in merged.replace(NL, b"")
    assert inject(merged, "dsh") == merged
    with pytest.raises(Conflict):
        inject(merged, "dsh", command="different")
    with pytest.raises(Conflict):
        inject(b"patches: invalid", "dsh")


def test_cli_never_overwrites_an_existing_file_and_source_command_starts(tmp_path):
    old = tmp_path / "test-input.jsonc"
    old.write_bytes(b'{"unrelated": true}')
    out = tmp_path / "test-output.jsonc"
    args = [
        sys.executable,
        "-I",
        "-B",
        str(ROOT / "run.py"),
        "config",
        "cursor",
        "--source",
        "--input",
        str(old),
        "--output",
        str(out),
    ]
    subprocess.run(args, check=True, capture_output=True, timeout=12)
    original = out.read_bytes()
    assert subprocess.run(args, capture_output=True, timeout=12).returncode != 0
    assert out.read_bytes() == original and old.read_bytes() == b'{"unrelated": true}'
    spec = json.loads(original)["mcpServers"]["naiwa_phone"]
    message = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2025-06-18"},
    }
    reply = subprocess.run(
        [spec["command"], *spec["args"]],
        input=json.dumps(message).encode() + b"\n",
        capture_output=True,
        check=True,
        timeout=15,
        cwd=tmp_path,
    )
    assert json.loads(reply.stdout)["result"]["protocolVersion"] == "2025-06-18"
