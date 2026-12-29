package com.example.mini99;

import android.app.Activity;
import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Matrix;
import android.graphics.RectF;
import android.graphics.SurfaceTexture;
import android.hardware.camera2.CameraCaptureSession;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraDevice;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.CaptureRequest;
import android.hardware.camera2.CaptureResult;
import android.hardware.camera2.TotalCaptureResult;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.Looper;
import android.util.Log;
import android.util.Size;
import android.view.Surface;
import android.view.TextureView;
import android.view.View;

import java.util.Collections;

/**
 * 原生相机测光测距（覆盖在 WebView 上的小框里跑）。
 *
 * 距离 = 1 / LENS_FOCUS_DISTANCE（屈光度）；EV = log2(N²/t·100/ISO)。
 * 数据每 ~200ms 通过 Listener 回给页面，页面把数字写进自己的卡片。
 * 同一颗摄像头只能有一个持有者，所以调用前网页必须先把自己的 getUserMedia 流停掉。
 */
public class MeterController {

    public interface Listener {
        void onMeterReady();

        void onMeterLive(float meters, float ev);

        void onMeterError(String message);

        /** 取景几何诊断：框尺寸、缓冲、旋转角、矩阵覆盖结果（排查黑边/变形用）。 */
        void onMeterInfo(String info);

        /** 设备朝向变化（0/90/180/270），页面据此把画框改成横/竖。 */
        void onDeviceRotation(int deg);
    }

    private static final String TAG = "Mini99Meter";
    private static final int MAX_OPEN_ATTEMPTS = 6;

    private final Activity activity;
    private final TextureView view;
    private final Listener listener;

    private HandlerThread bgThread;
    private Handler bgHandler;
    private CameraManager cameraManager;
    private SensorManager sensorManager;
    private Sensor gravitySensor;
    /** 重力传感器推出来的设备朝向（0/90/180/270）；-1 = 还没读到。 */
    private volatile int deviceDeg = -1;
    private int lastRawDeg = -999;
    private CameraDevice camera;
    private CameraCaptureSession session;
    private CaptureRequest.Builder requestBuilder;
    private String cameraId;
    private Size previewSize;
    /** 上次矩阵计算时纹理是否已带 90° 旋转（-1 表示还没算过）。 */
    private volatile int lastTexQuarter = -1;
    private int sensorOrientation = 90;
    /** 用户手动补的旋转角度（点取景框旋转），持久化保存。 */
    private int extraRotation = 0;
    /** 设置里指定的固定方向；-1 = 自动（按屏幕/sensor 算）。 */
    private int fixedRotation = -1;
    /** 画面左右镜像。 */
    private boolean mirror = false;
    /** 取景框（孔）矩形：设备像素、相对全屏 view；用于算「只盖住框即可」的最小缩放。 */
    private final RectF holeRect = new RectF();
    /** 目标水平视角（度）；<=1 表示不匹配，保持填满。 */
    private float fovTarget = 0f;
    private int afMode = CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE;
    private int openAttempts = 0;
    private boolean running = false;
    private boolean switchedToAuto = false;
    private long startedAt = 0L;
    private long lastEmit = 0L;
    private volatile String lastInfo = "";

    private volatile float smoothedMeters = -1f;
    private volatile float smoothedEv = -1f;
    private volatile int nullFrames = 0;

