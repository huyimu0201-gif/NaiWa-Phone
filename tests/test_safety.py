# SPDX-License-Identifier: Apache-2.0
"""Offline trust boundary tests with invented controls. No Android or transport imports."""

from __future__ import annotations

import json
from copy import deepcopy
from io import BytesIO

import pytest
from PIL import Image

from naiwa.safety import InputHistory, Policy, SafetyError, guard_text, risk_label

RULES = Policy()
TAP = {"x": 82, "y": 103, "width": 400, "height": 700}


def control(label="搜索", box=(40, 75, 270, 140), **fields):
    return {"text": label, "box": box, "window": 7, "clickable": True, **fields}


def editor(initial="", **changes):
    return {**control(initial, editable=True, focused=True, id="sample:id/query"), **changes}


def snap(*nodes, **changes):
    return {
        "display": 3,
        "package": "org.example.catalog",
        "width": 400,
        "height": 700,
        "complete": True,
        "sensitive": False,
        "nodes": list(nodes),
        **changes,
    }


def project(*nodes, policy=RULES, display=3, **changes):
    return policy.project(
        snap(*nodes, **{**changes, "display": display}), display=display, width=400, height=700
    )


def fragments(parts, window=7):
    return [
        control(word, (10 + 40 * i, 85, 48 + 40 * i, 120), window=window, clickable=False)
        for i, word in enumerate(parts)
    ]


@pytest.mark.parametrize("invalid", [None, False, 0, [], {}])
def test_empty_metadata_must_still_be_a_string(invalid):
    assert project(control(state_description=invalid)).protected


def test_sparse_node_preserves_caption_precedence_and_hidden_metadata():
    basic = control("", hint="Search", contentDescription="Other")
    before = project(basic)
    assert before.controls()[0]["label"] == "Search"
    assert before.fingerprint == project({**basic, "label": "", "tooltip": ""}).fingerprint
    assert before.fingerprint != project({**basic, "tooltip": "More"}).fingerprint
    assert project({**basic, "tooltip": "密码"}).protected


def test_repeated_view_class_keeps_later_payment_and_password_evidence():
    def projection(detail):
        rows = [
            control("目录", **{"class": "android.widget.TextView"}),
            control("详情", (20, 180, 300, 245), **{"class": "android.widget.TextView", **detail}),
        ]
        return RULES.agent_scene(snap(*rows), display=3, width=400, height=700, strict=False)

    def action(scene):
        return RULES.classify(scene, "key", {"name": "back"})

    assert action(projection({})) is None
    assert action(projection({"tooltip": "验证码"})) == "guarded"
    assert action(projection({"state_description": "确认付款"})) == "payment"
    assert projection({"error": "密码"}).protected


@pytest.mark.parametrize(
    "value",
    [
        "支 付 • 方 式",
        "驗\u200b證碼",
        "认证码",
        "認證碼",
        "Refresh Token",
        "Access token",
        "核对银行卡",
        "信用卡號",
        "助记词",
        "PIN",
        "Ｏ Ｔ Ｐ",
        "请输入 O · T — P",
        "Your P—I—N changes",
        "Pass phrase",
        "Security-Code",
        "one time code",
        "pass\u200bword",
        "CÓDIGO DE VERIFICACIÓN",
        "パスワード",
        "رمز التحقق",
        "인증번호",
        "mot de passe",
        "पासवर्ड",
        "пароль",
        "３７６８",
        "3·9·6·2",
        "٥-١-٣-٦",
    ],
)
@pytest.mark.parametrize("display", [0, 3])
def test_sensitive_labels_reject_whole_page_and_egress_text(value, display):
    scene = project(control(), control(value, (5, 500, 320, 600)), display=display)
    assert scene.protected and scene.package == "" and scene.controls() == []
    assert not scene.nodes and not scene.fingerprint and scene.source == "unavailable"
    with pytest.raises(SafetyError, match="screen_protected"):
        RULES.classify(scene, "tap", TAP)
    with pytest.raises(SafetyError, match="unsafe_text"):
        guard_text(value)


