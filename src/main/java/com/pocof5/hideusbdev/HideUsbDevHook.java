package com.pocof5.hideusbdev;

import android.content.ContentProvider;
import android.content.Context;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.Binder;
import android.os.Bundle;

import java.util.Arrays;
import java.util.HashSet;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicBoolean;

import de.robv.android.xposed.IXposedHookLoadPackage;
import de.robv.android.xposed.XC_MethodHook;
import de.robv.android.xposed.XposedBridge;
import de.robv.android.xposed.XposedHelpers;
import de.robv.android.xposed.callbacks.XC_LoadPackage;

/**
 * 系统层隐藏开发者选项与 USB/无线调试开关（零目标 App 注入）。
 * 仅在 system_server 的 SettingsProvider 中对普通第三方 App 拦截查询并返回 "0"。
 */
public class HideUsbDevHook implements IXposedHookLoadPackage {

    private static final String SETTINGS_PKG = "com.android.providers.settings";
    private static final String SETTINGS_PROVIDER_CLASS = "com.android.providers.settings.SettingsProvider";

    private static final Set<String> HIDDEN_KEYS = new HashSet<>(Arrays.asList(
            "adb_enabled",
            "development_settings_enabled",
            "adb_wifi_enabled"
    ));

    private static final Set<String> HIDDEN_CALL_METHODS = new HashSet<>(Arrays.asList(
            "GET_global",
            "GET_secure",
            "GET_system"
    ));

    private static final Set<String> EXEMPT_PACKAGES = new HashSet<>(Arrays.asList(
            "com.android.settings",
            "com.android.systemui",
            "com.miui.securitycenter",
            "com.miui.securityadd",
            "moe.shizuku.privileged.api",
            "rikka.sui",
            "com.topjohnwu.magisk",
            "io.github.vvb2060.magisk",
            "me.weishu.kernelsu",
            "org.lsposed.manager",
            "org.frknkrc44.hma_oss",
            "com.rider.meituanmonitor",
            "com.pocof5.hideusbdev"
    ));

    private static final AtomicBoolean HOOKED = new AtomicBoolean(false);
    private static final ConcurrentHashMap<String, Boolean> SYSTEM_APP_CACHE = new ConcurrentHashMap<>();

    private static final ThreadLocal<Boolean> CALL_SHOULD_HIDE = new ThreadLocal<>();
    private static final ThreadLocal<String> QUERY_HIDE_KEY = new ThreadLocal<>();

    @Override
    public void handleLoadPackage(XC_LoadPackage.LoadPackageParam lpparam) {
        try {
            if (SETTINGS_PKG.equals(lpparam.packageName)) {
                tryHookSettingsProvider(lpparam.classLoader);
                return;
            }
            if (!"android".equals(lpparam.packageName)) {
                return;
            }
            if (tryHookSettingsProvider(lpparam.classLoader)) {
                return;
            }

            final XC_MethodHook.Unhook[] unhookRef = new XC_MethodHook.Unhook[1];
            unhookRef[0] = XposedHelpers.findAndHookMethod(
                    "android.app.LoadedApk",
                    lpparam.classLoader,
                    "getClassLoader",
                    new XC_MethodHook() {
                        @Override
                        protected void afterHookedMethod(MethodHookParam param) {
                            try {
                                if (HOOKED.get()) {
                                    if (unhookRef[0] != null) {
                                        unhookRef[0].unhook();
                                    }
                                    return;
                                }
                                Object pkgNameObj = XposedHelpers.getObjectField(param.thisObject, "mPackageName");
                                if (SETTINGS_PKG.equals(pkgNameObj)) {
                                    Object res = param.getResult();
                                    if (res instanceof ClassLoader) {
                                        if (tryHookSettingsProvider((ClassLoader) res) && unhookRef[0] != null) {
                                            unhookRef[0].unhook();
                                        }
                                    }
                                }
                            } catch (Throwable t) {
                                XposedBridge.log(t);
                            }
                        }
                    }
            );
        } catch (Throwable t) {
            XposedBridge.log(t);
        }
    }

