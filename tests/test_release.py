# SPDX-License-Identifier: Apache-2.0
"""Negative controls for the local release scan. All patterns here are synthetic."""

import hashlib
import io
import re
import zipfile
from pathlib import Path

import pytest

from tools.audit_release import (
    CODE_TAG,
    Failure,
    check_source,
    check_usb_server,
    compare_blocks,
    leaks,
    members,
)

ROOT = Path(__file__).resolve().parents[1]


def test_external_server_is_verified_as_data_only(tmp_path):
    files = {name: (ROOT / name).read_bytes() for name in ("naiwa/engine/adb.py", "NOTICE")}
    check_usb_server(files)
    with pytest.raises(Failure, match="usb_server_pin_or_notice"):
        check_usb_server({**files, "NOTICE": b""})
    with pytest.raises(Failure, match="usb_server_pin_or_notice"):
        check_usb_server({**files, "naiwa/engine/adb.py": b""})
    path = tmp_path / "scrcpy-server-v5.2"
    with pytest.raises(Failure, match="usb_server_invalid"):
        check_usb_server(files, path)
    path.write_bytes(b"unverified")
    with pytest.raises(Failure, match="usb_server_digest"):
        check_usb_server(files, path)
    assert path.read_bytes() == b"unverified"


def test_dual_track_preflight_is_file_only_and_propagates_missing_requirements(
    tmp_path, monkeypatch
):
    import socket
    import ssl
    import subprocess

    from tools import audit_release as audit
    from tools.desktop_preflight import inspect_setup

    def forbidden(*args, **kwargs):
        pytest.fail("preflight must not start a tool or open a connection")

    adb = tmp_path / "adb.exe"
    server = tmp_path / "scrcpy-server"
    server.write_bytes(b"fixture only")
    for item in ("NOTICE", "naiwa/engine/adb.py", audit.HELPER, audit.APK):
        file = tmp_path / item
        file.parent.mkdir(parents=True, exist_ok=True)
        if item == "naiwa/engine/adb.py":
            file.write_text(
                f'SERVER_SHA256 = "{audit.sha(server.read_bytes())}"\n', encoding="utf8"
            )
        elif item == "NOTICE":
            file.write_bytes(b"scrcpy server v5.2, Apache-2.0")
        else:
            file.write_bytes(item.encode())
            monkeypatch.setitem(audit.DIGESTS, item, audit.sha(file.read_bytes()))
    monkeypatch.setattr(audit, "SCRCPY_52", audit.sha(server.read_bytes()))
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(ssl, "HAS_TLSv1_3", True)
    with pytest.raises(Failure, match="adb_executable_missing"):
        inspect_setup(audit, adb, server, root=tmp_path)
    adb.write_bytes(b"sentinel")
    assert inspect_setup(audit, adb, server, root=tmp_path)
    monkeypatch.setattr(ssl, "HAS_TLSv1_3", False)
    with pytest.raises(Failure, match="tls13_required"):
        inspect_setup(audit, adb, server, root=tmp_path)
    for name, code in ((audit.APK, "companion_digest"), (audit.HELPER, "helper_digest")):
        (tmp_path / name).write_bytes(b"changed")
        with pytest.raises(Failure, match=code):
            inspect_setup(audit, adb, server, root=tmp_path)
    assert adb.read_bytes() == b"sentinel"


def test_private_reference_set_cannot_silently_join_a_release(monkeypatch):
    from PIL import Image

    from tools import audit_release as audit

    buf = io.BytesIO()
    with Image.new("RGB", (32, 32)) as image:
        image.save(buf, "JPEG")
    data = buf.getvalue()
    name = "brand/refs/source.jpg"
    files = {name: data, ".gitignore": b"/brand/refs/\n", "other.md": b"unrelated"}
    with pytest.raises(Failure, match="unreviewed_file_type"):
        check_source(name, data)
    with pytest.raises(Failure, match="unknown_private_artwork"):
        audit.separate_private_refs(dict(files))
    monkeypatch.setattr(audit, "PRIVATE_REFS", audit.sha(hashlib.sha256(data).digest()))
    for edited in ({".gitignore": b""}, {name: data + b"more"}, {"brand/refs/x": data}):
        with pytest.raises(Failure, match="unknown_private_artwork"):
            audit.separate_private_refs({**files, **edited})
    with pytest.raises(Failure, match="private_artwork_metadata"):
        audit.separate_private_refs(dict(files), (b"source.jpg",))
    markers = audit.separate_private_refs(files)
    assert set(files) == {"other.md", ".gitignore"}
    assert leaks(data, markers) == leaks(name.encode(), markers) == {"local_identifier"}


