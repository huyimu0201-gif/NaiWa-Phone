# NaiWa Phone v0.3.0 Draft 全功能审计与修复报告

本次以 Windows 11、USB 和局域网连接的华为手机（EMUI 14.2，API 31）和本地回环服务为验证环境。重点复现了空独立屏反复观察失败、跨屏冲突误报和应用启动误判。以下按影响分级。同一根因在不同入口的表现合并记录。

## P0 阻断与保护失效

| 问题与依据 | 修复 | 回归 |
| --- | --- | --- |
| 华为独立屏首读为空，之后连续 6 次为 `tree_incomplete`。窗口缓存不再包含空显示器条目，发出应用启动请求时二次观察失败。 | 仅当副屏列表项缺失时，按原参数刷新一次 UiAutomation 服务配置并重读。仍缺失就保持保护。主屏与正常窗口不额外重读。重建辅助 JAR。 | 真机重复 6 次观察均为 `empty_virtual`，随后 Agent 启动计算器并核对前台。原有空屏证明、支付和焦点校验全部保留。 |
| EMUI 隐藏占位任务可能使校验提前结束。网关进入写入路径后，把已知未发包的跨屏冲突也算作未知结果，重复两次还可能触发验证门。 | 继续查找确定的冲突，信息缺失时只读复核活动记录。限制回退记录格式。只有引擎明确标记的启动前拒绝可返回未发送原因。传输中断仍禁止重放。 | 真机以已有主屏任务测试，拦截发送函数，实际调用 0 次。模拟传输连续 3 次拒绝，无启动包、无额外显示器。 |
| 当前独立屏打开应用只看发包结果，可能报成功但仍是空屏。另开窗口的前台核验还能接受隐藏任务。 | 两个入口共用限时只读核验，检查目标屏和应用，排除隐藏任务。启动引发新视频代次时仅允许同一端点、控制权和视频对象回读。旧帧仍不可输入。未确认不补发，失败的新窗口释放，当前窗口保留。 | 华为应用抽屉检索并启动计算器。模拟隐藏任务、仅收到发送回执、画面切换、失败清理，核对控制包数量。 |
| 视频握手成功后首帧或解码重置一直无画面，原握手计时器已停止。 | 等待可显示帧最多 8 秒，超时释放订阅并给出重新订阅、连接设置入口。已画出的静态画面不限时。 | NWV1 模拟握手、静态画面、断链、迟到帧、旋转与重订阅测试。 |
| 支付信号仅在状态描述、错误字段或较长说明末尾出现时，原识别字段和截断长度会漏判。 | 扩展支付证据字段并对齐节点文本上限。两种模式均先拦截支付页，再做投影和操作判断。 | 新用例检查黑色 JPEG、空控件、无审批、禁止点击/按键/启动/文字，机主仍可本地操作。 |
| Companion 切网或地址变化后仍展示旧监听地址，已有分享无法按原地址重连。 | 绑定初始网络和地址，启动时二次核验。网络变化撤销本轮共享，保留配对，提示机主重新确认。 | Java 边界、Python 回环、构建复验通过。实际 Android 网络切换回调未做装机验证。 |
| 真机四路会话已占用手机，但工作台尚未发现设备时，按原代码 F8 会提示先选设备，空窗口误报未连接。 | 没有已选设备且仅一台被占用时，F8 可按设备接管全部会话。多台设备不猜测。唯一租用屏幕提供显式查看按钮，核对设备、屏幕、通道、控制代次与视频流。 | 新增无镜像时单机多屏接管、多机歧义及过期视频测试。 |

## P1 明显体验问题

