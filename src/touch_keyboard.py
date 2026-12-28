#!/usr/bin/env python3
"""
KDE/Plasma-Mobile inspired Linux Touch Keyboard with Swype Glide-Typing,
Emojis, Arrow Keys, App-Resizing X11 Struts, and Tap-Outside-to-Dismiss.
"""

import ctypes
import math
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PyQt6.QtCore import QPointF, QRectF, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QGridLayout,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QScroller,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from swype_engine import QWERTY_POS, SwypeDecoder  # noqa: E402

TERMUX_BIN = Path("/data/data/com.termux/files/usr/bin")
XDOTOOL = str(TERMUX_BIN / "xdotool") if (TERMUX_BIN / "xdotool").exists() else "xdotool"
TOGGLE_SIGNAL_FILE = Path("/tmp/touch-kbd-toggle")
OPEN_SIGNAL_FILE = Path("/tmp/touch-kbd-open")
HIDE_SIGNAL_FILE = Path("/tmp/touch-kbd-hide")
VISIBLE_STATE_FILE = Path("/tmp/touch-kbd-visible")
RELOAD_SIGNAL_FILE = Path("/tmp/touch-kbd-reload")
KBD_CFG_PATH = Path.home() / ".config" / "touch-desktop" / "keyboard_config.json"
SHELL_METRICS_PATH = Path("/tmp/touch-shell-metrics.json")


def _read_live_nav_height(sw: int, sh: int) -> int:
    """Read AndroidNavBar's exact live height so TouchKeyboard sits pixel-perfectly above it (zero overlap!)."""
    if SHELL_METRICS_PATH.is_file():
        try:
            import json as _j
            d = _j.loads(SHELL_METRICS_PATH.read_text(encoding="utf-8"))
            nh = int(d.get("nav_height", 0))
            if 40 <= nh <= 160:
                return nh
        except Exception:
            pass
    return max(54, min(104, int(round(min(sw, sh) * 0.09))))


