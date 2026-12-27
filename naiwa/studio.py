# SPDX-License-Identifier: Apache-2.0
"""Closed desktop request catalogue and read-only projections for the native host."""

from __future__ import annotations

import re

from .companion import CompanionProvider
from .config import CLIENTS, Conflict, inject, registration_diff, source_command
from .contract import Fault, validated
from .demo import DemoProvider
from .engine import AndroidProvider, brand_guide
from .engine.apps import launcher_rows
from .mcp import ALIASES
from .pool import Surface
from .safety import guard_text
from .safety.payment import payment_screen
from .safety.projection import CALCULATORS

_DISPLAY = {"device": str, "virtual": bool}
_FRAME = {**_DISPLAY, "epoch": int, "stream": str, "generation": int}
_FILE = {**_FRAME, "path": str}

# Required fields, optional fields. No forwarding by arbitrary operation name.
COMMANDS = {
    "enroll_companion": ({"request": dict}, {}),
    "playbook_list": ({}, {}),
    "playbook_save": ({"task": str}, {}),
    "playbook_import": ({"content": str}, {}),
    "playbook_export": ({"id": str}, {}),
    "playbook_start": (
        {**_FRAME, "id": str, "values": dict, "mappings": dict, "confirm": bool},
        {},
    ),
    "playbook_advance": ({**_FRAME, "id": str, "revision": int, "confirm": bool}, {}),
    "playbook_status": ({"id": str}, {}),
    "playbook_cancel": ({"id": str}, {}),
    "devices": ({}, {}),
    "status": ({}, {}),
    "open": ({}, {"options": dict}),
    "open_app": ({**_FRAME, "package": str}, {}),
    "install_companion": (_FRAME, {}),
    "close": ({"pane": str}, {}),
    "stop_wireless": ({**_FRAME, "pane": str, "route": str, "confirmed": bool}, {}),
    "report": ({"task": str}, {}),
    "takeover": ({"device": str}, {"virtual": bool}),
    "intercept": (_FRAME, {}),
    "resume": ({"device": str}, {"virtual": bool}),
    "decide": ({"device": str, "id": str, "allow": bool}, {}),
    "approval_mode": ({"mode": str}, {}),
    "video_ticket": (_DISPLAY, {}),
    "input": ({**_FRAME, "action": str, "arguments": dict}, {"after_touch": str}),
    "copy": (_FRAME, {}),
    "file_list": ({**_FRAME, "directory": str}, {}),
    "file_push": (_FILE, {"directory": str}),
    "file_pull": (_FILE, {"directory": str, "name": str}),
    "apps": ({**_DISPLAY, "query": str}, {"refresh": bool}),
    "checkup": (_DISPLAY, {}),
    "guide": ({"brand": str}, {"api": int}),
    "pair_qr": ({}, {}),
    "pair_code": ({"address": str, "code": str}, {"connect": str}),
    "pair_connect": ({"address": str}, {}),
    "pair_status": ({"id": str}, {}),
    "pair_cancel": ({"id": str}, {}),
    "config_preview": (
        {"client": str},
        {"name": str, "original": str, "replace": bool, "source": bool},
    ),
    "rehearse": ({"scenario": str}, _DISPLAY),
}


def operation(data: dict) -> str:
    op = data.get("op") if type(data) is dict else None
    if type(op) is not str or op not in COMMANDS:
        raise Fault("invalid_local_request")
    required, optional = COMMANDS[op]
    types = {**required, **optional, "op": str}
    if not required.keys() <= data.keys() or data.keys() - types.keys():
        raise Fault("invalid_local_request")
    for key, value in data.items():
        if type(value) is not types[key]:
            raise Fault("invalid_local_request")
        if type(value) is str and ("\0" in value or re.search(r"[\ud800-\udfff]", value)):
            raise Fault("invalid_local_request")
    if "device" in data and not 1 <= len(data["device"]) <= 96:
        raise Fault("device_required")
    if "after_touch" in data and (
        data["action"] not in ("text", "key", "shortcut")
        or not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", data["after_touch"])
    ):
        raise Fault("invalid_local_request")
    return op


def guide(data: dict):
    brand, api = data["brand"], data.get("api")
    if brand not in ("xiaomi", "oplus", "vivo", "honor", "huawei", "samsung", "pixel", "generic"):
        raise Fault("invalid_brand")
    if api is not None and not 1 <= api <= 99:
        raise Fault("invalid_api")
    return brand_guide(brand, api)


