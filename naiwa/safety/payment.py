# SPDX-License-Identifier: Apache-2.0
"""Payment evidence on the current screen. App names and prices alone are insufficient."""

from __future__ import annotations

import re

from .text import compact, normalize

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
    lines = {}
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
            if isinstance(hint, str) and _CONFIRM.search(compact(hint[:256])):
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
            box = row.get("box")
            if (
                field == "text"
                and len(key) <= 12
                and isinstance(box, (tuple, list))
                and len(box) == 4
                and all(type(n) is int for n in box)
            ):
                lines.setdefault((str(row.get("window", 0))[:32], box[1]), []).append((box[0], key))
    if choice and amount:
        return True
    return any(
        _CONFIRM.search("".join(word for _, word in sorted(line)))
        for line in lines.values()
        if len(line) > 1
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
    key = compact(value[:16_384])
    return bool(_PASSWORD.search(key) or key in ("pwd", "pin") or _PIN.search(value[:16_384]))


def password_screen(snapshot: dict) -> bool:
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
    lines = {}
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
            if _credential_label(value):
                return True
            box = row.get("box")
            if (
                len(value) <= 24
                and field not in ("class", "id", "resource_id")
                and not (row.get("editable") and field in ("text", "value"))
                and isinstance(box, (tuple, list))
                and len(box) == 4
                and all(type(n) is int for n in box)
            ):
                lines.setdefault((str(row.get("window", 0))[:32], box[1]), []).append(
                    (box[0], value)
                )
    return any(
        _credential_label("".join(word for _, word in sorted(line)))
        for line in lines.values()
        if len(line) > 1
    )
