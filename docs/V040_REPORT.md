# NaiWa Phone v0.4.0 变更与验收报告

Windows 本地候选包已生成，未对外发布。桌面端、Python 服务、Windows 安装器和 Companion 均为 0.4.0。手机端版本号为 5，品牌原图未改动。

## 第一次使用与复用

1. **任务剧本**　启动 `naiwa-phone-desktop.exe --demo`，打开镜像，在「任务剧本」选择「查找阅读资料」「准备会议记录草稿」或「核算后记录一笔开销」。填写参数，核对设备、屏幕、应用、动作和成功条件，授权后逐步执行。真机需要绑定对应应用并按提示准备可核验的空输入框。示例止于回读，提交、保存或付款由机主决定。
2. **保存与迁移**　在「审计回放」选择本次服务内可复用的已完成任务，点「保存为剧本」。原输入改为必填参数，无法可靠定位的手势转为人工停靠。可导出和导入 [JSON v1](PLAYBOOKS.md)。导出包含默认值，请在分享前核对。演示库退出后清空。
3. **无线配对**　真机模式打开「无线配对 → Companion」。用中性别名和专用口令生成加密私钥，交换 `desktop.crt` 与 `phone.crt`，分别与手机逐位核对两条完整 SHA-256 指纹。填入私网 IPv4 和端口，保存经校验的 `config.json` 后连接加密主屏。录屏和无障碍仍由机主在 Android 上确认。详见 [Companion 指南](COMPANION.md)。
4. **MCP 接入**　真机模式打开「MCP 配置」，只读检查 Codex、Claude Code、Claude Desktop、Cursor、agy、Muse Code、DSH 的约定路径。选择单个客户端，核对插入位置和新增内容后确认。Studio 先建 `.bak` 再合并，以 stdio 握手并列举工具，不调用手机工具。写入后同一会话内 5 分钟可撤销，文件或备份变动时拒绝覆盖。

## 安全与恢复

剧本仅支持限定动作。导入不会授权、切屏或执行代码。每步复核已有镜像、租约、应用和成功证据，保留支付页黑屏和机主审批。派发前失败可从当前步继续，结果不明时只复查证据，不重放动作。运行进度仅在本次服务内有效。F8 立即冻结新派发并作废旧租约，已派发的动作无法撤回。

NaiWa 本机模式零云端上传，第三方 Agent 和模型的数据流向取决于所选客户端。仅控制 Android。配置探测不向界面传输原配置或无关密钥。电脑私钥加密保存，配对口令通过一次性公钥封装后跨进程传递。

## 关键文件

| 范围 | 实现与回归测试 |
| --- | --- |
| USB 视频 | `naiwa/video.py`、`naiwa/http.py`、`desktop/src/video.ts`、`tests/test_video.py`、`tests/test_mcp.py`、`desktop/tests/desktop.test.mjs` |
| 手动输入 | `naiwa/desktop.py`、`naiwa/safety/projection.py`、`naiwa/engine/provider.py`、`naiwa/access.py`、Android 临时助手和 Companion 键盘、`tests/test_owner_input.py` |
| 离线主题 | `desktop/src/studio.css`、`tools/probe_desktop.py` |
| D | `naiwa/playbooks.py`、`naiwa/studio_playbooks.py`、`naiwa/gateway.py`、`desktop/src/Playbooks.tsx`、`desktop/src-tauri/src/files/books.rs`、`tests/test_playbooks.py` |
| A | `naiwa/studio_enroll.py`、`naiwa/companion/transport.py`、`desktop/src/CompanionWizard.tsx`、`desktop/src-tauri/src/files/enrollment.rs`、`tests/test_studio_enroll.py` |
| B | `desktop/src/McpConnect.tsx`、`desktop/src-tauri/src/files/mcp.rs`、`files/mcp/format.rs` 和 `daemon/stdio.rs`（后两项相对 Rust 源码目录） |
| 集成与版本 | `desktop/tests/`、`README.md`、`README_CN.md`、`pyproject.toml`、`desktop/package.json`、`desktop/src-tauri/`、`tools/windows_release.py`、`THIRD-PARTY-NOTICES.md` |

## 验收

