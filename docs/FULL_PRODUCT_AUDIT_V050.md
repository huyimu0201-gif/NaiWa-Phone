# NaiWa Phone v0.5.0 全栈产品审计

**发布决定　暂缓打标。** 交接给人之后，一条较早发出的「继续」仍然能把控制权交回去。另一台手机的待审批请求能让当前手机停止接受机主输入。还有两处可能中断工作或损失进度的路径，分别在独立屏改画质和 Windows 升级。仅凭现有测试，无法签署「所有 Agent 写入层均独立拒绝密码」的保证。

| 唯一归类 | 数量 | 决策 |
| --- | ---: | --- |
| P0 · v0.5.0 | 6 | 先修控制权、机主键入、密码边界和破坏性生命周期操作 |
| P1 · v0.6.0 | 8 | 先打通首连、扫码和日常控制，再扩展多机与 Agent 体验 |
| P2 · v0.6.x | 7 | 补可访问性、诊断、证据与误判处理 |
| Cut | 4 | 去掉误导性指标，拒绝第二套通用 Agent 和盲目切线 |
| **合计** | **25** | 只计下文编号条目。场景、证据和设计方案均回指这些编号 |

**产品决定　保留单一 MCP 执行与治理核心。** 先让人从安装包走到「手机上出现第一个自己敲出的汉字」，再让一名 Agent 完成可核验的一步并交还控制。把两个证书文件的往返改成扫码加两端确认。暂不把模型账户、提示循环和对话存储做进主程序。

## 1　审计边界和证据强度

- 对象为本地工作树，HEAD `eee7a576b432066a296c05e8470352b90565249b`。开始时 `main` 领先远端跟踪分支 1 个提交，`git status --porcelain=v1 -uall` 已有 **97 个已跟踪文件修改、13 个未跟踪文件、0 个已暂存变更**。HEAD 的 `desktop/package.json` 是 0.4.0，工作树的 `desktop/package.json:3` 是 0.5.0。不能把这份审计当成对 HEAD 发布物的背书。候选版本号校验见 `.github/workflows/release.yml:38-41`。
- 审查覆盖 React、WebView2、Tauri/Rust 宿主、Python 守护服务与 stdio/HTTP、USB 辅助程序、Companion APK、安装器、工作流、测试和说明。仓库将 Rust 放在 `desktop/src-tauri/src/`，将发布脚本放在 `tools/`。除本报告外未写项目文件。未连接用户手机，未操作真实支付、证书、系统设置、安装或卸载，未发布。原有本机验收也注明缺失真机与交互升级，见 `docs/V050_REPORT.md:56`。
- **复现**指本轮在内存中运行实际模块，使用模拟 IPC、演示设备或合成样本。**源码**指可沿分支复查的行为，触发条件和影响分别写明。**留档**指既有日志、截图和发布物，未将它们当作本轮重新跑过的真机结果。人物体验是从实际界面与执行路径重建的走查，未虚构受访者或计时数据。验收数字是建议门槛，非当前实测。
- 本轮运行 `python -B -X utf8 -m pytest -p no:cacheprovider -q`，仅选择 `tests/test_safety.py`、`tests/test_safety_calculator.py`、`tests/test_safety_approval.py`、`tests/test_safety_visual.py`、`tests/test_video.py`，禁用第三方插件自动加载，CPython 3.13.9 下 **314 通过**。在 `desktop/` 运行 `node --test tests/*.test.mjs` 得 **80 通过，0 跳过**，`node node_modules/typescript/bin/tsc --noEmit --incremental false` 退出 0。未运行会生成构建物或测试目录的全量套件。旧记录的 1,161 项 Python、73 项 Rust 和 Windows 解包测试见 `docs/V050_REPORT.md:18-29`。本轮也打开了 `dist/rc050/themes/` 下的 obsidian-overview、obsidian-guide、clay-compact、crystal-pair、parchment-config 和 review 六张 PNG。配对、注册截图显示演示分支，真机步骤以对应源文件为准。
- 本轮对 `dist/phase3c/release/` 的安装器、ZIP、APK、签名指纹文件、摘要清单重算 SHA-256，**5/5** 与 `docs/V050_REPORT.md:46-50` 一致。安装器末尾载荷等于 ZIP，ZIP 共 519 项，内置 APK 等于外置 APK，54 个 `app/naiwa/` 下的 Python 文件逐字节等于工作树。没有据此推断本机 PE、DEX 或前端编译产物都由当前源码生成。

### 七项不可妥协条件

| 要求 | 判定和最有辨识力的证据 |
| --- | --- |
| Apache-2.0 独立实现 | `pyproject.toml:10-12` 声明许可。未发现足以认定复制 GPLv3 参考项目的证据。旧比对有范围限制，P2-05 说明还差什么。 |
| 只操作 Android | 实际导入 `naiwa/contract.py:70-151` 得到 15 个 `phone_*` 工具。对收集到的 280 份源码、Markdown、HTML 和 TOML 执行 `tools/audit_release.py:922-948` 的 Android 范围检查，零命中。`desktop/src-tauri/src/host.rs:241-288` 管理本应用窗口、本地配置、文件与明确复制等宿主操作。未见可供 Agent 任意操作其他 Windows 程序的工具。静态筛查不等于形式证明。 |
| 品牌原图不变 | `brand/phone_logo.png` 与 HEAD 逐字节相等，SHA-256 为 `bb506588615476cd7105c43005318c80144bb962d7eff8198f6c2067352ecab3`，亦符合 `tools/desktop_icons.py:24`。两版候选 APK 中五档普通图标与五档自适应前景 10/10 像素相等。 |
| 机主手动控制无审批、无剪贴板依赖 | 未满足。P0-02、P0-03 与 P1-03。仍应校验设备、活跃画面、系统许可和真实焦点切换，不能把过期输入打到新窗口。 |
| Agent 敏感操作单次批准，密码绝对禁止 | 已识别密码有明确拒绝路径。USB 原始手势与按键末端缺少独立的字段校验，P0-04。未观察到真实密码写入。 |
| F8 确定性接管 | 未满足。P0-01 已复现乱序。现有范围是前台目标设备，`desktop/src/Handset.tsx:190-198`、`desktop/src/desk.ts:474-488`，不承诺系统全局急停。 |
| 空闲无持续 rAF，低延迟无掉帧、无泄漏 | 旧日志 40 个短样本没有 rAF。上游丢帧不在桌面计数内，缺真机尾延迟和长期资源曲线。见 P1-07、P2-04。 |

## 2　P0 · 打标前必须解决

### P0-01　更晚的 F8 仍会被更早的「继续」解除

**负责人　GPT-6.3 Astra**　｜　**复现，控制权失效**

`desktop/src/desk.ts:452-460` 的版本号只丢弃旧响应，紧急接管可打断等待中的请求（`desktop/src/desk.ts:482-488`）。`desktop/src-tauri/src/commands.rs:511-517` 和 `naiwa/studio.py:46-48` 的恢复命令没有预期接管代次。`naiwa/http.py:333-338` 把各请求交给线程。`naiwa/pool.py:132-159` 对已经接管的设备再次接管不换代，恢复只看当前是否在人工状态，`naiwa/pool.py:406-412` 不传旧意图的版本。

按 `tests/test_control25.py:32-47` 建演示设备和 Agent 租约。接管得到 `human=true, busy=true, epoch=1`。用线程事件把早先的「继续」停在进入 `Desktop.command` 之前，先让第二次 F8 完成，仍返回 `true/1`。再放行旧请求，最终得到 **`human=false, busy=true, epoch=2`**。用户最后看到的接管承诺失效。旧租约仍需重新观察，不能把这一结果写成旧租约自动复活。

另一顺序下，恢复持有 `_transfers` 等待 `io`，后到的接管也排队。人为占用 I/O 锁 250 ms，实测后到的调用约 251 ms 才返回，依次出现人工、恢复、人工三个状态。此值是人为施加的延迟。`desktop/src-tauri/src/daemon.rs:407-415` 的 16 个活动请求上限也未为接管预留名额。现有 `naiwa/safety/approval.py:117-133` 能撤销票据，不能消除意图乱序。

**验收**　每次显式 F8 都推进独立的接管序号。恢复必须携带当时看见的序号，在提交处原子比较。撤权路径不等普通 I/O，宿主和服务为撤权保留执行能力。用屏障排列同窗、跨窗、审批已答未发、阻塞读取、重复 F8 和满载请求。最后一次 F8 确认后旧恢复全部失效，旧票据、引用、写入均无效，只有随后本人明确恢复才能重开。已交给 Android 的动作单列「结果待核对」，禁止声称可以撤回。

### P0-02　B 的审批会截断 A 的触控和中文输入

**负责人　Gemini 4 Neon**　｜　**复现，核心手控被审批门禁阻断**

