# SPDX-License-Identifier: Apache-2.0
"""Local synthetic raster fixtures only. No OCR package or model is imported."""

from __future__ import annotations

import base64
from io import BytesIO
from unittest.mock import Mock

import pytest
from PIL import Image

from naiwa.safety import OmniParserV3, Policy, SafetyError


def card(color="orange", size=(241, 361), codec="PNG"):
    out = BytesIO()
    Image.new("RGB", size, color).save(out, codec)
    return out.getvalue()


def candidate(text="Search", **overrides):
    return {"text": text, "box": [22, 55, 127, 110], "clickable": True, **overrides}


def visual_state(**overrides):
    return {
        "display": 0,
        "width": 482,
        "height": 722,
        "package": "org.example.canvas",
        "complete": True,
        "sensitive": False,
        "visual_verified": True,
        "window": 2,
        "revision": 23,
        "nodes": [],
        **overrides,
    }


def observe(provider, **overrides):
    state = visual_state(**{"frame": card(), **overrides})
    return Policy(visual=provider).project(state, display=0, width=241, height=361)


@pytest.mark.parametrize(
    "change",
    [
        {"visual_verified": False},
        {"visual_verified": 1},
        {"cached": True},
        {"sensitive": True},
        {"window_titles": ["Verify password"]},
        {"window_titles": ["main", "dialog"]},
        {"visual_markers": ["org.example:id/otp_control"]},
        {"visual_markers": ["org.example:id/myOtpBoxes"]},
        {"visual_markers": ["org.example.widgets.EnterOTPView"]},
        {"visual_markers": ["org.example.widgets.CardPinPad"]},
        {"visual_markers": ["android.widget.EditText"]},
        {"visual_markers": ["X" * 1025]},
        {"visual_markers": ["label"] * 257},
        {"visual_markers": [True]},
        {"revision": None},
        {"revision": False},
        {"revision": -1},
        {"overlay": True},
        {"window": None},
        {"window": -1},
        {"frame": b"invalid"},
        {"frame": card(size=(242, 361))},
        {"package": "org.bank"},
        {"package": "org.settings"},
        {"package": "com.android.systemui"},
        {"package": "org.example.sms"},
        {"display": 9},
        {"width": 240},
        {"reason": "root_unavailable"},
        {"masks": [[0, 0, 482, 20]]},
        {"ime": True},
        {"complete": False},
    ],
)
def test_plugin_never_receives_unverified_protected_masked_or_wrong_frames(change):
    provider = Mock(return_value=[candidate()])
    if "frame" not in change:
        assert not Policy(visual=provider).can_visual(
            visual_state(**change), display=0, width=241, height=361
        )
    scene = observe(provider, **change)
    provider.assert_not_called()
    assert scene.protected and not scene.controls()


def test_preflight_never_requires_pixels_and_rejects_virtual_or_blocked_sources():
    provider = Mock(return_value=[candidate()])
    policy = Policy(visual=provider, blocked_apps=("org.example.hidden",))
    view = dict(display=0, width=241, height=361)
    assert policy.can_visual(visual_state(), **view)
    assert policy.can_visual(
        visual_state(visual_markers=["org.example:id/shoppingDetails"] * 256), **view
    )
    assert not Policy().can_visual(visual_state(), **view)
    assert not policy.can_visual(visual_state(package="org.example.hidden"), **view)
    assert not policy.can_visual(visual_state(nodes=[candidate()]), **view)
    assert not policy.can_visual(visual_state(), display=0, width=0, height=361)
    assert not policy.can_visual(visual_state(display=1), display=1, width=241, height=361)
    secondary = policy.project(
        visual_state(display=1, frame=card()), display=1, width=241, height=361
    )
    assert secondary.protected
    provider.assert_not_called()


def test_visual_boxes_are_measured_in_the_actual_frame_coordinate_space():
    logical = card(size=(482, 722))
    provider = Mock(return_value=[candidate(box=(44, 110, 254, 220))])
    result = observe(provider, frame=logical)
    provider.assert_called_once_with(logical)
    assert result.source == "visual"
    assert result.nodes[0]["box"] == (22, 55, 127, 110)
    assert result.nodes[0]["logical_box"] == (44, 110, 254, 220)
    assert result.jpeg() == observe(lambda _: [candidate()]).jpeg()
    assert observe(provider, frame=card(size=(723, 1083))).protected
    assert provider.call_count == 1


