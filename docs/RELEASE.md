# Releasing NaiWa Phone 0.6.0 for Windows x64

Closing the main window hides it to the system tray. The local service and MCP bridge stay available. A new approval request can restore the window. Choose **退出 NaiWa Phone** from the tray before replacing a build.

The ZIP and the installer share one payload. The Tauri host resolves the embedded interpreter, app and USB files relative to the executable. A normal launch waits for the user to discover devices and open a screen. `--demo` starts the existing four-device demo. A source launch via `desktop/launch.ps1` still defaults to that demo.

## User installation

Use a current Windows x64 system with [Microsoft Edge WebView2 Evergreen](https://developer.microsoft.com/microsoft-edge/webview2/) and .NET Framework 4.8 for setup. Install the official Evergreen Runtime first if it is missing. Some phones require the manufacturer's USB driver.

- Quit NaiWa Phone from the system tray and disconnect MCP clients using its bundled interpreter. Run the new installer directly to upgrade or repair. Setup can request a clean `kill-server` shutdown of a leftover `usb/adb.exe` from this installation. It verifies the image path and digest, the process identity, and ownership of the loopback listener and connection on port 5037. It never force-terminates a process. If ownership is uncertain or a lock remains, close the indicated client and retry. For a persistent ADB lock, restart Windows and run setup before opening the app. Leave other installations of ADB running. Older uninstallers lack this check.
- Setup verifies the payload beside `%LOCALAPPDATA%\Programs\NaiWa Phone` before switching folders. The Start shortcut and per-user uninstall entry keep the same target. The complete previous directory, including edits and extra files, stays in the adjacent `NaiWa Phone.previous-<id>` folder shown before upgrade. Review it before reclaiming disk space. Rerun setup after an interrupted switch to restore the target. Setup requires no elevation, leaves PATH unchanged and does not manage pairing data.
- The portable ZIP needs a new local folder. Keep the tree together. The app stores its private user state separately. The release does not contain a paired device, an ADB identity or an agent configuration.
- The signed Companion, when available, ships alongside the packages and inside `app/`. A locally selected package in `%LOCALAPPDATA%` has priority. The [Companion guide](COMPANION.md) covers fingerprint verification, installation and signature continuity. The APK signature does not sign the Windows executables. The Windows build has no Authenticode identity.

## Reproduce a build

Use PowerShell 7.2 or newer, Windows x64, CPython 3.13, Node 24.15.0, JDK 21 and Rust 1.100.0 with its Windows linker and resource compiler. CI uses MSVC. The GNU toolchain needs its matching MinGW utilities. The installer uses Roslyn from PowerShell and framework reference assemblies already present on Windows. No global installer SDK is required.

For a byte-for-byte setup rebuild, retain the PowerShell and Roslyn versions printed by `tools/build_setup.ps1` and the same framework references. The script selects the highest `pwsh.exe` version on `PATH` and breaks ties by absolute path. Reordering the same installations leaves the compiler selection unchanged. Upgrading the compiler can change the installer even when the ZIP is identical.

In an isolated build environment, start at the repository root. The test requirements lock targets CPython 3.13 on Windows x64. Keep the build environment outside the source tree or under `dist/`.

```powershell
python -m pip install --only-binary=:all: --require-hashes -r tools/ci-requirements.txt
npm.cmd --prefix desktop ci --ignore-scripts
python -c "from companion.release_sign import _apksig; _apksig(None, fetch=True)"
python -B -m pytest -q
python -m ruff check .
npm.cmd --prefix desktop run typecheck
npm.cmd --prefix desktop test
python tools/build_windows.py
cargo test --locked --manifest-path desktop/src-tauri/Cargo.toml -- --test-threads=1
```

Build in a clean checkout from reviewed sources. `tools/build_windows.py` builds the frontend, remaps absolute Cargo and source paths, and enables deterministic linker timestamps. Its outputs are in `desktop/src-tauri/target/release/`. GNU also requires the verified WebView2 loader beside the EXE. The default Tauri bundle setting stays disabled.

Start with a fresh `dist/phase3c/release` directory or allow the tools to create it. Run the signing step alone with the three signing variables from [the signing guide](COMPANION.md). Omit all three on an unsigned build. Keep private values out of command history and remove them from the environment before subsequent steps.

```powershell
python companion/release_sign.py --output-dir dist/phase3c/release
```

```powershell
python tools/windows_release.py --fetch
$target = ((rustc -vV | Select-String '^host: ').Line -split ' ')[1]
python tools/audit_release.py --bundle --rust-target $target --release-dir dist/phase3c/release
python tools/smoke_windows.py --release-dir dist/phase3c/release
```

The packager reads the existing reviewed unsigned APK only for signing. It never copies that APK into Windows packages. It accepts only a complete, independently verified APK and fingerprint pair in the output directory. No credentials means both Android downloads are omitted. Partial credentials, a mismatched certificate, modified payload, old output or missing notice fail the build. To reuse a separately cached apksig JAR, pass `--apksig` to signing, packaging and audit.

### Offline theme checks

After the frontend build, run `python tools/probe_themes.py` with Playwright, Pillow and Microsoft Edge available. The probe uses a dedicated demo daemon, a temporary browser profile and simulated desktop IPC. It checks rendered MCP background pixels, idle frame requests and callbacks, and writes local screenshots under `dist/rc050/themes/`. The phone benchmark still requires a connected, unlocked Android device.

### Inputs and verification

- [Runtime lock](../tools/windows_runtime.json) pins each URL, size, version, license and SHA-256. The cache is `dist/phase3c/cache/`. Only missing files are fetched with `--fetch`. Omit that flag for an offline package build after populating the cache. Mismatches stop the build. Trusted sources include the [CPython release](https://www.python.org/downloads/release/python-31316/), [Platform Tools manifest](https://github.com/microsoft/winget-pkgs/blob/master/manifests/g/Google/PlatformTools/36.0.2/Google.PlatformTools.installer.yaml), [official scrcpy assets](https://github.com/Genymobile/scrcpy/releases/tag/v5.2) and PyPI wheel metadata.
- [Desktop inventory](../tools/desktop_licenses.json) locks both Cargo graphs and frontend licenses. Re-review the sources, notices, checksums and inventory together when updating dependencies. See [third-party terms](../THIRD-PARTY-NOTICES.md). The offline gate compares the bytes of upstream members including public credits and build metadata. It scans first-party material for local paths, email addresses, credentials and Android identifiers. It checks the Android tool catalog, code patterns, claims, both skill copies and the desktop protocol. Static checks complement manual review.
- The portable payload includes `CONTENTS.sha256`. The top-level `SHA256SUMS.txt` covers every download except the checksum file itself. Audit reconstructs the entire ZIP, recompiles the installer with the same toolchain and checks its embedded archive. Reproduction assumes identical build tools, dependency locks and input EXE. No cross-compiler byte identity is assumed.
- The smoke test checks both file sets and cold-starts each host without arguments from an unrelated directory, with system Python and ADB absent from PATH. It checks the visible window, child arguments and private WebView2 profile. It then closes to the tray, lists MCP tools while hidden, launches a second time to restore the existing window and invokes Quit. Retained descendants, a stale IPC file or an uncleared profile fail the test. Installer `--extract` runs the same checked extraction without creating a shortcut or modifying the registry. Run interactive installation and removal on a disposable Windows account before final publication.
- `python -B -m pytest tests/test_windows_setup.py` compiles an isolated installer with a temporary Start folder, install root and disposable registry key. It checks upgrades, repairs, locks, rollback, interrupted swaps, owner edits and simulated pairing identities. Also run the signed-off Windows payloads in a disposable account with a tray session, an external stdio client and a reboot before retrying.
- For the README media, rebuild the frontend with `npm.cmd --prefix desktop run build`, then run `python tools/phase3b_gallery.py` with the browser-probe dependencies and Google Chrome installed. It captures the built UI with four offline demo devices and writes the Phase 3B SHA-256 manifest. Review the screenshots before updating the manifest pin in `tools/release_media.mjs`. Run `node tools/release_media.mjs <chromium-executable>` to create the cover and GIFs, then update the reviewed media digests in `tools/audit_release.py`. Add `--check` to the render command to compare outputs byte for byte. Font rasterization can vary with Windows and browser versions.

## GitHub review

[CI](../.github/workflows/ci.yml) runs without signing secrets on pull requests, branch pushes and calls from [Release](../.github/workflows/release.yml). A matching tag such as `v0.6.0` runs CI before packaging. Configure `NAIWA_APK_KEYSTORE_B64`, `NAIWA_APK_PASSWORD` and `NAIWA_APK_CERT_SHA256` only for releases with an established identity. Protect release tags. The signing step alone receives those values.

The build uploads the verified downloads as an Actions artifact. A separate job has permission to create a **draft** GitHub release. Review the checksums, certificate fingerprint, permissions and hardware results before publishing the draft manually. Never stage the cache, runtime directory, signed files or a signing identity.
