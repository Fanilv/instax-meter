"""校验交付物：页面/APK 一致、dex 符号、源码静态断言、MeterMath JVM 单测、版本一致性。

用法：python selftest/verify.py
"""
import hashlib
import base64
import os
import re
import shutil
import subprocess
import zipfile

try:
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.dirname(HERE)
APP = os.path.dirname(BUILD)          # mini99-app
SRC = os.path.join(APP, "www", "index.html")
WWW = os.path.join(APP, "www")
JAVA = os.path.join(BUILD, "java", "com", "example", "mini99")
BUILD_SH = os.path.join(BUILD, "build-apk.sh")
JDK = os.environ.get("JAVA_HOME") or r"C:\Program Files\Microsoft\jdk-17.0.13.11-hotspot"
AAPT = os.path.normpath(os.path.join(os.environ.get("ANDROID_SDK_ROOT") or os.environ.get("ANDROID_HOME") or os.path.join(APP, "..", "android-app", "_sdk"), "android-14", "aapt.exe"))

fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ((" [" + str(detail) + "]") if (detail != "" and not ok) else ""))
    if not ok:
        fails.append(name)


def read(path):
    return open(path, encoding="utf-8").read()


# ---------------------------------------------------------------- 构建脚本 / 版本
sh_bytes = open(BUILD_SH, "rb").read()
check("build-apk.sh 仅 LF 换行（无 CR）", b"\r" not in sh_bytes)
sh_text = sh_bytes.decode("utf-8")
m_ver = re.search(r"--version-code\s+(\d+)\s+--version-name\s+([0-9.]+)", sh_text)
check("build-apk.sh 版本号可解析", bool(m_ver))
code = m_ver.group(1) if m_ver else "?"
ver = m_ver.group(2) if m_ver else "?"
m_cn = re.search(r'APK_CN="\$DIST/([^"]+)"', sh_text)
m_en = re.search(r'^APK="\$DIST/([^"]+)"', sh_text, re.M)
apk_cn = os.path.join(BUILD, "dist", m_cn.group(1)) if m_cn else ""
apk_en = os.path.join(BUILD, "dist", m_en.group(1)) if m_en else ""
check("APK 中文名带当前版本", bool(m_cn) and ver in m_cn.group(1), m_cn.group(1) if m_cn else "?")
check("APK 英文名带当前版本", bool(m_en) and ver in m_en.group(1), m_en.group(1) if m_en else "?")
check("中文名 APK 存在", bool(apk_cn) and os.path.isfile(apk_cn), apk_cn)
check("英文名 APK 存在", bool(apk_en) and os.path.isfile(apk_en), apk_en)
if apk_cn and apk_en and os.path.isfile(apk_cn) and os.path.isfile(apk_en):
    check("中英文 APK 逐字节相同", open(apk_cn, "rb").read() == open(apk_en, "rb").read())
check("keystore 未删（mini99-debug.keystore）", os.path.isfile(os.path.join(BUILD, "mini99-debug.keystore")))
check("版本不是旧的 2.0.32/58", not (ver == "2.0.32" or code == "58"), "versionName=%s versionCode=%s" % (ver, code))
check("版本为 2.0.71 / 97", ver == "2.0.71" and code == "97", "versionName=%s versionCode=%s" % (ver, code))

# ---------------------------------------------------------------- 页面源与副本
src_bytes = open(SRC, "rb").read()
src_h = hashlib.sha256(src_bytes).hexdigest()
print("page source:", src_h, len(src_bytes), "bytes")
root_copy = os.path.join(APP, "index.html")
check("mini99-app/index.html == www/index.html", os.path.isfile(root_copy) and open(root_copy, "rb").read() == src_bytes)

# ---------------------------------------------------------------- APK 内容
if apk_cn and os.path.isfile(apk_cn):
    z = zipfile.ZipFile(apk_cn)
    names = set(z.namelist())
    for name in ("assets/www/index.html", "res/raw/index.html"):
        if name in names:
            data = z.read(name)
            same = data == src_bytes
            print("%s: %s len=%d page==source: %s" % (name, hashlib.sha256(data).hexdigest(), len(data), same))
            check("%s == 页面源" % name, same)
        else:
            check("%s 存在" % name, False)
    # www 下所有文件（图标/manifest/sw）都必须与源一致
    for dirpath, _dirs, files in os.walk(WWW):
        for fn in sorted(files):
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, WWW).replace(os.sep, "/")
            entry = "assets/www/" + rel
            same = entry in names and z.read(entry) == open(full, "rb").read()
            check("assets/www/%s == 源文件" % rel, same)
    dex = z.read("classes.dex") if "classes.dex" in names else b""
    print("dex bytes:", len(dex))
    check("classes.dex 存在且非空", len(dex) > 0)
    present = [
        "MeterMath", "textureQuarterTurn", "updateMeterRect", "setMeterVisible",
        "setMeterRotation", "setMeterMirror", "showMeter", "hideMeter",
        "onDeviceRotation", "onSurfaceTextureUpdated", "Mini99_onMeterLive",
        "meter_rot_v3_migrated", "meter_rot_follow_migrated", "meter_rot_extra_v2",
        "meter_rot_fixed", "meter_mirror", "setFixedRotation", "setMirror",
    ]
    absent = [
        "setLegacyFraming", "setMeterLegacy", "meter_legacy", "legacyFraming",
        "MeterMaskView", "getDeviceModel", "DISTORTION_CORRECTION",
        "setMeterFov", "setFovTarget", "meter_fov_target", "phoneFovDegrees",
        "rotateBy", "resetRotation", "getExtraRotation", "setRotation",
        "hasMeter", "computeRotationDeg",
    ]
    for sym in present:
        ok = sym.encode() in dex
        check("dex 含 %s" % sym, ok, "present=%s" % ok)
    for sym in absent:
        ok = sym.encode() not in dex
        check("dex 不含 %s" % sym, ok, "present=%s" % (not ok))
    for sym in ["captureMeterFrame", "aiRequest", "captureFrameJpeg", "Mini99_onAiFrame",
                "Mini99_onAiResponse", "HttpURLConnection", "readLimited"]:
        check("dex 含 2.0.36 符号 %s" % sym, sym.encode() in dex)
    for sym in ["saveCardImage", "Mini99_onCardSaved", "saveCardToGallery", "decodeImageDataUrl",
                "MediaStore", "WRITE_EXTERNAL_STORAGE", "normalizeCardFilename"]:
        check("dex 含 2.0.37 符号 %s" % sym, sym.encode() in dex)
    for sym in ["captureCardFrame"]:
        check("dex 含 2.0.38 符号 %s" % sym, sym.encode() in dex)
    for sym in ["onShowFileChooser", "onActivityResult"]:
        check("dex 含 2.0.49 相册选图原生符号 %s" % sym, sym.encode() in dex)
    for sym in ["startNativeMeterNow", "pendingNativeMeterStart", "buildPreviewCandidates", "tryNextPreviewSize", "previewCandidates"]:
        check("dex 含 2.0.51 相机兼容符号 %s" % sym, sym.encode() in dex)
    for sym in ["hasCameraPermission", "requestCameraPermission", "openAppSettings", "notifyCameraPermissionState", "setScanSwipeActive", "setMeterGuide", "MeterGuideView"]:
        check("dex 含 2.0.52 权限状态符号 %s" % sym, sym.encode() in dex)

# ---------------------------------------------------------------- aapt badging（可选）
if os.path.isfile(AAPT) and apk_en and os.path.isfile(apk_en):
    try:
        # aapt 在 Windows 控制台打不开中文文件名，用 ASCII 同名副本（已校验逐字节相同）
        r = subprocess.run([AAPT, "dump", "badging", apk_en], capture_output=True, timeout=60)
        out = r.stdout.decode("utf-8", "replace")
        check("APK versionCode == build-apk.sh", ("versionCode='%s'" % code) in out, code)
        check("APK versionName == build-apk.sh", ("versionName='%s'" % ver) in out, ver)
        check("包名保持 com.example.mini99", "name='com.example.mini99'" in out)
        check("APK 权限含 WRITE_EXTERNAL_STORAGE（maxSdkVersion=28）",
              "android.permission.WRITE_EXTERNAL_STORAGE" in out and "maxSdkVersion='28'" in out)
    except Exception as e:
        check("aapt badging 可执行", False, e)
else:
    print("SKIP aapt badging（缺 aapt 或 APK）")

# ---------------------------------------------------------------- 源码静态断言：页面
page = read(SRC)
page_absent = [
    "setMeterLegacy", "legacyFraming", "MeterMaskView", "setMeterFov", "__pushMeterFit",
    "meterFit", "distSlider", "distNum", "autoDistOffByUser", "Mini99_onDistance",
    "getDeviceModel", "DISTORTION", "畸变校正", "本机 · 标准", "标准测光", "hasMeter",
]
for s in page_absent:
    check("页面不含 %s" % s, s not in page)
check("页面不含旧 Mini99_onMeter 别名（非 Live/Ready/Error/Info）",
      not re.search(r"Mini99_onMeter\b(?!Live|Ready|Error|Info)", page))
page_present = [
    "mini99_meter_rot_v2", "mini99_meter_rot_v1", "mini99_meter_mirror_v1",
    "Mini99_onDeviceRot", "Mini99_onMeterLive", "Mini99_onMeterError", "Mini99_onCrash",
    "if(!force && key===meterLastKey) return;",
    "const r=meterEl.getBoundingClientRect();",
    "function refreshMeterViewport()", "function flushRender(){", "function scheduleRender(){",
    "setDist(m, true)", "setEV(e, true)", "renderTimer=setTimeout(flushRender, 32);",
    "fdHits===0 && fdTicks>=8", "function setCamStatus(html)", "_camStatusHtml",
    "syncAllSwitch();   // 网页兜底", "location.hostname!=='localhost'",
    "'62/99'", "'46/62'", "FG", "WT", "LB", "SM", "SE", "LL", "mini99_model_v3",
    "setMeterRotation", "setMeterMirror",
]
for s in page_present:
    check("页面含 %s" % s, s in page)
m_ar = re.search(r"function frameArStr\(\)\{[^}]*\}", page)
check("frameArStr 固定返回 FILMS[..].ar", bool(m_ar) and "return FILMS[curModel().film].ar;" in m_ar.group(0)
      and "deviceRot" not in m_ar.group(0))
m_fb = re.search(r"function frameBoxPx\(\)\{.*?\n\}", page, re.S)
check("frameBoxPx 固定竖排比例（不看方向）", bool(m_fb) and "deviceRot" not in m_fb.group(0)
      and "isLandscape" not in m_fb.group(0))
m_dr = re.search(r"window\.Mini99_onDeviceRot=function\(deg\)\{.*?\n\};", page, re.S)
check("Mini99_onDeviceRot 不调用 setMeterRotation", bool(m_dr) and "setMeterRotation" not in m_dr.group(0))
m_live = re.search(r"window\.Mini99_onMeterLive=function\(meters, ev\)\{.*?\n\};", page, re.S)
check("Mini99_onMeterLive 用 defer 合批渲染", bool(m_live) and "setDist(m, true)" in m_live.group(0)
      and "setEV(e, true)" in m_live.group(0))
m_warn = re.search(r"function renderWarnings\(\)\{.*?\n\}", page, re.S)
check("renderWarnings 按签名去重", bool(m_warn) and "layer.dataset.sig===sig" in m_warn.group(0))
m_mig = re.search(r"if\(localStorage\.getItem\('mini99_meter_rot_v2'\)!=='1'\)\{.*?\}", page, re.S)
check("v2 迁移一次性把 v1 写成 -1 并写标记", bool(m_mig) and "mini99_meter_rot_v1','-1'" in m_mig.group(0)
      and "mini99_meter_rot_v2','1'" in m_mig.group(0))
check("页面无 setMeterLegacy 桥调用", "setMeterLegacy" not in page)

# ---- 2.0.34 官方说明书("FI036-ZHS-01") / instax mini 99 拍摄指南 核对 ----
m_m99 = re.search(r"mini99: \{.*?\n  \},\n  mini90:", page, re.S)
m99 = m_m99.group(0) if m_m99 else ""
check("mini99 数据块可定位", bool(m99))
for s in ["'SP'", "棕调", "−5/3EV", "−2/3EV", "+2/3EV", "+1EV", "0.3–0.6m", "0.6–3.0m",
          "3.0m–∞", "绿调", "暖调", "蓝调", "粉调", "漏光", "常规", "运动", "双重曝光",
          "最长 10s", "闪光有效 0.3–2.7m"]:
    check("说明书核对：数据含 %s" % s, s in m99)
for s in ["'SE'", "棕褐", "−1.7EV", "−0.7EV", "+0.7EV", "+1.0EV", "0.37–0.45m",
          "1.0–1.5m", "清晰 2.9m–∞", "2–10s", "mode:'Normal'"]:
    check("说明书核对：数据已不含旧值 %s" % s, s not in m99)
for s in ["refCareSec", "refCareList", "显影约 90 秒", "0.3–2.7m", "最长 10 秒", "预闪 3 次",
          "停留 2–3 秒", "勿触摸镜头内部叶片", "樟脑丸", "X 光", "NP-70S", "+5°C～+40°C",
          "5 分钟自动关机", "B 门模式不可用定时拍摄", "漏光为 5 种随机效果",
          "灯亮约 7 秒", "充电约 6.5 秒", "LV 5.0–14.8", "86×54mm，画面 62×46mm"]:
    check("注意事项含 %s" % s, s in page)
check("公式仍为 t = N²·100/(ISO·2^EV)",
      "function modelC(M){ return (M.n*M.n*100)/M.iso; }" in page
      and "const t=C/Math.pow(2,r[0]);" in page and "const tIdeal=C/Math.pow(2,e);" in page)
check("2.0.42 mini99 闪光可用性按官方 p19–20 表脚注 *5–*8 编码（B门不可自动；关闪仅补偿常规；室内/运动不可关）",
      "flashRules:{noAuto:['B 门'], noOff:['室内','运动'], offOnlyNormal:['双重曝光','B 门']" in m99
      and "comp:'0', mode:'B 门', flash:'关'" in m99 and "comp:'B 门'" not in m99
      and "只有曝光补偿在「常规（•）」时才可关闭闪光" in m99
      and "在 D−/D/L/L+ 档只能选强制闪光或红眼消除" in m99
      and "关闭闪光不可用（强制闪光/红眼消除可用）" in m99)
for s in ["B 门只有把曝光补偿放在「常规（•）」时才可设「关闭闪光」",
          "补偿在 D−/D/L/L+ 档时关闭闪光不可用，只能选强制闪光或红眼消除",
          "按 FLASH 时默认先是强制闪光图标，之后只切到红眼消除",
          "室内/运动模式不能关闭闪光", "动态抓拍开运动模式（注意运动模式不能关闭闪光）",
          "若要切「运动」模式，关闭闪光将不可用"]:
    check("2.0.42 说明书/提示含 %s" % s[:36], s in page)

# ---- 2.0.35 其余机型官方说明书（mini90/sq6/wide300/wide400/square2 等）核对 ----
check("注意事项数据表 CARE 存在且随车型渲染",
      "const CARE={" in page and "function renderCare(){" in page
      and "renderCare();" in page and "refCareHead" in page and "CARE_COMMON" in page)
m_m90 = re.search(r"mini90: \{.*?\n  \},\n  mini41:", page, re.S)
m90 = m_m90.group(0) if m_m90 else ""
check("mini90 数据块可定位", bool(m90))
for s in ["D','−2/3EV", "L','+2/3EV", "L+','+1EV", "'标准','Auto'", "'派对','Party'",
          "'儿童','Kids'", "'双重曝光','Double'", "'B 门','Bulb'"]:
    check("mini90 含 %s" % s, s in m90)
for s in ["'微距','Macro'", "−0.7EV", "+0.7EV", "+1.0EV", "2–10s"]:
    check("mini90 不含旧值 %s" % s, s not in m90)
m_sq6 = re.search(r"sq6: \{.*?\n  \},\n  sq1:", page, re.S)
sq6 = m_sq6.group(0) if m_sq6 else ""
check("sq6 数据块可定位", bool(sq6))
for s in ["L','+2/3EV", "D','−2/3EV"]:
    check("sq6 含 %s" % s, s in sq6)
for s in ["−0.7EV", "+0.7EV"]:
    check("sq6 不含旧值 %s" % s, s not in sq6)
m_w300 = re.search(r"wide300: \{.*?\n  \}\n\};", page, re.S)
w300 = m_w300.group(0) if m_w300 else ""
check("wide300 数据块可定位", bool(w300))
for s in ["L','+2/3EV", "D','−2/3EV", "flash:'自动'"]:
    check("wide300 含 %s" % s, s in w300)
for s in ["−0.7EV", "flash:'关'"]:
    check("wide300 不含旧值 %s" % s, s not in w300)
m_w400 = re.search(r"wide400: \{.*?\n  \},\n  wide300:", page, re.S)
w400 = m_w400.group(0) if m_w400 else ""
for s in ["flashUnder:'自动'", "flashOver:'自动'"]:
    check("wide400 含 %s" % s, s in w400)
m_sq2 = re.search(r"square2: \{.*?\n  \},\n  sq40:", page, re.S)
sq2 = m_sq2.group(0) if m_sq2 else ""
for s in ["自拍/微距", "'自拍/微距','CLOSE-UP'"]:
    check("square2 含 %s" % s, s in sq2)
for s in ["NP-45A", "闪光抑制", "滤色片", "4 / 6 / 8 / 10 秒", "Fill-in", "CR2"]:
    check("说明书要点含 %s" % s, s in page)

# ---------------------------------------------------------------- 源码静态断言：Java
mc = read(os.path.join(JAVA, "MeterController.java"))
ma = read(os.path.join(JAVA, "MainActivity.java"))
mm = read(os.path.join(JAVA, "MeterMath.java"))

mc_present = [
    "MeterMath.plan(", "MeterMath.rotationDeg(", "textureQuarterTurn()",
    "Math.abs(mtx[0]) < 0.5f", "onSurfaceTextureUpdated", "if (q != lastTexQuarter)",
    "lastTexQuarter = -1;", "holeRect", "Matrix.ScaleToFit.CENTER", "meter_rot_v3_migrated",
    "meter_rot_follow_migrated", "meter_rot_extra_v2", 'putInt("meter_rot_extra_v2", 0)',
    'putInt("meter_rot_fixed", -1)', "setVisibleRect", "setFixedRotation", "setMirror",
    "onLayoutChange", "setDefaultBufferSize",
]
for s in mc_present:
    check("MeterController 含 %s" % s, s in mc)
