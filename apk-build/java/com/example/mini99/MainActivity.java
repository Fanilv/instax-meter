package com.example.mini99;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Outline;
import android.graphics.Paint;
import android.graphics.RectF;
import android.media.MediaScannerConnection;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.provider.MediaStore;
import android.provider.Settings;
import android.util.Base64;
import android.util.Log;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.TextureView;
import android.view.View;
import android.view.ViewOutlineProvider;
import android.view.Window;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebChromeClient.FileChooserParams;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.Charset;
import java.util.HashMap;
import java.util.Iterator;
import java.util.Locale;
import java.util.Map;

/**
 * Mini99 测光 —— 单页网页的 WebView 宿主。
 *
 * 页面从 https://localhost/index.html 进入（安全源，getUserMedia 需要），
 * 内容在 shouldInterceptRequest 里从 assets/www/index.html 直接读，读不到就退到
 * res/raw/index.html（编译进资源表，保证存在）；两者都读不到时显示一张带诊断信息的
 * 错误页，而不是白屏。相机权限走 WebChromeClient.onPermissionRequest + 系统运行时授权。
 */
public class MainActivity extends Activity {

    private static final String TAG = "Mini99";
    private static final String HOST = "localhost";
    private static final String BASE_URL = "https://" + HOST + "/";
    private static final String PAGE_PATH = "/index.html";
    private static final int REQ_CAMERA = 1001;
    private static final int REQ_STORAGE = 1002;
    private static final int REQ_FILE_CHOOSER = 1003;
    private static final String BG = "#F2F2F7";
    private static final Charset UTF8 = Charset.forName("UTF-8");

    private static final Map<String, String> MIME = new HashMap<String, String>();

    static {
        MIME.put("html", "text/html");
        MIME.put("htm", "text/html");
        MIME.put("js", "application/javascript");
        MIME.put("mjs", "application/javascript");
        MIME.put("css", "text/css");
        MIME.put("json", "application/json");
        MIME.put("webmanifest", "application/manifest+json");
        MIME.put("png", "image/png");
        MIME.put("jpg", "image/jpeg");
        MIME.put("jpeg", "image/jpeg");
        MIME.put("webp", "image/webp");
        MIME.put("gif", "image/gif");
        MIME.put("svg", "image/svg+xml");
        MIME.put("ico", "image/x-icon");
        MIME.put("woff", "font/woff");
        MIME.put("woff2", "font/woff2");
        MIME.put("ttf", "font/ttf");
        MIME.put("txt", "text/plain");
    }

    private WebView web;
    private PermissionRequest pendingPermissionRequest;
    /** 2.0.51：原生测光取景等待相机权限；授权后启动，拒绝时回页面错误。 */
    private boolean pendingNativeMeterStart = false;
    /** 已发出 CAMERA 运行时权限请求（WebView getUserMedia 与原生测光共用 REQ_CAMERA，避免重复弹窗）。 */
    private boolean cameraPermissionRequestInFlight = false;
    /** 2.0.49：设置「开场相框图片」的相册选图回调（<input type="file">）。 */
    private ValueCallback<Uri[]> fileChooserCallback;
    private long lastBackPressedAt = 0L;
    /** 2.0.37：Android 8–9 保存参数卡片前等待存储权限的待写图片。 */
    private PendingCardSave pendingCardSave;

    private static class PendingCardSave {
        final String id;
        final byte[] png;
        final String filename;

        PendingCardSave(String id, byte[] png, String filename) {
            this.id = id;
            this.png = png;
            this.filename = filename;
        }
    }

    /** 页面 HTML 的字节缓存，null 表示还没读。 */
    private byte[] pageBytes;
    /** 页面来自哪里（assets / res-raw），用于诊断。 */
    private String pageSource = "(未读取)";
    /** 读取页面时记录的错误，用于诊断。 */
    private String pageError = "";

    private boolean retriedInline = false;

    /** 根布局（用于取整屏尺寸：相机层始终按整屏渲染，再由小窗裁切）。 */
    private FrameLayout theRoot;
    /** 取景框矩形（设备像素，相对屏幕）：整屏渲染的画面只在这个矩形里露出。 */
    private final RectF meterHole = new RectF();
    /** 浮在 WebView 上方的原生相机小窗（整屏渲染 + outline 裁剪到取景框）。 */
    private FrameLayout meterBox;
    private TextureView meterView;
    /** 2.0.59：画在原生相机预览之上的测光类型辅助线（全局网格 / 按角度取样圆 / 中央重点取样圆）。 */
    private MeterGuideView meterGuideView;
    private String meterGuideType = "none";
    private MeterController meter;
    /** 2.0.55：一键自动进行中时为 true；原生预览层全屏接管触摸，手划超过阈值通知网页退出。 */
    private boolean scanSwipeActive = false;
    private float scanSwipeStartX = 0f;
    private float scanSwipeStartY = 0f;
    /** 上次崩溃的堆栈只提示一次。 */
    private boolean crashShown = false;

