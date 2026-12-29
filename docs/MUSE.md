# 从 Muse 和本机 Agent 控制 Android

日常使用选通道 A。让 Muse 云端直接连手机时，再按本次需要启用通道 B。两个入口共用同一组手机、控制权、支付保护、可选严格审批和审计。任一入口上的任务都要服从本人接管。NaiWa 只向 Agent 提供 Android 手机工具。

| 入口 | 客户端 | 连接方式 |
|---|---|---|
| A · 本机 | MuseLink 派发的 Codex、Claude Code、agy，以及 Cursor、Claude Desktop、Muse Code 等 | 每个客户端各启一个 `stdio` 子进程，或直连本机 `127.0.0.1` 上的 `/mcp` |
| B · 远程 | 支持 Streamable HTTP 和静态 Bearer 的 Muse Custom Connector | 专属 HTTPS 域名转发至单独的回环端口，默认关闭 |

## 通道 A

打开真机工作台的「MCP 配置」，在目标客户端旁点「接入」，核对默认文件位置和变更。确认后会先创建独立的 `.bak`，再合并并检查 stdio 握手与工具清单。重载客户端后，请它只调用 `phone_list_devices` 核实接入。需要撤销时，在同一工作台会话的 5 分钟内点对应客户端旁的「撤销」。文件或备份有变动时会停止恢复。

默认位置按 [客户端约定](../desktop/src/GuideRoutes.tsx) 只读检查。使用其他配置目录、项目配置，或有同名注册需要更新时，请手动选择文件。离线演示不会发现本机客户端。

也可先启动 `naiwa-phone serve`，在本机客户端用 `naiwa-phone stdio`。源码方式可从项目根目录运行以下命令查看配置片段。命令只打印结果，不发现也不写入客户端的真实配置。

```powershell
.\naiwa.ps1 config codex --source
.\naiwa.ps1 config claude-code --source
.\naiwa.ps1 config agy --source
.\naiwa.ps1 config cursor --source
.\naiwa.ps1 config claude-desktop --source
.\naiwa.ps1 config muse-code --source
.\naiwa.ps1 skill
```

已用 wheel 部署时，用 `naiwa-phone config <client>` 和 `naiwa-phone skill`。通用 [SKILL.md](../skills/naiwa-phone/SKILL.md) 随包提供，可由不同宿主读取。客户端使用的工具名可能带宿主前缀，按 `tools/list` 返回值选择。

