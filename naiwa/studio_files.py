# SPDX-License-Identifier: Apache-2.0
"""Native selections, scoped folder transfers and the compatible single-use file grant."""

from __future__ import annotations

import os
import stat
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from .companion import CompanionProvider
from .companion.files import publish_local, read_local
from .contract import Fault
from .demo import DemoProvider
from .engine import AndroidProvider, EngineError
from .engine.folders import (
    CHUNK,
    MAX_FILE,
    ROOTS,
    DirectoryClient,
    DirectoryFull,
    FileSizeLimit,
    directory,
    local_source,
    numbered,
    portable_name,
    publish_new,
)
from .pool import Surface


def _path(value: str, push: bool, *, rename: bool = False) -> Path:
    path = Path(value)
    if (
        not path.is_absolute()
        or path.drive.startswith("\\\\")
        or ".." in path.parts
        or (os.name == "nt" and any(p.endswith((" ", ".")) or ":" in p for p in path.parts[1:]))
    ):
        raise Fault("invalid_file")
    portable_name(path.name)
    for parent in reversed(path.parents):
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise Fault("invalid_file")
    if push or (rename and os.path.lexists(path)):
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise Fault("invalid_file")
    elif path.is_symlink() or path.exists():
        raise Fault("destination_exists")
    return path


class _DemoDirectory:
    """Bounded, short-lived local fixture. No device calls or desktop path in metadata."""

    def __init__(self, surface):
        self.stamp = _stamp(surface)
        self.expires = time.monotonic() + 90
        self.used = 0
        self.files: dict[str, dict[str, bytes | bytearray]] = {
            folder: {} for root in ROOTS for folder in (root, root + "/示例")
        }
        self.files[ROOTS[0]]["NaiWa 说明.txt"] = "这是一份离线演示文件。\n".encode()

    def listing(self, folder):
        if folder not in self.files:
            raise Fault("directory_unavailable")
        rows = [{"name": "示例", "dir": True, "size": 0}] if folder in ROOTS else []
        return rows + [
            {"name": name, "dir": False, "size": len(value)}
            for name, value in sorted(self.files[folder].items())
        ]

    def available_name(self, folder, original):
        if folder not in self.files:
            raise Fault("directory_unavailable")
        dest = self.files[folder]
        if len(dest) >= 256:
            raise Fault("demo_storage_full")
        for index in range(1000):
            name = numbered(original, index)
            if name not in dest and folder + "/" + name not in self.files:
                return name
        raise FileExistsError

    def pull(self, folder, name, path, live):
        if name not in self.files.get(folder, {}):
            raise Fault("file_unavailable")
        data = self.files[folder][name]
        with tempfile.TemporaryDirectory(dir=path.parent) as scratch:
            temporary = Path(scratch) / "part"
            with temporary.open("xb") as output:
                view = memoryview(data)
                for pos in range(0, len(data), CHUNK):
                    if not live():
                        raise Fault("transfer_cancelled")
                    output.write(view[pos : pos + CHUNK])
                output.flush()
                os.fsync(output.fileno())
            return {"bytes": len(data), "name": publish_new(temporary, path, live)}