| 问题与根因 | 修复和验证 |
| --- | --- |
| 有视频帧但无系统桌面时只看到黑色。选设备和发现设备的默认目标也不一致。 | 新选设备默认主屏，仅选中不自动打开。Agent 默认仍为独立屏。独立屏初始提示可收起，提供选择应用和查看主屏。提示只用于界面，不能授予操作权。浏览器用模拟视频和宿主检查 3 种尺寸。 |
| 应用受限时提示短暂、抽象，可能被误解为可以不断重试。 | 应用列表保留失败提示，区分其他屏幕已运行、任务归属无法确认、启动未确认。阻止并发重复提交。机主点击“仅查看手机主屏”只打开镜像，无应用包名、无输入、无 Agent 租约迁移。 |
| 触控被系统拒绝、焦点证明失效和断线时都可能被归成未知错误。接管中重连暂停却显示等待恢复。 | 显示可采取的下一步，保留未知写入不得重发的约束。没有改用系统剪贴板、全局输入法或跨屏模拟输入。覆盖触控取消、陈旧焦点、中文组合、剪贴板版本和断线场景。 |
| MCP 名称精确匹配遗漏带厂商、版本和分隔符的变体。浮条把设备占用当成当前屏幕的占用，还合并同名会话。 | 受限产品名前缀归一化，支持 Codex、Claude Code/Desktop、DSH、agy、Cursor、Muse Code。Claude 两端共用角色。新增 Cursor 小狐和 Muse 小兔。按实际租约显示屏幕和数量。用 8 个回环会话、React 角色渲染和减少动画设置验证。 |
| 失败或结果不明后关闭租约会误报完成。 | 关闭操作仍写审计记录，保留最近失败结果，移除失效泳道。覆盖主动关闭及断线。 |
| 安装用户被引向源码脚本和未知配置位置。DSH 新建的空列表配置无法合并。 | 保留一句话接入，给出 7 种客户端的常用配置位置、安装版与便携版命令、预览备份及只读验收。只兼容无歧义的空列表。中文及空格临时路径下实跑 14 条预览命令，该轮使用独立目录。 |
| 华为缺少无线调试入口、配对与连接端口混用、网络改变后地址过期。 | 引导、配对页、体检和错误提示分别说明 USB 替代路径以及重新获取连接地址的方法。 |
| Companion 缺证书、证书无效、网络不可用、VPN、无私网地址等共用同一提示，单端导入易被误认为配对完成。 | 明确双向公开证书步骤，区分证书时间、网络类型和地址问题，保留 VPN 限制、双向证书校验及机主授权。补充受保护画面说明。 |
| 华为设置搜索框输入首字和清空时误报未确认。真机回读正确，清除按钮出现时输入框仅右边缘收缩，原逻辑要求写后四边完全相等。 | 写前仍校验完整授权。只接受原搜索节点刷新后与预期全文一致、同窗口同输入类型、同左上和底边且宽度变化受限的回执。Agent 另核验新边界与文字，不能据此绑定下一次输入。USB 真机桌面与 Agent 均写入并清空成功。 |
| Companion 把独立屏请求当作无效参数，视频通道已占用时返回笼统错误。 | 建连前拒绝不支持的副屏，提示主屏查看需用户明确选择。单通道冲突提示先释放另一连接，未抢占旧会话。双客户端真机复验分别得到 companion_main_only 和 companion_busy，原镜像继续在线。回归见 test_companion_connections.py。 |
| 真机计算器收到退格时未删除，桌面显示结果未确认。公式框虽然有焦点却不接受标准键盘指令，右侧手势区还遮住按钮边缘。 | 仅限本机手动操作已验证的华为计算器，发包前把单个按键映射到同窗口唯一按键的无遮挡中心。未放宽 Agent 投影，不在写后补发。真机按键输入和退格回读均通过。 |
| 真机全选触发华为系统浮窗，复制时无法确认唯一编辑窗口。 | 新版在复核节点、选区、UTF-16 长度后直接设置选区。若应用仍弹窗，提示先收起浮层，阻止在不明焦点下写入或读取所选内容。Java、DEX 与回环校验通过，尚未在手机安装新版。 |
| 小窗口的断开确认操作需要向下找，文件授权入口不明显，单文件和目录授权易混淆。 | 确认区自动滚入视野，切屏使旧确认失效。文件抽屉分别指路。新版 Companion 投屏卡片加入「文件互传与授权」，只滚动到授权区，机主仍需逐项确认。 |
| 局域网 Agent 输入时，手机已写入或清空，但原版未返回右侧边界变化证据，导致两次未确认。 | 新版在键盘及无障碍路径验证同一搜索框的最终文本、可见范围和边缘变化，工作台按本次回执独立回读。用真实双向 TLS 回环覆盖有效回执、缺失、越界、错误窗口、错误内容等 10 组。旧版仍保守返回未确认。 |

