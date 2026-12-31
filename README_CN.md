# NaiWa Phone — 让你的 AI，在你的手机上工作

**本地优先 · 开源 · 自由选择 Agent**

第一次，连上 Android 手机，选好屏幕和应用。下次，在 Studio 打开保存的任务剧本，换个关键词或一份提纲，逐步核对结果。需要本人决定的地方，剧本会停下来等你。

**NaiWa 本机模式零云端上传。** 第三方 Agent 和模型的数据流向由所选客户端及其配置决定。Windows 只承载应用，NaiWa 仅操控 Android。

**先试一遍**　用 `--demo` 打开离线演示，在「任务剧本」选择「查找阅读资料」。无需账号、真机或 AI 客户端。[查看剧本格式与示例](docs/PLAYBOOKS.md)

[English](README.md) · [Windows 安装](#在-windows-上安装) · [从源码构建](#从源码构建) · [完整截图页](docs/PHASE3B_GALLERY.html)

![NaiWa Phone Studio 深浅双主题与奶蛙四机协作](docs/media/hero.png)

## 在 Windows 上安装

以下是 0.6.0 的文件名。发布后，从仓库 **Releases → 0.6.0 → Assets** 下载 `SHA256SUMS.txt` 和下面任一 Windows x64 包。应用使用电脑上的 Microsoft Edge WebView2 运行时。

| 文件 | 启动方式 |
| --- | --- |
| `NaiWa-Phone-0.6.0-setup.exe` | 运行安装程序（需 .NET Framework 4.8），为当前用户安装后，从开始菜单打开 NaiWa Phone。 |
| `NaiWa-Phone-0.6.0-windows-x64.zip` | 将整个压缩包解压到本地文件夹，保留原目录结构，双击 `naiwa-phone-desktop.exe`。 |

打开下载的文件前，先核对它的 SHA-256 是否与发布清单中对应的值一致。在下载目录打开 PowerShell，按文件名选一条命令运行。

```powershell
Get-FileHash .\NaiWa-Phone-0.6.0-setup.exe -Algorithm SHA256
Get-FileHash .\NaiWa-Phone-0.6.0-windows-x64.zip -Algorithm SHA256
```

两种包均含 Python、所需依赖、ADB 和官方 `scrcpy-server-v5.2`，无需另配开发环境或修改 `PATH`。默认打开真机工作台。想先试用四台模拟手机，可在应用目录运行 `.\naiwa-phone-desktop.exe --demo`，不启动 ADB。

### 第一次投屏

1. 在 Android 的「开发者选项」里打开「USB 调试」，用数据线连接电脑。解锁手机，核对电脑指纹后允许调试。
2. 按 **Alt+S** 展开 Studio，点「发现设备」或刷新设备列表。选中手机，点「主屏」和「查看主屏」，核对设备后确认。
3. 在镜像上直接点按、拖动或滚动。先点输入框，再用键盘打字。有画面却点不动或无法输入时，打开「设备体检」，按手机品牌查看授权步骤。

Android 11 及以上还可把手机和电脑连到同一可信 Wi-Fi，在 Studio 选择「无线配对」，用手机「无线调试」扫描一次性二维码。配对码和 Android 10–17 的分级能力见 [Android 连接指南](docs/ENGINE.md)。

### 把任务留给下一次

- 在「审计回放」中选择已完成的任务，点「保存为剧本」。在「任务剧本」填写参数，确认当前设备、屏幕、应用和每步判据后逐步执行。原输入需重新填写，执行结果不明时只重新核验。可导入或导出本地 JSON。
- 在「无线配对 → Companion」生成受口令保护的本机证书，交换 `desktop.crt` 与 `phone.crt`，逐位核对两组 SHA-256 指纹。填写局域网地址和端口，保存后连接加密主屏。录屏和无障碍仍需在手机上授权。
- 在「MCP 配置」查看本机检测结果。确认单个客户端的变更后，Studio 创建 `.bak` 备份并验证 stdio 握手和工具清单。可在本次会话写入后 5 分钟内撤销，原文件或备份发生变化时停止恢复。

## 选择上手方式

首次进入 Studio 时可选择四条引导路线。按 **Esc** 跳过，点标题栏的 **?** 可重新打开。

| 路线 | 第一步 |
| --- | --- |
| [免费投屏](docs/screenshots/phase3b/25-mirror.png) | 选 USB 或无线调试。鼠标移近悬浮机身顶边即可唤出控制胶囊。按 **Alt+D** 打开应用和文件抽屉。 |
| [本机 AI](docs/screenshots/phase3b/26-local.png) | 保持真机工作台运行。进入「MCP 配置」，在七个默认位置的检测结果中选择一个客户端，核对差异后确认备份并接入。重载客户端，用 `phone_list_devices` 核对连接。 |
| [云端 Muse](docs/screenshots/phase3b/27-cloud.png) | 通过 MuseLink 派单给本机 Agent。需要云端直连时，按 [Muse 通道 B](docs/MUSE.md) 配置专用 HTTPS 入口和独立 Bearer 凭据。远程入口默认关闭，切勿转发工作台端口。 |
| [开发者 CLI](docs/screenshots/phase3b/28-dev.png) | 在应用目录运行 `.\runtime\python.exe -I -B -X utf8 .\app\run.py --help`。选屏、MCP 工具和接管见 [Android 技能](skills/naiwa-phone/SKILL.md)。 |

| 从连接到唤出镜像工具 | 复核操作时按 F8 接管 |
| :---: | :---: |
| <img src="docs/media/mirroring.gif" width="270" alt="镜像连接后自动收起工具栏，悬停后可查看保护说明"> | <img src="docs/media/handoff.gif" width="270" alt="Agent 等待复核，机主未提交审批便接管手机"> |

两段动图均取自桌面端离线演示的实际截图，画面使用模拟手机。按[原图 12–16 和 21–24](docs/screenshots/phase3b/SHA256SUMS.sha256) 的顺序播放，停留时间便于阅读。另见[四机协作](docs/screenshots/phase3b/20-team.png)、[曜石深色](docs/screenshots/phase3b/18-dark.png)和[纯白浅色](docs/screenshots/phase3b/19-light.png)。

## 谁能看，谁能操作

- **机主**可以直接操作已授权的 USB 或 Companion 主屏。手势和键入无需 Agent 审批或完整无障碍树，支持桌面小组件和自定义视图。Android 的录屏限制、系统授权和当前输入连接仍然生效。
- **Agent** 和剧本在识别到密码框、支付密码或 PIN 键盘时仅收到黑屏和空控件，已批准的动作也不能在这些页面执行。其他受保护操作、支付确认页和跨应用组件需机主单次确认。识别依赖系统提供的页面信息。原始视频仅供机主查看。
- **接管**时，在 NaiWa 前台按 **F8** 或点击正在执行任务的镜像。接管会立即冻结新派发并作废旧租约，已发往手机的动作仍可能完成。触发接管的那次点击不会发往手机。只有机主可以点「继续」，恢复后 Agent 必须重新观察。
- **逐次复核**时核对设备、应用和动作，点击「复核并允许」立即放行一次。默认 30 秒过期。可在「偏好设置」开启 `strict` 增加复核范围，详见[安全与隐私](docs/SAFETY.md)。
- **托盘常驻**时本地服务和 MCP 桥保持运行。关闭主窗后，点击托盘图标或再次启动即可恢复。要完全退出，请右键托盘图标，选择「退出 NaiWa Phone」。

### 可选的 Companion

USB 主屏上的自定义输入框若无法提供标准编辑节点，请安装 Companion 0.6.0 并切换到「NaiWa 电脑键盘」。此功能仅供机主手动输入。要在可信局域网内加密投屏，可将 [NaiWa Companion](docs/COMPANION.md) 与电脑配对。它支持主屏、可选输入法、无障碍操控和文件授权。每次共享屏幕都由机主在手机上确认。

发布包附带维护者签名版时，连接 **USB 主屏**，结束占用该手机的 Agent 任务，再点「连接 → 一键安装 Companion」。若本机已有 `%LOCALAPPDATA%\NaiWa-Companion-0.6.0.apk`，Studio 会优先使用该文件。也可从发布页下载 `NaiWa-Companion-0.6.0.apk`，直接在 Android 上安装。

安装下载的 APK 前，按 [Companion 说明](docs/COMPANION.md) 核对文件摘要，再将签名证书的 SHA-256 与 `NaiWa-Companion-0.6.0.signer-sha256.txt` 及可信渠道取得的维护者指纹比对。原位升级须沿用原签名身份。未配置签名凭据的构建不含签名 APK。开发者可以用[本地自签工具](companion/sign.py)签署[未签名包](companion/build/NaiWa-Companion-unsigned.apk)，升级时保留同一签名身份。

<details>
<summary>独立应用窗口、文件传输与快捷键</summary>

从 USB 主屏打开「应用」，选择「独立窗口」，让[原主屏](docs/screenshots/phase25/31-native-main.png)和[计算器副窗](docs/screenshots/phase25/32-native-calculator.png)并排显示。独立屏启动失败时停止请求，不会改发到主屏。Android 10 的独立屏仅支持观看。

在「文件」页可访问 Download、Pictures、DCIM、Documents 下允许的目录，遇到同名文件时保留原件。按 **Alt+M** 切换奶蛙浮条，按 **Alt+K** 查看快捷键。详见[桌面使用说明](docs/PHASE2.md)。

</details>

## 从源码构建

准备 Windows x64、WebView2、Python 3.11 及以上、Node.js 24 和 npm、Rust 和 Cargo，以及与工具链匹配的 Windows 链接工具。下面以 Python 3.13 为例，在仓库根目录打开 PowerShell，创建隔离环境。

```powershell
py -3.13 -m venv .\dist\source-env
$env:NAIWA_PYTHON = (Resolve-Path .\dist\source-env\Scripts\python.exe).Path
& $env:NAIWA_PYTHON -m pip install 'aiohttp>=3.12,<4' 'Pillow>=11,<14' 'tomlkit>=0.13,<1' 'cryptography>=44'
npm.cmd --prefix desktop ci --ignore-scripts
.\desktop\launch.ps1 -Release
```

源码启动脚本构建前端和原生宿主，然后打开离线演示。源码未变动时，再次启动可加 `-NoBuild`。从源码连接真机需另备 Platform Tools 和官方服务文件。确保 `PATH` 可找到 `adb`，将已核验的服务文件放到 `dist` 目录，连接前先做[离线预检](docs/DEVICE_AB.md#无设备预检)。实机连接会临时传入已核验的服务端和本项目的 Android 辅助程序，退出时尝试清理。

```powershell
.\desktop\launch.ps1 -Preflight -Server .\dist\scrcpy-server-v5.2
.\desktop\launch.ps1 -Real -Release -NoBuild -Server .\dist\scrcpy-server-v5.2
```

便携包和安装程序的构建方法见[发布与校验](docs/RELEASE.md)。[Phase 2.5 验证记录](docs/VERIFICATION.md)保留了早期测试结果。离线测试无法证明实机兼容性、硬件帧率和延迟。

<details>
<summary>命令行与 MCP 练习</summary>

沿用上面的环境，在源码根目录运行。`.\naiwa.ps1` 使用 `NAIWA_PYTHON` 或 `PATH` 中符合要求的解释器。其他终端可改用 `python -I -B -X utf8 run.py`。已安装 wheel 时改用 `naiwa-phone`，并去掉 `--source`。

```powershell
.\naiwa.ps1 --version
.\naiwa.ps1 guide pixel
.\naiwa.ps1 config codex --source
.\naiwa.ps1 serve --demo --console
```

第三条命令打印当前解释器和 `run.py` 的注册片段。将它加载到测试客户端。只需运行一个共享服务，每个客户端启动自己的 `stdio` 桥接进程，首次使用时发现服务。桌面离线演示使用隔离的运行目录。也可用 `stdio --demo` 单独在进程内演示，不启动共享服务或设置审批人。

1. 用 `phone_list_devices` 和 `phone_checkup` 查看设备和能力。演示设备用 `phone_connect({"device":"demo-1"})`，真机用实际别名。默认独立屏、H.264、60 fps 上限。支持的设备可选 H.265 或 90/120 fps 上限。取得机主许可后才可用 `virtual: false` 选择主屏。
2. 用 `phone_step({})` 读取至多 36 个控件。用当前引用点按输入框，确认焦点后再输入。每条动作分别调用一次 `phone_step`，占位符替换为本次会话和控件引用。

```json
{"action":"click","session":"<session>","target":"<ref>"}
```

```json
{"action":"text","session":"<session>","target":"Hello NaiWa"}
```

3. 核对结果。`ready` 表示已观察到下一步可用的界面，仍需单独确认目标是否达成。遇到 `refreshing`、`unknown` 或断线时先重新读取，不重放操作。遇到 `protected` 时用 `phone_handoff` 交还本人。结束时调用 `phone_close`，仅释放当前客户端会话。

单独从命令行启动真机服务时，先退出 Studio，在源码目录运行 `.\naiwa.ps1 serve --server .\dist\scrcpy-server-v5.2 --console --block-app 'org.example.private.*'`。可加 `--disable-tool phone_text` 在所有 MCP 通道停用该工具。

本地终端支持 `status`、`approve <code>`、`deny <code>`、`takeover <device>`、`resume <device> <takeover_seq>` 和 `quit`。恢复时使用接管回执或 `status.handoff_controls` 中该设备的序号。再次按 F8 会使先前的恢复请求失效。另见[架构与默认 15 个工具](docs/ARCHITECTURE.md)和 [WebCodecs 示例](examples/webcodecs.mjs)。

</details>

<details>
<summary>客户端注册、回滚与报告</summary>

在 Studio 选择目标文件，查看脱敏预览。可另存副本，或确认创建新的 `.bak` 备份并写入。原文件和备份未变动时，最近一次写入可在 5 分钟内回滚，之后仍保留备份。

| 客户端 | CLI 参数 | 格式 |
| --- | --- | --- |
| Codex | `codex` | TOML `mcp_servers` |
| Claude Code / Desktop | `claude-code`、`claude-desktop` | JSON/JSONC `mcpServers` |
| Cursor / agy | `cursor`、`agy` | JSON/JSONC `mcpServers` |
| Muse Code | `muse-code` | JSON `mcp_servers` |
| DSH | `dsh` | Cordis 补丁或 `--format jsonc` |

CLI 只读取明确指定的副本。选择新的输出文件名。不指定 `--output` 时会把完整结果打印到标准输出，含私密信息的配置请勿直接打印。注册名在 `naiwa_phone` 和兼容名 `nova_phone` 中选一个。`--replace` 仅允许更新已有 stdio 条目的命令与参数。

```powershell
.\naiwa.ps1 config cursor --source --input .\copy.jsonc --output .\preview.jsonc
.\naiwa.ps1 config claude-code --name nova_phone --source --output .\legacy.json
.\naiwa.ps1 config dsh --source --output .\preview.patch.yml
```

服务默认将精简的任务日志保存在私有运行目录的 `tasks` 子目录。用 `--audit-dir` 指定其他私有目录。通过 `status` 找到任务，填入文件路径后运行 `.\naiwa.ps1 report $taskFile --output .\audit.html`，目标须为新文件。[报告样例](examples/audit.html) · [逐步回放](docs/screenshots/phase25/08-replay.png) · [摘要 GIF](docs/screenshots/phase25/30-replay.gif)

</details>

## 许可

NaiWa Phone 代码按 [Apache-2.0](LICENSE) 发布。依赖许可与致谢见 [NOTICE](NOTICE)、[第三方说明](THIRD-PARTY-NOTICES.md)和[上游调研](docs/UPSTREAM_SYNTHESIS.md)。项目所有者提供了[桌面标志](brand/pc_logo.png)、[手机标志](brand/phone_logo.png)与[奶蛙造型参考](brand/naiwa-turnaround.jpg)，原图均未随 Python wheel 分发。