    /** 最近一次被拦截的请求地址，用于诊断。 */
    private String lastRequest = "(无)";

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        Window window = getWindow();
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        window.setStatusBarColor(Color.parseColor(BG));
        window.setNavigationBarColor(Color.parseColor(BG));
        View decor = window.getDecorView();
        int ui = decor.getSystemUiVisibility();
        ui |= View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            ui |= View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
        }
        decor.setSystemUiVisibility(ui);

        web = new WebView(this);
        web.setBackgroundColor(Color.parseColor(BG));
        web.setOverScrollMode(View.OVER_SCROLL_NEVER);
        web.setVerticalScrollBarEnabled(false);
        web.setHorizontalScrollBarEnabled(false);

        // 根布局：WebView 打底，原生相机小窗浮在它上面（位置/大小由网页传过来）
        FrameLayout root = new FrameLayout(this);
        theRoot = root;
        root.addView(web, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));

        meterBox = new FrameLayout(this);
        meterBox.setBackgroundResource(R.drawable.bg_preview);
        meterBox.setVisibility(View.GONE);
        // 整屏渲染（与 2.0.19 完全一致），用 outline 裁剪把可见区域限制在取景框内：
        // 框外不绘制 → 直接露出下面的网页，页面 UI 正常可见。
        meterBox.setClipToOutline(true);
        meterBox.setOutlineProvider(new ViewOutlineProvider() {
            @Override
            public void getOutline(View v, Outline outline) {
                if (meterHole.isEmpty()) {
                    outline.setRect(0, 0, 0, 0);
                } else {
                    outline.setRect(Math.round(meterHole.left), Math.round(meterHole.top),
                            Math.round(meterHole.right), Math.round(meterHole.bottom));
                }
            }
        });
        meterView = new TextureView(this);
        meterBox.addView(meterView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        // 2.0.59：辅助线 View 叠在 TextureView 之上、meterBox 之内；不改相机预览，也不参与触摸。
        meterGuideView = new MeterGuideView(this);
        meterGuideView.setClickable(false);
        meterGuideView.setFocusable(false);
        meterBox.addView(meterGuideView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        root.addView(meterBox, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        // 2.0.55：一键自动中途手划退出。仅 scanSwipeActive 时接管触摸；其他模式返回 false，不拦截网页操作。
        meterBox.setOnTouchListener(new View.OnTouchListener() {
            @Override
            public boolean onTouch(View v, MotionEvent ev) {
                if (!scanSwipeActive) return false;
                switch (ev.getActionMasked()) {
                    case MotionEvent.ACTION_DOWN:
                        scanSwipeStartX = ev.getRawX();
                        scanSwipeStartY = ev.getRawY();
                        return true;
                    case MotionEvent.ACTION_UP: {
                        float dx = ev.getRawX() - scanSwipeStartX;
                        float dy = ev.getRawY() - scanSwipeStartY;
                        float need = 48f * getResources().getDisplayMetrics().density;
                        if (Math.abs(dx) >= need || Math.abs(dy) >= need) {
                            scanSwipeActive = false;
                            runJs("window.Mini99_onSwipeExit && window.Mini99_onSwipeExit();");
                        }
                        return true;
                    }
                    case MotionEvent.ACTION_CANCEL:
                        return true;
                    default:
                        return true;
                }
            }
        });
        setContentView(root);

        meter = new MeterController(this, meterView, new MeterController.Listener() {
            @Override
            public void onMeterReady() {
                runJs("window.Mini99_onMeterReady && window.Mini99_onMeterReady();");
            }

            @Override
            public void onMeterLive(float meters, float ev) {
                runJs("window.Mini99_onMeterLive && window.Mini99_onMeterLive(" + meters + "," + ev + ");");
            }

            @Override
            public void onMeterError(String message) {
                runJs("window.Mini99_onMeterError && window.Mini99_onMeterError(" + jsonString(message) + ");");
            }

            @Override
            public void onMeterInfo(String info) {
                runJs("window.Mini99_onMeterInfo && window.Mini99_onMeterInfo(" + jsonString(info) + ");");
            }

            @Override
            public void onDeviceRotation(final int deg) {
                runJs("window.Mini99_onDeviceRot && window.Mini99_onDeviceRot(" + deg + ");");
            }
        });

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setSupportZoom(false);
        s.setBuiltInZoomControls(false);
        s.setDisplayZoomControls(false);
        s.setUseWideViewPort(true);
        s.setLoadWithOverviewMode(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);

        web.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                return serve(request.getUrl());
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri url = request.getUrl();
                return url == null || !HOST.equals(url.getHost());
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                super.onPageFinished(view, url);
                sanityCheck(view, url);
                maybeShowCrash(view);
            }
        });

        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onPermissionRequest(PermissionRequest request) {
                handleWebPermissionRequest(request);
            }

            @Override
            public void onPermissionRequestCanceled(PermissionRequest request) {
                if (pendingPermissionRequest == request) {
                    pendingPermissionRequest = null;
                }
            }

            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> filePathCallback, FileChooserParams fileChooserParams) {
                // 2.0.49：网页里的「开场相框图片」按钮触发 <input type="file" accept="image/*">。
                // 用系统文档/相册选择器，不需要申请存储权限（content URI 由系统临时授权）。
                if (fileChooserCallback != null) {
                    fileChooserCallback.onReceiveValue(null);
                    fileChooserCallback = null;
                }
                fileChooserCallback = filePathCallback;
                Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
                intent.addCategory(Intent.CATEGORY_OPENABLE);
                intent.setType("image/*");
                intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, false);
                intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                try {
                    startActivityForResult(Intent.createChooser(intent, "选择相册图片"), REQ_FILE_CHOOSER);
                    return true;
                } catch (Exception e) {
                    fileChooserCallback = null;
                    if (filePathCallback != null) filePathCallback.onReceiveValue(null);
                    Toast.makeText(MainActivity.this, "无法打开相册，请确认系统有图片选择器", Toast.LENGTH_SHORT).show();
                    return false;
                }
            }
        });

        // 原生测距桥：网页点「自动测距」时走原生 Camera2 读镜头焦距
        web.addJavascriptInterface(new NativeBridge(), "Mini99Native");

        if (savedInstanceState != null) {
            web.restoreState(savedInstanceState);
        } else {
            web.loadUrl(BASE_URL + "index.html");
        }
    }

    // ------------------------------------------------------------------ 原生相机小框

    private void runJs(final String js) {
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                if (web != null) {
                    web.evaluateJavascript(js, null);
                }
            }
        });
    }

    /** 网页传过来的已经是「设备像素」（CSS px × window.devicePixelRatio），这里只取整。 */
    private int px(float devicePx) {
        return Math.round(devicePx);
    }

    /** 取景框矩形对到网页给的取景框（设备像素，相对视口）；画面本身按整屏渲染不动。 */
    private void placeMeterBox(float left, float top, float width, float height) {
        if (meterBox == null) {
            return;
        }
        meterHole.set(px(left), px(top), px(left + width), px(top + height));
        if (meter != null) {
            meter.setVisibleRect(meterHole.left, meterHole.top, meterHole.right, meterHole.bottom);
        }
        meterBox.invalidateOutline();
        if (meterGuideView != null) meterGuideView.invalidate();
        meterBox.setVisibility(View.VISIBLE);
    }

    /**
     * 2.0.59：拍立得测光类型辅助线，画在原生相机预览（TextureView）之上、只随取景框 outline 露出：
     * global = 四角框 + 三分网格（两条竖线、两条横线）；angle = 四角框 + 取样圆（直径≈短边 40%）；
     * center = 四角框 + 更大的中央重点圆（直径≈短边 50%）。只做取景辅助，不影响 MeterController 的测光值。
     */
    private final class MeterGuideView extends View {
        private final Paint shadowPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint linePaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final float density;

        MeterGuideView(Context context) {
            super(context);
            density = context.getResources().getDisplayMetrics().density;
            shadowPaint.setStyle(Paint.Style.STROKE);
            shadowPaint.setStrokeCap(Paint.Cap.SQUARE);
            shadowPaint.setColor(0x66000000);
            linePaint.setStyle(Paint.Style.STROKE);
            linePaint.setStrokeCap(Paint.Cap.SQUARE);
            linePaint.setColor(0xEFFFFFFF);
        }

        @Override
        protected void onDraw(Canvas canvas) {
            super.onDraw(canvas);
            if (meterHole.isEmpty() || meterHole.width() < 4f || meterHole.height() < 4f) return;
            if (!("global".equals(meterGuideType) || "angle".equals(meterGuideType) || "center".equals(meterGuideType))) return;
            final float l = meterHole.left, t = meterHole.top, r = meterHole.right, b = meterHole.bottom;
            final float w = r - l, h = b - t, min = Math.min(w, h);
            final float sw = Math.max(1.5f, density * 1.25f);
            final float extra = Math.max(1f, density);
            final float inset = min * 0.075f;
            final float arm = min * 0.12f;
            final float[][] brackets = {
                    {l + inset, t + inset, l + inset + arm, t + inset},
                    {l + inset, t + inset, l + inset, t + inset + arm},
                    {r - inset - arm, t + inset, r - inset, t + inset},
                    {r - inset, t + inset, r - inset, t + inset + arm},
                    {l + inset, b - inset, l + inset + arm, b - inset},
                    {l + inset, b - inset - arm, l + inset, b - inset},
                    {r - inset - arm, b - inset, r - inset, b - inset},
                    {r - inset, b - inset - arm, r - inset, b - inset}
            };
            float[][] grid = null;
            float[] circle = null;
            if ("global".equals(meterGuideType)) {
                final float ex = w * 0.025f, ey = h * 0.06f;
                grid = new float[][]{
                        {l + w / 3f, t + ey, l + w / 3f, b - ey},
                        {l + w * 2f / 3f, t + ey, l + w * 2f / 3f, b - ey},
                        {l + ex, t + h / 3f, r - ex, t + h / 3f},
                        {l + ex, t + h * 2f / 3f, r - ex, t + h * 2f / 3f}
                };
            } else {
                final float radius = min * ("angle".equals(meterGuideType) ? 0.20f : 0.25f);
                circle = new float[]{(l + r) / 2f, (t + b) / 2f, radius};
            }
            for (int pass = 0; pass < 2; pass++) {
                final Paint p = (pass == 0) ? shadowPaint : linePaint;
                p.setStrokeWidth(pass == 0 ? sw + extra * 2f : sw);
                for (float[] s : brackets) canvas.drawLine(s[0], s[1], s[2], s[3], p);
                if (grid != null) {
                    for (float[] s : grid) canvas.drawLine(s[0], s[1], s[2], s[3], p);
                }
                if (circle != null) canvas.drawCircle(circle[0], circle[1], circle[2], p);
            }
        }
    }

    private class NativeBridge {
        @JavascriptInterface
        public void showMeter(final float left, final float top, final float width, final float height) {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    try {
                        placeMeterBox(left, top, width, height);
                        if (meter == null) return;
                        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
                            // 2.0.51：其它机型全新安装时 CAMERA 还没授予——先弹系统授权，授权后再启动原生取景。
                            if (meter != null) meter.stop();
                            pendingNativeMeterStart = true;
                            if (!cameraPermissionRequestInFlight) {
                                cameraPermissionRequestInFlight = true;
                                requestPermissions(new String[]{Manifest.permission.CAMERA}, REQ_CAMERA);
                            }
                            return;
                        }
                        pendingNativeMeterStart = false;
                        startNativeMeterNow();
                    } catch (Throwable t) {
                        Log.e(TAG, "showMeter failed", t);
                        CrashStore.save(MainActivity.this, t);
                        runJs("window.Mini99_onMeterError && window.Mini99_onMeterError("
                                + jsonString("启动原生相机失败：" + t) + ");");
                    }
                }
            });
        }

        @JavascriptInterface
        public void updateMeterRect(final float left, final float top, final float width, final float height) {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    if (meterBox != null && meterBox.getVisibility() == View.VISIBLE) {
                        placeMeterBox(left, top, width, height);
                    }
                }
            });
        }

        @JavascriptInterface
        public void setMeterVisible(final boolean visible) {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    if (meterBox != null) {
                        meterBox.setVisibility(visible ? View.VISIBLE : View.GONE);
                    }
                }
            });
        }

        @JavascriptInterface
        public void setMeterRotation(final int deg) {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    if (meter != null) {
                        meter.setFixedRotation(deg);
                    }
                }
            });
        }

        @JavascriptInterface
        public void setMeterMirror(final boolean on) {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    if (meter != null) {
                        meter.setMirror(on);
                    }
                }
            });
        }

        @JavascriptInterface
        public void hideMeter() {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    pendingNativeMeterStart = false;
                    if (meter != null) {
                        meter.stop();
                    }
                    if (meterBox != null) {
                        meterBox.setVisibility(View.GONE);
                    }
                }
            });
        }

        /** 2.0.52：设置里的「相机权限」状态检测 / 主动申请 / 跳转系统应用设置。 */
        @JavascriptInterface
        public boolean hasCameraPermission() {
            return checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED;
        }

        @JavascriptInterface
        public void requestCameraPermission() {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
                        notifyCameraPermissionState();
                        return;
                    }
                    if (!cameraPermissionRequestInFlight) {
                        cameraPermissionRequestInFlight = true;
                        requestPermissions(new String[]{Manifest.permission.CAMERA}, REQ_CAMERA);
                    }
                }
            });
        }

        @JavascriptInterface
        public void openAppSettings() {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    try {
                        Intent i = new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS);
                        i.setData(Uri.parse("package:" + getPackageName()));
                        startActivity(i);
                    } catch (Throwable t) {
                        Log.w(TAG, "open app settings failed", t);
                        Toast.makeText(MainActivity.this, "无法打开系统设置，请手动到设置→应用→权限中开启相机", Toast.LENGTH_LONG).show();
                    }
                }
            });
        }

        /** 2.0.55：一键自动开始/结束时启停原生触摸手划退出（仅 active 时接管触摸）。 */
        @JavascriptInterface
        public void setScanSwipeActive(final boolean active) {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    scanSwipeActive = active;
                }
            });
        }

        /** 2.0.59：切换取景框辅助线类型：global（全局三分网格）/ angle（按角度取样圆）/ center（中央重点取样圆）。 */
        @JavascriptInterface
        public void setMeterGuide(final String type) {
            final String t = ("global".equals(type) || "angle".equals(type) || "center".equals(type)) ? type : "none";
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    if (!t.equals(meterGuideType)) {
                        meterGuideType = t;
                        if (meterGuideView != null) meterGuideView.invalidate();
                    }
                }
            });
        }

    /** 2.0.70 测光完成震动：原生 Vibrator 单次脉冲（ms 10..2000）；没有振动权限/设备时静默失败。 */
    @JavascriptInterface
    public void vibrate(final int ms) {
        final long d = Math.max(10, Math.min(2000, ms));
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                try {
                    Object vs = getSystemService(Context.VIBRATOR_SERVICE);
                    if (!(vs instanceof Vibrator)) return;
                    Vibrator v = (Vibrator) vs;
                    if (!v.hasVibrator()) return;
                    if (Build.VERSION.SDK_INT >= 26) {
                        v.vibrate(VibrationEffect.createOneShot(d, VibrationEffect.DEFAULT_AMPLITUDE));
                    } else {
                        v.vibrate(d);
                    }
                } catch (Throwable t) { }
            }
        });
    }

        /** 2.0.36 AI 助手：抓一帧当前取景画面（JPEG data URL），经 Mini99_onAiFrame(id, dataUrl) 回传；不可用回传 ""。 */
        @JavascriptInterface
        public void captureMeterFrame(final String id) {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    String dataUrl = "";
                    try {
                        if (meter != null) {
                            dataUrl = meter.captureFrameJpeg(720, 70);
                        }
                    } catch (Throwable t) {
                        Log.w(TAG, "captureMeterFrame failed", t);
                    }
                    runJs("window.Mini99_onAiFrame && window.Mini99_onAiFrame("
                            + jsonString(id) + "," + jsonString(dataUrl) + ");");
                }
            });
        }

        /**
         * 2.0.38 参数小卡片：只截取景框（测光孔）里的画面，JPEG data URL 经同一个 Mini99_onAiFrame 回调。
         * 与 AI 的整帧不同：先整屏抓帧再按 meterHole 裁切，卡片上就是用户测光时看到的那一块。
         */
        @JavascriptInterface
        public void captureCardFrame(final String id) {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    String dataUrl = "";
                    try {
                        if (meter != null) {
                            dataUrl = meter.captureFrameJpeg(1080, 78, true);
                        }
                    } catch (Throwable t) {
                        Log.w(TAG, "captureCardFrame failed", t);
                    }
                    runJs("window.Mini99_onAiFrame && window.Mini99_onAiFrame("
                            + jsonString(id) + "," + jsonString(dataUrl) + ");");
                }
            });
        }

        /**
         * 2.0.36 AI 助手：原生 HTTPS POST 代理（避开 WebView 的 CORS 限制）。
         * 只允许 https://；headersJson 为 JSON 对象（Authorization / x-api-key 等）；
         * 结果经 Mini99_onAiResponse(id, status, body) 回传：网络异常 status=0，body 为错误说明。
         */
        @JavascriptInterface
        public void aiRequest(final String id, final String url, final String headersJson, final String body) {
            if (url == null || !url.startsWith("https://")) {
                runJs("window.Mini99_onAiResponse && window.Mini99_onAiResponse("
                        + jsonString(id) + ",0," + jsonString("AI 接口只允许 https://") + ");");
                return;
            }
            Thread t = new Thread(new Runnable() {
                @Override
                public void run() {
                    int status = 0;
                    String resp;
                    HttpURLConnection conn = null;
                    try {
                        URL u = new URL(url);
                        conn = (HttpURLConnection) u.openConnection();
                        conn.setRequestMethod("POST");
                        conn.setInstanceFollowRedirects(false);
                        conn.setConnectTimeout(15000);
                        conn.setReadTimeout(90000);
                        conn.setDoOutput(true);
                        conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                        conn.setRequestProperty("Accept", "application/json");
                        if (headersJson != null && headersJson.length() > 0) {
                            JSONObject headers = new JSONObject(headersJson);
                            Iterator<String> keys = headers.keys();
                            while (keys.hasNext()) {
                                String k = keys.next();
                                String v = headers.optString(k, "");
                                if (k != null && k.length() > 0 && v.length() > 0) {
                                    conn.setRequestProperty(k, v);
                                }
                            }
                        }
                        byte[] out = (body == null ? "" : body).getBytes(UTF8);
                        conn.setFixedLengthStreamingMode(out.length);
                        conn.connect();
                        OutputStream os = conn.getOutputStream();
                        try {
                            os.write(out);
                            os.flush();
                        } finally {
                            try {
                                os.close();
                            } catch (IOException ignored) {
                                // 忽略关闭异常
                            }
                        }
                        status = conn.getResponseCode();
                        InputStream in = (status >= 400) ? conn.getErrorStream() : conn.getInputStream();
                        resp = readLimited(in, 300000);
                    } catch (Throwable t) {
                        status = 0;
                        resp = "网络请求失败：" + t;
                    } finally {
                        if (conn != null) {
                            conn.disconnect();
                        }
                    }
                    runJs("window.Mini99_onAiResponse && window.Mini99_onAiResponse("
                            + jsonString(id) + "," + status + "," + jsonString(resp) + ");");
                }
            }, "mini99-ai-http");
            t.setDaemon(true);
            t.start();
        }

        /**
         * 2.0.37：把推荐参数小卡片 PNG（data URL）保存到系统相册 Pictures/instax-lightmeter。
         * Android 10+ 用 MediaStore（无需权限）；8–9 先申请 WRITE_EXTERNAL_STORAGE 再写公共目录。
         * 结果经 Mini99_onCardSaved(id, ok, msg) 回传；只有用户点「保存图片」才会调用。
         */
        @JavascriptInterface
        public void saveCardImage(final String id, final String dataUrl, final String filename) {
            final String name = normalizeCardFilename(filename);
            final byte[] png;
            try {
                png = decodeImageDataUrl(dataUrl);
            } catch (Throwable t) {
                runJs("window.Mini99_onCardSaved && window.Mini99_onCardSaved("
                        + jsonString(id) + ",false," + jsonString("图片数据无效：" + t) + ");");
                return;
            }
            if (Build.VERSION.SDK_INT < 29
                    && checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED) {
                pendingCardSave = new PendingCardSave(id, png, name);
                runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        try {
                            requestPermissions(new String[]{Manifest.permission.WRITE_EXTERNAL_STORAGE}, REQ_STORAGE);
                        } catch (Throwable t) {
                            pendingCardSave = null;
                            runJs("window.Mini99_onCardSaved && window.Mini99_onCardSaved("
                                    + jsonString(id) + ",false," + jsonString("申请存储权限失败：" + t) + ");");
                        }
                    }
                });
                return;
            }
            Thread t = new Thread(new Runnable() {
                @Override
                public void run() {
                    saveCardToGallery(id, png, name);
                }
            }, "mini99-card-save");
            t.setDaemon(true);
            t.start();
        }
    }

    /** 解析 data:image/png;base64,... 或 data:image/jpeg;base64,... 为字节。 */
    private static byte[] decodeImageDataUrl(String dataUrl) {
        if (dataUrl == null) {
            throw new IllegalArgumentException("空图片");
        }
        int comma = dataUrl.indexOf(',');
        if (comma < 0) {
            throw new IllegalArgumentException("缺少 data URL 前缀");
        }
        String meta = dataUrl.substring(0, comma);
        if (!meta.startsWith("data:image/") || !meta.contains(";base64")) {
            throw new IllegalArgumentException("只支持 base64 图片 data URL");
        }
        return Base64.decode(dataUrl.substring(comma + 1), Base64.DEFAULT);
    }

    /** 文件名只保留安全字符，保证 .png 结尾、长度受限。 */
    private static String normalizeCardFilename(String name) {
        String n = (name == null) ? "" : name.trim();
        n = n.replaceAll("[^A-Za-z0-9._-]", "_");
        if (n.length() == 0) {
            n = "instax-card";
        }
        if (!n.toLowerCase(Locale.US).endsWith(".png")) {
            n = n + ".png";
        }
        if (n.length() > 80) {
            n = n.substring(n.length() - 80);
        }
        return n;
    }

    private void cardSaved(String id, boolean ok, String msg) {
        runJs("window.Mini99_onCardSaved && window.Mini99_onCardSaved("
                + jsonString(id) + "," + (ok ? "true" : "false") + "," + jsonString(msg) + ");");
    }

    /** 写相册：Android 10+ MediaStore（Pictures/instax-lightmeter）；8–9 写公共 Pictures 后通知媒体扫描。 */
    private void saveCardToGallery(String id, byte[] png, String filename) {
        Uri pendingUri = null;
        try {
            if (Build.VERSION.SDK_INT >= 29) {
                ContentValues values = new ContentValues();
                values.put(MediaStore.Images.Media.DISPLAY_NAME, filename);
                values.put(MediaStore.Images.Media.MIME_TYPE, "image/png");
                values.put(MediaStore.Images.Media.RELATIVE_PATH,
                        Environment.DIRECTORY_PICTURES + "/instax-lightmeter");
                values.put(MediaStore.Images.Media.IS_PENDING, 1);
                Uri uri = getContentResolver().insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values);
                if (uri == null) {
                    throw new IOException("系统相册拒绝写入（MediaStore 返回空）");
                }
                pendingUri = uri;
                OutputStream os = getContentResolver().openOutputStream(uri);
                if (os == null) {
                    throw new IOException("无法打开相册输出流");
                }
                try {
                    os.write(png);
                    os.flush();
                } finally {
                    try {
                        os.close();
                    } catch (IOException ignored) {
                        // 忽略关闭异常
                    }
                }
                ContentValues done = new ContentValues();
                done.put(MediaStore.Images.Media.IS_PENDING, 0);
                getContentResolver().update(uri, done, null, null);
                pendingUri = null;
            } else {
                File dir = new File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_PICTURES),
                        "instax-lightmeter");
                if (!dir.exists() && !dir.mkdirs()) {
                    throw new IOException("无法创建相册目录 " + dir);
                }
                File out = new File(dir, filename);
                FileOutputStream fos = new FileOutputStream(out);
                try {
                    fos.write(png);
                    fos.flush();
                } finally {
                    try {
                        fos.close();
                    } catch (IOException ignored) {
                        // 忽略关闭异常
                    }
                }
                try {
                    MediaScannerConnection.scanFile(MainActivity.this,
                            new String[]{out.getAbsolutePath()}, new String[]{"image/png"}, null);
                } catch (Throwable ignored) {
                    // 扫描失败不影响文件已写入
                }
            }
            cardSaved(id, true, "已保存到相册：Pictures/instax-lightmeter/" + filename);
        } catch (Throwable t) {
            if (pendingUri != null) {
                try {
                    getContentResolver().delete(pendingUri, null, null);
                } catch (Throwable ignored) {
                    // 清理失败忽略
                }
            }
            cardSaved(id, false, "保存失败：" + t);
        }
    }

    /** 读取流，最多 maxBytes 字节（AI 响应可能很大，避免一次读入过多内存）。 */
    private static String readLimited(InputStream in, int maxBytes) throws IOException {
        if (in == null) {
            return "";
        }
        try {
            ByteArrayOutputStream out = new ByteArrayOutputStream(16384);
            byte[] buf = new byte[8192];
            int n;
            int total = 0;
            while ((n = in.read(buf)) > 0) {
                if (total + n > maxBytes) {
                    out.write(buf, 0, maxBytes - total);
                    break;
                }
                out.write(buf, 0, n);
                total += n;
            }
            return new String(out.toByteArray(), UTF8);
        } finally {
            try {
                in.close();
            } catch (IOException ignored) {
                // 忽略关闭异常
            }
        }
    }

    /** 把字符串安全地转成 JS 字符串字面量。 */
    private static String jsonString(String s) {
        if (s == null) {
            return "\"\"";
        }
        StringBuilder sb = new StringBuilder("\"");
        for (int i = 0; i < s.length(); i++) {
            char ch = s.charAt(i);
            switch (ch) {
                case '\\':
                    sb.append("\\\\");
                    break;
                case '"':
                    sb.append("\\\"");
                    break;
                case '\n':
                    sb.append("\\n");
                    break;
                case '\r':
                    break;
                case '\t':
                    sb.append("\\t");
                    break;
                default:
                    if (ch < 32) {
                        sb.append(' ');
                    } else {
                        sb.append(ch);
                    }
            }
        }
        return sb.append('"').toString();
    }

    /** 上次崩溃的堆栈：加载完页面后在网页里弹一条红色提示。 */
    private void maybeShowCrash(final WebView view) {
        if (crashShown) {
            return;
        }
        final String text = CrashStore.read(this);
        if (text == null || text.length() == 0) {
            return;
        }
        crashShown = true;
        CrashStore.clear(this);
        view.postDelayed(new Runnable() {
            @Override
            public void run() {
                if (web == null) {
                    return;
                }
                String js = "window.Mini99_onCrash && window.Mini99_onCrash(" + jsonString(text) + ");";
                web.evaluateJavascript(js, null);
            }
        }, 700L);
    }

    // ------------------------------------------------------------------ 资源服务

    private WebResourceResponse serve(Uri url) {
        if (url == null || !"https".equals(url.getScheme()) || !HOST.equals(url.getHost())) {
            return null;
        }
        String path = url.getPath();
        if (path == null || path.isEmpty() || "/".equals(path)) {
            path = PAGE_PATH;
        }
        if (path.contains("..")) {
            return textResponse(403, "forbidden");
        }
        if (path.endsWith("/")) {
            path = path + "index.html";
        }

        lastRequest = url.toString();

        if (PAGE_PATH.equals(path)) {
            byte[] html = pageBytes();
            if (html != null) {
                return htmlResponse(html, 200, "OK");
            }
            return htmlResponse(diagnosticPage().getBytes(UTF8), 500, "Internal Error");
        }

        // 其余资源（图标 / manifest / sw）走 assets，缺了不影响页面
        try {
            InputStream in = getAssets().open("www" + path);
            return new WebResourceResponse(guessMime(path), "utf-8", in);
        } catch (IOException e) {
            Log.w(TAG, "asset miss: www" + path);
            return textResponse(404, "not found");
        }
    }

    /** 页面 HTML：先 assets，再 res/raw（保证存在），都失败返回 null。 */
    private byte[] pageBytes() {
        if (pageBytes != null) {
            return pageBytes;
        }
        StringBuilder err = new StringBuilder();

        try {
            InputStream in = getAssets().open("www/index.html");
            pageBytes = readAll(in);
            pageSource = "assets/www/index.html";
            Log.i(TAG, "page from assets, " + pageBytes.length + " bytes");
            return pageBytes;
        } catch (IOException e) {
            err.append("assets/www/index.html: ").append(e).append("; ");
        } catch (RuntimeException e) {
            err.append("assets/www/index.html: ").append(e).append("; ");
        }

        try {
            InputStream in = getResources().openRawResource(R.raw.index);
            pageBytes = readAll(in);
            pageSource = "res/raw/index.html";
            Log.w(TAG, "page from res/raw fallback, " + pageBytes.length + " bytes");
            return pageBytes;
        } catch (Exception e) {
            err.append("res/raw/index.html: ").append(e).append("; ");
        }

        pageSource = "(无)";
        pageError = err.toString();
        Log.e(TAG, "page load failed: " + pageError);
        return null;
    }

    private static byte[] readAll(InputStream in) throws IOException {
        try {
            ByteArrayOutputStream out = new ByteArrayOutputStream(65536);
            byte[] buf = new byte[16384];
            int n;
            while ((n = in.read(buf)) > 0) {
                out.write(buf, 0, n);
            }
            return out.toByteArray();
        } finally {
            try {
                in.close();
            } catch (IOException ignored) {
                // 忽略关闭异常
            }
        }
    }

    private static WebResourceResponse htmlResponse(byte[] body, int code, String reason) {
        Map<String, String> headers = new HashMap<String, String>();
        headers.put("Content-Type", "text/html; charset=utf-8");
        headers.put("Cache-Control", "no-store");
        return new WebResourceResponse("text/html", "utf-8", code, reason, headers,
                new ByteArrayInputStream(body));
    }

    private static WebResourceResponse textResponse(int code, String body) {
        Map<String, String> headers = new HashMap<String, String>();
        headers.put("Cache-Control", "no-store");
        return new WebResourceResponse("text/plain", "utf-8", code, "Not Found", headers,
                new ByteArrayInputStream(body.getBytes()));
    }

    private static String guessMime(String path) {
        int dot = path.lastIndexOf('.');
        if (dot > 0) {
            String mime = MIME.get(path.substring(dot + 1).toLowerCase(Locale.US));
            if (mime != null) {
                return mime;
            }
        }
        return "application/octet-stream";
    }

    // ------------------------------------------------------------------ 白屏兜底

    /**
     * 页面加载完之后问一句：body 有没有内容。空的话说明拦截/资源这条链路彻底没通，
     * 退一步用 loadDataWithBaseURL 把同一份 HTML 直接塞进 WebView（不经过拦截），
     * 至少让用户看到界面。
     */
    private void sanityCheck(final WebView view, String url) {
        if (retriedInline) {
            return;
        }
        view.evaluateJavascript(
                "(function(){try{var t=document.title||'';"
                        + "return (t.indexOf('Mini')>=0||document.getElementById('scanDur'))?1:0;}catch(e){return 0;}})()",
                new ValueCallback<String>() {
                    @Override
                    public void onReceiveValue(String value) {
                        int len;
                        try {
                            len = Integer.parseInt(String.valueOf(value).replace("\"", "").trim());
                        } catch (Exception e) {
                            len = 1;
                        }
                        if (len > 0 || retriedInline) {
                            return;
                        }
                        byte[] html = pageBytes();
                        if (html == null) {
                            return;
                        }
                        retriedInline = true;
                        Log.w(TAG, "blank page detected (" + len + "), inline retry");
                        view.loadDataWithBaseURL(BASE_URL, new String(html, UTF8),
                                "text/html", "utf-8", null);
                    }
                });
    }

    private String diagnosticPage() {
        StringBuilder sb = new StringBuilder();
        sb.append("<!DOCTYPE html><html><head><meta charset='utf-8'>")
                .append("<meta name='viewport' content='width=device-width,initial-scale=1'>")
                .append("<style>body{font:15px/1.6 -apple-system,sans-serif;margin:24px;color:#1c1c1e;")
                .append("background:#fff}h1{font-size:18px;color:#c0392b}code{background:#f2f2f7;")
                .append("padding:2px 5px;border-radius:4px;word-break:break-all;font-size:12px}</style>")
                .append("</head><body><h1>页面资源读取失败</h1>")
                .append("<p>这是 Mini99 测光的诊断页，说明 App 里的网页没读出来。</p>")
                .append("<p>请求: <code>").append(escape(lastRequest)).append("</code></p>")
                .append("<p>来源: <code>").append(escape(pageSource)).append("</code></p>")
                .append("<p>错误: <code>").append(escape(pageError)).append("</code></p>")
                .append("<p>assets 列表: <code>").append(escape(listAssets())).append("</code></p>")
                .append("<p>设备: <code>").append(escape(Build.MANUFACTURER + " " + Build.MODEL))
                .append(" / Android ").append(Build.VERSION.RELEASE).append("</code></p>")
                .append("</body></html>");
        return sb.toString();
    }

    private String listAssets() {
        try {
            String[] list = getAssets().list("www");
            if (list == null || list.length == 0) {
                return "(www 为空)";
            }
            StringBuilder sb = new StringBuilder();
            for (String name : list) {
                if (sb.length() > 0) {
                    sb.append(", ");
                }
                sb.append(name);
            }
            return sb.toString();
        } catch (Exception e) {
            return "(列目录失败: " + e + ")";
        }
    }

    private static String escape(String s) {
        if (s == null) {
            return "";
        }
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;");
    }

    // ------------------------------------------------------------------ 相机权限

    /** 原生测光真正启动（已确认 CAMERA 权限）。 */
    private void startNativeMeterNow() {
        if (meter == null) return;
        try {
            meter.stop();
            meter.start();
        } catch (Throwable t) {
            Log.e(TAG, "start native meter failed", t);
            CrashStore.save(MainActivity.this, t);
            runJs("window.Mini99_onMeterError && window.Mini99_onMeterError("
                    + jsonString("启动原生相机失败：" + t) + ");");
        }
    }

    /** 2.0.52：把系统相机权限状态回传给设置里的「相机权限」状态行。 */
    private void notifyCameraPermissionState() {
        boolean ok = checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED;
        runJs("window.Mini99_onCameraPermission && window.Mini99_onCameraPermission(" + (ok ? "true" : "false") + ");");
    }

    private void handleWebPermissionRequest(PermissionRequest request) {
        boolean wantsVideo = false;
        for (String resource : request.getResources()) {
            if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(resource)) {
                wantsVideo = true;
            }
        }
        if (!wantsVideo) {
            request.deny();
            return;
        }
        if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            request.grant(new String[]{PermissionRequest.RESOURCE_VIDEO_CAPTURE});
        } else {
            pendingPermissionRequest = request;
            if (!cameraPermissionRequestInFlight) {
                cameraPermissionRequestInFlight = true;
                requestPermissions(new String[]{Manifest.permission.CAMERA}, REQ_CAMERA);
            }
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_STORAGE && pendingCardSave != null) {
            final PendingCardSave p = pendingCardSave;
            pendingCardSave = null;
            boolean granted = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;
            if (granted) {
                Thread t = new Thread(new Runnable() {
                    @Override
                    public void run() {
                        saveCardToGallery(p.id, p.png, p.filename);
                    }
                }, "mini99-card-save");
                t.setDaemon(true);
                t.start();
            } else {
                cardSaved(p.id, false, "未授予存储权限，无法保存到相册");
            }
            return;
        }
        if (requestCode != REQ_CAMERA) {
            return;
        }
        cameraPermissionRequestInFlight = false;
        boolean granted = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;
        if (pendingPermissionRequest != null) {
            if (granted) {
                pendingPermissionRequest.grant(new String[]{PermissionRequest.RESOURCE_VIDEO_CAPTURE});
            } else {
                pendingPermissionRequest.deny();
                Toast.makeText(this, "需要相机权限才能测光", Toast.LENGTH_LONG).show();
            }
            pendingPermissionRequest = null;
        }
        if (pendingNativeMeterStart) {
            pendingNativeMeterStart = false;
            if (granted) {
                startNativeMeterNow();
            } else {
                if (meterBox != null) meterBox.setVisibility(View.GONE);
                Toast.makeText(this, "需要相机权限才能打开取景画面", Toast.LENGTH_LONG).show();
                runJs("window.Mini99_onMeterError && window.Mini99_onMeterError('没有相机权限：请在系统设置允许相机权限后重试');");
            }
        }
        notifyCameraPermissionState();
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode == REQ_FILE_CHOOSER) {
            // 2.0.49：把相册选到的 content:// URI 回交给网页 <input type="file">；取消时回 null，输入框才能再次触发 change。
            if (fileChooserCallback == null) return;
            Uri[] result = null;
            if (resultCode == RESULT_OK && data != null) {
                Uri uri = data.getData();
                if (uri == null && data.getClipData() != null && data.getClipData().getItemCount() > 0) {
                    uri = data.getClipData().getItemAt(0).getUri();
                }
                if (uri != null) result = new Uri[]{uri};
            }
            ValueCallback<Uri[]> cb = fileChooserCallback;
            fileChooserCallback = null;
            cb.onReceiveValue(result);
            return;
        }
        super.onActivityResult(requestCode, resultCode, data);
    }

    // ------------------------------------------------------------------ 生命周期 / 返回键

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_BACK) {
            if (web != null && web.canGoBack()) {
                web.goBack();
                return true;
            }
            long now = System.currentTimeMillis();
            if (now - lastBackPressedAt < 2000L) {
                finish();
            } else {
                lastBackPressedAt = now;
                Toast.makeText(this, "再按一次退出", Toast.LENGTH_SHORT).show();
            }
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    @Override
    protected void onPause() {
        if (web != null) {
            web.onPause();
        }
        if (meter != null) {
            meter.stop();
        }
        if (meterBox != null) {
            meterBox.setVisibility(View.GONE);
        }
        super.onPause();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (web != null) {
            web.onResume();
            notifyCameraPermissionState();
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        if (web != null) {
            web.saveState(outState);
        }
    }

    @Override
    protected void onDestroy() {
        if (fileChooserCallback != null) {
            fileChooserCallback.onReceiveValue(null);
            fileChooserCallback = null;
        }
        if (web != null) {
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }
}
