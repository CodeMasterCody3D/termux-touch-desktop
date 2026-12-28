#!/usr/bin/env python3
"""
Android Soft Keyboard Auto-Open Hook Daemon (ime_hook.py).

Watches X11 pointer clicks + XFixes cursor shape across ALL Linux apps
(GTK, Qt, Firefox, Chromium, Terminals, Electron). Whenever a tap lands on
a text cursor ('xterm', 'text', 'ibeam'), triggers the REAL Android soft
keyboard via local Wireless ADB (`adb shell input keyevent 4`) or Shizuku
(`rish -c "input keyevent 4"`), which invokes Termux:X11's native
backButtonAction="toggle soft keyboard".
"""

import ctypes
import os
import shutil
import subprocess
import time
from typing import Optional

TEXT_CURSOR_NAMES = {"xterm", "text", "ibeam", "sb_v_double_arrow_text", "vertical-text"}


class XFixesCursorImage(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_short),
        ("y", ctypes.c_short),
        ("width", ctypes.c_ushort),
        ("height", ctypes.c_ushort),
        ("xhot", ctypes.c_ushort),
        ("yhot", ctypes.c_ushort),
        ("cursor_serial", ctypes.c_ulong),
        ("pixels", ctypes.POINTER(ctypes.c_ulong)),
        ("atom", ctypes.c_ulong),
        ("name", ctypes.c_char_p),
    ]


def _find_arun() -> Optional[str]:
    for cand in (os.path.expanduser("~/.local/bin/arun"), "/usr/local/bin/arun"):
        if os.path.exists(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def detect_android_bridge() -> Optional[str]:
    """Return 'arun_am' (zero-ADB Termux:X11 broadcast), 'rish' (Shizuku), or 'adb'."""
    if os.path.exists("/data/data/com.termux/files/usr/bin/am"):
        if not os.path.exists("/etc/debian_version") or _find_arun():
            return "arun_am"
    if shutil.which("rish") or os.path.exists("/data/data/com.termux/files/usr/bin/rish"):
        return "rish"
    if shutil.which("adb"):
        try:
            out = subprocess.check_output(["adb", "devices"], text=True, stderr=subprocess.DEVNULL, timeout=2)
            for line in out.splitlines()[1:]:
                if "\tdevice" in line:
                    return "adb"
        except Exception:
            pass
    return None


def trigger_android_keyboard(bridge: str) -> bool:
    try:
        if bridge == "arun_am":
            am_bin = "/data/data/com.termux/files/usr/bin/am"
            args = [am_bin, "broadcast", "-p", "com.termux.x11", "-a", "com.termux.x11.ACTION_CUSTOM", "--es", "what", "toggle soft keyboard"]
            arun = _find_arun() if os.path.exists("/etc/debian_version") else None
            cmd = ([arun] + args) if arun else args
            r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=2.5)
            return r.returncode == 0
        elif bridge == "rish":
            r = subprocess.run(["rish", "-c", "input keyevent 4"], capture_output=True, timeout=2)
            return r.returncode == 0
        elif bridge == "adb":
            r = subprocess.run(["adb", "shell", "input", "keyevent", "4"], capture_output=True, timeout=2)
            return r.returncode == 0
    except Exception:
        pass
    return False


def main():
    os.environ.setdefault("DISPLAY", ":0.0")
    x11 = ctypes.CDLL("libX11.so.6")
    xfixes = ctypes.CDLL("libXfixes.so.3")

    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XDefaultRootWindow.restype = ctypes.c_ulong
    x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    x11.XQueryPointer.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_uint),
    ]
    xfixes.XFixesGetCursorImage.restype = ctypes.POINTER(XFixesCursorImage)
    xfixes.XFixesGetCursorImage.argtypes = [ctypes.c_void_p]
    x11.XFree.argtypes = [ctypes.c_void_p]

    dpy = x11.XOpenDisplay(None)
    if not dpy:
        raise SystemExit("Cannot open X11 display")
    root = x11.XDefaultRootWindow(dpy)

    was_pressed = False
    ime_open = False
    last_trigger = 0.0

    r_ret = ctypes.c_ulong()
    c_ret = ctypes.c_ulong()
    rx, ry, wx, wy = ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
    mask = ctypes.c_uint()

    while True:
        x11.XQueryPointer(dpy, root, ctypes.byref(r_ret), ctypes.byref(c_ret),
                          ctypes.byref(rx), ctypes.byref(ry), ctypes.byref(wx), ctypes.byref(wy),
                          ctypes.byref(mask))
        pressed = bool(mask.value & (1 << 8))  # Button1Mask
        if was_pressed and not pressed:
            # Touch release detected! Check cursor name under pointer.
            img_ptr = xfixes.XFixesGetCursorImage(dpy)
            cname = ""
            if img_ptr:
                raw_name = img_ptr.contents.name
                if raw_name:
                    cname = raw_name.decode("utf-8", errors="ignore").lower()
                x11.XFree(img_ptr)

            now = time.monotonic()
            is_text = cname in TEXT_CURSOR_NAMES
            if is_text and not ime_open and (now - last_trigger) > 1.0:
                bridge = detect_android_bridge()
                if bridge and trigger_android_keyboard(bridge):
                    ime_open = True
                    last_trigger = now
            elif not is_text and ime_open and (now - last_trigger) > 1.2:
                # Reset state when tapping non-text areas
                ime_open = False

        was_pressed = pressed
        time.sleep(0.06)


if __name__ == "__main__":
    main()
