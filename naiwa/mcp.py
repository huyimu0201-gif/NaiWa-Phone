# SPDX-License-Identifier: Apache-2.0
"""MCP handshake-era JSON-RPC. Both transports share the catalogue and call path."""

from __future__ import annotations

import asyncio
import base64
import json
import re
import threading
import time
from copy import deepcopy
from typing import Protocol

from . import __version__
from .contract import CATALOG, INSTRUCTIONS, Fault, validated
from .gateway import Client, client_kind

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MAX_REQUEST = 128 * 1024
ALIASES = ("naiwa_phone", "nova_phone")


class Remote(Protocol):
    async def list_tools(self) -> dict: ...

    async def __call__(self, name: str, args: dict, rid, cancel: threading.Event) -> dict: ...


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate_key")
        result[key] = value
    return result


def _invalid(_literal):
    raise ValueError("not_a_number")


def decode(raw: bytes) -> dict:
    if len(raw) > MAX_REQUEST:
        raise ValueError("request_too_large")
    try:
        result = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_invalid)
        if type(result) is not dict:
            raise ValueError
        return result
    except (ValueError, RecursionError):
        raise ValueError("invalid_json") from None


def encode(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def error(rid, code: int, message: str):
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def result(rid, body):
    return {"jsonrpc": "2.0", "id": rid, "result": body}


def failure(code: str):
    return {"isError": True, "content": [{"type": "text", "text": code}]}


def catalogue(disabled):
    tools = []
    for name, spec in CATALOG.items():
        if name in disabled:
            continue
        tool = dict(name=name, **spec)
        if name == "phone_step" and disabled:
            # Do not mutate the schema shared by other gateways in the same process.
            tool = deepcopy(tool)
            actions = tool["inputSchema"]["properties"]["action"]
            actions["enum"] = [a for a in actions["enum"] if "phone_" + a not in disabled]
        tools.append(tool)
    return {"tools": tools}


def content(value):
    if isinstance(value, str):
        return {"content": [{"type": "text", "text": value}]}
    if isinstance(value, list):
        return {
            "content": [{"type": "text", "text": encode(value).decode()}],
            "structuredContent": {"result": value},
        }
    body = dict(value)
    image = body.pop("jpeg", None)
    parts = [{"type": "text", "text": encode(body).decode()}]
    if image is not None:
        parts.append(
            {
                "type": "image",
                "mimeType": "image/jpeg",
                "data": base64.b64encode(image).decode("ascii"),
            }
        )
    return {"content": parts, "structuredContent": body}


def valid_id(rid):
    return (
        type(rid) is int
        and abs(rid) < 2**53
        or type(rid) is str
        and 0 < len(rid) <= 128
        and rid.isprintable()
    )


def init_params():
    return {
        "protocolVersion": VERSIONS[0],
        "capabilities": {},
        "clientInfo": {"name": "naiwa-stdio", "version": __version__},
    }


class Session:
    """The MCP transport session and the shorter-lived device lease are different."""

    def __init__(self, client: Client | None, name="naiwa_phone", *, proxy: Remote | None = None):
        if name not in ALIASES or (client is None) == (proxy is None):
            raise ValueError("invalid_transport")
        self.name = name
        self.client = client
        self.proxy = proxy
        self.version: str | None = None
        self.initialized = False
        self.closed = False
        self.used = time.monotonic()
        self.pending: dict[int | str, threading.Event] = {}
        self._used_ids: set[int | str] = set()

    def close(self):
        self.closed = True
        for event in tuple(self.pending.values()):
            event.set()
        if self.client:
            self.client.disconnect()

    async def handle(self, message: dict) -> dict | None:
        rid = message.get("id")
        method = message.get("method")
        params = message.get("params", {})
        if (
            message.get("jsonrpc") != "2.0"
            or type(method) is not str
            or "id" in message
            and not valid_id(rid)
            or any(k in message for k in ("error", "result"))
        ):
            return error(None, -32600, "Invalid Request")
        self.used = time.monotonic()
        if "id" not in message:
            if method == "notifications/initialized" and self.version:
                self.initialized = True
            elif method == "notifications/cancelled" and type(params) is dict:
                cancel_id = params.get("requestId")
                if valid_id(cancel_id) and cancel_id in self.pending:
                    self.pending[cancel_id].set()
            return None
        if self.closed:
            return error(rid, -32000, "Session closed")
        if type(params) is not dict:
            return error(rid, -32602, "Invalid params")
        if method == "server/discover":
            # Intentionally negotiate a session-based protocol, including with
            # newer clients that probe for stateless discovery before initialize.
            return error(rid, -32601, "Method not found")
        if rid in self._used_ids:
            return error(rid, -32600, "Duplicate request id")
        if len(self._used_ids) >= 65536:
            return error(rid, -32000, "Start a new session")
        self._used_ids.add(rid)
        if method == "ping":
            return result(rid, {})
        if method == "initialize":
            if self.version:
                return error(rid, -32600, "Already initialized")
            version = params.get("protocolVersion")
            if type(version) is not str:
                return error(rid, -32602, "Invalid params")
            info = params.get("clientInfo")
            if type(info) is dict:
                identify = getattr(self.client or self.proxy, "identify", None)
                if identify:
                    identify(client_kind(info.get("name")))
            self.version = version if version in VERSIONS else VERSIONS[0]
            return result(
                rid,
                {
                    "protocolVersion": self.version,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": self.name, "version": __version__},
                    "instructions": INSTRUCTIONS,
                },
            )
        if not self.initialized:
            return error(rid, -32002, "Initialize first")
        if method == "tools/list":
            if self.proxy:
                try:
                    return result(rid, await self.proxy.list_tools())
                except Exception:
                    return error(rid, -32000, "Local MCP unavailable. Start NaiWa Phone.")
            return result(rid, catalogue(self.client.gateway.disabled_tools))
        if method != "tools/call":
            return error(rid, -32601, "Method not found")
        name, args = params.get("name"), params.get("arguments", {})
        if type(name) is not str or name not in CATALOG:
            return error(rid, -32602, "Unknown tool")
        if len(self.pending) >= 8:
            return result(rid, failure("client_busy"))
        cancelled = self.pending[rid] = threading.Event()
        try:
            validated(name, args)
            if self.proxy:
                answer = await self.proxy(name, args, rid, cancelled)
            else:
                value = await asyncio.to_thread(self.client.call, name, args, cancelled)
                lease = value.get("session") if isinstance(value, dict) else None
                if lease and not self.client.can_publish(lease):
                    raise Fault("authority_revoked")
                answer = content(value)
                if lease and not self.client.can_publish(lease):
                    raise Fault("authority_revoked")
            if cancelled.is_set():
                return error(rid, -32800, "Cancelled")
            return result(rid, answer)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        except Fault as exc:
            code = exc.code if re.fullmatch(r"[a-z0-9_]{1,80}", exc.code) else "unavailable"
            return result(rid, failure(code))
        except Exception:
            return result(rid, failure("unavailable_do_not_retry"))
        finally:
            self.pending.pop(rid, None)
            self.used = time.monotonic()
