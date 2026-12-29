# SPDX-License-Identifier: Apache-2.0
"""Loopback-only Streamable HTTP MCP plus an independently authorized desktop plane."""

from __future__ import annotations

import asyncio
import re
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass, field

from aiohttp import ClientSession, ClientTimeout, DummyCookieJar, WSMsgType, web

from .contract import Fault
from .desktop import Desktop
from .gateway import Gateway
from .mcp import MAX_REQUEST, Session, decode, encode, error, failure, result
from .platforms import Address

_ORIGINS = {"https://tauri.localhost", "tauri://localhost"}
_STATUS = {"service": "naiwa-phone", "transport": "streamable-http"}


@dataclass(frozen=True)
class RemoteOrigin:
    """A distinct loopback-only tunnel target. Never persisted in agent.ipc."""

    port: int
    token: str = field(repr=False)
    host: str | None = None

    def __post_init__(self):
        if type(self.port) is not int or not 1024 <= self.port <= 65535:
            raise Fault("invalid_remote_port")
        try:
            Address(self.port, self.token)
        except (ValueError, TypeError):
            raise Fault("invalid_remote_token") from None
        if self.host is not None and (
            not isinstance(self.host, str)
            or len(self.host) > 253
            or not re.fullmatch(
                r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}",
                self.host,
            )
        ):
            raise Fault("invalid_remote_host")


def _runner(app):
    return web.AppRunner(
        app,
        access_log=None,
        handler_cancellation=True,
        auto_decompress=False,
        shutdown_timeout=2,
        keepalive_timeout=30,
    )


async def _listen(runner, port):
    await runner.setup()
    site = web.TCPSite(runner, host="127.0.0.1", port=port, reuse_address=False)
    await site.start()
    return runner.addresses[0][1]


def _response(value, status=200, *, headers=None, sse=False):
    raw = encode(value)
    if sse:
        raw = b"event: message\ndata: " + raw + b"\n\n"
    return web.Response(
        body=raw,
        status=status,
        content_type="text/event-stream" if sse else "application/json",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            **(headers or {}),
        },
    )