mc_absent = [
    "DISTORTION", "getDeviceModel", "rotateBy", "resetRotation", "getExtraRotation",
    "setFovTarget", "fovTarget", "phoneFovDegrees", "meter_fov_target", "computeRotationDeg",
    "import android.os.Looper", "zoom",
]
for s in mc_absent:
    check("MeterController 不含 %s" % s, s not in mc)
m_or = re.search(r"private final SensorEventListener orientListener = new SensorEventListener\(\) \{.*?\n    \};", mc, re.S)
check("设备朝向监听不触发矩阵重算（2.0.28）", bool(m_or) and "configureTransform" not in m_or.group(0))
m_ct = re.search(r"private void configureTransform\(\) \{.*?\n    \}", mc, re.S)
check("configureTransform 用 MeterMath + CENTER + holeRect", bool(m_ct)
      and "MeterMath.plan(" in m_ct.group(0) and "Matrix.ScaleToFit.CENTER" in m_ct.group(0)
      and "holeRect.left" in m_ct.group(0) and "swap = " not in m_ct.group(0))

ma_present = [
    "setClipToOutline(true)", "meterHole", "setOutlineProvider", "invalidateOutline",
    "MATCH_PARENT", "updateMeterRect", "setMeterVisible", "setMeterRotation",
    "setMeterMirror", "hideMeter", "showMeter", "Mini99_onMeterLive", "Mini99_onCrash",
    "loadDataWithBaseURL", "res/raw/index.html", "www/index.html",
]
for s in ma_present:
    check("MainActivity 含 %s" % s, s in ma)
ma_absent = [
    "setMeterFov", "hasMeter", "setRotation(", "DISTORTION", "getDeviceModel",
    "setMeterLegacy", "MeterMaskView", "Gravity",
]
for s in ma_absent:
    check("MainActivity 不含 %s" % s, s not in ma)

mm_present = [
    "boolean swap = texRot;", "float net = Math.max(1f, coverNeeded);",
    "int base = texRot ? 0 : -sensorOrientation;",
    "int manual = (fixedRotation >= 0) ? fixedRotation : 0;",
    "if (holeR > holeL && holeB > holeT)", "boolean cover()",
]
for s in mm_present:
    check("MeterMath 含 %s" % s, s in mm)
check("MeterMath 不含设备朝向（deviceDeg/deviceRot）", "deviceDeg" not in mm and "deviceRot" not in mm)
m_rot = re.search(r"static int rotationDeg\(.*?\n    \}", mm, re.S)
check("rotationDeg 不读设备朝向", bool(m_rot) and "device" not in m_rot.group(0))

# ---- 2.0.36 滤镜经验（FILTERS）+ 手动滤镜选择 ----
check("页面含 FILTERS 经验表与 FILTER_NOTES", "const FILTERS = {" in page and "const FILTER_NOTES = [" in page)
m_flt_block = re.search(r"const FILTERS = \{(.*?)\n\};", page, re.S)
flt_block = m_flt_block.group(1) if m_flt_block else ""
check("FILTERS 表可定位", bool(flt_block))
for k in ["常规", "FG", "WT", "LB", "SM", "SP", "LL"]:
    check("FILTERS 含 %s" % k, bool(re.search(r"(?:'%s'|%s):\s*\{" % (k, k), flt_block)))
for k, bias in [("常规", "0"), ("FG", "-1"), ("WT", "0"), ("LB", "-1"), ("SM", "-1"), ("SP", "0"), ("LL", "-1")]:
    m_f = re.search(r"(?:'%s'|%s):\s*\{([^}]*)\}" % (k, k), flt_block, re.S)
    check("FILTERS %s evBias %s" % (k, bias), bool(m_f) and ("evBias:" + bias) in m_f.group(1))
for s in ["绿调", "暖调", "蓝调", "粉调", "棕调", "漏光", "每张随机", "0.4m", "非官方",
          "cameralabs.com/fujifilm-instax-mini-99-review", "dcdv.zol.com.cn/865/8653309", "post.smzdm.com/p/a263dkg2"]:
    check("FILTERS 蒸馏资料/来源含 %s" % s, s in page)
check("滤镜默认常规、只存内存（不写 localStorage）", re.search(r"let filterSel = '常规';", page) is not None
      and "localStorage.setItem('mini99_filter" not in page
      and re.search(r"localStorage\.setItem\([^\n]*filterSel", page) is None)
for s in ["function renderFilterChips(){", "function filterAdviceText(){", "function shiftedComp(comp, bias){",
          'id="filterRow"', 'id="filterChips"', 'id="filterAdvice"', 'id="aiBox"', 'id="aiAsk"', 'id="aiApply"',
          'id="aiProvider"', 'id="aiBase"', 'id="aiModel"', 'id="aiKey"', 'id="aiVision"']:
    check("页面含 %s" % s, s in page)
check("recommend() 读取滤镜并平移补偿档、并入 tip/warnings/返回字段",
      "const fx=filterInfo(filterSel, M);" in page and "comp=shiftedComp(comp, fx.evBias);" in page
      and "compBase:tier.comp" not in page and "compBase:compBase" in page
      and "filter:filterCode, filterName:filterName, filterBias:filterBias" in page
      and "id:'filter_'+filterCode" in page)
check("无 effects 机型强制常规并隐藏滤镜行",
      "if(!M.effects){\n    filterSel='常规'; row.style.display='none'; box.innerHTML='';" in page
      and "if(!M.effects) filterSel='常规';" in page)
check("切机型重置滤镜为常规", "filterSel='常规';   /* 用户要求：滤镜每次/切机型都回到常规，不持久化 */" in page)
check("场景快选只清 #sceneChips 的选中态",
      "chips.querySelectorAll('.chip').forEach(c=>c.classList.remove('on'))" in page
      and "document.querySelectorAll('.chip').forEach" not in page)

# ---- 2.0.36 AI 摄影助手（页面侧） ----
m_aip = re.search(r"const AI_PROVIDERS = \{(.*?)\n\};", page, re.S)
aip = m_aip.group(1) if m_aip else ""
check("AI_PROVIDERS 预设表可定位", bool(aip))
for k in ["glm", "deepseek", "openai", "gemini", "anthropic", "custom"]:
    check("AI 预设含 %s" % k, bool(re.search(r"(?:^|\n)\s*%s:\s*\{" % k, aip)))
for s in ["open.bigmodel.cn/api/paas/v4", "glm-4v-flash", "api.deepseek.com", "deepseek-flash",
          "api.openai.com/v1", "gpt-5.4-mini", "generativelanguage.googleapis.com/v1beta/openai", "gemini-3.8-flash",
          "api.anthropic.com/v1", "claude-haiku-5-5", "protocol:'anthropic'", "noTemp:true"]:
    check("AI 预设含 %s" % s, s in aip)
check("AI 配置键 mini99_ai_cfg 且 Key 只存本机",
      "const AI_CFG_KEY='mini99_ai_cfg';" in page
      and "localStorage.setItem(AI_CFG_KEY, JSON.stringify(aiCfg))" in page)
check("页面不硬编码 API Key（无 sk- 形式）",
      "sk-" not in page and re.search(r"['\"]sk[-_][A-Za-z0-9_\-]{8,}", page) is None)
for s in ["function aiCaptureFrame(opts){", "function aiComputeStats(dataUrl){", "function aiHttpPost(url, headers, body){",
          "function aiBuildRequest(cfg, frame, stats, visionUsed){",
          "function aiBuildUserText(frame, stats, visionUsed, cfg){", "function aiSystemPrompt(){",
          "function aiAsk(){", "function aiApply(){", "function aiExtractText(protocol, bodyStr){",
          "function aiParseAdvice(text){", "function aiErrorText(status, body){",
          "window.Mini99_onAiFrame=function(id,dataUrl){", "window.Mini99_onAiResponse=function(id,status,body){",
          "Mini99Native.captureMeterFrame", "Mini99Native.aiRequest", "aiDataMime(frame)"]:
    check("AI 页面含 %s" % s, s in page)
check("AI prompt 引用 MODELS 规格、CARE 清单、FILTERS 蒸馏",
      "function aiModelBrief(){" in page and "function aiCareBrief(){" in page and "function aiFilterBrief(){" in page
      and "$('refCareList')" in page and "Object.keys(FILTERS).forEach" in page and "FILTER_NOTES.forEach" in page
      and "当前机型规格（MODELS 蒸馏）" in page and "拍摄注意事项（CARE 蒸馏" in page
      and "滤镜规则与经验（按当前机型；evBias 为额外压暗档数" in page and "MINI 99 滤镜经验（FILTERS 蒸馏" not in page
      and "只输出一个合法 JSON 对象" in page)
check("视觉请求用 image_url（OpenAI 兼容）/ source.base64（Anthropic）；文本模式不发图",
      "image_url:{url:frame}" in page and "source:{type:'base64', media_type:aiDataMime(frame)" in page
      and "const withImage = !!(visionUsed && frame);" in page)
check("文本模式只发本地画面统计", "const visionUsed=aiVisionActive(cfg);" in page
      and "meanLuma='+stats.meanLuma" in page and "文本模式" in page
      and "vision:true, protocol:'openai'" in aip)
check("AI 采用只应用 EV(2–16) 与可用滤镜",
      "evn>=2 && evn<=16" in page and "function aiEvNumber(v){" in page
      and "filterSel=nf; renderFilterChips(); render();" in page)
check("AI 文本按纯文本渲染（textContent / DOM 节点，不拼 innerHTML）",
      "aiEsc(" in page and "op.innerHTML" not in page
      and "aiEl('p','aiPara',p)" in page and "aiSetChildren(op, view.paragraphs.map" in page)

# ---- 2.0.36 原生桥（Java 源码） ----
for s in ["captureFrameJpeg", "view.getBitmap(tw, th)", "Bitmap.CompressFormat.JPEG", "Base64.encodeToString",
          "Base64.NO_WRAP", "import android.graphics.Bitmap;", "import android.util.Base64;",
          "import java.io.ByteArrayOutputStream;", "!running || view == null || !view.isAvailable()"]:
    check("MeterController 2.0.36 含 %s" % s, s in mc)
for s in ["captureMeterFrame", "aiRequest", "HttpURLConnection", "conn.setConnectTimeout(15000)",
          "conn.setReadTimeout(90000)", 'conn.setRequestMethod("POST")', "u.openConnection()",
          "Mini99_onAiFrame", "Mini99_onAiResponse", "readLimited(in, 300000)",
          '!url.startsWith("https://")', "new URL(url)", "new JSONObject(headersJson)",
          "conn.setFixedLengthStreamingMode(out.length)", "new Thread(new Runnable()", "t.setDaemon(true)",
          "import org.json.JSONObject;", "meter.captureFrameJpeg(720, 70)"]:
    check("MainActivity 2.0.36 含 %s" % s, s in ma)
check("aiRequest 关闭重定向跟随（避免把 Key 转发到别处）", "conn.setInstanceFollowRedirects(false);" in ma)

# ---- 2.0.37 推荐参数小卡片（自动测光完成后生成，用户选择是否保存） ----
for s in ["async function buildParamCard(frameDataUrl, aiState){", "async function showParamCard(frameDataUrl, aiState){", "function hideParamCard(){",
          "function cardSave(){", "function saveCardImageFile(dataUrl, filename){",
          "window.Mini99_onCardSaved=function(id, ok, msg){", "function endAutoScan(){",
          'id="cardModal"', 'id="cardImg"', 'id="cardSave"', 'id="cardNo"', 'id="cardStatus"']:
    check("页面含 %s" % s, s in page)
m_fin = re.search(r"async function finishAutoScan\(tok\)\{.*?\n\}", page, re.S)
check("自动测光（一键自动）结束：先抓取景孔画面 → endAutoScan → showParamCard(带画面)",
      bool(m_fin) and "frame=await aiCaptureFrame({hole:true});" in m_fin.group(0)
      and "endAutoScan();" in m_fin.group(0) and "showParamCard(frame||'');" in m_fin.group(0)
      and "if(tok!=null && tok!==scanToken) return;" in m_fin.group(0)
      and "const cfg=aiReadCfg();" in m_fin.group(0) and "if(cfg.auto && cfg.key){" in m_fin.group(0)
      and "const myTok=++cardAiToken;" in m_fin.group(0)
      and "showParamCard(frame||'', {status:'pending', tag:'评估中…', tok:myTok});" in m_fin.group(0)
      and "aiAutoEvaluate(cfg, frame||'', myTok);" in m_fin.group(0)
      and "setTimeout(cancelAutoScan, 1800)" not in m_fin.group(0))
m_sc = re.search(r"function startAutoScan\(\)\{.*?\n\}\nfunction cancelAutoScan", page, re.S)
scan_body = m_sc.group(0) if m_sc else ""
check("原生/网页扫描计时器都走 finishAutoScan，旧的两段式复位已合并",
      scan_body.count("finishAutoScan(tok);") >= 2
      and "setTimeout(function(){\n        if($('autoAllSwitch').checked) $('autoAllSwitch').checked=false;" not in page
      and "scanTimer=setTimeout(function(){ scanTimer=null; finishAutoScan(tok); }, scanDur*1000);" in scan_body
      and "function cancelAutoScan(){\n  scanToken++;" in page)
check("卡片 1080 宽、高度随截图比例（H=1440+PH+AI_RESERVE；PH 420–1500）",
      "const H=1440+PH+AI_RESERVE;" in page and "PH=Math.max(420, Math.min(1500, Math.round(CW*shotH/shotW)));" in page
      and "const evY=338+PH+142;" in page and "ty=evY+74" in page
      and "Math.floor(((H-AI_RESERVE-130)-y-88)/42)" in page and "c.toDataURL('image/png')" in page)
check("卡片数据含全部推荐参数（EV/快门/补偿/焦档/模式/闪光/滤镜/距离/取景宽/提示）",
      "ev:fmtEv(evShow), shutter:r.shutter, comp:r.comp, compBase:r.compBase" in page
      and "focus:r.focus.label, mode:r.mode, flash:r.flash, filter:filterLabel" in page
      and "distance:curDist().toFixed(1)+' m', width:r.width, tip:r.tip, at:cardDateStr()" in page
      and "['补偿',r.comp],['焦档',r.focus.label],['模式',r.mode],['闪光',r.flash],['滤镜',filterLabel]" in page
      and "g.fillText(lastCardInfo.distance" in page and "cardWrapText(g,r.tip,CW-56)" in page)
m_show = re.search(r"async function showParamCard\(frameDataUrl, aiState\)\{.*?\n\}", page, re.S)
check("showParamCard 只预览不自动保存（用户确认后才保存）",
      bool(m_show) and "saveCardImage" not in m_show.group(0) and "cardModal" in m_show.group(0))
check("保存走原生 saveCardImage 或 <a download>；不保存直接关卡片",
      "window.Mini99Native.saveCardImage(id, dataUrl, filename)" in page
      and "a.download=filename" in page and "if(no) no.addEventListener('click', hideParamCard);" in page
      and "window.Mini99_onCardSaved=function(id, ok, msg){" in page)
check("保存回调按序号作废（关卡片后不误改）+ 成功自动关闭 + 失败保留",
      "if(seq!==cardSeq) return;" in page and "if(seq===cardSeq) hideParamCard();" in page
      and "cardSetStatus(res.msg || (res.ok ? '已保存' : '保存失败'));" in page)

man = read(os.path.join(BUILD, "AndroidManifest.xml"))
check("AndroidManifest 声明 WRITE_EXTERNAL_STORAGE 且 maxSdkVersion=28",
      "android.permission.WRITE_EXTERNAL_STORAGE" in man and 'android:maxSdkVersion="28"' in man)
for s in ["saveCardImage", "Mini99_onCardSaved", "MediaStore.Images.Media.EXTERNAL_CONTENT_URI",
          "MediaStore.Images.Media.RELATIVE_PATH", "MediaStore.Images.Media.IS_PENDING",
          'Environment.DIRECTORY_PICTURES + "/instax-lightmeter"', "MediaScannerConnection.scanFile",
          "WRITE_EXTERNAL_STORAGE", "REQ_STORAGE", "decodeImageDataUrl", "normalizeCardFilename",
          "saveCardToGallery", "PendingCardSave", "Build.VERSION.SDK_INT >= 29", "Build.VERSION.SDK_INT < 29",
          "if (pendingUri != null)",
          "requestPermissions(new String[]{Manifest.permission.WRITE_EXTERNAL_STORAGE}, REQ_STORAGE)"]:
    check("MainActivity 2.0.37 含 %s" % s, s in ma)

# ---- 2.0.38 卡片追加「测光画面」截图 ----
m_mc = re.search(r"public String captureFrameJpeg\(int maxDim, int quality, boolean holeOnly\) \{.*?\n    \}", mc, re.S)
check("MeterController.captureFrameJpeg 支持 holeOnly 取景孔裁切",
      bool(m_mc) and "holeRect.width() > 8" in m_mc.group(0)
      and "Bitmap.createBitmap(full, cx, cy, cw, ch)" in m_mc.group(0)
      and "captureFrameJpeg(maxDim, quality, false)" in mc
      and "outBmp.compress(Bitmap.CompressFormat.JPEG" in m_mc.group(0)
      and "!cropped.isRecycled()" in m_mc.group(0))
check("MainActivity 新增 captureCardFrame（取景孔裁切 1080px JPEG，复用 Mini99_onAiFrame 回调）",
      "public void captureCardFrame(final String id)" in ma and "meter.captureFrameJpeg(1080, 78, true)" in ma
      and ma.count("window.Mini99_onAiFrame && window.Mini99_onAiFrame(") >= 2)
for s in ["function aiCaptureFrame(opts){",
          "opts.hole && window.Mini99Native && typeof window.Mini99Native.captureCardFrame==='function'",
          "window.Mini99Native[nativeCap](id)", "function cardLoadImage(dataUrl){",
          "async function buildParamCard(frameDataUrl, aiState){", "const shot=await cardLoadImage(frameDataUrl);",
          "const H=1440+PH+AI_RESERVE;", "let PH=560, shotW=0, shotH=0;", "const PX=M, PY=338, PW=CW;",
          "const fs=Math.min(PW/iw, PH/ih), fw=iw*fs, fh=ih*fs;",
          "g.drawImage(shot, PX+(PW-dw)/2, PY+(PH-dh)/2, dw, dh);", "'测光画面'", "未取得测光画面",
          "shot:!!shot", "async function showParamCard(frameDataUrl, aiState){", "lastCardFrame=frameDataUrl||'';",
          "async function finishAutoScan(tok){", "frame=await aiCaptureFrame({hole:true});",
          "if(tok!=null && tok!==scanToken) return;", "showParamCard(frame||'');",
          "let scanRunning=false, scanToken=0;", "const tok=++scanToken;", "hasShot:!!shot"]:
    check("2.0.38 页面含 %s" % s[:50], s in page)
