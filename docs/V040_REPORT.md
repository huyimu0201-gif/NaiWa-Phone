# NaiWa Phone v0.4.0 变更与验收报告

Windows 本地候选包已生成，未对外发布。桌面端、Python 服务和 Windows 安装器同步至 0.4.0。手机端沿用 0.3.0，未修改 Android 源码或品牌原图。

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
| D | `naiwa/playbooks.py`、`naiwa/studio_playbooks.py`、`naiwa/gateway.py`、`desktop/src/Playbooks.tsx`、`desktop/src-tauri/src/files/books.rs`、`tests/test_playbooks.py` |
| A | `naiwa/studio_enroll.py`、`naiwa/companion/transport.py`、`desktop/src/CompanionWizard.tsx`、`desktop/src-tauri/src/files/enrollment.rs`、`tests/test_studio_enroll.py` |
| B | `desktop/src/McpConnect.tsx`、`desktop/src-tauri/src/files/mcp.rs`、`files/mcp/format.rs` 和 `daemon/stdio.rs`（后两项相对 Rust 源码目录） |
| 集成与版本 | `desktop/tests/`、`README.md`、`README_CN.md`、`pyproject.toml`、`desktop/package.json`、`desktop/src-tauri/`、`tools/windows_release.py`、`THIRD-PARTY-NOTICES.md` |

## 验收

| 实跑命令 | 最终结果 |
| --- | --- |
| `python -m pytest -q` | 1082 passed in 77.87s，0 跳过 |
| `npm.cmd --prefix desktop run typecheck` | 退出码 0 |
| `npm.cmd --prefix desktop test` | 68 通过，0 失败，0 跳过 |
| `npm.cmd --prefix desktop run build` | 退出码 0，生成应用脚本、样式和审计 Worker |
| `cargo test`（在 `desktop/src-tauri`） | 65 passed，0 failed，0 ignored |
| `python tools/audit_release.py` | 退出码 0，53 条桌面命令，0 协议冲突，517 个文件核验通过，安装器重建一致，2 个校验值匹配，未检出泄漏或许可冲突 |
| `python companion/build.py --check`（额外） | 退出码 0，原 APK 733231 字节，图标像素校验通过 |

首次全测遇到文档尚未写完、并行编译内存不足和本地旧版发布包混用。补齐文档、串行复测 Rust、分版保存产物后，上表门禁全部通过。npm 提示本机配置项 `store-dir` 未识别，未改全局配置。

**补充验证**　Chromium 配合真实离线服务和模拟桌面桥跑通三例共 17 步，验证 F8 后无自动派发。使用回环 TLS 1.3 验证双向认证。七份临时配置完成真实 stdio 验证和逐字节回滚，未修改用户实际客户端配置。

**尚未实测**　实体 Android 设备、厂商应用控件差异、系统原生文件选择器及第三方客户端实际加载。Windows 包未附签名 Companion APK。产物在 `dist/phase3c/release/`，含安装器、便携版与 `SHA256SUMS.txt`，原 0.3.0 产物保存在同级 `release-v0.3.0-backup/`。
