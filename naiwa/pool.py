# SPDX-License-Identifier: Apache-2.0
"""Device ownership shared by all transports. Only a reader may adopt a new generation."""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Protocol

from .contract import Fault
from .safety import ApprovalGate, InputHistory, SafetyError
from .video import VideoHub

if TYPE_CHECKING:
    from .studio_touch import Contact, TouchReceipt


class Endpoint(Protocol):
    display: int
    width: int
    height: int

    def alive(self) -> bool: ...
    def snapshot(self) -> dict: ...
    def wait_change(self, since: int, timeout: float) -> bool: ...
    def packages(self, query: str) -> list[str]: ...
    def applications(self, query: str, *, refresh: bool = False) -> list[dict]: ...
    def dispatch(self, op: str, args: dict) -> dict: ...
    def close(self) -> None: ...


class Provider(Protocol):
    def list_devices(self) -> list[dict]: ...
    def checkup(self, device: str, virtual: bool) -> dict: ...
    def open(
        self, device: str, virtual: bool, profile: str, codec: str, fps: int, video: VideoHub
    ) -> Endpoint: ...


@dataclass(frozen=True, slots=True)
class Target:
    device: str
    physical: str
    route: str
    provider: Provider
    virtual: bool
    profile: str
    codec: str
    fps: int
    brand: str = field(default="generic", compare=False)


class LocalReview:
    """One prompt, its private proof and the dispatch thread's acknowledgement."""

    def __init__(self, fields: dict, current: Callable[[bool], bool]):
        self.fields = fields
        self.current = current
        self.worker = threading.get_ident()
        self.ready = threading.Event()
        self.failure: str | None = "expired_review"


class Device:
    """A single revision and approval gate cover both displays and all client roles."""

    def __init__(self, notify, timeout):
        self.io = threading.RLock()
        self.writer = threading.Lock()
        self.gate = ApprovalGate(push=notify, timeout=timeout)
        self.history = InputHistory()
        self.revision = 0
        self.surfaces: dict[bool, Surface] = {}
        self.review: LocalReview | None = None
        # Actual leases, independent of presentation (lanes can linger for 6 s).
        # A lease on either display reserves the whole physical device.
        # Never wait for io under ownership. A running gesture holds io and
        # must see an intervening human's revocation before it emits UP.
        self.ownership = threading.RLock()
        self.agents: set[tuple[str, bool]] = set()
        self.occupancy = 0
        self.installing = False
        self._departures = 0
        self.contact: Contact | None = None
        self.after_touch: TouchReceipt | None = None
        self.recent_contacts: deque[str] = deque(maxlen=256)

    @property
    def manual(self) -> bool:
        return self.gate.taken_over or not self.agents

    @property
    def desktop_epoch(self) -> int:
        # A first Agent must still be interruptible from an idle frame. Retire
        # that frame when the last Agent leaves, even if no handoff took place.
        # MCP leases and approval tickets exclusively use the gate's own epoch.
        return self.gate.epoch + self._departures

    def control_snapshot(self) -> dict:
        with self.ownership:
            return {
                "human": self.gate.taken_over,
                "busy": bool(self.agents),
                "epoch": self.desktop_epoch,
                "takeover_seq": self.gate.takeover_seq,
            }

    def cancel_touch(self):
        """Under io. Every display on this physical device shares the same writer."""
        self.after_touch = None
        contact, self.contact = self.contact, None
        if contact:
            contact.cancel()

    def interrupt_touch(self, matches: Callable[[Contact | TouchReceipt], bool]):
        """Cancel without waiting on a stalled observation. UP may be in flight."""
        contact = self.contact
        if (receipt := self.after_touch) and matches(receipt):
            receipt.cancel()
        if contact and matches(contact):
            contact.cancel()
            with self.io:
                if self.contact is contact:
                    self.cancel_touch()
                elif (receipt := self.after_touch) and receipt.key == contact.key:
                    self.after_touch = None

    def transfer(
        self,
        take: bool,
        epoch: int | None = None,
        *,
        takeover_seq: int | None = None,
        connected: Callable[[], bool] = lambda: True,
    ) -> tuple[bool, dict]:
        # Never hold ownership while waiting for io, a wire CANCEL or a read.
        # Capture only the old contact: cleanup must not cancel a later press.
        with self.ownership:
            if take:
                changed = not self.gate.taken_over
                self.gate.takeover(epoch)
                control = self.control_snapshot()
            else:
                try:
                    self.gate.check_resume(takeover_seq)
                except SafetyError as exc:
                    raise Fault(exc.code) from None
            contact = self.contact
            if receipt := self.after_touch:
                receipt.cancel()
        if take:
            if contact:
                contact.revoke()
            # The gate epoch invalidates old leases, tickets and writes even
            # when cleanup cannot run until the next io/maintenance pass.
            return changed, control
        if contact:
            contact.cancel()
        with self.io:
            with self.ownership:
                if not connected():
                    raise Fault("client_disconnected")
                try:
                    self.gate.resume(takeover_seq)
                except SafetyError as exc:
                    raise Fault(exc.code) from None
                control = self.control_snapshot()
            self.cancel_touch()
            self.history.reset()
            self.revision += 1
        return True, control


