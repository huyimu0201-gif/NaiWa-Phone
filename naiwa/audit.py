# SPDX-License-Identifier: Apache-2.0
"""Task journals contain bounded events, client kinds and verified local aliases only."""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
from collections import deque, namedtuple
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from .contract import CATALOG

_OUTCOMES = {
    "observed",
    "ready",
    "refreshing",
    "protected",
    "blocked",
    "closed",
    "handoff",
    "unknown",
    "error",
    "connected",
    "denied",
    "resumed",
}
_DECISIONS = {"none", "allowed", "denied", "revoked", "pending"}
_FAILURES = {"denied": "denied", "error": "error", "unknown": "error", "blocked": "error"}
_ACTIONS = {
    "read",
    "tap",
    "click",
    "launch",
    "key",
    "text",
    "swipe",
    "handoff",
    "resume",
    "checkup",
    "see",
    "elements",
    "connect",
    "close",
    "find_package",
    "list_devices",
    "step",
}
_RISKS = {
    "widget",
    "guarded",
    "none",
    "payment",
    "verification",
    "permission",
    "delete",
    "send",
    "unknown",
    "overwrite",
    "submit",
    "edit_key",
    "ambiguous",
    "unverified_swipe",
    "long_press",
    "visual",
}
_TASK = re.compile("[0-9a-f]{16}")
_ALIAS = re.compile(r"[a-z][a-z0-9_-]{0,39}")
_CLIENTS = {
    "codex": "Codex",
    "claude": "Claude",
    "cursor": "Cursor",
    "dsh": "DSH",
    "agy": "agy",
    "muse": "Muse",
    "agent": "Agent",
}
_BRANDS = {
    "pixel": "Pixel",
    "xiaomi": "小米",
    "oplus": "OPPO",
    "vivo": "vivo",
    "honor": "荣耀",
    "huawei": "华为",
    "samsung": "Samsung",
    "generic": "Android",
}
_LOCAL = {"desktop_takeover": "handoff", "peer_handoff": "handoff", "desktop_resume": "resume"}
_COLUMNS = ("i", "utc", "tool", "action", "outcome", "risk", "decision", "ms")
_LEGACY = frozenset(_COLUMNS)
# Avoid retaining a dictionary per event in every active and recent task.
_Recent = namedtuple("_Recent", (*_COLUMNS, "device", "brand", "client", "input_length"))
_FIELDS = frozenset(_Recent._fields)


def _valid(row: dict) -> bool:
    return (
        type(row) is dict
        and (
            row.keys() == _LEGACY
            or (
                row.keys() in (_FIELDS, _FIELDS - {"input_length"})
                and (
                    row.get("input_length") is None
                    or (
                        row["action"] == "text"
                        and type(row["input_length"]) is int
                        and 0 <= row["input_length"] <= 4096
                    )
                )
                and type(row["device"]) is str
                and (not row["device"] or _ALIAS.fullmatch(row["device"]))
                and type(row["brand"]) is str
                and row["brand"] in _BRANDS
                and type(row["client"]) is str
                and row["client"] in _CLIENTS
            )
        )
        and type(row["i"]) is int
        and row["i"] > 0
        and type(row["utc"]) is str
        and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}\+00:00", row["utc"])
        and type(row["ms"]) is int
        and 0 <= row["ms"] <= 86_400_000
        and all(type(row[k]) is str for k in _COLUMNS[2:-1])
        and (row["tool"] in CATALOG or _LOCAL.get(row["tool"]) == row["action"])
        and row["action"] in _ACTIONS
        and row["outcome"] in _OUTCOMES
        and row["risk"] in _RISKS
        and row["decision"] in _DECISIONS
    )


