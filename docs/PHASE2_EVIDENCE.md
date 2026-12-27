# Phase 2 命令输出节选

2026-12-26，Windows x64。本轮命令、说明及图片见[桌面验收记录](VERIFICATION.md)。下列代码块保留各工具的输出，去掉本机目录、依赖编译进度和重复的启动信息。Rust 检查按执行顺序列出。格式检查成功时不产生输出。`-B` 会让 setuptools 省略字节码。

Playwright 使用本机临时浏览器和真实演示服务。`steady` 按取样段计数，`cumulative` 含预热及各段之间的时间。切换浮条时延续前一段高清订阅。以下以紫白小龙复验为准。贴边修正与输入探针方法的历史对照单独标明，不参与本轮统计。Windows 启动探针只跟踪本次新建的进程树，在可见窗口上发出 `WM_CLOSE`。窗口探针开启每显示器 DPI 感知，以免 `GetWindowRect` 返回虚拟化后的尺寸。`PrintWindow` 的尺寸与 WebView2 的逻辑尺寸及缩放倍率相符。

## 前端、单元测试与桌宠纹理

```text
npm warn Unknown user config "store-dir". This will stop working in the next major version of npm. See `npm help npmrc` for supported config options.

> naiwa-desktop@0.2.0 typecheck
> tsc --noEmit

npm warn Unknown user config "store-dir". This will stop working in the next major version of npm. See `npm help npmrc` for supported config options.

> naiwa-desktop@0.2.0 test
> node --test tests/*.test.mjs

✔ object-fit contain rejects side and top letterboxes and both exclusive boundaries (4.534ms)
✔ NWV1 preserves 64-bit PTS and validates flags, magic, sizes, dimensions and generation (0.7467ms)
✔ video ack order, broken-chain resync, close during decode, and late frame release (7.5513ms)
✔ a new generation can paint before status, but cannot accept input until status agrees (30.2283ms)
✔ bounded contact sends first and last moves and one UP even during a slow dispatch (9.1789ms)
✔ on blur send CANCEL to the original pane and discard pending moves (6.7929ms)
✔ clipboard serialization rejects a concurrent paste, drops Enter after failure (8.4375ms)
✔ one decision per current request, no implicit approval of the next item (5.7422ms)
✔ pinning preserves the page and the current drawer (5.8565ms)
ℹ tests 9
ℹ suites 0
ℹ pass 9
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 511.8805
npm warn Unknown user config "store-dir". This will stop working in the next major version of npm. See `npm help npmrc` for supported config options.

> naiwa-desktop@0.2.0 build
> node build.mjs


  dist\app.js   229.3kb
  dist\app.css   35.7kb

Done in 57ms
dragon 256x256 RGBA 122354 bytes
clawd 256x256 RGBA 123990 bytes
whale 256x256 RGBA 113214 bytes
cat 256x256 RGBA 130642 bytes
Standalone SVG: embedded original verified, rendered offline, vector paths 15
```

## Rust 检查、Clippy 和单元测试

```text
warning: linker stderr: corrupt .drectve at end of def file
    Finished `dev` profile [unoptimized] target(s) in 4.12s
warning: linker stderr: corrupt .drectve at end of def file
  = note: the `linker_messages` lint ignores `-D warnings`
    Finished `dev` profile [unoptimized] target(s) in 8.57s
warning: linker stderr: corrupt .drectve at end of def file
    Finished `test` profile [unoptimized] target(s) in 12.55s
test brand_tests::tray_uses_the_application_group_at_notification_area_size ... ok
test brand_tests::windows_loads_all_ten_sizes_from_the_application_group ... ok
test clipboard::tests::changing_version_and_invalid_text_never_dispatch ... ok
test clipboard::tests::failed_copy_blocks_the_old_draft_until_the_next_local_copy ... ok
test clipboard::tests::no_clipboard_read_after_unverified_copy ... ok
test commands::tests::forbid_free_form_requests_and_fields ... ok
test commands::tests::native_selection_stays_out_of_service_protocol ... ok
test commands::tests::reject_input_mismatch_and_unknown_keys ... ok
test daemon::tests::check_child_and_loopback_identity_before_trust ... ok
test daemon::tests::strict_framing_and_errors ... ok
test daemon::tests::unpredictable_and_independent_ids ... ok
test files::staging::tests::abort_or_switch_cleans_up_and_cannot_replay ... ok
test files::staging::tests::transfer_failure_expiry_and_exit_release_temporary_files ... ok
test files::tests::grants_are_single_use_and_expire ... ok
test files::tests::local_offline_copy_preserves_bytes_and_rejects_overwrite ... ok
test geometry::tests::all_resize_edges_preserve_active_video_ratio ... ok
test geometry::tests::both_snap_edges_keep_controls_in_the_work_area ... ok
test geometry::tests::default_and_hidpi_negative_monitor ... ok
test host::tests::active_leases_handoffs_and_live_tasks_need_an_exit_prompt ... ok
test host::tests::origin_and_document_are_both_required ... ok
test platform::win::native_shell_object_exposes_a_file_drop_without_dragging_or_using_the_clipboard ... ok
test projection::tests::review_bound_to_exact_live_display_record ... ok
test projection::tests::secrets_and_unknown_fields_do_not_cross_the_bridge ... ok
test result: ok. 23 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.55s
```

## 两端标志与自有原件

以下 `OWNER_REFERENCE_ROOT` 的含义与[复验命令](VERIFICATION.md)一致。只读取三份原文件作摘要比对。

