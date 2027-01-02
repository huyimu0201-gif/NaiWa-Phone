# SPDX-License-Identifier: Apache-2.0
"""Payment evidence on the current screen. App names and prices alone are insufficient."""

from __future__ import annotations

import re

from .text import compact, normalize, sensitive

# Prefer checkout/transaction prompts to generic navigation words such as 钱包、支付、订单.
_CONFIRM = re.compile(
    r"收[银銀]台|(?:支付|付款|交易|转账|轉帳)(?:密[码碼]|金[额額]|[详詳]情|[验驗][证證])|"
    r"(?:[应應]付|[实實]付)金[额額]|(?:[确確][认認]|立即|指[纹紋]|刷[脸臉]|人[脸臉])"
    r"(?:支付|付款|转账|轉帳|[汇匯]款)|(?:[请請][输輸]入|[验驗][证證])支付|"
    r"confirmpayment|paynow|payment(?:password|details|confirmation|verification|amount)|"
    r"confirmtransfer|enterpaymentpin|amountdue|securecheckout"
)
_ACTIVITY = re.compile(
    r"cashier|payment(?:activity|dialog|fragment|sheet)|checkout(?:activity|fragment)|"
    r"walletpayui|walletpaidorderdetailui|paypassword|wxpayentryactivity|"
    r"(?:pay|payment)confirm(?:button|dialog|activity)|remittance(?:ui|activity)"
)
_AMOUNT = re.compile(r"[¥￥$€£]\s*\d|\d(?:[.,]\d{1,2})?\s*(?:元|人民币|USD|CNY|EUR)\b", re.I)
_CHOICE = re.compile(
    r"选择支付方式|支付方式|付款方式|付款账户|付款[码碼]|收款[码碼]|向商家付款|"
    r"paymentmethod|checkout|billingaddress|转账给|轉帳給"
)


def _valid_box(box: object) -> tuple[int, int, int, int] | None:
    if (
        isinstance(box, (tuple, list))
        and len(box) == 4
        and all(type(n) is int for n in box)
        and box[0] <= box[2]
        and box[1] <= box[3]
    ):
        return (box[0], box[1], box[2], box[3])
    return None


def _horizontal_lines(
    entries: list[tuple[str, tuple[int, int, int, int], str]],
) -> list[list[tuple[tuple[int, int, int, int], str]]]:
    """Group horizontally aligned nodes by vertical overlap, matching projection.py."""
    if len(entries) < 2:
        return []
    ordered = sorted(entries, key=lambda item: (item[0], item[1][1] + item[1][3], item[1][0]))
    groups: list[list[tuple[tuple[int, int, int, int], str]]] = []
    line: list[tuple[tuple[int, int, int, int], str]] = []
    owner, center, height = "", 0, 0
    for window, box, value in ordered:
        _, top, _, bottom = box
        if line and (window != owner or top + bottom - center > min(height, bottom - top)):
            if len(line) > 1:
                groups.append(line)
            line = []
        if not line:
            owner, center, height = window, top + bottom, bottom - top
        line.append((box, value))
    if len(line) > 1:
        groups.append(line)
    return groups


def _line_phrases(line: list[tuple[tuple[int, int, int, int], str]]) -> tuple[str, ...]:
    """Return whole-line and gap-segmented horizontal reconstructions in visual order."""
    ordered = sorted(line)
    words = [word for _, word in ordered]
    phrases = ["".join(words), " ".join(words)]
    segment: list[str] = []
    previous = None
    for box, word in ordered:
        if previous is not None:
            gap = box[0] - previous[2]
            height = min(box[3] - box[1], previous[3] - previous[1])
            if gap > max(6, height) or gap < -height / 2:
                if len(segment) > 1:
                    phrases.append("".join(segment))
                    phrases.append(" ".join(segment))
                segment = []
        segment.append(word)
        previous = box
    if len(segment) > 1:
        phrases.append("".join(segment))
        phrases.append(" ".join(segment))
    return tuple(dict.fromkeys(phrases))