## 真机验收记录

| 项目 | 实际结果和判据 |
| --- | --- |
| USB 与视频 | 主屏和独立屏均收到了关键帧，可同时在线。独立屏的 4 种画质、2 种编码和 3 种帧率上限组合均启动成功，24 次关键帧均成功解码。首次关键帧耗时 1.924 至 2.603 秒，中位数约 2.24 秒。静态空屏未测持续帧率和长时间温升。 |
| 主屏与应用归属 | 经机主确认，仅在主屏计算器输入数字并删除，结束后返回 Companion。计算器仍在主屏时，独立屏明确拒绝再次启动它。实测主屏保持原前台，独立屏未接管应用。独立屏设置测试只操作搜索框，未提交搜索或更改设置。 |
| MCP 与并发 | 经 MCP 初始化和工具清单确认后，通过网关客户端在 USB 真机调用全部 15 项。包括设备枚举、体检、连接、搜索包名、观察、投影图、元素、启动、控件点击、坐标点击、滑动、文字、按键、交还和关闭。计算器点击数字及删除得到回读。短滑动已发出但页面内容未变，返回 `ready=false`，未重发。 |
| 审批与回放 | 两份租约指向同一独立屏。严格模式下拒绝删除键审批，结果为 `approval_denied`。交还后另一个客户端返回 `human_control`。恢复后生成新会话。关闭后可导出操作记录，抽检未包含会话值、计算器包名。未用真实支付或批准敏感操作做测试。 |
| F8 与桌宠 | 生产前端在隔离的 Chrome 中显示 agy、Codex 两个角色并播放真实视频。模拟 Tauri 命令桥，通过 Playwright 转发本机 NWV1 视频。按 F8 同时阻止两个旧租约继续输出。点击继续后旧租约仍失效，两端都需重新观察。这轮浏览器测试仅验证应用内热键。 |
| 中文与选择 | 在已核验焦点且初始为空的系统搜索框，桌面端验证中文写入、全选、读取所选文本一致和清空。Agent 另一次独立验证写入和清空。未覆盖系统剪贴板。 |
| 文件抽屉 | 下载、图片、相机和文档四个根目录均能列出，未输出文件名。范围外目录被拒。两次发送同名中文测试文件，每份 1,048,623 字节。重名保留两份，拉回逐字节一致，核对摘要后只删除本次生成的两份文件。 |
| 断流恢复 | 主动关闭投屏流后在同一设备重建独立屏，旧绑定返回 `stale_epoch`。接管期间停止自动重连，恢复后重新收到关键帧。没有物理拔线或切换用户网络。 |
| Companion 认证 | 机主通过 USB 提供手机公开证书并在本机核对指纹。初次加载私钥失败，后续使用原证书成功解锁，双向 TLS 1.3 认证和设备体检通过。没有换证或重新配对。 |
| Companion 局域网视频 | 在手机已安装版本上，使用项目的 CompanionProvider 依次建立 H.264、H.265、H.264 主屏连接。三轮从发起连接到收到首个关键帧分别为 371、339、282 毫秒。关键帧逐轮在内存中成功解码，重新订阅均收到关键帧，短时连接存活检查通过。测试端关闭后手机仍在共享。未测持续帧率、长时稳定性和切网恢复。 |
| Companion 操控与配置 | 独立桌面测试实例仅连接局域网。USB 用于准备前台应用、确认前台和清理测试副本。临时客户端配置未写入常驻工作台。体检在输入框获得焦点后确认中文可用。只允许主屏，不支持独立屏。 |
| 局域网 CUA 操作 | 用 CUA 操作实际 Windows 版 NaiWa 窗口，点击华为计算器 2、+、7，预览为 9。退格失败后清空自建表达式，按 F8 确认接管，切到工作台并解除本轮接管。修复后的输入、退格通过真实桌面命令层复验，另一次短滑动已发出，未改变公式。未将 Windows 控制功能加入产品。 |
| 局域网中文 | 设置搜索框写入中文和表情，左移后在中间插字成功。手机原版全选后系统弹窗，复制被保护层拒绝，未读取系统剪贴板。机主清空后，Agent 初次未获得焦点证明被拒。重新核验后写入及清空都逐字匹配，但旧版两次均未能确认框宽变化。已回到 Companion。 |
| 局域网文件 | 未授权时访问受阻。机主允许本应用下载项互传后，目录外访问被拒。两份同名中文文件各 1,048,659 字节，上传 542、440 毫秒，回传 305、343 毫秒。保留不同名称，逐字节比对成功，按摘要清理本轮两份文件。授权按机主选择保留。单次传送按机主要求跳过真机测试，回环测试仍执行。 |
| 局域网断线 | 主动中断实际视频 TCP 连接，旧绑定返回 stale_epoch，原租约无法继续输出。重连约 272 毫秒收到关键帧。接管期间禁止自动重连，恢复后约 326 毫秒收到关键帧。未动手机网络开关。 |
| 本机四端 MCP | CUA 核对配置模板与路径。保留三个已有安装版配置，为 Cursor 新建用户级配置。Codex、Claude Code 与 agy 的本机命令均能查到注册。分别读取四份配置、核对启动目标后实跑 stdio 初始化，每份均列出 15 个工具，phone_list_devices 均返回 1 台设备。 |

