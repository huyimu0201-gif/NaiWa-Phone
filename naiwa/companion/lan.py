# SPDX-License-Identifier: Apache-2.0
"""Direct Windows LAN paths for a single foreground Companion invitation."""

from __future__ import annotations

import ctypes as c
import hashlib
import ipaddress
import os
import re
import socket
from dataclasses import dataclass

from ..contract import Fault

_LAN = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
_TUN = re.compile(r"\b(?:tun\d*|tap|vpn|clash|mihomo|wintun|wireguard|tailscale|openvpn)\b", re.I)


def private(host: str) -> bool:
    try:
        ip = ipaddress.IPv4Address(host)
    except ValueError:
        return False
    return any(ip in network for network in _LAN)


@dataclass(frozen=True)
class Adapter:
    index: int
    name: str
    host: str
    kind: int
    hardware: bool
    network: bytes
    up: bool = True
    tunnel: bool = False

    @property
    def key(self) -> str:
        return hashlib.sha256(repr(self).encode()).hexdigest()

    def public(self):
        name = "".join(ch for ch in self.name if ch.isprintable())[:64]
        return {"key": self.key, "name": name, "host": self.host, "virtual": not self.hardware}


def candidates() -> list[Adapter]:
    rows = [
        row
        for row in adapters()
        if row.up
        and row.kind in (6, 71)
        and private(row.host)
        and not row.tunnel
        and (row.hardware or not _TUN.search(row.name))
    ]
    return sorted(rows, key=lambda r: (not r.hardware, r.kind != 71, r.index, r.host))[:16]


def select(key: str, peer: str | None = None) -> Adapter:
    row = next((r for r in candidates() if r.key == key), None)
    if row is None:
        raise Fault("companion_network_changed")
    if peer is not None and (
        not private(peer) or peer == row.host or best_route(peer) != (row.index, row.host)
    ):
        raise Fault("companion_route_conflict")
    return row


# iptypes.h and netioapi.h. Keep pointer-sized fields naturally aligned on both ABIs.
_U = c.c_uint32
_P = c.c_void_p
_Q = c.c_uint64


class _Address(c.Structure):
    _fields_ = [("ptr", _P), ("size", c.c_int)]


class _Unicast(c.Structure):
    _fields_ = [
        ("alignment", _Q),
        ("next", _P),
        ("address", _Address),
        ("prefix", _U),
        ("suffix", _U),
        ("dad", _U),
    ]


class _Adapter(c.Structure):
    _fields_ = [
        ("length", _U),
        ("index", _U),
        ("next", _P),
        ("id", c.c_char_p),
        ("unicast", _P),
        ("other", _P * 4),
        ("description", c.c_wchar_p),
        ("name", c.c_wchar_p),
        ("mac", c.c_ubyte * 8),
        ("mac_length", _U),
        ("flags", _U),
        ("mtu", _U),
        ("kind", _U),
        ("status", _U),
        ("v6", _U),
        ("zones", _U * 16),
        ("prefix", _P),
        ("tx", _Q),
        ("rx", _Q),
        ("wins", _P),
        ("gateway", _P),
        ("metrics", _U * 2),
        ("luid", _Q),
        ("dhcp", _Address),
        ("compartment", _U),
        ("guid", c.c_ubyte * 16),
        ("connection", _U),
        ("tunnel", _U),
    ]


class _Interface(c.Structure):
    _fields_ = [
        ("luid", _Q),
        ("index", _U),
        ("guid", c.c_ubyte * 16),
        ("names", c.c_uint16 * 514),
        ("length", _U),
        ("addresses", c.c_ubyte * 64),
        ("mtu", _U),
        ("kind", _U),
        ("tunnel", _U),
        ("media", _U),
        ("physical", _U),
        ("access", _U),
        ("direction", _U),
        ("flags", c.c_ubyte),
        ("rest", c.c_ubyte * 512),
    ]


def adapters():
    if os.name != "nt":
        return
    api = c.WinDLL("iphlpapi")
    size = _U(16384)
    for _ in range(3):
        buf = c.create_string_buffer(size.value)
        result = api.GetAdaptersAddresses(socket.AF_INET, 0x0E, None, buf, c.byref(size))
        if result != 111:  # ERROR_BUFFER_OVERFLOW
            break
    if result:
        raise Fault("companion_network_changed")
    ptr = c.addressof(buf)
    while ptr:
        row = _Adapter.from_address(ptr)
        ptr = row.next
        if row.length < c.sizeof(_Adapter) or row.status != 1 or row.kind not in (6, 71):
            continue
        info = _Interface(index=row.index)
        if api.GetIfEntry2(c.byref(info)) or info.flags & 0xFA or info.direction != 0:
            continue
        physical = bool(info.flags & 1)
        tunnel = bool(
            row.tunnel
            or info.tunnel
            or info.access != 2
            or (not physical and _TUN.search(row.description or ""))
        )
        addr = row.unicast
        while addr:
            item = _Unicast.from_address(addr)
            addr = item.next
            if item.dad != 4 or item.address.size < 16 or not item.address.ptr:
                continue
            ip = socket.inet_ntoa(c.string_at(item.address.ptr + 4, 4))
            yield Adapter(
                row.index,
                row.name or "LAN",
                ip,
                row.kind,
                physical,
                (row.id or b"") + bytes(row.guid),
                tunnel=tunnel,
            )


class _Route(c.Structure):
    _fields_ = [("luid", _Q), ("index", _U), ("rest", c.c_ubyte * 256)]


def best_route(peer: str) -> tuple[int, str]:
    # Query without constraining the interface: a forced route would hide a TUN conflict.
    dest = c.create_string_buffer(b"\x02\x00\x00\x00" + socket.inet_aton(peer), 28)
    source = c.create_string_buffer(28)
    route = _Route()
    if c.WinDLL("iphlpapi").GetBestRoute2(None, 0, None, dest, 0, c.byref(route), source):
        raise Fault("companion_route_conflict")
    return route.index, socket.inet_ntoa(source.raw[4:8])
