# Phase 2.5 桌面验收

2026-12-26，Windows x64。当前源码、桌面和 wheel 沿用版本号 `0.2.0`，Companion 为 `0.2.5`，按下方散列核对构建。离线演示可用 `.\desktop\launch.ps1 -Release -NoBuild` 打开。查看[高清图册](PHASE25_GALLERY.html)、[性能对照](PHASE25_PERFORMANCE.html)、[使用指南](PHASE2.md)、[架构和权限边界](ARCHITECTURE.md)、[分轮数据和命令输出](PHASE25_EVIDENCE.md)。

本次使用合成画面、本机回环服务及临时文件。原生集成与正式资源对照使用隔离的 WebView2 配置。早期未能确认进程归属的预跑不计入。**没有连接或操作实体设备，没有改动真实 MCP 配置、系统快捷方式或只读参照库。** 这里的“前后”指同一工作区本轮改动前后的 NaiWa，旧应用的历史数据只见[体验报告](AB_EXPERIENCE_REPORT.md)。实际手机须按[单机串行 A/B 表](DEVICE_AB.md)另测。

## 可核对的操作结果

| 范围 | 离线复验结果 | 画面 |
|---|---|---|
| 个人操控与接管 | 空闲单击、输入法提交、滚轮、拖动各命中一次。协作中触发接管的点击未派发，下一击命中一次，未暂停别的设备。恢复、失焦、断线、换代均未补发 | [空闲](screenshots/phase25/01-compact.png) · [本设备交接](screenshots/phase25/06-handoff.png) · [恢复](screenshots/phase25/07-resumed.png) |
| 应用与窗口 | 当前屏切 Reader，解码后画面确实改变。原生两扇 HWND 同时显示 Notes 与计算器。副窗输入 7，最小化、恢复、关闭，主窗视频流保持不变。跨屏误批被拒。应用名来自系统启动器标签 | [应用抽屉](screenshots/phase25/02-drawer.png) · [Reader](screenshots/phase25/28-reader.png) · [主窗](screenshots/phase25/31-native-main.png) · [副窗](screenshots/phase25/32-native-calculator.png) |
| 配对与无线 | 10 轮生成、取消，每轮再观察 5.1 秒，新增轮询、二维码和倒计时均为 0。另测生成中取消、重开、切页、隐藏。停止无线有独立确认，路由不符时原镜像保留 | [无线配对演示](screenshots/phase25/11-wireless.png) · [连接](screenshots/phase25/18-connection.png) |
| 审批 | 初始 `payments-only`，可切换 `strict`。超时 30 秒。两种模式均保留密码和支付隐私拦截。可选视觉插件另需复核。拒绝一击生效，任务、提示、历史和 HTML 同为“已拒绝”。允许需在应用内核对，可见目标失配时禁止放行 | [审批](screenshots/phase25/05-approval.png) · [一击拒绝](screenshots/phase25/24-denied.png) · [失配](screenshots/phase25/29-stale-review.png) · [暗色报告](screenshots/phase25/09-audit.png) |
| 文件与中文 | 4 个白名单根、子目录、多项拖入、拖出暂存、提前松开、授权撤销、拒绝覆盖均已覆盖。模拟 ADB 和本地双向 TLS 复核目录协议。Windows Shell 测试在拖出返回后读取两份中文文件，同名原件保留。中文、表情、反向选区、焦点与不确定提交有单独用例 | [文件页](screenshots/phase25/17-transfer.png) · [输入体检](screenshots/phase25/10-checkup.png) |
| 审计与 MCP | Worker 导出 720×400 操作摘要 GIF，16 个不同帧。导出不取镜像像素。六种客户端预览、取消、另存、确认、备份与回滚仅在临时副本运行，BOM 和 CRLF 逐字节恢复 | [时间线](screenshots/phase25/08-replay.png) · [复盘 GIF](screenshots/phase25/30-replay.gif) · [配置预览](screenshots/phase25/12-config.png) |
| 布局与动效 | 1320×852 下两侧各留 8 px，三栏 240 / 704 / 360 px。左栏收成 56 px，右栏 300–400 px，可拖动、键盘调整、双击重置、重载恢复。310×506 仍可见连接按钮。空闲无宠物遮挡，减少动画时四枚状态标识保留，运行中动画为 0 | [Studio](screenshots/phase25/03-studio.png) · [原生工作台](screenshots/phase25/33-native-studio.png) · [四宠 3×](screenshots/phase25/22-dock-3x.png) · [窄窗](screenshots/phase25/13-narrow.png) |

[全部 32 张 PNG 和 1 份 GIF 的摘要](screenshots/phase25/SHA256SUMS.sha256)对应本次保留的特定运行。计时、任务和动效相位会改变后续截图。演示二维码没有配对能力。原生截图只从测试程序拥有的单个窗口获取，不拼接桌面。

## 验证环境与边界

