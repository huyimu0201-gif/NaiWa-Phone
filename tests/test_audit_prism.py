# SPDX-License-Identifier: Apache-2.0
"""Independent controls for the offline two-tree comparison."""

import io

import pytest
from PIL import Image

from tools import audit_prism as prism
from tools import audit_release as audit
from tools import desktop_icons


def test_owner_logo_and_both_reference_trees_are_required(tmp_path, capsys):
    root, first, second = (tmp_path / name for name in ("app", "ref-a", "ref-b"))
    logo = root / desktop_icons.PHONE
    logo.parent.mkdir(parents=True)
    logo.write_bytes((audit.ROOT / desktop_icons.PHONE).read_bytes())
    first.mkdir()
    (first / "source.js").write_bytes(b"const first = 1")
    with pytest.raises(audit.Failure, match="distinct_references_required"):
        prism.compare(first, first, root=root)
    with pytest.raises(audit.Failure, match="missing_reference_sources_2"):
        prism.compare(first, second, root=root)
    second.mkdir()
    (second / "other.mjs").write_bytes(b"const second = 2")
    prism.compare(first, second, root=root)
    out = capsys.readouterr().out
    assert "Reference 2  files=1" in out and str(tmp_path) not in out
    (root / "renamed.ts").write_bytes((second / "other.mjs").read_bytes())
    with pytest.raises(audit.Failure, match="matching_file renamed.ts"):
        prism.compare(first, second, root=root)
    logo.write_bytes(logo.read_bytes() + b"changed")
    with pytest.raises(audit.Failure, match="phone_logo_changed"):
        prism.compare(first, second, root=root)


def test_96_byte_match_at_every_alignment_including_wrapped_source():
    shared = bytes(range(33, 129))
    for shift in range(48):
        index = prism.SourceIndex()
        index.add("local.css", ".css", b"!" * shift + shared + b"}")
        prefix = b"^" * (47 - shift)
        index.check(".js", prefix + shared[:-1])
        with pytest.raises(audit.Failure, match="matching_96_bytes local.css"):
            index.check(".js", prefix + b" \n".join(shared[i : i + 6] for i in range(0, 96, 6)))


def test_seven_lines_survive_comment_insertion():
    lines = [f"frame_number_{i} = render_marker(frame_{i})".encode() for i in range(7)]
    index = prism.SourceIndex()
    index.add("test.ts", ".ts", b"\n".join(lines))
    with pytest.raises(audit.Failure, match="matching_seven_lines"):
        index.check(".mjs", b"\n// another comment\n\t".join(lines))


def test_reencoded_pixels_in_later_animation_frames_are_detected():
    first = Image.new("RGB", (8, 8), "black")
    second = Image.new("RGB", (8, 8), "red")
    png, gif = io.BytesIO(), io.BytesIO()
    second.save(png, "PNG")
    first.save(gif, "GIF", save_all=True, append_images=[second])
    index = prism.SourceIndex()
    index.add("icon.png", ".png", png.getvalue())
    with pytest.raises(audit.Failure, match="matching_pixels icon.png"):
        index.check(".gif", gif.getvalue())


def test_only_pinned_html_metadata_is_reported_separately():
    header = (audit.ROOT / "desktop/index.html").read_bytes().split(b"<title>")[0]
    index = prism.SourceIndex()
    index.add("page.html", ".html", header + b"<title>Example</title>")
    compact = b"".join(header.split())
    index.check(".html", compact)
    assert index.headers == {"page.html"}
    with pytest.raises(audit.Failure, match="matching_96_bytes"):
        index.check(".html", compact + b"<")
    index = prism.SourceIndex()
    index.add("edited.html", ".html", header + b"<meta><title>Example</title>")
    with pytest.raises(audit.Failure, match="matching_96_bytes"):
        index.check(".html", compact)
