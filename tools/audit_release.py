# SPDX-License-Identifier: Apache-2.0
"""Offline packaging hygiene and optional source comparison. Never echo matched values."""

from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import tomllib
import zipfile
from collections import deque
from pathlib import Path, PurePosixPath

if __package__:
    from . import desktop_icons, windows_release
else:
    import desktop_icons
    import windows_release

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED = {".git", ".pytest_cache", ".ruff_cache", "__pycache__", "dist"}
SOURCE = {".py", ".java", ".mjs", ".xml", ".ps1", ".rs", ".ts", ".tsx", ".css", ".cs"}
WORKFLOWS = {".github/workflows/ci.yml", ".github/workflows/release.yml"}
# Generated caches are not source inputs. In particular, still scan companion/build.
GENERATED = {"desktop/node_modules", "desktop/src-tauri/target", "desktop/src-tauri/gen/schemas"}
DESKTOP_DATA = {
    "tools/ci-requirements.txt",
    "tools/windows_runtime.json",
    "tools/desktop_licenses.json",
    "desktop/package.json",
    "desktop/package-lock.json",
    "desktop/tsconfig.json",
    "desktop/src-tauri/tauri.conf.json",
    "desktop/src-tauri/Cargo.lock",
}
DRAGON_PEARL = "desktop/pets/dragon-pearl.svg"
DESKTOP_TAGGED = {"desktop/index.html", "desktop/src-tauri/Cargo.toml", DRAGON_PEARL} | WORKFLOWS
SHOTS = "docs/screenshots/phase2/"
MANIFEST = SHOTS + "SHA256SUMS.sha256"
SHOTS25 = "docs/screenshots/phase25/"
MANIFEST25 = SHOTS25 + "SHA256SUMS.sha256"
SHOTS3B = "docs/screenshots/phase3b/"
MANIFEST3B = SHOTS3B + "SHA256SUMS.sha256"
REPLAY = SHOTS25 + "30-replay.gif"
COMPARE = SOURCE | {
    ".kt",
    ".kts",
    ".js",
    ".jsx",
    ".tsx",
    ".ts",
    ".cs",
    ".go",
    ".rs",
    ".cpp",
    ".hpp",
    ".h",
    ".c",
    ".cc",
    ".vue",
    ".cjs",
    ".pyi",
}
REQUIRED = (
    DESKTOP_DATA
    | DESKTOP_TAGGED
    | set(desktop_icons.LAYERS)
    | {
        MANIFEST,
        MANIFEST25,
        MANIFEST3B,
        "docs/PHASE3B_GALLERY.html",
        REPLAY,
        SHOTS25 + "14-idle.png",
        SHOTS25 + "22-dock-3x.png",
        SHOTS25 + "24-denied.png",
        SHOTS25 + "27-native-compact.png",
        SHOTS25 + "29-stale-review.png",
        SHOTS25 + "31-native-main.png",
        SHOTS25 + "32-native-calculator.png",
        SHOTS25 + "33-native-studio.png",
        "desktop/src/api.ts",
        "desktop/src/video.ts",
        "desktop/src/main.tsx",
        "desktop/src-tauri/src/commands.rs",
        "desktop/src-tauri/src/daemon.rs",
        "desktop/launch.ps1",
        "desktop/build.mjs",
        "naiwa/studio.py",
        "naiwa/video.py",
        "LICENSE",
        "NOTICE",
        "THIRD-PARTY-NOTICES.md",
        "skills/naiwa-phone/SKILL.md",
        "naiwa/data/SKILL.md",
        "pyproject.toml",
        "README.md",
        "README_CN.md",
        ".gitattributes",
        "docs/RELEASE.md",
        "tools/setup.cs",
        "tools/build_setup.ps1",
        "tools/build_windows.py",
        "tools/windows_release.py",
        "tools/desktop_notices.py",
        "tools/smoke_windows.py",
        "tools/release_media.mjs",
        "companion/release_sign.py",
        "companion/sign.py",
        "companion/checks/CheckRelease.java",
        "companion/build/NaiWa-Companion-unsigned.apk",
        "docs/UPSTREAM_SYNTHESIS.md",
        "docs/ARCHITECTURE.md",
    }
)
ART = "brand/naiwa-turnaround.jpg"
# These local input images are private, never part of the artwork to ship.
# Pin the set without publishing filenames or individual fingerprints.
PRIVATE_REFS = "9585daaad54a3aefbb7f8c3289fc8db434e7597dc464f9e9355ef2605a1b5ed9"
APK = "companion/build/NaiWa-Companion-unsigned.apk"
HELPER = "naiwa/data/naiwa-access.jar"
# Preserve provenance on the generated masters. Only the four small rasters ship.
PET_DIGESTS = {
    "brand/pets/cat.png": "e597bbdcc91cedc7dfa8137bef23a6989db35a90818f8ee45902b99b058dadd7",
    "brand/pets/clawd.png": "90ce5bcdb18198990774603ac880ee307b22eabade2ec020659450e01d300672",
    "brand/pets/dragon.png": "4ce62924be94794fee4eaa3f01aaf15f889faeaead81728eb2bcfeabb52e4860",
    "brand/pets/whale.png": "9b738f47c57a87722666aecb5918d0abe1eb6886c0133850dd8884a15af402c2",
    "desktop/pets/cat.png": "84ef194d5c0819ee828cf50619e7293ac5d572f8687de900c607584e3e81c79b",
    "desktop/pets/clawd.png": "97326ebcf2f68f2f120c9cec354d5578ed3d2f609a6ac4a1076dce40a9eb08ee",
    "desktop/pets/dragon.png": "dc089c111a169f049b011a46d16427bec5151f3a806716411abed1c96436e687",
    "desktop/pets/whale.png": "1c9d1b3ca7324d4e2e75224e8079244c8930fb96c91df7e79342873c942d9c68",
}
SCENES = {
    "desktop/scenes/guide-mirror.webp": "b4d31ac93dc378f7f8b642801a520f84279d75525225554a2c5a87c9bb1e5f9e",
    "desktop/scenes/guide-local.webp": "796a19d0a0691ca8484321174c419314850be429e7465bc093e841431e065448",
    "desktop/scenes/guide-cloud.webp": "d36913b1f8bfa78b8d75ab30423badd67c7ef32d59f73bfbca17067290422b30",
    "desktop/scenes/guide-dev.webp": "c78721c94af6151b7e9e63fe8f100555adea2d6a64bfa4f2310693740704f1c2",
    "desktop/scenes/guide-welcome.webp": "9a6b68401bf6b4d6fcc3d81e087da92ec0503922fa84ed130ed6c31723ee59b4",
    "desktop/scenes/studio.webp": "86bd26da89f1f9e81cbb5107e295ce713ca0aa7ed94cea8cb5b77dbb1c50ee65",
    "desktop/scenes/stage-aurora-dark.webp": "e0dc4bc6f68ed3a48219b3876ae77ad3dcf68170368260e2027da6dc3aa094c5",
    "desktop/scenes/stage-aurora-light.webp": "e006bf4fae638bad408e4db704900b504c00d8d822ed31cd1231f262b62ffcaf",
    "desktop/scenes/naiwa-hero-idle.webp": "fbe406eca3502e579c801a3f75726adb614952bfd7d0fb706d1a3f7d27fe8a96",
    "desktop/scenes/naiwa-badge.webp": "d139879be4012be6d92b068ca14114c534cd9be4feb54565bbde6cfbb5ae90d0",
    "desktop/scenes/pet-codex.webp": "da322544e238c2605be1759a265c80d1c07f4aea551d96199eae86c7e3f9e60f",
    "desktop/scenes/pet-claude.webp": "6d22874357363fdf1324198432ed3a6697443ef8bd366e06f46e4a48824ba04f",
    "desktop/scenes/pet-dsh.webp": "87c8009c6026672f84d19f0e1d24d3e116a8dfc0ddf7a76a5ce4be02f5045666",
    "desktop/scenes/pet-agy.webp": "7d7711cf179ee4d277764ae0a464bd5db94a6d7d1b171f717abcd4d41f6994cf",
    "desktop/scenes/pet-gemini.webp": "4bc80a52939acb62a2bcc79b6e526713ef3156fa4cab7f0dcf77aa7d44fabe69",
    "desktop/scenes/pet-agent.webp": "36938d3748c6d79b0dcfdc910f347ac90ee6db9175c7732ab2543cf260737fa2",
}
# The index may still hold the last reviewed assets during a refresh.
# The publication tree must match the current pins below.
PREVIOUS_REVIEWED = {
    HELPER: "05b76b32e6f13b322a2544378e3d8528592358f2144c0389921efcfed1692678",
    APK: "761fefa33d4a8ebefabf4d5008e7cd8f9570d71b61145b68dd350681dc4fba9a",
    "docs/media/hero.png": "c9e50ebdbe8e85814be97684b379afe77ea05037995111d715752ba8ba162ffc",
    "docs/media/mirroring.gif": "1825f05af1ee40bd91bd8f07b81cf4c07b0cd5f11240bcf686e2d358ac4313d6",
    "docs/media/handoff.gif": "032af8ecb5e875e6e4de4848f540fb0f66ba152874b97f9f448b12b03b5b4fea",
}
# Reviewed source-built artifacts and the owner-provided reference image.
DIGESTS = {
    "docs/media/hero.png": "9537e2f4c37865593b86a93907ad373468bf0c36a1f842751aae4716b4e8a80d",
    "docs/media/mirroring.gif": "e189cc85952facb92d22395990db219175414115a85c8d6b520db06ccc1af5ef",
    "docs/media/handoff.gif": "a8e831f35988dd7a94c8d0fff442cc9dd2c6959765684224566cfba0b0b99711",
    **SCENES,
    "companion/res/drawable-nodpi/naiwa_badge.webp": SCENES["desktop/scenes/naiwa-badge.webp"],
    **PET_DIGESTS,
    DRAGON_PEARL: "296dbe18efc6bc38ddf927c12cdd26936d8db18305665cff04313c4e6dc77b71",
    **desktop_icons.ORIGINAL,
    "LICENSE": "1eb85fc97224598dad1852b5d6483bbcf0aa8608790dcc657a5a2a761ae9c8c6",
    ART: "8fd27dee30f846795cb106d807aaf25eb220414daf0ac3df26293f6f9df6dbf9",
    HELPER: "f88bf648ec97adcd2188efaccfd0a49e8b482ca28dbcc6777e0dae9c276105ab",
    APK: "455900147cf38827d403ac93e13633a328deaf515f7d7554c5e1286043fe7a6b",
    "naiwa/data/studio-0.h264": "452588f25ce2cc18d7bca38f42b58b28abce06fcb32182b9e26f54274bb13d93",
    "naiwa/data/studio-0.h265": "95256c4b02616716f881b48c5fe7b952aa596950f2c76e9d0448ec3f0360862a",
    "naiwa/data/studio-1.h264": "000276fd97f05fa04f1329801c73537a6b7baea8e24a366e067f7c892754657d",
    "naiwa/data/studio-1.h265": "5769730e6de9086d0d483a0ab8efedb6c3735995c53aef946be43038dbf52423",
    "naiwa/data/studio-2.h264": "7c7a35860e8af3d289b0dcda57f8c9abbc4f7ae0635759cb22cf57740c7c0b1d",
    "naiwa/data/studio-2.h265": "af8fe62e9cb9de76b1440a74e087ae4ce66f2c200fda3697aef241c2eb3d2be0",
    "naiwa/data/studio-3.h264": "5562fd8d000bcf7b08f0b8ca9555b945ec4c0fecd3ceb9b7a9d7c7270d11aa92",
    "naiwa/data/studio-3.h265": "d6b2f5770eeb5b575def6ca306f159633b5f46d59de46df22db174cfb4b34eb8",
    "naiwa/data/studio-4.h264": "8365431d75d2dd026e2e3d672cd68d2aa6b4e0de01781acde3ac1dd405ee9750",
    "naiwa/data/studio-4.h265": "dfdeaf4e65e872d94a776f143b46e7834ef22364cffc5a1ff68f357083b024b6",
    "naiwa/data/detail-0.h264": "907cf7ee61c6a66ea46078a9aec5d6a277c002ec8fec60d8fb6f95e2c95be1bd",
    "naiwa/data/detail-0.h265": "cf86866996290b7e3797496ad1f77501e98df11c90c71b7703ffbcdd598f54b0",
    "naiwa/data/detail-1.h264": "bfd18801b07fd44ca966ce3cf347b0948bf83869a20bcff82999b998c66071e8",
    "naiwa/data/detail-1.h265": "2ce786a1a9f6508707876da8a2eb2093cdd11c70d1b5b10d9f6eaeed02ee80b1",
    "naiwa/data/detail-2.h264": "8cfb9bccf74cbc72fff9e47eda1d6204bec0815ed9a30e93bccdcaeb98d14fef",
    "naiwa/data/detail-2.h265": "d31d0dd8ea2b93640893a9c8b4adf52fbea0b74ec5fa6a364df347a005cd9bf8",
    "naiwa/data/detail-3.h264": "547283b4ef45dcb4d2cef64137b202e8a1f695505f5602bcbfc292d9326a16c7",
    "naiwa/data/detail-3.h265": "4d51e676d0e325fec9fdd493edc4ffc8b9876546f579997dcf2d41d0da62f232",
    "naiwa/data/detail-4.h264": "5f82760882041f65a71696c8c02ae5d2c29d47a916ed361ddfa3d4a2f4ac52fa",
    "naiwa/data/detail-4.h265": "8cacb9b93a94b0cccd36e3b308544de3d3e7997c23af47d597f8237961675258",
    "naiwa/data/demo-0.h264": "4adb3084ef63e4ae052fd0b7f177e306c7a17a759cb182066b6f9e8e6b121b84",
    "naiwa/data/demo-0.h265": "387c55c8c459663cd0c1b560525029f87e4b3f6b464c4033ac2e6af33d845c44",
    "naiwa/data/demo-1.h264": "1813748d6fd1a51404368577f2f1c2bb1df3c11597a31c1bf475be1e404ff077",
    "naiwa/data/demo-1.h265": "d6c18e2a8fa0266788b6285e9a317dd7ed59f15fb06d8430b049acd8258ac391",
}
PROJECTS = (
    "scrcpy",
    "QtScrcpy",
    "ya-webadb",
    "adbutils",
    "pinky",
    "Mika",
    "ADBKeyBoard",
    "AutoCua",
    "uiautomator2",
    "mobilerun",
    "mobile-mcp",
    "midscene",
    "Open-AutoGLM",
    "MobileAgent",
    "OmniParser",
    "MaaFramework",
    "MaaMCP",
    "Agent-S",
    "claudecodeui",
    "midday",
    "smoothui",
    "Kokonut",
    "motion-primitives",
    "Sonner",
    "Liquid Glass React",
)
# Reviewed design references only. Pin the actual MIT notices rather than
# trusting a catalogue label if a local checkout is replaced or relicensed.
UI_NOTICES = {
    "01-shaders-webgl/liquid-glass-react/LICENSE": "3beea6e227a2549d48b616818e01ce303482cb0d598182add5d629b339bdb7cc",
    "02-motion-glass-ui/motion-primitives/LICENCE.md": "f668f5ef3635eb906f10b1eea9a32e449eb6e1a183ab6879ef6d56c0980dd2f3",
    "02-motion-glass-ui/smoothui/LICENSE": "9877f4310c0549e5ce26affe52ba97c4e60325472bdcdd308a92fccd90f119cc",
    "02-motion-glass-ui/sonner/LICENSE.md": "da9201378c36ffd81f51ad0b305f3f0981e90bc558789210ad65d1161eec3b7d",
    "03-agent-workbenches/kokonutui/LICENSE": "b2e018ad1fd564608cc1ee0c2ad675ce5202c8ed9f5f68e6d09e7b6bc881d5d2",
}
# npm registry digests for the five additional MIT distributions, including
# the internal motion packages. Do not silently accept a changed lockfile.
ANIMATION_PACKAGES = {
    "motion": (
        "15.0.3",
        "TNEN/ALprlMM/uhPSZyTnf3volbuE383YZ2U54Vs46KMahPt6nUu6uE5/d/S3IkGgkFiF4Eo/x4bbgjP/8JBgQ==",
    ),
    "motion-dom": (
        "15.0.3",
        "eqM+FHP/Xs49ZkeDbb6FTUeq/XETWiUgKESk5eMRhPYU2F0rg9plGEjMDw9q6+5GNSHjtl8VeOVJdCfHF5qsRQ==",
    ),
    "motion-utils": (
        "15.0.0",
        "n1UOgSR8ec3XouH9/QG9JCPYgnzzETEAYtbb1CzMHgm2n2hz+udAY30PzyecDOsSBd8Mh7ZdOq3VwyqQieAnFg==",
    ),
    "framer-motion": (
        "15.0.3",
        "JTZdDOaGU8bSoBSuZfgd6ChDjS69q3ikNblzl0BCzYAT54thl14AO3/l8vzJDZljazP1/Kf7AviquG89TkpJVA==",
    ),
    "gifenc": (
        "1.0.3",
        "xdr6AdrfGBcfzncONUOlXMBuc5wJDtOueE3c5rdG0oNgtINLD+f2iFZltrBRZYzACRbKr+mSVU/x98zv2u3jmw==",
    ),
}
CHECKS = {
    "email": rb"(?i)(?<![\w.+-])(?!128x128@2x[.]png\b)[a-z0-9_.+-]{1,64}@"
    rb"[a-z0-9-]+(?:[.][a-z0-9-]+)*[.][a-z]{2,24}\b",
    "release_secret": rb"""(?i)(?:NAIWA_APK_(?:PASSWORD|KEYSTORE_B64)|api[_-]?key|access_token|"""
    rb"""auth_token|client_secret|github_token)['"]?\s*[:=]\s*['"][^'"\s]{12,}['"]"""
    rb"|github_pat_[A-Za-z0-9_]{30,}|AIza[A-Za-z0-9_-]{35}\b",
    "host_path": rb"(?i)(?:(?<![\w\\])[a-z]:[\\/](?:\\)?[\w.\x80-\xff -]{1,240}"
    rb"(?=[/\\\s\x00'\"<>]|$)|/(?:home|users)/[\w.\x80-\xff-]+/)",
    "private_material": rb"-{5}BEGIN (?:[A-Z0-9 ]{0,25})?PRIVATE KEY-{5}",
    "service_key": rb"(?:[gs]h[pousr]_[A-Za-z0-9]{28,}|sk-[A-Za-z0-9_-]{32,}|"
    rb"AKIA[A-Z0-9]{16}\b|xox[baprs]-[a-zA-Z0-9-]{24,})",
    "credential_literal": rb"(?i)(?:bearer\s+[A-Za-z0-9_.~-]{28,}|"
    rb"NAIWA_(?:MCP_TOKEN|DESKTOP_TOKEN|KEY_\w+)\s*=\s*['\"][^'\"]{12,})",
    "private_base": rb"(?i)\bnova(?:[-_\s]*mirror|\s+1[2]\s+pro)\b|\bpair[.]txt\b",
    "device_geometry": rb"\b12[2]4\s*(?:[x,/]|by)\s*27[7]6\b",
    "device_serial": rb"(?i)(?:\badb(?:\.exe)?\s+-s\s+|\b(?:android_serial|ro\.serialno|serial)"
    rb"\s*[:=]\s*['\"]?)(?=[a-z0-9]*[0-9])(?=[a-z0-9]*[a-z])[a-z0-9]{9,32}\b",
    "mobile_app_override": rb"(?i)com[.]tencent[.]mm\b|com[.]huawei[.](?:android[.])?(?:deskclock|launcher)",
}
COPYLEFT = re.compile(
    rb"(?i)\b(?:a|l)?g[p]l(?:[\s.-]|v?\d|\b)|gnu (?:affero |lesser )?general public license|commons[- ]clause"
)
RULES = {key: re.compile(pattern) for key, pattern in CHECKS.items()}
CODE_TAG = b"SPDX-License-Identifier: Apache-2.0"
# Independent release gate for the external file from v5.2/install_release.sh.
SCRCPY_52 = "24c077cb675b72adfa759e9d46a561585201a999fba172e196de85c71aae7e56"