class Journal:
    """One automatically assigned task per lease, never an agent-controlled filename."""

    def __init__(self, directory: Path | None = None):
        self.task = secrets.token_hex(8)
        self.path = directory / f"{self.task}.jsonl" if directory is not None else None
        self._lock = threading.Lock()
        self._recent: deque[_Recent] = deque(maxlen=1024)
        self._device = ""
        self._brand = "generic"
        self._client = "agent"
        self.total = 0
        self.failed = False
        self._owner_blocked = False

    @property
    def rows(self):
        with self._lock:
            return [row._asdict() for row in self._recent]

    def bind(self, device: str, client: str, brand: str = "generic"):
        # Only call after successful lease acquisition. Never log an unverified
        # device supplied to a failed connect or a raw MCP client name.
        with self._lock:
            self._device = device if type(device) is str and _ALIAS.fullmatch(device) else ""
            self._brand = brand if type(brand) is str and brand in _BRANDS else "generic"
            self._client = client if client in _CLIENTS else "agent"

    def summary(self, phase: str | None = None) -> dict:
        with self._lock:
            last = self._recent[-1]
            # Closing a lease never confirms a failed, denied or uncertain action.
            if self._owner_blocked and not self.failed:
                phase = "handoff"
            elif last.outcome == "closed" and len(self._recent) > 1:
                phase = _FAILURES.get(self._recent[-2].outcome, phase)
            if not phase:
                phase = _FAILURES.get(
                    last.outcome, "handoff" if last.outcome == "handoff" else "done"
                )
            return dict(
                task=self.task,
                steps=self.total,
                storage_failed=self.failed,
                device=self._device,
                brand=self._brand,
                client=self._client,
                time=last.utc,
                phase=phase,
            )

    def record(
        self,
        tool: str,
        action: str,
        outcome: str,
        ms: float,
        *,
        risk="none",
        decision="none",
        input_length=None,
        owner_blocked=False,
    ):
        with self._lock:
            row = {
                "i": self.total + 1,
                "utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                "device": self._device,
                "brand": self._brand,
                "client": self._client,
                "input_length": input_length,
                "tool": tool,
                "action": action,
                "outcome": outcome,
                "risk": risk if risk in _RISKS else "unknown",
                "decision": decision,
                "ms": max(0, min(round(ms), 86_400_000)),
            }
            if not _valid(row):
                raise ValueError("invalid_audit_row")
            self.total += 1
            self._recent.append(_Recent(**row))
            # Only a trusted pre-dispatch rejection identifies a takeover.
            # Preserve the original blocked event on disk and across lease cleanup.
            if outcome != "closed":
                self._owner_blocked = outcome == "blocked" and owner_blocked is True
            if self.path and not self.failed:
                try:
                    self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    flags = os.O_WRONLY | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
                    if row["i"] == 1:
                        flags |= os.O_CREAT | os.O_EXCL
                    with os.fdopen(os.open(self.path, flags, 0o600), "a", encoding="utf-8") as out:
                        out.write(json.dumps(row, separators=(",", ":")) + "\n")
                except OSError:
                    # Never tell a caller to retry a completed action due to a journal I/O error.
                    self.failed = True

    def report(self, *, desktop: bool = False) -> str:
        if self.path and not self.failed and self.total:
            with self._lock:
                return load_report(self.path, desktop=desktop)
        return render(self.task, self.rows)


def load_report(path: Path, *, desktop: bool = False) -> str:
    if not _TASK.fullmatch(path.stem) or path.suffix != ".jsonl" or path.stat().st_size > 16 << 20:
        raise ValueError("invalid_audit_file")
    rows = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if len(line) > 1024:
                raise ValueError("invalid_audit_row")
            row = json.loads(line)
            if not _valid(row) or row["i"] != len(rows) + 1:
                raise ValueError("invalid_audit_row")
            rows.append(row)
    return render(path.stem, rows, desktop=desktop)