check("卡片截图区：面板高=截图比例整帧显示；极端长图暗底居中；无画面走占位分支",
      "g.save();\n  cardRoundRect(g,PX,PY,PW,PH,32); g.clip();" in page
      and "g.fillStyle='rgba(18,24,34,.5)'; g.fillRect(PX,PY,PW,PH);" in page
      and "g.fillStyle='#E9EEF7'; g.fillRect(PX,PY,PW,PH);" in page
      and "g.fillText('未取得测光画面'" in page)
check("卡片数据记录是否画进截图（shot 字段）并保留 lastCardFrame",
      "const shot=await cardLoadImage(frameDataUrl);" in page
      and "filterCode:hasFx ? filterSel : '—', shot:!!shot," in page
      and "lastCardFrame=frameDataUrl||'';" in page)

# ---- 2.0.39 设置里 AI 摄影助手折叠 + 自动评估开关 + AI 建议进卡片 ----
for s in ['id="aiFoldBtn"', 'id="aiCfgBody"', 'id="aiAuto"', 'aria-controls="aiCfgBody"', 'id="aiTag"',
          "auto: !!raw.auto", "if($('aiAuto')) $('aiAuto').checked=!!aiCfg.auto;", "const keepAuto=!!aiCfg.auto;",
          "aiCfgFolded", "localStorage.setItem('mini99_ai_fold'", "function applyAiFold(){",
          "$('aiAuto').addEventListener('change', function(){ aiCfg.auto=this.checked; aiSaveCfg(); refreshAiTag(); });",
          "function aiEvaluateWithFrame(cfg, frame, visionUsed){", "function aiCardStateFromResult(res, P){",
          "function aiAutoEvaluate(cfg, frame, tok){", "if(tok!==cardAiToken) return;",
          "const cm=$('cardModal'), cur=cardAiState;", "cur.tok===tok",
          "const r=await aiEvaluateWithFrame(cfg, frame, visionUsed);",
          "aiShowResult(res.obj, res.raw);", "aiSetStatus('自动评估未成功：'+res.error);",
          "cardBuildSeq=0, cardAiState=null, cardAiToken=0;", "cardAiState=ai;",
          "if(buildId!==cardBuildSeq) return false;", "cardSeq++; cardBuildSeq++; cardAiState=null;",
          "const pending=!!(ai && ai.status==='pending');", "b.disabled=pending;",
          "const AI_RESERVE = AI_H ? (AI_H + 22) : 0;",
          "const aiView=aiState ? aiViewFromState(aiState) : null;",
          "const aiLayout=aiView ? aiCardLayout(g, aiView, CW, font) : null;",
          "const AI_H=aiLayout ? aiLayout.height : 0;",
          "ai:(aiState ? aiState.status : 'none'), aiText:aiView ? aiViewPlainText(aiView) : '', aiTag:aiTag, height:H",
          "'AI 摄影师建议'", "'AI 正在评估这张测光画面…", "'AI 评估未成功：'", "AI 推荐组合：", "注意与提醒："]:
    check("2.0.39 页面含 %s" % s[:56], s in page)
check("折叠按钮只收起配置区（自动评估开关始终可见）；折叠/自动均持久化",
      "if(body) body.classList.toggle('folded', aiCfgFolded);" in page
      and 'aiAuto' in page.split('id="aiCfgBody"')[0] and 'id="aiCfgBody"' in page
      and "localStorage.getItem('mini99_ai_fold')==='1'" in page
      and "aiCfg.auto=this.checked; aiSaveCfg(); refreshAiTag();" in page)
check("自动评估：卡片先 pending、保存禁用；结果回来后按 tok 重画同一张卡并写入 AI 段",
      "showParamCard(frame||'', {status:'pending', tag:'评估中…', tok:myTok});" in page
      and "if(cm && cm.classList.contains('on') && cur && cur.tok===tok){" in page
      and "st.tok=tok;\n      showParamCard(frame||'', st);" in page
      and "status==='pending' ? String(st.advice||'AI 正在评估这张测光画面…" in page)
check("自动评估结果同步到 hero AI 区（可手动采用）且失败时清空建议",
      "aiShowResult(res.obj, res.raw);" in page
      and "} else {\n      aiClearResult();\n      aiSetStatus('自动评估未成功：'+res.error);\n    }" in page
      and "aiClearResult();\n    aiSetStatus('自动评估未成功：'+((e&&e.message)?e.message:String(e)));" in page)

# ---- 2.0.40 AI 建议完整上卡（不截断）→ 2.0.41 宽容解析 + 阅读版式 → 2.0.42 闪光硬约束 ----
check("2.0.41 AI 建议仍不截断到 10 行，保留 500 行防病态上限（按结构化 layout 高度自然增长）",
      "if(aiLines.length>10)" not in page and "if(aiLines.length>500)" not in page
      and "MAX_LINES=500" in page and "aiLines[499]" not in page
      and "height:Math.ceil(y+38), blocks:blocks" in page and "height:H" in page)
for s in ["function aiAdviceObject(v, depth){", "function aiLooseJson(src){",
          "function aiSalvageStringField(s,key){", "function aiParseAdvice(text){",
          "function aiBuildView(obj, raw, P, M){", "function aiViewFromState(st){",
          "function aiSplitParagraphs(text){", "function aiRecItems(rec, M){",
          "function aiCardLayout(g, view, CW, fontFn){", "function aiDrawCardLayout(g, layout, M, top, CW, fontFn){",
          "const AI_VIEW_FIELDS=[['scene','场景'],['subject','主体'],['weather','天气'],['light','光线'],['color','色彩']];",
          "addLabel('现场判断','#005BBF');", "addLabel('推荐组合','#005BBF');", "addLabel('注意与提醒','#9A4A00');",
          "px:32, lh:54", "type:'fact'", "type:'grid'", "type:'note'",
          "function aiReadableFallback(raw){", "AI 这次的回复格式不完整，已隐藏无法阅读的原始内容。",
          "if(/^[\\{\\[]/.test(s) || /\"(?:scene|subject|weather|light|color|advice|recommend|issues|warnings)\"\\s*:/.test(s)){",
          "aiEl('p','aiPara',p)", "aiEl('li',null,n)",
          "const notes=view.notes.slice();", "aiParagraphs:aiView ? aiView.paragraphs.length : 0"]:
    check("2.0.41 页面含 %s" % s[:56], s in page)
check("2.0.41 卡片版式令牌：正文 32/54、提醒 30/50、参数格 92、段落/判断/提醒分别成块",
      "px:32, lh:54" in page and "px:30, lh:50" in page and "ch=92" in page
      and "addLabel('现场判断'" in page and "addLabel('推荐组合'" in page and "addLabel('注意与提醒'" in page
      and "aiText:aiView ? aiViewPlainText(aiView) : ''" in page)
check("2.0.41 解析器不靠 JSON.stringify 把对象倒出来；模板不拼 innerHTML",
      "JSON.stringify(obj.issues)" not in page and "JSON.stringify(obj.warnings)" not in page
      and "$('aiWarn').innerHTML" not in page and "$('aiCombo').innerHTML" not in page
      and "op.innerHTML" not in page)
check("2.0.41 AI 提示词要求分段短句与合法 JSON（\\n 分段、引号转义、短提醒）",
      "advice 写 2–4 句中文专业意见，用 \\\\n 分成 2–3 个短段" in page
      and "只输出一个合法 JSON 对象" in page and "字符串里的换行必须写成 \\\\n" in page)
for s in ["function isNormalComp(M, comp){", "function sameRuleMode(a, b){",
          "function flashAllowed(M, mode, comp, flash){", "function fixFlashChoice(M, mode, comp, flash){",
          "function flashRulesBrief(M){", "const fixed=fixFlashChoice(M, mode, comp, flash);",
          "if(fixed.flash!==flash){", "id:'flashRuleForced'", "flash:flash, tip:tip, focus:focus",
          "function aiRecSafe(rec, M){", "const safe=obj ? aiRecSafe(obj.recommend,M2) : {rec:null,fixes:[]};",
          "notes:notes, rec:safe.rec};", "const rec=(view && view.rec && typeof view.rec==='object'",
          "L.push('闪光可选值：自动（无显示）/ 开（强制闪光）/ 红眼消除 / 关（以该机型支持为限）。');",
          "if(M.flashRules) L.push('【闪光可用性硬约束（官方说明书表格/脚注，必须逐条遵守）】'+flashRulesBrief(M));",
          "B 门想关闭闪光时 comp 必须写「0」（常规）",
          "模式名填进 comp", "不可选自动闪光，已改为强制闪光（开）", "微距/自拍档下不可用的模式与 L+ 不能推荐",
          "WIDE 400/300 的 0.5–0.9m 为空档、0.4–0.5m 需近摄镜", "没有曝光补偿的机型 comp 只能「—」"]:
    check("2.0.42 页面含 %s" % s[:56], s in page)
check("2.0.42 卡片/页面都走同一份实机可用性修正：B门非正常补偿不会显示为闪光关；view 带修正后的 rec",
      "flashAllowed(M, mode, comp, flash)" in page
      and "aiRecSafe(obj.recommend,M2)" in page
      and "B 门是拍摄模式，不是补偿档" in page
      and "modeB && /B\\s*门|bulb/i.test(comp)" in page)
for s in ["focusSetsMode:true", "macroAutoFlash:true", "macroRestrict:{unavailable:['室内','运动'], fallbackMode:'常规'",
          "flashRules:{noAuto:['B 门'], noOff:['派对','儿童']", "compWithFlash:{mode:'B 门'",
          "flashFocusBrief:", "extraBrief:", "gapHint:", "min:0.9", "min:0.4", "近摄镜/微距",
          "if(M.focusSetsMode) mode=focus.invalid ? '—' : (focus.mode||mode);",
          "if(M.macroRestrict && focus.macro){", "if(M.macroAutoFlash){",
          "if(focus.invalid) warnings.push({id:'focusRange'", "if(focus.invalid) tip+=' 注意：'+focus.hint;",
          "if(M.focusSetsMode) L.push('【模式由镜头焦档决定（没有独立模式键）】'",
          "if(M.macroRestrict) L.push('【微距/自拍档硬约束（必须遵守，不能给出拨不到的设置）】'+M.macroRestrict.brief);",
          "if(M.flashFocusBrief) L.push('【闪光随焦档/模式规则（必须遵守）】'+M.flashFocusBrief);",
          "if(M.extraBrief) L.push('【其它实机约束（必须遵守）】'+M.extraBrief);",
          "按 '+dist+'m 对应的镜头焦档「'+focus.label+'」：模式已改为 '", "按微距档限制：'+from+'不可用，已改为 '"]:
    check("2.0.43 页面含 %s" % s[:58], s in page)
check("2.0.43 焦档即模式：10 个固定焦段机型全部标记 focusSetsMode，模式不再写不存在的自动",
      page.count("focusSetsMode:true") == 10 and "const tm=M.focusSetsMode ? '按镜头焦档（见下）' : t.mode;" in page)
check("2.0.43 能力矩阵覆盖：mini99/mini90 闪光规则、SQ6 微距自动闪光、WIDE 近摄镜/空档、mini7+ 最近 0.6m",
      "macroAutoFlash:true" in page and "0.5–0.9m 没有可用对焦档" in page and "最近对焦 0.6m：比 0.6m 更近一定虚" in page
      and "flashRules:{noAuto:['B 门'], noOff:['派对','儿童']" in page)

# ---- 2.0.44/2.0.45 开场音效：实机快门 + 出相纸短版（Freesound #696764，Headphaze，CC0） ----
for s in ['id="showSplashSound"', "mini99_splash_sound", "function splashSoundOn(){", "function playSplashSound(){",
          "const SPLASH_MS_BASE=2600;", "let splashTimer=null, splashDone=false, splashAudio=null;",
          "splashAudio=new Audio(SPLASH_SOUND_SRC);", "splashAudio.preload='auto';", "splashAudio.play();",
          "function stopSplashSound(){", "stopSplashSound();", "SPLASH_MS_BASE=2600;",
          "splashTimer=setTimeout(hideSplash,SPLASH_MS_BASE);",
          "if(splashSoundOn()){", "playSplashSound().then(function(){ if(splashDone) stopSplashSound(); }).catch(function(){});",
          "剪法：原录音 10.24–10.86s（快门咔哒）接 13.35–15.15s（出纸伺服最饱满的一段），60ms 交叉淡化",
          "开场动画保持原来的 2.6s，不再延长",
          "Freesound #696764", "Headphaze", "CC0 1.0", "公有领域"]:
    check("2.0.45 开场音效页面含 %s" % s[:54], s in page)
check("2.0.45 开场恢复原来的 2.6s：不再延长到 7.8s、不再切「正在出相纸」文案、无 splashTextTimer/SPLASH_MS_SOUND 残留",
      "SPLASH_MS_SOUND" not in page and "SPLASH_TEXT_MS" not in page and "splashTextTimer" not in page
      and "正在出相纸" not in page and "armHide(" not in page and "7.8s" not in page)
check("2.0.45 开场音效开关写入 localStorage 并能读回", "$('showSplashSound').checked = splashSoundOn();" in page
      and "localStorage.setItem('mini99_splash_sound', $('showSplashSound').checked?'1':'0')" in page
      and "localStorage.getItem('mini99_splash_sound')!=='0'" in page)
m_audio = re.search(r"const SPLASH_SOUND_SRC='data:audio/mpeg;base64,([A-Za-z0-9+/=]+)';", page)
audio_bytes = base64.b64decode(m_audio.group(1)) if m_audio else b""
audio_src_path = os.path.join(APP, "audio-src", "instax-shutter-print.mp3")
check("2.0.45 开场实机录音已剪成 2.36s 并以 data URI 内嵌（29,196 B，ID3 MP3，与 audio-src 源文件逐字节一致）",
      len(audio_bytes) == 29196 and audio_bytes[:3] == b"ID3" and os.path.isfile(audio_src_path)
      and open(audio_src_path, "rb").read() == audio_bytes,
      "embedded=%d src=%s" % (len(audio_bytes), os.path.isfile(audio_src_path)))
check("2.0.45 点按跳过会停声：hideSplash() 先 stopSplashSound 再淡出；音效关闭/自动播放被拦不影响 2.6s 动画",
      "function hideSplash(){\n  if(splashDone) return; splashDone=true;" in page
      and "stopSplashSound();\n  startUiEntrance();\n  const sp=$('splash');" in page
      and "splashTimer=setTimeout(hideSplash,SPLASH_MS_BASE);" in page
      and ".catch(function(){ /* 自动播放被拦截" not in page)
# Service Worker 缓存名升级，避免已安装 PWA 继续用旧 index
sw_path = os.path.join(WWW, "sw.js")
check("2.0.71 Service Worker 缓存版本升级到 mini99-v31；不再预缓存已移除的 scan-bg.webp（默认背景已恢复原深色遮罩）",
      os.path.isfile(sw_path) and "const CACHE = 'mini99-v31';" in open(sw_path, encoding="utf-8").read()
      and "'./scan-bg.webp'" not in open(sw_path, encoding="utf-8").read())

# ---- 2.0.46 设置：AI 摄影助手 / 取景框下诊断小字 显示隐藏（放在倒计时模块下面） ----
for s in ['id="showAiBox"', 'id="showFrameDbg"', 'id="showTimer"', "显示 / 隐藏首页的 AI 建议面板（设置里的 AI 配置仍保留）",
          "显示 / 隐藏相机取景框下方的诊断/测试小字",
          "const modMap={showMeter:'secMeter', showDist:'secDist', showTimer:'secTimer', showAiBox:'aiBox'};",
          "function applyFrameDbgVis(){", "['meterDbg','scanDbg'].forEach(id=>{ const el=$(id); if(el) el.style.display = hide ? 'none' : ''; });",
          "localStorage.getItem('mini99_mod_showFrameDbg')", "localStorage.setItem('mini99_mod_showFrameDbg', inp.checked?'1':'0');",
          "localStorage.getItem(key)", "localStorage.setItem(key, inp.checked?'1':'0');"]:
    check("2.0.46 页面含 %s" % s[:58], s in page)
i_timer = page.find('id="showTimer"'); i_ai = page.find('id="showAiBox"'); i_dbg = page.find('id="showFrameDbg"'); i_splash = page.find('id="showSplash"')
check("2.0.46 两个新开关位于设置里倒计时模块之后、开场动画之前", 0 < i_timer < i_ai < i_dbg < i_splash,
      "%s<%s<%s<%s" % (i_timer, i_ai, i_dbg, i_splash))
check("2.0.46 AI 助手隐藏只作用于 #aiBox（设置里的 #aiCfgBody/#aiAsk 保留），不改其它模块",
      "showAiBox:'aiBox'" in page and 'id="aiBox"' in page and 'id="aiCfgBody"' in page
      and "el.style.display = inp.checked ? '' : 'none';" in page and "$('aiBox').style.display" not in page)
check("2.0.46 取景框下小字同时覆盖测光框 #meterDbg 与一键自动框 #scanDbg，不隐藏卡片/主读数",
      "['meterDbg','scanDbg']" in page and "if(el) el.style.display = hide ? 'none' : '';" in page
      and "readout" not in "['meterDbg','scanDbg'].forEach(id=>{ const el=$(id); if(el) el.style.display = hide ? 'none' : ''; });")

# ---- 2.0.47 底部「参考表 · 换算 · 注意事项」标题自动居中 ----
check("2.0.47 底部参考表 details summary 自动居中（display:block、width:100%、text-align:center；不改正文）",
      "details summary{cursor:pointer;list-style:none;display:block;width:100%;text-align:center;font-size:15px;font-weight:600;color:var(--accent)}" in page
      and "details summary::before{content:\"▸ \";transition:transform var(--dur-fast) var(--ease-out);display:inline-block}" in page
      and "details[open] summary::before{transform:rotate(90deg)}" in page)