class Surface:
    def __init__(self, device: Device, target: Target):
        self.device = device
        self.target = target
        self.owners: set[str] = set()
        self.video = VideoHub()
        self.endpoint: Endpoint | None = None
        self.next_attempt = 0.0
        self.attempts = 0
        self.generation = 0

    def start(self):
        """Under device.io. After a failed attempt keep no partially connected endpoint."""
        t = self.target
        video = VideoHub()
        ep = None
        try:
            ep = t.provider.open(t.device, t.virtual, t.profile, t.codec, t.fps, video)
            if (
                not ep.alive()
                or type(ep.display) is not int
                or ep.display < 0
                or (ep.display > 0) != t.virtual
                or not (0 < ep.width <= 16384 and 0 < ep.height <= 16384)
            ):
                raise Fault("display_mismatch")
        except Exception:
            video.close()
            if ep:
                with suppress(Exception):
                    ep.close()
            raise
        with self.device.ownership:
            previous = self.video
            self.video, self.endpoint = video, ep
        previous.close()
        self.attempts = 0
        self.generation += 1

    def stop(self, lost=False):
        self.device.after_touch = None
        if lost or self.device.contact and self.device.contact.video is self.video:
            self.device.cancel_touch()
        with self.device.ownership:
            ep, self.endpoint = self.endpoint, None
            if lost and ep:
                self.device.gate.disconnect()
                self.device.revision += 1
        self.video.close()
        if ep:
            with suppress(Exception):
                ep.close()

    def online(self):
        ep = self.endpoint
        return ep is not None and ep.alive()

    def require(self) -> Endpoint:
        # A maintenance pass can replace an endpoint. Validate and retire
        # the same instance under the device lock, including in waiters.
        with self.device.io:
            ep = self.endpoint
            if ep is None or not ep.alive():
                self.stop(lost=True)
                raise Fault("reconnecting")
            return ep

    def stamp(self) -> tuple:
        ep = self.require()
        return (
            self.generation,
            self.video.generation,
            self.device.revision,
            ep.display,
            ep.width,
            ep.height,
        )