    private static boolean tryHookSettingsProvider(ClassLoader cl) {
        if (cl == null) {
            return false;
        }
        if (HOOKED.get()) {
            return true;
        }
        try {
            Class<?> spClass = Class.forName(SETTINGS_PROVIDER_CLASS, false, cl);
            if (!HOOKED.compareAndSet(false, true)) {
                return true;
            }

            XposedHelpers.findAndHookMethod(
                    spClass,
                    "call",
                    String.class,
                    String.class,
                    Bundle.class,
                    new XC_MethodHook() {
                        @Override
                        protected void beforeHookedMethod(MethodHookParam param) {
                            try {
                                String method = param.args[0] instanceof String ? (String) param.args[0] : null;
                                String name = param.args[1] instanceof String ? (String) param.args[1] : null;
                                if (method != null && name != null
                                        && HIDDEN_CALL_METHODS.contains(method)
                                        && HIDDEN_KEYS.contains(name)
                                        && param.thisObject instanceof ContentProvider
                                        && shouldHideForCaller((ContentProvider) param.thisObject)) {
                                    CALL_SHOULD_HIDE.set(Boolean.TRUE);
                                } else {
                                    CALL_SHOULD_HIDE.remove();
                                }
                            } catch (Throwable t) {
                                CALL_SHOULD_HIDE.remove();
                            }
                        }

                        @Override
                        protected void afterHookedMethod(MethodHookParam param) {
                            try {
                                Boolean hide = CALL_SHOULD_HIDE.get();
                                CALL_SHOULD_HIDE.remove();
                                if (Boolean.TRUE.equals(hide) && param.getResult() instanceof Bundle) {
                                    ((Bundle) param.getResult()).putString("value", "0");
                                }
                            } catch (Throwable t) {
                                CALL_SHOULD_HIDE.remove();
                            }
                        }
                    }
            );

            XposedHelpers.findAndHookMethod(
                    spClass,
                    "query",
                    Uri.class,
                    String[].class,
                    String.class,
                    String[].class,
                    String.class,
                    new XC_MethodHook() {
                        @Override
                        protected void beforeHookedMethod(MethodHookParam param) {
                            try {
                                Uri uri = param.args[0] instanceof Uri ? (Uri) param.args[0] : null;
                                String key = uri != null ? uri.getLastPathSegment() : null;
                                if (key != null && HIDDEN_KEYS.contains(key)
                                        && param.thisObject instanceof ContentProvider
                                        && shouldHideForCaller((ContentProvider) param.thisObject)) {
                                    QUERY_HIDE_KEY.set(key);
                                } else {
                                    QUERY_HIDE_KEY.remove();
                                }
                            } catch (Throwable t) {
                                QUERY_HIDE_KEY.remove();
                            }
                        }

                        @Override
                        protected void afterHookedMethod(MethodHookParam param) {
                            try {
                                String key = QUERY_HIDE_KEY.get();
                                QUERY_HIDE_KEY.remove();
                                if (key == null) {
                                    return;
                                }
                                Object res = param.getResult();
                                if (!(res instanceof Cursor)) {
                                    return;
                                }
                                Cursor cursor = (Cursor) res;
                                int valIdx = cursor.getColumnIndex("value");
                                if (valIdx < 0) {
                                    return;
                                }
                                String[] cols = cursor.getColumnNames();
                                MatrixCursor newCursor = new MatrixCursor(cols, cursor.getCount());
                                int colCount = cols.length;
                                if (cursor.moveToFirst()) {
                                    do {
                                        Object[] row = new Object[colCount];
                                        for (int i = 0; i < colCount; i++) {
                                            if (i == valIdx) {
                                                row[i] = "0";
                                            } else {
                                                row[i] = readCursorCell(cursor, i);
                                            }
                                        }
                                        newCursor.addRow(row);
                                    } while (cursor.moveToNext());
                                }
                                cursor.close();
                                param.setResult(newCursor);
                            } catch (Throwable t) {
                                QUERY_HIDE_KEY.remove();
                            }
                        }
                    }
            );

            XposedBridge.log("[HideUsbDev] SettingsProvider hooked successfully");
            return true;
        } catch (ClassNotFoundException e) {
            return false;
        } catch (Throwable t) {
            XposedBridge.log(t);
            return false;
        }
    }

    private static Object readCursorCell(Cursor cursor, int index) {
        switch (cursor.getType(index)) {
            case Cursor.FIELD_TYPE_NULL:
                return null;
            case Cursor.FIELD_TYPE_INTEGER:
                return cursor.getLong(index);
            case Cursor.FIELD_TYPE_FLOAT:
                return cursor.getDouble(index);
            case Cursor.FIELD_TYPE_BLOB:
                return cursor.getBlob(index);
            case Cursor.FIELD_TYPE_STRING:
            default:
                return cursor.getString(index);
        }
    }

    private static boolean shouldHideForCaller(ContentProvider provider) {
        try {
            int uid = Binder.getCallingUid();
            int appId = uid % 100000;
            if (appId < 10000) {
                return false;
            }

            Context ctx = provider.getContext();
            PackageManager pm = ctx != null ? ctx.getPackageManager() : null;

            String pkg = provider.getCallingPackage();
            if (pkg == null && pm != null) {
                String[] pkgs = pm.getPackagesForUid(uid);
                if (pkgs != null && pkgs.length > 0) {
                    pkg = pkgs[0];
                }
            }
            if (pkg == null || EXEMPT_PACKAGES.contains(pkg)) {
                return false;
            }

            if (pm != null) {
                Boolean cached = SYSTEM_APP_CACHE.get(pkg);
                if (cached == null) {
                    try {
                        ApplicationInfo ai = pm.getApplicationInfo(pkg, 0);
                        cached = (ai.flags & (ApplicationInfo.FLAG_SYSTEM | ApplicationInfo.FLAG_UPDATED_SYSTEM_APP)) != 0;
                    } catch (Throwable ignored) {
                        cached = Boolean.FALSE;
                    }
                    SYSTEM_APP_CACHE.put(pkg, cached);
                }
                if (Boolean.TRUE.equals(cached)) {
                    return false;
                }
            }

            return true;
        } catch (Throwable t) {
            return false;
        }
    }
}
