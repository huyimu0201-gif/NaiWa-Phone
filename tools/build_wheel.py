# SPDX-License-Identifier: Apache-2.0
"""Use an existing setuptools toolchain offline. Smoke-test the extracted wheel without installing."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from audit_release import ROOT, checked_publication, local_identifiers, members, wheel_contents

BUILD = """from setuptools.build_meta import build_wheel
print(build_wheel("artifacts"))
"""
SMOKE = """import io,json,sys,importlib.metadata,runpy
from pathlib import Path
base=Path.cwd().resolve()
sys.path.insert(0,str(base))
import naiwa
assert Path(naiwa.__file__).resolve().is_relative_to(base)
dist=importlib.metadata.distribution("naiwa-phone")
assert Path(dist.locate_file("")).resolve()==base
assert {entry.name for entry in dist.entry_points}=={"naiwa-phone","naiwa_phone","nova_phone"}
for entry in dist.entry_points:
    assert callable(entry.load())
assert not {"cv2","torch","numpy","av","playwright","cryptography","mcp"}.intersection(sys.modules)
assert (base/"naiwa"/"data"/"naiwa-access.jar").is_file()
sys.argv=["naiwa-phone","stdio","--demo"]
runpy.run_module("naiwa",run_name="__main__")
"""


def environment():
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("ADB_", "NAIWA_"))}
    env.update(SOURCE_DATE_EPOCH="1704067200", PIP_NO_INDEX="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
    return env


def build(stage: Path, files: dict[str, bytes]) -> Path:
    for name, data in files.items():
        if name.startswith("naiwa/") or name in {
            "pyproject.toml",
            "LICENSE",
            "NOTICE",
            "THIRD-PARTY-NOTICES.md",
            "README.md",
        }:
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", BUILD],
        cwd=stage,
        stdout=subprocess.PIPE,
        env=environment(),
        check=True,
        timeout=60,
    )
    [wheel] = (stage / "artifacts").glob("*.whl")
    return wheel


def smoke(wheel: bytes, root: Path):
    for name, content in members(wheel).items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    with subprocess.Popen(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", SMOKE],
        cwd=root,
        env=environment(),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    ) as proc:

        def call(method, params, rid=None):
            data = {"jsonrpc": "2.0", "method": method, "params": params}
            if rid:
                data["id"] = rid
            proc.stdin.write(json.dumps(data) + "\n")
            proc.stdin.flush()
            if rid:
                result = json.loads(proc.stdout.readline())
                assert result["id"] == rid and "result" in result
                return result["result"]

        try:
            hello = call(
                "initialize",
                {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "wheel-probe", "version": "1"},
                },
                1,
            )
            assert hello["serverInfo"]["name"] == "naiwa_phone"
            call("notifications/initialized", {})
            assert len(call("tools/list", {}, 2)["tools"]) == 15
            for rid, codec in enumerate(("h264", "h265"), start=1):
                first = call(
                    "tools/call", {"name": "phone_connect", "arguments": {"codec": codec}}, rid * 10
                )
                assert first["structuredContent"]["codec"] == codec
                step = call("tools/call", {"name": "phone_step", "arguments": {}}, rid * 10 + 1)
                assert len(step["structuredContent"]["controls"]) == 4
                prev = call("tools/call", {"name": "phone_see", "arguments": {}}, rid * 10 + 2)
                assert prev["content"][1]["mimeType"] == "image/jpeg"
                closed = call("tools/call", {"name": "phone_close", "arguments": {}}, rid * 10 + 3)
                assert closed["content"][0]["text"] == "Closed"
            proc.stdin.close()
            assert proc.wait(timeout=10) == 0
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    print(
        "Extracted wheel: 3 entry points, MCP handshake, 15 tools, both demo codecs, JPEG, close OK."
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true", help="Rebuild and compare with the local wheel")
    args = p.parse_args()
    ids = local_identifiers(None)
    files, ids = checked_publication(ids)
    with tempfile.TemporaryDirectory(dir=ROOT) as scratch:
        stage = Path(scratch)
        wheel = build(stage, files)
        data = wheel.read_bytes()
        wheel_contents(data, files, ids)
        smoke(data, stage / "isolated")
        target = ROOT / "dist" / wheel.name
        if args.check or target.exists():
            if target.read_bytes() != data:
                raise SystemExit(
                    "Local wheel differs. Keep it separate before publishing a new build."
                )
            print("Repeat build: byte-for-byte identical.")
        else:
            target.parent.mkdir(exist_ok=True)
            with target.open("xb") as out:
                out.write(data)
            if target.read_bytes() != data:
                raise SystemExit("Cannot verify written wheel.")
        print(f"{target.name} ({len(data)} bytes)\nSHA-256 {hashlib.sha256(data).hexdigest()}")


if __name__ == "__main__":
    main()