def payment_screen(snapshot: dict) -> bool:
    if not isinstance(snapshot, dict):
        return False
    if snapshot.get("payment") is True:
        return True
    titles = snapshot.get("window_titles") or ()
    if not isinstance(titles, (list, tuple)):
        titles = ()
    for value in (*titles[:64], snapshot.get("activity"), snapshot.get("window_title")):
        if isinstance(value, str):
            key = compact(value[:4096])
            if (
                _ACTIVITY.search(key)
                or _CONFIRM.search(key)
                or key
                in {"checkout", "payment", "支付确认", "付款码", "收款码", "支付方式", "付款方式"}
            ):
                return True
    nodes = snapshot.get("nodes")
    if not isinstance(nodes, (list, tuple)):
        return False
    choice = amount = False
    default_window = snapshot.get("window", 0)
    line_entries: list[tuple[str, tuple[int, int, int, int], str]] = []
    # Class markers have no position-dependent meaning. Other fields still
    # contribute to the payment prompt even on adjacent views of the same class.
    last_class = ""
    for row in nodes[:1500]:
        if not isinstance(row, dict):
            continue
        for field in ("id", "resource_id", "class"):
            marker = row.get(field)
            if not isinstance(marker, str) or not marker:
                continue
            if field == "class":
                if marker == last_class:
                    continue
                last_class = marker
            if _ACTIVITY.search(compact(marker.rsplit("/", 1)[-1][:512])):
                return True
        # A draft or the text just typed into a search field is not a payment screen.
        if row.get("editable"):
            hint = row.get("hint")
            if isinstance(hint, str) and _CONFIRM.search(compact(hint[:16_384])):
                return True
            continue
        for field in (
            "text",
            "desc",
            "hint",
            "contentDescription",
            "label",
            "content_desc",
            "content_description",
            "content-desc",
            "value",
            "placeholder",
            "tooltip",
            "error",
            "state_description",
            "stateDescription",
        ):
            value = row.get(field)
            if value is None or not isinstance(value, str) or not value:
                continue
            key = compact(value[:16_384])
            if not key:
                continue
            if _CONFIRM.search(key) or (
                not row.get("clickable") and key in {"付款码", "收款码", "支付确认", "checkout"}
            ):
                return True
            choice |= bool(_CHOICE.search(key)) or key in {
                "支付",
                "付款",
                "pay",
                "确认订单",
                "确认购买",
                "转账",
            }
            amount |= bool(_AMOUNT.search(value[:16_384]))
            box = _valid_box(row.get("box")) if field == "text" and len(key) <= 12 else None
            if box is not None:
                line_entries.append((str(row.get("window", default_window))[:32], box, key))
    if choice and amount:
        return True
    return any(
        _CONFIRM.search(compact(phrase))
        for line in _horizontal_lines(line_entries)
        for phrase in _line_phrases(line)
    )


# A payment screen can be reviewed. Credentials cannot. Inspect the original
# fields before the redactor discards hints, disabled nodes, masks or split labels.
_PASSWORD = re.compile(
    r"密[码碼]|口令|暗[証证證]番[号號]|パスワード|비밀번호|пароль|كلمةالمرور|"
    r"password|passcode|passphrase|contraseña|contrasena|senha|motdepasse|"
    r"kennwort|passwort|katasandi|matkhau|(?:enter|payment|pay|verify|input|unlock|transaction|security|bank|new|confirm)pin|"
    r"pin(?:entry|input|code|pad|view|field|edit|keyboard|lock|码|碼)|"
    r"(?:pay|input|login|edit|confirm|transaction)pwd|pwd(?:edit|field|input|view|pad)|"
    r"pindigits|支付暗号|passw[dr]|pass(?:word)?keypad"
)
_PIN = re.compile(r"(?<![a-z])(?:p[\W_]*i[\W_]*n|pwd)(?![a-z])", re.I)
_DIGIT_KEY = re.compile(
    r"(?:(?:num(?:ber)?|digit|key|btn|button|数字|按键|鍵)\s*[_ :.-]?)?(\d)(?:\s*[a-z]{3,4})?", re.I
)
_KEY_ID = re.compile(r"(?:^|_)(?:num(?:ber)?|digit|key|btn|button)_?(\d)$", re.I)


def keypad_digit(row: dict) -> str | None:
    """Custom PIN pads can expose only a button id or a spoken digit label."""
    for field in (
        "text",
        "desc",
        "contentDescription",
        "content_description",
        "label",
        "id",
        "resource_id",
    ):
        value = row.get(field)
        if not isinstance(value, str) or not value:
            continue
        if field in ("id", "resource_id"):
            match = _KEY_ID.search(value.rsplit("/", 1)[-1])
        else:
            match = _DIGIT_KEY.fullmatch(normalize(value))
        if match:
            return str(int(match[1]))
    return None