class Failure(ValueError):
    pass


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check_usb_server(files, path: Path | None = None) -> None:
    """Verify the external artifact without starting adb or including it in a package."""
    if (
        re.findall(rb'(?m)^SERVER_SHA256 = "([0-9a-f]+)"\r?$', files["naiwa/engine/adb.py"])
        != [SCRCPY_52.encode()]
        or b"scrcpy server v5.2, Apache-2.0" not in files["NOTICE"]
    ):
        raise Failure("usb_server_pin_or_notice")
    if path is None:
        return
    try:
        if not path.is_file() or not 0 < path.stat().st_size <= 32 << 20:
            raise Failure("usb_server_invalid")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != SCRCPY_52:
                raise Failure("usb_server_digest")
    except OSError:
        raise Failure("usb_server_unreadable") from None


def sources(base: Path = ROOT):
    for directory, folders, filenames in os.walk(base):
        folders[:] = sorted(
            d
            for d in folders
            if d not in EXCLUDED
            and (Path(directory) / d).relative_to(base).as_posix() not in GENERATED
        )
        for name in [*folders, *filenames]:
            info = (Path(directory) / name).lstat()
            if (
                stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            ):
                raise Failure("links_not_permitted")
        for name in sorted(filenames):
            path = Path(directory) / name
            if not path.is_file() or path.stat().st_size > 24 << 20:
                raise Failure("unexpected_file")
            relative = path.relative_to(base).as_posix()
            # The owner's physical-device acceptance log stays local like brand/refs.
            if relative != "docs/AB_REAL_DEVICE_REPORT.md":
                yield relative, path


