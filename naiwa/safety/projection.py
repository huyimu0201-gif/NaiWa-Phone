# SPDX-License-Identifier: Apache-2.0
"""Validate the entire snapshot before pruning or limiting any public controls."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass

from .payment import keypad_digit, password_screen, payment_screen
from .scene import Box, Editor, Scene, digest, inside, overlaps
from .text import (
    SafetyError,
    compact,
    normalize,
    risk_label,
    sensitive,
    strongest,
    verification_request,
)
from .visual import Visual, frame_size

SYSTEM = re.compile(
    r"^android$|permissioncontroller|systemui|packageinstaller|settings|permissionmanager|"
    r"securitycenter|devicepolicy|accessibilityservice|mediaprojection",
    re.I,
)
_NO_VISUAL = re.compile(r"(?:^|\.)(?:mms|messaging|sms|ime|keyboard|otp|keyguard)(?:\.|$)", re.I)
_SEARCH = re.compile(r"search|find|搜索|搜尋|查找|検索|검색|buscar|recherche|suche|поиск")
_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,100}")
_EDIT_CLASS = re.compile(r"(?:edittext|autocompletetextview|textfield|searchautocomplete)$", re.I)
_FLAGS = (
    "enabled",
    "clickable",
    "editable",
    "scrollable",
    "focused",
    "selected",
    "checked",
    "long_clickable",
    "password",
)
_FIELDS = (
    "text",
    "desc",
    "hint",
    "id",
    "class",
    "contentDescription",
    "label",
    "value",
    "placeholder",
    "resource_id",
    "content_description",
    "content-desc",
    "tooltip",
    "error",
    "state_description",
    "stateDescription",
)
_EMPTY_VALUES = dict.fromkeys(_FIELDS, "")
_ENCODE_EVIDENCE = json.JSONEncoder(ensure_ascii=False, separators=(",", ":")).encode
_PASSWORD_TYPES = {0x81, 0x91, 0xE1, 0x12}
CALCULATORS = frozenset(
    {
        "com.huawei.calculator",
        "com.android.calculator2",
        "com.google.android.calculator",
        "com.samsung.android.app.calculator",
    }
)
_OPERATORS = {
    word: canonical
    for canonical, variants in (
        ("+", "+ 加 加号 plus add"),
        ("−", "− - 减 减号 minus subtract"),
        ("×", "× * 乘 乘以 乘号 multiply times"),
        ("÷", "÷ / 除 除以 除号 divide"),
        ("=", "= 等于 等号 equals"),
    )
    for word in variants.split()
}


def _require(ok: bool, reason: str = "unverified_window") -> None:
    if not ok:
        raise SafetyError(reason)


def _size(width: int, height: int) -> bool:
    return (
        type(width) is int
        and type(height) is int
        and 0 < min(width, height) <= max(width, height) <= 8192
        and width * height <= 16_777_216
    )


def _box(rect, extent: Box) -> Box:
    _require(type(rect) in (tuple, list) and len(rect) == 4)
    _require(all(type(c) is int for c in rect) and inside(rect, extent))
    return tuple(rect)


def _scale(box: Box, src: Box, dst: Box, *, outward: bool = False) -> Box:
    if src == dst:
        return box
    scaled = []
    for i, c in enumerate(box):
        d, s = dst[i % 2 + 2], src[i % 2 + 2]
        if outward:
            scaled.append((c * d + (s - 1 if i > 1 else 0)) // s)
        else:
            scaled.append((c * d + s // 2) // s)
    return tuple(scaled)


@dataclass(slots=True, repr=False)
class _Reading:
    window: int
    box: Box
    values: dict[str, str]
    flags: dict[str, bool]
    raw: str
    selection: tuple[int, int] | None
    input_type: int

    @property
    def editor_like(self) -> bool:
        # Missing editable semantics cannot turn a text field into a public label.
        return (
            self.flags["editable"]
            or bool(_EDIT_CLASS.search(self.values["class"]))
            or bool(self.input_type and self.flags["focused"])
        )

    @property
    def caption(self) -> str:
        fields = self.values
        return (
            fields["text"]
            or fields["desc"]
            or fields["hint"]
            or fields["contentDescription"]
            or fields["content_description"]
            or fields["content-desc"]
            or fields["label"]
        )


def _checked(value: str, memo: dict[str, str], relaxed: bool = False) -> str:
    if value not in memo:
        clean = normalize(value)
        if sensitive(clean):
            _require(relaxed, "sensitive_content")
            clean = ""
        memo[value] = clean
    return memo[value]


def _read_node(
    row: dict, extent: Box, window: int, package: str, memo: dict[str, str], relaxed: bool = False
) -> _Reading:
    _require(type(row) is dict)
    _require(row.get("package", package) == package)
    window = row.get("window", window)
    _require(type(window) is int and 0 <= window <= 2**31 - 1)
    box = _box(row.get("box"), extent)
    flags = {key: row.get(key, key == "enabled") for key in _FLAGS}
    _require(all(type(v) is bool for v in flags.values()))
    _require(
        not flags["password"]
        and all(row.get(key, False) is False for key in ("isPassword", "sensitive", "secure")),
        "sensitive_content",
    )
    input_type = row.get("inputType", row.get("input_type", 0))
    if type(input_type) is str and len(input_type) <= 12:
        input_type = int(input_type, 0)
    _require(type(input_type) is int and 0 <= input_type <= 2**31 - 1)
    _require(input_type & 0xFFF not in _PASSWORD_TYPES, "sensitive_content")
    # Preserve field order for the full fingerprint, including omitted fields.
    values = _EMPTY_VALUES.copy()
    visible = {}
    for key in _FIELDS:
        raw = row.get(key, "")
        if type(raw) is not str or len(raw) > 16_384:
            raise SafetyError("unverified_window")
        if not raw:
            continue
        # This exemption is local to this button. Never memoize it for a
        # subsequent field, disabled element, title, description or value.
        if (
            key == "text"
            and flags["clickable"]
            and flags["enabled"]
            and not flags["editable"]
            and not input_type
            and not _EDIT_CLASS.search(str(row.get("class", "")))
            and verification_request(raw)
        ):
            clean = normalize(raw)
        else:
            clean = _checked(raw, memo, relaxed)
        values[key] = clean
        if clean and key not in ("id", "resource_id", "class"):
            visible[clean] = None
    if len(visible) > 1:
        _checked(" ".join(visible), memo, relaxed)
    selection = None
    if "selection_start" in row or "selection_end" in row:
        start, end = row.get("selection_start"), row.get("selection_end")
        _require(type(start) is int and type(end) is int)
        selection = min(start, end), max(start, end)
    return _Reading(window, box, values, flags, row.get("text", ""), selection, input_type)


def _check_line(line: list[tuple[Box, str]]) -> None:
    """Reconstruct a heading in screen order even when traversal order is shuffled."""
    if len(line) < 2:
        return
    phrase: list[str] = []
    previous = None
    for box, caption in sorted(line):
        if previous:
            gap = box[0] - previous[2]
            height = min(box[3] - box[1], previous[3] - previous[1])
            if gap > max(6, height) or gap < -height / 2:
                if len(phrase) > 1:
                    _require(not sensitive("".join(phrase)), "sensitive_content")
                phrase = []
        if phrase and ":" in phrase[-1] and ":" in caption:
            phrase.append(" time ")
        phrase.append(caption)
        previous = box
    if len(phrase) > 1:
        _require(not sensitive("".join(phrase)), "sensitive_content")


def _arithmetic_keys(
    readings: list[_Reading], masks: tuple[Box, ...], extent: Box, video: Box
) -> frozenset[int]:
    """Identify only the ten buttons, never a displayed numeric value.

    Some real calculators enumerate the entire keypad before the operators.
    This exception needs a complete, unobstructed arithmetic layout
    with the calculator's descending rows, not a generic numeric prompt.
    """
    boxes: dict[str, Box] = {}
    digits = set()
    for i, row in enumerate(readings):
        if row.editor_like or row.window != readings[0].window:
            return frozenset()
        if not row.flags["clickable"] or not row.flags["enabled"]:
            continue
        label = row.caption
        if re.fullmatch(r"Digit [0-9]", label, re.I):
            label = label[-1]
        if len(label) == 1 and label in "0123456789":
            digits.add(i)
        elif label.casefold() in _OPERATORS:
            label = _OPERATORS[label.casefold()]
        else:
            continue
        box = _scale(row.box, extent, video)
        if (
            row.input_type
            or label in boxes
            or not inside(box, video)
            or any(overlaps(box, other) for other in (*boxes.values(), *masks))
        ):
            return frozenset()
        boxes[label] = box
    if len(boxes) != 15:
        return frozenset()
    for line in ("789", "456", "123"):
        left, middle, right = (boxes[k] for k in line)
        if left[2] > middle[0] or middle[2] > right[0]:
            return frozenset()
        if max(boxes[k][1] for k in line) >= min(boxes[k][3] for k in line):
            return frozenset()
    for column in ("741", "852", "963"):
        top, middle, bottom = (boxes[k] for k in column)
        if top[3] > middle[1] or middle[3] > bottom[1] or bottom[3] > boxes["0"][1]:
            return frozenset()
        if max(boxes[k][0] for k in column) >= min(boxes[k][2] for k in column):
            return frozenset()
    return frozenset(digits)


def _check_fragments(readings: list[_Reading], keypad: frozenset[int]) -> None:
    # A keypad can expose a row per digit, with no common label or useful bounds.
    digits: dict[int, int] = {}
    captions_match_text = True
    for i, row in enumerate(readings):
        caption = row.caption
        if caption != row.values["text"]:
            captions_match_text = False
        if i in keypad:
            continue  # Only the order-based heuristic. Check visual lines as usual below.
        if caption and caption.isdecimal():
            digits[row.window] = digits.get(row.window, 0) + len(caption)
            _require(digits[row.window] < 4, "sensitive_content")
        elif caption:
            digits[row.window] = 0
    ordered = sorted(readings, key=lambda row: (row.window, row.box[1] + row.box[3]))
    for field in (
        "",
        "text",
        "desc",
        "hint",
        "contentDescription",
        "content_description",
        "content-desc",
        "label",
        "value",
        "placeholder",
        "error",
        "state_description",
        "stateDescription",
    ):
        if field == "text" and captions_match_text:
            continue  # Already checked exactly this line layout in the caption pass.
        line = []
        owner, center, height = -1, 0, 0
        for row in ordered:
            value = row.values[field] if field else row.caption
            if not value:
                continue
            _, t, _, b = row.box
            if line and (owner != row.window or t + b - center > min(height, b - t)):
                _check_line(line)
                line = []
            if not line:
                owner, center, height = row.window, t + b, b - t
            line.append((row.box, value))
        _check_line(line)


def _visual_header(snapshot: dict, provider: Visual | None) -> None:
    package = snapshot["package"]
    window = snapshot.get("window")
    revision = snapshot.get("revision")
    _require(
        provider is not None
        and snapshot["display"] == 0
        and not snapshot["nodes"]
        and snapshot.get("visual_verified") is True
        and not snapshot.get("empty_virtual")
        and type(window) is int
        and 0 <= window <= 2**31 - 1
        and type(revision) is int
        and 0 <= revision < 2**63
        and len(snapshot.get("window_titles", ())) <= 1
        and not snapshot.get("masks")
        and not snapshot.get("cached")
        and not snapshot.get("ime")
        and not SYSTEM.search(package)
        and not _NO_VISUAL.search(package),
        "tree_unavailable",
    )
    markers = snapshot.get("visual_markers", ())
    _require(type(markers) in (tuple, list) and len(markers) <= 256, "visual_unverified")
    for marker in markers:
        _require(type(marker) is str and len(marker) <= 1024, "visual_unverified")
        _require(not sensitive(marker) and not _EDIT_CLASS.search(marker), "sensitive_content")


def _visual_nodes(
    snapshot: dict, provider: Visual | None, video: Box, logical: Box
) -> tuple[list, bytes, Box]:
    _visual_header(snapshot, provider)
    frame = snapshot.get("frame")
    window = snapshot["window"]
    try:
        size = frame_size(frame)
        _require(size in (video[2:], logical[2:]))
        rows = provider(frame)
        _require(type(rows) in (tuple, list) and 0 < len(rows) <= 1500)
        _require(all(r.get("window", window) == window for r in rows))
    except Exception:
        # Neither plugin errors nor its raw/annotated picture are diagnostics.
        raise SafetyError("visual_unverified") from None
    return rows, digest(frame).digest(), (0, 0, *size)


def _header(snapshot: dict, display: int, width: int, height: int, relaxed=False):
    _require(_size(width, height), "invalid_video_size")
    _require(type(snapshot) is dict)
    _require(type(display) is int and 0 <= display <= 2**31 - 1)
    _require(
        type(snapshot.get("display")) is int and snapshot["display"] == display, "display_mismatch"
    )
    _require(snapshot.get("sensitive") is False, "sensitive_content")
    _require(snapshot.get("complete") is True, "tree_incomplete")
    _require(snapshot.get("reason", "") in ("", "ok"))
    _require(
        not any(
            snapshot.get(k)
            for k in (
                "overlay",
                "system_overlay",
                "secure",
                "limited",
                "truncated",
                "stale",
            )
        )
    )
    sw, sh = snapshot.get("width"), snapshot.get("height")
    _require(_size(sw, sh))
    _require(abs(sw * height - sh * width) <= 0.021 * sh * width, "size_mismatch")
    logical, video = (0, 0, sw, sh), (0, 0, width, height)
    masks = snapshot.get("masks", [])
    _require(type(masks) in (tuple, list) and len(masks) <= 128)
    masks = tuple(_scale(_box(m, logical), logical, video, outward=True) for m in masks)
    rows = snapshot.get("nodes")
    _require(type(rows) in (tuple, list) and len(rows) <= 1500)
    titles = snapshot.get("window_titles", ())
    _require(type(titles) in (list, tuple) and len(titles) <= 64)
    for title in titles:
        _require(type(title) is str and len(title) <= 4096)
        _require(relaxed or not sensitive(title), "sensitive_content")
    return logical, video, masks, tuple(titles)


def can_visual(
    snapshot: dict,
    display: int,
    width: int,
    height: int,
    blocked: Callable[[str], bool],
    visual: Visual | None,
) -> bool:
    """Verify device evidence before capturing any pixels. No plugin or device I/O."""
    if visual is None:
        return False
    try:
        _header(snapshot, display, width, height)
        _require(not blocked(snapshot.get("package")), "blocked_app")
        _visual_header(snapshot, visual)
        return True
    except (SafetyError, ValueError, TypeError, OverflowError):
        return False


def _project(
    snapshot: dict,
    display: int,
    width: int,
    height: int,
    blocked: Callable[[str], bool],
    visual: Visual | None,
    manual: bool,
    relaxed: bool,
    agent: bool,
) -> Scene:
    logical, video, masks, titles = _header(snapshot, display, width, height, relaxed)
    package, rows = snapshot.get("package"), snapshot["nodes"]
    guard = "payment" if agent and payment_screen(snapshot) else None
    if agent and snapshot.get("guarded"):
        guard = guard or "guarded"
    stamp = digest(repr((display, video, logical, masks, titles)).encode())
    if agent and "input_context" in snapshot:
        # A different IME or input focus can occupy exactly the same pixels.
        stamp.update(repr((snapshot["input_context"], snapshot.get("editor_session"))).encode())
    if snapshot.get("empty_virtual") is True:
        _require(display > 0 and package == "" and not rows and not masks and not titles)
        _require("window" not in snapshot)
        _require(
            not any(
                snapshot.get(k)
                for k in (
                    "cached",
                    "frame",
                    "ime",
                    "visual_verified",
                )
            )
        )
        return Scene(
            display,
            width,
            height,
            "empty_virtual",
            protected=False,
            source="empty",
            fingerprint=stamp.hexdigest(),
        )
    _require(not blocked(package), "blocked_app")
    source = "access"
    extent = logical
    if not rows:
        rows, frame_stamp, extent = _visual_nodes(snapshot, visual, video, logical)
        _require(not password_screen({"nodes": rows}), "password")
        if payment_screen({"nodes": rows}):
            _require(agent, "payment")
            guard = "payment"
        stamp.update(frame_stamp)
        stamp.update(
            repr(
                (
                    snapshot["revision"],
                    snapshot["window"],
                    tuple(snapshot.get("visual_markers", ())),
                )
            ).encode()
        )
        source = "visual"
    stamp.update(repr((package, source, guard)).encode())
    readings = []
    budget = 2_097_152
    # Common Android class names, ids and labels often repeat hundreds of times.
    # Never retain a cache entry across requests, users, devices or stale revisions.
    checked: dict[str, str] = {}
    local_widget = False
    for row in rows:
        provider = row.get("package", package) if type(row) is dict else package
        if provider != package and source == "access" and (agent or (manual and relaxed)):
            _require(
                isinstance(provider, str)
                and len(provider) <= 255
                and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z0-9_]+)*", provider)
            )
            # Local editor receipts check the actual provider and overlap
            # at the target. An unrelated Launcher widget is still validated.
            if agent:
                guard = guard or "widget"
            else:
                _require(not row.get("focused"))
                local_widget = True
            stamp.update(repr((len(readings), provider)).encode())
        else:
            _require(provider == package)
        read = _read_node(row, extent, snapshot.get("window", 0), provider, checked, relaxed)
        if source == "visual":
            _require(not read.flags["editable"] and not read.flags["focused"], "visual_unverified")
        budget -= sum(map(len, read.values.values()))
        _require(budget >= 0)
        readings.append(read)
    keypad = frozenset()
    if (
        manual
        and source == "access"
        and package in CALCULATORS
        and len(titles) <= 1
        and snapshot.get("window", readings[0].window) == readings[0].window
        and not snapshot.get("ime")
        and not snapshot.get("cached")
    ):
        keypad = _arithmetic_keys(readings, masks, extent, video)
    if agent:
        # A custom PIN pad often exposes no editable field and no isPassword.
        # Detect digit keys even in shuffled trees or with separated labels.
        digits = {digit for row in rows if (digit := keypad_digit(row)) is not None}
        # Only nonempty inputs enter checked. Without a redaction, there is
        # no need to scan every field again to separate editor text from labels.
        if relaxed and (
            any(sensitive(title) for title in titles)
            or (
                "" in checked.values()
                and any(
                    raw and not checked.get(raw, raw) and raw.strip()
                    for row in rows
                    for key in _FIELDS
                    if not (row.get("editable") and key in ("text", "value"))
                    if (raw := row.get(key))
                )
            )
        ):
            guard = guard or "guarded"
        if len(digits) >= 6:
            if (
                source == "access"
                and not guard
                and not snapshot.get("ime")
                and (package in CALCULATORS or package.endswith(".calculator"))
            ):
                keypad = _arithmetic_keys(readings, masks, extent, video)
            _require(bool(keypad), "password")
    del checked
    if relaxed:
        # Keep controls usable even when a label looks like a code. Withhold
        # split secrets without erasing a calculator's individual digit keys.
        if package in CALCULATORS and readings:
            keypad = _arithmetic_keys(readings, masks, extent, video)
        try:
            _check_fragments(readings, keypad)
        except SafetyError:
            if agent:
                guard = guard or "guarded"
            for index, row in enumerate(readings):
                if index not in keypad and (row.caption.isdecimal() or len(row.caption) <= 2):
                    for key in row.values:
                        if key not in ("id", "class", "resource_id"):
                            row.values[key] = ""
    else:
        _check_fragments(readings, keypad)

    edits = {
        r.values[k].casefold()
        for r in readings
        if r.editor_like
        for k in ("text", "value")
        if r.values[k]
    }

    def echoed(text: str) -> bool:
        if not edits or not text:
            return False
        folded = text.casefold()
        return folded in edits or any(len(s) >= 2 and s in folded for s in edits)

    focused = [r for r in readings if r.flags["editable"] and r.flags["focused"]]
    if local_widget:
        # Do not broaden calculator key translation or selection to controls
        # supplied by a foreign package. Only the host editor can bind here.
        _require(len(focused) == 1 and focused[0].flags["enabled"])
    controls, risks, search, exact = [], [], set(), set()
    actions = {"": None}
    editor = None
    seen = set()
    for row in readings:
        flags, values = row.flags, row.values
        record = (row.window, row.box, flags, values, row.raw, row.selection, row.input_type)
        stamp.update(_ENCODE_EVIDENCE(record).encode())
        rect = _scale(row.box, extent, video)
        if not inside(rect, video) or any(overlaps(rect, mask) for mask in masks):
            continue
        logical_rect = _scale(row.box, extent, logical)
        resource = (values["id"] or values["resource_id"]).rsplit("/", 1)[-1]
        widget = values["class"].rsplit(".", 1)[-1]
        caption = row.caption
        # A text field may be echoed by another accessibility node.
        title = "" if row.editor_like or echoed(caption) else caption
        if source == "visual":
            key = (rect, title, flags["clickable"])
            if key in seen:
                continue
            seen.add(key)

        i = len(controls)
        if title and title == row.raw and len(title) <= 140:
            exact.add(i)
        meta = [resource, widget] + [
            v for k, v in values.items() if v and k not in ("text", "id", "resource_id", "class")
        ]
        evidence = " ".join(meta)
        for phrase in (evidence, caption):
            if phrase not in actions:
                actions[phrase] = risk_label(phrase)
        detected = strongest(actions[evidence], actions[caption])
        risks.append(detected)
        if flags["editable"] and not detected:
            field_identity = [resource, widget]
            field_identity.extend(
                values[k]
                for k in ("hint", "desc", "contentDescription")
                if values[k] and (not values["text"] or values["text"] not in values[k])
            )
            if _SEARCH.search(compact(" ".join(field_identity))):
                search.add(i)
        if len(focused) == 1 and row is focused[0] and flags["enabled"]:
            owner = digest(
                repr(
                    (values["id"], values["resource_id"], values["class"], row.input_type)
                ).encode()
            )
            identity = (package, display, row.window, owner.digest(), logical_rect, logical, video)
            editor = Editor.capture(identity, row.raw, i in search, row.selection, relaxed=relaxed)
        controls.append(
            {
                "text": title[:140],
                "id": resource if _ID.fullmatch(resource) and not echoed(resource) else "",
                "class": widget if _ID.fullmatch(widget) and not echoed(widget) else "",
                "window": row.window,
                "box": rect,
                "logical_box": logical_rect,
                **{k: v for k, v in flags.items() if k != "password"},
            }
        )
    _require(controls, "tree_unavailable")
    return Scene(
        display,
        width,
        height,
        "ok",
        protected=False,
        package=package,
        source=source,
        fingerprint=stamp.hexdigest(),
        nodes=tuple(controls),
        masks=masks,
        _editor=editor,
        _guard=guard,
        _risks=tuple(risks),
        _search=frozenset(search),
        _exact=frozenset(exact),
    )


def project(
    snapshot: dict,
    display: int,
    width: int,
    height: int,
    blocked: Callable[[str], bool],
    visual: Visual | None,
    *,
    manual: bool = False,
    relaxed: bool = False,
    agent: bool = False,
) -> Scene:
    if not _size(width, height):
        raise SafetyError("invalid_video_size")
    try:
        return _project(snapshot, display, width, height, blocked, visual, manual, relaxed, agent)
    except SafetyError as exc:
        return Scene(display, width, height, exc.code)
    except (ValueError, TypeError, OverflowError, UnicodeError):
        return Scene(display, width, height, "unverified_window")
