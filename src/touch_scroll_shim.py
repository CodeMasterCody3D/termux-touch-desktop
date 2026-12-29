#!/usr/bin/env python3
"""
Universal X11 1-Finger Touch Scroll Shim (touch_scroll_shim.py)

Converts 1-finger vertical/horizontal drags (>18px) into smooth in-process
libXtst scroll-wheel events (Buttons 4/5/6/7) for non-Qt / GTK / X11 apps
(Thunar, Firefox, Chromium, Mousepad, Evince, VS Code, etc.) while:
  - Preserving normal short taps (<=18px) as untouched left-clicks
  - Skipping Qt/Touch Desktop apps that already have native QScroller touch scroll
  - Skipping top bar, titlebars, bottom nav bar, and right scrollbar edges
"""

import ctypes
import math
import os
import subprocess
import time
from pathlib import Path

TERMUX_BIN = Path("/data/data/com.termux/files/usr/bin")
XDOTOOL = str(TERMUX_BIN / "xdotool") if (TERMUX_BIN / "xdotool").exists() else "xdotool"

# Apps that already handle 1-finger touch scrolling natively (never double-scroll!)
SKIP_CLASSES = (
    "native_trainer_desktop",
    "pi-harness",
    "hyperbolic",
    "control_center.py",
    "android_shell.py",
    "touch_keyboard.py",
    "xfce4-panel",
    "xfdesktop",
    "prusa-slicer",
    "prusaslicer",
    "orca-slicer",
    "orcaslicer",
    "freecad",
    "blender",
)


def should_shim_window(wm_class: str) -> bool:
    cls = (wm_class or "").lower().strip()
    if not cls:
        return False
    return not any(k in cls for k in SKIP_CLASSES)


def get_active_wm_class() -> str:
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    try:
        wid = subprocess.check_output([XDOTOOL, "getactivewindow"], env=env, text=True, stderr=subprocess.DEVNULL, timeout=0.5).strip()
        if not wid:
            return ""
        return subprocess.check_output(["xprop", "-id", wid, "WM_CLASS"], env=env, text=True, stderr=subprocess.DEVNULL, timeout=0.5).lower()
    except Exception:
        return ""


def main():
    os.environ.setdefault("DISPLAY", ":0.0")
    x11 = ctypes.CDLL("libX11.so.6")
    xtst = ctypes.CDLL("libXtst.so.6")

    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XDefaultRootWindow.restype = ctypes.c_ulong
    x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    x11.XDisplayWidth.restype = ctypes.c_int
    x11.XDisplayWidth.argtypes = [ctypes.c_void_p, ctypes.c_int]
    x11.XDisplayHeight.restype = ctypes.c_int
    x11.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
    x11.XDefaultScreen.restype = ctypes.c_int
    x11.XDefaultScreen.argtypes = [ctypes.c_void_p]
    x11.XFlush.argtypes = [ctypes.c_void_p]
    x11.XQueryPointer.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_uint),
    ]
    xtst.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]

    dpy = x11.XOpenDisplay(None)
    if not dpy:
        raise SystemExit("Cannot open X11 display")
    root = x11.XDefaultRootWindow(dpy)
    scr = x11.XDefaultScreen(dpy)

    def emit_wheel(btn: int):
        xtst.XTestFakeButtonEvent(dpy, btn, 1, 0)
        xtst.XTestFakeButtonEvent(dpy, btn, 0, 0)
        x11.XFlush(dpy)

    r_ret, c_ret = ctypes.c_ulong(), ctypes.c_ulong()
    rx, ry, wx, wy = ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
    mask = ctypes.c_uint()

    was_down = False
    eligible = False
    scrolling = False
    start_x = start_y = 0
    acc_x = acc_y = 0.0
    last_x = last_y = 0
    step_px = 24.0

    while True:
        x11.XQueryPointer(
            dpy, root, ctypes.byref(r_ret), ctypes.byref(c_ret),
            ctypes.byref(rx), ctypes.byref(ry), ctypes.byref(wx), ctypes.byref(wy),
            ctypes.byref(mask),
        )
        down = bool(mask.value & (1 << 8))

        if down and not was_down:
            sw = x11.XDisplayWidth(dpy, scr)
            sh = x11.XDisplayHeight(dpy, scr)
            start_x = last_x = rx.value
            start_y = last_y = ry.value
            acc_x = acc_y = 0.0
            scrolling = False
            # Safe content zone: skip top bar + titlebar (<86), bottom nav (>sh-60), right scrollbar (>sw-26)
            in_safe_zone = (86 < start_y < sh - 60) and (10 < start_x < sw - 26)
            eligible = in_safe_zone and should_shim_window(get_active_wm_class())
        elif down and was_down and eligible:
            dx_total = rx.value - start_x
            dy_total = ry.value - start_y
            if not scrolling and math.hypot(dx_total, dy_total) > 18.0:
                scrolling = True
            if scrolling:
                acc_x += rx.value - last_x
                acc_y += ry.value - last_y
                # Natural touch scrolling: drag finger UP -> scroll content DOWN (button 5)
                while acc_y <= -step_px:
                    emit_wheel(5)
                    acc_y += step_px
                while acc_y >= step_px:
                    emit_wheel(4)
                    acc_y -= step_px
                while acc_x <= -step_px:
                    emit_wheel(7)
                    acc_x += step_px
                while acc_x >= step_px:
                    emit_wheel(6)
                    acc_x -= step_px
            last_x, last_y = rx.value, ry.value
        elif not down and was_down:
            eligible = False
            scrolling = False

        was_down = down
        time.sleep(0.025 if down else 0.05)


if __name__ == "__main__":
    main()