def leaks(data: bytes, extra: tuple[bytes, ...] = ()) -> set[str]:
    found = {key for key, rule in RULES.items() if rule.search(data)}
    if any(word in data for word in extra):
        found.add("local_identifier")
    return found


def local_identifiers(private: Path | None):
    # Never open pairing state, credentials or user client configuration.
    markers = set()
    username = os.environ.get("USERNAME") or os.environ.get("USER")
    if (
        username
        and len(username.encode()) >= 6
        and username.casefold()
        not in {
            "administrator",
            "runner",
            "github",
            "system",
            "developer",
            "username",
            "users",
            "ubuntu",
        }
    ):
        markers.add(username.encode())
    if private:
        for name, file in (
            (desktop_icons.PC, "assets/pc_logo.png"),
            (desktop_icons.PHONE, "assets/phone_logo.png"),
            (desktop_icons.ICO, "native/nova.ico"),
        ):
            if sha((private / "next" / file).read_bytes()) != DIGESTS[name]:
                raise Failure("owner_icon_mismatch")
        brand = private / ART
        if sha(brand.read_bytes()) != DIGESTS[ART]:
            raise Failure("brand_mismatch")
        for rel in ("README.md", "AGENT.md", "next/daemon.py", "next/pool.py", "next/transport.py"):
            raw = (private / rel).read_bytes()
            # Add literal serial-like values from the designated read-only sources.
            candidates = re.findall(
                rb"(?i)(?:adb\s+-s\s+|serial\s*=\s*['\"])([a-z0-9]{8,32})\b", raw
            )
            for value in candidates:
                if re.search(rb"[a-z]", value, re.I) and re.search(rb"\d", value):
                    markers.add(value)
    return tuple(sorted(markers))