_LABELS = {
    "observed": "已观察",
    "ready": "已就绪",
    "refreshing": "等待刷新",
    "protected": "隐私保护",
    "blocked": "已拦截",
    "closed": "已关闭",
    "handoff": "人工接管",
    "resume": "交还控制",
    "resumed": "已恢复",
    "unknown": "未确认",
    "error": "异常",
    "connected": "已连接",
    "none": "—",
    "allowed": "已允许",
    "denied": "已拒绝",
    "revoked": "已撤销",
    "pending": "待确认",
    "payment": "支付",
    "verification": "请求验证码",
    "permission": "权限",
    "delete": "删除",
    "send": "发送",
    "overwrite": "覆盖",
    "submit": "提交",
    "edit_key": "编辑键",
    "ambiguous": "目标不明",
    "unverified_swipe": "未确认滑动",
    "long_press": "长按",
    "visual": "视觉候选",
    "read": "读取",
    "tap": "点按",
    "click": "点击",
    "launch": "启动",
    "key": "按键",
    "text": "输入",
    "swipe": "滑动",
    "checkup": "体检",
    "see": "查看投影",
    "elements": "查控件",
    "connect": "连接",
    "close": "关闭",
    "find_package": "查应用",
    "list_devices": "列出设备",
    "step": "单步",
}


def _cell(row, key):
    raw = str(row[key])
    label = _LABELS.get(raw, raw)
    if key == "action" and raw == "text" and row.get("input_length") is not None:
        label += f" · {row['input_length']} 字"
    if key == "utc":
        label = raw[:10] + " " + raw[11:23]
    if key == "outcome" and row["decision"] == "denied":
        label = _LABELS["denied"]
    elif key == "outcome" and raw == "unknown":
        label = "结果待核对"
    if key == "action" and raw in ("handoff", "resume"):
        label = "交接本设备" if raw == "handoff" else "恢复本设备"
    return f'<td class="{key}" title="{escape(raw)}">{escape(label)}</td>'


