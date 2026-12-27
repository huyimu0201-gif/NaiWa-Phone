# Phase 2.5 离线验收证据

2026-12-26 · Windows x64。返回[验收摘要](VERIFICATION.md)或打开[高清图册](PHASE25_GALLERY.html)。代码块摘录实际标准输出，移除本机路径、重复编译信息与无关日志。表格仅汇总完整采样段。以下所有示例设备均为本地合成设备。

## 构建和回归

Python 严格警告、Ruff、TypeScript、Node 和 Rust 在同一工作区复验。类型检查和 Rust 格式检查成功时无额外诊断。`--offline` 解析当前 Cargo 锁。Rust 的测试行与下方原生集成测试分开统计。

```text
All checks passed!
95 files already formatted
934 passed in 73.11s (0:01:13)
ℹ tests 41
ℹ suites 0
ℹ pass 41
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 943.9411
  dist\app.js           374.0kb
  dist\app.css           37.0kb
  dist\audit-worker.js   12.4kb

Done in 272ms
    Finished `dev` profile [unoptimized] target(s) in 13.87s
    Finished `dev` profile [unoptimized] target(s) in 23.46s
test files::staging::tests::folder_drag_shell_recipient_can_copy_two_unicode_files_without_replacing_a_third ... ok
test platform::win::native_shell_object_exposes_a_file_drop_without_dragging_or_using_the_clipboard ... ok
test result: ok. 51 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.78s
    Finished `release` profile [optimized] target(s) in 3m 00s
Owner logos: PC 1504x1504, Android 1492x1492. ICO 32-bit RGBA layers: 16 20 24 32 40 48 64 96 128 256
Source comparison: 10/10 PNG layers byte-identical to the scaled PC logo.
EXE: one RT_GROUP_ICON, 10/10 RT_ICON resources byte-identical.
Exe size 7556608, SHA256 F7DEA798940376DA3E040B2960178E4C487A843DBE4DCDF822DB2A24CB0EF954
```

npm 报告宿主现有 `store-dir` 选项未识别。GNU 工具链执行 check 与 Clippy 时构建脚本仍给出 `corrupt .drectve at end of def file` 链接器提示。它属于编译器的 `linker_messages`，不受 `-D warnings` 升级。命令退出 0。没有修改用户工具链或全局配置。wheel 校验使用 `-B`，因此构建器跳过字节码。