def compare_blocks(content: bytes):
    """Seven successive substantive lines, ignoring indentation and comment-only lines."""
    current = deque(maxlen=7)
    for raw in content.splitlines():
        line = raw.lstrip()
        if line.startswith((b"#", b"//", b"*", b"/*", b"<!--")):
            continue
        row = b"".join(line.split())
        if len(row) < 8:
            continue
        current.append(row)
        if len(current) == 7:
            block = b"\n".join(current)
            if len(block) >= 186:
                yield block


def design_references(ui: Path) -> list[Path]:
    references = []
    for name, digest in UI_NOTICES.items():
        notice = ui / name
        if (
            not notice.is_file()
            or notice.is_symlink()
            or not notice.resolve().is_relative_to(ui.resolve())
            or sha(notice.read_bytes().replace(b"\r\n", b"\n")) != digest
        ):
            raise Failure("unreviewed_ui_license " + notice.parent.name)
        references.append(notice.parent)
    return references


def compare_upstreams(files: dict[str, bytes], github: Path, ui: Path):
    targets = [github / repo for repo in ("ADBKeyBoard", "MaaMCP", "MaaFramework")]
    targets.extend(
        ui / "03-agent-workbenches" / repo for repo in ("claudecodeui", "midday", "lobehub")
    )
    targets.append(ui / "02-motion-glass-ui" / "react-bits")
    targets.extend(design_references(ui))
    print(f"UI references: {len(UI_NOTICES)} reviewed MIT notices verified.")
    own = {}
    complete = {}
    for name, data in files.items():
        if PurePosixPath(name).suffix in SOURCE:
            complete[sha(data)] = name
            for block in compare_blocks(data):
                own[block] = name
    count = 0
    total = 0
    for target in targets:
        inspected = 0
        if not target.is_dir():
            raise Failure("missing_comparison_repository")
        for directory, folders, filenames in os.walk(target, followlinks=False):
            folders[:] = [
                d
                for d in folders
                if d not in {".git", "node_modules", ".venv", ".gradle", "__pycache__"}
            ]
            for filename in filenames:
                path = Path(directory) / filename
                if path.suffix.lower() not in COMPARE or path.is_symlink():
                    continue
                raw = path.read_bytes()
                if len(raw) >= 128 and sha(raw) in complete:
                    raise Failure("matching_file " + complete[sha(raw)])
                for block in compare_blocks(raw):
                    if block in own:
                        raise Failure("matching_source_block " + own[block] + " / " + target.name)
                total += len(raw)
                inspected += 1
        if not inspected:
            raise Failure("empty_comparison_repository")
        print(f"  {target.name}: {inspected} source files")
        count += inspected
    print(
        f"Compared {len(own)} first-party windows against {count} files ({total} bytes). 0 matches."
    )
    return count


def members(raw: bytes):
    entries = {}
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        if archive.comment:
            raise Failure("archive_comment")
        items = archive.infolist()
        if sum(item.file_size for item in items) > 64 << 20:
            raise Failure("oversized_archive")
        for item in items:
            name = item.filename
            path = PurePosixPath(name)
            if (
                not name
                or name in entries
                or path.is_absolute()
                or "\\" in name
                or ".." in path.parts
                or item.comment
                or stat.S_ISLNK(item.external_attr >> 16)
            ):
                raise Failure("unexpected_archive_entry")
            entries[name] = archive.read(item)
    return entries


def pet_metadata(name: str, raw: bytes) -> bytes:
    """Read C2PA and color records, never search deflated pixel bytes as text."""
    from PIL import Image

    master = name.startswith("brand/")
    allowed = {b"caBX"} if master else {b"sRGB", b"gAMA", b"pHYs"}
    expected = 1254 if master else 256
    off, records = 8, []
    while off + 12 <= len(raw):
        length = int.from_bytes(raw[off : off + 4], "big")
        kind = raw[off + 4 : off + 8]
        if kind in allowed:
            records.append(raw[off + 8 : off + 8 + length])
        elif kind not in {b"IHDR", b"IDAT", b"IEND"}:
            raise Failure("pet_metadata")
        off += 12 + length
        if kind == b"IEND":
            break
    if off != len(raw) or raw[-12:-4] != b"\0\0\0\0IEND":
        raise Failure("pet_trailing_data")
    try:
        with Image.open(io.BytesIO(raw), formats=["PNG"]) as picture:
            if picture.size != (expected, expected) or picture.mode != "RGBA":
                raise Failure("pet_texture")
            picture.verify()
    except (OSError, SyntaxError) as exc:
        raise Failure("pet_corrupt") from exc
    return b"\n".join(records)


def check_screenshot(name: str, raw: bytes):
    from PIL import Image

    base = next((p for p in (SHOTS, SHOTS25, SHOTS3B) if name.startswith(p)), "")
    if not re.fullmatch(r"[0-9]{2}-[a-z0-9-]+\.png", name.removeprefix(base)):
        raise Failure("screenshot_name")
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise Failure("screenshot_format")
    off = 8
    while off + 12 <= len(raw):
        kind = raw[off + 4 : off + 8]
        if kind not in {b"IHDR", b"IDAT", b"IEND"}:
            raise Failure("screenshot_metadata")
        off += 12 + int.from_bytes(raw[off : off + 4], "big")
        if kind == b"IEND":
            break
    if off != len(raw) or raw[-12:-4] != b"\0\0\0\0IEND":
        raise Failure("screenshot_trailing_data")
    try:
        with Image.open(io.BytesIO(raw), formats=["PNG"]) as picture:
            if not (200 <= picture.width <= 4096 and 300 <= picture.height <= 4096):
                raise Failure("screenshot_size")
            picture.verify()
    except (OSError, SyntaxError) as exc:
        raise Failure("screenshot_corrupt") from exc


