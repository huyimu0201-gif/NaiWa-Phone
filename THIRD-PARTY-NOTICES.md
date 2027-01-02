# Third-party notices for NaiWa Phone 0.6.0

The project is licensed under Apache-2.0. Existing acknowledgements, runtime dependencies and external Android server details remain in [NOTICE](NOTICE) and the [reference inventory](docs/UPSTREAM_SYNTHESIS.md).

Phase 3A uses original implementations. The following projects informed interface design and failure handling. No source snippets, binaries, artwork or bundled SDKs from these checkouts were incorporated or redistributed. The revision column records the local shallow clone used for review. The repository links lead to their respective upstream terms.

| Project | Revision | License | Design reference |
| --- | --- | --- | --- |
| [Aenvo/MuseLink](https://github.com/Aenvo/MuseLink) | e2a7570 | MIT | Client and task separation |
| [catbreast/muse-android-shell](https://github.com/catbreast/muse-android-shell) | 7123937 | MIT | Android control receipts, stop and audit |
| [catbreast/droidstage](https://github.com/catbreast/droidstage) | 0df7d26 | MIT | Display isolation |
| [filmpain/Meta-Muse-MCP-Bridge](https://github.com/filmpain/Meta-Muse-MCP-Bridge) | 2ab76a9 | MIT | Authenticated loopback origin |
| [mobiusbagel/muse-desktop](https://github.com/mobiusbagel/muse-desktop) | a36bb40 | MIT | Permission boundaries and relay |
| [rody8708/zendrhax-link](https://github.com/rody8708/zendrhax-link) | 233d75e | Apache-2.0 | Documentation and notices only, sparse checkout |
| [darek225/muse-pc-app](https://github.com/darek225/muse-pc-app) | e83f669 | MIT | Pause and revocation |
| [trrrrrryg/muse-computeruse](https://github.com/trrrrrryg/muse-computeruse) | 2a5cfe2 | MIT | Semantic observation and action verification |
| [geisusu/muse-phone-control](https://github.com/geisusu/muse-phone-control) | 6ed8a51 | MIT | Portable Android skill |
| [haoyu8717-ship-it/muse-local-agent](https://github.com/haoyu8717-ship-it/muse-local-agent) | e4503a9 | MIT | Connector deployment guidance |

No PC automation, root daemon, third-party gadget SDK or GPL code is included from these references. Source and wheel users supply the official scrcpy server separately. NaiWa's server client and Android helper remain independent implementations.

## Windows x64 distribution

NaiWa-Phone-0.6.0-setup.exe contains the exact portable ZIP. The installer, naiwa-phone-desktop.exe, Python app, Android access helper and optional signed Companion are first-party Apache-2.0 components. The logo terms in NOTICE apply. CONTENTS.sha256 covers all payload files except itself.

The source inventories live in tools/windows_runtime.json and tools/desktop_licenses.json. The packages carry copies under licenses/. The desktop inventory records the 10 production npm packages, both supported Windows Cargo graphs, lockfile hashes and loader digests. licenses/DESKTOP.txt supplies the actual dependency notices, including links to unchanged MPL-2.0 source packages. WebView2Loader.dll (GNU) or the static loader (MSVC) comes from Microsoft.Web.WebView2 1.0.3800.47 under BSD-3-Clause. Windows supplies the [WebView2 Runtime](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution) and .NET Framework 4.8 for setup. No browser or development toolchain is bundled.

| Component | Version | License |
| --- | --- | --- |
| adb | 36.0.2 | Apache-2.0 |
| aiohappyeyeballs | 2.7.1 | PSF-2.0 |
| aiohttp | 3.14.5 | Apache-2.0 AND MIT |
| aiosignal | 1.4.0 | Apache-2.0 |
| attrs | 26.1.0 | MIT |
| cffi | 2.1.1 | MIT-0 |
| cpython | 3.13.16 | PSF-2.0 |
| cryptography | 51.0.1 | Apache-2.0 OR BSD-3-Clause |
| frozenlist | 1.8.0 | Apache-2.0 |
| idna | 3.22 | BSD-3-Clause |
| multidict | 7.3.0 | Apache-2.0 |
| pillow | 13.0.0 | MIT-CMU |
| propcache | 0.5.4 | Apache-2.0 |
| pycparser | 3.12 | BSD-3-Clause |
| scrcpy | 5.2 | Apache-2.0 |
| tomlkit | 0.15.3 | MIT |
| yarl | 1.25.1 | Apache-2.0 |

### Distribution details

- Only the [open-source ADB components](https://developer.android.com/studio/terms) adb.exe, AdbWinApi.dll and AdbWinUsbApi.dll ship from Google Platform Tools. See section 3.5 of the SDK terms and the extracted adb notice in usb/NOTICE.txt. The [scrcpy release](https://github.com/Genymobile/scrcpy/releases/tag/v5.2) supplies only scrcpy-server-v5.2. Its authors are credited in NOTICE. Neither the scrcpy client nor its multimedia libraries are included.
- The [CPython embeddable package](https://www.python.org/downloads/release/python-31316/) retains LICENSE.txt, its standard library and Microsoft Visual C++ runtime redistributables. Its [upstream SBOM](https://www.python.org/ftp/python/3.13.16/python-3.13.16-embed-amd64.zip.spdx.json) identifies components including bzip2, Expat, HACL*, libb2, libffi, mpdecimal, OpenSSL 3.5.9, SQLite, XZ and zlib. The redistributed cryptography wheel uses OpenSSL 4.1.1. OpenSSL 3 and 4 use Apache-2.0. The complete Apache license accompanies this distribution.
- License files from each wheel stay under runtime/*.dist-info/licenses/, including aiohttp's llhttp notice. Pillow's license file contains the component notices for Brotli, FreeType, HarfBuzz, Little CMS, libavif, libjpeg-turbo, libpng, libwebp, OpenJPEG, TIFF, XZ and zlib-ng. The FreeType License (FTL) is selected for FreeType. Its upstream notice also reproduces an alternative GPL text. CPython's license history discusses compatibility. Neither text grants the application a new license or requires selection of that alternative. No GPL or AGPL implementation is selected.
- Original signed binaries, wheel modules and copyright notices can include public upstream contacts and upstream build-system paths. The release gate checks these files against pinned input bytes. No local Python installation, system ADB, package cache, personal identity or signing key is copied.


## Companion QR reader

The Android APK includes the QR decoder and common classes from [ZXing Core 3.5.3](https://repo.maven.apache.org/maven2/com/google/zxing/core/3.5.3/), Copyright ZXing authors, Apache License 2.0. The offline build checks the unmodified Maven JAR against SHA-256 `8d8064c1636fdaef7189dd9055c7d59950a8940a12f2293956446ec3c109fd82` before selecting classes for D8. The APK carries the license in `res/raw/zxing_license.txt`. The desktop encoder uses the project's Apache-2.0 QR layout and error correction routines with two version 6-L blocks.