```powershell
$resources = @(
  @('brand/pc_logo.png', 'next/assets/pc_logo.png'),
  @('brand/phone_logo.png', 'next/assets/phone_logo.png'),
  @('desktop/src-tauri/icons/icon.ico', 'next/native/nova.ico')
)
foreach ($pair in $resources) {
  $source = Get-FileHash -LiteralPath (Join-Path $env:OWNER_REFERENCE_ROOT $pair[1])
  $ours = Get-FileHash -LiteralPath $pair[0]
  if ($source.Hash -ne $ours.Hash) {throw 'Owner artwork mismatch'}
  "$($pair[0]) verified SHA-256 $($ours.Hash.ToLowerInvariant())"
}
```

```text
brand/pc_logo.png verified SHA-256 ef5dd978e56ec9045c8ba35fe13cd667d4f21cc25b6bd8a65d4efc6bf9b155ac
brand/phone_logo.png verified SHA-256 bb506588615476cd7105c43005318c80144bb962d7eff8198f6c2067352ecab3
desktop/src-tauri/icons/icon.ico verified SHA-256 f56d90d50454179827406f9dffff94c7ad817c26aca207729ba45404cef50a9f
```

## Tauri 构建与图标

```text
warning: linker stderr: corrupt .drectve at end of def file
    Finished `dev` profile [unoptimized] target(s) in 16.40s
    Finished `release` profile [optimized] target(s) in 3m 06s
Owner logos: PC 1504x1504, Android 1492x1492. ICO 32-bit RGBA layers: 16 20 24 32 40 48 64 96 128 256
Source comparison: 10/10 PNG layers byte-identical to the scaled PC logo.
EXE: one RT_GROUP_ICON, 10/10 RT_ICON resources byte-identical.
naiwa-phone-desktop.exe 7287808 bytes SHA-256 687d41b8066328b2321043e60ef88506e6505499446128b76faef585f46dc24e
```

## 历史对照 · 贴边偏移修正前的回归检查

```text
WebView2 idle work-area clearance: drawer=-21.50px dock=1.98px
WebView2 four-pets work-area clearance: drawer=-21.50px dock=-11.09px
snapped control extends beyond work area
```

## 紫白小龙与 Release 编译、测试并行采样

```text
test smoke::native_demo ... WebView2 icons=24+48px tray=24px registered=true shell-rect=true
WebView2 Codex SVG pearl layer loaded
WebView2 dpr=1.5 stream-width=1080 idle-pets=4 idle-animations=0
WebView2 idle work-area clearance: drawer=2.50px dock=25.98px
WebView2 warmup={"acknowledged":104,"clock":3461.699999988079,"decodeMs":0.5,"decoded":104,"hardware":"prefer-hardware","lagMs":0.455,"maxDecodeMs":245.39999997615817,"maxLagMs":807.887,"maxQueue":1,"outstanding":0,"painted":104,"queued":0,"received":104,"released":104,"replaced":0,"resyncs":0,"statsReplies":2,"transportDropped":0}
WebView2 compact=[432,722] decoded=59.74fps painted=59.74fps sample=5.005s {"acknowledged":403,"clock":8466.40000000596,"decodeMs":0.9000000059604645,"decoded":403,"hardware":"prefer-hardware","lagMs":0.491,"maxDecodeMs":245.39999997615817,"maxLagMs":807.887,"maxQueue":1,"outstanding":0,"painted":403,"queued":0,"received":403,"released":403,"replaced":0,"resyncs":0,"statsReplies":7,"transportDropped":0}
WebView2 studio=[1320,852] devices=4 checks=6
WebView2 active-pets="dragon,clawd,whale,cat" animations=13 sample=5.002s painted=58.98fps {"acknowledged":706,"clock":14791.90000000596,"decodeMs":0.699999988079071,"decoded":706,"hardware":"prefer-hardware","lagMs":0.356,"maxDecodeMs":282.19999998807907,"maxLagMs":807.887,"maxQueue":1,"outstanding":0,"painted":706,"queued":0,"received":706,"released":706,"replaced":0,"resyncs":0,"statsReplies":13,"transportDropped":0}
WebView2 agent-lanes=4 audit-frame-loaded=true sandbox-permissions=0
WebView2 four-pets work-area clearance: drawer=2.50px dock=12.91px
WebView2 tray-minimize=true tray-restore=true
WebView2 config=preview compact-restored=true minimized-outstanding=0 resumed=true faults={"console":0,"csp":0,"error":0,"promise":0}
WebView2 exit=0 demo-runtime-removed=true
WebView2 WM_CLOSE close-outstanding=0 canvas-cleared=true
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 23 filtered out; finished in 20.38s
```

## 真实 WebView2 与原生托盘

```text
test smoke::native_demo ... WebView2 icons=24+48px tray=24px registered=true shell-rect=true
WebView2 Codex SVG pearl layer loaded
WebView2 dpr=1.5 stream-width=1080 idle-pets=4 idle-animations=0
WebView2 idle work-area clearance: drawer=2.50px dock=25.98px
WebView2 warmup={"acknowledged":99,"clock":3166.699999988079,"decodeMs":0.4000000059604645,"decoded":99,"hardware":"prefer-hardware","lagMs":0.252,"maxDecodeMs":442.59999999403954,"maxLagMs":708.512,"maxQueue":1,"outstanding":0,"painted":99,"queued":0,"received":99,"released":99,"replaced":0,"resyncs":0,"statsReplies":2,"transportDropped":0}
WebView2 compact=[432,722] decoded=59.98fps painted=59.98fps sample=5.002s {"acknowledged":399,"clock":8168.399999976158,"decodeMs":0.8999999761581421,"decoded":399,"hardware":"prefer-hardware","lagMs":0.873,"maxDecodeMs":442.59999999403954,"maxLagMs":708.512,"maxQueue":1,"outstanding":0,"painted":399,"queued":0,"received":399,"released":399,"replaced":0,"resyncs":0,"statsReplies":7,"transportDropped":0}
WebView2 studio=[1320,852] devices=4 checks=6
WebView2 active-pets="dragon,clawd,whale,cat" animations=13 sample=5.002s painted=59.98fps {"acknowledged":714,"clock":14419.899999976158,"decodeMs":0.7999999821186066,"decoded":714,"hardware":"prefer-hardware","lagMs":0.246,"maxDecodeMs":442.59999999403954,"maxLagMs":708.512,"maxQueue":1,"outstanding":0,"painted":714,"queued":0,"received":714,"released":714,"replaced":0,"resyncs":0,"statsReplies":13,"transportDropped":0}
WebView2 agent-lanes=4 audit-frame-loaded=true sandbox-permissions=0
WebView2 four-pets work-area clearance: drawer=2.50px dock=12.91px
WebView2 tray-minimize=true tray-restore=true
WebView2 config=preview compact-restored=true minimized-outstanding=0 resumed=true faults={"console":0,"csp":0,"error":0,"promise":0}
WebView2 exit=0 demo-runtime-removed=true
WebView2 WM_CLOSE close-outstanding=0 canvas-cleared=true
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 23 filtered out; finished in 20.41s
```