## P2 与剩余边界

- 体检统计原先固定为 6 项，已按实际返回项数计算。未识别的界面错误不再展示原始字符串。
- 无法从通用代理名称准确推断真实客户端。身份只用于展示，不影响权限。常用配置位置会随客户端版本和用户自定义目录变化。
- Android 能否创建副屏、是否提供窗口列表、应用是否支持多实例及是否允许触控，取决于机型、系统策略和应用实现。无法核验时停止，不强关应用、不绕过系统保护。没有实际打开微信，不声称已确认其所有版本都支持或拒绝副屏。
- 支付保护依赖可获得的页面证据，回归覆盖已知信号，不能证明任意第三方自绘页面都可识别。未进行真实支付。
- 设备实际开启的是 Companion 局域网投屏，Android 无线调试未开启。无线调试配对、不同 Wi-Fi 间切换、物理插拔和拔线自动恢复仅有自动化或回环覆盖。未启停系统调试权限。
- 本机模拟客户端使用真实握手名称和项目网关。没有在每个厂商客户端逐版本测试，没有逐一打开四端对话，未检测到 Cursor 可执行命令。已安装的 Companion 是原版本，新版的全选、搜索框回执、文件入口、错误文案和切网回调尚未在这台手机上安装验证。
- 发布包保留 Draft。本地 Windows 包没有内置正式签名的 Companion，仓库中的未签名 APK 不能直接安装。临时签名验证不替代正式签名。

## 横向回归范围

| 链路 | 主要测试文件 |
| --- | --- |
| USB、无线、同设备重连、独立屏、体检 | `test_engine_registry.py`、`test_engine_pairing.py`、`test_engine_wireless_stop.py`、`test_engine_stream.py`、`test_studio.py`、`test_studio_touch.py` |
| 中文、焦点、剪贴板、触控与输入撤销 | `test_access_java.py`、`test_studio_touch.py`、`test_control25.py`、`desktop.test.mjs`、Rust clipboard / commands |
| 支付、F8、审批、MCP 15 个工具与租约 | `test_phase3a.py`、`test_safety*.py`、`test_gateway.py`、`test_mcp.py`、`test_client_identity.py`、Rust confirmation / panes |
| 应用、文件、审计回放、引导和角色 | `test_studio*.py`、`test_engine_folders.py`、`test_audit_priority.py`、`test_first_run.py`、`desktop/tests/*.test.mjs`、Rust files |
| Companion、品牌图标、安装签名、发布包 | `test_companion*.py`、`test_studio_install.py`、`test_release_sign.py`、`test_release.py`、`test_windows_release.py`、Rust brand_tests |