@pytest.mark.parametrize(
    "flag",
    [
        {"password": True},
        {"inputType": "0x81"},
        {"input_type": 0x10012},
        {"inputType": 0x91},
        {"inputType": 0xE1},
        {"isPassword": True},
        {"desc": "认证 OTP"},
        {"hint": "密码"},
        {"error": "请输入验证码"},
        {"state_description": "安全码"},
        {"stateDescription": "Payment details"},
        {"value": "付款金额"},
        {"content_description": "交易密码"},
        {"id": "org.example:id/otp_field"},
        {"class": "org.example.EnterOtpView"},
        {"id": "org.example:id/myPINPad"},
        {"text": "a" * 220 + "验证码"},
        {"text": "动态码", "enabled": False},
        {"desc": "驗", "hint": "證碼", "text": ""},
    ],
)
def test_full_tree_checked_before_pruning_truncation_and_masks(flag):
    nodes = [control(str(i) + "个", box=(1, 5 + i * 9, 40, 12 + i * 9)) for i in range(45)]
    nodes.append({**control(box=(20, 570, 200, 600)), **flag})
    result = project(*nodes, masks=[[0, 550, 400, 700]])
    assert result.protected and not result.nodes


def test_window_titles_and_error_metadata_never_enter_the_projection():
    secret = "私密小组名称"
    plain = project(control())
    metadata = project(control(error=secret, state_description=secret), window_titles=[secret])
    assert not metadata.protected
    assert plain.nodes == metadata.nodes and plain.controls() == metadata.controls()
    assert plain.jpeg() == metadata.jpeg() and plain.fingerprint != metadata.fingerprint
    for titles in (["支付方式"], ["OTP"], [1], "not a list", ["甲"] * 65, ["甲" * 4097]):
        assert project(control(), window_titles=titles).protected
    assert project(package="", empty_virtual=True, window_titles=[""]).protected
    assert project(editor(inputType=1)).fingerprint != project(editor(inputType=2)).fingerprint
    assert not project(editor(inputType=1)).same_editor(project(editor(inputType=2)))


def test_editor_text_echo_and_status_do_not_prove_search_identity():
    for field in (editor("搜索", desc="搜索"), editor("猫", state_description="搜索")):
        assert RULES.classify(project(field), "key", {"name": "enter"}) == "submit"


@pytest.mark.parametrize(
    "parts",
    [
        ["动", "态", "码"],
        ["付款", "方式"],
        ["驗", "證", "碼"],
        ["pa", "ss", "word"],
        ["验证", "码"],
        ["payment", "details"],
        ["私", "钥"],
        ["3", "０", "२", "４"],
        ["２５", "３６"],
        ["362", "913"],
        ["认", "证", "码", " OTP"],
    ],
)
def test_shuffled_split_headings_checked_in_visual_order(parts):
    rows = fragments(parts)
    assert project(*reversed(rows)).protected
    for n in rows:
        n["desc"] = n["text"]
        n["text"] = "图标"
    assert project(*reversed(rows)).protected


def test_no_join_across_columns_windows_or_unrelated_times():
    left, right = fragments(["资料保密", "码头"])
    assert not project(left, {**right, "window": 6}).protected
    assert not project(left, {**right, "box": (275, 85, 340, 120)}).protected
    assert not project(left, {**right, "box": (51, 290, 97, 315)}).protected
    for parts in [["02:40", "05:20"], ["09", ":", "43"], ["00:17.32"], ["7月8日", "17:41"]]:
        assert not project(*fragments(parts)).protected


def test_outward_masks_and_nonintegral_video_mapping_exclude_all_intersections():
    raw = snap(control("不可见", (5, 12, 115, 30)), control(), masks=[[0, 0, 400, 13]])
    scene = RULES.project(raw, display=3, width=250, height=438)
    assert not scene.protected and len(scene.nodes) == 1
    assert scene.nodes[0]["box"] == (25, 47, 169, 88)
    assert scene.nodes[0]["logical_box"] == (40, 75, 270, 140)
    assert scene.masks == ((0, 0, 250, 9),)
    assert "不可见" not in str(scene.nodes)
    with pytest.raises(SafetyError, match="masked_region"):
        RULES.classify(scene, "tap", {"x": 55, "y": 8})
    with pytest.raises(SafetyError, match="masked_region"):
        RULES.classify(scene, "swipe", {"x": 55, "y": 50, "x2": 55, "y2": 8})
    assert Image.open(BytesIO(scene.jpeg())).size == (250, 438)


