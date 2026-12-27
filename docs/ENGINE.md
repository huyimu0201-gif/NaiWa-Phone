# Android 连接与输入

## 首次连接

运行 `naiwa-phone serve --demo` 可在没有手机的情况下使用合成设备。要连接真实设备，请在本人授权的电脑上准备 Android Platform Tools 和官方 [scrcpy-server-v5.2](https://github.com/Genymobile/scrcpy/releases/download/v5.2/scrcpy-server-v5.2)。服务端由操作者另行提供，NaiWa 不下载或安装它。

```powershell
naiwa-phone guide xiaomi
naiwa-phone serve --server .\scrcpy-server-v5.2
```

服务端查找顺序为 `--server`、环境变量 `NAIWA_SCRCPY_SERVER`、PATH 中 scrcpy 程序旁的 `scrcpy-server` 或 `scrcpy-server-v5.2`，最后是对应的 `share/scrcpy/scrcpy-server`。使用 `--adb` 可选择 Platform Tools 中的可执行文件。5.2 官方摘要取自上游 [install_release.sh](https://github.com/Genymobile/scrcpy/blob/v5.2/install_release.sh)，主机在传送前校验，手机端在启动前复核。在仓库根运行 `python -B tools/audit_release.py --usb-server .\scrcpy-server-v5.2` 可在连接前离线核验。参见[无设备预检](DEVICE_AB.md#无设备预检)。

```text
SHA-256  24c077cb675b72adfa759e9d46a561585201a999fba172e196de85c71aae7e56
```

- **USB**　用数据线连接，解锁后在手机上核对电脑指纹。执行 `phone_list_devices`，选择目标别名后用 `phone_checkup` 诊断。可用品牌命令参数为 `xiaomi`、`oplus`、`vivo`、`honor`、`huawei`、`samsung`、`pixel`、`generic`。品牌只决定引导文字和可用的诊断证据。
- **无线调试**　Android 11 及以上，两端位于同一可信 Wi-Fi。执行 `naiwa-phone pair --qr`，在手机的无线调试菜单扫描终端二维码。终端应支持 ANSI 颜色，至少 74 列、37 行。二维码是一轮配对凭据，勿分享终端截图。
- **配对码**　用手机上“使用配对码配对设备”弹窗的地址替换 `PAIR_HOST:PAIR_PORT`。代码通过交互提示输入，经 ADB 的标准输入提交，不写入命令行、任务记录或配置。若 mDNS 不可用，在同一条命令追加 `--connect DEBUG_HOST:DEBUG_PORT`，其中连接端口取自无线调试主页面。已配对的设备可单独用 `--connect-only`。
- **设备选择**　同一手机在 USB 和 Wi-Fi 上有不同的 `device`，同一进程内可按 `physical` 合并。自动选择优先 USB，多台在线需指定目标。不要跨进程保存别名，守护进程重启后应重新列出设备。切换通道前先关闭该手机上的所有旧会话。

```text
naiwa-phone pair --code PAIR_HOST:PAIR_PORT
naiwa-phone pair --code PAIR_HOST:PAIR_PORT --connect DEBUG_HOST:DEBUG_PORT
naiwa-phone pair --connect-only DEBUG_HOST:DEBUG_PORT
```

无线地址只接受本地单播 IP 和显式端口。二维码使用随机服务名和一次性密码。配对只寻找精确匹配的 `_adb-tls-pairing._tcp`，连接时优先校验返回的 GUID。没有 GUID 时只允许同一主机上的唯一 TLS 服务。直接以地址出现的 ADB 路由须匹配 `_adb-tls-connect._tcp` 记录或 `service.adb.tls.port`，若端口与已知旧式 TCP 调试端口一致则拒绝。没有启用 `adb tcpip` 的流程。服务发现与设备属性用于避免误选，无法替代用户对配对设备的核验。需要双向证书校验时使用单独注册的 Companion。

桌面端「停止无线」需要主窗核对当前画面和独占的镜像。无线调试会按原始传输 ID 校验当前目标、设备属性与 TLS 端点，再以完整序列标识发一次[指定连接的断开请求](https://android.googlesource.com/platform/packages/modules/adb/+/refs/heads/android14-release/adb.cpp)。禁止空目标、整机重置、变更手机设置或改用其他地址重试。存在同设备多个无线条目、绑定变化、无法确认唯一服务时不发起。保留配对信息，清除对应的程序内自动重连记忆。回执与清单不一致按结果未知处理。外部服务可能再次发现并连接设备，需彻底关闭请在手机上操作。

## 独立屏与兼容范围

默认 `virtual=true`。要使用主屏，须由用户明确选择 `virtual=false`。若独立屏启动失败、缺少窗口树或应用拒绝在副屏运行，不会改向主屏发送操作。部分应用或系统会自行更改任务归属，启动前检查 `cmd activity stack list`，发现其他屏上有同包任务或无法核对任务时拒绝启动，之后由网关复核目标应用是否在选定屏就绪。

检查同时识别 [Android 10 的 Stack](https://github.com/aosp-mirror/platform_frameworks_base/blob/android10-release/core/java/android/app/ActivityManager.java#L2352-L2372) 和 [Android 16 的 RootTask](https://github.com/aosp-mirror/platform_frameworks_base/blob/android16-release/core/java/android/app/ActivityTaskManager.java#L535-L555)。[系统生成任务名时](https://github.com/aosp-mirror/platform_frameworks_base/blob/android14-release/services/core/java/com/android/server/wm/RootWindowContainer.java#L2308-L2315)可能只提供顶部应用包名。此时仍按完整包名和显示器编号比对，也核对同一行的顶部组件。无法辨识的其他屏任务、冲突屏号和未知格式会中止，不通过短名称猜测目标。

桌面应用列表使用已核验的 scrcpy 5.2 `list_apps=true` 读取本机语言的可启动应用标签。解析器兼容长标题换行，并和所选设备的 `pm list packages` 结果交叉核对。缺少名称、同包异名或含有控制字符的行被丢弃。显示名只用于呈现和本地检索，启动始终使用完整包名。单个屏幕短时缓存最多 1024 项，15 秒后下次查询刷新，无空闲轮询。Companion 单独使用 Android 包管理器，仅支持明确选择主屏。

| 系统 | 能力与限制 |
|---|---|
| Android 10 / API 29 | 支持 USB 和 scrcpy 独立屏视频。系统缺少公开的跨屏 UiAutomation 窗口接口，独立屏不开放 Agent 树和输入。明确选择主屏后可尝试定屏观察及焦点输入。 |
| Android 11–12L / API 30–32 | 可用无线调试和按显示器读取窗口。副屏普通按键走带显示器标识的 SDK 通道。 |
| Android 13 / API 33 | 上游为独立屏请求可信显示及独立显示组，厂商可限制这些能力。 |
| Android 14 / API 34 | 上游请求独立焦点。不可假定全部应用都能获得或维持副屏焦点。 |
| Android 15–16 / API 35–36 | 上游支持将 UHID 与指定副屏关联。只有确认键盘已关联目标显示器后才发送 HID 报告，否则在首个按键发出前使用 SDK 键码。 |
| Android 17 / API 37 | 独立屏启用系统装饰及 `vd_desktop_mode=true` 以适配桌面启动器。多窗口、悬浮窗或遮挡导致归属不明时限制投影。 |

这张表依据本地 scrcpy 5.2 和辅助组件源码、模拟协议及边界测试。未进行实机兼容性或性能认证。系统需提供 Android 兼容的 ADB、媒体编码器与窗口服务，品牌本身不能证明能力。

临时辅助进程依赖系统允许 shell 的 UiAutomation 连接和显示信息读取。上游 `Workarounds.java` 记录了部分 Samsung Android 12 及以上设备读取显示信息对进程配置的依赖。投屏进程和辅助进程各自独立，因此即使视频正常，也应在连接后通过 `phone_checkup` 核对窗口树。不能确认时只开放视频。

## 六项体检

`phone_checkup` 每次返回六项。状态 `observed` 表示已有直接观测，`available` 表示满足候选条件，`unknown` 表示证据不足，`blocked` 表示缺少必要条件。不会用“无害”按键、隐式粘贴、模拟触控或新建显示器验证权限。

| 名称 | 证据 |
|---|---|
| `adb` | 在线授权状态、可定位的传输 ID、Android API。 |
| `video` | 已接收的编码帧，或通过校验的临时 scrcpy 服务端用 `list_encoders=true` 返回的 AVC / HEVC 清单。 |
| `virtual_display` | 先取 `wm size`、`wm density` 的覆盖值，缺失时取对应物理值。已连接时检查实际副屏 ID。 |
| `touch` | shell 的 `INJECT_EVENTS` 授权、系统调试输入属性及服务端拒绝信号。权限存在不保证应用接受触控。 |
| `unicode` | 正在观察的同屏非敏感可编辑焦点。无可确认目标时不输入测试文字。 |
| `accessibility` | 已打开的目标显示器是否返回完整、非敏感结构。不会借用其他屏幕的树。 |

## 连接与视频契约

1. 按 `adb devices -l` 的传输 ID 定位，短命令使用 `-t`，流式请求使用本地 ADB smart socket 的 `host:transport-id`。默认仅使用本机回环地址的 5037 端口，不创建额外 ADB 转发监听器。ADB 子进程不继承 `NAIWA_*` 变量。
2. 临时 DEX 文件使用每次随机生成的远端路径，通过 `app_process` 执行，不调用应用安装、切换输入法或修改系统显示设置。scrcpy 开启自身清理，客户端也只清理自己分配的文件。强制断电或传输丢失可能留下临时文件。缺少 UiAutomation 组件时可投屏，Agent 收到受限视图。
3. 每路随机分配 31 位 SCID。连接 `localabstract:scrcpy_<8hex>`，先开视频套接字并读取零字节握手标记，再开控制套接字。音频、唤醒屏幕、设备名称和剪贴板同步均关闭。独立屏根据系统返回的实际显示 ID 绑定，在会话头就绪后即可连接，无需静止页先出现首个关键帧。
4. 视频先读取 4 字节 `h264` 或 `h265`。随后每包有 12 字节大端头。首位为 1 时，三个 32 位字段依次是会话标志、宽、高，标志只允许 `0x80000000` 和 `0x80000001`。普通媒体包用高 64 位的第 62、61 位表示配置和关键帧，低 61 位为微秒 PTS，余下 32 位为载荷大小。单包最大 16 MiB。重配会使旧操作引用失效。
5. `VideoHub` 接收原始 Annex B，依据实际参数集和随机访问单元重建解码链。链断开后可使用控制消息 17 重置编码器。回环 WebSocket 与浏览器解码规则见 [架构文档](ARCHITECTURE.md)。
6. 触控按实际视频宽高发送，坐标从零开始，右、下边界不包含在内。辅助树保留逻辑像素，网关按当前视频尺寸等比映射。长按和滑动期间检查取消信号，已按下时只尝试发送取消事件。中文和 Unicode 用同线程一次性焦点凭据。只在显式启用本地插件、主屏空树可验证且未出现遮罩时，允许一次性取得本地视觉帧。

| 档位 | 视频长边上限 | 60 fps 目标码率 |
|---|---:|---:|
| `lite` | 960 px | 3 Mbps |
| `quick` | 1280 px | 6 Mbps |
| `balanced` · H.264 | 1600 px | 6 Mbps |
| `detail` · H.264 | 1920 px | 7.5 Mbps |
| `balanced` · H.265 | 1920 px | 10 Mbps |
| `detail` · H.265 | 服从设备编码器 | 18 Mbps |

帧率上限可独立选择 60、90、120，码率随上限等比例调整。编码请求 `max-bframes=0` 和一秒关键帧间隔。编码器和实际屏幕刷新决定最终结果，静止页面不补帧。PTS 积压估计的是相对接收延迟，不能当作绝对端到端耗时。

断线由守护进程按退避计划处理。只有已存在的所有者和原物理设备、原通道、原屏幕类型匹配，且没有人工接管时才可恢复观察。Wi-Fi 仅按已记住的 GUID 寻找唯一 TLS 端点。旧引用、旧会话、审批及结果不明的写入不随连接恢复。

## 授权目录与免安装传输

桌面文件页仅开放 `/sdcard/Download`、`/sdcard/Pictures`、`/sdcard/DCIM` 和 `/sdcard/Documents`。每个根最多下探 16 层，目录路径最多 1024 个 UTF-8 字节。单段名称最多 180 个 UTF-8 字节，要求 NFKC 稳定，拒绝隐藏名、控制字符、Windows 保留设备名、额外分隔符和路径别名。`..`、`Android` 路径段、`/Android/data`、系统目录和白名单外路径均不允许。单文件 1 字节到 256 MiB，每次目录列表最多 4096 项。过大的文件可见但无法取回。只浏览已有目录，协议没有任意命令、安装、删除或重命名旧文件的操作。

| 路径 | 本机约束 |
| --- | --- |
| USB 或已核验无线调试 | 沿用目标屏的 ADB 传输 ID，临时推送同一份 `naiwa-access.jar`，核对手机侧摘要后启动单请求 `FolderService`。目录名、文件名和文件内容只进二进制流。结束后只清理分配给本次请求的辅助文件。 |
| Companion | 从已配对主屏单独建立 TLS 1.3 连接并绑定现有视频租约。仅使用本人当次选择的目录树和显式授权的应用下载项，详见 [Companion 授权步骤](COMPANION.md)。 |
| 离线演示 | 每个画面独立内存目录。四个根均有「示例」入口。全部演示设备共享 256 MiB 目录文件预算，单目录最多 256 个文件。最近访问后 90 秒过期，画面或占用状态变化时作废。 |

USB 端将系统 `/sdcard` 别名解析为主用户存储后，逐级固定目录文件描述符。每级使用 `O_NOFOLLOW`，检查类型、设备号以及描述符对应的完整路径，取回时复核常规文件和链接计数。目录不存在或厂商系统不允许核实路径时拒绝操作。Companion 使用系统文档授权和 MediaStore，不要求全盘权限。两端共享 `access/src/io/naiwa/share/FolderRules.java` 和 `FolderProtocol.java`。

文件请求与视频、触控分别传输。只允许本地桌面在本人可操作的已绑定画面发起，校验设备、屏幕、`epoch`、`stream`、`generation` 和当前占用版本。操作跨代或授权撤销时中止后续分块。文件数据、路径和文件名不进入 MCP 工具、状态快照或任务审计。应用收到未确认的写入结果后不重发，应先刷新接收端。

### NWF1 二进制格式

各整数使用无符号大端。请求头为 `NWF1`、1 字节操作码与 2 字节长度前缀的 UTF-8 目录。操作码 1 列目录，2 发送，3 取回。传输时继续传入 2 字节长度前缀的单一文件名，发送时再带 8 字节文件长度。首个响应字节 1 表示接受，0 表示拒绝，2 表示超出文件大小范围，3 表示目录项数超限。

- 列表返回 2 字节计数，随后逐项返回名称、1 字节目录标志及 8 字节长度。双方都拒绝重名条目和超限响应。
- 发送方分块读取源文件并检查未改变，再提交 32 字节 SHA-256。手机先写入已取消目录链接的暂存文件，校验后才在所选目录新建文件。写入并回读均一致后，回复确认、实际保存名和摘要。USB 使用排他创建，Companion 仅接受系统新建的空普通文件。重名自动另取新名。
- 取回时先收到 8 字节长度、数据和摘要。电脑写到目标目录内的临时位置，核对后以不覆盖方式发布。Windows 使用目标存在即失败的重命名，其他系统使用硬链接。若发布时已有同名普通文件则继续编号。数据以最多 64 KiB 的块处理，文件整体不进入 WebView。

实机串行 A/B 时先只启动免安装轨。主屏保持在测试便笺，在独立桌面窗口打开设备上可用的计算器。分别核对输入落点、最小化及恢复，再在四个目录双向传同一组无敏感样本，核对中文名、重名保留及摘要。关闭副窗和主屏后退出该进程，再按 [增强轨步骤](COMPANION.md) 单独启动 Companion。厂商可能限制调试输入、应用多屏或存储访问，请记录实际拒绝原因。不得自动切换到另一屏或另一传输通道。

## 离线验证

```powershell
python access/build.py --check --android $env:ANDROID_JAR --r8 $env:R8_JAR
python -m pytest -q -W error tests/test_engine_registry.py tests/test_engine_pairing.py tests/test_engine_stream.py tests/test_engine_folders.py tests/test_access_java.py
ruff check naiwa/engine naiwa/studio_files.py tests/test_engine_registry.py tests/test_engine_pairing.py tests/test_engine_stream.py tests/test_engine_folders.py
```

辅助包 SHA-256 为 `ca89bac4ae3f11c387007f2d8c61f1caa9508a7be0120de95cf24ac252583947`。测试使用合成设备清单、临时本地套接字、模拟 ADB、合成视频包及二进制 UiAutomation 服务。目录测试运行真实 JVM 协议代码和内存文件系统，覆盖拒绝越界、重名、回读失败、错误摘要和中断。若测试环境恰好已有 OpenCV 和 NumPy，还会在内存中独立识别二维码。二者不属于引擎依赖。