拖出测试使用 Windows Shell 生成的文件对象。隔离接收方在 [GetData](https://learn.microsoft.com/en-us/windows/win32/api/objidl/nf-objidl-idataobject-getdata) 后用 [DragQueryFileW](https://learn.microsoft.com/en-us/windows/win32/api/shellapi/nf-shellapi-dragqueryfilew) 取回一条真实的临时文件路径，等拖出调用返回再打开、复制并比较字节。两份同名中文源文件取得不同名称，接收目录已有文件完整保留。测试没有调用剪贴板、移动鼠标或向资源管理器投递。实际拖放仍须在授权环境验收。

### 依赖、打包与临时身份签名

新增依赖均从官方 npm 分发核对完整性。签名测试在仓外临时目录生成一次性签名身份，签名后检查签署者和同身份更新。不发布签名密钥或已签名测试包。

```text
motion-utils 15.0.0 MIT official SHA-512 and lock match
gifenc 1.0.3 MIT official SHA-512 and lock match
motion 15.0.3 MIT official SHA-512 and lock match
motion-dom 15.0.3 MIT official SHA-512 and lock match
framer-motion 15.0.3 MIT official SHA-512 and lock match
Wheel: 76 byte-exact source / license entries, 5 metadata files.
Extracted wheel: 3 entry points, MCP handshake, 15 tools, both demo codecs, JPEG, close OK.
Repeat build: byte-for-byte identical.
naiwa_phone-0.2.0-py3-none-any.whl (9561521 bytes)
SHA-256 95ddf81e58dbb2947f3e1d6290c17a76dd1e7c7e3c1d2016a50640947b0047ea
naiwa-access.jar ca89bac4ae3f11c387007f2d8c61f1caa9508a7be0120de95cf24ac252583947
APK signature and matching signer verified (v3)
AAPT2: icon + roundIcon -> mipmap/ic_launcher, adaptive layers verified
Rebuilt Companion matches bundled APK byte for byte
Verified NaiWa-Companion-unsigned.apk (365405 bytes)
SHA-256 08a014619e77d37cf40061373df24fbf791adecdc13d5d8961b43f6686500667
Phone logo: 5 density variants + 5 adaptive foregrounds, all pixels verified
APK signature and matching signer verified (v3)
APK signature and matching signer verified (v3)
Self-test passed: encrypted identity, signed APK, upgrade signer, wrong-passphrase denial
```

### 视频样本与四宠纹理

媒体检查另用本地 Python 3.10 的 PyAV 和 NumPy。共 20 份视频源，覆盖 5 种画面、2 档分辨率和 2 种编码。各 180 帧，无 B 帧、无解码积压。列出首尾样本、独立编解码探针和运行时角色纹理。

```text
studio-0.h264 254862 452588f25ce2cc18d7bca38f42b58b28abce06fcb32182b9e26f54274bb13d93 360x640, 180 frames, 0 B frames, 0 decoder backlog
detail-4.h265 38892 8cacb9b93a94b0cccd36e3b308544de3d3e7997c23af47d597f8237961675258 1080x1920, 180 frames, 0 B frames, 0 decoder backlog
Chromium engine 159.0.8154.113
h264 avc1.42C01F: 360x640 pixel change, PTS, ACK, resync, geometry OK
h264 / 60 fps synthetic loopback: 121 AUs, 121 decoded, 121 painted, 0 transport drops, 2.000s paced input, final PTS reached
h264 / 120 fps synthetic loopback: 121 AUs, 121 decoded, 62 painted, 0 transport drops, 1.000s paced input, final PTS reached
h265 hev1.1.6.L90.90: 360x640 pixel change, PTS, ACK, resync, geometry OK
h265 / 60 fps synthetic loopback: 121 AUs, 121 decoded, 121 painted, 0 transport drops, 2.001s paced input, final PTS reached
h265 / 120 fps synthetic loopback: 121 AUs, 121 decoded, 62 painted, 0 transport drops, 1.001s paced input, final PTS reached
Audit: 10 rows, 1 denied, no scripts or overflow on 1280px / 390px page
dragon 256x256 RGBA 122354 bytes
clawd 256x256 RGBA 123990 bytes
whale 256x256 RGBA 113214 bytes
cat 256x256 RGBA 130642 bytes
```

## Playwright 全流程

使用 Chrome 临时上下文、生产前端和本轮服务端。图册保留本次全流程的原始网页截图、GIF 和原生窗口截图。输入延迟一组 16 次的数值来自本次功能回归。独立对照的多轮数值另列。服务端故意收到一次与演示 USB 路由不匹配的停止请求，拒绝是该用例的预期结果。配置、文件与下载的测试宿主均绑定临时目录。导航、审核或资源失配均不能发起真实手机操作。

```text
serve --demo --demo-motion --demo-count 4 / local IPC ready
Chromium 159.0.8154.113
Codex SVG coverage at 1254px {'coverage': 96270, 'spill': 0}
idle source and backing dimensions [1080, 1920, 720, 1280]
idle: canvas unobstructed, no active animations
full source points: tap (858, 780), wheel and drag at 1080x1920
idle click / Chinese keyboard / first wheel / first drag / home: sent once, no takeover
literal launcher punctuation, manual cache bypass once, next searches reused inventory
ordinary file click and held press: no download, early release: no late drag
four roots, subfolder, 2-file drop, staged outbound drag and save-as without overwrite
Notes to Reader decoded pixel mean delta 16.88
one canvas and subscription across modes; lanes use status only
1320x852: 8px safe / 240,704,360 / rail 56 / persisted drag 400 / keyboard 300..304 / double-click reset
active: takeover click swallowed, next click 1 tap and visible change, no replay or cross-device pause
3x dock screenshot pixels (1296, 336)
handoff strip moved up and down: no touch or takeover
four portraits, minus and Alt+M; screen unchanged, OS reduced motion = 0 animations
user reduced motion = 0 animations, 4 visible status badges
IME composition committed once; Space, Ctrl+A, arrow dispatched in order
loopback input HTTP ms {'n': 16, 'p50': 2.522, 'p95': 3.058}
tap medians {'lastDrawMs': 24.8, 'readbackMs': 1.4, 'reads': 1, 'draws': 2, 'lastDecodeMs': 0.8}
pointerup to changed demo pixel, ms {'n': 16, 'p50': 30.1, 'p95': 48.1, 'samples': [25.7, 27.2, 28.2, 29, 29, 29.3, 29.7, 30.1, 30.4, 30.4, 30.5, 30.5, 30.9, 31, 47.7, 48.1]}
worker GIF89a (720, 400) 16 unique frames 118520 bytes
sandbox report viewport [704, 484] matches embedded bounds
input focus unknown: one inline recheck, no text or key sent
pairing cycles: 10 generate, 10 cancel, each observed 5.1s, 0 new polls, QR or countdown
cancel during creation and immediately start a new request: old grant revoked
navigation and hide/restore: two additional pairing grants revoked
six client previews; temp-only copy, diff, cancel, confirm, .bak and rollback: BOM/CRLF byte-identical, Codex receipt isolated from Cursor preview
mismatched landscape CSS viewport: letterbox produced no input
310x506 compact: primary and wireless controls fully visible
daemon stop_wireless wireless_stop_unverified
wireless route mismatch: cancel=0 requests, confirm=1 denied, original mirror live
press-and-hold review: full picture, background inert, no input or decision
MCP HTTP: review blocked until denial, phone_handoff, local resume, old lease refused
H.264 / Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
minimized {'s': 3.009, 'rendererTaskMs': 5.62, 'daemonCpuMs': 0.0}
H.265 / Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
H.264 detail / Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
H.264 detail without dock / Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
H.264 detail restored / Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
H.265 detail / Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
minimize, IPC loss, reconnect and close: black canvas, outstanding frames 0, subscriptions 0; idle source stopped
renderer console errors: 0 / page errors: 0 (including context teardown)
daemon exit 0
```

### 原生 WebView2

测试宿主使用真实 Tauri IPC、托盘、独立用户数据目录和窗口。两扇窗口的图片在关闭副窗之前分别取得。`painted` 为提交至 canvas 的次数。`maxLagMs`、`maxDecodeMs` 是会话累计最大值，包含冷启动和切页。两段稳态速度按段首与段尾计数差计算。展开覆盖取开始扩宽后的 12 个动画回调，逐个要求文档或 Studio 底色不透明，末尾画布身份保持不变。

```text
test smoke::native_demo ... WebView2 icons=24+48px tray=24px registered=true shell-rect=true
WebView2 dpr=1.5 stream-width=1080 idle-pets=0 idle-animations=0
WebView2 source-width=1080 backing=[540,960] physical=[540,960]
WebView2 idle work-area clearance: drawer=1.00px dock=136.38px
WebView2 warmup={"acknowledged":128,"clock":3208.4000000059605,"decodeMs":0.5,"decoded":128,"hardware":"prefer-hardware","lagMs":0.078,"maxDecodeMs":56.599999994039536,"maxLagMs":374.927,"maxQueue":1,"outstanding":0,"painted":128,"queued":0,"received":129,"released":128,"replaced":0,"resyncs":0,"sourceHeight":1920,"sourceWidth":1080,"statsReplies":2,"transportDropped":0}
WebView2 compact=[432,722] decoded=60.00fps painted=60.00fps sample=30.002s {"acknowledged":1928,"clock":33210.09999999404,"decodeMs":0.5,"decoded":1928,"hardware":"prefer-hardware","lagMs":0.253,"maxDecodeMs":56.599999994039536,"maxLagMs":374.927,"maxQueue":1,"outstanding":0,"painted":1928,"queued":0,"received":1928,"released":1928,"replaced":0,"resyncs":0,"sourceHeight":1920,"sourceWidth":1080,"statsReplies":32,"transportDropped":0}
PrintWindow: 648x1083, 144 DPI, demo=4, 31-native-main.png
PrintWindow: 648x1083, 144 DPI, demo=4, 32-native-calculator.png
WebView2 HWNDs=2 main=Notes stable-stream=true calculator=7 child-minimize/restore/close=true remaining-panes=1
WebView2 studio=[1320,852] devices=4 checks=6 resize={"covered":12,"ready":true,"samples":12}
WebView2 steady state history [[42391,"start",false,"studio","overview","true","true",4,2434]]
WebView2 active-pets="dragon,clawd,whale,cat" animations=15 sample=30.002s painted=60.00fps {"acknowledged":4234,"clock":72393,"decodeMs":0.5999999940395355,"decoded":4234,"hardware":"prefer-hardware","lagMs":0.261,"maxDecodeMs":182.19999998807907,"maxLagMs":374.927,"maxQueue":1,"outstanding":0,"painted":4234,"queued":0,"received":4234,"released":4234,"replaced":0,"resyncs":0,"sourceHeight":1920,"sourceWidth":1080,"statsReplies":71,"transportDropped":0}
PrintWindow: 1980x1278, 144 DPI, demo=4, 33-native-studio.png
WebView2 audit-worker to native GIF89a bytes=28736
WebView2 agent-lanes=4 audit-frame-loaded=true sandbox-permissions=0
WebView2 returned from tools {"dock":"pet-dock","pets":["pet working role-codex","pet working role-claude","pet working role-dsh","pet working role-agy"],"shell":"compact"}
WebView2 four-pets work-area clearance: drawer=1.00px dock=50.48px
WebView2 minimized=true memory-target=1 suspended=true visible=false
WebView2 minimized=false memory-target=0 suspended=false visible=true
WebView2 tray-minimize=true tray-restore=true
WebView2 minimized=true memory-target=1 suspended=true visible=false
WebView2 minimized=false memory-target=0 suspended=false visible=true
WebView2 child approval: main allow blocked, Reader restored, child IPC accepted, Notes unchanged
WebView2 config=preview compact-restored=true minimized-outstanding=0 resumed=true faults={"console":0,"csp":0,"error":0,"promise":0}
WebView2 exit=0 demo-runtime-removed=true profile-removed=true
WebView2 WM_CLOSE close-outstanding=0 canvas-cleared=true
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 51 filtered out; finished in 86.37s
```

早期调试曾有两段无效采样，一段未能保持四条工作中泳道，另一段视频计数器在窗口切换期间重新开始。探针现记录界面状态变化，显式检查计数器是否连续。两段均排除，未对触发原因作归因。最终一次运行的两段速率、四路状态、故障计数和退出清理如上。

## Release 的 GPU 计数

分别从同一台电脑的 Windows GPU Engine 计数器读取本次隔离 WebView2 的 GPU 子进程，每种状态 6 个 1 秒读数。GPU 百分比为对应引擎均值，CPU 数值是整个测试进程组相对单个逻辑处理器的占比，包含计数器采集程序启动所需的间隔。内存段的整机 CPU 另按 28 个逻辑处理器平均。

**改动前**

```text
PrintWindow: 648x1083, 144 DPI, demo=4, 27-native-compact.png
Extra warm-up per state: 0s
shown: 11.616s, 9 processes, CPU 5578.12ms (48.021% of one logical processor), daemon 921.88ms, host 46.88ms
WebView2 GPU 3d: mean 2.371%, max 2.436%, n=6
WebView2 GPU copy: mean 0.006%, max 0.006%, n=6
WebView2 GPU videodecode: mean 7.031%, max 7.188%, n=6
shown: demo playback verified on 3109 changed pixels
minimized: 9.250s, 9 processes, CPU 343.75ms (3.716% of one logical processor), daemon 31.25ms, host 0.00ms
WebView2 GPU 3d: mean 0.000%, max 0.000%, n=6
WebView2 GPU copy: mean 0.000%, max 0.000%, n=6
WebView2 GPU videodecode: mean 0.000%, max 0.000%, n=6
restored: 9.450s, 9 processes, CPU 3921.88ms (41.502% of one logical processor), daemon 546.88ms, host 31.25ms
WebView2 GPU 3d: mean 2.878%, max 4.166%, n=6
WebView2 GPU copy: mean 0.006%, max 0.006%, n=6
WebView2 GPU videodecode: mean 7.252%, max 7.555%, n=6
restored: demo playback verified on 3304 changed pixels
WM_CLOSE: launcher exit 0, desktop exited, daemon exited, temporary runtime removed
```

**改动后**

```text
PrintWindow: 648x1083, 144 DPI, demo=4, 27-native-compact.png
Extra warm-up per state: 0s
shown: 9.782s, 9 processes, CPU 3593.75ms (36.738% of one logical processor), daemon 562.50ms, host 15.62ms
WebView2 GPU 3d: mean 2.213%, max 2.288%, n=6
WebView2 GPU copy: mean 0.006%, max 0.006%, n=6
WebView2 GPU videodecode: mean 7.546%, max 7.704%, n=6
shown: demo playback verified on 3558 changed pixels
minimized: 8.975s, 9 processes, CPU 109.38ms (1.219% of one logical processor), daemon 15.62ms, host 0.00ms
WebView2 GPU 3d: mean 0.000%, max 0.000%, n=6
WebView2 GPU copy: mean 0.000%, max 0.000%, n=6
WebView2 GPU videodecode: mean 0.000%, max 0.000%, n=6
restored: 9.194s, 9 processes, CPU 3046.88ms (33.139% of one logical processor), daemon 453.12ms, host 31.25ms
WebView2 GPU 3d: mean 1.782%, max 2.166%, n=6
WebView2 GPU copy: mean 0.005%, max 0.006%, n=6
WebView2 GPU videodecode: mean 7.187%, max 7.490%, n=6
restored: demo playback verified on 3201 changed pixels
WM_CLOSE: launcher exit 0, desktop exited, daemon exited, temporary runtime removed
```

## 独立 USB 服务文件

在测试机上仅检查程序文件和服务端摘要。默认解析到的文件不是已核准版本。已单独暂存与[上游 SHA-256](https://github.com/Genymobile/scrcpy/blob/v5.2/install_release.sh)一致的 5.2 文件，下一轮必须明确传入。未执行 ADB、上传或安装文件。参见[预检步骤](DEVICE_AB.md#无设备预检)。

```text
scrcpy 5.2: 432 configurations, 26 options, 0 unknown.
Server digest, 12-byte headers, packet flags and 7 control IDs agree.
Verified standalone prebuilt scrcpy-server-v5.2 734678 bytes SHA-256 24c077cb675b72adfa759e9d46a561585201a999fba172e196de85c71aae7e56
ADB file resolved. No execution, discovery or device operation.
Default server: digest mismatch, expected rejection.
Explicit server: accepted. Static file checks only.
Runtime: Python 3.13.9, desktop imports OK.
USB: ADB file present (origin not verified), scrcpy 5.2 and access JAR SHA-256 OK.
Companion: unsigned APK SHA-256 OK, cryptography 50.0.2, TLS 1.3 available.
Offline checks only. No adb execution, device access, signing, pairing or configuration.
```

## 连续切换与样式

计时前单独检查生产 CSS。对比度取 4 个文字色和 4 个实底色的全部组合，玻璃、图片和禁用态不在其中。展开后检查首 12 个动画回调的底色和画布本身的动效数量，再收回 Compact。每轮检查画布身份、订阅者、票据和空闲动画。仅在第 2、12、22 轮后的测试检查点主动 GC，记录剩余文档、DOM 节点、监听器与 JS 堆。此操作未用于 Release 取样。三个检查点不能证明长期没有泄漏。

每档独立启动浏览器，按进程实际像素比测量。只改 CDP 页面缩放时，观察到页面报告 125% 但画布仍使用 200% 的设备栅格，故不将那次结果用作多 DPI 证据。四档均以 1080×1920 解码，测试整像素、非等比和大于源画面的窗口，核对同一源像素的真实请求。按住并改变窗口尺寸后，要求没有补发点击或滑动。在修改前，该用例实际收到了一次额外 swipe。

在同一个合成 H.264 关键帧上额外比较等比例纹理与原尺寸纹理的显示效果。浏览器截图的整体亮度 SSIM 在 360 CSS px 宽、125% / 150% / 175% / 200% 下分别为 0.99999 / 1.00000 / 1.00000 / 1.00000。将 333 CSS px 宽的分数边界强制进位为等比纹理，125% / 150% / 175% 下只有 0.95329 / 0.96092 / 0.96962。这组试验只解释为什么保留非整像素回退，不能证明所有画面无损。

```text
serve --demo --demo-motion --demo-count 4 / local IPC ready
Chromium 159.0.8154.113
grid 1.25 (450, 800) full on fractions / zoom, source point (858, 780, 1080, 1920)
layout changed during press: no tap or false swipe
Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
renderer console errors: 0 / page errors: 0 (including context teardown)
daemon exit 0
serve --demo --demo-motion --demo-count 4 / local IPC ready
Chromium 159.0.8154.113
grid 1.5 (540, 960) full on fractions / zoom, source point (858, 780, 1080, 1920)
layout changed during press: no tap or false swipe
Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
renderer console errors: 0 / page errors: 0 (including context teardown)
daemon exit 0
serve --demo --demo-motion --demo-count 4 / local IPC ready
Chromium 159.0.8154.113
grid 1.75 (630, 1120) full on fractions / zoom, source point (858, 780, 1080, 1920)
layout changed during press: no tap or false swipe
Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
renderer console errors: 0 / page errors: 0 (including context teardown)
daemon exit 0
serve --demo --demo-motion --demo-count 4 / local IPC ready
Chromium 159.0.8154.113
Codex SVG coverage at 1254px {'coverage': 96270, 'spill': 0}
production CSS {'spacing': 564, 'keyframes': 21, 'transitions': 9, 'blur': 1, 'numeric': 'tabular-nums', 'minContrast': 4.941, 'violations': []}
resize idle after 2 {'documents': 1, 'nodes': 101, 'jsEventListeners': 192, 'usedKiB': 4482}
resize idle after 12 {'documents': 1, 'nodes': 101, 'jsEventListeners': 192, 'usedKiB': 4763}
resize idle after 22 {'documents': 1, 'nodes': 101, 'jsEventListeners': 192, 'usedKiB': 4854}
22 round trips: 264/264 covered, same canvas, 1 ticket, 1 subscriber, idle animations=0
grid 2 (720, 1280) full on fractions / zoom, source point (858, 780, 1080, 1920)
layout changed during press: no tap or false swipe
held press: blur/app switch cancelled, same frame + new Agent intercepted once, 0 replay, next tap observed
Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
renderer console errors: 0 / page errors: 0 (including context teardown)
daemon exit 0
```

共 32 张 PNG 与 1 份 GIF，文件散列与图册清单一致。

## Release 驻留测量

在[资源与响应对照](PHASE25_PERFORMANCE.html)中可以切换指标，查看各轮点位。测试使用 Windows 电脑，28 个逻辑处理器，144 DPI，原生窗口 648×1083。隔离演示中同时登记 4 台合成设备，只播放当前 Compact 主屏。进程组包含桌面、守护进程和 WebView2 子进程，不包含探针或启动脚本。

对照采用本次改动前的 NaiWa 快照。早期预跑设置了临时目录环境变量，首轮只找到 3 个归属进程，无法确认 WebView2 隔离。正式对照在改动前的测试宿主上仅增加 3 行，为每次运行指定独立临时数据目录。两份改前前端的 JS 字节相同。本轮 Release 使用 `-IsolatedDemo` 启动。双方的资源采样程序仅相差这个启动开关。

| 对照文件 | SHA-256 |
|---|---|
| 原始 Release，早期预跑 | `687d41b8066328b2321043e60ef88506e6505499446128b76faef585f46dc24e` |
| 临时目录对照 Release | `6ab22c9b537fe60a2a927c998911457d17d40f48cd4fcfa0518ee1957de74569` |
| 两份改前 JS | `cd4f1ded8f6a1df522cb1dd9361c689e716e37a90ca57641bb24da33eb1c84ff` |

先测前台，再最小化，然后恢复。每个状态额外预热 30 秒，每秒采样一次，包含起止两点。计时期间不截图，不强制回收工作集。每段 31 点，双方共 1116 点。每轮的内存值取段均值，跨轮取 6 个区间均值的中位数。整机 CPU 按进程组 CPU 时间差除以实测时长和 28。奇数轮先测改前版本，偶数轮先测本轮版本。每次只运行一方。

未核对画面运动的首批 5 组中，第四组改前的窗口仍然可见，前台和恢复 CPU 仅 0.0613% 和 0.0334%。该次无法确认视频是否还在播放。下表保留整批的中位数，避免单独挑选一个异常值删去。其余分析使用随后另行完整测量的两版数据。

| 窗口 | 私有工作集 MiB | 工作集之和 MiB | 私有提交 MiB | 整机 CPU % |
| --- | --- | --- | --- | --- |
| 前台 | 146.17 → 129.47 | 528.32 → 461.81 | 495.98 → 472.86 | 1.4129 → 1.3703 |
| 最小化 | 80.39 → 18.19 | 419.98 → 80.43 | 523.05 → 481.28 | 0.0371 → 0.0056 |
| 恢复 | 90.29 → 85.28 | 406.28 → 268.46 | 478.39 → 459.30 | 1.3777 → 1.3867 |

### 调整纹理分配前的中间测量

中间 Release 的 SHA-256 为 `7f257198c7907d9fa0f046993593d0292093edadb0622f2105d5e5f8711ea8e9`。第一次增加画面变化检查后，五对完整样本的前台私有驻留中位数高于改前。如改成同轮配对，前台差中位数为 +4.66 MiB，五轮中四轮增加。五轮均值差 +28.40 MiB，第一个样本已差 +28.21 MiB。守护进程的私有提交量稳定，但驻留波动明显。本轮因此继续检查工作集、提交量、测量顺序与纹理大小。此批成功轮内重测 14 段，另有两次启动未完成。

| 窗口 | 私有工作集 MiB | 工作集之和 MiB | 私有提交 MiB | 整机 CPU % |
| --- | --- | --- | --- | --- |
| 前台 | 99.75 → 133.36 | 332.92 → 458.29 | 461.41 → 446.93 | 1.2678 → 1.3540 |
| 最小化 | 93.39 → 24.28 | 388.54 → 105.47 | 498.11 → 482.20 | 0.0297 → 0.0130 |
| 恢复 | 84.32 → 92.38 | 362.68 → 295.27 | 458.93 → 453.77 | 1.3646 → 1.3076 |

这一阶段每版另测 21 段合成视频，分段绘制的中位数分别为 59.997 和 59.996 fps。中间版第二轮 1080p HEVC 为 59.078 fps，含预热的最长解码等待为 477.5 ms。下表是当时 144 次点击的分组中位数，单位 ms。

| 固定位置点击 | 回环 P50 | 回环 P95 | 画面 P50 | 画面 P95 |
| --- | --- | --- | --- | --- |
| 首次 1080×1920 | 2.07 → 4.36 | 9.94 → 4.92 | 46.4 → 30.4 | 48.3 → 31.6 |
| 切至 360×640 | 2.15 → 2.64 | 3.00 → 3.44 | 30.4 → 30.7 | 32.3 → 31.6 |
| 切回 1080×1920 | 1.88 → 4.39 | 2.34 → 5.09 | 46.8 → 30.2 | 48.5 → 46.9 |

后续调整将 HTTP 回执的让行点移到取视频关键帧之前，在源尺寸未变时仅按严格等比的整数物理栅格分配显示纹理。这些改动同时进入下一批，差异不能解释为某一处代码的独立效果。

### 有画面变化证据的正式结果

仅在可见区间测完后，使用 `PrintWindow` 在本次进程自己的窗口内检查演示视频的湖面区域。比较 RGB 变化超过 8 的像素数，排除边框、鼠标和计数器。第一次比较相隔 380 ms，少于 12 个像素变化则再等 460 ms 复查。24 次通过，观察到 2135–3419 个变化像素。这是段末活动性检查，帧率另测。每段全程检查进程集合、窗口归属、可见状态与尺寸。成功轮内进程集合变更 14 次，丢弃整个受影响区间并重新计时。另有 7 次启动未完成全流程，整次不计入。其中第 7 组按要求中止，其余 6 次因进程变化未取得完整区间。此后未再采样。取样时系统可用内存为 23–2445 MiB。

| 窗口 | 测序 | 版本 | 进程 | 秒 | 私有驻留 MiB | 总工作集 MiB | 提交 MiB | CPU % | 系统可用 MiB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 前台 | 1 | 改前 | 9 | 30.07 | 84.13 | 312.21 | 479.57 | 1.3697 | 1484–2208 |
| 前台 | 2 | 本轮 | 9 | 30.09 | 185.12 | 580.05 | 420.16 | 0.9570 | 1856–2122 |
| 前台 | 3 | 本轮 | 9 | 30.06 | 207.12 | 605.16 | 481.38 | 0.9525 | 1871–2058 |
| 前台 | 4 | 改前 | 9 | 30.06 | 83.57 | 320.78 | 499.05 | 1.7169 | 219–1971 |
| 前台 | 5 | 改前 | 9 | 30.08 | 73.30 | 339.58 | 460.36 | 1.6380 | 723–1189 |
| 前台 | 6 | 本轮 | 9 | 30.08 | 92.52 | 485.13 | 469.48 | 1.4227 | 610–1529 |
| 前台 | 7 | 本轮 | 9 | 30.07 | 180.92 | 587.12 | 408.54 | 1.3138 | 1000–1578 |
| 前台 | 8 | 改前 | 9 | 30.06 | 101.06 | 453.05 | 453.63 | 1.7172 | 724–1642 |
| 前台 | 9 | 改前 | 9 | 30.12 | 205.83 | 614.32 | 476.99 | 1.1246 | 1121–1598 |
| 前台 | 10 | 本轮 | 9 | 30.09 | 88.71 | 424.29 | 411.84 | 1.5432 | 256–1306 |
| 前台 | 11 | 本轮 | 9 | 30.09 | 80.29 | 279.82 | 467.16 | 1.4723 | 793–1233 |
| 前台 | 12 | 改前 | 9 | 30.07 | 104.92 | 345.47 | 454.88 | 1.6705 | 468–1572 |
| 最小化 | 1 | 改前 | 9 | 30.05 | 84.21 | 340.03 | 507.53 | 0.0241 | 1280–2053 |
| 最小化 | 2 | 本轮 | 9 | 30.04 | 43.59 | 127.33 | 409.03 | 0.0111 | 2260–2445 |
| 最小化 | 3 | 本轮 | 9 | 30.04 | 43.84 | 129.02 | 508.91 | 0.0056 | 2057–2289 |
| 最小化 | 4 | 改前 | 9 | 30.06 | 81.31 | 344.85 | 526.87 | 0.0241 | 856–1307 |
| 最小化 | 5 | 改前 | 9 | 30.05 | 51.39 | 320.78 | 490.55 | 0.0260 | 810–1623 |
| 最小化 | 6 | 本轮 | 9 | 30.06 | 14.39 | 95.17 | 503.27 | 0.0223 | 931–1544 |
| 最小化 | 7 | 本轮 | 9 | 30.05 | 37.41 | 119.47 | 445.49 | 0.0149 | 1216–1893 |
| 最小化 | 8 | 改前 | 9 | 30.10 | 31.52 | 259.44 | 481.36 | 0.0463 | 23–1937 |
| 最小化 | 9 | 改前 | 9 | 30.05 | 62.83 | 309.80 | 509.63 | 0.0371 | 1031–1266 |
| 最小化 | 10 | 本轮 | 9 | 30.05 | 8.14 | 59.28 | 442.44 | 0.0130 | 611–2091 |
| 最小化 | 11 | 本轮 | 9 | 30.06 | 12.23 | 78.16 | 502.91 | 0.0130 | 726–1406 |
| 最小化 | 12 | 改前 | 9 | 30.07 | 65.69 | 295.28 | 482.66 | 0.0390 | 693–2333 |
| 恢复 | 1 | 改前 | 9 | 30.15 | 90.39 | 356.68 | 467.70 | 1.3326 | 1528–2000 |
| 恢复 | 2 | 本轮 | 9 | 30.07 | 98.72 | 296.56 | 428.37 | 1.2043 | 1991–2179 |
| 恢复 | 3 | 本轮 | 9 | 30.04 | 72.74 | 219.78 | 462.72 | 1.3374 | 1141–2370 |
| 恢复 | 4 | 改前 | 9 | 30.05 | 58.63 | 250.71 | 484.84 | 1.7640 | 415–1689 |
| 恢复 | 5 | 改前 | 9 | 30.07 | 85.36 | 324.74 | 456.08 | 1.3549 | 1369–1786 |
| 恢复 | 6 | 本轮 | 9 | 30.06 | 92.73 | 308.77 | 461.02 | 1.4071 | 1026–1606 |
| 恢复 | 7 | 本轮 | 9 | 30.05 | 111.80 | 323.57 | 420.23 | 1.2923 | 1100–1663 |
| 恢复 | 8 | 改前 | 9 | 30.04 | 71.28 | 219.76 | 445.74 | 1.4544 | 1606–2301 |
| 恢复 | 9 | 改前 | 9 | 30.07 | 68.08 | 281.67 | 513.04 | 2.2440 | 568–1419 |
| 恢复 | 10 | 本轮 | 9 | 30.07 | 60.97 | 220.10 | 426.87 | 1.5679 | 712–1413 |
| 恢复 | 11 | 本轮 | 9 | 30.08 | 66.79 | 273.09 | 467.02 | 1.3914 | 658–1639 |
| 恢复 | 12 | 改前 | 9 | 30.05 | 68.79 | 246.59 | 460.09 | 1.3017 | 953–1353 |

逐对差为每轮的本轮读数减改前读数，最后取中位数，负值表示降低。两列测序分别取先开改前版和先开本轮版的组内差值中位数。内存单位 MiB，CPU 差值单位为整机百分点。“首样本”指每个状态单独预热后开始计时的第一个点，其他内存指标取 31 点均值。

| 窗口 | 指标 | 逐对差中位数 | 下降轮数 | 改前先测 | 本轮先测 | 差值范围 |
| --- | --- | --- | --- | --- | --- | --- |
| 前台 | 首样本 USS | +46.67 | 2/6 | +11.21 | +82.12 | -118.39–121.74 |
| 前台 | 私有工作集 | +49.54 | 2/6 | +19.22 | +79.86 | -117.12–123.55 |
| 前台 | 工作集之和 | +139.81 | 2/6 | +145.55 | +134.07 | -190.03–284.38 |
| 前台 | 私有提交量 | -31.38 | 4/6 | -59.41 | -17.67 | -65.15–12.28 |
| 前台 | 整机 CPU | -0.3093 | 5/6 | -0.2153 | -0.4034 | -0.7644–0.4186 |
| 最小化 | 首样本 USS | -43.16 | 5/6 | -43.29 | -38.33 | -66.22–13.49 |
| 最小化 | 私有工作集 | -39.04 | 5/6 | -40.62 | -37.47 | -54.69–5.89 |
| 最小化 | 工作集之和 | -216.47 | 6/6 | -225.61 | -215.83 | -250.52–-139.97 |
| 最小化 | 私有提交量 | -26.91 | 4/6 | -67.19 | -17.96 | -98.50–20.25 |
| 最小化 | 整机 CPU | -0.0213 | 6/6 | -0.0130 | -0.0260 | -0.0314–-0.0037 |
| 恢复 | 首样本 USS | +7.48 | 1/6 | +6.86 | +11.02 | -1.24–37.67 |
| 恢复 | 私有工作集 | +7.85 | 2/6 | +7.37 | +14.11 | -7.11–40.52 |
| 恢复 | 工作集之和 | -23.45 | 4/6 | -60.12 | +26.50 | -61.57–103.81 |
| 恢复 | 私有提交量 | -23.81 | 4/6 | -39.33 | -22.12 | -86.17–6.93 |
| 恢复 | 整机 CPU | -0.1452 | 4/6 | -0.1283 | -0.1621 | -0.6761–0.0897 |

完整配对表之外，还有 7 次启动已取得 31 个前台读数并确认画面在动，但后续状态没有完成。把这些前台读数也纳入时，改前 13 次、本轮 6 次，私有驻留中位数为 97.39 → 136.72 MiB，提交量中位数为 479.57 → 443.66 MiB。这一统计不再成对，仅用于检查保留完整样本对结论的影响。

按进程角色拆分，每列为单独计算的跨轮中位数，单位 MiB。各列相加可与总数的中位数不同。

| 窗口 | 进程 | 私有驻留 | 逐对差 | 提交 | 逐对差 |
| --- | --- | --- | --- | --- | --- |
| 前台 | Tauri | 4.97 → 4.91 | -0.06 | 10.64 → 7.53 | -3.10 |
| 前台 | 服务端 | 12.34 → 27.23 | +15.35 | 33.18 → 32.84 | -0.36 |
| 前台 | 渲染 | 26.71 → 26.62 | +1.04 | 41.65 → 40.77 | -1.43 |
| 前台 | GPU | 23.36 → 47.44 | +23.85 | 312.90 → 296.20 | -21.79 |
| 前台 | 其他子进程 | 23.36 → 34.94 | +7.85 | 71.09 → 66.62 | -3.84 |
| 最小化 | Tauri | 2.51 → 3.04 | +0.41 | 10.20 → 7.22 | -3.00 |
| 最小化 | 服务端 | 9.41 → 18.25 | +8.25 | 33.05 → 32.75 | -0.31 |
| 最小化 | 渲染 | 16.77 → 0.61 | -15.95 | 38.00 → 32.25 | -5.69 |
| 最小化 | GPU | 16.19 → 0.59 | -15.66 | 349.24 → 336.76 | -14.85 |
| 最小化 | 其他子进程 | 21.38 → 4.75 | -16.04 | 69.62 → 65.61 | -2.05 |
| 恢复 | Tauri | 2.48 → 3.06 | +0.69 | 10.49 → 7.63 | -2.76 |
| 恢复 | 服务端 | 8.47 → 13.71 | +3.87 | 33.03 → 32.70 | -0.36 |
| 恢复 | 渲染 | 22.81 → 21.49 | -1.36 | 40.97 → 38.96 | -2.04 |
| 恢复 | GPU | 19.10 → 27.66 | +2.74 | 312.57 → 297.42 | -15.72 |
| 恢复 | 其他子进程 | 17.67 → 18.14 | +0.84 | 70.29 → 66.50 | -1.97 |

最小化私有驻留在 6 组中有 5 组下降，CPU 在 6 组中均下降。前台和恢复后的私有驻留中位数上升，前台逐对差中位数为 +49.54 MiB。三种状态的私有提交量中位数均下降。系统可用内存波动明显，前台工作集目标尚未达到。数据截止第 6 组。


## 视频稳态对照

每版三个全新浏览器上下文和进程，每轮七段。每次单独启动对应版本的服务与构建产物，分辨率为 360×640 和 1080×1920，DPR 2。播放模式不变时用同一条视频流分别测试四宠显示、隐藏、重新显示及减少动态效果。全程启用 D3D11 视频解码，边缘胶囊可见。每段不少于 30 秒。计时段内不截图、不回读视频像素、不强制 GC，也不测量其他版本。

三列时间指标均为 ms。斜线分隔独立轮次。帧数为计时段的画布提交计数增量，积压列为 NWV1 帧头的相对积压，不能当作网络往返延迟。解码和积压样本来自动画回调中检测到新画面的时点。计数器在每段末尾读取，包含本次订阅的预热，同流段不会重复累加。

| 场景 | 版本 | 帧数 | 绘制 fps | 提交间隔 P95 | 解码 P95 | 积压 P95 |
| --- | --- | --- | --- | --- | --- | --- |
| H.264 · 360 | 改前 | 1801 / 1801 / 1801 | 60.007 / 60.003 / 60.004 | 17.4 / 17.5 / 17.6 | 1.0 / 1.1 / 1.1 | 0.58 / 0.60 / 0.60 |
| H.264 · 360 | 本轮 | 1801 / 1801 / 1800 | 60.009 / 60.012 / 59.980 | 17.6 / 17.3 / 17.9 | 1.2 / 1.1 / 1.4 | 0.54 / 0.56 / 0.59 |
| HEVC · 360 | 改前 | 1797 / 1800 / 1801 | 59.881 / 59.977 / 60.008 | 17.4 / 17.9 / 17.4 | 1.0 / 1.0 / 0.9 | 0.60 / 0.61 / 0.60 |
| HEVC · 360 | 本轮 | 1799 / 1800 / 1797 | 59.956 / 59.982 / 59.886 | 17.5 / 17.8 / 17.7 | 1.1 / 2.0 / 1.3 | 0.58 / 0.52 / 0.58 |
| H.264 · 1080 | 改前 | 1801 / 1801 / 1801 | 59.998 / 60.008 / 60.009 | 18.9 / 17.4 / 17.6 | 2.3 / 0.9 / 1.0 | 0.65 / 0.58 / 0.60 |
| H.264 · 1080 | 本轮 | 1800 / 1800 / 1800 | 59.997 / 59.996 / 59.995 | 17.5 / 17.5 / 17.5 | 1.0 / 1.0 / 1.2 | 0.60 / 0.53 / 0.54 |
| H.264 · 1080 隐藏 | 改前 | 1799 / 1801 / 1801 | 59.951 / 60.012 / 60.009 | 17.4 / 17.6 / 17.6 | 1.5 / 1.0 / 1.0 | 0.57 / 0.55 / 0.55 |
| H.264 · 1080 隐藏 | 本轮 | 1799 / 1801 / 1801 | 59.952 / 60.012 / 60.001 | 17.4 / 17.6 / 17.3 | 0.9 / 1.2 / 0.9 | 0.56 / 0.60 / 0.56 |
| H.264 · 1080 恢复 | 改前 | 1796 / 1799 / 1800 | 59.854 / 59.948 / 59.989 | 18.2 / 17.8 / 17.6 | 1.4 / 1.8 / 0.9 | 0.53 / 0.53 / 0.54 |
| H.264 · 1080 恢复 | 本轮 | 1801 / 1800 / 1801 | 60.007 / 59.984 / 60.008 | 17.4 / 17.4 / 17.4 | 0.8 / 1.0 / 0.9 | 0.55 / 0.55 / 0.56 |
| H.264 · 1080 减少动态 | 改前 | 1800 / 1800 / 1800 | 59.984 / 59.999 / 59.991 | 18.0 / 17.4 / 17.5 | 1.9 / 1.0 / 1.2 | 0.59 / 0.55 / 0.55 |
| H.264 · 1080 减少动态 | 本轮 | 1800 / 1801 / 1800 | 59.982 / 60.016 / 59.992 | 17.7 / 17.4 / 17.4 | 1.5 / 0.8 / 0.9 | 0.52 / 0.54 / 0.56 |
| HEVC · 1080 | 改前 | 1799 / 1799 / 1801 | 59.952 / 59.944 / 60.000 | 17.6 / 18.0 / 17.3 | 1.1 / 1.2 / 0.9 | 0.61 / 0.68 / 0.59 |
| HEVC · 1080 | 本轮 | 1801 / 1800 / 1801 | 60.026 / 59.989 / 60.003 | 17.4 / 17.6 / 17.5 | 1.0 / 1.0 / 1.0 | 0.56 / 0.60 / 0.56 |

- 改前 21 段合计 630.22 秒、37799 次绘制，速度 59.854–60.012 fps，中位数 59.998 fps，低于 59.9 fps 的有 2 段。提交间隔 P95 为 17.3–18.9 ms。最大解码队列 1。
- 本轮 21 段合计 630.18 秒、37804 次绘制，速度 59.886–60.026 fps，中位数 59.996 fps，低于 59.9 fps 的有 1 段。提交间隔 P95 为 17.3–17.9 ms。最大解码队列 1。

本轮 1080p HEVC 的三段绘制速度为 60.026 / 59.989 / 60.003 fps。另测两组开启长帧观察的场景，各七段，分别有 3、1 个至少 50 ms 的绘制间隔。[最长间隔为 683 ms 的样本](PHASE25_EVIDENCE.md#长帧单独观测)中，未记录脚本长任务。合成源等待播放端归还额度，超时后从当前时刻继续，不集中补发欠帧。

逐段断言服务端视频丢弃、传输丢弃、待绘制帧替换、重新同步和未释放帧均为 0。每次检查均要求解码、提交和释放计数相同，收到但未确认的包为 0 或 1，订阅者只有 1 个。浏览器动画回调、系统合成器和显示器刷新与画布提交并不同步，这些统计无法证明面板逐个显示了所有画面。

### 长帧单独观测

`--frame-trace` 在正常计时外另开一组七段视频，记录 [Long Tasks](https://developer.mozilla.org/en-US/docs/Web/API/PerformanceLongTaskTiming) 和 [Long Animation Frames](https://developer.mozilla.org/en-US/docs/Web/API/PerformanceLongAnimationFrameTiming)，与相邻两次提交相距至少 50 ms 的时段对齐。解码从提交给 WebCodecs 计到 JavaScript 收到图像，包含回调排队。提交只量 `drawImage` 调用，回调间隔使用实际回调时间。时长均为 ms。首次探针执行时宿主会话重置，没有取得计时结果。下表保留完整重跑。

| 编码 · 短边 px | 绘制 | fps | 解码上限 | 提交上限 | 动画回调间隔上限 | 长任务 | 长动画帧 | 绘制间隔 ≥50 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| H.264 · 360 | 1800 | 59.981 | 18.8 | 1 | 34.1 | 0 | 0 | 0 |
| HEVC · 360 | 1801 | 60.012 | 23.4 | 0.8 | 33.7 | 0 | 0 | 0 |
| H.264 · 1080 | 1801 | 60.007 | 19.2 | 3.2 | 34.1 | 0 | 0 | 0 |
| H.264 · 1080 隐藏 | 1762 | 58.704 | 667.1 | 2.8 | 666.7 | 0 | 1 | 1 |
| H.264 · 1080 恢复 | 1801 | 60.02 | 7.3 | 0.9 | 34.6 | 0 | 0 | 0 |
| H.264 · 1080 减少动态 | 1798 | 59.92 | 45.7 | 0.8 | 66.1 | 0 | 1 | 1 |
| HEVC · 1080 | 1798 | 59.912 | 33.6 | 0.8 | 50.2 | 0 | 0 | 1 |

各场景最长的至多六处绘制间隔与同一时段的观测，0 表示该项没有同步记录。

| 编码 · 短边 px | 段内起点 | 间隔 | 后帧解码 | 后帧提交 | 回调间隔 | 长任务 | 长动画帧 | 脚本 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| H.264 · 1080 隐藏 | 9144.6 | 683 | 667.1 | 0.4 | 666.7 | 0 | 666.8 | 0 |
| H.264 · 1080 减少动态 | 6507.8 | 51.9 | 45.7 | 0.2 | 66.1 | 0 | 66 | 0 |
| HEVC · 1080 | 27949 | 50 | 33.6 | 0.2 | 50.2 | 0 | 0 | 0 |

隐藏浮条的 1080p H.264 段出现 683 ms 绘制间隔，期间一个动画帧持续 666.8 ms，未观测到长任务或归属脚本时长，之后的画布提交耗时 0.4 ms。即便传输层没有丢包，画面仍可能短暂停顿。这段证据不足以把原因归于解码器、GPU 或某段脚本。

为了解浏览器外的影响，下一次独立复验增加了探针进程的时钟。它在自己的事件循环中每次休眠 20 ms，记录相邻回调的实际间隔，约每 200 ms 观察该次隔离 Chrome 渲染进程及 GPU 进程的合计 RSS 和整机可用内存。用浏览器时间原点与本机时间近似对齐，进程集合取自本次临时浏览器。此处的 RSS 极差是窗口内最高值减最低值，无方向，不等于内存泄漏或换页量。此项不和 Release 数据混算。

| 编码 · 短边 px | 绘制 | fps | 解码上限 | 提交上限 | 动画回调间隔上限 | 长任务 | 长动画帧 | 绘制间隔 ≥50 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| H.264 · 360 | 1799 | 59.95 | 33.5 | 1 | 67.2 | 0 | 2 | 0 |
| HEVC · 360 | 1798 | 59.906 | 26.1 | 1 | 50.6 | 0 | 1 | 1 |
| H.264 · 1080 | 1800 | 59.991 | 31 | 0.8 | 50.7 | 0 | 1 | 0 |
| H.264 · 1080 隐藏 | 1800 | 59.99 | 28.5 | 0.8 | 33.9 | 0 | 0 | 0 |
| H.264 · 1080 恢复 | 1801 | 60.01 | 30.7 | 1.1 | 50 | 0 | 0 | 0 |
| H.264 · 1080 减少动态 | 1799 | 59.948 | 30.6 | 2.3 | 50.2 | 0 | 1 | 0 |
| HEVC · 1080 | 1800 | 59.985 | 32.4 | 5.2 | 50.5 | 0 | 2 | 0 |

各场景最长的至多六处绘制间隔与同一时段的观测，0 表示该项没有同步记录。

| 编码 · 短边 px | 段内起点 | 间隔 | 后帧解码 | 后帧提交 | 回调间隔 | 长任务 | 长动画帧 | 脚本 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| HEVC · 360 | 24791.5 | 54 | 0.7 | 0.7 | 33.1 | 0 | 0 | 0 |

| 场景 | 探针调度最大间隔 ms | 进程 RSS 极差 MiB | 最低可用 MiB |
| --- | --- | --- | --- |
| H.264 · 360 | 36.1 | 30.7 | 1161 |
| HEVC · 360 | 69.0 | 37.7 | 251 |
| H.264 · 1080 | 37.0 | 261.0 | 1265 |
| H.264 · 1080 隐藏 | 46.2 | 113.1 | 960 |
| H.264 · 1080 恢复 | 48.6 | 63.1 | 657 |
| H.264 · 1080 减少动态 | 77.7 | 158.0 | 394 |
| HEVC · 1080 | 64.8 | 37.3 | 453 |

以下各行仅统计与绘制长间隔重叠的调度采样。内存窗口向两侧各延伸 250 ms。

| 场景 | 段内起点 ms | 绘制间隔 ms | 探针间隔 ms | 进程 RSS 极差 MiB | 最低可用 MiB |
| --- | --- | --- | --- | --- | --- |
| HEVC · 360 | 24791.5 | 54 | 69.0 | 0.8 | 282 |

第二组的 54 ms 绘制间隔与独立探针的 69 ms 调度间隔重叠，邻近窗口中整机最低可用内存约 282 MiB。此次的解码回调等待和提交各 0.7 ms。两次长帧检查均没有发现超过阈值的脚本长任务。两个进程可能受同一时段的系统负载影响，第一组没有独立时钟，不能据此断定前次 683 ms 间隔的原因。

## 输入回执和画面变化对照

双方均使用 Compact、DPR 2、合成 Notes 场景和固定点击位置，先启动四路协作再显式接管，以隔离权限切换步骤。各版使用自己随附的演示片段，界面与压缩字节有变化。结果反映版本整体体验，无法单独归因于播放时钟。依次测 1080、360、1080 三组，每组 16 次，每版三轮。每次点击均须触发一次 tap 并观察到像素变化。各格按轮次列出，单位 ms。每组内升序第 8 与第 16 项为 P50 与 P95。小样本的 P95 等于该组最大值。

| 固定位置点击 | 版本 | 回环 P50 | 回环 P95 | 画面 P50 | 画面 P95 |
| --- | --- | --- | --- | --- | --- |
| 首次 1080×1920 | 改前 | 2.28 / 1.60 / 1.72 | 6.19 / 4.47 / 2.30 | 43.0 / 31.3 / 46.7 | 57.4 / 47.6 / 48.0 |
| 首次 1080×1920 | 本轮 | 2.40 / 2.08 / 2.93 | 2.84 / 3.40 / 4.82 | 30.8 / 30.5 / 31.0 | 48.1 / 48.0 / 47.0 |
| 切至 360×640 | 改前 | 1.81 / 1.86 / 1.99 | 2.07 / 2.61 / 2.55 | 30.1 / 30.9 / 31.2 | 31.8 / 33.0 / 31.8 |
| 切至 360×640 | 本轮 | 2.27 / 1.82 / 2.66 | 2.61 / 2.47 / 3.19 | 31.0 / 30.3 / 29.7 | 32.0 / 31.0 / 46.3 |
| 切回 1080×1920 | 改前 | 2.10 / 1.99 / 2.00 | 2.40 / 2.40 / 2.47 | 31.9 / 31.3 / 31.9 | 47.5 / 48.5 / 48.5 |
| 切回 1080×1920 | 本轮 | 2.41 / 2.14 / 2.29 | 2.75 / 2.88 / 3.20 | 31.4 / 30.8 / 31.1 | 46.2 / 46.7 / 47.4 |

回环从桌面测试桥向守护程序发出 HTTP 请求计到收齐回复。画面从浏览器收到指针抬起事件开始，计到动画回调读到目标区域的像素变化，包含主动读回开销。它不包含 Windows 输入设备上报、真实手机和物理显示器的延迟。

首次高清点击至可见变化的 P50 从 43.0 ms 降至 30.8 ms。三种分辨率切换场景的本地 HTTP 回执 P50 增加 0.29–0.68 ms。样本为合成画面，实际手机延迟待测。

本地汇总文件 `dist/phase25/phase25-measurements.json` 的 SHA-256 为 `f552a5b6a85b4c46eea4f09deaf9dc727d8cd87ec1bbc358edc660fbb0c50033`。其中保留完整的秒级内存样本、视频分段与累计计数、点击分组及像素反馈测值。该文件不进入发布包。

## 发布检查

```text
Private references: pinned local JPEG set, metadata checked, not for publication.
USB: external scrcpy 5.2 SHA-256 and Apache-2.0 notice verified. No adb invoked.
Source: 320 files, 180 tagged sources.
Desktop: 38 commands, NWV1, 0 protocol conflicts. 59 reviewed screenshots, 16 GIF frames.
Animation: 5 pinned MIT packages, lockfile SHA-512 verified.
Bundle: 11 local files, owner logo, 4 pets and pearl SVG verified, no test bridge or desktop credentials.
EXE: one RT_GROUP_ICON, 10/10 RT_ICON resources byte-identical.
EXE: no matching host identifiers, checkout paths or home paths.
Cargo x86_64-pc-windows-gnu: 222 package license expressions checked.
Owner artwork matches. Host identifiers and source serial patterns checked.
Wheel: 76 byte-exact source / license entries, 5 metadata files.
Reference-source comparison not requested. Supply --github and --ui to include it.
PASS: 0 detected leaks, 0 conflicting license notices. Apache-2.0 / NOTICE OK.
```

当前产物核验包括源码、桌面资源、EXE、wheel、许可和协议。此前独立的只读参考库比对扫描 34,854 个文件，0 匹配。最终产物核验未重跑参考库比对。