# ---- 2.0.48 动效优化（应用工坊 @ app-craft polish pass）：令牌、开场/入场、按压、面板进出、减弱动效 ----
for s in ["--ease-out:cubic-bezier(.22,1,.36,1);", "--ease-spring:cubic-bezier(.2,.9,.25,1.08);", "--dur-fast:.15s;", "--dur-mid:.24s;",
          "@keyframes polaroidIn{from{opacity:0;transform:translateY(18px) scale(.96) rotate(-3.4deg)}to{opacity:1;transform:translateY(0) scale(1) rotate(-1.6deg)}}",
          "animation:polaroidIn .62s var(--ease-out) both", "@keyframes softUp{from{opacity:0;transform:translateY(7px)}to{opacity:1;transform:none}}",
          "animation:softUp .45s var(--ease-out) .3s both", "animation:softUp .45s var(--ease-out) .42s both",
          "@keyframes uiRise{from{opacity:0;transform:translateY(10px) scale(.995)}to{opacity:1;transform:none}}",
          "@keyframes uiFade{from{opacity:0;transform:translateY(-4px)}to{opacity:1;transform:none}}",
          "body.ui-enter header .hd{animation:uiFade .34s var(--ease-out) both}",
          "body.ui-enter .shell > *{animation:uiRise .42s var(--ease-out) backwards}",
          "body.ui-enter .shell > *:nth-child(2){animation-delay:45ms}", "body.ui-enter .shell > *:nth-child(6){animation-delay:225ms}",
          "function startUiEntrance(){ document.body.classList.add('ui-enter'); }",
          "function hideSplash(){\n  if(splashDone) return; splashDone=true;\n  if(splashTimer){ clearTimeout(splashTimer); splashTimer=null; }\n  stopSplashSound();\n  startUiEntrance();",
          "splashDone=true; sp.remove(); startUiEntrance();",
          "animation:sheetUp .28s var(--ease-out)", "@keyframes sheetUp{from{transform:translateY(28px);opacity:0}to{transform:none;opacity:1}}",
          "#settingsSheet.closing{pointer-events:none}", "#settingsSheet.closing .sheetCard{animation:sheetDown .16s cubic-bezier(.4,0,1,1) both}",
          "let closingTimer=null;", "sheet.classList.add('closing');", "closingTimer=setTimeout(finishClose,170);",
          "if(reduce){ finishClose(); return; }", "e.key==='Escape'",
          "animation:pop .24s var(--ease-out)", "@keyframes pop{from{transform:translateY(6px) scale(.98);opacity:0}to{transform:none;opacity:1}}",
          ".gear:not(:disabled):active,.aibtn:not(:disabled):not([disabled]):active,.cdBtn:not(:disabled):not([disabled]):active,",
          ".switch:active .track::after{transform:scaleX(1.1)}", ".switch:active input:checked + .track::after{transform:translateX(18px) scaleX(1.1)}",
          "transition:background-color var(--dur-mid) var(--ease-out)", "transition:transform .26s var(--ease-spring)",
          "button:focus-visible,summary:focus-visible,.sw:focus-visible{outline:2px solid var(--accent);outline-offset:2px}",
          "@media (prefers-reduced-motion: reduce){", "*,*::before,*::after{transition-duration:.01ms!important;animation-duration:.01ms!important;animation-iteration-count:1!important;scroll-behavior:auto!important}",
          "body.ui-enter header .hd,body.ui-enter .shell > *{animation:none!important}", "#scanVideo{animation:none!important;filter:none}"]:
    check("2.0.48 动效页面含 %s" % s[:64].replace("\n", "\\n"), s in page)
check("2.0.48 预览测试用旧过渡: transition:all 已清掉（仅显式属性）", ("transition:all" not in page.replace(" ", "")) and ("transition: all" not in page))
check("2.0.48 旧 transform 按压缩放已移除，统一改独立 scale 属性 + reduced-motion 可关闭",
      ".gear:active{transform:scale(.96)}" not in page and ".aibtn:active{transform:scale(.98)}" not in page
      and ".sw:active{transform:scale(.92)}" in page and ".sw:active,.gear:active,.aibtn:active,.cdBtn:active" in page)

# ---- 2.0.49 设置：开机动画相框内容可设为相册图片（页面 + WebView 原生文件选择器） ----
for s in ['id="splashPhotoWrap"', 'id="splashPhotoImg" class="splash-photo" alt="开场相框图片"',
          ".splash-photo{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;display:none}",
          ".photo.custom .splash-photo{display:block}", ".photo.custom .pinner{display:none}",
          '<div class="t">开场相框图片</div>', 'id="splashPickBtn"', '>选择图片</button>',
          'id="splashPickState" class="splashPickState"', 'id="splashPickPreview"', 'id="splashPhotoReset"', '>恢复默认</button>',
          'id="splashFile" class="splashFile" accept="image/*" aria-label="选择开场相框图片"',
          "const SPLASH_PHOTO_KEY='mini99_splash_photo';", "function readSplashPhoto(){", "function applySplashPhoto(url){",
          "function resizeSplashPhoto(file){", "const TW=960, TH=720, ta=TW/TH;", "g.drawImage(img,sx,sy,sw,sh,0,0,TW,TH);",
          "const data=c.toDataURL('image/jpeg',0.82);", "localStorage.setItem(SPLASH_PHOTO_KEY,url);",
          "localStorage.removeItem(SPLASH_PHOTO_KEY);", "resizeSplashPhoto(f).then(function(url){",
          "applySplashPhoto(readSplashPhoto());", "applySplashPhoto('');", "pick.addEventListener('click',function(){ try{ file.click(); }catch(e){} });",
          "pick.textContent='处理中…';", "toast('已设为开场相框图片（下次启动生效）');", "toast('已恢复默认开场显影封面（下次启动生效）');",
          "这张图片无法读取，请换一张 JPG/PNG", "请选择图片文件"]:
    check("2.0.49 页面含 %s" % s[:64], s in page)
m_splash_photo = re.search(r'<div class="photo" id="splashPhotoWrap">(.*?)<div class="pfoot"', page, re.S)
check("2.0.49 相框结构：默认 pinner → 自定义 img#splashPhotoImg → 显影遮罩 milk（自定义图在 milk 下方、pinner 上方）",
      bool(m_splash_photo) and 'class="pinner"' in m_splash_photo.group(1) and 'id="splashPhotoImg"' in m_splash_photo.group(1)
      and '<div class="milk"></div>' in m_splash_photo.group(1)
      and m_splash_photo.group(1).find('class="pinner"') < m_splash_photo.group(1).find('id="splashPhotoImg"') < m_splash_photo.group(1).find('class="milk"'))
for s in ["import android.webkit.WebChromeClient.FileChooserParams;", "private static final int REQ_FILE_CHOOSER = 1003;",
          "private ValueCallback<Uri[]> fileChooserCallback;",
          "public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> filePathCallback, FileChooserParams fileChooserParams)",
          "fileChooserCallback = filePathCallback;", "new Intent(Intent.ACTION_GET_CONTENT)", "intent.addCategory(Intent.CATEGORY_OPENABLE);",
          'intent.setType("image/*");', "intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);",
          'startActivityForResult(Intent.createChooser(intent, "选择相册图片"), REQ_FILE_CHOOSER);',
          "protected void onActivityResult(int requestCode, int resultCode, Intent data)", "if (requestCode == REQ_FILE_CHOOSER)",
          "Uri uri = data.getData();", "if (uri != null) result = new Uri[]{uri};", "cb.onReceiveValue(result);"]:
    check("2.0.49 MainActivity 含 %s" % s[:66], s in ma)
check("2.0.49 原生选图不新增存储权限依赖：使用系统 ACTION_GET_CONTENT + 临时读 URI 授权；取消/销毁时回调 null",
      "READ_MEDIA_IMAGES" not in ma and "READ_EXTERNAL_STORAGE" not in ma and "fileChooserCallback.onReceiveValue(null);" in ma
      and ma.count("fileChooserCallback = null;") >= 3)

# ---- 2.0.50 多机型滤镜：mini99 机身 LED / SQ6 闪光灯滤色片 / SQUARE 2 镜头前色调滤镜 ----
for s in ["filterKind:'led', filterTitle:'色彩效果（mini 99 专属）'", "filterKind:'tint', filterTitle:'色调滤镜（镜头前硬件开关）'",
          "filterKind:'flash', filterTitle:'闪光灯滤色片（随机附 3 片）'",
          "effects:[['S2W','暖调','镜头前暖色滤镜", "['S2C','冷调','镜头前冷色滤镜",
          "effects:[['SQ6O','橙滤片','套在闪光灯上的橙色滤片", "['SQ6P','紫滤片'", "['SQ6G','绿滤片'",
          "S2W: {name:'暖调', showCode:false, kind:'tint', official:true, evBias:0, short:'偏暖'",
          "S2C: {name:'冷调', showCode:false, kind:'tint', official:true, evBias:0, short:'偏冷'",
          "SQ6O: {name:'橙滤片', showCode:false, kind:'flash', official:true, evBias:0, short:'暖橙染色'",
          "SQ6P: {name:'紫滤片', showCode:false, kind:'flash', official:true, evBias:0, short:'紫色染色'",
          "SQ6G: {name:'绿滤片', showCode:false, kind:'flash', official:true, evBias:0, short:'绿色染色'",
          "function filterBaseLabel(M){", "function filterDisplayName(code, M){", "function filterRefRows(M){",
          "if(M.filterKind === 'led' || !M.filterKind) return M.effects;",
          'id="filterLabelText"', "setText('filterLabelText', M.filterLabel || '· 按机型选择可用滤镜');",
          "return '<button type=\"button\" class=\"chip fchip'+(c===filterSel?' on':'')+'\" data-filter=\"'+c+'\">'+filterDisplayName(c,M)+'</button>';",
          "if(fx.kind==='flash' && r.filterActive===false){", "M.filterBaseAdvice || '不偏色，按测光推荐直出；想要风格再选 FG/WT/LB/SM/SP/LL（经验值，非官方）。'",
          "filterActive = !(fx.kind==='flash' && !flashOn(flash));",
          "if(fx.evBias) comp=shiftedComp(comp, fx.evBias);", "id:'filterInactive'", "滤镜状态：",
          "filter:filterCode, filterName:filterName, filterBias:filterBias, filterActive:filterActive};",
          'id="refFxHead"', 'id="refFxNote"', "<th>滤镜</th><th>效果</th><th>画面变化</th>",
          "if((el=$('refFxHead'))) el.textContent = M.filterTitle || '色彩效果（mini 99 专属）';",
          "fillRefTable('refFxSec','refFxBody',filterRefRows(M));",
          "const fxName=hasFx ? filterDisplayName(filterSel,M2) : '—';",
          "const filterInactive=hasFx && filterSel!=='常规' && r.filterActive===false;",
          "const filterLabel=hasFx ? (fxName+(filterInactive?'（未生效）':'')) : '—';",
          "本机型没有可手动选择的滤镜（滤镜 —）", "fsel.kind==='led'", "fsel.kind==='flash'", "只改色调，不改变曝光补偿",
          "if(M.effects) L.push('可用滤镜：'+filterBaseLabel(M)+'（不使用/关闭，return filter 时写 常规 或 '+filterBaseLabel(M)+'）+ '",
          "if(M.filterKind==='flash'){", "if(M.filterKind==='tint'){",
          "当前机型没有可手动选择的滤镜，不能使用 FG/WT/LB/SM/SP/LL、SQ6 闪光滤色片或 SQUARE 2 色调滤镜；recommend.filter 只能是「常规」。",
          "你是一位资深 instax 即时成像摄影师与测光顾问，熟悉富士 instax 各机型（含 mini 99、SQ6、SQUARE 2 等）",
          "mini 99 色彩效果才按 evBias 额外压暗补偿，SQ6 闪光灯滤色片只在闪光触发时染色且暗处可能要自动模式，SQUARE 2 色调滤镜只改色调、不改变补偿",
          "const evUse=trimAdjustedEv(meterAlgoEffectiveEv(ev));\n  const r=recommend(evUse, curDist());", "用户当前手动选择的滤镜 = '+filterDisplayName(filterSel,M)",
          "function aiNormalizeFilter(f, M){", "f==='关闭' || f==='关闭滤镜' || f==='不用滤镜' || f==='无' || f==='Off'",
          "filterDisplayName(code,M)===f || nm.toUpperCase()===up", "applied.push('滤镜 '+filterDisplayName(nf,M));"]:
    check("2.0.50 页面含 %s" % s[:66].replace("\n", "\\n"), s in page)
sq6_block = re.search(r"\n  sq6: \{.*?\n  \},\n  sq1: \{", page, re.S)
sq40_block = re.search(r"\n  sq40: \{.*?\n  \},\n  sq6: \{", page, re.S)
check("2.0.50 滤镜数据落在正确机型：SQ6 带橙/紫/绿闪光滤色片，SQ40 仍无滤镜",
      bool(sq6_block) and "SQ6O" in sq6_block.group(0) and "filterKind:'flash'" in sq6_block.group(0)
      and bool(sq40_block) and "SQ6O" not in sq40_block.group(0) and "effects:null" in sq40_block.group(0))
sq2_block = re.search(r"\n  square2: \{.*?\n  \},\n  sq40: \{", page, re.S)
check("2.0.50 SQUARE 2 模型带 S2W/S2C 镜头前色调滤镜，机制为 tint（evBias 0）",
      bool(sq2_block) and "S2W" in sq2_block.group(0) and "S2C" in sq2_block.group(0) and "filterKind:'tint'" in sq2_block.group(0) and "evBias:0" in page)
check("2.0.50 旧的「仅 mini 99 可滤」「色彩效果只有 mini 99」「无 effects 机型只有常规」等错误/过时文案已清除",
      "仅 mini 99 色彩效果" not in page and "色彩效果只有 mini 99 有" not in page
      and "没有色彩效果拨盘" not in page and "该机型没有色彩效果拨盘" not in page)
check("2.0.50 无滤镜机型（mini12 等）仍保持 effects:null；切机型统一回到常规（不持久化）",
      "effects:null" in page and "filterSel='常规';   /* 用户要求：滤镜每次/切机型都回到常规，不持久化 */" in page)

# ---- 2.0.51 相机兼容：全新安装原生测光权限流 + Camera2 预览尺寸自动回退（原始最高画质优先） ----
for s in ["pendingNativeMeterStart = false;", "cameraPermissionRequestInFlight = false;", "private void startNativeMeterNow() {",
          "pendingNativeMeterStart = true;", "if (!cameraPermissionRequestInFlight) {",
          "requestPermissions(new String[]{Manifest.permission.CAMERA}, REQ_CAMERA);",
          "startNativeMeterNow();", "cameraPermissionRequestInFlight = false;", "if (pendingNativeMeterStart) {",
          "需要相机权限才能打开取景画面", "没有相机权限：请在系统设置允许相机权限后重试"]:
    check("2.0.51 MainActivity 权限流含 %s" % s[:60], s in ma)
check("2.0.51 showMeter 先 placeMeterBox，再检查 CAMERA 权限：未授权则 pendingNativeMeterStart=true 并请求（不重复弹窗），授权后才 meter.stop/start",
      "if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {" in ma
      and ma.count("startNativeMeterNow();") >= 2 and "if (meter != null) meter.stop();" in ma
      and "pendingNativeMeterStart = false;\n                        startNativeMeterNow();" in ma)
check("2.0.51 onRequestPermissionsResult 同时处理 WebView 相机请求与原生测光待启动；拒绝时隐藏 meterBox + 回页面错误",
      "cameraPermissionRequestInFlight = false;\n        boolean granted = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;" in ma
      and "if (pendingNativeMeterStart) {\n            pendingNativeMeterStart = false;\n            if (granted) {\n                startNativeMeterNow();" in ma
      and "if (meterBox != null) meterBox.setVisibility(View.GONE);" in ma)
for s in ["private Size[] previewCandidates = null;", "private int previewCandidateIndex = 0;",
          "if (previewSize == null || previewCandidates == null) {", "previewCandidates = buildPreviewCandidates(map);",
          "private static Size[] buildPreviewCandidates(StreamConfigurationMap map) {", "raw = map.getOutputSizes(SurfaceTexture.class);",
          "raw = map.getOutputSizes(ImageFormat.PRIVATE);", "area < 640L * 480L", "if (ar > 2.0) continue;",
          "Size preferred = chooseSize(raw);", "out.add(preferred);", "if (sameSize(s, preferred)) continue;",
          "private void tryNextPreviewSize(final String reason) {", "previewCandidateIndex + 1 < previewCandidates.length",
          "previewCandidateIndex++;", "previewSize = previewCandidates[previewCandidateIndex];",
          "相机兼容回退：尝试预览", "tryNextPreviewSize(\"相机预览配置失败：所有候选分辨率均不可用\");",
          "tryNextPreviewSize(\"预览启动失败：\" + t);", "tryNextPreviewSize(msg);",
          "previewCandidates = null;", "previewCandidateIndex = 0;", "previewSize = null;",
          "return CaptureRequest.CONTROL_AF_MODE_OFF;", "requestBuilder.set(CaptureRequest.CONTROL_AF_MODE, afMode);",
          "requestBuilder.set(CaptureRequest.CONTROL_AE_MODE, CaptureRequest.CONTROL_AE_MODE_ON);"]:
    check("2.0.51 MeterController 相机兼容含 %s" % s[:62], s in mc)
check("2.0.51 Camera2 首选分辨率仍是原 chooseSize（≤12MP 面积最大），候选第一项=preferred；失败才按面积递减回退，最低 640×480",
      "previewSize = previewCandidates[0];" in mc and mc.find("out.add(preferred);") < mc.find("for (Size s : valid) {")
      and "if (area <= topArea) out.add(s);" in mc and "area < 640L * 480L" in mc)
check("2.0.51 相机路径无新权限申请（Manifest 只保留原 INTERNET/CAMERA/WRITE_EXTERNAL_STORAGE maxSdk28）",
      "READ_MEDIA_IMAGES" not in ma and "READ_EXTERNAL_STORAGE" not in ma and "READ_MEDIA_VIDEO" not in ma)

