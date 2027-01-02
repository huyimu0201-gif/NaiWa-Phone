# NaiWa Phone · Phase 2.5 桌面与服务接口契约

桌面包与 Python 包保留 `0.2.0` 版本，Companion 为 `0.2.5`。本地控制路径固定为 `/v1/desktop`，视频协议固定为 `NWV1`。实现入口分别是 [http.py](../naiwa/http.py)、[desktop.py](../naiwa/desktop.py)、[video.py](../naiwa/video.py)。本文件中的 JSON 使用 UTF-8。示例中的尖括号值由运行时提供。所有屏幕文字都作为不可信的纯文本。

## 数据流和所有权

```text
MCP 客户端 ── stdio 子进程 ──┐
MCP 客户端 ── HTTP /mcp ─────┴─ Session ─ Client ─ Lease ─ Policy ─ Journal
                                              │
本地控制台或原生桌面 ── /v1/desktop ─ Desktop ─ Pool ─ Device ─ Surface
                                                              ├─ Endpoint
                            WebCodecs ← /v1/video ← VideoHub ──┘
```

- [Pool](../naiwa/pool.py) 只在需要时发现设备。`initialize` 和 `tools/list` 不碰手机。`device` 标识一条路由，`physical` 在同一守护进程中合并可确认的 USB、Wi-Fi 身份。ADB 别名按进程密钥生成，重启后重新发现。Companion 使用本地登记的中性别名。自动选择优先 USB，多个物理候选时返回 `select_device`。
- 一台物理设备共用写锁、输入历史、审批门、`epoch` 和变更计数。多个 Agent 可以同时持有租约。一个 Agent 连接一次只持有一块屏幕。一次写操作占用写锁直到回读完成。审批期间释放 I/O 锁，其他客户端仍可观察。设备间互不排队。
- 同设备的主屏和独立屏各有至多一个 `Surface`。同屏同档位共享编码器，最后一个持有人离开后释放。换路由或同屏改参数先关闭旧持有人。ADB 与 Companion 缺少可信的共用硬件标识，故一个守护进程只允许一种通道持有租约或保持接管。体检期间临时占用对应通道，人工接管期间暂停该设备体检。切换通道须先在本地解除接管并释放旧租约。该限制不影响同通道多设备。
- `Surface` 每次启动创建新的 `VideoHub.stream`。同流中 `generation` 随重配、参数集变更或 PTS 回退递增。`session` 绑定一次设备租约，`ref` 绑定一次观察，与 HTTP 会话标识分离。重连后即使宽高相同，旧视频票、旧点击、旧租约和审批也失效。
- 守护进程约每 400 ms 调度一次维护。仅重连有持有者、无人工接管且身份、路由和屏幕类型仍匹配的连接，失败退避从 0.5 秒增长到 16 秒。无线只按记住的 GUID 恢复。重连恢复观察能力，绝不重放写操作。
- `AndroidProvider` 按传输 ID 对接 scrcpy 5.2 和临时 UiAutomation 辅助进程。[引擎文档](ENGINE.md) 列出原始协议、系统差异与六项检查。`CompanionProvider` 仅联系显式登记的双向 TLS 对端，控制、媒体与目录传输分开连接。[Companion 文档](COMPANION.md) 描述注册、自签名、中文输入与分范围共享。

## 守护进程和本机权限

1. 原生端启动 `naiwa-phone serve --no-console --port 0`。可增加 `--demo` 仅运行合成设备。通过子进程环境给出随机 `NAIWA_DESKTOP_TOKEN`，不要放入启动参数。可另供 `NAIWA_MCP_TOKEN`。每项使用不同的高熵值，格式为 `[A-Za-z0-9_.~-]{32,256}`，建议使用至少 32 个随机字节的无填充 base64url。启动方不应把环境变量转交给 WebView 或 Agent 子进程。
2. 服务仅绑定 `127.0.0.1`。可从启动进程的标准错误首条 `NaiWa Phone · http://127.0.0.1:<port>/mcp · …` 读取端口，也可指定固定本机端口。缺失的令牌由守护进程随机生成。只有主动提供了桌面令牌的原生端才能在无控制台时承担审批。服务不会把桌面令牌写入发现文件。
3. [platforms.py](../naiwa/platforms.py) 使用 `owner.lock` 排除同一运行目录中的第二个守护进程。`agent.ipc` 只公布 Agent 端口和权限，原子写入。Windows 默认位于 `%LOCALAPPDATA%\NaiWaPhone\run`，使用当前用户 DPAPI。其他系统使用 `$XDG_RUNTIME_DIR/naiwa-phone` 或用户状态目录，目录、文件分别限制为 `0700` 和 `0600`。若自定义 `--runtime-dir`，守护进程和 stdio 须一致。该设计信任本机用户及受信任的原生宿主，不能隔离同一用户下可任意执行代码的程序。
4. 所有网络端点只接受本机 IPv4 回环来源，唯一 `Host` 须为 `127.0.0.1:<port>` 或 `localhost:<port>`。拒绝 URL 查询参数和 `Content-Encoding`。HTTP 使用唯一 `Authorization: Bearer <token>`。Agent 与桌面权限不可互换。两个 POST 路径均拒绝浏览器 `Origin`，原生程序应禁用代理和跨站重定向。`Content-Type: application/json`，最大 131072 字节，读请求体限时 5 秒，不接受重复键、数组批次或非标准数值。
5. 桌面前端只拿单次视频票和经审核的状态字段。由 Tauri 原生端校验窗口、来源以及明确用户操作，再转发窄范围命令。禁止向 WebView 暴露通用 HTTP 代理、任意命令执行、永久批准或令牌读取。原始投屏可能包含私密信息，窗口关闭或失联须清空画布并释放帧。
6. 托管子进程增加 `--parent-stdin` 并保留专用匿名管道写端。该选项与控制台互斥，守护进程丢弃管道数据，只在 EOF 或读取失败时开始关停。退出时撤下 `agent.ipc`、停止监听、撤销会话和待决动作、关闭视频与设备池。Windows 主窗口关闭时隐藏到托盘，保留写端和本地 MCP 服务。左键单击、双击托盘图标或再次启动均恢复原窗口。托盘退出时释放写端，Windows 作业对象负责回收本次启动的子进程。独立运行不传此参数。
7. `--demo` 只实例化内存设备。`--demo-count` 接受 1–16，`--demo-motion` 仅在 `serve --demo` 生效。动态演示按需发布离线编码样片，体检值依据演示状态生成。无设备探测、配对广播、真实手机输入或真实客户端配置发现。

## Agent 面

默认进程名和 MCP 名称为 `naiwa_phone`，兼容 `nova_phone`。`stdio` 每行一条 UTF-8 JSON-RPC 2.0，标准输出只写协议。常规 stdio 首次调用才经 `agent.ipc` 连接共享本地 HTTP，独立 `stdio --demo` 全程使用内存。一个 stdio 客户端对应独立的 HTTP 会话。EOF、显式取消和连接丢失均撤销待审操作。

### Streamable HTTP

