# SPDX-License-Identifier: Apache-2.0
"""A dependency-free, fixed-size QR encoder for Android wireless debugging.

Version 3-L in byte mode fits a 53-byte pairing string in a single block.
The 29-module image plus a four-module border fits even an 80-column console.
"""

from __future__ import annotations

_SIZE = 29
_DATA = 55
_ECC = 15


def _multiply(a: int, b: int) -> int:
    value = 0
    while b:
        if b & 1:
            value ^= a
        a <<= 1
        if a & 256:
            a ^= 0x11D
        b >>= 1
    return value


def _codewords(payload: str) -> bytes:
    data = payload.encode("ascii")
    if not 1 <= len(data) <= _DATA - 2:
        raise ValueError("invalid_qr_payload_length")
    # Byte mode 0100, eight-bit length, text and a four-bit terminator.
    bits = f"0100{len(data):08b}" + "".join(f"{v:08b}" for v in data) + "0000"
    block = int(bits, 2).to_bytes(len(data) + 2, "big")
    block += (b"\xec\x11" * _DATA)[: _DATA - len(block)]
    # Reed-Solomon parity over GF(256), roots α^0 through α^14.
    poly, root = [1], 1
    for _ in range(_ECC):
        poly.append(0)
        for i in range(len(poly) - 1, 0, -1):
            poly[i] ^= _multiply(root, poly[i - 1])
        root = _multiply(root, 2)
    dividend = bytearray(block) + bytearray(_ECC)
    for i in range(_DATA):
        factor = dividend[i]
        for j, coefficient in enumerate(poly):
            dividend[i + j] ^= _multiply(factor, coefficient)
    return block + dividend[_DATA:]


def qr_matrix(payload: str) -> list[list[bool]]:
    """Dark modules are True. The caller supplies four modules of quiet zone."""
    n = _SIZE
    grid = [[None] * n for _ in range(n)]
    for i in range(n):
        grid[i][6] = grid[6][i] = i % 2 == 0
    for x, y in ((3, 3), (n - 4, 3), (3, n - 4), (n - 7, n - 7)):
        alignment = x == y == n - 7
        edge = 2 if alignment else 4
        for dy in range(-edge, edge + 1):
            for dx in range(-edge, edge + 1):
                if 0 <= x + dx < n and 0 <= y + dy < n:
                    radius = max(abs(dx), abs(dy))
                    grid[y + dy][x + dx] = radius != 1 if alignment else radius not in {2, 4}
    # Two copies of the level-L / mask-0 BCH format word, low bit first.
    first = [(8, y) for y in (*range(6), 7, 8)]
    first += [(x, 8) for x in (7, *range(5, -1, -1))]
    second = [(x, 8) for x in range(n - 1, n - 9, -1)] + [(8, y) for y in range(n - 7, n)]
    for strip in (first, second):
        for i, (x, y) in enumerate(strip):
            grid[y][x] = bool(0x77C4 & (1 << i))
    grid[n - 8][8] = True
    bits = "".join(f"{v:08b}" for v in _codewords(payload)) + "0000000"
    index = 0
    upward = True
    right = n - 1
    while right > 0:
        if right == 6:
            right -= 1
        for y in range(n - 1, -1, -1) if upward else range(n):
            for x in (right, right - 1):
                if grid[y][x] is None:
                    grid[y][x] = (bits[index] == "1") ^ ((x + y) % 2 == 0)
                    index += 1
        right -= 2
        upward = not upward
    if index != len(bits):
        raise RuntimeError("invalid_qr_layout")
    return grid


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
