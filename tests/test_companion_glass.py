# SPDX-License-Identifier: Apache-2.0
"""Check the Android UI actually shipped inside the APK without a device or an SDK."""

import struct
from zipfile import ZipFile

import pytest

from companion import build


def test_secure_console_installed_before_system_bar_controller():
    # PhoneWindow.getInsetsController() itself can throw before decor creation (Huawei API 31).
    source = (build.ROOT / "src/io/naiwa/companion/MainActivity.java").read_text("utf-8")
    startup = source.split("void onCreate(Bundle state)", 1)[1].split('console.section(', 1)[0]
    content = startup.index("setContentView(console)")
    assert startup.index("FLAG_SECURE") < content < startup.index("window.getInsetsController()")


@pytest.fixture(scope="module")
def dex():
    with ZipFile(build.APK) as apk:
        return apk.read("classes.dex")


def test_native_glass_surfaces_are_packaged(dex):
    assert b"Landroidx/" not in dex
    for drawable in ("GradientDrawable", "LayerDrawable", "RippleDrawable"):
        assert f"Landroid/graphics/drawable/{drawable};".encode() in dex
    # DEX stores these full ARGB constants in little-endian order.
    for argb in (
        0xFF0C1114,
        0xC8172125,
        0xB8121B20,
        0x362DD4BF,
        0x22F5CE93,
        0x3CE2FFF8,
        0x26FFFFFF,
        0xFF7ED4C0,
        0xFF081312,
        0xFF11191E,
    ):
        assert struct.pack("<I", argb) in dex, f"Missing glass color {argb:08x}"


def test_status_and_keyboard_affordances_survive_packaging(dex):
    for label in (
        "NaiWa 伴侣",
        "局域网加密伴侣 · 本机双向认证",
        "局域网投屏",
        "电脑键盘",
        "无障碍操控",
        "待配对",
        "已配对",
        "待授权",
        "启动中",
        "投屏中",
        "未启用",
        "待切换",
        "已选中",
        "未连接",
        "已连接",
        "先配对电脑",
        "开始加密投屏",
        "停止投屏与操控",
        "NaiWa 电脑键盘   ·   轻触切换输入法",
    ):
        assert label.encode() + b"\0" in dex
    for symbol in (b"monospace", b"showInputMethodPicker", b"setFilterTouchesWhenObscured"):
        assert symbol + b"\0" in dex