| 请求 | 响应 |
|---|---|
| `POST /mcp`，Agent 令牌，无会话，`initialize` | `200`，返回 `Mcp-Session-Id`。协商 `2025-11-25`、`2025-06-18`、`2025-03-26` 或 `2024-11-05`。未知版本提议首选版本。 |
| `POST /mcp`，带会话，`notifications/initialized` | `202` 空响应。后续附相同 `Mcp-Session-Id` 和协商的 `Mcp-Protocol-Version`。版本冲突返回 `400`。 |
| `POST /mcp`，`ping`、`tools/list`、`tools/call` | `200`。`Accept: application/json, text/event-stream` 时返回一个 JSON 对象。仅请求 SSE 时为一次 `event: message`、`data: <JSON>` 后跟空行并结束。 |
| `POST /mcp`，`notifications/cancelled`、`params.requestId` | `202`。只取消本会话的对应在途请求。 |
| `DELETE /mcp`，带会话 | `204` 并释放此会话。未知或已超时的会话返回 `404`。 |
| `GET /mcp` | `405`。服务端不维持额外的 SSE 推送通道。 |

最多 64 个 HTTP 会话，空闲 600 秒后回收，无在途请求时生效。同一会话内请求 ID 不重复，限非空可打印字符串或安全整数，至多 65536 个不同 ID。`server/discover` 返回 `-32601`，客户端可回退到上述握手。传输断开或会话失效不会自动重试当前工具调用。stdio 桥在下一次显式调用时可新建连接。

工具定义以 [contract.py](../naiwa/contract.py) 和 `tools/list` 为准，不接受未声明字段。工具成功的对象同时给出 `structuredContent` 和紧凑 JSON 文本，列表用 `{"result":[…]}` 包裹结构化内容。图片另给 `image/jpeg` 块。业务拒绝使用 `isError=true` 与短错误代码。无可自由执行的 shell、文件、审批或恢复工具。

| 工具 | 参数和行为 |
|---|---|
| `phone_list_devices` | 无参数。返回 `devices[]`，含 `device,route,state,brand` 和可用的 `physical,api`，无序列号和地址。 |
| `phone_checkup` | 可选 `device,route,virtual`。返回 `guide` 和六项 `checks[]`，每项含 `name,status,detail`。不通过发送输入探测。 |
| `phone_connect` | 可选 `device=""`、`route="auto"`（`usb/wifi/secure`）、`virtual=true`、`profile="balanced"`（`lite/quick/detail`）、`codec="h264"`（`h265`）、`fps=60`（`90/120`）。返回尺寸、显示器、`session`、`task` 和传输状态。 |
| `phone_step` | `action` 为 `read`（默认）、`launch`、`click`、`key`、`text`。写入须提供 `session` 和 `target`，分别表示包名、最新引用、键名或普通文本。一次动作及回读，最多 36 个控件，无图片。 |
| `phone_see`、`phone_elements` | 前者可传 `wait_ms`（默认 0），只返回重绘的 JPEG 与按钮。后者支持 `mode=ui/ocr` 和 `query`，最多 100 个安全元素。兼容模式都优先使用树，视觉回退需显式启用。 |
| `phone_find_package`、`phone_launch` | 查询用 `query`。启动用 `session,package`，默认等待上限 2000 ms。跨屏任务归属不清时停止。 |
| `phone_click` | `session,ref`，可加精确匹配的 `expected_title,expected_text`。 |
| `phone_tap`、`phone_swipe` | `session,width,height,x,y`。滑动另有 `x2,y2`。可设 `ms`，范围 10–5000，默认 35 或 300。坐标为视频像素。 |
| `phone_key` | `session,name`。键名为 `back,home,recent,enter,delete,tab,up,down,left,right,space,escape`。 |
| `phone_text` | `session,text`，可选 `mode=insert/replace/clear` 和 `expected_title`。清空时传空串。聚焦编辑框单次写入，回读核验。 |
| `phone_handoff`、`phone_close` | 前者传 `session`，撤销本设备所有 Agent 的动作权限。后者无参数，只释放本客户端，返回 `Closed`。 |

常规动作的 `wait_ms` 范围 0–5000，默认 750。派发后立即复查，未就绪则按无障碍事件等待，分段不超过 150 ms。该参数限制等待，不限制审批或不可中断的设备 I/O。`elapsed_ms` 为 `phone_step` 总耗时，`dispatch_ms` 为设备操作耗时，`control_ready_ms` 为派发返回后到观察就绪的时间。`ready`、`verified`、`new_frame` 含义独立。`refreshing=true` 仅重新观察。`dispatch_outcome_unknown` 或连接丢失后禁止自动重放。`observe_again/stale_reference/stale_session/stale_epoch` 需要重新获取观察。`human_control` 仅可由本人恢复。

## 桌面原生 IPC

`POST /v1/desktop` 使用桌面令牌，每次提供包含 `op` 的单个 JSON 对象，响应为直接的 JSON 对象。HTTP `400` 表示无效输入，`401` 为角色或凭据错误，`403` 为不允许的主机、来源或查询参数，`409` 为状态冲突或操作失败，请求体超时、过大、类型错误分别返回 `408`、`413`、`415`。业务冲突的正文为 `{"error":"<code>"}`。输入结果不明时先核对画面，勿重发。

[命令表](../naiwa/studio.py) 对每个 `op` 分别限制必填字段、可选字段和 JSON 类型，拒绝额外字段、`null` 和布尔值冒充整数。下表描述**原生宿主与守护进程之间**的协议。WebView 经宿主独立校验、原生确认和字段筛选，不能直接调用此路径。所有屏幕绑定均使用实际设备别名与 `virtual` 布尔值。表中“画面绑定”表示同一层级的 `device,virtual,epoch,stream,generation` 五个字段。