def test_tree_precedes_visual_plugin_even_if_not_actionable_or_denied():
    provider = Mock(return_value=[candidate("unexpected")])
    normal = observe(provider, nodes=[candidate("菜单", clickable=False)])
    private = observe(provider, nodes=[candidate("验证码")])
    assert normal.source == "access" and normal.controls() == []
    assert private.protected
    provider.assert_not_called()
    assert observe(None).protected


def test_motion_invalidates_visual_proof_while_projection_never_contains_source_pixels():
    def plugin(frame):
        assert frame
        return [candidate(), candidate()]

    first = observe(plugin, frame=card("red"))
    next_frame = observe(plugin, frame=card("green", codec="JPEG"))
    assert first.source == "visual" and len(first.nodes) == 1
    assert first.nodes[0]["logical_box"] == (44, 110, 254, 220)
    assert first.fingerprint != next_frame.fingerprint
    assert first.fingerprint != observe(plugin, frame=card("red"), revision=24).fingerprint
    marked = observe(plugin, frame=card("red"), visual_markers=["org.example:id/drawing"])
    assert marked.fingerprint != first.fingerprint and marked.nodes == first.nodes
    assert first.jpeg() == next_frame.jpeg()
    assert first.controls() == [{"index": 0, "label": "Search"}]
    rule = Policy(visual=plugin)
    assert rule.classify(first, "click", {"node": first.nodes[0], "x": 55, "y": 72}) == "visual"
    with pytest.raises(SafetyError):
        rule.classify(first, "tap", {"x": 201, "y": 310})
    with pytest.raises(SafetyError):
        rule.classify(first, "text", {"text": "树"})


@pytest.mark.parametrize(
    "rows",
    [
        [candidate(), candidate("验证码", confidence=0.01)],
        [candidate(password=True)],
        [candidate(editable=True)],
        [candidate(focused=True)],
        [candidate(window=91)],
        [candidate(box=(-1, 2, 3, 4))],
        [candidate("密码")],
        [candidate()] * 1501,
        [],
    ],
)
def test_every_visual_candidate_is_untrusted(rows):
    scene = observe(lambda _: rows)
    assert scene.protected and not scene.controls()


def test_plugin_exception_never_leaks_and_visual_content_is_not_a_diagnostic():
    failure = Mock(side_effect=RuntimeError("synthetic local evidence"))
    result = observe(failure)
    assert result.protected and result.reason == "visual_unverified"
    assert "synthetic" not in repr(result)
    assert failure.call_count == 1


def test_omniparser_normalized_boxes_are_projected_outward_without_result_bitmap():
    source = card()

    def parse(encoded):
        assert base64.b64decode(encoded) == source
        return "discard this overlay", [
            {"bbox": [0.25, 0.1, 0.75, 0.4], "content": "查找", "interactivity": True},
            {"bbox": [0.01, 0.6, 0.99, 0.85], "content": None, "interactivity": False},
        ]

    result = observe(OmniParserV3(parse), frame=source)
    assert not result.protected and result.nodes[0]["box"] == (60, 36, 181, 145)
    assert result.controls() == [{"index": 0, "label": "查找"}]
    assert "discard" not in str(result.nodes)
    assert Image.open(BytesIO(result.jpeg())).size == (241, 361)


@pytest.mark.parametrize(
    "bad",
    [
        {"bbox": [False, 0, 1, 1]},
        {"bbox": [0, float("nan"), 1, 1]},
        {"bbox": [0.5, 0.8, 0.5, 1]},
        {"bbox": [0, 0, 1.1, 1]},
        {"content": []},
        {"interactivity": "yes"},
    ],
)
def test_bad_detector_metadata_fails_closed(bad):
    baseline = {"bbox": [0, 0, 1, 1], "content": "Search", "interactivity": True}
    plugin = OmniParserV3(lambda _: (None, [{**baseline, **bad}]))
    assert observe(plugin).protected
