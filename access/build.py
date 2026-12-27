# SPDX-License-Identifier: Apache-2.0
"""Build the temporary shell helper. Uses local SDK inputs only, never adb."""

import argparse
import hashlib
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT.parent / "naiwa" / "data" / "naiwa-access.jar"


def build(android: Path, r8: Path, *, check=False) -> str:
    javac, java = shutil.which("javac"), shutil.which("java")
    if not javac or not java or not android.is_file() or not r8.is_file():
        raise SystemExit("Supply a local JDK, Android SDK (API 31+) and R8.")
    with tempfile.TemporaryDirectory(dir=ROOT) as path:
        temp = Path(path)
        classes = temp / "classes"
        classes.mkdir()
        subprocess.run(
            [
                javac,
                "--release",
                "8",
                "-Xlint:-options",
                "-proc:none",
                "-g:none",
                "-encoding",
                "UTF-8",
                "-classpath",
                android,
                "-d",
                classes,
                *sorted((ROOT / "src").rglob("*.java")),
            ],
            check=True,
        )
        subprocess.run(
            [
                java,
                "-cp",
                r8,
                "com.android.tools.r8.D8",
                "--release",
                "--min-api",
                "29",
                "--lib",
                android,
                "--output",
                temp,
                *sorted(classes.rglob("*.class")),
            ],
            check=True,
        )
        jar = temp / "helper.jar"
        dex = (temp / "classes.dex").read_bytes()
        if not dex.startswith(b"dex\n") or any(
            name not in dex
            for name in (
                b"Lio/naiwa/access/Main;",
                b"Lio/naiwa/access/FolderService;",
                b"Lio/naiwa/share/FolderProtocol;",
            )
        ):
            raise ValueError("invalid_dex")
        with ZipFile(jar, "w") as out:
            entry = ZipInfo("classes.dex")
            entry.create_system = 3
            out.writestr(entry, dex, compress_type=ZIP_DEFLATED)
        if check:
            if jar.read_bytes() != OUTPUT.read_bytes():
                raise SystemExit("Access helper differs from the bundled build")
        else:
            OUTPUT.parent.mkdir(parents=True, exist_ok=True)
            jar.replace(OUTPUT)
        return hashlib.sha256(OUTPUT.read_bytes()).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--android", type=Path, required=True)
    parser.add_argument("--r8", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    print("naiwa-access.jar", build(args.android, args.r8, check=args.check))
