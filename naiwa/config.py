# SPDX-License-Identifier: Apache-2.0
"""Lossless MCP registration for data supplied by the caller. Never searches a home directory."""

from __future__ import annotations

import copy
import json
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .mcp import ALIASES

CLIENTS = ("codex", "claude-code", "claude-desktop", "cursor", "dsh", "agy", "muse-code")


class Conflict(ValueError):
    """The destination is ambiguous, unsupported or already owned. Leave the input intact."""


def source_command() -> tuple[str, tuple[str, ...]]:
    """Use this checkout, with neither shell interpolation nor an installed console script."""
    script = Path(__file__).resolve().parents[1] / "run.py"
    if not script.is_file() or not (script.parent / "pyproject.toml").is_file():
        raise Conflict("source_checkout_required")
    return sys.executable, ("-I", "-B", "-X", "utf8", str(script))


@dataclass
class _Value:
    start: int
    end: int
    value: object
    members: dict[str, _Value] = field(default_factory=dict)


_SKIP = re.compile(r"(?:[ \t\r\n]+|//[^\n\r]*(?:\r?\n|\r|$)|/\*.*?\*/)*", re.S)


class _JSONC:
    """Locate values without touching whitespace, comments, escapes or unrelated number spellings."""

    def __init__(self, source):
        self.src = source
        self.decoder = json.JSONDecoder(parse_constant=self.invalid)
        self.pos = 0

    @staticmethod
    def invalid(*_):
        raise Conflict("invalid_jsonc")

    def peek(self) -> str:
        self.pos = _SKIP.match(self.src, self.pos).end()
        return self.src[self.pos : self.pos + 1]

    def parse(self, depth=0) -> _Value:
        token = self.peek()
        start = self.pos
        if depth > 100 or not token:
            self.invalid()
        if token not in ("[", "{"):
            value, self.pos = self.decoder.raw_decode(self.src, self.pos)
            return _Value(start, self.pos, value)
        close = "]" if token == "[" else "}"
        self.pos += 1
        result = _Value(start, 0, [] if close == "]" else {})
        while self.peek() != close:
            if close == "}":
                key, self.pos = self.decoder.raw_decode(self.src, self.pos)
                if type(key) is not str or key in result.members or self.peek() != ":":
                    self.invalid()
                self.pos += 1
                child = self.parse(depth + 1)
                result.members[key] = child
                result.value[key] = child.value
            else:
                result.value.append(self.parse(depth + 1).value)
            if self.peek() == close:
                break
            if self.peek() != ",":
                self.invalid()
            self.pos += 1
        self.pos += 1
        result.end = self.pos
        return result

    def root(self):
        result = self.parse()
        if self.peek() or type(result.value) is not dict:
            self.invalid()
        return result


def _plan(existing, spec, replace):
    if type(existing) is not dict:
        raise Conflict("entry_not_object")
    if any(
        k in existing for k in ("url", "serverUrl", "httpUrl", "headers", "bearer_token_env_var")
    ):
        raise Conflict("foreign_transport")
    if existing.get("type", "stdio") != "stdio" or existing.get("transport", "stdio") != "stdio":
        raise Conflict("foreign_transport")
    set_fields = {}
    for key, value in spec.items():
        if key in existing:
            if existing[key] == value:
                continue
            if key in ("command", "args") and not replace:
                raise Conflict("existing_registration")
            if key not in ("command", "args"):
                continue
        set_fields[key] = value
    return set_fields


