# SPDX-License-Identifier: Apache-2.0
"""Build the locked desktop with relocatable diagnostics and a deterministic PE timestamp."""

import os
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build():
    env = os.environ.copy()
    cargo = Path(env.get("CARGO_HOME", Path.home() / ".cargo"))
    target = subprocess.check_output(["rustc", "-vV"], text=True).split("host: ")[1].splitlines()[0]
    if target not in {"x86_64-pc-windows-gnu", "x86_64-pc-windows-msvc"}:
        raise SystemExit("Use a native Windows x64 Rust toolchain.")
    for key in list(env):
        if key.upper().startswith(("NAIWA_", "TAURI_CONFIG", "RUSTFLAGS", "CARGO_TARGET_DIR")):
            del env[key]
    gnu = target.endswith("-gnu")
    if gnu:
        linker = env.get("CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER")
        for name in ("config.toml", "config"):
            if not linker and (cargo / name).is_file():
                config = tomllib.loads((cargo / name).read_text("utf8"))
                linker = config.get("target", {}).get(target, {}).get("linker")
        if linker and Path(linker).is_absolute():
            env["PATH"] = str(Path(linker).parent) + os.pathsep + env["PATH"]
    flags = [
        f"--remap-path-prefix={Path.home()}=home",
        f"--remap-path-prefix={cargo}=cargo",
        f"--remap-path-prefix={ROOT}=naiwa",
        "-Clink-arg=-Wl,--no-insert-timestamp" if gnu else "-Clink-arg=/Brepro",
    ]
    env.update(
        CARGO_ENCODED_RUSTFLAGS="\x1f".join(flags),
        SOURCE_DATE_EPOCH="1704067200",
        CARGO_INCREMENTAL="0",
    )
    env.setdefault("CARGO_BUILD_JOBS", "2")
    subprocess.run(["npm.cmd", "run", "build"], cwd=ROOT / "desktop", env=env, check=True)
    subprocess.run(
        ["cargo", "build", "--locked", "--release"],
        cwd=ROOT / "desktop/src-tauri",
        env=env,
        check=True,
    )


if __name__ == "__main__":
    build()
