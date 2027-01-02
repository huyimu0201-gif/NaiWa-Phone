# SPDX-License-Identifier: Apache-2.0
"""A classification is either automatic, reviewable by a local person, or denied."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import replace
from fnmatch import fnmatchcase

from .payment import password_screen, payment_screen
from .projection import SYSTEM, can_visual, project
from .scene import Scene, inside, overlaps
from .text import (
    InputHistory,
    SafetyError,
    compact,
    guard_text,
    risk_label,
    strongest,
    validate_text,
)
from .visual import Visual

_PACKAGE = re.compile(r"[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)*")
_PROTECTED = re.compile(
    r"wallet|bank|authenticator|password|payment|passkey|keyguard|lockscreen|"
    r"alipay|unionpay|paypal|(?:^|\.)(?:otp|vault|mfa|totp)(?:\.|$)",
    re.I,
)
_NAV = re.compile(
    r"(?:搜索|搜尋|查找)(?:城市|城市或国家|内容|結果|结果|框|栏|按钮)?|"
    r"返回|取消|关闭|上一页|下一页|详情|列表|菜单|首页|更多|后退|浏览|查看详情|"
    r"search(?:bar|button|field|box|view|results)?|find|back|menu|cancel|close|home|"
    r"details|nextpage|previouspage|more|list|navigateup|buscar|recherche|suche|検索|검색|поиск"
)
_TOGGLE = re.compile(r"switch|checkbox|toggle|radiobutton|seekbar", re.I)
_KEYS = {"home", "back", "recent", "escape", "up", "down", "left", "right", "tab"}
_SPECIAL = {"enter", "space", "delete"}
_SEND = frozenset(
    compact(s)
    for s in "发送 發送 传送 傳送 寄出 send envoyer enviar senden 送信 전송 보내기 отправить إرسال أرسل भेजें kirim".split()
)


def _require(condition: bool, reason: str = "target_unverified") -> None:
    if not condition:
        raise SafetyError(reason)


def _point(scene: Scene, args: dict, suffix: str = "") -> tuple[int, int]:
    x, y = args.get("x" + suffix), args.get("y" + suffix)
    _require(
        type(x) is int and type(y) is int and 0 <= x < scene.width and 0 <= y < scene.height,
        "invalid_coordinates",
    )
    return x, y


def _hits(scene: Scene, point: tuple[int, int]) -> list[int]:
    x, y = point
    return [
        i
        for i, n in enumerate(scene.nodes)
        if n["enabled"] and inside((x, y, x + 1, y + 1), n["box"])
    ]


def _risk(scene: Scene, indexes: list[int]) -> str | None:
    # A button may be labelled by children outside its center. Evaluate their
    # whole original captions, and reconstruct split action words in visual order.
    if not indexes:
        return None
    if len(indexes) == 1:
        return scene._risks[indexes[0]]
    ordered = sorted(
        (scene.nodes[i] for i in indexes), key=lambda n: (n["window"], n["box"][1], n["box"][0])
    )
    return strongest(
        *(scene._risks[i] for i in indexes), risk_label("".join(n["text"] for n in ordered))
    )


def _expected(scene: Scene, op: str, args: dict) -> None:
    title, text = args.get("expected_title", ""), args.get("expected_text", "")
    _require(type(title) is str and type(text) is str, "invalid_expectation")
    if not title and not text:
        return
    _require(op in ("text", "click") and 0 < len(title) <= 128, "invalid_expectation")
    _require((op == "click") == bool(text), "invalid_expectation")
    guard_text(title)
    _require(scene._editor is not None, "editor_unverified")
    window = scene._editor.identity[2]
    headings = [
        node
        for i, node in enumerate(scene.nodes)
        if i in scene._exact
        and node["enabled"]
        and not node["editable"]
        and node["window"] == window
        and node["box"][3] <= 0.20 * scene.height
        and node["text"] == title
    ]
    _require(len(headings) == 1, "title_mismatch")
    if text:
        guard_text(text)
        _require(scene.matches_text(text), "draft_mismatch")
        buttons = [
            node
            for node in scene.nodes
            if node["enabled"]
            and node["clickable"]
            and node["window"] == window
            and compact(node["text"]) in _SEND
        ]
        _require(len(buttons) == 1 and args.get("node") == buttons[0], "target_unverified")


def _text(scene: Scene, args: dict) -> str | None:
    text, mode = args.get("text"), args.get("mode", "insert")
    _require(scene._editor is not None, "editor_unverified")
    _require(mode in ("insert", "replace", "clear"), "invalid_edit")
    if mode == "clear":
        _require(text == "", "invalid_edit")
        return "delete"
    guard_text(text)
    if mode == "insert":
        scene._editor.check_insert(text)
        if scene._editor.selected:
            return "overwrite"
    elif not scene.matches_text(""):
        return "overwrite"
    i = next(i for i, n in enumerate(scene.nodes) if n["editable"] and n["focused"])
    return scene._risks[i]


def _gesture(scene: Scene, op: str, args: dict) -> str | None:
    for dim, expected in (("width", scene.width), ("height", scene.height)):
        current = args.get(dim, expected)
        _require(type(current) is int and current == expected, "size_mismatch")
    start = _point(scene, args)
    end = _point(scene, args, "2") if op == "swipe" else start
    ms = args.get("ms", 300 if op == "swipe" else 35)
    _require(type(ms) is int and 10 <= ms <= 5000, "invalid_duration")
    left, right = sorted((start[0], end[0]))
    top, bottom = sorted((start[1], end[1]))
    _require(
        not any(overlaps((left, top, right + 1, bottom + 1), m) for m in scene.masks),
        "masked_region",
    )
    hits = _hits(scene, start)
    target_indexes = [i for i in hits if scene.nodes[i]["clickable"] or scene.nodes[i]["editable"]]
    if op == "click":
        matches = [i for i in target_indexes if scene.nodes[i] == args.get("node")]
        _require(len(matches) == 1)
        target = scene.nodes[matches[0]]
        _require(sum(scene.nodes[i]["box"] == target["box"] for i in target_indexes) == 1)
    if op == "swipe":
        finish = _hits(scene, end)
        reason = _risk(scene, hits + finish)
        if reason:
            return reason
        if not (
            100 <= ms <= 900
            and bottom - top >= max(36, 1.6 * (right - left))
            and any(scene.nodes[i]["scrollable"] and i in finish for i in hits)
        ):
            return "unverified_swipe"
        return None
    if not target_indexes:
        _require(scene.source != "visual")
        return _risk(scene, hits) or "unknown"
    if op == "tap":
        target = min(
            (scene.nodes[i] for i in target_indexes),
            key=lambda n: (n["box"][2] - n["box"][0]) * (n["box"][3] - n["box"][1]),
        )
    contained = [
        i
        for i, node in enumerate(scene.nodes)
        if node["window"] == target["window"] and inside(node["box"], target["box"])
    ]
    reason = _risk(scene, list(dict.fromkeys(hits + contained)))
    if reason:
        return reason
    if ms >= 450:
        return "long_press"
    if any(_TOGGLE.search(scene.nodes[i]["class"]) for i in hits + contained):
        return "permission"
    if len(target_indexes) > 1:
        return "ambiguous"
    if target["editable"]:
        return None
    words = [scene.nodes[i]["text"] for i in contained if scene.nodes[i]["text"]]
    if len(words) == 1 and _NAV.fullmatch(compact(words[0])):
        return None
    if not words and _NAV.fullmatch(compact(target["id"])):
        return None
    return "unknown"


class Policy:
    """Extra package globs can only extend the built-in protected set."""

    def __init__(self, blocked_apps: Iterable[str] = (), visual: Visual | None = None):
        if isinstance(blocked_apps, str):
            blocked_apps = (blocked_apps,)
        patterns = tuple(blocked_apps)
        if any(
            type(p) is not str or not re.fullmatch(r"[A-Za-z0-9_.*?]{1,255}", p) for p in patterns
        ):
            raise ValueError("invalid_blocked_app")
        self._blocked = tuple(p.casefold() for p in patterns)
        self._visual = visual

    def is_blocked(self, package: str) -> bool:
        return self.excluded(package) or bool(_PROTECTED.search(package))

    @staticmethod
    def _invalid_package(package: str) -> bool:
        return type(package) is not str or len(package) > 255 or not _PACKAGE.fullmatch(package)

    def excluded(self, package: str) -> bool:
        return self._invalid_package(package) or any(
            fnmatchcase(package.casefold(), rule) for rule in self._blocked
        )

    def project(
        self, snapshot: dict, *, display: int, width: int, height: int, manual: bool = False
    ) -> Scene:
        return project(
            snapshot, display, width, height, self.is_blocked, self._visual, manual=manual
        )

    def local_scene(self, snapshot, *, display, width, height):
        return project(
            snapshot, display, width, height, self._invalid_package, None, manual=True, relaxed=True
        )

    def agent_scene(self, snapshot, *, strict, display, width, height):
        allow_help = isinstance(snapshot, dict) and not self.is_blocked(snapshot.get("package"))
        if password_screen(snapshot, allow_help=allow_help):
            return Scene(
                display, width, height, "payment" if payment_screen(snapshot) else "password"
            )
        # Never promote malformed, incomplete, stale or explicitly sensitive
        # evidence. Relax only label redaction on a fully validated observation.
        scene = project(
            snapshot,
            display,
            width,
            height,
            self._invalid_package,
            self._visual,
            relaxed=not strict,
            agent=True,
        )
        if strict and scene.reason == "sensitive_content" and snapshot.get("nodes"):
            scene = project(
                snapshot,
                display,
                width,
                height,
                self._invalid_package,
                None,
                relaxed=True,
                agent=True,
            )
            if not scene.protected:
                scene = replace(scene, _guard=scene._guard or "guarded")
        if scene.package and self.is_blocked(scene.package) and not scene.protected:
            scene = replace(scene, _guard=scene._guard or "guarded")
        return scene

    def can_visual(self, snapshot: dict, *, display: int, width: int, height: int) -> bool:
        return can_visual(snapshot, display, width, height, self.is_blocked, self._visual)

    def classify(
        self, scene: Scene, op: str, args: dict, *, strict=True, history: InputHistory | None = None
    ) -> str | None:
        """Return a local review category, None for a safe action, or a hard denial."""
        _require(not scene.protected, "screen_protected")
        _require(
            type(args) is dict and op in ("click", "tap", "swipe", "key", "text", "launch"),
            "invalid_operation",
        )
        blocked = self._invalid_package
        if scene.source == "empty":
            _require(
                op == "launch" and scene.display > 0 and scene.reason == "empty_virtual",
                "empty_display",
            )
        else:
            _require(not blocked(scene.package), "blocked_app")
        _expected(scene, op, args)
        if op == "launch":
            package = args.get("package")
            _require(not blocked(package) and "." in package, "blocked_app")
            if self.is_blocked(package):
                return "guarded"
            return scene._guard or ("permission" if SYSTEM.search(package) else None)
        if op == "text":
            if not strict:
                _require(scene._editor is not None, "editor_unverified")
                _require(bool(args.get("text")) != (args.get("mode") == "clear"), "invalid_edit")
                if args.get("mode") == "clear":
                    reason = "delete"
                elif (
                    args.get("mode") == "replace" and not scene.matches_text("")
                ) or scene._editor.selected:
                    reason = "overwrite"
                else:
                    focused = [
                        i for i, n in enumerate(scene.nodes) if n["editable"] and n["focused"]
                    ]
                    reason = _risk(scene, focused)
            else:
                try:
                    reason = _text(scene, args)
                    if history is not None and args["text"]:
                        history.check(args["text"])
                except SafetyError as exc:
                    # The field, target and mode must already be proven. Only
                    # the outbound text heuristic can become a one-shot review.
                    if exc.code != "unsafe_text" or history is None:
                        raise
                    validate_text(args["text"])
                    if args.get("mode", "insert") == "insert":
                        _require(scene._editor.prefix is not None, "selection_unverified")
                    reason = "guarded"
        elif op == "key":
            name = args.get("name")
            _require(type(name) is str and name in _KEYS | _SPECIAL, "invalid_key")
            if name in ("back", "escape", "home", "recent"):
                return scene._guard or ("permission" if SYSTEM.search(scene.package) else None)
            if name == "enter":
                if scene._editor and scene._editor.search:
                    reason = _risk(scene, list(range(len(scene.nodes))))
                else:
                    focused = [i for i, n in enumerate(scene.nodes) if n["focused"]]
                    reason = strongest(
                        "submit", _risk(scene, focused or list(range(len(scene.nodes))))
                    )
            elif name in {"delete", "space"}:
                reason = "edit_key"
            else:
                reason = None
        else:
            reason = _gesture(scene, op, args)
        if scene._guard:
            return scene._guard
        if SYSTEM.search(scene.package):
            return "permission"
        if scene.source == "visual":
            return reason or "visual"
        return reason
