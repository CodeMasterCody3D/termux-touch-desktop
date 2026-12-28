#!/usr/bin/env python3
"""
Touch Desktop Engine — Single source of truth for DPI normalization,
icon normalization, typography, touch chrome, GTK3/GTK4/Qt/Xresources sync,
and touch-optimized XFCE4 panels across Termux host and Debian proot.
"""

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from theme_gen import generate_xfwm4_theme

HOME = Path.home()
CONFIG_DIR = HOME / ".config" / "touch-desktop"
CONFIG_FILE = CONFIG_DIR / "config.json"
ENV_FILE = CONFIG_DIR / "env.sh"
BACKUP_DIR = CONFIG_DIR / "backup-initial"
DATA_DIR = HOME / ".local" / "share" / "touch-desktop"
TERMUX_BIN = Path("/data/data/com.termux/files/usr/bin")

PRESETS: Dict[str, Dict[str, Any]] = {
    "compact": {
        "label": "Compact",
        "desc": "More workspace, tighter touch targets",
        "dpi": 96,
        "font_size": 11,
        "icon_size": 32,
        "titlebar_height": 38,
        "dock_size": 46,
        "topbar_size": 32,
        "scrollbar_width": 14,
        "cursor_size": 24,
    },
    "comfortable": {
        "label": "Comfortable (Phone)",
        "desc": "Balanced for 600px portrait & landscape touch",
        "dpi": 100,
        "font_size": 11,
        "icon_size": 38,
        "titlebar_height": 42,
        "dock_size": 54,
        "topbar_size": 34,
        "scrollbar_width": 16,
        "cursor_size": 26,
    },
    "large_touch": {
        "label": "Large Touch",
        "desc": "Big easy-to-hit icons, text, and controls",
        "dpi": 128,
        "font_size": 13,
        "icon_size": 48,
        "titlebar_height": 54,
        "dock_size": 64,
        "topbar_size": 40,
        "scrollbar_width": 20,
        "cursor_size": 32,
    },
    "extra_large": {
        "label": "Extra Large",
        "desc": "Maximum readability and finger comfort",
        "dpi": 144,
        "font_size": 15,
        "icon_size": 56,
        "titlebar_height": 62,
        "dock_size": 72,
        "topbar_size": 44,
        "scrollbar_width": 24,
        "cursor_size": 36,
    },
}

DEFAULT_CONFIG: Dict[str, Any] = {
    "preset": "comfortable",
    "dpi": 100,
    "font_size": 11,
    "font_family": "Noto Sans",
    "mono_family": "0xProto Nerd Font Mono",
    "normalize_icons": True,
    "icon_size": 40,
    "home_icon_size": 84,
    "desktop_icon_size": 44,
    "panel_icon_size": 36,
    "menu_icon_size": 32,
    "cursor_size": 28,
    "dark_mode": True,
    "accent_color": "#4C9AFF",
    "icon_theme": "breeze-dark",
    "titlebar_height": 46,
    "border_width": 4,
    "scrollbar_width": 16,
    "panel_layout": "dual",  # "dual" (top status + bottom dock) or "single" (bottom only)
    "ui_mode": "phone",      # "phone" (Android 3-button nav + Home + Recents) or "desktop" (Taskbar)
    "keyboard_mode": "linux",  # "linux" (Built-in Swype/Hacker's Keyboard) or "android" (Android System IME)
    "universal_scroll_shim": True,  # 1-finger drag-to-wheel scroll shim for non-Qt GTK/X11 apps
    "freeform_spaces": False,  # False = 1 full-screen app per screen; True = Combine Spaces / Freeform
    "ime_auto_hook": False,  # Auto-open Android keyboard via ADB/Shizuku when tapping text fields
    "topbar_size": 36,
    "dock_size": 56,
    "nav_bar_height": 124,   # Exact Android-matched bottom Nav Bar height (px at 1080p; auto-scales at 600p)
    "autohide_dock": False,
    "compositor": False,
    "double_click_time": 500,
    "double_click_distance": 24,
    "drag_threshold": 16,
    "wallpaper": "/data/data/com.termux/files/usr/share/backgrounds/xfce/xfce-cp-dark.svg",
    "show_desktop_icons": True,
    "show_hidden_desktop": False,
}


def load_config() -> Dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                cfg.update(data)
        except Exception:
            pass
    return cfg


