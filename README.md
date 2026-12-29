# NaiWa Phone — Let your AI work on your phone

**Local-first · Open Source · Agent-agnostic**

Connect your Android phone, choose a screen, and decide which apps your AI can use. Next time, open a saved playbook, change the search term or meeting outline, and check each result. The playbook pauses when a decision is yours.

**NaiWa uploads nothing to the cloud in local mode.** Your chosen client and its settings determine what a third-party agent or model receives. NaiWa runs on Windows and controls Android devices only.

**Try it offline**　Launch with `--demo` and choose **任务剧本 → 查找阅读资料** in Studio. No account, phone or AI client required. [Playbook format and examples](docs/PLAYBOOKS.md)

[简体中文](README_CN.md) · [Windows installation](#install-on-windows) · [Build from source](#build-from-source) · [Screenshot gallery](docs/PHASE3B_GALLERY.html)

![NaiWa Phone Studio showing four-device collaboration in dark and light themes](docs/media/hero.png)

## Install on Windows

These are the 0.5.0 filenames. Once published, open **Releases → 0.5.0 → Assets** and download `SHA256SUMS.txt` and one Windows x64 package. The app uses the Microsoft Edge WebView2 Runtime on your PC.

| Download | How to start |
| --- | --- |
| `NaiWa-Phone-0.5.0-setup.exe` | Run the per-user installer (.NET Framework 4.8), then open NaiWa Phone from Start. |
| `NaiWa-Phone-0.5.0-windows-x64.zip` | Extract the entire ZIP to a local folder. Keep its files together and double-click `naiwa-phone-desktop.exe`. |

Before opening the download, compare its SHA-256 with the matching line in the release checksum file. In PowerShell, open the download folder and run the command for your file.

```powershell
Get-FileHash .\NaiWa-Phone-0.5.0-setup.exe -Algorithm SHA256
Get-FileHash .\NaiWa-Phone-0.5.0-windows-x64.zip -Algorithm SHA256
```

Both packages include Python, its dependencies, ADB and the official `scrcpy-server-v5.2`. You don’t need to set up a development environment or change `PATH`. Launching normally opens the real-device workspace. To try four simulated phones without starting ADB, run `.\naiwa-phone-desktop.exe --demo` from the app folder.

### Mirror your first phone

1. On Android, open **Developer options** and enable **USB debugging**. Connect a data cable, unlock the phone and verify the computer fingerprint before allowing debugging.
2. Press **Alt+S** to open Studio. Click **发现设备** (Discover) or refresh the device list. Select the phone, choose **主屏** (Main display), then **查看主屏** (View). Confirm the prompt for the selected phone.
3. Click, drag or scroll in the mirror. Click a text field before typing. If video works but touch or typing fails, check **设备体检** (Device checkup) for permissions and manufacturer-specific steps.

For Android 11 and newer, you can also put both devices on the same trusted Wi-Fi network, select **无线配对** in Studio and scan the one-time QR code from Android’s **Wireless debugging** settings. See the [Android connection guide](docs/ENGINE.md) for pairing codes and Android 10–17 capability limits.

### Save a task for next time

- Open **审计回放** (Audit), select a completed task and click **保存为剧本**. In **任务剧本** (Playbooks), fill in fresh inputs, check the device, screen, apps and success criteria, then advance one step at a time. An uncertain write can only be rechecked. Import and export local JSON to move a playbook.
- Under **无线配对 → Companion**, create a passphrase-protected local identity, exchange `desktop.crt` and `phone.crt` and compare both full SHA-256 fingerprints. Enter the LAN address and port, save and connect to the encrypted main display. Screen capture and accessibility still require approval on Android.
- **MCP 配置** checks seven standard client locations. Review the proposed change for one client. On confirmation, Studio creates a `.bak` backup, writes the registration and checks the stdio handshake and tool list. Undo is available for five minutes in the same session if neither file has changed.

## Choose a starting point

The first Studio tour offers four paths. Press **Esc** to skip it and **?** in the title bar to reopen it.

| Path | First steps |
| --- | --- |
| [Free Mirroring](docs/screenshots/phase3b/25-mirror.png) | Use USB or wireless debugging. Hover over the top edge of the compact mirror for controls. Press **Alt+D** for apps and files. |
| [Local AI](docs/screenshots/phase3b/26-local.png) | Keep the real-device workspace open. In **MCP 配置**, choose one of the detected clients, review the diff and confirm backup and registration. Reload your client and call `phone_list_devices` to verify the connection. |
| [Cloud Muse](docs/screenshots/phase3b/27-cloud.png) | Use MuseLink to delegate a task to a local agent. For a direct connection, follow [Muse channel B](docs/MUSE.md) with a dedicated HTTPS endpoint and separate Bearer credential. Remote access is off by default. Never forward the Studio port. |
| [Developer CLI](docs/screenshots/phase3b/28-dev.png) | From the app folder run `.\runtime\python.exe -I -B -X utf8 .\app\run.py --help`. The [Android skill](skills/naiwa-phone/SKILL.md) covers display selection, the MCP tools and handoff. |

| Connecting and revealing mirror controls | Reviewing an action and taking over with F8 |
| :---: | :---: |
| <img src="docs/media/mirroring.gif" width="270" alt="The mirror connects, hides its toolbar and reveals the protection panel"> | <img src="docs/media/handoff.gif" width="270" alt="An agent pauses for review and the owner takes over without approving"> |

These loops show real desktop captures from the offline demo with simulated phones. [Frames 12–16 and 21–24](docs/screenshots/phase3b/SHA256SUMS.sha256) appear in order, with time to read each state. See [four agents in Studio](docs/screenshots/phase3b/20-team.png), [dark mode](docs/screenshots/phase3b/18-dark.png) and [light mode](docs/screenshots/phase3b/19-light.png).

## Who can see and act

- **Owner** — Operate your authorized USB or Companion mirror directly, including launcher widgets and custom views. Manual gestures and keystrokes do not require an Agent approval or a complete accessibility tree. Android permissions, capture restrictions and the active input connection still apply.
- **Agents** — A detected password field, payment password or PIN pad blocks every Agent and playbook action, even with a prior approval. Agents see a black image and no controls on those screens. Other guarded actions, including checkout and cross-app widgets, require a one-time approval. Recognition depends on Android's exposed screen information. Only the owner receives the video stream.
- **Takeover** — During an agent task, press **F8** with NaiWa in front or click the mirror. Takeover immediately freezes new dispatches and invalidates old leases on that phone. Actions already sent may finish. The click that triggers takeover is consumed. Only you can select **继续** (Resume). Agents must observe the phone again.
- **Review** — In the approval popup, check the device, target and action. Click **复核并允许** to allow one action. Requests expire after 30 seconds. Use `strict` for additional reviews. See [safety and privacy](docs/SAFETY.md).
- **Tray** — Closing the main window keeps the service and MCP bridge running. Click the tray icon or start the app again to reopen it. Choose **退出 NaiWa Phone** from the tray to shut down.

### Optional Companion

For custom USB inputs without an accessible editor, install Companion 0.5.0 and select **NaiWa 电脑键盘**. This option is limited to manual typing on the main display. For encrypted mirroring on a trusted LAN, pair [NaiWa Companion](docs/COMPANION.md) with your computer. It supports the main display, an optional input method, accessibility controls and file grants. You approve each screen-sharing session on the phone.

When the release includes a maintainer-signed APK, open the **USB main display**, finish any agent tasks, then choose **连接 → 一键安装 Companion**. Studio prefers an existing `%LOCALAPPDATA%\NaiWa-Companion-0.5.0.apk` over the bundled copy. Alternatively, download `NaiWa-Companion-0.5.0.apk` from the release and install it directly on Android.

Before installing a downloaded APK, verify its checksum and compare its signing certificate’s SHA-256 fingerprint against `NaiWa-Companion-0.5.0.signer-sha256.txt` and a trusted maintainer fingerprint. See the [Companion instructions](docs/COMPANION.md). An in-place upgrade needs the original signing identity. Builds without signing credentials omit the signed APK. Developers can [self-sign](companion/sign.py) the [unsigned build](companion/build/NaiWa-Companion-unsigned.apk) locally and keep using that identity for updates.

<details>
<summary>Independent app windows, file transfer and keyboard shortcuts</summary>

From the USB main display, open **应用** (Apps) and choose **独立窗口** to run an app alongside the [main display](docs/screenshots/phase25/31-native-main.png) in a [separate window](docs/screenshots/phase25/32-native-calculator.png). If a separate display fails, the command stops without retrying on the main screen. On Android 10, the separate display is view-only.

Open **文件** (Files) to transfer files in allowed folders under Download, Pictures, DCIM and Documents. Name collisions keep the original. **Alt+M** toggles the mascot strip and **Alt+K** shows shortcuts. See the [desktop guide](docs/PHASE2.md).

</details>

## Build from source

Use a Windows x64 machine with WebView2, Python 3.11+, Node.js 24 with npm, Rust with Cargo and the matching Windows linker tools. This PowerShell example runs at the repository root using Python 3.13 and an isolated environment.

```powershell
py -3.13 -m venv .\dist\source-env
$env:NAIWA_PYTHON = (Resolve-Path .\dist\source-env\Scripts\python.exe).Path
& $env:NAIWA_PYTHON -m pip install 'aiohttp>=3.12,<4' 'Pillow>=11,<14' 'tomlkit>=0.13,<1' 'cryptography>=44'
npm.cmd --prefix desktop ci --ignore-scripts
.\desktop\launch.ps1 -Release
```

The source launcher builds the frontend and native host and starts the offline demo. Add `-NoBuild` on later runs if the sources have not changed. For a real device from source, supply Platform Tools and the official server separately. With `adb` on `PATH` and the verified server in `dist`, run the [offline preflight](docs/DEVICE_AB.md#无设备预检) before connecting. Real connections temporarily copy the verified server and the project’s Android helper to the phone. The service attempts to clean them up on exit.

```powershell
.\desktop\launch.ps1 -Preflight -Server .\dist\scrcpy-server-v5.2
.\desktop\launch.ps1 -Real -Release -NoBuild -Server .\dist\scrcpy-server-v5.2
```

See [release builds and checksums](docs/RELEASE.md) for the portable ZIP and installer. The [Phase 2.5 verification notes](docs/VERIFICATION.md) document earlier runs. Offline tests do not establish hardware compatibility, frame rates or latency.

<details>
<summary>CLI and MCP walkthrough</summary>

Use the source root with the environment above. `.\naiwa.ps1` selects `NAIWA_PYTHON` or a compatible interpreter on `PATH`. In other shells use `python -I -B -X utf8 run.py`. With an installed wheel use `naiwa-phone` and omit `--source`.

```powershell
.\naiwa.ps1 --version
.\naiwa.ps1 guide pixel
.\naiwa.ps1 config codex --source
.\naiwa.ps1 serve --demo --console
```

The third command prints the registration for your current interpreter and `run.py`. Load it in a test client. Keep one shared service running. Each client starts its own `stdio` bridge and discovers the service on first use. The desktop demo runs in a private directory. For an in-process test, `stdio --demo` runs without a shared service or reviewer.

1. Call `phone_list_devices` and `phone_checkup`. Use `phone_connect({"device":"demo-1"})` for the demo. Choose the actual alias for real devices. The default isolated display uses H.264 at up to 60 fps. You can request H.265 or a 90/120 fps cap on compatible devices. Select `virtual: false` for the main display only with permission.
2. Read `phone_step({})` for up to 36 controls. Focus a text field using its current reference, then type only after verifying the focus. Send each action in its own `phone_step` call. Replace the placeholders with the current session and reference.

```json
{"action":"click","session":"<session>","target":"<ref>"}
```

```json
{"action":"text","session":"<session>","target":"Hello NaiWa"}
```

3. Check the result. `ready` means the next observation is available. Verify the intended effect separately. After `refreshing`, `unknown` or a disconnect, read again without repeating the action. On `protected`, use `phone_handoff`. Finish with `phone_close` to release only this client’s session.

For a separate real-device CLI service, close Studio first and run `.\naiwa.ps1 serve --server .\dist\scrcpy-server-v5.2 --console --block-app 'org.example.private.*'` from source. Add `--disable-tool phone_text` to disable that tool across MCP channels.

The local console accepts `status`, `approve <code>`, `deny <code>`, `takeover <device>`, `resume <device> <takeover_seq>` and `quit`. Use the sequence shown by `takeover` or the device's entry in `status.handoff_controls`. Pressing F8 again invalidates earlier resume requests. See [architecture and the 15 default tools](docs/ARCHITECTURE.md) and the [WebCodecs example](examples/webcodecs.mjs).

</details>

<details>
<summary>Client registration, rollback and reports</summary>

In Studio, choose the file and inspect the redacted preview. Save a copy, or confirm a write with a new `.bak` backup. The latest write can be rolled back for five minutes if both files are unchanged. The backup remains afterward.

| Client | CLI target | Format |
| --- | --- | --- |
| Codex | `codex` | TOML `mcp_servers` |
| Claude Code / Desktop | `claude-code`, `claude-desktop` | JSON/JSONC `mcpServers` |
| Cursor / agy | `cursor`, `agy` | JSON/JSONC `mcpServers` |
| Muse Code | `muse-code` | JSON `mcp_servers` |
| DSH | `dsh` | Cordis patches or `--format jsonc` |

The CLI reads only an explicitly selected copy. Choose a new output filename. Without `--output` the whole result goes to stdout, so keep sensitive configurations out of the terminal. Use one server name, `naiwa_phone` or the legacy alias `nova_phone`. Use `--replace` only to update an existing stdio entry’s command and arguments.

```powershell
.\naiwa.ps1 config cursor --source --input .\copy.jsonc --output .\preview.jsonc
.\naiwa.ps1 config claude-code --name nova_phone --source --output .\legacy.json
.\naiwa.ps1 config dsh --source --output .\preview.patch.yml
```

By default, the service saves minimal task logs under `tasks` in the private runtime directory. Set `--audit-dir` to choose a private folder. Use `status` to find a task, then run `.\naiwa.ps1 report $taskFile --output .\audit.html` with its file path and a new destination. [Sample report](examples/audit.html) · [Step-by-step replay](docs/screenshots/phase25/08-replay.png) · [Summary GIF](docs/screenshots/phase25/30-replay.gif)

</details>

## License

NaiWa Phone code is licensed under [Apache-2.0](LICENSE). See [NOTICE](NOTICE), [third-party notices](THIRD-PARTY-NOTICES.md) and the [upstream review](docs/UPSTREAM_SYNTHESIS.md) for dependency terms and credits. The owner supplied the [desktop logo](brand/pc_logo.png), [phone logo](brand/phone_logo.png) and [mascot reference](brand/naiwa-turnaround.jpg). These originals are excluded from the Python wheel.
