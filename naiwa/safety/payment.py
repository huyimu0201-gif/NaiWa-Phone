# SPDX-License-Identifier: Apache-2.0
"""Payment evidence on the current screen. App names and prices alone are insufficient."""

from __future__ import annotations

import re

from .text import compact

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
    for row in nodes[:1500]:
        if not isinstance(row, dict):
            continue
        for field in ("id", "resource_id", "class"):
            marker = row.get(field)
            if isinstance(marker, str) and _ACTIVITY.search(
                compact(marker.rsplit("/", 1)[-1][:512])
            ):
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
            if not isinstance(value, str) or not value:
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