    public MeterController(Activity activity, TextureView view, Listener listener) {
        this.activity = activity;
        this.view = view;
        this.listener = listener;
        this.cameraManager = (CameraManager) activity.getSystemService(Activity.CAMERA_SERVICE);
        try {
            sensorManager = (SensorManager) activity.getSystemService(Activity.SENSOR_SERVICE);
            if (sensorManager != null) {
                gravitySensor = sensorManager.getDefaultSensor(Sensor.TYPE_ACCELEROMETER);
            }
        } catch (Throwable ignored) {
        }
        SharedPreferences sp = activity.getSharedPreferences("mini99", Context.MODE_PRIVATE);
        // 2.0.4：一次性清掉 1.1.x 时代点取景框累积的 +90°（那会让升级后角度不对）。
        // 之后的方向以「屏幕旋转 − sensor」为准，用户需要时再点框微调、长按复位。
        if (!sp.getBoolean("meter_rot_v3_migrated", false)) {
            sp.edit().putInt("meter_rot_extra_v2", 0).putBoolean("meter_rot_v3_migrated", true).apply();
        }
        this.extraRotation = sp.getInt("meter_rot_extra_v2", 0);
        // 2.0.25：取景方向改为「始终跟随设备朝向」，设置里的角度只作手动偏移。
        // 一次性把历史固定值清成自动（此前存过 0° 会让横拿/竖拿时画面卡住不转）。
        if (!sp.getBoolean("meter_rot_follow_migrated", false)) {
            sp.edit().putInt("meter_rot_fixed", -1).putBoolean("meter_rot_follow_migrated", true).apply();
        }
        this.fixedRotation = sp.getInt("meter_rot_fixed", -1);
        this.mirror = sp.getBoolean("meter_mirror", false);
        this.fovTarget = sp.getFloat("meter_fov_target", 0f);
        // 悬浮小窗每次摆位/改尺寸后，view 尺寸变了但 SurfaceTexture 缓冲尺寸没变，
        // onSurfaceTextureSizeChanged 不会触发——这里必须重算矩阵，
        // 否则画面仍按旧尺寸换算，就会被拉变形（2.0.20 的问题）。
        view.addOnLayoutChangeListener(new View.OnLayoutChangeListener() {
            @Override
            public void onLayoutChange(View v, int left, int top, int right, int bottom,
                                       int oldLeft, int oldTop, int oldRight, int oldBottom) {
                // 只有尺寸变了才重算；页面滚动只改 margin，尺寸不变，不必每帧重算。
                if ((right - left) != (oldRight - oldLeft) || (bottom - top) != (oldBottom - oldTop)) {
                    configureTransform();
                }
            }
        });
    }

    /** 点一下取景框转 90°，方向不对时用户自己纠正，记住下次还用。 */
    public void rotateBy(int deg) {
        int manual = (fixedRotation >= 0) ? fixedRotation : 0;   // 2.0.26：在现有手动偏移上累加
        fixedRotation = ((manual + deg) % 360 + 360) % 360;
        SharedPreferences sp = activity.getSharedPreferences("mini99", Context.MODE_PRIVATE);
        sp.edit().putInt("meter_rot_fixed", fixedRotation).apply();
        configureTransform();
    }

    /** 设置里选方向：-1 自动，0/90/180/270 固定。 */
    public void setFixedRotation(int deg) {
        fixedRotation = (deg < 0) ? -1 : ((deg % 360) + 360) % 360;
        SharedPreferences sp = activity.getSharedPreferences("mini99", Context.MODE_PRIVATE);
        sp.edit().putInt("meter_rot_fixed", fixedRotation).apply();
        configureTransform();
    }

    /** 设置目标视角（0 = 关闭，保持「填满」）。按手机镜头实际视角等比放大。 */
    public void setFovTarget(float deg) {
        fovTarget = (deg > 1f) ? deg : 0f;
        SharedPreferences sp = activity.getSharedPreferences("mini99", Context.MODE_PRIVATE);
        sp.edit().putFloat("meter_fov_target", fovTarget).apply();
        configureTransform();
    }

    /** 手机后摄的水平视角（度）；拿不到时返回 0。 */
    private float phoneFovDegrees() {
        try {
            if (cameraId == null) {
                return 0f;
            }
            CameraCharacteristics ch = cameraManager.getCameraCharacteristics(cameraId);
            float[] focals = ch.get(CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS);
            android.util.SizeF size = ch.get(CameraCharacteristics.SENSOR_INFO_PHYSICAL_SIZE);
            if (focals == null || focals.length == 0 || size == null || focals[0] <= 0f) {
                return 0f;
            }
            double fov = 2.0 * Math.atan(size.getWidth() / (2.0 * focals[0]));
            return (float) Math.toDegrees(fov);
        } catch (Throwable t) {
            return 0f;
        }
    }

    public void setMirror(boolean on) {
        mirror = on;
        SharedPreferences sp = activity.getSharedPreferences("mini99", Context.MODE_PRIVATE);
        sp.edit().putBoolean("meter_mirror", on).apply();
        configureTransform();
    }

    /** 网页每帧同步过来的取景框矩形（设备像素，相对全屏 view）。 */
    public void setVisibleRect(float left, float top, float right, float bottom) {
        holeRect.set(left, top, right, bottom);
        configureTransform();
    }

