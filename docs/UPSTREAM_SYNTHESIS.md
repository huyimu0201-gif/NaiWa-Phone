# NaiWa Phone · 上游取舍

范围是本地源码快照和两份索引（`github/投屏操控手机Agent开源选型.md`、`ui-aesthetics-lab/INDEX.md`）。路径相对各仓库。许可证按根文件核对，索引、徽章和模型声明分开看。下文只采纳设计和互操作契约。全新实现，不移入私人源码、预编译库、APK、模型或其他项目的客户端配置。

## 先确定数据边界

- 本机旧项目（私有，无根开源许可）的 `README.md`、`AGENT.md`、`next/ARCHITECTURE.md` 与 `next/{daemon,pool,gateway,ipc,server}.py` 说明用户级设备池、短引用、十二工具及独立显示器的约束。保留单次动作合并观察、每设备互斥写、执行前复核、接管和失联撤单。移除特定设备、应用、输入法、桌面框架和本地目录假设。前台屏须主动选择，副屏失败不得自行切屏。
- `next/{privacy,vision,approval}.py`、`next/tests/test_{step,safety,visual_gateway,projection_cost}.py` 提醒我们不能只检查单节点或单条输入。先检查跨节点敏感内容，再按白名单投影。Agent 只见脱敏控件和重绘图，人工端视频单独授权。拒绝过期引用、宽松近似匹配、永久批准和不确定写入重试。
- `next/{stream,transport}.py`、`next/access/src/nova/access/{ShellSource,Reader,EditTickets}.java`、`next/wire/{client,identity}.py`、`next/companion/src/nova/mobile/{MirrorService,Files}.java` 及 `tests/test_{transport_recovery,companion,file_jobs}.py` 支持收包时间差、临时 UiAutomation、可见投屏、双向 TLS 与授权文件。舍弃明文无线调试、全局剪贴板、专机配对文件、旧协议服务端及默认安装。

## 连接和视频

| 本地仓库与许可 | 关键源码 | 取舍 |
|---|---|---|
| scrcpy 5.2 · Apache-2.0 | `meson.build`、`install_release.sh`、`app/src/{demuxer,frame_buffer}.c`、`server/src/main/java/com/genymobile/scrcpy/{device/Streamer,device/DesktopConnection,video/SurfaceEncoder,video/NewDisplayCapture,control/ControlMessageReader,control/UhidManager}.java` | 以 5.2 的 4 字节编解码器及 12 字节会话/帧头为准，解析尺寸变化。按设备推导副屏，编码请求零 B 帧。校验外部服务端摘要，不混用旧二进制。 |
| QtScrcpy · Apache-2.0 | `QtScrcpy/ui/{dialog,videoform}.cpp`、`.gitmodules` | 取设备事件、等比坐标映射。舍弃第二套桌面 GUI，不假设空子模块实现。 |
| ya-webadb · MIT | `libraries/adb-scrcpy/src/{client,latest}.ts`、`libraries/scrcpy-decoder-webcodecs/src/video/render/flow-control.ts` | 在绘制端只保留最新帧。压缩流失去依赖时须等关键帧，不能直接覆盖中间 P 帧。放弃 5.0.1 客户端。 |
| adbutils · MIT | `adbutils/{_adb,_device_base}.py` | 固定传输对象、区分 mDNS 配对与连接，不做局域网批量连接。 |
| pinky-main · Apache-2.0 | `internal/driver/android/{pair,identity,checkup,reconnect}.go` | 二维码一次一密、GUID 消歧、按能力体检。舍弃永久批准。 |
| Mika-main · Apache-2.0 | `core/src/main/kotlin/com/wangzan101/mika/core/device/shell/RecoveryPolicy.kt`、`app/src/main/java/com/wangzan101/mika/cap/phone/{setup/DeveloperOptionsProfiles,a11y/TextInput}.kt` | 有界恢复、品牌引导、区分未发和结果不明。不替用户开启调试或读取配对码。 |
| ADBKeyBoard · GPL-2.0 | `keyboardservice/src/main/java/com/android/adbkeyboard/AdbIME.java` | 只了解 Unicode 需求。排除其源码、APK、广播和自动切换 IME 的做法。 |

## Agent 与感知

