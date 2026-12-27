# SPDX-License-Identifier: Apache-2.0
"""Interactive ADB Wireless Debugging. Pairing material never enters process arguments."""

from __future__ import annotations

import ipaddress
import math
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from threading import Event, RLock
from typing import TYPE_CHECKING

from .adb import EngineError

if TYPE_CHECKING:
    from .registry import DeviceRegistry, Record

_PAIRING = "_adb-tls-pairing._tcp"
_CONNECT = "_adb-tls-connect._tcp"
_INSTANCE = re.compile(r"[A-Za-z0-9_.-]{1,192}")


def address(value: str) -> str:
    """Accept one numeric unicast peer, never a hostname, subnet or command."""
    if not isinstance(value, str):
        raise ValueError("invalid_wireless_address")
    match = re.fullmatch(r"(\[[a-fA-F0-9:.]+(?:%[0-9]+)?\]|[0-9.]+):([0-9]{1,5})", value)
    if not match or not 1 <= int(match[2]) <= 65535:
        raise ValueError("invalid_wireless_address")
    try:
        host = ipaddress.ip_address(match[1].strip("[]"))
    except ValueError:
        raise ValueError("invalid_wireless_address") from None
    if (
        host.is_multicast
        or host.is_loopback
        or host.is_unspecified
        or host.is_reserved
        or not host.is_private
    ):
        raise ValueError("local_wireless_peer_required")
    text = f"[{host}]" if host.version == 6 else str(host)
    return f"{text}:{int(match[2])}"


@dataclass(frozen=True, slots=True)
class Service:
    name: str = field(repr=False)
    kind: str
    endpoint: str = field(repr=False)


def services(output: str) -> set[Service]:
    result = set()
    for line in output.splitlines():
        fields = line.split()
        if len(fields) < 3:
            continue
        name, kind, endpoint = fields[:3]
        kind = kind.rstrip(".")
        if kind not in {_PAIRING, _CONNECT} or not _INSTANCE.fullmatch(name):
            continue
        try:
            result.add(Service(name, kind, address(endpoint)))
        except ValueError:
            continue
    return result


def _one(matches: set[Service]) -> Service | None:
    if len(matches) > 1:
        raise EngineError("ambiguous_wireless_service")
    return next(iter(matches), None)


