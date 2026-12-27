# SPDX-License-Identifier: Apache-2.0
"""Synthetic keypad geometry, including same-package protected content."""

import pytest
from test_safety import RULES, control, editor, fragments, snap

from naiwa.studio import calculator_tap, companion_pad


def arithmetic_pad():
    # Tree order and keypad geometry may differ. Here accessibility exposes
    # all ten digit buttons consecutively, before any arithmetic operators.
    def key(label, col, row):
        x, y = col * 90 + 12, row * 86 + 200
        return control(label, (x, y, x + 72, y + 72), enabled=True)

    return (
        [key("0", 1, 3)]
        + [key(str(i), (i - 1) % 3, 2 - (i - 1) // 3) for i in range(1, 10)]
        + [key(symbol, 3, i) for i, symbol in enumerate(("÷", "×", "−", "+", "="))]
    )


def manual_pad(rows, **changes):
    data = snap(*rows, **{"package": "com.huawei.calculator", **changes})
    assert RULES.project(data, display=3, width=400, height=700).protected
    return RULES.project(data, display=3, width=400, height=700, manual=True)


def test_only_local_human_recognizes_a_complete_calculator_pad():
    scene = manual_pad(arithmetic_pad())
    assert not scene.protected
    assert [node["text"] for node in scene.nodes][:10] == list("0123456789")
    target = calculator_tap(scene, "text", {"text": "7", "mode": "insert"})
    assert target["x"] == 47 and target["y"] == 235
    assert RULES.classify(scene, "tap", target) == "unknown"


@pytest.mark.parametrize(
    "changes",
    [
        {"package": "org.other.calculator"},
        {"package": "com.huawei.calculator.extra"},
        {"sensitive": True},
        {"overlay": True},
        {"system_overlay": True},
        {"masks": [[10, 200, 91, 272]]},
        {"window_titles": ["支付详情"]},
        {"window_titles": ["计算器", "第二个窗口"]},
        {"window": 8},
        {"ime": True},
        {"cached": True},
        {"window_titles": ["PIN"]},
        {"complete": False},
    ],
)
def test_calculator_requires_exact_package_and_verified_unobscured_pad(changes):
    assert manual_pad(arithmetic_pad(), **changes).protected


@pytest.mark.parametrize(
    "extra",
    [
        control("密码"),
        control("付款金额"),
        control("银行卡"),
        control("PIN"),
        control("获取验证码", editable=True),
        control("SMS 123456"),
        control("请验证", password=True),
        control("请输入", inputType=0x81),
        control("结果", window=9),
        editor(""),
    ],
)
def test_calculator_sensitive_metadata_and_actual_values_stay_protected(extra):
    assert manual_pad([*arithmetic_pad(), extra]).protected


def test_calculator_never_bypasses_a_split_code():
    assert manual_pad([*arithmetic_pad(), *fragments("8962")]).protected


@pytest.mark.parametrize("mistake", ["missing_key", "missing_equals", "duplicate", "pin_order"])
def test_incomplete_or_pin_shaped_keypad_cannot_be_a_calculator(mistake):
    rows = arithmetic_pad()
    if mistake == "missing_key":
        rows.pop(5)
    if mistake == "missing_equals":
        rows.pop()
    if mistake == "duplicate":
        rows[5]["text"] = "6"
    if mistake == "pin_order":
        for i in (1, 2, 3):
            rows[i]["box"], rows[i + 6]["box"] = rows[i + 6]["box"], rows[i]["box"]
    assert manual_pad(rows).protected


def test_companion_local_huawei_key_requires_unique_visible_target_and_editor():
    package = "com.huawei.calculator"
    prefix = package + ":id/"
    formula = editor("2", id=prefix + "formula", enabled=True)
    button = control(
        "删除", (310, 225, 400, 320), enabled=True, editable=False, focused=False, id=prefix + "del"
    )

    def hit(*more, action="key", args=None, **changes):
        data = snap(
            formula,
            button,
            *more,
            **{"display": 0, "package": package, "masks": [[385, 0, 400, 700]], **changes},
        )
        scene = RULES.local_scene(data, display=0, width=400, height=700)
        return companion_pad(data, scene, action, args or {"name": "delete"})

    assert hit() == dict(width=400, height=700, x=355, y=272, ms=35)
    assert not hit(action="text", args={"text": "del", "mode": "insert"})
    assert not hit(button.copy())
    assert not hit({**button, "id": prefix + "digit_3"})
    assert not hit(package="org.other.calculator")
    assert not hit(masks=[[350, 200, 360, 380]])
    assert not hit(sensitive=True)
    assert not hit(payment=True)
    button["window"] = 9
    assert not hit()
    button.update(window=7, id=prefix + "digit_3", text="3")
    assert hit(action="text", args={"text": "3", "mode": "insert"})
    assert not hit(action="text", args={"text": "3", "mode": "replace"})
    formula["focused"] = False
    assert not hit(action="text", args={"text": "3", "mode": "insert"})
