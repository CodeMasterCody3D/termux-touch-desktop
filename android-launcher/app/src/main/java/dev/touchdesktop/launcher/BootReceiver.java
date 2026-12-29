package dev.touchdesktop.launcher;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.Build;

/**
 * Starts Termux Touch Desktop (tx11start) automatically when Android finishes booting,
 * via Termux's RUN_COMMAND service (zero root required!).
 */
public class BootReceiver extends BroadcastReceiver {

    public static void triggerTermuxAutostart(Context ctx) {
        try {
            Intent run = new Intent("com.termux.RUN_COMMAND");
            run.setClassName("com.termux", "com.termux.app.RunCommandService");
            run.putExtra("com.termux.RUN_COMMAND_PATH", "/data/data/com.termux/files/home/.local/bin/touch-autostart");
            run.putExtra("com.termux.RUN_COMMAND_BACKGROUND", true);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                ctx.startForegroundService(run);
            } else {
                ctx.startService(run);
            }
        } catch (Exception ignored) {
            try {
                Intent run = new Intent("com.termux.RUN_COMMAND");
                run.setClassName("com.termux", "com.termux.app.RunCommandService");
                run.putExtra("com.termux.RUN_COMMAND_PATH", "/data/data/com.termux/files/home/.local/bin/touch-autostart");
                run.putExtra("com.termux.RUN_COMMAND_BACKGROUND", true);
                ctx.startService(run);
            } catch (Exception ignored2) {}
        }
    }

    @Override
    public void onReceive(Context context, Intent intent) {
        if (intent == null) return;
        String act = intent.getAction();
        if (Intent.ACTION_BOOT_COMPLETED.equals(act) || Intent.ACTION_LOCKED_BOOT_COMPLETED.equals(act)) {
            triggerTermuxAutostart(context);
        }
    }
}
