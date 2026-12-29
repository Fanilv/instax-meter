package com.example.mini99;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Outline;
import android.graphics.Paint;
import android.graphics.RectF;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.util.Log;
import android.view.KeyEvent;
import android.view.Gravity;
import android.view.TextureView;
import android.view.View;
import android.view.ViewOutlineProvider;
import android.view.Window;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.Toast;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.Charset;
import java.util.HashMap;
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
    private long lastBackPressedAt = 0L;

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
    private MeterController meter;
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
        root.addView(meterBox, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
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
        meterBox.setVisibility(View.VISIBLE);
    }

    private class NativeBridge {
        @JavascriptInterface
        public boolean hasMeter() {
            return true;
        }

        @JavascriptInterface
        public void showMeter(final float left, final float top, final float width, final float height) {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    try {
                        placeMeterBox(left, top, width, height);
                        if (meter != null) {
                            meter.stop();
                            meter.start();
                        }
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
        public void setMeterFov(final float deg) {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    if (meter != null) {
                        meter.setFovTarget(deg);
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
                    if (meter != null) {
                        meter.stop();
                    }
                    if (meterBox != null) {
                        meterBox.setVisibility(View.GONE);
                    }
                }
            });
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
            requestPermissions(new String[]{Manifest.permission.CAMERA}, REQ_CAMERA);
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode != REQ_CAMERA || pendingPermissionRequest == null) {
            return;
        }
        boolean granted = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;
        if (granted) {
            pendingPermissionRequest.grant(new String[]{PermissionRequest.RESOURCE_VIDEO_CAPTURE});
        } else {
            pendingPermissionRequest.deny();
            Toast.makeText(this, "需要相机权限才能测光", Toast.LENGTH_LONG).show();
        }
        pendingPermissionRequest = null;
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
        if (web != null) {
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }
}