def check_replay(raw: bytes) -> int:
    """Only the worker's full-frame 720×400 GIF, with one global palette and no comments."""
    from PIL import Image

    size = b"\xd0\x02\x90\x01"
    if len(raw) > 8 << 20 or not raw.startswith(b"GIF89a" + size + b"\xf6\0\0"):
        raise Failure("replay_format")
    # 128 RGB entries and one fixed, infinite-loop extension. No other application,
    # plaintext, comment or local color table blocks belong in exported evidence.
    pos = 13 + 3 * 128
    loop = b"!\xff\x0bNETSCAPE2.0\x03\x01\0\0\0"
    if not raw.startswith(loop, pos):
        raise Failure("replay_metadata")
    pos += len(loop)
    frames = 0
    while raw.startswith(b"!\xf9\x04\0", pos):
        delay = int.from_bytes(raw[pos + 4 : pos + 6], "little")
        descriptor = b"\0\0,\0\0\0\0" + size + b"\0\x08"
        if delay not in {98, 160, 200} or not raw.startswith(descriptor, pos + 6):
            raise Failure("replay_frame")
        pos += 6 + len(descriptor)
        start = pos
        while pos < len(raw) and raw[pos]:
            pos += 1 + raw[pos]
        frames += 1
        if pos == start or pos >= len(raw) or frames > 48:
            raise Failure("replay_blocks")
        pos += 1
    if raw[pos:] != b";" or frames < 2 or delay != 200:
        raise Failure("replay_trailing_data")
    try:
        with Image.open(io.BytesIO(raw), formats=["GIF"]) as image:
            unique = set()
            for i in range(frames):
                image.seek(i)
                unique.add(sha(image.convert("RGB").tobytes()))
            if len(unique) != frames or image.n_frames != frames:
                raise Failure("replay_static")
    except (OSError, SyntaxError, EOFError) as exc:
        raise Failure("replay_corrupt") from exc
    return frames


def check_screenshots(files):
    count = 0
    for base, manifest, minimum in (
        (SHOTS, MANIFEST, 27),
        (SHOTS25, MANIFEST25, 32),
        (SHOTS3B, MANIFEST3B, 31),
    ):
        images = sorted(name for name in files if name.startswith(base) and name.endswith(".png"))
        entries = sorted([*images, REPLAY] if base == SHOTS25 else images)
        expected = [
            f"{sha(files[name])}  {name.removeprefix(base)}" for name in entries if name in files
        ]
        if (
            len(images) < minimum
            or len(expected) != len(entries)
            or expected != files.get(manifest, b"").decode().splitlines()
        ):
            raise Failure("review_screenshots")
        count += len(images)
    return count


def desktop_contract(files):
    """Compare declared names at all three boundaries without loading application code."""
    py = ast.parse(files["naiwa/studio.py"])
    command = next(
        (
            s.value
            for s in py.body
            if isinstance(s, ast.Assign)
            and isinstance(s.targets[0], ast.Name)
            and s.targets[0].id == "COMMANDS"
        ),
        None,
    )
    if not isinstance(command, ast.Dict) or not all(
        isinstance(k, ast.Constant) for k in command.keys
    ):
        raise Failure("desktop_commands")
    daemon = {k.value for k in command.keys}
    local = {
        "host",
        "window",
        "mcp_scan",
        "mcp_verify",
        "mcp_preview",
        "mcp_write",
        "mcp_undo",
        "config_apply",
        "config_write",
        "config_rollback",
        "gif_save",
        "show_review",
        "paste",
        "file_stage",
        "file_drag",
        "confirm_local",
    }
    if daemon & local or len(daemon) != len(command.keys):
        raise Failure("desktop_local_operation")
    rust = files["desktop/src-tauri/src/commands.rs"].decode()
    api = files["desktop/src/api.ts"].decode()
    enum = re.search(r"pub enum Request \{(.*?)\n\}", rust, re.S)
    ops = re.search(r"type Ops\s*=\s*\{(.*?)\n\}", api, re.S)
    if (
        not enum
        or not ops
        or 'tag = "op", rename_all = "snake_case", deny_unknown_fields' not in rust
    ):
        raise Failure("desktop_protocol_shape")
    variants = re.findall(r"^    ([A-Z][a-zA-Z0-9]+)[ ({,]", enum[1], re.M)
    native = {re.sub(r"(?<!^)(?=[A-Z])", "_", v).lower() for v in variants}
    ts = re.findall(r"^  ([a-z_]+)\s*:", ops[1], re.M)
    if (
        native != daemon | local
        or set(ts) != native
        or len(ts) != len(native)
        or len(variants) != len(native)
    ):
        raise Failure("desktop_protocol_mismatch")
    video = re.sub(rb"\s+", b"", files["desktop/src/video.ts"])
    if not all(
        fragment in video
        for fragment in (
            b"0x4e575631",
            b"getUint16(6)!==32",
            b"getUint32(8)",
            b"getUint32(12)",
            b"getBigUint64(16)",
            b"getUint16(24)",
            b"getUint16(26)",
            b"getUint32(28)",
            b"/v1/video",
            b"ws://127.0.0.1:",
        )
    ) or not all(item in files["naiwa/video.py"] for item in (b"NWV1", b">4sBBHIIQHHI")):
        raise Failure("video_protocol_mismatch")
    if b"POST /v1/desktop HTTP/1.1" not in files["desktop/src-tauri/src/daemon.rs"]:
        raise Failure("desktop_route")
    conf = json.loads(files["desktop/src-tauri/tauri.conf.json"])
    policy = conf["app"]["security"]
    csp = {tuple(t.split()) for t in policy["csp"].split(";")}
    if (
        policy.get("capabilities") != []
        or not policy.get("freezePrototype")
        or not {
            ("default-src", "'none'"),
            ("script-src", "'self'"),
            ("worker-src", "'self'"),
            ("frame-src", "'self'"),
            ("connect-src", "ipc:", "https://ipc.localhost", "ws://127.0.0.1:*"),
        }
        <= csp
    ):
        raise Failure("desktop_csp")
    lock = json.loads(files["desktop/package-lock.json"])["packages"]
    npm = json.loads(files["desktop/package.json"])
    cargo = tomllib.loads(files["desktop/src-tauri/Cargo.toml"].decode())["package"]
    if (
        cargo["license"] != "Apache-2.0"
        or npm["license"] != "Apache-2.0"
        or not (npm["version"] == cargo["version"] == conf["version"] == lock[""]["version"])
    ):
        raise Failure("desktop_package")
    expected = {"motion": "15.0.3", "gifenc": "1.0.3", "react": "18.3.1", "react-dom": "18.3.1"}
    direct = npm["dependencies"]
    if (
        direct != expected
        or direct != lock[""]["dependencies"]
        or any(
            lock.get("node_modules/" + name, {}).get("version") != version
            for name, version in expected.items()
        )
    ):
        raise Failure("npm_versions")
    forbidden = {
        "lottie-web",
        "remotion",
        "affectui",
        "konva",
        "lume",
        "two.js",
        "tweenjs",
        "shifty",
        "ola",
        "react-bits",
    }
    for key, dep in lock.items():
        if key.rsplit("/", 1)[-1].lower() in forbidden:
            raise Failure("npm_forbidden_runtime")
        if (
            dep.get("license") not in {"MIT", "Apache-2.0", "Unlicense"}
            or key
            and (
                not dep.get("resolved", "").startswith("https://registry.npmjs.org/")
                or not dep.get("integrity", "").startswith("sha512-")
            )
        ):
            raise Failure("npm_dependency")
    for name, (version, digest) in ANIMATION_PACKAGES.items():
        pkg = lock.get("node_modules/" + name, {})
        if (
            pkg.get("version") != version
            or pkg.get("license") != "MIT"
            or pkg.get("integrity") != "sha512-" + digest
            or pkg.get("resolved") != f"https://registry.npmjs.org/{name}/-/{name}-{version}.tgz"
        ):
            raise Failure("npm_unreviewed_distribution " + name)
    ui = b"\n".join(
        body
        for name, body in files.items()
        if name.startswith("desktop/src/") and name.endswith((".ts", ".tsx"))
    )
    if not all(
        fragment in ui
        for fragment in (b"<LazyMotion", b"motion/react-m", b"new Worker('./audit-worker.js')")
    ) or re.search(
        rb"""from\s+['"](?:framer-motion|motion)['"]|import\s+\{[^}]*\bmotion\b[^}]*\}\s+from\s+['"]motion/react['"]""",
        ui,
    ):
        raise Failure("desktop_animation_stack")
    if any(
        name.encode() not in files["NOTICE"]
        for name in ("motion", "gifenc", "base64", "webview2-com")
    ):
        raise Failure("desktop_attribution")
    return len(native)