# ---- 2.0.52 设置：相机权限状态检查/申请/系统设置 + 用途备注 ----
for s in ['id="camPermBadge"', 'id="camPermBtn"', 'id="camPermSysBtn"', 'id="camPermNote"',
          '<div class="t">相机权限 <span class="permBadge" id="camPermBadge">检查中…</span></div>',
          '为什么需要相机权限？', '自动测距要读取手机后置相机的镜头对焦距离', '自动测光要读取相机曝光参数',
          '才会把当前取景缩略图发送给你选择的服务商', '原生相机出错', '发送取景画面', '应用 → 权限 → 相机',
          ".permBadge.ok{color:#1B7F3A;background:rgba(52,199,89,.15)}", ".permBadge.no{color:#B45309;background:rgba(255,149,0,.15)}",
          ".permNote{margin-top:8px;padding:9px 11px;border:1px solid var(--hairline);border-radius:12px;background:var(--bg);font-size:11.5px;line-height:1.6;color:var(--sub)}",
          "let cameraPermGranted=null;", "function updateCameraPermUI(state){", "function refreshCameraPermission(){",
          "function askCameraPermissionFromSettings(){", "window.Mini99_onCameraPermission=function(granted){ updateCameraPermUI(!!granted); };",
          "nat.hasCameraPermission", "nat.requestCameraPermission", "nat.openAppSettings",
          "navigator.permissions.query({name:'camera'})", "getUserMedia({video:{facingMode:'environment'},audio:false})",
          "badge.textContent='已开启'; badge.classList.add('ok');", "badge.textContent='未开启'; badge.classList.add('no');",
          "btn.textContent='重新检查';", "btn.textContent='开启权限';", "btn.textContent='检查权限';",
          "window.addEventListener('focus',refreshCameraPermission);", "document.addEventListener('visibilitychange',function(){ if(!document.hidden) refreshCameraPermission(); });",
          "setTimeout(refreshCameraPermission, 300);", "try{ refreshCameraPermission(); }catch(e){}",
          "请到系统设置 → 应用 → 权限 → 相机 中允许"]:
    check("2.0.52 页面含 %s" % s[:62], s in page)
for s in ["@JavascriptInterface\n        public boolean hasCameraPermission()", "@JavascriptInterface\n        public void requestCameraPermission()",
          "@JavascriptInterface\n        public void openAppSettings()", "private void notifyCameraPermissionState()",
          "Settings.ACTION_APPLICATION_DETAILS_SETTINGS", "Uri.parse(\"package:\" + getPackageName())",
          "notifyCameraPermissionState();",
          "web.onResume();\n            notifyCameraPermissionState();",
          "window.Mini99_onCameraPermission && window.Mini99_onCameraPermission("]:
    check("2.0.52 MainActivity 权限状态桥含 %s" % s[:62].replace("\n", "\\n"), s in ma)
check("2.0.52 权限状态行位于设置顶部（机型说明之后、取景方向之前），下方紧接用途备注",
      0 < page.find('id="modelHint"') < page.find('id="camPermBadge"') < page.find('id="camPermNote"') < page.find('>取景方向</span>'))
check("2.0.52 权限回调/打开设置/获得焦点/重新打开设置都会刷新状态；用途备注不夸大隐私（AI 发送取景时说明缩略图给服务商）",
      "notifyCameraPermissionState();" in ma and "window.addEventListener('focus',refreshCameraPermission);" in page
      and "try{ refreshCameraPermission(); }catch(e){}" in page and "当前取景缩略图" in page and "服务商" in page)

# ---- 2.0.57 一键自动背景：默认恢复原深色遮罩；仅相册自定义背景可铺满；参考图动态圆环已删除 ----
for s in ["#autoScan{position:fixed;inset:0;z-index:80;background:rgba(0,0,0,.55);display:none;align-items:center;justify-content:center;padding:24px;overflow:hidden}",
          ".scanBgAnim{position:absolute;inset:0;z-index:0;display:none;background:#EF37CE center/cover no-repeat;pointer-events:none}",
          "#autoScan.hasCustom{background:#EF37CE}", "#autoScan.hasCustom .scanBgAnim{display:block}",
          ".scanCard{position:relative;z-index:1;background:#fff;border-radius:20px;overflow:hidden;box-shadow:0 16px 60px rgba(0,0,0,.4);width:min(84vw,340px)}",
          ".scanVideoWrap{position:relative;aspect-ratio:var(--frame-ar,46/62);background:#000}", "#scanDbg:empty{display:none}",
          "#autoScan.hasCustom .scanCard{background:transparent;overflow:visible;border-radius:0;box-shadow:none}",
          "#autoScan.hasCustom .scanVideoWrap{border-radius:20px;overflow:hidden;",
          "box-shadow:0 0 0 5px rgba(255,255,255,.92),0 22px 52px rgba(117,0,101,.28)}",
          "#autoScan.hasCustom #scanDbg{display:block;margin-top:8px;border-radius:12px;background:rgba(255,255,255,.86);color:#5B2458;box-shadow:0 8px 20px rgba(117,0,101,.12)}",
          '.scanSwipeHint{position:absolute;left:50%;bottom:22px;', '滑动屏幕可中途退出', 'id="scanSwipeHint"',
          '<div class="scanBgAnim" id="scanBgAnim" aria-hidden="true"></div>',
          '<div class="t">一键自动背景图</div>',
          '默认是原来的深色遮罩；也可从相册选一张自己的图片（只保存本机；未选图时保持深色遮罩）',
          'id="scanBgPickBtn"', 'id="scanBgResetBtn"', 'id="scanBgFile"', 'accept="image/*" aria-label="选择一键自动背景图片"',
          'id="scanBgPickState"', 'id="scanBgPickPreview"', '已更换为相册背景',
          "const SCAN_BG_IMG_KEY='mini99_scan_bg_img';", "function scanBgImgUrl(){", "function applyScanBg(){",
          "const el=$('autoScan'), url=scanBgImgUrl(), anim=$('scanBgAnim');",
          "if(el) el.classList.toggle('hasCustom', !!url);", "anim.classList.toggle('hasCustom', !!url);",
          "anim.style.backgroundImage = url ? 'url(\"'+url+'\")' : '';",
          "function resizeScanBgImg(file){", "const MAX=1600, scale=Math.min(1, MAX/Math.max(iw,ih));",
          "const data=c.toDataURL('image/jpeg',0.86);", "resolve(data);",
          "if(st && pv){", "if(url){ pv.src=url; st.style.display='flex'; }", "pv.removeAttribute('src'); st.style.display='none';",
          "if(rb) rb.style.display=url?'':'none';", "bgPick.addEventListener('click'", "bgFile.addEventListener('change'",
          "resizeScanBgImg(f).then(function(url){", "localStorage.setItem(SCAN_BG_IMG_KEY,url);", "图片太大，无法保存到本机",
          "已更换一键自动背景（下次一键自动生效）", "bgReset.addEventListener('click'", "localStorage.removeItem(SCAN_BG_IMG_KEY);",
          "已恢复默认：一键自动用原来的深色遮罩", "applyScanBg();", 'id="scanVideoWrap"', 'id="scanCard"']:
    check("2.0.57 页面含 %s" % s[:66], s in page)
check("2.0.57 参考图心形圆环/动态背景已彻底删除：无 showScanBg/plainBg/scanBgOn/scanBgSvg/scanRingWave/scanBgBreath/scan-bg.webp；背景层为空 div；无外部图或 SVG 源码",
      all(x not in page for x in ['showScanBg','plainBg','scanBgOn','scanBgSvg','scanRingWave','scanBgBreath','scan-bg.webp','mini99_scan_bg\'','mini99_scan_bg"','stroke="#EF37CE"','scanHeart','scanRingWaves']) and
      not os.path.exists(os.path.join(WWW,'scan-bg.webp')) and not os.path.exists(os.path.join(APP,'art','scan-bg.svg')))
check("2.0.57 设置顺序：取景框下小字 → 一键自动背景图（更换背景/恢复默认/预览）→ 开场动画；已无「一键自动背景」开关",
      0 < page.find('id="showFrameDbg"') < page.find('id="scanBgPickBtn"') < page.find('id="scanBgPickState"') < page.find('id="showSplash"') and
      page.find('id="showScanBg"') < 0)
check("2.0.57 默认样式=原深色遮罩+白卡（#autoScan rgba(0,0,0,.55)、scanCard #fff/圆角/阴影、scanVideoWrap 无圆角），无背景动画；只有 hasCustom 时才显示自定义图/透明卡片/白边圆角相框",
      '#autoScan{position:fixed;inset:0;z-index:80;background:rgba(0,0,0,.55);' in page
      and 'background:#fff;border-radius:20px;overflow:hidden;box-shadow:0 16px 60px rgba(0,0,0,.4)' in page
      and '#autoScan.hasCustom .scanBgAnim{display:block}' in page
      and 'animation:scanBg' not in page and 'animation:scanRing' not in page and '@keyframes scanBg' not in page and '@keyframes scanRing' not in page)
check("2.0.55 退出逻辑接线：startAutoScan 成功→setNativeScanSwipe(true)，失败分支/cancelAutoScan→setNativeScanSwipe(false)；网页 pointer 与原生回调都走 exitAutoScanBySwipe",
      page.find("setNativeScanSwipe(true);") < page.find("if(!meterShow('scanVideo')){")
      and 'function cancelAutoScan(){\n  scanToken++;\n  scanRunning=false;' in page
      and page.count("setNativeScanSwipe(false);") >= 2 and "window.Mini99_onSwipeExit=function(){ exitAutoScanBySwipe(); };" in page)
stop_fn = page[page.find("function stopAutoAiParticipation(){"):page.find("function exitAutoScanBySwipe(){")]
check("2.0.58 退出只中止本次操作：stopAutoAiParticipation 作废 token、取消在途请求、更新状态；绝不碰设置——不含 aiCfg.auto=false、不含 $('aiAuto') 赋值、不含 refreshAiTag/aiSaveCfg/localStorage",
      page.find("function stopAutoAiParticipation(){") > 0 and page.find("function exitAutoScanBySwipe(){") > 0
      and "  cancelAutoScan();\n  stopAutoAiParticipation();\n  toast('已退出自动扫描，本次测光测距与 AI 自动评估已中止');" in page
      and "cardAiToken++;\n  aiCancelPendingRequests('已退出自动扫描');" in stop_fn
      and "本次测光测距与 AI 自动评估已中止；设置保持原样。" in stop_fn
      and "aiCfg.auto=false" not in stop_fn and "$('aiAuto')" not in stop_fn
      and "refreshAiTag" not in stop_fn and "aiSaveCfg" not in stop_fn and "localStorage" not in stop_fn)
check("2.0.58 退出不改设置也不需要恢复：resumeAutoAiForNewScan 已删除；startAutoScan 开头不再改 aiCfg.auto/复选框，设置只由用户改动（aiAuto change→aiSaveCfg）",
      "resumeAutoAiForNewScan" not in page and "async function startAutoScan(){\n  if(scanRunning) return;\n  scanRunning=true;" in page
      and "aiCfg.auto=this.checked; aiSaveCfg(); refreshAiTag();" in page)
for s in ["private boolean scanSwipeActive = false;", "private float scanSwipeStartX = 0f;", "private float scanSwipeStartY = 0f;",
          "if (!scanSwipeActive) return false;", "meterBox.setOnTouchListener(new View.OnTouchListener() {",
          "case MotionEvent.ACTION_DOWN:", "scanSwipeStartX = ev.getRawX();", "scanSwipeStartY = ev.getRawY();",
          "case MotionEvent.ACTION_UP: {", "float dx = ev.getRawX() - scanSwipeStartX;", "float dy = ev.getRawY() - scanSwipeStartY;",
          "float need = 48f * getResources().getDisplayMetrics().density;",
          "if (Math.abs(dx) >= need || Math.abs(dy) >= need) {", "scanSwipeActive = false;",
          'runJs("window.Mini99_onSwipeExit && window.Mini99_onSwipeExit();");',
          "@JavascriptInterface\n        public void setScanSwipeActive(final boolean active) {",
          "scanSwipeActive = active;", "import android.view.MotionEvent;"]:
    check("2.0.55 MainActivity 手划退出含 %s" % s[:60].replace("\n", "\\n"), s in ma)
check("2.0.55 原生触摸仅在 scanSwipeActive 时接管（其他模式 return false 不挡网页操作）；ACTION_UP 达 48dp 才回调，ACTION_CANCEL/未达阈值不退出",
      "if (!scanSwipeActive) return false;" in ma and "float need = 48f * getResources().getDisplayMetrics().density;" in ma
      and "Math.abs(dx) >= need || Math.abs(dy) >= need" in ma and "case MotionEvent.ACTION_CANCEL:" in ma)
check("2.0.55 AI 取消底层：aiCancelPendingRequests 对所有原生等待者 reject 并删除、对 fetch AbortController abort；fetch 完成/异常时清理 map",
      "const aiFetchAborts={};" in page and "Object.keys(aiReqWaiters).forEach(function(id){" in page
      and "w.reject(new Error(reason||'AI 请求已取消'));" in page and "Object.keys(aiFetchAborts).forEach(function(id){" in page
      and "aiFetchAborts[id].abort();" in page and page.count("delete aiFetchAborts[id];") >= 3)
sw_text = open(sw_path, encoding="utf-8").read() if os.path.isfile(sw_path) else ""
check("2.0.55 SW v15 不再预缓存 scan-bg.webp；APK/页面资源校验走统一 assets 比对", "'./scan-bg.webp'" not in sw_text and 'scan-bg.webp' not in page)

# ---- 2.0.61 网络资料测光类型 → 重新设计的辅助线（center/global）+ 对应测光算法开关 + 推荐参数组合说明测光类型与来源 ----
for s in ['<div class="t">测光辅助线</div>',
          '显示 / 隐藏取景框中的测光辅助线（按网络评测资料匹配机型；未找到测光方式依据的机型不显示）',
          '<div class="t">对应测光算法</div>',
          '开启后按当前拍立得机型网络资料对应的测光方式，对取景画面加权后计算推荐参数（如 mini 99 中央重点、SQ6 全局平均）；没有对应算法的机型仍用默认测光',
          'id="showMeterGuide" checked', 'id="showMeterAlgo"', 'id="heroMeterSrc"', 'id="meterAlgoNote"',
          "const METER_GUIDE_BY_MODEL = {mini99:'center', sq6:'global'};",
          "const METER_GUIDE_EVIDENCE = {", "confidence:'中'"]:
    check("2.0.61 页面含 %s" % s[:64], s in page)
for s in ['I found the exposure experience to be very much like an old-school center-weighted meter',
          'The light meter tries to get to an average equivalent of 50% grey.',
          'https://petapixel.com/2024/03/13/the-fujifilm-instax-mini-99-is-a-lot-of-fun/',
          'https://emulsive.org/reviews/camera-reviews/camera-review-fuji-instax-square-sq6-by-raymond-van-mil',
          'PetaPixel · Chris Niccolls · 2024-03-13', 'EMULSIVE · Raymond van Mil · 2018-07-05']:
    check("2.0.61 证据表含原文/来源 %s" % s[:56], s in page)
check("2.0.61 旧官方空映射与旧三型图样整体移除：无 METER_GUIDE_OFFICIAL、mg-line、mg-circle、按官方资料显示；旧手动测光类型选择也不存在",
      all(x not in page for x in ['METER_GUIDE_OFFICIAL', 'mg-line', 'mg-circle', '按官方资料显示', '官方资料未注明测光方式',
                                  'meterTypeSeg', 'meterTypeDesc', 'METER_TYPES', 'METER_TYPE_KEY', 'readMeterType', 'applyMeterType', 'mini99_meter_type']))
check("2.0.61 证据映射只有 2 款：mini99=center（PetaPixel 评测‘很像老式中央重点测光’）、sq6=global（EMULSIVE 评测‘测光表试图取平均 50% 灰’）；其余 12 款无映射，angle 无任何机型",
      "const METER_GUIDE_BY_MODEL = {mini99:'center', sq6:'global'};" in page
      and page.count("METER_GUIDE_BY_MODEL") >= 5
      and "for(const k in METER_GUIDE_BY_MODEL){" in page and "METER_GUIDE_BY_MODEL.hasOwnProperty(k)" in page
      and "return METER_GUIDE_BY_MODEL[k];" in page and "return null;" in page
      and "angle" not in page.split("const METER_GUIDE_BY_MODEL = ")[1].split(";")[0]
      and "METER_GUIDE_EVIDENCE.sq40" not in page and "METER_GUIDE_EVIDENCE.wide400" not in page)
check("2.0.61 辅助线显示条件仍为“有映射 + 设置开启”：applyMeterGuides 计算 active=!!(on && type)，设置 data-mtype/on，标签与说明随类型；无映射/关闭统一 none 并通知原生 none；旧 .ret 仍隐藏",
      "const on=meterGuideEnabled(), type=meterGuideTypeForModel(M), active=!!(on && type);" in page
      and "g.setAttribute('data-mtype', type || 'none');" in page and "g.classList.toggle('on', active);" in page
      and "window.Mini99Native.setMeterGuide(active ? type : 'none')" in page
      and "if(tag) tag.textContent=active ? (METER_GUIDE_TAG[type]||'') : '';" in page
      and "未找到能确定测光方式的网络资料，按规则不显示测光辅助线（仅作曝光参考）。" in page
      and "测光辅助线已在设置中关闭（'+METER_GUIDE_NAMES[type]+'辅助线不显示）。" in page
      and "按网络评测资料显示「'+METER_GUIDE_NAMES[type]+'」辅助线（评测推断，非官方规格；只作取样提示）。" in page
      and '.ret{display:none;position:absolute;left:50%;top:50%;' in page)
gpos = [i for i in range(len(page)) if page.startswith('class="meterGuide"', i)]
check("2.0.61 三个相机框（meterwrap/camwrap/scanVideoWrap）的辅助线 DOM 已按新类型重做：四角取景框 + center 层（径向权重光晕/50% 重点圆/两条权重文字）+ global 层（薄罩/整帧虚线框/3×3 等权取样网格）+ 标签；默认 data-mtype=none、无 on 类",
      len(gpos) == 3 and page.find('id="meterwrap"') < gpos[0] < page.find('id="camwrap"') < gpos[1] < page.find('id="scanVideoWrap"') < gpos[2]
      and page.count('class="meterGuide" data-mtype="none"') == 3 and page.count('class="meterGuide"') == 3
      and page.count('class="mg-corner tl"') == 3 and page.count('class="mg-corner tr"') == 3
      and page.count('class="mg-corner bl"') == 3 and page.count('class="mg-corner br"') == 3
      and page.count('class="mg-layer mg-center"') == 3 and page.count('class="mg-glow"') == 3
      and page.count('class="mg-focus"') == 3 and page.count('class="mg-wt wc"') == 3 and page.count('class="mg-wt wo"') == 3
      and page.count('class="mg-layer mg-global"') == 3 and page.count('class="mg-veil"') == 3
      and page.count('class="mg-frame"') == 3 and page.count('class="mg-grid"') == 3 and page.count('class="mg-tag"') == 3
      and page.count('重点区 50% 圆 · 65% 权重') == 3 and page.count('其余画面 35% 权重') == 3)
