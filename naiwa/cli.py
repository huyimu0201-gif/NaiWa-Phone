# SPDX-License-Identifier: Apache-2.0
"""Command-line entry points. Use the demo to exercise every transport without a phone."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import sys
import threading
from pathlib import Path

from . import __version__
from .config import CLIENTS, Conflict, inject, source_command
from .contract import CATALOG, Fault
from .gateway import Gateway
from .mcp import ALIASES, Session
from .platforms import announce, state_dir
from .pool import Pool
from .safety.mode import MODES


def _name(parser, default):
    parser.add_argument("--name", choices=ALIASES, default=default)


def _transport(parser, alias):
    _name(parser, alias)
    parser.add_argument("--runtime-dir", type=Path, help="Private daemon rendezvous directory")
    parser.add_argument("--demo", action="store_true", help="Only use offline synthetic endpoints")
    parser.add_argument("--demo-count", type=int, choices=range(1, 17), default=1)


def _parser(alias):
    p = argparse.ArgumentParser(prog="naiwa-phone")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd")
    _transport(
        sub.add_parser("stdio", help="MCP over stdin/stdout, forwarded to the daemon"), alias
    )
    serve = sub.add_parser("serve", help="Run the shared local daemon")
    _transport(serve, alias)
    serve.add_argument(
        "--demo-motion", action="store_true", help="Play a paced offline stream (requires --demo)"
    )
    serve.add_argument(
        "--parent-stdin",
        action="store_true",
        help="Stop when the native parent's dedicated stdin pipe closes",
    )
    serve.add_argument(
        "--port", type=int, default=0, help="Loopback port, 0 chooses an unused port"
    )
    serve.add_argument(
        "--remote-port",
        type=int,
        help="Opt in to a separate loopback MCP tunnel origin (requires NAIWA_REMOTE_TOKEN)",
    )
    serve.add_argument(
        "--remote-host", help="Also accept this exact HTTPS tunnel hostname on the remote port"
    )
    serve.add_argument(
        "--disable-tool",
        choices=tuple(CATALOG),
        action="append",
        default=[],
        help="Remove a tool from all MCP channels for this run (repeatable)",
    )
    serve.add_argument("--adb", default="adb")
    serve.add_argument("--server", type=Path, help="Official scrcpy-server-v5.2 artifact")
    serve.add_argument("--access-jar", type=Path)
    serve.add_argument("--grounding", help="Explicitly trusted local naiwa.grounding entry point")
    serve.add_argument("--companion", type=Path, help="Explicitly enrolled Companion profiles")
    serve.add_argument("--companion-only", action="store_true")
    serve.add_argument(
        "--block-app",
        action="append",
        default=[],
        help="Require owner approval for this package glob and hide it from package search",
    )
    serve.add_argument(
        "--approval-mode",
        choices=MODES,
        help="Override the saved local review policy for this start (default: payments-only)",
    )
    serve.add_argument(
        "--audit-dir", type=Path, help="Default: tasks under the private runtime dir"
    )
    serve.add_argument("--console", action=argparse.BooleanOptionalAction, default=None)
    sub.add_parser("skill", help="Print the portable Android SKILL.md to stdout")
    config = sub.add_parser("config", help="Render an isolated copy, never edit client files")
    config.add_argument("client", choices=CLIENTS)
    _name(config, alias)
    config.add_argument("--input", type=Path, help="Optional explicit input copy")
    config.add_argument("--output", type=Path, help="Must be a new file. Default: stdout")
    group = config.add_mutually_exclusive_group()
    group.add_argument("--command", default="naiwa-phone")
    group.add_argument(
        "--source", action="store_true", help="Reference the current source checkout"
    )
    config.add_argument(
        "--replace", action="store_true", help="Update owned command/args on a copy"
    )
    config.add_argument("--format", choices=("toml", "jsonc", "cordis"))
    report = sub.add_parser("report", help="Render an audit journal as self-contained HTML")
    report.add_argument("input", type=Path)
    report.add_argument("--output", required=True, type=Path)
    pair = sub.add_parser("pair", help="Android 11+ wireless debugging; interactive terminal only")
    method = pair.add_mutually_exclusive_group(required=True)
    method.add_argument("--qr", action="store_true")
    method.add_argument("--code", metavar="PAIRING_HOST:PORT")
    method.add_argument("--connect-only", metavar="DEBUG_HOST:PORT")
    pair.add_argument(
        "--connect", metavar="DEBUG_HOST:PORT", help="With --code, if mDNS is blocked"
    )
    pair.add_argument("--adb", default="adb")
    guide = sub.add_parser("guide", help="Show offline OEM setup instructions")
    guide.add_argument(
        "brand",
        choices=("xiaomi", "oplus", "vivo", "honor", "huawei", "samsung", "pixel", "generic"),
    )
    return p


def _providers(options):
    motion = getattr(options, "demo_motion", False)
    if motion and not options.demo:
        raise Fault("demo_motion_requires_demo")
    if options.demo:
        from .demo import DemoProvider

        if motion:
            return [DemoProvider(options.demo_count, motion=True)]
        return [DemoProvider(options.demo_count)]
    result = []
    if not options.companion_only:
        from .engine import AndroidProvider

        result.append(AndroidProvider(options.adb, options.server, options.access_jar))
    if options.companion:
        from .companion import CompanionProvider

        result.append(CompanionProvider.from_file(options.companion))
    if not result:
        raise Fault("companion_config_required")
    return result


def _grounding(name):
    if not name:
        return None
    from importlib.metadata import entry_points

    matches = tuple(entry_points(group="naiwa.grounding", name=name))
    if len(matches) != 1:
        raise Fault("grounding_plugin_unavailable")
    visual = matches[0].load()()
    if not callable(visual):
        raise Fault("invalid_grounding_plugin")
    return visual


async def _serve(args):
    from .console import Console
    from .http import RemoteOrigin, Server
    from .safety import Policy

    if not 0 <= args.port <= 65535:
        raise Fault("invalid_loopback_port")
    if args.parent_stdin and (args.console or not sys.stdin or sys.stdin.isatty()):
        raise Fault("dedicated_parent_pipe_required")
    if args.console and not sys.stdin.isatty():
        raise Fault("operator_terminal_required")
    console = Console() if args.console or (args.console is None and sys.stdin.isatty()) else None
    directory = args.runtime_dir or state_dir()
    # Do not pass any capability to adb or other children.
    admin = os.environ.pop("NAIWA_DESKTOP_TOKEN", None)
    agent = os.environ.pop("NAIWA_MCP_TOKEN", None)
    remote_token = os.environ.pop("NAIWA_REMOTE_TOKEN", None)
    remote = None
    if args.remote_port is not None:
        remote = RemoteOrigin(args.remote_port, remote_token or "", args.remote_host)
        if args.port == args.remote_port:
            raise Fault("remote_port_must_differ")
    elif args.remote_host is not None:
        raise Fault("remote_port_required")

    def wake_host(prompt):
        # The parent owns this one-way notification pipe. It carries no prompt
        # data or decisions. All review operations still require desktop IPC.
        if args.parent_stdin and prompt:
            os.write(sys.stdout.fileno(), b"R")

    callback = console.notify if console else wake_host if admin else None
    pool = Pool(_providers(args), notify=callback)
    for key in tuple(os.environ):
        if key.startswith("NAIWA_KEY_"):
            del os.environ[key]
    policy = Policy(blocked_apps=args.block_app, visual=_grounding(args.grounding))
    gateway = Gateway(
        pool,
        policy,
        args.audit_dir or directory / "tasks",
        approval_mode=args.approval_mode,
        approval_path=directory / "approval-mode.txt",
        disabled_tools=args.disable_tool,
    )
    server = Server(gateway, agent_token=agent, desktop_token=admin, name=args.name, remote=remote)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    try:
        address = await server.start(args.port)
        with announce(directory, address):
            print(
                f"NaiWa Phone · {address.url}/mcp · "
                f"{'offline demo' if args.demo else 'local devices'}",
                file=sys.stderr,
                flush=True,
            )
            if remote and not args.parent_stdin:
                print(f"MCP origin verified · http://127.0.0.1:{remote.port}/mcp", file=sys.stderr)
            if args.parent_stdin:
                # EOF revokes the native host. The pipe never accepts commands or approvals.
                def watch_parent():
                    try:
                        while os.read(sys.stdin.fileno(), 1):
                            pass
                    except (OSError, ValueError):
                        pass
                    try:
                        loop.call_soon_threadsafe(stop.set)
                    except RuntimeError:
                        pass  # The event loop already shut down.

                threading.Thread(target=watch_parent, daemon=True, name="naiwa-host").start()
            elif console:
                threading.Thread(
                    target=console.read,
                    args=(server.desktop, lambda: loop.call_soon_threadsafe(stop.set)),
                    daemon=True,
                    name="naiwa-console",
                ).start()
            elif not admin and gateway.approval.mode == "strict":
                print("No local approver. Review-required actions will be denied.", file=sys.stderr)
            await stop.wait()
    finally:
        await server.close()


async def _stdio(args):
    from .stdio import Bridge, run

    if args.demo:
        gateway = Gateway(Pool(_providers(args)))
        try:
            await run(Session(gateway.client(), args.name))
        finally:
            gateway.pool.close()
    else:
        remote = Bridge(args.runtime_dir or state_dir())
        try:
            await run(Session(None, args.name, proxy=remote))
        finally:
            await remote.close()


def _create(path: Path, data: bytes):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if path.read_bytes() != data:
            raise Fault("output_verification_failed")
    except Exception:
        path.unlink(missing_ok=True)
        raise


def _config(args):
    original = args.input.read_bytes() if args.input else b""
    command, prefix = source_command() if args.source else (args.command, ())
    data = inject(
        original,
        args.client,
        name=args.name,
        replace=args.replace,
        format=args.format,
        command=command,
        prefix=prefix,
    )
    if args.output:
        _create(args.output, data)
    else:
        sys.stdout.buffer.write(data)


def _pair(args):
    from .engine import AndroidProvider, qr_terminal

    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise Fault("operator_terminal_required")
    if args.connect and not args.code:
        raise Fault("use_connect_with_code")
    provider = AndroidProvider(adb=args.adb)
    if args.qr:
        result = provider.pair_qr(lambda data: print(qr_terminal(data), flush=True))
    elif args.code:
        result = provider.pair_code(
            args.code, getpass.getpass("Pairing code: "), connect=args.connect
        )
    else:
        result = provider.connect_wifi(args.connect_only)
    print(json.dumps({k: v for k, v in result.items() if k != "device"}))


def main(alias="naiwa_phone"):
    parser = _parser(alias)
    args = parser.parse_args(sys.argv[1:] or ["stdio"])
    try:
        if args.cmd == "serve":
            asyncio.run(_serve(args))
        elif args.cmd == "stdio":
            asyncio.run(_stdio(args))
        elif args.cmd == "config":
            _config(args)
        elif args.cmd == "skill":
            from importlib.resources import files

            sys.stdout.buffer.write(files("naiwa").joinpath("data", "SKILL.md").read_bytes())
        elif args.cmd == "report":
            from .audit import load_report

            _create(args.output, load_report(args.input).encode())
        elif args.cmd == "guide":
            from .engine import brand_guide

            print(json.dumps(brand_guide(args.brand), ensure_ascii=False, indent=2))
        elif args.cmd == "pair":
            _pair(args)
    except KeyboardInterrupt:
        return
    except (Fault, Conflict) as exc:
        parser.error(str(exc))
    except FileExistsError:
        parser.error("Destination already exists; no change made.")
    except Exception as exc:
        from .engine import PUBLIC_ERRORS

        parser.error(
            str(exc) if str(exc) in PUBLIC_ERRORS else "Local operation failed. Check options."
        )


def legacy():
    main("nova_phone")