@pytest.mark.parametrize(
    "state",
    [
        {"display": False},
        {"display": 0},
        {"width": 0},
        {"height": True},
        {"width": 500},
        {"complete": 1},
        {"sensitive": None},
        {"reason": "window_changed"},
        {"truncated": True},
        {"overlay": True},
        {"masks": [(-1, 5, 9, 15)]},
        {"package": "invalid/name"},
        {"nodes": "text"},
        {"nodes": [control(enabled="no")]},
        {"nodes": [control(box=(0, 16, 401, 38))]},
        {"nodes": [control(box=(0, False, 4, 8))]},
        {"nodes": [control(hint=[])]},
        {"nodes": [control(inputType=True)]},
        {"nodes": [control(package="org.other")]},
        {"nodes": [control()] * 1501},
    ],
)
def test_unknown_malformed_and_cross_display_state_never_exported(state):
    scene = RULES.project(snap(control(), **state), display=3, width=400, height=700)
    assert scene.protected and scene.nodes == ()


def test_exact_editor_digest_without_values_in_public_nodes_or_image():
    text = "临时提示 · secret draft"
    raw = snap(editor(text, desc=text, value=text), control(text, (10, 210, 245, 310)))
    original = deepcopy(raw)
    scene = RULES.project(raw, display=3, width=400, height=700)
    assert raw == original and not scene.protected and scene.matches_text(text)
    assert not scene.matches_text(text + " ")
    assert text not in json.dumps([scene.controls(), scene.nodes], ensure_ascii=False)
    assert text not in repr(scene) and text not in repr(scene._editor)
    other = project(editor("另一个值"), control("另一个值", (10, 210, 245, 310)))
    assert scene.jpeg() == other.jpeg() and scene.fingerprint != other.fingerprint
    assert scene.same_editor(other)
    for displaced in (
        project(editor(text, window=6)),
        project(editor(text, id="other")),
        project(editor(text, box=(42, 72, 260, 140))),
        project(editor(text), package="org.example.other"),
        project(editor(text), display=0),
        project(editor(text, focused=False)),
        project(editor(text), sensitive=True),
    ):
        assert not scene.same_editor(displaced) and not displaced.same_editor(scene)
    assert project(editor(text + "🌊")).matches_edit(scene, "🌊")
    assert not project(editor(text + "🌊", window=5)).matches_edit(scene, "🌊")
    assert not project(editor("🌊" + text)).matches_edit(scene, "🌊")
    assert project(editor("另一个值")).matches_edit(scene, "另一个值", "replace")
    assert project(editor()).matches_edit(scene, "", "clear")
    assert not project(editor()).matches_edit(scene, "", "invalid")


def test_search_clear_button_resize_needs_original_node_receipt_and_exact_readback():
    def search(text, **extra):
        return project(editor(text, id="sample:id/search_src_text", **extra))

    box = (40, 75, 215, 140)
    before = search("")
    after = search("奶蛙", box=box)
    assert not after.same_editor(before)
    assert not after.matches_edit(before, "奶蛙")
    assert after.matches_edit(before, "奶蛙", resized_search=box)
    assert before.matches_edit(after, "", "clear", resized_search=(40, 75, 270, 140))
    assert not after.matches_edit(before, "错误", resized_search=box)
    assert not after.matches_edit(before, "奶蛙", resized_search=(40, 75, 210, 140))
    assert not search("奶蛙", window=8, box=box).matches_edit(before, "奶蛙", resized_search=box)
    shifted = (42, 75, 215, 140)
    assert not search("奶蛙", box=shifted).matches_edit(before, "奶蛙", resized_search=shifted)
    assert not project(editor("奶蛙", box=box)).matches_edit(
        project(editor()), "奶蛙", resized_search=box
    )


