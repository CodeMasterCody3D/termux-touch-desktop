package dev.touchdesktop.launcher;

import android.accessibilityservice.AccessibilityService;
import android.content.Context;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.view.accessibility.AccessibilityEvent;

import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;

/**
 * Ultra-low-latency local loopback bridge (127.0.0.1:47291) for Termux Touch Desktop:
 *   - "K" -> Opens Android soft keyboard in Termux:X11 via GLOBAL_ACTION_BACK (zero ADB, zero root!)
 *   - "V" -> Fires native Android VibrationEffect.EFFECT_TICK (<1ms true taptic motor feedback!)
 */
public class TouchDesktopBridgeService extends AccessibilityService {

    public static final int PORT = 47291;
    private volatile boolean running = false;
    private DatagramSocket socket;
    private Thread listenerThread;
    private Handler mainHandler;
    private Vibrator vibrator;
    private long lastKbdTriggerMs = 0L;

    @Override
    protected void onServiceConnected() {
        super.onServiceConnected();
        mainHandler = new Handler(Looper.getMainLooper());
        vibrator = (Vibrator) getSystemService(Context.VIBRATOR_SERVICE);
        startUdpListener();
    }

    @Override
    public void onAccessibilityEvent(AccessibilityEvent event) {
        // Not needed; this service only listens on localhost UDP for keyboard & taptic triggers.
    }

    @Override
    public void onInterrupt() {
        // No-op
    }

    @Override
    public void onDestroy() {
        running = false;
        if (socket != null) {
            try { socket.close(); } catch (Exception ignored) {}
            socket = null;
        }
        super.onDestroy();
    }

    private void startUdpListener() {
        if (running) return;
        running = true;
        listenerThread = new Thread(() -> {
            try {
                socket = new DatagramSocket(PORT, InetAddress.getByName("127.0.0.1"));
                byte[] buf = new byte[64];
                while (running) {
                    DatagramPacket pkt = new DatagramPacket(buf, buf.length);
                    socket.receive(pkt);
                    String msg = new String(pkt.getData(), 0, pkt.getLength()).trim();
                    if ("K".equals(msg)) {
                        long now = System.currentTimeMillis();
                        if (now - lastKbdTriggerMs > 450L) {
                            lastKbdTriggerMs = now;
                            mainHandler.post(() -> performGlobalAction(GLOBAL_ACTION_BACK));
                        }
                    } else if (msg.startsWith("V")) {
                        fireNativeTaptic(msg);
                    }
                }
            } catch (Exception ignored) {
            } finally {
                running = false;
            }
        }, "TouchDesktopBridgeUDP");
        listenerThread.setDaemon(true);
        listenerThread.start();
    }

    private void fireNativeTaptic(String msg) {
        if (vibrator == null || !vibrator.hasVibrator()) return;
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                // True native soft Samsung/Android keyboard tick (EFFECT_TICK)!
                vibrator.vibrate(VibrationEffect.createPredefined(VibrationEffect.EFFECT_TICK));
            } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                vibrator.vibrate(VibrationEffect.createOneShot(8, 80));
            } else {
                vibrator.vibrate(8);
            }
        } catch (Exception ignored) {}
    }
}