def _active(cancel: Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise EngineError("pairing_cancelled")


def _pause(deadline: float, interval: float, cancel: Event | None):
    (cancel or Event()).wait(max(0, min(interval, deadline - time.monotonic())))
    _active(cancel)


class Wireless:
    """Search only for the one pairing instance or the returned GUID."""

    def __init__(self, registry: DeviceRegistry):
        self.registry = registry
        self._adb = registry.adb
        self._guids: dict[str, str] = {}
        self._lock = RLock()

    @staticmethod
    def _end(timeout: float) -> float:
        if not math.isfinite(timeout) or not 0 < timeout <= 300:
            raise ValueError("invalid_pair_timeout")
        return time.monotonic() + timeout

    def _services(self, deadline: float) -> set[Service]:
        timeout = max(0.1, min(3, deadline - time.monotonic()))
        return services(self._adb.run("mdns", "services", timeout=timeout))

    def pair_qr(
        self, show: Callable[[str], None], *, timeout: float = 90, cancel: Event | None = None
    ) -> dict:
        deadline = self._end(timeout)
        name = "naiwa-" + secrets.token_hex(5)
        password = secrets.token_urlsafe(12)
        show(f"WIFI:T:ADB;S:{name};P:{password};;")
        while time.monotonic() < deadline:
            _active(cancel)
            match = _one(
                {
                    svc
                    for svc in self._services(deadline)
                    if svc.kind == _PAIRING and svc.name == name
                }
            )
            if match:
                return self._pair(match.endpoint, password, None, deadline, cancel)
            _pause(deadline, 0.35, cancel)
        raise EngineError("qr_pairing_expired")

    def pair_code(
        self,
        address: str,
        code: str,
        *,
        connect: str | None = None,
        timeout: float = 20,
        cancel: Event | None = None,
    ) -> dict:
        if not isinstance(code, str) or not re.fullmatch("[0-9]{6}", code):
            raise ValueError("six_digit_pairing_code_required")
        return self._pair(address, code, connect, self._end(timeout), cancel)

    def _pair(
        self, target: str, code: str, connect: str | None, deadline: float, cancel: Event | None
    ) -> dict:
        target = address(target)
        host = target.rsplit(":", 1)[0]
        if connect is not None:
            connect = address(connect)
            if connect == target or connect.rsplit(":", 1)[0] != host:
                raise ValueError("separate_connect_port_on_same_phone_required")
        if time.monotonic() >= deadline:
            raise EngineError("pairing_expired")
        _active(cancel)
        result = self._adb.run(
            "pair",
            target,
            stdin=code.encode("ascii") + b"\n",
            timeout=max(0.1, min(15, deadline - time.monotonic())),
        )
        _active(cancel)
        # ADB writes the interactive prompt before the success line.
        paired = re.search(r"Successfully paired to (\S+)(?: \[guid=([^\]]+)\])?", result)
        if not paired:
            raise EngineError("pairing_failed")
        try:
            if address(paired[1]) != target:
                raise EngineError("invalid_pairing_reply")
        except ValueError:
            raise EngineError("invalid_pairing_reply") from None
        guid = paired[2] or ""
        if guid and not _INSTANCE.fullmatch(guid):
            raise EngineError("invalid_pairing_reply")
        if connect:
            return self._attach(connect, guid, deadline, cancel)
        while time.monotonic() < deadline:
            _active(cancel)
            active = self._online(None, guid) if guid else None
            if active:
                return active
            try:
                _active(cancel)
                found = self._services(deadline)
            except EngineError:
                _active(cancel)
                break
            match = _one(
                {
                    svc
                    for svc in found
                    if svc.kind == _CONNECT
                    and (svc.name == guid if guid else svc.endpoint.rsplit(":", 1)[0] == host)
                }
            )
            if match:
                return self._attach(match.endpoint, match.name, deadline, cancel)
            _pause(deadline, 0.35, cancel)
        return {"paired": True, "connected": False, "reason": "connect_address_required"}

    def _online(self, endpoint: str | None, guid: str) -> dict | None:
        self.registry.refresh()
        names = {endpoint} if endpoint else set()
        if guid:
            names.update({f"{guid}.{_CONNECT}", f"{guid}.{_CONNECT}.local"})
        record = self.registry.find_wireless(names)
        if not record:
            return None
        if record.guid and guid and record.guid != guid:
            raise EngineError("wireless_identity_changed")
        if guid:
            with self._lock:
                # An explicit stop can retire this entry after discovery.
                if self.registry.resolve(record.device).entry != record.entry:
                    raise EngineError("wireless_identity_changed")
                self._guids[record.device] = guid
        return {"paired": True, "connected": True, "device": record.device}

    def _attach(
        self, endpoint: str, guid: str, deadline: float, cancel: Event | None = None
    ) -> dict:
        if time.monotonic() >= deadline:
            raise EngineError("wireless_connection_timeout")
        _active(cancel)
        result = self._adb.run(
            "connect", endpoint, timeout=max(0.1, min(8, deadline - time.monotonic()))
        )
        if not re.search(
            r"^(?:already )?connected to " + re.escape(endpoint) + r"\s*$", result, re.MULTILINE
        ):
            raise EngineError("wireless_connection_failed")
        while time.monotonic() < deadline:
            _active(cancel)
            online = self._online(endpoint, guid)
            if online:
                return online
            _pause(deadline, 0.25, cancel)
        raise EngineError("wireless_device_offline")

    def connect_wifi(
        self, address: str, *, timeout: float = 12, cancel: Event | None = None
    ) -> dict:
        """Use the connect address shown on the Wireless debugging screen."""
        return self._manual(address, self._end(timeout), cancel)

    def _manual(self, target: str, deadline: float, cancel: Event | None) -> dict:
        endpoint = address(target)
        _active(cancel)
        try:
            match = _one(
                {
                    svc
                    for svc in self._services(deadline)
                    if svc.kind == _CONNECT and svc.endpoint == endpoint
                }
            )
        except EngineError as exc:
            if str(exc) == "ambiguous_wireless_service":
                raise
            match = None
        return self._attach(endpoint, match.name if match else "", deadline, cancel)

    def _remember(self, record: Record) -> None:
        """An existing ADB mDNS connection can outlive the interactive pairing CLI."""
        if record.guid and record.entry.state == "device":
            with self._lock:
                self._guids[record.device] = record.guid

    def reconnect(self, alias: str) -> bool:
        """Recover an observed route by GUID only, never replay input or pair again."""
        # A stop must not race a reconnect that already read the old GUID.
        # _online may register the observed GUID again under this same lock.
        with self._lock:
            guid = self._guids.get(alias)
            if not guid:
                return False
            deadline = self._end(4)
            match = _one(
                {
                    svc
                    for svc in self._services(deadline)
                    if svc.kind == _CONNECT and svc.name == guid
                }
            )
            if not match:
                return False
            result = self._attach(match.endpoint, guid, deadline)
            if result["device"] != alias:
                self._guids.pop(result["device"], None)
                raise EngineError("wireless_identity_changed")
            return True
