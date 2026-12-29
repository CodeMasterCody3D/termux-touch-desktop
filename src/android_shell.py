#!/usr/bin/env python3
"""
Android-Style Touch Shell for Termux:X11 + Debian PRoot.
Provides:
  - Bottom 3-Button Android Navigation Bar (Recents | Home | Back)
  - Full-screen Android Home Launcher (4-col app grid, search, favorites dock)
  - Full-screen Recent Apps Switcher with 1-tap Desktop Mode toggle
"""

import configparser
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PyQt6.QtCore import QEasingCurve, QPoint, QSize, Qt, QThread, QTimer, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QScroller,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine  # noqa: E402
import android_bridge  # noqa: E402

TERMUX_BIN = Path("/data/data/com.termux/files/usr/bin")
XDOTOOL = str(TERMUX_BIN / "xdotool") if (TERMUX_BIN / "xdotool").exists() else "xdotool"
PREVIEW_CACHE_DIR = Path.home() / ".cache" / "touch-desktop" / "previews"
PREVIEW_CACHE_DIR.mkdir(parents=True, exist_ok=True)


def _preview_disk_path(app_class: str) -> Path:
    safe = re.sub(r"[^a-zA-Z0-9._-]+", "_", (app_class or "app").strip().lower()) or "app"
    return PREVIEW_CACHE_DIR / f"{safe}.png"
ICON_SEARCH_ROOTS = [
    Path("/data/data/com.termux/files/usr/share/icons/breeze-dark"),
    Path("/data/data/com.termux/files/usr/share/icons/Adwaita"),
    Path("/data/data/com.termux/files/usr/share/icons/hicolor"),
    Path("/usr/share/icons/breeze-dark"),
    Path("/usr/share/icons/Adwaita"),
    Path("/usr/share/icons/hicolor"),
    Path("/data/data/com.termux/files/usr/share/pixmaps"),
    Path("/usr/share/pixmaps"),
]
_ICON_CACHE: Dict[str, QIcon] = {}

APP_DIRS = [
    Path.home() / ".local/share/applications",
    Path("/data/data/com.termux/files/usr/share/applications/pd_added"),
    Path("/data/data/com.termux/files/usr/share/applications"),
    Path("/usr/share/applications"),
]

PINNED_KEYWORDS = [
    ("Hyperbolic", "Hyperbolic", "hyperbolic-pi", "utilities-terminal"),
    ("Firefox", "Firefox", "firefox", "firefox"),
    ("Files", "Files", "thunar", "system-file-manager"),
    ("Terminal", "Terminal", "xfce4-terminal", "utilities-terminal"),
    ("Settings", "Touch Settings", "/home/cody/.local/bin/touch-settings", "preferences-system"),
]


def _make_letter_icon(letter: str, color_hex: str = "#4C9AFF") -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(color_hex))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(4, 4, 56, 56, 16, 16)
    p.setPen(QColor("#FFFFFF"))
    f = QFont("Noto Sans", 24, QFont.Weight.Bold)
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, (letter or "A")[:1].upper())
    p.end()
    return QIcon(pm)


def resolve_icon(icon_name: str, fallback_letter: str = "A") -> QIcon:
    if not icon_name:
        return _make_letter_icon(fallback_letter)
    if icon_name in _ICON_CACHE:
        return _ICON_CACHE[icon_name]

    p = Path(icon_name)
    if p.is_file():
        ic = QIcon(str(p))
        _ICON_CACHE[icon_name] = ic
        return ic

    # Try Qt theme icon first
    ic = QIcon.fromTheme(icon_name)
    if not ic.isNull():
        _ICON_CACHE[icon_name] = ic
        return ic

    # Fast targeted search in common icon directories
    exts = (".svg", ".png", ".xpm")
    subdirs = (
        "apps/48", "apps/64", "apps/32", "apps/scalable",
        "48x48/apps", "64x64/apps", "scalable/apps",
        "categories/48", "devices/48", "places/48", "preferences/32",
        "actions/32", "status/32", "",
    )
    for root in ICON_SEARCH_ROOTS:
        if not root.is_dir():
            continue
        for sub in subdirs:
            base = root / sub if sub else root
            if not base.is_dir():
                continue
            for ext in exts:
                cand = base / f"{icon_name}{ext}"
                if cand.is_file():
                    ic = QIcon(str(cand))
                    _ICON_CACHE[icon_name] = ic
                    return ic

    ic = _make_letter_icon(fallback_letter)
    _ICON_CACHE[icon_name] = ic
    return ic


def load_desktop_apps() -> List[Dict[str, str]]:
    seen = set()
    apps = []
    for d in APP_DIRS:
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.desktop")):
            cp = configparser.ConfigParser(interpolation=None)
            try:
                cp.read(f, encoding="utf-8")
            except Exception:
                continue
            if "Desktop Entry" not in cp:
                continue
            e = cp["Desktop Entry"]
            if e.get("Type", "") != "Application":
                continue
            if e.get("NoDisplay", "").lower() == "true" or e.get("Hidden", "").lower() == "true":
                continue
            name = e.get("Name", "").strip()
            exec_cmd = e.get("Exec", "").strip()
            if not name or not exec_cmd:
                continue
            # Clean desktop exec field codes (%f, %u, %F, %U, etc.)
            exec_clean = re.sub(r"\s+%[fFuUdDnNickvm]", "", exec_cmd).strip()
            key = name.lower()
            if key in seen:
                continue
            seen.add(key)
            apps.append({
                "name": name,
                "exec": exec_clean,
                "icon": e.get("Icon", "").strip(),
                "terminal": e.get("Terminal", "false").lower() == "true",
            })
    apps.sort(key=lambda a: a["name"].lower())
    return apps


HEAVY_DESKTOP_APPS = ("orca-slicer", "prusa-slicer", "gimp", "inkscape", "blender", "code", "soffice")
APP_SCALES_PATH = Path.home() / ".config" / "touch-desktop" / "app_scales.json"
SHELL_METRICS_PATH = Path("/tmp/touch-shell-metrics.json")


def compute_dynamic_app_scale(exe_name: str, screen_w: int) -> Optional[float]:
    """Compute per-app DPI scale factor so wide CAD/slicer apps fit & maximize cleanly on any phone width."""
    base = os.path.basename(exe_name or "").lower()
    # Check user overrides in ~/.config/touch-desktop/app_scales.json first
    if APP_SCALES_PATH.is_file():
        try:
            import json as _j
            ov = _j.loads(APP_SCALES_PATH.read_text(encoding="utf-8"))
            if isinstance(ov, dict) and base in ov:
                return float(ov[base])
        except Exception:
            pass
    if any(k in base for k in HEAVY_DESKTOP_APPS):
        # Shrink GTK/Qt logical scale only enough for ~1280px desktop UIs to fit comfortably on screen_w
        if screen_w < 1260:
            return round(max(0.55, min(0.92, screen_w / 1320.0)), 2)
    return None


def launch_command(cmd_str: str, in_terminal: bool = False) -> None:
    env = engine.get_xfce_dbus_env()
    env.pop("LD_PRELOAD", None)
    env.setdefault("XDG_RUNTIME_DIR", "/tmp")
    # Load unified Touch Desktop DPI/scaling vars so launched Qt/GTK apps scale cleanly
    env_sh = Path.home() / ".config" / "touch-desktop" / "env.sh"
    if env_sh.is_file():
        try:
            for line in env_sh.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line.startswith("export ") and "=" in line:
                    k, v = line[7:].split("=", 1)
                    env[k.strip()] = v.strip().strip('"').strip("'")
        except Exception:
            pass
    try:
        parts = shlex.split(cmd_str)
    except Exception:
        parts = [cmd_str]
    if not parts:
        return

    in_proot = os.path.exists("/etc/debian_version")
    exe_base = os.path.basename(parts[0])
    # Wrappers in TERMUX_BIN that intentionally run directly inside PRoot
    proot_aware_wrappers = {"hyperbolic-pi"}

    # Terminal apps MUST run on native Termux host via arun so the shell is never
    # trapped in PRoot with broken TracerPid + Termux LD_PRELOAD.
    if in_terminal:
        tbin = str(TERMUX_BIN / "xfce4-terminal") if (TERMUX_BIN / "xfce4-terminal").exists() else "xfce4-terminal"
        term_cmd = cmd_str
        if in_proot and exe_base != "pdrun" and not (TERMUX_BIN / exe_base).exists():
            if os.path.exists(f"/usr/bin/{exe_base}") or os.path.exists(f"/usr/local/bin/{exe_base}") or os.path.isabs(parts[0]):
                term_cmd = f"/data/data/com.termux/files/usr/bin/pdrun {cmd_str}"
        engine.launch_on_termux_host([tbin, "--disable-server", "-e", term_cmd])
        return

    # Termux-host-only management commands always go straight to the Termux host tunnel
    if in_proot and exe_base in ("gui", "tx11start", "tx11stop", "termux-x11", "debian"):
        target = str(TERMUX_BIN / exe_base) if (TERMUX_BIN / exe_base).exists() else parts[0]
        engine.launch_on_termux_host([target] + parts[1:])
        return

    # If running inside Debian PRoot, strip `pdrun` wrapper (pdrun refuses to run under PRoot!)
    # and attach the Freedreno/OpenGL 4.6 GPU environment so OrcaSlicer/PrusaSlicer launch cleanly!
    is_debian_app = False
    if exe_base == "pdrun" and in_proot:
        is_debian_app = True
        parts = parts[1:]
        while parts and parts[0] in ("--root", "--nogpu"):
            parts = parts[1:]
        if not parts:
            return
        env.update({
            "VK_DRIVER_FILES": "/opt/mesa-freedreno/share/vulkan/icd.d/freedreno_icd.aarch64.json",
            "VK_ICD_FILENAMES": "/opt/mesa-freedreno/share/vulkan/icd.d/freedreno_icd.aarch64.json",
            "LD_LIBRARY_PATH": "/opt/mesa-freedreno/lib/aarch64-linux-gnu",
            "LIBGL_DRIVERS_PATH": "/opt/mesa-freedreno/lib/aarch64-linux-gnu/dri",
            "MESA_LOADER_DRIVER_OVERRIDE": "kgsl",
            "vblank_mode": "3",
            "MESA_VK_WSI_PRESENT_MODE": "mailbox",
            "MESA_NO_ERROR": "1",
            "MESA_GL_VERSION_OVERRIDE": "4.6",
            "MESA_GLES_VERSION_OVERRIDE": "3.2",
            "TU_DEBUG": "noconform",
            "ZINK_DESCRIPTORS": "lazy",
            "WEBKIT_DISABLE_DMABUF_RENDERER": "1",
        })
        # If command starts with `env KEY=VAL ... cmd`, parse inline env vars cleanly
        if parts and parts[0] == "env":
            parts = parts[1:]
            while parts and "=" in parts[0] and not parts[0].startswith("/"):
                k, v = parts[0].split("=", 1)
                env[k] = v
                parts = parts[1:]
            if not parts:
                return

    exe = parts[0]
    if not os.path.isabs(exe):
        if os.path.exists(f"/usr/bin/{exe}"):
            parts[0] = f"/usr/bin/{exe}"
        elif os.path.exists(f"/usr/local/bin/{exe}"):
            parts[0] = f"/usr/local/bin/{exe}"
        elif (TERMUX_BIN / exe).exists():
            parts[0] = str(TERMUX_BIN / exe)

    # Apply dynamic per-app DPI scaling so heavy CAD/slicer apps (OrcaSlicer, PrusaSlicer, GIMP) maximize edge-to-edge!
    try:
        scr = QApplication.primaryScreen()
        sw = scr.geometry().width() if scr else 1080
    except Exception:
        sw = 1080
    scale_env: Dict[str, str] = {}
    dyn_scale = compute_dynamic_app_scale(parts[0], sw)
    if dyn_scale is not None:
        scale_env = {
            "GDK_SCALE": "1",
            "GDK_DPI_SCALE": str(dyn_scale),
            "QT_SCALE_FACTOR": str(dyn_scale),
            "QT_FONT_DPI": str(max(64, int(round(96 * dyn_scale)))),
        }
        env.update(scale_env)

    # Any native Termux binary (xfce4-terminal, thunar, firefox, mousepad, etc.)
    # MUST run on the native Termux host via arun — never trapped inside PRoot!
    resolved_base = os.path.basename(parts[0])
    is_termux_bin = parts[0].startswith(str(TERMUX_BIN) + "/") and resolved_base not in proot_aware_wrappers
    if in_proot and not is_debian_app and is_termux_bin:
        engine.launch_on_termux_host(parts, extra_env=scale_env or None)
        return

    try:
        subprocess.Popen(parts, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception:
        pass


def get_open_windows() -> List[Dict[str, str]]:
    """Return user-visible X11 windows from _NET_CLIENT_LIST."""
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    try:
        out = subprocess.check_output(["xprop", "-root", "_NET_CLIENT_LIST"], env=env, text=True, stderr=subprocess.DEVNULL, timeout=2)
    except Exception:
        return []
    m = re.search(r"#\s*(.+)$", out)
    if not m:
        return []
    win_ids = [w.strip() for w in m.group(1).split(",") if w.strip()]
    results = []
    skip_classes = {"xfce4-panel", "xfdesktop", "wrapper-2.0", "android_shell.py"}
    for wid in win_ids:
        try:
            props = subprocess.check_output(
                ["xprop", "-id", wid, "_NET_WM_NAME", "WM_NAME", "WM_CLASS", "_NET_WM_WINDOW_TYPE"],
                env=env,
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=1.5,
            )
        except Exception:
            continue
        if "_NET_WM_WINDOW_TYPE_DOCK" in props or "_NET_WM_WINDOW_TYPE_DESKTOP" in props:
            continue
        cls_m = re.search(r'WM_CLASS\(STRING\)\s*=\s*"([^"]*)"(?:,\s*"([^"]*)")?', props)
        wclass = (cls_m.group(2) or cls_m.group(1) or "").strip() if cls_m else ""
        if wclass.lower() in skip_classes:
            continue
        name_m = re.search(r'_NET_WM_NAME\(UTF8_STRING\)\s*=\s*"(.*)"', props) or re.search(r'WM_NAME\(STRING\)\s*=\s*"(.*)"', props)
        title = name_m.group(1).strip() if name_m else wclass or "Window"
        if title in ("AndroidNavBar", "AndroidHome", "AndroidRecents", "AndroidSplitDivider", "AndroidFloatBubble", "AndroidFloatBorder", "TouchKeyboard", "AndroidContextPill", "AndroidEdgeSensor"):
            continue
        results.append({"id": wid, "title": title, "class": wclass})
    return list(reversed(results))


def _wid_dec(wid_hex: str) -> str:
    try:
        return str(int(str(wid_hex).strip(), 0))
    except Exception:
        return str(wid_hex)


def _get_workarea(env: Dict[str, str]) -> Optional[Tuple[int, int, int, int]]:
    try:
        out = subprocess.check_output(
            ["xprop", "-root", "_NET_WORKAREA"],
            env=env,
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=1.0,
        )
        m = re.search(r"=\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+)", out)
        if m:
            return int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
    except Exception:
        pass
    return None


def x11_set_window_bounds(wid_hex: str, x: int, y: int, w: int, h: int, above: Optional[bool] = None) -> None:
    """Unmaximize and position/resize an X11 window cleanly."""
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    wid = _wid_dec(wid_hex)
    try:
        subprocess.run([XDOTOOL, "windowstate", "--remove", "MAXIMIZED_VERT", wid], env=env, capture_output=True, timeout=1.2)
        subprocess.run([XDOTOOL, "windowstate", "--remove", "MAXIMIZED_HORZ", wid], env=env, capture_output=True, timeout=1.2)
        if above is True:
            subprocess.run([XDOTOOL, "windowstate", "--add", "ABOVE", wid], env=env, capture_output=True, timeout=1.2)
        elif above is False:
            subprocess.run([XDOTOOL, "windowstate", "--remove", "ABOVE", wid], env=env, capture_output=True, timeout=1.2)
        subprocess.run([XDOTOOL, "windowmove", wid, str(int(x)), str(int(y))], env=env, capture_output=True, timeout=1.2)
        subprocess.run([XDOTOOL, "windowsize", wid, str(max(160, int(w))), str(max(140, int(h)))], env=env, capture_output=True, timeout=1.2)
    except Exception:
        pass


def x11_send_wm_state_maximize(wid_hex: str, add: bool = True) -> bool:
    """Atomically set or clear BOTH _NET_WM_STATE_MAXIMIZED_VERT and _NET_WM_STATE_MAXIMIZED_HORZ via EWMH."""
    import ctypes
    try:
        wid_int = int(wid_hex, 16) if str(wid_hex).startswith("0x") else int(wid_hex)
    except Exception:
        return False
    try:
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

        disp_name = os.environ.get("DISPLAY", ":0.0").encode()
        dpy = x11.XOpenDisplay(disp_name)
        if not dpy:
            return False
        root = x11.XDefaultRootWindow(dpy)
        a_st = x11.XInternAtom(dpy, b"_NET_WM_STATE", 0)
        a_v = x11.XInternAtom(dpy, b"_NET_WM_STATE_MAXIMIZED_VERT", 0)
        a_h = x11.XInternAtom(dpy, b"_NET_WM_STATE_MAXIMIZED_HORZ", 0)
        ev = _XCM()
        ev.type = 33  # ClientMessage
        ev.window = wid_int
        ev.message_type = a_st
        ev.format = 32
        ev.data[0] = 1 if add else 0  # _NET_WM_STATE_ADD / _NET_WM_STATE_REMOVE
        ev.data[1] = a_v
        ev.data[2] = a_h
        ev.data[3] = 2  # source indication: pager/shell
        x11.XSendEvent(dpy, root, 0, (1 << 20) | (1 << 19), ctypes.byref(ev))
        x11.XFlush(dpy)
        x11.XCloseDisplay(dpy)
        return True
    except Exception:
        return False


def x11_unlock_min_size(wid_hex: str) -> None:
    """Clear overly large WM_NORMAL_HINTS min_width/min_height (e.g. OrcaSlicer's 2120x1300) so XFWM4 can maximize it on a phone."""
    import ctypes
    try:
        wid_int = int(wid_hex, 16) if str(wid_hex).startswith("0x") else int(wid_hex)
    except Exception:
        return
    try:
        x11 = ctypes.CDLL("libX11.so.6")
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XAllocSizeHints.restype = ctypes.c_void_p
        x11.XGetWMNormalHints.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.POINTER(ctypes.c_long)]
        x11.XSetWMNormalHints.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]
        x11.XFree.argtypes = [ctypes.c_void_p]
        x11.XFlush.argtypes = [ctypes.c_void_p]
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]

        class _XSizeHints(ctypes.Structure):
            _fields_ = [
                ("flags", ctypes.c_long),
                ("x", ctypes.c_int), ("y", ctypes.c_int),
                ("width", ctypes.c_int), ("height", ctypes.c_int),
                ("min_width", ctypes.c_int), ("min_height", ctypes.c_int),
                ("max_width", ctypes.c_int), ("max_height", ctypes.c_int),
                ("width_inc", ctypes.c_int), ("height_inc", ctypes.c_int),
                ("min_aspect_x", ctypes.c_int), ("min_aspect_y", ctypes.c_int),
                ("max_aspect_x", ctypes.c_int), ("max_aspect_y", ctypes.c_int),
                ("base_width", ctypes.c_int), ("base_height", ctypes.c_int),
                ("win_gravity", ctypes.c_int),
            ]

        dpy = x11.XOpenDisplay(os.environ.get("DISPLAY", ":0.0").encode())
        if not dpy:
            return
        hints_ptr = x11.XAllocSizeHints()
        if not hints_ptr:
            x11.XCloseDisplay(dpy)
            return
        supplied = ctypes.c_long(0)
        ok = x11.XGetWMNormalHints(dpy, wid_int, hints_ptr, ctypes.byref(supplied))
        if ok:
            h = ctypes.cast(hints_ptr, ctypes.POINTER(_XSizeHints)).contents
            PMinSize = 1 << 4
            PBaseSize = 1 << 8
            changed = False
            if (h.flags & PMinSize) and (h.min_width > 420 or h.min_height > 420):
                h.min_width = min(h.min_width, 320)
                h.min_height = min(h.min_height, 320)
                changed = True
            if (h.flags & PBaseSize) and (h.base_width > 420 or h.base_height > 420):
                h.base_width = min(h.base_width, 320)
                h.base_height = min(h.base_height, 320)
                changed = True
            if changed:
                x11.XSetWMNormalHints(dpy, wid_int, hints_ptr)
                x11.XFlush(dpy)
        x11.XFree(hints_ptr)
        x11.XCloseDisplay(dpy)
    except Exception:
        pass