- [MuseLink](https://github.com/Aenvo/MuseLink) 负责派单和回交。由领到任务的本机 Agent 调用自己已配置的 `naiwa_phone`。无需把 MuseLink 的任务入口暴露给手机，也无需开启任何 PC 操作能力。
- [Muse Code 的 MCP 设置](https://dev.meta.ai/docs/muse-code/extending) 使用 JSON 的 `mcp_servers`、`transport: stdio` 和 `mode: optional`。若输入副本使用 `mcpServers` 则沿用其拼写，两种表同时存在时拒绝合并。模板按平台显式传递运行目录变量，因为 [stdio 子进程仅继承部分环境](https://meta-models.github.io/muse-code-sdk/next/guides/extend/mcp-servers/)。模板中无密钥。
- `stdio` 握手后，首次列举工具或调用工具时通过本机 `agent.ipc` 发现守护进程。使用自定义 `--runtime-dir` 时，两端保持一致。离线试用可单独运行 `naiwa-phone stdio --demo`。
- 需要本机 HTTP 直连时，单独启动 `naiwa-phone serve --port 8786`，在启动进程环境中配置 `NAIWA_MCP_TOKEN`。本机客户端经安全凭据字段发送 `Authorization: Bearer <token>` 至 `http://127.0.0.1:8786/mcp`。不指定令牌时由本机生成，适用于自动发现的 stdio。**不要将这个端口接入隧道**，其中还提供由独立凭据保护的工作台接口。

## 通道 B

1. 在密码管理器生成独立随机密钥，建议至少 32 个随机字节再编码为不带填充的 Base64URL。服务检查 32–256 个 ASCII 字母、数字或 `_ . ~ -`。远程令牌不能和本机 Agent、工作台令牌相同。令牌仅供 `NAIWA_REMOTE_TOKEN` 进程变量和连接器的安全凭据字段使用，不放入聊天、URL、命令参数、源码或工具日志。
2. 选择一个当前未用的本机端口和专用域名。`--remote-port` 是本次启动的显式开关，范围 1024–65535，和本机主端口分离。`--remote-host` 填反向代理保留的确切 DNS 主机名，不带协议、路径或端口。省略它时只接受回环 Host。
3. 在专用 PowerShell 窗口启动。以下示例用于已有 Release 与已核验 scrcpy 服务文件的工作台，将域名换为实际使用值。也可在同一个临时环境中改用 `naiwa-phone serve --server <server-file> --remote-port 8787 --remote-host phone.example.org`，两者选一个。

```powershell
$server = Read-Host 'Path to scrcpy-server-v5.2'
$key = Read-Host 'Remote MCP bearer' -AsSecureString
try {
    $env:NAIWA_REMOTE_TOKEN = [System.Net.NetworkCredential]::new('', $key).Password
    .\desktop\launch.ps1 -Real -Release -NoBuild -Server $server -RemotePort 8787 -RemoteHost phone.example.org
} finally {
    Remove-Item -LiteralPath Env:\NAIWA_REMOTE_TOKEN -ErrorAction SilentlyContinue
    $key.Dispose()
}
```

启动时，服务先在 `127.0.0.1:8787` 绑定独立路由。未经鉴权的 `GET /status` 和 `POST /mcp` 必须均返回 `401` 以及 Bearer 质询。携带正确令牌的 `GET /status` 必须返回预期服务与传输标识。自检禁用系统代理、Cookie 和跳转，失败立即关闭监听，成功前不受理任何远程 MCP 调用。自检结果仅代表本机入口，不证明云端已连通。

### 选择一种隧道

在另一窗口操作。只转发独立源地址 `http://127.0.0.1:8787`。保持 `Authorization`、`Mcp-Session-Id`、`Mcp-Protocol-Version`、`Accept` 和请求方法完整，关闭响应缓存、正文日志及重定向。转发的 Host 必须为配置的域名、该域名加 `:443` 或源地址的回环 Host。拒绝浏览器 Origin 和 URL 查询参数。

| 方式 | 适用范围与操作 |
|---|---|
| [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve) | 连接器可加入同一 tailnet 并拥有访问权限时，在前台运行 `tailscale serve 8787`。域名采用该机器的 HTTPS 名称。 |
| [Tailscale Funnel](https://tailscale.com/docs/reference/tailscale-cli/funnel) | 云端只能访问公网且机主明确允许公开入口时，可在前台运行 `tailscale funnel 8787`。暴露面为公网，仍强制 Bearer。 |
| [Cloudflare Tunnel](https://developers.cloudflare.com/tunnel/concepts/routing/) | 对已授权隧道添加专用主机名，服务设为 `http://127.0.0.1:8787`。禁用该主机的缓存和请求正文采集。若上游额外启用访问控制，连接器也需能满足其认证要求。 |

从连接器可达的网络核对 `https://phone.example.org/status`。无凭据时应收到 `401`，遇到公开 `200`、跳转或未知页面先停用入口，排查域名与转发目标。然后在支持该模式的 Muse Custom Connector 中选择 [MCP Streamable HTTP](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)，URL 填 `https://phone.example.org/mcp`，通过安全凭据字段发送独立的 Bearer 令牌。先列工具，再调用 `phone_list_devices` 核对授权设备。若该账号的连接器只接受 OAuth，使用通道 A。当前实现不提供 OAuth 登录。

退出时先结束隧道或移除该域名路由，再关闭 NaiWa。下次启动不传 `--remote-port` 即关闭通道 B。轮换令牌时重新启动，并在连接器的安全凭据字段更新。NaiWa 不自动创建域名、发布隧道或保存远程令牌。

## 工具与控制权

- 按本轮使用范围关闭工具。例如 `naiwa-phone serve --disable-tool phone_text --disable-tool phone_launch`。禁用列表对所有入口生效，工具清单和 `phone_step` 中对应的快捷动作同步收窄。手工构造已禁调用也会被网关拒绝。工具级禁用控制对应的 API，并不限制其他工具能在手机界面完成的所有等价操作。
- 使用 `phone_step` 优先读取控件，按需调用 `phone_see`。两个通道的会话标识、令牌均彼此隔离，远程端仅有 `/mcp` 与最小化的 `/status`，无原始视频、桌面审批、文件传输及安装接口。代理转交图片时在本机额外复核原会话与租约，撤权便丢弃尚未提交的图。已交付的数据无法追回。
- 写入后观察 `ready`、`pageChanged` 和 `newTitle`，输入另读 `verified`。两次连续派发未确认后，先用 `phone_step` 的 `read`、`phone_elements` 或 `phone_see` 成功观察再继续。超时或断线后禁止盲目重发。密码、支付密码和 PIN 输入界面对 Agent 黑屏并禁止操作，其他受保护操作需要机主单次审批。机主接管后，须由机主恢复，Agent 重新读取才能继续。
- 关于 MCP 握手、取消和会话回收，见[协议说明](ARCHITECTURE.md)。
