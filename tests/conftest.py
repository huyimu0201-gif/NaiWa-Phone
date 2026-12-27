# SPDX-License-Identifier: Apache-2.0
"""Defense in depth for this offline suite, including on machines with paired phones."""

import ipaddress
import os
import socket
import subprocess
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    real_popen = subprocess.Popen

    def guarded_launch(args, *rest, **options):
        program = args[0] if isinstance(args, (list, tuple)) else str(args).split()[0]
        if Path(program).stem.lower() in {"adb", "scrcpy", "fastboot"} or options.get("shell"):
            raise AssertionError("Physical device commands are forbidden in this suite")
        return real_popen(args, *rest, **options)

    def guard(call):
        def local(sock, target):
            if sock.family in (socket.AF_INET, socket.AF_INET6):
                host, port = target[:2]
                if port == 5037 or (
                    host != "localhost" and not ipaddress.ip_address(host).is_loopback
                ):
                    raise AssertionError("A test attempted a non-fixture connection")
            return call(sock, target)

        return local

    for k in tuple(os.environ):
        if k.startswith(("NAIWA_", "ADB_")):
            monkeypatch.delenv(k)
    monkeypatch.setattr(subprocess, "Popen", guarded_launch)
    monkeypatch.setattr(socket.socket, "connect", guard(socket.socket.connect))
    monkeypatch.setattr(socket.socket, "connect_ex", guard(socket.socket.connect_ex))