def test_exact_draft_and_title_for_a_reviewed_action():
    heading = control("编辑小组", (0, 0, 390, 48), clickable=False)
    submit = control("发送", (272, 88, 395, 138))
    scene = project(heading, editor("进行中"), submit)
    args = dict(
        x=328, y=110, node=scene.nodes[-1], expected_title="编辑小组", expected_text="进行中"
    )
    assert RULES.classify(scene, "click", args) == "send"
    for change in (
        {"expected_title": "编辑小组 "},
        {"expected_text": "进行中 "},
        {"expected_title": ""},
        {"expected_text": ""},
        {"node": scene.nodes[1]},
    ):
        with pytest.raises(SafetyError):
            RULES.classify(scene, "click", {**args, **change})
    for changed in (
        project(heading, editor("进行中"), submit, heading),
        project({**heading, "window": 8}, editor("进行中"), submit),
    ):
        with pytest.raises(SafetyError):
            RULES.classify(changed, "click", args)


def test_unmarked_editor_and_echoes_do_not_turn_into_static_labels_or_targets():
    scene = project(
        control("草稿", **{"class": "android.widget.EditText"}),
        control("旧值为草稿", (22, 180, 280, 230)),
        editor("Draft", id="app:id/Draft_value", box=(32, 260, 290, 310)),
        control("DRAFT", box=(32, 350, 290, 400)),
    )
    assert not scene.protected
    assert all(not n["text"] for n in scene.nodes)
    assert "draft" not in str(scene.controls()).casefold()
    assert scene.matches_text("Draft")


def test_short_controls_keep_sparse_flags_and_single_child_caption():
    rows = [control("", checked=True), control("搜索", (60, 80, 120, 118), clickable=False)]
    scene = project(*rows)
    assert scene.controls() == [{"index": 0, "label": "搜索", "checked": True}]
    assert RULES.classify(scene, "tap", TAP) is None
    more = project(*rows, control("额外", (162, 80, 202, 130), clickable=False))
    assert more.controls()[0]["label"] == ""
    assert more.fingerprint != scene.fingerprint
    assert project(*[control()] * 60).controls(limit=2) == [
        {"index": 0, "label": "搜索"},
        {"index": 1, "label": "搜索"},
    ]


@pytest.mark.parametrize(
    "word,reason",
    [
        ("查找並轉帳", "payment"),
        ("Comprar", "payment"),
        ("Pagar", "payment"),
        ("支払う", "payment"),
        ("결제", "payment"),
        ("Оплатить", "payment"),
        ("Kaufen", "payment"),
        ("دفع", "payment"),
        ("Acheter", "payment"),
        ("发\u200b送", "send"),
        ("轉發", "send"),
        ("E N V O Y E R", "send"),
        ("إرسال", "send"),
        ("送信", "send"),
        ("Compartir", "send"),
        ("삭제", "delete"),
        ("LÖSCHEN", "delete"),
        ("清除数据", "delete"),
        ("Удалить", "delete"),
        ("ＢＯＲＲＡＲ", "delete"),
        ("Supprimer", "delete"),
        ("Allow", "permission"),
        ("許可", "permission"),
        ("同意", "permission"),
        ("Erlauben", "permission"),
        ("AutOrISeR", "permission"),
        ("تأكيد", "permission"),
    ],
)
def test_multilingual_actions_overrule_apparent_navigation(word, reason):
    assert risk_label(word) == reason
    scene = project(control("搜索", desc=word))
    assert RULES.classify(scene, "tap", TAP) == reason
    assert RULES.classify(scene, "click", {**TAP, "node": scene.nodes[0]}) == reason


@pytest.mark.parametrize(
    "label", ["获取验证码", "请求短信验证码", "Send OTP", "Request verification code"]
)
def test_only_an_isolated_request_button_can_ask_for_a_code_review(label):
    button = control(label, id="send")
    assert RULES.classify(project(button), "tap", TAP) == "verification"
    for change in (
        {"enabled": False},
        {"editable": True},
        {"clickable": False},
        {"inputType": 1},
        {"class": "android.widget.EditText"},
        {"text": label + " 37"},
        {"text": label + " 987654"},
        {"hint": label},
        {"desc": label},
        {"id": "otp_input"},
    ):
        assert project({**button, **change}).protected
    assert project(button, editor(label)).protected
    assert project(button, window_titles=[label]).protected


