# SPDX-License-Identifier: Apache-2.0
"""Exercise both Android pointer formats against a recording stroke driver."""

import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.integration
def test_owner_drag_continuation_and_release(tmp_path):
    if not shutil.which("java") or not shutil.which("javac"):
        pytest.skip("the optional Companion JVM verification needs a JDK")
    companion = Path(__file__).resolve().parents[1] / "companion"
    subprocess.run(
        [
            "javac",
            "-encoding",
            "UTF-8",
            "-proc:none",
            "-d",
            str(tmp_path),
            str(companion.parent / "access/src/io/naiwa/share/FolderRules.java"),
            str(companion / "src/io/naiwa/companion/Wire.java"),
            str(companion / "src/io/naiwa/companion/OwnerDrag.java"),
            str(companion / "src/io/naiwa/companion/PointerWire.java"),
            str(companion / "checks/DragChecks.java"),
        ],
        check=True,
        timeout=45,
    )
    result = subprocess.run(
        ["java", "-cp", str(tmp_path), "io.naiwa.companion.DragChecks"],
        check=True,
        capture_output=True,
        timeout=20,
    )
    assert b"Owner drag boundaries verified" in result.stdout
