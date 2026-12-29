package com.example.mini99;

/**
 * MeterMath 的 JVM 单元测试（不依赖 Android）。
 * 由 selftest/verify.py 用 javac + java 直接编译运行。
 */
public class MeterMathTest {
    private static int pass = 0;
    private static int fail = 0;

    private static void check(String name, boolean ok, String detail) {
        if (ok) {
            pass++;
            System.out.println("PASS " + name);
        } else {
            fail++;
            System.out.println("FAIL " + name + (detail == null || detail.isEmpty() ? "" : " [" + detail + "]"));
        }
    }

    public static void main(String[] args) {
        // ---- 2.0.27：rotation = base + extra + manual，不抵消设备朝向 ----
        check("texRot 时 base=0（sensor 90）", MeterMath.rotationDeg(true, 90, 0, -1) == 0, "");
        check("texRot 时 base=0（sensor 270）", MeterMath.rotationDeg(true, 270, 0, -1) == 0, "");
        check("texRot + 手动偏移 90", MeterMath.rotationDeg(true, 90, 0, 90) == 90, "");
        check("texRot + 手动偏移 180", MeterMath.rotationDeg(true, 90, 0, 180) == 180, "");
        check("texRot + 手动偏移 270", MeterMath.rotationDeg(true, 90, 0, 270) == 270, "");
        check("手动偏移 -1 视为 0", MeterMath.rotationDeg(true, 90, 0, -1) == 0, "");
        check("无 texRot 沿用 -sensor（90→270）", MeterMath.rotationDeg(false, 90, 0, -1) == 270, "");
        check("无 texRot 沿用 -sensor（270→90）", MeterMath.rotationDeg(false, 270, 0, -1) == 90, "");
        check("角度永不为负", MeterMath.rotationDeg(false, 90, 0, -1) >= 0, "");
        check("extra 与 manual 叠加", MeterMath.rotationDeg(true, 90, 90, 180) == 270, "");

        // ---- 2.0.3 / 2.0.24：宽高只在 texRot 时交换，不看 rotation ----
        MeterMath.Plan a = MeterMath.plan(1080, 2400, 1920, 1080, true, 0, 0, 0, 0, 0);
        check("texRot=true 交换宽高", a.swap && a.bw == 1080f && a.bh == 1920f, a.bw + "x" + a.bh);
        MeterMath.Plan b = MeterMath.plan(1080, 2400, 1920, 1080, false, 0, 0, 0, 0, 0);
        check("texRot=false 不交换（rotation=0 不拉成竖条）",
                !b.swap && b.bw == 1920f && b.bh == 1080f, b.bw + "x" + b.bh);
        MeterMath.Plan c = MeterMath.plan(1080, 2400, 1920, 1080, false, 90, 0, 0, 0, 0);
        check("2.0.3 rotation 90 时 1:1 画面宽高互换",
                c.iw0 == 1080f && c.ih0 == 1920f, c.iw0 + "x" + c.ih0);
        check("rotation 原样回传", c.rotation == 90, "");

        // ---- 2.0.19 / 2.0.27：CENTER 等比 + net=max(1, coverNeeded) + 按取景框算 cover ----
        float[][] frames = {{1056f, 1423.30f}, {1056f, 1056f}, {1056f, 1686.19f}};
        String[] names = {"mini 46:62", "SQUARE 1:1", "WIDE 62:99"};
        for (int rot : new int[]{0, 90, 180, 270}) {
            for (int f = 0; f < frames.length; f++) {
                float fw = frames[f][0];
                float fh = frames[f][1];
                float l = (1080f - fw) / 2f;
                float t = (2400f - fh) / 2f;
                MeterMath.Plan p = MeterMath.plan(1080, 2400, 1920, 1080, true, rot,
                        l, t, l + fw, t + fh);
                String tag = names[f] + " 转" + rot + "°";
                check(tag + " 盖住取景框", p.cover(), "need=" + p.coverNeeded + " net=" + p.net);
                check(tag + " net=max(1, coverNeeded)",
                        Math.abs(p.net - Math.max(1f, p.coverNeeded)) < 1e-4f, "");
                check(tag + " 缩放系数等比 = net/sCenter",
                        Math.abs(p.scale - p.net / p.sCenter) < 1e-4f, "");
            }
        }
        // 竖拿（rotation 0）三种框都能以 1:1 盖住 → net 必须正好 1（不额外放大）
        for (int f = 0; f < frames.length; f++) {
            float fw = frames[f][0];
            float fh = frames[f][1];
            float l = (1080f - fw) / 2f;
            float t = (2400f - fh) / 2f;
            MeterMath.Plan p = MeterMath.plan(1080, 2400, 1920, 1080, true, 0, l, t, l + fw, t + fh);
            check(names[f] + " 竖拿净缩放 1:1", Math.abs(p.net - 1f) < 1e-4f, "net=" + p.net);
        }
        // 框比 1:1 缓冲还大时必须放大到盖住（避免露边）
        MeterMath.Plan small = MeterMath.plan(1080, 2400, 1280, 720, true, 0, 24, 500, 1056, 1900);
        check("小缓冲时 net>1 且盖满", small.net > 1f && small.cover(), "net=" + small.net);
        // 空框按整屏算：1080x2400 的 1:1 画面（1080x1920）需放大 1.25 才盖满
        MeterMath.Plan full = MeterMath.plan(1080, 2400, 1920, 1080, true, 0, 0, 0, 0, 0);
        check("空框按整屏 cover（1.25）", Math.abs(full.coverNeeded - 1.25f) < 1e-3f && full.cover(),
                "need=" + full.coverNeeded);
        // 非法框（右<=左）同样退化为整屏
        MeterMath.Plan bad = MeterMath.plan(1080, 2400, 1920, 1080, true, 0, 100, 100, 100, 100);
        check("非法框退化为整屏", Math.abs(bad.coverNeeded - full.coverNeeded) < 1e-4f, "");

        System.out.println(fail == 0 ? ("ALL PASS (" + pass + ")") : ("FAILED " + fail + " / " + (pass + fail)));
        if (fail != 0) {
            System.exit(1);
        }
    }
}