_PRIVACY_FIELDS = (
    "text",
    "hint",
    "id",
    "resource_id",
    "class",
    "desc",
    "label",
    "value",
    "placeholder",
    "tooltip",
    "error",
    "state_description",
    "stateDescription",
    "contentDescription",
    "content_desc",
    "content_description",
    "content-desc",
)


def _credential_label(value: object) -> bool:
    if not isinstance(value, str) or not value:
        return False
    clean = normalize(value[:16_384])
    if not clean:
        return False
    key = compact(clean)
    return bool(_PASSWORD.search(key) or key in ("pwd", "pin") or _PIN.search(clean))


_HELP_TITLE = re.compile(
    r"""(?:
        (?:(?:faq|(?:account\s+)?help)\s*:\s*(?:how\s+to\s+)?|how\s+(?:to|(?:can|do)\s+i)\s+)
          (?:change|reset|recover)\s+(?:(?:my|your|a)\s+)?password
        | password\s+(?:help|faq)
        | (?:(?:常见问题|帮助|常見問題|幫助)\s*:\s*(?:如何)?|如何|怎样|怎樣)
          (?:修改|更改|重置|找回)密[码碼]
        | (?:(?:常见问题|帮助|常見問題|幫助)\s*:\s*)?忘[记記]密[码碼]怎么[办辦]
        | 密[码碼](?:帮助|幫助)
    )\??""",
    re.I | re.X,
)
_INTERACTIVE = (
    "focused",
    "interactive",
    "scrollable",
    "isInteractive",
    "tappable",
    "long_clickable",
    "longClickable",
    "checkable",
    "checked",
    "selected",
    "isFocusable",
    "isEditable",
    "isClickable",
    "isFocused",
    "isLongClickable",
    "isScrollable",
)
_CAPTION_FIELDS = (
    "text",
    "desc",
    "hint",
    "contentDescription",
    "content_description",
    "content-desc",
    "label",
)
_LINE_FIELDS = (
    "text",
    "hint",
    "desc",
    "label",
    "value",
    "placeholder",
    "tooltip",
    "error",
    "state_description",
    "stateDescription",
    "contentDescription",
    "content_desc",
    "content_description",
    "content-desc",
)
_PROMPT = re.compile(
    r"(?:log|sign)[\s_-]*in|unlock|auth|keyguard|credential|验证码|登录|解锁|[•●*∗]{2,}", re.I
)
_MASK_GLYPH = re.compile(r"[•●∗]")
_MASK_RUN = re.compile(r"[•●∗]{4,}")


def _mask_entry(value: object) -> bool:
    if not isinstance(value, str) or not value:
        return False
    return bool(_MASK_RUN.fullmatch(re.sub(r"\s+", "", normalize(value[:16_384]))))


def _reconstructed_phrases(nodes: list | tuple, default_window: object = 0) -> list[str]:
    """Reconstruct horizontal text phrases across per-field and caption views."""
    by_field: dict[str, list[tuple[str, tuple[int, int, int, int], str]]] = {}
    for row in nodes[:1500]:
        if not isinstance(row, dict):
            continue
        box = _valid_box(row.get("box"))
        if box is None:
            continue
        window = str(row.get("window", default_window))[:32]
        normalized: dict[str, str] = {}
        for field in _LINE_FIELDS:
            value = row.get(field)
            if isinstance(value, str) and value:
                clean = normalize(value[:16_384])
                if clean:
                    normalized[field] = clean
                    by_field.setdefault(field, []).append((window, box, clean))
        for field in _CAPTION_FIELDS:
            clean = normalized.get(field)
            if clean:
                by_field.setdefault("", []).append((window, box, clean))
                break
    if "text" in by_field and by_field["text"] == by_field.get(""):
        del by_field["text"]
    phrases: list[str] = []
    for entries in by_field.values():
        for line in _horizontal_lines(entries):
            phrases.extend(_line_phrases(line))
    return phrases