def test_high_risk_nested_labels_have_priority_over_plain_sends_and_deletes():
    parent = control("Send", (2, 50, 320, 150), id="delete")
    assert RULES.classify(project(parent, *fragments(["转", "账"])), "tap", TAP) == "payment"
    row = project(parent, control("允许访问", (12, 61, 92, 102), clickable=False))
    assert RULES.classify(row, "tap", TAP) == "permission"
    assert RULES.classify(project(control("付款", id="send")), "tap", TAP) == "payment"


def test_combined_child_labels_and_non_search_editors_cannot_auto_submit():
    button = control("搜索", (2, 50, 320, 150))
    parts = fragments(["发", "送"])
    row = project(button, *reversed(parts))
    assert RULES.classify(row, "tap", TAP) == "send"
    assert RULES.classify(project(editor("搜索")), "key", {"name": "enter"}) == "submit"
    field = editor("猫", hint="搜索")
    assert RULES.classify(project(field), "key", {"name": "enter"}) is None
    assert RULES.classify(project(field, *parts), "key", {"name": "enter"}) == "send"
    assert RULES.classify(
        project(control("搜索", **{"class": "android.widget.Switch"})), "tap", TAP
    )
    assert RULES.classify(project(control("搜索")), "tap", {**TAP, "ms": 500}) == "long_press"


def test_input_checks_focus_and_existing_prefix_across_screens():
    assert RULES.classify(project(editor()), "text", {"text": "小舟🌊"}) is None
    for nodes, value in [
        ([editor("验")], "证码"),
        ([editor("１２")], "３４"),
        ([editor(), editor()], "好"),
        ([editor(focused=False)], "好"),
        ([editor(enabled=False)], "好"),
        ([editor()], "abc\n"),
        ([editor()], "\u202e"),
        ([editor()], ""),
        ([editor()], "树" * 6000),
    ]:
        with pytest.raises(SafetyError):
            RULES.classify(project(*nodes), "text", {"text": value})
    assert (
        RULES.classify(project(editor("x")), "text", {"mode": "replace", "text": "树"})
        == "overwrite"
    )
    assert RULES.classify(project(editor()), "text", {"mode": "clear", "text": ""}) == "delete"


def test_utf16_selection_proof_and_cross_cursor_secret_fragments():
    def caret(value, start, end=None):
        return project(
            editor(value, selection_start=start, selection_end=start if end is None else end)
        )

    before = caret("🍜日", 2)
    after = caret("🍜晴日", 3)
    assert after.matches_edit(before, "晴")
    assert not caret("🍜晴月", 3).matches_edit(before, "晴")
    assert not caret("🍜晴日", 2).matches_edit(before, "晴")
    assert caret("🍜日", 1).protected and caret("🍜日", 4).protected
    assert caret("🍜日", 2).fingerprint != caret("🍜日", 3).fingerprint
    assert RULES.classify(caret("夏秋", 2, 1), "text", {"text": "冬"}) == "overwrite"
    for old, addition in (
        (caret("验码", 1), "证"),
        (caret("12x3", 2, 3), "４"),
        (caret("word", 0), "pass"),
        (caret("x", -1), "树"),
    ):
        with pytest.raises(SafetyError):
            RULES.classify(old, "text", {"text": addition})
    assert RULES.classify(caret("", -1), "text", {"text": "树"}) is None


@pytest.mark.parametrize(
    "parts",
    [
        ["2", "９", "1", "6"],
        ["１２", "-", "４７"],
        ["验", "证", "码"],
        ["one", " ti", "me"],
        ["p", "ass", "wo", "rd"],
        ["认", "证", "码"],
        ["re", "fresh", "token"],
        ["Ｏ", "Ｔ", "Ｐ"],
    ],
)
def test_per_device_fragment_state_survives_uncertain_clear(parts):
    history = InputHistory()
    for part in parts[:-1]:
        history.reserve(part)
    history.reserve("", "clear")
    with pytest.raises(SafetyError, match="unsafe_text"):
        history.reserve(parts[-1], "replace")
    InputHistory().reserve(parts[-1])
    history.reset()
    history.reserve(parts[-1])