| `op` | 同一对象的其他字段 | 成功响应 |
|---|---|---|
| `devices` | 无 | `{"devices":[…]}`，同 `phone_list_devices` |
| `status` | 无 | `panes,surfaces,pending,handoffs,tasks,agents,approval_mode` 组成的状态快照 |
| `open` | 可选 `options` 对象，等于 `phone_connect` 参数 | `{"pane":"<opaque>","device":"<alias>","virtual":true}`，持有镜像，不自动接管 |
| `open_app` | 画面绑定及 `package` | 校验主屏，独占新建的虚拟屏，在该屏发起一次启动，回读成功后返回 `pane,device,virtual=true` |
| `close` | `pane` | `{"closed":true}`，释放该窗的持有权 |
| `stop_wireless` | 画面绑定及 `pane,route,confirmed=true` | 仅主窗，当前 `wifi` 或 `secure`。接受或可能已发送后返回 `closed=true,stopping=<是否已确认>`，后者为假时需到手机核对 |
| `takeover`、`resume` | `device`，可附 `virtual`，恢复必传已显示的 `takeover_seq` | 返回提交时的 `human,busy,epoch,takeover_seq`。同一物理设备共享接管序号。每次显式接管都递增，提交恢复时原子比对，过时返回 `stale_takeover` |
| `intercept` | `device,virtual,epoch,stream,generation` | 仅消费占用时的手势。返回当前 `human,busy,epoch,takeover_seq`，不接受坐标或动作。画面变更、已接管或占用者离开时不派发输入 |
| `decide` | `device,id,allow`，`allow` 必须为布尔值 | `{"accepted":true}` 表示收到首次有效回答。过期、重复或已撤销时为 `false` 或 `409` |
| `approval_mode` | `mode` 为 `payments-only` 或 `strict` | 返回 `approval_mode`，偏好仅影响后续决策 |
| `input` | `device,virtual,epoch,stream,generation,action,arguments`，可选 `after_touch` | `{"dispatched":true}`。允许本人在空闲或已接管时直控，校验画面代次和输入目标，不经过 Agent 页面分类 |
| `video_ticket` | `device,virtual`，须有活动屏幕 | `{"ticket":"<one-shot>","expires_ms":10000,"path":"/v1/video"}`，最多同时保留 64 张未用票 |
| `report` | `task` | `{"html":"…"}`，只查当前进程已登记的任务，不能传文件路径 |
| `checkup` | `device,virtual` | `device,virtual,route,brand,guide,checks`，体检仅观察，不按键、不点击、不写字，接管时拒绝 |
| `guide` | `brand`，可选整数 `api` | 本地 `name,developer_options,troubleshooting,usb,wireless`，无需连接设备 |
| `apps` | `device,virtual,query`，可选布尔值 `refresh` | `packages` 保留原列表，`apps[]` 提供 `package,name`。手动刷新跳过并替换 15 秒 ADB 标签缓存，读失败后不复用旧列表。只在已打开的屏幕搜索，过滤受限应用和非法包名 |
| `file_list` | 画面绑定及 `directory` | `entries[]` 只含 `name,dir,size`，每次最多 4096 项 |
| `file_push`、`file_pull` | 画面绑定、原生选择的本机绝对路径 `path`，目录模式再加 `directory`，拉取时另加 `name` | `bytes` 和目录模式下实际落盘的 `name`。不带目录只支持显式授权单文件及演示回环 |
| `copy` | 画面绑定 | `{"text":"…"}`，仅给原生宿主处理本次明确复制的安全选区 |
| `pair_qr` | 无 | 返回一次性配对状态和待扫码矩阵 |
| `pair_code` | `address,code`，可选 `connect` | 返回配对状态，`code` 是六个 ASCII 数字组成的字符串 |
| `pair_connect` | `address` | 返回已配对设备的连接状态，只使用连接端口 |
| `pair_status`、`pair_cancel` | `id` | 返回指定尝试的最新状态，不重复提供矩阵 |
| `config_preview` | `client`，可选 `name,source,replace,original` | `client,name,changed,preview,diff,merged`，其中 `merged` 只给原生宿主 |
| `rehearse` | `scenario` 为 `team`、`review`、`handoff` 或 `stop`，非停止场景可同时指定 `device,virtual` | `{"started":true}`，仅限主动开启的纯演示环境，经真实网关申请审批或交接，不能代答或恢复 |

首次启动依次请求 `host` 和 `status`，同一时间只允许一次握手。失败时，可见窗口分别等待 0.5、1、2 秒重试，也可点击「重试连接」。真机设备列表由用户主动刷新，首次查找前显示「尚未扫描」，查找完成后区分零设备、离线和等待手机授权。

`status` 是快照接口。前台按需刷新，待审批 350 ms、协作 450 ms、已连接空闲 1500 ms，无目标时 2400 ms。切后台停止轮询并清理订阅。设备列表单独刷新，不随画布刷新。

- `panes[]` 为原生端已持有的镜像窗口，每项与 `open` 响应同形。原生端重启或丢失开窗回执时，可按该清单恢复或释放旧窗口。HTTP 断线会撤销仍在等待的输入并回收迟到的窗口。
- `surfaces[]` 含 `device,virtual,display,human,busy,epoch,takeover_seq,online,owners,video,route,profile,codec,fps,capabilities`。离线时 `display` 可为 `null`。`video` 结构与下述视频统计相同。`capabilities` 提供 `files,power,shortcuts,touch` 布尔值，反映通道能力，`control` 为 `available,blocked,unknown`，分别表示可操控、只读和待核验。只读仍可使用单独授权的文件通道。实际操作需通过实时校验。`busy` 来自设备的存活 Agent 租约，`human` 表示显式接管。`demo_view` 只包含演示应用包名、计算结果、编辑框焦点和长度。
- `handoffs[]` 为受接管的设备别名。`handoff_controls[]` 同时提供 `device,takeover_seq`，即使最后一块屏幕已关闭也保留本地恢复入口。宿主为显式接管单独保留两个请求位置，普通请求上限为 16。服务端在独立线程池中执行接管，无须等待手机 I/O。恢复请求不可自动换用较新的序号重试。
- `agents[]` 含 `task,client,device,virtual,phase,steps,action`，只登记已获得实际租约的任务。`client` 是 MCP 初始化时自报的显示提示，归一到 `codex,claude,cursor,dsh,agy,muse,agent`。按完整产品前缀识别名称，例如 `google-antigravity` 和 `antigravity-ide` 都归为 `agy`。未知客户端统一为 `agent`。stdio 也只转发归一值。任何名字均不授予权限。`working` 表示持有租约、可继续，`approval_pending` 关联本次待决任务，`handoff` 覆盖整台设备，`denied` 表示用户已拒绝，`error` 表示调用失败，`done` 在关闭或断开后保留约 6 秒。若最后一次操作被拒绝、失败或结果不明，关闭时移除该活动项，审计保留拒绝或错误状态。最多保留 128 条，界面按 `task` 关联审批和审计，不能使用显示名作为身份或批准依据。
- `pending[]` 含 `device,virtual,display,current,operation,package,task,id,binding,reason,expires_in`，可有 `target`。`current` 由服务端核对实时目标。`expires_in` 是单调时钟上的剩余秒数。`target` 可为筛选后的按钮标签、坐标、键名或包名，不含输入正文。`binding` 由本次动作和证据加随机密钥计算，不能作为批准凭证。用户只对选中的 `id` 回答一次。批准后网关仍会复核客户端存活、窗口指纹、完整目标、显示代次及风险类别。
- `tasks[]` 含 `task,steps,storage_failed,device,brand,client,time,phase`。默认持久化到运行目录的 `tasks/<task>.jsonl`。记录含序号、UTC 时间、设备别名、固定品牌、客户端类别、工具、动作、结果、风险、决定和耗时。记录人工接管与恢复，不含原始硬件标识、画面、票据或输入正文。内存索引最多 128 个任务，每任务最多 1024 行紧凑记录。持久化失败阻止该任务后续写入。完整报告从逐行验证的文件读取，最多 16 MiB。

### 关闭镜像和停止无线

关窗、断开镜像、取消配对和请求停止无线互相独立。桌面点「停止无线」时记住当前设备、显示器、窗、路由、代次与控制权。用户在应用内核对影响后确认。原生端只接受主窗持有的实际镜像，服务端在设备锁内复核画面、唯一持有者和设备独占状态，并与文件传输互斥。存在其他镜像、Agent 租约或正在传送的文件时拒绝。无此 MCP 操作。

- Android 无线调试核对当前传输 ID、设备和唯一端点，仅断开这台电脑上对应的 ADB 无线连接，不关闭手机系统设置。可能影响共享该连接的其他程序。USB 和无法验证的传输不可操作。
- Companion 仅接受当前双向 TLS 控制会话中与租约匹配的专用指令，可结束只读分享，不获得操控权限。收到确认表示手机已接受停止本轮投屏与监听的请求。旧版明确拒绝时仍能观看。两条路线均保留配对。
- 传输结果不明时服务端释放此窗，阻止自动重连。若原生端未能收到服务端回执，仅查询状态对账，禁止重发，不声称已停。旧帧、已替换的窗或核验失败不会触发停止。

