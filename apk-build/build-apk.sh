#!/usr/bin/env bash
# 构建「Mini99 测光」Android APK（WebView 单页，无 Gradle / 无第三方依赖）
#
# 复用本机已有的 Android 构建工具链（build-tools 34 + platform 35）：
#   aapt2 编译资源 → javac 编译 → d8 生成 dex → jar 塞进 apk → zipalign → apksigner 签名
# 页面来源：../www/index.html。同时放进 assets/www（网页版全量文件）和 res/raw
# （编译进资源表，保证读得到，作为兜底）。
set -euo pipefail
cd "$(dirname "$0")"

APP_BUILD="$(pwd)"
REPO="$(cd .. && pwd)"
SDK="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-$REPO/../android-app/_sdk}}"
BT="$SDK/android-14"
AJ="$SDK/android-35/android.jar"
JDK="${JAVA_HOME:-C:/Program Files/Microsoft/jdk-17.0.13.11-hotspot}"
PY="${PYTHON:-python3}"

JAVA="$JDK/bin/java.exe"
JAVAC="$JDK/bin/javac.exe"
JAR="$JDK/bin/jar.exe"
KEYTOOL="$JDK/bin/keytool.exe"
AAPT2="$BT/aapt2.exe"
ZIPALIGN="$BT/zipalign.exe"
D8JAR="$BT/lib/d8.jar"
SIGNJAR="$BT/lib/apksigner.jar"

SRC="src/main"
OUT="out"
DIST="dist"
APK="$DIST/instax-lightmeter-2.0.71.apk"
APK_CN="$DIST/instax-测光-2.0.71.apk"

for f in "$AAPT2" "$AJ" "$D8JAR" "$SIGNJAR" "$ZIPALIGN" "$JAVAC"; do
  [ -f "$f" ] || { echo "缺少构建工具: $f" >&2; exit 1; }
done

rm -rf "$OUT" "$DIST" "$SRC"
mkdir -p "$OUT/compiled" "$OUT/classes" "$OUT/dex" "$OUT/gen" "$SRC/assets" "$DIST"

# ---- 1. 页面资源 ----------------------------------------------------------
cp -r "$REPO/www" "$SRC/assets/www"
echo "assets: $(find "$SRC/assets" -type f | wc -l) 个文件"

# ---- 2. 图标 --------------------------------------------------------------
"$PY" tools/make_icons.py

# ---- 3. 资源目录（res 源码 + 生成的 raw/index.html） ----------------------
mkdir -p "$OUT/res"
cp -r res/. "$OUT/res/"
mkdir -p "$OUT/res/raw"
cp "$REPO/www/index.html" "$OUT/res/raw/index.html"
echo "res/raw/index.html: $(wc -c < "$OUT/res/raw/index.html") 字节"

# ---- 4. 资源编译 + 链接 ---------------------------------------------------
"$AAPT2" compile --dir "$OUT/res" -o "$OUT/compiled/res.zip"
"$AAPT2" link \
  -o "$OUT/base.apk" \
  -I "$AJ" \
  --manifest AndroidManifest.xml \
  -R "$OUT/compiled/res.zip" \
  -A "$SRC/assets" \
  --java "$OUT/gen" \
  --auto-add-overlay \
  --min-sdk-version 26 --target-sdk-version 34 \
  --version-code 97 --version-name 2.0.71

# ---- 5. Java -> class -> dex ---------------------------------------------
"$JAVAC" -source 8 -target 8 -nowarn -encoding UTF-8 \
  -bootclasspath "$AJ" -classpath "$AJ" \
  -d "$OUT/classes" \
  "$OUT/gen/com/example/mini99/R.java" \
  java/com/example/mini99/*.java

"$JAVA" -cp "$D8JAR" com.android.tools.r8.D8 \
  --release --min-api 26 --lib "$AJ" \
  --output "$OUT/dex" \
  "$OUT"/classes/com/example/mini99/*.class

"$JAR" uf "$OUT/base.apk" -C "$OUT/dex" classes.dex

# ---- 6. 对齐 + 签名 -------------------------------------------------------
"$ZIPALIGN" -f -p 4 "$OUT/base.apk" "$OUT/aligned.apk"

KS="$APP_BUILD/mini99-debug.keystore"
if [ ! -f "$KS" ]; then
  "$KEYTOOL" -genkeypair -v -keystore "$KS" -storepass android -keypass android \
    -alias mini99 -dname "CN=Android Debug,O=Android,C=CN" \
    -keyalg RSA -keysize 2048 -validity 10000 >/dev/null 2>&1
fi

"$JAVA" -jar "$SIGNJAR" sign \
  --ks "$KS" --ks-pass pass:android --key-pass pass:android --ks-key-alias mini99 \
  --v1-signing-enabled true --v2-signing-enabled true \
  --out "$APK" "$OUT/aligned.apk"

rm -f "$OUT/aligned.apk" "$OUT/base.apk" "$DIST"/*.idsig

# ---- 7. 自检 --------------------------------------------------------------
echo
echo "== 签名 =="
"$JAVA" -jar "$SIGNJAR" verify --print-certs "$APK" | head -3
echo
echo "== badging =="
"$BT/aapt.exe" dump badging "$APK" | head -8
echo
echo "== 资源里的 raw/index =="
"$BT/aapt.exe" dump resources "$APK" | grep -i "raw/index" | head -3
echo
ls -lh "$APK"
cp -f "$APK" "$APK_CN"
echo "built: $APK"
echo "copy : $APK_CN"
