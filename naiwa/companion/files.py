# SPDX-License-Identifier: Apache-2.0
"""Compatibility single-file grants. Scoped directories use the separate folder channel."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import tempfile
import time
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

from ..engine.folders import CHUNK, local_source, portable_name
from .transport import MAX_FILE, Peer, integer, read_exact, receive, remaining, request

Live = Callable[[], bool] | None


def _check(live: Live) -> None:
    if live is not None and not live():
        raise PermissionError("transfer cancelled")


def read_local(source: Path) -> bytes:
    """Only the legacy in-memory demonstration retains a complete file."""
    with local_source(source) as (handle, size):
        payload = handle.read(integer(size, 1, MAX_FILE))
        if len(payload) != size:
            raise ValueError("source changed")
    return payload


@contextmanager
def _sink(destination: Path, live: Live):
    """Publish only verified, fully written content. A conflicting destination wins."""
    _check(live)
    with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
        tmp = Path(folder) / "payload"
        with tmp.open("xb") as stream:
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
        _check(live)
        os.link(tmp, destination)


def publish_local(destination: Path, payload: bytes, live: Live) -> int:
    with _sink(destination, live) as stream:
        stream.write(payload)
    return len(payload)


def _blocks(handle, size: int, live: Live):
    while size:
        _check(live)
        block = handle.read(min(CHUNK, size))
        if not block:
            raise ValueError("source changed")
        yield block
        size -= len(block)


class FileShare:
    """Each transfer consumes a grant made by a person in the Android app."""

    def __init__(self, peer: Peer):
        self._peer = peer

    def push(self, source: Path, *, live: Live = None) -> int:
        source = Path(source)
        _check(live)
        with local_source(source) as (handle, size):
            integer(size, 1, MAX_FILE)
            digest = hashlib.sha256()
            for block in _blocks(handle, size, live):
                digest.update(block)
            checksum = digest.hexdigest()
            handle.seek(0)
            deadline = time.monotonic() + 30
            _check(live)
            with self._peer.connect(min(deadline, time.monotonic() + 4)) as sock:
                _check(live)
                ready = request(
                    sock, 1, "put", deadline, name=source.name, size=size, sha256=checksum
                )
                if ready.get("ready") is not True:
                    raise PermissionError("enable a single incoming transfer on the phone")
                for block in _blocks(handle, size, live):
                    sock.settimeout(remaining(deadline))
                    sock.sendall(block)
                result = receive(sock, 1, deadline)
                if result.get("sha256") != checksum or result.get("saved") is not True:
                    raise ConnectionError("transfer unconfirmed, do not retry automatically")
        return size

    def pull(self, destination: Path, *, live: Live = None) -> int:
        destination = Path(destination)
        _check(live)
        portable_name(destination.name)
        if destination.exists() or destination.is_symlink():
            raise FileExistsError("choose an unused destination")
        deadline = time.monotonic() + 30
        with self._peer.connect(min(deadline, time.monotonic() + 4)) as sock:
            _check(live)
            result = request(sock, 1, "get", deadline)
            size = integer(result.get("size"), 1, MAX_FILE)
            digest = result.get("sha256")
            if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
                raise ConnectionError("invalid transfer header")
            received = hashlib.sha256()
            left = size
            with _sink(destination, live) as stream:
                while left:
                    _check(live)
                    block = read_exact(sock, min(CHUNK, left), deadline)
                    received.update(block)
                    stream.write(block)
                    left -= len(block)
                if not hmac.compare_digest(received.hexdigest(), digest):
                    raise ConnectionError("incomplete transfer")
            return size
