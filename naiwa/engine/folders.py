# SPDX-License-Identifier: Apache-2.0
"""User-authorized, bounded file transfers over one existing display's private route."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import stat
import struct
import tempfile
import time
import unicodedata
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

ROOTS = ("/sdcard/Download", "/sdcard/Pictures", "/sdcard/DCIM", "/sdcard/Documents")
MAX_FILE = 256 * 1024 * 1024
MAX_ITEMS = 4096
CHUNK = 64 * 1024
_SIZE = struct.Struct(">Q")
_SHORT = struct.Struct(">H")
_ENTRY = struct.Struct(">BQ")
_MAGIC = b"NWF1"
_LIST, _PUSH, _PULL = 1, 2, 3


class DirectoryFull(ValueError):
    pass


class FileSizeLimit(ValueError):
    pass


def portable_name(value: str) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value.encode()) <= 180
        or value != value.strip()
        or value.startswith(".")
        or value.endswith(".")
        or unicodedata.normalize("NFKC", value) != value
        or any(
            unicodedata.category(c).startswith("C") or c in '\\/:*?"<>|\u2028\u2029' for c in value
        )
        or re.fullmatch(
            r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])",
            value.split(".", 1)[0].rstrip(),
            flags=re.IGNORECASE,
        )
    ):
        raise ValueError("invalid shared filename")
    return value


def directory(value: str) -> str:
    """Reject ambiguous spellings instead of resolving the request to a different path."""
    if type(value) is not str or len(value.encode()) > 1024:
        raise ValueError("invalid directory")
    parts = value.split("/")
    if len(parts) > 19 or "/".join(parts[:3]) not in ROOTS:
        raise ValueError("invalid directory")
    for part in parts[3:]:
        if portable_name(part).casefold() == "android":
            raise ValueError("invalid directory")
    return value


def numbered(name: str, counter: int) -> str:
    if counter == 0:
        return portable_name(name)
    suffix = Path(name).suffix
    stem = name.removesuffix(suffix)
    tail = f" ({counter}){suffix}"
    if len(tail.encode()) >= 180:
        stem, tail = name, f" ({counter})"
    while len((stem + tail).encode()) > 180:
        stem = stem[:-1]
    return portable_name(stem.rstrip() + tail)


def _safe_file(item: os.stat_result) -> bool:
    return stat.S_ISREG(item.st_mode) and not (
        getattr(item, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _size(value: int) -> int:
    if not 1 <= value <= MAX_FILE:
        raise FileSizeLimit("invalid directory transfer size")
    return value


def _live(check: Callable[[], bool]) -> None:
    if check() is not True:
        raise PermissionError("transfer cancelled")


@contextmanager
def local_source(path: Path, original: os.stat_result | None = None):
    """Pin the exact ordinary file first, then reject a change before sending a commit."""
    portable_name(path.name)
    original = path.lstat() if original is None else original
    if not _safe_file(original):
        raise ValueError("invalid file")
    size = _size(original.st_size)
    with path.open("rb") as stream:
        actual = os.fstat(stream.fileno())
        if (
            not os.path.samestat(original, actual)
            or not _safe_file(actual)
            or actual.st_size != size
            or actual.st_mtime_ns != original.st_mtime_ns
        ):
            raise ValueError("file changed")
        yield stream, size
        final = os.fstat(stream.fileno())
        if stream.read(1) or final.st_size != size or final.st_mtime_ns != original.st_mtime_ns:
            raise ValueError("file changed")


def publish_new(temp: Path, destination: Path, live: Callable[[], bool]) -> str:
    """No overwrite even if another writer wins immediately after the folder was shown."""
    for index in range(1000):
        candidate = destination.with_name(numbered(destination.name, index))
        _live(live)
        try:
            if os.name == "nt":
                # Windows rename is atomic and fails if the target exists, including on exFAT.
                os.rename(temp, candidate)
            else:
                os.link(temp, candidate)
        except FileExistsError:
            continue
        return candidate.name
    raise FileExistsError("too many conflicts")


def _string(value: str) -> bytes:
    raw = value.encode()
    return _SHORT.pack(len(raw)) + raw


def _read(sock, size: int, deadline: float) -> bytes:
    if not 1 <= size <= CHUNK:
        raise ValueError("bad field length")
    data = bytearray(size)
    remaining = memoryview(data)
    while remaining:
        sock.settimeout(_timeout(deadline))
        used = sock.recv_into(remaining)
        if not used:
            raise ConnectionError("incomplete directory operation")
        remaining = remaining[used:]
    return bytes(data)


def _name(sock, deadline: float) -> str:
    length = _SHORT.unpack(_read(sock, 2, deadline))[0]
    if not 1 <= length <= 180:
        raise ValueError("invalid filename length")
    return portable_name(_read(sock, length, deadline).decode())


def _timeout(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("transfer timed out")
    return min(remaining, 30)


class DirectoryClient:
    """One socket per request. File data never shares the video or input channel."""

    def __init__(self, connect, live: Callable[[], bool]):
        self._connect = connect
        self._live = live

    @contextmanager
    def _request(self, op: int, folder: str, payload: bytes = b""):
        body = _MAGIC + bytes((op,)) + _string(directory(folder)) + payload
        _live(self._live)
        deadline = time.monotonic() + (30 if op == _LIST else 150)
        with self._connect(deadline) as channel:
            _live(self._live)
            channel.settimeout(_timeout(deadline))
            channel.sendall(body)
            status = _read(channel, 1, deadline)
            if status == b"\0":
                raise PermissionError("folder not authorized")
            if status == b"\2":
                raise FileSizeLimit("invalid folder transfer size")
            if status == b"\3":
                raise DirectoryFull("directory too large")
            if status != b"\1":
                raise ConnectionError("unexpected folder response")
            _live(self._live)
            yield channel, deadline

    def listing(self, folder: str) -> list[dict]:
        with self._request(_LIST, folder) as (channel, deadline):
            count = _SHORT.unpack(_read(channel, 2, deadline))[0]
            if count > MAX_ITEMS:
                raise DirectoryFull("directory too large")
            seen, rows = set(), []
            for _ in range(count):
                _live(self._live)
                name = _name(channel, deadline)
                kind, size = _ENTRY.unpack(_read(channel, _ENTRY.size, deadline))
                if name in seen or kind not in (0, 1) or size >= 2**53 or (kind and size):
                    raise ValueError("invalid directory entry")
                if kind:
                    directory(folder + "/" + name)
                rows.append({"name": name, "dir": bool(kind), "size": size})
                seen.add(name)
        _live(self._live)
        return sorted(rows, key=lambda row: (not row["dir"], row["name"].casefold()))

    def push(self, folder: str, path: Path) -> dict:
        # The receiver stores uncommitted bytes in an unlinked temporary file. It cannot
        # publish until it has the final digest. The source path never crosses this boundary.
        name = portable_name(path.name)
        original = path.lstat()
        if not _safe_file(original):
            raise ValueError("invalid file")
        size = _size(original.st_size)
        digest = hashlib.sha256()
        with self._request(_PUSH, folder, _string(name) + _SIZE.pack(size)) as (channel, deadline):
            with local_source(path, original) as (source, length):
                while length:
                    _live(self._live)
                    block = source.read(min(CHUNK, length))
                    if not block:
                        raise ValueError("truncated source")
                    digest.update(block)
                    channel.settimeout(_timeout(deadline))
                    channel.sendall(block)
                    length -= len(block)
            _live(self._live)
            channel.settimeout(_timeout(deadline))
            channel.sendall(digest.digest())
            if _read(channel, 1, deadline) != b"\1":
                raise ConnectionError("publication unconfirmed")
            saved = _name(channel, deadline)
            if not hmac.compare_digest(_read(channel, 32, deadline), digest.digest()):
                raise ConnectionError("publication unconfirmed")
            return {"bytes": size, "name": saved}

    def pull(self, folder: str, name: str, path: Path) -> dict:
        payload = _string(portable_name(name))
        with self._request(_PULL, folder, payload) as (channel, deadline):
            size = _size(_SIZE.unpack(_read(channel, _SIZE.size, deadline))[0])
            digest = hashlib.sha256()
            with tempfile.TemporaryDirectory(dir=path.parent) as scratch:
                tmp = Path(scratch) / "part"
                with tmp.open("xb") as target:
                    remaining = size
                    while remaining:
                        _live(self._live)
                        block = _read(channel, min(remaining, CHUNK), deadline)
                        digest.update(block)
                        target.write(block)
                        remaining -= len(block)
                    if not hmac.compare_digest(_read(channel, 32, deadline), digest.digest()):
                        raise ConnectionError("file checksum mismatch")
                    target.flush()
                    os.fsync(target.fileno())
                return {"bytes": size, "name": publish_new(tmp, path, self._live)}
