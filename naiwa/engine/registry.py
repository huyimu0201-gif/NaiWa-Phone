# SPDX-License-Identifier: Apache-2.0
"""Bounded discovery, route aliases and per-display geometry."""

from __future__ import annotations

import hashlib
import re
import secrets
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from functools import partial
from threading import Lock

from .adb import Adb, Device, EngineError, Transport, parse_devices
from .pairing import Service, address, services

# Only the selected platform properties are read. Do not dump arbitrary device settings.
_METADATA = (
    "for k in ro.product.manufacturer ro.product.brand ro.build.version.sdk ro.serialno "
    "ro.mi.os.version.name ro.miui.ui.version.name ro.build.version.oplusrom "
    "ro.build.version.opporom ro.vivo.os.version ro.build.version.oneui "
    "service.adb.tls.port service.adb.tcp.port "
    'persist.security.adbinput; do echo "$k=$(getprop "$k")"; done; wm size; wm density'
)
_MDNS = re.compile(r"([a-zA-Z0-9_.-]+)\._adb-tls-connect\._tcp(?:\.local)?\.?")


def _wireless_identity(
    serial: str, props: dict[str, str], advertised: set[Service]
) -> tuple[bool, str]:
    if match := _MDNS.fullmatch(serial):
        return True, match[1]
    try:
        endpoint = address(serial)
    except ValueError:
        return False, ""
    port = endpoint.rsplit(":", 1)[1]
    if props.get("service.adb.tcp.port") == port:
        return False, ""
    names = {
        service.name
        for service in advertised
        if service.kind == "_adb-tls-connect._tcp" and service.endpoint == endpoint
    }
    if len(names) > 1:
        return False, ""
    advertised_port = props.get("service.adb.tls.port", "")
    if advertised_port and advertised_port != port:
        return False, ""
    return bool(names or advertised_port == port), next(iter(names), "")


@dataclass(frozen=True, slots=True)
class Geometry:
    width: int
    height: int
    density: int

    def __post_init__(self) -> None:
        if not (
            1 <= self.width <= 16384 and 1 <= self.height <= 16384 and 1 <= self.density <= 4096
        ):
            raise ValueError("invalid_display_geometry")

    def spec(self) -> str:
        return f"{self.width}x{self.height}/{self.density}"


def parse_geometry(raw: str) -> Geometry:
    """An Android display override, if present, supersedes the physical default."""
    sizes, densities = {}, {}
    for line in raw.splitlines():
        size = re.fullmatch(r"(Physical|Override) size:\s*(\d{1,5})x(\d{1,5})", line.strip())
        dpi = re.fullmatch(r"(Physical|Override) density:\s*(\d{1,4})", line.strip())
        if size:
            sizes[size[1]] = (int(size[2]), int(size[3]))
        elif dpi:
            densities[dpi[1]] = int(dpi[2])
    size = sizes.get("Override", sizes.get("Physical"))
    density = densities.get("Override", densities.get("Physical"))
    if not size or not density:
        raise ValueError("display_geometry_unavailable")
    return Geometry(*size, density)


def brand_for(props: dict[str, str]) -> str:
    """Return only trusted strings, never show raw OEM-supplied text to the agent."""
    vendors = {
        props.get("ro.product.manufacturer", "").casefold(),
        props.get("ro.product.brand", "").casefold(),
    }
    if (
        props.get("ro.mi.os.version.name")
        or props.get("ro.miui.ui.version.name")
        or vendors & {"xiaomi", "redmi", "poco", "blackshark"}
    ):
        return "xiaomi"
    if (
        props.get("ro.build.version.oplusrom")
        or props.get("ro.build.version.opporom")
        or vendors & {"oppo", "oneplus", "realme", "oplus"}
    ):
        return "oplus"
    if props.get("ro.vivo.os.version") or vendors & {"vivo", "iqoo"}:
        return "vivo"
    if "honor" in vendors:
        return "honor"
    if "huawei" in vendors:
        return "huawei"
    if "samsung" in vendors or props.get("ro.build.version.oneui"):
        return "samsung"
    if vendors & {"google", "pixel"}:
        return "pixel"
    return "generic"


