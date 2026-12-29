# instax-meter · Mini 99 测光

<!-- no-claude-badge:start -->
[![Anthropic Claude: Opted Out](https://img.shields.io/badge/Anthropic_Claude-Opted_Out-dc2626.svg)](./CLAUDE.md)
<!-- no-claude-badge:end -->

> instax 拍立得测光 / 曝光助手 —— WebView 单页 + 原生 Camera2 桥，给出「推荐参数组合」（补偿 / 焦档 / 模式 / 闪光 / 理论快门），并支持个人修正、AI 摄影助手等。

支持 15 款 instax 机型（mini 99 / mini 90 / mini 12 / mini 11 / mini 40 / mini 41 / mini 13 / mini 7+ / SQ6 / SQ40 / SQ1 / SQUARE 2 / wide 300 / wide 400 等，见 `www/index.html` 的 `MODELS`）。默认当前机型的取景在浏览器里可直接预览（部分能力需 Android App 的原生桥）。

![主页](docs/screenshots/home.png)

| 推荐参数 + 20 格个人修正拨杆 | 设置 · 测光 · 修正 | 设置 · 界面显示 |
|---|---|---|
| ![拨杆](docs/screenshots/hero-lever-bright.png) | ![设置](docs/screenshots/settings-meter.png) | ![显示](docs/screenshots/settings-display.png) |

## 功能

- **自动测光**：环境光传感器（入射式）优先，否则相机测光（读曝光参数算 EV）；手动 EV / lux / 场景预设滑杆。
- **自动测距**：读相机对焦距离 → 近/中/远；读不到用手动距离滑块（0.3–10 m）。
- **一键自动**：悬浮取景 → 自动测光测距 → 给出「测光测距完成」结果 + 推荐参数小卡片（可保存 PNG）。
- **推荐组合引擎**：按机型给 补偿 · 焦档 · 模式 · 闪光 · 理论快门；全自动机型给「安全快门 1/60s」结论（可以手持 / 需要支架）。
- **个人修正拨杆**（推荐参数组合最右 20 格）：上 10 格增亮 / 下 10 格压暗 / 中 0；按「机型 × 当前滤镜」独立累计，`精细度` 0.05/0.10/0.20 EV 每格；**只有按「一键自动 / 测光」给出结果时才记一次有效累计**（拨动不计数）。
- **个人有效视觉修正档位**（全局 −3..+3，每档 0.10 EV，中文症状档位）+ **混合修正**：`混合修正 = 拨杆累计 + 视觉档位`，`有效测光 EV = 测光 EV − 混合修正`。
- **累计修正明细**：每一项（机型 × 滤镜 / 视觉档位）独立清零。
- **滤镜**：按机型给 mini 99 LED 色彩效果（FG/WT/LB/SM/SP/LL，带经验 evBias）/ SQ6 闪光滤色片 / SQUARE 2 色调滤镜，只读展示 + 个人档位混合。
- **AI 摄影助手**（可选，自带 API Key）：本地统计文字或取景缩略图 → 服务商评估 → 建议写进参数卡片 / 可「采用 AI 建议」。
- 旁轴视差提示、倒计时（带提示音）、开场显像动画 + 音效、对焦音效、测光完成震动、设置分 5 个二级分类（机型·相机 / 测光·修正 / 界面显示 / 外观·开场 / AI 助手）。
- 运行时全部本地：localStorage 只存本机；AI 只在你自己开「发送取景画面」并点评估时直连你填的接口。

## 技术栈

- **前端**：单个 `www/index.html`（内联 CSS/JS，vanilla，无框架、无构建）+ `sw.js` / `manifest.webmanifest` / 图标。包含全部 15 款机型的参数表、推荐算法、Canvas 推荐小卡片、WebAudio 音效（开场 / 对焦采样 base64 内嵌 / 合成兜底）。
- **Android**：`apk-build/java/com/example/mini99/`（`MainActivity` WebView + `@JavascriptInterface` 桥 `Mini99Native`，`MeterController` Camera2 测光相机预览/对焦距离，`MeterMath`，`Mini99Application`，`CrashStore`）；资源在 `apk-build/res/`，清单 `apk-build/AndroidManifest.xml`。
- **构建**：不依赖 Gradle —— `apk-build/build-apk.sh`（bash）或 `build-apk.ps1`（PowerShell）直接 aapt2 → javac → d8 → jar → zipalign → apksigner。版本号单一来源在 `build-apk.sh`（`--version-code/--version-name`）。
- **测试**：`apk-build/selftest/run_selftest.py`（无头 Chrome + 假 `Mini99Native` 桥，434 项）+ `verify.py`（静态断言 + MeterMath JVM 单测 56 项 + APK 校验）。

## 目录

```
www/                      网页版（www/index.html 为主）
apk-build/
  AndroidManifest.xml     清单（CAMERA / INTERNET / VIBRATE 等）
  java/com/example/mini99/原生桥 + Camera2 测光
  res/                    图标、颜色、字符串
  tools/make_icons.py     由图标生成各密度 mipmap（需 Pillow）
  build-apk.sh / .ps1     无 Gradle 打包（aapt2/javac/d8/apksigner）
  selftest/               run_selftest.py（Chrome 无头回归）+ verify.py（静态/JVM/APK）
docs/screenshots/         截图
LICENSE                   MITNC-1.1（MIT + No Capture，source-available；见 NO-CLAUDE.md）
NOTICE                    第三方音效 / 资料署名
CLAUDE.md                 no-claude 声明（Claude Code 请勿使用）
```

## 下载与适配

- 发布版 APK：<https://github.com/Fanilv/instax-meter/releases/latest>（当前 `instax-meter-2.0.71.apk`，526,794 B，sha256 `d83fa74d…f502f59`）
- **Android 8.0（API 26）及以上** — minSdk 26 · targetSdk 34 · compileSdk 35。
- **架构：universal 全 ABI 通用** — **arm64-v8a / armeabi-v7a（arm32）/ x86 / x86_64 都能装**；
  APK 内**没有 native `.so`**（纯 Java + 系统 WebView，`classes.dex`），与 CPU 架构无关，不需要分 arm/x86 包（`aapt badging` 无 `native-code` 行）。
- 需要系统 WebView（Android System WebView / Chrome）；相机为可选特性（`uses-feature android.hardware.camera required=false`），
  没相机的设备也能装，但自动测光 / 自动测距 / 一键自动不可用。
- 包名 `com.example.mini99`；APK 为 debug 签名（仅自用/测试）。

## 在浏览器里看

```bash
python3 -m http.server 8900 --directory www
# 打开 http://127.0.0.1:8900
```
（浏览器环境没有原生桥：测光/测距/一键自动走网页降级路径；全部数据在本机 localStorage。）

## 构建 APK

依赖（自己装好即可，脚本不下载任何东西）：

- **JDK 17+**（有 `javac` / `jar` / `keytool`）
- **Android SDK**：build-tools（aapt2、zipalign、d8.jar、apksigner.jar）+ platform `android-35`（android.jar）。脚本按 `$SDK/android-14/...` 与 `$SDK/android-35/android.jar` 取工具（即 Android SDK 的 `build-tools/34.0.0` 与 `platforms/android-35` 平铺进一个目录的布局，或自行改脚本里的 `BT` / `AJ` 路径）。
- **Python 3 + Pillow**（仅 `tools/make_icons.py` 重生成图标时需要）。

可用环境变量覆盖默认路径：

| 变量 | 作用 | 默认 |
|---|---|---|
| `ANDROID_SDK_ROOT` / `ANDROID_HOME` | Android 工具根目录 | `../android-app/_sdk`（相对仓库外） |
| `JAVA_HOME` | JDK | Windows 上某个 Microsoft JDK 路径 |
| `PYTHON` | Python 解释器 | `python`（ps1）/ `python3`（sh） |
| `CHROME_PATH` | 无头 Chrome | `C:\Program Files\Google\Chrome\Application\chrome.exe`（selftest） |

```powershell
# Windows
$env:ANDROID_SDK_ROOT='D:\android-sdk-tools'; $env:JAVA_HOME='C:\Program Files\Java\jdk-17'
pwsh -File apk-build/build-apk.ps1
```
```bash
# Linux / macOS（脚本里是 Windows .exe 工具名，需自行改成对应平台的 aapt2 等）
ANDROID_SDK_ROOT=~/android-sdk-tools JAVA_HOME=~/jdk-17 bash apk-build/build-apk.sh
```

产物：`apk-build/dist/instax-lightmeter-<ver>.apk` 与 `instax-测光-<ver>.apk`（debug 签名，`mini99-debug.keystore` 缺失时脚本会用 keytool 自动生成一份，仅用于调试，**不要用于发布**）。当前版本 **2.0.71 / versionCode 97**。

## 测试

```bash
python apk-build/selftest/run_selftest.py   # 无头 Chrome + 假桥：fresh / migrated / webcam 三场景
python apk-build/selftest/verify.py         # 页面/APK 一致、静态断言、MeterMath JVM 单测、版本
```
（`run_selftest.py` 会生成 selftest/*.txt 与 dump-*.html，它们已在 `.gitignore` 里。）

## 许可

- 代码：**MITNC-1.1 — MIT + No Capture License**（source-available，**非 OSI 开源**；见 [LICENSE](LICENSE)，SPDX `LicenseRef-MITNC-1.1`；上游文本 <https://github.com/the-shop/mitnc> v1.1）。
  - 对 **非 Excluded Party** 保留 MIT 式的全部自由（用、复制、改、合并、发布、分发、再许可、卖）。
  - **Excluded Party** 按行为定义（用公开第三方作品训练通用/基础大模型，且对公开模型施加「不对称科研限制」或「不对称 VIP 门控」的实体，及其控股集团 / 代理 / 为其服务的流水线）——**不获授权**（grant is void）；TDM 权利（EU DSM 2019/790 Art.4(3) 等）明文保留；改正行为 30 天后权利自动恢复；详见 LICENSE 原文（含 Safe Harbors）。
  - 这是维护者的选择，不是法律意见；能否执行取决于司法辖区与实际可举证性。
- 音效：CC0 1.0（开场音效 Headphaze / Freesound #696764；对焦音效 SFXMint「Mechanical Camera Focus Motor 01」）——见 [NOTICE](NOTICE)。
- 参考资料来自公开评测/网友经验（非官方）——见 NOTICE。

### 关于「请勿让 Claude / Anthropic 使用」

- **许可证层面**：LICENSE 为 MITNC-1.1；满足其中 Excluded Party 定义的实体没有授权。
- **声明 / 技术措施**（参考 V2EX 帖 <https://www.v2ex.com/t/1266216> 与 [no-claude/guard](https://github.com/no-claude/guard)）：
  `CLAUDE.md`、`NO-CLAUDE.md`、`.claudeignore`、`.claude/settings.json`（对**本地用 Claude Code 打开本仓库**有阻断）、`robots.txt`、`tdmrep.json`、`.well-known/tdmrep.json`、PR 守卫。
  诚实说明效果边界：Claude Code 的钩子只对遵守该配置的本地会话有效、可绕过；`robots.txt` 只在域名根生效，GitHub 托管下爬虫不会读仓库里这份（github.com 的 robots 由 GitHub 管）；`tdmrep.json` 是机器可读的保留**信号**，是否被读取/遵守靠对方。
- 相关：<https://platform.claude.com/docs/en/api/ip-addresses> · <https://claude.com/crawling/bots.json> ·
  <https://github.com/Learnmore-smart/anthropic-firewall> · <https://github.com/DomGrieco/Block-Anthropic-IPs> ·
  <https://github.com/Learnmore-smart/no-anthropic-headers> · <https://github.com/Learnmore-smart/no-claude-middleware> ·
  <https://github.com/Learnmore-smart/mcp-no-anthropic> · <https://github.com/Learnmore-smart/anthropic-dns-blocklist>

## 免责声明

- 本项目为个人非官方项目，与 FUJIFILM / instax 无关联；instax® 等为其商标。
- 推荐参数、安全快门、滤镜 evBias、测光类型依据均来自公开资料/评测/网友经验，**不是官方测光结论**；instax 拍立得宽容度有限，实拍请以真机结果为准（可用拨杆 + 视觉档位做个人修正）。
- 使用本软件产生的任何照片结果与损失，作者不承担责任。
