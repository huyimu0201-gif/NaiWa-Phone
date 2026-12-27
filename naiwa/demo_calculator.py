# SPDX-License-Identifier: Apache-2.0
"""One small offline calculator. The raster generator and accessibility tree share hit boxes."""

from decimal import Decimal, DecimalException, localcontext

_KEYS = (
    ("Clear", "Backspace", "%", "÷"),
    ("7", "8", "9", "×"),
    ("4", "5", "6", "−"),
    ("1", "2", "3", "+"),
    ("±", "0", ".", "="),
)
BUTTONS = tuple(
    (key, (20 + x * 82, 232 + y * 76, 94 + x * 82, 296 + y * 76))
    for y, row in enumerate(_KEYS)
    for x, key in enumerate(row)
)


class Calculator:
    def __init__(self):
        self.display = "0"
        self.operation = ""
        self.previous = Decimal(0)
        self.fresh = True

    def nodes(self):
        return [
            {"box": [24, 58, 242, 112], "text": "Calculator", "id": "heading"},
            *(
                {
                    "box": list(box),
                    "id": f"button_{i}",
                    "text": f"Digit {key}" if key.isdigit() else key,
                    "clickable": True,
                }
                for i, (key, box) in enumerate(BUTTONS)
            ),
        ]

    def tap(self, x, y):
        for key, (left, top, right, bottom) in BUTTONS:
            if left <= x < right and top <= y < bottom:
                self.press(key)
                return

    def press(self, key):
        if self.display == "Error" or key == "Clear":
            self.__init__()
        if key == "Clear":
            return
        if key == "Backspace":
            self.display = "0" if self.fresh else self.display[:-1]
            if self.display in ("", "-"):
                self.display = "0"
            return
        if key in "0123456789." and len(key) == 1:
            if self.fresh:
                self.display = "0"
                self.fresh = False
            if len(self.display) >= 12 or (key == "." and "." in self.display):
                return
            if self.display == "0" and key != ".":
                self.display = key
            else:
                self.display += key
            return
        if key not in ("±", "%", "+", "−", "×", "÷", "="):
            return
        try:
            with localcontext() as ctx:
                ctx.prec = 12
                ctx.Emax, ctx.Emin = 99, -99
                value = Decimal(self.display)
                if key == "±":
                    value = -value
                elif key == "%":
                    value /= 100
                else:
                    if not self.fresh and self.operation:
                        op = self.operation
                        if op == "+":
                            value = self.previous + value
                        elif op == "−":
                            value = self.previous - value
                        elif op == "×":
                            value = self.previous * value
                        elif op == "÷":
                            value = self.previous / value
                    self.previous = value
                    self.operation = "" if key == "=" else key
                self.display = (
                    str(value.normalize()) if value.adjusted() < -6 else format(value, "f")
                )
                if len(self.display) > 14:
                    self.display = format(value.normalize(), "E")
                self.fresh = key not in ("±", "%")
        except DecimalException:
            self.display = "Error"
            self.fresh = True