def _jsonc(source: str, name: str, spec: dict, nl: str, replace: bool, *, muse=False) -> str:
    table = "mcp_servers" if muse else "mcpServers"
    if not source.strip():
        return (
            source
            + json.dumps({table: {name: spec}}, ensure_ascii=False, indent=2).replace("\n", nl)
            + nl
        )
    root = _JSONC(source).root()
    expected = copy.deepcopy(root.value)
    if muse and "mcpServers" in expected:
        if table in expected:
            raise Conflict("ambiguous_server_table")
        table = "mcpServers"
    servers = expected.setdefault(table, {})
    if type(servers) is not dict:
        raise Conflict("invalid_server_table")
    entry = servers.setdefault(name, {})
    updates = _plan(entry, spec, replace)
    env_updates = {}
    if muse:
        # Muse accepts both spellings, but rejects duplicate aliases in one entry.
        for key, alias in (("transport", "type"), ("mode", "required")):
            if alias in entry:
                if key in entry:
                    raise Conflict("ambiguous_server_option")
                updates.pop(key, None)
        if "env" in entry:
            if type(entry["env"]) is not dict:
                raise Conflict("invalid_muse_env")
            env_updates = {k: v for k, v in spec["env"].items() if k not in entry["env"]}
            entry["env"].update(env_updates)
    if not updates and not env_updates:
        return source
    entry.update(updates)
    node = root
    for key in (table, name):
        if key not in node.members:
            updates = {key: expected[table] if key == table else entry}
            break
        node = node.members[key]
    edits = []
    extra = {}
    for key, value in updates.items():
        if key in node.members:
            old = node.members[key]
            # Explicit replacement only owns command and args. Do not silently
            # erase comments within an array of arguments.
            if key == "args" and _has_comments(source[old.start : old.end]):
                raise Conflict("commented_arguments_require_manual_merge")
            edits.append((old.start, old.end, json.dumps(value, ensure_ascii=False)))
        else:
            extra[key] = value

    def insert(node, extra):
        start = node.start + 1
        before = source[: node.start].rsplit("\n", 1)[-1]
        base = re.match(r"[ \t]*", before).group(0)
        whitespace = re.match(r"(?:\r?\n)([ \t]+)\S", source[start:])
        indent = whitespace[1] if whitespace else base + "  "
        formatted = json.dumps(extra, ensure_ascii=False, indent=2).split("\n")[1:-1]
        addition = "".join(nl + indent + line[2:] for line in formatted)
        addition += "," if node.members else ""
        if not source[start:].startswith(("\r", "\n")):
            addition += nl + base
        edits.append((start, start, addition))

    if extra:
        insert(node, extra)
    if env_updates:
        insert(node.members["env"], env_updates)
    for start, end, replacement in sorted(edits, reverse=True):
        source = source[:start] + replacement + source[end:]
    if _JSONC(source).root().value != expected:
        raise Conflict("unrelated_change")
    return source


def _has_comments(fragment):
    outside = re.sub(r'"(?:[^"\\]|\\.)*"', "", fragment)
    return "/*" in outside or "//" in outside


def _toml(source: str, name: str, spec: dict, nl: str, replace: bool) -> str:
    import tomlkit
    from tomlkit.items import InlineTable

    baseline = tomllib.loads(source)
    expected = copy.deepcopy(baseline)
    servers = expected.setdefault("mcp_servers", {})
    if type(servers) is not dict:
        raise Conflict("invalid_server_table")
    entry = servers.setdefault(name, {})
    updates = _plan(entry, spec, replace)
    if not updates:
        return source
    entry.update(updates)
    if name not in baseline.get("mcp_servers", {}) and not isinstance(
        tomlkit.parse(source).get("mcp_servers"), InlineTable
    ):
        # Appending an explicit child table preserves all pre-existing bytes.
        extra = tomlkit.document()
        extra["mcp_servers"] = {name: spec}
        sep = "" if not source or source.endswith(("\n", "\r")) else nl
        result = source + sep + tomlkit.dumps(extra).replace("\n", nl)
    else:
        doc = tomlkit.parse(source)
        parent = doc["mcp_servers"]
        if name not in parent:
            parent[name] = tomlkit.inline_table()
        item = parent[name]
        for key, value in updates.items():
            if key == "args" and key in item and "#" in item.item(key).as_string():
                raise Conflict("commented_arguments_require_manual_merge")
            item[key] = value
        result = tomlkit.dumps(doc)
        if nl == "\r\n" and "\n" not in source.replace("\r\n", ""):
            result = re.sub(r"(?<!\r)\n", nl, result)
    if tomllib.loads(result) != expected:
        raise Conflict("unrelated_change")
    return result


def _cordis(source: str, name: str, spec: dict, nl: str) -> str:
    # DSH's native loader uses a Cordis patch sequence. No YAML evaluation is needed.
    lines = [
        f"# BEGIN NaiWa Phone {name}",
        "- insert:",
        f"    - id: naiwa-{name}",
        "      name: '@deepseek-ai/dsh-mcp-client'",
        "      config:",
        f"        serverName: {name}",
        "        transport: stdio",
        "        command: " + json.dumps(spec["command"], ensure_ascii=False),
        "        args: " + json.dumps(spec["args"], ensure_ascii=False),
        "        env:",
        "          LOCALAPPDATA: !!js process.env.LOCALAPPDATA",
        "          USERPROFILE: !!js process.env.USERPROFILE",
        "          SystemRoot: !!js process.env.SystemRoot",
        "          PATH: !!js process.env.PATH",
        "        cwd: !!js process.cwd()",
        "        startupTimeoutMs: 25000",
        "        toolCallTimeoutMs: 90000",
        "        failOnStartupError: false",
        f"# END NaiWa Phone {name}",
    ]
    block = nl.join(lines) + nl
    if block in source:
        if source.count(lines[0]) == 1:
            return source
        raise Conflict("duplicate_registration")
    if lines[0] in source or re.search(
        r"serverName\s*:\s*['\"]?" + re.escape(name) + r"\b", source
    ):
        raise Conflict("existing_registration")
    trimmed = re.sub(r"(?m)^\s*#.*$", "", source).lstrip()
    # A new DSH profile can contain a literal empty sequence. Appending a block
    # sequence to it would create invalid YAML. Preserve comments, BOM and EOLs.
    if re.fullmatch(r"\[[ \t]*\](?:[ \t]+#[^\r\n]*)?\s*", trimmed):
        source, removed = re.subn(r"(?m)^([ \t]*)\[[ \t]*\]", r"\1", source, count=1)
        if not removed:
            raise Conflict("expected_cordis_patch_sequence")
    elif trimmed and (not trimmed.startswith("- ") or re.search(r"(?m)^(?:---|\.\.\.)", trimmed)):
        raise Conflict("expected_cordis_patch_sequence")
    return source + (nl if source and not source.endswith("\n") else "") + block