def x11_maximize_window(wid_hex: str) -> None:
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    wid = _wid_dec(wid_hex)
    try:
        x11_unlock_min_size(wid_hex)
        subprocess.run([XDOTOOL, "windowstate", "--remove", "ABOVE", wid], env=env, capture_output=True, timeout=1.2)
        if not x11_send_wm_state_maximize(wid_hex, add=True):
            subprocess.run([XDOTOOL, "windowstate", "--add", "MAXIMIZED_VERT", wid], env=env, capture_output=True, timeout=1.2)
            subprocess.run([XDOTOOL, "windowstate", "--add", "MAXIMIZED_HORZ", wid], env=env, capture_output=True, timeout=1.2)
    except Exception:
        pass


def x11_refit_maximized_window(wid_hex: str) -> None:
    """Cleanly re-maximize a window so it snaps to the new screen geometry after rotation or keyboard close."""
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    try:
        st = subprocess.check_output(["xprop", "-id", wid_hex, "_NET_WM_STATE"], env=env, text=True, stderr=subprocess.DEVNULL, timeout=0.8)
        already_max = ("_NET_WM_STATE_MAXIMIZED_VERT" in st) and ("_NET_WM_STATE_MAXIMIZED_HORZ" in st)
        if already_max:
            wa = _get_workarea(env)
            dec = _wid_dec(wid_hex)
            geom = subprocess.check_output([XDOTOOL, "getwindowgeometry", "--shell", dec], env=env, text=True, stderr=subprocess.DEVNULL, timeout=0.8)
            gw = gh = 0
            for line in geom.splitlines():
                if line.startswith("WIDTH="):
                    gw = int(line.split("=", 1)[1])
                elif line.startswith("HEIGHT="):
                    gh = int(line.split("=", 1)[1])
            if wa is not None and abs(gw - wa[2]) <= 16 and abs(gh - wa[3]) <= 48:
                # Already maximized and filling workarea — leave XFWM4 state untouched!
                return
            x11_send_wm_state_maximize(wid_hex, add=False)
            time.sleep(0.12)
        x11_send_wm_state_maximize(wid_hex, add=True)
    except Exception:
        x11_maximize_window(wid_hex)


class EdgeSwipeRevealStrip(QWidget):
    """Thin invisible bottom-edge swipe sensor for fullscreen video/immersive mode: swipe UP to slide NavBar in."""

    def __init__(self, on_reveal):
        super().__init__()
        self.on_reveal = on_reveal
        self.setWindowTitle("AndroidEdgeSensor")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet("background-color: rgba(0, 0, 0, 1);")
        self._start_y: Optional[float] = None

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self._start_y = ev.globalPosition().y()
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._start_y is not None:
            if (self._start_y - ev.globalPosition().y()) > 22.0:
                self._start_y = None
                self.on_reveal()
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        self._start_y = None
        super().mouseReleaseEvent(ev)


def x11_activate_window(wid_hex: str) -> None:
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    wid = _wid_dec(wid_hex)
    try:
        subprocess.run([XDOTOOL, "windowactivate", wid], env=env, capture_output=True, timeout=1.5)
        subprocess.run([XDOTOOL, "windowraise", wid], env=env, capture_output=True, timeout=1.2)
    except Exception:
        pass


def x11_minimize_window(wid_hex: str) -> None:
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    wid = _wid_dec(wid_hex)
    try:
        subprocess.run([XDOTOOL, "windowminimize", wid], env=env, capture_output=True, timeout=1.2)
    except Exception:
        pass


class SplitDividerBar(QWidget):
    """Orientation-aware draggable Android Split-Screen divider bar (Horizontal in Portrait, Vertical in Landscape)."""

    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        self.setWindowTitle("AndroidSplitDivider")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.bar_thickness = 22
        self._dragging = False
        self._is_landscape: Optional[bool] = None

        self.setStyleSheet("""
            QWidget { background-color: #101521; border: 1px solid #2A354E; }
            QLabel#GrabPill { background-color: #DCE4F2; border-radius: 3px; border: none; }
            QPushButton#ExitSplit {
                background-color: #262F44; color: #FFFFFF; border: none;
                border-radius: 8px; font-size: 11px; font-weight: 700; padding: 0px 6px;
            }
        """)
        self.set_orientation(False)

    def set_orientation(self, is_landscape: bool):
        if self._is_landscape is is_landscape:
            return
        self._is_landscape = is_landscape
        old = self.layout()
        if old is not None:
            while old.count():
                item = old.takeAt(0)
                w = item.widget()
                if w:
                    w.deleteLater()
            QWidget().setLayout(old)

        if is_landscape:
            lay = QVBoxLayout(self)
            lay.setContentsMargins(2, 10, 2, 10)
            lay.setSpacing(6)
            btn_x = QPushButton("✕")
            btn_x.setObjectName("ExitSplit")
            btn_x.setFixedSize(18, 22)
            btn_x.setToolTip("Exit Split Screen")
            btn_x.clicked.connect(self.shell.exit_split_screen)
            lay.addWidget(btn_x, 0, Qt.AlignmentFlag.AlignCenter)
            lay.addStretch(1)
            pill = QLabel()
            pill.setObjectName("GrabPill")
            pill.setFixedSize(5, 64)
            lay.addWidget(pill, 0, Qt.AlignmentFlag.AlignCenter)
            lay.addStretch(1)
        else:
            lay = QHBoxLayout(self)
            lay.setContentsMargins(10, 2, 10, 2)
            lay.setSpacing(6)
            lay.addStretch(1)
            pill = QLabel()
            pill.setObjectName("GrabPill")
            pill.setFixedSize(64, 5)
            lay.addWidget(pill, 0, Qt.AlignmentFlag.AlignCenter)
            lay.addStretch(1)
            btn_x = QPushButton("✕ Exit Split")
            btn_x.setObjectName("ExitSplit")
            btn_x.setFixedHeight(18)
            btn_x.clicked.connect(self.shell.exit_split_screen)
            lay.addWidget(btn_x)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._dragging:
            gp = ev.globalPosition().toPoint()
            self.shell.update_split_position(gp.x(), gp.y(), live=True)
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self._dragging:
            self._dragging = False
            gp = ev.globalPosition().toPoint()
            self.shell.update_split_position(gp.x(), gp.y(), live=False)
            ev.accept()
            return
        super().mouseReleaseEvent(ev)


class _BorderStrip(QWidget):
    """One glowing edge strip of a FloatingBorderController (supports drag-move on top-middle, resize everywhere else)."""

    def __init__(self, ctrl, role: str):
        super().__init__()
        self.ctrl = ctrl
        self.role = role  # "top", "bottom", "left", "right"
        self.setWindowTitle("AndroidFloatBorder")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._press_gp: Optional[QPoint] = None
        self._start_rect: Tuple[int, int, int, int] = (0, 0, 300, 300)
        self._mode: str = ""  # "move" or edge combo ("l","r","t","b")

        if role == "top":
            self.setStyleSheet("""
                QWidget { background-color: #1A2438; border: 2px solid #4C9AFF; border-top-left-radius: 10px; border-top-right-radius: 10px; }
                QLabel#DragPill { background-color: #6DB3FF; border-radius: 3px; border: none; }
                QPushButton#MiniBtn { background: #26334E; color: #FFFFFF; border: none; border-radius: 7px; font-size: 12px; font-weight: 700; padding: 0 6px; }
            """)
            lay = QHBoxLayout(self)
            lay.setContentsMargins(6, 2, 6, 2)
            lay.setSpacing(4)
            lay.addStretch(1)
            self.drag_pill = QLabel()
            self.drag_pill.setObjectName("DragPill")
            self.drag_pill.setFixedSize(76, 6)
            self.drag_pill.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            lay.addWidget(self.drag_pill, 0, Qt.AlignmentFlag.AlignCenter)
            lay.addStretch(1)
            btn_min = QPushButton("—")
            btn_min.setObjectName("MiniBtn")
            btn_min.setFixedSize(26, 20)
            btn_min.setToolTip("Minimize to Floating Bubble")
            btn_min.clicked.connect(self.ctrl.minimize_to_bubble)
            btn_exit = QPushButton("✕")
            btn_exit.setObjectName("MiniBtn")
            btn_exit.setFixedSize(26, 20)
            btn_exit.setToolTip("Exit Floating Mode")
            btn_exit.clicked.connect(self.ctrl.exit_float)
            lay.addWidget(btn_min)
            lay.addWidget(btn_exit)
        else:
            self.setStyleSheet("QWidget { background-color: #4C9AFF; }")

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self._press_gp = ev.globalPosition().toPoint()
            self._start_rect = self.ctrl.rect
            lx = ev.position().toPoint().x()
            if self.role == "top":
                # Top-middle 44% moves the floating window; left/right ends resize!
                w = max(1, self.width())
                if w * 0.28 <= lx <= w * 0.72:
                    self._mode = "move"
                elif lx < w * 0.28:
                    self._mode = "tl"
                else:
                    self._mode = "tr"
            elif self.role == "bottom":
                w = max(1, self.width())
                if lx < 36:
                    self._mode = "bl"
                elif lx > w - 36:
                    self._mode = "br"
                else:
                    self._mode = "b"
            elif self.role == "left":
                self._mode = "l"
            elif self.role == "right":
                self._mode = "r"
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._press_gp is not None:
            gp = ev.globalPosition().toPoint()
            dx = gp.x() - self._press_gp.x()
            dy = gp.y() - self._press_gp.y()
            self.ctrl.apply_drag(self._start_rect, self._mode, dx, dy, live=True)
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self._press_gp is not None:
            gp = ev.globalPosition().toPoint()
            dx = gp.x() - self._press_gp.x()
            dy = gp.y() - self._press_gp.y()
            self._press_gp = None
            self.ctrl.apply_drag(self._start_rect, self._mode, dx, dy, live=False)
            ev.accept()
            return
        super().mouseReleaseEvent(ev)


class FloatingBorderController:
    """Visible glowing resizable border around a Floating App, with a dedicated top-middle drag handle."""

    def __init__(self, shell, bubble: "FloatingAppBubble"):
        self.shell = shell
        self.bubble = bubble
        self.wid = bubble.wid
        self.top_h = 26
        self.edge_w = 10
        self.rect: Tuple[int, int, int, int] = (40, 80, 480, 520)
        self._last_apply = 0.0
        self.strips = {
            "top": _BorderStrip(self, "top"),
            "bottom": _BorderStrip(self, "bottom"),
            "left": _BorderStrip(self, "left"),
            "right": _BorderStrip(self, "right"),
        }

    def sync_to_rect(self, x: int, y: int, w: int, h: int):
        self.rect = (x, y, w, h)
        ew = self.edge_w
        th = self.top_h
        self.strips["top"].setGeometry(x - ew, y - th, w + ew * 2, th)
        self.strips["bottom"].setGeometry(x - ew, y + h, w + ew * 2, ew)
        self.strips["left"].setGeometry(x - ew, y, ew, h)
        self.strips["right"].setGeometry(x + w, y, ew, h)

    def show(self):
        for s in self.strips.values():
            s.show()
            s.raise_()

    def hide(self):
        for s in self.strips.values():
            s.hide()

    def destroy(self):
        for s in self.strips.values():
            s.hide()
            s.deleteLater()

    def minimize_to_bubble(self):
        if not self.bubble.is_minimized:
            self.bubble.toggle_popup()

    def exit_float(self):
        self.shell.remove_floating_app(self.wid)

    def apply_drag(self, start_rect: Tuple[int, int, int, int], mode: str, dx: int, dy: int, live: bool):
        import time as _t
        now = _t.monotonic()
        if live and (now - self._last_apply) < 0.045:
            return
        self._last_apply = now

        sw, sh = self.shell._screen_rect()
        min_y = self.shell.topbar_height + self.top_h
        max_y = sh - self.shell.nav_height - self.edge_w
        sx, sy, sw0, sh0 = start_rect
        nx, ny, nw, nh = sx, sy, sw0, sh0

        if mode == "move":
            nx = max(self.edge_w, min(sw - sw0 - self.edge_w, sx + dx))
            ny = max(min_y, min(max_y - sh0, sy + dy))
        else:
            if "l" in mode:
                new_w = max(240, sw0 - dx)
                nx = sx + (sw0 - new_w)
                nw = new_w
            if "r" in mode:
                nw = max(240, min(sw - sx - self.edge_w, sw0 + dx))
            if "t" in mode:
                new_h = max(200, sh0 - dy)
                ny = max(min_y, sy + (sh0 - new_h))
                nh = (sy + sh0) - ny
            if "b" in mode:
                nh = max(200, min(max_y - sy, sh0 + dy))

        self.sync_to_rect(nx, ny, nw, nh)
        x11_set_window_bounds(self.wid, nx, ny, nw, nh, above=True)
        for s in self.strips.values():
            s.raise_()