def config_preview(data: dict):
    # A pure merge on a native-selected input. Never open a config path here.
    # Render a *separate* registration from empty input for the UI, so unrelated
    # values (even within an existing entry) cannot become a diff or error message.
    client, name = data["client"], data.get("name", "naiwa_phone")
    if client not in CLIENTS or name not in ALIASES:
        raise Fault("invalid_registration")
    original = data.get("original", "").encode()
    try:
        source = data.get("source", False)
        command, prefix = source_command() if source else ("naiwa-phone", ())
        result = inject(
            original,
            client,
            name=name,
            command=command,
            prefix=prefix,
            replace=data.get("replace", False),
        )
        preview = inject(
            b"",
            client,
            name=name,
            command="<Python>" if source else command,
            prefix=(*prefix[:-1], "<checkout>/run.py") if source else (),
        )
    except Conflict as exc:
        raise Fault(str(exc)) from None
    return {
        "client": client,
        "name": name,
        "changed": original != result,
        "preview": preview.decode(),
        "diff": registration_diff(original, result, preview, client, name),
        "merged": result.decode(),  # Native only. Never expose to the WebView.
    }


def capabilities(surface: Surface) -> dict[str, bool | str]:
    provider = surface.target.provider
    demo = isinstance(provider, DemoProvider)
    adb = isinstance(provider, AndroidProvider)
    result: dict[str, bool | str] = {
        "files": demo or adb or isinstance(provider, CompanionProvider),
        # scrcpy maps virtual-display power requests to the physical main screen.
        "power": demo or (adb and not surface.target.virtual),
        "shortcuts": demo or adb or isinstance(provider, CompanionProvider),
        "touch": adb,
    }
    if surface.target.route == "secure":
        control = getattr(surface.endpoint, "control_status", "unknown")
        result["control"] = control if control in ("available", "blocked", "unknown") else "unknown"
    return result


def applications(query: str, endpoint, *, refresh: bool = False):
    if len(query) > 80 or not query.isprintable() or "*" in query:
        raise Fault("invalid_query")
    # Localized labels are only projected to the desktop. The Agent surface
    # continues to receive its separate, bounded list of package ids.
    rows = launcher_rows(endpoint.applications(query.strip(), refresh=refresh), query)
    apps = [row for row in rows if "." in row["package"]][:512]
    return {"packages": [row["package"] for row in apps], "apps": apps}


def input_fields(action: str, args: dict, surface: Surface) -> dict:
    if action == "power":
        if set(args) != {"on"} or type(args["on"]) is not bool:
            raise Fault("invalid_arguments")
        if not capabilities(surface)["power"]:
            raise Fault("main_display_required")
        return args.copy()
    if action == "shortcut":
        if set(args) != {"name"} or args["name"] not in ("select_all", "newline"):
            raise Fault("invalid_arguments")
        if not capabilities(surface)["shortcuts"]:
            raise Fault("shortcut_unavailable")
        return args.copy()
    if action not in ("key", "tap", "swipe", "text", "launch"):
        raise Fault("invalid_local_action")
    if {"session", "wait_ms"} & args.keys():
        raise Fault("invalid_arguments")
    fields = validated("phone_" + action, {**args, "session": "local"})
    fields.pop("session")
    fields.pop("wait_ms")
    return fields


def calculator_tap(scene, action: str, fields: dict) -> dict | None:
    """One local key on a known calculator, with a single visible matching button.

    Do not send text to an unfocused app or use guessed keypad coordinates.
    This convenience is intentionally absent from the Agent contract.
    """
    if (
        (scene.package not in CALCULATORS and scene.package != "org.example.calculator")
        or scene.source != "access"
        or any(n["editable"] and n["focused"] for n in scene.nodes)
    ):
        return None
    if action == "text" and fields.get("mode") == "insert":
        token = fields["text"]
        if len(token) != 1 or token not in "0123456789+−-x×*/÷.=":
            return None
        symbol = {"-": "−", "*": "×", "x": "×", "/": "÷"}.get(token, token)
        labels = {symbol, token}
        if token.isdecimal():
            labels.update({"Digit " + token, "数字 " + token})
    elif action == "key" and fields["name"] in ("delete", "enter"):
        labels = {"Backspace", "退格", "⌫"} if fields["name"] == "delete" else {"=", "等于"}
    else:
        return None
    matches = [
        n
        for n in scene.nodes
        if n["enabled"] and n["clickable"] and not n["editable"] and n["text"] in labels
    ]
    if len(matches) != 1:
        return None
    left, top, right, bottom = matches[0]["box"]
    return dict(
        width=scene.width,
        height=scene.height,
        x=(left + right - 1) // 2,
        y=(top + bottom - 1) // 2,
        ms=35,
    )