### 审批、人工操控与交接

[安全策略](SAFETY.md) 沿用默认配置名 `payments-only`。交易、发送、删除、覆盖、提交、验证码请求、敏感授权、跨应用组件、受保护页面和视觉候选均需单次审批。严格模式还复核长按、编辑键和未知目标。两档均对检测到的密码框、支付密码和 PIN 键盘返回黑屏及空控件，禁止派发。审批无法覆盖屏幕遮罩、焦点不符或证据失效。偏好写入服务私有目录，损坏时按严格模式处理。

[应用内审批](../desktop/src/Handset.tsx) 按请求 ID 隔离。拒绝只需一次明确点击，无需再读手机目标。机主核对画面后点一次「复核并允许」，仅放行该请求。只有物理设备、显示器、实绘代次、服务端目标和演示应用均相符才允许确认。Compact 可按住查看画面，此时输入仍锁定。跨窗审批从主窗定位并恢复真正的目标窗，主窗可拒绝，不能替副窗放行。过期、断线、切页或证据变动时阻止放行。目标失配时可拒绝并要求重新观察。放行前和实际派发前分别复核。`denied` 在泳道、状态、回放和 HTML 中都显示为“已拒绝”。若最后一步被拒绝，断开连接即移除活跃泳道，历史保留拒绝结果。`phone_close` 的关闭事件另计。

[直控逻辑](../naiwa/desktop.py) 按设备共享占用状态。`!busy || human` 才可直接写入。没有活跃租约时首击生效，即使列表暂时保留已结束的泳道。Agent 已占用时，第一次按下只发出 `intercept`，收到新 `epoch` 后允许下一次手势。宿主通知同设备其他窗同步控制权。空闲画面送出 `input` 后若有 Agent 抢先加入，服务端在持有占用锁时改为接管并报告 `auto_takeover`。最后一个 Agent 离开时旧手势失效，即使随后又有 Agent 加入也不能接管新任务。手势中途有 Agent 加入则取消旧触点。任何拦下的动作都不入待补发队列。恢复后 Agent 必须重新观察。

`input.action` 为 `tap,swipe,key,text,launch` 时，`arguments` 使用对应 MCP 工具的参数，去掉 `session` 和 `wait_ms`。`epoch` 取自当前设备状态，`stream,generation` 来自已实际画出的画面。原生端须在接管、销毁、重连或重配后丢弃未处理的输入队列。`apps.query` 在电脑端按字面匹配名称和包名，允许 0–80 个可打印字符，拒绝星号。最多返回 512 项。系统标签通过启动器和 PackageManager 取得，仅展示可验证的本地名称，过滤重名冲突、控制字符和用包名充当名称的记录。`launch` 只发往当前屏。`open_app` 仅从主屏发起，同设备虚拟屏必须空闲。新显示器编号必须大于零，2 秒内须回读到目标前台应用，失败释放新租约，不向主屏重试。等待副屏首帧时，`status` 可以读取已提交的主屏信息和实时帧统计，不发布尚在启动的副屏。启动前检查其他屏幕是否已有该任务，无法核实也会中止。Companion 只提供主屏。

```json
{"op":"input","device":"demo-1","virtual":true,"epoch":1,"stream":"<stream>","generation":1,"action":"tap","arguments":{"width":360,"height":640,"x":120,"y":252,"ms":35}}
```

- `power` 只接受 `{"on":true}` 或 `{"on":false}`。ADB 只允许明确打开的主屏，避免通过独立屏改变真机主屏电源。演示只改变本地标志。
- 机主本地快捷键仅支持全选和换行。ADB 直接发送本屏按键。手动插入短 ASCII 文本走 scrcpy，USB 主屏非 ASCII 输入优先使用标准编辑器，没有可用焦点凭据时可经机主选定的「NaiWa 电脑键盘」插入。Companion 加密通道把机主操作绑定在当前投屏会话，按键与手势不需要 Agent 的观察凭据。文本发送结果不明时不重试。复制须有明确、非空、边界合法的 UTF-16 选区，正文和选区均须通过敏感信息检查。Windows 宿主另验前台 Ctrl+C、剪贴板版本与当前画面。
- `touch` 仅 ADB 实时触控使用，`arguments` 必须完整给出 `pane,id,phase,width,height,x,y`，像素坐标与本帧尺寸一致。`id` 为每次按下新建的 8–64 位 ASCII 字母、数字、短横线或下划线，`phase` 依次为 `down`、零次或多次 `move`、`up` 或 `cancel`。按下须有该窗持有的活动屏幕、实际视频订阅和已发布帧。每台设备同一时刻一个触点，按段校验画面、坐标与控制权。切窗、恢复、视频断开、失去输入连接、流重配、冲突写入、校验失败或超过 5 秒时撤销触点。仍可写入的原连接发送 Android `ACTION_CANCEL`，绝不向新连接补发。演示及 Companion 使用 `tap,swipe`。
- [目录传输](../naiwa/studio_files.py) 同时绑定画面、设备占用代次和当前窗口。白名单只含 `/sdcard/Download`、`/sdcard/Pictures`、`/sdcard/DCIM` 和 `/sdcard/Documents` 及其安全子目录。路径最多 16 层子目录，拒绝歧义分隔、穿越、特殊文件、链接、`Android` 路径段和 Windows 重解析点。[NWF1](../naiwa/engine/folders.py) 逐块传输 1 B 至 256 MiB，核对 SHA-256，同名追加编号且独占发布。ADB 走临时辅助进程，Companion 走独立双向 TLS，授权范围由手机选择。Android 11 及以上的 Download 根目录仅开放明确授权的本应用下载项，其他文件须用获授权子目录或 32 MiB / 90 秒的单文件授权。详见 [Companion 范围与系统限制](COMPANION.md)。Agent 没有文件工具。

#### 连续触控的延迟边界

[本人触点](../naiwa/studio_touch.py) 的 `down,move,up` 直接通过已绑定显示器的 scrcpy 控制通道发送，不做控件树往返。按下和每段位移都要匹配本窗、视频尺寸、代次、活跃订阅和当前接管权，`cancel` 立即撤销。手机端应用变更、系统装饰窗口和控件缺失不会打断本人滑动。Agent 仍须重新检查同一租约、同一显示器和新鲜画面证据。

[Android 辅助进程](../access/src/io/naiwa/access/Main.java) 的 `wait` 只比较事件计数。未收到变化事件无法确认当前前台包、敏感窗口和遮罩，亦不能代替新观察。密集控件树、无线链路或 Android 端排队均会增加实际输入延迟。视频帧率、控制回执与画面反馈是三个独立指标。[控制回环测试](../tests/test_studio_loopback.py) 只测本机 HTTP、合成 UiAutomation 及控制报文往返，真机应另测输入到下一帧呈现的延迟。

### 体检、引导与无线配对

`checks[]` 每项含 `name,status,detail`，依次覆盖 `adb,video,virtual_display,touch,unicode,accessibility`。区分 `observed`、`available`、`unknown` 与 `blocked`，未观察的能力不能显示成已验证。`guide.brand` 可选 `xiaomi,oplus,vivo,honor,huawei,samsung,pixel,generic`。`api` 范围 1–99，低于 30 时提示使用 USB。Companion 或静态演示可附 `guide.steps`。