check("2.0.61 辅助线 CSS 按新类型重新设计：center=中央 50% 重点圆 + 径向衰减权重光晕（rgba 白 24%→0）+ 权重文字；global=均匀薄罩 + 5% 内缩虚线整帧框 + 11% 内缩的 3×3 等权取样点（background-size 33.3333%）；旧三分网格/圆已删",
      '.meterGuide .mg-focus{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);width:50%;aspect-ratio:1;border:2.5px solid rgba(255,255,255,.95);' in page
      and '.meterGuide .mg-glow{position:absolute;inset:0;background:radial-gradient(circle at 50% 50%,rgba(255,255,255,.24) 0%,rgba(255,255,255,.15) 19%,rgba(255,255,255,.06) 34%,rgba(255,255,255,0) 50%)}' in page
      and '.meterGuide .mg-wt.wc{left:50%;top:43%;' in page and '.meterGuide .mg-wt.wo{left:50%;top:80%;' in page
      and '.meterGuide .mg-veil{position:absolute;inset:0;background:rgba(255,255,255,.07)}' in page
      and '.meterGuide .mg-frame{position:absolute;inset:5%;border:1px dashed rgba(255,255,255,.78);border-radius:4px}' in page
      and '.meterGuide .mg-grid{position:absolute;inset:11%;background-image:radial-gradient(circle,' in page
      and 'background-size:33.3333% 33.3333%;background-position:center;background-repeat:repeat}' in page
      and '.meterGuide .mg-tag{position:absolute;left:50%;bottom:5.5%;' in page
      and '.meterGuide[data-mtype="center"] .mg-center{display:block}' in page
      and '.meterGuide[data-mtype="global"] .mg-global{display:block}' in page
      and '.meterGuide .mg-layer{display:none;position:absolute;inset:0}' in page
      and '.meterGuide.on{display:block}' in page)
check("2.0.61 设置开关「测光辅助线」默认开启不变（!=='0'）；「对应测光算法」默认关闭（仅 '1' 才算开启），切换时写 localStorage 并立即 syncMeterAlgo/updateMeterAlgoNote/render；applyModel 调 applyMeterGuides",
      "function meterGuideEnabled(){ try{ return localStorage.getItem(METER_GUIDE_KEY)!=='0'; }catch(e){ return true; } }" in page
      and "function meterAlgoEnabled(){ try{ return localStorage.getItem(METER_ALGO_KEY)==='1'; }catch(e){ return false; } }" in page
      and "const METER_ALGO_KEY='mini99_meter_algo';" in page
      and "localStorage.setItem(METER_GUIDE_KEY, sw.checked?'1':'0');" in page
      and "localStorage.setItem(METER_ALGO_KEY, aw.checked?'1':'0');" in page
      and "aw.checked=meterAlgoEnabled();" in page and "sw.checked=meterGuideEnabled();" in page
      and "meterAlgoZone=null;" in page and "syncMeterAlgo(); updateMeterAlgoNote(); render();" in page
      and 'id="showMeterGuide" checked' in page and 'id="showMeterAlgo">' in page
      and "try{ applyMeterGuides(M); }catch(e){}" in page and "applyMeterGuides();" in page)
for s in ["function meterSrgbLin(v){", "const r2=Math.pow(0.25*N,2);",
          "const L=0.2126*meterSrgbLin(d[k])+0.7152*meterSrgbLin(d[k+1])+0.0722*meterSrgbLin(d[k+2]);",
          "if(dx*dx+dy*dy<=r2){ sc+=L; nc++; }", "function meterAlgoZoneStats(dataUrl){",
          "function meterAlgoOffset(type, zone){", "const w=0.65*zone.center+0.35*zone.full;",
          "return Math.max(-2.5, Math.min(2.5, Math.log2(w/zone.full)));",
          "function meterAlgoEffectiveEv(baseEv, M){",
          "return Math.max(2, Math.min(16, baseEv + meterAlgoOffset(type, meterAlgoZone)));",
          "async function meterAlgoTick(){", "const frame=await aiCaptureFrame();",
          "const z=await meterAlgoZoneStats(frame);", "if(z && z.full>0) meterAlgoZone=z;",
          "function syncMeterAlgo(){", "meterAlgoTimer=setInterval(function(){ meterAlgoTick(); }, 1500);",
          "function updateMeterAlgoNote(){", "meterAlgoOffset(type, meterAlgoZone)",
          "没有对应的测光算法，推荐参数沿用默认测光。", "与默认整帧平均一致"]:
    check("2.0.61 对应测光算法含 %s" % s[:60], s in page)
check("2.0.61 测光算法接入推荐参数计算：render()/finishAutoScan 用 meterAlgoEffectiveEv(ev) 得到 evShow，recommend(evShow) 算推荐，evVal/照度/scanLive 显示有效 EV；无映射或开关关 → effectiveEv=原 ev（默认测光）",
      "const evShow=trimAdjustedEv(meterAlgoEffectiveEv(ev));" in page and page.count("const evShow=trimAdjustedEv(meterAlgoEffectiveEv(ev));") >= 2
      and "const r=recommend(evShow,curDist());" in page and page.count("const r=recommend(evShow,curDist());") >= 2
      and "setText('evVal', fmtEv(evShow));" in page and "const lux=evToLux(evShow);" in page
      and "setText('scanLive', 'EV '+fmtEv(evShow)+' · '+curDist().toFixed(1)+'m');" in page
      and "if(!meterAlgoEnabled() || !type) return baseEv;" in page
      and "M = M || curModel();\n  const type=meterGuideTypeForModel(M);\n  if(!meterAlgoEnabled() || !type) return baseEv;" in page
      and "return 0;" in page.split("function meterAlgoOffset(type, zone){")[1].split("}")[0]
      and "if(type==='center'){" in page.split("function meterAlgoOffset(type, zone){")[1][:400]
      and "try{ syncMeterAlgo(); }catch(e){}" in page and page.count("try{ syncMeterAlgo(); }catch(e){}") >= 4)
check("2.0.61 推荐参数组合模块（#heroMeterSrc）说明当前拍立得机型的测光类型与来源：updateHeroMeterSource 写入类型名/可信度/来源+URL+评测原文；无依据机型写“资料不足（未映射）”并按默认测光；applyMeterGuides 调用它随切换刷新",
      "function updateHeroMeterSource(M){" in page and "function meterEvidenceForModel(M){" in page
      and "el.innerHTML='测光类型 <b>'+ev.name+'</b>（评测推断 · 可信度'+ev.confidence+'，非官方规格）· 来源 <a href=\"'+ev.url+'\" target=\"_blank\" rel=\"noopener\">'+ev.source+'</a>'" in page
      and "原文：“'+ev.quote+'”" in page
      and "测光类型 <b>资料不足（未映射）</b> · 未找到明确说明测光方式的网络原文 → 不画辅助线；推荐参数按默认测光。" in page
      and "try{ updateHeroMeterSource(M); }catch(e){}" in page
      and '<div class="readout meterSrc" id="heroMeterSrc">测光类型 <b>—</b></div>' in page
      and "METER_GUIDE_EVIDENCE[k] || null" in page)
for s in ["private MeterGuideView meterGuideView;", "private String meterGuideType = \"none\";",
          "meterGuideView = new MeterGuideView(this);", "meterGuideView.setClickable(false);",
          "meterBox.addView(meterGuideView, new FrameLayout.LayoutParams(",
          "private final class MeterGuideView extends View {", "protected void onDraw(Canvas canvas) {",
          "meterHole.isEmpty() || meterHole.width() < 4f || meterHole.height() < 4f",
          "if (!(\"global\".equals(meterGuideType) || \"angle\".equals(meterGuideType) || \"center\".equals(meterGuideType))) return;",
          "\"global\".equals(meterGuideType)", "final float radius = min * (\"angle\".equals(meterGuideType) ? 0.20f : 0.25f);",
          "for (float[] s : brackets) canvas.drawLine(s[0], s[1], s[2], s[3], p);",
          "if (grid != null) {", "if (circle != null) canvas.drawCircle(circle[0], circle[1], circle[2], p);",
          "if (meterGuideView != null) meterGuideView.invalidate();",
          "@JavascriptInterface\n        public void setMeterGuide(final String type) {",
          "final String t = (\"global\".equals(type) || \"angle\".equals(type) || \"center\".equals(type)) ? type : \"none\";",
          "meterGuideView.invalidate();", "import android.graphics.Canvas;", "import android.graphics.Paint;"]:
    check("2.0.61 MainActivity 原生测光辅助线视图（承载 global/center 两种新图样）含 %s" % s[:60].replace("\n", "\\n"), s in ma)
check("2.0.61 原生 View 仍只接受 global/angle/center（其余 none、onDraw 非三类型直接 return；当前只由页面按证据传 global 或 center）；默认 none；叠在 TextureView 上并随 placeMeterBox 重绘",
      'private String meterGuideType = "none";' in ma
      and '("global".equals(type) || "angle".equals(type) || "center".equals(type)) ? type : "none"' in ma
      and 'if (!("global".equals(meterGuideType) || "angle".equals(meterGuideType) || "center".equals(meterGuideType))) return;' in ma
      and ma.find("meterBox.addView(meterView") < ma.find("meterBox.addView(meterGuideView")
      and ma.count("meterGuideView.invalidate();") >= 2)
sw_text = open(sw_path, encoding="utf-8").read() if os.path.isfile(sw_path) else ""
check("2.0.61 SW v21 不引用 scan-bg.webp；页面也无外部背景图", "'./scan-bg.webp'" not in sw_text and 'scan-bg.webp' not in page)

# ---- 2.0.62 全自动（傻瓜）机型：推荐参数组合不显示补偿/焦档/模式/闪光，改「安全快门」红绿状态 + 可以手持/需要支架 ----
for s in ['<div class="tiles" id="manualTiles">', '<div class="safeShutter" id="safeShutter" aria-live="polite">',
          '<div class="ssKicker">安全快门</div>', '<span class="ssIcon" id="ssIcon" aria-hidden="true">✓</span>', 'id="ssBadge"', 'id="ssNote"', 'id="ssAdvice"', 'id="ssExplain"',
          'function isAutoOnlyModel(M){ M = M || curModel(); return !!(M && M.focusSetsMode && !M.comp); }',
          'const SAFE_SHUTTER_SEC = 1/60;', 'function safeShutterStatus(shutterSec, safeSec){',
          'return { safe: shutterSec <= safeSec + 1e-12, sec: shutterSec, safeSec: safeSec };',
          'function updateHeroSafeShutter(r){',
          "const st=safeShutterStatus(r.shutterSec);",
          "if(b) b.textContent = st.safe ? '可以手持' : '需要支架';",
          "if(note) note.textContent = '安全快门 1/60s · ' + (st.safe ? '当前快门够快' : '当前快门偏慢');",
          "shut.classList.toggle('ss-safe', st.safe); shut.classList.toggle('ss-slow', !st.safe);",
          "推荐：可以手持<small>正常握稳，直接按快门就行。</small>",
          "推荐：需要支架 / 三脚架<small>放三脚架，或把相机放稳在桌面上再拍。</small>",
          "try{ updateHeroSafeShutter(r); }catch(e){}",
          "shutter:shutter, shutterSec:(M.fixedShutter||t), comp:comp",
          "if(tiles) tiles.style.display = auto ? 'none' : '';",
          '.hero .shut.ss-safe{color:var(--green)}', '.hero .shut.ss-slow{color:var(--red)}',
          '.safeShutter{display:none;margin-top:14px;', '.safeShutter.on{display:block}', '.safeShutter.slow{background:rgba(255,59,48,.07)',
          '.ssAdvice{font-size:14px;font-weight:700;line-height:1.5;margin-top:8px;color:var(--green)}',
          '.safeShutter.slow .ssAdvice{color:var(--red)}',
          "if(isAutoOnlyModel(M2)){", "安全线 1/60s · '+(st.safe?'当前快门够快':'当前快门偏慢')",
          "safeShutter:(function(){ if(!isAutoOnlyModel(M2)) return null;",
          "const M2=curModel(), evShow=trimAdjustedEv(meterAlgoEffectiveEv(ev)), r=recommend(evShow, curDist());",
          "const fx=FILTERS[filterSel], r=recommend(trimAdjustedEv(meterAlgoEffectiveEv(ev)), curDist());",
          "const evUse=trimAdjustedEv(meterAlgoEffectiveEv(ev));"]:
    check("2.0.62 页面含 %s" % s[:64], s in page)
check("2.0.62 蒸馏数据静态核对：comp:null 共 10 处（9 款全自动 + mini 7+）；focusSetsMode:true 共 10 处（9 款全自动 + WIDE 300）；两者交集＝isAutoOnlyModel 的 9 款；代码用运行时交集而非机型名硬编码",
      page.count('    comp:null,') == 10 and page.count('focusSetsMode:true') == 10
      and "return !!(M && M.focusSetsMode && !M.comp);" in page
      and "mini11 / mini12 / mini13 / mini40 / mini41 / square2 / sq40 / sq1 / wide400" in page)
check("2.0.62 安全快门判定方向正确：shutterSec 是秒数、越小越快，快门时间 ≤ 1/60s 才判安全；hero 的 updateHeroSafeShutter 每帧 render 调用：安全 → 绿(ss-safe/可以手持)，偏慢 → 红(slow/ss-slow/需要支架)，手动档机型恢复四格并清掉红绿类",
      "return { safe: shutterSec <= safeSec + 1e-12, sec: shutterSec, safeSec: safeSec };" in page
      and "try{ updateHeroSafeShutter(r); }catch(e){}" in page
      and "box.classList.toggle('slow', !st.safe);" in page
      and "if(!auto){" in page and "box.classList.remove('on','slow');" in page and "if(shut) shut.classList.remove('ss-safe','ss-slow');" in page)
check("2.0.62 手动档机型（mini99/mini90/SQ6/WIDE 300/mini 7+）的四格数据未被删除：补偿/模式/闪光数据仍在（wide300 有 Lighten/Darken 补偿、SQ6/mini90/mini99 有补偿表、mini7+ 固定 1/60s）；四格文本仍由 render 同步更新（隐藏但保留）",
      "setText('compVal', r.comp);" in page and "setText('focusVal', r.focus.label);" in page
      and "setText('modeVal', r.mode);" in page and "setText('flashVal', r.flash);" in page
      and "comp:[['L','+2/3EV','Lighten 提亮'],['D','−2/3EV','Darken 压暗']]," in page
      and "comp:[['L','+2/3EV','提亮（Lighten）'],['D','−2/3EV','压亮（Darken）']]," in page
      and "fixedShutter:1/60" in page)
sw_text = open(sw_path, encoding="utf-8").read() if os.path.isfile(sw_path) else ""
check("2.0.62 SW v22 不引用 scan-bg.webp；页面也无外部背景图", "'./scan-bg.webp'" not in sw_text and 'scan-bg.webp' not in page)

check("2.0.63 安全快门解释 #ssExplain 不带“白话”前缀：直接写“安全快门就是‘手持还能拍稳’的快门底线…1/60 秒…1/125s 手拿稳就行…1/8s 手一抖就容易糊”；只解释概念、不再重复支架建议；位于建议 #ssAdvice 之后，小字灰色",
      'id="ssExplain"' in page and '白话：' not in page
      and '<div class="ssExplain" id="ssExplain">安全快门就是“手持还能拍稳”的快门底线。实际快门比它快，手拿稳就行；比它慢，手一抖照片就容易糊。</div>' in page
      and '.ssExplain{font-size:12px;line-height:1.65;color:var(--sub);margin-top:10px;padding-top:8px;border-top:1px dashed rgba(0,0,0,.10)}' in page
      and page.find('<div class="ssAdvice" id="ssAdvice">') < page.find('<div class="ssExplain" id="ssExplain">'))
# ---- 2.0.63 全自动机型 hero 阅读优化：标题标签、flex 重排、测光类型压缩、层级排版 ----
for s in ['<h2>推荐参数组合<span class="heroTag" id="heroTag">全自动 · 按快门就行</span></h2>',
          '.heroTag{display:none;margin-left:8px;', '.hero.autoOnly{display:flex;flex-direction:column}',
          '.hero.autoOnly h2{order:1;display:flex;align-items:center}', '.hero.autoOnly .heroTag{display:inline-block}',
          '.hero.autoOnly .bigrow{order:2}', '.hero.autoOnly .safeShutter{order:3}', '.hero.autoOnly .tip{order:4}',
          '.hero.autoOnly #heroGeo{order:5}', '.hero.autoOnly #heroMeterSrc{order:6}', '.hero.autoOnly #filterRow{order:7}',
          '.hero.autoOnly #aiBox{order:8}',
          '.ssKicker{font-size:11px;font-weight:700;letter-spacing:.8px;color:var(--sub)}',
          '.ssHead{display:flex;align-items:center;gap:8px;margin-top:3px}',
          '.ssIcon{flex:0 0 auto;width:24px;height:24px;border-radius:50%;background:var(--green);',
          '.ssBadge{font-size:25px;font-weight:800;letter-spacing:-.3px;color:var(--green);line-height:1.2;white-space:nowrap}',
          '.safeShutter.slow .ssBadge{color:var(--red)}',
          '.safeShutter{display:none;margin-top:14px;border-radius:16px;padding:14px 16px 13px;',
          'border-left:4px solid var(--green)}',
          '.safeShutter.slow{background:rgba(255,59,48,.07);border-color:rgba(255,59,48,.30);border-left-color:var(--red)}',
          '.ssAdvice small{display:block;font-weight:500;font-size:12.5px;color:var(--ink);opacity:.72;margin-top:1px}',
          "if(hero) hero.classList.toggle('autoOnly', auto);",
          "if(ic) ic.textContent = st.safe ? '✓' : '!';",
          "? '推荐：可以手持<small>正常握稳，直接按快门就行。</small>'",
          ": '推荐：需要支架 / 三脚架<small>放三脚架，或把相机放稳在桌面上再拍。</small>';",
          "if(isAutoOnlyModel(M)){", "el.innerHTML='测光类型 <b>未确认</b>（资料不足，按默认测光，不画辅助线）';",
          '2.0.62/2.0.63：全自动机型', '推荐参数组合按「阅读优先」重排']:
    check("2.0.63 页面含 %s" % s[:64], s in page)