def companion_pad(snapshot, scene, action: str, fields: dict) -> dict | None:
    """Translate a local Huawei calculator key before dispatch, never after an IME failure.

    The formula is a focused editor even when the app doesn't show a keyboard.
    System gesture strips can clip a key's edge. Require the original button and an
    unobstructed centre on the same window. Do not change the Agent projection.
    """
    if (
        scene.protected
        or scene.source != "access"
        or scene.package != "com.huawei.calculator"
        or scene.display != 0
        or payment_screen(snapshot)
    ):
        return None
    token = fields.get("text") if action == "text" and fields.get("mode") == "insert" else None
    if action == "text" and (not token or len(token) != 1):
        return None
    if action == "key":
        token = {"delete": "del", "enter": "="}.get(fields["name"])
    if not token:
        return None
    ident = {
        "del": "del",
        "=": "eq",
        "+": "op_add",
        "-": "op_sub",
        "−": "op_sub",
        "*": "op_mul",
        "×": "op_mul",
        "/": "op_div",
        "÷": "op_div",
        ".": "dec_point",
    }.get(token)
    if len(token) == 1 and token in "0123456789":
        ident = "digit_" + token
    if not ident:
        return None
    prefix = scene.package + ":id/"
    nodes = snapshot["nodes"]
    editors = [n for n in nodes if n["editable"] and n["focused"]]
    keys = [n for n in nodes if n["id"] == prefix + ident]
    if len(editors) != 1 or len(keys) != 1:
        return None
    editor, button = editors[0], keys[0]
    if (
        editor["id"] != prefix + "formula"
        or not editor["enabled"]
        or not scene.matches_text(editor["text"])
        or editor["window"] != button["window"]
        or not button["enabled"]
        or not button["clickable"]
        or button["editable"]
    ):
        return None
    left, top, right, bottom = button["box"]
    x = (left + right) * scene.width // (2 * snapshot["width"])
    y = (top + bottom) * scene.height // (2 * snapshot["height"])
    if any(
        n is not button
        and n["clickable"]
        and n["enabled"]
        and n["box"][0] <= (left + right) // 2 < n["box"][2]
        and n["box"][1] <= (top + bottom) // 2 < n["box"][3]
        for n in nodes
    ):
        return None
    if any(x0 <= x < x1 and y0 <= y < y1 for x0, y0, x1, y1 in scene.masks):
        return None
    return dict(width=scene.width, height=scene.height, x=x, y=y, ms=35)


def focused_editor(snapshot, scene) -> dict:
    editors = [
        row
        for row in snapshot["nodes"]
        if row.get("editable") is True and row.get("focused") is True
    ]
    if (
        len(editors) != 1
        or editors[0].get("enabled") is not True
        or editors[0].get("password") is not False
        or not scene.matches_text(editors[0].get("text"))
    ):
        raise Fault("editor_unverified")
    return editors[0]


def check_companion_edit(snapshot, scene, action: str, fields: dict):
    """Bound the resulting editor value, including the text outside a selection."""
    if action == "text":
        value, mode = fields["text"], fields.get("mode", "insert")
    elif (action, fields.get("name")) in (("shortcut", "newline"), ("key", "space")):
        if not any(n.get("focused") and n.get("editable") for n in snapshot["nodes"]):
            return
        value, mode = " ", "insert"
    else:
        return
    editor = focused_editor(snapshot, scene)
    original = len(editor["text"].encode("utf-16-le")) // 2
    left, right = editor.get("selection_start"), editor.get("selection_end")
    selected = (
        abs(right - left)
        if type(left) is int
        and type(right) is int
        and 0 <= min(left, right) <= max(left, right) <= original
        else 0
    )
    kept = original - selected if mode == "insert" else 0
    if original > 4096 or kept + len(value.encode("utf-16-le")) // 2 > 4096:
        raise Fault("editor_length_limit")


def selection(snapshot, scene) -> str:
    """One explicit, nonempty editor selection, measured in Android UTF-16 units."""
    row = focused_editor(snapshot, scene)
    value = row["text"]
    guard_text(value)
    start, end = row.get("selection_start"), row.get("selection_end")
    raw = value.encode("utf-16-le")
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(raw) // 2:
        raise Fault("selection_unverified")
    try:
        text = raw[2 * start : 2 * end].decode("utf-16-le")
    except UnicodeError:
        raise Fault("selection_unverified") from None
    guard_text(text)
    return text