[配对状态机](../naiwa/studio_pair.py) 仅允许一个前台尝试。真机须本人在工作台的自绘确认层确认，地址为明确的局域网单播 IP 和端口，IPv6 使用方括号。配对码模式下可附同一地址的不同连接端口。配对码只交给 ADB 标准输入，不进参数、状态或日志。仅跟随本次服务名或已核验的设备标识，不遍历网段。

响应含 `id,phase,demo,expires_in`，按需附 `device` 别名或固定 `error` 代码。`phase` 为 `waiting,paired,connected,error,expired,cancelled` 之一。`paired` 表示配对成功但仍需手动提供连接端口。只有 `pair_qr` 首次待扫码回复携带 `matrix`，每行是 29 个 `0` 或 `1`，共 29 行。界面四周保留至少 4 格白边，禁止保存或记录矩阵。演示二维码使用无法触发无线调试的离线内容。

二维码、配对码、单独连接的最长有效期分别为 90、20、12 秒。面板显示时以 `pair_status` 更新，12 秒无心跳会终止等待。取消按钮独立于生成表单。点击后同步清空矩阵、剩余时间及本次尝试，拒收旧状态回复，迟到的创建回执只会被取消。关闭面板发送 `pair_cancel` 并清空二维码和输入内容。取消可阻止后续步骤，不能撤回已经送交 ADB 的操作。超时、断线或结果不明均不自动重试。

### 本地剧本与配对

[剧本 v1](PLAYBOOKS.md) 不增加 MCP 工具。仅主窗口可通过 `playbook_list/save/import/export` 管理本地定义，导入与导出路径由原生对话框取得。服务将内容摘要绑定到经过检查的定义。授权 `playbook_start` 和推进 `playbook_advance` 都要求当前镜像的设备、屏幕、代次、流和视频版本。每步单独检查运行 ID、修订号、前台应用和现场控件。结果可经 `playbook_status` 读取，`playbook_cancel` 或最后一个关联镜像关闭会撤销运行。派发使用同一 Gateway、审计和接管机制，并强制严格审批。运行态不写盘。

`enroll_companion` 仅在真机主窗口可用。三步向导使用一次性公钥封装口令，宿主仅在原生文件对话框读写限定名称的公开证书。完成双指纹核对后，服务在本机生成配置并登记通道。详见 [Companion](COMPANION.md)。

### MCP 配置预览、写入与回滚

真机模式打开「MCP 配置」时，`mcp_scan` 只检查 [7 个固定配置文件](../desktop/src-tauri/src/files/mcp.rs)及其本机自检记录，不枚举目录、项目、进程或自定义路径。离线演示不探测。拒绝网络盘、重解析点、硬链接和超出 128 KiB 的文件。扫描不执行客户端命令，不解析其他服务的环境变量和请求头，不向守护进程或 WebView 发送原文。

- 「已注册」表示识别到本机 stdio 注册。旧启动路径会提示手动核对。
- 「桥自检通过」要求上次自检成功，配置内容、文件修改时间、启动器路径和版本仍匹配。每个客户端在本机分别保存摘要、时间、版本和自检阶段。撤销到期不会改变验证结果。点击「自检」会通过桌面本地命令 `mcp_verify` 重新检查。
- 「正在使用」还要求该客户端名下存在活跃任务和手机操作记录，并且对应屏幕在线、忙碌且未被本人接管。名称由客户端自报。Claude Code 与 Claude Desktop 使用相同的名称，无法把活动归到其中一方。

`mcp_preview` 只收客户端枚举。守护进程从空白模板生成注册，原生端仅允许新增，保留原文、BOM、注释和换行。Diff 标明字节偏移、长度、换行和 DSH 空序列替换，展开可核对由模板生成的完整新增片段及启动路径。同名冲突、无法可靠解析的格式需人工核对。机主确认后，`mcp_write` 需要前台手势与一次性预览引用，按下文相同规则备份、原子替换。再用工作台受信启动器打开短期 stdio 会话，仅发送 `initialize`、`notifications/initialized` 和 `tools/list`，不调用任何手机工具。验证失败仍呈现写入回执和撤销入口。`mcp_undo` 按客户端分别保存一次性回执，同一会话内有效 300 秒，恢复前核对备份及当前文件内容。

`config_preview.client` 可选 `codex,claude-code,claude-desktop,cursor,dsh,agy,muse-code`，`name` 默认 `naiwa_phone`，兼容 `nova_phone`。`source,replace` 是默认关闭的布尔值。`original` 是宿主从用户明确选中的文件读取的 UTF-8 原文，可含 BOM，省略时从空白内容生成。请求仍受 131072 字节 JSON 上限约束。守护进程只调用 [无损合并函数](../naiwa/config.py)，不查找或写入配置文件。冲突默认拒绝，明确替换仍只更新可安全合并的自有字段。

`preview` 从空白输入独立生成，`diff` 仅展示本注册项的变化，源码模式用 `<Python>` 和 `<checkout>/run.py` 隐去绝对路径。`merged` 含保留原文的完整文件，只留在原生层。WebView 只接收安全摘要和 300 秒单次引用。`config_apply` 另存副本，仅新建文件。`config_write` 需要用户明确确认，重读核对原文，独占创建 `.bak`，重名依次使用 `.1.bak` 等新名称，再用同目录临时文件原子替换。`config_rollback` 需再次确认，仅限最近一次手动写入的有效引用，300 秒内核对现文件和备份后逐字节恢复。复核卡始终绑定成功回执中的客户端、注册名和时间，临时隐藏其他客户端的预览。保留备份，遇到并发修改或备份字节变化就停止。守护进程与 MCP 均无客户端配置写入接口。测试只用临时目录。

## 交接、拒绝和触控的并发边界

- 演示与 Companion 在抬起时提交非连续手势。若按下时本设备空闲，按住期间同一画面收到 Agent 占用状态，渲染器只消耗这次手势并请求一次接管。切窗、失焦、应用换页、改变代次、超时或出现审批时放弃手势。[桌面测试](../tools/probe_desktop.py)同时检查接管次数与真实发送的 `input` 次数。
- [审批门](../naiwa/safety/approval.py)在请求仍有效时只接受一次明确决定。已接受的拒绝保持终态，等待线程稍晚醒来、接管、断线或撤下审批界面失败都不改写结果。允许仍受时限、连接、代次及目标复核约束。由某个 Agent 发起交接时，发起方记录 `phone_handoff`，本设备其他活跃任务记录 `peer_handoff`，恢复时各记一次 `desktop_resume`。已结束和其他设备的任务不追加这些事件。
- [USB 触点](../naiwa/studio_touch.py)成功抬起后最多保留一份 1 秒内有效的回执。仅对正在等待抬起确认时到来的键盘输入，桌面在本次手势结束后最多等 1 秒、最多保存 12 个动作，确认成功后逐项带上原触点编号 `after_touch`。可用动作限于 `text`、`key` 和 `shortcut`。提前到达后端的请求直接拒绝。点击、拖动、剪贴板和接管手势不进这条队列。
- 本人触摸按下、移动和抬起直接经过设备与画面代次校验，无需等待窗口树。短按后若有缓冲键盘动作，首次输入时按触点和当前焦点绑定编辑框，允许资源 ID 为空。后续输入重新核对显示器、窗口、焦点和编辑框身份。导航、取消、断线、失焦或过期停止本次连输。审计不保存输入正文。

