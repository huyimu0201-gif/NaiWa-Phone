# SPDX-License-Identifier: Apache-2.0
"""Only projected controls cross the Agent boundary. No source image is retained."""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass, field
from io import BytesIO

from .text import SafetyError, continuation, following, sensitive, stable_label

Box = tuple[int, int, int, int]
_KEY = secrets.token_bytes(32)


def digest(data: bytes = b""):
    # Process-local. Do not export or persist these fingerprints.
    return hashlib.blake2b(data, key=_KEY, digest_size=32)


def inside(inner: Box, outer: Box) -> bool:
    return (
        outer[0] <= inner[0] < inner[2] <= outer[2] and outer[1] <= inner[1] < inner[3] <= outer[3]
    )


def overlaps(a: Box, b: Box) -> bool:
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


@dataclass(frozen=True, slots=True, repr=False)
class Editor:
    identity: tuple
    evidence: hashlib.blake2b
    search: bool
    prefix: hashlib.blake2b | None = None
    suffix: bytes = b""
    left: tuple[str, int] = ("", 0)
    right: tuple[str, int] = ("", 0)
    selected: bool = False

    @classmethod
    def capture(
        cls,
        identity: tuple,
        text: str,
        search: bool,
        selection: tuple[int, int] | None,
        *,
        relaxed: bool = False,
    ) -> Editor:
        evidence = digest(text.encode())
        raw = text.encode("utf-16-le")
        units = len(raw) // 2
        start, end = selection if selection is not None else (units, units)
        if start == end == -1:
            if text:
                return cls(identity, evidence, search)
            start = end = 0
        if not 0 <= start <= end <= units:
            raise SafetyError("unverified_window")
        # Android offsets count UTF-16 code units. A split surrogate must fail closed.
        prefix = raw[: 2 * start].decode("utf-16-le")
        suffix = raw[2 * end :].decode("utf-16-le")
        return cls(
            identity,
            evidence,
            search,
            digest(prefix.encode()),
            digest(suffix.encode()).digest(),
            ("", 0) if relaxed else continuation(prefix),
            ("", 0) if relaxed else following(suffix),
            start != end,
        )

    def check_insert(self, value: str) -> None:
        if self.prefix is None:
            raise SafetyError("selection_unverified")
        if sensitive(self.left[0] + value + self.right[0]) or sensitive(
            "0" * self.left[1] + value + "0" * self.right[1]
        ):
            raise SafetyError("unsafe_text")