def rust_licenses(target: str):
    if not re.fullmatch("[a-z0-9_-]+", target):
        raise Failure("invalid_cargo_target")
    data = json.loads(
        subprocess.check_output(
            [
                "cargo",
                "metadata",
                "--locked",
                "--format-version",
                "1",
                "--offline",
                "--manifest-path",
                "desktop/src-tauri/Cargo.toml",
                "--filter-platform",
                target,
            ],
            cwd=ROOT,
        )
    )
    # No vendoring. Account for upstream compiler, platform and build dependencies too.
    allowed = {
        "Apache-2.0",
        "MIT",
        "Unicode-3.0",
        "MPL-2.0",
        "Unlicense",
        "BSD-3-Clause",
        "Zlib",
        "CC0-1.0",
        "MIT-0",
        "0BSD",
    }
    for dep in data["packages"]:
        expr = dep.get("license") or ""
        if not expr or set(re.findall(r"[\w.-]+", expr)) - allowed - {"AND", "OR"}:
            raise Failure("cargo_license_review")
    print(f"Cargo {target}: {len(data['packages'])} package license expressions checked.")


def media_leaks(name: str, raw: bytes, identifiers=()):
    """Scan pinned Annex B clips only. Reject metadata NALs, unknown units and trailing data."""
    # Every unit has an explicit prefix. The only data are parameter sets and one VCL
    # unit per frame. SEI (e.g. encoder-generated user strings) is forbidden here.
    prefix = b"\x00\x00\x00\x01"
    if not raw.startswith(prefix):
        raise Failure("movie_header")
    packets = re.split(rb"\x00\x00\x00?\x01", raw)[1:]
    if not all(packets):
        raise Failure("movie_nal")
    if name.endswith("264"):
        kinds = [p[0] & 31 for p in packets]
        valid = kinds[:3] == [7, 8, 5] and kinds[3:] == [1] * 179
    else:
        kinds = [(p[0] >> 1) & 63 for p in packets]
        valid = (
            len(kinds) == 183
            and kinds[:3] == [32, 33, 34]
            and kinds[3] in (19, 20)
            and set(kinds[4:]) <= {0, 1}
        )
    if not valid:
        raise Failure("movie_nal")
    # Path regexes allow high bytes to support UTF-8 names. Random, invalid UTF-8
    # runs inside compressed slice data are not text. All other signatures still
    # operate on every raw byte, and SHA-256 covers the entire encoded asset.
    text = raw.decode("utf-8", "replace").replace("\ufffd", "|").encode()
    found = {key for key, rule in RULES.items() if rule.search(text if key == "host_path" else raw)}
    if any(word in raw for word in identifiers):
        found.add("local_identifier")
    return found | leaks(name.encode(), identifiers)


def jpeg_records(raw: bytes) -> bytes:
    """Inspect metadata separately from the binary, digest-pinned pixel stream."""
    from PIL import Image

    with Image.open(io.BytesIO(raw)) as picture:
        exif = picture.getexif()
        if (
            picture.format != "JPEG"
            or not raw.endswith(b"\xff\xd9")
            or set(exif) - {256, 257, 274, 34665}
            or set(exif.get_ifd(34665)) - {37384}
            or exif.get_ifd(34853)
        ):
            raise Failure("unreviewed_image_metadata")
        return b"\n".join(record for _, record in picture.applist)


def separate_private_refs(files: dict[str, bytes], identifiers=()):
    """Keep local reference material out of the publication manifest and check for copies."""
    refs = {k: v for k, v in files.items() if k.startswith("brand/refs/")}
    if not refs:
        return identifiers
    if (
        b"/brand/refs/" not in files.get(".gitignore", b"").splitlines()
        or any(not re.fullmatch("brand/refs/[^/]+[.]jpg", n) for n in refs)
        or sha(b"".join(sorted(hashlib.sha256(v).digest() for v in refs.values()))) != PRIVATE_REFS
    ):
        raise Failure("unknown_private_artwork")
    markers = list(identifiers)
    for name, raw in refs.items():
        if leaks(name.encode() + b"\n" + jpeg_records(raw), identifiers):
            raise Failure("private_artwork_metadata")
        # Detect copied filenames and compressed pixels even if EXIF was removed.
        middle = len(raw) // 2
        markers.extend((PurePosixPath(name).name.encode(), raw[middle : middle + 64]))
    for name in refs:
        del files[name]
    return tuple(markers)


def check_public_media(name, raw):
    from PIL import Image

    with Image.open(io.BytesIO(raw)) as img:
        if name.endswith(".png"):
            if img.size != (2160, 720) or img.format != "PNG" or img.info:
                raise Failure("hero_format")
            img.verify()
            return
        count = 5 if name.endswith("mirroring.gif") else 4
        if (
            img.format != "GIF"
            or img.size != (432, 722)
            or img.n_frames != count
            or img.info.get("loop") != 0
            or not raw.endswith(b";")
        ):
            raise Failure("demo_format")
        frames, duration = set(), 0
        for index in range(count):
            img.seek(index)
            if img.info.get("comment"):
                raise Failure("demo_metadata")
            frames.add(sha(img.convert("RGB").tobytes()))
            duration += img.info.get("duration", 0)
        if len(frames) != count or duration != 9000:
            raise Failure("demo_frames")


PC_INPUT = re.compile(
    r"(?i)\b(?:Send[I]nput|mouse[_]event|keybd[_]event|Set[C]ursorPos|Get[D]esktopWindow|"
    r"Set[W]indowsHookEx[AW]?|win32[a]pi|win32[g]ui|Send[K]eys|pyauto[g]ui|pywin[a]uto|"
    r"pyn[p]ut|uiau[t]omationclient|Windows[I]nput|CopyFrom[S]creen|"
    r"desktop[_-](?:click|type|swipe|tap|screenshot|control)|pc[_-](?:click|tap|type))\b"
)
PC_CLAIM = re.compile(
    r"(?i)\b(?:control(?:ling|s)?|automate[s]?|operate[s]?|drive[s]?|click on|capture[s]?) "
    r"(?:(?:the|your|a|this|local|remote) ){0,3}(?:windows(?: desktop| pc)?|pc desktop|computer desktop|pc)\b"
    r"|\b(?:windows|pc)(?: desktop)? (?:control|automation|remote access)\b"
    r"|(?:操控|控制|远控|接管|自动操作|操作|截取)\s*(?:本机|你的|本地)?\s*"
    r"(?:windows\s*(?:桌面|电脑|主机)|电脑桌面|PC\s*桌面|电脑(?!端|键盘))"
    r"|(?:windows|PC|电脑)\s*桌面(?:控制|自动化|操控|操作|截图)"
)
DENIAL = re.compile(
    r"(?i)(?:\b(?:no|never|without|cannot|not|doesn't|can't|zero|no support for)\b|"
    r"不(?:提供|支持|允许|会|能|可|得)?|无法|禁止|没有|不具备)[^。.!?，,]{0,48}$"
)


def android_scope(name: str, raw: bytes):
    text = raw.decode("utf8")
    if PC_INPUT.search(text):
        raise Failure("pc_input_capability " + name)
    for match in PC_CLAIM.finditer(text):
        if not DENIAL.search(text[max(0, match.start() - 65) : match.start()]):
            raise Failure("pc_control_claim " + name)