## Release 窗口生命周期

首次采样时，在请求最小化 4 秒后 `IsIconic` 仍返回假，探针报 `Window did not minimize`。未修改程序或断言，重新启动演示窗口后完整采样如下。首次失败原因未定位。

```text
Release PrintWindow: 648x1083, 144 DPI, demo=4, 27-native-compact.png
shown: 9.949s, 9 processes, CPU 4515.62ms (45.389% of one logical processor), daemon 421.88ms, host 15.62ms
WebView2 GPU 3d: mean 2.845%, max 3.532%, n=6
WebView2 GPU copy: mean 0.005%, max 0.007%, n=6
WebView2 GPU videodecode: mean 7.330%, max 7.534%, n=6
minimized: 9.216s, 9 processes, CPU 46.88ms (0.509% of one logical processor), daemon 31.25ms, host 0.00ms
WebView2 GPU 3d: mean 0.000%, max 0.000%, n=6
WebView2 GPU copy: mean 0.000%, max 0.000%, n=6
WebView2 GPU videodecode: mean 0.000%, max 0.000%, n=6
restored: 9.253s, 9 processes, CPU 3671.88ms (39.682% of one logical processor), daemon 203.12ms, host 78.12ms
WebView2 GPU 3d: mean 2.603%, max 2.658%, n=6
WebView2 GPU copy: mean 0.006%, max 0.007%, n=6
WebView2 GPU videodecode: mean 7.590%, max 7.716%, n=6
WM_CLOSE: launcher exit 0, desktop exited, daemon exited, temporary runtime removed
```

## Python 与 Ruff

```text
........................................................................ [ 11%]
........................................................................ [ 22%]
........................................................................ [ 34%]
........................................................................ [ 45%]
........................................................................ [ 56%]
........................................................................ [ 68%]
........................................................................ [ 79%]
........................................................................ [ 90%]
..........................................................               [100%]
634 passed in 37.41s
All checks passed!
82 files already formatted
```

## Playwright 四宠、截图、交互及视频计数器