主窗保留跨设备请求（`desktop/src-tauri/src/panes.rs:392-407`）。`desktop/src/desk.ts:59-68` 取当前请求或队首，有对应面板就切目标，否则仍设置全局 `reviewing`。`desktop/src/desk.ts:82-87` 作废输入，`desktop/src/desk.ts:539-557` 同时拒绝手动上下文和按下接管。`desktop/src/Screen.tsx:139-154` 会清空组合输入并失焦。`desktop/src/main.tsx:41` 挂载复核，`desktop/src/Review.tsx:20-26` 打开模态对话框。

用 `desktop/tests/desktop.test.mjs:60-102` 的内存 IPC 方式，A 主屏在线并已呈现，B 仅有 Agent、没有本地面板。加入 B 的待决项后得到 `target=A, review=B, presented=true, beginContact=false, f8Target=B`，键入没有产生 input 请求。机主看得见 A，却无法操作。对同机请求，「按住看画面」仅切换预览，见 `desktop/src/Review.tsx:74-80`、`desktop/src/phone.css:270-275`。协作时第一次按下用于接管且不会重放，后端对此有明确设计（`naiwa/desktop.py:224-230`、`naiwa/desktop.py:258-268`）。

**验收**　将待办队列与用户当前交互分离。B 在后台待办，A 的拖动、滚轮、中文组合输入无中断，不抢视图。对当前设备提供直接接管，先撤销该设备未决请求，再按仍有效的当前画面处理新输入，禁止重放旧坐标或把批准手势传给手机。主窗、子窗、紧凑模式及两台同时审批均测。F8 的屏幕标识、实际设备和回执一致。

### P0-03　USB 中文输入会因编辑能力、布局或跨包组件被误拒

**负责人　GPT-6.3 Astra**　｜　**源码与组件复现，核心键入中断**

1. 在能提供 InputConnection 的自定义编辑器中，机主已选用电脑键盘。若无障碍节点可编辑、已聚焦且启用，`access/src/io/naiwa/access/Observation.java:244-250`、`access/src/io/naiwa/access/Observation.java:543-546` 会发编辑凭据。是否提供 `ACTION_SET_TEXT` 到 `access/src/io/naiwa/access/Observation.java:589-597` 才检查。写入前的拒绝在 `access/src/io/naiwa/access/Main.java:99-102` 被合并为失败回执，经 `naiwa/access.py:79-80` 变成 `access_denied`，`naiwa/engine/provider.py:396-418` 只有 `fresh_focus_required` 才允许继续走机主 IME。`naiwa/desktop.py:740-752` 最终可能只报结果未知。`tests/test_owner_input.py:76-84` 的模拟编辑一律成功，漏了这个组合。该分支适用于具有这些属性的 WebView、XWeb 或小程序，不据此认定微信各版本都失败。
2. 鼠标松开回执到达前的键入进入 1 秒短队列（`desktop/src/desk.ts:644-676`）。`naiwa/desktop.py:705-713`、`naiwa/studio_touch.py:58-69`、`naiwa/studio_touch.py:104-110` 把矩形也作为编辑器身份。内存里对同包、窗口 1、同 ID 与焦点，点 (80,140)，框从 [0,100,300,200] 缩成 [0,100,260,200]，内容由空变为首字。两次 `local_scene` 都是 `access/ok`，第一次通过，第二次 `TouchReceipt.verify` 报 `target_changed`。搜索框出现清除按钮即可能满足这个条件。Agent 读回已有受限的同类处理，见 `naiwa/safety/scene.py:181-198`。
3. 同一短队列里，首键已绑定编辑器后，给合成 Launcher 完整树加入一个远离输入框、由另一个包提供的天气组件，输入框本身完全不变。实际运行 `Policy.local_scene` 从 `access/ok` 变成 `unavailable/unverified_window`，`TouchReceipt.verify` 报 `target_changed`。相同输入在 Agent 投影里反而能得到 `access/ok` 和 `widget` 复核分类。`naiwa/safety/projection.py:508-520` 对非 Agent 仍要求包名一致，而 `naiwa/desktop.py:469-485`、`naiwa/desktop.py:705-713` 在已有编辑器回执时仍会核验。该复现仅覆盖刚松开触控的绑定输入。

**验收**　只对机主在写前区分「确定尚未派发」与「已经派发或未知」。前者经同一输入会话证明后允许 IME 一次，后者禁止补发。用稳定视图身份与输入会话容忍可证明的同框缩放，真换焦、遮挡或换代必须取消。标准编辑器、缺写动作节点、截断树、跨包组件、微信搜索与小程序分别测中文、表情、首字缩框和断线，核对文本、光标与两端剪贴板不变。Agent 不能获得此回退。

### P0-04　密码禁令在 USB 低层按键和坐标派发处缺少独立裁决

**负责人　GPT-6.3 Astra**　｜　**源码，逐层强制要求未满足**

上层确有硬拒绝。`naiwa/safety/payment.py:187-242` 查原始标志、输入类型和标签，`naiwa/safety/projection.py:537-560` 处理数字键盘，`naiwa/safety/policy.py:240-256`、`naiwa/gateway.py:582-615` 在审批前拒绝。`naiwa/gateway.py:567-580` 与 `naiwa/gateway.py:616-627` 批准后复查。不能把普通交易确认等同于密码输入。

差距在最后一步。`naiwa/gateway.py:678-697` 将控件点击降为坐标，传下去的存活检查覆盖连接、代次和视频代次。`naiwa/engine/provider.py:338-375` 的文本路径交给 Android 编辑器复查，但按键和手势进入 `naiwa/engine/input.py:196-209`、`naiwa/engine/input.py:273-295`，发送前检查的是存活、屏幕尺寸与代次。原始事件没有设备端字段或窗口语义判定。**同一视频代次内界面可以变化**，从最后一次观察到实际投递之间，没有让该低层独立证明目标仍可接受 Agent 输入的契约。这是对「每一层都必须阻断」的静态反例，未声称已把密码写入真机。`docs/SAFETY.md:9-11` 也明确保留了自绘控件的可识别性限制。

**验收**　将 Agent 可提交动作限制在设备端能重新确认当前窗口、目标类型和用途的集合中。无法证明的输入交给人，禁止转成通用按键、手势、剪贴板或机主 IME。用无真实秘密的测试页面覆盖普通密码、网页密码、数字 PIN、自绘不可判定界面、审批期间窗口变化、系统输入法切换和取消。USB、无线、剧本、两种审批模式逐条核对受保护目标的实际事件计数为零，无可批准票据、无回显。普通非密码交易保留逐次复核，机主通道独立回归。

### P0-05　灵动岛改帧率会无提示销毁最后一块独立屏

**负责人　Gemini 4 Neon**　｜　**复现到关闭命令，存在未保存进度损失**

`desktop/src/DynamicIsland.tsx:210-219`、`desktop/src/DynamicIsland.tsx:315-328` 直接调用连接函数。`desktop/src/desk.ts:332-340` 对单一持有者先关后开。`naiwa/desktop.py:340-350` 释放面板，`naiwa/pool.py:529-533` 在最后持有者离开时停屏，`naiwa/engine/scrcpy.py:87-94` 设置 `vd_destroy_content=true`。同一操作在连接抽屉已有保存提醒和确认（`desktop/src/Drawer.tsx:113-139`）。

按 `desktop/tests/v050-overhaul.test.mjs:11-66` 方式载入真实组件，工作台内 USB 独立屏、单一持有者、无 Agent，点击 60 → 90 fps，模拟新连接失败。按钮可用，顺序为 `close(p1) → open(90) → status`，没有确认。旧屏先被关闭。具体应用是否丢稿取决于自身恢复机制，未在真机破坏数据。

**验收**　所有画质、编码、帧率入口经过同一个重连决策。明确提示哪台设备哪块屏会关闭，取消时零关闭请求。确认前重核面板、代次与持有者，变化即取消。失败显示旧配置与恢复入口，不将旧屏状态伪装成已保留。覆盖主屏、独立屏、子窗及多持有者。

### P0-06　升级必须先卸载，遇锁可能留下无法启动也无法覆盖的旧目录

**负责人　GPT-6.3 Astra**　｜　**源码与包清单，升级中断风险**

`docs/RELEASE.md:9-13` 要求先卸载，`tools/setup.cs:173-179` 发现注册项、快捷方式或目标目录任一存在就拒绝安装。卸载只提示「关闭」，而 `desktop/src-tauri/src/main.rs:139-146` 中主窗 X 只隐藏。即便从托盘退出，`desktop/src-tauri/src/host.rs:539-562` 及 `desktop/src-tauri/src/daemon/process.rs:34-51` 的作业对象也只管理纳入其中的进程。外部 MCP 客户端可继续持有内置解释器，`desktop/src-tauri/src/daemon.rs:60-62`、`naiwa/stdio.py:185-195` 可对照其启动路径与标准输入等待。

