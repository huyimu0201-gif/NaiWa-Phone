# SPDX-License-Identifier: Apache-2.0
"""Trusted local UI operations. Never register these methods in the MCP catalogue."""

from __future__ import annotations

import secrets
import threading
import time
from copy import deepcopy
from dataclasses import dataclass, field

from .contract import Fault, validated
from .demo import DemoEndpoint
from .engine import Endpoint, EngineError
from .engine.input import PACKAGE
from .gateway import Gateway, _error
from .platforms import Extensions
from .pool import Device, Surface
from .safety import SafetyError
from .studio import (
    applications,
    calculator_tap,
    capabilities,
    companion_pad,
    config_preview,
    focused_editor,
    guide,
    input_fields,
    operation,
    selection,
)
from .studio_demo import Rehearsal
from .studio_enroll import Enrollment
from .studio_files import Transfers
from .studio_install import install_companion
from .studio_pair import Pairing
from .studio_playbooks import Playbooks
from .studio_touch import TouchReceipt, prepare_touch, touch, window_changed
from .video import VideoHub


@dataclass(frozen=True, slots=True)
class Grant:
    expires: float
    surface: Surface = field(repr=False)
    video: VideoHub = field(repr=False)


class Desktop:
    def __init__(self, gateway: Gateway, extensions: Extensions = Extensions()):
        self.gateway = gateway
        self.extensions = extensions
        self._guard = threading.RLock()
        self._closing = threading.Event()
        self._panes: dict[str, Surface] = {}
        self._opening: dict[Device, tuple[dict, VideoHub]] = {}
        self._grants: dict[str, Grant] = {}
        self.pairing = Pairing(gateway.pool)
        self.enrollment = Enrollment(gateway.pool)
        self.playbooks = Playbooks(gateway, self._attached)
        self.rehearsal = Rehearsal(gateway)
        self.transfers = Transfers()

    def _attached(self, surface: Surface) -> bool:
        with self._guard:
            return surface in self._panes.values() and not self._closing.is_set()

    def _issue(self, surface: Surface):
        now = time.monotonic()
        with self._guard:
            self._grants = {key: g for key, g in self._grants.items() if g.expires > now}
            if len(self._grants) >= 64:
                raise Fault("too_many_grants")
            key = secrets.token_urlsafe(24)
            self._grants[key] = Grant(now + 10.0, surface, surface.video)
            return {"ticket": key, "expires_ms": 10000, "path": "/v1/video"}

    def redeem(self, ticket: str) -> VideoHub:
        with self._guard:
            grant = self._grants.pop(ticket, None) if type(ticket) is str else None
        if (
            not grant
            or time.monotonic() >= grant.expires
            or not grant.surface.online()
            or grant.surface.video is not grant.video
            or grant.video.closed
        ):
            raise Fault("invalid_grant")
        return grant.video

    def video_lost(self, video: VideoHub):
        # A video ticket may predate an additional subscriber. A failed view
        # can cancel an existing press, but cannot release it as a click.
        for state in self.gateway.pool.states():
            state.interrupt_touch(lambda item: item.stream == video.stream)

    def input_lost(self, data: dict):
        if (
            data.get("op") == "input"
            and data.get("action") == "touch"
            and type(data.get("arguments")) is dict
        ):
            args = data["arguments"]
            for state in self.gateway.pool.states():
                state.interrupt_touch(
                    lambda item: item.pane == args.get("pane") and item.key == args.get("id")
                )
        elif data.get("op") == "input" and "after_touch" in data:
            for state in self.gateway.pool.states():
                if (
                    (receipt := state.after_touch)
                    and receipt.key == data["after_touch"]
                    and receipt.stream == data.get("stream")
                ):
                    receipt.cancel()

    @staticmethod
    def _presentation(s: Surface, control: dict):
        return {
            "device": s.target.device,
            "virtual": s.target.virtual,
            "profile": s.target.profile,
            "route": s.target.route,
            "codec": s.target.codec,
            "fps": s.target.fps,
            "capabilities": capabilities(s),
            **(
                {"waiting_for_app": True}
                if s.target.virtual and getattr(s.endpoint, "waiting_for_app", False) is True
                else {}
            ),
            "display": s.endpoint.display if s.endpoint else None,
            **control,
            "online": s.online(),
            "owners": len(s.owners),
            "video": s.video.stats(),
            **({"demo_view": s.endpoint.demo_view()} if type(s.endpoint) is DemoEndpoint else {}),
        }

    def _device_status(self, state: Device, entries: list, reviews: list):
        # Opening a secondary display or awaiting a long Companion gesture
        # can outlast the status IPC timeout. Keep the committed pane visible.
        # The writer still owns io. No new grants or reviews are issued here.
        while not state.io.acquire(timeout=0.05):
            with self._guard:
                opening = self._opening.get(state)
            if opening is not None:
                view, video = opening
                entries.append(
                    {**deepcopy(view), **state.control_snapshot(), "video": video.stats()}
                )
                return
        try:
            review = state.review
            prompt = state.gate.pending
            if prompt and review:
                current = review.current(False)
                # A disconnect, denial or deadline may race the new proof.
                active = state.gate.pending
                if active and active["id"] == prompt["id"]:
                    reviews.append({**review.fields, **active, "current": current})
            control = state.control_snapshot()
            entries.extend(self._presentation(s, control) for s in state.surfaces.values())
        finally:
            state.io.release()

    def status(self):
        entries, reviews = [], []
        for state in self.gateway.pool.states():
            self._device_status(state, entries, reviews)
        with self._guard:
            panes = [
                {"pane": pane, "device": surface.target.device, "virtual": surface.target.virtual}
                for pane, surface in self._panes.items()
            ]
        controls = self.gateway.pool.handoff_controls()
        handoffs = [control["device"] for control in controls]
        agents = self.gateway.agents(reviews, handoffs)
        return {
            "panes": panes,
            "surfaces": entries,
            "pending": reviews,
            "handoffs": handoffs,
            "handoff_controls": controls,
            "tasks": self.gateway.audit_index(agents),
            "agents": agents,
            "approval_mode": self.gateway.approval.mode,
        }

    @staticmethod
    def _frame(data: dict, surface: Surface) -> VideoHub:
        video = surface.video
        if data["epoch"] != surface.device.desktop_epoch:
            raise Fault("stale_epoch")
        if (
            data["generation"] <= 0
            or data["generation"] != video.generation
            or data["stream"] != video.stream
        ):
            raise Fault("display_changed")
        return video

    def _validate_trigger(self, data, surface, endpoint):
        """Only valid new input may interrupt an Agent that joined since the last frame."""
        self._frame(data, surface)
        if data["action"] == "touch":
            prepare_touch(
                data["arguments"],
                surface,
                endpoint,
                lambda pane: self._panes.get(pane) is surface,
                down_only=True,
            )
            return
        fields = input_fields(data["action"], data["arguments"], surface)
        if data["action"] in ("tap", "swipe"):
            if (fields["width"], fields["height"]) != (endpoint.width, endpoint.height):
                raise Fault("size_mismatch")
            for suffix in ("", "2") if data["action"] == "swipe" else ("",):
                if (
                    fields["x" + suffix] >= endpoint.width
                    or fields["y" + suffix] >= endpoint.height
                ):
                    raise Fault("invalid_coordinates")

    def _intercept(self, state: Device, data: dict, connected):
        """Consume a press even if its Agent has already left. Never dispatch or retry it."""
        if "after_touch" in data:
            raise Fault("stale_touch")
        device = data["device"]
        intent = data["op"] == "intercept"
        with state.ownership, self._guard:
            surface = state.surfaces.get(data["virtual"])
            if (
                not surface
                or surface.target.device != device
                or surface not in self._panes.values()
            ):
                raise Fault("display_unavailable")
            endpoint = surface.endpoint
            if endpoint is None or not endpoint.alive() or surface.video.closed:
                raise Fault("display_unavailable")
            if state.manual:
                if intent:
                    return state.control_snapshot()
                raise Fault("stale_epoch")
            gate_epoch = state.gate.epoch
            if not intent:
                self._validate_trigger(data, surface, endpoint)
            if not connected():
                raise Fault("client_disconnected")
            try:
                if surface.endpoint is not endpoint:
                    raise Fault("display_changed")
                self._frame(data, surface)
            except Fault:
                if intent:
                    return state.control_snapshot()
                raise
            try:
                state.gate.takeover(gate_epoch)
            except SafetyError as exc:
                raise Fault(exc.code) from None
        # The new epoch already vetoes in-flight gestures and screenshots.
        # Do not queue a takeover acknowledgement behind a slow phone reader.
        self.gateway.local_transfer(device, True)
        self.transfers.sweep()
        if intent:
            return state.control_snapshot()
        raise Fault("auto_takeover")

    def command(self, data: dict, *, cancel: threading.Event | None = None):
        def connected():
            return not self._closing.is_set() and (cancel is None or not cancel.is_set())

        if not connected():
            raise Fault("client_disconnected")
        op = operation(data)
        pool = self.gateway.pool
        if op == "enroll_companion":
            return self.enrollment.handle(data["request"], connected)
        if op.startswith("playbook_"):
            return self.playbooks.handle(data, connected, self._frame)
        if op == "status":
            return self.status()
        if op == "devices":
            return {"devices": pool.list_devices()}
        if op == "report":
            return {"html": self.gateway.report(data["task"])}
        if op == "guide":
            return guide(data)
        if op == "checkup":
            target = {"device": data["device"], "virtual": data["virtual"]}
            try:
                report = pool.checkup(validated("phone_checkup", target))
            except Exception as exc:
                raise _error(exc) from None
            instructions = report.get("guide", {})
            if "developer_options" not in instructions:
                instructions = {
                    **guide({"brand": report.get("brand", "generic"), "api": report.get("api")}),
                    "steps": instructions.get("steps", []),
                }
            return {**report, **target, "guide": instructions}
        if op == "config_preview":
            return config_preview(data)
        if op == "approval_mode":
            try:
                return {"approval_mode": self.gateway.approval.select(data["mode"])}
            except SafetyError as exc:
                raise Fault(exc.code) from None
        if op == "rehearse":
            with self._guard:
                screens = [s.target for s in self._panes.values()]
            return self.rehearsal.run(
                data["scenario"], screens, data.get("device"), data.get("virtual")
            )
        if op in ("pair_status", "pair_cancel"):
            return self.pairing.status(data["id"], cancel=op == "pair_cancel")
        if op in ("pair_qr", "pair_code", "pair_connect"):
            return self.pairing.start(data, connected)
        if op == "open":
            fields = validated("phone_connect", data.get("options", {}))
            pane = secrets.token_urlsafe(16)
            try:
                surface = pool.acquire(pane, fields, human=True)
            except EngineError as exc:
                raise _error(exc) from None
            if contact := surface.device.contact:
                contact.cancel()
            self.transfers.invalidate(single_only=True)
            with self._guard:
                if connected():
                    self._panes[pane] = surface
                    return {
                        "pane": pane,
                        "device": surface.target.device,
                        "virtual": surface.target.virtual,
                    }
            pool.release(pane, surface)
            raise Fault("client_disconnected")
        if op == "close":
            with self._guard:
                surface = self._panes.pop(data["pane"], None)
            if not surface:
                raise Fault("unknown_pane")
            self.playbooks.detached(surface)
            contact = surface.device.contact
            if contact and contact.pane == data["pane"]:
                contact.cancel()
            self.transfers.invalidate(surface)
            pool.release(data["pane"], surface)
            return {"closed": True}
        device = data["device"]
        state = pool.device(device)
        if op == "intercept":
            return self._intercept(state, data, connected)
        if op in ("takeover", "resume"):
            changed, control = pool.transfer(
                device, op == "takeover", takeover_seq=data.get("takeover_seq"), connected=connected
            )
            if changed:
                self.gateway.local_transfer(device, op == "takeover")
            if op == "resume":
                self.transfers.sweep()
            return control
        if op == "decide":
            review = state.review
            if not review or review.fields["device"] != device:
                raise Fault("expired_review")
            if not data["allow"]:
                # Refusal cannot dispatch. Do not block it on a fresh phone read.
                accepted = state.gate.decide(data["id"], False)
                if accepted and review.worker != threading.get_ident():
                    # Give the awakened worker a bounded chance to publish the
                    # matching lane and journal row before the UI refreshes.
                    review.ready.wait(0.2)
                return {"accepted": accepted}
            with state.io:
                active = state.gate.pending
                if not active or active["id"] != data["id"] or state.review is not review:
                    raise Fault("expired_review")
                if not review.current(True):
                    state.gate.changed_target(data["id"])
                    raise Fault("target_changed")
                accepted = connected() and state.gate.decide(data["id"], True)
            if accepted and review.worker != threading.get_ident():
                # Wait without the device lock for the final same-thread proof.
                # Dispatch and the potentially long feedback wait remain async.
                if not review.ready.wait(3):
                    raise Fault("dispatch_outcome_unknown")
                if review.failure:
                    raise Fault(review.failure)
            return {"accepted": accepted}
        virtual = data["virtual"]
        if "after_touch" in data:
            # A premature key must not wait behind UP and acquire its receipt later.
            receipt = state.after_touch
            if not receipt or receipt.key != data["after_touch"] or state.contact is not None:
                raise Fault("stale_touch")
        if op == "input" and not state.manual:
            return self._intercept(state, data, connected)
        if op == "apps":
            # A first launcher inventory may take seconds. ADB uses a separate
            # command and Companion serializes its own request stream. Neither
            # needs to block local status, handoff or the device writer lock.
            with state.io:
                surface = state.surfaces.get(virtual)
                if not surface or device != surface.target.device:
                    raise Fault("display_unavailable")
                endpoint = surface.require()
            try:
                result = applications(data["query"], endpoint, refresh=data.get("refresh", False))
            except Exception as exc:
                raise _error(exc) from None
            with state.io:
                if not connected():
                    raise Fault("client_disconnected")
                if state.surfaces.get(virtual) is not surface or surface.require() is not endpoint:
                    raise Fault("display_changed")
            return result
        with state.io:
            if not connected():
                raise Fault("client_disconnected")
            surface = state.surfaces.get(virtual)
            if not surface or device != surface.target.device:
                raise Fault("display_unavailable")
            endpoint = surface.require()
            if op == "video_ticket":
                return self._issue(surface)
            if state.contact and not state.contact.current():
                state.cancel_touch()
            video = self._frame(data, surface)
            epoch, generation = data["epoch"], data["generation"]

            def attached():
                with self._guard:
                    return surface in self._panes.values()

            def owns(pane: str):
                with self._guard:
                    return self._panes.get(pane) is surface

            if not attached():
                raise Fault("display_unavailable")
            if not state.manual:
                # Recheck under io: an Agent may have joined since the fast path.
                if op == "input":
                    return self._intercept(state, data, connected)
                raise Fault("takeover_required")
            occupancy = state.occupancy

            def same_screen():
                return (
                    connected()
                    and attached()
                    and state.manual
                    and state.occupancy == occupancy
                    and state.desktop_epoch == epoch
                    and surface.endpoint is endpoint
                    and surface.online()
                    and surface.video is video
                )

            def live():
                return same_screen() and generation == video.generation

            if op == "input" and data["action"] == "touch":
                try:
                    return touch(data["arguments"], surface, endpoint, owns, live)
                except SafetyError as exc:
                    raise Fault(exc.code) from None
            if op == "stop_wireless":
                return self._stop_wireless(data, surface, endpoint, live)
            if "after_touch" in data:
                if receipt is not state.after_touch:
                    raise Fault("stale_touch")

                def same_pane():
                    with self._guard:
                        return (
                            self._panes.get(receipt.pane) is surface
                            and sum(s is surface for s in self._panes.values()) == 1
                            and live()
                            and receipt.current(surface)
                        )

                try:
                    if not same_pane():
                        raise Fault("stale_touch")
                    result = self._manual(data, surface, endpoint, same_pane, receipt)
                    # Navigation can change the focus before Android's next tree reflects it.
                    if data["action"] == "key" and data["arguments"]["name"] in (
                        "back",
                        "home",
                        "recent",
                        "tab",
                        "escape",
                        "enter",
                    ):
                        state.after_touch = None
                    return result
                except SafetyError as exc:
                    state.after_touch = None
                    raise Fault(exc.code) from None
                except BaseException:
                    state.after_touch = None
                    raise
            state.cancel_touch()
            if op == "install_companion":
                if state.agents or state.installing:
                    raise Fault("device_busy")
                state.installing = True
            long_gesture = (
                op == "input"
                and data["action"] in ("tap", "swipe")
                and getattr(endpoint, "live_drag", False)
                and type(data["arguments"].get("ms")) is int
                and data["arguments"]["ms"] >= 2000
            )
            if op == "open_app" or long_gesture:
                view = self._presentation(surface, state.control_snapshot())
                with self._guard:
                    self._opening[state] = (view, video)
                try:
                    if long_gesture:
                        return self._manual(data, surface, endpoint, live)
                    return self._open_app(surface, endpoint, data["package"], live)
                except Exception as exc:
                    raise _error(exc) from None
                finally:
                    with self._guard:
                        self._opening.pop(state, None)
            if op in ("copy", "input"):
                try:
                    result = self._manual(data, surface, endpoint, live)
                    if data.get("action") == "launch" and surface.target.virtual:
                        # A launch can rotate the target. Only the read-back may cross
                        # a new video generation on the same endpoint and epoch.
                        self._confirm_virtual_launch(
                            endpoint, data["arguments"]["package"], same_screen
                        )
                    return result
                except SafetyError as exc:
                    raise Fault(exc.code) from None
        if op == "install_companion":
            try:
                if not live():
                    raise Fault("display_changed")
                return install_companion(surface, live=live)
            finally:
                with state.io:
                    state.installing = False
        if op in ("file_push", "file_pull", "file_list"):
            return self.transfers.run(surface, data, live)
        raise Fault("invalid_local_request")

    def _stop_wireless(self, data: dict, surface: Surface, endpoint, live):
        """Under device.io. Releasing a pane alone never stops a wireless transport."""
        pane = data["pane"]
        state = surface.device
        stop = getattr(endpoint, "stop_wireless", None)
        if (
            not data["confirmed"]
            or data["route"] not in ("wifi", "secure")
            or data["route"] != surface.target.route
            or not callable(stop)
        ):
            raise Fault("wireless_stop_unverified")
        if state.agents or len(state.surfaces) != 1 or len(surface.owners) != 1:
            raise Fault("wireless_in_use")
        with self.transfers.reserve(surface, scoped=True) as cancelled:
            with self._guard:
                if (
                    self._panes.get(pane) is not surface
                    or pane not in surface.owners
                    or cancelled.is_set()
                    or not live()
                ):
                    raise Fault("display_changed")
            state.cancel_touch()
            if cancelled.is_set() or not live():
                raise Fault("display_changed")
            stopping = True
            try:
                stop()
            except PermissionError:
                raise Fault("wireless_stop_denied") from None
            except EngineError as exc:
                if str(exc) != "wireless_stop_unknown":
                    raise Fault("wireless_stop_unverified") from None
                stopping = False
            except (OSError, EOFError):
                stopping = False
            # A lost confirmation must not cause maintain() to reconnect to a
            # transport the owner just asked to stop. Never retry this request.
            with self._guard:
                self._panes.pop(pane, None)
            self.transfers.invalidate(surface)
            self.gateway.pool.release(pane, surface)
            return {"closed": True, "stopping": stopping}

    def _open_app(self, source: Surface, primary, package: str, live):
        """Allocate a fresh display once. A failed launch never affects the source pane."""
        t = source.target
        state = source.device
        if t.virtual or primary.display != 0:
            raise Fault("main_display_required")
        if t.route == "secure":
            raise Fault("virtual_display_unavailable")
        if True in state.surfaces:
            raise Fault("virtual_display_busy")
        self._check_app(package)
        if not live():
            raise Fault("display_changed")
        pane = secrets.token_urlsafe(16)
        pool = self.gateway.pool
        side = pool.acquire_side(pane, source)
        try:
            endpoint = side.require()
            if side.device is not state or side is source or endpoint.display <= 0:
                raise Fault("display_mismatch")

            def active():
                return live() and side.online() and side.endpoint is endpoint

            if not active():
                raise Fault("display_changed")
            self._manual(
                {"op": "input", "action": "launch", "arguments": {"package": package}},
                side,
                endpoint,
                active,
            )
            self._confirm_virtual_launch(endpoint, package, active)
            self.transfers.invalidate(single_only=True)
            with self._guard:
                if not active():
                    raise Fault("display_changed")
                self._panes[pane] = side
                return {"pane": pane, "device": t.device, "virtual": True}
        except BaseException:
            pool.release(pane, side)
            raise

    @staticmethod
    def _confirm_virtual_launch(endpoint, package, live):
        """Owner UI only. A foreground task cannot authorize an Agent or an edit."""
        deadline = time.monotonic() + 2.5
        while live():
            try:
                snap = endpoint.snapshot()
                if (
                    snap.get("display") == endpoint.display
                    and snap.get("package") == package
                    and snap.get("complete") is True
                    and snap.get("sensitive") is False
                    and not snap.get("stale")
                ):
                    if live():
                        return
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    # A single read-only fallback, even when accessibility is
                    # unavailable. Never mistake a hidden task for a launch.
                    if isinstance(endpoint, Endpoint) and not snap.get("package"):
                        if endpoint.foreground_on_display(package) and live():
                            endpoint.waiting_for_app = False
                            return
                    raise Fault("app_launch_unconfirmed")
                endpoint.wait_change(snap.get("revision", 0), min(remaining, 0.15))
            except (EngineError, OSError, EOFError):
                raise Fault("app_launch_unconfirmed") from None
        raise Fault("display_changed")

    def _check_app(self, package):
        if not PACKAGE.fullmatch(package) or len(package) > 255:
            raise Fault("blocked_app")

    def _manual(self, data, surface, endpoint, live, receipt: TouchReceipt | None = None):
        action = data.get("action")
        fields = input_fields(action, data["arguments"], surface) if data["op"] == "input" else {}
        if action == "launch":
            self._check_app(fields["package"])
        if action in ("tap", "swipe"):
            self._validate_trigger(data, surface, endpoint)
        adb = isinstance(endpoint, Endpoint)
        secure = surface.target.route == "secure"
        # A human writes against a live pane. Only explicit copy needs a readable
        # selection. A queued burst may check a known editor for a target change.
        if (
            data["op"] == "copy"
            or receipt is not None
            or (not adb and not secure)
            or (
                adb
                and (
                    action == "text"
                    and (
                        (endpoint.display != 0 and not endpoint.direct_text(fields["text"]))
                        or surface.target.route != "usb"
                        or fields.get("mode") != "insert"
                    )
                    or action == "key"
                    and fields["name"] in ("delete", "enter")
                    and surface.target.virtual
                )
            )
        ):
            snap = endpoint.snapshot()
            if receipt is not None and adb and window_changed(snap):
                raise Fault("target_changed")
            if (
                adb
                and receipt is not None
                and receipt.editor is not None
                and snap.get("complete") is not True
            ):
                # A partial tree can still show a mask or another target.
                # A focus-only read may survive unrelated OEM truncation.
                receipt.editor.veto_change(snap)
                if not live():
                    raise Fault("stale_touch")
                snap = endpoint.focus_snapshot()
                if snap.get("complete") is not True:
                    receipt.editor.veto_change(snap)
            scene = self.gateway.policy.local_scene(
                snap, display=endpoint.display, width=endpoint.width, height=endpoint.height
            )
            if data["op"] == "copy":
                text = selection(snap, scene)
                if not live():
                    raise Fault("display_changed")
                return {"text": text}
            if (
                receipt is not None
                and snap.get("complete") is True
                and (
                    receipt.editor is not None
                    or (not scene.protected and any(n["editable"] for n in scene.nodes))
                )
            ):
                receipt.verify(snap, scene)
            if adb and action == "text" and receipt is not None and receipt.editor is not None:
                # The USB owner route takes a second, focus-only observation.
                # Never let it silently rebind a queued insertion to another view.
                fields["_editor_session"] = receipt.editor.session
            point = calculator_tap(scene, action, fields)
            if not point and secure and not scene.protected:
                point = companion_pad(snap, scene, action, fields)
            if point:
                action, fields = "tap", point
            elif action == "text" and not adb and not secure:
                focused_editor(snap, scene)
        if not live():
            raise Fault("stale_touch" if receipt is not None else "display_changed")
        fields["_live"] = live
        surface.device.revision += 1
        try:
            dispatch = endpoint.manual_dispatch if adb or secure else endpoint.dispatch
            outcome = dispatch(action, fields)
            if outcome.get("dispatched") is not True:
                raise Fault("dispatch_outcome_unknown")
        except Exception as exc:
            if action == "launch" and (
                (
                    isinstance(exc, PermissionError)
                    and str(exc) == "package_active_on_another_display"
                )
                or (isinstance(exc, EngineError) and str(exc) == "display_tasks_unverified")
            ):
                # These exact preflight failures happen before sending any command.
                raise Fault(str(exc)) from None
            if isinstance(exc, PermissionError):
                if str(exc) in ("owner_keyboard_required", "target_changed"):
                    raise Fault(str(exc)) from None
                if action == "text" and str(exc) in (
                    "fresh_focus_required",
                    "unicode_input_unavailable",
                ):
                    raise Fault("editor_unverified") from None
                if action in ("tap", "swipe") and str(exc) == "touch_unavailable":
                    raise Fault("touch_unavailable") from None
            raise Fault("dispatch_outcome_unknown") from None
        if action == "text" and outcome.get("verified") is False:
            raise Fault("input_unverified")
        return {"dispatched": True}

    def close(self):
        self._closing.set()
        for state in self.gateway.pool.states():
            if contact := state.contact:
                contact.cancel()
        self.transfers.invalidate()
        self.pairing.close()
        self.enrollment.close()
        self.playbooks.close()
        self.rehearsal.close()
        with self._guard:
            self._grants.clear()
            panes, self._panes = self._panes, {}
        for owner, surface in panes.items():
            self.gateway.pool.release(owner, surface)
