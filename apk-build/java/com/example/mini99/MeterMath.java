package com.example.mini99;

/**
 * 取景矩阵的纯数学部分：不依赖任何 Android 类，可被本机 JVM 单元测试直接验证。
 *
 * 画布尺寸 / 缓冲尺寸 / 纹理方向 / 取景框矩形进去，旋转角与缩放参数出来；
 * MeterController.configureTransform() 只负责把结果套到 Matrix 上。
 */
final class MeterMath {

    private MeterMath() {
    }

    /**
     * 2.0.27「跟相机一样」：rotation = base + extra + 手动偏移，不再抵消设备朝向。
     * texRot（HAL 纹理矩阵已带 90/270°）时 base=0；否则沿用 -sensorOrientation。
     */
    static int rotationDeg(boolean texRot, int sensorOrientation, int extraRotation, int fixedRotation) {
        int base = texRot ? 0 : -sensorOrientation;
        int manual = (fixedRotation >= 0) ? fixedRotation : 0;
        int rotation = (base + extraRotation + manual) % 360;
        return (rotation + 360) % 360;
    }

    /** 矩阵参数（字段含义与 configureTransform 里的旧局部变量一一对应）。 */
    static final class Plan {
        final int rotation;
        final boolean swap;
        /** 预旋转缓冲矩形的宽 / 高（texRot 时交换宽高，2.0.24）。 */
        final float bw;
        final float bh;
        /** CENTER 等比缩放系数（2.0.19 起不再用 FILL 各向异性拉伸）。 */
        final float sCenter;
        final float coverNeeded;
        /** 净缩放 = max(1, coverNeeded)：尽量 1:1，只在小框比缓冲大时最小放大。 */
        final float net;
        /** postScale 用的倍数 = net / sCenter。 */
        final float scale;
        /** 旋转后 1:1 画面在屏幕上的宽高。 */
        final float iw0;
        final float ih0;

        Plan(int rotation, boolean swap, float bw, float bh, float sCenter,
             float coverNeeded, float net, float scale, float iw0, float ih0) {
            this.rotation = rotation;
            this.swap = swap;
            this.bw = bw;
            this.bh = bh;
            this.sCenter = sCenter;
            this.coverNeeded = coverNeeded;
            this.net = net;
            this.scale = scale;
            this.iw0 = iw0;
            this.ih0 = ih0;
        }

        boolean cover() {
            return net + 0.001f >= coverNeeded;
        }
    }

    /**
     * @param vw,vh     view（整屏）宽高
     * @param pw,ph     相机缓冲宽高
     * @param texRot    HAL 纹理矩阵是否已带 90/270° 旋转（m00≈0）
     * @param rotation  画面旋转角（rotationDeg 的结果）
     * @param holeL,holeT,holeR,holeB 取景框矩形（设备像素，相对整屏 view）；空框按整屏算
     */
    static Plan plan(int vw, int vh, int pw, int ph, boolean texRot, int rotation,
                     float holeL, float holeT, float holeR, float holeB) {
        boolean swap = texRot;
        float bw = swap ? ph : pw;
        float bh = swap ? pw : ph;
        float sCenter = Math.min(bw / (float) vw, bh / (float) vh);
        boolean quarter = (rotation % 180) != 0;
        float iw0 = quarter ? bh : bw;
        float ih0 = quarter ? bw : bh;
        float cx = vw / 2f;
        float cy = vh / 2f;
        float needX;
        float needY;
        if (holeR > holeL && holeB > holeT) {
            float rx = Math.max(Math.abs(holeL - cx), Math.abs(holeR - cx));
            float ry = Math.max(Math.abs(holeT - cy), Math.abs(holeB - cy));
            needX = 2f * rx / iw0;
            needY = 2f * ry / ih0;
        } else {
            needX = vw / iw0;
            needY = vh / ih0;
        }
        float coverNeeded = Math.max(needX, needY);
        float net = Math.max(1f, coverNeeded);
        float scale = net / sCenter;
        return new Plan(rotation, swap, bw, bh, sCenter, coverNeeded, net, scale, iw0, ih0);
    }
}