- 浏览器和原生端均经实际守护程序。Playwright 的宿主只模拟原生窗口、选择器和系统拖放。WebView2 使用测试特性启动的 Tauri 进程、密闭 IPC 和独立临时配置。Release 另用窗口探针取样。原生用例检查了应用布局与前 12 个动画回调的背景覆盖，无法据此断言所有显卡和显示器在每次物理刷帧中都没有闪烁。
- 目录每项 1 B–256 MiB。发送和另存采用无覆盖发布。外部拖出按独立编号命名，最终目录和同名处理仍受接收应用控制。Android 11 起，[系统文件选择器限制下载根目录授权](https://developer.android.com/about/versions/11/privacy/storage#document-access-restrictions)，增强轨只列本应用创建的下载项、明确授权的子目录或单文件。单文件兼容通道上限 32 MiB、90 秒。
- 还需实机验证 OEM 独立屏、本地应用标签、真实无线调试与停止、录屏、IME、系统目录授权、实际文件管理器拖放和延迟。测试版投屏仅使用本地合成视频，平均绘制速度与传输计数不能替代手机采集帧率、真实触摸反馈或显示器出光时间。

## 已完成的实测数据

仅计 6 组完整的 NaiWa 改动前后对照。第 7 组按要求中止，未补测。每种状态预热 30 秒、测量 30 秒，表中为各轮均值的中位数。详见[分轮记录](PHASE25_EVIDENCE.md#release-驻留测量)。

| 窗口 | 私有工作集 MiB | 工作集之和 MiB | 私有提交 MiB | 整机 CPU % |
| --- | --- | --- | --- | --- |
| 前台 | 92.59 → 136.72 | 342.52 → 532.59 | 468.68 → 443.66 | 1.6542 → 1.3683 |
| 最小化 | 64.26 → 25.90 | 315.29 → 107.32 | 499.04 → 474.20 | 0.0316 → 0.0130 |
| 恢复 | 70.03 → 82.73 | 266.19 → 284.82 | 463.89 → 444.69 | 1.4046 → 1.3644 |

最小化私有驻留在 6 组中有 5 组下降，CPU 在 6 组中均下降。前台和恢复后的私有驻留中位数上升，前台逐对差中位数为 +49.54 MiB。三种状态的私有提交量中位数均下降。系统可用内存波动明显，前台工作集目标尚未达到。数据截止第 6 组。

原生 WebView2 的 Compact 和四路 Studio 分别连续 30 秒测得 60.00 fps。Chrome 各版 21 段共 75,603 次画布提交，分段中位数 59.998 → 59.996 fps，两版传输丢弃、帧替换和重同步均为 0。本轮提交间隔 P95 为 17.3–17.9 ms。单独的长帧观测出现一次 683 ms 间隔，不能保证每次刷新都连续。首次高清点击至像素变化 P50 为 43.0 → 30.8 ms，三组 HTTP 回执 P50 增加 0.29–0.68 ms。

## 本轮构建核验

收尾时核对三项构建均晚于对应源码，摘要与构建日志一致，无需重编。

| 项目 | 结果 |
|---|---|
| Python 3.13.9 | `pytest -q -W error` 934 通过。Ruff 检查和格式检查通过 |
| React 18 / TS | 类型检查通过，Node 测试 41 通过。生产构建 JS 374.0 KiB、CSS 37.0 KiB、独立 Worker 12.4 KiB |
| Rust Windows GNU | fmt、check、Clippy 全目标及 WebView 特性通过。单测 51 通过，原生集成另 1 项通过。优化构建通过，EXE 10 层图标均匹配 |
| Android | 免装辅助 JAR 和未签名 APK 均逐字节复建。临时 APK v3 签名、同身份升级、错误口令拒绝通过。正式身份须由机主按[签名说明](COMPANION.md#本人离线签名)在仓外创建 |
| 依赖 | `motion@15.0.3` 与 `gifenc@1.0.3` 精确锁定，含传递依赖共 5 份新增 MIT 包的 SHA-512 与官方分发一致。未引入其他运行时动效库。[NOTICE](../NOTICE) 记录实际分发的依赖与只作设计参考的库 |
| 离线媒体 | 20 段合成源各 180 帧，无 B 帧，无解码积压。H.264 和 HEVC 各 121 个访问单元的 60 fps 回环均绘制 121 帧。120 fps 输入测试验证 121 帧解码和显示端限速 |
| wheel | 76 个源文件/许可条目和 5 个元数据文件，重复构建相同。解包后 3 个入口、MCP 握手、15 个工具、两种演示编码、预览和关闭通过 |
| USB 免装依赖 | 432 种组合、26 个参数和 7 个控制编号与 5.2 源码一致。默认找到的服务文件摘要不符，明确指定的 5.2 文件已核验。[无设备预检](DEVICE_AB.md#无设备预检)仅访问本地文件 |
| 窗口与样式 | 连续展开与收回 22 轮，264/264 次扩窗回调底色覆盖。一个画布、一张视频票、一个订阅者，空闲动画数为 0。125%、150%、175%、200% 的源坐标一致，按住期间缩放没有误发手势。构建后样式检查通过 |
| 发布扫描 | 主机和设备标识、保密材料等规则检出 0 项，许可冲突 0 项，38 条桌面命令的协议冲突 0 项。详见[完整输出](PHASE25_EVIDENCE.md#发布检查) |

| 当前文件 | 字节 | SHA-256 |
|---|---:|---|
| `desktop/src-tauri/target/release/naiwa-phone-desktop.exe` | 7556608 | `f7dea798940376da3e040b2960178e4c487a843dbe4dcdf822db2a24cb0ef954` |
| `companion/build/NaiWa-Companion-unsigned.apk` | 365405 | `08a014619e77d37cf40061373df24fbf791adecdc13d5d8961b43f6686500667` |
| `dist/naiwa_phone-0.2.0-py3-none-any.whl` | 9561521 | `95ddf81e58dbb2947f3e1d6290c17a76dd1e7c7e3c1d2016a50640947b0047ea` |
| `naiwa/data/naiwa-access.jar` | 17186 | `ca89bac4ae3f11c387007f2d8c61f1caa9508a7be0120de95cf24ac252583947` |

---

# Phase 2 历史桌面验收

> 下列为改动前的存档，保留原版指标、截图索引和当时的复验命令。当前门禁、产物和操作方式以上方 Phase 2.5 为准。

2026-12-26 在 Windows x64 本机执行。以下为 `0.2.0` 的验收记录。文末另列 Phase 1 历史基线。

**打开演示**　在已还原依赖的源码根目录执行

```powershell
.\desktop\launch.ps1
```

本次工作区有最新 Release，可直接运行 `.\desktop\launch.ps1 -Release -NoBuild`。首次打开是贴右侧的 Compact。按 `Alt+S`，点“多机协作”，再收回即可看到四宠各自工作。使用方法、依赖、快捷键和经授权后进行真机 A/B 的办法见[桌面指南](PHASE2.md)。[原始输出节选](PHASE2_EVIDENCE.md)包含本轮命令输出、计数器、耗时和构建校验。

![Chromium 300% 下的四个工作角色](screenshots/phase2/22-dock-3x.png)

## 范围与环境

- Python 3.13.9，aiohttp 3.13.2，Pillow 13.0.0，tomlkit 0.13.3，pytest 8.4.2，Ruff 0.12.0。离线媒体复核另用 Python 3.10、PyAV 17.1.0、NumPy 2.2.6。Node.js 24.15.0，React 18.3.1，TypeScript 5.9.3，esbuild 0.28.2。Cargo 与 rustc 1.100.0，目标 `x86_64-pc-windows-gnu`。
- Playwright 1.64.1 在 Chrome 159.0.8154.113 的临时浏览器上下文中加载生产包。测试宿主通过主框架专用 binding 转发受限操作。实际启动 `run.py serve --demo --demo-count 4 --demo-motion --no-console --port 0 --runtime-dir <临时目录> --parent-stdin`，即 `naiwa-phone serve --demo` 的源码入口及演示选项。控制、租约、审批、单次视频票、NWV1 和独立 MCP HTTP 会话均经过真实守护进程。页面没有服务令牌。浏览器中的原生文件选择、窗口操作由测试宿主模拟。
- 单独运行 Tauri 原生 Windows 测试，使用临时 WebView2 配置、真实窗口、原生 IPC、托管子进程和系统托盘。测试模块只在 `cfg(test)` 和 `webview-test` 特性同时成立时编译。真实鼠标操作原生确认框、系统剪贴板和跨进程拖放未在日常桌面执行，相关边界由宿主测试和临时副本验证。
- 四个 1254×1254 透明角色分别生成，三视图只提供外观参考。原始 PNG 的来源信息标注 `gpt-image`，生成接口不提供 `Image2` 具体版本的选择或核验。紫白小龙的角、翼膜、翼骨、背鳍与尾棘保留珠光层次，只有眼圈保留绿色。与另外三宠共用玻璃浮条、状态徽章和减少动画设置。其他三宠原图及部署纹理的 SHA-256 保持不变。应用图标只使用原版自有资源。
- 未向实体设备发送命令，未动真实客户端配置、桌面快捷方式或系统安装。四台演示设备和配对页面只使用合成数据。对照参考目录保持只读。未运行旧桌面程序或真机 A/B，不依据回环结果推断厂商兼容性、屏幕扫描输出或真实设备端到端延迟。

### Codex 紫白小龙

[高清角色](../brand/pets/dragon.png)采用与同伴一致的柔光、腮红和暖棕指尖。用[珠光 SVG](../desktop/pets/dragon-pearl.svg)分别描绘左右翼、龙角、背鳍和尾棘的渐变，和透明角色同步变换。浏览器在 1254×1254 下逐像素比对，SVG 的 96,270 个有效像素全部落在角色内（矢量层 alpha 大于 4，原画 alpha 不低于 240）。2 倍和 3 倍浮条上同时检查了原画与矢量层的坐标、尺寸和动画。工作时上浮并闪光，审批时轻摇提示，完成时弹起，出错时摇头。减少动画时只保留静态表情与徽章。

运行 `node desktop/export-dragon.mjs` 可生成独立的 `dist/dragon-naiwa.svg`，其中内嵌完整透明原画和 15 条矢量路径，已在 Chrome 离线验证。桌面端使用 256×256 纹理及单独的矢量高光，状态图标由 [Pets.tsx](../desktop/src/Pets.tsx) 绘制。

## 操作与截图索引

[截图摘要清单](screenshots/phase2/SHA256SUMS.sha256)记录 27 张原始 PNG，包括 26 张浏览器截图和 1 张 [Windows Release 实窗](screenshots/phase2/27-native-compact.png)。除标注的 3 倍局部图外，浏览器证据使用 2 倍像素密度，视口以 CSS 像素计。每张浏览器截图前等待本地图标和角色纹理解码，检查页面、浮条、按钮组、面板及对话框横向溢出。小窗口允许内容在面板内纵向滚动。

| 验收项 | 实测路径及证据 |
| --- | --- |
| 悬浮机身 | [默认态](screenshots/phase2/01-compact.png)、[右缘滑入](screenshots/phase2/02-drawer.png)、[快捷键](screenshots/phase2/20-shortcuts.png)、[胶囊收回](screenshots/phase2/14-idle.png) |
| 四宠 | [活动浮条](screenshots/phase2/21-compact-team.png)、[3 倍局部图](screenshots/phase2/22-dock-3x.png)、[高清回环](screenshots/phase2/26-hd-handset.png)、[偏好设置](screenshots/phase2/23-pet-settings.png)。待机、减号、`Alt+M`、减少动画都不改变画布范围 |
| 尺寸 | [310×506 抽屉](screenshots/phase2/13-narrow.png)、[四宠窄窗](screenshots/phase2/19-narrow-team.png)、[900×600 工作台](screenshots/phase2/04-small.png)。对额外模拟的横向容器断言黑边点击不会发送输入 |
| 多设备 | [1320×852 Studio](screenshots/phase2/03-studio.png) 中同时出现四台设备、六项体检和四条真实演示任务。切换 Studio 沿用同一 canvas 和订阅，其他泳道只读状态 |
| 决策与接力 | [请求](screenshots/phase2/05-approval.png)、[拒绝后的错误状态](screenshots/phase2/24-denied.png)、下一次请求单独批准、[交接](screenshots/phase2/06-handoff.png)、[恢复](screenshots/phase2/07-resumed.png)、[完成提示](screenshots/phase2/25-team-done.png) |
| MCP 客户端 | 单独连接本地 MCP HTTP，[审批阻塞](screenshots/phase2/15-compact-approval.png)至拒绝，下一次接管撤销待决操作。`phone_handoff` 后在[本机恢复](screenshots/phase2/16-compact-handoff.png)，旧租约不可复用 |
| 接入和文件 | [六项体检与分品牌指引](screenshots/phase2/10-checkup.png)、[二维码](screenshots/phase2/11-wireless.png)及六位样码配对、[镜像设置](screenshots/phase2/18-connection.png)、[单文件授权](screenshots/phase2/17-transfer.png) |
| 配置 | [六端预览](screenshots/phase2/12-config.png)覆盖 Codex、Claude Code、Claude Desktop、Cursor、DSH、agy。更改选项令旧结果失效，临时配置副本保留 BOM、CRLF 及其他服务，另存新文件 |
| 回放 | [时间线](screenshots/phase2/08-replay.png)播放、暂停、选步及[沙箱 HTML](screenshots/phase2/09-audit.png)。断言内嵌报告不授予脚本权限，无外链、脚本、图片和嵌套框架 |

## 本轮门禁和产物

| 范围 | 本机结果 |
| --- | --- |
| 前端 | `tsc --noEmit`、9 项 Node 测试、生产构建与四张透明纹理复核通过。生产 JS 229.3 KiB，CSS 35.7 KiB。没有运行时远程素材 |
| Tauri | Rustfmt、Cargo check、Clippy、23 项单元测试、单独的 WebView2 测试和 Debug / Release 构建通过。工具链诊断见下文 |
| 底座 | `pytest -q -W error` 通过 634 项，Ruff 检查无告警，格式检查通过 82 个文件。包含窄接口、连接撤销、租约、接管、配置副本、无线配对及发布校验 |
| Playwright | 26 张截图，所检区域无横向溢出。含浏览器上下文销毁过程，控制台错误和页面错误均为 0。六段稳态与另一次浮条切换对照见下文 |
| 原生品牌 | PC 原图 1504×1504。ICO 的 16、20、24、32、40、48、64、96、128、256 像素层与原版生成结果逐字节相同。EXE 只有一组图标，十层全部匹配。前端和托盘沿用 PC 资源 |
| Android | 1492×1492 手机标志的五档启动图标和五档自适应前景逐像素验证。AAPT2 确认 `icon`、`roundIcon` 和自适应图层，临时 v3 签名验证通过。交付保留未签名 APK，未安装 |
| Python wheel | 两次构建逐字节一致，59 个源文件或许可条目、5 个元数据文件。临时解包后验证三个入口、MCP 握手、15 个工具、两种视频编码、JPEG 和关闭流程 |
| 发布审计 | 237 个纳入交付的文件、148 个带许可标记的源文件。29 个命令与 NWV1 契约一致，协议冲突为 0。扫描 10 个前端文件、EXE、APK、wheel、27 张截图和 222 个目标平台 Rust 包许可表达式，未检出隐私泄漏或许可声明冲突 |
| 只读参考比对 | 7 个排除复用的参考库，共 32,868 个源文件、206,542,067 字节。比对完整文件及本仓 18,753 个代码片段，相同项为 0 |

下列产物位于本次构建工作区。桌面 EXE 包含前端，运行仍需 Python 服务和 WebView2，建议从启动脚本打开。

| 相对路径 | 字节数 | 本轮 SHA-256 |
| --- | ---: | --- |
| `desktop/src-tauri/target/release/naiwa-phone-desktop.exe` | 7,287,808 | `687d41b8066328b2321043e60ef88506e6505499446128b76faef585f46dc24e` |
| `companion/build/NaiWa-Companion-unsigned.apk` | 333,105 | `fc39271fa4a42c401135bf6a8052a4a8a4e7d4021c177e329ea126f988c1c979` |
| `dist/naiwa_phone-0.2.0-py3-none-any.whl` | 5,016,874 | `4225a884c7de5382836b2e7729bfd3307727527cce7ad4f4d19d68563adb5eec` |

## 视频、输入和空闲开销

WebCodecs 使用 `prefer-hardware` 和 `optimizeForLatency`。本轮 Chrome DevTools Media 事件报告 `D3D11VideoDecoder` 和 `kIsPlatformVideoDecoder=true`。后者是浏览器实测，不能据此断言其他显卡、驱动、所有 WebView2 或 HEVC 安装都具有同样支持。视频画布在解码器输出时直接绘制，`finally` 关闭每个 `VideoFrame`。浏览器运行时使用打包的本地图片，四个 256×256 RGBA 纹理解码像素共 1 MiB，实际进程还包括其他内存。

下表列出发布截图所在轮次。每段持续约 8 秒，每段 480 至 481 次解码、绘制和回收，峰值解码队列为 1。玻璃胶囊在采样期间保持展开。除隐藏对照段外，每次刷新回调都检查了四只工作角色的动画状态。计数横跨整数帧的边界，故换算帧率可略高于 60。单位为 fps 及毫秒，P95 取稳态观察样本。

| 编码和画面 | 浮条 | 解码及绘制 | 相对积压 P95 | 解码 P95 | 提交间隔 P95 | rAF 观察到变化 / 回调 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| H.264 360×640 | 四宠 | 60.050 | 0.600 | 1 | 17.4 | 479 / 479 |
| H.265 360×640 | 四宠 | 59.941 | 0.631 | 0.9 | 17.5 | 477 / 478 |
| H.264 1080×1920 | 四宠 | 59.944 | 0.619 | 2 | 17.8 | 477 / 480 |
| H.264 1080×1920 | 收起 | 59.965 | 0.602 | 1.2 | 17.5 | 476 / 480 |
| H.264 1080×1920 | 恢复 | 59.960 | 0.598 | 1.9 | 17.7 | 476 / 480 |
| H.265 1080×1920 | 四宠 | 59.966 | 0.671 | 0.9 | 17.4 | 478 / 479 |

- 三段 H.264 高清对照保持同一视频流和四个租约。各段帧提交数与测试计数器中的 `drawImage` 次数逐一对齐。发送端丢包、替代帧、重同步、未释放帧均为 0。最小化、模拟宿主失联、重连和关闭验证订阅清零、画布全黑。最小化 3.016 秒内 Chrome 主线程任务累计 5.68 ms，演示进程 CPU 时间增量 0.0 ms，未检测到继续发布。该时间有采样精度限制，未测 GPU 功率。
- `rafGapP95` 是刷新回调间隔，`rafObservationP95` 仅统计观察到新提交的回调间隔。截图所在轮次的六段分别为 17.1 ms 和 17.1 ms。此前独立轮次中，同一高清流收起与恢复时后者分别为 33.2 和 32.8 ms，提交间隔 P95 分别为 17.3 和 17.6 ms。解码和刷新时钟不同步，个别刷新回调可能读到相同计数或跨过多次提交。传输、解码和画布提交没有丢帧记录，未以高速相机确认物理屏幕逐帧显示。
- Studio 真实点击 16 次，测试宿主至守护进程的输入 HTTP 往返 P50 / P95 为 2.164 / 3.955 ms。鼠标松开到观察到合成视频目标像素变化为 44.5 / 63.8 ms。先前的 Compact 对照按高清、均衡、高清顺序各测 16 次，结果为 30.9 / 48.1、30.6 / 31.4、47.2 / 48.6 ms。样本数为 16 时采用就近秩，P95 对应最大值。控制回执和画面反馈均不代表真机触屏延迟。
- 复测原因是频繁对主画布做同步像素读取会干扰测量。原探针首段高清每次点击累计读取耗时的中位数为 31.6 ms，松开至像素变化 P95 为 92.3 ms。新探针只在有新提交时从实际画布拷贝同一像素至 1×1 离屏画布，首段读取耗时中位数为 1.1 ms。生产路径不执行探针读回。稳态测帧期间不截图、不读像素。
- 历史对照采用紫白配色更新前的版本，修正 Windows 贴边位置后完整复跑一轮，另存 26 张浏览器截图。按表格顺序，六段解码及绘制分别为 60.051、60.033、60.049、60.048、60.038、60.018 fps，每段均绘制 481 帧。相对积压 P95 为 0.590–0.625 ms，提交间隔 P95 为 17.2–17.5 ms，最大解码队列 1。四宠开启、收起和恢复期间传输丢弃、替代、重同步、未释放帧均为 0。Studio 另测 16 次点击，HTTP 回执 P95 为 2.465 ms，画面变化 P95 为 47.3 ms。

## Windows 窗口与独立对照

- 贴边要同时检查视口和屏幕工作区。修复前，Windows 150% 缩放的右缘抽屉手柄与工作浮条越界 21.50 和 11.09 个物理像素。现在只允许窗口的透明边距伸出 7 个逻辑像素。复测手柄最小余量 2.50，四宠工作浮条 12.91，待机浮条 25.98，单位为物理像素。另有几何单元测试覆盖 100%、125%、150%、175%、200%、250%、300% 的左右吸附和负坐标显示器。
- 原生 WebView2 实测缩放 150%，流宽 1080。空闲 4 只角色、0 个角色动画。Compact 432×722 的 5.002 秒稳态解码和绘制均为 59.98 fps。Studio 1320×852 有 4 台设备、6 项检查、4 条泳道，四只工作角色共 13 个动画，5.002 秒内绘制 59.98 fps。
- 原生同一流累计 714 帧全部收到、解码、绘制、确认和释放。最大解码队列 1，传输丢弃、替代、重同步和占用未释放帧均为 0。包含冷启动的单帧解码最大值为 442.6 ms，相对积压最大值为 708.512 ms。冷启动峰值与预热后稳态分列。另一次与 Rust 编译并行的测试中，Compact 和 Studio 分别为 59.74 与 58.98 fps，累计 706 帧无传输丢弃。
- 窗口使用 24 和 48 像素图标，系统托盘 24 像素并取得系统图标区域。实测托盘最小化和恢复，HTML 报告沙箱权限为 0，配置可预览。控制台、CSP、页面异常和未捕获 Promise 错误均为 0。`WM_CLOSE` 后画布清空，未释放帧为 0。另用 `-Release -NoBuild` 打开新编译的四设备演示。[窗口探针](../tools/probe_release_window.py)启用每显示器 DPI 感知，只向本次演示主窗口调用 `PrintWindow`。144 DPI 下取得 648×1083 原始像素，透明区域在 RGB 窗口副本中呈黑色。关闭本次可见主窗口后启动器返回 0，宿主、守护进程退出，临时目录已删除。
- 八段本地合成视频各解出 180 帧，B 帧为 0，解码积压为 0。独立 [WebCodecs 示例](../examples/webcodecs.mjs)中 H.264、H.265 的 60 fps 回环各解码并绘制 121 / 121 帧。120 fps 输入各解码 121 帧，按刷新节奏各绘制 62 帧，均到达最后时间戳，未丢传输包。没有据此声称物理屏幕支持 120 fps。
- 在 HTTP、合成 UiAutomation 与 scrcpy 本地套接字对上，300 次有序控制的 P50 / P95 / P99 分别为 1.934 / 2.506 / 2.751 ms，NWV1 31 包、丢弃 0，断开触发 `CANCEL`。此项及配对的 20 项复测属于上述 634 项。

### Release 进程开销

窗口探针使用独立 WebView2 配置，按显示、最小化、恢复的顺序采样。前台是 Compact 高清演示，四只角色均待机。最小化后等 4 秒再采样。每段 CPU 用同组 9 个进程（宿主、守护进程与 WebView2 子进程）的用户和内核时间之和，100% 对应一个逻辑处理器。GPU 栏是该 WebView2 GPU 进程的 Windows `GPU Engine` 计数器，每秒一次，共六次，列出利用率均值及最大值。采样进程本身和桌面合成器不在统计范围内。

| 状态 | CPU 观察时间 | 全进程树 CPU 时间 | 单个逻辑处理器占比 | 3D 均值 / 最大 | 视频解码均值 / 最大 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 显示 | 9.949 s | 4515.62 ms | 45.389% | 2.845% / 3.532% | 7.330% / 7.534% |
| 最小化 | 9.216 s | 46.88 ms | 0.509% | 0.000% / 0.000% | 0.000% / 0.000% |
| 恢复 | 9.253 s | 3671.88 ms | 39.682% | 2.603% / 2.658% | 7.590% / 7.716% |

最小化期间宿主与守护进程 CPU 时间分别增加 0.00 和 31.25 ms，GPU 复制引擎的六个样本也都为零。各引擎分别计时，不能相加当作整卡负载。计数器为零受精度与采样间隔限制。

## 一次复验所用命令

以下 PowerShell 在仓库根目录执行。`python` 指运行依赖已就绪的 64 位 Python 3.11+，本机实测用 3.13.9 的绝对路径。`$mediaPython` 指带 PyAV 和 NumPy 的现有解释器。示例不修改全局配置。`$env:GITHUB_REFERENCE_ROOT`、`$env:UI_REFERENCE_ROOT`、`$env:OWNER_REFERENCE_ROOT` 指向本地只读参考根，最后一项含 `next/assets`。Windows 实窗探针使用 PowerShell 7、psutil 和 Pillow。`--resources` 额外要求系统提供英文名 GPU Engine 计数器，单独取图时可移除此选项。PC 图标原图比对需现有 PySide6，本机为 6.9.2，仅用于验证。构建工具位置与 Android 原图验证见 [Companion 说明](COMPANION.md)。若 GNU 链接器不在路径中，启动脚本可以从已有的 Cargo 配置发现同目录的 GNU 工具。直接执行 Cargo 时需在当前进程路径中包含该目录。

```powershell
$env:PLAYWRIGHT_NODEJS_PATH = (Get-Command node.exe).Source
$env:CARGO_NET_OFFLINE = 'true'
$manifest = 'desktop/src-tauri/Cargo.toml'
$exe = 'desktop/src-tauri/target/release/naiwa-phone-desktop.exe'
$wheel = 'dist/naiwa_phone-0.2.0-py3-none-any.whl'
$mediaPython = py -3.10 -X utf8 -c "import sys;print(sys.executable)"

npm --prefix desktop run typecheck
npm --prefix desktop test
npm --prefix desktop run build
node desktop/export-dragon.mjs
.\tools\pack_pets.ps1 -Check
cargo fmt --manifest-path $manifest --check
cargo check --locked --offline -j1 --manifest-path $manifest
cargo clippy --all-targets --features webview-test --locked --offline -j1 --manifest-path $manifest -- -D warnings
cargo test --locked --offline -j1 --manifest-path $manifest -- --test-threads=1
.\desktop\launch.ps1 -VerifyWebView
cargo build --locked --offline -j1 --manifest-path $manifest
cargo build --release --locked --offline -j1 --manifest-path $manifest
python -B -X utf8 tools/desktop_icons.py --source-check --exe $exe
python -B -X utf8 tools/probe_release_window.py --resources
python -B -X utf8 companion/build.py --check --aapt2 $env:AAPT2 --apksig $env:APKSIG_JAR

python -B -X utf8 -m pytest -q -W error
ruff check .
ruff format --check .
python -B -X utf8 -m pytest -q -s -W error tests/test_studio_loopback.py tests/test_studio_pair.py --tb=short
& $mediaPython -B tools/studio_media.py
python -B -X utf8 tools/probe_webcodecs.py --channel chrome --require-hevc --media-python $mediaPython
python -B -X utf8 -u tools/probe_desktop.py --channel chrome
python -B -X utf8 -u tools/probe_desktop.py --channel chrome --input-compare
python -B -X utf8 -u tools/probe_desktop.py --channel chrome --out dist/phase2-amethyst

python -B -X utf8 tools/build_wheel.py
python -B -X utf8 tools/build_wheel.py --check
python -B -X utf8 tools/audit_release.py --github $env:GITHUB_REFERENCE_ROOT --ui $env:UI_REFERENCE_ROOT --private $env:OWNER_REFERENCE_ROOT `
  --rust-target x86_64-pc-windows-gnu --bundle --wheel $wheel
python -B -X utf8 tools/audit_release.py --private $env:OWNER_REFERENCE_ROOT `
  --rust-target x86_64-pc-windows-gnu --bundle --exe $exe --wheel $wheel
```

[桌面探针](../tools/probe_desktop.py)默认输出到 `dist/phase2`，不自动覆盖发布目录。审批 ID、倒计时和动画相位会变化，重跑的 PNG 不会逐字节相同。本次只将已检查的 27 张图和清单放入发布目录。临时实验图和测试宿主不嵌入应用。[发布审计](../tools/audit_release.py)检查协议操作名、角色投影、资源清单、依赖声明、图像元数据、校验值、构建包及隐私匹配项。原图保留内容来源记录，发布纹理只含像素与颜色、尺寸记录。对 PNG 和压缩视频的校验同时使用固定摘要、容器结构与元数据检查，避免将压缩数据中的随机字节误认为可读路径。参考比对检查完整源文件和连续七行的实质代码片段，不能替代法务审阅。

### 工具诊断

本机 npm 提示已有用户配置 `store-dir` 未识别。GNU 链接器在构建脚本时报告 `corrupt .drectve at end of def file`。本次没有修改用户配置或编译器。上述命令正常退出，Clippy 的 `-D warnings` 检查和 Windows 可执行资源验证均通过。Python 使用 `-B` 构建时 setuptools 明示跳过字节码生成，wheel 以源码分发。

---

# Phase 1 历史离线验证记录

下列测试数量、包大小和摘要仅适用于第一阶段存档。当前桌面、APK 与 wheel 以文首链接的 Phase 2 记录为准。

本次验证在 Windows 上完成。没有接入实体手机、启动真实 ADB 操作、发送真实输入、安装 APK、安装项目依赖，或修改现用客户端配置和桌面快捷方式。测试使用内存设备、临时文件、真实子进程、本机回环连接、合成视频和临时浏览器上下文。

## 验收摘要

```text
pytest -q -W error                    502 passed in 21.43s
ruff check .                          All checks passed!
ruff format --check .                 63 files already formatted
node --check examples/webcodecs.mjs   exit 0
scrcpy 5.2                            432 configurations, 26 options, 0 unknown
wheel                                 46 byte-exact source / license entries, 5 metadata files
repeat wheel build                    byte-for-byte identical
temporary APK signature               verified (v3)
release audit                         110 files, 90 tagged sources
source comparison                     10772 windows / 3840 reference files, 0 matches
privacy and license checks            0 detected leaks, 0 conflicting license notices
```

测试共 502 项，全部通过，无跳过。包括不受信任的标签和配置、双会话同时过期与主动删除、桌面开窗失联回收、旧视频流输入拒绝、多个后来加入的观看端等待静止屏关键帧。耗时为一次完整运行记录，复验时会随机器负载变化。

| 产物 | 字节 | SHA-256 |
|---|---:|---|
| `dist/naiwa_phone-0.1.0-py3-none-any.whl` | 196968 | `412cce7fb827d860f27a2c797fe0edcf75f1ce334fc3734406efe010708409c6` |
| `naiwa/data/naiwa-access.jar` | 11017 | `fdeaf7cb03d882d549c4a706e4abd5e3272da968beb1304bcf773f0a1cf7092e` |
| `companion/build/NaiWa-Companion-unsigned.apk` | 82834 | `e3d3086a320c7ed2cf8678435d7c917ec49cd9e22e4870bf8b0d63de7adb7d41` |
| `brand/naiwa-turnaround.jpg` | 371308 | `8fd27dee30f846795cb106d807aaf25eb220414daf0ac3df26293f6f9df6dbf9` |

## 复验入口

从项目根目录运行。下文的 `python` 指向已有依赖的 Python 3.11+，若电脑有多个解释器，请在当前终端选用正确的解释器。使用 `pyproject.toml` 的基础依赖和 `test` 依赖。完整覆盖还需要本机 JDK、可用的 OpenCV 和 NumPy 做独立二维码识别。缺少这些可选测试工具时要检查跳过项。实际主机测试使用 Python 3.13.9、pytest 8.4.2、Ruff 0.12.0、MCP SDK 2.3.0、aiohttp 3.13.2、Pillow 13.0.0、TOML Kit 0.13.3、cryptography 50.0.2、JDK 21.0.13。

```powershell
python -B -m pytest -q -W error --tb=short
ruff check .
ruff format --check .
node --check examples/webcodecs.mjs
```

[测试隔离](../tests/conftest.py) 拦截 pytest 进程中的真实设备工具启动、shell 子进程、外部连接和默认 ADB 服务端口。被测的 ADB smart socket 测试重定向到临时回环监听器。独立子进程只运行明确指定的演示、配置、编译、JVM 或报告流程。该保护是测试辅助措施，不能替代系统沙箱。

| 范围 | 验证方法 |
|---|---|
| [设备清单](../tests/test_engine_registry.py)、[无线配对](../tests/test_engine_pairing.py) | 多设备、同机多连接、冲突别名、品牌、动态尺寸密度、ADB 传输选择、mDNS 配对和连接、GUID 恢复、二维码独立解码 |
| [scrcpy 数据与控制](../tests/test_engine_stream.py)、[JVM 文本编辑](../tests/test_access_java.py) | 从模拟 ADB 通道跑实际引擎，校验握手、重配、编解码参数、UHID 归属、取消手势和六项检查。直接编译生产逻辑，验证 UTF-16 选区、插入后光标和只读观测的有界重采 |
| [安全](../tests/test_safety.py)、[审批](../tests/test_safety_approval.py)、[视觉](../tests/test_safety_visual.py) | 拆分验证码与令牌、窗口遮罩、多语种风险、输入历史、无回显编辑、脱敏重绘、单次审批、超时与重放、可信视觉候选过滤 |
| [网关](../tests/test_gateway.py)、[传输](../tests/test_mcp.py)、[命令行](../tests/test_cli.py) | 真实 MCP SDK 对接 stdio 和 Streamable HTTP，含会话删除与过期竞争、接管、断线撤单、异常写入不重播、跨通道互锁、桌面令牌隔离、视频单次票、控制台与 HTML 导出 |
| [可选 Companion](../tests/test_companion.py) | Python 和 JVM JSSE 本机双向 TLS、错误证书拒绝、两条流、投屏权限边界、手势映射、控制凭据、重连、单文件校验和拒绝覆盖 |
| [配置](../tests/test_config.py)、[发布](../tests/test_release.py) | 六类客户端的离线副本、BOM 和换行、注释与尾逗号、幂等、冲突拒绝、真实启动命令、文档链接、扫描器正反例 |
| [视频](../tests/test_video.py) | 参数集缓存、断链恢复、静屏晚加入者、合并关键帧请求、单个慢接收者、代次变化、错误回执、PTS 窗口计算和两种真实编码测试卡 |

## 视频与浏览器

```powershell
python -B tools/probe_media.py
python -B tools/probe_webcodecs.py --channel chrome --require-hevc --media-python $mediaPython
```

`$mediaPython` 是具备 PyAV 和 Pillow 的本机解释器路径，可以与主机 Python 不同。这里的媒体工具用 PyAV 17.1.0，使用本地已有的 libx264、libx265，只编码合成图案。浏览器测试用 Playwright 1.64.1 和已安装的 Chrome 159.0.8154.113。若 Playwright 需要外部 Node，可在本次终端设置 `$env:PLAYWRIGHT_NODEJS_PATH = (Get-Command node).Source`。不传 `--media-python` 时仅运行静态图案切换和报告检测。默认不要求机器具有 HEVC 解码能力，此处加上 `--require-hevc` 进行严格验收。

1. **解码链验证**。两种编码、60 与 120 fps 时间基的四组序列各编码 91 帧。刻意制造拥堵后每组丢弃 20 帧，在下一关键帧恢复，解出 71 帧。逐帧核验 DTS、PTS 及画面类型，未发现 B 帧，排空时无积压。
2. **真实回环播放**。每组 121 个 360 × 640 的 Annex B 访问单元，先预编码，再由独立线程按单调时钟投送。数据经过服务端 `VideoHub`、回环 WebSocket、[前端参考模块](../examples/webcodecs.mjs) 和原生 `VideoDecoder`，最终画到 Canvas。每组都到达最后一帧的 PTS。下表是一次运行的记录，绘制次数受当前浏览器刷新和调度影响。

| 编码 | 输入上限 | 投送时长 | 解码 | 绘制 | 传输丢帧 |
|---|---:|---:|---:|---:|---:|
| H.264 | 60 fps | 2.001 s | 121 | 121 | 0 |
| H.264 | 120 fps | 1.001 s | 121 | 62 | 0 |
| H.265 | 60 fps | 2.001 s | 121 | 120 | 0 |
| H.265 | 120 fps | 1.001 s | 121 | 61 | 0 |

3. **首帧和交互几何**。两种编码分别解析为 `avc1.42C01F`、`hev1.1.6.L90.90`。核对真实像素变化、顺序 ACK、重同步、黑边拒绝和半开坐标。浏览器使用一次性上下文，页面和模块由本地测试路由提供，只给模拟 Tauri 来源临时本地网络权限。未改用户浏览器设置。
4. **独立报告**。通过真实 Gateway 的模拟任务产生 [十步报告](../examples/audit.html)，其中一次发送请求被拒绝。浏览器核对 1280 px、390 px 两个视口，均能直接看到审批结果，无页面或表格横向溢出，无脚本或外部资源。另可运行 `python -B tools/demo_report.py sample.html` 在新文件中创建自己的合成报告。

## 构建与发布扫描

```powershell
python -B access/build.py --android $env:ANDROID_JAR --r8 $env:R8_JAR --check
python -B companion/build.py --check --apksig $env:APKSIG_JAR
python -B tools/build_wheel.py
python -B tools/build_wheel.py --check
python -B tools/check_scrcpy.py (Join-Path $codeLibrary 'scrcpy')
python -B tools/audit_release.py --github $codeLibrary --ui $uiLibrary --private $ownerReference --wheel $wheel
```

- Android 构建选用本机的 API 31 平台类库、R8 8.6.27、AAPT2 8.6.1 和 apksig 8.6.1。`--check` 校验现有产物，不安装。APK 的完整本地构建命令和权限要求见 [Companion](COMPANION.md)。签名检查只在临时目录进行，签名身份经内存管道传入 JVM，不分发私钥。
- [wheel 构建器](../tools/build_wheel.py) 在临时副本中使用已安装的 setuptools 与 wheel，禁用包索引。校验包内文件、许可和入口，在隔离目录中直接加载解包内容，完成 3 个入口、15 个工具、双编码、重绘 JPEG 与关闭测试。不会在系统或虚拟环境中安装 wheel。
- [scrcpy 核对脚本](../tools/check_scrcpy.py) 对 API 29–37、主副屏、四个档位、两种编码及三个帧率穷举 432 种组合，逐项与本地服务端源码的选项、包头、位掩码、控制消息及发布摘要核对。源码只读，不运行参考项目的脚本。
- [扫描器](../tools/audit_release.py) 不传参数可查源码树，跳过版本库、测试缓存、字节码缓存及 `dist`。传 `--wheel` 另行逐字节比对包内模块、二进制资源和许可，扫描元数据。`--private` 可比对项目所有者提供的原图及指定只读源码中的序列号模式，不打开配对状态、私钥或客户端配置。
- 源文件检查 Apache 标识、冲突许可声明、已知主机路径和设备特征、凭据标记及个人标识。JPEG 核验整文件摘要和应用元数据。APK 与 JAR 还解包检查 DEX 和资源中的文本。二进制摘要不符合已复核版本时中止。重新编译产生不同字节时应先核对源码、工具链和产物。
- 同时指定 `--github` 和 `--ui` 进行参考源码比对。剔除缩进、空白、短行和独立注释，比较各源文件摘要及连续 7 个有效行、至少 180 个非空白字节的窗口。检查 ADBKeyBoard、MaaMCP、MaaFramework、claudecodeui、midday。此方法可发现直接复制的实现片段，不能证明不存在任意形式的改写，也不替代人工来源审查。采用和排除依据见 [上游记录](UPSTREAM_SYNTHESIS.md) 与 [NOTICE](../NOTICE)。

本次完整扫描覆盖 110 份项目文件，其中 90 份源码带 Apache-2.0 标识。5 个排除仓库共 3840 个源文件，合计 23827701 字节。10772 个第一方代码窗口未发现匹配。未检出个人序列号、私钥、硬编码主机路径或冲突许可标识。原图与项目所有者提供的文件哈希一致，未发现 GPS 信息。wheel 的 46 项源码、资源和许可均与交付树逐字节一致，其余 5 项为打包元数据。

## 仍需授权的实机验证

Android 10–17 的实际设备授权页、厂商编码器、无线网络丢包、硬件 UHID 路由、跨屏焦点、增强通道的 AndroidKeyStore、MediaProjection、输入法和文件系统行为均未在实体手机上测试。没有用真实应用执行动作。视觉插件使用模拟检测器，不对真实模型精度作结论。终端与 MCP SDK 的配置测试使用隔离副本，不代表六款客户端各自的线上发行版均已实际连接。