def save_config(cfg: Dict[str, Any]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def apply_preset_to_config(cfg: Dict[str, Any], preset_key: str) -> Dict[str, Any]:
    p = PRESETS.get(preset_key)
    if not p:
        return cfg
    cfg = dict(cfg)
    cfg["preset"] = preset_key
    for k in ("dpi", "font_size", "icon_size", "titlebar_height", "dock_size", "topbar_size", "scrollbar_width", "cursor_size"):
        cfg[k] = p[k]
    if cfg.get("normalize_icons", True):
        cfg = sync_normalized_icons(cfg)
    return cfg


def sync_normalized_icons(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Derive consistent icon sizes across desktop, panels, menus, and toolbars from one master icon_size."""
    base = int(cfg.get("icon_size", 40))
    cfg = dict(cfg)
    cfg["desktop_icon_size"] = max(24, min(96, int(round(base * 1.15))))
    cfg["panel_icon_size"] = max(20, min(64, int(round(base * 0.85))))
    cfg["menu_icon_size"] = max(16, min(56, int(round(base * 0.80))))
    cfg["dock_size"] = max(cfg["panel_icon_size"] + 16, int(round(base * 1.35)))
    cfg["topbar_size"] = max(28, min(52, int(round(base * 0.85))))
    return cfg


def get_xfce_session_env() -> Dict[str, str]:
    """Read live environment variables from the running native Termux xfce4-session."""
    result: Dict[str, str] = {}
    try:
        out = subprocess.check_output(["pgrep", "-x", "xfce4-session"], text=True, stderr=subprocess.DEVNULL).strip()
        for pid in out.splitlines():
            environ_path = Path(f"/proc/{pid.strip()}/environ")
            if environ_path.exists():
                raw = environ_path.read_bytes().decode("utf-8", errors="ignore")
                for entry in raw.split("\x00"):
                    if "=" in entry:
                        k, v = entry.split("=", 1)
                        result[k] = v
                if result:
                    return result
    except Exception:
        pass
    return result


def get_xfce_dbus_env() -> Dict[str, str]:
    """Find live DBUS_SESSION_BUS_ADDRESS from running xfce4-session so xfconf-query updates live."""
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    sess = get_xfce_session_env()
    if "DBUS_SESSION_BUS_ADDRESS" in sess:
        env["DBUS_SESSION_BUS_ADDRESS"] = sess["DBUS_SESSION_BUS_ADDRESS"]
    return env


def launch_on_termux_host(parts: List[str], extra_env: Optional[Dict[str, str]] = None) -> bool:
    """Launch a Termux-native command outside Debian PRoot via android-tunneld (`arun -d`).

    Prevents Termux Bionic binaries (xfce4-terminal, xfce4-panel, thunar, firefox, etc.)
    from being trapped inside PRoot with broken TracerPid + Termux LD_PRELOAD + Debian glibc LD_LIBRARY_PATH.
    """
    if not parts:
        return False

    cmd = list(parts)
    if os.path.basename(cmd[0]) == "xfce4-terminal":
        if "--disable-server" not in cmd and "--preferences" not in cmd:
            cmd.insert(1, "--disable-server")

    arun_bin = shutil.which("arun") or str(HOME / ".local" / "bin" / "arun")
    in_proot = Path("/etc/debian_version").exists()

    if in_proot and os.path.exists(arun_bin):
        sess = get_xfce_session_env()
        host_env: Dict[str, str] = {
            "DISPLAY": sess.get("DISPLAY") or os.environ.get("DISPLAY") or ":0",
            "XDG_CONFIG_DIRS": sess.get("XDG_CONFIG_DIRS") or "/data/data/com.termux/files/usr/etc/xdg",
            "XDG_RUNTIME_DIR": sess.get("XDG_RUNTIME_DIR") or "/data/data/com.termux/files/usr/tmp",
        }
        if "DBUS_SESSION_BUS_ADDRESS" in sess:
            host_env["DBUS_SESSION_BUS_ADDRESS"] = sess["DBUS_SESSION_BUS_ADDRESS"]

        # Copy native Termux GPU/Mesa env from xfce4-session (never Debian's /opt/mesa-freedreno)
        for k in (
            "LD_LIBRARY_PATH",
            "MESA_LOADER_DRIVER_OVERRIDE",
            "__GLX_VENDOR_LIBRARY_NAME",
            "__EGL_VENDOR_LIBRARY_FILENAMES",
            "VK_DRIVER_FILES",
            "VK_ICD_FILENAMES",
            "vblank_mode",
            "MESA_VK_WSI_PRESENT_MODE",
            "MESA_NO_ERROR",
            "MESA_GL_VERSION_OVERRIDE",
            "MESA_GLES_VERSION_OVERRIDE",
            "TU_DEBUG",
            "ZINK_DESCRIPTORS",
            "WEBKIT_DISABLE_DMABUF_RENDERER",
            "LIBGL_ALWAYS_SOFTWARE",
            "GALLIUM_DRIVER",
        ):
            v = sess.get(k)
            if v and "/opt/mesa-freedreno" not in v:
                host_env[k] = v

        # Load unified Touch Desktop DPI/scaling vars
        if ENV_FILE.is_file():
            try:
                for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line.startswith("export ") and "=" in line:
                        k, v = line[7:].split("=", 1)
                        host_env[k.strip()] = v.strip().strip('"').strip("'")
            except Exception:
                pass

        if extra_env:
            for k, v in extra_env.items():
                if k in ("LD_PRELOAD", "PD_CONTAINER", "PROOT_L2S_DIR", "container"):
                    continue
                if v and "/opt/mesa-freedreno" in str(v):
                    continue
                host_env[k] = str(v)

        env_bin = str(TERMUX_BIN / "env") if (TERMUX_BIN / "env").exists() else "env"
        tunnel_cmd = [arun_bin, "-d", env_bin] + [f"{k}={v}" for k, v in host_env.items()] + cmd
        try:
            r = subprocess.run(tunnel_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
            if r.returncode == 0:
                return True
        except Exception:
            pass

    # Fallback when already on native Termux host or tunnel unavailable
    env = get_xfce_dbus_env()
    if extra_env:
        env.update(extra_env)
    try:
        subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except Exception:
        return False


def xfconf_set(channel: str, prop: str, value: Any, env: Optional[Dict[str, str]] = None, vtype: Optional[str] = None) -> bool:
    bin_path = str(TERMUX_BIN / "xfconf-query")
    if not Path(bin_path).exists():
        bin_path = shutil.which("xfconf-query") or "xfconf-query"
    env = env or get_xfce_dbus_env()

    if vtype is None:
        if isinstance(value, bool):
            vtype = "bool"
            sval = "true" if value else "false"
        elif isinstance(value, int):
            vtype = "int"
            sval = str(value)
        elif isinstance(value, float):
            vtype = "double"
            sval = str(value)
        else:
            vtype = "string"
            sval = str(value)
    else:
        if isinstance(value, bool):
            sval = "true" if value else "false"
        else:
            sval = str(value)

    cmd = [bin_path, "-c", channel, "-p", prop, "-n", "-t", vtype, "-s", sval]
    try:
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=5)
        return r.returncode == 0
    except Exception:
        return False


def get_display_info() -> Dict[str, Any]:
    info = {"width": 600, "height": 1291, "orientation": "Portrait", "dpi_x": 96, "dpi_y": 96}
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    try:
        out = subprocess.check_output(["xrandr"], env=env, text=True, stderr=subprocess.DEVNULL, timeout=3)
        m = re.search(r"current\s+(\d+)\s*x\s*(\d+)", out)
        if m:
            w, h = int(m.group(1)), int(m.group(2))
            info["width"] = w
            info["height"] = h
            info["orientation"] = "Landscape" if w > h else "Portrait"
    except Exception:
        pass
    try:
        out = subprocess.check_output(["xdpyinfo"], env=env, text=True, stderr=subprocess.DEVNULL, timeout=3)
        m = re.search(r"resolution:\s+(\d+)x(\d+)", out)
        if m:
            info["dpi_x"] = int(m.group(1))
            info["dpi_y"] = int(m.group(2))
    except Exception:
        pass
    return info


def list_icon_themes() -> List[str]:
    found = set()
    for base in (Path("/data/data/com.termux/files/usr/share/icons"), HOME / ".icons", Path("/usr/share/icons")):
        if base.is_dir():
            for d in base.iterdir():
                if d.is_dir() and (d / "index.theme").exists() and d.name not in ("default", "hicolor", "HighContrast"):
                    found.add(d.name)
    return sorted(found) or ["breeze-dark", "breeze", "Adwaita"]


def list_wallpapers() -> List[str]:
    found = []
    exts = {".png", ".jpg", ".jpeg", ".webp", ".svg"}
    for base in (
        Path("/data/data/com.termux/files/usr/share/backgrounds"),
        Path("/data/data/com.termux/files/usr/share/backgrounds/xfce"),
        HOME / "Pictures",
    ):
        if base.is_dir():
            for f in sorted(base.iterdir()):
                if f.is_file() and f.suffix.lower() in exts:
                    found.append(str(f))
    return found


def write_gtk_configs(cfg: Dict[str, Any]) -> None:
    dark = bool(cfg["dark_mode"])
    theme_name = "Adwaita-dark" if dark else "Adwaita"
    icon_theme = cfg["icon_theme"]
    font_str = f"{cfg['font_family']} {int(cfg['font_size'])}"
    cursor_size = int(cfg["cursor_size"])
    icon_px = max(16, min(48, int(cfg["menu_icon_size"])))
    sb_w = int(cfg["scrollbar_width"])
    accent = cfg["accent_color"]
    font_pt = int(cfg["font_size"])
    pad_v = max(6, int(font_pt * 0.65))
    pad_h = max(10, int(font_pt * 0.95))

    settings_ini = f"""[Settings]
gtk-theme-name={theme_name}
gtk-icon-theme-name={icon_theme}
gtk-font-name={font_str}
gtk-cursor-theme-name=Adwaita
gtk-cursor-theme-size={cursor_size}
gtk-application-prefer-dark-theme={'1' if dark else '0'}
gtk-xft-antialias=1
gtk-xft-hinting=1
gtk-xft-hintstyle=hintslight
gtk-xft-rgba=rgb
gtk-xft-dpi={int(cfg['dpi']) * 1024}
gtk-double-click-time={int(cfg['double_click_time'])}
gtk-double-click-distance={int(cfg['double_click_distance'])}
gtk-dnd-drag-threshold={int(cfg['drag_threshold'])}
gtk-icon-sizes=panel-menu={icon_px},{icon_px}:panel={icon_px},{icon_px}:gtk-menu={icon_px},{icon_px}:gtk-small-toolbar={icon_px},{icon_px}:gtk-large-toolbar={icon_px},{icon_px}:gtk-button={max(16, icon_px - 4)},{max(16, icon_px - 4)}
"""
    for ver in ("gtk-3.0", "gtk-4.0"):
        d = HOME / ".config" / ver
        d.mkdir(parents=True, exist_ok=True)
        (d / "settings.ini").write_text(settings_ini, encoding="utf-8")

    # Touch-optimized GTK3 CSS (wide scrollbars, roomy tap targets, clean dark/light panel styling)
    if dark:
        panel_bg = "rgba(18, 21, 30, 0.96)"
        panel_fg = "#EEF2F8"
        panel_border = "rgba(255, 255, 255, 0.08)"
        pill_bg = "rgba(255, 255, 255, 0.08)"
        sb_trough = "rgba(255, 255, 255, 0.05)"
        sb_slider = "rgba(180, 195, 220, 0.38)"
        sb_hover = accent
    else:
        panel_bg = "rgba(242, 244, 248, 0.96)"
        panel_fg = "#161B26"
        panel_border = "rgba(0, 0, 0, 0.10)"
        pill_bg = "rgba(0, 0, 0, 0.07)"
        sb_trough = "rgba(0, 0, 0, 0.05)"
        sb_slider = "rgba(60, 72, 96, 0.35)"
        sb_hover = accent

    gtk_css = f"""/* Generated by Touch Desktop — Touch ergonomics & normalized UI */
scrollbar, scrollbar.vertical, scrollbar.horizontal {{
    background-color: {sb_trough};
}}
scrollbar.vertical slider {{
    min-width: {sb_w}px;
    min-height: {max(44, sb_w * 3)}px;
    border-radius: {sb_w // 2}px;
    margin: 2px;
    background-color: {sb_slider};
}}
scrollbar.horizontal slider {{
    min-height: {sb_w}px;
    min-width: {max(44, sb_w * 3)}px;
    border-radius: {sb_w // 2}px;
    margin: 2px;
    background-color: {sb_slider};
}}
scrollbar slider:hover, scrollbar slider:active {{
    background-color: {sb_hover};
}}

button {{
    min-height: {max(34, int(font_pt * 2.8))}px;
    padding: {pad_v}px {pad_h}px;
    border-radius: 8px;
}}

menuitem, menu > menuitem {{
    min-height: {max(36, int(font_pt * 2.9))}px;
    padding: {pad_v}px {pad_h + 2}px;
}}

notebook tab {{
    min-height: {max(36, int(font_pt * 2.8))}px;
    padding: {pad_v}px {pad_h}px;
}}

entry {{
    min-height: {max(36, int(font_pt * 2.9))}px;
    padding: 4px 10px;
    border-radius: 8px;
}}

/* Touch-styled XFCE4 Panels */
.xfce4-panel {{
    background-color: {panel_bg};
    color: {panel_fg};
    border: 1px solid {panel_border};
}}
.xfce4-panel button {{
    min-height: 24px;
    padding: 4px 8px;
    border-radius: 10px;
    background: transparent;
    color: {panel_fg};
    box-shadow: none;
    border: none;
}}
.xfce4-panel button:hover, .xfce4-panel button:checked {{
    background-color: {pill_bg};
    border-bottom: 2px solid {accent};
}}
#whiskermenu-window {{
    border-radius: 14px;
}}
#whiskermenu-window treeview, #whiskermenu-window iconview {{
    padding: 6px;
}}
"""
    (HOME / ".config" / "gtk-3.0" / "gtk.css").write_text(gtk_css, encoding="utf-8")


def write_xresources_and_env(cfg: Dict[str, Any]) -> None:
    dpi = int(cfg["dpi"])
    cursor_size = int(cfg["cursor_size"])
    scale = round(dpi / 96.0, 2)

    xres = f"""! Generated by Touch Desktop
