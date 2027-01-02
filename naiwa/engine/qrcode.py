# SPDX-License-Identifier: Apache-2.0
"""A dependency-free, fixed-size QR encoder for Android wireless debugging.

Version 3-L in byte mode fits a 53-byte pairing string in a single block.
The 29-module image plus a four-module border fits even an 80-column console.
"""

from __future__ import annotations

from ..qr import matrix

_SIZE = 29


def qr_matrix(payload: str) -> list[list[bool]]:
    return matrix(payload, size=_SIZE, blocks=1, capacity=55, parity=15)


def qr_terminal(payload: str) -> str:
    """Render entirely in memory with explicit dark and light terminal colors."""
    light = [False] * (_SIZE + 8)
    rows = [light] * 4 + [[False] * 4 + row + [False] * 4 for row in qr_matrix(payload)]
    rows += [light] * 4
    lines = []
    for row in rows:
        line, previous = "", None
        for dark in row:
            if dark != previous:
                line += "\x1b[40m" if dark else "\x1b[107m"
                previous = dark
            line += "  "
        lines.append(line + "\x1b[0m")
    return "\n".join(lines)