```text
serve --demo --demo-motion --demo-count 4 / local IPC ready
Chromium 159.0.8154.113
Codex SVG coverage at 1254px {'coverage': 96270, 'spill': 0}
render 01-compact {'width': 432, 'height': 722} overflow []
pets {'figures': ['dragon', 'clawd', 'whale', 'cat'], 'active': 0, 'space': True, 'pearl': True, 'dpr': 2, 'badges': 0, 'animations': 0, 'glass': True}
render 02-drawer {'width': 432, 'height': 722} overflow []
render 17-transfer {'width': 432, 'height': 722} overflow []
render 18-connection {'width': 432, 'height': 722} overflow []
render 03-studio {'width': 1320, 'height': 852} overflow []
one canvas and subscription across modes; lanes use status only
pets {'figures': ['dragon', 'clawd', 'whale', 'cat'], 'active': 4, 'space': True, 'pearl': True, 'dpr': 2, 'badges': 4, 'animations': 13, 'glass': True}
render 21-compact-team {'width': 432, 'height': 722} overflow []
pets {'figures': ['dragon', 'clawd', 'whale', 'cat'], 'active': 4, 'space': True, 'pearl': True, 'dpr': 3, 'badges': 4, 'animations': 13, 'glass': True}
3x dock screenshot pixels (1296, 336)
pets {'figures': ['dragon', 'clawd', 'whale', 'cat'], 'active': 4, 'space': True, 'pearl': True, 'dpr': 2, 'badges': 4, 'animations': 13, 'glass': True}
four portraits, minus and Alt+M; screen unchanged, OS reduced motion = 0 animations
render 19-narrow-team {'width': 310, 'height': 506} overflow []
pets {'figures': ['dragon', 'clawd', 'whale', 'cat'], 'active': 4, 'space': True, 'pearl': True, 'dpr': 2, 'badges': 4, 'animations': 13, 'glass': True}
render 04-small {'width': 900, 'height': 600} overflow []
render 23-pet-settings {'width': 1320, 'height': 852} overflow []
user reduced motion = 0 animations, 4 visible status badges
render 05-approval {'width': 1320, 'height': 852} overflow []
render 24-denied {'width': 1320, 'height': 852} overflow []
render 06-handoff {'width': 1320, 'height': 852} overflow []
IME composition committed once; Space, Ctrl+A, arrow dispatched in order
loopback input HTTP ms {'n': 16, 'p50': 2.164, 'p95': 3.955}
tap medians {'lastDrawMs': 34.4, 'readbackMs': 2.8, 'reads': 2, 'draws': 2, 'lastDecodeMs': 1.1}
pointerup to changed demo pixel, ms {'n': 16, 'p50': 44.5, 'p95': 63.8, 'samples': [28.5, 29.8, 29.8, 30.5, 30.6, 31, 34, 44.5, 44.8, 46.4, 46.8, 47, 47.9, 48.4, 63.7, 63.8]}
render 07-resumed {'width': 1320, 'height': 852} overflow []
render 08-replay {'width': 1320, 'height': 852} overflow []
render 09-audit {'width': 1320, 'height': 852} overflow []
render 10-checkup {'width': 1320, 'height': 852} overflow []
render 11-wireless {'width': 1320, 'height': 852} overflow []
render 12-config {'width': 1320, 'height': 852} overflow []
six client previews; invalidated copy on option change; isolated BOM/CRLF preserved
render 25-team-done {'width': 1320, 'height': 852} overflow []
render 20-shortcuts {'width': 432, 'height': 722} overflow []
mismatched landscape CSS viewport: letterbox produced no input
render 13-narrow {'width': 310, 'height': 506} overflow []
render 14-idle {'width': 432, 'height': 722} overflow []
pets {'figures': ['dragon', 'clawd', 'whale', 'cat'], 'active': 0, 'space': True, 'pearl': True, 'dpr': 2, 'badges': 0, 'animations': 0, 'glass': True}
render 15-compact-approval {'width': 432, 'height': 722} overflow []
render 16-compact-handoff {'width': 432, 'height': 722} overflow []
MCP HTTP: review blocked until denial, phone_handoff, local resume, old lease refused
H.264 / Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
steady {'width': 360, 'height': 640, 'ms': 8010, 'frames': 481, 'decodedFps': 60.05, 'paintedFps': 60.05, 'lagP95': 0.6, 'decodeP95': 1, 'drawGapP95': 17.4, 'draws': 481, 'rafGapP95': 17.1, 'rafObservationP95': 17.1, 'changedTicks': 479, 'callbacks': 479, 'glass': True, 'motion': True, 'dpr': 2, 'pet': True, 'activePets': 4}
cumulative (including warm-up) {'received': 609, 'acknowledged': 609, 'statsReplies': 10, 'decoded': 609, 'painted': 609, 'replaced': 0, 'released': 609, 'outstanding': 0, 'queued': 0, 'maxQueue': 1, 'resyncs': 0, 'transportDropped': 0, 'lagMs': 0.343, 'maxLagMs': 1.572, 'decodeMs': 0.800000011920929, 'maxDecodeMs': 16.299999982118607, 'hardware': 'prefer-hardware'}
minimized {'s': 3.016, 'rendererTaskMs': 5.68, 'daemonCpuMs': 0.0}
H.265 / Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
steady {'width': 360, 'height': 640, 'ms': 8007.9, 'frames': 480, 'decodedFps': 59.941, 'paintedFps': 59.941, 'lagP95': 0.631, 'decodeP95': 0.9, 'drawGapP95': 17.5, 'draws': 480, 'rafGapP95': 17.1, 'rafObservationP95': 17.1, 'changedTicks': 477, 'callbacks': 478, 'glass': True, 'motion': True, 'dpr': 2, 'pet': True, 'activePets': 4}
cumulative (including warm-up) {'received': 608, 'acknowledged': 608, 'statsReplies': 10, 'decoded': 608, 'painted': 608, 'replaced': 0, 'released': 608, 'outstanding': 0, 'queued': 0, 'maxQueue': 1, 'resyncs': 0, 'transportDropped': 0, 'lagMs': 0.448, 'maxLagMs': 12.196, 'decodeMs': 0.4000000059604645, 'maxDecodeMs': 19.30000001192093, 'hardware': 'prefer-hardware'}
H.264 detail / Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
steady {'width': 1080, 'height': 1920, 'ms': 8007.5, 'frames': 480, 'decodedFps': 59.944, 'paintedFps': 59.944, 'lagP95': 0.619, 'decodeP95': 2, 'drawGapP95': 17.8, 'draws': 480, 'rafGapP95': 17.1, 'rafObservationP95': 17.1, 'changedTicks': 477, 'callbacks': 480, 'glass': True, 'motion': True, 'dpr': 2, 'pet': True, 'activePets': 4}
cumulative (including warm-up) {'received': 609, 'acknowledged': 609, 'statsReplies': 10, 'decoded': 609, 'painted': 609, 'replaced': 0, 'released': 609, 'outstanding': 0, 'queued': 0, 'maxQueue': 1, 'resyncs': 0, 'transportDropped': 0, 'lagMs': 0.316, 'maxLagMs': 19.699, 'decodeMs': 1.4000000059604645, 'maxDecodeMs': 20.100000023841858, 'hardware': 'prefer-hardware'}
render 26-hd-handset {'width': 432, 'height': 722} overflow []
H.264 detail without dock / Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
steady {'width': 1080, 'height': 1920, 'ms': 8004.7, 'frames': 480, 'decodedFps': 59.965, 'paintedFps': 59.965, 'lagP95': 0.602, 'decodeP95': 1.2, 'drawGapP95': 17.5, 'draws': 480, 'rafGapP95': 17.1, 'rafObservationP95': 17.1, 'changedTicks': 476, 'callbacks': 480, 'glass': True, 'motion': False, 'dpr': 2, 'pet': False, 'activePets': 0}
cumulative (including warm-up) {'received': 1166, 'acknowledged': 1166, 'statsReplies': 19, 'decoded': 1166, 'painted': 1166, 'replaced': 0, 'released': 1166, 'outstanding': 0, 'queued': 0, 'maxQueue': 1, 'resyncs': 0, 'transportDropped': 0, 'lagMs': 0.292, 'maxLagMs': 19.699, 'decodeMs': 1.0999999940395355, 'maxDecodeMs': 20.599999994039536, 'hardware': 'prefer-hardware'}
H.264 detail restored / Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
steady {'width': 1080, 'height': 1920, 'ms': 8005.4, 'frames': 480, 'decodedFps': 59.96, 'paintedFps': 59.96, 'lagP95': 0.598, 'decodeP95': 1.9, 'drawGapP95': 17.7, 'draws': 480, 'rafGapP95': 17.1, 'rafObservationP95': 17.1, 'changedTicks': 476, 'callbacks': 480, 'glass': True, 'motion': True, 'dpr': 2, 'pet': True, 'activePets': 4}
cumulative (including warm-up) {'received': 1665, 'acknowledged': 1665, 'statsReplies': 27, 'decoded': 1665, 'painted': 1665, 'replaced': 0, 'released': 1665, 'outstanding': 0, 'queued': 0, 'maxQueue': 1, 'resyncs': 0, 'transportDropped': 0, 'lagMs': 0.48, 'maxLagMs': 19.699, 'decodeMs': 1.800000011920929, 'maxDecodeMs': 20.599999994039536, 'hardware': 'prefer-hardware'}
H.265 detail / Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
steady {'width': 1080, 'height': 1920, 'ms': 8004.6, 'frames': 480, 'decodedFps': 59.966, 'paintedFps': 59.966, 'lagP95': 0.671, 'decodeP95': 0.9, 'drawGapP95': 17.4, 'draws': 480, 'rafGapP95': 17.1, 'rafObservationP95': 17.1, 'changedTicks': 478, 'callbacks': 479, 'glass': True, 'motion': True, 'dpr': 2, 'pet': True, 'activePets': 4}
cumulative (including warm-up) {'received': 609, 'acknowledged': 609, 'statsReplies': 10, 'decoded': 609, 'painted': 609, 'replaced': 0, 'released': 609, 'outstanding': 0, 'queued': 0, 'maxQueue': 1, 'resyncs': 0, 'transportDropped': 0, 'lagMs': 0.233, 'maxLagMs': 16.522, 'decodeMs': 0.5, 'maxDecodeMs': 31.099999994039536, 'hardware': 'prefer-hardware'}
minimize, IPC loss, reconnect and close: black canvas, outstanding frames 0, subscriptions 0; idle source stopped
Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
renderer console errors: 0 / page errors: 0 (including context teardown)
daemon exit 0
```