Xft.dpi: {dpi}
Xft.antialias: 1
Xft.hinting: 1
Xft.hintstyle: hintslight
Xft.rgba: rgb
Xcursor.theme: Adwaita
Xcursor.size: {cursor_size}
"""
    xres_path = HOME / ".Xresources"
    xres_path.write_text(xres, encoding="utf-8")

    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    try:
        subprocess.run(["xrdb", "-merge", str(xres_path)], env=env, capture_output=True, timeout=3)
    except Exception:
        pass

    # Proot Debian + Termux shared scaling environment
    # NOTE: Keep GDK_DPI_SCALE=1 because Xft/DPI already scales GTK text (avoid double-scaling!)
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    env_sh = f"""# Generated by Touch Desktop — unified DPI/scale for Qt, GTK, Electron, X11
export TOUCH_DESKTOP_DPI={dpi}
export QT_FONT_DPI={dpi}
export QT_AUTO_SCREEN_SCALE_FACTOR=0
export QT_ENABLE_HIGHDPI_SCALING=0
export GDK_SCALE=1
export GDK_DPI_SCALE=1
export XCURSOR_SIZE={cursor_size}
"""
    ENV_FILE.write_text(env_sh, encoding="utf-8")

    # Ensure .zshrc and .bashrc source env.sh once
    hook = '[ -f "$HOME/.config/touch-desktop/env.sh" ] && source "$HOME/.config/touch-desktop/env.sh"'
    for rc_name in (".zshrc", ".bashrc"):
        rc = HOME / rc_name
        if rc.exists():
            txt = rc.read_text(encoding="utf-8", errors="ignore")
            if "touch-desktop/env.sh" not in txt:
                with rc.open("a", encoding="utf-8") as f:
                    f.write(f"\n# Touch Desktop unified DPI normalization\n{hook}\n")


def apply_xfce_settings(cfg: Dict[str, Any]) -> List[str]:
    """Apply all settings live to XFCE4 via xfconf-query."""
    logs: List[str] = []
    env = get_xfce_dbus_env()

    if cfg.get("normalize_icons", True):
        cfg = sync_normalized_icons(cfg)

    dark = bool(cfg["dark_mode"])
    gtk_theme = "Adwaita-dark" if dark else "Adwaita"
    wm_theme = "TouchDark" if dark else "TouchLight"
    dpi = int(cfg["dpi"])
    font_size = int(cfg["font_size"])
    font_str = f"{cfg['font_family']} {font_size}"
    mono_str = f"{cfg['mono_family']} {font_size}"
    title_font = f"{cfg['font_family']} Bold {font_size}"

    # 1. Generate custom touch XFWM4 theme at requested titlebar height
    generate_xfwm4_theme(
        theme_name=wm_theme,
        titlebar_height=int(cfg["titlebar_height"]),
        dark=dark,
        accent_hex=cfg["accent_color"],
        border_width=int(cfg["border_width"]),
    )
    logs.append(f"Generated {wm_theme} window theme ({cfg['titlebar_height']}px titlebar)")

    # 2. Write GTK3/GTK4/CSS + Xresources + env.sh
    write_gtk_configs(cfg)
    write_xresources_and_env(cfg)
    logs.append(f"Synced GTK3/GTK4/Qt/Xresources to {dpi} DPI")

    # 3. Apply xsettings (DPI, Antialiasing, Fonts, Themes, Touch thresholds)
    xsettings_props = [
        ("/Net/ThemeName", gtk_theme, "string"),
        ("/Net/IconThemeName", cfg["icon_theme"], "string"),
        ("/Net/DoubleClickTime", int(cfg["double_click_time"]), "int"),
        ("/Net/DoubleClickDistance", int(cfg["double_click_distance"]), "int"),
        ("/Net/DndDragThreshold", int(cfg["drag_threshold"]), "int"),
        ("/Xft/DPI", dpi, "int"),
        ("/Xft/Antialias", 1, "int"),
        ("/Xft/Hinting", 1, "int"),
        ("/Xft/HintStyle", "hintslight", "string"),
        ("/Xft/RGBA", "rgb", "string"),
        ("/Gdk/WindowScalingFactor", 1, "int"),
        ("/Gtk/FontName", font_str, "string"),
        ("/Gtk/MonospaceFontName", mono_str, "string"),
        ("/Gtk/CursorThemeName", "Adwaita", "string"),
        ("/Gtk/CursorThemeSize", int(cfg["cursor_size"]), "int"),
        ("/Xfce/LastCustomDPI", dpi, "int"),
    ]
    for prop, val, vt in xsettings_props:
        xfconf_set("xsettings", prop, val, env=env, vtype=vt)

    # 4. Apply XFWM4 (toggle briefly to Default then back so xfwm4 reloads regenerated PNGs!)
    xfconf_set("xfwm4", "/general/theme", "Default", env=env, vtype="string")
    xfconf_set("xfwm4", "/general/theme", wm_theme, env=env, vtype="string")
    xfconf_set("xfwm4", "/general/title_font", title_font, env=env, vtype="string")
    xfconf_set("xfwm4", "/general/button_layout", "O|HMC", env=env, vtype="string")
    xfconf_set("xfwm4", "/general/title_alignment", "left", env=env, vtype="string")
    xfconf_set("xfwm4", "/general/snap_to_border", True, env=env, vtype="bool")
    xfconf_set("xfwm4", "/general/tile_on_move", True, env=env, vtype="bool")
    xfconf_set("xfwm4", "/general/use_compositing", bool(cfg["compositor"]), env=env, vtype="bool")
    logs.append(f"Applied {wm_theme} + {title_font} to XFWM4")

    # 5. Apply Desktop Icons & Wallpaper
    style_val = 2 if cfg.get("show_desktop_icons", True) else 0
    xfconf_set("xfce4-desktop", "/desktop-icons/style", style_val, env=env, vtype="int")
    xfconf_set("xfce4-desktop", "/desktop-icons/icon-size", int(cfg["desktop_icon_size"]), env=env, vtype="uint")
    xfconf_set("xfce4-desktop", "/desktop-icons/use-custom-font-size", True, env=env, vtype="bool")
    xfconf_set("xfce4-desktop", "/desktop-icons/font-size", float(font_size), env=env, vtype="double")
    xfconf_set("xfce4-desktop", "/desktop-icons/show-hidden-files", bool(cfg.get("show_hidden_desktop", False)), env=env, vtype="bool")
    xfconf_set("xfce4-desktop", "/desktop-icons/single-click", True, env=env, vtype="bool")

    wp = cfg.get("wallpaper", "")
    if wp and Path(wp).exists():
        for mon in ("monitorbuiltin", "monitorBuiltinDisplay", "monitorVNC-0"):
            xfconf_set("xfce4-desktop", f"/backdrop/screen0/{mon}/workspace0/last-image", wp, env=env, vtype="string")
            xfconf_set("xfce4-desktop", f"/backdrop/screen0/{mon}/workspace0/image-style", 5, env=env, vtype="int")

    # 6. Apply Thunar & Terminal normalization
    icon_px = int(cfg["icon_size"])
    if icon_px <= 32:
        thunar_zoom = "THUNAR_ZOOM_LEVEL_75_PERCENT"
        side_icon = "THUNAR_ICON_SIZE_24"
    elif icon_px <= 44:
        thunar_zoom = "THUNAR_ZOOM_LEVEL_100_PERCENT"
        side_icon = "THUNAR_ICON_SIZE_32"
    else:
        thunar_zoom = "THUNAR_ZOOM_LEVEL_150_PERCENT"
        side_icon = "THUNAR_ICON_SIZE_48"
    xfconf_set("thunar", "/last-icon-view-zoom-level", thunar_zoom, env=env, vtype="string")
    xfconf_set("thunar", "/last-details-view-zoom-level", thunar_zoom, env=env, vtype="string")
    xfconf_set("thunar", "/shortcuts-icon-size", side_icon, env=env, vtype="string")
    xfconf_set("xfce4-terminal", "/font-name", mono_str, env=env, vtype="string")

    # 7. Update live panel sizes & icon sizes if panels already exist
    xfconf_set("xfce4-panel", "/panels/panel-1/size", int(cfg["topbar_size"]), env=env, vtype="uint")
    xfconf_set("xfce4-panel", "/panels/panel-1/icon-size", max(16, int(cfg["topbar_size"]) - 10), env=env, vtype="uint")
    xfconf_set("xfce4-panel", "/panels/panel-2/size", int(cfg["dock_size"]), env=env, vtype="uint")
    xfconf_set("xfce4-panel", "/panels/panel-2/icon-size", int(cfg["panel_icon_size"]), env=env, vtype="uint")
    xfconf_set("xfce4-panel", "/panels/panel-2/autohide-behavior", 1 if cfg.get("autohide_dock", False) else 0, env=env, vtype="uint")

    # Whisker menu icon sizes (0=Smallest .. 5=Largest)
    m_px = int(cfg["menu_icon_size"])
    whisker_idx = 2 if m_px <= 28 else (3 if m_px <= 36 else 4)
    xfconf_set("xfce4-panel", "/plugins/plugin-1/launcher-icon-size", whisker_idx, env=env, vtype="int")
    xfconf_set("xfce4-panel", "/plugins/plugin-1/category-icon-size", max(1, whisker_idx - 1), env=env, vtype="int")

    save_config(cfg)
    try:
        Path("/tmp/touch-shell-reload").write_text("1", encoding="utf-8")
    except OSError:
        pass
    logs.append("Saved Touch Desktop profile")
    return logs


def setup_touch_panels(cfg: Dict[str, Any]) -> str:
    """
    Build clean, locked, 100%-width touch-friendly XFCE4 panels:
    - Dual mode: Slim Top Status Bar (panel-1) + Big Bottom Touch Dock (panel-2)
    - Single mode: Unified Bottom Touch Bar (panel-2 only)
    """
    env = get_xfce_dbus_env()
    if cfg.get("normalize_icons", True):
        cfg = sync_normalized_icons(cfg)

    panel_dir = HOME / ".config" / "xfce4" / "panel"
    panel_dir.mkdir(parents=True, exist_ok=True)

    # Create clean launcher desktop files for the taskbar/dock
    launchers = {
        "launcher-8": (
            "touch-input-toggle.desktop",
            """[Desktop Entry]