class Server:
    """One async I/O loop. All potentially blocking phone work runs in worker threads."""

    def __init__(
        self,
        gateway: Gateway,
        *,
        agent_token: str | None = None,
        desktop_token: str | None = None,
        name="naiwa_phone",
        ttl=600,
        remote: RemoteOrigin | None = None,
    ):
        self.gateway = gateway
        self.desktop = Desktop(gateway)
        self._agent = agent_token or secrets.token_urlsafe(32)
        self._operator = desktop_token or secrets.token_urlsafe(32)
        Address(1, self._agent)
        Address(1, self._operator)
        if secrets.compare_digest(self._agent, self._operator):
            raise ValueError("roles_must_differ")
        if remote and any(
            secrets.compare_digest(remote.token, local) for local in (self._agent, self._operator)
        ):
            raise Fault("remote_token_must_differ")
        self.remote = remote
        self._remote_runner = None
        self._verified = False
        self._remote_sessions: dict[str, Session] = {}
        self.name = name
        self.sessions: dict[str, Session] = {}
        self._ttl = ttl
        self._runner = None
        self._task = None
        self._sockets: set[web.WebSocketResponse] = set()
        # The default executor can be full of blocked reads or approval
        # waiters. Only authenticated, explicit takeover requests use this one.
        self._revocations = ThreadPoolExecutor(max_workers=2, thread_name_prefix="naiwa-f8")
        self.port = 0

    @property
    def address(self):
        return Address(self.port, self._agent)

    async def start(self, port=0):
        if self._runner is not None:
            raise RuntimeError("already_running")
        app = web.Application(client_max_size=MAX_REQUEST)
        app.router.add_route("*", "/mcp", self.mcp)
        app.router.add_post("/v1/publish", self._publish)
        app.router.add_post("/v1/desktop", self.local)
        app.router.add_get("/v1/video", self.video, allow_head=False)
        self._runner = _runner(app)
        try:
            if self.remote:
                # Use a separate router and session namespace, never a proxy to Studio.
                origin = web.Application(client_max_size=MAX_REQUEST)
                origin.router.add_get("/status", self._remote_status, allow_head=False)
                origin.router.add_route("*", "/mcp", self._remote_mcp)
                self._remote_runner = _runner(origin)
                await _listen(self._remote_runner, self.remote.port)
            self.port = await _listen(self._runner, port)
            if self.remote:
                try:
                    await self._probe_remote()
                except Exception:
                    raise Fault("remote_auth_self_check_failed") from None
                self._verified = True
            self._task = asyncio.create_task(self._sweep())
        except BaseException:
            await self.close()
            raise
        return self.address

    async def _probe_remote(self):
        # A successful authorized read alone cannot prove that authentication is required.
        base = f"http://127.0.0.1:{self.remote.port}"
        async with ClientSession(
            trust_env=False, timeout=ClientTimeout(total=3), cookie_jar=DummyCookieJar()
        ) as http:
            targets = [{}]
            if self.remote.host:
                targets.append({"Host": self.remote.host})
            for target in targets:
                for method, path in (("GET", "/status"), ("POST", "/mcp")):
                    async with http.request(
                        method, base + path, headers=target, allow_redirects=False
                    ) as reply:
                        challenge = reply.headers.get("WWW-Authenticate")
                        if reply.status != 401 or challenge != "Bearer":
                            raise ValueError("missing_challenge")
            headers = {**targets[-1], "Authorization": "Bearer " + self.remote.token}
            async with http.get(base + "/status", headers=headers, allow_redirects=False) as reply:
                if reply.status != 200 or await reply.json() != _STATUS:
                    raise ValueError("wrong_service")

    async def _remote_status(self, request):
        self._check(request, role="remote")
        return _response(_STATUS)

    async def _remote_mcp(self, request):
        self._check(request, role="remote")
        if not self._verified:
            raise web.HTTPServiceUnavailable()
        return await self._rpc(request, self._remote_sessions)

    async def _sweep(self):
        while True:
            await asyncio.sleep(0.4)
            self.desktop.pairing.sweep()
            self.desktop.enrollment.sweep()
            self.desktop.transfers.sweep()
            for sessions in (self.sessions, self._remote_sessions):
                for sid, session in list(sessions.items()):
                    if (
                        sessions.get(sid) is session
                        and not session.pending
                        and time.monotonic() - session.used > self._ttl
                    ):
                        del sessions[sid]
                        await asyncio.to_thread(session.close)
            await asyncio.to_thread(self.gateway.pool.maintain)

    def _check(self, request: web.Request, *, role: str):
        hosts = request.headers.getall("Host", [])
        origins = request.headers.getall("Origin", [])
        remote = self.remote if role == "remote" else None
        port = remote.port if remote else self.port
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if remote and remote.host:
            allowed.update((remote.host.lower(), remote.host.lower() + ":443"))
        if (
            request.remote != "127.0.0.1"
            or len(hosts) != 1
            or not hosts[0].isascii()
            or hosts[0].lower() not in allowed
            or request.query_string
            or "Content-Encoding" in request.headers
            or origins
            and (role != "video" or len(origins) != 1 or origins[0] not in _ORIGINS)
        ):
            raise web.HTTPForbidden()
        if role != "video":
            token = self._agent if role == "agent" else self._operator
            if role == "remote":
                if remote is None:
                    raise web.HTTPForbidden()
                token = remote.token
            headers = request.headers.getall("Authorization", [])
            if (
                len(headers) != 1
                or not headers[0].isascii()
                or not secrets.compare_digest(headers[0], "Bearer " + token)
            ):
                raise web.HTTPUnauthorized(headers={"WWW-Authenticate": "Bearer"})

    async def _body(self, request):
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType()
        if request.content_length and request.content_length > MAX_REQUEST:
            raise web.HTTPRequestEntityTooLarge(
                max_size=MAX_REQUEST, actual_size=request.content_length
            )
        async with asyncio.timeout(5):
            return decode(await request.read())

    async def mcp(self, request: web.Request):
        self._check(request, role="agent")
        return await self._rpc(request, self.sessions)

    async def _publish(self, request):
        """A local stdio bridge rechecks a projected image just before stdout."""
        self._check(request, role="agent")
        ids = request.headers.getall("Mcp-Session-Id", [])
        try:
            data = await self._body(request)
        except (ValueError, TimeoutError):
            raise web.HTTPBadRequest() from None
        session = self.sessions.get(ids[0]) if len(ids) == 1 else None
        if (
            not session
            or session.closed
            or set(data) != {"lease"}
            or not isinstance(data["lease"], str)
            or not data["lease"]
            or not session.client.can_publish(data["lease"])
        ):
            raise web.HTTPConflict()
        return web.Response(status=204, headers={"Cache-Control": "no-store"})

    async def _rpc(self, request, sessions):
        headers = request.headers
        ids = headers.getall("Mcp-Session-Id", [])
        if len(ids) > 1 or len(headers.getall("Mcp-Protocol-Version", [])) > 1:
            raise web.HTTPBadRequest()
        sid = ids[0] if ids else ""
        if request.method not in ("POST", "DELETE"):
            raise web.HTTPMethodNotAllowed(request.method, ("POST", "DELETE"))
        if request.method == "DELETE":
            existing = sessions.pop(sid, None)
            if existing is None:
                raise web.HTTPNotFound()
            await asyncio.to_thread(existing.close)
            return web.Response(status=204)
        accept = headers.get("Accept", "*/*").lower()
        sse = "text/event-stream" in accept and "application/json" not in accept
        if not sse and "application/json" not in accept and "*/*" not in accept:
            raise web.HTTPNotAcceptable()
        try:
            incoming = await self._body(request)
        except ValueError:
            return _response(error(None, -32700, "Parse error"), 400)
        except TimeoutError:
            raise web.HTTPRequestTimeout() from None
        method = incoming.get("method")
        if not sid and method == "server/discover":
            return _response(error(None, -32601, "Method not found"))
        if not sid and method == "initialize":
            if len(sessions) >= 64:
                raise web.HTTPServiceUnavailable()
            session = Session(self.gateway.client(), self.name)
            reply = await session.handle(incoming)
            if reply is None or "error" in reply:
                session.close()
                return _response(reply or error(None, -32600, "Invalid Request"), 400)
            sid = secrets.token_urlsafe(24)
            sessions[sid] = session
            return _response(reply, headers={"Mcp-Session-Id": sid}, sse=sse)
        if not sid:
            raise web.HTTPBadRequest()
        if sid not in sessions:
            raise web.HTTPNotFound()
        session = sessions[sid]
        if headers.get("Mcp-Protocol-Version", session.version) != session.version:
            raise web.HTTPBadRequest()
        # AppRunner cancels this handler on socket loss. Session.handle propagates
        # cancellation into the approval gate, including before an authorized write.
        reply = await session.handle(incoming)
        if reply is None:
            return web.Response(status=202)
        response = _response(reply, sse=sse)
        lease = reply.get("result", {}).get("structuredContent", {}).get("session")
        if lease and not session.client.can_publish(lease):
            return _response(result(reply["id"], failure("authority_revoked")), sse=sse)
        return response

    async def local(self, request: web.Request):
        self._check(request, role="operator")
        try:
            data = await self._body(request)
            cancel = threading.Event()
            if data.get("op") == "takeover":
                worker = asyncio.get_running_loop().run_in_executor(
                    self._revocations, lambda: self.desktop.command(data, cancel=cancel)
                )
            else:
                worker = asyncio.create_task(
                    asyncio.to_thread(self.desktop.command, data, cancel=cancel)
                )
            try:
                value = await asyncio.shield(worker)
                if data.get("op") == "status":
                    value["remote"] = {
                        "enabled": self._verified,
                        "port": self.remote.port if self._verified else None,
                        "verified": self._verified,
                    }
                    value["disabled_tools"] = sorted(self.gateway.disabled_tools)
                return _response(value)
            except asyncio.CancelledError:
                # Disconnect cancels the handler, not the worker thread. Signal
                # queued input and reclaim any pane returned in the same race.
                cancel.set()
                await asyncio.to_thread(self.desktop.input_lost, data)
                with suppress(Exception):
                    late = await worker
                    if "pane" in late:
                        await asyncio.to_thread(
                            self.desktop.command, {"op": "close", "pane": late["pane"]}
                        )
                    if data["op"] in {"pair_qr", "pair_code", "pair_connect"}:
                        self.desktop.pairing.status(late["id"], cancel=True)
                raise
        except web.HTTPException:
            raise
        except TimeoutError:
            raise web.HTTPRequestTimeout() from None
        except Fault as exc:
            status = 400 if exc.code in {"invalid_local_request", "invalid_arguments"} else 409
            return _response({"error": exc.code}, status)
        except (KeyError, ValueError, TypeError, OverflowError, RecursionError):
            return _response({"error": "invalid_local_request"}, 400)
        except Exception:
            return _response({"error": "local_command_failed"}, 409)

    async def video(self, request: web.Request):
        self._check(request, role="video")
        if len(self._sockets) >= 32:
            raise web.HTTPServiceUnavailable()
        socket = web.WebSocketResponse(max_msg_size=2048, compress=False, heartbeat=15)
        await socket.prepare(request)
        self._sockets.add(socket)
        sub = None
        pump = None
        loop = asyncio.get_running_loop()
        wake = asyncio.Event()

        def notify():
            if not loop.is_closed():
                loop.call_soon_threadsafe(wake.set)

        async def send():
            try:
                while not socket.closed and not sub.closed:
                    await wake.wait()
                    wake.clear()
                    # Wakeups coalesce. Drain until empty or out of ACK credits.
                    while not socket.closed:
                        if sub.key_pending():
                            # Yield before taking a large key frame: rotation
                            # may invalidate the queue while HTTP replies run.
                            await asyncio.sleep(0)
                            if socket.closed:
                                return
                        item = sub.take()
                        if not item:
                            break
                        frame, reset = item
                        async with asyncio.timeout(1):
                            await socket.send_bytes(frame.binary(reset))
            finally:
                await socket.close()

        try:
            first = await socket.receive(timeout=3)
            if first.type != WSMsgType.TEXT:
                raise ValueError
            hello = decode(first.data.encode())
            if set(hello) != {"ticket"}:
                raise ValueError
            hub = self.desktop.redeem(hello["ticket"])
            sub = hub.subscribe(notify)
            await socket.send_json({"type": "hello", "protocol": "NWV1", **hub.stats()})
            pump = asyncio.create_task(send())
            async for msg in socket:
                if msg.type != WSMsgType.TEXT:
                    raise ValueError
                data = decode(msg.data.encode())
                if data == {"op": "resync"}:
                    sub.resync()
                elif data == {"op": "stats"}:
                    await socket.send_json(
                        {"type": "stats", **hub.stats(), "client_dropped": sub.dropped}
                    )
                elif set(data) == {"op", "generation", "sequence"} and data["op"] == "ack":
                    if not sub.ack(data["generation"], data["sequence"]):
                        raise ValueError
                else:
                    raise ValueError
        except (Fault, ValueError, TimeoutError, ConnectionError):
            await socket.close(code=1008)
        finally:
            if sub:
                sub.close()
            if pump:
                pump.cancel()
                with suppress(asyncio.CancelledError, ConnectionError, TimeoutError):
                    await pump
            self._sockets.discard(socket)
            if sub:
                await asyncio.to_thread(self.desktop.video_lost, hub)
        return socket

    async def close(self):
        self._verified = False
        if self._task:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
        for runner in (self._remote_runner, self._runner):
            if runner:
                for site in tuple(runner.sites):
                    await site.stop()
        for sessions in (self._remote_sessions, self.sessions):
            for session in list(sessions.values()):
                await asyncio.to_thread(session.close)
            sessions.clear()
        for socket in list(self._sockets):
            await socket.close(code=1001)
        await asyncio.to_thread(self.desktop.close)
        await asyncio.to_thread(self.gateway.pool.close)
        if self._remote_runner:
            await self._remote_runner.cleanup()
            self._remote_runner = None
        if self._runner:
            await self._runner.cleanup()
            self._runner = None
        self._revocations.shutdown(wait=False, cancel_futures=True)