class Pool:
    """Inventory discovery is demand-driven. No device is touched on MCP initialization."""

    # Two waves of eight 1.5 s Companion probes, plus scheduling overhead.
    DISCOVERY_TIMEOUT = 3.25

    def __init__(
        self,
        providers: Iterable[Provider],
        *,
        notify: Callable | None = None,
        approval_seconds: float = 30,
    ):
        self.providers = tuple(providers)
        self.notify = notify
        self.approval_seconds = approval_seconds
        self._devices: dict[str, Device] = {}
        self._aliases: dict[str, str] = {}
        # Different transports can represent the same handset without sharing
        # an identifier. Don't let an independent trust path bypass a handoff.
        self._enrolling: dict[str, int] = {}
        self._tracks: dict[str, tuple[str, int]] = {}
        self._active: dict[tuple[str, bool, str], Target] = {}
        self._lock = threading.RLock()
        self._stopped = False
        self._discovery = ThreadPoolExecutor(max_workers=8, thread_name_prefix="discovery")

    def _check_enrollment(self, alias: str, prior: Provider | None):
        if self._stopped:
            raise Fault("service_closed")
        if prior is None:
            if alias in self._aliases or alias in self._devices:
                raise Fault("ambiguous_device")
        elif prior not in self.providers or self._tracks.get(alias, ("", 0))[1]:
            raise Fault("companion_busy")

    @contextmanager
    def reserve_enrollment(self, alias: str, prior: Provider | None):
        """Block stale discoveries and new leases without holding the pool lock over I/O."""
        with self._lock:
            if alias in self._enrolling:
                raise Fault("companion_busy")
            self._check_enrollment(alias, prior)
            self._enrolling[alias] = threading.get_ident()
        try:
            yield
        finally:
            with self._lock:
                del self._enrolling[alias]

    def enroll(self, alias: str, provider: Provider, prior: Provider | None) -> None:
        with self._lock:
            if self._enrolling.get(alias, threading.get_ident()) != threading.get_ident():
                raise Fault("companion_busy")
            self._check_enrollment(alias, prior)
            if prior is None:
                self.providers = (*self.providers, provider)
            else:
                self.providers = tuple(provider if p is prior else p for p in self.providers)

    def revoke_companion(self, alias: str, provider: Provider):
        """Detach the Studio-owned pin and retire every lease for that provider."""
        with self._lock:
            if provider not in self.providers or alias in self._enrolling:
                raise Fault("companion_busy")
            self.providers = tuple(p for p in self.providers if p is not provider)
            state = self._devices.get(alias)
        if state is not None:
            with state.ownership:
                state.gate.disconnect()
            with state.io:
                for surface in list(state.surfaces.values()):
                    if surface.target.provider is provider:
                        surface.stop(lost=True)
                        for owner in list(surface.owners):
                            self.release(owner, surface)
            with self._lock:
                if not self._tracks.get(alias, ("", 0))[1] and not state.surfaces:
                    self._tracks.pop(alias, None)
                    self._devices.pop(alias, None)
                    self._aliases.pop(alias, None)

    def inventory(self, route="auto", requested="") -> list[tuple[dict, Provider]]:
        found = []
        aliases = set()
        failed = 0
        reserved = {}
        providers = []
        for provider in self.providers:
            configured = getattr(provider, "companion_aliases", None)
            if configured is not None:
                for alias in configured:
                    if alias in reserved:
                        raise Fault("ambiguous_device")
                    reserved[alias] = provider
                if route in ("usb", "wifi") or (requested and requested not in configured):
                    continue
            providers.append(provider)

        # Keep local-only selection independent of a saturated network queue.
        local = len(providers) == 1 and not hasattr(providers[0], "companion_aliases")
        with self._lock:
            if self._stopped:
                raise Fault("service_closed")
            probes = [] if local else [self._discovery.submit(p.list_devices) for p in providers]
        done, late = wait(probes, timeout=self.DISCOVERY_TIMEOUT)
        for future in late:
            future.cancel()
        for i, provider in enumerate(providers):
            if not local and probes[i] not in done:
                failed += 1
                continue
            try:
                rows = provider.list_devices() if local else probes[i].result()
            except (OSError, RuntimeError, ValueError):
                failed += 1
                continue
            for row in rows:
                alias = row["device"]
                if alias in aliases or reserved.get(alias, provider) is not provider:
                    raise Fault("ambiguous_device")
                aliases.add(alias)
                found.append((row, provider))
        if failed and failed == len(providers):
            raise Fault("discovery_unavailable")
        return found

    def list_devices(self):
        return [
            {
                k: row[k]
                for k in ("device", "physical", "route", "state", "api", "brand")
                if k in row
            }
            for row, _ in self.inventory()
        ]

    def select(self, fields: dict, *, for_checkup=False) -> Target:
        requested = fields["device"]
        route = fields["route"]
        choices = {}
        for row, provider in self.inventory(route, requested):
            if requested and requested != row["device"]:
                continue
            if route != "auto" and row["route"] != route:
                continue
            if not for_checkup and row["state"] != "device":
                continue
            alias = row["device"]
            physical = row.get("physical", alias)
            rank = (row["state"] != "device", row["route"] != "usb")
            target = Target(
                alias,
                physical,
                row["route"],
                provider,
                fields["virtual"],
                fields.get("profile", "balanced"),
                fields.get("codec", "h264"),
                fields.get("fps", 60),
                row.get("brand", "generic"),
            )
            if physical not in choices or rank < choices[physical][0]:
                choices[physical] = rank, target
        if not choices:
            raise Fault("device_unavailable")
        if len(choices) != 1:
            raise Fault("select_device")
        target = next(iter(choices.values()))[1]
        # Auto may resolve to Companion. Never substitute the main screen for
        # an implicit or explicit virtual request. Checkup still reports support.
        if not for_checkup and target.route == "secure" and target.virtual:
            raise Fault("companion_main_only")
        return target

    def checkup(self, fields):
        target = self.select(fields, for_checkup=True)
        # An active capability check can read accessibility focus. Serialize it
        # with the pre-write proof and suppress it throughout a human handoff.
        state = self._state(target)
        with state.io:
            epoch = state.gate.epoch
            state.gate.check(epoch)
            self._track(target)
            try:
                result = target.provider.checkup(target.device, target.virtual)
                state.gate.check(epoch)
            finally:
                self._untrack(target)
        if isinstance(result.get("guide"), list):
            result = {
                **result,
                "guide": {"name": result.get("brand", "generic"), "steps": result["guide"]},
            }
        return result

    def _state(self, t: Target):
        with self._lock:
            if self._stopped:
                raise Fault("service_closed")
            if t.route == "secure" and t.provider not in self.providers:
                raise Fault("companion_identity_changed")
            if t.device in self._enrolling or t.physical in self._enrolling:
                raise Fault("companion_busy")
            if self._aliases.setdefault(t.device, t.physical) != t.physical:
                raise Fault("identity_changed")
            if t.physical not in self._devices:

                def event(data):
                    if self.notify is not None:
                        review = state.review
                        self.notify({**review.fields, **data} if data and review else data)

                state = Device(event if self.notify is not None else None, self.approval_seconds)
                self._devices[t.physical] = state
            return self._devices[t.physical]

    def device(self, alias: str) -> Device:
        with self._lock:
            if alias not in self._aliases:
                raise Fault("device_unavailable")
            return self._devices[self._aliases[alias]]

    def _track(self, target: Target):
        track = "companion" if target.route == "secure" else "adb"
        with self._lock:
            if self._stopped:
                raise Fault("service_closed")
            if target.device in self._enrolling or target.physical in self._enrolling:
                raise Fault("companion_busy")
            if target.route == "secure" and target.provider not in self.providers:
                raise Fault("companion_identity_changed")
            for key, (kind, count) in self._tracks.items():
                if kind != track and (count or self._devices[key].gate.taken_over):
                    raise Fault("close_other_track_first")
            _, count = self._tracks.get(target.physical, (track, 0))
            self._tracks[target.physical] = (track, count + 1)

    def transfer(
        self,
        alias: str,
        take: bool,
        *,
        epoch=None,
        owner=None,
        takeover_seq=None,
        connected=lambda: True,
    ):
        state = self.device(alias)
        if not take:
            # Even the last owner may have left while the user was in control.
            return state.transfer(False, takeover_seq=takeover_seq, connected=connected)
        with self._lock:
            active = next(
                (
                    target
                    for (name, _, who), target in self._active.items()
                    if name == alias and (owner is None or who == owner)
                ),
                None,
            )
            if active is None:
                # A local hold outlives a closed pane. F8 can renew that
                # hold, but an inactive alias can never create a new one.
                with state.ownership:
                    if owner is not None or epoch is not None or not state.gate.taken_over:
                        raise Fault("display_unavailable")
                    return state.transfer(True)
            # Reserve this route until the gate is set. Never take the device
            # I/O lock first, since an ongoing press must see the cancellation.
            self._track(active)
        try:
            return state.transfer(True, epoch)
        finally:
            self._untrack(active)

    def acquire(self, owner: str, fields: dict, *, human=False) -> Surface:
        return self._attach(owner, self.select(fields), human)

    def join(self, owner: str, surface: Surface) -> Surface:
        """Join an existing pane without discovery, fallback or opening another display."""
        with surface.device.io:
            if surface.device.surfaces.get(surface.target.virtual) is not surface:
                raise Fault("display_unavailable")
            return self._attach(owner, surface.target, False)

    def acquire_side(self, owner: str, source: Surface) -> Surface:
        """Pin a new desktop surface to the verified primary's provider and profile.

        AndroidProvider.open revalidates the physical identity. Do not run an
        extra discovery across every configured provider while holding device.io.
        """
        state = source.device
        with state.io:
            if source.target.virtual or state.surfaces.get(False) is not source:
                raise Fault("main_display_required")
            if source.target.route == "secure":
                raise Fault("virtual_display_unavailable")
            if True in state.surfaces:
                raise Fault("virtual_display_busy")
            if not state.manual:
                raise Fault("takeover_required")
            source.require()
            return self._attach(owner, replace(source.target, virtual=True), True)

    def _attach(self, owner: str, target: Target, human: bool) -> Surface:
        state = self._state(target)
        with state.io:
            if self._stopped:
                raise Fault("service_closed")
            if not human:
                if state.installing:
                    raise Fault("device_busy")
                state.gate.check(state.gate.epoch)
            if any(s.target.device != target.device for s in state.surfaces.values()):
                raise Fault("route_in_use")
            self._track(target)
            try:
                surface = state.surfaces.get(target.virtual)
                if surface:
                    if surface.target != target:
                        raise Fault("profile_in_use")
                    surface.require()
                else:
                    surface = Surface(state, target)
                    surface.start()
                    state.surfaces[target.virtual] = surface
                state.after_touch = None
                if owner in surface.owners:
                    self._untrack(target)
                elif not human:
                    if not state.agents:
                        state.cancel_touch()
                    with state.ownership:
                        if not state.agents:
                            state.occupancy += 1
                        state.agents.add((owner, target.virtual))
                surface.owners.add(owner)
                with self._lock:
                    self._active[target.device, target.virtual, owner] = target
                return surface
            except BaseException:
                self._untrack(target)
                raise

    def _untrack(self, target: Target):
        with self._lock:
            kind, count = self._tracks[target.physical]
            self._tracks[target.physical] = (kind, count - 1)

    def release(self, owner: str, surface: Surface):
        with surface.device.io:
            if owner not in surface.owners:
                return
            surface.device.after_touch = None
            contact = surface.device.contact
            if contact and contact.pane == owner:
                surface.device.cancel_touch()
            surface.owners.remove(owner)
            with surface.device.ownership:
                agent = (owner, surface.target.virtual)
                if agent in surface.device.agents:
                    surface.device.agents.remove(agent)
                    if not surface.device.agents:
                        surface.device._departures += 1
            # A handoff can still have a physical pointer down when its last
            # Agent leaves. Cancel it now instead of waiting for the deadline.
            if (
                contact := surface.device.contact
            ) and contact.epoch != surface.device.desktop_epoch:
                surface.device.cancel_touch()
            with self._lock:
                self._active.pop((surface.target.device, surface.target.virtual, owner), None)
                self._untrack(surface.target)
            if not surface.owners:
                surfaces = surface.device.surfaces
                if surfaces.get(surface.target.virtual) is surface:
                    del surfaces[surface.target.virtual]
                    surface.stop()

    def handoff_controls(self):
        # Keep resume possible after the last pane/lease has been closed.
        with self._lock:
            devices = [(alias, self._devices[key]) for alias, key in self._aliases.items()]
        return [
            {"device": alias, "takeover_seq": control["takeover_seq"]}
            for alias, state in devices
            if (control := state.control_snapshot())["human"]
        ]

    def states(self):
        with self._lock:
            return list(self._devices.values())

    def maintain(self):
        """Run off the I/O loop. Only reconnect a known owner, identity and display target."""
        for device in self.states():
            if not device.io.acquire(blocking=False):
                continue
            try:
                if device.contact and not device.contact.current():
                    device.cancel_touch()
                if device.after_touch and time.monotonic() >= device.after_touch.expires:
                    device.after_touch = None
                for surface in device.surfaces.values():
                    if not surface.owners or surface.online() or self._stopped:
                        continue
                    surface.stop(lost=True)
                    if device.gate.taken_over or time.monotonic() < surface.next_attempt:
                        continue
                    target = surface.target
                    if target.route == "secure" and target.provider not in self.providers:
                        continue
                    try:
                        rows = target.provider.list_devices()
                        reconnect = getattr(target.provider, "reconnect", None)
                        if (
                            target.route == "wifi"
                            and reconnect
                            and not any(
                                r["device"] == target.device and r["state"] == "device"
                                for r in rows
                            )
                        ):
                            reconnect(target.device)
                            rows = target.provider.list_devices()
                        same = [
                            r
                            for r in rows
                            if r["device"] == target.device
                            and r.get("physical", r["device"]) == target.physical
                            and r["route"] == target.route
                            and r["state"] == "device"
                        ]
                        if len(same) != 1:
                            raise Fault("identity_unavailable")
                        surface.start()
                    except Exception:
                        surface.attempts = min(surface.attempts + 1, 6)
                        surface.next_attempt = time.monotonic() + 0.25 * 2**surface.attempts
            finally:
                device.io.release()

    def close(self):
        with self._lock:
            self._stopped = True
            self._active.clear()
        self._discovery.shutdown(wait=False, cancel_futures=True)
        for state in self.states():
            with state.ownership:
                state.gate.disconnect()
            with state.io:
                for surface in state.surfaces.values():
                    surface.stop()
                state.surfaces.clear()
        for provider in self.providers:
            if close := getattr(provider, "close", None):
                with suppress(Exception):
                    close()
