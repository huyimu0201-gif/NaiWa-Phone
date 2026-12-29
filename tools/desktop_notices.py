# SPDX-License-Identifier: Apache-2.0
"""Verify Windows dependency inventories offline and build their launcher's notices."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tomllib
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INVENTORY = "tools/desktop_licenses.json"
REVIEWED = "f3c0ff687e6412a9018e8f4b6458fbce896976ce09ad23176fcbef2d52361a63"
GNU = "x86_64-pc-windows-gnu"
MSVC = "x86_64-pc-windows-msvc"
CRATES = "registry+https://github.com/rust-lang/crates.io-index"
LOCKS = (
    "desktop/package.json",
    "desktop/package-lock.json",
    "desktop/src-tauri/Cargo.toml",
    "desktop/src-tauri/Cargo.lock",
)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _reviewed(raw: bytes) -> dict:
    if _sha(raw.replace(b"\r\n", b"\n")) != REVIEWED:
        raise ValueError("desktop_license_inventory_changed")
    return json.loads(raw)


def _package(dep: dict) -> str:
    return dep["name"] + " " + dep["version"]


def check_lock(files: dict[str, bytes]) -> None:
    """Requires just the checkout. Both manifests and entire lockfiles are pinned."""
    review = _reviewed(files.get(INVENTORY, b""))
    for name in LOCKS:
        if _sha(files.get(name, b"").replace(b"\r\n", b"\n")) != review["locks"][name]:
            raise ValueError("desktop_dependency_lock_changed " + name)
    packages = json.loads(files["desktop/package-lock.json"])["packages"]
    prod = {
        name.removeprefix("node_modules/") + " " + dep["version"]: dep["license"]
        for name, dep in packages.items()
        if name and not dep.get("dev")
    }
    if prod != review["npm"] or set(prod.values()) != {"MIT"}:
        raise ValueError("desktop_npm_licenses")
    cargo = tomllib.loads(files["desktop/src-tauri/Cargo.lock"].decode())["package"]
    locked = {_package(p) for p in cargo if p.get("source") == CRATES and p.get("checksum")}
    crates = review["rust"] | review["msvc_only"]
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
        "AND",
        "OR",
    }
    if not crates.keys() <= locked or any(
        not expr or set(re.findall(r"[\w.-]+", expr)) - allowed for expr in crates.values()
    ):
        raise ValueError("desktop_crate_licenses")


def verify(data: bytes, target: str | None = None) -> str:
    """Authenticate a packaged notice without either package manager or its cache."""
    expected = _reviewed((ROOT / INVENTORY).read_bytes())["notices"]
    for platform, digest in expected.items():
        if target in (None, platform) and _sha(data) == digest:
            return platform
    raise ValueError("desktop_notices_mismatch")


def _text(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError("desktop_notice_missing")
    return path.read_text(encoding="utf-8-sig").strip()


def _crate_texts(key: str, root: Path, review: dict) -> list[str]:
    name = key.split()[0]
    # These workspace subcrates omit their workspace-root licenses from crates.io.
    if name.startswith("webview2-com"):
        return [review["bindings"]["text"]]
    if name == "alloc-stdlib":
        return [review["alloc"]["text"]]
    paths = [
        f
        for f in root.iterdir()
        if re.fullmatch(r"(?i)(?:licen[sc]e.*|unlicense|copyright|copying|notice.*)", f.name)
    ]
    if name == "regex-syntax":
        paths.append(root / "src/unicode_tables/LICENSE-UNICODE")
    if not paths:
        raise ValueError("desktop_missing_crate_notice " + key)
    return [_text(p) for p in paths]


def _compose(review: dict, target: str, packages: list[dict]) -> bytes:
    crates = dict(review["rust"])
    if target == MSVC:
        crates.update(review["msvc_only"])
    deps = {_package(p): p for p in packages if p["source"] == CRATES}
    if {k: p["license"] for k, p in deps.items()} != crates or len(deps) + 1 != len(packages):
        raise ValueError("desktop_unreviewed_cargo_graph")
    loader = review["loader"][target]
    blocks = defaultdict(set)
    blocks[review["sdk"]["text"]].add(loader["file"])
    lines = [
        "NaiWa Phone | Desktop dependency notices | " + target,
        "This inventory includes transitive and build-time Rust dependencies.",
        "Identical notices are printed once. Contact addresses use [at].",
        "Rust standard library | Apache-2.0 OR MIT | https://rust-lang.org/policies/licenses/",
        "Microsoft.Web.WebView2 1.0.3800.47 | BSD-3-Clause | " + loader["file"],
        review["sdk"]["url"],
        "The WebView2 Runtime is supplied separately.",
        "",
        "Frontend production dependencies",
    ]
    for key, expr in sorted(review["npm"].items()):
        base = ROOT / "desktop/node_modules" / key.split()[0]
        dep = json.loads(_text(base / "package.json"))
        if _package(dep) != key or dep["license"] != expr:
            raise ValueError("desktop_unreviewed_node_module " + key)
        text = _text(base / ("LICENSE" if (base / "LICENSE").exists() else "LICENSE.md"))
        blocks[text].add(key)
        lines.append(f"{key} | {expr}")

    lines.extend(["", "Rust crates"])
    for key, expr in sorted(crates.items()):
        root = Path(deps[key]["manifest_path"]).parent
        lines.append(f"{key} | {expr}")
        if key.startswith("webview2-com-sys "):
            if _sha((root / "x64" / loader["file"]).read_bytes()) != loader["sha256"]:
                raise ValueError("desktop_webview_loader_changed")
        if expr == "MPL-2.0":
            # MPL 2.0 section 3.2(a). Offer exact unmodified source archives.
            name, version = key.split()
            lines.append(f"  Source: https://static.crates.io/crates/{name}/{name}-{version}.crate")
            continue
        for text in _crate_texts(key, root, review):
            blocks[text].add(key)
    lines.extend(
        [
            "",
            "The sources marked MPL-2.0 above are available under the Mozilla Public License",
            "version 2.0 at the corresponding source links. See https://www.mozilla.org/MPL/2.0/.",
            "",
            "Licenses and copyright acknowledgments",
        ]
    )
    for text, names in sorted(blocks.items(), key=lambda item: (sorted(item[1]), item[0])):
        if not text.strip():
            raise ValueError("desktop_empty_license")
        lines.extend(
            ["", "--- " + ", ".join(sorted(names)), "", text.strip().replace("@", " [at] ")]
        )
    return ("\n".join(lines) + "\n").encode()


def render(target: str | None = None) -> bytes:
    """Require the exact installed production packages and the locked target graph."""
    if target is None:
        details = subprocess.check_output(["rustc", "-vV"], text=True, timeout=30)
        target = next((line[6:] for line in details.splitlines() if line.startswith("host: ")), "")
    if target not in (GNU, MSVC):
        raise ValueError("desktop_unreviewed_target")
    files = {name: (ROOT / name).read_bytes() for name in (*LOCKS, INVENTORY)}
    check_lock(files)
    raw = subprocess.check_output(
        [
            "cargo",
            "metadata",
            "--locked",
            "--offline",
            "--format-version",
            "1",
            "--filter-platform",
            target,
            "--manifest-path",
            "desktop/src-tauri/Cargo.toml",
        ],
        cwd=ROOT,
        timeout=120,
    )
    body = _compose(json.loads(files[INVENTORY]), target, json.loads(raw)["packages"])
    verify(body, target)
    return body
