# SPDX-License-Identifier: Apache-2.0
"""Read-only comparison against two local Prism trees. Never print reference paths or data."""

from __future__ import annotations

import argparse
import io
from collections import defaultdict
from pathlib import Path

from PIL import Image, ImageSequence

if __package__:
    from . import audit_release as audit
    from . import desktop_icons
else:
    import audit_release as audit
    import desktop_icons

TEXT = audit.COMPARE | {
    ".bat",
    ".csproj",
    ".html",
    ".json",
    ".lock",
    ".manifest",
    ".md",
    ".sh",
    ".svg",
    ".swift",
    ".toml",
    ".txt",
    ".yaml",
    ".yml",
}
RASTER = {".avif", ".bmp", ".gif", ".ico", ".jpeg", ".jpg", ".png", ".webp"}
RUN = 96
CHUNK = RUN // 2
# Reviewed NaiWa headers from eee7a57, between <!doctype html> and <title>.
# They contain only standard charset, viewport, CSP and related metadata. A match
# extending even one byte outside the pinned region still fails the comparison.
HTML_HEADERS = {
    "a4d36757646418037941aee8f9ee87802480ae9e42274381cd5ed40d6acca6a5",  # desktop
    "48d3b4c73e9bb82807270d8091ca071dc6b01886daaa2d20334994225f371a91",  # phase 2.5
    "1c610e6c8d89827b67d409c5de603dd717e468a79461774e34c66e6685db5402",  # phase 3b
    "8f54ac930baeb01010b41ba8d1a4d7fedc6cb75b92996feb8b931008655240c5",  # audit
}


def metadata_only(text: bytes, start: int, stop: int) -> bool:
    head = text.find(b"<!doctypehtml>")
    title = text.find(b"<title>", head)
    return 0 <= head <= start < stop <= title and audit.sha(text[head:title]) in HTML_HEADERS


def pixels(raw: bytes):
    with Image.open(io.BytesIO(raw)) as image:
        if image.format == "ICO":
            frames = (image.ico.getimage(size) for size in image.ico.sizes())
        else:
            frames = ImageSequence.Iterator(image)
        for frame in frames:
            yield frame.size, audit.sha(frame.convert("RGBA").tobytes())


class SourceIndex:
    def __init__(self):
        self.files = {}
        self.rasters = {}
        self.blocks = {}
        self.anchors = defaultdict(list)
        self.headers = set()

    def add(self, name: str, suffix: str, raw: bytes):
        self.files[audit.sha(raw)] = name
        if suffix in RASTER:
            for key in pixels(raw):
                self.rasters[key] = name
        if suffix in TEXT:
            for block in audit.compare_blocks(raw):
                self.blocks[block] = name
            # Every 96-byte window contains an aligned 48-byte chunk. Index only
            # these chunks here and check every offset in the reference below.
            text = b"".join(raw.split())
            for offset in range(0, len(text) - CHUNK + 1, CHUNK):
                self.anchors[text[offset : offset + CHUNK]].append((name, text, offset))

    def check(self, suffix: str, raw: bytes):
        if name := self.files.get(audit.sha(raw)):
            raise audit.Failure("matching_file " + name)
        if suffix in RASTER:
            for key in pixels(raw):
                if name := self.rasters.get(key):
                    raise audit.Failure("matching_pixels " + name)
        if suffix not in TEXT:
            return
        for block in audit.compare_blocks(raw):
            if name := self.blocks.get(block):
                raise audit.Failure("matching_seven_lines " + name)
        ref = b"".join(raw.split())
        lookup = self.anchors.get
        for pos in range(len(ref) - CHUNK + 1):
            candidates = lookup(ref[pos : pos + CHUNK])
            if not candidates:
                continue
            for name, text, offset in candidates:
                left, right = offset, offset + CHUNK
                delta = pos - offset
                while left > max(0, -delta) and text[left - 1] == ref[left + delta - 1]:
                    left -= 1
                while (
                    right < min(len(text), len(ref) - delta) and text[right] == ref[right + delta]
                ):
                    right += 1
                if right - left >= RUN:
                    if not metadata_only(text, left, right):
                        raise audit.Failure("matching_96_bytes " + name)
                    self.headers.add(name)


def compare(first: Path, second: Path, *, root: Path = audit.ROOT):
    first, second = first.resolve(), second.resolve()
    if first.is_relative_to(second) or second.is_relative_to(first):
        raise audit.Failure("distinct_references_required")
    phone = desktop_icons.PHONE
    if audit.sha((root / phone).read_bytes()) != desktop_icons.ORIGINAL[phone]:
        raise audit.Failure("phone_logo_changed")
    index = SourceIndex()
    count = 0
    for name, path in audit.sources(root):
        if not name.startswith("brand/refs/"):
            index.add(name, path.suffix.lower(), path.read_bytes())
            count += 1
    print(f"NaiWa: {count} files, phone logo SHA-256 verified.")
    for number, folder in enumerate((first, second), 1):
        files = sources = rasters = 0
        for _, path in audit.sources(folder):
            suffix = path.suffix.lower()
            index.check(suffix, path.read_bytes())
            files += 1
            sources += suffix in TEXT
            rasters += suffix in RASTER
        if not sources:
            raise audit.Failure(f"missing_reference_sources_{number}")
        print(f"Reference {number}  files={files}  text={sources}  raster={rasters}")
    print(f"Shared standard HTML metadata in {len(index.headers)} NaiWa files (pinned headers).")
    print("No matching files, raster frames, seven-line blocks or other 96-byte runs.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("codex_prism", type=Path)
    parser.add_argument("obsidian_prism", type=Path)
    args = parser.parse_args()
    try:
        compare(args.codex_prism, args.obsidian_prism)
    except audit.Failure as exc:
        parser.error(str(exc))
    except (OSError, ValueError, Image.DecompressionBombError):
        parser.error("unreadable_audit_input")


if __name__ == "__main__":
    main()