Name=Touch / Trackpad Toggle
Comment=Switch between Direct Touchscreen and Mouse Trackpad
Exec=/data/data/com.termux/files/home/.local/bin/touch-input-toggle
Icon=input-tablet
Terminal=false
Type=Application
Categories=System;
""",
        ),
        "launcher-9": (
            "touch-spaces-toggle.desktop",
            """[Desktop Entry]
Name=Combine Spaces Toggle
Comment=Switch between Single-App Phone Mode and Freeform Multi-Window
Exec=/data/data/com.termux/files/home/.local/bin/touch-spaces-toggle
Icon=view-fullscreen
Terminal=false
Type=Application
Categories=System;
""",
        ),
        "launcher-10": (
            "touch-settings.desktop",
            """[Desktop Entry]
Name=Touch Settings
Comment=Unified DPI, Icon, Theme & Touch Control Center
Exec=/data/data/com.termux/files/home/.local/bin/touch-settings
Icon=preferences-system
Terminal=false
Type=Application
Categories=Settings;System;
""",
        ),
        "launcher-15": (
            "phone-mode.desktop",
            """[Desktop Entry]
Name=Phone Mode
Comment=Switch back to Android-style Touch Shell
Exec=/data/data/com.termux/files/home/.local/bin/touch-mode phone
Icon=phone
Terminal=false
Type=Application
Categories=System;
""",
        ),
    }

    for sub, (fname, content) in launchers.items():
        ldir = panel_dir / sub
        ldir.mkdir(parents=True, exist_ok=True)
        for old in ldir.glob("*.desktop"):
            try:
                old.unlink()
            except OSError:
                pass
        p = ldir / fname
        p.write_text(content, encoding="utf-8")
        p.chmod(0o755)

    topbar_size = int(cfg["topbar_size"])
    topbar_icon = max(18, topbar_size - 10)
    dock_size = int(cfg["dock_size"])
    dock_icon = int(cfg["panel_icon_size"])
    autohide = 1 if cfg.get("autohide_dock", False) else 0
    layout = cfg.get("panel_layout", "dual")
    ui_mode = cfg.get("ui_mode", "phone")
    m_px = int(cfg["menu_icon_size"])
    whisker_idx = 2 if m_px <= 28 else (3 if m_px <= 36 else 4)

    # Top status bar (Clock | Spacer | Tray | Clipboard | Sound | Notifications)
    panel1_len = 71 if ui_mode == "phone" else 100
    panel1_block = f"""    <property name="panel-1" type="empty">
      <property name="position" type="string" value="p=6;x=0;y=0"/>
      <property name="length" type="double" value="{panel1_len}"/>
      <property name="position-locked" type="bool" value="true"/>
      <property name="icon-size" type="uint" value="{topbar_icon}"/>
      <property name="size" type="uint" value="{topbar_size}"/>
      <property name="autohide-behavior" type="uint" value="0"/>
      <property name="plugin-ids" type="array">
        <value type="int" value="6"/>
        <value type="int" value="2"/>
        <value type="int" value="5"/>
        <value type="int" value="9"/>
        <value type="int" value="8"/>
        <value type="int" value="7"/>
        <value type="int" value="3"/>
        <value type="int" value="4"/>
      </property>
    </property>"""

    # Desktop-mode lean taskbar: App Menu | Phone Mode | Settings | Running Apps (full width) | Show Desktop
    desktop_dock_plugins = """        <value type="int" value="1"/>
        <value type="int" value="15"/>
        <value type="int" value="10"/>
        <value type="int" value="13"/>
        <value type="int" value="14"/>"""

    single_dock_plugins = """        <value type="int" value="1"/>
        <value type="int" value="15"/>
        <value type="int" value="10"/>
        <value type="int" value="13"/>
        <value type="int" value="7"/>
        <value type="int" value="3"/>
        <value type="int" value="4"/>
        <value type="int" value="6"/>"""

    if ui_mode == "phone":
        # Phone mode uses ONLY panel-1 (Top Status Bar); bottom is our Android 3-button Nav Bar
        panels_array = """    <value type="int" value="1"/>"""
        panel2_block = ""
    elif layout == "single":
        panels_array = """    <value type="int" value="2"/>"""
        panel1_block = ""
        panel2_block = f"""    <property name="panel-2" type="empty">
      <property name="position" type="string" value="p=10;x=0;y=0"/>
      <property name="length" type="double" value="100"/>
      <property name="position-locked" type="bool" value="true"/>
      <property name="icon-size" type="uint" value="{dock_icon}"/>
      <property name="size" type="uint" value="{dock_size}"/>
      <property name="autohide-behavior" type="uint" value="{autohide}"/>
      <property name="plugin-ids" type="array">
{single_dock_plugins}
      </property>
    </property>"""
    else:
        panels_array = """    <value type="int" value="1"/>
    <value type="int" value="2"/>"""
        panel2_block = f"""    <property name="panel-2" type="empty">
      <property name="position" type="string" value="p=10;x=0;y=0"/>
      <property name="length" type="double" value="100"/>
      <property name="position-locked" type="bool" value="true"/>
      <property name="icon-size" type="uint" value="{dock_icon}"/>
      <property name="size" type="uint" value="{dock_size}"/>
      <property name="autohide-behavior" type="uint" value="{autohide}"/>
      <property name="plugin-ids" type="array">
{desktop_dock_plugins}
      </property>
    </property>"""

    xml = f"""<?xml version="1.1" encoding="UTF-8"?>