    public int getExtraRotation() {
        return extraRotation;
    }

    /** 长按取景框：把手动补的旋转角归零（点框累积的 +90° 会改掉方向/裁剪）。 */
    public void resetRotation() {
        extraRotation = 0;
        fixedRotation = -1;
        SharedPreferences sp = activity.getSharedPreferences("mini99", Context.MODE_PRIVATE);
        sp.edit().putInt("meter_rot_extra_v2", 0).putInt("meter_rot_fixed", -1).apply();
        configureTransform();
    }

    public boolean isRunning() {
        return running;
    }

    /** 开始预览；view 必须已经显示在界面上并且尺寸已确定。 */
    public void start() {
        if (running) {
            return;
        }
        running = true;
        startedAt = System.currentTimeMillis();
        lastTexQuarter = -1;   // 首帧后按真实纹理矩阵重算一次
        smoothedMeters = -1f;
        smoothedEv = -1f;
        switchedToAuto = false;
        openAttempts = 0;
        if (sensorManager != null && gravitySensor != null && lastRawDeg == -999) {
            try {
                sensorManager.registerListener(orientListener, gravitySensor, SensorManager.SENSOR_DELAY_UI);
            } catch (Throwable ignored) {
            }
        }
        if (bgThread == null) {
            bgThread = new HandlerThread("mini99-meter");
            bgThread.start();
            bgHandler = new Handler(bgThread.getLooper());
        }
        view.setSurfaceTextureListener(new TextureView.SurfaceTextureListener() {
            @Override
            public void onSurfaceTextureAvailable(SurfaceTexture surface, int width, int height) {
                configureTransform();
                openCamera();
            }

            @Override
            public void onSurfaceTextureSizeChanged(SurfaceTexture surface, int width, int height) {
                configureTransform();
            }

            @Override
            public boolean onSurfaceTextureDestroyed(SurfaceTexture surface) {
                return true;
            }

            @Override
            public void onSurfaceTextureUpdated(SurfaceTexture surface) {
                // 首帧到达后 HAL 的纹理矩阵才就位：状态一变就重算矩阵，
                // 避免在 onConfigured 里按 identity 算错比例 → 画面拉长。
                int q = textureQuarterTurn() ? 1 : 0;
                if (q != lastTexQuarter) {
                    configureTransform();
                }
            }
        });
        if (view.isAvailable()) {
            openCamera();
        }
    }

    public void stop() {
        running = false;
        try {
            if (sensorManager != null) {
                sensorManager.unregisterListener(orientListener);
            }
        } catch (Throwable ignored) {
        }
        lastRawDeg = -999;
        closeCamera();
        if (bgThread != null) {
            bgThread.quitSafely();
            bgThread = null;
            bgHandler = null;
        }
    }

    // ------------------------------------------------------------------ 相机

    private void openCamera() {
        if (!running || camera != null) {
            return;
        }
        try {
            if (cameraId == null) {
                cameraId = findBackCamera();
            }
            if (cameraId == null) {
                report("没找到后置相机");
                return;
            }
            if (previewSize == null) {
                CameraCharacteristics ch = cameraManager.getCameraCharacteristics(cameraId);
                StreamConfigurationMap map = ch.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
                if (map != null) {
                    previewSize = chooseSize(map.getOutputSizes(SurfaceTexture.class));
                }
                int[] modes = ch.get(CameraCharacteristics.CONTROL_AF_AVAILABLE_MODES);
                afMode = pickAfMode(modes);
                Integer so = ch.get(CameraCharacteristics.SENSOR_ORIENTATION);
                if (so != null) {
                    sensorOrientation = so;
                }
            }
            SurfaceTexture st = view.getSurfaceTexture();
            if (st == null) {
                report("取景器还没准备好");
                return;
            }
            if (previewSize != null) {
                st.setDefaultBufferSize(previewSize.getWidth(), previewSize.getHeight());
            }
            cameraManager.openCamera(cameraId, deviceCallback, bgHandler);
        } catch (SecurityException e) {
            report("没有相机权限");
        } catch (Throwable t) {
            Log.e(TAG, "openCamera failed", t);
            retryOrReport("打开相机失败：" + t);
        }
    }