## 历史对照 · 贴边修复后重新运行 Playwright

```text
Chromium 159.0.8154.113
3x dock screenshot pixels (1296, 336)
loopback input HTTP ms {'n': 16, 'p50': 1.909, 'p95': 2.465}
tap medians {'lastDrawMs': 36.3, 'readbackMs': 3.5, 'reads': 2, 'draws': 3, 'lastDecodeMs': 0.8}
pointerup to changed demo pixel, ms {'n': 16, 'p50': 46.1, 'p95': 47.3, 'samples': [29.5, 30.8, 43.6, 45.6, 45.7, 45.8, 46, 46.1, 46.2, 46.5, 46.6, 46.7, 46.8, 46.8, 47, 47.3]}
MCP HTTP: review blocked until denial, phone_handoff, local resume, old lease refused
H.264 / Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
steady {'width': 360, 'height': 640, 'ms': 8009.9, 'frames': 481, 'decodedFps': 60.051, 'paintedFps': 60.051, 'lagP95': 0.625, 'decodeP95': 1.4, 'drawGapP95': 17.5, 'draws': 481, 'rafGapP95': 17.1, 'rafObservationP95': 17.1, 'changedTicks': 472, 'callbacks': 478, 'glass': True, 'motion': True, 'dpr': 2, 'pet': True, 'activePets': 4}
cumulative (including warm-up) {'received': 609, 'acknowledged': 609, 'statsReplies': 10, 'decoded': 609, 'painted': 609, 'replaced': 0, 'released': 609, 'outstanding': 0, 'queued': 0, 'maxQueue': 1, 'resyncs': 0, 'transportDropped': 0, 'lagMs': 0.309, 'maxLagMs': 1.004, 'decodeMs': 1.199999988079071, 'maxDecodeMs': 9.199999988079071, 'hardware': 'prefer-hardware'}
minimized {'s': 3.008, 'rendererTaskMs': 4.19, 'daemonCpuMs': 0.0}
H.265 / Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
steady {'width': 360, 'height': 640, 'ms': 8012.2, 'frames': 481, 'decodedFps': 60.033, 'paintedFps': 60.033, 'lagP95': 0.619, 'decodeP95': 1, 'drawGapP95': 17.3, 'draws': 481, 'rafGapP95': 17.1, 'rafObservationP95': 17.1, 'changedTicks': 477, 'callbacks': 480, 'glass': True, 'motion': True, 'dpr': 2, 'pet': True, 'activePets': 4}
cumulative (including warm-up) {'received': 610, 'acknowledged': 610, 'statsReplies': 10, 'decoded': 610, 'painted': 610, 'replaced': 0, 'released': 610, 'outstanding': 0, 'queued': 0, 'maxQueue': 1, 'resyncs': 0, 'transportDropped': 0, 'lagMs': 0.219, 'maxLagMs': 1.524, 'decodeMs': 0.699999988079071, 'maxDecodeMs': 13.200000017881393, 'hardware': 'prefer-hardware'}
H.264 detail / Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
steady {'width': 1080, 'height': 1920, 'ms': 8010.1, 'frames': 481, 'decodedFps': 60.049, 'paintedFps': 60.049, 'lagP95': 0.615, 'decodeP95': 0.9, 'drawGapP95': 17.2, 'draws': 481, 'rafGapP95': 17.1, 'rafObservationP95': 17.1, 'changedTicks': 472, 'callbacks': 478, 'glass': True, 'motion': True, 'dpr': 2, 'pet': True, 'activePets': 4}
cumulative (including warm-up) {'received': 610, 'acknowledged': 610, 'statsReplies': 10, 'decoded': 610, 'painted': 610, 'replaced': 0, 'released': 610, 'outstanding': 0, 'queued': 0, 'maxQueue': 1, 'resyncs': 0, 'transportDropped': 0, 'lagMs': 0.254, 'maxLagMs': 25.178, 'decodeMs': 0.5999999940395355, 'maxDecodeMs': 8.700000017881393, 'hardware': 'prefer-hardware'}
H.264 detail without dock / Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
steady {'width': 1080, 'height': 1920, 'ms': 8010.3, 'frames': 481, 'decodedFps': 60.048, 'paintedFps': 60.048, 'lagP95': 0.61, 'decodeP95': 0.9, 'drawGapP95': 17.3, 'draws': 481, 'rafGapP95': 17.1, 'rafObservationP95': 17.1, 'changedTicks': 473, 'callbacks': 479, 'glass': True, 'motion': False, 'dpr': 2, 'pet': False, 'activePets': 0}
cumulative (including warm-up) {'received': 1163, 'acknowledged': 1163, 'statsReplies': 19, 'decoded': 1163, 'painted': 1163, 'replaced': 0, 'released': 1163, 'outstanding': 0, 'queued': 0, 'maxQueue': 1, 'resyncs': 0, 'transportDropped': 0, 'lagMs': 0.54, 'maxLagMs': 25.178, 'decodeMs': 0.5999999940395355, 'maxDecodeMs': 8.700000017881393, 'hardware': 'prefer-hardware'}
H.264 detail restored / Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
steady {'width': 1080, 'height': 1920, 'ms': 8011.6, 'frames': 481, 'decodedFps': 60.038, 'paintedFps': 60.038, 'lagP95': 0.597, 'decodeP95': 0.9, 'drawGapP95': 17.2, 'draws': 481, 'rafGapP95': 17.1, 'rafObservationP95': 17.1, 'changedTicks': 473, 'callbacks': 478, 'glass': True, 'motion': True, 'dpr': 2, 'pet': True, 'activePets': 4}
cumulative (including warm-up) {'received': 1662, 'acknowledged': 1662, 'statsReplies': 27, 'decoded': 1662, 'painted': 1662, 'replaced': 0, 'released': 1662, 'outstanding': 0, 'queued': 0, 'maxQueue': 1, 'resyncs': 0, 'transportDropped': 0, 'lagMs': 0.311, 'maxLagMs': 25.178, 'decodeMs': 0.7999999821186066, 'maxDecodeMs': 8.800000011920929, 'hardware': 'prefer-hardware'}
H.265 detail / Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
steady {'width': 1080, 'height': 1920, 'ms': 8014.3, 'frames': 481, 'decodedFps': 60.018, 'paintedFps': 60.018, 'lagP95': 0.59, 'decodeP95': 1, 'drawGapP95': 17.3, 'draws': 481, 'rafGapP95': 17.1, 'rafObservationP95': 17.1, 'changedTicks': 478, 'callbacks': 479, 'glass': True, 'motion': True, 'dpr': 2, 'pet': True, 'activePets': 4}
cumulative (including warm-up) {'received': 610, 'acknowledged': 610, 'statsReplies': 10, 'decoded': 610, 'painted': 610, 'replaced': 0, 'released': 610, 'outstanding': 0, 'queued': 0, 'maxQueue': 1, 'resyncs': 0, 'transportDropped': 0, 'lagMs': 0.288, 'maxLagMs': 6.314, 'decodeMs': 0.800000011920929, 'maxDecodeMs': 11.400000005960464, 'hardware': 'prefer-hardware'}
minimize, IPC loss, reconnect and close: black canvas, outstanding frames 0, subscriptions 0; idle source stopped
renderer console errors: 0 / page errors: 0 (including context teardown)
daemon exit 0
```

