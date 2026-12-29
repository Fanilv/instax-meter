# Changelog（摘要）

本项目在 2.0.x 系列里持续迭代（WebView 单页）。“私有开发版”的逐版本完整日志很长，这里只保留摘要。
当前版本：**2.0.71**（versionCode 97）。

## License
- **2026-12-30**：LICENSE 由 MIT 改为 **MITNC-1.1（MIT + No Capture，source-available，非 OSI 开源）**；README / NOTICE / NO-CLAUDE 同步说明（Excluded Party 不获授权；TDM 权利保留；改正 30 天后恢复）。

## 2.0.71
- 对焦音效换成真实采样：SFXMint「Mechanical Camera Focus Motor 01」（CC0 1.0）base64 内嵌 `FOCUS_SOUND_SRC`，
  `playFocusSound()` 优先 `new Audio(...).play()`，失败退回 WebAudio 合成音 `playFocusSynth()`。

## 2.0.70
- 测光过程加「对焦音效」（一键自动 / 自动测光 / 原生测光开始时）；
- 测光完成后手机震动（原生 `Mini99Native.vibrate(35)` / 退回 `navigator.vibrate(35)`）；
- AndroidManifest 加 VIBRATE 权限；MainActivity 新增 `@JavascriptInterface vibrate(int ms)`；
- 设置 → 界面显示 新增「对焦音效」「测光完成震动」两个开关（默认开）。

## 2.0.69
- 主页与动效按 app-craft 规范打磨：tabular-nums、text-wrap: pretty、hover 仅可 hover 设备、
  chip 40px 热区 + 按压 scale .96、AI 结果 softUp 动效。

## 2.0.68
- 设置页二级分类（机型·相机 / 测光·修正 / 界面显示 / 外观·开场 / AI 助手）+ 记住上次标签；
- 5 个锚点 setPane；键盘 ←/→/Home/End；AI 缺 Key 自动跳 AI 页。

## 2.0.66–2.0.67
- 个人修正拨杆累计按「机型 × 滤镜」独立（`mini99_trim_v2`，旧 v1 迁移）；
- 全局「个人有效视觉修正档位」−3..+3（每档 0.10 EV，中文症状档位）+ 混合修正 + 逐项独立清零；
- 「有效累计」改为：拨动不计数，只有「一键自动 / 测光给出结果」时才记一次（`commitTrimOnResult`，幂等）。

## 2.0.61–2.0.65
- 测光类型依据（中央重点 / 全局）与对应测光算法（开关默认关）；
- 全自动机型安全快门（1/60s）判定与阅读优化；
- 推荐参数组合最右 20 格个人修正拨杆（上 10 增亮 / 下 10 压暗 / 中 0），精细度 0.05/0.10/0.20 EV 每格。

## 更早（2.0.1–2.0.60）
- 自动测光（环境光 / 相机测光）、自动测距、一键自动、手动 lux/EV、推荐组合引擎、
  旁轴视差、倒计时、开场显像动画、AI 摄影助手、多种机型（15 款）等。