def check_android_contract(files):
    catalog = next(
        node.value
        for node in ast.parse(files["naiwa/contract.py"]).body
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "CATALOG"
    )
    allowed = {
        "phone_" + action
        for action in (
            "connect",
            "step",
            "see",
            "elements",
            "find_package",
            "launch",
            "click",
            "tap",
            "swipe",
            "key",
            "text",
            "close",
            "list_devices",
            "checkup",
            "handoff",
        )
    }
    if (
        not isinstance(catalog, ast.Dict)
        or len(catalog.keys) != len(allowed)
        or {getattr(k, "value", None) for k in catalog.keys} != allowed
        or files["skills/naiwa-phone/SKILL.md"] != files["naiwa/data/SKILL.md"]
    ):
        raise Failure("android_tool_catalog")


def check_git_index(files):
    if not (ROOT / ".git").exists():
        return
    # A force-added generated file or private reference must never disappear behind an ignore.
    records = subprocess.check_output(["git", "ls-files", "-z", "--stage"], cwd=ROOT)
    for record in records.split(b"\0"):
        if not record:
            continue
        header, name = record.split(b"\t", 1)
        mode, blob, stage = header.split()
        if mode not in {b"100644", b"100755"} or stage != b"0" or name.decode() not in files:
            raise Failure("unexpected_tracked_file")
        # The index and worktree can disagree even when the worktree passes.
        data = files[name.decode()]
        obj = b"blob %d\0" % len(data) + data
        if hashlib.new("sha1" if len(blob) == 40 else "sha256", obj).hexdigest().encode() != blob:
            staged = subprocess.check_output(["git", "cat-file", "blob", blob.decode()], cwd=ROOT)
            check_source(name.decode(), staged, local_identifiers(None), indexed=True)


def check_source(name: str, raw: bytes, identifiers=(), *, indexed=False):
    if name in DIGESTS:
        actual = sha(raw)
        if actual != DIGESTS[name] and not (indexed and actual == PREVIOUS_REVIEWED.get(name)):
            raise Failure("review_digest " + name)
    ext = PurePosixPath(name).suffix.lower()
    if name in desktop_icons.ORIGINAL or name in desktop_icons.LAYERS:
        # Original RGBA rasters and extracted, byte-identical ICO layers only.
        # Verify file membership, metadata and the layer digest against the master.
        if name in desktop_icons.LAYERS:
            ico = (ROOT / desktop_icons.ICO).read_bytes()
            if (
                sha(ico) != DIGESTS[desktop_icons.ICO]
                or raw != desktop_icons.extract(ico)[desktop_icons.LAYERS[name]]
            ):
                raise Failure("icon_layer_mismatch")
        raw = b""
    elif name.startswith("docs/media/") and name in DIGESTS:
        check_public_media(name, raw)
        raw = b""
    elif name in PET_DIGESTS:
        raw = pet_metadata(name, raw)
    elif name == REPLAY:
        check_replay(raw)
        raw = b""
    elif ext == ".png" and name.startswith((SHOTS, SHOTS25, SHOTS3B)):
        check_screenshot(name, raw)
        raw = b""  # PNG parser allows only structural and pixel chunks, no text.
    elif (
        name not in DIGESTS
        and name not in DESKTOP_DATA
        and name not in {"NOTICE", ".gitignore", ".gitattributes"}
        and name not in WORKFLOWS
        and ext not in (SOURCE | {".md", ".html", ".toml", ".sha256"})
    ):
        raise Failure("unreviewed_file_type")
    if name.startswith(".env") or PurePosixPath(name).name.startswith(".env"):
        raise Failure("environment_file")
    if ext in SOURCE or name in DESKTOP_TAGGED:
        if CODE_TAG not in raw[:150]:
            raise Failure("missing_spdx " + name)
        if COPYLEFT.search(raw):
            raise Failure("unexpected_license " + name)
    if name.startswith("desktop/src/") or name == "desktop/index.html":
        if re.search(
            rb"(?i)NAIWA_(?:DESKTOP|MCP)_TOKEN|authorization|bearer\s|/v1/desktop|/mcp\b|"
            rb"\bfetch\s*\(|\bXMLHttpRequest\b|\bimportScripts\b|\beval\s*\(|"
            rb"(?:wss?|https?)://(?!127\.0\.0\.1:|www\.w3\.org/2000/svg)",
            raw,
        ):
            raise Failure("renderer_authority " + name)
    if name not in DIGESTS or name == "LICENSE":
        raw.decode("utf-8")
        if b"\0" in raw:
            raise Failure("unexpected_binary " + name)
    if name == ART:
        raw = jpeg_records(raw)
    if name in DIGESTS and name.startswith(("naiwa/data/studio-", "naiwa/data/detail-")):
        check = media_leaks(name, raw, identifiers)
    else:
        check = leaks(name.encode() + b"\n" + raw, identifiers)
    if name in {HELPER, APK}:
        entries = members(raw)
        if "classes.dex" not in entries:
            raise Failure("dex_missing")
        for key, content in entries.items():
            # Scan ASCII and UTF-16LE strings in the compiled app and resources.
            for text in (content, content.replace(b"\0", b"")):
                check.update(leaks(key.encode() + b"\n" + text, identifiers))
                if COPYLEFT.search(text):
                    raise Failure("unexpected_binary_license " + name)
    if name not in DIGESTS:
        android_scope(name, raw)
        if name in WORKFLOWS:
            for action in re.findall(rb"(?m)^\s*(?:- )?uses:\s+(\S+)", raw):
                if not action.startswith(b"./") and not re.fullmatch(
                    rb"actions/[\w-]+@[0-9a-f]{40}", action
                ):
                    raise Failure("unpinned_workflow_action")
    if check:
        raise Failure(" ".join(sorted(check)) + " " + name)


def checked_publication(identifiers=(), *, usb_server=None):
    files = {name: path.read_bytes() for name, path in sources()}
    identifiers = separate_private_refs(files, identifiers)
    if not REQUIRED <= files.keys() or not (DIGESTS.keys() - {ART, APK}) <= files.keys():
        raise Failure("missing_deliverable")
    for name, raw in files.items():
        check_source(name, raw, identifiers)
    check_git_index(files)
    check_android_contract(files)
    windows_release.check_lock(files)
    desktop_contract(files)
    check_usb_server(files, usb_server)
    check_screenshots(files)
    desktop_icons.verify(files)
    if APK in files:
        expected = f"{DIGESTS[APK]}  {PurePosixPath(APK).name}"
        if files.get(APK + ".sha256", b"").decode().strip() != expected:
            raise Failure("apk_checksum")
    project = tomllib.loads(files["pyproject.toml"].decode())["project"]
    if project["license"] != "Apache-2.0" or project["license-files"] != [
        "LICENSE",
        "NOTICE",
        "THIRD-PARTY-NOTICES.md",
    ]:
        raise Failure("incorrect_project_license")
    for repo in PROJECTS:
        for doc in ("NOTICE", "docs/UPSTREAM_SYNTHESIS.md"):
            if repo.casefold() not in files[doc].decode().casefold():
                raise Failure(f"missing_credit {repo} / {doc}")
    return files, identifiers


def check_tree(identifiers=(), *, usb_server=None):
    return checked_publication(identifiers, usb_server=usb_server)[0]