## 历史对照 · 同一高清流切换浮条的另一次采样

```text
steady {'width': 360, 'height': 640, 'ms': 8013.6, 'frames': 481, 'decodedFps': 60.023, 'paintedFps': 60.023, 'lagP95': 0.548, 'decodeP95': 0.8, 'drawGapP95': 17.3, 'draws': 481, 'rafGapP95': 17.1, 'rafObservationP95': 17.1, 'changedTicks': 480, 'callbacks': 480, 'glass': True, 'motion': True, 'dpr': 2, 'pet': True, 'activePets': 4}
steady {'width': 360, 'height': 640, 'ms': 8014.9, 'frames': 481, 'decodedFps': 60.013, 'paintedFps': 60.013, 'lagP95': 0.614, 'decodeP95': 0.8, 'drawGapP95': 17.2, 'draws': 481, 'rafGapP95': 17.1, 'rafObservationP95': 17.1, 'changedTicks': 481, 'callbacks': 481, 'glass': True, 'motion': True, 'dpr': 2, 'pet': True, 'activePets': 4}
steady {'width': 1080, 'height': 1920, 'ms': 8004.3, 'frames': 481, 'decodedFps': 60.093, 'paintedFps': 60.093, 'lagP95': 0.574, 'decodeP95': 0.9, 'drawGapP95': 17.3, 'draws': 481, 'rafGapP95': 17.1, 'rafObservationP95': 17.1, 'changedTicks': 465, 'callbacks': 480, 'glass': True, 'motion': True, 'dpr': 2, 'pet': True, 'activePets': 4}
steady {'width': 1080, 'height': 1920, 'ms': 8013, 'frames': 481, 'decodedFps': 60.027, 'paintedFps': 60.027, 'lagP95': 0.573, 'decodeP95': 1, 'drawGapP95': 17.3, 'draws': 481, 'rafGapP95': 17.1, 'rafObservationP95': 33.2, 'changedTicks': 451, 'callbacks': 480, 'glass': True, 'motion': False, 'dpr': 2, 'pet': False, 'activePets': 0}
steady {'width': 1080, 'height': 1920, 'ms': 8006, 'frames': 481, 'decodedFps': 60.08, 'paintedFps': 60.08, 'lagP95': 0.559, 'decodeP95': 1, 'drawGapP95': 17.6, 'draws': 481, 'rafGapP95': 17.1, 'rafObservationP95': 32.8, 'changedTicks': 455, 'callbacks': 481, 'glass': True, 'motion': True, 'dpr': 2, 'pet': True, 'activePets': 4}
steady {'width': 1080, 'height': 1920, 'ms': 8011.9, 'frames': 480, 'decodedFps': 59.911, 'paintedFps': 59.911, 'lagP95': 0.64, 'decodeP95': 1.1, 'drawGapP95': 17.4, 'draws': 480, 'rafGapP95': 17.1, 'rafObservationP95': 17.1, 'changedTicks': 472, 'callbacks': 473, 'glass': True, 'motion': True, 'dpr': 2, 'pet': True, 'activePets': 4}
```