## 修改文件

相对 HEAD 共 67 个文件，含工作区原有的引导文案改动和本报告。

- `access/` 下的 `src/io/naiwa/access/Observation.java`
- `companion/` 下的 `build/NaiWa-Companion-unsigned.apk`、`build/NaiWa-Companion-unsigned.apk.sha256`、`checks/BoundaryChecks.java`、`checks/Loopback.java`、`release_sign.py`、`src/io/naiwa/companion/ConsoleView.java`、`src/io/naiwa/companion/DesktopKeyboard.java`、`src/io/naiwa/companion/EditorCommit.java`、`src/io/naiwa/companion/MainActivity.java`、`src/io/naiwa/companion/MirrorService.java`、`src/io/naiwa/companion/Pairing.java`、`src/io/naiwa/companion/PairingChecks.java`、`src/io/naiwa/companion/SafeAccess.java`
- `desktop/build.mjs`
- `desktop/src-tauri/` 下的 `src/projection.rs`
- `desktop/src/` 下的 `Drawer.tsx`、`Files.tsx`、`Guide.tsx`、`GuideRoutes.tsx`、`Handset.tsx`、`Pets.tsx`、`Screen.tsx`、`Studio.tsx`、`Tools.tsx`、`api.ts`、`desk.ts`、`pets.css`、`phone.css`、`video.ts`
- `desktop/tests/` 下的 `connection.test.mjs`、`desktop.test.mjs`、`guide.test.mjs`、`pets.test.mjs`
- `naiwa/` 下的 `access.py`、`audit.py`、`companion/__init__.py`、`companion/endpoint.py`、`config.py`、`contract.py`、`data/naiwa-access.jar`、`desktop.py`、`engine/checkup.py`、`engine/input.py`、`engine/provider.py`、`gateway.py`、`lease.py`、`pool.py`、`safety/payment.py`、`safety/scene.py`、`studio.py`、`studio_install.py`、`studio_touch.py`
- `tests/` 下的 `test_client_identity.py`、`test_companion.py`、`test_companion_connections.py`、`test_first_run.py`、`test_phase3a.py`、`test_safety.py`、`test_safety_calculator.py`、`test_studio_companion.py`、`test_studio_touch.py`
- `tools/` 下的 `audit_release.py`
- `docs/` 下的 `ARCHITECTURE.md`、`COMPANION.md`、`DRAFT_030_AUDIT.md`、`PHASE2.md`

## 门禁与构建

| 实跑命令 | 结果 |
| --- | --- |
| `python -m pytest -q` | 1,037 项通过，0 跳过，70.19 秒。含图标、安装、发布签名、引擎和安全测试。 |
| `npm.cmd --prefix desktop run typecheck` | 退出码 0。npm 有一条本机 store-dir 配置警告。 |
| `npm.cmd --prefix desktop test` | 58 项通过，0 跳过。 |
| `cargo test` 在 `desktop/src-tauri` 下 | 56 项通过，0 忽略。 |
| `python tools/audit_release.py` | 0 处已检测泄露，0 处许可冲突，退出码 0。 |
| `python companion/build.py` 和 `python companion/build.py --check` | 指定本地 Android 工具重新构建及复验，另跑临时签名验证。733,231 字节，全部图标像素验证通过。 |
| `python access/build.py` 和带 `--check` 的校验 | 指定本地 Android 类库和 R8，重建后字节一致。 |
| `python tools/build_windows.py`、`python tools/windows_release.py` | 构建桌面端并封装更新后的 Python、辅助 JAR 和桌面资源。 |
| `python tools/smoke_windows.py --release-dir dist/phase3c/release` | 两份解包结果均为 514 个相同文件，在干净 PATH 下启动和退出成功。 |
| 附加发布审计，启用 `--bundle`、`--rust-target x86_64-pc-windows-gnu` 和本地 `--usb-server` | 222 个依赖许可表达式检查通过，安装包重建一致，退出码 0。 |

