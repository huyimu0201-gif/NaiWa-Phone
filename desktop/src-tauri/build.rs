// SPDX-License-Identifier: Apache-2.0
use std::{env, path::PathBuf};

fn main() {
    // tauri.conf.json points at the owner's original multi-resolution PNG-in-ICO
    // file. Keep the artifact and the tray on the same application resource.
    println!("cargo:rerun-if-changed=icons");
    if env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("windows") {
        // MinGW often lives outside PATH when Cargo is configured with an absolute linker.
        // Let the resource compiler use the matching, already installed toolchain.
        if env::var("CARGO_CFG_TARGET_ENV").as_deref() == Ok("gnu") {
            if let Some(bin) = env::var_os("RUSTC_LINKER")
                .map(PathBuf::from)
                .and_then(|linker| linker.parent().map(PathBuf::from))
                .filter(|bin| bin.is_absolute() && bin.join("windres.exe").is_file())
            {
                let path = env::var_os("PATH").unwrap_or_default();
                let entries = std::iter::once(bin).chain(env::split_paths(&path));
                env::set_var(
                    "PATH",
                    env::join_paths(entries).expect("invalid toolchain path"),
                );
            }
        }
    }
    tauri_build::build();
}
