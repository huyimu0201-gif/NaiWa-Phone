# SPDX-License-Identifier: Apache-2.0
"""One-action gateway. All control transports share these dispatch and cancellation checks."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time
from collections import OrderedDict
from pathlib import Path

from .audit import Journal
from .contract import CATALOG, Fault, action_of, validated
from .demo import DemoProvider
from .engine.input import InputGuardRejected, LaunchConflict, LaunchUnverified, agent_target
from .lease import Lease, View
from .playbooks import Trace
from .pool import LocalReview, Pool
from .safety import Policy, SafetyError
from .safety.mode import ApprovalMode

_CLIENT_NAMES = {
    "codex": ("codex", "openai-codex"),
    "claude": (
        "claude",
        "claudeai",
        "claudecode",
        "claudedesktop",
        "anthropic-claude",
        "anthropic-ai-claude",
    ),
    "cursor": ("cursor", "cursoragent", "cursoride"),
    "dsh": ("dsh", "deepseek-dsh", "deepseek-ai-dsh", "deepseek-shell"),
    "muse": ("muse-code", "musecode", "muselink", "muse-link"),
    "agy": ("agy", "antigravity", "google-antigravity", "googleantigravity"),
}


def client_kind(value: object) -> str:
    """Self-reported display hint only. Never forward free-form client metadata."""
    if type(value) is not str or len(value) > 64 or not value.isascii() or not value.isprintable():
        return "agent"
    # Match whole product prefixes, including scoped packages and versioned builds.
    # The stdio bridge sends the enum through initialize again, so keep it idempotent.
    key = re.sub(r"[-_ ./@]+", "-", value.strip().lower().removeprefix("@"))
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key):
        return "agent"
    if key == "deepseek":
        return "dsh"
    for kind, names in _CLIENT_NAMES.items():
        if key == kind or any(key == name or key.startswith(name + "-") for name in names):
            return kind
    return "agent"


class Gateway:
    def __init__(
        self,
        pool: Pool,
        policy: Policy | None = None,
        audit_dir: Path | None = None,
        *,
        approval_mode: str | None = None,
        approval_path: Path | None = None,
        disabled_tools=(),
    ):
        self.disabled_tools = frozenset(disabled_tools)
        if self.disabled_tools.difference(CATALOG):
            raise Fault("unknown_tool")
        self.pool = pool
        self.policy = policy or Policy()
        self.approval = ApprovalMode(approval_mode, approval_path)
        self.audit_dir = audit_dir
        self._lock = threading.Lock()
        self._journals: OrderedDict[str, Journal] = OrderedDict()
        self._lanes: OrderedDict[str, tuple[dict, float]] = OrderedDict()

    def activity(self, task, client, lease, action, phase, steps):
        # An untrusted device argument never becomes a desktop label. Record a
        # lane only after the pool has granted a lease for an actual target.
        with self._lock:
            previous = self._lanes.get(task)
            if (
                phase == "done"
                and previous
                and previous[0]["phase"] in {"denied", "error", "handoff"}
            ):
                # A released lease must neither look successful for six seconds
                # nor remain a candidate for a future handoff on this device.
                del self._lanes[task]
                return
            if lease:
                target = lease.surface.target
                row = dict(task=task, client=client, device=target.device, virtual=target.virtual)
            elif previous:
                row = previous[0].copy()
            else:
                return
            row.update(action=action, phase=phase, steps=steps)
            self._lanes[task] = (row, time.monotonic() + 6 if phase == "done" else 0)
            while len(self._lanes) > 128:
                # Preserve active lanes when a client closes tasks in quick succession.
                oldest = next((k for k, (_, end) in self._lanes.items() if end), None)
                self._lanes.pop(oldest or next(iter(self._lanes)))

    def agents(self, reviews: list[dict], handoffs: list[str]) -> list[dict]:
        pending = {row["task"] for row in reviews if "task" in row}
        now = time.monotonic()
        with self._lock:
            for key, (_, end) in list(self._lanes.items()):
                if end and end <= now:
                    self._lanes.pop(key)
            rows = [row.copy() for row, _ in self._lanes.values()]
        for row in rows:
            if row["phase"] == "done":
                continue
            if row["task"] in pending:
                row["phase"] = "approval_pending"
            elif row["device"] in handoffs:
                row["phase"] = "handoff"
        return rows

    def journal(self) -> Journal:
        journal = Journal(self.audit_dir)
        journal.trace = Trace()
        with self._lock:
            self._journals[journal.task] = journal
            while len(self._journals) > 128:
                oldest = next(
                    (k for k in self._journals if k not in self._lanes or self._lanes[k][1]), None
                )
                self._journals.pop(oldest or next(iter(self._journals)))
        return journal

    def audit_index(self, agents=()):
        phases = {row["task"]: row["phase"] for row in agents}
        with self._lock:
            journals = [j for j in self._journals.values() if j.total]
        return [j.summary(phases.get(j.task)) for j in journals]

    def local_transfer(self, device: str, take: bool, *, initiator: str | None = None):
        """A requesting Agent records its own action. Record its effect on other leases."""
        with self._lock:
            journals = [
                self._journals[task]
                for task, (row, end) in self._lanes.items()
                if not end
                and row["device"] == device
                and task != initiator
                and task in self._journals
            ]
        action = "handoff" if take else "resume"
        tool = "desktop_takeover" if take else "desktop_resume"
        for journal in journals:
            journal.record(
                "peer_handoff" if initiator else tool,
                action,
                "handoff" if take else "resumed",
                0,
            )
            with self._lock:
                if event := self._lanes.get(journal.task):
                    lane, end = event
                    if not end and lane["device"] == device:
                        lane.update(action=action, phase="working", steps=journal.total)

    def reusable(self, task):
        with self._lock:
            journal = self._journals.get(task)
            if (
                not journal
                or not journal.total
                or journal.failed
                or journal.summary()["phase"] != "done"
            ):
                raise Fault("no_reusable_task")
            return journal.trace.build(task)

    def report(self, task):
        with self._lock:
            if task not in self._journals:
                raise Fault("unknown_task")
            journal = self._journals[task]
        return journal.report(desktop=True)

    def client(self):
        return Client(self)


def _error(exc: Exception) -> Fault:
    # Only enumerate safe public codes. Device values, OS errors and tracebacks stay local.
    if isinstance(exc, Fault):
        return exc
    if isinstance(exc, SafetyError):
        return Fault(exc.code)
    from .engine import PUBLIC_ERRORS, EngineError

    if isinstance(exc, EngineError) and str(exc) in PUBLIC_ERRORS:
        return Fault(str(exc))
    if isinstance(exc, PermissionError):
        return Fault("operation_denied")
    if isinstance(exc, ValueError):
        return Fault("invalid_request")
    return Fault("device_unavailable")


class Client:
    def __init__(self, gateway: Gateway):
        self.gateway = gateway
        self.owner = secrets.token_urlsafe(18)
        self._serial = threading.Lock()
        self._disconnected = threading.Event()
        self._cancel = threading.Event()
        self._review: LocalReview | None = None
        self._lease: Lease | None = None
        self.audit = gateway.journal()
        self._risk = self._decision = "none"
        self._sent = False
        self._kind = "agent"
        self.rehearsal_review = False
        self.local_playbook = False
        self.trusted_intent = ""
        self.trusted_intent_source = ""

    def identify(self, name: object):
        self._kind = client_kind(name)

    def _activity(self, action, phase):
        self.gateway.activity(
            self.audit.task, self._kind, self._lease, action, phase, self.audit.total
        )

    def live(self) -> bool:
        return not self._disconnected.is_set() and not self._cancel.is_set()

    def can_publish(self, session: str) -> bool:
        """No waiting behind device.io while a screenshot or action is in flight."""
        lease = self._lease
        if (
            not self.live()
            or lease is None
            or not isinstance(session, str)
            or not session.isascii()
            or not secrets.compare_digest(session, lease.session)
        ):
            return False
        surface = lease.surface
        state = surface.device
        with state.ownership:
            return (
                lease is self._lease
                and self.owner in surface.owners
                and (self.owner, surface.target.virtual) in state.agents
                and state.surfaces.get(surface.target.virtual) is surface
                and surface.online()
                and not surface.video.closed
                and not state.gate.taken_over
                and lease.epoch == state.gate.epoch
                and self.live()
            )

    def _release(self):
        lease, self._lease = self._lease, None
        if lease:
            self.gateway.pool.release(self.owner, lease.surface)

    def disconnect(self):
        """May be called by a transport while this client's review is waiting."""
        self._disconnected.set()
        if self._serial.acquire(blocking=False):
            try:
                self._activity("close", "done")
                self.audit.trace.finished = True
                self._release()
            finally:
                self._serial.release()

    def call(self, name: str, args: dict | None = None, cancel: threading.Event | None = None):
        fields = validated(name, args if args is not None else {})
        disabled = self.gateway.disabled_tools
        if name in disabled or (name == "phone_step" and "phone_" + fields["action"] in disabled):
            raise Fault("tool_disabled")
        if not self._serial.acquire(blocking=False):
            if name == "phone_handoff":
                handoff = self._handoff(fields["session"])
                self.audit.record(name, "handoff", "handoff", 0)
                self._activity("handoff", "working")
                return handoff
            if name != "phone_close":
                raise Fault("client_busy")
            self._cancel.set()
            # Wait for the revoked action to finish its audit and release the lease
            # here. A successful close must never leave the owner's endpoint live.
            self._serial.acquire()
        started = time.monotonic()
        action = name.removeprefix("phone_")
        self._risk = self._decision = "none"
        self._sent = False
        self._cancel = cancel or threading.Event()
        status = "error"
        owner_blocked = False
        input_length = None
        try:
            if not self.live():
                raise Fault("client_disconnected")
            if name not in CATALOG:
                raise Fault("invalid_tool")
            action, payload = action_of(name, fields)
            if action == "text":
                input_length = len(payload["text"])
            # Closing a lease is bookkeeping. Do not overwrite a refusal or error with
            # a transient "working" state before retiring the lane below.
            if name != "phone_close":
                self._activity(action, "working")
            result, status = self._execute(name, fields, action, payload)
            if name == "phone_step":
                result["elapsed_ms"] = round((time.monotonic() - started) * 1000, 2)
            if not self.live():
                raise Fault("client_disconnected")
            if (
                isinstance(result, dict)
                and "session" in result
                and not self.can_publish(result["session"])
            ):
                raise Fault("stale_session")
            return result
        except Exception as exc:
            status = (
                "unknown" if self._sent else ("denied" if self._decision == "denied" else "blocked")
            )
            owner_blocked = (
                status == "blocked" and isinstance(exc, SafetyError) and exc.code == "human_control"
            )
            if self._sent:
                self.audit.trace.invalid = True
                # Failure after entering the device write boundary is never a retry instruction.
                raise Fault("dispatch_outcome_unknown") from None
            raise _error(exc) from None
        finally:
            try:
                self.audit.record(
                    name,
                    action,
                    status,
                    (time.monotonic() - started) * 1000,
                    risk=self._risk,
                    decision=self._decision,
                    input_length=input_length,
                    owner_blocked=owner_blocked,
                )
                if name == "phone_close":
                    self._activity(action, "done")
                    self.audit.trace.finished = True
                    self.audit = self.gateway.journal()
                elif owner_blocked and not self.audit.failed:
                    self._activity(action, "handoff")
                else:
                    failed = status in {"error", "unknown", "blocked"} or self.audit.failed
                    phase = "denied" if status == "denied" else "error" if failed else "working"
                    self._activity(action, phase)
            finally:
                if self._review:
                    self._review.ready.set()
                    self._review = None
                self._serial.release()
                if self._disconnected.is_set():
                    self.disconnect()

    def _connect(self, fields: dict | None = None) -> Lease:
        old = self._lease
        if old:
            t = old.surface.target
            if fields and (
                fields["device"] not in ("", t.device)
                or fields["route"] not in ("auto", t.route)
                or any(fields[k] != getattr(t, k) for k in ("virtual", "profile", "codec", "fps"))
            ):
                raise Fault("close_before_switching")
            gate = old.surface.device.gate
            with old.surface.device.io:
                old.surface.require()
                if gate.epoch == old.epoch:
                    old.validate()
                    return old
                gate.check(gate.epoch)
                surface = old.surface
        else:
            surface = self.gateway.pool.acquire(
                self.owner, fields or validated("phone_connect", {})
            )
        lease = Lease(
            surface,
            self.gateway.policy,
            surface.device.gate.epoch,
            strict=lambda: self.gateway.approval.mode == "strict",
            active=self.live,
        )
        try:
            lease.validate()
        except BaseException:
            # A takeover can win during a slow first connection. A failed
            # request must not leave a phantom Agent holding either display.
            if not old:
                self.gateway.pool.release(self.owner, surface)
            raise
        self._lease = lease
        self.audit.bind(surface.target.device, self._kind, surface.target.brand)
        return self._lease

    def _handoff(self, session: str):
        lease = self._lease
        if not lease or not session.isascii() or not secrets.compare_digest(lease.session, session):
            raise Fault("stale_session")
        device = lease.surface.target.device
        changed, _ = self.gateway.pool.transfer(device, True, epoch=lease.epoch, owner=self.owner)
        if changed:
            self.gateway.local_transfer(device, True, initiator=self.audit.task)
        return {"human": True, "resume": "local_only"}

    def _execute(self, name, fields, action, payload):
        if name == "phone_close":
            self._release()
            return "Closed", "closed"
        if name == "phone_list_devices":
            return {"devices": self.gateway.pool.list_devices()}, "observed"
        if name == "phone_checkup":
            choice = dict(fields)
            if self._lease and not choice["device"] and choice["route"] == "auto":
                choice["device"] = self._lease.surface.target.device
            return self.gateway.pool.checkup(choice), "observed"
        if name == "phone_handoff":
            return self._handoff(fields["session"]), "handoff"
        if action in ("read", "see", "elements", "find_package", "connect"):
            lease = self._connect(fields if action == "connect" else None)
            lease.validate(fields.get("session", ""))
            if action == "find_package":
                return lease.packages(fields["query"]), "observed"
            if action == "see" and fields["wait_ms"] and lease.latest:
                lease.wait(
                    lease.latest.revision, time.monotonic() + fields["wait_ms"] / 1000, self.live
                )
            mode = {
                "read": "compact",
                "see": "image",
                "elements": "elements",
                "connect": "connect",
            }[action]
            with lease.surface.device.io:
                result = lease.expose(lease.inspect(), mode, query=fields.get("query", ""))
                self.audit.trace.observe(lease.surface.target.virtual, lease.latest)
                if mode == "connect":
                    result["task"] = self.audit.task
                elif lease.failures >= 2 and not result["protected"]:
                    # A new, explicit observation releases the Verify Gate.
                    lease.failures = 0
            status = "connected" if action == "connect" else "observed"
            return result, "protected" if result["protected"] else status
        lease = self._lease
        if lease is None:
            raise Fault("connect_first")
        lease.validate(fields["session"])
        state = lease.surface.device
        if not state.writer.acquire(blocking=False):
            raise Fault("device_busy")
        try:
            if lease.failures >= 2:
                raise Fault("verify_gate")
            try:
                result = self._act(
                    lease,
                    action,
                    payload,
                    fields["wait_ms"],
                    "compact" if name == "phone_step" else "image",
                )
            except Exception:
                if self._sent:
                    lease.failures += 1
                raise
            lease.failures = 0 if result["ready"] else lease.failures + 1
            if lease.failures >= 2:
                lease.latest = None
                lease.refs.clear()
                result["verifyGate"] = "observe_again"
            return result, "ready" if result["ready"] else (
                "protected" if result["protected"] else "refreshing"
            )
        finally:
            state.writer.release()

    def _approve(self, lease: Lease, view: View, op: str, payload: dict, reason: str):
        surface = lease.surface
        state = surface.device
        # Salt the binding. A local prompt has no text body, secrets, session or draft.
        evidence = [
            self.owner,
            lease.session,
            surface.target.device,
            lease.epoch,
            view.stamp,
            view.scene.fingerprint,
            op,
            payload,
        ]
        binding = hashlib.blake2b(
            json.dumps(evidence, sort_keys=True, ensure_ascii=False).encode(),
            key=secrets.token_bytes(32),
            digest_size=24,
        ).hexdigest()
        review = dict(
            device=surface.target.device,
            virtual=surface.target.virtual,
            display=view.scene.display,
            operation=op,
            package=view.scene.package,
            task=self.audit.task,
        )
        if op == "click":
            node = payload["node"]
            review["target"] = (node["text"] or node.get("id") or "")[:64]
            box = node["box"]
            review["detail"] = (
                f"位置 ({payload['x']},{payload['y']}) · 框 {box[0]},{box[1]}-{box[2]},{box[3]}"
            )
        elif op == "launch":
            review["target"] = payload["package"]
            review["detail"] = f"启动 {payload['package']}"
        elif op == "key":
            review["target"] = payload["name"]
            review["detail"] = f"按键 {payload['name']}"
        elif op == "tap":
            review["target"] = f"{payload['x']},{payload['y']}"
            review["detail"] = f"坐标 ({payload['x']},{payload['y']}) · {payload.get('ms', 35)} ms"
        elif op == "swipe":
            review["target"] = f"{payload['x']},{payload['y']}"
            dx = payload["x2"] - payload["x"]
            dy = payload["y2"] - payload["y"]
            direction = (
                ("向右" if dx > 0 else "向左")
                if abs(dx) >= abs(dy)
                else ("向下" if dy > 0 else "向上")
            )
            review["detail"] = (
                f"{direction}滑动 · ({payload['x']},{payload['y']}) → "
                f"({payload['x2']},{payload['y2']}) · {payload.get('ms', 300)} ms"
            )
        elif op == "text":
            # Never disclose typed text or secrets in approval metadata.
            mode = payload.get("mode", "insert")
            mode_label = {"insert": "插入文字", "replace": "替换文字", "clear": "清空内容"}.get(
                mode, mode
            )
            review["detail"] = (
                "清空输入框"
                if mode == "clear"
                else f"{mode_label} · {len(payload.get('text', ''))} 字符（内容不展示）"
            )
        if self.trusted_intent:
            clean_intent = re.sub(
                r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069\ufeff]",
                " ",
                self.trusted_intent,
            ).strip()[:120]
            if clean_intent:
                review["intent"] = clean_intent
                review["intent_source"] = (
                    self.trusted_intent_source
                    if self.trusted_intent_source in ("playbook", "local")
                    else "local"
                )

        stale = False

        def current(verify: bool) -> bool:
            # A wrong screen must never become approvable again by navigating
            # back to it. Only the owning client can request a fresh observation.
            nonlocal stale
            if stale or not self.live():
                return False
            try:
                # Do not turn status refreshes into phone or visual-model
                # polling. The demo is entirely in memory; a real allowance
                # obtains fresh evidence here and again before dispatch.
                if verify or type(surface.target.provider) is DemoProvider:
                    self._verify(lease, view, op, payload, reason)
                else:
                    lease.validate()
                    stale = surface.stamp() != view.stamp
            except Exception:
                stale = True
            return not stale

        with state.io:
            state.review = self._review = LocalReview(review, current)
        self._risk = reason
        self._decision = "pending"
        try:
            state.gate.approve(
                reason,
                epoch=lease.epoch,
                binding=binding,
                alive=lambda: self.live() and surface.online(),
            )
            self._decision = "allowed"
        except SafetyError as exc:
            self._decision = "denied" if exc.code == "approval_denied" else "revoked"
            raise
        finally:
            with state.io:
                state.review = None

    @staticmethod
    def _input_allowed(endpoint, scene, op: str, args: dict) -> bool:
        if op not in ("click", "tap", "swipe", "key", "text"):
            return True
        if not agent_target(scene, op, args):
            return False
        guard = getattr(endpoint, "can_guard_input", None)
        return not callable(guard) or bool(guard(scene, op, args))

    @staticmethod
    def _verify(lease: Lease, before: View, op: str, args: dict, risk: str) -> View:
        current = lease.inspect()
        endpoint = lease.surface.require()
        if (
            current.stamp != before.stamp
            or current.scene.protected
            or current.scene.fingerprint != before.scene.fingerprint
            or not Client._input_allowed(endpoint, current.scene, op, args)
            or lease.policy.classify(
                current.scene, op, args, strict=lease.strict(), history=lease.surface.device.history
            )
            != risk
        ):
            raise Fault("target_changed")
        return current

    def _act(self, lease: Lease, op: str, args: dict, wait_ms: int, mode: str):
        surface = lease.surface
        state = surface.device
        with state.io:
            before = lease.inspect()
            if before.scene.reason in ("payment", "password"):
                lease.latest = None
                lease.refs.clear()
                raise Fault(
                    "payment_blocked" if before.scene.reason == "payment" else "screen_protected"
                )
            lease.evidence(before)
            if op == "click":
                args = lease.target(args, before)
            endpoint = surface.require()
            if not self._input_allowed(endpoint, before.scene, op, args):
                lease.latest = None
                lease.refs.clear()
                raise Fault("screen_protected")
            risk = lease.policy.classify(
                before.scene, op, args, strict=lease.strict(), history=lease.surface.device.history
            )
            self._risk = risk or "none"
            review = (
                (self.local_playbook and risk)
                or self.gateway.approval.required(risk, before.scene.source)
                or (
                    self.rehearsal_review and type(surface.target.provider) is DemoProvider and risk
                )
            )
            # A request consumes this observation even when the user declines.
            lease.latest = None
            lease.refs.clear()
            if not review:
                # Dispatch from this fresh observation without an extra device round trip.
                current = before
                data, elapsed = self._dispatch(lease, current, op, args)
        if review:
            self._approve(lease, before, op, args, risk)
            with state.io:
                # An approval releases the I/O lock. Refresh the same-thread focus
                # proof and check all the evidence after the person has decided.
                try:
                    current = self._verify(lease, before, op, args, risk)
                except Exception:
                    self._decision = "revoked"
                    self._review.failure = "target_changed"
                    raise
                self._review.failure = None
                self._review.ready.set()
                data, elapsed = self._dispatch(lease, current, op, args, reviewed=True)
        response = lease.feedback(current, op, args, data, mode, wait_ms, self.live)
        # Capture only stable, projected identifiers. Never persist a screen label,
        # typed value, review ticket or pixel coordinate in a reusable task.
        scene = before.scene
        node = args.get("node")
        if op in ("text", "tap"):
            candidates = [
                n
                for n in scene.nodes
                if n["enabled"]
                and (
                    (op == "text" and n["editable"] and n["focused"])
                    or (
                        op == "tap"
                        and (n["clickable"] or n["editable"])
                        and n["box"][0] <= args["x"] < n["box"][2]
                        and n["box"][1] <= args["y"] < n["box"][3]
                    )
                )
            ]
            node = candidates[0] if len(candidates) == 1 else None
        self.audit.trace.record(
            op,
            args["package"] if op == "launch" else scene.package,
            node,
            ready=response["ready"],
            safe=not risk
            and scene.source == "access"
            and not args.get("expected_title")
            and (op != "text" or (scene.matches_text("") and args.get("mode") != "clear")),
        )
        response["dispatch_ms"] = round(elapsed, 2)
        return response

    def _dispatch(self, lease: Lease, current: View, op: str, args: dict, *, reviewed=False):
        """Consume the current thread's proof while still holding the device I/O lock."""
        surface = lease.surface
        state = surface.device
        if not self.live():
            raise Fault("client_disconnected")
        if self.audit.failed:
            raise Fault("audit_unavailable")
        if op == "text" and lease.strict():
            try:
                state.history.reserve(args["text"], args["mode"])
            except SafetyError as exc:
                # Revalidation covered the exact text and editor. Retain the
                # existing prefix, never the approved value or an approval flag.
                if not reviewed or exc.code != "unsafe_text":
                    raise
        operation = "tap" if op == "click" else op
        safe_args = {
            k: v
            for k, v in args.items()
            if k not in ("ref", "node", "expected_title", "expected_text")
        }
        lease.validate()
        if not self.live() or current.stamp != surface.stamp():
            raise Fault("observe_again")
        state.revision += 1
        self._sent = True
        start = time.monotonic()
        safe_args["_live"] = lambda: (
            self.live()
            and state.gate.epoch == lease.epoch
            and surface.online()
            and current.stamp[1] == surface.video.generation
        )
        try:
            data = surface.require().dispatch(operation, safe_args)
        except InputGuardRejected:
            # Only raised before KEY or DOWN. A revoked gesture after DOWN
            # keeps the uncertain outcome, even if CANCEL succeeded.
            self._sent = False
            if reviewed:
                self._decision = "revoked"
            raise Fault("screen_protected") from None
        except (LaunchConflict, LaunchUnverified) as exc:
            # Only the Android launch preflight can prove nothing was sent.
            # Keep ambiguous transport errors behind the no-replay boundary.
            if operation != "launch":
                raise
            self._sent = False
            raise Fault(
                "package_active_on_another_display"
                if isinstance(exc, LaunchConflict)
                else "display_tasks_unverified"
            ) from None
        elapsed = (time.monotonic() - start) * 1000
        if data.get("dispatched") is not True:
            raise Fault("dispatch_outcome_unknown")
        return data, elapsed