def _preview(rows: list[dict], limit: int = 4096) -> list[dict]:
    """Keep even the JSON-escaped HTML inside the desktop host's 4 MiB response limit."""
    if len(rows) <= limit:
        return rows
    # A single unconfirmed operation must remain visible even when every
    # successful action was reviewed. Mirror this order in desktop/src/report.ts.
    alerts, reviews, refreshing, ordinary = [], [], [], []
    keep = {0, len(rows) - 1}
    for i in range(1, len(rows) - 1):
        row = rows[i]
        if row["decision"] in ("denied", "revoked") or row["outcome"] in {
            "handoff",
            "resumed",
            "denied",
            "blocked",
            "protected",
            "unknown",
            "error",
        }:
            alerts.append(i)
        elif row["decision"] != "none":
            reviews.append(i)
        elif row["outcome"] == "refreshing":
            refreshing.append(i)
        else:
            ordinary.append(i)
    for group in (alerts, reviews, refreshing, ordinary):
        n = min(limit - len(keep), len(group))
        keep.update(group[(2 * i + 1) * len(group) // (2 * n)] for i in range(n))
    return [rows[i] for i in sorted(keep)]


def render(task: str, rows: list[dict], *, desktop: bool = False) -> str:
    if not _TASK.fullmatch(task) or not all(_valid(row) for row in rows):
        raise ValueError("invalid_journal")
    reviews = sum(row["decision"] != "none" for row in rows)
    protected = sum(row["outcome"] in ("blocked", "protected", "denied") for row in rows)
    last = rows[-1] if rows else {}
    brand = _BRANDS[last.get("brand", "generic")]
    device = f"{brand} · {escape(last['device'])}" if last.get("device") else "未绑定"
    client = _CLIENTS[last.get("client", "agent")]
    start = (rows[0]["utc"][:19].replace("T", " ") + " UTC") if rows else "暂无记录"
    shown = _preview(rows) if desktop else rows
    excerpt = (
        f"　·　桌面节选 {len(shown)} 条，完整记录可用命令行导出" if len(shown) != len(rows) else ""
    )
    body = "".join(
        '<tr class="'
        + ("blocked denied" if row["decision"] == "denied" else escape(row["outcome"]))
        + '">'
        + "".join(_cell(row, k) for k in _COLUMNS)
        + "</tr>"
        for row in shown
    )
    return f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>NaiWa Phone · 本地任务记录</title>
<style>
*{{box-sizing:border-box}}:root{{color-scheme:dark}}
body{{font:14px "Segoe UI","Microsoft YaHei UI",system-ui,sans-serif;font-variant-numeric:tabular-nums;color:#f1f2f4;background:#141517;margin:0}}
main{{max-width:1120px;margin:auto;padding:24px}}header{{overflow-wrap:anywhere}}
small{{color:#a5dfcc;letter-spacing:.05em;font-weight:650}}h1{{font-size:24px;margin:8px 0}}
header p{{margin:4px 0;color:#c7cbd2}}
section{{overflow:auto;background:#202226;border-radius:12px;margin:20px 0}}
table{{width:100%;border-collapse:collapse;text-align:left;white-space:nowrap;font-size:13px}}
th,td{{padding:12px;border-bottom:1px solid #35383e}}th{{background:#292c30;color:#eceef1}}
.i,.utc,.ms{{color:#aeb4bd;font-variant-numeric:tabular-nums}}.ms,th:last-child{{text-align:right}}
.ready .outcome,.resumed .outcome{{color:#a5dfcc;font-weight:650}}
.handoff .outcome{{color:#b6cef2;font-weight:650}}
.blocked,.protected,.unknown{{background:#302c28}}.blocked .decision,.blocked .outcome{{color:#f4cc91;font-weight:650}}
.denied{{background:#302d28}}td[title=none]{{color:#9a9fa8}}p{{line-height:1.6}}
footer{{font-size:13px;color:#a6abb3}}
@media screen and (max-width:900px){{
 main{{max-width:800px;padding:16px}}h1{{font-size:20px}}header p{{font-size:13px}}
 section{{overflow:hidden;margin:16px 0}}table,tbody{{display:block}}thead{{position:absolute;clip-path:inset(100%);width:1px;height:1px;overflow:hidden}}
 tr{{display:grid;grid-template-columns:auto minmax(0,1fr) auto auto;gap:4px 8px;align-items:center;
     border-bottom:1px solid #35383e;padding:12px;break-inside:avoid}}
 td{{white-space:normal;overflow-wrap:anywhere}}
 tr:last-child{{border:0}}td{{border:0;padding:0}}
 .i{{grid-area:1/1}}.i:before{{content:"#"}}.tool{{grid-area:1/2/2/4;font-weight:650}}
 .outcome{{grid-area:1/4;text-align:right}}.action{{grid-area:2/1/3/3}}
 .risk{{grid-area:2/3}}.risk:before{{content:"风险 "}}.decision{{grid-area:2/4;text-align:right}}
 .decision:before{{content:"审批 "}}
 td[title=none]{{display:none}}.utc{{grid-area:3/1/4/4;font-size:12px}}
 .utc:after{{content:" UTC"}}.ms{{grid-area:3/4;font-size:12px}}.ms:after{{content:" ms"}}
}}
@media screen and (max-width:360px){{
 main{{padding:12px}}tr{{grid-template-columns:auto minmax(0,1fr) auto;padding:8px;gap:4px}}
 .tool{{grid-area:1/2}}.outcome{{grid-area:1/3}}.action{{grid-area:2/1/3/3}}
 .risk{{grid-area:3/1/4/3}}.decision{{grid-area:2/3}}.utc{{grid-area:4/1/5/3}}
 .ms{{grid-area:4/3}}
}}
@media print{{*{{color:#202226!important;background:white!important}}
 main{{padding:0}}section{{overflow:visible}}tr{{break-inside:avoid}}th{{color:#192b34}}
 th,td{{padding:5px;font-size:10px}}}}
</style><main><header><small>NAIWA PHONE　 /　 {escape(task)}</small><h1>本地任务记录</h1>
<p>{device}　·　{client}　·　{start}</p>
<p>共 {len(rows)} 条记录　·　{reviews} 次审批流程　·　{protected} 次受限或拦截{excerpt}</p></header>
<section><table><thead><tr><th>序号</th><th>时间 UTC</th><th>工具</th><th>动作</th>
<th>结果</th><th>风险</th><th>本地决定</th><th>毫秒</th></tr></thead><tbody>{body}</tbody></table></section>
<footer><p>“已就绪”表示已观察到对应的界面变化。结果为“等待刷新”或“未确认”时，请重新观察，避免重复执行。<br>
设备信息仅含品牌和本地别名，不含屏幕、输入内容、应用名、硬件编号或审批凭据。</p></footer></main></html>"""
