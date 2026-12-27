# SPDX-License-Identifier: Apache-2.0
"""Passive capability checks. Never synthesize a key, tap, paste or screen unlock."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

from .adb import SERVER_SHA256, Adb, Device, EngineError, artifact_digest
from .registry import Record
from .scrcpy import encoders

if TYPE_CHECKING:
    from .provider import Endpoint

_GUIDES = {
    "xiaomi": (
        "小米 / Redmi / POCO",
        "设置 → 我的设备 → 全部参数与信息，连续点按 OS 版本或 MIUI 版本。",
        "更多设置 → 开发者选项。若可看不可控，检查 USB 调试（安全设置）的授权状态。",
    ),
    "oplus": (
        "OPPO / OnePlus / realme",
        "设置 → 关于本机 → 版本信息，连续点按版本号。",
        "在系统设置或其他设置中查找开发者选项。若权限监控拦截输入，保留保护并改由本人操作。",
    ),
    "vivo": (
        "vivo / iQOO",
        "在设置中搜索开发者选项。部分版本需先在关于手机 → 版本信息点按软件版本号。",
        "在系统管理或更多设置中打开开发者选项，核对 USB 调试及本次连接授权。",
    ),
    "honor": (
        "荣耀 / MagicOS",
        "设置 → 关于手机，连续点按版本号。",
        "系统和更新 → 开发人员选项，核对 USB 调试。部分机型仅支持数据线。",
    ),
    "huawei": (
        "华为 / EMUI / HarmonyOS",
        "设置 → 关于手机，连续点按版本号。",
        "系统和更新 → 开发人员选项，核对 USB 调试。若系统不提供 Android 调试接口（ADB），USB 和无线调试都无法使用。",
    ),
    "samsung": (
        "Samsung / One UI",
        "设置 → 关于手机 → 软件信息，连续点按编译编号或版本号。",
        "在设置底部打开开发者选项。自动拦截器或组织策略可能限制 USB 命令。",
    ),
    "pixel": (
        "Google Pixel",
        "设置 → 关于手机，连续点按版本号。",
        "系统 → 开发者选项，检查 USB 调试和无线调试。",
    ),
    "generic": (
        "Android",
        "设置 → 关于手机，通常连续点按版本号七次即可进入开发者模式。",
        "在设置中搜索开发者选项。名称与位置以本机系统为准。",
    ),
}


def brand_guide(brand: str, api: int | None = None) -> dict:
    name, entry, note = _GUIDES.get(brand, _GUIDES["generic"])
    wireless = (
        "无线调试需要 Android 11 或更高版本，请使用 USB。"
        if api is not None and api < 30
        else "连接同一可信 Wi-Fi，在无线调试中扫码或显示配对码。配对端口与连接端口不同。"
    )
    if brand in ("huawei", "honor") and (api is None or api >= 30):
        wireless = (
            "若没有「无线调试」开关，无法扫码或用配对码，请改用 USB 调试。若有开关，" + wireless
        )
    return {
        "name": name,
        "developer_options": entry,
        "troubleshooting": note,
        "usb": "使用数据线，解锁后在手机上核对电脑指纹，仅向可信电脑授权。",
        "wireless": wireless,
    }


def _verified(path: Path | None, *, server: bool = False) -> bool:
    try:
        digest = artifact_digest(path)
        return not server or digest == SERVER_SHA256
    except EngineError:
        return False


def checkup(
    adb: Adb,
    record: Record,
    virtual: bool,
    server: Path | None,
    access: Path | None,
    active: Endpoint | None,
) -> dict:
    rows = []

    def add(name: str, status: str, detail: str):
        rows.append({"name": name, "status": status, "detail": detail})

    result = {
        **record.public(),
        "virtual": virtual,
        "guide": brand_guide(record.brand, record.api),
        "checks": rows,
    }
    if record.entry.state != "device":
        detail = {
            "unverified_wireless": "未确认 Android 11+ 无线调试的 TLS 端口，请核对连接端口或改用 USB。",
            "ambiguous_transport": "多个传输声称相同设备标识，请先断开重复连接。",
            "unsupported_transport": "请使用可显示 transport_id 的新版 Android Platform Tools。",
        }.get(record.entry.state, "未授权或当前不可用，请在手机上核对电脑指纹及连接状态。")
        add("adb", "blocked", detail)
        for key in ("video", "virtual_display", "touch", "unicode", "accessibility"):
            add(key, "unknown", "等待授权连接。")
        return result

    device = Device(adb, record.entry)
    supported = bool(record.api and record.api >= 29)
    if not record.api:
        add("adb", "unknown", "已发现设备，暂未读到 Android API 级别。")
    elif not supported:
        add("adb", "blocked", "需要 Android 10 或更高版本。")
    else:
        add("adb", "observed", f"传输已授权，Android API {record.api}。")

    if active and active.stream.encoded:
        add("video", "observed", "正在接收编码视频包。")
    elif not _verified(server, server=True):
        add("video", "blocked", "请提供摘要匹配的 scrcpy-server-v5.2。")
    elif not supported:
        add("video", "unknown", "Android 版本尚未确认受支持。")
    else:
        try:
            codecs = encoders(device, server)
        except (EngineError, OSError):
            add("video", "unknown", "未取得编码器清单。")
        else:
            if codecs:
                add("video", "available", "可用编码器 " + ", ".join(sorted(codecs)))
            else:
                add("video", "blocked", "未发现 H.264 或 H.265 编码器。")

    if active and active.display > 0:
        add("virtual_display", "observed", "已在独立显示器建立会话。")
    elif record.api is not None and record.api < 29:
        add("virtual_display", "blocked", "系统版本不满足独立显示器要求。")
    elif not supported or not record.geometry:
        add("virtual_display", "unknown", "未取得完整屏幕尺寸、密度和版本。")
    else:
        add("virtual_display", "available", f"候选显示规格 {record.geometry.spec()}，尚未创建。")

    if active and active.stream.touch_denied:
        add("touch", "blocked", "Android 已拒绝本次会话的输入权限。")
    elif record.brand == "xiaomi" and record.input_enabled is False:
        add("touch", "blocked", "系统报告调试输入未授权，参见品牌引导。")
    else:
        try:
            report = device.shell(
                "dumpsys package com.android.shell | grep -F android.permission.INJECT_EVENTS"
            )
        except EngineError:
            report = ""
        permission = re.search(r"\bINJECT_EVENTS:\s*granted=(true|false)\b", report)
        if permission and permission[1] == "true":
            add("touch", "available", "系统授予 shell 输入权限，未实际发送触控。")
        elif permission:
            add("touch", "blocked", "系统未授予 shell 输入权限。")
        else:
            add("touch", "unknown", "未能读取输入权限，未发送测试按键或触控。")

    if not _verified(access):
        add("unicode", "blocked", "缺少本地文字辅助组件，不改用系统剪贴板。")
        add("accessibility", "blocked", "缺少本地 UiAutomation 辅助组件。")
    elif virtual and record.api == 29:
        add("unicode", "unknown", "Android 10 独立屏的编辑焦点无法可靠验证。")
        add("accessibility", "unknown", "独立屏树需要可靠的跨屏窗口接口。")
    elif active is None:
        add("unicode", "unknown", "组件已就绪，连接后核对可编辑焦点。")
        add("accessibility", "unknown", "连接后读取所选屏幕，此次未新建显示器。")
    else:
        try:
            scene = active.snapshot()
        except (EngineError, OSError, ValueError, EOFError):
            scene = {}
        valid = scene.get("complete") is True and scene.get("sensitive") is False
        editable = valid and any(
            node.get("editable")
            and node.get("focused")
            and node.get("enabled", True)
            and not node.get("password")
            for node in scene.get("nodes", [])
        )
        if editable:
            add("unicode", "available", "已检测可编辑焦点，未输入测试文字。")
        else:
            add("unicode", "unknown", "未验证可编辑焦点，未输入测试文字。")
        if valid:
            add("accessibility", "observed", "已取得当前显示器的完整结构。")
        else:
            add("accessibility", "unknown", "当前窗口受保护或结构不完整。")
    return result