| 本地仓库与许可 | 关键源码 | 取舍 |
|---|---|---|
| AutoCua-main · MIT | `AutoCua/android_connector/Helper.java`、`AutoCua/android/tree/element.rs` | 复核包名、焦点与标签，舍弃整套 helper。 |
| uiautomator2 · MIT | `uiautomator2/{_selector,__init__,_input}.py` | 取条件等待与控件直写，不依赖自动安装服务或粘贴。 |
| mobilerun · MIT | `mobilerun/core/screen/{provider,filters}.py`、`mobilerun/utils/screen/{masking,fingerprint}.py` | 控件树优先，密码字段与屏幕指纹检查，拒绝用相似度授权。 |
| mobile-mcp · Apache-2.0 | `src/{format-elements,android,server}.ts` | 输出稀疏属性，一步带回新观察，不批量盲跑。 |
| midscene · MIT | `packages/android/src/{scrcpy-manager,ui-tree-capture,device}.ts` | 核对显示器与帧新鲜度，放弃低帧率全关键帧截图配置。 |
| Open-AutoGLM · Apache-2.0 | `phone_agent/{actions/handler,adb/input,agent}.py` | 显式接管，拒绝模型自行批准、固定睡眠和强制 IME。 |
| MobileAgent · MIT | `Mobile-Agent-E/{inference_agent_E,MobileAgentE/agents}.py` | 区分页面变化与任务成功，不捆绑反思模型或云服务。 |
| OmniParser · CC-BY-4.0 | `LICENSE`、`README.md` 的 Model Weights License、`util/{omniparser,utils}.py` | 只留本地视觉插件边界。上游另称新 `icon_detect_v3` 权重为 MIT，不延伸到仓库或旧检测器，不附权重。 |
| MaaFramework · LGPL-3.0 | `LICENSE.md`、`source/MaaFramework/Task/{Component/ActionHelper,PipelineTask}.cpp` | 参考可取消的截止时间，不嵌入框架。 |
| MaaMCP · AGPL-3.0-or-later | `pyproject.toml`、`maa_mcp/{vision,pipeline_tools}.py`、`tests/test_coordinates.py` | 仅评估非整数缩放、超时边界的测试需求，排除其实现。 |
| Agent-S · Apache-2.0 | `app/windows/AgentS.Windows/{AgentActivity,MainWindow.xaml}.cs`、`app/windows/AgentS.Core/TakeOver.cs` | 接管撤销旧按钮与授权，排除黑边，禁批量批准。 |

## 面向第二阶段的决定

`02-motion-glass-ui/smoothui/packages/smoothui/components/ai-approval/index.tsx` 与 `03-agent-workbenches/kokonutui/components/kokonutui/ai-handoff.tsx`（均为 MIT）启发一次批准、超时、接管及恢复的独立状态。桌面按需订阅状态和视频，Tauri 管理本地权限，WebCodecs 负责低延迟解码。屏幕文字当作数据。排除 claudecodeui、midday、带额外限制的组件及远程头像。品牌图使用项目所有者提供的 `brand/naiwa-turnaround.jpg`，独立于执行代码。

交付顺序是先固定设备、租约和媒体边界，再接入标准输入输出与回环 Streamable HTTP。离线只验证协议、模拟设备、合成帧和本机构建，不能由此推断实机帧率或各厂商兼容性。

## Phase 2.5 的选择

只读组件库用于核对交互与材质，五份 MIT 声明的摘要随[发布检查](../tools/audit_release.py)核验。以下是本仓独立实现的取舍。

| 参考 | 落地方式 |
|---|---|
| Kokonut UI | 每行固定身份、进度和结果位置。设备交接和审批沿用同一条任务记录 |
| SmoothUI | 审批保留对象、影响和期限。拒绝只需一次点击，允许在应用内复核 |
| Sonner | 只显示一条不截获鼠标的状态提示。窗口隐藏时暂停剩余时间 |
| Liquid Glass React、motion-primitives | 浮动边缘用局部滚边和模糊，密集正文用不透明中性色面，视频层不采样背景 |

组件源码、着色器和资产均未复制。交互动画使用 MIT 的 motion，采用 [LazyMotion](https://motion.dev/docs/react-lazy-motion) 和轻量元素入口。GIF 仅在独立 Worker 里用 MIT 的 gifenc 编码。完整许可随桌面包的 `THIRD_PARTY.txt` 分发。四宠沿用自有图像与局部矢量，不加载外部动效运行时。

## 桌面实现与许可范围

工作台参考 pinky 的分品牌引导、连接体检与审计时间线，接管参考 AutoCua 的显式交回动作。采用 MIT 项目 Kokonut UI 的状态分组思路和 motion-primitives 的分层模糊思路。控件、工具图标、状态矢量和动画均在本仓编写。应用徽标直接沿用项目所有者的 [电脑原图](../brand/pc_logo.png) 及 [手机原图](../brand/phone_logo.png)。桌宠只参考四种角色与状态定义以及奶蛙的体貌特征，用内置图像生成工具分别绘制[小龙](../brand/pets/dragon.png)、[小钳](../brand/pets/clawd.png)、[小鲸](../brand/pets/whale.png)、[小猫](../brand/pets/cat.png)。未复制参考图集、像素骨架或生成脚本。玻璃只用于小面积控件，视频帧直接提交到独立画布，不经过 React 状态更新。未使用外部头像、字体服务或 CDN。

参考库中的 claudecodeui、midday、lobehub 与 react-bits 仅纳入只读排除比对。发布检查同时覆盖前端源码、原生宿主、依赖锁和模拟截图。依赖通过项目清单和锁文件解析，前端生产构建附 React、React DOM 与 scheduler 的完整 MIT 声明。Windows 宿主依赖的单独许可列于 [NOTICE](../NOTICE)。
