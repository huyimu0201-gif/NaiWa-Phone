# SPDX-License-Identifier: Apache-2.0
"""Build the portable tree from approved inputs. The same recipe audits both archives offline."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

if __package__:
    from . import desktop_notices
else:
    import desktop_notices

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "dist/phase3c"
CACHE = WORK / "cache"
RELEASE = WORK / "release"
VERSION = "0.5.0"
LOCK = "tools/windows_runtime.json"
REVIEWED = "72f24f61af8a014827da5773caeb8adb28188d80db060b9646a3a68c4f5cfd91"
HOST = "naiwa-phone-desktop.exe"
PORTABLE = f"NaiWa-Phone-{VERSION}-windows-x64.zip"
SETUP = f"NaiWa-Phone-{VERSION}-setup.exe"
SUMS = "SHA256SUMS.txt"
COMPANION_VERSION = "0.5.0"
APK = f"NaiWa-Companion-{COMPANION_VERSION}.apk"
CERT = f"NaiWa-Companion-{COMPANION_VERSION}.signer-sha256.txt"
LEGAL = ("LICENSE", "NOTICE", "THIRD-PARTY-NOTICES.md")
TARGET = ROOT / "desktop/src-tauri/target/release"
ALLOWED = {
    "MIT",
    "MIT-CMU",
    "MIT-0",
    "BSD-3-Clause",
    "PSF-2.0",
    "Apache-2.0",
    "Apache-2.0 AND MIT",
    "Apache-2.0 OR BSD-3-Clause",
}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def plain(path: Path) -> bool:
    info = path.lstat()
    return bool(
        stat.S_ISREG(info.st_mode)
        and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def check_lock(files: dict[str, bytes]) -> dict:
    """No network or build output required. A lock edit requires a fresh license review."""
    raw = files.get(LOCK, b"").replace(b"\r\n", b"\n")
    if sha(raw) != REVIEWED:
        raise ValueError("unreviewed_windows_runtime")
    lock = json.loads(raw)
    requirements = files["tools/ci-requirements.txt"].replace(b"\r\n", b"\n")
    if sha(requirements) != "fbdbd66ff61c33e348c0573077ad84bbf1f7557f273b143739a9ade8819eb7e6":
        raise ValueError("unreviewed_ci_dependencies")
    project = tomllib.loads(files["pyproject.toml"].decode())["project"]
    versions = {project["version"], json.loads(files["desktop/package.json"])["version"]}
    if versions != {VERSION}:
        raise ValueError("windows_version_mismatch")
    declarations = project["dependencies"] + project["optional-dependencies"]["companion"]
    if {re.split(r"[<>= ]", d)[0].lower() for d in declarations} != {
        "aiohttp",
        "pillow",
        "tomlkit",
        "cryptography",
    }:
        raise ValueError("unreviewed_python_runtime")
    notice = files["THIRD-PARTY-NOTICES.md"].decode()
    for name, dep in lock.items():
        if dep["license"] not in ALLOWED or (
            f"| {name} | {dep['version']} | {dep['license']} |" not in notice
        ):
            raise ValueError("missing_windows_license " + name)
    for label in (
        HOST,
        SETUP,
        "WebView2Loader.dll",
        "desktop_licenses.json",
        "windows_runtime.json",
        "AdbWinApi.dll",
        "AdbWinUsbApi.dll",
    ):
        if label not in notice or label.encode() not in files["NOTICE"]:
            raise ValueError("missing_windows_notice " + label)
    desktop_notices.check_lock(files)
    return lock


def upstream(spec: dict, fetch: bool) -> bytes:
    path = CACHE / spec["filename"]
    if fetch and not os.path.lexists(path):
        with urllib.request.urlopen(spec["url"], timeout=90) as response:
            if not response.geturl().startswith("https://"):
                raise ValueError("insecure_upstream")
            data = response.read(spec["bytes"] + 1)
        if len(data) != spec["bytes"] or sha(data) != spec["sha256"]:
            raise ValueError("upstream_digest " + path.name)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:
            handle.write(data)
    if not path.exists() or not plain(path) or path.stat().st_size != spec["bytes"]:
        raise ValueError("missing_or_invalid_cache " + path.name)
    data = path.read_bytes()
    if sha(data) != spec["sha256"]:
        raise ValueError("cache_digest " + path.name)
    return data


def safe_member(name: str) -> bool:
    path = PurePosixPath(name)
    return bool(
        path.parts
        and path.as_posix() == name
        and not path.is_absolute()
        and ".." not in path.parts
        and not re.search(r'[\\:\x00-\x1f*?"<>|]', name)
        and all(
            not p.endswith((" ", "."))
            and not re.fullmatch(
                r"(?i)con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[0-9¹²³]",
                p.partition(".")[0].rstrip(),
            )
            for p in path.parts
        )
    )


def runtime(lock: dict) -> dict[str, bytes]:
    """Select only approved files from digest-pinned archives. Never execute a wheel or pip."""
    output = {}
    seen = set()

    def put(name, content):
        if not safe_member(name) or name.casefold() in seen:
            raise ValueError("invalid_or_duplicate_runtime_file")
        seen.add(name.casefold())
        output[name] = content

    for key, spec in lock.items():
        raw = upstream(spec, False)
        if key == "scrcpy":
            put("usb/scrcpy-server-v5.2", raw)
            continue
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if key == "adb":
                for name, digest in spec["files"].items():
                    data = z.read("platform-tools/" + name)
                    if sha(data) != digest:
                        raise ValueError("adb_member_digest")
                    put("usb/" + name, data)
                # Other SDK utilities have different terms. Select the actual /bin/adb notice.
                parts = z.read("platform-tools/NOTICE.txt").split(
                    b"=" * 60 + b"\nNotices for file(s):\n"
                )
                [notice] = [part for part in parts if part.startswith(b"/bin/adb\n")]
                if b"Apache License" not in notice or b"Android Open Source Project" not in notice:
                    raise ValueError("missing_adb_attribution")
                put("usb/NOTICE.txt", notice)
                continue
            licensed = False
            for item in z.infolist():
                name = item.filename
                if item.is_dir():
                    continue
                if key != "cpython":
                    if ".dist-info/" in name:
                        if "/licenses/" not in name and not name.endswith(("/METADATA", "/WHEEL")):
                            continue
                    elif not name.endswith((".py", ".pyd", ".cfg")):
                        continue
                if stat.S_ISLNK(item.external_attr >> 16) or name.endswith((".pdb", ".key")):
                    raise ValueError("unexpected_upstream_file")
                licensed |= "license" in name.lower()
                put("runtime/" + name, z.read(item))
            if not licensed:
                raise ValueError("missing_upstream_license " + key)
    return output


def zip_bytes(files: dict[str, bytes]) -> bytes:
    """Fixed ordering, metadata, case uniqueness and compression independent of source mtimes."""
    if len({n.casefold() for n in files}) != len(files):
        raise ValueError("case_collision")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name in sorted(files):
            if not safe_member(name):
                raise ValueError("invalid_archive_member")
            item = zipfile.ZipInfo(name, date_time=(2024, 1, 1, 0, 0, 0))
            item.create_system = 3
            item.external_attr = (stat.S_IFREG | 0o644) << 16
            z.writestr(item, files[name], compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    return buf.getvalue()


def signed(folder: Path, apksig: Path | None = None) -> dict[str, bytes]:
    if not any(os.path.lexists(folder / name) for name in (APK, CERT)):
        return {}
    if not all((folder / n).exists() and plain(folder / n) for n in (APK, CERT)):
        raise ValueError("incomplete_companion_release")
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from companion.release_sign import verify_release

    verify_release(folder, apksig)
    return {n: (folder / n).read_bytes() for n in (APK, CERT)}


def payload(files, external, notices, companion):
    target = desktop_notices.verify(notices)
    tree = dict(external)
    tree.update({name: files[name] for name in LEGAL})
    tree["licenses/DESKTOP.txt"] = notices
    tree["licenses/windows_runtime.json"] = files[LOCK]
    tree["licenses/desktop_licenses.json"] = files[desktop_notices.INVENTORY]
    tree.update(
        {
            "app/" + name: data
            for name, data in files.items()
            if name.startswith("naiwa/") or name in {"run.py", "pyproject.toml"}
        }
    )
    tree.update({"app/" + name: body for name, body in companion.items()})
    tree[HOST] = (TARGET / HOST).read_bytes()
    if target == desktop_notices.GNU:
        dll = "WebView2Loader.dll"
        loader = (TARGET / dll).read_bytes()
        if sha(loader) != json.loads(files[desktop_notices.INVENTORY])["loader"][target]["sha256"]:
            raise ValueError("webview_loader_digest")
        tree[dll] = loader
    manifest = "".join(f"{sha(data)}  {n}\n" for n, data in sorted(tree.items()))
    tree["CONTENTS.sha256"] = manifest.encode()
    return tree


def installer(archive: Path, dest: Path):
    subprocess.run(
        [
            "pwsh.exe",
            "-NoProfile",
            "-NonInteractive",
            "-File",
            ROOT / "tools/build_setup.ps1",
            "-Archive",
            archive.resolve(),
            "-Output",
            dest.resolve(),
        ],
        cwd=ROOT,
        check=True,
        timeout=180,
        env={k: v for k, v in os.environ.items() if not k.upper().startswith("NAIWA_")},
    )


def checksums(files: dict[str, bytes]) -> bytes:
    return "".join(f"{sha(data)}  {name}\n" for name, data in sorted(files.items())).encode()


def audit_packages(folder, files, ids, audit, apksig=None):
    """Compare every byte, including ZIP comments, the installer stub and the nested payload."""
    lock = check_lock(files)
    companion = signed(folder, apksig)
    expected = {PORTABLE, SETUP, SUMS, *companion}
    if {p.name for p in folder.iterdir()} != expected or not all(
        plain(p) for p in folder.iterdir()
    ):
        raise ValueError("release_file_set")
    outputs = {n: (folder / n).read_bytes() for n in expected if n != SUMS}
    if (folder / SUMS).read_bytes() != checksums(outputs):
        raise ValueError("release_checksums")
    for data in companion.values():
        if audit.leaks(data, ids) or audit.leaks(data.replace(b"\0", b""), ids):
            raise ValueError("companion_privacy")
    with zipfile.ZipFile(io.BytesIO(outputs[PORTABLE])) as z:
        if z.getinfo("licenses/DESKTOP.txt").file_size > 1 << 20:
            raise ValueError("oversized_desktop_notice")
        notices = z.read("licenses/DESKTOP.txt")
    audit.check_host(TARGET / HOST, files, ids)
    external = runtime(lock)
    tree = payload(files, external, notices, companion)
    if zip_bytes(tree) != outputs[PORTABLE]:
        raise ValueError("noncanonical_or_modified_portable")
    if not outputs[SETUP].endswith(outputs[PORTABLE]):
        raise ValueError("installer_payload")
    stub = outputs[SETUP][: -len(outputs[PORTABLE])]
    audit.check_native_privacy(stub, ids)
    with tempfile.TemporaryDirectory(dir=WORK) as temp:
        copy = Path(temp) / SETUP
        installer(folder / PORTABLE, copy)
        if copy.read_bytes() != outputs[SETUP]:
            raise ValueError("installer_rebuild_mismatch")
    print(
        f"Windows: {len(tree)} exact files, {len(external)} pinned upstream members, "
        f"{len(lock)} checked downloads. Installer rebuilt identically."
    )
    print(
        "Privacy boundary: upstream author credits and build paths retained only in "
        "hash-verified upstream files. No local replacements permitted."
    )
    print(f"Release: {len(outputs)} checksums OK, signed Companion: {bool(companion)}.")


def main():
    import audit_release as audit

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=RELEASE)
    parser.add_argument("--fetch", action="store_true", help="Fetch only missing pinned inputs")
    parser.add_argument("--apksig", type=Path)
    args = parser.parse_args()
    files, ids = audit.checked_publication(audit.local_identifiers(None))
    lock = check_lock(files)
    if args.fetch:
        for spec in lock.values():
            upstream(spec, True)
    audit.browser_bundle(files, ids)
    audit.check_host(TARGET / HOST, files, ids)
    folder = args.output_dir.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    companion = signed(folder, args.apksig)
    if {p.name for p in folder.iterdir()} != companion.keys():
        raise ValueError("use_fresh_output_directory")
    tree = payload(files, runtime(lock), desktop_notices.render(), companion)
    WORK.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=WORK) as temp:
        archive = Path(temp) / PORTABLE
        setup = Path(temp) / SETUP
        archive.write_bytes(zip_bytes(tree))
        installer(archive, setup)
        output = {PORTABLE: archive.read_bytes(), SETUP: setup.read_bytes()}
        if not output[SETUP].endswith(output[PORTABLE]):
            raise ValueError("installer_payload")
        output[SUMS] = checksums(output | companion)
        for name, data in output.items():
            with (folder / name).open("xb") as f:
                f.write(data)
            if (folder / name).read_bytes() != data:
                raise ValueError("write_mismatch")
            print(f"{name}  {len(data)} bytes  {sha(data)}")


if __name__ == "__main__":
    main()