class FloatingAppBubble(QWidget):
    """
    Android-style draggable Floating Bubble Icon for a floating pop-up app:
    - 1-finger drag: move bubble anywhere on screen (snaps to screen edge on release)
    - 1-finger tap: toggles floating pop-up window open over top vs minimized to bubble
    - Drag to bottom nav area: exits floating mode and restores window cleanly
    """

    def __init__(self, shell, win_info: Dict[str, str]):
        super().__init__()
        self.shell = shell
        self.win_info = win_info
        self.wid = win_info["id"]
        self.is_minimized = False
        self.border = FloatingBorderController(shell, self)
        self._press_global: Optional[QPoint] = None
        self._start_pos: Optional[QPoint] = None
        self._moved = False

        self.setWindowTitle("AndroidFloatBubble")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFixedSize(62, 62)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        self.badge = QLabel()
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setFixedSize(56, 56)
        ic = resolve_icon(win_info["class"].lower(), win_info["title"])
        self.badge.setPixmap(ic.pixmap(34, 34))
        self.badge.setStyleSheet("""
            QLabel {
                background-color: rgba(22, 28, 42, 240);
                border: 2px solid #4C9AFF;
                border-radius: 28px;
            }
        """)
        lay.addWidget(self.badge)

    def _update_badge_ring(self):
        bdr = "#4C9AFF" if not self.is_minimized else "#8A97B0"
        self.badge.setStyleSheet(f"""
            QLabel {{
                background-color: rgba(22, 28, 42, 240);
                border: 2px solid {bdr};
                border-radius: 28px;
            }}
        """)

    def toggle_popup(self):
        if self.is_minimized:
            self.is_minimized = False
            x, y, w, h = self.border.rect
            x11_set_window_bounds(self.wid, x, y, w, h, above=True)
            x11_activate_window(self.wid)
            self.border.sync_to_rect(x, y, w, h)
            self.border.show()
        else:
            self.is_minimized = True
            self.border.hide()
            x11_minimize_window(self.wid)
        self._update_badge_ring()

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self._press_global = ev.globalPosition().toPoint()
            self._start_pos = self.pos()
            self._moved = False
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._press_global is not None and self._start_pos is not None:
            delta = ev.globalPosition().toPoint() - self._press_global
            if abs(delta.x()) > 8 or abs(delta.y()) > 8:
                self._moved = True
            if self._moved:
                sw, sh = self.shell._screen_rect()
                nx = max(4, min(sw - self.width() - 4, self._start_pos.x() + delta.x()))
                ny = max(self.shell.topbar_height + 4, min(sh - self.height() - 4, self._start_pos.y() + delta.y()))
                self.move(nx, ny)
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self._press_global is not None:
            self._press_global = None
            self._start_pos = None
            if not self._moved:
                self.toggle_popup()
            else:
                sw, sh = self.shell._screen_rect()
                # Dragging to very bottom exits floating mode
                if self.y() + self.height() >= sh - self.shell.nav_height - 10:
                    self.shell.remove_floating_app(self.wid)
                    return
                # Snap neatly to nearest left or right edge
                snap_x = 8 if (self.x() + self.width() // 2) < (sw // 2) else (sw - self.width() - 8)
                self.move(snap_x, self.y())
            ev.accept()
            return
        super().mouseReleaseEvent(ev)


def set_dock_strut(win_id: int, bottom_h: int, screen_w: int) -> None:
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    wid = hex(win_id)
    try:
        subprocess.run(
            ["xprop", "-id", wid, "-f", "_NET_WM_WINDOW_TYPE", "32a", "-set", "_NET_WM_WINDOW_TYPE", "_NET_WM_WINDOW_TYPE_DOCK"],
            env=env, capture_output=True, timeout=2,
        )
        subprocess.run(
            ["xprop", "-id", wid, "-f", "_NET_WM_STATE", "32a", "-set", "_NET_WM_STATE", "_NET_WM_STATE_STICKY,_NET_WM_STATE_ABOVE,_NET_WM_STATE_SKIP_TASKBAR,_NET_WM_STATE_SKIP_PAGER"],
            env=env, capture_output=True, timeout=2,
        )
        strut = f"0, 0, 0, {bottom_h}, 0, 0, 0, 0, 0, 0, 0, {max(0, screen_w - 1)}"
        subprocess.run(
            ["xprop", "-id", wid, "-f", "_NET_WM_STRUT_PARTIAL", "32c", "-set", "_NET_WM_STRUT_PARTIAL", strut],
            env=env, capture_output=True, timeout=2,
        )
        subprocess.run(
            ["xprop", "-id", wid, "-f", "_NET_WM_STRUT", "32c", "-set", "_NET_WM_STRUT", f"0, 0, 0, {bottom_h}"],
            env=env, capture_output=True, timeout=2,
        )
    except Exception:
        pass


def set_home_below_layer(win_id: int) -> None:
    """Pin AndroidHome as the permanent bottom desktop canvas (above xfdesktop, strictly below normal apps)."""
    import ctypes
    try:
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

        disp_name = os.environ.get("DISPLAY", ":0.0").encode()
        dpy = x11.XOpenDisplay(disp_name)
        if not dpy:
            return
        root = x11.XDefaultRootWindow(dpy)
        a_st = x11.XInternAtom(dpy, b"_NET_WM_STATE", 0)
        for pair in (
            (b"_NET_WM_STATE_BELOW", b"_NET_WM_STATE_STICKY"),
            (b"_NET_WM_STATE_SKIP_TASKBAR", b"_NET_WM_STATE_SKIP_PAGER"),
        ):
            ev = _XCM()
            ev.type = 33
            ev.window = int(win_id)
            ev.message_type = a_st
            ev.format = 32
            ev.data[0] = 1  # _NET_WM_STATE_ADD
            ev.data[1] = x11.XInternAtom(dpy, pair[0], 0)
            ev.data[2] = x11.XInternAtom(dpy, pair[1], 0)
            ev.data[3] = 2
            x11.XSendEvent(dpy, root, 0, (1 << 20) | (1 << 19), ctypes.byref(ev))
        x11.XFlush(dpy)
        x11.XCloseDisplay(dpy)
    except Exception:
        pass


def resolve_android_icon(package: str, name: str) -> QIcon:
    """Return the real extracted Android APK icon if cached on disk, else a colorful squircle letter icon."""
    key = f"android:{package}"
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    p = android_bridge.get_android_icon_path(package)
    if p is not None and p.is_file():
        ic = QIcon(str(p))
        if not ic.isNull():
            _ICON_CACHE[key] = ic
            return ic
    return _make_letter_icon(name, android_bridge.app_badge_color(package))


class AndroidIconWorker(QThread):
    """Thread-safe background extractor for real Android APK icons & labels (uses QImage, never X11)."""

    icon_ready = pyqtSignal(str, str, str)  # package, png_path, real_label

    def __init__(self, parent=None):
        super().__init__(parent)
        self._running = True

    def stop(self):
        self._running = False

    def run(self):
        try:
            import apk_icon_extractor
        except Exception:
            return
        try:
            apps = android_bridge.get_android_apps()
        except Exception:
            return
        if not apps:
            return
        # Prioritize the 5 quick Home Screen apps first so they appear with real icons immediately!
        quick_pkgs = {a["package"] for a in android_bridge.get_quick_android_apps()}
        ordered = [a for a in apps if a["package"] in quick_pkgs] + [a for a in apps if a["package"] not in quick_pkgs]
        for app in ordered:
            if not self._running:
                return
            pkg = app.get("package", "")
            if not pkg:
                continue
            ir = int(app.get("icon_res", 0) or 0)
            lr = int(app.get("label_res", 0) or 0)
            already_icon = android_bridge.get_android_icon_path(pkg)
            already_label = bool(app.get("real_label"))
            if already_icon is not None and (already_label or lr == 0):
                continue
            if ir == 0 and lr == 0:
                continue
            try:
                icon_p, real_label = apk_icon_extractor.extract_app_icon_and_label(
                    pkg, icon_res_id=ir, label_res_id=lr, force=False,
                )
                if real_label:
                    android_bridge.update_cached_app_label(pkg, real_label)
                if (icon_p and icon_p.is_file()) or real_label:
                    self.icon_ready.emit(pkg, str(icon_p) if (icon_p and icon_p.is_file()) else "", real_label or "")
            except Exception:
                continue


class AndroidStatusPoller(QThread):
    """Background poller for live Android battery % and LTE/5G signal bars (never blocks Qt UI)."""

    status_updated = pyqtSignal(dict)

    def __init__(self, parent=None, interval_sec: float = 10.0):
        super().__init__(parent)
        self._interval = interval_sec
        self._running = True
        self._wake = False

    def trigger_refresh(self):
        self._wake = True

    def stop(self):
        self._running = False
        self._wake = True

    def run(self):
        while self._running:
            self._wake = False
            try:
                st = android_bridge.get_android_status()
                if self._running:
                    self.status_updated.emit(st)
            except Exception:
                pass
            deadline = time.monotonic() + self._interval
            while self._running and not self._wake and time.monotonic() < deadline:
                time.sleep(0.25)


class AndroidStatusPill(QWidget):
    """Crisp Android-style top-right status cluster: LTE/5G signal bars + Battery icon & percentage."""

    tapped = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._status: Dict[str, object] = {
            "battery_pct": -1,
            "charging": False,
            "net_type": "LTE",
            "signal_bars": 0,
            "carrier": "",
            "wifi_connected": False,
            "wifi_bars": 0,
        }
        self.setFixedHeight(36)
        self.setMinimumWidth(148)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Tap to refresh signal & battery status")

    def _compute_needed_width(self) -> int:
        from PyQt6.QtGui import QFontMetrics
        w = 11.0
        if self._status.get("wifi_connected"):
            w += 22.0
        net = str(self._status.get("net_type") or "")
        if net:
            fm_net = QFontMetrics(QFont("Noto Sans", 8, QFont.Weight.Bold))
            w += fm_net.horizontalAdvance(net) + 5.0
        w += 4 * (3.2 + 2.2) + 8.0  # 4 signal bars + gap
        w += 8.0                     # divider + gap
        pct = int(self._status.get("battery_pct", -1))
        pct_text = f"{pct}%" if pct >= 0 else "--%"
        fm_pct = QFontMetrics(QFont("Noto Sans", 9, QFont.Weight.Bold))
        w += fm_pct.horizontalAdvance(pct_text) + 5.0
        w += 28.0                    # battery body (24) + nub (4)
        w += 12.0                    # right padding
        return int(round(w))

    def update_status(self, status: Dict[str, object]):
        self._status = dict(status or {})
        carrier = str(self._status.get("carrier") or "")
        net = str(self._status.get("net_type") or "")
        pct = int(self._status.get("battery_pct", -1))
        chg = bool(self._status.get("charging", False))
        parts = []
        if carrier or net:
            parts.append(" ".join(p for p in (carrier, net) if p))
        if pct >= 0:
            parts.append(f"Battery {pct}%{' (Charging)' if chg else ''}")
        self.setToolTip(" • ".join(parts) if parts else "Android Status")
        self.setFixedWidth(self._compute_needed_width())
        self.update()

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self.tapped.emit()
            ev.accept()
            return
        super().mouseReleaseEvent(ev)

    def paintEvent(self, ev):
        from PyQt6.QtCore import QPointF, QRectF
        from PyQt6.QtGui import QPen, QPolygonF

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setBrush(QColor(22, 28, 42, 232))
        p.setPen(QPen(QColor("#2E3B56"), 1.0))
        p.drawRoundedRect(rect, 13.0, 13.0)

        x = 11.0
        cy = self.height() / 2.0

        # Optional Wi-Fi arc indicator when connected
        if self._status.get("wifi_connected"):
            wbars = int(self._status.get("wifi_bars", 3))
            cx = x + 8.0
            by = cy + 6.0
            for idx, rad in enumerate((4.0, 7.5, 11.0)):
                col = QColor("#60A5FA") if wbars >= (idx + 1) else QColor("#3B4761")
                p.setPen(QPen(col, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawArc(QRectF(cx - rad, by - rad, rad * 2, rad * 2), 45 * 16, 90 * 16)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#60A5FA") if wbars > 0 else QColor("#3B4761"))
            p.drawEllipse(QRectF(cx - 1.4, by - 1.4, 2.8, 2.8))
            x += 22.0

        # Cellular network label (LTE / 5G / 3G)
        net_type = str(self._status.get("net_type") or "")
        bars = max(0, min(4, int(self._status.get("signal_bars", 0))))
        if net_type:
            p.setPen(QColor("#DCE6F8"))
            f_net = QFont("Noto Sans", 8, QFont.Weight.Bold)
            p.setFont(f_net)
            fm_net = p.fontMetrics()
            nw = fm_net.horizontalAdvance(net_type)
            p.drawText(QRectF(x, 0, nw + 2, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, net_type)
            x += nw + 5.0

        # 4 ascending signal strength bars
        bar_w = 3.2
        bar_gap = 2.2
        bar_heights = (5.0, 8.5, 12.0, 15.5)
        base_y = cy + 7.5
        p.setPen(Qt.PenStyle.NoPen)
        for i, bh in enumerate(bar_heights):
            active = (i < bars)
            p.setBrush(QColor("#F2F6FF") if active else QColor("#3A4660"))
            bx = x + i * (bar_w + bar_gap)
            p.drawRoundedRect(QRectF(bx, base_y - bh, bar_w, bh), 1.3, 1.3)
        x += len(bar_heights) * (bar_w + bar_gap) + 8.0

        # Subtle vertical divider
        p.setPen(QPen(QColor("#2F3B54"), 1.0))
        p.drawLine(int(x), int(cy - 7), int(x), int(cy + 7))
        x += 8.0

        # Battery % text + vector battery icon
        pct = int(self._status.get("battery_pct", -1))
        charging = bool(self._status.get("charging", False))
        if charging:
            bat_col = QColor("#34D399")
        elif 0 <= pct <= 15:
            bat_col = QColor("#F87171")
        elif 0 <= pct <= 30:
            bat_col = QColor("#FBBF24")
        else:
            bat_col = QColor("#F2F6FF")

        pct_text = f"{pct}%" if pct >= 0 else "--%"
        p.setPen(bat_col)
        f_pct = QFont("Noto Sans", 9, QFont.Weight.Bold)
        p.setFont(f_pct)
        fm_pct = p.fontMetrics()
        pw = fm_pct.horizontalAdvance(pct_text)
        p.drawText(QRectF(x, 0, pw + 2, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, pct_text)
        x += pw + 5.0

        # Vector battery body + terminal nub
        bw, bh = 24.0, 13.0
        by = cy - bh / 2.0
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#C8D4EA"), 1.5))
        p.drawRoundedRect(QRectF(x, by, bw, bh), 3.0, 3.0)
        # Positive nub on right
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#C8D4EA"))
        p.drawRoundedRect(QRectF(x + bw + 1.2, cy - 3.0, 2.4, 6.0), 1.0, 1.0)
        # Inner charge fill
        if pct > 0:
            fill_max = bw - 4.0
            fill_w = max(2.2, fill_max * (min(100, pct) / 100.0))
            p.setBrush(bat_col)
            p.drawRoundedRect(QRectF(x + 2.0, by + 2.0, fill_w, bh - 4.0), 1.5, 1.5)
        # Crisp lightning bolt when charging
        if charging:
            bolt = QPolygonF([
                QPointF(x + bw * 0.56, by + 1.5),
                QPointF(x + bw * 0.30, cy + 0.5),
                QPointF(x + bw * 0.50, cy + 0.5),
                QPointF(x + bw * 0.44, by + bh - 1.5),
                QPointF(x + bw * 0.70, cy - 0.5),
                QPointF(x + bw * 0.50, cy - 0.5),
            ])
            p.setBrush(QColor("#0B1018"))
            p.setPen(QPen(QColor("#FFFFFF"), 0.8))
            p.drawPolygon(bolt)
        p.end()


class HomeOverlay(QWidget):
    """
    Persistent One UI / Android-Style Desktop Home Screen + Swipe-Up Anywhere App Drawer:
      - Always mapped at the bottom desktop layer (_NET_WM_STATE_BELOW, full-bleed 0..sw x 0..sh)
        so the bare XFCE desktop background is NEVER exposed behind/between apps.
      - Page 0 (Home Screen): Clock/Date widget, featured 4-col squircle app shortcuts,
        pill search bar, swipe-up cue, and 5-icon pinned dock.
      - Swipe UP from ANYWHERE on the Home Screen -> opens Page 1 (Full All-Apps Drawer with Linux/Android toggle).
      - Pressing Home (○) minimizes active apps and returns cleanly to Page 0 (Home Screen).
    """

    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        self.setWindowTitle("AndroidHome")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnBottomHint
        )
        self.all_apps = load_desktop_apps()
        self.show_android_apps = False
        self._swipe_start_y: Optional[float] = None
        self._in_drawer: bool = False

        self.root_layout = QVBoxLayout(self)
        self.root_layout.setContentsMargins(0, 0, 0, 0)
        self.root_layout.setSpacing(0)

        from PyQt6.QtWidgets import QStackedWidget
        self.pages = QStackedWidget()
        self.root_layout.addWidget(self.pages, 1)

        self.pages.addWidget(self._build_home_page())
        self.pages.addWidget(self._build_drawer_page())
        self.pages.setCurrentIndex(0)

        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(self._update_home_clock)
        self._clock_timer.start(15000)
        self._update_home_clock()

        self._android_tiles: Dict[str, List[QToolButton]] = {}
        self._icon_worker = AndroidIconWorker(self)
        self._icon_worker.icon_ready.connect(self._on_android_icon_ready)
        self._icon_worker.start()

    def _on_android_icon_ready(self, pkg: str, icon_path: str, real_label: str):
        if icon_path and os.path.isfile(icon_path):
            ic = QIcon(icon_path)
            if not ic.isNull():
                _ICON_CACHE[f"android:{pkg}"] = ic
                for tb in list(self._android_tiles.get(pkg, [])):
                    try:
                        tb.setIcon(ic)
                    except RuntimeError:
                        pass
        if real_label:
            short = real_label[:12] + "…" if len(real_label) > 13 else real_label
            for tb in list(self._android_tiles.get(pkg, [])):
                try:
                    tb.setText(short)
                except RuntimeError:
                    pass

    def _build_home_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("OneUIHome")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 16, 16, 14)
        lay.setSpacing(12)

        # Top One UI Clock / Date Widget + Desktop Mode pill (LTE/Battery lives in the Top Bar!)
        hdr = QHBoxLayout()
        clk_col = QVBoxLayout()
        clk_col.setSpacing(2)
        self.home_clock_lbl = QLabel("12:00")
        self.home_clock_lbl.setObjectName("HomeClock")
        self.home_date_lbl = QLabel("Touch Desktop")
        self.home_date_lbl.setObjectName("HomeDate")
        clk_col.addWidget(self.home_clock_lbl)
        clk_col.addWidget(self.home_date_lbl)
        hdr.addLayout(clk_col)
        hdr.addStretch()

        btn_desk = QPushButton("🖥 Desktop")
        btn_desk.setObjectName("ModePill")
        btn_desk.setMinimumHeight(36)
        btn_desk.clicked.connect(self.shell.switch_to_desktop_mode)
        hdr.addWidget(btn_desk, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(hdr)

        # Home Screen Featured Squircle App Grid (4 columns x 2 rows)
        self.home_grid_host = QWidget()
        self.home_grid = QGridLayout(self.home_grid_host)
        self.home_grid.setSpacing(12)
        self.home_grid.setContentsMargins(0, 4, 0, 4)
        lay.addWidget(self.home_grid_host)

        # Middle One UI Pill Search Bar (tapping opens App Drawer search!)
        search_pill = QPushButton("🔍   Search Linux && Android apps…")
        search_pill.setObjectName("HomeSearchPill")
        search_pill.setMinimumHeight(46)
        search_pill.clicked.connect(lambda: self.open_drawer(focus_search=True))
        lay.addWidget(search_pill)

        # Quick Android Apps section right on the Home Screen (1-tap launch + All Android drawer button)
        android_card = QFrame()
        android_card.setObjectName("FavDock")
        ac_lay = QVBoxLayout(android_card)
        ac_lay.setContentsMargins(10, 8, 10, 8)
        ac_lay.setSpacing(6)
        ac_hdr = QHBoxLayout()
        ac_hdr.setContentsMargins(4, 0, 2, 0)
        ac_title = QLabel("Android Apps")
        ac_title.setObjectName("HomeDate")
        ac_hdr.addWidget(ac_title)
        ac_hdr.addStretch()
        btn_all_android = QPushButton("All Android ▸")
        btn_all_android.setObjectName("ModePill")
        btn_all_android.setMinimumHeight(30)
        btn_all_android.clicked.connect(lambda: self.open_drawer(focus_search=False, android_tab=True))
        ac_hdr.addWidget(btn_all_android)
        ac_lay.addLayout(ac_hdr)

        self.android_quick_row = QHBoxLayout()
        self.android_quick_row.setContentsMargins(0, 0, 0, 0)
        self.android_quick_row.setSpacing(4)
        ac_lay.addLayout(self.android_quick_row)
        lay.addWidget(android_card)

        lay.addStretch(1)

        # Subtle swipe-up cue
        cue = QLabel("⌃   Swipe up anywhere for App Drawer")
        cue.setObjectName("CardHint")
        cue.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(cue)

        # Bottom 5-Icon Pinned One UI Dock
        fav_bar = QFrame()
        fav_bar.setObjectName("FavDock")
        fav_lay = QHBoxLayout(fav_bar)
        fav_lay.setContentsMargins(6, 8, 6, 8)
        fav_lay.setSpacing(4)
        self._dock_btns: List[QToolButton] = []
        dock_ic = max(42, int(round(self._home_icon_px() * 0.78)))
        for short_label, match_name, fallback_cmd, fallback_icon in PINNED_KEYWORDS:
            app_match = next((a for a in self.all_apps if match_name.lower() in a["name"].lower()), None)
            cmd = app_match["exec"] if app_match else fallback_cmd
            ic_name = app_match["icon"] if app_match else fallback_icon
            tb = QToolButton()
            tb.setObjectName("AppTile")
            tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            tb.setText(short_label)
            tb.setIcon(resolve_icon(ic_name, short_label))
            tb.setIconSize(QSize(dock_ic, dock_ic))
            tb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            tb.setMinimumHeight(dock_ic + 28)
            tb.clicked.connect(lambda checked, c=cmd: self._open_app(c, False))
            fav_lay.addWidget(tb)
            self._dock_btns.append(tb)
        lay.addWidget(fav_bar)
        return page

    def _home_icon_px(self) -> int:
        """Read user-configured Home/Drawer app icon size (default 84px = true Samsung One UI size)."""
        try:
            v = int(engine.load_config().get("home_icon_size", 84))
            return max(48, min(112, v))
        except Exception:
            return 84

    def _refresh_dock_icon_sizes(self):
        dock_ic = max(42, int(round(self._home_icon_px() * 0.78)))
        for tb in getattr(self, "_dock_btns", []):
            tb.setIconSize(QSize(dock_ic, dock_ic))
            tb.setMinimumHeight(dock_ic + 28)

    def _build_drawer_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 14, 14, 12)
        lay.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(8)
        btn_back_home = QPushButton("⌄")
        btn_back_home.setObjectName("ModePill")
        btn_back_home.setFixedSize(44, 44)
        btn_back_home.setToolTip("Back to Home Screen")
        btn_back_home.clicked.connect(self.show_home_page)
        top.addWidget(btn_back_home)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search apps…")
        self.search.setMinimumHeight(44)
        self.search.textChanged.connect(self._populate_grid)
        self.search.mousePressEvent = self._on_search_tap
        top.addWidget(self.search, 1)

        self.btn_android_tab = QPushButton("Android")
        self.btn_android_tab.setObjectName("ModePill")
        self.btn_android_tab.setCheckable(True)
        self.btn_android_tab.setMinimumHeight(44)
        self.btn_android_tab.clicked.connect(self._toggle_android_tab)
        top.addWidget(self.btn_android_tab)
        lay.addLayout(top)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        QScroller.grabGesture(self.scroll.viewport(), QScroller.ScrollerGestureType.LeftMouseButtonGesture)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setSpacing(10)
        self.grid.setContentsMargins(2, 2, 2, 12)
        self.scroll.setWidget(self.grid_host)
        lay.addWidget(self.scroll, 1)
        return page

    def _update_home_clock(self):
        import datetime as _dt
        now = _dt.datetime.now()
        self.home_clock_lbl.setText(now.strftime("%I:%M").lstrip("0") or "12:00")
        self.home_date_lbl.setText(now.strftime("%A, %b %d"))

    def _populate_home_featured(self):
        while self.home_grid.count():
            item = self.home_grid.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        # First include any user shortcuts from ~/Desktop/*.desktop so your Home Screen shows YOUR shortcuts!
        chosen = []
        used = set()
        desk_dir = Path.home() / "Desktop"
        if desk_dir.is_dir():
            for f in sorted(desk_dir.glob("*.desktop")):
                cp = configparser.ConfigParser(interpolation=None)
                try:
                    cp.read(f, encoding="utf-8")
                    e = cp["Desktop Entry"]
                    nm = e.get("Name", "").strip()
                    ex = re.sub(r"\s+%[fFuUdDnNickvm]", "", e.get("Exec", "").strip()).strip()
                    if nm and ex and nm not in used:
                        chosen.append({"name": nm, "exec": ex, "icon": e.get("Icon", "").strip(), "terminal": e.get("Terminal", "false").lower() == "true"})
                        used.add(nm)
                except Exception:
                    pass
        featured_keys = [
            "OrcaSlicer", "Touch Settings", "Keyboard Settings", "Firefox",
            "Chromium", "Thunar", "Terminal", "VS Code",
        ]
        for fk in featured_keys:
            if len(chosen) >= 8:
                break
            m = next((a for a in self.all_apps if fk.lower() in a["name"].lower() and a["name"] not in used), None)
            if m:
                chosen.append(m)
                used.add(m["name"])
        for a in self.all_apps:
            if len(chosen) >= 8:
                break
            if a["name"] not in used:
                chosen.append(a)
                used.add(a["name"])
        ic_px = self._home_icon_px()
        for idx, app in enumerate(chosen[:8]):
            tb = QToolButton()
            tb.setObjectName("AppTile")
            tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            label = app["name"][:12] + "…" if len(app["name"]) > 13 else app["name"]
            tb.setText(label)
            tb.setIcon(resolve_icon(app["icon"], app["name"]))
            tb.setIconSize(QSize(ic_px, ic_px))
            tb.setMinimumHeight(ic_px + 34)
            tb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            tb.clicked.connect(lambda checked, c=app["exec"], t=app["terminal"]: self._open_app(c, t))
            self.home_grid.addWidget(tb, idx // 4, idx % 4)
        self._refresh_dock_icon_sizes()
        self._populate_home_android_quick()

    def _populate_home_android_quick(self):
        while self.android_quick_row.count():
            item = self.android_quick_row.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        q_ic = max(44, int(round(self._home_icon_px() * 0.80)))
        for app in android_bridge.get_quick_android_apps():
            tb = QToolButton()
            tb.setObjectName("AppTile")
            tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            label = app["name"][:10] + "…" if len(app["name"]) > 11 else app["name"]
            tb.setText(label)
            tb.setIcon(resolve_android_icon(app["package"], app["name"]))
            tb.setIconSize(QSize(q_ic, q_ic))
            tb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            tb.setMinimumHeight(q_ic + 30)
            tb.clicked.connect(
                lambda checked, pkg=app["package"], nm=app["name"], act=app.get("activity", ""): self._open_android_app(pkg, nm, act)
            )
            self._android_tiles.setdefault(app["package"], []).append(tb)
            self.android_quick_row.addWidget(tb)

    def show_home_page(self):
        self._in_drawer = False
        self.pages.setCurrentIndex(0)

    def open_drawer(self, focus_search: bool = False, android_tab: bool = False):
        self._in_drawer = True
        self.show_android_apps = bool(android_tab)
        self.btn_android_tab.setChecked(self.show_android_apps)
        self.btn_android_tab.setText("Linux" if self.show_android_apps else "Android")
        self.search.clear()
        self._populate_grid()
        self.pages.setCurrentIndex(1)
        if focus_search:
            self.search.setFocus()
            try:
                Path("/tmp/touch-kbd-open").write_text("1", encoding="utf-8")
            except OSError:
                pass

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self._swipe_start_y = ev.globalPosition().y()
        super().mousePressEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self._swipe_start_y is not None:
            dy = ev.globalPosition().y() - self._swipe_start_y
            self._swipe_start_y = None
            # Swipe UP anywhere on Home Screen -> open App Drawer!
            if not self._in_drawer and dy < -45.0:
                self.open_drawer(focus_search=False)
                ev.accept()
                return
            # Swipe DOWN at top of App Drawer -> return to Home Screen!
            if self._in_drawer and dy > 80.0 and self.scroll.verticalScrollBar().value() <= 4:
                self.show_home_page()
                ev.accept()
                return
        super().mouseReleaseEvent(ev)

    def _on_search_tap(self, ev):
        QLineEdit.mousePressEvent(self.search, ev)
        try:
            Path("/tmp/touch-kbd-open").write_text("1", encoding="utf-8")
        except OSError:
            pass

    def _toggle_android_tab(self):
        self.show_android_apps = self.btn_android_tab.isChecked()
        self.btn_android_tab.setText("Linux" if self.show_android_apps else "Android")
        self._populate_grid(self.search.text())

    def _populate_grid(self, query: str = ""):
        while self.grid.count():
            item = self.grid.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        q = query.strip().lower()
        cols = 4
        if self.show_android_apps:
            a_apps = [
                a for a in android_bridge.get_android_apps()
                if (not q or q in a["name"].lower() or q in a["package"].lower())
            ]
            for idx, app in enumerate(a_apps):
                tb = QToolButton()
                tb.setObjectName("AppTile")
                tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
                label = app["name"][:12] + "…" if len(app["name"]) > 13 else app["name"]
                tb.setText(label)
                ic_px = self._home_icon_px()
                tb.setIcon(resolve_android_icon(app["package"], app["name"]))
                tb.setIconSize(QSize(ic_px, ic_px))
                tb.setMinimumHeight(ic_px + 34)
                tb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                tb.clicked.connect(
                    lambda checked, pkg=app["package"], nm=app["name"], act=app.get("activity", ""): self._open_android_app(pkg, nm, act)
                )
                self._android_tiles.setdefault(app["package"], []).append(tb)
                self.grid.addWidget(tb, idx // cols, idx % cols)
            return

        ic_px = self._home_icon_px()
        filtered = [a for a in self.all_apps if (not q or q in a["name"].lower())]
        tile_idx = 0
        for app in filtered:
            tb = QToolButton()
            tb.setObjectName("AppTile")
            tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            label = app["name"]
            if len(label) > 13:
                label = label[:12] + "…"
            tb.setText(label)
            tb.setIcon(resolve_icon(app["icon"], app["name"]))
            tb.setIconSize(QSize(ic_px, ic_px))
            tb.setMinimumHeight(ic_px + 34)
            tb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            tb.clicked.connect(lambda checked, c=app["exec"], t=app["terminal"]: self._open_app(c, t))
            self.grid.addWidget(tb, tile_idx // cols, tile_idx % cols)
            tile_idx += 1

        # Unified search: when typing a query on the Linux tab, also include matching Android apps!
        if q:
            a_matches = [
                a for a in android_bridge.get_android_apps()
                if (q in a["name"].lower() or q in a["package"].lower())
            ][:24]
            for app in a_matches:
                tb = QToolButton()
                tb.setObjectName("AppTile")
                tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
                label = app["name"][:12] + "…" if len(app["name"]) > 13 else app["name"]
                tb.setText(label)
                tb.setIcon(resolve_android_icon(app["package"], app["name"]))
                tb.setIconSize(QSize(ic_px, ic_px))
                tb.setMinimumHeight(ic_px + 34)
                tb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                tb.clicked.connect(
                    lambda checked, pkg=app["package"], nm=app["name"], act=app.get("activity", ""): self._open_android_app(pkg, nm, act)
                )
                self._android_tiles.setdefault(app["package"], []).append(tb)
                self.grid.addWidget(tb, tile_idx // cols, tile_idx % cols)
                tile_idx += 1

    def _find_minimized_matching_window(self, cmd: str) -> Optional[str]:
        """If a matching app window is already running & minimized, return its X11 window ID so we restore it."""
        try:
            parts = shlex.split(cmd)
        except Exception:
            parts = [cmd]
        tokens = []
        for p in parts:
            b = os.path.basename(p).lower()
            if b in ("env", "pdrun", "--root", "--nogpu", "bash", "sh", "python3"):
                continue
            if "=" in p and not p.startswith("/"):
                continue
            tokens.append(b)
            break
        if not tokens:
            return None
        needle = tokens[0].replace(".py", "")
        alias_map = {
            "hyperbolic-pi": ("hyperbolic", "native_trainer_desktop", "pi-harness"),
            "touch-settings": ("control_center", "touch desktop"),
            "touch-keyboard-settings": ("keyboard_settings", "keyboard settings"),
            "orca-slicer": ("orca", "orcaslicer"),
            "prusa-slicer": ("prusa", "prusaslicer"),
            "firefox": ("firefox",),
            "xfce4-terminal": ("xfce4-terminal",),
            "thunar": ("thunar",),
        }
        keys = alias_map.get(needle, (needle,))
        env = dict(os.environ)
        env.setdefault("DISPLAY", ":0.0")
        for w in get_open_windows():
            hay = f"{w.get('class', '')} {w.get('title', '')}".lower()
            if not any(k in hay for k in keys):
                continue
            try:
                st = subprocess.check_output(
                    ["xprop", "-id", w["id"], "_NET_WM_STATE"],
                    env=env, text=True, stderr=subprocess.DEVNULL, timeout=0.5,
                ).lower()
                if "_net_wm_state_hidden" in st:
                    return w["id"]
            except Exception:
                continue
        return None

    def _open_android_app(self, package: str, name: str, activity: str = ""):
        # Keep HomeOverlay mapped as the permanent desktop canvas underneath!
        if self._in_drawer:
            QTimer.singleShot(350, self.show_home_page)
        android_bridge.launch_android_app(package, name, activity)

    def _open_app(self, cmd: str, in_term: bool):
        # Keep HomeOverlay mapped as the permanent desktop canvas underneath — zero flash of XFCE desktop!
        try:
            Path("/tmp/touch-kbd-hide").write_text("1", encoding="utf-8")
        except OSError:
            pass
        if self._in_drawer:
            QTimer.singleShot(350, self.show_home_page)
        existing_wid = None if in_term else self._find_minimized_matching_window(cmd)
        if existing_wid:
            x11_activate_window(existing_wid)
            if not self.shell.is_freeform_spaces() and existing_wid not in self.shell.floating_bubbles:
                QTimer.singleShot(80, lambda w=existing_wid: x11_maximize_window(w))
            return
        launch_command(cmd, in_term)

    def apply_screen_geometry(self, sw: int, sh: int, topbar_h: int, nav_h: int):
        """Fill the exact area between topbar and navbar so zero xfdesktop pixels peek through and nothing clips."""
        env = dict(os.environ)
        env.setdefault("DISPLAY", ":0.0")
        wa = _get_workarea(env)
        top_y = max(0, topbar_h)
        if wa is not None and 0 <= wa[1] <= 80:
            top_y = max(top_y, wa[1])
        h = max(240, sh - top_y - max(0, nav_h))
        self.root_layout.setContentsMargins(0, 0, 0, 0)
        if (self.x(), self.y(), self.width(), self.height()) != (0, top_y, sw, h):
            self.setGeometry(0, top_y, sw, h)
        if not self.isVisible():
            self.show()
        set_home_below_layer(int(self.winId()))

    def refresh_and_show(self, sw: int, sh: int, topbar_h: int, nav_h: int, *, activate: bool = False):
        self.shell._home_shown_at = time.monotonic()
        self.all_apps = load_desktop_apps()
        self._update_home_clock()
        self._populate_home_featured()
        self.show_home_page()
        self.apply_screen_geometry(sw, sh, topbar_h, nav_h)
        if activate:
            self.activateWindow()

    def closeEvent(self, ev):
        if getattr(self.shell, "_quitting", False):
            try:
                self._status_poller.stop()
            except Exception:
                pass
            try:
                self._icon_worker.stop()
            except Exception:
                pass
            super().closeEvent(ev)
        else:
            ev.ignore()


def get_window_geometry(wid_hex: str) -> Optional[Tuple[int, int, int, int]]:
    """Return (x, y, width, height) of an X11 window via xwininfo."""
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    try:
        out = subprocess.check_output(["xwininfo", "-id", wid_hex], env=env, text=True, stderr=subprocess.DEVNULL, timeout=1.5)
    except Exception:
        return None
    mx = re.search(r"Absolute upper-left X:\s*(-?\d+)", out)
    my = re.search(r"Absolute upper-left Y:\s*(-?\d+)", out)
    mw = re.search(r"Width:\s*(\d+)", out)
    mh = re.search(r"Height:\s*(\d+)", out)
    if mx and my and mw and mh:
        return int(mx.group(1)), int(my.group(1)), int(mw.group(1)), int(mh.group(1))
    return None


def get_active_window_hex() -> Optional[str]:
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    try:
        dec = subprocess.check_output([XDOTOOL, "getactivewindow"], env=env, text=True, stderr=subprocess.DEVNULL, timeout=1.0).strip()
        if dec.isdigit():
            return hex(int(dec))
    except Exception:
        pass
    return None


def has_visible_app_window() -> bool:
    """Return True if at least one normal (non-shell, non-desktop, non-minimized) app window is visible."""
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    try:
        out = subprocess.check_output(
            ["xprop", "-root", "_NET_CLIENT_LIST"],
            env=env,
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=1.0,
        )
    except Exception:
        return True  # Fail safe: assume app visible on X11 query error
    wids = re.findall(r"0x[0-9a-fA-F]+", out)
    if not wids:
        return False
    skip_types = (
        "_net_wm_window_type_dock",
        "_net_wm_window_type_desktop",
        "_net_wm_window_type_utility",
        "_net_wm_window_type_menu",
        "_net_wm_window_type_popup_menu",
        "_net_wm_window_type_dropdown_menu",
        "_net_wm_window_type_tooltip",
        "_net_wm_window_type_notification",
        "_net_wm_window_type_splash",
    )
    skip_classes = ("xfce4-panel", "xfdesktop", "android_shell.py", "touch_keyboard.py")
    for w in wids:
        try:
            props = subprocess.check_output(
                ["xprop", "-id", w, "WM_CLASS", "_NET_WM_WINDOW_TYPE", "_NET_WM_STATE"],
                env=env,
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=0.5,
            ).lower()
        except Exception:
            continue
        if "_net_wm_state_hidden" in props:
            continue
        if any(t in props for t in skip_types):
            continue
        if any(c in props for c in skip_classes):
            continue
        return True
    return False


def capture_window_pixmap(wid_hex: str) -> Optional[QPixmap]:
    """Capture ONLY the exact bounds of a specific X11 window (never the whole screen)."""
    scr = QApplication.primaryScreen()
    if not scr:
        return None
    geom = get_window_geometry(wid_hex)
    if not geom:
        return None
    x, y, w, h = geom
    if w < 40 or h < 40:
        return None
    try:
        wid_int = int(wid_hex, 16)
        pm = scr.grabWindow(wid_int, 0, 0, w, h)
        if not pm.isNull() and pm.width() > 20 and pm.height() > 20:
            return pm
    except Exception:
        pass
    return None


class RecentAppCard(QFrame):
    """Sleek Android-style preview card (no close button; gestures handled by carousel)."""

    def __init__(self, win_info: Dict[str, str], preview_pm: Optional[QPixmap], card_w: int, card_h: int):
        super().__init__()
        self.win_info = win_info
        self.wid = win_info["id"]
        self.setObjectName("RecentCard")
        self.setFixedSize(card_w, card_h)
        # Let parent carousel receive ALL 1-finger touch/mouse gestures cleanly
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 14)
        lay.setSpacing(10)

        # Clean Android card header: Icon + App Title only (no X button)
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        icon_lbl = QLabel()
        if str(win_info.get("id", "")).startswith("android:"):
            ic = resolve_android_icon(win_info.get("class", ""), win_info.get("title", "App"))
        else:
            ic = resolve_icon(win_info["class"].lower(), win_info["title"])
        icon_lbl.setPixmap(ic.pixmap(30, 30))
        icon_lbl.setFixedSize(32, 32)
        hdr.addWidget(icon_lbl)

        title = win_info["title"]
        if len(title) > 30:
            title = title[:29] + "…"
        title_lbl = QLabel(title)
        title_lbl.setObjectName("CardHdrTitle")
        hdr.addWidget(title_lbl, 1)
        lay.addLayout(hdr)

        # Sleek full-bleed live window preview (ALWAYS preserves portrait/landscape phone card aspect ratio!)
        prev_w = max(120, card_w - 28)
        prev_h = max(180, card_h - 86)
        self.prev_lbl = QLabel()
        self.prev_lbl.setObjectName("PreviewBox")
        self.prev_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.prev_lbl.setFixedSize(prev_w, prev_h)
        if preview_pm and not preview_pm.isNull() and preview_pm.width() > 20 and preview_pm.height() > 20:
            scaled = preview_pm.scaled(
                prev_w - 4,
                prev_h - 4,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.prev_lbl.setPixmap(scaled)
        else:
            # Render a full-height vertical/horizontal placeholder surface so the card NEVER collapses to a square
            canvas = QPixmap(prev_w - 4, prev_h - 4)
            canvas.fill(QColor("#0F1420"))
            p = QPainter(canvas)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            ic_pm = ic.pixmap(96, 96)
            p.drawPixmap((canvas.width() - ic_pm.width()) // 2, (canvas.height() - ic_pm.height()) // 2 - 20, ic_pm)
            p.setPen(QColor("#8E9BB5"))
            p.setFont(QFont("Noto Sans", 12, QFont.Weight.DemiBold))
            p.drawText(
                0,
                (canvas.height() + ic_pm.height()) // 2 - 6,
                canvas.width(),
                32,
                Qt.AlignmentFlag.AlignCenter,
                (win_info["class"] or win_info["title"])[:26],
            )
            p.end()
            self.prev_lbl.setPixmap(canvas)
        lay.addWidget(self.prev_lbl, 1, Qt.AlignmentFlag.AlignCenter)

        hint = QLabel("Swipe ◀ ▶ to switch  •  Swipe ↑ to close")
        hint.setObjectName("CardHint")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(hint)


class AndroidRecentsCarousel(QWidget):
    """
    True 1-finger Android-style Recents Carousel:
    - Shows 1 centered card (~78% screen width) with slivers of adjacent cards peeking on left/right.
    - 1-finger horizontal drag smoothly slides and snaps between cards.
    - 1-finger vertical swipe UP lifts the active card and asks confirmation before closing.
    - 1-finger tap opens the centered card (or slides to an adjacent sliver card).
    """

    def __init__(self, on_activate, on_close_confirm):
        super().__init__()
        self.on_activate = on_activate
        self.on_close_confirm = on_close_confirm
        self.cards: List[RecentAppCard] = []
        self.current_index: int = 0
        self.scroll_x: float = 0.0
        self.lift_y: float = 0.0
        self._gap: int = 16
        self._card_w: int = 440
        self._card_h: int = 560

        self._press_pos: Optional[QPoint] = None
        self._start_scroll_x: float = 0.0
        self._gesture_axis: Optional[str] = None  # "h" or "v"

        self._anim_x = QVariantAnimation(self)
        self._anim_x.setDuration(220)
        self._anim_x.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim_x.valueChanged.connect(self._on_anim_x)

        self._anim_y = QVariantAnimation(self)
        self._anim_y.setDuration(180)
        self._anim_y.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim_y.valueChanged.connect(self._on_anim_y)

        self.empty_lbl = QLabel("No recent apps\n\nTap ○ Home to open an app", self)
        self.empty_lbl.setObjectName("EmptyLbl")
        self.empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_lbl.hide()

    def _compute_metrics(self):
        w = max(320, self.width())
        h = max(320, self.height())
        # ~78% width shows 1 main card + sleek slivers of prev/next cards on both edges
        self._card_w = max(260, min(560, int(w * 0.78)))
        self._card_h = max(280, h - 24)
        self._gap = max(14, int(w * 0.03))

    def _step(self) -> int:
        return self._card_w + self._gap

    def set_windows(self, wins: List[Dict[str, str]], grab_fn):
        for c in self.cards:
            c.deleteLater()
        self.cards.clear()
        self._compute_metrics()

        if not wins:
            self.current_index = 0
            self.scroll_x = 0.0
            self.lift_y = 0.0
            self.empty_lbl.setGeometry(0, 0, self.width(), self.height())
            self.empty_lbl.show()
            return

        self.empty_lbl.hide()
        for info in wins:
            pm = grab_fn(info["id"], info.get("class", ""))
            card = RecentAppCard(info, pm, self._card_w, self._card_h)
            card.setParent(self)
            card.show()
            self.cards.append(card)

        self.current_index = max(0, min(self.current_index, len(self.cards) - 1))
        self.scroll_x = float(self.current_index * self._step())
        self.lift_y = 0.0
        self._layout_cards()

    def _layout_cards(self):
        if not self.cards:
            self.empty_lbl.setGeometry(0, 0, self.width(), self.height())
            return
        center_x = (self.width() - self._card_w) / 2.0
        base_y = (self.height() - self._card_h) / 2.0
        step = self._step()
        for i, card in enumerate(self.cards):
            x = int(round(center_x + i * step - self.scroll_x))
            y = int(round(base_y + (self.lift_y if i == self.current_index else 0.0)))
            card.move(x, y)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._compute_metrics()
        self.scroll_x = float(self.current_index * self._step())
        self._layout_cards()

    def _on_anim_x(self, val):
        self.scroll_x = float(val)
        self._layout_cards()

    def _on_anim_y(self, val):
        self.lift_y = float(val)
        self._layout_cards()

    def _snap_to(self, idx: int):
        if not self.cards:
            return
        idx = max(0, min(idx, len(self.cards) - 1))
        self.current_index = idx
        target = float(idx * self._step())
        self._anim_x.stop()
        self._anim_x.setStartValue(self.scroll_x)
        self._anim_x.setEndValue(target)
        self._anim_x.start()

    def _spring_y_back(self):
        self._anim_y.stop()
        self._anim_y.setStartValue(self.lift_y)
        self._anim_y.setEndValue(0.0)
        self._anim_y.start()

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton and self.cards:
            self._anim_x.stop()
            self._anim_y.stop()
            self._press_pos = ev.position().toPoint()
            self._start_scroll_x = self.scroll_x
            self._gesture_axis = None
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._press_pos is not None and self.cards:
            cur = ev.position().toPoint()
            dx = cur.x() - self._press_pos.x()
            dy = cur.y() - self._press_pos.y()

            if self._gesture_axis is None:
                if abs(dx) > 10 or abs(dy) > 10:
                    self._gesture_axis = "v" if (dy < -10 and abs(dy) > abs(dx) * 1.15) else "h"

            if self._gesture_axis == "h":
                max_x = max(0.0, float((len(self.cards) - 1) * self._step()))
                raw = self._start_scroll_x - dx
                # Gentle rubber-band overscroll at ends
                if raw < 0:
                    raw *= 0.35
                elif raw > max_x:
                    raw = max_x + (raw - max_x) * 0.35
                self.scroll_x = raw
                self._layout_cards()
            elif self._gesture_axis == "v":
                self.lift_y = min(0.0, float(dy))
                self._layout_cards()
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self._press_pos is not None and self.cards:
            cur = ev.position().toPoint()
            dx = cur.x() - self._press_pos.x()
            dy = cur.y() - self._press_pos.y()
            axis = self._gesture_axis
            self._press_pos = None
            self._gesture_axis = None

            if axis == "v":
                if dy < -90:
                    card = self.cards[self.current_index]
                    self.on_close_confirm(card.win_info, self._spring_y_back)
                else:
                    self._spring_y_back()
            elif axis == "h":
                step = self._step()
                # Fast swipe advances even if dragged less than 50%
                if dx < -55 and self.current_index < len(self.cards) - 1:
                    self._snap_to(self.current_index + 1)
                elif dx > 55 and self.current_index > 0:
                    self._snap_to(self.current_index - 1)
                else:
                    nearest = int(round(self.scroll_x / max(1, step)))
                    self._snap_to(nearest)
            else:
                # 1-finger tap: check if user tapped left/right sliver or center card
                center_left = (self.width() - self._card_w) / 2.0
                center_right = center_left + self._card_w
                if cur.x() < center_left and self.current_index > 0:
                    self._snap_to(self.current_index - 1)
                elif cur.x() > center_right and self.current_index < len(self.cards) - 1:
                    self._snap_to(self.current_index + 1)
                else:
                    self.on_activate(self.cards[self.current_index].wid)
            ev.accept()
            return
        super().mouseReleaseEvent(ev)


class RecentsOverlay(QWidget):
    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        self.setWindowTitle("AndroidRecents")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)

        # Sleek Header with prominent Desktop Mode switch button
        hdr = QHBoxLayout()
        hdr.setContentsMargins(6, 0, 6, 0)
        title = QLabel("Recent Apps")
        title.setObjectName("OverlayTitle")
        hdr.addWidget(title)
        hdr.addStretch()

        btn_desk = QPushButton("🖥 Desktop Mode")
        btn_desk.setObjectName("DesktopSwitchBtn")
        btn_desk.setMinimumHeight(42)
        btn_desk.clicked.connect(self.shell.switch_to_desktop_mode)
        hdr.addWidget(btn_desk)
        lay.addLayout(hdr)

        # True 1-finger Android Recents Carousel
        self.carousel = AndroidRecentsCarousel(self._activate, self._confirm_close_win)
        lay.addWidget(self.carousel, 1)

        # Sleek inline close-confirmation banner (hidden until swipe-up!)
        self.confirm_bar = QFrame()
        self.confirm_bar.setObjectName("ConfirmBar")
        c_lay = QHBoxLayout(self.confirm_bar)
        c_lay.setContentsMargins(14, 10, 14, 10)
        c_lay.setSpacing(10)
        self.confirm_lbl = QLabel("Close this app?")
        self.confirm_lbl.setObjectName("ConfirmLbl")
        self.btn_confirm_cancel = QPushButton("Cancel")
        self.btn_confirm_cancel.setObjectName("ModePill")
        self.btn_confirm_cancel.setMinimumHeight(42)
        self.btn_confirm_yes = QPushButton("Close App")
        self.btn_confirm_yes.setObjectName("DangerPill")
        self.btn_confirm_yes.setMinimumHeight(42)
        c_lay.addWidget(self.confirm_lbl, 1)
        c_lay.addWidget(self.btn_confirm_cancel)
        c_lay.addWidget(self.btn_confirm_yes)
        self.confirm_bar.hide()
        lay.addWidget(self.confirm_bar)

        self._pending_close_wid: Optional[str] = None
        self._pending_cancel_cb = None
        self.btn_confirm_cancel.clicked.connect(self._cancel_close)
        self.btn_confirm_yes.clicked.connect(self._execute_close)

        # Multitasking action row for the centered card: Split-Screen & Floating Pop-Up!
        mt_row = QHBoxLayout()
        mt_row.setSpacing(10)
        self.btn_split = QPushButton("⊞ Split Screen")
        self.btn_split.setObjectName("ModePill")
        self.btn_split.setMinimumHeight(44)
        self.btn_split.clicked.connect(self._start_split_for_current)

        self.btn_float = QPushButton("⧉ Floating App")
        self.btn_float.setObjectName("ModePill")
        self.btn_float.setMinimumHeight(44)
        self.btn_float.clicked.connect(self._start_float_for_current)

        mt_row.addWidget(self.btn_split, 1)
        mt_row.addWidget(self.btn_float, 1)
        lay.addLayout(mt_row)

        # Split-pick banner (shown while picking the 2nd app for Split Screen)
        self.split_pick_bar = QFrame()
        self.split_pick_bar.setObjectName("ConfirmBar")
        sp_lay = QHBoxLayout(self.split_pick_bar)
        sp_lay.setContentsMargins(12, 8, 12, 8)
        self.split_pick_lbl = QLabel("Tap a 2nd app card to pair in Split Screen")
        self.split_pick_lbl.setObjectName("ConfirmLbl")
        btn_sp_cancel = QPushButton("Cancel")
        btn_sp_cancel.setObjectName("ModePill")
        btn_sp_cancel.setMinimumHeight(36)
        btn_sp_cancel.clicked.connect(self._cancel_split_pick)
        sp_lay.addWidget(self.split_pick_lbl, 1)
        sp_lay.addWidget(btn_sp_cancel)
        self.split_pick_bar.hide()
        lay.addWidget(self.split_pick_bar)
        self._split_first_wid: Optional[str] = None

        # Bottom action row
        bot = QHBoxLayout()
        bot.setSpacing(10)
        btn_clear = QPushButton("Clear All")
        btn_clear.setObjectName("DangerPill")
        btn_clear.setMinimumHeight(44)
        btn_clear.clicked.connect(self._clear_all)

        btn_settings = QPushButton("⚙ Touch Settings")
        btn_settings.setObjectName("ModePill")
        btn_settings.setMinimumHeight(44)
        btn_settings.clicked.connect(self._open_settings)

        bot.addWidget(btn_clear, 1)
        bot.addWidget(btn_settings, 1)
        lay.addLayout(bot)

    def _current_card_info(self) -> Optional[Dict[str, str]]:
        if not self.carousel.cards:
            return None
        idx = max(0, min(self.carousel.current_index, len(self.carousel.cards) - 1))
        return self.carousel.cards[idx].win_info

    def _start_split_for_current(self):
        info = self._current_card_info()
        if not info:
            return
        if len(self.carousel.cards) < 2:
            self.split_pick_lbl.setText("Open a 2nd app first to use Split Screen")
            self.split_pick_bar.show()
            return
        self._split_first_wid = info["id"]
        self.split_pick_lbl.setText(f"Split with “{info['title'][:18]}” → swipe & tap 2nd app")
        self.split_pick_bar.show()

    def _cancel_split_pick(self):
        self._split_first_wid = None
        self.split_pick_bar.hide()

    def _start_float_for_current(self):
        info = self._current_card_info()
        if not info:
            return
        self.hide()
        self.shell.add_floating_app(info)

    def _open_settings(self):
        self.hide()
        launch_command("/home/cody/.local/bin/touch-settings")

    def _grab_preview(self, wid_hex: str, app_class: str = "") -> Optional[QPixmap]:
        # 1. Live in-memory snapshot taken while that app was active/unobstructed
        norm = hex(int(wid_hex, 16)) if wid_hex.startswith("0x") else wid_hex
        cached = self.shell.preview_cache.get(norm)
        if cached and not cached.isNull():
            return cached
        # 2. If this window is currently active, capture live
        if norm == self.shell.last_active_wid:
            pm = capture_window_pixmap(norm)
            if pm:
                self.shell.preview_cache[norm] = pm
                return pm
        # 3. Persistent disk preview cache (~/.cache/touch-desktop/previews/<app>.png) across restarts/days!
        if app_class:
            dp = _preview_disk_path(app_class)
            if dp.is_file():
                pm = QPixmap(str(dp))
                if not pm.isNull():
                    return pm
        return None

    def _populate(self):
        self.confirm_bar.hide()
        self.split_pick_bar.hide()
        self._split_first_wid = None
        self._pending_close_wid = None
        wins = get_open_windows()
        # Append bridged Android Recent Apps right alongside Linux X11 windows!
        for ar in android_bridge.get_android_recents():
            wins.append({
                "id": f"android:{ar['package']}",
                "title": f"{ar['name']} (Android)",
                "class": ar["package"],
                "android_activity": ar.get("activity", ""),
                "android_name": ar["name"],
            })
        self.carousel.set_windows(wins, self._grab_preview)

    def _confirm_close_win(self, win_info: Dict[str, str], on_cancel_cb):
        self._pending_close_wid = win_info["id"]
        self._pending_cancel_cb = on_cancel_cb
        name = win_info["title"]
        if len(name) > 26:
            name = name[:25] + "…"
        self.confirm_lbl.setText(f"Close “{name}”?")
        self.confirm_bar.show()

    def _cancel_close(self):
        self.confirm_bar.hide()
        self._pending_close_wid = None
        if self._pending_cancel_cb:
            self._pending_cancel_cb()
            self._pending_cancel_cb = None

    def _execute_close(self):
        wid = self._pending_close_wid
        self.confirm_bar.hide()
        self._pending_close_wid = None
        self._pending_cancel_cb = None
        if wid:
            self._close_win(wid)

    def _activate(self, wid: str):
        if wid.startswith("android:"):
            pkg = wid.split(":", 1)[1]
            self.hide()
            app_name = ""
            for a in android_bridge.get_android_apps():
                if a.get("package") == pkg:
                    app_name = a.get("name", "")
                    break
            android_bridge.launch_android_app(pkg, app_name)
            return
        if self._split_first_wid:
            first = self._split_first_wid
            if wid != first:
                self._cancel_split_pick()
                self.hide()
                self.shell.enter_split_screen(first, wid)
                return
            self._cancel_split_pick()
        self.shell._suppress_auto_home_until = time.monotonic() + 1.5
        self.hide()
        need_max = False
        if not self.shell.is_freeform_spaces() and wid not in self.shell.floating_bubbles:
            if self.shell.split_pair and wid not in self.shell.split_pair:
                self.shell.exit_split_screen()
            if not self.shell.split_pair:
                need_max = True
        x11_activate_window(wid)
        if need_max:
            QTimer.singleShot(80, lambda w=wid: x11_maximize_window(w))

    def _close_win(self, wid: str):
        env = dict(os.environ)
        env.setdefault("DISPLAY", ":0.0")
        subprocess.run([XDOTOOL, "windowclose", wid], env=env, capture_output=True, timeout=2)
        QTimer.singleShot(250, self._populate)

    def _clear_all(self):
        env = dict(os.environ)
        env.setdefault("DISPLAY", ":0.0")
        for w in get_open_windows():
            if "hyperbolic" in w["title"].lower() or "hyperbolic" in w["class"].lower():
                continue
            subprocess.run([XDOTOOL, "windowclose", w["id"]], env=env, capture_output=True, timeout=1.5)
        QTimer.singleShot(300, self._populate)

    def refresh_and_show(self, x: int, y: int, w: int, h: int):
        self._populate()
        self.setGeometry(x, y, w, h)
        self.show()
        self.raise_()
        self.activateWindow()


class UniversalLongPressWatcher(QThread):
    """Detects a stationary Android-timing (520ms) long-press anywhere on X11 to open [Copy | Paste | Cut | Select All]."""

    long_pressed = pyqtSignal(int, int)

    def __init__(self, screen_h_fn, nav_h: int):
        super().__init__()
        self.screen_h_fn = screen_h_fn
        self.nav_h = nav_h
        self._running = True

    def run(self):
        import ctypes, math, time as _t
        os.environ.setdefault("DISPLAY", ":0.0")
        try:
            x11 = ctypes.CDLL("libX11.so.6")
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
        dpy = x11.XOpenDisplay(None)
        if not dpy:
            return
        root = x11.XDefaultRootWindow(dpy)
        r_ret, c_ret = ctypes.c_ulong(), ctypes.c_ulong()
        rx, ry, wx, wy = ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
        mask = ctypes.c_uint()

        down_ts = 0.0
        down_x, down_y = 0, 0
        fired = False
        was_down = False

        while self._running:
            x11.XQueryPointer(dpy, root, ctypes.byref(r_ret), ctypes.byref(c_ret),
                              ctypes.byref(rx), ctypes.byref(ry), ctypes.byref(wx), ctypes.byref(wy),
                              ctypes.byref(mask))
            down = bool(mask.value & (1 << 8))
            now = _t.monotonic()
            if down and not was_down:
                down_ts = now
                down_x, down_y = rx.value, ry.value
                fired = False
            elif down and was_down and not fired:
                if math.hypot(rx.value - down_x, ry.value - down_y) > 14:
                    fired = True  # It's a drag/scroll, not a long-press
                elif (now - down_ts) >= 0.52:
                    sh = self.screen_h_fn()
                    max_y = sh - self.nav_h - 10
                    try:
                        vf = Path("/tmp/touch-kbd-visible")
                        if vf.exists():
                            parts = vf.read_text(encoding="utf-8").strip().split()
                            if parts and parts[0] == "1" and len(parts) >= 2:
                                max_y = min(max_y, int(parts[1]) - 6)
                    except Exception:
                        pass
                    if 40 < down_y < max_y:
                        fired = True
                        self.long_pressed.emit(down_x, down_y)
            was_down = down
            _t.sleep(0.04)


class AndroidContextPill(QWidget):
    """Universal Android-style floating [Copy | Paste | Cut | Select All] pill that works in ANY Linux app."""

    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        self.setWindowTitle("AndroidContextPill")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setStyleSheet("""
            QWidget {
                background-color: #1A2336;
                border: 1px solid #4C9AFF;
                border-radius: 14px;
            }
            QPushButton {
                background: transparent;
                color: #F4F7FC;
                border: none;
                border-radius: 9px;
                padding: 9px 12px;
                font-size: 13px;
                font-weight: 700;
            }
            QPushButton:pressed {
                background-color: #4C9AFF;
                color: #0B1018;
            }
        """)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.setSpacing(4)
        for label, combo in [
            ("Copy", "ctrl+c"),
            ("Paste", "ctrl+v"),
            ("Cut", "ctrl+x"),
            ("Select All", "ctrl+a"),
            ("✕", None),
        ]:
            b = QPushButton(label)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda checked=False, c=combo: self._run(c))
            lay.addWidget(b)
        self._auto_hide = QTimer(self)
        self._auto_hide.setSingleShot(True)
        self._auto_hide.setInterval(5500)
        self._auto_hide.timeout.connect(self.hide)

    def _run(self, combo: Optional[str]):
        self.hide()
        if combo:
            env = dict(os.environ)
            env.setdefault("DISPLAY", ":0.0")
            subprocess.Popen([XDOTOOL, "key", "--clearmodifiers", combo], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def popup_at(self, gx: int, gy: int):
        self.adjustSize()
        sw, sh = self.shell._screen_rect()
        x = max(8, min(sw - self.width() - 8, gx - self.width() // 2))
        y = max(self.shell.topbar_height + 8, gy - self.height() - 26)
        self.move(x, y)
        self.show()
        self.raise_()
        self._auto_hide.start()


class AndroidHomeSignalListener(QThread):
    """Listens on localhost UDP 47292 for 'H' from TouchDesktopHome.apk so Android's Home button goes straight to One UI Home."""

    go_home = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._running = True
        self._sock = None

    def stop(self):
        self._running = False
        if self._sock is not None:
            try:
                self._sock.close()
            except Exception:
                pass

    def run(self):
        import socket
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", 47292))
            sock.settimeout(1.0)
            self._sock = sock
        except Exception:
            return
        while self._running:
            try:
                data, _ = sock.recvfrom(64)
                if data.strip() == b"H":
                    self.go_home.emit()
            except socket.timeout:
                continue
            except Exception:
                break
        try:
            sock.close()
        except Exception:
            pass


class TopBarStatusWindow(QWidget):
    """Persistent top-bar LTE/signal + battery status pill docked cleanly inside the top panel next to tray icons."""

    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        self.setWindowTitle("AndroidTopStatus")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.X11BypassWindowManagerHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setStyleSheet("background-color: rgba(18, 21, 30, 245); border-bottom: 1px solid rgba(255, 255, 255, 20);")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 0, 4, 0)
        lay.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.pill = AndroidStatusPill(self)
        self.pill.setFixedHeight(32)
        lay.addWidget(self.pill)

        self.poller = AndroidStatusPoller(self, interval_sec=10.0)
        self.poller.status_updated.connect(self._on_status_updated)
        self.pill.tapped.connect(self.poller.trigger_refresh)
        self.poller.start()

    def _on_status_updated(self, status: Dict[str, object]):
        self.pill.update_status(status)
        self.reposition()

    def reposition(self):
        sw, _ = self.shell._screen_rect()
        top_h = max(36, int(self.shell.topbar_height))
        # Seamlessly fill the right 29% of the top status bar right next to xfce4-panel (71%) so bell never clips!
        panel_end = int(round(sw * 0.71))
        strip_w = max(self.pill.width() + 8, sw - panel_end)
        ph = min(34, top_h - 6)
        self.pill.setFixedHeight(ph)
        self.setFixedSize(strip_w, top_h)
        self.move(max(0, sw - strip_w), 0)
        if not self.shell.immersive_fullscreen:
            self.show()
            self.raise_()
        else:
            self.hide()


class AndroidShell(QWidget):
    """Persistent Bottom 3-Button Android Navigation Bar."""

    def __init__(self):
        super().__init__()
        self.cfg = engine.load_config()
        self.nav_height = max(48, min(64, int(self.cfg.get("dock_size", 54))))
        self.topbar_height = int(self.cfg.get("topbar_size", 36))

        self.setWindowTitle("AndroidNavBar")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self.home_overlay = HomeOverlay(self)
        self.recents_overlay = RecentsOverlay(self)
        self.top_status_win = TopBarStatusWindow(self)
        self.context_pill = AndroidContextPill(self)
        self.edge_sensor = EdgeSwipeRevealStrip(self._reveal_immersive_nav)
        self.immersive_fullscreen = False
        self._immersive_revealed = False
        self._immersive_hide_timer = QTimer(self)
        self._immersive_hide_timer.setSingleShot(True)
        self._immersive_hide_timer.setInterval(4500)
        self._immersive_hide_timer.timeout.connect(self._rehide_immersive_nav)
        self.lp_watcher = UniversalLongPressWatcher(lambda: self._screen_rect()[1], self.nav_height)
        self.lp_watcher.long_pressed.connect(self._on_universal_long_press)
        self.lp_watcher.start()

        self.home_sig_listener = AndroidHomeSignalListener(self)
        self.home_sig_listener.go_home.connect(self.toggle_home)
        self.home_sig_listener.start()

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 4, 16, 4)
        lay.setSpacing(12)

        # Left: Recents (▢)
        self.btn_recents = QPushButton("▢")
        self.btn_recents.setObjectName("NavBtn")
        self.btn_recents.setMinimumHeight(44)
        self.btn_recents.setToolTip("Recent Apps & Desktop Mode")
        self.btn_recents.clicked.connect(self.toggle_recents)

        # Middle: Home (○)
        self.btn_home = QPushButton("○")
        self.btn_home.setObjectName("NavBtnHome")
        self.btn_home.setMinimumHeight(44)
        self.btn_home.setToolTip("Android Home Launcher")
        self.btn_home.clicked.connect(self.toggle_home)

        # Right: Back (◁)
        self.btn_back = QPushButton("◁")
        self.btn_back.setObjectName("NavBtn")
        self.btn_back.setMinimumHeight(44)
        self.btn_back.setToolTip("Back")
        self.btn_back.clicked.connect(self.do_back)

        # Far-right compact Keyboard Toggle (⌨)
        self.btn_kbd = QPushButton("⌨")
        self.btn_kbd.setObjectName("NavBtn")
        self.btn_kbd.setFixedSize(48, 44)
        self.btn_kbd.setToolTip("Toggle Touch Keyboard")
        self.btn_kbd.clicked.connect(self.toggle_keyboard)

        lay.addWidget(self.btn_recents, 1)
        lay.addWidget(self.btn_home, 1)
        lay.addWidget(self.btn_back, 1)
        lay.addWidget(self.btn_kbd, 0)

        self._quitting = False
        self._last_screen_size: Tuple[int, int] = (0, 0)
        self._full_height_by_w: Dict[int, int] = {}
        self._android_kbd_active: bool = False
        self.preview_cache: Dict[str, QPixmap] = {}
        self._last_disk_save: Dict[str, float] = {}
        self._enforced_fullscreen_state: Dict[str, Tuple[int, int]] = {}
        self.last_active_wid: Optional[str] = None
        self.split_pair: Optional[Tuple[str, str]] = None
        self.split_ratio: float = 0.5
        self._last_split_apply: float = 0.0
        self.split_divider = SplitDividerBar(self)
        self.floating_bubbles: Dict[str, FloatingAppBubble] = {}
        self._apply_styles()
        self._reposition()

        # Mount HomeOverlay immediately as the permanent desktop-layer Home Screen (never expose XFCE desktop!)
        sw0, sh0 = self._screen_rect()
        self.home_overlay.refresh_and_show(
            sw0, sh0, self.topbar_height, self.nav_height,
            activate=not has_visible_app_window(),
        )
        QTimer.singleShot(350, lambda: set_home_below_layer(int(self.home_overlay.winId())))

        # Watch for screen resize/rotation/IME height change (fast 300ms + live geometryChanged signal)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._reposition)
        self.timer.start(300)
        scr = QApplication.primaryScreen()
        if scr is not None:
            scr.geometryChanged.connect(lambda _g: self._reposition())

        # Watch for active main windows (fast 500ms) to enforce fullscreen on main app windows only
        self._last_snap_ts: float = 0.0
        self._suppress_auto_home_until: float = 0.0
        self._home_shown_at: float = 0.0
        self.snap_timer = QTimer(self)
        self.snap_timer.timeout.connect(self._snapshot_active_window)
        self.snap_timer.start(500)

    def is_freeform_spaces(self) -> bool:
        try:
            cfg = engine.load_config()
            return bool(cfg.get("freeform_spaces", False))
        except Exception:
            return False

    def _is_home_foreground(self) -> bool:
        """True when no normal app window is visible over the persistent desktop Home Screen."""
        return not has_visible_app_window()

    def _ensure_home_desktop_mounted(self):
        """Keep the persistent Home Screen desktop layer alive & pinned below normal apps in Phone Mode."""
        if self._quitting:
            return
        try:
            if engine.load_config().get("ui_mode", "phone") == "desktop":
                return
        except Exception:
            pass
        sw, sh = self._screen_rect()
        if not self.home_overlay.isVisible():
            self.home_overlay.apply_screen_geometry(sw, sh, self.topbar_height, self.nav_height)

    def _snapshot_active_window(self):
        self._ensure_home_desktop_mounted()
        if self.recents_overlay.isVisible():
            return
        wid = get_active_window_hex()
        if not wid:
            if self.immersive_fullscreen and not has_visible_app_window():
                self._exit_immersive_mode()
            return
        # Inspect window type, state, and WM_TRANSIENT_FOR so we NEVER force in-app popups/dialogs fullscreen
        try:
            env = dict(os.environ)
            env.setdefault("DISPLAY", ":0.0")
            props = subprocess.check_output(
                ["xprop", "-id", wid, "WM_CLASS", "_NET_WM_WINDOW_TYPE", "_NET_WM_STATE", "WM_TRANSIENT_FOR"],
                env=env,
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=1.0,
            ).lower()
            skip_types = (
                "_net_wm_window_type_dock",
                "_net_wm_window_type_desktop",
                "_net_wm_window_type_utility",
                "_net_wm_window_type_menu",
                "_net_wm_window_type_popup_menu",
                "_net_wm_window_type_dropdown_menu",
                "_net_wm_window_type_tooltip",
                "_net_wm_window_type_notification",
                "_net_wm_window_type_splash",
            )
            if any(t in props for t in skip_types) or any(k in props for k in ("xfce4-panel", "xfdesktop", "android_shell.py", "touch_keyboard.py")):
                if self.immersive_fullscreen and not has_visible_app_window():
                    self._exit_immersive_mode()
                return
            # A real app is active on top of Home -> silently reset App Drawer back to Home Page 0
            if self.home_overlay._in_drawer:
                self.home_overlay.show_home_page()
            # WM_TRANSIENT_FOR means this is a child popup/modal belonging to a parent app -> leave its size alone!
            is_transient = "wm_transient_for(window)" in props
            is_app_fullscreen = "_net_wm_state_fullscreen" in props
        except Exception:
            return

        # Immersive fullscreen video/app support: auto-hide NavBar when an app enters true fullscreen!
        if is_app_fullscreen:
            self._enter_immersive_mode()
        elif self.immersive_fullscreen:
            self._exit_immersive_mode()

        # Clamp ANY popup/dialog window (like Harness Settings) cleanly inside screen bounds (zero off-screen UI!)
        norm_wid = hex(int(wid, 16))
        sw, sh = self._screen_rect()
        usable_h = max(240, sh - self.topbar_height - self.nav_height)
        is_popup_dialog = is_transient or ("_net_wm_window_type_dialog" in props)

        if is_popup_dialog and not is_app_fullscreen:
            if self._enforced_fullscreen_state.get(norm_wid) != (sw, sh):
                geom = get_window_geometry(norm_wid)
                if geom:
                    gx, gy, gw, gh = geom
                    max_w = max(280, sw - 8)
                    max_h = max(240, usable_h - 12)
                    nw = min(gw, max_w)
                    nh = min(gh, max_h)
                    nx = max(4, min(sw - nw - 4, gx))
                    ny = max(self.topbar_height + 4, min(sh - self.nav_height - nh - 4, gy))
                    if (nx, ny, nw, nh) != (gx, gy, gw, gh):
                        x11_set_window_bounds(norm_wid, nx, ny, nw, nh, above=None)
                self._enforced_fullscreen_state[norm_wid] = (sw, sh)
            return

        # Enforce Per-App Fullscreen ONLY ONCE per (wid, sw, sh) AND ensure no normal app extends past the Nav Bar!
        if (
            not is_transient
            and not is_app_fullscreen
            and not self.is_freeform_spaces()
            and norm_wid not in self.floating_bubbles
            and (not self.split_pair or norm_wid not in self.split_pair)
        ):
            if self._enforced_fullscreen_state.get(norm_wid) != (sw, sh):
                set_dock_strut(int(self.winId()), self.nav_height, sw)
                if "_net_wm_state_maximized_vert" not in props or "_net_wm_state_maximized_horz" not in props:
                    x11_maximize_window(norm_wid)
                else:
                    # If already maximized before NavBar set its strut, check if bottom edge extends past NavBar and refit!
                    geom = get_window_geometry(norm_wid)
                    if geom and (geom[1] + geom[3]) > (sh - self.nav_height + 4):
                        x11_refit_maximized_window(norm_wid)
                self._enforced_fullscreen_state[norm_wid] = (sw, sh)

        # Snapshot preview at most once every 1.4s so we keep CPU super light
        import time as _t
        now = _t.monotonic()
        if now - self._last_snap_ts < 1.4 or is_transient:
            return
        self._last_snap_ts = now
        self.last_active_wid = norm_wid
        pm = capture_window_pixmap(norm_wid)
        if pm:
            self.preview_cache[norm_wid] = pm
            # Persist to ~/.cache/touch-desktop/previews/<app_class>.png (throttled to once every 4s per app)
            cls_m = re.search(r'wm_class\(string\)\s*=\s*"([^"]*)"(?:,\s*"([^"]*)")?', props)
            app_cls = (cls_m.group(2) or cls_m.group(1) or "").strip() if cls_m else ""
            if app_cls:
                import time as _t
                now = _t.monotonic()
                if now - self._last_disk_save.get(app_cls, 0.0) >= 4.0:
                    self._last_disk_save[app_cls] = now
                    try:
                        pm.save(str(_preview_disk_path(app_cls)), "PNG")
                    except Exception:
                        pass

    # --- Android Split-Screen Multi-View ---
    def enter_split_screen(self, wid_a: str, wid_b: str):
        self.split_pair = (wid_a, wid_b)
        self.split_ratio = 0.5
        self._apply_split_layout()
        self.split_divider.show()
        self.split_divider.raise_()

    def exit_split_screen(self):
        pair = self.split_pair
        self.split_pair = None
        self.split_divider.hide()
        if pair and not self.is_freeform_spaces():
            x11_maximize_window(pair[0])
            x11_activate_window(pair[0])

    def update_split_position(self, gx: int, gy: int, live: bool = False):
        if not self.split_pair:
            return
        import time as _t
        now = _t.monotonic()
        if live and (now - self._last_split_apply) < 0.055:
            return
        self._last_split_apply = now
        sw, sh = self._screen_rect()
        if sw > sh:
            # Landscape: drag Left/Right along X axis
            ratio = gx / float(max(240, sw))
        else:
            # Portrait: drag Up/Down along Y axis
            top_y = self.topbar_height
            usable_h = max(200, sh - self.topbar_height - self.nav_height)
            ratio = (gy - top_y) / float(usable_h)
        self.split_ratio = max(0.22, min(0.78, ratio))
        self._apply_split_layout()

    def compute_split_rects(self, sw: int, sh: int) -> Tuple[bool, Tuple[int, int, int, int], Tuple[int, int, int, int], Tuple[int, int, int, int]]:
        """Compute (is_landscape, rect_a, rect_divider, rect_b) for any screen dimensions."""
        top_y = self.topbar_height
        usable_h = max(240, sh - self.topbar_height - self.nav_height)
        bar_t = self.split_divider.bar_thickness
        is_landscape = sw > sh

        if is_landscape:
            split_x = int(sw * self.split_ratio) - (bar_t // 2)
            split_x = max(160, min(sw - 160 - bar_t, split_x))
            w_left = max(160, split_x)
            x_right = split_x + bar_t
            w_right = max(160, sw - x_right)
            return True, (0, top_y, w_left, usable_h), (split_x, top_y, bar_t, usable_h), (x_right, top_y, w_right, usable_h)
        else:
            split_y = top_y + int(usable_h * self.split_ratio) - (bar_t // 2)
            split_y = max(top_y + 120, min(top_y + usable_h - 120 - bar_t, split_y))
            h_top = max(120, split_y - top_y)
            y_bot = split_y + bar_t
            h_bot = max(120, (top_y + usable_h) - y_bot)
            return False, (0, top_y, sw, h_top), (0, split_y, sw, bar_t), (0, y_bot, sw, h_bot)

    def _apply_split_layout(self):
        if not self.split_pair:
            return
        wid_a, wid_b = self.split_pair
        sw, sh = self._screen_rect()
        is_land, rect_a, rect_div, rect_b = self.compute_split_rects(sw, sh)
        self.split_divider.set_orientation(is_land)
        x11_set_window_bounds(wid_a, *rect_a, above=False)
        x11_set_window_bounds(wid_b, *rect_b, above=False)
        x11_activate_window(wid_a)
        x11_activate_window(wid_b)
        self.split_divider.setGeometry(*rect_div)
        self.split_divider.raise_()

    # --- Android Floating Pop-Up Window + Draggable Bubble ---
    def position_floating_window(self, wid_hex: str) -> Tuple[int, int, int, int]:
        sw, sh = self._screen_rect()
        fw = max(300, int(sw * 0.80))
        fh = max(300, int((sh - self.topbar_height - self.nav_height) * 0.52))
        fx = (sw - fw) // 2
        fy = self.topbar_height + 56
        x11_set_window_bounds(wid_hex, fx, fy, fw, fh, above=True)
        return fx, fy, fw, fh

    def add_floating_app(self, win_info: Dict[str, str]):
        wid = hex(int(win_info["id"], 16))
        if wid in self.floating_bubbles:
            bubble = self.floating_bubbles[wid]
            if bubble.is_minimized:
                bubble.toggle_popup()
            return
        fx, fy, fw, fh = self.position_floating_window(wid)
        x11_activate_window(wid)
        bubble = FloatingAppBubble(self, {"id": wid, "title": win_info["title"], "class": win_info["class"]})
        bubble.border.sync_to_rect(fx, fy, fw, fh)
        bubble.border.show()
        sw, sh = self._screen_rect()
        offset = len(self.floating_bubbles) * 72
        bubble.move(sw - bubble.width() - 8, self.topbar_height + 16 + offset)
        bubble.show()
        bubble.raise_()
        self.floating_bubbles[wid] = bubble

    def remove_floating_app(self, wid_hex: str):
        wid = hex(int(wid_hex, 16))
        bubble = self.floating_bubbles.pop(wid, None)
        if bubble:
            bubble.border.destroy()
            bubble.hide()
            bubble.deleteLater()
        if not self.is_freeform_spaces():
            x11_maximize_window(wid)
        else:
            x11_set_window_bounds(wid, 20, self.topbar_height + 20, 520, 680, above=False)
        x11_activate_window(wid)

    def _screen_rect(self) -> Tuple[int, int]:
        scr = QApplication.primaryScreen()
        if scr:
            g = scr.geometry()
            return g.width(), g.height()
        return 600, 1291

    def _reveal_immersive_nav(self):
        """Temporarily reveal the Nav Bar when user swipes UP from bottom edge in fullscreen video."""
        self._immersive_revealed = True
        self.edge_sensor.hide()
        sw, sh = self._screen_rect()
        self.setGeometry(0, sh - self.nav_height, sw, self.nav_height)
        self.show()
        self.raise_()
        self._immersive_hide_timer.start()

    def _rehide_immersive_nav(self):
        self._immersive_revealed = False
        if self.immersive_fullscreen and not self.home_overlay.isVisible() and not self.recents_overlay.isVisible():
            sw, sh = self._screen_rect()
            self.hide()
            set_dock_strut(int(self.winId()), 0, sw)
            self.edge_sensor.setGeometry(0, sh - 16, sw, 16)
            self.edge_sensor.show()
            self.edge_sensor.raise_()

    def _enter_immersive_mode(self):
        if self.immersive_fullscreen:
            return
        self.immersive_fullscreen = True
        self._immersive_revealed = False
        sw, sh = self._screen_rect()
        self.hide()
        set_dock_strut(int(self.winId()), 0, sw)
        self.edge_sensor.setGeometry(0, sh - 16, sw, 16)
        self.edge_sensor.show()
        self.edge_sensor.raise_()

    def _exit_immersive_mode(self):
        if not self.immersive_fullscreen:
            return
        self.immersive_fullscreen = False
        self._immersive_revealed = False
        self._immersive_hide_timer.stop()
        self.edge_sensor.hide()
        sw, sh = self._screen_rect()
        self.setGeometry(0, sh - self.nav_height, sw, self.nav_height)
        self.show()
        self.raise_()
        set_dock_strut(int(self.winId()), self.nav_height, sw)

    def _compute_nav_height(self, sw: int, sh: int) -> int:
        # Honor user's configured nav_bar_height (defined at 1080p baseline, scaled cleanly if at 600p)
        try:
            cfg_h = int(engine.load_config().get("nav_bar_height", 124))
        except Exception:
            cfg_h = 124
        short_side = min(sw, sh)
        scale = min(1.0, short_side / 1080.0)
        return max(48, min(170, int(round(cfg_h * scale))))

    def _publish_metrics(self, sw: int, sh: int):
        try:
            import json as _j
            SHELL_METRICS_PATH.write_text(
                _j.dumps({"sw": sw, "sh": sh, "nav_height": self.nav_height, "topbar_height": self.topbar_height}),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _reposition(self):
        sw, sh = self._screen_rect()
        reload_sig = Path("/tmp/touch-shell-reload")
        forced_reload = False
        if reload_sig.exists():
            try:
                reload_sig.unlink()
            except OSError:
                pass
            forced_reload = True
        self.nav_height = self._compute_nav_height(sw, sh)
        target_y = sh - self.nav_height
        size_changed = (sw, sh) != self._last_screen_size or forced_reload

        # Track max full screen height per orientation width so we can detect when Android soft keyboard is open!
        prev_full_h = self._full_height_by_w.get(sw, 0)
        if sh > prev_full_h:
            self._full_height_by_w[sw] = sh
            prev_full_h = sh
        android_kbd_up = (prev_full_h > 0 and sh < (prev_full_h - 140))

        if android_kbd_up:
            if not self._android_kbd_active or self.isVisible() or size_changed:
                self._android_kbd_active = True
                self._last_screen_size = (sw, sh)
                self._publish_metrics(sw, sh)
                self.hide()
                set_dock_strut(int(self.winId()), 0, sw)
                self.top_status_win.reposition()
            return

        if self._android_kbd_active:
            # Android keyboard just dismissed -> immediately bring Linux Nav Bar back!
            self._android_kbd_active = False
            size_changed = True

        # Check if TouchKeyboard just closed -> immediately re-fit active window so it doesn't stay squished!
        kbd_closed_sig = Path("/tmp/touch-kbd-hidden")
        kbd_just_closed = False
        if kbd_closed_sig.exists():
            try:
                kbd_closed_sig.unlink()
            except OSError:
                pass
            kbd_just_closed = True

        if self.immersive_fullscreen and not self._immersive_revealed:
            if size_changed:
                self._last_screen_size = (sw, sh)
                self._publish_metrics(sw, sh)
                self.edge_sensor.setGeometry(0, sh - 16, sw, 16)
                self.edge_sensor.raise_()
            self.top_status_win.hide()
            return

        drifted = (self.y() != target_y) or (self.x() != 0) or (self.width() != sw) or (self.height() != self.nav_height)
        if size_changed or drifted or kbd_just_closed:
            self._last_screen_size = (sw, sh)
            self._publish_metrics(sw, sh)
            self.setFixedSize(sw, self.nav_height)
            self.move(0, target_y)
            self.show()
            self.raise_()
            self.top_status_win.reposition()
            if size_changed or kbd_just_closed:
                set_dock_strut(int(self.winId()), self.nav_height, sw)
                self._enforced_fullscreen_state.clear()
                if self.split_pair:
                    self._apply_split_layout()
                elif not self.is_freeform_spaces():
                    # Re-fit the active main window cleanly after rotation or keyboard close (zero squish!)
                    awid = get_active_window_hex()
                    if awid and awid not in self.floating_bubbles:
                        try:
                            env = dict(os.environ)
                            env.setdefault("DISPLAY", ":0.0")
                            p = subprocess.check_output(
                                ["xprop", "-id", awid, "WM_CLASS", "_NET_WM_WINDOW_TYPE"],
                                env=env, text=True, stderr=subprocess.DEVNULL, timeout=0.6,
                            ).lower()
                            if not any(k in p for k in ("xfce4-panel", "xfdesktop", "android_shell.py", "touch_keyboard.py", "_net_wm_window_type_dock", "_net_wm_window_type_desktop")):
                                x11_refit_maximized_window(awid)
                        except Exception:
                            pass
            if forced_reload:
                self.home_overlay._populate_home_featured()
                if self.home_overlay._in_drawer:
                    self.home_overlay._populate_grid(self.home_overlay.search.text())
            self.home_overlay.apply_screen_geometry(sw, sh, self.topbar_height, self.nav_height)
            if self.recents_overlay.isVisible():
                self.recents_overlay.setGeometry(0, self.topbar_height, sw, sh - self.topbar_height - self.nav_height)

    def _on_universal_long_press(self, gx: int, gy: int):
        if self.recents_overlay.isVisible() or self._is_home_foreground():
            return
        self.context_pill.popup_at(gx, gy)

    def toggle_keyboard(self):
        try:
            Path("/tmp/touch-kbd-toggle").write_text("1", encoding="utf-8")
        except Exception:
            pass

    def toggle_recents(self):
        if self.recents_overlay.isVisible():
            self.recents_overlay.hide()
            return
        # Capture the currently active app cleanly BEFORE covering it with Recents!
        # Keep HomeOverlay mounted underneath so closing Recents NEVER flashes the XFCE desktop!
        self._snapshot_active_window()
        sw, sh = self._screen_rect()
        self.recents_overlay.refresh_and_show(0, self.topbar_height, sw, sh - self.topbar_height - self.nav_height)

    def toggle_home(self):
        # True Android Home: hide overlays/keyboard, minimize any visible apps to reveal persistent Home desktop!
        self.recents_overlay.hide()
        self.context_pill.hide()
        try:
            Path("/tmp/touch-kbd-hide").write_text("1", encoding="utf-8")
        except OSError:
            pass
        if self.immersive_fullscreen:
            self._exit_immersive_mode()
        sw, sh = self._screen_rect()
        if has_visible_app_window():
            self._snapshot_active_window()
            if self.split_pair:
                self.exit_split_screen()
            for bubble in list(self.floating_bubbles.values()):
                if not bubble.is_minimized:
                    bubble.toggle_popup()
            env = dict(os.environ)
            env.setdefault("DISPLAY", ":0.0")
            for w in get_open_windows():
                try:
                    st = subprocess.check_output(
                        ["xprop", "-id", w["id"], "_NET_WM_STATE"],
                        env=env, text=True, stderr=subprocess.DEVNULL, timeout=0.5,
                    ).lower()
                    if "_net_wm_state_hidden" not in st:
                        x11_minimize_window(w["id"])
                except Exception:
                    x11_minimize_window(w["id"])
            self.home_overlay.refresh_and_show(sw, sh, self.topbar_height, self.nav_height, activate=True)
            return
        if self.home_overlay._in_drawer:
            self.home_overlay.show_home_page()
            return
        self.home_overlay.refresh_and_show(sw, sh, self.topbar_height, self.nav_height, activate=True)

    def do_back(self):
        # Just like Android: if the Touch Keyboard is open, Back (◁) closes the keyboard first!
        try:
            vis_file = Path("/tmp/touch-kbd-visible")
            if vis_file.exists() and vis_file.read_text(encoding="utf-8").strip().startswith("1"):
                Path("/tmp/touch-kbd-hide").write_text("1", encoding="utf-8")
                return
        except OSError:
            pass
        if self.recents_overlay.isVisible():
            self.recents_overlay.hide()
            return
        if self._is_home_foreground():
            if self.home_overlay._in_drawer:
                self.home_overlay.show_home_page()
            return

        env = dict(os.environ)
        env.setdefault("DISPLAY", ":0.0")
        try:
            wid = subprocess.check_output([XDOTOOL, "getactivewindow"], env=env, text=True, stderr=subprocess.DEVNULL, timeout=1.5).strip()
            props = subprocess.check_output(["xprop", "-id", wid, "WM_CLASS", "_NET_WM_WINDOW_TYPE"], env=env, text=True, stderr=subprocess.DEVNULL, timeout=1.5).lower()
            # Never blast Escape into AndroidHome or Hyperbolic Harness main window
            if any(k in props for k in ("android_shell.py", "xfdesktop", "xfce4-panel")):
                if self.home_overlay._in_drawer:
                    self.home_overlay.show_home_page()
                return
            if any(k in props for k in ("native_trainer_desktop", "pi-harness", "hyperbolic")) and "_net_wm_window_type_dialog" not in props:
                return
            if any(k in props for k in ("firefox", "chromium", "chrome", "thunar", "nautilus", "code")):
                subprocess.run([XDOTOOL, "key", "--clearmodifiers", "Alt+Left"], env=env, capture_output=True, timeout=1.5)
            else:
                subprocess.run([XDOTOOL, "key", "--clearmodifiers", "Escape"], env=env, capture_output=True, timeout=1.5)
        except Exception:
            pass

    def switch_to_desktop_mode(self):
        self._quitting = True
        self.home_overlay.hide()
        self.recents_overlay.hide()
        subprocess.Popen(
            ["/home/cody/.local/bin/touch-mode", "desktop"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        QTimer.singleShot(200, QApplication.quit)

    def _apply_styles(self):
        accent = self.cfg.get("accent_color", "#4C9AFF")
        css = f"""
        QWidget {{
            background-color: #0D1017;
            color: #F2F5FA;
            font-family: "Noto Sans", "DejaVu Sans", sans-serif;
        }}
        QPushButton#NavBtn, QPushButton#NavBtnHome {{
            background-color: transparent;
            border: none;
            border-radius: 14px;
            color: #DCE3F0;
            font-size: 22px;
            font-weight: 700;
        }}
        QPushButton#NavBtnHome {{
            font-size: 26px;
        }}
        QPushButton#NavBtn:pressed, QPushButton#NavBtnHome:pressed {{
            background-color: rgba(76, 154, 255, 0.25);
            color: #FFFFFF;
        }}
        QLineEdit {{
            background-color: #191F2D;
            border: 1px solid #2A344B;
            border-radius: 22px;
            padding: 8px 16px;
            font-size: 14px;
            color: #FFFFFF;
        }}
        QLabel#HomeClock {{
            font-size: 42px;
            font-weight: 700;
            color: #FFFFFF;
            background: transparent;
        }}
        QLabel#HomeDate {{
            font-size: 14px;
            font-weight: 600;
            color: #B4C0D6;
            background: transparent;
        }}
        QPushButton#HomeSearchPill {{
            background-color: rgba(30, 38, 54, 235);
            border: 1px solid #313E59;
            border-radius: 24px;
            color: #B8C4DA;
            font-size: 14px;
            text-align: left;
            padding: 0px 18px;
        }}
        QFrame#FavDock {{
            background-color: #151A26;
            border: 1px solid #252E42;
            border-radius: 20px;
        }}
        QToolButton#AppTile {{
            background-color: transparent;
            border: none;
            border-radius: 14px;
            color: #E8EEF8;
            font-size: 11px;
            font-weight: 600;
            padding: 6px 2px;
        }}
        QToolButton#AppTile:pressed {{
            background-color: rgba(76, 154, 255, 0.22);
        }}
        QLabel#OverlayTitle {{
            font-size: 20px;
            font-weight: 700;
            color: #FFFFFF;
        }}
        QLabel#EmptyLbl {{
            font-size: 15px;
            color: #8C97AD;
            padding: 40px;
        }}
        QPushButton#DesktopSwitchBtn {{
            background-color: {accent};
            color: #0A0E16;
            border: none;
            border-radius: 12px;
            padding: 8px 14px;
            font-size: 13px;
            font-weight: 700;
        }}
        QPushButton#ModePill {{
            background-color: #1C2333;
            border: 1px solid #2E3952;
            border-radius: 12px;
            padding: 8px 12px;
            color: #E6EDF8;
            font-size: 13px;
            font-weight: 600;
        }}
        QPushButton#DangerPill {{
            background-color: #3A1D24;
            border: 1px solid #7C3340;
            border-radius: 12px;
            padding: 8px 12px;
            color: #FFD6DC;
            font-size: 13px;
            font-weight: 700;
        }}
        QFrame#RecentCard {{
            background-color: #161C29;
            border: 1px solid #2A354E;
            border-radius: 22px;
        }}
        QFrame#ConfirmBar {{
            background-color: #1B2233;
            border: 1px solid {accent};
            border-radius: 16px;
        }}
        QLabel#ConfirmLbl {{
            font-size: 14px;
            font-weight: 700;
            color: #FFFFFF;
            background: transparent;
        }}
        QLabel#CardHdrTitle {{
            font-size: 14px;
            font-weight: 700;
            color: #F2F5FA;
            background: transparent;
        }}
        QLabel#PreviewBox {{
            background-color: #0D111A;
            border: 1px solid #232C40;
            border-radius: 12px;
            color: #8D99B0;
            font-size: 13px;
        }}
        QLabel#CardHint {{
            font-size: 11px;
            color: #7D89A0;
            background: transparent;
        }}
        QPushButton#RecentOpenBtn {{
            background: transparent;
            border: none;
            text-align: left;
            color: #F2F5FA;
            font-size: 13px;
            font-weight: 600;
            padding: 4px 6px;
        }}
        QPushButton#RecentCloseBtn {{
            background-color: #2A2029;
            border: 1px solid #59333E;
            border-radius: 12px;
            color: #FF9EAA;
            font-size: 16px;
            font-weight: 700;
        }}
        QPushButton#RecentCloseBtn:pressed {{
            background-color: #D6424E;
            color: #FFFFFF;
        }}
        QScrollArea {{
            background: transparent;
        }}
        QScrollBar:vertical {{
            width: 12px;
            background: #10141E;
        }}
        QScrollBar::handle:vertical {{
            background: #2C364D;
            border-radius: 6px;
            min-height: 40px;
        }}
        """
        self.setStyleSheet(css)
        self.home_overlay.setStyleSheet(css)
        self.recents_overlay.setStyleSheet(css)


def main():
    os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    shell = AndroidShell()
    shell.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