<channel name="xfce4-panel" version="1.0">
  <property name="configver" type="int" value="2"/>
  <property name="panels" type="array">
{panels_array}
    <property name="dark-mode" type="bool" value="{'true' if cfg['dark_mode'] else 'false'}"/>
{panel1_block}
{panel2_block}
  </property>
  <property name="plugins" type="empty">
    <property name="plugin-1" type="string" value="whiskermenu">
      <property name="button-icon" type="string" value="view-app-grid-symbolic"/>
      <property name="show-button-title" type="bool" value="false"/>
      <property name="launcher-icon-size" type="int" value="{whisker_idx}"/>
      <property name="category-icon-size" type="int" value="{max(1, whisker_idx - 1)}"/>
      <property name="view-mode" type="int" value="1"/>
      <property name="menu-width" type="int" value="520"/>
      <property name="menu-height" type="int" value="620"/>
      <property name="position-search-alternate" type="bool" value="true"/>
      <property name="position-commands-alternate" type="bool" value="true"/>
    </property>
    <property name="plugin-2" type="string" value="separator">
      <property name="expand" type="bool" value="true"/>
      <property name="style" type="uint" value="0"/>
    </property>
    <property name="plugin-3" type="string" value="pulseaudio">
      <property name="enable-keyboard-shortcuts" type="bool" value="true"/>
    </property>
    <property name="plugin-4" type="string" value="notification-plugin"/>
    <property name="plugin-5" type="string" value="systray">
      <property name="square-icons" type="bool" value="true"/>
      <property name="icon-size" type="int" value="{topbar_icon}"/>
    </property>
    <property name="plugin-6" type="string" value="clock">
      <property name="digital-time-format" type="string" value="%I:%M %p"/>
      <property name="digital-layout" type="uint" value="3"/>
    </property>
    <property name="plugin-7" type="string" value="xfce4-clipman-plugin"/>
    <property name="plugin-8" type="string" value="launcher">
      <property name="items" type="array">
        <value type="string" value="touch-input-toggle.desktop"/>
      </property>
    </property>
    <property name="plugin-9" type="string" value="launcher">
      <property name="items" type="array">
        <value type="string" value="touch-spaces-toggle.desktop"/>
      </property>
    </property>
    <property name="plugin-10" type="string" value="launcher">
      <property name="items" type="array">
        <value type="string" value="touch-settings.desktop"/>
      </property>
    </property>
    <property name="plugin-15" type="string" value="launcher">
      <property name="items" type="array">
        <value type="string" value="phone-mode.desktop"/>
      </property>
    </property>
    <property name="plugin-13" type="string" value="tasklist">
      <property name="show-labels" type="bool" value="false"/>
      <property name="grouping" type="bool" value="true"/>
      <property name="flat-buttons" type="bool" value="true"/>
      <property name="show-handle" type="bool" value="false"/>
    </property>
    <property name="plugin-14" type="string" value="showdesktop"/>
  </property>