@dataclass(frozen=True, slots=True, repr=False)
class Scene:
    display: int
    width: int
    height: int
    reason: str
    protected: bool = True
    package: str = ""
    source: str = "unavailable"
    fingerprint: str = ""
    nodes: tuple[dict, ...] = ()
    masks: tuple[Box, ...] = ()
    _editor: Editor | None = field(default=None, compare=False)
    _guard: str | None = None
    _risks: tuple[str | None, ...] = ()
    _search: frozenset[int] = frozenset()
    _exact: frozenset[int] = frozenset()

    @property
    def title(self) -> str | None:
        """Only a short projected heading, never a raw window title or draft."""
        if self.protected:
            return None
        for node in self.nodes:
            if (
                node["text"]
                and not node["editable"]
                and not node["clickable"]
                and node["box"][1] < self.height * 0.20
                and not sensitive(node["text"])
            ):
                return node["text"][:80]
        return None

    @property
    def action_fingerprint(self) -> str:
        """Readiness evidence only. Never use in place of the full pre-dispatch fingerprint."""
        if self.protected:
            return ""
        signature = digest()
        context = (self.package, self.source, self.display, self.width, self.height, self.masks)
        signature.update(repr(context).encode())
        regions: dict[int, list[Box]] = {}
        captions = []
        for n in self.nodes:
            if (
                n["clickable"]
                or n["editable"]
                or n["scrollable"]
                or n["long_clickable"]
                or n["focused"]
                or n["selected"]
                or n["checked"]
            ):
                signature.update(repr(tuple(n.values())).encode())
                regions.setdefault(n["window"], []).append(n["box"])
            elif n["text"]:
                captions.append(n)
        # Changes to button children and scrolled content count. Labels elsewhere
        # (clocks, progress tips, passive decoration) cannot confirm an action.
        for child in captions:
            label = stable_label(child["text"])
            if not label:
                continue
            for rect in regions.get(child["window"], ()):
                if inside(child["box"], rect):
                    signature.update(repr((child["window"], child["box"], label)).encode())
                    break
        if self._editor:
            signature.update(self._editor.evidence.digest())
            if self._editor.prefix:
                signature.update(self._editor.prefix.digest())
                signature.update(self._editor.suffix)
        return signature.hexdigest()

    def matches_text(self, text: str) -> bool:
        """Exact value of the only enabled focused editor. Never release the value."""
        if not self._editor or type(text) is not str:
            return False
        return secrets.compare_digest(
            self._editor.evidence.digest(), digest(text.encode()).digest()
        )

    def same_editor(self, before: Scene) -> bool:
        """Both projections must prove exactly one enabled focus at the same target."""
        return (
            self._editor is not None
            and before._editor is not None
            and before._editor.identity == self._editor.identity
        )

    def matches_edit(
        self, before: Scene, text: str, mode: str = "insert", *, resized_search: Box | None = None
    ) -> bool:
        """Check both halves for insertion at a cursor, or a whole-value replacement."""
        if type(text) is not str or not self._editor or not before._editor:
            return False
        if not self.same_editor(before):
            # The helper verified this exact new box on the original search node.
            # Accept it only for this read-back. Never relax same_editor for inputs.
            old, new = before._editor.identity, self._editor.identity
            if not (
                self.source == before.source == "access"
                and self._editor.search
                and before._editor.search
                and resized_search == new[4]
                and old[:4] == new[:4]
                and old[5:] == new[5:]
                and old[4][:2] == new[4][:2]
                and old[4][3] == new[4][3]
                and 0 < abs(old[4][2] - new[4][2]) <= 2 * (new[4][3] - new[4][1])
                and before.matches_text("") != self.matches_text("")
                and before.matches_text("") == (old[4][2] > new[4][2])
            ):
                return False
        if mode == "clear":
            return text == "" and self.matches_text("")
        if mode == "replace":
            return bool(text) and self.matches_text(text)
        if mode != "insert" or not text or before._editor.prefix is None:
            return False
        expected = before._editor.prefix.copy()
        expected.update(text.encode())
        if before._editor.suffix == digest().digest():
            return secrets.compare_digest(self._editor.evidence.digest(), expected.digest())
        return (
            self._editor.prefix is not None
            and not self._editor.selected
            and secrets.compare_digest(self._editor.prefix.digest(), expected.digest())
            and secrets.compare_digest(self._editor.suffix, before._editor.suffix)
        )

    def descendants(self, parent: dict) -> list[dict]:
        return [
            node
            for node in self.nodes
            if node["window"] == parent["window"]
            and node is not parent
            and inside(node["box"], parent["box"])
        ]

    def controls(self, limit: int = 36) -> list[dict]:
        """The gateway replaces index with a fresh lease-scoped opaque reference."""
        result = []
        for index, node in enumerate(self.nodes):
            if len(result) >= limit:
                break
            if not node["enabled"] or not (
                node["editable"] or node["clickable"] or node["scrollable"]
            ):
                continue
            label = node["text"]
            if node["editable"]:
                label = "Search" if index in self._search else "Editor"
            elif not label and node["clickable"]:
                labels = [child["text"] for child in self.descendants(node) if child["text"]]
                if len(labels) == 1:
                    label = labels[0]
            item = {"index": index, "label": (label or node["id"])[:48]}
            if node["editable"]:
                item["editor"] = "focused" if node["focused"] else "available"
            if node["scrollable"]:
                item["scroll"] = True
            for flag in ("selected", "checked"):
                if node[flag]:
                    item[flag] = True
            result.append(item)
        return result

    def jpeg(self) -> bytes:
        """Paint an independent layout at the video extent, never a camera or device bitmap."""
        from PIL import Image, ImageDraw, ImageFont

        width, height = self.width, self.height
        if self.protected:
            output = BytesIO()
            Image.new("RGB", (width, height), "black").save(output, format="JPEG")
            return output.getvalue()
        image = Image.new("RGB", (width, height), "#111923")
        painter = ImageDraw.Draw(image)
        size = max(10, min(46, min(width, height) // 26))
        for family in ("msyh.ttc", "PingFang.ttc", "NotoSansCJK-Regular.ttc", "DejaVuSans.ttf"):
            try:
                font = ImageFont.truetype(family, size)
                break
            except OSError:
                continue
        else:
            font = ImageFont.load_default(size)
        if not self.nodes:
            painter.text(
                (width // 2, height // 2),
                "EMPTY DISPLAY",
                fill="#9eaec4",
                font=font,
                anchor="mm",
            )
        for index, row in enumerate(self.nodes):
            if not row["enabled"]:
                continue
            left, top, right, bottom = row["box"]
            w, h = right - left, bottom - top
            if min(w, h) < 3:
                continue
            if row["clickable"] or row["editable"] or row["scrollable"]:
                painter.rectangle(
                    (left, top, right - 1, bottom - 1),
                    outline="#52c4c2" if row["focused"] else "#556e89",
                    width=max(1, width // 560),
                )
            label = row["text"]
            if row["editable"]:
                label = "Search" if index in self._search else "Editor"
            if not label or h < size or w < size:
                continue
            if font.getlength(label) > w - 4:
                label = label[: max(0, (w - 4) // (2 * size) - 1)] + "…"
            painter.text(
                ((left + right) // 2, (top + bottom) // 2),
                label,
                font=font,
                fill="#f1f5f9",
                anchor="mm",
            )
        for left, top, right, bottom in self.masks:
            painter.rectangle((left, top, right - 1, bottom - 1), fill="#111923")
        output = BytesIO()
        image.save(output, format="JPEG", quality=82)
        return output.getvalue()