@dataclass(frozen=True, slots=True)
class Record:
    entry: Transport = field(repr=False)
    device: str
    physical: str
    brand: str
    api: int | None
    geometry: Geometry | None
    input_enabled: bool | None = None
    guid: str = field(default="", repr=False)

    def public(self) -> dict:
        return {
            "device": self.device,
            "physical": self.physical,
            "state": self.entry.state,
            "route": self.entry.route,
            "brand": self.brand,
            "api": self.api,
        }


class DeviceRegistry:
    """A route has one opaque alias. The physical alias lets the gateway share one lease."""

    def __init__(self, adb: Adb | None = None):
        self.adb = adb or Adb()
        self._key = secrets.token_bytes(32)
        self._records: dict[str, Record] = {}
        self._lock = Lock()

    def _alias(self, kind: str, value: str) -> str:
        digest = hashlib.blake2s(
            f"{kind}\0{value}".encode(), digest_size=10, key=self._key
        ).hexdigest()
        return f"{kind}-{digest}"

    def _inspect(
        self, entry: Transport, *, advertised: set[Service], peer: str | None = None
    ) -> Record:
        raw = ""
        if entry.state == "device":
            try:
                raw = Device(self.adb, entry).shell(_METADATA, timeout=4.0)
            except EngineError:
                pass
        props = dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)
        try:
            geometry = parse_geometry(raw)
        except ValueError:
            geometry = None
        sdk = props.get("ro.build.version.sdk", "")
        api = int(sdk) if re.fullmatch(r"\d{1,3}", sdk, re.ASCII) else None
        guid = ""
        if entry.route == "wifi" and entry.state == "device":
            eligible, guid = _wireless_identity(peer or entry.serial, props, advertised)
            if not eligible or not api or api < 30:
                entry = replace(entry, state="unverified_wireless")
        hardware = props.get("ro.serialno", "")
        if (
            not re.fullmatch(r"[0-9A-Za-z_.-]{2,128}", hardware)
            or hardware.lower() in {"unknown", "none", "null"}
            or len(set(hardware)) < 2
        ):
            # An IP address may be reassigned. Do not carry an unverified Wi-Fi
            # alias across a disconnected transport, even if the address matches.
            hardware = entry.serial
            if entry.route == "wifi":
                hardware += ":" + str(entry.transport_id)
        physical = self._alias("phone", hardware)
        alias = self._alias(entry.route, physical)
        return Record(
            entry,
            alias,
            physical,
            brand_for(props),
            api,
            geometry,
            {"0": False, "1": True}.get(props.get("persist.security.adbinput", "")),
            guid,
        )

    def refresh(self) -> list[dict]:
        """Take a coherent inventory and allow each device to probe in parallel."""
        with self._lock:
            self._records = {}
            entries = parse_devices(self.adb.run("devices", "-l"))
            if not entries:
                return []
            advertised: set[Service] = set()
            if any(e.route == "wifi" and e.state == "device" and ":" in e.serial for e in entries):
                try:
                    advertised = services(self.adb.run("mdns", "services", timeout=1.0))
                except EngineError:
                    pass
            inspect = partial(self._inspect, advertised=advertised)
            if len(entries) == 1:
                records = [inspect(entries[0])]
            else:
                with ThreadPoolExecutor(max_workers=8, thread_name_prefix="naiwa-probe") as pool:
                    records = list(pool.map(inspect, entries))
            current: dict[str, Record] = {}
            for record in records:
                old = current.get(record.device)
                if old is not None:
                    # Merge a GUID and an address only with the same observed identity.
                    if old.entry.state == "device" and record.entry.state == "device":
                        if old.guid and old.guid == record.guid:
                            if _MDNS.fullmatch(old.entry.serial):
                                continue
                        else:
                            # Quarantine this route without hiding unrelated devices.
                            current[record.device] = replace(
                                old, entry=replace(old.entry, state="ambiguous_transport")
                            )
                            continue
                    if record.entry.state != "device" or old.entry.state == "ambiguous_transport":
                        continue
                current[record.device] = record
            self._records = current
            return [record.public() for record in current.values()]

    def resolve(self, alias: str) -> Record:
        with self._lock:
            record = self._records.get(alias)
        if record is None:
            raise EngineError("device_not_found")
        return record

    def _inventory(self) -> set[Transport]:
        # Display discovery may skip malformed rows, but a destructive operation
        # needs a complete list. An empty reply is not proof of disconnection.
        raw = self.adb.run("devices", "-l", timeout=1.5)
        lines = [line.strip() for line in raw.splitlines() if line.strip()]
        if not lines or lines[0] != "List of devices attached":
            raise EngineError("wireless_stop_unverified")
        entries = parse_devices(raw)
        if len(entries) != len(lines) - 1 or len({e.serial for e in entries}) != len(entries):
            raise EngineError("wireless_stop_unverified")
        return set(entries)

    def _check_stop(self, bound: Record) -> set[Transport]:
        entry = bound.entry
        if entry.route != "wifi" or entry.state != "device" or not entry.transport_id:
            raise EngineError("wireless_stop_unverified")
        cached = self._records.get(bound.device)
        if not cached or cached.entry != entry or cached.physical != bound.physical:
            raise EngineError("wireless_stop_unverified")
        entries = self._inventory()
        # The public discovery list merges equivalent mDNS/address rows. Never
        # infer a unique connection from that merged view or probe another phone.
        unrelated = {
            r.entry
            for r in self._records.values()
            if r.physical != bound.physical
            and r.entry.state == "device"
            and (not bound.guid or r.guid != bound.guid)
        }
        if entry not in entries or any(
            e.route == "wifi" and e != entry and e not in unrelated for e in entries
        ):
            raise EngineError("wireless_stop_unverified")
        try:
            announced = services(self.adb.run("mdns", "services", timeout=1.0))
        except EngineError:
            announced = set()
        peers = {
            s.endpoint
            for s in announced
            if s.kind == "_adb-tls-connect._tcp" and s.name == bound.guid
        }
        if match := _MDNS.fullmatch(entry.serial):
            if match[1] != bound.guid or not bound.guid[0].isalnum() or len(peers) != 1:
                raise EngineError("wireless_stop_unverified")
            peer = next(iter(peers))
            if any(e.serial in (peer, entry.serial + ":5555") for e in entries):
                raise EngineError("wireless_stop_unverified")
        else:
            peer = address(entry.serial)
            if peer != entry.serial or (bound.guid and peers != {peer}):
                raise EngineError("wireless_stop_unverified")
        # Verify identity and Android TLS port using only the original -t ID.
        fresh = self._inspect(entry, advertised=announced, peer=peer)
        if (
            fresh.entry != entry
            or fresh.device != bound.device
            or fresh.physical != bound.physical
            or fresh.guid != bound.guid
        ):
            raise EngineError("wireless_stop_unverified")
        return entries

    def _stop_wireless(
        self, bound: Record, prepare: Callable[[], None], commit: Callable[[], None]
    ) -> None:
        with self._lock:
            try:
                entries = self._check_stop(bound)
                prepare()
                if self._inventory() != entries:
                    raise EngineError("wireless_stop_unverified")
                commit()
            except (EngineError, ValueError, OSError):
                raise EngineError("wireless_stop_unverified") from None
            # Always pass the exact nonempty serial. Translating an mDNS serial
            # to its IP, omitting a port, or retrying could select a different link.
            del self._records[bound.device]
            serial = bound.entry.serial
            try:
                reply = self.adb.run("disconnect", serial, timeout=2.0)
                if reply.strip() != "disconnected " + serial:
                    raise EngineError("wireless_stop_unknown")
                if self._inventory() != entries - {bound.entry}:
                    raise EngineError("wireless_stop_unknown")
            except (EngineError, ValueError, OSError):
                raise EngineError("wireless_stop_unknown") from None

    def find_wireless(self, serials: set[str]) -> Record | None:
        with self._lock:
            matches = [
                record
                for record in self._records.values()
                if record.entry.route == "wifi"
                and record.entry.state == "device"
                and record.entry.serial.rstrip(".") in serials
            ]
            if not matches and any(
                record.entry.state == "unverified_wireless"
                and record.entry.serial.rstrip(".") in serials
                for record in self._records.values()
            ):
                raise EngineError("wireless_debugging_not_verified")
        if len(matches) > 1:
            raise EngineError("ambiguous_wireless_device")
        return matches[0] if matches else None