check("2.0.63 阅读优化只作用于全自动机型：hero 的 .autoOnly 由 updateHeroSafeShutter 按 isAutoOnlyModel 切换；测光类型压缩只在 isAutoOnlyModel(M) 分支，手动档未映射机型保留原长说明",
      "if(hero) hero.classList.toggle('autoOnly', auto);" in page
      and "if(isAutoOnlyModel(M)){" in page
      and "测光类型 <b>资料不足（未映射）</b> · 未找到明确说明测光方式的网络原文 → 不画辅助线；推荐参数按默认测光。" in page)

check("2.0.63 傻瓜机小贴士/警告白话化：显示层把“按所用焦档保持距离”“按镜头环焦档选距离”“按焦档选距离”“按所用焦档保持合理距离”换成“把镜头环拧到对应档位保持距离 / 拧到对应距离档 / 保持合理距离”；推荐数据 r.tip 原文不改；近摄警告原文改为“把镜头环拧到对应档位并保持合理距离（微距/自拍 0.3m 以上）”",
      ".replace(/按所用焦档保持距离/g,'把镜头环拧到对应档位保持距离')" in page
      and ".replace(/按镜头环焦档选距离/g,'把镜头环拧到对应距离档')" in page
      and ".replace(/按焦档选距离/g,'把镜头环拧到对应距离档')" in page
      and ".replace(/按所用焦档保持合理距离/g,'把镜头环拧到对应档位并保持距离')" in page
      and '近摄+常亮闪光容易过曝——把镜头环拧到对应档位并保持合理距离（微距/自拍 0.3m 以上），别贴太近。' in page
      and "自动曝光；按所用焦档保持距离（普通 0.5m 外 / 特写 0.3–0.5m）；闪光有效 0.3–2.2m。" in page)

check("2.0.64 结论卡精简（删快门参数）：页面与样式中都没有 ssNow（“可以手持 / 需要支架”右侧的快门参数已删，.ssHead 只剩 #ssIcon + #ssBadge）；解释句 #ssExplain 不含数字/时间参数（无 1/60 秒、1/125s、1/8s），只保留概念白话；当前快门仍由顶部大字 #shutterVal 显示并随红绿变色",
      'ssNow' not in page and 'id="ssNow"' not in page
      and '<span class="ssIcon" id="ssIcon" aria-hidden="true">✓</span>\n        <span class="ssBadge" id="ssBadge">可以手持</span>' in page
      and '<div class="ssExplain" id="ssExplain">安全快门就是“手持还能拍稳”的快门底线。实际快门比它快，手拿稳就行；比它慢，手一抖照片就容易糊。</div>' in page
      and '1/60 秒' not in page.split('id="ssExplain"')[1].split('</div>')[0]
      and '1/125s' not in page.split('id="ssExplain"')[1].split('</div>')[0]
      and '1/8s' not in page.split('id="ssExplain"')[1].split('</div>')[0]
      and "setText('shutterVal', r.shutter);" in page
      and "shut.classList.toggle('ss-safe', st.safe); shut.classList.toggle('ss-slow', !st.safe);" in page)

# ---- 2.0.65 个人测光修正拨杆（所有机型，hero 最右 20 格：上增亮 / 下压暗 / 中间 0）+ 设置精细度 + 本地累计 ----
for s in ['<div class="trimLever" id="trimLever" role="slider" tabindex="0"',
          '<span class="tlCap up">＋亮</span>', '<div class="tlRail" id="tlRail">', 'id="tlCells"', 'class="tlZero">0<',
          'id="tlKnob"', 'id="tlVal"', 'id="tlEv"', 'id="tlSum"', '<span class="tlCap dn">−暗</span>',
          "const TRIM_KEY='mini99_trim_v2', TRIM_LEGACY_KEY='mini99_trim_v1', TRIM_STEP_KEY='mini99_trim_step', VISION_KEY='mini99_vision_grade', TRIM_MAX=10;",
          "const TRIM_STEPS=[0.05,0.1,0.2];", "function trimStepEv(){", "function trimAdjustedEv(evBase){",
          "return Math.max(2, Math.min(16, evBase - trimMixedEvFor(curModel())));",
          "function trimKnobFrac(steps){", "function updateTrimUI(){", "function setTrimSteps(steps){",
          "function trimResetCurrent(){",
          "all[key]={ev:target, n:(cur.n||0), log:cur.log, committedEv:cur.committedEv};",
          "rail.addEventListener('pointerdown', function(e){", "lever.addEventListener('keydown', function(e){",
          "if(k==='ArrowUp'||k==='ArrowRight') p+=1;", "else if(k==='0'||k==='Delete'||k==='Backspace') p=0;",
          "const sel=$('trimStepSel');", "const rb=$('trimResetBtn');",
          'id="trimStepSel"', 'id="trimStateNote"', 'id="trimResetBtn"',
          '<div class="t">拨杆精细度</div>',
          '<option value="0.05">细 · 每格 0.05 EV（上下各 ±0.5 EV）</option>',
          '<option value="0.1" selected>标准 · 每格 0.10 EV（上下各 ±1.0 EV）</option>',
          '<option value="0.2">粗 · 每格 0.20 EV（上下各 ±2.0 EV）</option>',
          '本地累计算法修正：拨杆拨动只改当前「机型 × 当前滤镜」项的档位，不计数；只有按下「一键自动」或「测光」并给出推荐结果后，才把当时档位记一次有效累计（次数 +1、写日志）。之后的测光 EV 与推荐参数会自动叠加这份修正（再加下面的个人有效视觉修正档位，见「混合修正」），让结果对齐你手头这台相机的真实出片情况。只存本机、不上传。',
          '清零当前项累计（机型 × 滤镜）', '次调整 · 每格 ',
          '.trimLever{position:absolute;top:50px;right:7px;width:50px;',
          '.tlCells{position:absolute;left:5px;right:5px;top:5px;bottom:5px;display:flex;flex-direction:column;gap:2px}',
          '.tlCell{flex:1 1 0;border-radius:4px;background:rgba(120,120,128,.22);min-height:0}',
          '.tlCell.pos.on{background:var(--orange)}', '.tlCell.neg.on{background:rgba(0,122,255,.55)}',
          '.tlZero{position:absolute;left:50%;top:50%;', '.tlKnob{position:absolute;left:-5px;right:-5px;height:9px;',
          '.hero > h2, .hero > .bigrow, .hero > .tip, .hero > #heroGeo, .hero > #heroMeterSrc,',
          '.hero > #safeShutter, .hero > #manualTiles{margin-right:50px}',
          '.hero{background:linear-gradient(165deg,#ffffff,#F4F8FF);position:relative}']:
    check("2.0.65 页面含 %s" % s[:64], s in page)
check("2.0.65 所有机型（含手动档/傻瓜机）的 hero 最右都有拨杆：无按机型条件隐藏；20 格由 updateTrimUI 生成（i<10 为 pos 增亮格、其余 neg 压暗格），中间 0 标记；方向正确：拖到顶部 frac=0 → +10（增亮）、底部 → −10（压暗）、中间 → 0；上为正/下为负点亮",
      "for(let i=0;i<20;i++){ const c=document.createElement('span'); c.className='tlCell '+(i<10?'pos':'neg'); wrap.appendChild(c); }" in page
      and "if(steps>0) on=(i>=10-steps && i<=9);" in page and "else if(steps<0) on=(i>=10 && i<=9+(-steps));" in page
      and "return Math.round(10 - frac*20);" in page
      and "if(steps>0) return (10-steps+0.5)/20;" in page and "return 0.5;" in page
      and "lever.classList.toggle('trim-up', steps>0); lever.classList.toggle('trim-down', steps<0);" in page
      and "lever.setAttribute('aria-valuenow', String(steps));" in page)
check("2.0.65 个人累计修正接入推荐计算：有效 EV = clamp(测光EV − 累计EV, 2..16)，累计正=更亮 → 用更低 EV 推荐 → 推荐更亮；5 处调用点（render/finishAutoScan/小卡片/滤镜建议/AI 文本）统一套 trimAdjustedEv(meterAlgoEffectiveEv(ev))，updateMeterAlgoNote 也用同值；render 末尾 updateTrimUI；meterAlgoEffectiveEv 本身未改",
      page.count('trimAdjustedEv(meterAlgoEffectiveEv(ev))') == 5
      and "const e=trimAdjustedEv(meterAlgoEffectiveEv(ev, M));" in page
      and "try{ updateTrimUI(); }catch(e){}" in page
      and "return Math.max(2, Math.min(16, evBase - trimMixedEvFor(curModel())));" in page
      and "function meterAlgoEffectiveEv(baseEv, M){" in page)
check("2.0.67 本地累计记录改为「出结果时提交」：setTrimSteps 只改档位（n/log 不动）；commitTrimOnResult 才是唯一 n+1 与 log 写入（{t,src,d,ev} ≤300 条），精细度 mini99_trim_step 仅接受 0.05/0.1/0.2（默认 0.1），切换不改已累计 EV；清零只删该项；设置 select 变更写存储并刷新",
      "function trimKeyFor(M){ M=M||curModel(); for(const k in MODELS){ if(MODELS.hasOwnProperty(k) && MODELS[k]===M) return k; } return modelKey; }" in page
      and "if(TRIM_STEPS.indexOf(v)>=0) return v; }catch(e){} return 0.1;" in page
      and "localStorage.setItem(TRIM_STEP_KEY, String(v));" in page
      and "delete all[k]; trimSaveAll(all);" in page
      and "log:[{t:Date.now(), src:src||'结果', d:d, ev:cur.ev}].concat(cur.log||[]).slice(0,300)};" in page
      and "sel.value=String(trimStepEv());" in page
      and "toast('已清零当前项 '+trimItemLabel(trimItemKeyFor())+' 的累计修正');" in page)

# ---- 2.0.66 滤镜独立累计（机型×滤镜）+ 个人有效视觉修正档位（中文症状档位）+ 混合修正 + 设置逐项清零 ----
for s in ["const TRIM_KEY='mini99_trim_v2', TRIM_LEGACY_KEY='mini99_trim_v1', TRIM_STEP_KEY='mini99_trim_step', VISION_KEY='mini99_vision_grade', TRIM_MAX=10;",
          "const VISION_STEP_EV=0.1, VISION_MIN=-3, VISION_MAX=3;",
          "const VISION_LABELS={'-3':'高光过曝','-2':'过曝','-1':'整体偏亮','0':'亮度正常','1':'整体偏暗','2':'欠曝','3':'严重欠曝'};",
          "function visionGradeLabel(g){ return VISION_LABELS[String(g)] || ''; }",
          "function visionGrade(){ try{ const g=parseInt(localStorage.getItem(VISION_KEY),10);",
          "function visionEvFor(){ return Math.round(visionGrade()*VISION_STEP_EV*1000)/1000; }",
          "function setVisionGrade(g){", "function trimMixedEvFor(M){ return Math.round((trimEvFor(M) + visionEvFor())*1000)/1000; }",
          "function trimAdjustedEv(evBase){ return Math.max(2, Math.min(16, evBase - trimMixedEvFor(curModel()))); }",
          "function trimFilterCodeFor(M){", "function trimItemKeyFor(M){ return trimKeyFor(M) + '|' + trimFilterCodeFor(M); }",
          "function trimItemLabel(itemKey){", "function trimStateByKey(k){", "function renderTrimItems(){",
          "function trimResetItem(itemKey){", "m[k+'|常规']=old[k];",
          'id="visionGradeSel"', 'id="visionHelp"', 'id="trimItems"', 'id="trimStepSel"',
          '小白照症状选：高光/天空白成一片 → <b>高光过曝</b>（−3 档）',
          '<option value="-3">−3 档 · 高光过曝：高光/天空白成一片（压暗 0.30 EV）</option>',
          '<option value="-2">−2 档 · 过曝：亮部过曝、明显偏亮（压暗 0.20 EV）</option>',
          '<option value="-1">−1 档 · 整体偏亮：比实际略亮（压暗 0.10 EV）</option>',
          '<option value="0" selected>0 档 · 亮度正常：不修正</option>',
          '<option value="1">+1 档 · 整体偏暗：比实际略暗（提亮 0.10 EV）</option>',
          '<option value="2">+2 档 · 欠曝：暗部发黑、明显偏暗（提亮 0.20 EV）</option>',
          '<option value="3">+3 档 · 严重欠曝：暗成一片、细节看不清（提亮 0.30 EV）</option>',
          '<b>混合修正</b>＝当前「机型 × 当前滤镜」的拨杆累计修正 ＋「个人有效视觉修正」的输出值。<b>个人有效视觉模块只输出一个数值</b>（就是你选的档位对应的 EV：如 +2 欠曝 = +0.20 EV）；拨杆累计 ＋ 这个输出值 = 混合修正（一个 EV 数值），输出给算法：有效测光 EV = 测光 EV − 混合修正，再算推荐参数。换机型或换滤镜只换拨杆那一项，视觉输出始终生效；拨杆只改当前项。只存本机、不上传。',
          '累计修正明细', '（每一项独立清零）', '清零当前项累计（机型 × 滤镜）',
          '本地累计算法修正：拨杆拨动只改当前「机型 × 当前滤镜」项的档位，不计数；只有按下「一键自动」或「测光」并给出推荐结果后，才把当时档位记一次有效累计（次数 +1、写日志）。之后的测光 EV 与推荐参数会自动叠加这份修正（再加下面的个人有效视觉修正档位，见「混合修正」），让结果对齐你手头这台相机的真实出片情况。只存本机、不上传。',
          "toast('已清零当前项 '+trimItemLabel(trimItemKeyFor())+' 的累计修正');",
          '.trimItems{', '.trimItem{', '.trimItemClear', 'trimItemLabel(k)', 'trimItemLabel(trimItemKeyFor())']:
    check("2.0.66 页面含 %s" % s[:64], s in page)

check("2.0.66 累计按「机型 × 滤镜」独立：trimFilterCodeFor 当前机型用 filterSel（校验有效性）/其他机型常规，trimItemKeyFor=机型key|滤镜code；trimAll 首次读旧 v1 时迁移为 机型|常规 并删 v1；trimStateByKey/trimStateFor/trimEvFor/trimStepsFor 都走项 key；setTrimSteps 写项 key 的 ev/n/log（≤300 条，按新位置算 ev）",
      "function trimFilterCodeFor(M){" in page and "function trimItemKeyFor(M){ return trimKeyFor(M) + '|' + trimFilterCodeFor(M); }" in page
      and "m[k+'|常规']=old[k];" in page and "localStorage.removeItem(TRIM_LEGACY_KEY);" in page
      and "function trimStateFor(M){ return trimStateByKey(trimItemKeyFor(M)); }" in page
      and "const key=trimItemKeyFor(), all=trimAll(), cur=trimStateByKey(key), step=trimStepEv();" in page
      and "all[key]={ev:target, n:(cur.n||0), log:cur.log, committedEv:cur.committedEv};" in page
      and "function trimResetItem(itemKey){" in page and "function trimResetCurrent(){ return trimResetItem(trimItemKeyFor()); }" in page)

check("2.0.66 个人有效视觉修正档位（全局 −3..+3，每档 0.10 EV，中文症状标签）：visionGrade/visionEvFor/setVisionGrade（0 时删键）/visionGradeLabel；混合修正 trimMixedEvFor = 项累计 + visionEvFor；trimAdjustedEv = clamp(evBase − 混合修正, 2..16) → 5 处推荐入口（render/finishAutoScan/小卡片/滤镜建议/AI 文本）统一生效",
      "function visionGrade(){ try{ const g=parseInt(localStorage.getItem(VISION_KEY),10); if(isFinite(g)) return Math.max(VISION_MIN, Math.min(VISION_MAX, g)); }catch(e){} return 0; }" in page
      and "function visionEvFor(){ return Math.round(visionGrade()*VISION_STEP_EV*1000)/1000; }" in page
      and "if(g===0) localStorage.removeItem(VISION_KEY); else localStorage.setItem(VISION_KEY, String(g));" in page
      and "function trimMixedEvFor(M){ return Math.round((trimEvFor(M) + visionEvFor())*1000)/1000; }" in page
      and "function trimAdjustedEv(evBase){ return Math.max(2, Math.min(16, evBase - trimMixedEvFor(curModel()))); }" in page
      and page.count('trimAdjustedEv(meterAlgoEffectiveEv(ev))') == 5)

check("2.0.66 设置「累计修正明细」：renderTrimItems 列出所有 ev≠0 的项（trimItemLabel：机型 · 滤镜，含 ev/n/格数）+ 每项独立「清零」按钮（.trimItemClear data-tkey）；视觉档位非 0 时多一行「个人有效视觉修正（全局）」+ 自己的清零按钮 #visionClearBtn；空时给“还没有累计”提示；#trimStateNote 显示当前项累计 + 视觉档位 + 混合修正；#trimItems 在 updateTrimUI 里每次刷新",
      "function renderTrimItems(){" in page and 'class="trimItem" data-tkey=' in page and 'class="pickBtn ghost trimItemClear"' in page
      and "个人有效视觉修正（全局）" in page and 'id="visionClearBtn"' in page and "还没有累计" in page
      and "trimResetItem(b.getAttribute('data-tkey'));" in page and "setVisionGrade(0); });" in page
      and "当前项（'+trimItemLabel(trimItemKeyFor())+'）累计：" in page and "→ 混合修正 '+fmtTrimEv(mixed)+' EV" in page
      and "try{ renderTrimItems(); }catch(e){}" in page)