## 视频 WebSocket · NWV1

1. 原生端申请 `video_ticket`。浏览器连接 `ws://127.0.0.1:<port>/v1/video`。禁止在 URL 携带票或令牌。仅接受无 `Origin` 的本机原生客户端，或 `https://tauri.localhost`、`tauri://localhost`。浏览器可能要求当前来源获得回环网络权限。仅授权可信应用来源，WebView 的 CSP 也需允许该本机连接。
2. 升级成功后 3 秒内发唯一首条文本 `{"ticket":"<one-shot>"}`。票绑定活跃的 `Surface` 与 `VideoHub`，使用即失效。每条入站控制消息至多 2048 字节，禁用 WebSocket 压缩。每流最多 8 个订阅者，服务最多 32 个视频套接字。协议错误、失效票或错误 ACK 按 `1008` 关闭。服务停机使用 `1001`。重连重新申请票。
3. 服务先返回文本 `hello`。之后每条二进制消息恰好为一个 32 字节大端头加一个 Annex B 访问单元，无额外长度、JSON、Base64 或转码。视频源为 AVC 或 HEVC。所有整数字段无符号，Python 布局 `>4sBBHIIQHHI`。

```json
{"type":"hello","protocol":"NWV1","stream":"<opaque>","codec":"h264","width":360,"height":640,"generation":1,"frame":1,"age_ms":0,"lag_ms":0.0,"subscribers":1,"dropped":0}
```

| 字节偏移 | 长度 | 含义 |
|---:|---:|---|
| 0 | 4 | ASCII `NWV1` |
| 4 | 1 | 编码号，1 为 H.264，2 为 H.265 |
| 5 | 1 | bit 0 表示含所需参数集的随机访问帧。bit 1 表示需重建解码器，只与 bit 0 同时出现。其他位为 0 |
| 6 | 2 | 头长，固定为 32 |
| 8 | 4 | `generation`，当前流内格式代次 |
| 12 | 4 | `sequence`，已接收并发布的访问单元序号，按 32 位回绕 |
| 16 | 8 | `pts_us`，设备微秒时间戳。JS 用 `getBigUint64`，减去当前解码起点后转 Number |
| 24、26 | 各 2 | 当前视频宽、高，像素 |
| 28 | 4 | `lag_us`，相对积压估计，微秒 |
| 32 起 | 可变 | Annex B 原始 NAL 单元。上游包最大 16 MiB，必要时附加缓存参数集 |

`age_ms` 是最近一次发布距今的毫秒数，尚无帧时为 `null`。`lag_ms` 来自本机单调收包时间减设备 PTS，再减最近 30 秒内最小差值，按毫秒输出。时间戳回退或间隔超过 2 秒会重置估计。这只能观察相对积压，无法给出绝对玻璃到玻璃时延。

| 客户端文本消息 | 语义 |
|---|---|
| `{"op":"ack","generation":1,"sequence":1}` | 按发送顺序精确确认一帧，含决定放弃的帧。不得重复、跳号或以布尔值代替整数。服务不返回文本确认。 |
| `{"op":"resync"}` | 清空待发队列，等待可安全初始化的新关键帧。若最新帧本身就是关键帧，可重送相同序号且标记重置。已发送的帧仍须顺序确认。 |
| `{"op":"stats"}` | 返回 `type="stats"`，含 `hello` 的统计字段，去掉 `protocol`，增加 `client_dropped`。`dropped` 为当前订阅者丢包累计之和。 |

每个订阅者最多六个已发未确认单元，另有四帧待发队列。队列溢出时保留能容纳的最新随机访问帧及其后续帧，否则丢掉失效的依赖链，等待实际 NAL 所证明的随机访问帧。H.264 需要 SPS/PPS，H.265 需要 VPS/SPS/PPS。尚未起播的客户端不会只拿到一个陈旧 IDR 再跳到当前 P 帧。请求新关键帧按流限频为每秒至多一次。在限频期内加入的观看端共用一个延后请求，静止画面也能触发。收到关键帧、最后一个等待方退出或关闭视频流时取消该请求。慢客户端不会阻塞收包线程。

[可运行参考模块](../examples/webcodecs.mjs) 提供 `mirror({port,ticket,canvas,onFrame,onState,onError})`，返回 `close(),stats(),resync()`。`onFrame` 仅在实际绘制后触发，含 `stream,generation,width,height,codec,timestamp,ptsUs,decoded`。`codec` 为浏览器编码串，`timestamp` 为本次解码起点以来的相对微秒数，`ptsUs` 为原始微秒数的十进制字符串，`decoded` 为本连接已输出的解码帧计数。模块从 SPS 推导 AVC / HEVC codec string，使用 `optimizeForLatency: true` 并省略 `description`。解码队列过深时重同步，绘制只保留最新 `VideoFrame`，及时关闭覆盖帧和已绘帧。若运行时不支持 HEVC，应提示用户改选 H.264 并重新开窗。`mapPoint(rect,width,height,clientX,clientY)` 适配居中等比显示并排除黑边，返回视频像素点或 `null`。右、下边界不含在内。

### 视频代次、画布与输入

[发送端](../naiwa/http.py)在即将发送关键帧时，先给已就绪的 HTTP 回执一次运行机会，再按可用额度连续取帧发送。视频代次变更时旧队列立即失效。桌面解码队列已达 8 帧或尚未输出的提交达到 12 帧时触发重同步。第一张后继帧到达后就释放上一张不再能独立初始化订阅的关键帧，避免压缩缓存长驻。

[桌面解码器](../desktop/src/video.ts)按源尺寸解码。画布不放大分配，只有浏览器报告的物理像素宽高均为整数、与 CSS 尺寸乘像素比相符、与源帧严格等比且小于源帧时，才将纹理缩到实际显示大小。取不到可靠的设备像素或存在分数缩放时，保留源尺寸。调整窗口期间使用源尺寸，边界稳定 160 ms 后在下一次绘制时更新纹理，不为每个拖动事件重新分配。

真实流在调整后 1.4 秒仍没有适配新尺寸的画面且没有待解码帧时，最多发一次 `resync`。只有这次重取的流、代次、编码和尺寸均未变化，且时间戳没有回退时，才能在重建解码器期间保留当下画面。正常出帧会取消请求。没有循环定时器或额外保留的 `VideoFrame`。最小化、离开工作台或关闭时停止观察尺寸，撤销定时器、订阅与解码器，清空后将画布缩至 1×1。

[画面绑定](../desktop/src/desk.ts)只保留最近实际绘制的帧元数据。同流的新帧可以早于状态抵达。若连续旋转两次，中间状态不能抹掉已画出的最新帧。状态追上前禁止操作和放行。换流、断开或状态已超过实绘代次时丢弃旧绑定。[指针处理](../desktop/src/Screen.tsx)将 CSS 命中点映射到源帧，保持点击、滚轮和滑动坐标与纹理大小无关。按住期间窗口或画面几何边界及像素比变化会撤销该手势。实时触控在原窗终止，松开不会生成额外点击或滑动。