@pytest.mark.parametrize(
    ("material", "risk"),
    [
        (b"Z" + b":\\" + "资料".encode() + b"\\file.txt", "host_path"),
        (b"q" + b":/staff/test.py", "host_path"),
        (b"z" + b":\\\\users\\\\guest\\\\file", "host_path"),
        (b"/home" + b"/tester/file", "host_path"),
        (b"-----" + b"BEGIN " + b"ENCRYPTED PRIVATE " + b"KEY-----", "private_material"),
        (b"sk-" + b"F" * 36, "service_key"),
        (b"Bearer " + b"q" * 40, "credential_literal"),
        (b"ro.serialno=" + b"FF" * 5 + b"55" * 4, "device_serial"),
        (b"adb -s " + b"GIBBERISH" + b"555", "device_serial"),
        (b"pair" + b".txt", "private_base"),
        (b"12" + b"24/" + b"27" + b"76", "device_geometry"),
        (b"com.tencent" + b".mm", "mobile_app_override"),
    ],
)
def test_audit_recognizes_synthetic_private_artifacts(material, risk):
    assert risk in leaks(material)


def test_audit_probes_never_echo_the_match():
    sensitive = b"synthetic marker"
    with pytest.raises(Failure, match="local_identifier") as error:
        check_source("case.md", sensitive, (sensitive,))
    assert sensitive.decode() not in str(error.value)
    assert not leaks(rb"\d\d:\d\d:\d\d")
    assert not leaks(b"https://example.invalid/")
    with pytest.raises(Failure, match="missing_spdx"):
        check_source("unlicensed.py", b"pass")
    with pytest.raises(Failure, match="unexpected_license"):
        check_source("unlicensed.py", b"# " + CODE_TAG + b"\n# A" + b"GP" + b"L-3.0")
    with pytest.raises(Failure, match="unreviewed_file_type"):
        check_source("credentials.pem", b"")


def test_reference_comparison_ignores_spacing_and_comments():
    lines = [f"a_value{i} = function_name(argument{i}, parameter{i})".encode() for i in range(12)]
    blocks = set(compare_blocks(b"\n".join(lines)))
    copy = b"\n  // irrelevant\n\t".join(s.replace(b" ", b"") for s in lines)
    assert len(blocks) == 6 and blocks == set(compare_blocks(copy))


def test_lab_credits_bind_the_reviewed_notice_not_just_a_repository_name(tmp_path, monkeypatch):
    from tools import audit_release

    notice = tmp_path / "ui" / "LICENSE"
    notice.parent.mkdir()
    identity = b"illustrative notice\n"
    monkeypatch.setattr(audit_release, "UI_NOTICES", {"ui/LICENSE": audit_release.sha(identity)})
    with pytest.raises(Failure, match="unreviewed_ui_license"):
        audit_release.design_references(tmp_path)
    notice.write_bytes(identity.replace(b"\n", b"\r\n"))
    assert audit_release.design_references(tmp_path) == [notice.parent]
    notice.write_bytes(identity + b"additional restriction")
    with pytest.raises(Failure, match="unreviewed_ui_license"):
        audit_release.design_references(tmp_path)


def test_unexpected_archive_members_are_rejected():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as out:
        out.writestr("../file", b"placeholder")
    with pytest.raises(Failure, match="unexpected_archive"):
        members(stream.getvalue())


def test_public_docs_match_contract_and_have_valid_local_links():
    from naiwa.contract import CATALOG
    from naiwa.video import VIDEO_HEADER

    architecture = (ROOT / "docs/ARCHITECTURE.md").read_text(encoding="utf8")
    assert all(name in architecture for name in CATALOG)
    assert VIDEO_HEADER.format in architecture and VIDEO_HEADER.size == 32
    for file in [ROOT / "README.md", *(ROOT / "docs").glob("*.md")]:
        for url in re.findall(r"\]\(([^)]+)\)", file.read_text(encoding="utf8")):
            if not url.startswith(("http://", "https://", "#")):
                path = (file.parent / url.split("#")[0]).resolve()
                assert path.is_relative_to(ROOT) and path.is_file(), (file.name, url)