check("2.0.66 中文症状描述档位：7 个 option 保留 value −3..+3，文字改为 高光过曝/过曝/整体偏亮/亮度正常/整体偏暗/欠曝/严重欠曝 并各自带“压暗/提亮 0.xx EV”；#visionHelp 小白速查把症状与档位一一对应；明细视觉行、trimStateNote、拨杆 aria/title 都带症状名（visionGradeLabel）",
      "VISION_LABELS[String(g)]" in page and "visionGradeLabel(g)" in page
      and "小白照症状选" in page and "（压暗 0.30 EV）" in page and "（提亮 0.30 EV）" in page
      and "' 档 '+visionGradeLabel(g)+'</div>" in page
      and "'（'+visionGradeLabel(vg)+' · '+fmtTrimEv(vEv)+' EV）→ 混合修正 '" in page
      and "' '+visionGradeLabel(vg)+' · 混合修正 '" in page and "' '+visionGradeLabel(vg)+' → 混合修正 '" in page)

check("2.0.66 「个人有效视觉」这个模块只输出一个数值（档位 → 单个 EV）：visionEvFor() 单标量；#visionOut 文案「个人有效视觉模块输出：X EV（只此一个数值）· 当前项拨杆累计 X EV → 混合修正 X EV → 算法（有效测光 EV = 测光 EV − 混合修正）」；混合修正 = 拨杆累计 + 这个输出 → trimAdjustedEv = clamp(evBase − mixed)；说明写明“个人有效视觉模块只输出一个数值 / 拨杆累计 ＋ 这个输出值 = 混合修正”",
      "const vo=$('visionOut');" in page and "if(vo) vo.textContent='个人有效视觉模块输出：'+fmtTrimEv(vEv)+' EV（只此一个数值）· 当前项拨杆累计 '+fmtTrimEv(st.ev)+' EV → 混合修正 '+fmtTrimEv(mixed)+' EV → 算法（有效测光 EV = 测光 EV − 混合修正）';" in page
      and 'id="visionOut"' in page and '个人有效视觉模块只输出一个数值' in page and '拨杆累计 ＋ 这个输出值 = 混合修正' in page
      and '个人有效视觉模块输出：0.00 EV（只此一个数值）· 当前项拨杆累计 0.00 EV → 混合修正 0.00 EV → 算法</div>' in page
      and "function trimMixedEvFor(M){ return Math.round((trimEvFor(M) + visionEvFor())*1000)/1000; }" in page)

# ---- 2.0.67 有效累计：拨动不计数，只有一键自动 / 测光给出结果后才记一次 ----
for s in ["function trimPendingFor(M){ const st=trimStateFor(M); return Math.abs(st.ev-st.committedEv)>1e-9; }",
          "function commitTrimOnResult(src){",
          "if(Math.abs(cur.ev-cur.committedEv)<1e-9) return false;",
          "log:[{t:Date.now(), src:src||'结果', d:d, ev:cur.ev}].concat(cur.log||[]).slice(0,300)};",
          "all[key]={ev:target, n:(cur.n||0), log:cur.log, committedEv:cur.committedEv};",
          "try{ commitTrimOnResult('一键自动'); }catch(e){}",
          "try{ commitTrimOnResult('测光'); }catch(e){}",
          "待确认 · 出结果才计次", "次有效累计", "⏳待确认（按一键自动/测光出结果后才记 1 次）",
          '拨杆拨动只改当前「机型 × 当前滤镜」项的档位，不计数；只有按下「一键自动」或「测光」并给出推荐结果后，才把当时档位记一次有效累计',
          '只有「一键自动 / 测光给出结果」后才记一次，拨动不计数']:
    check("2.0.67 页面含 %s" % s[:60], s in page)
check("2.0.67 拨动不计数：setTrimSteps 只保留 n/log/committedEv，不写 Date.now / 不 n+1；commitTrimOnResult 才是唯一 n+1/log 写入（幂等：ev==committedEv 直接 return false）；committedEv 兜底旧数据 = ev；hook 位置：finishAutoScan（一键自动结果）、startAutoMeter 的 sensor.onreading 与相机定时读数（测光）",
      "all[key]={ev:target, n:(cur.n||0), log:cur.log, committedEv:cur.committedEv};" in page
      and "function commitTrimOnResult(src){" in page
      and "if(Math.abs(cur.ev-cur.committedEv)<1e-9) return false;" in page
      and "all[key]={ev:cur.ev, committedEv:cur.ev, n:(cur.n||0)+1," in page
      and page.count("commitTrimOnResult(") >= 4
      and "try{ commitTrimOnResult('一键自动'); }catch(e){}" in page
      and page.count("commitTrimOnResult('测光')") == 2
      and "const cev=(typeof t.committedEv==='number' && isFinite(t.committedEv)) ? Math.max(-2,Math.min(2,t.committedEv)) : ev;" in page
      and "log:[{t:Date.now(), src:src||'结果', d:d, ev:cur.ev}]" in page)

# ---- 2.0.68 设置页二级菜单（5 个分类标签）+ 分页阅读 ----
for s in ['id="setTabs"', 'class="setTab on" role="tab" data-setpane="basic"', 'data-setpane="meter"', 'data-setpane="display"', 'data-setpane="look"', 'data-setpane="ai"',
          'id="setPane-basic"', 'id="setPane-meter"', 'id="setPane-display"', 'id="setPane-look"', 'id="setPane-ai"',
          'aria-label="设置分类"', 'role="tabpanel"', 'id="setPane-basic" data-setpane="basic" role="tabpanel"',
          'function setSettingsTab(name){', 'window.setSettingsTab=setSettingsTab;', "tabs.addEventListener('click', function(e){",
          "tabs.addEventListener('keydown', function(e){", "if(e.key==='ArrowRight') j=(i+1)%list.length;",
          "setSettingsTab(window.__settingsTab||'basic')", "if(window.setSettingsTab) window.setSettingsTab('ai');",
          '.setTabs{display:flex;', '.setTabs::-webkit-scrollbar{display:none}', '.setTab.on{background:var(--accent);',
          '.setPane{display:none}', '.setPane.on{display:block;animation:setPaneIn .18s var(--ease-out) both}', '.setIntro{font-size:12px;',
          '机型 · 相机</button>', '测光 · 修正</button>', '界面显示</button>', '外观 · 开场</button>', 'AI 助手</button>']:
    check("2.0.68 页面含 %s" % s[:60], s in page)
check("2.0.68 设置分 5 个分类面板：basic(机型·相机) / meter(测光·修正) / display(界面显示) / look(外观·开场) / ai(AI 助手)；默认 basic 带 on，其它 setPane 无 on（CSS .setPane 隐藏）；每个分类的内容都被包进对应面板（trimStepSel→meter，showMeter→display，scanBgPickBtn→look，aiProvider→ai，modelSel→basic）",
      page.count('class="setPane') == 5 and page.count('role="tab"') == 5 and page.count('class="setTabs"') == 1 and page.count('data-setpane="') == 10
      and '<div class="setPane on" id="setPane-basic" data-setpane="basic" role="tabpanel"' in page
      and 'id="setPane-meter" data-setpane="meter" role="tabpanel"' in page
      and 'id="setPane-display" data-setpane="display" role="tabpanel"' in page
      and 'id="setPane-look" data-setpane="look" role="tabpanel"' in page
      and 'id="setPane-ai" data-setpane="ai" role="tabpanel"' in page
      and page.index('id="setPane-basic"') < page.index('id="modelSel"') < page.index('id="setPane-display"')
      and page.index('id="setPane-display"') < page.index('id="showMeter"') < page.index('id="setPane-meter"')
      and page.index('id="setPane-meter"') < page.index('id="trimStepSel"') < page.index('id="setPane-look"')
      and page.index('id="setPane-look"') < page.index('id="scanBgPickBtn"') < page.index('id="setPane-ai"')
      and page.index('id="setPane-ai"') < page.index('id="aiProvider"'))
check("2.0.68 设置二级菜单行为：setSettingsTab 切换 .setTab（on/aria-selected/tabindex）与 .setPane（on）、页签 sticky 可横滑、切页回顶、记住 window.__settingsTab（openSheet 恢复）、键盘 ←/→/Home/End 切换、AI 缺 Key 打开设置自动跳 AI 页",
      "tabs.querySelectorAll('.setTab')" in page and "document.querySelectorAll('#settingsSheet .setPane')" in page
      and "b.classList.toggle('on', on);" in page and "b.setAttribute('aria-selected', on?'true':'false');" in page
      and "p.classList.toggle('on', p.getAttribute('data-setpane')===name);" in page
      and "window.__settingsTab=name;" in page and "if(card) card.scrollTop=0;" in page
      and "position:sticky;top:-6px" in page and "overflow-x:auto" in page)

check("2.0.68 app-craft 动效打磨：标签 44px 触控热区、按压缩放 scale:.96（过渡只列 background-color/color/border-color/scale，无 transition:all）、active 页轻阴影、分页进入只动 opacity/transform 且用 --dur-fast/--ease-out 令牌；prefers-reduced-motion 下 .setTab transition:none、.setPane.on animation:none",
      '.setTab{flex:0 0 auto;display:inline-flex;align-items:center;justify-content:center;min-height:44px;' in page
      and '.setTab:active{scale:.96}' in page
      and 'transition:background-color var(--dur-fast) var(--ease-out),border-color var(--dur-fast) var(--ease-out),scale var(--dur-fast) var(--ease-out)}' in page
      and 'transition:all' not in page.split('.setTabs{')[1].split('.setIntro{')[0]
      and '.setTab.on{background:var(--accent);border-color:var(--accent);color:#fff;box-shadow:0 2px 8px rgba(0,122,255,.22)}' in page
      and '@keyframes setPaneIn{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}' in page
      and '.setTab{transition:none}.setTab:active{scale:none}.setPane.on{animation:none}' in page
      and 'padding:7px 12px;font-size:12.5px;' in page and '.setTabs{display:flex;gap:6px;overflow-x:auto;' in page
      and 'transition:background-color var(--dur-fast) var(--ease-out),border-color var(--dur-fast) var(--ease-out),scale var(--dur-fast) var(--ease-out)}' in page
      and ',color var(' not in page.split('.setTab{flex:0 0 auto')[1].split('.setTab.on{')[0])

# ---- 2.0.69 主页 + 动效打磨（app-craft 规范） ----
for s in ['.chip:active{scale:.96}', '#filterRow .chip{min-height:40px}', '.aibtn{min-height:44px;touch-action:manipulation}',
          '.hero .ev,.hero .shut,.tile .v{font-variant-numeric:tabular-nums}',
          '.hero .tip,.fadvice,.ssExplain,.row .c,#aiOpinion,#aiStatus{text-wrap:pretty}',
          '.row > div{min-width:0}', '#aiResult{animation:softUp .22s var(--ease-out) both}',
          '@media (hover:hover) and (pointer:fine){',
          '.chip:not(.on):hover{background:rgba(0,122,255,.06);border-color:rgba(0,122,255,.35)}',
          '.card{transition:box-shadow var(--dur-mid) var(--ease-out)}',
          '.card:hover{box-shadow:0 1px 2px rgba(0,0,0,.04),0 10px 28px rgba(16,24,40,.08)}',
          'transition:background-color var(--dur-fast) var(--ease-out),border-color var(--dur-fast) var(--ease-out),color var(--dur-fast) var(--ease-out),scale var(--dur-fast) var(--ease-out);font:inherit;color:var(--ink)}',
          'min-height:36px;display:inline-flex;align-items:center;justify-content:center;']:
    check("2.0.69 页面含 %s" % s[:58], s in page)
check("2.0.69 主页动效打磨符合 app-craft：chip 按压 scale:.96 且过渡含 scale（无 transition:all）；hover 规则只在 @media (hover:hover) and (pointer:fine) 内；文本换行 pretty；数字 tabular-nums；AI 结果出现用 softUp（只 opacity/transform）；reduced-motion 由全局 * 降级 + settings 标签显式关",
      '.chip:active{scale:.96}' in page and 'transition:all' not in page.split('.chip{')[1].split('.chip.on{')[0]
      and page.index('@media (hover:hover) and (pointer:fine){') < page.index('.chip:not(.on):hover{')
      and 'text-wrap:pretty' in page and 'font-variant-numeric:tabular-nums' in page
      and '@keyframes softUp{from{opacity:0;transform:translateY(7px)}to{opacity:1;transform:none}}' in page
      and 'transition-duration:.01ms!important' in page)

# ---- 2.0.70 测光过程对焦音效 + 测光完成震动 ----
for s in ["const FOCUS_SOUND_KEY='mini99_focus_sound', METER_VIBRATE_KEY='mini99_meter_vibrate';",
          'function focusSoundOn(){', 'function meterVibrateOn(){', 'function ensureMeterAudio(){', 'function playFocusSound(){', 'function vibrateMeterDone(){',
          'o.frequency.linearRampToValueAtTime(f1, t0+when+dur);', 'chirp(760,1320,0.09,0.22,0);', 'chirp(1320,1760,0.08,0.20,0.13);',
          'window.Mini99Native.vibrate(35)', 'navigator.vibrate(35)',
          "try{ playFocusSound(); }catch(e){}   /* 2.0.70：测光（一键自动）开始 → 对焦音效 */",
          "try{ playFocusSound(); }catch(e){}   /* 2.0.70：测光（自动测光）开始 → 对焦音效 */",
          "try{ vibrateMeterDone(); }catch(e){}   /* 2.0.70：测光完成 → 手机震动 */",
          'markMeterDone();   /* 2.0.70：自动测光首个有效读数 → 测光完成震动（只一次） */',
          'window.__meterVibArmed=true;', 'if(window.__meterVibArmed){ window.__meterVibArmed=false; try{ vibrateMeterDone(); }catch(e){} }',
          'id="showFocusSound"', 'id="showMeterVibrate"', '<div class="t">对焦音效</div>', '<div class="t">测光完成震动</div>',
          'fs.checked=focusSoundOn();', 'mv.checked=meterVibrateOn();',
          "localStorage.setItem(FOCUS_SOUND_KEY, fs.checked?'1':'0');", "localStorage.setItem(METER_VIBRATE_KEY, mv.checked?'1':'0');"]:
    check("2.0.70 页面含 %s" % s[:60], s in page)
check("2.0.70 原生震动桥：MainActivity 新增 @JavascriptInterface vibrate(int ms)（Vibrator，API26+ VibrationEffect.createOneShot，旧版 vibrate(d)，无振动器/异常静默）；AndroidManifest 声明 VIBRATE 权限；JS 优先 Mini99Native.vibrate(35) 退回 navigator.vibrate(35)",
      '@JavascriptInterface\n    public void vibrate(final int ms) {' in ma
      and 'import android.os.Vibrator;' in ma and 'import android.os.VibrationEffect;' in ma
      and 'VibrationEffect.createOneShot(d, VibrationEffect.DEFAULT_AMPLITUDE)' in ma and 'v.vibrate(d);' in ma and 'hasVibrator()' in ma
      and '<uses-permission android:name="android.permission.VIBRATE" />' in man
      and 'window.Mini99Native.vibrate(35)' in page and 'navigator.vibrate(35)' in page)
check("2.0.70 音效/震动时机：一键自动开始 → playFocusSound（startAutoScan 开头）；finishAutoScan（出结果）→ vibrateMeterDone；自动测光开始 → playFocusSound（startAutoMeter 开头 + 原生 autoSwitch 分支）；自动测光首个有效读数 → 震动（web 两处 markMeterDone / 原生 onMeterLive __meterVibArmed 一次）",
      "async function startAutoScan(){" in page and page.index("try{ playFocusSound(); }catch(e){}   /* 2.0.70：测光（一键自动）开始 → 对焦音效 */") < page.index("async function finishAutoScan")
      and page.count('playFocusSound()') >= 3 and page.count('vibrateMeterDone()') >= 3
      and page.count('markMeterDone()') >= 2 and '__meterVibArmed' in page)

# ---- 2.0.71 对焦音效改为内嵌 SFXMint 机械对焦马达采样（CC0）----
check("2.0.71 对焦音效内嵌真实采样：FOCUS_SOUND_SRC = data:audio/mpeg;base64,...（SFXMint · Mechanical Camera Focus Motor 01，CC0 1.0）；playFocusSound 先 new Audio(FOCUS_SOUND_SRC).play()、catch 退回 playFocusSynth；playFocusSynth 保留原 WebAudio 合成（createOscillator/chirp）；设置里「对焦音效」说明带 SFXMint 署名",
      "const FOCUS_SOUND_SRC='data:audio/mpeg;base64," in page and "let focusAudio=null;" in page
      and "function playFocusSynth(){" in page and "function playFocusSound(){" in page
      and "if(!focusAudio){ focusAudio=new Audio(FOCUS_SOUND_SRC); focusAudio.preload='auto'; }" in page
      and "focusAudio.currentTime=0;" in page and "const pr=focusAudio.play();" in page
      and "pr.catch(function(){ try{ playFocusSynth(); }catch(e){} })" in page
      and "}catch(e){ return playFocusSynth(); }" in page
      and "createOscillator" in page and "chirp(760,1320,0.09,0.22,0);" in page
      and 'SFXMint · Mechanical Camera Focus Motor 01 · CC0' in page
      and page.count("data:audio/mpeg;base64,") >= 1)

# ---------------------------------------------------------------- MeterMath JVM 单测
javac = os.path.join(JDK, "bin", "javac.exe")
java = os.path.join(JDK, "bin", "java.exe")
outdir = os.path.join(HERE, "out", "java")
shutil.rmtree(outdir, ignore_errors=True)
os.makedirs(outdir)
srcs = [
    os.path.join(JAVA, "MeterMath.java"),
    os.path.join(HERE, "java", "com", "example", "mini99", "MeterMathTest.java"),
]
if os.path.isfile(javac) and os.path.isfile(java):
    r = subprocess.run([javac, "-encoding", "UTF-8", "-d", outdir] + srcs, capture_output=True, timeout=120)
    compiled = r.returncode == 0
    check("MeterMathTest 编译", compiled, r.stderr.decode("utf-8", "replace")[-300:])
    if compiled:
        r = subprocess.run([java, "-cp", outdir, "com.example.mini99.MeterMathTest"],
                           capture_output=True, timeout=120)
        text = r.stdout.decode("utf-8", "replace")
        last = [ln for ln in text.splitlines() if ln.strip()][-1:] or [""]
        check("MeterMath JVM 单测 ALL PASS", r.returncode == 0 and "ALL PASS" in text and "FAIL" not in text,
              last[0])
        print("  MeterMathTest:", last[0])
else:
    check("JDK 可用（javac/java）", False, JDK)

# ---------------------------------------------------------------- 汇总
print("ALL OK" if not fails else ("HAS FAILURES: " + str(len(fails))))
if fails:
    for f in fails:
        print("  - " + f)
    raise SystemExit(1)