## NaiWa 布局与间距规范

这六套设计参考只用于确定界面原则。像素、色值、断点和交互由本项目统一定义。[设计取舍与来源](UPSTREAM_SYNTHESIS.md)列出实际查阅的本地库和许可范围。

| 参考 | 在桌面中的统一做法 |
|---|---|
| Fluent 2、Carbon、Atlassian | 间距用 0 / 4 / 8 / 12 / 16 / 20 / 24 / 32 px，2 / 6 / 10 px 仅用于小图标与胶囊的光学对齐。标题 16–18 px，常规内容 13–14 px，时间等辅助信息 11–12 px。数字使用 `tabular-nums` |
| Apple HIG | 使用中性底色分层。画布底、工作区、抬升表面与浮层依次使用 `--base`、`--surface`、`--raised`、`--above`。玻璃仅用于浮动胶囊、抽屉顶栏与审批，保留无边框安全区，视频画布自身不参与动效 |
| Material Design 3、Ant Design | 设备与任务分列，主要操作靠近选中对象。缩小时先压缩辅助区，优先保留中央工作区的操作宽度。审计与审批归入任务栏，不增加第四列 |

[样式回归](../tools/probe_desktop.py)的 `--resize-cycles` 读取构建后的样式表，检查间距、玻璃选择器、过渡属性和关键帧。浮条占用的 48 px 和分隔柄的居中偏移单独核对。

[布局计算](../desktop/src/workspace.ts) 在 1320×852 窗口中，两侧透明安全区各 8 px。设备栏 240 px，可收为 56 px 图标轨。中间舞台流式伸缩，默认 704 px，下限 560 px。检查栏默认 360 px，300–400 px 内可拖动或用键盘调整。分隔柄跨过边界，不占栏缝。偏好保存在当前 WebView 的本地存储。窄窗依次缩窄检查栏、折起导航、将导航改为按需浮层。同一层最多并排三栏。

[表面与间距](../desktop/src/base.css) 使用中性暗色、等宽数字与 4 px 网格，组件内部间隔不超过 12 px，面板内边距 12–24 px。滚动日志、设备列表、任务行保持实底。仅浮动控件与抽屉头部使用玻璃。Compact 空闲时在镜像下方显示模式、设备名和 Studio 入口。协作时由接管条显示设备与客户端，浮条保留 Studio 文字，右缘 28 px 把手向内拖动 12 px 打开抽屉。连接、画质与断开入口前置，编码和帧率折叠。未连接设备与已断开镜像分别标示，恢复操作写明将重新观察的客户端及目标设备。

## 动效与画布寿命

[动效入口](../desktop/src/transition.tsx) 使用 Motion 15 的 `LazyMotion`、`domAnimation` 和 `motion/react-m`，只改变 `transform`、`opacity`。模式变形先铺窗口底色，等待浏览器提交后改变原生尺寸，复用同一个视频画布并按首尾几何位置做弹簧过渡。完成后恢复透明边缘。系统减少动效、应用偏好或窗口隐藏都停用动效。

[浮条](../desktop/src/Pets.tsx) 与视频同属一个可缩放的窗口，始终位于视频像素边界外。桌宠开关不重建画布或改变命中坐标。默认跟随活跃租约出现，空闲自动收起。`Alt+M` 和设置可以改为常显或隐藏，任务由 `agents[]` 驱动，按客户端归并展示至多四项。同客户端取优先级最高的状态，依次为待确认、交接、出错、已拒绝、工作中，已完成仅留在 Studio。Studio 仍按任务逐条显示。接管条展示本设备实际租用的屏幕，区分同客户端的多个租约。卡片上角色提示绝不参与授权，审批弹窗用 `task` 查找对应角色。纯演示可为前四台合成设备各建立一个租约，当前设备沿用所选屏幕，依次使用 `codex`、`claude`、`dsh`、`agy`，限定真实网关及演示提供方。

[样式](../desktop/src/pets.css) 把每张透明纹理、独立 SVG 状态层与角色轮廓分离。Codex 的龙翼、龙角、背鳍和尾棘叠加本地[珠光 SVG](../desktop/pets/dragon-pearl.svg)，与原画共用坐标系及 CSS 关键帧，避免先合成小纹理再缩放。DSH 以鲸尾、喷水和气泡轮廓增强小尺寸辨识度。Cursor 与 Muse 分别使用内置矢量小狐和小兔。持续动效仅出现在工作态，其余事件有限次播放。空闲不创建定时器，隐藏浮条卸载角色，系统或应用减少动画时禁止全部动效，最小化撤销订阅。Studio 泳道头像始终静止。原图及本机导出均固定摘要，浮条不载入品牌三视图。

## Tauri、WebView 与原生窗口

[原生宿主](../desktop/src-tauri/src/host.rs) 只注册 `desktop` 一个 Tauri 命令。`desktop({request})` 的具体类型由 [请求枚举](../desktop/src-tauri/src/commands.rs) 和 [TS 类型](../desktop/src/api.ts) 约束，拒绝额外字段。IPC 只接收内置主窗与[登记副窗](../desktop/src-tauri/src/panes.rs)。禁止任意导航、网页弹窗和浏览器端 HTTP 控制。主窗与副窗共用守护进程，各自持有独立窗口、画布和视频票。副窗只能读取自身状态、操作自己的显示器、复核本窗收到的审批、接管或恢复本设备和管理自身窗口，不能启动其他应用、操作文件或配置。CSP 只开放本机 IPC、单次票 WebSocket 和同源 Worker 及随包资源。宿主在创建 WebView 之前隔离凭据，通过专有管道托管单个守护进程。演示进程使用独立临时目录，真实模式使用用户私有发现目录供本机 stdio 客户端连接。关闭主窗口会隐藏到托盘并暂停 WebView2。再次启动或托盘打开会唤醒原窗口。守护进程可通过专用管道通知新审批，单字节信号不携带数据或批准权。托盘退出时先通知守护进程，再关闭 Windows 作业对象以回收残余子进程。

| 调用点 | 原生层职责 | 页面可见结果 |
|---|---|---|
| `host`、`window` | 管理宽高比、DPI、贴边、置顶、窗口切换、最小化和关闭 | `demo,studio,pinned` 及副窗专属 `child` 绑定 |
| `status`、`video_ticket` | 逐字段[投影](../desktop/src-tauri/src/projection.rs)，剔除审批绑定值，视频地址固定为子进程回环端口 | 状态摘要、单次票和端口 |
| `decide`、`takeover`、`intercept`、`resume` | 校验可信窗口与实时状态，允许前重读申请，拒绝直接交给审批门，无系统复核弹窗。过期、取消和失联不重发 | 单次决定结果或控制权快照 |
| `show_review` | 仅主窗可按 `device,id` 查找有该待审请求的当前副窗，校验显示器和窗口绑定后恢复并聚焦 | 仅定位，不代替审批 |
| `copy`、`paste` | Windows 核验按键、前台窗口、剪贴板序号及相同画面。未完成或失败的复制阻止读取旧内容。粘贴仅由原生端转发 `input` | `copied` 或 `dispatched`，不返回剪贴板内容 |
| `file_list`、`file_push`、`file_pull` | 白名单目录浏览、原生文件选择、拖入和另存，本地路径只交给守护进程。每批最多 64 个文件，最多 4 批，5 分钟过期。新拖入不会使已开始批次的后续文件失效 | 目录条目或文件字节数和最终名称 |
| `file_stage`、`file_drag` | 先用 `file_pull` 取回一个授权副本，原生临时目录保存 60 秒。校验单次 ID、窗口、设备、屏幕和代次，通过 Windows Shell 仅复制。目录与单次授权分槽，回拖到原窗不会触发上传 | 单次 ID 和字节数，或 `dropped` |
| `config_preview`、`config_apply` | 显式选择输入，确认并另存新文件 | 脱敏注册片段、diff、是否可写及一次性 ID，或 `created` |
| `config_write`、`config_rollback` | [原生层](../desktop/src-tauri/src/files/config.rs) 验证最近的交互、显式确认和一次性 ID，执行备份、写入或回滚 | `backup` 引用或 `restored` |
| `gif_save` | 复核用户操作，校验 GIF 及其尺寸上限，以系统保存对话框选择新文件 | `created` |

