# NaiWa Companion

Companion 是可选的主屏通道。免安装的 USB、无线调试和独立显示器仍由 Android 引擎提供。Companion 适合已由本人配对、准备在同一可信局域网使用的设备。手机端不启动 ADB，也不会自动安装、开机自启、切换输入法或授予无障碍权限。

## 安装维护者签名版

USB 主屏的自定义输入需要 Companion 0.6.0。安装后由机主选择「NaiWa 电脑键盘」。先在项目的 GitHub Releases 中选择对应的桌面版本。提供签名版时，该版本会同时列出 `NaiWa-Companion-0.6.0.apk`、`NaiWa-Companion-0.6.0.signer-sha256.txt` 和 `SHA256SUMS.txt`。未配置发布签名的版本仍支持免安装 USB 投屏。源码里的 `NaiWa-Companion-unsigned.apk` 不能直接安装。

- **电脑安装**。若 Windows 包已附带签名版，按[从 Studio 一键安装](#从-studio-一键安装)连接 USB 主屏，在电脑点一次安装。也可将单独下载并核验过的 APK 放进 `%LOCALAPPDATA%`，保留原文件名。此处的同名文件优先，请先确认其签名来源。
- **手机安装**。在手机上下载该版 APK，或将核验后的原文件传到手机。在文件管理器中打开它，按系统提示仅为本次使用的来源允许安装，完成后可关闭该许可。

### 核对下载文件与签名

在下载目录中用 PowerShell 运行下列命令。`apksigner` 来自 [Android SDK Build Tools](https://developer.android.com/tools/apksigner)。

```powershell
$apk = 'NaiWa-Companion-0.6.0.apk'
Get-FileHash -Algorithm SHA256 -LiteralPath $apk
Get-Content -LiteralPath .\SHA256SUMS.txt
apksigner verify --verbose --print-certs $apk
Get-Content -LiteralPath .\NaiWa-Companion-0.6.0.signer-sha256.txt
```

文件 SHA-256 应与 `SHA256SUMS.txt` 的同名行一致。验签命令须成功，`Signer #1 certificate SHA-256 digest` 应与指纹文件和你从独立可信渠道取得的维护者指纹一致，比较时忽略大小写。首次安装前请向维护者确认指纹，单独依赖同一下载页上的两份文件无法验证发布者身份。证书指纹和 APK 文件摘要是两个不同的值。指纹不符时停止安装。

原位升级始终沿用同一包名和签名身份。维护者版与个人自签版一般不能互相覆盖。保留原来的签名渠道即可继续升级。若决定更换渠道，先确认已保存需要的数据，卸载旧应用会清除其配对资料，重新安装后需再次配对、授权。请勿为解决一次安装失败而直接卸载。

## 手机控制台

打开应用即可看到投屏、电脑键盘和无障碍操控三张卡片。

USB 主屏手动键入短 ASCII 文本时，桌面直接通过 scrcpy 发送按键。中文和混合文本优先使用标准编辑框的焦点凭据。没有可用节点时，临时助手核对 Companion 的 UID 和提供方身份，通过受 Android shell 权限保护的 Binder 通道，将内容交给本人已选中的「NaiWa 电脑键盘」。输入法核对当前会话、主屏和解锁状态，无需完整无障碍树。该路径不访问剪贴板，不提供给 Agent 或剧本。结果不明时不重发。

| 入口 | 点按后的操作 |
| --- | --- |
| 局域网投屏 | 首次点「先配对电脑」，用伴侣扫码并在两端确认。配对后点「开始加密投屏」，按 Android 提示确认通知和录屏。投屏期间同一位置切为「停止投屏与操控」，通知栏也能直接停止。 |
| 文件互传与授权 | 开始投屏后，点顶部「局域网投屏」卡片里的这个按钮，跳到「本次投屏共享目录」。继续下滑可见「单次文件共享」。跳转本身不会授权任何文件。 |
| 电脑键盘 | 未启用时点「启用 NaiWa 电脑键盘」进入系统键盘设置。启用后此按钮改为「切换输入法」，从系统列表选择 NaiWa。返回面板即可查看是否选中。 |
| 无障碍操控 | 点「开启无障碍权限」，在系统设置中选择「NaiWa · 已配对电脑操控」并确认。服务连接后按钮改为「管理无障碍权限」。 |

仅观看时无需启用键盘和无障碍。需要从已配对电脑操控时，开始投屏之前勾选本次操控并在系统中确认共享整个屏幕。每次投屏单独授权，停止后保留配对。目录与单次文件入口只在投屏期间显示。

### 局域网投屏排障

| 手机上看到的状态 | 下一步 |
| --- | --- |
| 尚未导入电脑证书 | 点「先配对电脑」，用 Companion 扫电脑上的邀请。相机不可用时可以手工交换证书，详见[配对和启动](#配对和启动)。私钥始终留在电脑。 |
| 电脑证书无效或已过期 | 检查是否误选了 `phone.crt`，并核对两端日期和时间。确认过期后再生成新电脑证书，导入并逐位核对指纹。 |
| 已导入电脑证书 | 还要把手机导出的 `phone.crt` 传回电脑，核对手机指纹并配置电脑端。手机无法替电脑确认这一步。 |
| 手机正在使用 VPN | 使用 USB，或在允许时断开手机 VPN，再按需重新勾选操控并确认投屏。 |
| 仅有移动数据或未获得局域网 IPv4 地址 | 手机和电脑都接入同一可信 Wi-Fi 或有线局域网。仅支持私网 IPv4，访客网络的设备隔离也可能阻止互连。 |
| 投屏停止，配对已保留 | 手机的默认网络切换、断开或监听地址改变时，会结束本次投屏并撤销共享。重新连好网络，地址变化时用原身份重新扫码，再由本人确认投屏。 |
| 已显示地址，但电脑画面黑屏 | Companion 控制台本身受保护。请切换到普通应用，确认电脑连接的是对应手机的主屏。 |

## 从源码构建

扫码版的离线构建还需要 [ZXing Core 3.5.3](https://repo.maven.apache.org/maven2/com/google/zxing/core/3.5.3/core-3.5.3.jar)。将环境变量 `ZXING_JAR` 指向已有 JAR，或传入 `--zxing`。构建会核验[来源和固定摘要](../THIRD-PARTY-NOTICES.md#companion-qr-reader)，用打包选中的类识别合成二维码。相机画面只在本机解码。

需要本机已有的 JDK、Android 平台 `android.jar`、R8/D8、AAPT2 和项目依赖 Pillow。构建工具不随项目分发。`companion/build.py` 只使用指定的本地文件。临时验签和本地签名需要 `apksig`。签名和签发电脑证书均需要 Python 的 `cryptography>=44`，版本要求见 [项目依赖](../pyproject.toml) 的 `companion` 选项。验证环境使用 JDK 21、API 31 平台类库、R8 9.6.3、AAPT2 8.6.1-11315950、apksig 8.6.1 和 Pillow 13.0.0。

在项目根目录使用 Python 3.11 或更高版本，将下列环境变量指向已有工具。`AAPT2` 可以指向可执行文件，或包含对应平台可执行文件的 Maven JAR。省去 `--apksig` 可以只构建和校验未签名包。

```powershell
python companion/build.py --android-jar $env:ANDROID_JAR --r8 $env:R8_JAR --aapt2 $env:AAPT2 --apksig $env:APKSIG_JAR
python companion/build.py --check --android-jar $env:ANDROID_JAR --r8 $env:R8_JAR --aapt2 $env:AAPT2 --apksig $env:APKSIG_JAR
python companion/sign.py --self-test --apksig $env:APKSIG_JAR
python -m pytest -q -W error tests/test_companion_qr.py tests/test_companion_icon.py tests/test_companion_sign.py tests/test_companion.py tests/test_studio_companion.py tests/test_studio_install.py tests/test_engine_folders.py tests/test_access_java.py
```

- 输出为 `companion/build/NaiWa-Companion-unsigned.apk` 及旁边的 `.sha256`。`--check` 验证摘要、ZIP 条目、资源对齐、DEX、主要组件和图标像素。复验时同时指定 `--android-jar`、`--r8`、`--aapt2` 会在临时目录重新构建包，解析二进制清单和自适应图层，并逐字节比较成品。0.6.0 未签名包包含[共享徽标](../brand/PRISM.md)，支持连续拖动和紧凑触控协议。文件大小为 685443 字节，SHA-256 为 `455900147cf38827d403ac93e13633a328deaf515f7d7554c5e1286043fe7a6b`。
- `build.py --apksig` 仅对临时副本验证 v3 签名能力，临时签名身份通过内存管道传递，验证后清理临时目录。发布版使用维护者签名，开发者也可自行签名。不要上传个人自签 APK、配对资料或签名材料。
- 包名 `io.naiwa.companion`，最低 API 29，目标 API 35。Android 14 以上的整屏请求使用公开 API，在旧平台类库上通过运行时查找调用。实机编码能力、整屏回调、各系统设置入口和厂商兼容性仍需设备验证。编译通过不代表 Android 10–17 全部已实测。

## 维护者发布签名

请使用独立的发布身份，离线保管并备份密钥库与口令。首次发布前，可在仓库外受保护的目录中运行 JDK 的下列命令。按提示输入高强度口令。使用项目名称作为公开证书主体，勿填个人信息。已有正式身份时继续使用原密钥库，不重复生成。

```powershell
keytool -genkeypair -storetype PKCS12 -keystore companion-release.p12 -alias companion -keyalg RSA -keysize 3072 -validity 10958 -dname "CN=NaiWa Companion Release"
keytool -list -v -storetype PKCS12 -keystore companion-release.p12 -alias companion
```

在受保护的发布作业中，仅为签名步骤注入这三项 [GitHub Actions Secrets](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets)。本机构建使用同名进程环境变量。不要把变量值粘贴到命令行、日志、项目文件或聊天中。

| 名称 | 内容 |
| --- | --- |
| `NAIWA_APK_KEYSTORE_B64` | 只含一个 RSA ≥ 3072 位签名身份和对应自签证书的加密 PKCS#12 文件，标准 Base64，单行。Base64 编码不能保护密钥。 |
| `NAIWA_APK_PASSWORD` | 密钥库口令，私钥与密钥库使用相同口令。 |
| `NAIWA_APK_CERT_SHA256` | 上述 `keytool` 输出中证书的 SHA-256，去掉冒号后为 64 个十六进制字符。发布后保留原值，另行公布供用户核验。 |

从项目根目录运行，要求 Python 3.11+、Pillow、`cryptography>=44` 和 JDK 21。选择尚无这两个同名文件的输出目录。

```powershell
python companion/release_sign.py --output-dir dist/phase3c/release
python companion/release_sign.py --verify --output-dir dist/phase3c/release
```

第一条命令先核验固定的未签名包。三项都为空时跳过签名，不生成 APK 或指纹文件，此时无需执行第二条命令。部分缺失、口令错误、证书指纹变化、原始包变更或同名输出已存在都会失败。签名步骤只在内存中解开密钥库，通过管道将密钥传给项目的签名检查程序。签名后核对 v3 签名、证书及包内每个条目，输出 `NaiWa-Companion-0.6.0.apk` 和 `NaiWa-Companion-0.6.0.signer-sha256.txt`。第二条命令可在清除全部签名环境变量后独立离线复核。

首次签名时自动从 Google Maven 下载 [apksig 8.6.1](https://dl.google.com/dl/android/maven2/com/android/tools/build/apksig/8.6.1/apksig-8.6.1.jar.sha256)，核对 SHA-256 `c070ed1394629d74641aa0906f60b2ffa1ee77e6366a1f93437f59717b1aeb89` 后缓存在 `dist/phase3c/tools/apksig-8.6.1.jar`。离线签名与验签均可另加 `--apksig $env:APKSIG_JAR` 指定已下载的同版 JAR，仍会校验摘要。运行 `python -m pytest -q tests/test_release_sign.py` 时，具备该缓存或已配置此 JAR 环境变量即可用一次性身份验证完整流程，不读取维护者密钥。

## 本人离线签名

首次在交互式 PowerShell 中运行下列命令。只使用已核验来源的本机 JDK 和 `apksig`，并选择只有本人可读写、未同步到云端的本地目录。下方命令只生成文件，未调用手机。首次创建时输入并确认单独的签名口令，长度为 16 至 1023 个 UTF-8 字节。

```powershell
$identity = Join-Path $env:LOCALAPPDATA 'NaiWa-Companion-Signer'
$signed = Join-Path $env:LOCALAPPDATA 'NaiWa-Companion-0.6.0.apk'
python companion/sign.py --apksig $env:APKSIG_JAR --identity $identity --output $signed --create
```

脚本拒绝项目内路径、链接、UNC 路径和已有输出。它先核对未签名包，创建 RSA-3072 签名身份，使用加密 PKCS#8 保存 `signing.key`，证书为 `signing.crt`。签名进程只从标准输入管道取得私钥，签署后核对 APK v3 签名和签名证书，成功才发布到新文件。终端只需核对签名证书与成品的 SHA-256。签名输出目录需支持硬链接。签名材料与下文 TLS 配对身份各自独立。

妥善离线备份签名身份和口令。升级时保留 `$identity`，选用新输出文件名并去掉 `--create`。已安装其他签名版本时，需要保留原签名身份才能原位升级，详见 [Android 应用签名](https://developer.android.com/studio/publish/app-signing)。仅验证脚本可用 `--self-test`，在仓外临时目录测试首次签名、同身份升级和错误口令拒绝，结束后清理。勿把私钥、已签名包或配对目录放进仓库。

## 从 Studio 一键安装

1. 保留 Windows 包随附的维护者签名版，或把已核验的发布版或个人自签版放在 `%LOCALAPPDATA%\NaiWa-Companion-0.6.0.apk`。电脑端优先使用该路径下的文件，文件不存在时才查找随附版本。
2. USB 连接手机，确认调试许可。在 Studio 中连接这台手机的主屏，结束占用该设备的 Agent 任务。打开连接面板，点击安装 Companion。若手机系统另有安装确认，请在手机完成。
3. 收到成功回执后，在手机应用列表打开「NaiWa 伴侣」。系统键盘、无障碍、证书配对和录屏仍由机主决定。若等待超时或未收到成功回执，先看手机上安装是否已完成，再检查厂商 USB 安装设置和旧版本签名。应用不会自动重试、卸载旧版或降级。

该入口只供本地桌面使用。未签名包、其他版内容、路径替换、模拟器、无线连接和副窗均不接受。推送前核对当前机身、原有 ADB 传输编号以及包内全部条目的 SHA-256 汇总，再将已检查的同一份字节流交给 Android 包管理器。维护者和个人签名工具均使用 apksig 验证，安装时由 Android 验证签名和升级身份。MCP 不提供安装工具。

## 启动图标

Companion 0.6.0（`versionCode=7`）的普通和圆形启动入口共用 `@mipmap/ic_launcher` 和名称「NaiWa 伴侣」。图源为项目所有者提供的 [phone_logo.png](../brand/phone_logo.png)。从 mdpi 到 xxxhdpi，传统图标边长分别为 48、72、96、144、192 像素。自适应图标将原图缩放至边长 74、112、148、222、296 像素，居中放入边长 108、162、216、324、432 像素的透明画布。前景目标宽度为画布的 68.75%，两侧留白按像素取整。系统应用启动器蒙版，背景色保留为 `#D0E8E8`。手机投屏通知的小图标独立保留。

[启动图标测试](../tests/test_companion_icon.py) 核对原图摘要、透明留白及圆形安全区。构建验收从 APK 中解出全部十张 PNG，比对尺寸和每个 RGBA 像素，并核对 `android:icon`、`android:roundIcon` 和图层的编译后引用。0.3.0 已通过临时 v3 签名、签名证书和签名前后包内文件一致性校验。未安装到手机，厂商桌面实际显示效果仍待实机核对。

## 配对和启动

### 在 Studio 完成配对

在真机模式打开「无线配对 → Companion」。电脑和手机需连到同一可信局域网。普通 USB 与无线调试镜像请先断开。

1. **生成电脑证书**。给设备起一个中性别名，如 `phone-1` 或 `tablet-2`，编号为 1 至 999。输入并确认专用口令，长度为 16 至 128 个 UTF-8 字节。电脑只保存加密的 PKCS#8 私钥。口令通过一次性公钥加密后送入本机服务，向导不会写入口令文件或环境变量。
2. **生成 Companion 码**。选择手机可达的 Wi-Fi 或以太网。虚拟接口需要手动选择。邀请只在当前网卡监听 90 秒，直接连接，不依赖组播或 HTTP 代理。在手机「配对电脑」点「扫电脑上的 Companion 码」，此时才需要相机权限。请勿使用 Android 系统的无线调试扫码器。
3. **核对并确认**。两端应显示同一个六位核对码和本次身份标识。双方都点确认后，电脑用长期证书回连手机临时验证端口。核对码不同、他人先扫、换网、超时或回程走错接口时，取消并重新生成。请勿保存或分享二维码。
4. **授权录屏**。收到双方提交回执后，手机点「开始加密投屏」，按系统提示授权。默认仅观看，操控另需本次勾选、无障碍和共享整个屏幕。电脑点「连接加密主屏」。手机收到电脑对首帧的确认后才显示投屏中。

**重新连接与恢复**。电脑配对草稿保留 15 分钟。下次使用原别名和口令解锁，选择「使用已核验的配对」。若 DHCP 改变地址，使用原身份重新扫码，不能仅靠地址更换证书。出现「待完成」时，在同一网络先点手机「恢复双向回执」，再点电脑的恢复按钮。重试仅使用上次固定的证书和事务，不会恢复录屏、操作或重用旧码。无法恢复时，两端各自取消暂存，再重新核对。旧连接被占用时请先断开旧镜像。更换电脑或手机时，需明确解除旧配对并用新编号重新配对。离线解除只影响本端。

**手工证书**。拒绝相机或没有扫码入口时，可使用 USB，或展开手工交换证书。只传公开的 desktop.crt 和 phone.crt，分别核对完整 SHA-256，在电脑填写手机投屏页显示的私网地址和端口并保存。手工导入仅表示证书已导入。网络隔离、仅 IPv6 或防火墙拦截时，手工交换无法建立连接。

### 命令行方式

1. 在只允许本机用户访问的目录下创建一个新的配对文件夹。不要放在项目或云同步目录。以下 PowerShell 示例使用独立的 `secure-lab` 别名。请在交互终端输入并确认口令，长度为 16 至 1023 个 UTF-8 字节。使用多台设备时，建议每台配发独立的电脑证书。将各手机公开证书、对应电脑证书与加密私钥分别命名，集中放在同一份配置旁。

   ```powershell
   $pairDir = Join-Path $env:LOCALAPPDATA 'NaiWa-Companion-Lab'
   python -m naiwa.companion issue $pairDir
   ```

2. 在已获许可的本地文件通道中，仅把 `desktop.crt` 公开证书传到这台手机。`desktop.key` 是加密的 PKCS#8 私钥，始终留在电脑。手机应用内点「选择电脑公开证书」，比对手机和上一步终端显示的完整 SHA-256 指纹，一致后再确认。更换配对须先停止投屏。
3. 手机端点「导出手机公开证书」，只把 `phone.crt` 传回上述电脑目录。手机私钥由 AndroidKeyStore 本机生成，应用不导出。核对下列命令的输出与手机显示的完整手机证书指纹。若不一致，停止配对。

   ```powershell
   python -m naiwa.companion fingerprint (Join-Path $pairDir 'phone.crt')
   ```

4. 手机默认仅观看。需要远程输入时，先由本人打开无障碍设置并授权，返回应用勾选「允许已配对电脑本次读取界面、点击及输入」，再点「开始加密投屏」。Android 13 及以上首次授权时，允许通知后会自动进入系统录屏确认。需要操控时请本人确认共享整个屏幕。需要键盘直写时，由本人在系统键盘设置启用并在目标输入框手动选择「NaiWa 电脑键盘」。投屏后请手动离开设置和配对页。应用自身窗口受保护。

   如果通知或录屏未获授权，或确认过程中页面重建导致本次选择失效，应用会停止这次启动并显示原因。先检查系统通知开关，若已有「加密投屏」通知类别也请开启。再核对无障碍和本次操控选择，重新点「开始加密投屏」。上次勾选不会保留，旧的系统授权结果不会启动投屏。
5. 在 `$pairDir` 下创建 `config.json`，保存为无 BOM 的 UTF-8。把下方回环占位地址换成手机投屏页显示的局域网 IPv4 地址。证书与密钥文件只接受同目录内的单一文件名。`devices` 最多 16 项，别名及手机证书不得重复。使用中性别名，以小写英文字母开头，其余可用小写字母、数字、下划线和短横线，总长最多 40 个字符。省略序列号、姓名和真实主机名。

   ```json
   {
     "devices": [
       {
         "device": "secure-lab",
         "host": "127.0.0.1",
         "port": 42961,
         "client_cert": "desktop.crt",
         "client_key": "desktop.key",
         "phone_cert": "phone.crt",
         "key_env": "NAIWA_KEY_LAB"
       }
     ]
   }
   ```

6. 在专用终端中临时提供密钥口令。不要把口令写入 MCP 配置、命令行或日志。先完成桌面 release 构建，再从项目根目录启动增强通道，避免访问 ADB。若只使用命令行，可将下方启动语句换成 `python -m naiwa serve --companion $config --companion-only --console`。同一设备只启动一个守护进程。

   ```powershell
   $config = Join-Path $pairDir 'config.json'
   $secret = Read-Host 'Desktop key passphrase' -AsSecureString
   try {
       $env:NAIWA_KEY_LAB = [System.Net.NetworkCredential]::new('', $secret).Password
       .\desktop\launch.ps1 -Release -NoBuild -Real -CompanionOnly -Companion $config
   } finally {
       Remove-Item -LiteralPath Env:\NAIWA_KEY_LAB -ErrorAction SilentlyContinue
       $secret.Dispose()
   }
   ```

7. 打开桌面抽屉的「连接」，点「发现设备」，选择对应别名、双向 TLS 和「手机主屏」，点「连接主屏」。若要同时用 MCP，客户端以 `naiwa-phone stdio` 连接此守护进程。先调用 `phone_list_devices`，再对所选别名调用 `phone_checkup` 和 `phone_connect`。这两个调用都应明确传入 `{"device":"secure-lab","route":"secure","virtual":false}`。默认独立显示器请求会被拒绝。只读投屏可在已授权的人工端观看，Agent 在未单独授权操控时只能看到保护状态。
8. 手机通知或应用内「停止投屏与操控」结束整个会话。熄屏、系统撤销录屏或服务退出也会撤销访问。`phone_close` 仅释放当前 Agent 的租约。桌面「断开镜像」只退出此窗。已配对的电脑即使只读，也可以在主窗连接抽屉核对设备后选择「停止无线」，请求手机结束本轮分享和监听。只有当前双向 TLS 会话和对应租约可用。旧版手机端可能拒绝，未获确认请在手机核对。配对仍保留。彻底撤销信任时，在手机端停止投屏并选择「解除配对并轮换手机证书」，电脑端停用对应配置。两端证书默认有效期为 730 天。

手机 TLS 私钥只保存在 AndroidKeyStore。为支持 TLS 提供器先计算摘要再请求签名，密钥按 [Android KeyGenParameterSpec 要求](https://developer.android.com/reference/android/security/keystore/KeyGenParameterSpec.Builder#setDigests(java.lang.String...)) 授权 `DIGEST_NONE`、`SHA-256`、`SHA-384`。若旧版证书缺少相应授权或已过期，应用会提示本人解除配对，再重新导出并核对两端公开证书。升级不会静默替换手机身份。

## 确认操控状态

首次投屏默认只读。Android 14 及以上的整屏尺寸回调可能要等电脑连上主屏才到达。若连接前体检尚未确认操控权限，先连接主屏，再关闭手机端的文件选择器，切到普通应用重新体检。若启动时没有勾选本次操控，需在手机停止投屏、授权无障碍、勾选本次操控，再重新开始加密投屏。

桌面读取最近一次通过双向 TLS 验证的状态，不为刷新提示额外轮询手机。手机明确报告无法操控时，桌面暂停输入。即使显示可操控，每次操作仍须校验当前画面、目标和一次性凭据。允许操控不会自动开放文件，选择共享目录也不会允许操控。

| `capabilities.control` | 如何处理 |
| --- | --- |
| `available` | 最近一次设备发现、连接、保活、体检、机主输入、完整安全快照或应用清单已确认操控能力。仍须在普通输入框单独核实电脑键盘。 |
| `blocked` | 手机报告当前不能操控。核对本次授权、无障碍和投影范围，再重新体检。 |
| `unknown` | 尚未收到有效确认、遇到受保护画面或连接已变化。先在普通页面重新体检。 |

## 加密投屏中的鼠标和键盘

默认在松开鼠标后发送点击或直线滑动。连接支持连续手势的 Companion 后，在「快捷键与手势」（Alt + K）打开「实时拖动（试验）」，再回到投屏画面。切换投屏或断线后需要重新打开。旧版 Companion 和 USB 不显示此开关。

开启后，按住左键移动超过点击容差，手机就开始沿轨迹拖动。一次只发送一个片段，手机处理期间保留最近的移动和最终抬手。轻点和原地长按仍在松开后判定。连续拖动会增加控制流量。网络停顿时，中间的移动会合并，绕圈或转弯可能缺段。请先在空白画布上试用，避免在会提交操作的目标上测试。手势最长约 5 秒。取消、失焦或断开时，手机会尝试在最后一个已发送的位置抬手，应用可能据此完成拖放。

支持连续手势的手机还会报告点击和滑动是否完成。桌面在松开后派发短按。按住不足 150 毫秒时，支持完成回执的加密主屏使用 10 毫秒触屏时长，较长的按压仍按实际时长发送。滚轮在同一位置按方向合并相邻增量，Alt 加滚轮仍可快速滑动。若键盘队列已满，桌面会提醒核对已输入的内容。请重新点按输入框，再继续键入或按回车。

## 电脑键盘中文直输

1. 在 Companion 的「电脑键盘」区先点「启用 NaiWa 电脑键盘」，由本人在系统中启用，再回到同一按钮点「切换输入法」。在已获本次操控授权的主屏打开空白测试便笺，点按普通输入框。看到深色输入条后可在桌面再次体检，查看 Unicode 一栏。体检只查询状态。
2. 在电脑中文输入法完成选词，如 `奶蛙你好🙂`。组合候选只显示在电脑。手机通过当前可见的输入法向同一个前台应用执行一次 `commitText`。测试中间插入、选区替换、`Ctrl+A` 和 `Shift+Enter`。用手机端实际文本核对未重复写入、未拆分表情。需要退出时轻触深色输入条，切回原键盘。
3. 在无线主屏上，手势和导航键由已授权的无障碍服务直接派发。手动键入优先使用当前可见的「NaiWa 电脑键盘」，不依赖页面层级。未切换输入法时，普通文本可使用系统当前焦点的整值写入。对 XWeb 等没有标准编辑节点的视图和需要保留既有密码的输入框，请使用电脑键盘。快捷键依赖当前输入连接，应用可能不支持全部快捷键。
4. 机主输入成功回执表示指令已派发。手机端读回受限时，请查看实际输入结果。未收到回执时不自动改道、不重发。Agent 文本仍需单次焦点凭据和同一编辑框的读回校验，密码框和 PIN 输入始终拦截。

### 微信按 Enter 发送

在手机微信打开「我 → 设置 → 聊天」，关闭「使用独立的发送按钮」。如果该选项下方写着「开启后，键盘上的发送按钮会被替换成换行」，就是这个开关。设置同时影响手机键盘。要恢复原来的独立发送按钮，再打开它。

使用「NaiWa 电脑键盘」时，中文选词先确认候选，再按一次 Enter。桌面只转发首次按下，长按不会连发。需要换行时按 Shift + Enter。应用决定如何处理回车，桌面不会按坐标补点发送。

## 本次投屏共享目录

可访问的上限为内部存储的 `/sdcard/Download`、`/sdcard/Pictures`、`/sdcard/DCIM`、`/sdcard/Documents` 和已授权的子目录。只有本人通过手机界面授予的子集才可用。文件操作独立于 Agent，MCP 无目录浏览与文件传输接口。

1. 投屏启动后，在手机点「选择授权目录」，通过 [系统文档选择器](https://developer.android.com/training/data-storage/shared/documents-files) 选一个需要共享的目录。最多同时授权八个，手机应用列出每个授权范围。仅选子目录时，上级页仅列出通向该子目录的入口。授权选择期间暂停远端输入。应用只接受系统外部存储提供器的本机 `primary:` 文档树，拒绝云端、其他卷、虚拟文档及路径别名。没有全盘管理权限或永久目录授权。
2. [Android 11 起系统限制选择整个 Download](https://developer.android.com/about/versions/11/privacy/storage#document-access-restrictions)。可选其下的测试子目录。若要直接向 Download 根目录拖入文件，在手机额外点「允许本应用的下载项互传」并确认。此模式通过 [MediaStore.Downloads](https://developer.android.com/training/data-storage/shared/media) 仅列出及取回当前应用在下载根目录创建的文件。其他应用的下载项可以通过「选择发往电脑的文件」逐个授权。
3. 桌面抽屉打开「文件」，选择与授权一致的目录或子目录。把电脑文件拖入抽屉，或点「发送」。直接拖到镜像画面会尝试发送到 Download 根目录，仅授权子目录时请在抽屉内打开该子目录。取回时按住文件名向外拖，等准备完成后在电脑目标文件夹松开。单击不会下载，松手过早不会在稍后自动拖出。外拖会为副本附加独立编号，保留原名可用另存。大文件也可以点文件右侧的「另存」。单文件范围 1 字节到 256 MiB，每次最多列出 4096 项，目录过大时请选择更小的子目录。重名时保留原件并使用新名称。接收方复核 SHA-256 后才确认完成。断线或未收到确认时先刷新接收端，勿直接重试。
4. 点「撤销目录和待用文件授权」使现有目录与尚未使用的单文件授权失效。停止投屏、锁屏或服务结束也会终止访问。重新启动投屏需再次授权。USB 免安装路径和目录协议见 [Android 引擎](ENGINE.md)。

## 人工单文件共享

仅供本地人机界面使用，没有对应的 MCP 工具。每次传输需要手机端独立授权一次，有效 90 秒，允许大小为 1 字节到 32 MiB。手机选文件时优先从系统文档选择器的「内部存储」进入上述四个目录。「最近」或「下载」快捷入口可能返回其他提供器的文档，届时应用会拒绝授权。

桌面抽屉进入「文件」，展开「单次文件授权」。手机允许传入后，在桌面点「发送文件」。手机选好待发送文件后，在桌面点「取回文件」，也可以点「准备拖出单个文件」，在 60 秒内按住拖到电脑。单次授权的拖出副本使用通用 `.bin` 名称。使用下列命令行方式时，请在另一可信终端按上面的方法设置并及时清除同一个口令变量。

- 电脑到手机先点「允许电脑传入一个文件」，然后运行 `python -m naiwa.companion push $config secure-lab $sourceFile`。只传单一安全文件名。先在已取消目录链接的临时文件内校验长度和 SHA-256，再写入本应用新建的 MediaStore 待发布项。回读验证后才发布到系统下载目录的 `NaiWa` 子目录。重名处理由系统决定。断线、摘要不符或写入失败均不自动重试。下次接收前仅清理已登记、仍处于待发布状态且属于本应用的记录。
- 手机到电脑先点「选择发往电脑的文件」，然后运行 `python -m naiwa.companion pull $config secure-lab $newFile`。手机端仅读取本人通过系统选择器指定的单个本地文件。电脑校验后用同目录硬链接发布到新文件名，已有目标不会被覆盖。目标文件系统需支持硬链接。
- 单文件模式不打开目录权限。选取范围同样限制在内部存储的四个允许目录及其子目录。传输响应丢失时应先在接收端核对，避免重复传输。

## 通道边界

手机仅在用户启动的前台投屏会话中监听当前 Wi-Fi 或以太网的私有 IPv4 地址和 TCP 端口 `42961`。电脑仅联系配置中的地址，不扫描网段。两端要求 TLS 1.3，分别以对方公开证书为信任锚并核对叶证书。地址变更后可更新本地地址再重启守护进程，身份仍以已核对的证书为准。

控制和视频使用独立的双向 TLS 连接。下表是 Companion 内部协议，桌面 WebSocket 使用 [主架构契约](ARCHITECTURE.md)。

| 数据 | 格式与约束 |
| --- | --- |
| JSON 控制 | 4 字节大端正整数长度加 UTF-8 JSON。请求上限 64 KiB，响应上限 2 MiB。`v=1`，每连接 `seq` 从 1 递增，响应回显同一序号。 |
| 连接 | `info` 不获取画面。`open` 选择 `profile`、`codec`、`fps`，返回主屏逻辑尺寸、编码尺寸及随机租约。第二条连接通过 `video` 绑定该租约，仅允许一个视频消费者。 |
| 视频 | 每包是大端 `>BQI` 的 13 字节头和负载，依次为类型、微秒 PTS、字节数。类型 0 为依赖帧，1 为关键帧，2 为编码配置，3 为空心跳。负载上限 8 MiB。硬件编码器请求零 B 帧。拥堵时丢弃失效的整组依赖帧，等待新关键帧。 |
| 机主操作 | `manual` 只接受机主已授权的本次完整投屏和对应的控制连接。每次操作都会作废既有 Agent 凭据。 |
| 手势扩展 | `open` 的 `touch: true` 表示支持续接，操控授权仍独立核验。仅机主 `manual` 可使用 `touch`，同一租约只接受一个触点。首段 `down` 包含起点和首个移动点，后续 `move`、`up` 或 `cancel` 绑定同一触点 ID。独立点击和滑动可用 `finish: true` 请求 `completed`。回执不代表目标应用已完成操作。失败或超时不重放。 |
| Agent 操作 | `snapshot` 返回主屏逻辑坐标。仅完整、安全的树可签发 5 秒单次凭据。`act` 会重读界面并核对指纹、焦点、代次与遮挡区。电脑侧仅同一工作线程可消费凭据。`wait` 通过无障碍事件唤醒。`packages` 只枚举有启动入口的应用。`applications` 由系统包管理器读取本地语言应用名，搜索留在电脑端。`idr` 请求刷新，`ping` 维持空闲控制连接。 |
| 紧凑手势 | `open` 同时返回 `touch: true` 和整数 `pointer_v: 1` 时，桌面在原控制连接上改用下述格式发送机主滑动和连续拖动。未协商时继续使用 JSON。点击、Agent、键盘和其他命令仍走 JSON。 |
| 文件 | `put` 和 `get` 使用单独的 TLS 连接。`put` 先获得 `ready`，再按声明长度发送原始字节，待手机回读确认。`get` 先返回长度与 SHA-256，再返回原始字节。 |
| 目录 | `directory` 通过第三条独立双向 TLS 连接绑定当前主屏视频租约。验证通过后只接受一次 `NWF1` 请求。手机复核前台状态、当前租约和授权版本，拒绝并发传输。 |

紧凑手势和 JSON 共用递增序号。4 字节有符号大端负数 `-seq` 后接 1 字节类型。下表字段按顺序发送，坐标和毫秒均为无符号大端 16 位整数。租约为原 16 字节值。续接只接受本连接当前触点成功按下时的 4 字节大端正序号，不与 JSON 触点混用。

| 类型 | 类型字节之后的内容 | 请求字节数 |
| --- | --- | ---: |
| 1 点击（手机端兼容，当前桌面不发送） | 租约、x、y、毫秒 | 27 |
| 2 滑动 | 租约、x、y、x2、y2、毫秒 | 31 |
| 3 按下 | 租约、x、y、x2、y2、1 字节 ID 长度、8 到 64 字节 ASCII 触点 ID | 38 到 94 |
| 4 移动、5 抬手 | 按下序号、x、y | 13 |
| 6 取消 | 按下序号 | 9 |

每次请求等 5 字节回执，前 4 字节回显 `-seq`，最后 1 字节为 1 表示成功，为 0 表示拒绝。点击、滑动等待系统完成回调。未知帧、断流或无法核对的回执导致连接关闭，不退回 JSON 重发。字节数不含 TLS 和网络报头。

Android 14 及以上，操控会话明确请求 `MediaProjectionConfig.createConfigForDefaultDisplay()`，还须等待整屏尺寸回调。单应用录屏即使恰好与整屏同尺寸，也不会由只读升级为可控。显示器旋转、尺寸或密度变化会终止旧租约并撤销旧操作依据。重新连接时沿用用户尚未撤销的前台录屏授权，调整原虚拟显示器并绑定新编码表面。操控位置由视频像素中心换算到手机逻辑像素。

手机端要求本人授权本次整屏操控。机主手势、导航和输入不要求完整控件树。Agent 和剧本仍须逐次核验页面。密码框和支付 PIN 不提供操作凭据，其他受保护动作由本人单次批准。原始视频只发给人工端。详见[安全策略](SAFETY.md)。

H.264 清晰档长边上限 1920、请求码率 7.5 Mbps，均衡档长边上限 1600、请求码率 6 Mbps。视频帧率沿用电脑端选择。H.265 保留原档位，实际尺寸和码率受手机硬件编码器约束。

## 离线验证范围

`tests/test_companion.py` 使用临时加密身份和本机回环，覆盖 Python 到真实 JVM JSSE 的互认、错证拒绝、帧队列、同尺寸单应用只读约束、两种编码的合成数据、半像素映射、stdio 转发器经 Streamable HTTP 到双向 TLS 的调用、Gateway 写入及接管、隐私投影、重连后旧会话失效、断线不重放、单文件校验与拒绝覆盖。JSSE 回环使用无扩展的手机样式自签证书，走两端真实 TLS 和 `NWF1` 实现，以内存目录代替 Android 存储。`tests/test_studio_companion.py` 经临时 TLS 服务校验中文提交、快捷键、真实标签投影、文件授权与撤销。JVM 单独校验中文、表情和 UTF-16 选区边界。

下一轮华为真机复验时，先关闭 USB 免安装会话，再以 Companion 单独启动，依次核对证书、获准投屏、深色键盘条、中文选词、四个根目录的授权范围、重名和撤销。用同一无敏感测试样本双向传输并对比两份摘要。最后停止投屏，确认桌面失去镜像、旧授权不可用。AndroidKeyStore、MediaCodec、MediaProjection、无障碍、IME、系统文件选择器和 MediaStore 均待实机验证。本轮没有安装 APK 或连接实体手机。