| 实跑命令 | 最终结果 |
| --- | --- |
| `python -m pytest -q` | 1109 通过，0 失败，0 跳过 |
| `npm.cmd --prefix desktop run typecheck` | 退出码 0 |
| `npm.cmd --prefix desktop test` | 69 通过，0 失败，0 跳过 |
| `npm.cmd --prefix desktop run build` | 退出码 0，生成应用脚本、样式和审计 Worker |
| `cargo test`（在 `desktop/src-tauri`） | 67 通过，0 失败，0 忽略 |
| `python tools/audit_release.py` | 退出码 0，53 条桌面命令，0 协议冲突，519 个文件核验通过，安装器重建一致，4 个校验值匹配，未检出泄漏或许可冲突 |
| `python companion/build.py --check` | 未签名 APK 736311 字节，逐字节重建、v3 签名和图标像素校验通过。临时助手也通过重建比对 |
| `python tools/smoke_windows.py` | 在独立临时目录解包，两个版本均通过冷启动与关闭测试 |

首次全测遇到文档尚未写完、并行编译内存不足和本地旧版发布包混用。补齐文档、串行复测 Rust、分版保存产物后，上表门禁全部通过。npm 提示本机配置项 `store-dir` 未识别，未改全局配置。

**前一轮补充验证**　Chromium 配合真实离线服务和模拟桌面桥跑通三例共 17 步，验证 F8 后无自动派发。使用回环 TLS 1.3 验证双向认证。七份临时配置完成真实 stdio 验证和逐字节回滚，未修改用户实际客户端配置。

**USB 视频**　华为 EMUI 14.2 真机在系统设置页交替滚动。独立 WebView2 159 窗口运行桌面解码模块，均衡档、目标 60 fps，每组预热后采样约 7 秒。H.264 优先硬件的实绘帧率从 58.93 变为 57.85 fps，解码 P95 从 1.4 降至 1.2 ms，最长绘制间隔从 58.1 降至 42.9 ms。自然滚动的可用组合均无传输丢帧和解码重同步。H.265 强制软件解码不可用，硬件偏好下的冷启动峰值高于 H.264。保留 H.264 优先硬件。单次短样本未证明持续满帧。另用 60 fps 本地回放，在预热后注入五次 64 ms WebView2 主线程抖动，新增传输丢帧由 10 降为 0，画布重置由 5 降为 0。真机受控测试同样注入五次 64 ms 停顿。新版首次预热未取得画布，重新连接后复测成功。传输丢帧由 54 降为 0，画布重置由 8 降为 0，最长绘制间隔从 283.2 降至 79.4 ms。另做 30 秒自然滚动，实绘 57.80 fps，无丢帧、重同步或画布重置，有两次间隔超过 50 ms，最长 114.2 ms。没有重现周期性长冻结，仍有偶发短顿。

**离线界面与 MCP**　Edge 159 离线演示中，MCP 配置页在切换前后对照实际像素，另覆盖剧本、指南、配对、审计与设置。保留省略默认服务名的六参数兼容逻辑，八参数仍须精确匹配名称。本机只读扫描仅 Cursor 显示 connected。Codex、Claude Code、Claude Desktop 和 Agy 的六参数命令均匹配，但新旧服务名并存，按原规则报告冲突。Dsh 无法无损解析，Muse Code 未检测到。未改写本机配置。

**设备输入**　小程序搜索页的焦点与完整快照均为完整、非敏感、零节点，无法签发标准编辑令牌。仅在 USB 主屏手动插入时检查当前可见的 Companion 键盘。Agent 与剧本继续走原有授权路径。未在真机打开支付页。密码、支付和结果不明等拒绝路径由自动化测试覆盖。EMUI 拒绝本地套接字连接，改用受权限保护的 Android Binder 服务并同签名原位升级。使用最新版本的桌面手动输入命令，实际看到小程序搜索框显示“测试abc”，随后清空，未提交搜索，已恢复原输入法。未测试 Windows 实体按键到前端组合输入事件的全过程。

产物在 `dist/phase3c/release/`，包含安装器、便携版、同签名 Companion、签名证书指纹和 `SHA256SUMS.txt`。原候选包保存在同级 `release-v0.4.0-before-rc/`。
