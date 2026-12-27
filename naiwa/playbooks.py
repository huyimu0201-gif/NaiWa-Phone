# SPDX-License-Identifier: Apache-2.0
"""Local Playbooks v1. Data only. Nothing in this format confers authority."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
from contextlib import suppress
from copy import deepcopy
from pathlib import Path

from .contract import Fault
from .demo import CALCULATOR, NOTES, READER
from .engine.input import PACKAGE
from .platforms import _private
from .safety import SafetyError, guard_text

LIMIT = 48 * 1024
MAX_BOOKS = 64
SLOTS = frozenset((NOTES, READER, CALCULATOR))
SUCCESS = {
    "launch": "foreground",
    "verify": "foreground",
    "focus": "focused",
    "click": "changed",
    "text": "matches",
    "confirm": "confirmed",
}
_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,100}")
_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")


def _require(condition, code="invalid_playbook"):
    if not condition:
        raise Fault(code)


def _string(value, limit=160):
    return type(value) is str and 0 < len(value) <= limit and value.strip() and value.isprintable()


def _value(kind, value, *, default=False):
    if kind == "integer":
        return type(value) is int and 0 <= value <= 999
    if kind != "string":
        return False
    if default and value == "":
        return True  # A recorded text field always requires new input.
    if not _string(value, 256):
        return False
    try:
        guard_text(value)
        return True
    except SafetyError:
        return False


def check(book: dict) -> dict:
    """Closed objects at every level, exact types, one scope and one proof per action."""
    _require(
        type(book) is dict
        and set(book) == {"version", "goal", "parameters", "permissions", "steps"}
    )
    _require(type(book["version"]) is int and book["version"] == 1 and _string(book["goal"], 100))
    params, scope, steps = book["parameters"], book["permissions"], book["steps"]
    _require(type(params) is dict and len(params) <= 16)
    for key, field in params.items():
        _require(
            type(key) is str and _NAME.fullmatch(key) and key not in ("constructor", "prototype")
        )
        _require(type(field) is dict and set(field) == {"type", "label", "default"})
        _require(
            _string(field["label"], 48) and _value(field["type"], field["default"], default=True)
        )
    _require(type(scope) is dict and set(scope) == {"screen", "apps", "confirmation"})
    _require(
        scope["screen"] in ("current", "main", "virtual") and type(scope["confirmation"]) is bool
    )
    apps = scope["apps"]
    _require(type(apps) is list and 1 <= len(apps) <= 8)
    _require(all(_string(p, 255) and PACKAGE.fullmatch(p) for p in apps))
    _require(len(set(apps)) == len(apps))
    _require(type(steps) is list and 1 <= len(steps) <= 32)
    used, checkpoints, references = set(), set(), set()
    for step in steps:
        required = {"action", "success", "app", "checkpoint"}
        _require(type(step) is dict and required <= step.keys())
        op, key, app = step["action"], step["checkpoint"], step["app"]
        _require(type(op) is str and op in SUCCESS and step["success"] == SUCCESS[op])
        _require(type(key) is str and _NAME.fullmatch(key) and key not in checkpoints)
        _require(app in apps)
        checkpoints.add(key)
        used.add(app)
        if op == "text":
            required.add("parameter")
            name = step.get("parameter")
            _require(type(name) is str and name in params)
            references.add(name)
        if op == "click" or (op in ("focus", "text") and "selector" in step):
            required.add("selector")
            name = step.get("selector")
            _require(type(name) is str and _ID.fullmatch(name))
        if op == "confirm":
            required.add("note")
            _require(_string(step.get("note")))
        _require(step.keys() == required)
    _require(used == set(apps) and references == params.keys())
    _require(scope["confirmation"] == any(s["action"] == "confirm" for s in steps))
    return book


def bind(book: dict, values: dict, mappings: dict, *, demo: bool):
    params, apps = book["parameters"], book["permissions"]["apps"]
    _require(
        values.keys() == params.keys()
        and all(_value(params[k]["type"], v) for k, v in values.items()),
        "invalid_parameters",
    )
    _require(mappings.keys() == (set() if demo else SLOTS.intersection(apps)), "app_mismatch")
    selected = {name: mappings.get(name, name) for name in apps}
    _require(
        all(_string(v, 255) and PACKAGE.fullmatch(v) for v in selected.values()), "app_mismatch"
    )
    _require(len(set(selected.values())) == len(apps), "app_mismatch")
    return selected


def _make(goal, steps, params, screen="current"):
    controls = [
        dict(action=op, app=package, success=SUCCESS[op], checkpoint=f"step_{i}", **details)
        for i, (op, package, details) in enumerate(steps, 1)
    ]
    return check(
        dict(
            version=1,
            goal=goal,
            parameters=params,
            permissions=dict(
                screen=screen,
                apps=list(dict.fromkeys(s["app"] for s in controls)),
                confirmation=any(s["action"] == "confirm" for s in controls),
            ),
            steps=controls,
        )
    )


def examples():
    def draft(app, note, param):
        return [
            ("launch", app, {}),
            ("confirm", app, {"note": note}),
            ("focus", app, {}),
            ("text", app, {"parameter": param}),
        ]

    return [
        _make(
            "查找阅读资料",
            draft(READER, "确认已打开站内搜索，页面只有一个空搜索框。演示中使用 Reader。", "query")
            + [("confirm", READER, {"note": "核对关键词。需要提交搜索时，请本人在手机操作。"})],
            {"query": {"type": "string", "label": "关键词", "default": "使用手册"}},
        ),
        _make(
            "准备会议记录草稿",
            draft(
                NOTES,
                "请准备一条空白便签，只保留一个可编辑框。演示中使用 Notes 的模拟输入框。",
                "outline",
            )
            + [("confirm", NOTES, {"note": "核对草稿内容。由本人决定是否保存或分享。"})],
            {
                "outline": {
                    "type": "string",
                    "label": "会议提纲",
                    "default": "本周进展、待办事项与下次讨论时间",
                }
            },
        ),
        _make(
            "核算后记录一笔开销",
            [
                ("launch", CALCULATOR, {}),
                (
                    "confirm",
                    CALCULATOR,
                    {"note": "请在计算器核算并核对预填金额。不一致时结束本次运行。"},
                ),
                *draft(
                    NOTES, "请打开空白记账便签，确保只有一个空输入框。演示中使用 Notes。", "amount"
                ),
                ("verify", NOTES, {}),
            ],
            {"amount": {"type": "integer", "label": "金额（整数元）", "default": 36}},
        ),
    ]


class Trace:
    """Bounded in-memory hints for one journal. No captions, editor values, refs or pixels."""

    def __init__(self):
        self.finished = self.invalid = False
        self.original = None
        self.steps = []
        self.initial = None
        self.screen = None

    def observe(self, virtual, view):
        self.screen = "virtual" if virtual else "main"
        if view and view.scene.source == "access" and not view.scene.protected:
            self.initial = view.scene.package

    def record(self, op, app, node, *, ready, safe):
        if self.invalid or len(self.steps) >= 32 or not ready or not app:
            self.invalid = True
            return
        selector = (node or {}).get("id")
        if op == "launch":
            self.steps.append(("launch", app, {}))
        elif op == "text" and safe:
            self.steps.append(("text", app, {"selector": selector} if selector else {}))
        elif op in ("tap", "click") and selector and safe:
            self.steps.append(
                ("focus" if node["editable"] else "click", app, {"selector": selector})
            )
        else:
            label = {
                "tap": "点按",
                "click": "点按",
                "swipe": "滑动",
                "key": "按键",
                "text": "编辑",
            }.get(op, "操作")
            self.steps.append(
                ("confirm", app, {"note": f"请本人核对并完成原任务中的{label}步骤，然后确认。"})
            )

    def build(self, task):
        _require(self.finished and not self.invalid and self.screen, "no_reusable_task")
        if self.original is not None:
            return deepcopy(self.original)
        steps, params = [], {}
        for op, app, details in self.steps:
            if op == "text":
                name = f"input_{len(params) + 1}"
                params[name] = {
                    "type": "string",
                    "label": f"第 {len(steps) + 1} 步输入",
                    "default": "",
                }
                details = {**details, "parameter": name}
            steps.append((op, app, details))
        if not steps and self.initial:
            steps.append(("verify", self.initial, {}))
        _require(steps, "no_reusable_task")
        return _make(f"本地任务 · {task[:8]}", steps, params, self.screen)


def _raw(book):
    return json.dumps(book, ensure_ascii=False, sort_keys=True, indent=2).encode() + b"\n"


def _read(raw):
    from .mcp import decode

    try:
        _require(len(raw) <= LIMIT)
        book = check(decode(raw))
        _require(len(_raw(book)) <= LIMIT)
        return book
    except (ValueError, TypeError, RecursionError):
        raise Fault("invalid_playbook") from None


class Library:
    """Content-addressed, immutable snapshots. Ignore corrupt or redirected library entries."""

    def __init__(self, root: Path | None):
        self.root = root
        self.books = {}
        for book in examples():
            self._add(book, official=True)
        if root is not None and root.exists():
            _private(root, directory=True)
            for path in root.glob("*.json"):
                if len(self.books) >= MAX_BOOKS + 3:
                    break
                if not re.fullmatch("[0-9a-f]{64}", path.stem):
                    continue
                try:
                    _private(path)
                    with path.open("rb") as handle:
                        book = _read(handle.read(LIMIT + 1))
                    if hashlib.sha256(_raw(book)).hexdigest() == path.stem:
                        self._add(book, official=False)
                except (OSError, Fault):
                    continue

    def _add(self, book, *, official):
        raw = _raw(book)
        _require(len(raw) <= LIMIT)
        key = hashlib.sha256(raw).hexdigest()
        if key not in self.books:
            _require(len(self.books) < MAX_BOOKS + 3, "playbook_limit")
            if not official and self.root:
                self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
                _private(self.root, directory=True)
                path = self.root / f"{key}.json"
                if not path.exists():
                    tmp = self.root / f".{secrets.token_hex(16)}.tmp"
                    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    try:
                        with os.fdopen(fd, "wb") as out:
                            out.write(raw)
                            out.flush()
                            os.fsync(out.fileno())
                        os.link(tmp, path)
                    finally:
                        with suppress(FileNotFoundError):
                            tmp.unlink()
                _private(path)
                with path.open("rb") as handle:
                    _require(handle.read(LIMIT + 1) == raw, "playbook_storage")
            self.books[key] = {**book, "id": key, "official": official}
        return {"id": key}

    def record(self, book):
        return self._add(check(book), official=False)

    def save(self, content):
        return self._add(_read(content.encode()), official=False)

    def get(self, key):
        _require(key in self.books, "stale_playbook")
        return deepcopy({k: v for k, v in self.books[key].items() if k not in ("id", "official")})

    def export(self, key):
        return {"content": _raw(self.get(key)).decode()}
