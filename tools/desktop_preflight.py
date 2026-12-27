# SPDX-License-Identifier: Apache-2.0
"""Local source-checkout readiness check. No launches, credentials or device discovery."""

from __future__ import annotations

import argparse
import importlib
import ssl
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def inspect_setup(audit, adb: Path, server: Path, *, root: Path = ROOT):
    if adb.suffix.lower() != ".exe" or not adb.is_file() or not adb.stat().st_size:
        raise audit.Failure("adb_executable_missing")
    files = {k: (root / k).read_bytes() for k in ("NOTICE", "naiwa/engine/adb.py")}
    audit.check_usb_server(files, server)
    for name, error in ((audit.HELPER, "helper_digest"), (audit.APK, "companion_digest")):
        path = root / name
        if (
            not path.is_file()
            or not 0 < path.stat().st_size <= 32 << 20
            or audit.sha(path.read_bytes()) != audit.DIGESTS[name]
        ):
            raise audit.Failure(error)
    # Load the actual runtime dependencies under the same isolation flags as the desktop daemon.
    for name in ("PIL.Image", "aiohttp", "tomlkit", "cryptography.x509"):
        importlib.import_module(name)
    crypto = importlib.import_module("cryptography")
    if int(crypto.__version__.partition(".")[0]) < 44:
        raise audit.Failure("cryptography_44_required")
    if not ssl.HAS_TLSv1_3:
        raise audit.Failure("tls13_required")
    return crypto.__version__


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", type=Path, required=True)
    parser.add_argument("--server", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    from tools import audit_release as audit

    try:
        crypto = inspect_setup(audit, args.adb, args.server)
    except audit.Failure as exc:
        sys.exit(f"FAIL: {exc}")
    except (ImportError, OSError):
        sys.exit("FAIL: check local artifacts and Python dependencies")
    print(f"Runtime: Python {sys.version.split()[0]}, desktop imports OK.")
    print("USB: ADB file present (origin not verified), scrcpy 5.2 and access JAR SHA-256 OK.")
    print(f"Companion: unsigned APK SHA-256 OK, cryptography {crypto}, TLS 1.3 available.")
    print(
        "Offline checks only. No adb execution, device access, signing, pairing or configuration."
    )


if __name__ == "__main__":
    main()