</channel>
"""

    panel_bin = str(TERMUX_BIN / "xfce4-panel")
    # Quit panel, write config, restart xfconfd & panel cleanly
    subprocess.run([panel_bin, "--quit"], env=env, capture_output=True, timeout=5)
    time.sleep(0.5)
    subprocess.run(["pkill", "-x", "xfconfd"], capture_output=True)
    time.sleep(0.3)

    xml_path = HOME / ".config" / "xfce4" / "xfconf" / "xfce-perchannel-xml" / "xfce4-panel.xml"
    xml_path.parent.mkdir(parents=True, exist_ok=True)
    xml_path.write_text(xml, encoding="utf-8")

    # Relaunch xfce4-panel detached on native Termux host (never trapped inside PRoot)
    launch_on_termux_host([panel_bin])
    return f"Rebuilt panels ({ui_mode} mode)"


def _kill_python_script(script_name: str) -> None:
    import signal
    for p in Path("/proc").iterdir():
        if p.name.isdigit() and int(p.name) != os.getpid():
            try:
                cmd = (p / "cmdline").read_bytes().decode("utf-8", "ignore")
                if "python3\x00" in cmd and script_name in cmd:
                    os.kill(int(p.name), signal.SIGTERM)
            except Exception:
                pass


def stop_android_shell() -> None:
    _kill_python_script("android_shell.py")


def start_android_shell() -> None:
    stop_android_shell()
    time.sleep(0.2)
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    env["QT_QPA_PLATFORM"] = "xcb"
    subprocess.Popen(
        ["/data/data/com.termux/files/home/.local/bin/touch-shell"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def get_android_ime_bridge_status() -> Tuple[Optional[str], str]:
    """Check whether Shizuku (rish) or local Wireless ADB is ready for automatic Android IME opening."""
    if shutil.which("rish") or (TERMUX_BIN / "rish").exists():
        return "rish", "Shizuku (rish) detected — auto-open ready"
    if shutil.which("adb"):
        try:
            out = subprocess.check_output(["adb", "devices"], text=True, stderr=subprocess.DEVNULL, timeout=2)
            for line in out.splitlines()[1:]:
                if "\tdevice" in line:
                    dev = line.split("\t")[0].strip()
                    return "adb", f"Wireless ADB connected ({dev}) — auto-open ready"
        except Exception:
            pass
    return None, "No Wireless ADB / Shizuku paired (use Back/Vol+ to toggle Android keyboard)"


def stop_linux_keyboard() -> None:
    _kill_python_script("touch_keyboard.py")


def start_linux_keyboard() -> None:
    stop_linux_keyboard()
    time.sleep(0.2)
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    env["QT_QPA_PLATFORM"] = "xcb"
    subprocess.Popen(
        ["/data/data/com.termux/files/home/.local/bin/touch-keyboard"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def stop_ime_hook() -> None:
    _kill_python_script("ime_hook.py")


def stop_scroll_shim() -> None:
    _kill_python_script("touch_scroll_shim.py")


def start_scroll_shim() -> None:
    stop_scroll_shim()
    time.sleep(0.15)
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    subprocess.Popen(
        ["/usr/bin/python3", str(DATA_DIR / "touch_scroll_shim.py")],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def set_universal_scroll_shim(enabled: bool) -> str:
    cfg = load_config()
    cfg["universal_scroll_shim"] = bool(enabled)
    save_config(cfg)
    if enabled:
        start_scroll_shim()
        return "Universal 1-Finger Scroll Shim: ENABLED (GTK/Browser/X11 apps)"
    else:
        stop_scroll_shim()
        return "Universal 1-Finger Scroll Shim: DISABLED"


def start_ime_hook() -> None:
    stop_ime_hook()
    time.sleep(0.15)
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    subprocess.Popen(
        ["/usr/bin/python3", str(DATA_DIR / "ime_hook.py")],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def set_keyboard_mode(mode: str) -> str:
    """Switch cleanly between 'linux' (Swype/Hacker's Keyboard) and 'android' (Android System Keyboard)."""
    mode = "android" if mode == "android" else "linux"
    cfg = load_config()
    cfg["keyboard_mode"] = mode
    save_config(cfg)

    if mode == "linux":
        stop_ime_hook()
        start_linux_keyboard()
        return "Keyboard: Linux Touch Keyboard (Swype + Hacker's + XTest)"
    else:
        stop_linux_keyboard()
        # Ensure Termux:X11 native Android keyboard toggles are active
        pref = TERMUX_BIN / "termux-x11-preference"
        if pref.exists():
            try:
                subprocess.run(
                    [str(pref), "backButtonAction:toggle soft keyboard", "volumeUpAction:toggle soft keyboard"],
                    capture_output=True,
                    timeout=3,
                )
            except Exception:
                pass
        bridge, status = get_android_ime_bridge_status()
        if bridge:
            start_ime_hook()
            return f"Keyboard: Android System IME ({status})"
        stop_ime_hook()
        return "Keyboard: Android System IME (Linux keyboard paused; use Back/Vol+ or pair Wireless ADB)"


def set_ui_mode(mode: str) -> str:
    mode = "desktop" if mode == "desktop" else "phone"
    cfg = load_config()
    cfg["ui_mode"] = mode
    save_config(cfg)
    env = get_xfce_dbus_env()
    setup_touch_panels(cfg)
    if mode == "phone":
        # Transform desktop into clean Phone Home Screen (hide raw XFCE desktop icons behind One UI Home!)
        xfconf_set("xfce4-desktop", "/desktop-icons/style", 0, env=env, vtype="int")
        start_android_shell()
        return "Switched to Phone Mode (One UI Home Screen + Android Nav + Recents)"
    else:
        # Transform back into a normal Linux Desktop (restore XFCE desktop icons + Desktop Taskbar!)
        xfconf_set("xfce4-desktop", "/desktop-icons/style", 2, env=env, vtype="int")
        stop_android_shell()
        return "Switched to Desktop Mode (Normal Desktop Icons + Taskbar with Phone Mode button)"


def restore_backup() -> str:
    if not (BACKUP_DIR / "xfce-perchannel-xml").exists():
        return "No backup found."
    env = get_xfce_dbus_env()
    panel_bin = str(TERMUX_BIN / "xfce4-panel")
    subprocess.run([panel_bin, "--quit"], env=env, capture_output=True, timeout=5)
    subprocess.run(["pkill", "-x", "xfconfd"], capture_output=True)
    time.sleep(0.4)

    dst = HOME / ".config" / "xfce4" / "xfconf" / "xfce-perchannel-xml"
    for f in (BACKUP_DIR / "xfce-perchannel-xml").glob("*.xml"):
        shutil.copy2(f, dst / f.name)
    if (BACKUP_DIR / "gtk-3.0").exists():
        for f in (BACKUP_DIR / "gtk-3.0").iterdir():
            if f.is_file():
                shutil.copy2(f, HOME / ".config" / "gtk-3.0" / f.name)
    css = HOME / ".config" / "gtk-3.0" / "gtk.css"
    if css.exists() and not (BACKUP_DIR / "gtk-3.0" / "gtk.css").exists():
        css.unlink()

    launch_on_termux_host([panel_bin])
    return "Restored original XFCE4 backup."


if __name__ == "__main__":
    cfg = load_config()
    logs = apply_xfce_settings(cfg)
    for line in logs:
        print(line)