def _load_live_kbd_cfg() -> Dict:
    defaults = {
        "default_layout": "swype",
        "portrait_height": 382,
        "landscape_height": 240,
        "swype_enabled": True,
        "swype_threshold_px": 32,
        "auto_capitalize": True,
        "show_predictions": True,
        "spacebar_cursor_swipe": True,
        "spacebar_step_px": 16,
        "auto_open_on_textbox": True,
        "tap_outside_to_hide": True,
        "auto_hide_on_android_kbd": True,
        "use_fast_xtest": True,
        "haptic_enabled": True,
        "haptic_ms": 18,
    }
    if KBD_CFG_PATH.is_file():
        try:
            import json as _j
            data = _j.loads(KBD_CFG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                defaults.update(data)
        except Exception:
            pass
    return defaults
TEXT_CURSOR_NAMES = {"xterm", "text", "ibeam", "vertical-text"}
TERMINAL_CLASSES = ("xfce4-terminal", "xterm", "lxterminal", "alacritty", "kitty", "konsole", "gnome-terminal")

EMOJI_CATEGORIES: Dict[str, List[str]] = {
    "😊": list("😀😃😄😁😆😅😂🤣😊😇🙂🙃😉😌😍🥰😘😗😙😚😋😛😝😜🤪🤨🧐🤓😎🤩🥳😏😒😞😔😟😕🙁☹️😣😖😫😩🥺😢😭😤😠😡🤬🤯😳🥵🥶😱😨😰😥😓🤗🤔🤭🤫🤥😶😐😑😬🙄😯😦😧😮😲🥱😴🤤😪😵🤐🥴🤢🤮🤧😷🤒🤕🤑🤠"),
    "👍": list("👍👎👏🙌👐🤲🤝🙏✌️🤞🤟🤘👌🤌🤏👈👉👆👇☝️✋🤚🖐️🖖👋🤙💪🦾✍️🤳💅👂👃🧠👀👁️👅👄"),
    "❤️": list("❤️🧡💛💚💙💜🖤🤍🤎💔❣️💕💞💓💗💖💘💝💟☮️✝️☪️✨🌟💫⭐🔥💥💢💨💦💤🎉🎊🎈🎁🏆🥇🎯✅❌⚠️❓❗💯"),
    "💻": list("📱💻⌨️🖥️🖨️🖱️💾💿📀🎥📷📸📹📼🔍🔎💡🔦🏮📱☎️📞📟📠📺📻🎙️🎚️🎛️⏱️⏲️⏰🕰️🔋🔌🔧🔨🛠️⚙️🧰🧲🔒🔓🔑🗝️📦📬📝✏️📌📍📎✂️🗑️"),
    "🍕": list("🍕🍔🍟🌭🥪🌮🌯🥗🍿🧂🥓🥚🍳🧇🥞🧈🍞🥐🥨🥯🧀🍖🍗🥩🍠🥟🍤🍙🍚🍛🍜🍝🍢🍣🍱🍦🍧🍨🍩🍪🎂🍰🧁🥧🍫🍬🍭🍮🍯🍼🥛☕🍵🧃🥤🍺🍻🥂🍷🥃🍸🍹🍾🍏🍎🍐🍊🍋🍌🍉🍇🍓🫐🍈🍒🍑🥭🍍🥥🥝🍅🥑"),
}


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


def _looks_like_ibeam(img) -> bool:
    w = int(img.width)
    h = int(img.height)
    if w < 6 or h < 10 or w > 96 or h > 96:
        return False
    px = img.pixels
    if not px:
        return False
    y_start = int(h * 0.25)
    y_end = int(h * 0.75)
    stem_rows = 0
    total_mid = max(1, y_end - y_start)
    for y in range(y_start, y_end):
        row_off = y * w
        xs = [x for x in range(w) if ((px[row_off + x] >> 24) & 0xFF) > 40]
        if xs and 1 <= (xs[-1] - xs[0] + 1) <= max(5, w // 5):
            stem_rows += 1
    return (stem_rows / total_mid) >= 0.65


def _active_window_class() -> str:
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    try:
        wid = subprocess.check_output([XDOTOOL, "getactivewindow"], env=env, text=True, stderr=subprocess.DEVNULL, timeout=0.6).strip()
        if not wid:
            return ""
        return subprocess.check_output(["xprop", "-id", wid, "WM_CLASS"], env=env, text=True, stderr=subprocess.DEVNULL, timeout=0.6).lower()
    except Exception:
        return ""


def _active_window_is_terminal() -> bool:
    return any(tc in _active_window_class() for tc in TERMINAL_CLASSES)


def set_keyboard_dock_strut(win_id: int, bottom_total: int, screen_w: int) -> None:
    """Reserve bottom screen space via _NET_WM_STRUT_PARTIAL so apps resize above the keyboard (never overlapped!)."""
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    wid = hex(win_id)
    try:
        subprocess.run(
            ["xprop", "-id", wid, "-f", "_NET_WM_WINDOW_TYPE", "32a", "-set", "_NET_WM_WINDOW_TYPE", "_NET_WM_WINDOW_TYPE_DOCK"],
            env=env, capture_output=True, timeout=1.5,
        )
        subprocess.run(
            ["xprop", "-id", wid, "-f", "_NET_WM_STATE", "32a", "-set", "_NET_WM_STATE", "_NET_WM_STATE_STICKY,_NET_WM_STATE_ABOVE,_NET_WM_STATE_SKIP_TASKBAR,_NET_WM_STATE_SKIP_PAGER"],
            env=env, capture_output=True, timeout=1.5,
        )
        strut = f"0, 0, 0, {bottom_total}, 0, 0, 0, 0, 0, 0, 0, {max(0, screen_w - 1)}"
        subprocess.run(
            ["xprop", "-id", wid, "-f", "_NET_WM_STRUT_PARTIAL", "32c", "-set", "_NET_WM_STRUT_PARTIAL", strut],
            env=env, capture_output=True, timeout=1.5,
        )
        subprocess.run(
            ["xprop", "-id", wid, "-f", "_NET_WM_STRUT", "32c", "-set", "_NET_WM_STRUT", f"0, 0, 0, {bottom_total}"],
            env=env, capture_output=True, timeout=1.5,
        )
    except Exception:
        pass


# ASCII character -> (X11 keysym name, needs_shift) for instant in-process libXtst injection
_ASCII_KEYSYM_MAP: Dict[str, Tuple[str, bool]] = {
    " ": ("space", False),
    "\n": ("Return", False),
    "\t": ("Tab", False),
    "`": ("grave", False), "~": ("grave", True),
    "!": ("1", True), "@": ("2", True), "#": ("3", True), "$": ("4", True),
    "%": ("5", True), "^": ("6", True), "&": ("7", True), "*": ("8", True),
    "(": ("9", True), ")": ("0", True),
    "-": ("minus", False), "_": ("minus", True),
    "=": ("equal", False), "+": ("equal", True),
    "[": ("bracketleft", False), "{": ("bracketleft", True),
    "]": ("bracketright", False), "}": ("bracketright", True),
    "\\": ("backslash", False), "|": ("backslash", True),
    ";": ("semicolon", False), ":": ("semicolon", True),
    "'": ("apostrophe", False), "\"": ("apostrophe", True),
    ",": ("comma", False), "<": ("comma", True),
    ".": ("period", False), ">": ("period", True),
    "/": ("slash", False), "?": ("slash", True),
}
_MOD_KEYSYMS = {
    "ctrl": "Control_L",
    "alt": "Alt_L",
    "shift": "Shift_L",
    "super": "Super_L",
}


class FastX11Injector:
    """Sub-millisecond in-process X11 keystroke injector via libXtst (XTestFakeKeyEvent), with xdotool fallback for Unicode/Emojis."""

    def __init__(self):
        self.ok = False
        self.dpy = None
        self.x11 = None
        self.xtst = None
        self._kc_cache: Dict[str, int] = {}
        try:
            os.environ.setdefault("DISPLAY", ":0.0")
            self.x11 = ctypes.CDLL("libX11.so.6")
            self.xtst = ctypes.CDLL("libXtst.so.6")
            self.x11.XOpenDisplay.restype = ctypes.c_void_p
            self.x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
            self.x11.XStringToKeysym.restype = ctypes.c_ulong
            self.x11.XStringToKeysym.argtypes = [ctypes.c_char_p]
            self.x11.XKeysymToKeycode.restype = ctypes.c_ubyte
            self.x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            self.x11.XFlush.argtypes = [ctypes.c_void_p]
            self.xtst.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
            self.dpy = self.x11.XOpenDisplay(None)
            self.ok = bool(self.dpy)
        except Exception:
            self.ok = False

    def _keycode(self, keysym_name: str) -> int:
        kc = self._kc_cache.get(keysym_name)
        if kc is not None:
            return kc
        if not self.ok:
            return 0
        ks = self.x11.XStringToKeysym(keysym_name.encode("ascii", "ignore"))
        kc = int(self.x11.XKeysymToKeycode(self.dpy, ks)) if ks else 0
        self._kc_cache[keysym_name] = kc
        return kc

    def _tap_keycode(self, kc: int, mod_kcs: List[int]) -> None:
        if mod_kcs:
            for m in mod_kcs:
                self.xtst.XTestFakeKeyEvent(self.dpy, m, 1, 0)
            self.x11.XFlush(self.dpy)
            time.sleep(0.008)
        self.xtst.XTestFakeKeyEvent(self.dpy, kc, 1, 0)
        self.xtst.XTestFakeKeyEvent(self.dpy, kc, 0, 0)
        if mod_kcs:
            self.x11.XFlush(self.dpy)
            time.sleep(0.004)
            for m in reversed(mod_kcs):
                self.xtst.XTestFakeKeyEvent(self.dpy, m, 0, 0)

    def send_key(self, keysym: str, modifiers: Optional[List[str]] = None) -> bool:
        if not self.ok:
            return False
        kc = self._keycode(keysym)
        if not kc:
            return False
        mod_kcs = []
        for m in (modifiers or []):
            mkc = self._keycode(_MOD_KEYSYMS.get(m.lower(), ""))
            if mkc:
                mod_kcs.append(mkc)
        self._tap_keycode(kc, mod_kcs)
        self.x11.XFlush(self.dpy)
        return True

    def send_ascii_text(self, text: str) -> bool:
        if not self.ok or not text:
            return False
        # Require pure ASCII so emojis/unicode use xdotool fallback cleanly
        if any(ord(c) >= 128 for c in text):
            return False
        shift_kc = self._keycode("Shift_L")
        events: List[Tuple[int, List[int]]] = []
        for ch in text:
            if "a" <= ch <= "z" or "0" <= ch <= "9":
                kc = self._keycode(ch)
                mods: List[int] = []
            elif "A" <= ch <= "Z":
                kc = self._keycode(ch.lower())
                mods = [shift_kc] if shift_kc else []
            elif ch in _ASCII_KEYSYM_MAP:
                ks_name, need_shift = _ASCII_KEYSYM_MAP[ch]
                kc = self._keycode(ks_name)
                mods = [shift_kc] if (need_shift and shift_kc) else []
            else:
                return False
            if not kc:
                return False
            events.append((kc, mods))
        for kc, mods in events:
            self._tap_keycode(kc, mods)
        self.x11.XFlush(self.dpy)
        return True


_INJECTOR: Optional[FastX11Injector] = None


class HapticEngine:
    """Sub-millisecond UDP trigger for native Android VibrationEffect.EFFECT_TICK (zero subprocess lag!)."""

    def __init__(self):
        import socket
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._addr = ("127.0.0.1", 47291)

    def pulse(self, dur_ms: int = 18):
        try:
            self._sock.sendto(b"V", self._addr)
        except Exception:
            pass


_HAPTIC: Optional[HapticEngine] = None


def trigger_haptic(dur_ms: int = 18):
    global _HAPTIC
    if _HAPTIC is None:
        _HAPTIC = HapticEngine()
    _HAPTIC.pulse(dur_ms)


def trigger_android_soft_keyboard():
    """Open the real Android soft keyboard in Termux:X11 in <1ms via TouchDesktopBridgeService UDP 'K'."""
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.sendto(b"K", ("127.0.0.1", 47291))
        s.close()
        return True
    except Exception:
        return False


def _get_injector() -> FastX11Injector:
    global _INJECTOR
    if _INJECTOR is None:
        _INJECTOR = FastX11Injector()
    return _INJECTOR


def send_x11_key(keysym: str, modifiers: Optional[List[str]] = None):
    if _get_injector().send_key(keysym, modifiers):
        return
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    combo = "+".join((modifiers or []) + [keysym])
    subprocess.Popen([XDOTOOL, "key", "--clearmodifiers", combo], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def send_x11_text(text: str):
    if _get_injector().send_ascii_text(text):
        return
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    subprocess.Popen([XDOTOOL, "type", "--clearmodifiers", "--delay", "0", text], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def send_backspaces(count: int):
    if count <= 0:
        return
    inj = _get_injector()
    if inj.ok:
        kc = inj._keycode("BackSpace")
        if kc:
            for _ in range(count):
                inj._tap_keycode(kc, [])
            inj.x11.XFlush(inj.dpy)
            return
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    subprocess.Popen([XDOTOOL, "key", "--clearmodifiers", "--repeat", str(count), "--delay", "2", "BackSpace"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class VoiceDictationWorker(QThread):
    """
    Continuous buffered Speech-to-Text via termux-speech-to-text.
    Emits `ready` once Termux:API's recognizer is warmed up so the user never loses their first words,
    and restarts with zero artificial sleep gap between phrases.
    """

    phrase_ready = pyqtSignal(str)
    ready = pyqtSignal()
    stopped = pyqtSignal()

    def __init__(self):
        super().__init__()
        self._stop_requested = False
        self._proc: Optional[subprocess.Popen] = None

    def request_stop(self):
        self._stop_requested = True
        if self._proc is not None:
            try:
                self._proc.terminate()
            except Exception:
                pass

    def run(self):
        stt = str(TERMUX_BIN / "termux-speech-to-text")
        if not os.path.exists(stt):
            self.stopped.emit()
            return
        empty_streak = 0
        first_round = True
        while not self._stop_requested and empty_streak < 5:
            try:
                self._proc = subprocess.Popen(
                    [stt],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                )
                if first_round:
                    first_round = False
                    # Give Termux:API SpeechRecognizer ~650ms to bind mic before signaling Ready
                    time.sleep(0.65)
                    if not self._stop_requested and self._proc is not None and self._proc.poll() is None:
                        self.ready.emit()
                out, _ = self._proc.communicate(timeout=45)
                self._proc = None
                txt = (out or "").strip()
                if txt:
                    empty_streak = 0
                    self.phrase_ready.emit(txt)
                else:
                    empty_streak += 1
            except Exception:
                self._proc = None
                empty_streak += 1
        self.stopped.emit()


class TextBoxTapWatcher(QThread):
    """Watches X11 taps: opens keyboard on text boxes, and hides keyboard when tapping outside non-text areas."""

    text_tapped = pyqtSignal()
    outside_tapped = pyqtSignal()

    def __init__(self, kbd_rect_fn, screen_h_fn, nav_h: int):
        super().__init__()
        self.kbd_rect_fn = kbd_rect_fn
        self.screen_h_fn = screen_h_fn
        self.nav_h = nav_h
        self._running = True

    def stop(self):
        self._running = False

    def run(self):
        os.environ.setdefault("DISPLAY", ":0.0")
        try:
            x11 = ctypes.CDLL("libX11.so.6")
            xfixes = ctypes.CDLL("libXfixes.so.3")
        except Exception:
            return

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
            return
        root = x11.XDefaultRootWindow(dpy)

        r_ret, c_ret = ctypes.c_ulong(), ctypes.c_ulong()
        rx, ry, wx, wy = ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
        mask = ctypes.c_uint()
        was_pressed = False
        press_x, press_y = 0, 0
        press_time = 0.0
        last_open = 0.0

        while self._running:
            x11.XQueryPointer(
                dpy, root, ctypes.byref(r_ret), ctypes.byref(c_ret),
                ctypes.byref(rx), ctypes.byref(ry), ctypes.byref(wx), ctypes.byref(wy),
                ctypes.byref(mask),
            )
            pressed = bool(mask.value & (1 << 8))
            if pressed and not was_pressed:
                press_x, press_y = rx.value, ry.value
                press_time = time.monotonic()
            elif was_pressed and not pressed:
                now = time.monotonic()
                press_dur = now - press_time
                drag_dist = math.hypot(rx.value - press_x, ry.value - press_y)
                kx, ky, kw, kh, kvis = self.kbd_rect_fn()
                sh = self.screen_h_fn()
                in_kbd = kvis and (kx <= rx.value <= kx + kw and ky <= ry.value <= ky + kh)
                in_nav = ry.value >= (sh - self.nav_h - 4)
                # NEVER open or dismiss on long-press (>280ms) or drag/scroll (>12px),
                # and NEVER dismiss an already-open keyboard on app taps (use Nav Back ◁ or ⌄ to close).
                if not kvis and not in_kbd and not in_nav and drag_dist <= 12.0 and press_dur <= 0.28:
                    wcls = _active_window_class()
                    # Hyperbolic Harness, Touch Settings, Keyboard Settings, and Android Shell have exact widget-level
                    # editable focus detection via /tmp/touch-kbd-open -> NEVER guess on I-beam cursors over read-only text!
                    if any(k in wcls for k in ("native_trainer_desktop", "pi-harness", "hyperbolic", "control_center", "keyboard_settings", "android_shell")):
                        continue

                    img_ptr = xfixes.XFixesGetCursorImage(dpy)
                    is_text = False
                    if img_ptr:
                        raw_name = img_ptr.contents.name
                        cname = raw_name.decode("utf-8", errors="ignore").lower() if raw_name else ""
                        if cname in TEXT_CURSOR_NAMES:
                            is_text = True
                        elif not cname and _looks_like_ibeam(img_ptr.contents):
                            is_text = True
                        x11.XFree(img_ptr)
                    if not is_text and ry.value > 50 and any(tc in wcls for tc in TERMINAL_CLASSES):
                        is_text = True

                    if is_text and (now - last_open) > 0.45:
                        last_open = now
                        self.text_tapped.emit()
            was_pressed = pressed
            time.sleep(0.05)


ROWS_ALPHA = [
    ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"],
    ["q", "w", "e", "r", "t", "y", "u", "i", "o", "p"],
    ["a", "s", "d", "f", "g", "h", "j", "k", "l"],
    ["SHIFT", "z", "x", "c", "v", "b", "n", "m", "BACK"],
]
ROWS_SYM = [
    ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"],
    ["@", "#", "$", "%", "&", "-", "_", "+", "(", ")"],
    ["SYM2", "!", "\"", "'", ":", ";", "/", "?", "BACK"],
]
ROWS_SYM2 = [
    ["~", "`", "|", "\\", "{", "}", "[", "]", "<", ">"],
    ["=", "*", "^", ".", ",", "€", "£", "¥", "•", "°"],
    ["SYM1", "Home", "End", "PgUp", "PgDn", "Del", "BACK"],
]


class SwypeKeyCanvas(QWidget):
    """
    Custom-painted 3-row key canvas with 1-finger tap AND live glowing Swype glide-typing!
    """

    def __init__(self, kbd: "TouchKeyboard"):
        super().__init__()
        self.kbd = kbd
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMinimumHeight(186)
        self.key_rects: List[Tuple[str, QRectF]] = []
        self.pressed_key: Optional[str] = None
        self._flash_key: Optional[str] = None
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.setInterval(65)
        self._flash_timer.timeout.connect(self._clear_flash)
        self.trail: List[QPointF] = []
        self.swiping: bool = False
        self._start_pt: Optional[QPointF] = None
        self._start_key: Optional[str] = None
        self._back_timer = QTimer(self)
        self._back_timer.setInterval(75)
        self._back_timer.timeout.connect(self.kbd._on_backspace)

    def _current_rows(self) -> List[List[str]]:
        if self.kbd.layer == 0:
            return ROWS_ALPHA
        return ROWS_SYM if self.kbd.layer == 1 else ROWS_SYM2

    def _compute_rects(self):
        self.key_rects.clear()
        self._base_pixmap = None
        rows = self._current_rows()
        w = max(100, self.width())
        h = max(100, self.height())
        gap_x = 5.0
        gap_y = 6.0
        row_h = (h - gap_y * (len(rows) - 1)) / len(rows)

        for r_idx, row in enumerate(rows):
            y = r_idx * (row_h + gap_y)
            weights = [1.55 if k in ("SHIFT", "BACK", "SYM1", "SYM2") else 1.0 for k in row]
            total_w_units = sum(weights)
            # Slight side inset for 9-key middle alpha row (row 2 now that row 0 is 1-0!)
            inset = (w * 0.045) if (self.kbd.layer == 0 and r_idx == 2) else 0.0
            avail_w = w - inset * 2 - gap_x * (len(row) - 1)
            x = inset
            for k, wt in zip(row, weights):
                kw = avail_w * (wt / total_w_units)
                self.key_rects.append((k, QRectF(x, y, kw, row_h)))
                x += kw + gap_x

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._compute_rects()

    def _hit_key(self, pt: QPointF) -> Optional[str]:
        for k, r in self.key_rects:
            if r.contains(pt):
                return k
        # Nearest key fallback
        best_k, best_d = None, 1e9
        for k, r in self.key_rects:
            c = r.center()
            d = math.hypot(pt.x() - c.x(), pt.y() - c.y())
            if d < best_d:
                best_d, best_k = d, k
        return best_k

    def _to_norm_qwerty(self, pt: QPointF) -> Tuple[float, float]:
        w = max(1.0, float(self.width()))
        h = max(1.0, float(self.height()))
        # Row 0 is the 1-0 number row (top 25%); map rows 1..3 (q-p, a-l, z-m) into [0..2] QWERTY y-space
        nx = (pt.x() / w) * 9.5 - 0.25
        alpha_y = max(0.0, (pt.y() - h * 0.25) / max(1.0, h * 0.75))
        ny = alpha_y * 2.5 - 0.25
        return nx, ny

    def _rebuild_base_pixmap(self):
        w, h = max(1, self.width()), max(1, self.height())
        pm = QPixmap(w, h)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        scale_f = max(1.0, min(1.85, w / 600.0))
        font_char = QFont("Noto Sans", int(round(17 * scale_f)), QFont.Weight.DemiBold)
        font_spec = QFont("Noto Sans", int(round(13 * scale_f)), QFont.Weight.DemiBold)
        bg_key = QColor("#21293B")
        fg_key = QColor("#F4F7FC")
        pen_key = QPen(QColor("#2E3954"), 1.0)
        bg_spec = QColor("#181F2E")
        fg_spec = QColor("#CBD5E8")
        pen_spec = QPen(QColor("#28334B"), 1.0)
        bg_shift = QColor("#4C9AFF")
        fg_shift = QColor("#0B1018")
        pen_shift = QPen(QColor("#74B3FF"), 1.0)
        shift_on = self.kbd.shift and self.kbd.layer == 0

        for k, r in self.key_rects:
            is_spec = k in ("SHIFT", "BACK", "SYM1", "SYM2", "Home", "End", "PgUp", "PgDn", "Del")
            if k == "SHIFT" and shift_on:
                p.setBrush(bg_shift)
                p.setPen(pen_shift)
                fg = fg_shift
            elif is_spec:
                p.setBrush(bg_spec)
                p.setPen(pen_spec)
                fg = fg_spec
            else:
                p.setBrush(bg_key)
                p.setPen(pen_key)
                fg = fg_key
            rad = max(10.0, min(18.0, r.height() * 0.16))
            p.drawRoundedRect(r, rad, rad)
            disp = "⇧" if k == "SHIFT" else ("⌫" if k == "BACK" else ("#+" if k == "SYM2" else ("123" if k == "SYM1" else (k.upper() if (len(k) == 1 and shift_on) else k))))
            p.setFont(font_spec if len(disp) > 1 else font_char)
            p.setPen(fg)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, disp)
        p.end()
        self._base_pixmap = pm
        self._base_pm_key = (w, h, self.kbd.layer, shift_on)

    def paintEvent(self, ev):
        if not self.key_rects:
            self._compute_rects()
        shift_on = self.kbd.shift and self.kbd.layer == 0
        pm_key = (max(1, self.width()), max(1, self.height()), self.kbd.layer, shift_on)
        if getattr(self, "_base_pixmap", None) is None or getattr(self, "_base_pm_key", None) != pm_key:
            self._rebuild_base_pixmap()

        p = QPainter(self)
        p.drawPixmap(0, 0, self._base_pixmap)

        # Paint ONLY the active pressed/flashing key highlight + crisp pop-up bubble (~38x faster!)
        active_k = self.pressed_key or self._flash_key
        if active_k:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            scale_f = max(1.0, min(1.85, self.width() / 600.0))
            for k, r in self.key_rects:
                if k == active_k:
                    rad = max(10.0, min(18.0, r.height() * 0.16))
                    p.setBrush(QColor("#4C9AFF"))
                    p.setPen(QPen(QColor("#74B3FF"), 1.2))
                    p.drawRoundedRect(r, rad, rad)
                    disp = "⇧" if k == "SHIFT" else ("⌫" if k == "BACK" else ("#+" if k == "SYM2" else ("123" if k == "SYM1" else (k.upper() if (len(k) == 1 and shift_on) else k))))
                    p.setFont(QFont("Noto Sans", int(round((13 if len(disp) > 1 else 17) * scale_f)), QFont.Weight.DemiBold))
                    p.setPen(QColor("#0B1018"))
                    p.drawText(r, Qt.AlignmentFlag.AlignCenter, disp)

                    if not self.swiping and len(k) == 1:
                        pop_w = max(r.width() * 1.28, 44.0)
                        pop_h = max(r.height() * 1.15, 48.0)
                        px = max(2.0, min(self.width() - pop_w - 2.0, r.center().x() - pop_w / 2.0))
                        py = max(2.0, r.top() - pop_h - 4.0)
                        pop_rect = QRectF(px, py, pop_w, pop_h)
                        p.setBrush(QColor("#2E3B55"))
                        p.setPen(QPen(QColor("#74B3FF"), 1.6))
                        p.drawRoundedRect(pop_rect, 12.0, 12.0)
                        p.setFont(QFont("Noto Sans", int(round(22 * scale_f)), QFont.Weight.Bold))
                        p.setPen(QColor("#FFFFFF"))
                        p.drawText(pop_rect, Qt.AlignmentFlag.AlignCenter, disp)
                    break

        # Draw live glowing Swype glide trail!
        if self.swiping and len(self.trail) >= 2:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            path = QPainterPath(self.trail[0])
            for pt in self.trail[1:]:
                path.lineTo(pt)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(76, 154, 255, 95), 14.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(path)
            p.setPen(QPen(QColor(138, 214, 255, 240), 5.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(path)

        p.end()

    def _clear_flash(self):
        self._flash_key = None
        self.update()

    def mouseDoubleClickEvent(self, ev):
        # CRITICAL: Qt turns fast repeated taps (<400ms) into doubleClick instead of mousePress!
        # Forward immediately so fast typing NEVER drops double letters (ee, ll, tt, oo, etc.)!
        self.mousePressEvent(ev)

    def mousePressEvent(self, ev):
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        pt = ev.position()
        k = self._hit_key(pt)
        self.pressed_key = k
        self._flash_key = k
        self._flash_timer.stop()
        self._start_pt = pt
        self._start_key = k
        self.trail = [pt]
        self.swiping = False
        if k == "BACK":
            self.kbd._on_backspace()
            self._back_timer.start()
        self.repaint()

    def mouseMoveEvent(self, ev):
        if self._start_pt is None:
            return
        pt = ev.position()
        # Only activate Swype glide-typing on alpha layer when enabled and finger drags past threshold onto a DIFFERENT key
        if (
            self.kbd.kbd_cfg.get("swype_enabled", True)
            and self.kbd.layer == 0
            and self._start_key
            and len(self._start_key) == 1
            and self._start_key.isalpha()
        ):
            dist = math.hypot(pt.x() - self._start_pt.x(), pt.y() - self._start_pt.y())
            thresh = float(self.kbd.kbd_cfg.get("swype_threshold_px", 32))
            hit_k = self._hit_key(pt)
            if dist > thresh and hit_k and hit_k != self._start_key:
                self.swiping = True
                self._back_timer.stop()
            if self.swiping:
                if not self.trail or math.hypot(pt.x() - self.trail[-1].x(), pt.y() - self.trail[-1].y()) > 4.0:
                    self.trail.append(pt)
                self.pressed_key = hit_k
                self.update()

    def mouseReleaseEvent(self, ev):
        self._back_timer.stop()
        if self._start_pt is None:
            return
        pt = ev.position()
        end_k = self._hit_key(pt)
        was_swiping = self.swiping
        start_k = self._start_key
        trail_copy = list(self.trail)

        self.pressed_key = None
        self._start_pt = None
        self._start_key = None
        self.trail.clear()
        self.swiping = False
        if start_k and not was_swiping:
            self._flash_key = end_k if (end_k and len(end_k) == 1 and len(start_k) == 1) else start_k
            self._flash_timer.start()
        else:
            self._flash_key = None
        self.update()

        if was_swiping and start_k and end_k and len(end_k) == 1 and end_k.isalpha() and len(trail_copy) >= 3:
            norm_pts = [self._to_norm_qwerty(p) for p in trail_copy]
            self.kbd.handle_swype(norm_pts, start_k.lower(), end_k.lower())
        elif start_k:
            if start_k == "BACK":
                return  # already sent on press
            # Use release-point key (end_k) for forgiving Android-style thumb taps when both are single chars
            target_k = end_k if (end_k and len(end_k) == 1 and len(start_k) == 1) else start_k
            self.kbd.handle_key_tap(target_k)


class SwypeSpaceBar(QPushButton):
    """Spacebar with Gboard-style 1-finger left/right swipe to move text cursor precisely."""

    def __init__(self, on_tap, on_cursor_step):
        super().__init__("◀  Space  ▶")
        self.setObjectName("SpaceKey")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.on_tap = on_tap
        self.on_cursor_step = on_cursor_step
        self._press_x: Optional[float] = None
        self._last_step_x: float = 0.0
        self._swiped = False

    def mouseDoubleClickEvent(self, ev):
        # Forward fast double-taps on Spacebar so double-space -> ". " works every time!
        self.mousePressEvent(ev)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self._press_x = ev.position().x()
            self._last_step_x = self._press_x
            self._swiped = False
            self.setDown(True)
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._press_x is not None:
            x = ev.position().x()
            dx_total = x - self._press_x
            if abs(dx_total) > 16.0:
                self._swiped = True
            if self._swiped:
                delta = x - self._last_step_x
                step_px = 16.0
                while delta >= step_px:
                    self.on_cursor_step("Right")
                    self._last_step_x += step_px
                    delta -= step_px
                while delta <= -step_px:
                    self.on_cursor_step("Left")
                    self._last_step_x -= step_px
                    delta += step_px
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        self.setDown(False)
        if self._press_x is not None:
            was_swiped = self._swiped
            self._press_x = None
            self._swiped = False
            if not was_swiped:
                self.on_tap()
            ev.accept()
            return
        super().mouseReleaseEvent(ev)


class TouchKeyboard(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("TouchKeyboard")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self.layer = 0  # 0=alpha, 1=sym, 2=sym2
        self.shift = False
        self.ctrl = False
        self.alt = False
        self.kbd_cfg = _load_live_kbd_cfg()
        self.nav_height = 54
        self.kbd_height = int(self.kbd_cfg.get("portrait_height", 382))
        self._last_screen_wh: Tuple[int, int] = self._screen_size()
        self.last_swyped_len = 0
        self.prev_word: Optional[str] = None
        self.current_word_buf: str = ""
        self._sugg_mode: str = "next"  # "next" (insert next word) or "replace" (swap last swype)
        self._voice_worker: Optional[VoiceDictationWorker] = None
        self.swype_decoder = SwypeDecoder()

        self.root_lay = QVBoxLayout(self)
        self.root_lay.setContentsMargins(6, 6, 6, 6)
        self.root_lay.setSpacing(6)

        # Row 0: Always-ready Next-Word Prediction & Swype Candidate Bar
        self.sugg_bar = QWidget()
        self.sugg_lay = QHBoxLayout(self.sugg_bar)
        self.sugg_lay.setContentsMargins(0, 0, 0, 0)
        self.sugg_lay.setSpacing(6)
        self.root_lay.addWidget(self.sugg_bar)

        # Row 1: Utility + Dedicated Arrow Keys + Settings (⚙) + Talk-to-Text (Mic) + Hide (⌄)
        util_row = QHBoxLayout()
        util_row.setSpacing(4)
        self.btn_ctrl = self._make_key("Ctrl", "UtilKey", checkable=True, cb=self._toggle_ctrl)
        self.btn_alt = self._make_key("Alt", "UtilKey", checkable=True, cb=self._toggle_alt)
        self.btn_hacker = self._make_key(">_", "UtilKey", checkable=True, cb=self._toggle_hacker_mode)
        self.btn_hacker.setToolTip("Switch between Swype Keyboard and Full Hacker's Keyboard")
        self.btn_kbd_cfg = self._make_key("⚙", "UtilKey", cb=self._open_kbd_settings)
        self.btn_kbd_cfg.setToolTip("Open Keyboard Settings")
        self.btn_mic = self._make_key("Mic", "MicKey", checkable=True, cb=self._start_voice_dictation)
        self.util_btns = [
            self._make_key("Esc", "UtilKey", cb=lambda: send_x11_key("Escape")),
            self._make_key("Tab", "UtilKey", cb=lambda: send_x11_key("Tab")),
            self.btn_ctrl,
            self.btn_alt,
            self.btn_hacker,
            self._make_key("◀", "ArrowKey", cb=lambda: send_x11_key("Left", self._mods())),
            self._make_key("▲", "ArrowKey", cb=lambda: send_x11_key("Up", self._mods())),
            self._make_key("▼", "ArrowKey", cb=lambda: send_x11_key("Down", self._mods())),
            self._make_key("▶", "ArrowKey", cb=lambda: send_x11_key("Right", self._mods())),
            self.btn_kbd_cfg,
            self.btn_mic,
            self._make_key("⌄", "HideKey", cb=self.hide_keyboard),
        ]
        for b in self.util_btns:
            b.setMinimumHeight(40)
            util_row.addWidget(b, 1)
        self.root_lay.addLayout(util_row)

        # Stacked main body: Page 0 = SwypeKeyCanvas, Page 1 = Emoji Picker, Page 2 = Full Hacker's Keyboard!
        self.body_stack = QStackedWidget()
        self.canvas = SwypeKeyCanvas(self)
        self.body_stack.addWidget(self.canvas)
        self.body_stack.addWidget(self._build_emoji_page())
        self.hacker_fn = False
        self.hacker_shift = False
        self.hacker_super = False
        self.body_stack.addWidget(self._build_hacker_page())
        self.root_lay.addWidget(self.body_stack, 1)

        # Bottom bar matching Android Gboard exact layout: ?123 | , | 😊 | [Wide Tall Space] | . | ↵
        self.bot_bar = QWidget()
        bot_row = QHBoxLayout(self.bot_bar)
        bot_row.setContentsMargins(0, 0, 0, 0)
        bot_row.setSpacing(6)
        self.btn_sym = self._make_key("?123", "SpecKey", cb=self._toggle_sym)
        btn_comma = self._make_key(",", "Key", cb=lambda: self._emit_char(","))
        self.btn_emoji = self._make_key("😊", "SpecKey", cb=self._toggle_emoji)
        btn_space = SwypeSpaceBar(self._on_space, lambda direction: send_x11_key(direction, self._mods()))
        btn_dot = self._make_key(".", "Key", cb=lambda: self._emit_char("."))
        btn_enter = self._make_key("↵", "EnterKey")
        self._enter_long_fired = False
        self._enter_lp_timer = QTimer(self)
        self._enter_lp_timer.setSingleShot(True)
        self._enter_lp_timer.setInterval(320)
        self._enter_lp_timer.timeout.connect(self._on_enter_long_press)
        btn_enter.pressed.connect(self._on_enter_pressed)
        btn_enter.released.connect(self._on_enter_released)
        self.bot_btns = [self.btn_sym, btn_comma, self.btn_emoji, btn_space, btn_dot, btn_enter]
        for b, stretch in [(self.btn_sym, 2), (btn_comma, 1), (self.btn_emoji, 1), (btn_space, 6), (btn_dot, 1), (btn_enter, 2)]:
            b.setMinimumHeight(56)
            bot_row.addWidget(b, stretch)
        self.root_lay.addWidget(self.bot_bar)

        self._apply_style()
        self._refresh_next_word_bar()
        self._sync_cached_bounds()

        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self._poll_signals)
        self.poll_timer.start(120)

        self.watcher = TextBoxTapWatcher(self._kbd_rect, self._screen_h, self.nav_height)
        self.watcher.text_tapped.connect(self._on_textbox_tapped)
        self.watcher.outside_tapped.connect(lambda: self.hide_keyboard() if self.kbd_cfg.get("tap_outside_to_hide", True) else None)
        self.watcher.start()
        self._apply_live_cfg(initial=True)

    def _on_textbox_tapped(self):
        if not self.kbd_cfg.get("auto_open_on_textbox", True):
            return
        # If user switched to Android Keyboard mode in Touch Settings, trigger the real Android soft keyboard
        # ONLY if it isn't already open (sh >= full_h - 140)!
        try:
            import json as _json
            cfg_p = Path.home() / ".config" / "touch-desktop" / "config.json"
            if cfg_p.exists() and _json.loads(cfg_p.read_text(encoding="utf-8")).get("keyboard_mode") == "android":
                sw, sh = self._screen_size()
                fh_map = getattr(self, "_full_h_by_w", {})
                if sh > fh_map.get(sw, 0):
                    fh_map[sw] = sh
                self._full_h_by_w = fh_map
                if sh >= fh_map.get(sw, sh) - 140:
                    trigger_android_soft_keyboard()
                return
        except Exception:
            pass
        self.show_keyboard()

    def _haptic_tap(self, factor: float = 1.0):
        if self.kbd_cfg.get("haptic_enabled", True):
            ms = int(round(int(self.kbd_cfg.get("haptic_ms", 18)) * factor))
            trigger_haptic(ms)

    def _build_emoji_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        cat_row = QHBoxLayout()
        cat_row.setSpacing(4)
        self.emoji_cat_btns: Dict[str, QPushButton] = {}
        for cat in EMOJI_CATEGORIES:
            b = self._make_key(cat, "UtilKey", checkable=True, cb=lambda checked=False, c=cat: self._load_emoji_cat(c))
            b.setMinimumHeight(34)
            cat_row.addWidget(b, 1)
            self.emoji_cat_btns[cat] = b
        lay.addLayout(cat_row)

        self.emoji_scroll = QScrollArea()
        self.emoji_scroll.setWidgetResizable(True)
        self.emoji_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        QScroller.grabGesture(self.emoji_scroll.viewport(), QScroller.ScrollerGestureType.LeftMouseButtonGesture)
        self.emoji_host = QWidget()
        self.emoji_grid = QGridLayout(self.emoji_host)
        self.emoji_grid.setSpacing(4)
        self.emoji_grid.setContentsMargins(2, 2, 2, 2)
        self.emoji_scroll.setWidget(self.emoji_host)
        lay.addWidget(self.emoji_scroll, 1)

        self._load_emoji_cat("😊")
        return w

    def _build_hacker_page(self) -> QWidget:
        """Full 5-row PC/Linux Hacker's Keyboard with numbers, F1-F12 (Fn), brackets, Super, Home/End/PgUp/PgDn, and arrows."""
        w = QWidget()
        self.hacker_lay = QVBoxLayout(w)
        self.hacker_lay.setContentsMargins(0, 2, 0, 0)
        self.hacker_lay.setSpacing(4)
        self._rebuild_hacker_rows()
        return w

    def _rebuild_hacker_rows(self):
        while self.hacker_lay.count():
            item = self.hacker_lay.takeAt(0)
            sub = item.layout()
            if sub:
                while sub.count():
                    wdg = sub.takeAt(0).widget()
                    if wdg:
                        wdg.deleteLater()

        sh = self.hacker_shift
        fn = self.hacker_fn

        if fn:
            row1 = [("Esc", "Escape", 1), ("F1", "F1", 1), ("F2", "F2", 1), ("F3", "F3", 1), ("F4", "F4", 1),
                    ("F5", "F5", 1), ("F6", "F6", 1), ("F7", "F7", 1), ("F8", "F8", 1), ("F9", "F9", 1),
                    ("F10", "F10", 1), ("F11", "F11", 1), ("F12", "F12", 1), ("⌫", "BackSpace", 2)]
        else:
            nums = [
                ("~" if sh else "`", "~" if sh else "`"),
                ("!" if sh else "1", "!" if sh else "1"),
                ("@" if sh else "2", "@" if sh else "2"),
                ("#" if sh else "3", "#" if sh else "3"),
                ("$" if sh else "4", "$" if sh else "4"),
                ("%" if sh else "5", "%" if sh else "5"),
                ("^" if sh else "6", "^" if sh else "6"),
                ("&" if sh else "7", "&" if sh else "7"),
                ("*" if sh else "8", "*" if sh else "8"),
                ("(" if sh else "9", "(" if sh else "9"),
                (")" if sh else "0", ")" if sh else "0"),
                ("_" if sh else "-", "_" if sh else "-"),
                ("+" if sh else "=", "+" if sh else "="),
            ]
            row1 = [(d, v, 1) for d, v in nums] + [("⌫", "BackSpace", 2)]

        r2_chars = list("QWERTYUIOP") if sh else list("qwertyuiop")
        r2_sym = [("{", "{") if sh else ("[", "["), ("}", "}") if sh else ("]", "]"), ("|", "|") if sh else ("\\", "\\")]
        row2 = [("Tab", "Tab", 2)] + [(c, c, 1) for c in r2_chars] + [(d, v, 1) for d, v in r2_sym]

        r3_chars = list("ASDFGHJKL") if sh else list("asdfghjkl")
        r3_sym = [(":", ":") if sh else (";", ";"), ("\"", "\"") if sh else ("'", "'")]
        row3 = [("Ctrl", "__CTRL__", 2)] + [(c, c, 1) for c in r3_chars] + [(d, v, 1) for d, v in r3_sym] + [("↵", "Return", 2)]

        r4_chars = list("ZXCVBNM") if sh else list("zxcvbnm")
        r4_sym = [("<", "<") if sh else (",", ","), (">", ">") if sh else (".", "."), ("?", "?") if sh else ("/", "/")]
        row4 = [("⇧", "__HSHIFT__", 2)] + [(c, c, 1) for c in r4_chars] + [(d, v, 1) for d, v in r4_sym] + [("Ins", "Insert", 1), ("Del", "Delete", 2)]

        row5 = [
            ("Fn", "__HFN__", 2),
            ("Win", "__HSUPER__", 2),
            ("Alt", "__HALT__", 2),
            ("Space", "space", 6),
            ("Hm", "Home", 1),
            ("End", "End", 1),
            ("PU", "Prior", 1),
            ("PD", "Next", 1),
        ]

        for r in (row1, row2, row3, row4, row5):
            hl = QHBoxLayout()
            hl.setSpacing(3)
            for disp, val, st in r:
                is_spec = val.startswith("__") or val in ("Escape", "Tab", "BackSpace", "Return", "Insert", "Delete", "Home", "End", "Prior", "Next") or val.startswith("F") and len(val) >= 2
                obj = "EnterKey" if val == "Return" else ("SpaceKey" if val == "space" else ("HackerSpec" if is_spec else "HackerKey"))
                checkable = val in ("__CTRL__", "__HSHIFT__", "__HFN__", "__HSUPER__", "__HALT__")
                b = self._make_key(disp, obj, checkable=checkable, cb=lambda checked=False, v=val: self._on_hacker_key(v))
                if val == "__CTRL__":
                    b.setChecked(self.ctrl)
                elif val == "__HALT__":
                    b.setChecked(self.alt)
                elif val == "__HSHIFT__":
                    b.setChecked(self.hacker_shift)
                elif val == "__HFN__":
                    b.setChecked(self.hacker_fn)
                elif val == "__HSUPER__":
                    b.setChecked(self.hacker_super)
                if val == "BackSpace":
                    b.setAutoRepeat(True)
                    b.setAutoRepeatDelay(280)
                    b.setAutoRepeatInterval(60)
                b.setMinimumHeight(46)
                hl.addWidget(b, st)
            self.hacker_lay.addLayout(hl)

    def _on_hacker_key(self, val: str):
        self._haptic_tap(0.9)
        if val == "__CTRL__":
            self.ctrl = not self.ctrl
            self.btn_ctrl.setChecked(self.ctrl)
            self._rebuild_hacker_rows()
            return
        if val == "__HALT__":
            self.alt = not self.alt
            self.btn_alt.setChecked(self.alt)
            self._rebuild_hacker_rows()
            return
        if val == "__HSHIFT__":
            self.hacker_shift = not self.hacker_shift
            self._rebuild_hacker_rows()
            return
        if val == "__HFN__":
            self.hacker_fn = not self.hacker_fn
            self._rebuild_hacker_rows()
            return
        if val == "__HSUPER__":
            self.hacker_super = not self.hacker_super
            self._rebuild_hacker_rows()
            return

        mods = []
        if self.ctrl:
            mods.append("ctrl")
        if self.alt:
            mods.append("alt")
        if self.hacker_super:
            mods.append("super")
        if self.hacker_shift and len(val) > 1:
            mods.append("shift")

        if len(val) == 1 and not mods:
            send_x11_text(val)
        else:
            send_x11_key(val.lower() if len(val) == 1 else val, mods)

        changed = self.ctrl or self.alt or self.hacker_shift or self.hacker_super
        if changed:
            self.ctrl = False
            self.alt = False
            self.hacker_shift = False
            self.hacker_super = False
            self.btn_ctrl.setChecked(False)
            self.btn_alt.setChecked(False)
            self._rebuild_hacker_rows()

    def _toggle_hacker_mode(self):
        if self.body_stack.currentIndex() == 2:
            self.body_stack.setCurrentIndex(0)
            self.bot_bar.show()
            self.sugg_bar.show()
            self.btn_hacker.setChecked(False)
            self.btn_hacker.setText(">_")
        else:
            self.body_stack.setCurrentIndex(2)
            self.bot_bar.hide()
            self.sugg_bar.hide()
            self.btn_hacker.setChecked(True)
            self.btn_hacker.setText("ABC")
            self._rebuild_hacker_rows()

    def _load_emoji_cat(self, cat: str):
        for c, b in self.emoji_cat_btns.items():
            b.setChecked(c == cat)
        while self.emoji_grid.count():
            item = self.emoji_grid.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        emojis = EMOJI_CATEGORIES.get(cat, [])
        cols = 8
        for idx, em in enumerate(emojis):
            b = self._make_key(em, "EmojiKey", cb=lambda checked=False, e=em: send_x11_text(e))
            b.setMinimumHeight(44)
            self.emoji_grid.addWidget(b, idx // cols, idx % cols)

    def _screen_size(self) -> Tuple[int, int]:
        scr = QApplication.primaryScreen()
        if scr:
            g = scr.geometry()
            return g.width(), g.height()
        return 600, 1291

    def _screen_h(self) -> int:
        return int(getattr(self, "_cached_screen_h", 1453))

    def _kbd_rect(self) -> Tuple[int, int, int, int, bool]:
        return getattr(self, "_cached_kbd_rect", (0, 900, 672, 450, False))

    def _sync_cached_bounds(self):
        sw, sh = self._screen_size()
        self._cached_screen_h = sh
        g = self.geometry()
        self._cached_kbd_rect = (g.x(), g.y(), g.width(), g.height(), self.isVisible())

    def _make_key(self, label: str, obj_name: str, checkable: bool = False, cb=None) -> QPushButton:
        b = QPushButton(label)
        b.setObjectName(obj_name)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setCheckable(checkable)
        if cb:
            b.clicked.connect(cb)
        return b

    def _mods(self) -> List[str]:
        m = []
        if self.ctrl:
            m.append("ctrl")
        if self.alt:
            m.append("alt")
        shift_held = (getattr(self.canvas, "pressed_key", None) == "SHIFT")
        if (self.shift or shift_held) and self.layer == 0:
            m.append("shift")
        return m

    def _clear_oneshot_mods(self):
        if self.shift:
            self.shift = False
            self.canvas.update()
        if self.ctrl:
            self.ctrl = False
            self.btn_ctrl.setChecked(False)
        if self.alt:
            self.alt = False
            self.btn_alt.setChecked(False)

    def _toggle_ctrl(self):
        self.ctrl = self.btn_ctrl.isChecked()

    def _toggle_alt(self):
        self.alt = self.btn_alt.isChecked()

    def _toggle_sym(self):
        self.body_stack.setCurrentIndex(0)
        self.layer = 1 if self.layer == 0 else 0
        self.btn_sym.setText("ABC" if self.layer > 0 else "?123")
        self.canvas._compute_rects()
        self.canvas.update()

    def _toggle_emoji(self):
        if self.body_stack.currentIndex() == 1:
            self.body_stack.setCurrentIndex(0)
            self.btn_emoji.setText("😊")
        else:
            self.body_stack.setCurrentIndex(1)
            self.btn_emoji.setText("ABC")

    def _on_backspace(self):
        self._haptic_tap(0.85)
        send_x11_key("BackSpace", self._mods())
        if self.current_word_buf:
            self.current_word_buf = self.current_word_buf[:-1]
            self._refresh_typing_bar()

    def _on_space(self):
        self._haptic_tap(1.0)
        now = time.monotonic()
        last_sp = getattr(self, "_last_space_ts", 0.0)
        # Double-tap Space within 360ms after a word -> Gboard-style ". " + auto-cap next sentence!
        if not self.current_word_buf and (now - last_sp) <= 0.36 and self.prev_word is not None:
            self._last_space_ts = 0.0
            send_backspaces(1)
            send_x11_text(". ")
            self.prev_word = None
            self._refresh_next_word_bar()
            return
        self._last_space_ts = now

        if self.current_word_buf:
            raw_w = self.current_word_buf
            fix = self.swype_decoder.quick_autocorrect(raw_w)
            if fix and fix != raw_w:
                # Preserve sentence-start capitalization if we were at start of sentence
                if self.prev_word is None and self.kbd_cfg.get("auto_capitalize", True):
                    fix = fix[0].upper() + fix[1:]
                send_backspaces(len(raw_w))
                send_x11_text(fix + " ")
                self.swype_decoder.learn(self.prev_word, fix.lower())
                self.prev_word = fix.lower()
                self.current_word_buf = ""
                self._refresh_next_word_bar()
                return
            send_x11_key("space", self._mods())
            self.swype_decoder.learn(self.prev_word, raw_w)
            self.prev_word = raw_w
            self.current_word_buf = ""
        else:
            send_x11_key("space", self._mods())
        self._refresh_next_word_bar()

    def _on_enter_pressed(self):
        self._enter_long_fired = False
        self._enter_lp_timer.start()

    def _on_enter_long_press(self):
        self._enter_long_fired = True
        self._haptic_tap(1.35)
        # Long-pressing Enter (↵) inserts a clean Shift+Return newline for paragraphs!
        send_x11_key("Return", ["shift"])
        self._clear_oneshot_mods()
        if self.current_word_buf:
            self.swype_decoder.learn(self.prev_word, self.current_word_buf)
        self.prev_word = None
        self.current_word_buf = ""
        self._refresh_next_word_bar()

    def _on_enter_released(self):
        self._enter_lp_timer.stop()
        if self._enter_long_fired:
            self._enter_long_fired = False
            return
        self._on_enter()

    def _on_enter(self):
        self._haptic_tap(1.1)
        send_x11_key("Return", self._mods())
        self._clear_oneshot_mods()
        if self.current_word_buf:
            self.swype_decoder.learn(self.prev_word, self.current_word_buf)
        self.prev_word = None
        self.current_word_buf = ""
        self._refresh_next_word_bar()

    def _start_voice_dictation(self):
        # Tap again while recording to stop continuous buffered listening!
        if self._voice_worker and self._voice_worker.isRunning():
            self._voice_worker.request_stop()
            self.btn_mic.setChecked(False)
            self.btn_mic.setText("Mic")
            return
        self.btn_mic.setChecked(True)
        self.btn_mic.setText("...")
        self._voice_worker = VoiceDictationWorker()
        self._voice_worker.ready.connect(lambda: self.btn_mic.setText("Rec") if self.btn_mic.isChecked() else None)
        self._voice_worker.phrase_ready.connect(self._on_voice_phrase)
        self._voice_worker.stopped.connect(self._on_voice_stopped)
        self._voice_worker.start()

    def _on_voice_phrase(self, text: str):
        clean = text.strip()
        if clean:
            send_x11_text(clean + " ")
            words = [w.strip(".,!?;:\"'") for w in clean.split() if w.strip(".,!?;:\"'")]
            for w in words:
                self.swype_decoder.learn(self.prev_word, w)
                self.prev_word = w
            self.current_word_buf = ""
            self._refresh_next_word_bar()

    def _on_voice_stopped(self):
        self.btn_mic.setChecked(False)
        self.btn_mic.setText("Mic")

    def _emit_char(self, ch: str):
        self._haptic_tap(1.0)
        self.last_swyped_len = 0
        self._last_space_ts = 0.0
        if self.ctrl or self.alt:
            send_x11_key(ch.lower(), self._mods())
            self._clear_oneshot_mods()
            return
        auto_cap = (
            self.kbd_cfg.get("auto_capitalize", True)
            and self.layer == 0
            and ch.isalpha()
            and self.prev_word is None
            and not self.current_word_buf
        )
        out = ch.upper() if ((self.shift and self.layer == 0) or auto_cap) else ch
        send_x11_text(out)
        if ch.isalpha():
            self.current_word_buf += ch.lower()
            self._refresh_typing_bar()
        elif ch in ".!?":
            if self.current_word_buf:
                self.swype_decoder.learn(self.prev_word, self.current_word_buf)
            self.prev_word = None
            self.current_word_buf = ""
            self._refresh_next_word_bar()
        self._clear_oneshot_mods()

    def handle_key_tap(self, k: str):
        self._haptic_tap(1.0)
        if k == "SHIFT":
            self.shift = not self.shift
            self.canvas.update()
        elif k == "SYM2":
            self.layer = 2
            self.canvas._compute_rects()
            self.canvas.update()
        elif k == "SYM1":
            self.layer = 1
            self.canvas._compute_rects()
            self.canvas.update()
        elif k in ("Home", "End", "PgUp", "PgDn", "Del"):
            km = {"Home": "Home", "End": "End", "PgUp": "Prior", "PgDn": "Next", "Del": "Delete"}[k]
            send_x11_key(km, self._mods())
            self._clear_oneshot_mods()
        else:
            self._emit_char(k)

    def handle_swype(self, norm_pts: List[Tuple[float, float]], start_ch: str, end_ch: str):
        cands = self.swype_decoder.decode(norm_pts, start_ch, end_ch, prev_word=self.prev_word, top_k=4)
        if not cands:
            return
        best = cands[0].capitalize() if (self.shift or self.prev_word is None) else cands[0]
        send_x11_text(best + " ")
        self.swype_decoder.learn(self.prev_word, cands[0])
        self._swype_prev_context = self.prev_word
        self.prev_word = cands[0]
        self.current_word_buf = ""
        self.last_swyped_len = len(best) + 1
        self._clear_oneshot_mods()
        self._show_suggestions(cands, mode="replace")

    def _refresh_typing_bar(self):
        if not self.current_word_buf:
            self._refresh_next_word_bar()
            return
        cands = self.swype_decoder.suggest_for_typing(self.current_word_buf, prev_word=self.prev_word, top_k=4)
        if cands:
            self._show_suggestions(cands, mode="complete")

    def _refresh_next_word_bar(self):
        preds = self.swype_decoder.predict_next(self.prev_word, top_k=4)
        self._show_suggestions(preds, mode="next")

    def _show_suggestions(self, cands: List[str], mode: str = "next"):
        self._sugg_mode = mode
        # Reuse a fixed pool of 4 QPushButtons so typing fast NEVER destroys/recreates Qt widgets (60 FPS!)
        if not hasattr(self, "_sugg_btns"):
            self._sugg_btns = []
            for i in range(4):
                b = self._make_key("", "SuggBtn", cb=lambda checked=False, idx=i: self._on_sugg_slot_tap(idx))
                b.setMinimumHeight(34)
                self.sugg_lay.addWidget(b, 1)
                self._sugg_btns.append(b)
        self._sugg_words = list(cands[:4])
        for i, b in enumerate(self._sugg_btns):
            if i < len(self._sugg_words):
                b.setText(self._sugg_words[i])
                if not b.isVisible():
                    b.show()
            else:
                b.setText("")
                if b.isVisible():
                    b.hide()
        self.sugg_bar.show()

    def _on_sugg_slot_tap(self, idx: int):
        words = getattr(self, "_sugg_words", [])
        if 0 <= idx < len(words):
            self._on_sugg_tap(words[idx], getattr(self, "_sugg_mode", "next"))

    def _on_sugg_tap(self, word: str, mode: str):
        self._haptic_tap(0.95)
        if mode == "complete" and self.current_word_buf:
            send_backspaces(len(self.current_word_buf))
            out = word.capitalize() if (self.prev_word is None and self.kbd_cfg.get("auto_capitalize", True)) else word
            QTimer.singleShot(40, lambda: send_x11_text(out + " "))
            self.swype_decoder.learn(self.prev_word, word)
            self.prev_word = word
            self.current_word_buf = ""
            self.last_swyped_len = len(out) + 1
            self._refresh_next_word_bar()
        elif mode == "replace" and self.last_swyped_len > 0:
            send_backspaces(self.last_swyped_len)
            prev_ctx = getattr(self, "_swype_prev_context", None)
            out = word.capitalize() if prev_ctx is None else word
            QTimer.singleShot(80, lambda: send_x11_text(out + " "))
            self.swype_decoder.learn(prev_ctx, word)
            self.prev_word = word
            self.last_swyped_len = len(out) + 1
        else:
            # 1-tap next-word insertion!
            out = word.capitalize() if self.prev_word is None else word
            send_x11_text(out + " ")
            self.swype_decoder.learn(self.prev_word, word)
            self.prev_word = word
            self.current_word_buf = ""
            self.last_swyped_len = 0
            self._refresh_next_word_bar()

    def _apply_live_cfg(self, initial: bool = False):
        self.kbd_cfg = _load_live_kbd_cfg()
        self.kbd_height = int(self.kbd_cfg.get("portrait_height", 382))
        want_hacker = self.kbd_cfg.get("default_layout", "swype") == "hacker"
        if initial and want_hacker and self.body_stack.currentIndex() != 2:
            self._toggle_hacker_mode()
        if not self.kbd_cfg.get("show_predictions", True):
            self.sugg_bar.hide()
        elif self.body_stack.currentIndex() == 0:
            self._refresh_next_word_bar()
        if self.isVisible():
            self.show_keyboard()

    def _open_kbd_settings(self):
        self.hide_keyboard()
        subprocess.Popen(
            [str(Path.home() / ".local/bin/touch-keyboard-settings")],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

    def _effective_kbd_height(self, sw: int, sh: int) -> int:
        # Matches exact Android Gboard height (~816px at 1080x2400) + our Linux toolbar/prediction rows!
        if sw > sh:
            base_land = int(self.kbd_cfg.get("landscape_height", 270))
            scale = max(1.0, min(1.8, sh / 600.0))
            return min(int(sh * 0.48), int(round(base_land * scale)))
        base_port = int(self.kbd_cfg.get("portrait_height", 454))
        scale = max(1.0, min(1.85, sw / 600.0))
        return min(int(sh * 0.44), int(round(base_port * scale)))

    def show_keyboard(self):
        sw, sh = self._screen_size()
        self.nav_height = _read_live_nav_height(sw, sh)
        kh = self._effective_kbd_height(sw, sh)
        scale = max(1.0, min(1.8, sw / 600.0))
        # Exact Android Gboard row proportions: prediction ~54px, Linux toolbar ~64px, bottom Spacebar row ~118px at 1080p!
        util_h = int(round(36 * scale))
        bot_h = int(round(66 * scale))
        for b in self.util_btns:
            b.setFixedHeight(util_h)
        for b in self.bot_btns:
            b.setFixedHeight(bot_h)
        self._apply_style(scale=scale)
        y = max(60, sh - self.nav_height - kh)
        self.setFixedSize(sw, kh)
        self.move(0, y)
        self.show()
        self.raise_()
        self._sync_cached_bounds()
        try:
            VISIBLE_STATE_FILE.write_text(f"1 {y} {kh}", encoding="utf-8")
        except OSError:
            pass
        # Reserve bottom strut = actual nav + keyboard so active app RESIZES cleanly above the keyboard!
        set_keyboard_dock_strut(int(self.winId()), self.nav_height + kh, sw)
        # Ensure active window is atomically maximized so XFWM4 shrinks it above the keyboard immediately!
        QTimer.singleShot(90, self._ensure_active_fits_above_kbd)

    def _ensure_active_fits_above_kbd(self):
        if not self.isVisible():
            return
        env = dict(os.environ)
        env.setdefault("DISPLAY", ":0.0")
        try:
            dec = subprocess.check_output([XDOTOOL, "getactivewindow"], env=env, text=True, stderr=subprocess.DEVNULL, timeout=0.8).strip()
            if not dec.isdigit():
                return
            wid_hex = hex(int(dec))
            props = subprocess.check_output(["xprop", "-id", wid_hex, "WM_CLASS", "_NET_WM_WINDOW_TYPE", "WM_TRANSIENT_FOR"], env=env, text=True, stderr=subprocess.DEVNULL, timeout=0.8).lower()
            if any(k in props for k in ("xfce4-panel", "xfdesktop", "android_shell.py", "touch_keyboard.py")):
                return
            if "wm_transient_for(window)" in props or "_net_wm_window_type_dialog" in props or "_net_wm_window_type_dock" in props:
                return
            # Send atomic EWMH maximize (remove + add) so XFWM4 snaps window cleanly above our strut!
            x11 = ctypes.CDLL("libX11.so.6")
            x11.XOpenDisplay.restype = ctypes.c_void_p
            x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x11.XDefaultRootWindow.restype = ctypes.c_ulong
            x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            x11.XInternAtom.restype = ctypes.c_ulong
            x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
            x11.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.c_void_p]
            x11.XFlush.argtypes = [ctypes.c_void_p]
            x11.XCloseDisplay.argtypes = [ctypes.c_void_p]

            class _XCM(ctypes.Structure):
                _fields_ = [
                    ("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                    ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("message_type", ctypes.c_ulong),
                    ("format", ctypes.c_int), ("data", ctypes.c_long * 5),
                ]

            dpy = x11.XOpenDisplay(None)
            if not dpy:
                return
            root = x11.XDefaultRootWindow(dpy)
            a_st = x11.XInternAtom(dpy, b"_NET_WM_STATE", 0)
            a_v = x11.XInternAtom(dpy, b"_NET_WM_STATE_MAXIMIZED_VERT", 0)
            a_h = x11.XInternAtom(dpy, b"_NET_WM_STATE_MAXIMIZED_HORZ", 0)
            ev = _XCM()
            ev.type = 33
            ev.window = int(wid_hex, 16)
            ev.message_type = a_st
            ev.format = 32
            ev.data[0] = 1  # _NET_WM_STATE_ADD
            ev.data[1] = a_v
            ev.data[2] = a_h
            ev.data[3] = 2
            x11.XSendEvent(dpy, root, 0, (1 << 20) | (1 << 19), ctypes.byref(ev))
            x11.XFlush(dpy)
            x11.XCloseDisplay(dpy)
        except Exception:
            pass

    def hide_keyboard(self):
        try:
            VISIBLE_STATE_FILE.write_text("0", encoding="utf-8")
        except OSError:
            pass
        if self.isVisible():
            sw, _ = self._screen_size()
            set_keyboard_dock_strut(int(self.winId()), 0, sw)
            self.hide()
            self._sync_cached_bounds()
            # Signal AndroidShell to immediately re-fit the active maximized app (prevents staying squished!)
            try:
                Path("/tmp/touch-kbd-hidden").write_text("1", encoding="utf-8")
            except OSError:
                pass

    def _poll_signals(self):
        if RELOAD_SIGNAL_FILE.exists():
            try:
                RELOAD_SIGNAL_FILE.unlink()
            except OSError:
                pass
            self._apply_live_cfg(initial=False)

        # Auto-hide Linux keyboard immediately if the Android soft keyboard pops up,
        # and cleanly re-lock exact fixed size if the phone rotates!
        sw, sh = self._screen_size()
        self._cached_screen_h = sh
        prev_w, prev_h = self._last_screen_wh
        if (sw, sh) != (prev_w, prev_h):
            self._last_screen_wh = (sw, sh)
            if self.isVisible():
                if sw == prev_w and sh < prev_h - 120 and self.kbd_cfg.get("auto_hide_on_android_kbd", True):
                    # Android keyboard just opened -> hide Linux keyboard immediately!
                    self.hide_keyboard()
                else:
                    # Phone rotated -> re-lock keyboard cleanly at new width & fixed height!
                    self.show_keyboard()

        if OPEN_SIGNAL_FILE.exists():
            try:
                OPEN_SIGNAL_FILE.unlink()
            except OSError:
                pass
            self._on_textbox_tapped()
        if HIDE_SIGNAL_FILE.exists():
            try:
                HIDE_SIGNAL_FILE.unlink()
            except OSError:
                pass
            self.hide_keyboard()
        if TOGGLE_SIGNAL_FILE.exists():
            try:
                TOGGLE_SIGNAL_FILE.unlink()
            except OSError:
                pass
            if self.isVisible():
                self.hide_keyboard()
            else:
                self.show_keyboard()

    def _apply_style(self, scale: float = 1.0):
        s = max(1.0, min(1.75, float(scale)))
        f_key = int(round(17 * s))
        f_spec = int(round(13 * s))
        f_arr = int(round(15 * s))
        f_ent = int(round(19 * s))
        f_hkey = int(round(14 * s))
        f_hspec = int(round(11 * s))
        f_emo = int(round(20 * s))
        rad = int(round(10 * s))
        self.setStyleSheet(f"""
        QWidget {{
            background-color: #10141F;
            color: #F2F5FA;
            font-family: "Noto Sans", "DejaVu Sans", sans-serif;
            border-top: 1px solid #26314A;
        }}
        QPushButton#Key {{
            background-color: #21293B;
            border: 1px solid #2E3954;
            border-radius: {rad}px;
            font-size: {f_key}px;
            font-weight: 600;
            color: #F4F7FC;
        }}
        QPushButton#Key:pressed, QPushButton#SpaceKey:pressed, QPushButton#ArrowKey:pressed {{
            background-color: #4C9AFF;
            color: #0B1018;
        }}
        QPushButton#SpaceKey {{
            background-color: #21293B;
            border: 1px solid #2E3954;
            border-radius: {rad}px;
            font-size: {f_spec}px;
            color: #9AA8C2;
        }}
        QPushButton#SpecKey, QPushButton#UtilKey {{
            background-color: #181F2E;
            border: 1px solid #28334B;
            border-radius: {rad}px;
            font-size: {f_spec}px;
            font-weight: 700;
            color: #CBD5E8;
        }}
        QPushButton#SpecKey:checked, QPushButton#UtilKey:checked {{
            background-color: #4C9AFF;
            color: #0B1018;
        }}
        QPushButton#ArrowKey {{
            background-color: #1B2538;
            border: 1px solid #324468;
            border-radius: {rad}px;
            font-size: {f_arr}px;
            font-weight: 700;
            color: #82B9FF;
        }}
        QPushButton#EnterKey {{
            background-color: #4C9AFF;
            border: none;
            border-radius: {rad}px;
            font-size: {f_ent}px;
            font-weight: 700;
            color: #0B1018;
        }}
        QPushButton#MicKey {{
            background-color: #1D2A3F;
            border: 1px solid #395580;
            border-radius: {rad}px;
            font-size: {f_spec}px;
            font-weight: 700;
            color: #9BC5FF;
        }}
        QPushButton#MicKey:checked {{
            background-color: #C93445;
            border-color: #FF6B7B;
        }}
        QPushButton#HideKey {{
            background-color: #272230;
            border: 1px solid #4A3954;
            border-radius: {rad}px;
            font-size: {f_ent}px;
            font-weight: 700;
            color: #E8D5FF;
        }}
        QPushButton#HackerKey {{
            background-color: #21293B;
            border: 1px solid #2E3954;
            border-radius: 7px;
            font-size: {f_hkey}px;
            font-weight: 600;
            color: #F4F7FC;
            padding: 0px;
        }}
        QPushButton#HackerKey:pressed {{
            background-color: #4C9AFF;
            color: #0B1018;
        }}
        QPushButton#HackerSpec {{
            background-color: #171E2C;
            border: 1px solid #28334B;
            border-radius: 7px;
            font-size: {f_hspec}px;
            font-weight: 700;
            color: #B8C6DF;
            padding: 0px;
        }}
        QPushButton#HackerSpec:checked {{
            background-color: #4C9AFF;
            color: #0B1018;
        }}
        QPushButton#EmojiKey {{
            background-color: #1A2130;
            border: 1px solid #263047;
            border-radius: {rad}px;
            font-size: {f_emo}px;
        }}
        QPushButton#SuggPrimary {{
            background-color: #1E324F;
            border: 1px solid #4C9AFF;
            border-radius: 9px;
            font-size: {f_spec}px;
            font-weight: 700;
            color: #FFFFFF;
        }}
        QPushButton#SuggBtn {{
            background-color: #181F2E;
            border: 1px solid #2A354E;
            border-radius: 9px;
            font-size: {f_spec}px;
            color: #CBD5E8;
        }}
        QScrollArea {{ background: transparent; border: none; }}
        """)


def main():
    os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    kbd = TouchKeyboard()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