    private String findBackCamera() throws Exception {
        for (String id : cameraManager.getCameraIdList()) {
            CameraCharacteristics ch = cameraManager.getCameraCharacteristics(id);
            Integer facing = ch.get(CameraCharacteristics.LENS_FACING);
            if (facing != null && facing == CameraCharacteristics.LENS_FACING_BACK) {
                return id;
            }
        }
        String[] ids = cameraManager.getCameraIdList();
        return ids.length > 0 ? ids[0] : null;
    }

    /**
     * 取设备支持的最清晰预览尺寸：面积最大的 SurfaceTexture 输出。
     * 2.0.15 起不再把上限压在 1920×1080——取景框里要 1 相机像素对 1 屏幕像素，
     * 缓冲越大，框内能看到的相机像素越完整。12MP 封顶只是防个别机型报 48MP/60MP
     * 缓冲导致 SurfaceTexture 吃内存、预览掉帧，12MP 已远超任何手机屏的像素数。
     */
    private static Size chooseSize(Size[] sizes) {
        if (sizes == null || sizes.length == 0) {
            return new Size(1280, 720);
        }
        long softCap = 4000L * 3000L;   // 12MP
        Size best = null;
        long bestArea = 0;
        Size mega = null;
        long megaArea = Long.MAX_VALUE;
        for (Size s : sizes) {
            int w = s.getWidth(), h = s.getHeight();
            if (w <= 0 || h <= 0) {
                continue;
            }
            double ar = (double) Math.max(w, h) / Math.min(w, h);
            if (ar > 2.0) {             // 跳过全景等畸形比例
                continue;
            }
            long area = (long) w * h;
            if (area <= softCap) {
                if (area > bestArea) {
                    best = s;
                    bestArea = area;
                }
            } else if (area < megaArea) {
                mega = s;               // 万一全都超过 12MP，取最小的那个
                megaArea = area;
            }
        }
        if (best != null) {
            return best;
        }
        return mega != null ? mega : sizes[0];
    }

    private static int pickAfMode(int[] modes) {
        if (modes == null || modes.length == 0) {
            return CaptureRequest.CONTROL_AF_MODE_AUTO;
        }
        boolean contPicture = false, contVideo = false, auto = false;
        for (int m : modes) {
            if (m == CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE) {
                contPicture = true;
            } else if (m == CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_VIDEO) {
                contVideo = true;
            } else if (m == CaptureRequest.CONTROL_AF_MODE_AUTO) {
                auto = true;
            }
        }
        if (contPicture) {
            return CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE;
        }
        if (contVideo) {
            return CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_VIDEO;
        }
        if (auto) {
            return CaptureRequest.CONTROL_AF_MODE_AUTO;
        }
        return modes[0];
    }

    private final CameraDevice.StateCallback deviceCallback = new CameraDevice.StateCallback() {
        @Override
        public void onOpened(CameraDevice device) {
            camera = device;
            openAttempts = 0;
            createSession();
        }

        @Override
        public void onDisconnected(CameraDevice device) {
            device.close();
            camera = null;
            report("相机被其他应用占用");
        }

        @Override
        public void onError(CameraDevice device, int error) {
            device.close();
            camera = null;
            retryOrReport("相机出错（" + error + "）");
        }
    };

    private void retryOrReport(String message) {
        if (!running) {
            return;
        }
        openAttempts++;
        if (openAttempts < MAX_OPEN_ATTEMPTS) {
            bgHandler.postDelayed(new Runnable() {
                @Override
                public void run() {
                    openCamera();
                }
            }, 700L);
        } else {
            report(message);
        }
    }