## 历史对照 · Compact 输入延迟对照，离屏探针

```text
serve --demo --demo-motion --demo-count 4 / local IPC ready
Chromium 159.0.8154.113
compact tap feedback 1080 x 1920 DPR 2
loopback input HTTP ms {'n': 16, 'p50': 1.855, 'p95': 2.158}
tap medians {'lastDrawMs': 28.2, 'readbackMs': 1.1, 'reads': 1, 'draws': 2, 'lastDecodeMs': 0.8}
pointerup to changed demo pixel, ms {'n': 16, 'p50': 30.9, 'p95': 48.1, 'samples': [29.8, 30, 30, 30.2, 30.3, 30.6, 30.8, 30.9, 30.9, 31.3, 31.9, 46.4, 47.1, 47.8, 47.9, 48.1]}
compact tap feedback 360 x 640 DPR 2
loopback input HTTP ms {'n': 16, 'p50': 1.974, 'p95': 2.505}
tap medians {'lastDrawMs': 26.8, 'readbackMs': 1.1, 'reads': 1, 'draws': 2, 'lastDecodeMs': 0.8}
pointerup to changed demo pixel, ms {'n': 16, 'p50': 30.6, 'p95': 31.4, 'samples': [29.9, 30, 30.3, 30.3, 30.5, 30.5, 30.5, 30.6, 30.7, 30.8, 30.9, 30.9, 31, 31, 31, 31.4]}
compact tap feedback 1080 x 1920 DPR 2
loopback input HTTP ms {'n': 16, 'p50': 1.948, 'p95': 2.194}
tap medians {'lastDrawMs': 37.2, 'readbackMs': 2.8, 'reads': 2, 'draws': 3, 'lastDecodeMs': 0.8}
pointerup to changed demo pixel, ms {'n': 16, 'p50': 47.2, 'p95': 48.6, 'samples': [29.6, 30.2, 30.4, 30.5, 31, 31.3, 42.5, 47.2, 47.3, 47.6, 47.8, 48, 48.3, 48.3, 48.5, 48.6]}
Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
renderer console errors: 0 / page errors: 0 (including context teardown)
daemon exit 0
```

## 历史对照 · 测量方法对照，早期同步读取主画布

```text
serve --demo --demo-motion --demo-count 4 / local IPC ready
Chromium 159.0.8154.113
compact tap feedback 1080 x 1920 DPR 2
loopback input HTTP ms {'n': 16, 'p50': 2.044, 'p95': 2.425}
tap medians {'lastDrawMs': 43, 'readbackMs': 31.6, 'reads': 3, 'draws': 3, 'lastDecodeMs': 1.3}
pointerup to changed demo pixel, ms {'n': 16, 'p50': 60.7, 'p95': 92.3, 'samples': [48.4, 57.5, 58.4, 58.4, 59.4, 60.3, 60.4, 60.7, 61, 62.5, 63.3, 75.6, 75.9, 76.3, 82.6, 92.3]}
compact tap feedback 360 x 640 DPR 2
loopback input HTTP ms {'n': 16, 'p50': 2.022, 'p95': 2.229}
tap medians {'lastDrawMs': 22.2, 'readbackMs': 4.9, 'reads': 2, 'draws': 2, 'lastDecodeMs': 0.8}
pointerup to changed demo pixel, ms {'n': 16, 'p50': 31.9, 'p95': 32.5, 'samples': [28.8, 30.2, 30.8, 31, 31.3, 31.5, 31.7, 31.9, 31.9, 31.9, 31.9, 32, 32.3, 32.4, 32.4, 32.5]}
compact tap feedback 1080 x 1920 DPR 2
loopback input HTTP ms {'n': 16, 'p50': 2.31, 'p95': 4.754}
tap medians {'lastDrawMs': 57.6, 'readbackMs': 0.2, 'reads': 4, 'draws': 2, 'lastDecodeMs': 1}
pointerup to changed demo pixel, ms {'n': 16, 'p50': 58.9, 'p95': 66.9, 'samples': [44.5, 50.8, 51.2, 51.7, 52.3, 57, 58.3, 58.9, 61.6, 62, 63, 63.4, 64.2, 64.5, 64.7, 66.9]}
Media {'kVideoDecoderName': 'D3D11VideoDecoder', 'kIsPlatformVideoDecoder': 'true'}
renderer console errors: 0 / page errors: 0 (including context teardown)
daemon exit 0
```

## 离线视频、独立 WebCodecs 示例与控制回环