旧版运行着 WebView2 或客户端仍打开 stdio，若某一较晚处理的 DLL 或解释器拒绝删除，`tools/setup.cs:103-114` 已逐项删掉前面匹配摘要的文件，`tools/setup.cs:216-235` 的后续清理不会完成，`tools/setup.cs:250-255` 只有统一提示。即使卸载成功，按设计留下的已修改文件也会使上述目录检查拒绝重装。旧版与当前卸载逻辑相同。`tools/smoke_windows.py:297-310`、`tools/smoke_windows.py:421-435` 的短连接和解包验证不覆盖这种升级。未假定清单遍历顺序，未实测占锁卸载。

**验收**　新版安装器先识别已装版本和占用进程，可用 [Windows Restart Manager](https://learn.microsoft.com/en-us/windows/desktop/rstmgr/about-restart-manager) 查询，明确提示「托盘退出、断开对应 MCP 客户端」。不能指望旧卸载器自动获得新逻辑。新包并排暂存、验签或核验摘要、切换入口，失败时原版可用。残留用户文件不得删除，不结束无关 Python 或 WebView2。隔离 Windows 用户实装 0.4 → 0.5、同版修复、长连 stdio、锁 DLL、故意中断、修改文件、重启后重试，比较配对身份和配置前后摘要。

## 3　P1 · v0.6.0 的八项投入，按优先顺序排列

### P1-01　把首连做成可恢复的流程

**负责人　Gemini 4 Neon**　｜　**复现与源码**

`desktop/src/main.tsx:22-25` 只在挂载时调启动函数。让首次 `status` 返回 `lost_connection`，随后模拟服务恢复，发现设备、打开面板都成功，再触发刷新。实测只有 `host → status → devices → open`，轮询计时器为 0，`initialized=false, live=false`。`desktop/src/desk.ts:226-245` 只重置 `first`，`desktop/src/desk.ts:177-180` 在尚未初始化时直接返回。窗口重建才有新的启动机会。初始成功后的轮询本有退避，不能解决这个分支。

另一个高频决策点在插线后。`desktop/src/desk.ts:214-222`、`desktop/src/Drawer.tsx:118-123` 与 `desktop/src/Drawer.tsx:146-152` 没有持久区分「尚未查找」与「查找完成，零台」。`naiwa/engine/registry.py:129-137` 保留设备状态，`desktop/src/Studio.tsx:54` 却把离线也叫待授权。用户会反复解锁一台实际已离线的手机。

**验收**　启动握手单飞，可见窗口内有限退避并有手动重试。分清服务未就绪、未扫描、零设备、离线、等手机确认、在线未开屏、只读、可输入。每态只给一个主要动作。保留用户触发才枚举真机，提供不接手机的演示入口。注入首个状态失败、空列表、拔线再插和拒绝授权，均能在原窗恢复。用新用户记录安装后到首帧、首个汉字的中位数与 P90，失败样本也计入。

### P1-02　Companion 扫码建信任，收到双向回执后才显示已配对

**负责人　GPT-6.3 Astra**　｜　**源码，详细契约见第 7 节**

`desktop/src/CompanionWizard.tsx:110-155` 要求往返两个公开证书文件、核对两组指纹、填写地址并另行开始投屏。手机在仅导入电脑证书后就可显示「已配对」，本地监听已经就绪即可显示投屏状态，见 `companion/src/io/naiwa/companion/MainActivity.java:449-470`、`companion/src/io/naiwa/companion/MainActivity.java:479-486`。电脑此时可能尚未取得手机证书。`naiwa/studio_enroll.py:343-355` 先落盘、再向池登记，`naiwa/pool.py:277-280` 仍可因旧配置使用中拒绝，改地址失败可造成磁盘和进程状态分叉。

**验收**　正常同网仅扫一次，保留两端确认和手机系统权限，无文件搬运、无手输地址。扫码过期、同码竞争、换网、错证、电脑重启、任一端提交中断、旧连接占用均有明确状态，旧有效身份能继续用。配对成功、等待录屏、等待电脑连接、首帧已到、可操控分别有可核对的回执。

### P1-03　无线拖动保留轨迹，键入保留光标，完成状态来自手机

**负责人　GPT-6.3 Astra**　｜　**源码**

`naiwa/studio.py:143-156` 只向 ADB 声明连续触控。`desktop/src/Screen.tsx:195-214` 在另一条路径忽略中间移动，松开才把首尾点与总时长发出，超过 5 秒直接返回。`companion/src/io/naiwa/companion/SafeAccess.java:270-284` 生成单直线，回调为 null。长按再绕过相邻图标拖动，停顿和折角都丢失。`naiwa/companion/endpoint.py:490-503` 只返回已派发。[Android 手势接口](https://developer.android.com/reference/android/accessibilityservice/AccessibilityService#dispatchGesture(android.accessibilityservice.GestureDescription,%20android.accessibilityservice.AccessibilityService.GestureResultCallback,%20android.os.Handler)) 明确区分提交与回调，并说明新手势会取消进行中的手势。

键盘未显示时，`companion/src/io/naiwa/companion/SafeAccess.java:550-560` 可以转到手动编辑。`companion/src/io/naiwa/companion/SafeAccess.java:383-401` 对未知选区按末尾拼接，再整段设置。用户想在两段文字之间插入，实际落点可能在末尾。不能把此回执当成光标正确的证明。

**验收**　使用带时间戳、有界的路径，按系统能力使用[连续笔画](https://developer.android.com/guide/topics/ui/accessibility/service)，区分提交、完成、取消、结果未知。测 L 形、长按停留、快速连滑、换向与断网，不重复提交。首选已选中且仍有效的机主 IME，缺光标信息时不要静默猜测插入点，提示切换键盘。测前后缀、反向选区、表情和中文连打，不经剪贴板，不调用 Agent 审批。

### P1-04　把审批理由、实际目标和任务意图放在同一视野

**负责人　Gemini 4 Neon**　｜　**源码与截图**

`naiwa/gateway.py:495-525` 将请求完整绑定到内部证据，但复核卡片对滑动只给起点，对文字不传原文。`desktop/src/Review.tsx:85-116` 显示风险、设备、应用、动作和任务尾号。打开留档 `dist/rc050/themes/review.png` 能见到中央遮罩盖住目标，用户需一直按住才能看屏幕。`desktop/src/Review.tsx:58-80` 预览时禁止回答，松手后得靠记忆判断。多步操作反复遇到「更改权限」时，用户无法仅凭同一个包名与坐标判断业务意图。

**验收**　宽屏并排显示当前画面与单次复核，窄屏可锁定预览后主动切回复核。突出设备、动作动词、可信来源的任务范围、目标框或滑动方向、文字模式和长度，明确标注手机提供的文案。没有可信任务意图时写明缺失。拒绝保持默认焦点。画面过期、设备变化、跨包提供方变化、票据过期和双击均不能放行。禁止显示草稿、秘密、原始凭据，禁止批量放行。用双任务同款按钮的误批率和单次核对时间判断改进。

### P1-05　将 MCP「已注册」「桥已通过自检」「客户端实际使用」分开

**负责人　GPT-6.3 Astra**　｜　**源码**

`desktop/src-tauri/src/files/mcp.rs:69-82` 把任何 Registered 映射成 connected，包括 `desktop/src-tauri/src/files/mcp/format.rs:65-76` 能识别但不代表当前启动器的 CLI 配置。`desktop/src-tauri/src/files/mcp.rs:154-167` 先写文件，再做握手。验证失败后，`desktop/src/McpConnect.tsx:18-31`、`desktop/src/McpConnect.tsx:39-41` 的失败回执 300 秒即清除。只要重扫仍为 connected，缺失回执就可重新显示绿色「已连接」。重启同样丢失回执。解释小字无法证明客户端已经重载。

**验收**　分离撤销时限和验证状态，下次扫描只证明配置存在。对当前可信启动器执行无手机副作用的初始化及工具清单自检，保留时间、版本和失败阶段，路径变更降为待验。区分客户端自报名称与实际调用记录，拿不到加载证据就不显示「正在使用」。逐一覆盖 Codex、Claude Code、Antigravity、DSH 的旧路径、写成功握手失败、重载、5 分钟过期、回滚与手动修改。任务错误带脱敏阶段码，明确下一步是重读、本人接管还是检查传输。

### P1-06　多机发现按物理身份调度，不能让离线手机拖住在线 USB

**负责人　GPT-6.3 Astra**　｜　**复现与源码**

`naiwa/studio_enroll.py:332-344` 每次登记生成一个单设备提供方，最多 16 个。`naiwa/companion/__init__.py:61-67`、`naiwa/companion/__init__.py:82-88` 每台探测预算 1.5 秒，并发仅在单个提供方内部。`naiwa/pool.py:282-301`、`naiwa/pool.py:313-339` 在按别名筛选之前串行遍历。实测一个本地提供方加 16 个每次等待 25 ms 的模拟离线提供方，指定 USB 仍耗 **407.8 ms**。若 16 台分别耗尽 1.5 秒，串行预算约 24 秒，非实测网络延迟。

同一物理手机按 Wi-Fi、USB 顺序返回，空别名的 auto 选 USB，指定首条别名则选 Wi-Fi。`desktop/src/desk.ts:217-220`、`desktop/src/Drawer.tsx:90-99`、`desktop/src/Drawer.tsx:152` 默认选择与「优先使用 USB」不一定一致。另有意设置的进程级互斥，`naiwa/pool.py:261-264`、`naiwa/pool.py:395-403` 在 A 使用 USB 时会拒绝 B 的 Companion。原因是未可靠关联两个信任域的物理身份，直接取消互斥会破坏接管。

**验收**　按提供方有限并发和总截止时间收集，别名冲突仍应停止，指定已知 USB 的选择路径不等待无关离线身份。在前述夹具中目标低于 150 ms。展示最终路线与原因。只有能证明是不同设备才放行混合路线，同机共享唯一 writer 和撤权代次。拔线、别名重排和重连后先重新观察，永不续投旧写请求。

### P1-07　从编码端到绘制端记录帧损失、卡顿与资源回收

**负责人　GPT-6.3 Astra**　｜　**源码与留档**

`companion/src/io/naiwa/companion/StreamWindow.java:37-41`、`companion/src/io/naiwa/companion/StreamWindow.java:59-69` 在新的关键帧到来或已有两帧积压时可清队。`companion/src/io/naiwa/companion/StreamWindow.java:28-33` 只带种类、时间戳、长度与负载。`naiwa/companion/endpoint.py:341-350` 收到后才交给 VideoHub，`naiwa/video.py:107-130`、`desktop/src/video.ts:473-474` 反映订阅侧损失。慢消费者造成手机端丢弃后，**桌面仍可能显示零丢帧**。主动丢弃受损依赖链是合理的低延迟策略，缺的是可观测性。

`naiwa/video.py:20-23` 每订阅最多 6 帧在途、4 帧待发，这是缓冲上限，不能直接相加当作固定延迟。`desktop/src/video.ts:232-241` 为握手和等待图像分别设定 6 秒与 8 秒限时，静止画面不会被持续判超时。`desktop/src/Screen.tsx:61-83` 对传输或授权票据错误重新订阅，退避上限 8 秒，其他故障可从 `desktop/src/Screen.tsx:297` 手动重订。`desktop/src/video.ts:305-331`、`desktop/src/video.ts:399-407` 有关闭解码器、断开观察器、缩小画布与释放原生帧的明确路径。没有足够证据判定泄漏或证明长期无泄漏。

留档 `dist/rc050/refinements/native-steady.log:14`、`dist/rc050/refinements/native-steady.log:18` 的 30 秒演示分别绘制 59.80 和 59.56 fps，后者建流以来最大解码 678.9 ms、最大相对积压 670.439 ms。四条协作任务不能等同四路真机同时解码。`docs/V050_REPORT.md:35` 另记并行负载下 57.56 fps。`desktop/src/Screen.tsx:324-326` 的毫秒值是相对积压，不能当触控到显示的总延迟。

**验收**　源帧序号、编码、出队、收包、解码、替换、绘制、关键帧恢复分别计数。区分静帧省电和只有心跳的停流（`companion/src/io/naiwa/companion/StreamWindow.java:76-84`、`naiwa/companion/endpoint.py:342-345`）。动态测试图在 USB 与 Companion 各跑 30 分钟，记录每秒最低帧率、绘制间隔 P95/P99、最长停顿、触控到显示、重连首帧、内存、句柄和 GPU 占用。60 Hz 稳态建议每分钟实绘均值至少 59 fps、P99 间隔不高于 33.4 ms，干净链路各段零丢帧，有负载时如实分段报告。循环隐藏、恢复、旋转、断线 100 次后不得出现持续增长的订阅、帧或句柄。

### P1-08　让手机真实权限和生命周期决定桌面上的可控状态

**负责人　GPT-6.3 Astra**　｜　**源码，未作厂商真机归因**

`companion/src/io/naiwa/companion/MirrorService.java:147` 的通知使用本次请求的 control，实际操作还依赖 `companion/src/io/naiwa/companion/MirrorService.java:293-299` 和 `companion/src/io/naiwa/companion/SafeAccess.java:57-68` 的实时条件。`companion/src/io/naiwa/companion/CompanionServer.java:82` 返回的布尔值经 `naiwa/companion/endpoint.py:69-77` 缓存为 blocked 后，`desktop/src/Studio.tsx:146-147` 将其描述为手机未授权，`desktop/src/Screen.tsx:157-161` 会挡住操作。已授权但服务重绑中、共享范围待确认与主动拒绝无法靠这一位区分。

**验收**　提供原因、观测时间和授权代次。手机及桌面同步区分仅观看、等待整屏确认、无障碍重连、输入法不可用、网络已变化、投屏被收回。服务重绑后主动只读复核，旧动作零重放。保留 `companion/src/io/naiwa/companion/MirrorService.java:71`、`companion/src/io/naiwa/companion/MirrorService.java:85-108`、`companion/src/io/naiwa/companion/MirrorService.java:205` 的停止和不自动重启语义。按第 5 节厂商矩阵分别做熄屏、进程回收、权限撤回、重新授权与网络切换。

## 4　P2 与明确删减项

### P2-01　配置预览中浅色主题的标点、所有主题的注释偏淡

预览为 12.5 px 普通文本（`desktop/src/studio.css:651-663`）。从 `desktop/src/base.css:8-12`、`desktop/src/base.css:32`、`desktop/src/base.css:45-49`、`desktop/src/base.css:69`、`desktop/src/base.css:79-83`、`desktop/src/base.css:103`、`desktop/src/base.css:113-117`、`desktop/src/base.css:137` 取实际颜色，按 sRGB 线性化后计算相对亮度对比度。下表为前景与指定底色的比值，未把玻璃混色或抗锯齿截图当成 CSS 实色。参考 [WCAG 2.2 普通文本 4.5∶1](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum)。

| 主题 | 主文字 / 基底 | 按钮字 / 强调色 | 标点 / 代码底 | 注释 / 代码底 |
| --- | ---: | ---: | ---: | ---: |
| obsidian · 曜石黑 | 17.18 | 9.79 | 4.51 | **3.92** |
| clay · 暖陶砂 | 16.08 | 10.12 | 4.56 | **3.72** |
| crystal · 极光白 | 14.27 | 6.84 | **3.83** | **3.93** |
| parchment · 羊皮纸 | 14.76 | 7.26 | **3.73** | **3.90** |

系统深浅分别复用 obsidian 与 crystal，默认 obsidian（`desktop/src/workspace.ts:41-49`、`desktop/src/workspace.ts:66-88`）。检查 MCP 模板中的引号、逗号和含注释的配置，直接调整 token，四主题及系统热切换均应达到门槛。`desktop/src/ThemePicker.tsx:26-35` 使用 radio 角色，补齐箭头切换与单一 Tab 停靠点。

### P2-02　手机接收键盘后，桌面焦点缺少明显出口

`desktop/src/Screen.tsx:13-14`、`desktop/src/Screen.tsx:139-150`、`desktop/src/Screen.tsx:237-255` 自动聚焦 IME，Tab、Shift+Tab 被送往手机，Esc 映射成返回。独立子窗还跳过 Alt+D/K（`desktop/src/Handset.tsx:206-215`）。`desktop/src-tauri/src/geometry.rs:29` 允许短边 238 逻辑像素，按 `desktop/src/phone.css:113` 的容器比例，该宽度下按钮约 21 × 24 px，`desktop/src/phone.css:143-146` 隐藏部分功能。给出「键盘正发往手机」提示与可见的 F6 焦点切换，保留 F8。最窄尺寸能通过键盘到达退出、接管、恢复和设置，再测 150% 与 200% 缩放。

### P2-03　剧本让用户在步骤与画面之间来回切换

`desktop/src/Screen.tsx:45`、`desktop/src/Screen.tsx:86-90` 仅在总览订阅视频，`desktop/src/Playbooks.tsx:223-227` 的「查看手机」切离剧本。`desktop/src/main.tsx:38` 卸载工具页，`desktop/src/Playbooks.tsx:193-201`、`desktop/src/Playbooks.tsx:242-256` 的实参预览存于组件状态，回来可有进度却没有原预览。宽屏为当前步骤共用同一视频面板，窄屏保留步骤摘要。离开后不能用默认值冒充实际参数。保留 `naiwa/studio_playbooks.py:193-206` 的只读复核，结果未知时按钮不得补发。

### P2-04　空闲 rAF 测试覆盖不到指针移动成本和重复采样

`tools/probe_themes.py:24-36` 在过渡后每次取样 1.5 秒。本轮重新统计 `dist/rc050/refinements/themes-final.log:1-41` 的四主题共 40 组，rAF 请求和回调均为 0。该轮使用演示服务，未单独覆盖系统主题动态切换。`desktop/src/motion.ts:16-18` 是有限帧请求。`desktop/src/optics.ts:82-86`、`desktop/src/optics.ts:157-181` 对移动事件遍历匹配祖先，读矩形并写多个样式变量。`desktop/src/DynamicIsland.tsx:160-179` 和 `desktop/src/Screen.tsx:307-322` 各有取样逻辑。可见无设备状态仍按 2.4 秒轮询（`desktop/src/desk.ts:177-205`），隐藏时主动清理（`desktop/src/desk.ts:251-262`）。不要据此宣称 CPU/GPU 为零，也没有证据把长帧归因于光效。将同窗指标合并为一份订阅，对快速划过卡片的事件按需要合帧，先读几何再写样式。验收静止不续订帧，比较开启与关闭光效时的布局次数、主线程长任务和视频间隔。

### P2-05　独立实现证明没有绑定到即将发布的完整快照

`tools/audit_prism.py:88-118`、`tools/audit_prism.py:121-147` 比对文件、栅格像素、连续七行和去空白后连续 96 字节，跳过指定的固定 HTML 头。`dist/rc050/refinements/prism-final.log:1-5` 留档为本项目 449 文件，对照 74 与 880 文件，6 处固定头，未报其他匹配，亦见 `docs/V050_REPORT.md:40`。本轮未定位到两棵原始参考树，未重新运行该比对。短片段、改写和设计来源不能靠零匹配证明。`.github/workflows/ci.yml:47`、`.github/workflows/release.yml:50` 的常规审核也不等于这项双树检查。

打标前记录候选树清单摘要、工具版本、`codex-prism` 与 `obsidian-prism-main` 各自版本和豁免摘要，独立核对新增 CSS、图形、字体与图标来源，保留比对记录。不存在证据足以将此项升级成已发生的许可泄漏。

### P2-06　帮助文本也会触发整页密码保护

用单个不可编辑、不可点击标签构造本地帮助页。`FAQ` 与 `Account help` 两种模式都得到 `ok`。改成 `FAQ: change password`，默认、严格两种模式都得到 `password, protected=true`。根因是 `naiwa/safety/payment.py:180-184`、`naiwa/safety/payment.py:220-225` 扫描任意标签，`naiwa/safety/policy.py:240-244` 直接保护整页。代价是正常查资料也会停下。先改为解释「发现可能涉及凭据的页面，请本人继续」，统计非敏感原因码。没有可靠排除输入风险的证据前保留硬拒绝。

### P2-07　启动失败在审计日志建立之前消失

`tools/setup.cs:210-211` 启动宿主即结束，`desktop/src-tauri/src/daemon.rs:310-328` 将启动通告后的 stderr 丢弃并在 20 秒未就绪时返回错误。`desktop/src-tauri/src/main.rs:2`、`desktop/src-tauri/src/main.rs:247-249`、`desktop/src-tauri/src/main.rs:320-324` 把 GUI 启动失败收束为标准错误输出。开始菜单用户可能只见窗口退出。`naiwa/audit.py:189-215` 记录已经发生的任务，不能解释 WebView2 缺失或守护进程尚未启动。用原生对话框给出阶段码、版本和修复入口。允许预览并复制脱敏摘要，禁止导出原始 stderr、路径、序列号、文本、视频票据和证书私钥。Windows 包未做 Authenticode 签名（`docs/RELEASE.md:13`），下载页需把 Windows 发布者身份与 Android 签名分开说明。

### Cut · 不做或移除

| 编号 | 决定 | 可复查的理由与替代 |
| --- | --- | --- |
| CUT-01 | 移除空工作台的「30 天」热力和完成率 | `desktop/src/Studio.tsx:159-164`、`desktop/src/ActivityHeatmap.tsx:178-204` 读到的是 `naiwa/desktop.py:183` 的当前服务索引。`naiwa/gateway.py:126-142` 最多保留 128 份。内存写 129 份各有一条记录的日志，索引为 128，新网关为 0。不能推断磁盘日志丢失。首屏放连接动作，审计页明确标为本次服务可见任务。 |
| CUT-02 | 移除灵动岛伪进度条 | `desktop/src/DynamicIsland.tsx:109-117` 对步数取模 12，第 12 步显示满格，第 13 步回到 18%。显示完成步数、当前设备和等待原因。仅在剧本总步数已知时展示比例。 |
| CUT-03 | 不做通用 BYOK 聊天工作台、第二套执行器 | `naiwa/contract.py:70-159` 和 `naiwa/studio_playbooks.py:173-194` 已有共用的单步路径。另建模型专用输入与审批链将迫使 P0-01、P0-04 的验收矩阵重复一次。保留第 6 节的受限试验边界。 |
| CUT-04 | 不做断线无感切路并自动续写 | `naiwa/stdio.py:144-152`、`naiwa/companion/endpoint.py:396-407` 将丢失回执视作结果不明，`naiwa/pool.py:395-403` 保护不同信任域。消息提交后若回执丢失，重发会造成重复业务。只能重建观看、提示核对并获新租约。 |

## 5　四种用户从打开到放弃的具体时刻

### 第一次使用的学生

以下分钟是走查脚本的时间窗，未测真实用户完成时间。

| 阶段 | 用户看见什么、在哪里停住 | 应当发生的下一步 |
| --- | --- | --- |
| 0–1 分钟 | 下载 `NaiWa-Phone-0.5.0-setup.exe`，按当前账户安装。依赖 .NET Framework 4.8 和 WebView2，桌面程序没有 Windows 发布者签名（`README_CN.md:21`、`docs/RELEASE.md:9-13`）。缺运行时没有手机层日志可查。 | 安装前展示来源、校验和依赖，就绪失败给可读阶段码。P2-07。 |
| 1–2 分钟 | 默认真机，演示入口在文档的 `--demo`。向导四项并列「免费投屏、本机 AI、网页 AI、开发者」（`README_CN.md:31`、`desktop/src/Guide.tsx:20-25`）。只想把手机投上来的人还得决定「无线扫码」是哪一种码。 | 默认突出「数据线连接」「用 Companion 扫码」「先试演示」。把 MCP 与开发者配置放到首帧之后。P1-01、P1-02、CUT-01。 |
| 2–4 分钟 | 找到「关于手机」点版本号、开 USB 调试、插可传数据的线、解锁确认指纹、点「发现设备」再开主屏。详细步骤其实已写在 `desktop/src/GuideRoutes.tsx:137-150`。充电线或缺驱动时，扫描后仍可能只显示原提示。 | 把当前一步放在结果旁。离线、待确认、没发现分开处理，不让人盲目重复授权。P1-01。 |
| 4 分钟以后 | 能看见画面，点击搜索框打中文才是首次价值。若短英文成功，中文却要求额外键盘，用户不会把它理解为无障碍编辑能力不同（`README_CN.md:66-74`）。若改走 Companion，还要交换证书。 | 演示一个无副作用的本地搜索，显示「可以观看 / 可点击 / 中文输入已验证」，只在需要时解释可选键盘。P0-03、P1-02、P1-08。 |

**放弃点**是首次失败后界面没有提供新信息。先统计首帧与首个可验证输入，入口点击量和打开窗口不能代表激活。

### 产品负责人

| 用户已有的选择 | 对 NaiWa 的压力 | 应该验证的差异 |
| --- | --- | --- |
| [scrcpy](https://github.com/Genymobile/scrcpy) 已提供 USB、TCP/IP 投屏和键鼠操控 | `README_CN.md:31` 明示捆绑 scrcpy-server，仅靠皮肤和帧率选择缺乏迁移动机。 | 用户可否在一次不中断的会话中自己输入、交给 Agent、再接管。P0-01 至 P0-03。 |
| [Apple iPhone Mirroring](https://support.apple.com/en-ca/120421) 把已有账户和设备关系作为连接条件 | Windows 与 Android 之间缺少同类预置信任。两次传文件直接暴露了证书管理成本。 | 第一次只扫一次，第二次认出同一设备，权限依然由手机确认。P1-02。 |
| [豆包手机助手](https://o.doubao.com/) 以日历、壁纸等结果展示能力，[字节 UI-TARS](https://github.com/bytedance/UI-TARS-desktop) 展示通用多模态 Agent 能力 | 新人比较的是完成一件事的步骤，协议数量不形成首次价值。 | 用可核验的便签草稿示例，在动作前、后和接管时分别证明做了什么。`docs/PLAYBOOKS.md:12-18`、P1-04。 |

最值得验证的客户是已经使用多个 Agent、又要在 Windows 看管实体 Android 的开发者、运营和测试人员。建议定位为「在同一块手机画面看清哪个 Agent 正在做什么，随时接回来」。现有材料没有付费、留存或任务完成率数据，不能断言已有市场契合。把「10 倍」设为可证伪的假设。在相同手机与同一组录入任务上，对照用户原本的投屏加人工交接流程，记录每次成功任务的人工干预分钟数、错误重复写入、接管后残留写入和七日复用。只有干预时间降到基线十分之一且安全指标不倒退，才使用该表述。

### 每天使用多名 Agent 的用户

1. 在 Codex 里处理 TOML，在 Claude Code、agy 中处理 JSON/JSONC，DSH 还有 Cordis （`README_CN.md:148-156`、`naiwa/config.py:242-274`、`docs/ARCHITECTURE.md:106`）。用户点完「接入」先看绿标，真正调用时才发现进程没有重载。P1-05 应把失败阶段和配置备份回执分开显示。
2. 两个会话读同一机时，各有短租约。一个 Agent 等批准时保留物理设备写锁，另一个仍可观察，但写入收到 `device_busy`。同一客户端并发还可能是 `client_busy`（`naiwa/gateway.py:279-295`、`naiwa/gateway.py:448-489`、`tests/test_gateway.py:190-205`）。给出等待的设备和任务尾号，等该步结束再重新观察，禁止排队重放原写操作。
3. `phone_step` 之后的 ready 只能说明观察到可继续的变化。`naiwa/lease.py:248-293` 对应用、文字与普通交互采用不同的回读条件，`naiwa/gateway.py:466-484` 连续两次未核实时要求重读。用户最需要区分「没发」「已发待核实」「被人拒绝」。当前审计保留状态而非具体异常原因（`naiwa/audit.py:202-215`）。P1-05 应将脱敏原因码与下一步一并返回。
4. 官方剧本「核算后记录一笔开销」明确不会读取计算器结果，记录的是预填金额（`docs/PLAYBOOKS.md:16`）。`naiwa/playbooks.py:25-30` 的 verify 是应用前台，click 是变化。`naiwa/studio_playbooks.py:143-150`、`naiwa/studio_playbooks.py:201-206` 没有验证外部交易。用「已核对输入」「等待本人提交」描述结果。P2-03 减少画面切换，不能取消检查点。

### 首席系统与安全架构师

**需要保护的资产**是机主已授权的控制权、手机内容、输入焦点、配对身份和外部业务动作。信任机主与本地原生宿主。把手机应用文案、外部模型输出、Agent 名称、局域网发现和其他普通客户端输入作为不可信数据。泄露的同账户进程权限、已失陷的操作系统超出当前协议可以单独保证的范围。

| 边界 | 已有约束 | 审计结论和关联项 |
| --- | --- | --- |
| MCP 与本地管理 | `naiwa/http.py:63-66` 仅监听 IPv4 回环，`naiwa/http.py:101-114` 区分 Agent、桌面和可选远端密钥，`naiwa/http.py:137-145` 分开路由与会话。`naiwa/http.py:206-237` 检查来源地址、Host、Origin、查询串与角色令牌。`naiwa/platforms.py:140-146` 在 Windows 保护发现数据。 | MCP 身份不是桌面权限。`docs/ARCHITECTURE.md:106` 的客户端名称仅作显示。远端入口只应保留 MCP 和状态。P1-05 的自检不应加载配置里任意可执行命令。 |
| WebSocket 原始视频 | `naiwa/http.py:373-378`、`naiwa/http.py:416-418` 在建立连接后核验首条消息。`naiwa/desktop.py:68-89` 的授权票据 10 秒有效、取出即移除，绑定视频对象和面板。`naiwa/safety/scene.py:253-262` 给 Agent 独立重绘或黑图。 | WS 不靠浏览器 Origin 单独鉴权。视频票据、原始画布、桌面令牌不得交给 BYOK 或日志。每次重新订阅换票。P1-07、CUT-03。 |
| 屏幕提示与越权代理 | `naiwa/contract.py:154-159`、`skills/naiwa-phone/SKILL.md:18-22` 要求把屏幕文字当作不可信数据，但 `naiwa/safety/scene.py:225-249` 会把可见短标签交给模型。`naiwa/safety/policy.py:84-101` 的标题和文字期望是可选条件。 | 手机文案可能与用户目标冲突。模型即使选中了页面真实存在的按钮，也未证明机主要求这项业务。把任务范围绑定到机主发起的意图，屏幕内容不增权，重要副作用由人逐次核对。参考 [OWASP 关于间接提示注入的防御](https://genai.owasp.org/llmrisk/llm01-prompt-injection/)。P1-04。 |
| 单次批准 | `naiwa/safety/approval.py:139-149` 只接受一次回答，`naiwa/desktop.py:361-387` 在允许时重读，`naiwa/gateway.py:616-627` 派发线程再核验。风险操作走 `naiwa/safety/mode.py:75-93`。 | 内存调用验证，交易、授权、发送、覆盖、提交等两种模式都要求复核。普通 access 来源的 unknown、ambiguous、未验证滑动、长按与编辑键只在严格模式要求复核。日常操作保留差异，对意图不确定的副作用不要靠模式名称解释。P1-04、P0-04。 |
| 线程和写入 | `naiwa/pool.py:68-85` 的每机 I/O、writer、接管锁和所有权锁分工不同。`naiwa/gateway.py:328-339` 对越过派发边界的异常返回结果不明，`naiwa/stdio.py:125-152` 不替用户重发。 | 最大维护风险在多个语言各自表达代次、状态和权限。为每类命令建立统一的可执行契约，主键由物理设备、画面、租约和请求序号组成。保留未知回执。P0-01、P1-06。 |

#### 按输入路径核对凭据保护

| 路径 | 已核对的最后边界 | 结论 |
| --- | --- | --- |
| USB Agent 文字 | `naiwa/engine/provider.py:351-360` → `access/src/io/naiwa/access/Observation.java:50-58`、`access/src/io/naiwa/access/Observation.java:580-604` | 重新取焦点并检查密码属性、输入类型、凭据和写动作。没有在此处分流到机主 IME。 |
| USB Agent 控件、按键、坐标、滑动 | `naiwa/gateway.py:678-697` → `naiwa/engine/input.py:196-209`、`naiwa/engine/input.py:289-323` | 手势会检查存活，取消时尝试 CANCEL。语义拒绝依赖先前观察。P0-04。 |
| Companion Agent | `naiwa/companion/endpoint.py:505-527`、`companion/src/io/naiwa/companion/SafeAccess.java:596-622` 消耗一次性证明，树和编辑器在 `companion/src/io/naiwa/companion/SafeAccess.java:208`、`companion/src/io/naiwa/companion/SafeAccess.java:264-265`、`companion/src/io/naiwa/companion/SafeAccess.java:417-441` 校验。 | `companion/src/io/naiwa/companion/DesktopKeyboard.java:134-160` 校验 IME 代次、包、可见性、输入类型和有效性。系统标志有防线，自绘语义及排队期间的变化仍需 P0-04 真机验收。 |
| 剧本、视觉候选 | `naiwa/studio_playbooks.py:45-58`、`naiwa/studio_playbooks.py:173-194` 使用严格租约和正常工具。`naiwa/lease.py:58-95` 对模型处理前后重读，`naiwa/safety/projection.py:484-500` 检查视觉候选。 | 不允许另辟剧本或模型专用写入器。对受保护页，测试要求黑图、无动作，见 `tests/test_control25.py:972-982`、`tests/test_control25.py:986-1017`。 |
| 机主专用分支 | `naiwa/engine/provider.py:387-422` 短 ASCII 走 scrcpy，Unicode 走编辑器或机主已选 IME。`companion/src/io/naiwa/companion/OwnerInput.java:15-25` 校验 Binder 调用者和权限。`naiwa/companion/endpoint.py:490-503` 与 `companion/src/io/naiwa/companion/SafeAccess.java:522-536` 区分 manual 和 act。 | 机主直接键入与显式 Ctrl+C/V 是不同路径（`desktop/src/Screen.tsx:239-255`）。保留真实主人的控制权。不得让模型把机主路径当回退。P0-02、P0-03。 |

#### Android 真机验收矩阵

以下是 P0-03、P0-04、P1-03 与 P1-08 所需的实际样本。`docs/COMPANION.md:258` 说明现有回环使用合成数据和内存目录。未取得真机结果的格子不能判通过。

| 设备族 | 目前能证明的内容 | 首选试验与通过条件 |
| --- | --- | --- |
| 华为 EMUI、兼容 Android 的 HarmonyOS 机型 | `naiwa/engine/checkup.py:38-42` 明示调试接口可能不可用。`access/src/io/naiwa/access/Observation.java:222-225` 保留跨包组件提供者。 | Launcher 小组件、浮动栏、系统键盘与微信 XWeb 共存时，机主可直接操作。Agent 对跨包目标逐次复核，提供者变化需重新观察。无 ADB 或不支持 APK 的系统明确标不支持。 |
| 小米 / Redmi HyperOS | `naiwa/engine/checkup.py:18-22`、`naiwa/engine/checkup.py:156` 区分 USB 输入授权。 | 对比仅观看、已授操控、后台限制后恢复。说明缺失的具体权限，权限恢复不自动执行旧动作。 |
| OPPO / OnePlus、vivo / iQOO | `naiwa/engine/checkup.py:23-32` 有品牌引导，未提供真机存活时长。 | 测省电模式切换、服务解绑重绑、进程回收、输入法隐藏、屏幕旋转。首个失败可诊断，恢复后只读核验先行，停止时释放投屏与通知。 |
| Android 14+ 基线机 | `companion/AndroidManifest.xml:5-10`、`companion/src/io/naiwa/companion/ProjectionGuard.java:21-26` 区分授权、可见性和几何条件。 | 测单应用、整屏、撤销和再授权。单应用同尺寸也保持只读。遵守 [Android MediaProjection 单次授权要求](https://developer.android.com/about/versions/14/behavior-changes-14#media-projection)，不做保活重启后静默复用。 |

#### Windows 数据与退出边界

主窗关闭后，本地服务仍可响应。新审批可恢复窗口，但恢复不能自动同意（`desktop/src-tauri/src/main.rs:197-208`）。真正退出走 `desktop/src-tauri/src/tray.rs:49-50` 与 `desktop/src-tauri/src/host.rs:539-562`。`docs/V050_REPORT.md:34-36` 记录的是隔离环境自动调用退出处理器。P0-06 还需物理托盘点击和外部长连接验收。

`tools/setup.cs:33-37` 管理的是 `%LOCALAPPDATA%/Programs/NaiWa Phone`。Studio 身份目录为 `%LOCALAPPDATA%/NaiWaPhone/Companion/<alias>`（`naiwa/studio_enroll.py:58-69`），`NaiWa-Companion-Lab` 来自 `docs/COMPANION.md:142-146` 的 CLI 示例。没有发现卸载器主动删除这两处的逻辑。卸载不等于解除信任，若用户希望撤销配对应另行在两端明确执行。任何升级都不应自动扫描、覆盖或清理这些目录。

## 6　战略选择一　MCP 核心还是内置 BYOK 指令栏

**决定　v0.6.0 的默认路径是本地投屏、一次扫码、可预览的示例剧本和现有 MCP。** 不发布通用聊天和无人值守模型循环（CUT-03）。如果需要验证自然语言入口，只允许一个可独立关闭、默认不启用的「一句话选剧本」试验。以下是决策边界，不计为另一个 P1。

| 维度 | 纯 MCP 执行与治理 | 内置 BYOK |
| --- | --- | --- |
| 新手首次价值 | 无模型也能投屏和跑内置示例（`README_CN.md:9`、`docs/PLAYBOOKS.md:12-18`）。自由指令仍需外部客户端。 | 已有密钥但没装开发工具的人，可省掉客户端注册。没有密钥的学生仍要选服务、开通、管理费用、填密钥和同意外发。两条路都无法替代手机授权。 |
| 日常使用 | `naiwa/stdio.py:57-81` 连接共享服务，用户沿用熟悉的模型、历史、工具与预算。 | 可在画面旁输入意图，缩短切窗距离。若内置模型也持有会话，仍要和现有 Agent 争用同一个 writer（`naiwa/gateway.py:462-489`）。 |
| 成本与运维 | 本项目维护工具契约、投影、回读、传输、接管。模型费用由用户现有客户端承担。 | 完整循环每次观察都可能带来推理、上下文、图片、限流和重试开销。多供应商还要维护结构化输出差异、账单、取消、代理、超时和版本兼容。 |
| 数据与权限 | `naiwa/lease.py:134-156` 与 `naiwa/safety/scene.py:225-262` 生成受限投影，外部客户端仍可能把它送往云端。 | 产品自身成为对外发送者，增加密钥托管、外发范围、远端返回内容和间接提示注入责任。直接发送手机视频将破坏现有分层。 |
| 可靠性 | `naiwa/studio_playbooks.py:278-295` 区分暂停、未知、完成。支持审计和手动推进。 | 提示循环若把超时当失败再试，会重复业务。固定一次分类请求加本地校验，才有清晰的预算与停止点。 |

**成本口径。** 对一项任务累加各次调用的输入量乘输入单价、输出量乘输出单价，以及按供应商口径计费的图像和其他费用。把失败调用也计入，再除以经回读确认完成的任务数。另计请求延迟、审批等待和手机回读耗时。没有指定模型和报价，不能给出可信的每次金额。以「打开便签，填写提纲，等本人保存」为例，示例剧本调用模型 0 次，受限指令栏至多 1 次，自主循环的调用量随观察次数增长。

**若试验获准，边界如下。**

1. 指令栏只接收机主手输的需求。默认先在本地匹配允许的剧本，匹配失败才展示一次外发预览。只发送用户确认的请求和无敏感默认值的剧本目录，不发手机图像、控件树、剪贴板、历史或配置。私人参数在本地表单补齐。
2. 独立的本地模型适配进程只接一个受支持的服务，凭据由原生受保护存储管理，前端只持句柄。提供清除、限额和撤销授权。无设备令牌、审批 API、原生输入、任意网络工具或文件读取能力。模型回复只能是受限的剧本标识和声明过的参数建议。未知字段、越界参数和陌生应用直接拒绝。
3. 宿主用 `naiwa/playbooks.py:78-111` 的校验和 `naiwa/studio_playbooks.py:128-183` 的既有执行路径。展示设备、应用、参数、停靠点和最大步数，本人点开始。只允许同一会话的单步推进，最长建议 5 步。发起模型请求前固定任务代次。F8、断线、超时或窗口关闭后丢弃迟到计划。结果未知仅允许重读，密码永远不能转为复核。
4. 放量前对照无需密钥的示例入口，按「已有密钥」和「无密钥」分组比较首个已验证任务完成率、时间、单次成功成本、错误应用率与支持请求。建议完成率至少提高 15 个百分点、每任务至多一次外部调用，越权写入与未同意外发均为零才保留。否则移除试验，不给主程序增加常驻依赖。

## 7　战略选择二　Companion 局域网一次扫码配对

### 7.1　现有能力与不可混用的两个二维码

当前「无线调试」通过 `naiwa/engine/pairing.py:21-22`、`naiwa/engine/pairing.py:106-127` 查 Android ADB 服务，使用系统无线调试扫码器。`naiwa/engine/qrcode.py:2-6` 的固定 3-L 编码只容纳 53 字节。下述两项 32 字节值本身已经超出容量。不能复用现有固定尺寸编码器，也不能让 ADB 的配对码成为 Companion 凭据。新增二维码生成与离线扫描组件要做 Apache-2.0 兼容性和来源复核。

当前 Companion 桌面向导校验 16–128 个 UTF-8 字节的口令、创建或解锁电脑身份、导出 `desktop.crt`、手机导入、手机再导出 `phone.crt`、电脑导回、分别核对 64 位十六进制指纹，最后填写手机 IPv4 与端口（`desktop/src/enrollment.ts:13-32`、`desktop/src/CompanionWizard.tsx:100-155`）。`naiwa/studio_enroll.py:303-314` 的草稿可保留 900 秒。这个期限不宜直接作为可扫描邀请的有效期。

应保留的基线如下。

- 电脑长期证书为客户端用途，当前有效期 730 天，私钥加密落盘（`naiwa/companion/__main__.py:42-64`）。手机长期密钥由 AndroidKeyStore 管理，证书亦为 730 天，当前按一台已配对电脑保存，解除时删密钥（`companion/src/io/naiwa/companion/Pairing.java:42-58`、`companion/src/io/naiwa/companion/Pairing.java:89-108`）。不要在重新扫码时静默覆盖旧电脑。
- 业务连接由电脑连手机。`naiwa/companion/transport.py:73-82`、`naiwa/companion/transport.py:120-135` 使用 TLS 1.3、限定信任材料、比较手机证书摘要。手机端 `companion/src/io/naiwa/companion/PinnedTls.java:21-39`、`companion/src/io/naiwa/companion/PinnedTls.java:53-57` 核对客户端证书及有效期。地址变化不应改变信任身份。

### 7.2　两端体验与消息顺序

| 阶段 | Windows | Companion APK | 成功条件 |
| --- | --- | --- | --- |
| 准备 | 无线配对 → Companion → 用手机扫码。显示所选网络、别名和「只配对，不授予操控」。首次创建或解锁本地加密身份，保留已有文件方式。 | 打开「配对电脑」，明确选择「扫电脑上的 Companion 码」。相机权限只在此时请求。 | 两端都由本人启动，校验已有身份及冲突，未开投屏。 |
| 展码 | 选择一块 LAN 网卡，显示二维码、90 秒倒计时、换网络、取消。 | 扫一次，识别协议版本和邀请时限，显示正在验证电脑。 | 手机先验证短期 TLS 身份，通过后才发送一次性令牌。 |
| 核对 | 显示手机别名、请求替换的旧身份及本次核对码。 | 显示电脑别名、相同核对码与即将授予的范围。 | 两边明确同意，核对码不符即取消。无需抄录 128 位指纹。 |
| 双向验证 | 用现有长期客户端证书回连手机的临时配对验证端口。 | 临时端口只响应证书与回执验证，不接受投屏或操作。 | 双方通过长期证书 mTLS，确认各自持有对应私钥，再提交配对。 |
| 使用 | 「已配对，等待手机授权」→「等待首帧」→「仅观看 / 可操控」。 | 选「仅观看」或「本次允许操控」，后者明确显示无障碍与整屏条件。本人点开始并通过录屏系统对话框。 | 收到第一帧才显示正在投屏。下一次解锁已有身份并重用固定证书，重新取得当次录屏许可。 |

一次扫码消除文件传输和手输 IP。它不静默安装 APK、不替用户切换输入法，也不把配对当作操作授权。当前 `companion/AndroidManifest.xml:5-10` 未声明相机，新扫描流程应提供拒绝相机后的兼容选项。

### 7.3　最小协议与信任边界

1. **会话隔离。** 仅在本机前台点「生成」后，一个独立配对监听器绑定所选 LAN 地址和随机高端口，仅处理配对消息。现有 `naiwa/http.py:127-145` 的 MCP、视频和管理端口保持回环。生成随机 128 位会话 ID、256 位单次令牌和本次专用 TLS 服务端证书。电脑现有证书只有客户端用途，不充当临时服务端证书。
2. **扫码载荷。** 用版本化、本地解析的紧凑格式包含协议版本、会话 ID、候选地址及端口、有效期、临时叶证书 DER 的 SHA-256 摘要和单次令牌。限制长度、候选数和地址类型。令牌不进 URL、浏览历史、剪贴板、日志、错误上报、mDNS 或截图回放。界面仅显示受控的临时二维码，窗口关闭、刷新、超时或网络变化立即失效。用电脑单调时钟执行 90 秒截止。
3. **先固定身份再发送秘密。** 手机在所选本地网络建立 TLS 1.3，验证二维码绑定的短期证书、用途和有效期。错证、重定向、版本降级均停止，不接受任意自签证书。禁用 0-RTT 和早期数据（[TLS 1.3 的重放约束](https://www.rfc-editor.org/rfc/rfc8446.html#section-8)）。令牌只在已验证的加密通道内部发送。电脑按会话原子占用一个候选，设置并发、消息大小、错误次数和读写截止。不能复用已消费令牌。重新开始必须换码。
4. **绑定两台设备。** 通道内交换双方随机数及长期公有证书，核对证书格式、用途、时效、已存指纹和角色。两端从相同的规范化会话记录生成短核对码，绑定协议版本、双方角色、会话、随机数和两张长期证书。短码只供机主对照，不接受它单独登录。既有 pin 不符必须进入明确的换机流程。之后用长期身份完成反向 mTLS 核验，手机保留 [Android Keystore](https://developer.android.com/privacy-and-security/keystore) 私钥，电脑只加载已解锁的原私钥。二维码被旁观者拍走仍有抢占风险，绝不采用「先扫即永久信任」。
5. **恢复与原子发布。** 配对状态为准备、已占用、待双方确认、已验证、待提交、已生效，另有过期、取消、已撤销。先为别名和当前配置版本预留登记权，再暂存手机证书与配置，核验摘要、执行受控替换。双方持久化同一事务 ID 与提交回执，回执丢失只允许基于已固定身份查询或幂等完成事务，禁止靠旧二维码重试。任一端未知时界面显示「待完成」，不开放业务。不假设两台机器能同时写盘。保留旧可用配置直到双方确认，失败可恢复到旧版本，清除临时私钥、监听和服务通告。
6. **轮换与撤销。** 到期前提示双方续配，主动解除立即停流、撤销输入与待审票据、清理本地信任记录。对端离线时说明只完成本端解除。重装、遗失私钥或证书改变均需重新核对，不能通过别名、IP 或同一 Wi-Fi 自动恢复信任。保留现有手工证书流程供受管环境使用。

### 7.4　Windows 多网卡、Clash、VPN 和 mDNS

- 用 [GetAdaptersAddresses](https://learn.microsoft.com/en-us/windows/desktop/api/iphlpapi/nf-iphlpapi-getadaptersaddresses) 枚举运行中的单播接口。第一版与 `companion/src/io/naiwa/companion/Pairing.java:121-142`、`docs/COMPANION.md:51` 对齐，优先有有效私网 IPv4 的 Wi-Fi 和以太网。排除回环、未指定、多播、链路本地、明显隧道。结合接口类型、物理属性、路由与用户选择处理虚拟交换机和 TUN，不能只靠网卡名字或默认路由。
- Clash 一类应用配置的 `127.0.0.1:7890` 属于本机代理监听地址，手机无法借此访问电脑的 LAN 服务。配对套接字直接绑定选择的接口，不读取 HTTP 代理来推断本机地址，不更改 Clash、系统代理、VPN 或防火墙。已知手机地址后，用 [GetBestRoute2](https://learn.microsoft.com/en-us/windows-hardware/drivers/network/getbestroute2) 检查回程接口与源地址。冲突时展示「当前回程走虚拟网卡」及切换选项，不静默尝试其他网络。
- 两块真实网卡并存时默认展示候选名称、局部地址和重新生成按钮。一次只为用户选择的网卡监听。仅在可限制通告范围时用 [DnsServiceRegister](https://learn.microsoft.com/en-us/windows/win32/api/windns/nf-windns-dnsserviceregister) 发布临时 `_naiwa-pair._tcp.local.`，TXT 只含版本与不敏感的会话提示。手机可用 [Android NSD](https://developer.android.com/reference/android/net/nsd/NsdManager) 辅助发现，限定本次会话和网络。mDNS 只找地址，绝不建立信任。无组播也能用码内直连地址。未来提高 target SDK 时按系统要求处理局域网运行时许可。
- 手机用本次连接的源地址与验证端口完成反向验证，禁止让配对消息指定任意外部回连目标。完成录屏授权后使用已核验身份验证手机新通告的业务端口。DHCP 变更只更新寻址缓存，切网终止旧会话。

| 失败演练 | 应显示与应做的事 |
| --- | --- |
| 相机拒绝、旧 APK、误扫系统无线调试码 | 解释扫码器与最低版本，回到手工证书或 USB。不要把两类码发给同一解析器。 |
| mDNS 关闭、双网卡或防火墙拒绝 | 先试码内直连，区分手机到电脑和电脑回连失败。展示所选接口、重新选网和取消，不自动申请管理员权限。 |
| 公共 Wi-Fi 隔离、TUN 回程、仅 IPv6 | 显示两端不可达或当前版本地址不支持。换可信可互通网络或 USB。手工证书不能修复网络隔离。 |
| 错证、他人先扫、过期、核对码不同 | 关闭候选连接，作废本次会话，不改变旧信任，明确要求重新生成。 |
| 一端提交时崩溃、别名被占、旧证过期 | 重启仅恢复配对事务，不恢复远控或重发输入。展示旧配对状态、重新核对或取消。 |

建议验收按单 Wi-Fi、有线与 Wi-Fi 并存、Clash 系统代理、TUN、虚拟 NIC、禁组播和访客隔离七类各重复 10 次。受支持网络以「仅扫一次、无文件传输、双方一致」计成功。不可达和身份错误须 100% 明确失败且旧配置不变。分开报扫码到可信、可信到首帧的 P50/P95，单列用户等待授权时间。

## 8　并行修复与重新放行

| 顺序 | Gemini 4 Neon | GPT-6.3 Astra | 共同验收 |
| --- | --- | --- | --- |
| 0.5 第一轮 | P0-02 隔离审批和手控，P0-05 统一断屏确认 | P0-01 接管序号与旧恢复失效，P0-04 定义设备端可证明的写入集合 | 先确定设备、显示、代次与回执契约。接管、拒绝、撤权、重连的排列测试都只产生预期动作。 |
| 0.5 第二轮 | 键入队列、跨窗、失败提示及取消流程联调 | P0-03 主人 Unicode 与焦点，P0-06 安装升级保护 | 测真实手机和隔离 Windows 升级。未做的项目单列未验，不允许以模拟测试代替。 |
| 0.6 第一轮 | P1-01、P1-04，接入配对与权限状态 | P1-02、P1-03、P1-08 | 首连、扫码、单次核对、真机中文和手势都能走通，错误状态可恢复。 |
| 0.6 第二轮 | 设备、MCP 和性能证据在界面上可区分 | P1-05、P1-06、P1-07 | 多 Agent、多机、慢网、权限回收和长测，以每步的实际回执验收。 |

**重新放行条件。** 六项 P0 分别提供回归记录，写清设备与 ROM、候选源码清单、包摘要、正常和失败分支，以及哪些结论来自模拟环境。由独立验收人对同一份候选包复测。当前报告没有修改任何实现，P0 均未关闭。

**本轮文件核对。** 开始时为 449 个已跟踪和未忽略的未跟踪文件建立只读 SHA-256 基线，同时记录 HEAD、索引及逐项状态。最终以相同口径比较，原有 449 个文件逐字节一致，HEAD 和索引摘要未变。结束时为 97 个已跟踪文件修改、14 个未跟踪文件，逐项差集仅 `?? docs/FULL_PRODUCT_AUDIT_V050.md`。因此无法如实确认整个仓库仅有这一项变更。本文所有文件行号均以此工作树逐项核验。