检查本机安装时，先备份并逐文件核对原程序、开始菜单快捷方式和当前用户卸载信息。使用项目安装器卸载和重装桌面端。四路配置同时连接真实 USB 独立屏时，CUA 确认同一窗口里依次显示 agy 小猫、Codex 小龙、Claude 小钳和 Cursor 小狐。握手名称由测试客户端提供，未打开各厂商对话。空闲后浮条自动收起。

最终桌面修复使用同一安装器的解包内容更新主程序、内容清单和对应卸载器。安装目录 515 个文件含卸载器全部核对一致。开始菜单快捷方式和既有注册不变。复验四端服务后，由四个使用对应配置和握手名的 stdio 会话同时连接华为 USB 独立屏。未打开镜像时窗口显示「Agent 已连接 · 独立屏」，实际按 F8 后四路旧会话读取均被拒绝，四个角色均进入「已交接」。点击「查看独立屏画面」，出现「独立屏已连接」、使用说明、选择应用和查看主屏入口。全程未将指令切到主屏。结束四路测试后才解除这次测试接管。已释放独立屏，保持工作台打开。最终四端的设备枚举验证使用 USB，临时局域网测试实例已退出。

### 机主使用方式

默认独立屏由支持该模式的 USB 或 Android 无线调试通道创建，应用仍运行在手机上。授权主屏前先确认任务和范围。如果旧独立屏会话仍在，Agent 先调用 `phone_close`，再以 `phone_connect` 的 `virtual=false` 参数显式连接主屏并重新观察。Companion 仅有主屏，需先完成常驻网关配对和手机端投屏授权。提示语和工具约定要求机主明确同意，不能将其理解为每次主屏连接必然弹出系统级审批框。工作台的「仅查看手机主屏」不会复制或重放 Agent 操作。

两次中间构建未通过路径审计。以第一次为例，定位到 Windows 程序内 153,160 字节的 Brotli 压缩前端资源，解压得到 501,766 字节 JavaScript，包含客户端工具、浮条及窗口事件标记。触发审计的短字符串仅存在于压缩数据。补充 F8 提示后仍复现。前端改用与 WebView 文档一致的 UTF-8 编码，中文提示可直接审阅，脚本约从 490.1 KiB 缩到 462.5 KiB。保留原有匹配规则和全部门禁。

首次全量测试发现画面代次变化导致启动回读误判，修复后重新运行全量。首次发布审计发现本机旧产物与源码不一致，已备份旧包并重建。没有降低测试断言或关掉发布检查。为使 Git 索引和工作区均通过二进制校验，已暂存未签名 APK、配套摘要与辅助 JAR，未提交、未推送或公开发布。

### SHA-256 核对

| 文件 | 摘要 |
| --- | --- |
| `brand/phone_logo.png` 原图未变 | `bb506588615476cd7105c43005318c80144bb962d7eff8198f6c2067352ecab3` |
| `NaiWa-Companion-unsigned.apk` | `9c78d7533d43f99e23c8bb75b7a7bd38837eb1cb63bb13f68b0d311a5bff4d1b` |
| `naiwa-access.jar` | `b41321746d8785da8b9777657907680bf3187a7e0a371fb38afbb9b0877ce048` |
| `NaiWa-Phone-0.3.0-setup.exe` | `d37405f87d9eea62ce152c30d11dbff09e560c2b88cef27eecd47695d1e0c5fb` |
| `NaiWa-Phone-0.3.0-windows-x64.zip` | `6ef68de4d0bb78127ffade357bffbb592c9057836deccc7c9d1de5ecccca0f62` |

Companion 原包及签名载荷锁定值已同步到 `companion/release_sign.py`、`tools/audit_release.py`、`naiwa/studio_install.py`。无依赖变更。安装程序与便携包在本地 `dist/phase3c/release/`，未替换手机已安装应用，未改动原有三端配置。