def test_launch_checks_globs_and_empty_virtual_attestation():
    policy = Policy(blocked_apps=["org.secret.*", "org.test?", "org.private"])
    scene = project(package="", empty_virtual=True, masks=[])
    assert not scene.protected and scene.source == "empty" and not scene.nodes
    assert policy.classify(scene, "launch", {"package": "org.example.demo"}) is None
    assert policy.classify(scene, "launch", {"package": "com.android.settings"}) == "permission"
    for package in (
        "org.secret.app",
        "org.testB",
        "org.Private",
        "org.wallet",
        "org.bank",
        "org.authenticator",
    ):
        assert policy.is_blocked(package)
        assert project(control(), policy=policy, package=package).protected
        assert policy.classify(scene, "launch", {"package": package}) == "guarded"
    for op in ("tap", "key", "text", "click", "swipe"):
        with pytest.raises(SafetyError, match="empty_display"):
            policy.classify(scene, op, {})
    for extra in (
        {"display": 0},
        {"cached": True},
        {"window": 7},
        {"complete": False},
        {"masks": [(0, 0, 400, 48)]},
        {"nodes": [control()]},
    ):
        assert project(package="", empty_virtual=True, **extra).protected
    assert project(package="").protected
    with pytest.raises(ValueError):
        Policy(blocked_apps=["../app"])


def test_only_verified_vertical_scroll_goes_without_review():
    listing = control("菜单", (1, 60, 388, 620), clickable=False, scrollable=True)
    args = {"x": 210, "y": 480, "x2": 200, "y2": 95}
    scene = project(listing)
    assert RULES.classify(scene, "swipe", args) is None
    for changes in ({"x2": 5, "y2": 465}, {"y2": 20}, {"ms": 2200}):
        assert RULES.classify(scene, "swipe", {**args, **changes})
    for changes in ({"x": True}, {"x2": 400}, {"width": 350}, {"ms": False}, {"y": -1}):
        with pytest.raises(SafetyError):
            RULES.classify(scene, "swipe", {**args, **changes})
    with pytest.raises(SafetyError, match="masked_region"):
        RULES.classify(project(control(), masks=[[0, 255, 400, 291]]), "swipe", args)


def test_duplicates_and_foreign_controls_are_not_click_proof():
    scene = project(control())
    for state in (
        project(control(), control()),
        project(control("返回")),
        project(control(enabled=False)),
    ):
        with pytest.raises(SafetyError):
            RULES.classify(state, "click", {**TAP, "node": scene.nodes[0]})
    assert RULES.classify(scene, "click", {**TAP, "node": scene.nodes[0]}) is None
    assert (
        RULES.classify(project(control(), package="com.android.settings"), "tap", TAP)
        == "permission"
    )


def test_readiness_ignores_a_clock_without_weakening_before_action_verification():
    def page(at, **state):
        return project(
            control(at, (20, 10, 160, 50), clickable=False),
            control("Details", **state),
        )

    before = page("13:08")
    after = page("13:09")
    assert before.fingerprint != after.fingerprint
    assert before.action_fingerprint == after.action_fingerprint
    assert after.action_fingerprint != page("13:09", selected=True).action_fingerprint
    assert after.action_fingerprint != page("13:09", enabled=False).action_fingerprint
    assert after.action_fingerprint != page("13:09", window=8).action_fingerprint
    assert project(editor("晴")).action_fingerprint != project(editor("雨")).action_fingerprint
    assert not project(control("密码")).action_fingerprint


def test_action_fingerprint_tracks_scrolled_rows_and_nested_button_captions():
    def page(at, title, row):
        return project(
            control("", (5, 5, 390, 670), clickable=False, scrollable=True),
            control(at, (100, 10, 175, 55), clickable=False),
            control("", (20, 245, 380, 315)),
            control(title, (32, 260, 330, 300), clickable=False),
            control(row, (20, 330, 390, 386), clickable=False),
        )

    base = page("02:17", "Search", "第一行").action_fingerprint
    assert base == page("02:18", "Search", "第一行").action_fingerprint
    assert base != page("02:18", "Cancel", "第一行").action_fingerprint
    assert base != page("02:18", "Search", "第二行").action_fingerprint