def _static_help(snapshot: dict, nodes: list | tuple) -> bool:
    """Only a complete, passive article with verified input_context can qualify."""
    if (
        not nodes
        or len(nodes) > 1500
        or type(nodes[0]) is not dict
        or snapshot.get("complete") is not True
        or snapshot.get("sensitive") is not False
        or snapshot.get("system_bars_only", not snapshot.get("masks")) is not True
        or any(
            snapshot.get(k)
            for k in (
                "ime",
                "editor",
                "editor_session",
                "guarded",
                "cached",
                "visual_verified",
                "overlay",
                "secure",
                "stale",
                "truncated",
                "limited",
                "system_overlay",
            )
        )
        or payment_screen(snapshot)
        or any(
            _PROMPT.search(str(snapshot.get(k, "")))
            for k in ("activity", "window_title", "window_titles")
        )
    ):
        return False
    window = snapshot.get("window", nodes[0].get("window", 0))
    if type(window) is not int or window < 0:
        return False
    context = snapshot.get("input_context")
    if (
        type(context) is not list
        or len(context) != 4
        or type(context[0]) is not int
        or context[1] is not True
        or context != [window, True, None, []]
    ):
        return False
    for node in nodes:
        box = _valid_box(node.get("box")) if type(node) is dict else None
        if (
            type(node) is not dict
            or box is None
            or box[0] >= box[2]
            or box[1] >= box[3]
            or node.get("window", window) != window
            or node.get("package", snapshot.get("package")) != snapshot.get("package")
            or node.get("clickable") is not False
            or node.get("editable") is not False
            or node.get("focusable") is not False
            or any(node.get(k, False) is not False for k in _INTERACTIVE)
            or any(
                node.get(k)
                for k in (
                    "inputType",
                    "input_type",
                    "actions",
                    "action",
                    "hint",
                    "placeholder",
                    "error",
                    "value",
                )
            )
            or any(node.get(k, -1) != -1 for k in ("selection_start", "selection_end"))
            or node.get("class", "")
            not in (
                "",
                "TextView",
                "android.widget.TextView",
                "android.widget.FrameLayout",
                "android.widget.LinearLayout",
                "android.widget.RelativeLayout",
            )
            or keypad_digit(node) is not None
        ):
            return False
        for field in _PRIVACY_FIELDS:
            value = node.get(field)
            if not value:
                continue
            if type(value) is not str or len(value) > 16_384:
                return False
            norm = normalize(value)
            if field in ("text", "label") and _HELP_TITLE.fullmatch(norm):
                continue
            if _MASK_GLYPH.search(value) or _MASK_GLYPH.search(norm) or norm == "*":
                return False
            if sensitive(value) or _PROMPT.search(value) or _PROMPT.search(norm):
                return False
    for phrase in _reconstructed_phrases(nodes, snapshot.get("window", 0)):
        norm = normalize(phrase)
        if (
            _credential_label(phrase)
            or sensitive(phrase)
            or _PROMPT.search(phrase)
            or _PROMPT.search(norm)
        ):
            return False
    return True


def password_screen(snapshot: dict, *, allow_help: bool = True) -> bool:
    """Detect credential entry independently of approval mode or caller."""
    if not isinstance(snapshot, dict):
        return False
    if any(snapshot.get(k) for k in ("password", "isPassword", "payment_password", "pin_entry")):
        return True
    for key in ("activity", "window_title"):
        if _credential_label(snapshot.get(key)):
            return True
    for key in ("window_titles", "visual_markers"):
        labels = snapshot.get(key)
        if isinstance(labels, (list, tuple)) and any(_credential_label(v) for v in labels[:256]):
            return True
    nodes = snapshot.get("nodes")
    if not isinstance(nodes, (list, tuple)):
        return False
    help_title = False
    last_class = ""
    for row in nodes[:1500]:
        if not isinstance(row, dict):
            continue
        if row.get("password") or row.get("isPassword"):
            return True
        for field in ("inputType", "input_type"):
            value = row.get(field)
            if isinstance(value, str) and len(value) <= 64:
                if _credential_label(value):
                    return True
                try:
                    value = int(value, 0)
                except ValueError:
                    continue
            if type(value) is int and value & 0xFFF in (0x81, 0x91, 0xE1, 0x12):
                return True
        for field in _PRIVACY_FIELDS:
            value = row.get(field)
            if value is None or not isinstance(value, str) or not value:
                continue
            if field == "class":
                if value == last_class:
                    continue
                last_class = value
            if _credential_label(value) or (
                field not in ("class", "id", "resource_id") and _mask_entry(value)
            ):
                if (
                    allow_help
                    and field in ("text", "label")
                    and len(value) <= 128
                    and _HELP_TITLE.fullmatch(normalize(value))
                ):
                    help_title = True
                    continue
                return True
    if any(
        _credential_label(phrase) or _mask_entry(phrase)
        for phrase in _reconstructed_phrases(nodes, snapshot.get("window", 0))
    ):
        return True
    if help_title and not _static_help(snapshot, nodes):
        return True
    return False