```text
studio-0.h264 264080 fd6a07d07175162683020c2188e8c29b6e6667bb1e69c6167a897e930bd31553 360x640, 180 frames, 0 B frames, 0 decoder backlog
studio-0.h265 319768 e5320d0be7ad83523e88e61db73fc1cffbfd7bc2e3024cc2164b90a7f3d4b59c 360x640, 180 frames, 0 B frames, 0 decoder backlog
studio-1.h264 260967 8afd400a3f3ddb7f8b4a6e3d003ac40ea07e46a76feb17442c786718c674bf85 360x640, 180 frames, 0 B frames, 0 decoder backlog
studio-1.h265 321434 a4fd424bc1a57c9ee6b6710e77c402d33dfd7a672c0ba2f26f2722c30bcfa7b3 360x640, 180 frames, 0 B frames, 0 decoder backlog
detail-0.h264 896801 185a129f43943083d840fc0ce9de63a4b49dc54bc1cdb3e27419085ff8a9fbb6 1080x1920, 180 frames, 0 B frames, 0 decoder backlog
detail-0.h265 950586 f045c81f8c2380d24b79c53eaaeb997b9ae0e46b15319e80fd9c2a53a8ca3894 1080x1920, 180 frames, 0 B frames, 0 decoder backlog
detail-1.h264 919814 a7c3b566b5a39d528fe4818656e5bc188bcb3445f55c769cb34302bb65df9942 1080x1920, 180 frames, 0 B frames, 0 decoder backlog
detail-1.h265 953107 781045e65399186d4bdc05f5f14b4d5a6ef57cb77ced69fdb4310ec564f842cc 1080x1920, 180 frames, 0 B frames, 0 decoder backlog
Chromium engine 159.0.8154.113
h264 avc1.42C01F: 360x640 pixel change, PTS, ACK, resync, geometry OK
h264 / 60 fps synthetic loopback: 121 AUs, 121 decoded, 121 painted, 0 transport drops, 2.001s paced input, final PTS reached
h264 / 120 fps synthetic loopback: 121 AUs, 121 decoded, 62 painted, 0 transport drops, 1.001s paced input, final PTS reached
h265 hev1.1.6.L90.90: 360x640 pixel change, PTS, ACK, resync, geometry OK
h265 / 60 fps synthetic loopback: 121 AUs, 121 decoded, 121 painted, 0 transport drops, 2.001s paced input, final PTS reached
h265 / 120 fps synthetic loopback: 121 AUs, 121 decoded, 62 painted, 0 transport drops, 1.001s paced input, final PTS reached
Audit: 10 rows, 1 denied, no scripts or overflow on 1280px / 390px page
HTTP + synthetic UiAutomation + scrcpy socketpair, 300 ordered inputs, p50=1.934 ms, p95=2.506 ms, p99=2.751 ms, NWV1 packets=31, dropped=0, disconnect=CANCEL
....................
20 passed in 2.26s
```

## Companion APK 与手机标志

```text
Temporary APK signature verified (v3)
AAPT2: icon + roundIcon -> mipmap/ic_launcher, adaptive layers verified
Verified NaiWa-Companion-unsigned.apk (333105 bytes)
SHA-256 fc39271fa4a42c401135bf6a8052a4a8a4e7d4021c177e329ea126f988c1c979
Phone logo: 5 density variants + 5 adaptive foregrounds, all pixels verified
```

## 源码、依赖与七个只读参考库比对

```text
Source: 237 files, 148 tagged sources.
Desktop: 29 commands, NWV1, 0 protocol conflicts. 27 reviewed screenshots.
Bundle: 10 local files, owner logo, 4 pets and pearl SVG verified, no test bridge or desktop credentials.
Cargo x86_64-pc-windows-gnu: 222 package license expressions checked.
Owner artwork matches. Host identifiers and source serial patterns checked.
Wheel: 59 byte-exact source / license entries, 5 metadata files.
  ADBKeyBoard: 6 source files
  MaaMCP: 34 source files
  MaaFramework: 727 source files
  claudecodeui: 1036 source files
  midday: 2047 source files
  lobehub: 26066 source files
  react-bits: 2952 source files
Compared 18753 first-party windows against 32868 files (206542067 bytes). 0 matches.
PASS: 0 detected leaks, 0 conflicting license notices. Apache-2.0 / NOTICE OK.
```

## 最终文件、生产包、EXE 与 wheel

```text
Source: 237 files, 148 tagged sources.
Desktop: 29 commands, NWV1, 0 protocol conflicts. 27 reviewed screenshots.
Bundle: 10 local files, owner logo, 4 pets and pearl SVG verified, no test bridge or desktop credentials.
EXE: one RT_GROUP_ICON, 10/10 RT_ICON resources byte-identical.
EXE: no matching host identifiers, checkout paths or home paths.
Cargo x86_64-pc-windows-gnu: 222 package license expressions checked.
Owner artwork matches. Host identifiers and source serial patterns checked.
Wheel: 59 byte-exact source / license entries, 5 metadata files.
Reference-source comparison not requested. Supply --github and --ui to include it.
PASS: 0 detected leaks, 0 conflicting license notices. Apache-2.0 / NOTICE OK.
```

## Python wheel 的两次独立构建

```text
warning: build_py: byte-compiling is disabled, skipping.

warning: install_lib: byte-compiling is disabled, skipping.

Wheel: 59 byte-exact source / license entries, 5 metadata files.
Extracted wheel: 3 entry points, MCP handshake, 15 tools, both demo codecs, JPEG, close OK.
naiwa_phone-0.2.0-py3-none-any.whl (5016874 bytes)
SHA-256 4225a884c7de5382836b2e7729bfd3307727527cce7ad4f4d19d68563adb5eec
warning: build_py: byte-compiling is disabled, skipping.

warning: install_lib: byte-compiling is disabled, skipping.

Wheel: 59 byte-exact source / license entries, 5 metadata files.
Extracted wheel: 3 entry points, MCP handshake, 15 tools, both demo codecs, JPEG, close OK.
Repeat build: byte-for-byte identical.
naiwa_phone-0.2.0-py3-none-any.whl (5016874 bytes)
SHA-256 4225a884c7de5382836b2e7729bfd3307727527cce7ad4f4d19d68563adb5eec
```