    private void createSession() {
        try {
            SurfaceTexture st = view.getSurfaceTexture();
            if (st == null) {
                report("取景器不可用");
                return;
            }
            final Surface surface = new Surface(st);
            requestBuilder = camera.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW);
            requestBuilder.addTarget(surface);
            requestBuilder.set(CaptureRequest.CONTROL_AF_MODE, afMode);
            requestBuilder.set(CaptureRequest.CONTROL_AE_MODE, CaptureRequest.CONTROL_AE_MODE_ON);
            camera.createCaptureSession(Collections.singletonList(surface),
                    new CameraCaptureSession.StateCallback() {
                        @Override
                        public void onConfigured(CameraCaptureSession s) {
                            session = s;
                            try {
                                session.setRepeatingRequest(requestBuilder.build(), captureCallback, bgHandler);
                                configureTransform();
                                notifyReady();
                            } catch (Throwable t) {
                                Log.e(TAG, "setRepeating failed", t);
                                report("预览启动失败：" + t);
                            }
                        }

                        @Override
                        public void onConfigureFailed(CameraCaptureSession s) {
                            report("相机预览配置失败");
                        }
                    }, bgHandler);
        } catch (Throwable t) {
            Log.e(TAG, "createSession failed", t);
            report("创建预览失败：" + t);
        }
    }

    private final CameraCaptureSession.CaptureCallback captureCallback =
            new CameraCaptureSession.CaptureCallback() {
                @Override
                public void onCaptureCompleted(CameraCaptureSession s, CaptureRequest request,
                                               TotalCaptureResult result) {
                    if (!running) {
                        return;
                    }
                    readEv(result);
                    Float diopters = result.get(CaptureResult.LENS_FOCUS_DISTANCE);
                    if (diopters == null || diopters <= 0f) {
                        nullFrames++;
                        maybeSwitchAfMode();
                        return;
                    }
                    nullFrames = 0;
                    float meters = 1f / diopters;
                    if (meters > 15f) {
                        meters = 15f;
                    }
                    if (meters < 0.1f) {
                        meters = 0.1f;
                    }
                    smoothedMeters = (smoothedMeters < 0f) ? meters : (smoothedMeters * 0.65f + meters * 0.35f);
                    emit();
                }
            };

    private void readEv(TotalCaptureResult result) {
        try {
            Integer iso = result.get(CaptureResult.SENSOR_SENSITIVITY);
            Long etNs = result.get(CaptureResult.SENSOR_EXPOSURE_TIME);
            Float aperture = result.get(CaptureResult.LENS_APERTURE);
            if (iso == null || etNs == null || iso <= 0 || etNs <= 0) {
                return;
            }
            float n = (aperture != null && aperture > 0f) ? aperture : 1.8f;
            double t = etNs / 1e9;
            double ev = Math.log((n * n) / t * 100.0 / iso) / Math.log(2.0);
            if (Double.isNaN(ev) || Double.isInfinite(ev)) {
                return;
            }
            if (ev < -6) {
                ev = -6;
            }
            if (ev > 20) {
                ev = 20;
            }
            smoothedEv = (smoothedEv < 0f) ? (float) ev : (smoothedEv * 0.7f + (float) ev * 0.3f);
        } catch (Throwable ignored) {
        }
    }

    private void maybeSwitchAfMode() {
        if (switchedToAuto || camera == null || session == null) {
            return;
        }
        if (System.currentTimeMillis() - startedAt < 2000L) {
            return;
        }
        switchedToAuto = true;
        try {
            requestBuilder.set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_AUTO);
            requestBuilder.set(CaptureRequest.CONTROL_AF_TRIGGER, CaptureRequest.CONTROL_AF_TRIGGER_START);
            session.setRepeatingRequest(requestBuilder.build(), captureCallback, bgHandler);
            requestBuilder.set(CaptureRequest.CONTROL_AF_TRIGGER, CaptureRequest.CONTROL_AF_TRIGGER_IDLE);
        } catch (Throwable t) {
            Log.w(TAG, "switch AF failed", t);
        }
    }

    private void emit() {
        long now = System.currentTimeMillis();
        if (now - lastEmit < 200L) {
            return;
        }
        lastEmit = now;
        final float m = smoothedMeters;
        final float ev = smoothedEv;
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                try {
                    listener.onMeterLive(m, ev);
                } catch (Throwable ignored) {
                }
            }
        });
    }

    private void notifyInfo(final String info) {
        if (info == null || info.equals(lastInfo)) {
            return;
        }
        lastInfo = info;
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                try {
                    listener.onMeterInfo(info);
                } catch (Throwable ignored) {
                }
            }
        });
    }

    private void notifyReady() {
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                try {
                    listener.onMeterReady();
                } catch (Throwable ignored) {
                }
            }
        });
    }

    private void report(String message) {
        final String msg = message;
        Log.w(TAG, "meter error: " + msg);
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                try {
                    listener.onMeterError(msg);
                } catch (Throwable ignored) {
                }
            }
        });
    }

    /**
     * 把相机缓冲转正并按「填满取景框（center-crop）」缩放。
     *
     * 2.0.2：恢复 1.1.6/2.0.0 那套矩阵（mini / SQUARE 在真机上确认过正常），
     * 只额外把实际参数回传给页面（取景框尺寸、旋转角、缓冲尺寸、矩阵换算后的覆盖矩形），
     * 用来定位 WIDE 横幅框里画面不铺满的问题——不再盲改。
     */
    private void configureTransform() {
        try {
            int vw = view.getWidth();
            int vh = view.getHeight();
            if (previewSize == null || vw == 0 || vh == 0) {
                return;
            }
            int pw = previewSize.getWidth();
            int ph = previewSize.getHeight();

            // 关键：TextureView 会把缓冲按 fitXY 铺满控件，先映射回「旋转后的缓冲矩形」。
            // 宽高交换以「纹理矩阵」为准：有的设备 HAL 已经把预览纹理旋转了 90/270°
            // （getTransformMatrix 的 m00≈0），这时缓冲的显示方向就是旋转后的尺寸；
            // 若仍按 rotation 判断（横拿 rotation=0 → 不交换），比例会和实际纹理差 90° → 拉伸变形。
            boolean texRot = textureQuarterTurn();
            int rotation = computeRotationDeg(texRot);
            boolean swap = texRot;
            float bw = swap ? ph : pw;   // 预旋转矩形的宽
            float bh = swap ? pw : ph;   // 预旋转矩形的高
            Matrix matrix = new Matrix();
            RectF viewRect = new RectF(0, 0, vw, vh);
            RectF bufferRect = new RectF(0, 0, bw, bh);
            float cx = viewRect.centerX();
            float cy = viewRect.centerY();
            bufferRect.offset(cx - bufferRect.centerX(), cy - bufferRect.centerY());
            matrix.setRectToRect(viewRect, bufferRect, Matrix.ScaleToFit.CENTER);
            // 等比（CENTER）而不是 FILL：FILL 会按 view 与缓冲各自的宽高比做各向异性拉伸，
            // 只要两者比例不同（长屏手机、或横拿时 buffer 方向不同）画面就会畸形。
            // 净缩放 = CENTER 缩放 × postScale，取 max(1, coverNeeded)：
            //   正常时净缩放正好 1.0 → 1 相机像素 = 1 屏幕像素，只裁切不缩放；
            //   缓冲像素比屏幕还少（老机型 720p 配大屏）时才最小放大到盖满，避免露边。
            float sCenter = Math.min(bw / (float) vw, bh / (float) vh);
            // 旋转后 1:1 画面在屏幕上的宽高（90/270° 时宽高互换）
            boolean quarter = (rotation % 180) != 0;
            float iw0 = quarter ? bh : bw;
            float ih0 = quarter ? bw : bh;
            // 只要求画面（居中）盖住取景框，不为盖满全屏而放大 → 多数情况保持 1:1
            float needX;
            float needY;
            if (!holeRect.isEmpty()) {
                float rx = Math.max(Math.abs(holeRect.left - cx), Math.abs(holeRect.right - cx));
                float ry = Math.max(Math.abs(holeRect.top - cy), Math.abs(holeRect.bottom - cy));
                needX = 2f * rx / iw0;
                needY = 2f * ry / ih0;
            } else {
                needX = (float) vw / iw0;
                needY = (float) vh / ih0;
            }
            float coverNeeded = Math.max(needX, needY);
            float net = Math.max(1f, coverNeeded);
            float scale = net / sCenter;
            float zoom = 1f;
            matrix.postScale(scale, scale, cx, cy);
            matrix.postRotate(rotation, cx, cy);
            if (mirror) {
                matrix.postScale(-1f, 1f, cx, cy);   // 左右翻转（视图坐标系里翻）
            }
            view.setTransform(matrix);
            lastTexQuarter = texRot ? 1 : 0;

            // 把矩阵作用后的画面矩形算出来，回传给页面做诊断
            RectF mapped = new RectF(0, 0, vw, vh);
            matrix.mapRect(mapped);
            boolean cover = net + 0.001f >= coverNeeded;
            // 纹理矩阵：相机会往里写旋转/裁切，是「公式算对但看着不对」时最可疑的一层
            String tm = "";
            try {
                SurfaceTexture st = view.getSurfaceTexture();
                if (st != null) {
                    float[] mtx = new float[16];
                    st.getTransformMatrix(mtx);
                    tm = String.format(java.util.Locale.US, "｜纹理 %.2f %.2f %.2f %.2f", mtx[0], mtx[1], mtx[4], mtx[5]);
                }
            } catch (Throwable ignored) {
            }
            String info = "框 " + vw + "x" + vh + "｜缓冲 " + pw + "x" + ph
                    + "｜设备 " + (deviceDeg < 0 ? "—" : deviceDeg + "°")
                    + "｜sensor " + sensorOrientation + "°"
                    + "｜转 " + rotation + "°(补 " + extraRotation + "°)"
                    + "｜偏移 " + ((fixedRotation >= 0) ? fixedRotation : 0) + "°"
                    + "｜净缩放 " + String.format(java.util.Locale.US, "%.3f", net)
                    + "｜画面 " + Math.round(mapped.width()) + "x" + Math.round(mapped.height())
                    + (cover ? "｜盖满" : "｜露边")
                    + (net <= 1.001f ? "｜像素1:1" : "")
                    + (zoom > 1.001f ? "｜视角×" + String.format(java.util.Locale.US, "%.2f", zoom) : "")
                    + (mirror ? "｜镜像" : "") + tm;
            notifyInfo(info);
        } catch (Throwable t) {
            Log.w(TAG, "configureTransform failed", t);
        }
    }

    /** 手机怎么转，预览就怎么转（UI 仍锁竖屏，框的位置不变）。 */
    private final SensorEventListener orientListener = new SensorEventListener() {
        @Override
        public void onSensorChanged(SensorEvent e) {
            if (e.sensor.getType() != Sensor.TYPE_ACCELEROMETER || e.values.length < 2) {
                return;
            }
            float x = e.values[0];
            float y = e.values[1];
            if (Math.abs(x) < 0.5f && Math.abs(y) < 0.5f) {
                return;
            }
            int raw = (int) Math.round(Math.toDegrees(Math.atan2(x, y)) / 90.0) * 90;
            raw = ((raw % 360) + 360) % 360;
            if (raw == lastRawDeg) {
                return;
            }
            lastRawDeg = raw;
            if (raw == deviceDeg) {
                return;
            }
            deviceDeg = raw;
            activity.runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    try {
                        listener.onDeviceRotation(deviceDeg);
                    } catch (Throwable ignored) {
                    }
                }
            });
            // 2.0.28：转动手机不再触发矩阵重算（画面旋转已与设备朝向无关；
            // 重算只会在相机状态不稳时撞上瞬时纹理矩阵，把画面算变形）。
        }

        @Override
        public void onAccuracyChanged(Sensor sensor, int accuracy) {
        }
    };

    /** HAL 纹理矩阵是否已经带了 90/270° 旋转（m00≈0）——此时 sensorOrientation 已由纹理层补过。 */
    private boolean textureQuarterTurn() {
        SurfaceTexture st = view.getSurfaceTexture();
        if (st == null) {
            return false;
        }
        try {
            float[] mtx = new float[16];
            st.getTransformMatrix(mtx);
            return Math.abs(mtx[0]) < 0.5f;
        } catch (Throwable ignored) {
            return false;
        }
    }

    /** 设备朝向（跟随手机）+ 相机 sensor + 用户手动补偿的角度。 */
    private int computeRotationDeg() {
        return computeRotationDeg(textureQuarterTurn());
    }

    /**
     * 2.0.27：跟相机一样 —— 画面不做「随设备/抵消设备」的额外旋转。
     * 相机跟着手机转，相机画面本身在世界里就是正的（横拿时画面相对设备侧躺、竖拿时正立），
     * 固定的竖排取景框横拿时在世界里就是横框。texRot 时 HAL 纹理已补过 sensor 方向，base=0；
     * 否则沿用 -sensorOrientation。设置里的角度作为手动偏移叠加。
     */
    private int computeRotationDeg(boolean texRot) {
        int base = texRot ? 0 : -sensorOrientation;
        int manual = (fixedRotation >= 0) ? fixedRotation : 0;
        int rotation = (base + extraRotation + manual) % 360;
        return (rotation + 360) % 360;
    }

    private void closeCamera() {
        try {
            if (session != null) {
                session.stopRepeating();
                session.close();
            }
        } catch (Throwable ignored) {
        }
        session = null;
        try {
            if (camera != null) {
                camera.close();
            }
        } catch (Throwable ignored) {
        }
        camera = null;
    }
}
