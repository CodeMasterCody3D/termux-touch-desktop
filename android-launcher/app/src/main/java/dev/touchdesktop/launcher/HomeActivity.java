package dev.touchdesktop.launcher;

import android.app.Activity;
import android.app.usage.UsageStats;
import android.app.usage.UsageStatsManager;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.os.Bundle;
import android.os.Environment;
import android.provider.Settings;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.List;

/**
 * Lightweight Android Home Launcher for Termux Touch Desktop.
 *
 * 1. When set as the default Android Home app, pressing Home immediately
 *    brings Termux:X11 (Linux Touch Desktop) to the foreground (or starts
 *    tx11start via Termux RUN_COMMAND if not running).
 * 2. Exports installed Android apps & recent Android apps (UsageStatsManager)
 *    to /sdcard/Download/touch-desktop-android-bridge.json so Linux's
 *    android_shell.py can display and launch Android apps & recents seamlessly.
 */
public class HomeActivity extends Activity {

    private static final String TERMUX_X11_PKG = "com.termux.x11";
    private static final String TERMUX_X11_ACT = "com.termux.x11.MainActivity";

    private static volatile long lastBridgeSyncMs = 0L;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        launchTouchDesktop();
        syncAndroidBridgeJsonAsync();
    }

    @Override
    protected void onResume() {
        super.onResume();
        launchTouchDesktop();
        syncAndroidBridgeJsonAsync();
    }

    private void syncAndroidBridgeJsonAsync() {
        long now = System.currentTimeMillis();
        if (now - lastBridgeSyncMs < 30_000L) return;
        lastBridgeSyncMs = now;
        new Thread(this::syncAndroidBridgeJson, "SyncAndroidBridge").start();
    }

    private void notifyLinuxShellGoHome() {
        new Thread(() -> {
            try (DatagramSocket sock = new DatagramSocket()) {
                byte[] msg = "H".getBytes(StandardCharsets.UTF_8);
                DatagramPacket pkt = new DatagramPacket(msg, msg.length, InetAddress.getByName("127.0.0.1"), 47292);
                sock.send(pkt);
            } catch (Exception ignored) {}
        }, "NotifyLinuxHome").start();
    }

    private void ensureTx11StartedSinceBoot() {
        try {
            int curBoot = Settings.Global.getInt(getContentResolver(), Settings.Global.BOOT_COUNT, -1);
            SharedPreferences sp = getSharedPreferences("touch_desktop_boot", MODE_PRIVATE);
            int lastBoot = sp.getInt("last_boot_count", -2);
            if (curBoot != lastBoot) {
                sp.edit().putInt("last_boot_count", curBoot).apply();
                BootReceiver.triggerTermuxAutostart(this);
            }
        } catch (Exception ignored) {}
    }

    private void launchTouchDesktop() {
        ensureTx11StartedSinceBoot();
        notifyLinuxShellGoHome();
        try {
            Intent x11 = new Intent(Intent.ACTION_MAIN);
            x11.setComponent(new ComponentName(TERMUX_X11_PKG, TERMUX_X11_ACT));
            x11.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_REORDER_TO_FRONT);
            startActivity(x11);
        } catch (Exception e) {
            BootReceiver.triggerTermuxAutostart(this);
        }
    }

    private void syncAndroidBridgeJson() {
        try {
            PackageManager pm = getPackageManager();
            Intent main = new Intent(Intent.ACTION_MAIN, null);
            main.addCategory(Intent.CATEGORY_LAUNCHER);
            List<ResolveInfo> resolved = pm.queryIntentActivities(main, 0);

            JSONArray appsArr = new JSONArray();
            for (ResolveInfo ri : resolved) {
                String pkg = ri.activityInfo.packageName;
                if (pkg.equals(getPackageName())) continue;
                JSONObject o = new JSONObject();
                o.put("name", String.valueOf(ri.loadLabel(pm)));
                o.put("package", pkg);
                o.put("activity", ri.activityInfo.name);
                appsArr.put(o);
            }

            JSONArray recentsArr = new JSONArray();
            UsageStatsManager usm = (UsageStatsManager) getSystemService(Context.USAGE_STATS_SERVICE);
            if (usm != null) {
                long now = System.currentTimeMillis();
                List<UsageStats> stats = usm.queryUsageStats(UsageStatsManager.INTERVAL_DAILY, now - 86400_000L, now);
                if (stats != null && !stats.isEmpty()) {
                    List<UsageStats> sorted = new ArrayList<>(stats);
                    Collections.sort(sorted, (a, b) -> Long.compare(b.getLastTimeUsed(), a.getLastTimeUsed()));
                    int added = 0;
                    for (UsageStats s : sorted) {
                        if (s.getLastTimeUsed() <= 0) continue;
                        String pkg = s.getPackageName();
                        if (pkg.equals(getPackageName()) || pkg.equals(TERMUX_X11_PKG)) continue;
                        Intent launch = pm.getLaunchIntentForPackage(pkg);
                        if (launch == null) continue;
                        JSONObject o = new JSONObject();
                        o.put("package", pkg);
                        o.put("name", String.valueOf(pm.getApplicationLabel(pm.getApplicationInfo(pkg, 0))));
                        o.put("lastUsed", s.getLastTimeUsed());
                        recentsArr.put(o);
                        if (++added >= 12) break;
                    }
                }
            }

            JSONObject root = new JSONObject();
            root.put("updatedAt", System.currentTimeMillis());
            root.put("apps", appsArr);
            root.put("recents", recentsArr);

            File outFile = new File(
                Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS),
                "touch-desktop-android-bridge.json"
            );
            try (FileOutputStream fos = new FileOutputStream(outFile)) {
                fos.write(root.toString(2).getBytes(StandardCharsets.UTF_8));
            }
        } catch (Exception ignored) {}
    }
}
