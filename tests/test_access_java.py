# SPDX-License-Identifier: Apache-2.0
"""Run the production Android helper's platform-independent code on a local JDK."""

import shutil
import subprocess
from pathlib import Path

import pytest

ACCESS = Path(__file__).resolve().parents[1] / "access"


def test_jvm_utf16_cursor_readback_and_bounded_observation_retry(tmp_path):
    if not shutil.which("java") or not shutil.which("javac"):
        pytest.skip("access JVM checks need a JDK")
    source = ACCESS / "src/io/naiwa/access"
    subprocess.run(
        [
            "javac",
            "--release",
            "8",
            "-Xlint:-options",
            "-encoding",
            "UTF-8",
            "-proc:none",
            "-d",
            str(tmp_path),
            str(source / "TextEdit.java"),
            str(source / "ObservationSample.java"),
            str(ACCESS / "checks/AccessChecks.java"),
        ],
        check=True,
        timeout=45,
    )
    result = subprocess.run(
        ["java", "-cp", str(tmp_path), "io.naiwa.access.AccessChecks"],
        check=True,
        stdout=subprocess.PIPE,
        timeout=20,
    )
    assert result.stdout.strip() == b"access checks passed"
