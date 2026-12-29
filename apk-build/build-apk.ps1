# build-apk.ps1 —— 与 build-apk.sh 等价的 Windows PowerShell 版（本机无 bash 时用）
# 版本号从 build-apk.sh 读取，保持单一来源。
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$APP_BUILD = (Get-Location).Path
$REPO = Split-Path $APP_BUILD -Parent
$SDK = if ($env:ANDROID_SDK_ROOT) { $env:ANDROID_SDK_ROOT } elseif ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { Join-Path (Split-Path $REPO -Parent) 'android-app\_sdk' }
$env:ANDROID_SDK_ROOT = $SDK
$BT = Join-Path $SDK 'android-14'
$AJ = Join-Path $SDK 'android-35\android.jar'
$JDK = if ($env:JAVA_HOME) { $env:JAVA_HOME } else { 'C:/Program Files/Microsoft/jdk-17.0.13.11-hotspot' }
$PY = if ($env:PYTHON) { $env:PYTHON } else { 'python' }
$JAVA = Join-Path $JDK 'bin/java.exe'
$JAVAC = Join-Path $JDK 'bin/javac.exe'
$JAR = Join-Path $JDK 'bin/jar.exe'
$AAPT2 = Join-Path $BT 'aapt2.exe'
$AAPT = Join-Path $BT 'aapt.exe'
$ZIPALIGN = Join-Path $BT 'zipalign.exe'
$D8JAR = Join-Path $BT 'lib/d8.jar'
$SIGNJAR = Join-Path $BT 'lib/apksigner.jar'
$sh = Get-Content (Join-Path $APP_BUILD 'build-apk.sh') -Raw -Encoding UTF8
$m = [regex]::Match($sh, '--version-code\s+(\d+)\s+--version-name\s+([0-9.]+)')
if (-not $m.Success) { throw 'build-apk.sh 里找不到版本号' }
$CODE = $m.Groups[1].Value; $VER = $m.Groups[2].Value
$SRC = 'src\main'; $OUT = 'out'; $DIST = 'dist'
$APK = Join-Path $DIST "instax-lightmeter-$VER.apk"
$APK_CN = Join-Path $DIST "instax-测光-$VER.apk"
foreach ($f in @($AAPT2, $AJ, $D8JAR, $SIGNJAR, $ZIPALIGN, $JAVAC)) {
  if (-not (Test-Path $f)) { throw "缺少构建工具: $f" }
}
foreach ($d in @($OUT, $DIST, $SRC)) { if (Test-Path $d) { Remove-Item -Recurse -Force $d } }
foreach ($d in @("$OUT\compiled", "$OUT\classes", "$OUT\dex", "$OUT\gen", "$SRC\assets", $DIST)) { New-Item -ItemType Directory -Force -Path $d | Out-Null }
Copy-Item -Recurse -Force (Join-Path $REPO 'www') "$SRC\assets\www"
& $PY tools/make_icons.py
if ($LASTEXITCODE -ne 0) { throw 'make_icons failed' }
New-Item -ItemType Directory -Force -Path "$OUT\res" | Out-Null
Copy-Item -Recurse -Force 'res\*' "$OUT\res\"
New-Item -ItemType Directory -Force -Path "$OUT\res\raw" | Out-Null
Copy-Item -Force (Join-Path $REPO 'www\index.html') "$OUT\res\raw\index.html"
& $AAPT2 compile --dir "$OUT\res" -o "$OUT\compiled\res.zip"
if ($LASTEXITCODE -ne 0) { throw 'aapt2 compile failed' }
& $AAPT2 link -o "$OUT\base.apk" -I $AJ --manifest AndroidManifest.xml -R "$OUT\compiled\res.zip" -A "$SRC\assets" --java "$OUT\gen" --auto-add-overlay --min-sdk-version 26 --target-sdk-version 34 --version-code $CODE --version-name $VER
if ($LASTEXITCODE -ne 0) { throw 'aapt2 link failed' }
$classes = @("$OUT\gen\com\example\mini99\R.java") + (Get-ChildItem 'java\com\example\mini99\*.java' | ForEach-Object { $_.FullName })
& $JAVAC -source 8 -target 8 -nowarn -encoding UTF-8 -bootclasspath $AJ -classpath $AJ -d "$OUT\classes" @classes
if ($LASTEXITCODE -ne 0) { throw 'javac failed' }
$classFiles = Get-ChildItem "$OUT\classes\com\example\mini99\*.class" | ForEach-Object { $_.FullName }
& $JAVA -cp $D8JAR com.android.tools.r8.D8 --release --min-api 26 --lib $AJ --output "$OUT\dex" @classFiles
if ($LASTEXITCODE -ne 0) { throw 'd8 failed' }
& $JAR uf "$OUT\base.apk" -C "$OUT\dex" classes.dex
if ($LASTEXITCODE -ne 0) { throw 'jar failed' }
& $ZIPALIGN -f -p 4 "$OUT\base.apk" "$OUT\aligned.apk"
if ($LASTEXITCODE -ne 0) { throw 'zipalign failed' }
$KS = Join-Path $APP_BUILD 'mini99-debug.keystore'
if (-not (Test-Path $KS)) {
  $KEYTOOL = Join-Path $JDK 'bin/keytool.exe'
  & $KEYTOOL -genkeypair -keystore $KS -storepass android -keypass android -alias mini99 -dname 'CN=Android Debug,O=Android,C=CN' -keyalg RSA -keysize 2048 -validity 10000 | Out-Null
  if (-not (Test-Path $KS)) { throw 'keystore 生成失败' }
}
& $JAVA -jar $SIGNJAR sign --ks $KS --ks-pass pass:android --key-pass pass:android --ks-key-alias mini99 --v1-signing-enabled true --v2-signing-enabled true --out $APK "$OUT\aligned.apk"
if ($LASTEXITCODE -ne 0) { throw 'apksigner failed' }
Remove-Item -Force "$OUT\aligned.apk", "$OUT\base.apk" -ErrorAction SilentlyContinue
Get-ChildItem $DIST -Filter '*.idsig' -ErrorAction SilentlyContinue | Remove-Item -Force
& $JAVA -jar $SIGNJAR verify --print-certs $APK | Select-Object -First 3
& $AAPT dump badging (Join-Path $DIST "instax-lightmeter-$VER.apk") | Select-Object -First 8
& $AAPT dump resources (Join-Path $DIST "instax-lightmeter-$VER.apk") | Select-String 'raw/index' | Select-Object -First 2
Get-Item $APK | Select-Object Length
Copy-Item -Force $APK $APK_CN
Write-Output "built: $APK"
Write-Output "copy : $APK_CN"

