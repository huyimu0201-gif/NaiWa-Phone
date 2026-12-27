# SPDX-License-Identifier: Apache-2.0
"""Stdio MCP host. Lazy local forwarding keeps all clients in the same device pool."""

from __future__ import annotations

import asyncio
import itertools
import sys
import threading
from contextlib import suppress
from pathlib import Path

from .contract import CATALOG, Fault
from .mcp import MAX_REQUEST, Session, decode, encode, error, init_params
from .platforms import locate


class Bridge:
    """A private HTTP transport session for a single stdio connection. No write retry."""

    def __init__(self, directory: Path):
        self.directory = directory
        self._ids = itertools.count(1)
        self._lock = asyncio.Lock()
        self._http = None
        self._url = ""
        self._headers = {}
        self._kind = "agent"

    def identify(self, kind: str):
        # Session already projected the reported name to a short role enum.
        self._kind = kind

    async def _post(self, method, params, rid=None):
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        if rid is not None:
            msg["id"] = rid
        conn = self._http
        if conn is None:
            raise Fault("local_session_lost")
        async with conn.post(
            self._url, headers=self._headers, data=encode(msg), allow_redirects=False
        ) as response:
            if rid is None and response.status == 202:
                return {}
            if response.status in (401, 404):
                raise Fault("local_session_lost")
            if response.status != 200:
                raise Fault("local_session_unavailable")
            if method == "initialize":
                self._headers["Mcp-Session-Id"] = response.headers["Mcp-Session-Id"]
            reply = await response.json()
            if reply.get("id") != rid or "result" not in reply:
                raise Fault("unexpected_local_reply")
            return reply["result"]

    async def _open(self):
        async with self._lock:
            if self._http is not None:
                return
            try:
                address = locate(self.directory)
            except (ValueError, TypeError, KeyError, OSError):
                raise Fault("start_local_daemon") from None
            import aiohttp

            self._url = address.url + "/mcp"
            self._headers = {
                "Authorization": "Bearer " + address.token,
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json",
            }
            self._http = aiohttp.ClientSession(
                trust_env=False,
                timeout=aiohttp.ClientTimeout(total=75, connect=3),
                cookie_jar=aiohttp.DummyCookieJar(),
            )
            try:
                init = init_params()
                init["clientInfo"]["name"] = self._kind
                hello = await self._post("initialize", init, next(self._ids))
                self._headers["Mcp-Protocol-Version"] = hello["protocolVersion"]
                await self._post("notifications/initialized", {})
            except BaseException:
                await self.close()
                raise

    async def _forget(self, conn):
        async with self._lock:
            if self._http is conn and conn is not None:
                self._http = None
                self._headers = {}
                await conn.close()

    async def list_tools(self):
        """The running daemon owns the denylist. Never guess it from a local copy."""
        await self._open()
        conn = self._http
        try:
            async with asyncio.timeout(5):
                reply = await self._post("tools/list", {}, next(self._ids))
            if any(tool["name"] not in CATALOG for tool in reply["tools"]):
                raise Fault("unexpected_local_reply")
            return reply
        except Exception:
            await self._forget(conn)
            raise

    async def _publish_image(self, conn, reply):
        if not any(part.get("type") == "image" for part in reply.get("content", ())):
            return
        lease = reply.get("structuredContent", {}).get("session")
        if not lease or self._http is not conn:
            raise Fault("authority_revoked")
        async with asyncio.timeout(2):
            async with conn.post(
                self._url.removesuffix("/mcp") + "/v1/publish",
                headers=self._headers,
                data=encode({"lease": lease}),
                allow_redirects=False,
            ) as response:
                if response.status != 204:
                    raise Fault("authority_revoked")

    async def __call__(self, name: str, args: dict, rid, cancel: threading.Event):
        await self._open()
        if cancel.is_set():
            raise Fault("client_disconnected")
        conn = self._http
        request_id = next(self._ids)
        call = asyncio.create_task(
            self._post("tools/call", {"name": name, "arguments": args}, request_id)
        )
        try:
            while not call.done() and not cancel.is_set():
                await asyncio.wait((call,), timeout=0.04)
            if cancel.is_set() and not call.done():
                await self._post("notifications/cancelled", {"requestId": request_id})
            reply = await call
            if cancel.is_set():
                raise Fault("client_disconnected")
            await self._publish_image(conn, reply)
            return reply
        except Exception as exc:
            # Forget a dead transport. Only a new, explicit call may open a new
            # lease. A timed-out tool may have crossed the device write boundary.
            if isinstance(exc, Fault) and exc.code != "local_session_lost":
                raise
            await self._forget(conn)
            if isinstance(exc, Fault):
                raise
            raise Fault("connection_lost_do_not_retry") from None
        finally:
            if not call.done():
                call.cancel()
                with suppress(asyncio.CancelledError):
                    await call

    async def close(self):
        if self._http is not None:
            try:
                if "Mcp-Session-Id" in self._headers:
                    with suppress(Exception):
                        async with asyncio.timeout(2):
                            async with self._http.delete(
                                self._url, headers=self._headers, allow_redirects=False
                            ):
                                pass
            finally:
                await self._http.close()
                self._http = None


async def run(session: Session):
    """Bounded lines. Read EOF/cancellation even while a local decision is pending."""
    reader = sys.stdin.buffer
    writer = sys.stdout.buffer
    active = set()

    def send(message):
        if message is not None:
            writer.write(encode(message) + b"\n")
            writer.flush()

    async def process(message):
        try:
            send(await session.handle(message))
        except (BrokenPipeError, OSError):
            session.close()

    try:
        while not session.closed:
            line = await asyncio.to_thread(reader.readline, MAX_REQUEST + 1)
            if not line:
                break
            if len(line) > MAX_REQUEST:
                send(error(None, -32600, "Request too large"))
                break
            try:
                incoming = decode(line)
            except ValueError:
                send(error(None, -32700, "Parse error"))
                continue
            if incoming.get("method") == "tools/call" and len(active) < 8:
                job = asyncio.create_task(process(incoming))
                active.add(job)
                job.add_done_callback(active.discard)
            else:
                await process(incoming)
    finally:
        session.close()
        if active:
            await asyncio.gather(*active, return_exceptions=True)
