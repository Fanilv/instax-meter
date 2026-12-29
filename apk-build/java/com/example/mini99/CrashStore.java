package com.example.mini99;

import android.content.Context;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/** 把未捕获异常的堆栈落到应用私有目录，下次启动读出来显示在页面上。 */
public final class CrashStore {

    private static final String FILE = "last_crash.txt";
    private static final int MAX_CHARS = 6000;

    private CrashStore() {
    }

    private static File file(Context c) {
        return new File(c.getFilesDir(), FILE);
    }

    public static void save(Context c, Throwable t) {
        if (c == null || t == null) {
            return;
        }
        try {
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            String head = new SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US).format(new Date());
            bos.write((head + "  " + t.getClass().getName() + ": " + t.getMessage() + "\n").getBytes("UTF-8"));
            for (StackTraceElement el : t.getStackTrace()) {
                bos.write(("  at " + el.toString() + "\n").getBytes("UTF-8"));
            }
            Throwable cause = t.getCause();
            if (cause != null) {
                bos.write(("Caused by: " + cause + "\n").getBytes("UTF-8"));
            }
            FileOutputStream out = new FileOutputStream(file(c));
            try {
                out.write(bos.toByteArray());
            } finally {
                out.close();
            }
        } catch (Throwable ignored) {
            // 记日志本身失败就算了
        }
    }

    public static String read(Context c) {
        if (c == null) {
            return null;
        }
        File f = file(c);
        if (!f.exists()) {
            return null;
        }
        try {
            FileInputStream in = new FileInputStream(f);
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            try {
                byte[] buf = new byte[4096];
                int n;
                while ((n = in.read(buf)) > 0) {
                    out.write(buf, 0, n);
                }
            } finally {
                in.close();
            }
            String s = out.toString("UTF-8");
            if (s.length() > MAX_CHARS) {
                s = s.substring(0, MAX_CHARS);
            }
            return s;
        } catch (IOException e) {
            return null;
        }
    }

    public static void clear(Context c) {
        if (c == null) {
            return;
        }
        try {
            File f = file(c);
            if (f.exists()) {
                f.delete();
            }
        } catch (Throwable ignored) {
        }
    }
}
