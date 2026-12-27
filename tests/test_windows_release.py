# SPDX-License-Identifier: Apache-2.0
"""Offline controls for both the release gates and the packaged Studio lookup."""

import io
import json
import re
import zipfile

import pytest

from naiwa import studio_install
from tools import audit_release as audit
from tools import windows_release as release


def test_packaged_companion_falls_back_only_without_a_local_override(monkeypatch, tmp_path):
    local = tmp_path / "profile"
    local.mkdir()
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setattr(studio_install, "__file__", str(tmp_path / "app/naiwa/studio_install.py"))
    monkeypatch.setattr(studio_install.sys, "executable", str(tmp_path / "runtime/python.exe"))
    assert studio_install._package_path() == tmp_path / "app" / release.APK
    override = local / release.APK
    override.write_bytes(b"invalid")
    assert studio_install._package_path() == override
    with pytest.raises(studio_install.Fault, match="companion_apk_invalid"):
        studio_install._signed_apk()


def test_bad_download_is_never_cached_and_corrupt_cache_is_not_refetched(monkeypatch, tmp_path):
    monkeypatch.setattr(release, "CACHE", tmp_path)
    spec = json.loads((audit.ROOT / release.LOCK).read_bytes())["scrcpy"]
    assert spec["sha256"] == audit.SCRCPY_52
    path = tmp_path / spec["filename"]
    response = io.BytesIO(b"other")
    response.geturl = lambda: spec["url"]
    monkeypatch.setattr(release.urllib.request, "urlopen", lambda *a, **kw: response)
    with pytest.raises(ValueError, match="upstream_digest"):
        release.upstream(spec, True)
    assert not path.exists()
    path.write_bytes(bytes(spec["bytes"]))
    with pytest.raises(ValueError, match="cache_digest"):
        release.upstream(spec, True)


def test_package_is_deterministic_and_rejects_windows_aliases():
    items = {"usb/adb.exe": b"b", "app/run.py": b"a"}
    blob = release.zip_bytes(items)
    assert blob == release.zip_bytes(dict(reversed(items.items())))
    assert audit.members(blob) == items
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        assert all(i.date_time == (2024, 1, 1, 0, 0, 0) for i in archive.infolist())
    for bad in ("../x", "/x", "x:y", "x\\y", "x//y", "usb/NUL.txt", "x.", "USB/ADB.EXE"):
        with pytest.raises(ValueError):
            release.zip_bytes({**items, bad: b"x"})
    assert release.checksums(items) != release.checksums({**items, "app/run.py": b"mutated"})


def test_lock_checks_cover_the_licenses_and_ci_hashes():
    files = {
        name: (audit.ROOT / name).read_bytes()
        for name in {
            *audit.DESKTOP_DATA,
            *release.LEGAL,
            "pyproject.toml",
            "desktop/src-tauri/Cargo.toml",
        }
    }
    assert len(release.check_lock(files)) == 17
    for name in (release.LOCK, "tools/ci-requirements.txt", "tools/desktop_licenses.json"):
        with pytest.raises(ValueError):
            release.check_lock({**files, name: files[name] + b" "})
    for name in ("NOTICE", "THIRD-PARTY-NOTICES.md"):
        with pytest.raises(ValueError, match="missing_windows"):
            release.check_lock({**files, name: files[name].replace(b"AdbWinApi.dll", b"")})


def test_native_string_boundaries_still_reject_contact_info():
    audit.check_native_privacy(b"icons/128x128@2x.png" + b"icons/icon.png", ())
    audit.check_native_privacy(b"runtime_unavailable" + b"@window.dispatchEvent(", ())
    contact = "release" + "@" + "example.invalid"
    for encoding in ("utf-8", "utf-16le"):
        with pytest.raises(audit.Failure, match="email"):
            audit.check_native_privacy(contact.encode(encoding), ())
    assert "email" in audit.leaks(contact.encode())
    assert "release_secret" in audit.leaks(b"NAIWA_APK_PASSWORD=" + b"'synthetic-example'")
    for name in ("dump.pdb", "log.txt", "signing.p12", "temp.pyc", "test.keystore"):
        with pytest.raises(audit.Failure):
            audit.check_source(name, b"")


def test_android_scope_catches_new_tools_and_desktop_claims():
    skill = "skills/naiwa-phone/SKILL.md"
    names = ("naiwa/contract.py", skill, "naiwa/data/SKILL.md")
    files = {k: (audit.ROOT / k).read_bytes() for k in names}
    audit.check_android_contract(files)
    files[names[0]] = files[names[0]].replace(b"phone_see", b"phone_other")
    with pytest.raises(audit.Failure, match="android_tool_catalog"):
        audit.check_android_contract(files)
    for bad in (
        "import pyauto" + "gui",
        "Send" + "Input()",
        "Control the " + "Windows desktop",
        "可以操控" + "电脑桌面",
        "Agent can automate " + "your PC",
    ):
        with pytest.raises(audit.Failure, match="pc_"):
            audit.android_scope(skill, bad.encode())
    audit.android_scope(skill, b"No Windows desktop control.")


def test_bilingual_links_and_examples():
    readmes = [(audit.ROOT / n).read_text("utf8") for n in ("README.md", "README_CN.md")]
    assert "README_CN.md" in readmes[0] and "README.md" in readmes[1]
    examples = [re.findall(r"```(.*?)```", body, re.S) for body in readmes]
    assert len(examples[0]) >= 7 and examples[0] == examples[1]
    for body in readmes:
        for url in re.findall(r'\]\(([^)]+)\)|src="([^"]+)"', body):
            link = url[0] or url[1]
            if not link.startswith(("https://", "http://", "#")):
                target = (audit.ROOT / link.partition("#")[0]).resolve()
                assert target.is_relative_to(audit.ROOT) and target.is_file()
        for name in (release.PORTABLE, release.SETUP, release.APK, release.SUMS, "F8"):
            assert name in body