原生端独有的操作只有 `host,window,show_review,paste,file_stage,file_drag,config_apply,config_write,config_rollback,gif_save`。它们不会成为 `/v1/desktop` 或 MCP 的新授权入口。配对、体检、发现及打开真实镜像均需用户确认。关闭主窗仅隐藏界面，保留本地服务、已有租约和待决审批。只有托盘选择「退出 NaiWa Phone」才会结束整个工作台。最小化、页面隐藏、切换设备或 IPC 断开会关闭视频订阅，清零画布并丢弃输入队列。显式退出时原生层发送 `naiwa-close`，等待渲染器清理回调，异常时有界退出。

按住目录条目移动满 5 px 后才开始取回。普通点击不下载，过早松开不补发拖放。所有文件入口串行，授权改变或退出原抽屉时停止未发送的项。发送和另存使用编号及独占新建。Windows 的 [Shell 外拖接口](https://learn.microsoft.com/en-us/windows/win32/api/shlobj_core/nf-shlobj_core-shdodragdrop)只允许请求复制，最终写入路径由[接收程序](https://learn.microsoft.com/en-us/windows/win32/api/oleidl/nf-oleidl-idroptarget-drop)决定。外拖副本预加独立随机编号以避开原文件及重复拖放，文件名与 IPC 单次引用无关。

Windows 最小化后，渲染器关闭解码器，将画布缩至 1×1，取消轮询与 GIF 工作线程。收到完成回调后，宿主针对单个 WebView 先设为不可见，再调用 [TrySuspend](https://learn.microsoft.com/en-us/microsoft-edge/webview2/reference/win32/icorewebview2_3)。恢复时先调用 `Resume`、显示 WebView，再申请新视频票。使用这一对接口自动切换[内存目标](https://learn.microsoft.com/en-us/microsoft-edge/webview2/reference/win32/icorewebview2_19)。原生测试单独查询挂起标记、可见性与内存目标，不修剪共享进程的工作集。仅带 `--isolated-demo` 的性能测试使用全新的临时 WebView 配置。宿主在关闭后[等待本次浏览器退出](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/user-data-folder#wait-for-browser-processes-to-exit-before-deleting-the-udf)，只清理自己的临时目录。

[动态演示](../naiwa/demo.py) 使用 `--demo-motion` 上的单 GOP 本地片段。Notes 和 Reader 各有普通与选中画面，计算器有独立键盘画面、按键逻辑和读数层。切换应用时更新代次并从首个关键帧开始，演示缓存最多两个片段。均衡档为 360×640，`detail` 为 1080×1920，控件边界与点击坐标等比变化。仅在纯演示首次开窗且系统像素比大于 1 时自动选择 `detail`。文件回放在画布提交后归还发送额度，空闲无订阅时阻塞。真实流在交给解码器后立即确认，保持原有的重同步与流控语义。代次切换时，若视频的新首帧先于状态到达，立刻刷新状态，应用标识、输入与放行都等到状态、实绘帧和接管代次匹配。

[演示播放时钟](../naiwa/demo_clock.py) 在首次获得发送额度时创建。切换应用或更改选中状态会唤醒等待中的播放线程。新关键帧最多提前一个帧周期，后续变化只取最新状态，仍须等待订阅端确认。Windows 上使用[高精度计时器](https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-createwaitabletimerexw)设置[单次相对期限](https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-setwaitabletimer)，[同时等待](https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-waitformultipleobjects)计时器和交互事件。播放线程退出时释放两个句柄。计时器不可用时沿用普通休眠，不改变系统计时精度。其他平台用线程事件。该机制只用于本地样片，演示的点击延迟不能推算真机响应。

## 审计与 GIF

[暗色报告](../naiwa/audit.py) 单文件离线呈现，内嵌时使用空权限沙箱。桌面端将超长 HTML 标成节选，最多 4096 行，保留完整计数。命令行可从持久化文件导出完整报告。UI 只读取八个固定文本字段，最多展示 1024 步。优先显示实际执行结果，未确认或失效用琥珀色标记。新增记录显示更新按钮，不中断手头的播放或导出。导出时 [独立 Worker](../desktop/src/audit-worker.ts) 通过 OffscreenCanvas 绘制 720×400 的动作摘要，使用固定色板、无抖动和 `gifenc`。最多 48 帧，优先首尾、审批、接管、恢复和拦截，再对普通步骤均匀抽样。最大 8 MiB。导出不读取视频、文件、设备标识或输入正文。离开页面或最小化会终止工作线程。

## 可选扩展与边界

- [安全投影](SAFETY.md) 独立于人工视频。`--grounding NAME` 只加载当前环境中唯一匹配的 `naiwa.grounding` entry point。零参数工厂须返回接收图片字节并输出像素节点的本地函数。插件有读取画面的能力，默认不用。已有树、敏感页或未核实的窗口均不走视觉回退。
- `platforms.Extensions` 为 Windows Hello 本机在场确认、Tailscale 已配对路由和通知类别桥接定义可选接口，默认均为 `None`。当前不采集 PIN、不开放远程端口、不读取通知。系统差异保留在平台层。
- 自动化边界为 [MCP 传输测试](../tests/test_mcp.py)、[网关测试](../tests/test_gateway.py)、[视频测试](../tests/test_video.py) 和 [浏览器联调](../tools/probe_webcodecs.py)。真实设备权限、特定应用的副屏行为和硬件延迟须另行获准后验证。


## Phase 3A 新增接口

- [双通道配置与隔离](MUSE.md)列出本机与云端的地址、授权、匿名探针和工具禁用。远程入口使用独立路由和会话表，启动自检完成前拒绝工具请求。只有本地原生宿主可见状态中的 `remote` 与 `disabled_tools`。
- `install_companion` 接受与输入操作相同的 `device,virtual,epoch,stream,generation` 绑定。只允许当前 USB 主屏，没有其他 Agent 租约。安装包位置由服务确定。原生宿主的 `confirm_local` 只核销一次性本地确认，不属于 MCP。
- `pageChanged` 对照可操作内容与脱敏标题，`newTitle` 在无可靠标题时为 `null`。连续两次已派发但无法确认的写入会触发 `verify_gate`，成功显式读取后方能继续。详见[权限边界](SAFETY.md)。