def wheel_contents(raw: bytes, files: dict[str, bytes], identifiers=()):
    data = members(raw)
    base = next(
        (key.removesuffix("METADATA") for key in data if key.endswith(".dist-info/METADATA")), None
    )
    if not base:
        raise Failure("wheel_metadata")
    remaining = {name: content for name, content in files.items() if name.startswith("naiwa/")}
    remaining.update(
        {
            base + "licenses/" + key: files[key]
            for key in ("LICENSE", "NOTICE", "THIRD-PARTY-NOTICES.md")
        }
    )
    for name, content in remaining.items():
        if data.pop(name, None) != content:
            raise Failure("wheel_source_mismatch " + name)
    expected = {"METADATA", "RECORD", "WHEEL", "entry_points.txt", "top_level.txt"}
    if set(data) != {base + k for k in expected}:
        raise Failure("unreviewed_wheel_member")
    for key, value in data.items():
        if leaks(key.encode() + b"\n" + value, identifiers):
            raise Failure("wheel_metadata_leak")
    if b"License-Expression: Apache-2.0" not in data[base + "METADATA"]:
        raise Failure("wheel_license")
    print(
        f"Wheel: {len(remaining)} byte-exact source / license entries, {len(data)} metadata files."
    )


def browser_bundle(files, identifiers=()):
    root = ROOT / "desktop/dist"
    names = {"app.js", "audit-worker.js", "app.css", "index.html", "pc_logo.png", "THIRD_PARTY.txt"}
    names.add(PurePosixPath(DRAGON_PEARL).name)
    names.update(PurePosixPath(n).name for n in SCENES)
    names.update(PurePosixPath(n).name for n in PET_DIGESTS if n.startswith("desktop/"))
    if {p.name for p in root.iterdir()} != names:
        raise Failure("browser_bundle_members")
    for name in names:
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise Failure("bundle_link")
        body = path.read_bytes()
        if "desktop/scenes/" + name in SCENES:
            if body != files["desktop/scenes/" + name]:
                raise Failure("browser_scene_mismatch")
            continue
        if "desktop/pets/" + name == DRAGON_PEARL and body != files[DRAGON_PEARL]:
            raise Failure("browser_pearl_mismatch")
        if "desktop/pets/" + name in PET_DIGESTS:
            if body != files["desktop/pets/" + name]:
                raise Failure("browser_pet_mismatch")
            continue
        if name == "pc_logo.png":
            if body != files[desktop_icons.BASE + "icon.png"]:
                raise Failure("browser_icon_mismatch")
            continue
        if name == "index.html" and body != files["desktop/index.html"]:
            raise Failure("browser_index_mismatch")
        if leaks(body, identifiers) or COPYLEFT.search(body):
            raise Failure("browser_bundle_license_or_privacy")
        if name == "THIRD_PARTY.txt":
            for dep in ("motion", "framer-motion", "motion-dom", "motion-utils", "gifenc"):
                notice = root.parent / "node_modules" / dep / "LICENSE.md"
                if not notice.is_file() or (dep.encode() + b"\n" + notice.read_bytes()) not in body:
                    raise Failure("browser_bundle_attribution")
        if name == "audit-worker.js" and (
            b"OffscreenCanvas" not in body
            or re.search(rb"__TAURI|WebSocket|fetch\(|importScripts|localStorage", body)
        ):
            raise Failure("worker_authority")
        if name in {"app.js", "audit-worker.js"} and re.search(
            rb"NAIWA_(?:DESKTOP|MCP)_TOKEN|/v1/desktop|Authorization|probeIPC", body
        ):
            raise Failure("browser_bundle_authority")
    print(
        f"Bundle: {len(names)} local files, owner logo, 4 pets and pearl SVG verified, "
        "no test bridge or desktop credentials."
    )


def check_native_privacy(binary, ids):
    markers = tuple(ids) + (str(ROOT).encode(), str(Path.home()).encode())
    if any(
        item in binary or item.decode(errors="replace").encode("utf-16-le") in binary
        for item in markers
    ):
        raise Failure("host_binary_identifier")
    # Scan printable strings, including UTF-16 resources, without interpreting PE opcodes
    # or compressed Tauri assets as path separators.
    strings = b"\n".join(re.findall(rb"[\x20-\x7e]{6,}", binary))
    strings += b"\n" + b"\n".join(re.findall(rb"(?:[\x20-\x7e]\x00){6,}", binary)).replace(
        b"\0", b""
    )
    # Rust merges adjacent constants without NUL separators. Split only the observed
    # icon list and length-prefixed JavaScript event boundary before matching email.
    for left, joiner, right in (
        (b"128x128@2x.png", b"", b"icons/"),
        (b"runtime_unavailable", b"@", b"window.dispatchEvent("),
    ):
        strings = strings.replace(left + joiner + right, left + b"\n" + right)
    if leaks(strings, ids) or re.search(rb"(?i)[a-z]:\\(?:users|rust|codex-workspace)\\", binary):
        raise Failure("native_privacy " + " ".join(sorted(leaks(strings, ids))))


def check_host(path, files, ids):
    desktop_icons.check_exe(path, desktop_icons.verify(files))
    check_native_privacy(path.read_bytes(), ids)
    print("EXE: no matching host identifiers, checkout paths or home paths.")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--github", type=Path, help="Read-only code library root")
    p.add_argument("--ui", type=Path, help="Read-only UI reference root")
    p.add_argument("--private", type=Path, help="Read-only owner reference root for comparison")
    p.add_argument("--wheel", type=Path)
    p.add_argument("--usb-server", type=Path, help="Read only the supplied scrcpy 5.2 file")
    p.add_argument("--bundle", action="store_true", help="Scan the built browser files as well")
    p.add_argument("--exe", type=Path, help="Inspect the linked Windows executable's icon group")
    p.add_argument("--rust-target", help="Check cached, locked Cargo licenses for a target")
    p.add_argument("--release-dir", type=Path, help="Reconstruct and check both Windows packages")
    p.add_argument("--apksig", type=Path, help="Pinned offline JAR for signed releases")
    options = p.parse_args()
    if bool(options.github) != bool(options.ui):
        p.error("Supply both --github and --ui for a full comparison")
    owner = local_identifiers(options.private)
    files, ids = checked_publication(owner, usb_server=options.usb_server)
    print(
        "Git index checked."
        if (ROOT / ".git").exists()
        else "No Git index. Audited the publication tree on disk."
    )
    print("Android-only tool catalog, matching skills, release artwork and license locks OK.")
    if len(ids) > len(owner):
        print("Private references: pinned local JPEG set, metadata checked, not for publication.")
    if options.usb_server:
        print("USB: external scrcpy 5.2 SHA-256 and Apache-2.0 notice verified. No adb invoked.")
    print(
        f"Source: {len(files)} files, {sum(PurePosixPath(n).suffix in SOURCE for n in files)} tagged sources."
    )
    print(
        f"Desktop: {desktop_contract(files)} commands, NWV1, 0 protocol conflicts. "
        f"{check_screenshots(files)} reviewed screenshots, {check_replay(files[REPLAY])} GIF frames."
    )
    print(f"Animation: {len(ANIMATION_PACKAGES)} pinned MIT packages, lockfile SHA-512 verified.")
    if options.bundle:
        browser_bundle(files, ids)
    if options.exe:
        check_host(options.exe, files, ids)
    folder = options.release_dir or windows_release.RELEASE
    if options.release_dir or folder.exists():
        windows_release.audit_packages(folder, files, ids, sys.modules[__name__], options.apksig)
    if options.rust_target:
        rust_licenses(options.rust_target)
    if options.private:
        print("Owner artwork matches. Host identifiers and source serial patterns checked.")
    if options.wheel:
        wheel_contents(options.wheel.read_bytes(), files, ids)
    if options.github:
        compare_upstreams(files, options.github, options.ui)
    else:
        print("Reference-source comparison not requested. Supply --github and --ui to include it.")
    print("PASS: 0 detected leaks, 0 conflicting license notices. Apache-2.0 / NOTICE OK.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, zipfile.BadZipFile) as exc:
        sys.exit("FAIL: " + str(exc))