class Transfers:
    def __init__(self):
        self._lock = threading.Lock()
        self._busy: dict[Surface, tuple[threading.Event, bool]] = {}
        self._directories: dict[Surface, _DemoDirectory] = {}
        self._reserved = 0
        self._demo: tuple[Surface, tuple, float, bytes] | None = None

    @contextmanager
    def reserve(self, surface: Surface, *, scoped: bool):
        """A wireless stop and a file operation cannot cross on the same surface."""
        cancelled = threading.Event()
        with self._lock:
            if surface in self._busy:
                raise Fault("transfer_busy")
            self._busy[surface] = cancelled, scoped
        try:
            yield cancelled
        finally:
            with self._lock:
                self._busy.pop(surface)

    def invalidate(self, surface: Surface | None = None, *, single_only=False):
        with self._lock:
            if surface is None or (self._demo and self._demo[0] is surface):
                self._demo = None
            if not single_only:
                if surface is None:
                    self._directories.clear()
                else:
                    self._directories.pop(surface, None)
            for item, (event, scoped) in self._busy.items():
                if (surface is None or item is surface) and not (scoped and single_only):
                    event.set()

    def sweep(self):
        with self._lock:
            for item, folder in tuple(self._directories.items()):
                if (
                    not item.online()
                    or _stamp(item) != folder.stamp
                    or (item not in self._busy and time.monotonic() >= folder.expires)
                ):
                    del self._directories[item]
            if self._demo:
                item, stamp, expires, _ = self._demo
                if not item.online() or _stamp(item) != stamp or time.monotonic() >= expires:
                    self._demo = None

    def _loopback(self, surface, push, path, live):
        stamp = _stamp(surface)
        if push:
            data = read_local(path)
            with self._lock:
                if not live():
                    raise Fault("transfer_cancelled")
                if self._demo:
                    raise Fault("shared_file_pending")
                self._demo = (surface, stamp, time.monotonic() + 90, data)
            return len(data)
        with self._lock:
            if not self._demo or self._demo[:2] != (surface, stamp):
                raise Fault("no_shared_file")
            _, _, _, data = self._demo
            self._demo = None
        return publish_local(path, data, live)

    def _push_demo(self, files, folder, path, live):
        # Share one memory budget across all demo devices, including concurrent reads.
        reservation = 0
        try:
            with local_source(path) as (source, size):
                with self._lock:
                    name = files.available_name(folder, path.name)
                    used = sum(d.used for d in self._directories.values())
                    if used + self._reserved + size > MAX_FILE:
                        raise Fault("demo_storage_full")
                    self._reserved += size
                    reservation = size
                content = bytearray(size)
                pending = memoryview(content)
                while pending:
                    if not live():
                        raise Fault("transfer_cancelled")
                    read = source.readinto(pending[:CHUNK])
                    if not read:
                        raise Fault("invalid_file")
                    pending = pending[read:]
            with self._lock:
                if not live():
                    raise Fault("transfer_cancelled")
                files.files[folder][name] = content
                files.used += size
                self._reserved -= reservation
                reservation = 0
            return {"bytes": size, "name": name}
        finally:
            if reservation:
                with self._lock:
                    self._reserved -= reservation

    def _directory(self, surface, data, live):
        try:
            folder = directory(data["directory"])
        except ValueError:
            raise Fault("directory_not_allowed") from None
        op = data["op"]
        if op == "file_pull":
            portable_name(data.get("name"))
        if isinstance(surface.target.provider, DemoProvider):
            with self._lock:
                if not live():
                    raise Fault("transfer_cancelled")
                files = self._directories.get(surface)
                if files is None:
                    files = self._directories[surface] = _DemoDirectory(surface)
                files.expires = time.monotonic() + 90
        else:
            endpoint = surface.endpoint
            if endpoint is None or not live():
                raise Fault("transfer_cancelled")
            files = DirectoryClient(endpoint.folder_connection, live)
        if op == "file_list":
            entries = files.listing(folder)
            if not live():
                raise Fault("transfer_cancelled")
            return {"entries": entries}
        path = _path(data["path"], op == "file_push", rename=True)
        if op == "file_push":
            if isinstance(files, _DemoDirectory):
                return self._push_demo(files, folder, path, live)
            return files.push(folder, path)
        if isinstance(files, _DemoDirectory):
            return files.pull(folder, data["name"], path, live)
        return files.pull(folder, data["name"], path)

    def run(self, surface: Surface, data: dict, current) -> dict:
        # No device I/O lock is held during the potentially slow file operation.
        provider = surface.target.provider
        scoped = "directory" in data
        if "name" in data and not scoped:
            raise Fault("invalid_file")
        if not isinstance(provider, (CompanionProvider, DemoProvider)) and not (
            scoped and isinstance(provider, AndroidProvider)
        ):
            raise Fault("companion_required")
        self.sweep()
        try:
            with self.reserve(surface, scoped=scoped) as cancelled:

                def live():
                    return not cancelled.is_set() and current()

                if not live():
                    raise Fault("transfer_cancelled")
                if scoped:
                    return self._directory(surface, data, live)
                push = data["op"] == "file_push"
                path = _path(data["path"], push)
                if isinstance(provider, DemoProvider):
                    size = self._loopback(surface, push, path, live)
                else:
                    files = provider.files(surface.target.device)
                    size = files.push(path, live=live) if push else files.pull(path, live=live)
                return {"bytes": size}
        except FileExistsError:
            raise Fault("destination_exists") from None
        except PermissionError:
            raise Fault("file_permission_required" if live() else "transfer_cancelled") from None
        except DirectoryFull:
            raise Fault("directory_too_large") from None
        except FileSizeLimit:
            raise Fault("file_size_limit") from None
        except ValueError:
            raise Fault("invalid_file") from None
        except (OSError, EngineError, EOFError):
            raise Fault("transfer_outcome_unknown") from None


def _stamp(surface: Surface):
    return (
        surface.device.gate.epoch,
        surface.device.occupancy,
        surface.video.stream,
        surface.video.generation,
    )
