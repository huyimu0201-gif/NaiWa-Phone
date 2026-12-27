# SPDX-License-Identifier: Apache-2.0
"""Launcher labels are untrusted display strings, never action identifiers."""

import unicodedata

from .input import PACKAGE


def launcher_rows(rows: list, query: str) -> list[dict[str, str]]:
    if not isinstance(query, str) or len(query) > 80:
        raise ValueError("invalid_app_query")
    needle = query.strip().casefold()
    found: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        pkg, name = row.get("package"), row.get("name")
        if not isinstance(pkg, str) or len(pkg) > 255 or not PACKAGE.fullmatch(pkg):
            continue
        if not isinstance(name, str) or not 1 <= len(name) <= 100:
            continue
        label = name.strip()
        if (
            not label
            or label == pkg
            or any(unicodedata.category(c)[0] == "C" or c in "\u2028\u2029" for c in label)
        ):
            continue
        if pkg in found and found[pkg] != label:
            # An ambiguous name cannot be used to choose the target.
            found[pkg] = ""
        else:
            found[pkg] = label
    return [
        {"package": pkg, "name": label}
        for pkg, label in sorted(found.items(), key=lambda pair: (pair[1].casefold(), pair[0]))
        if label and (needle in pkg.casefold() or needle in label.casefold())
    ][:1024]


def scrcpy_rows(raw: str, installed: set[str]) -> list[dict[str, str]]:
    # scrcpy 5.2 wraps long labels onto a second, package-only line.
    lines = raw.split("\n")
    rows = []
    for index, line in enumerate(lines):
        if not line.startswith((" * ", " - ")):
            continue
        if index + 1 < len(lines) and lines[index + 1].startswith(" " * 34):
            label, package = line[3:], lines[index + 1].strip()
        else:
            label, _, package = line[3:].rstrip().rpartition(" ")
        if package in installed:
            rows.append({"name": label, "package": package})
    return launcher_rows(rows, "")