def registration_diff(
    original: bytes, merged: bytes, preview: bytes, client: str, name: str
) -> str:
    """Show exact changed keys, never lines copied from the user's file.

    A line-oriented diff could reveal adjacent secrets in one-line JSON, TOML
    inline tables or comments. Compare parsed entries, then render additions
    from the independent placeholder-only template and redact old values.
    """
    if original == merged:
        return ""
    template = preview.decode("utf-8")
    if client == "dsh":  # Cordis inserts one whole isolated block or fails closed.
        return "\n".join("+ " + line for line in template.splitlines())

    table = "mcp_servers" if client in ("codex", "muse-code") else "mcpServers"
    if client == "muse-code" and "mcpServers" in _JSONC(merged.decode("utf-8-sig")).root().value:
        table = "mcpServers"
        template = template.replace('"mcp_servers"', '"mcpServers"', 1)

    def entry(source: str) -> dict | None:
        if not source.strip():
            return None
        if client == "codex":
            return tomllib.loads(source).get("mcp_servers", {}).get(name)
        return _JSONC(source).root().value.get(table, {}).get(name)

    old, new, safe = (
        entry(original.decode("utf-8-sig")),
        entry(merged.decode("utf-8-sig")),
        entry(template),
    )
    if old is None:
        return "\n".join("+ " + line for line in template.splitlines())
    lines = [f"@@ {table}.{name} @@"]
    for key, value in safe.items():
        if key not in new or key in old and new[key] == old[key]:
            continue
        if key == "env" and key in old:
            for var, placeholder in value.items():
                if var not in old["env"]:
                    lines.append(f"+ env.{var} = {json.dumps(placeholder)}")
            continue
        if key in old:
            lines.append(f"- {key} = <已隐藏原值>")
        lines.append(f"+ {key} = {json.dumps(value, ensure_ascii=False)}")
    return "\n".join(lines)


def inject(
    original: bytes,
    client: str,
    *,
    command="naiwa-phone",
    name="naiwa_phone",
    replace=False,
    format=None,
    prefix: tuple[str, ...] = (),
) -> bytes:
    """Pure merge. UTF-8, including BOM. No live path discovery, shell or in-place write."""
    if (
        client not in CLIENTS
        or name not in ALIASES
        or len(original) > 4 * 1024 * 1024
        or type(command) is not str
        or not command.strip()
        or len(command) > 1024
        or not command.isprintable()
    ):
        raise Conflict("invalid_registration")
    bom = b"\xef\xbb\xbf" if original.startswith(b"\xef\xbb\xbf") else b""
    if not all(type(s) is str and s.isprintable() and len(s) <= 2048 for s in prefix):
        raise Conflict("invalid_arguments")
    spec = {"command": command, "args": [*prefix, "stdio", "--name", name]}
    kind = format or {"codex": "toml", "dsh": "cordis"}.get(client, "jsonc")
    try:
        source = original[len(bom) :].decode("utf-8")
        nl = "\r\n" if "\r\n" in source else "\n"
        if kind == "toml" and client == "codex":
            spec.update(
                startup_timeout_sec=25,
                tool_timeout_sec=90,
                env_vars=[
                    "LOCALAPPDATA",
                    "USERPROFILE",
                    "SystemRoot",
                    "PATH",
                    "HOME",
                    "XDG_RUNTIME_DIR",
                    "TEMP",
                ],
            )
            result = _toml(source, name, spec, nl, replace)
        elif kind == "cordis" and client == "dsh":
            result = _cordis(source, name, spec, nl)
        elif kind == "jsonc" and client != "codex":
            if client == "muse-code":
                spec.update(
                    transport="stdio",
                    mode="optional",
                    env=(
                        {"LOCALAPPDATA": "${LOCALAPPDATA}"}
                        if sys.platform == "win32"
                        else {"XDG_RUNTIME_DIR": "${XDG_RUNTIME_DIR:-}"}
                    ),
                )
            result = _jsonc(source, name, spec, nl, replace, muse=client == "muse-code")
        else:
            raise Conflict("unsupported_format")
        return bom + result.encode("utf-8")
    except Conflict:
        raise
    except Exception:
        raise Conflict("cannot_merge_without_loss") from None
