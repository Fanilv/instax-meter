package com.example.mini99;

import android.app.Application;

/** 兜住所有未捕获异常：落一份堆栈到私有目录，下次启动显示出来（没有 adb 时靠这个定位）。 */
public class Mini99Application extends Application {

    @Override
    public void onCreate() {
        super.onCreate();
        final Thread.UncaughtExceptionHandler preset = Thread.getDefaultUncaughtExceptionHandler();
        Thread.setDefaultUncaughtExceptionHandler(new Thread.UncaughtExceptionHandler() {
            @Override
            public void uncaughtException(Thread thread, Throwable throwable) {
                CrashStore.save(Mini99Application.this, throwable);
                if (preset != null) {
                    preset.uncaughtException(thread, throwable);
                }
            }
        });
    }
}
