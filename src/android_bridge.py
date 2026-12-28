#!/usr/bin/env python3
"""
Android <-> Linux Apps, Status Telemetry & Recents Bridge (android_bridge.py)

Provides:
  - Live Android device status via Termux host (`arun`):
      * Battery percentage & charging state (`termux-battery-status`)
      * Live cellular network type (`gsm.network.type`: LTE/5G/etc.), carrier (`gsm.operator.alpha`),
        and Samsung RIL live signal bars (`ril.signal.param`) + optional Wi-Fi status
  - Live discovery of all installed launchable Android apps via `cmd package query-activities --user 0`
    (merged with any Touch Desktop Home APK bridge JSON & cached for instant drawer load)
  - Reliable Android app launching from Debian PRoot via `arun /data/data/com.termux/files/usr/bin/am start`
"""

import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

TERMUX_BIN = Path("/data/data/com.termux/files/usr/bin")
TERMUX_AM_BIN = TERMUX_BIN / "am"
TERMUX_AM_SOCK_BIN = TERMUX_BIN / "termux-am"
ARUN_CANDIDATES = [
    Path.home() / ".local" / "bin" / "arun",
    Path("/usr/local/bin/arun"),
]
BRIDGE_JSON_CANDIDATES = [
    Path("/sdcard/Download/touch-desktop-android-bridge.json"),
    Path("/storage/emulated/0/Download/touch-desktop-android-bridge.json"),
    Path.home() / "Downloads" / "touch-desktop-android-bridge.json",
]
CACHE_DIR = Path.home() / ".cache" / "touch-desktop"
LOCAL_RECENTS_PATH = CACHE_DIR / "android_recents_local.json"
APPS_CACHE_PATH = CACHE_DIR / "android_apps_cache.json"
APPS_CACHE_TTL_SEC = 300.0

DEFAULT_ANDROID_APPS: List[Dict[str, str]] = [
    {"name": "Android Settings", "package": "com.android.settings", "activity": ".Settings"},
    {"name": "Chrome", "package": "com.android.chrome", "activity": "com.google.android.apps.chrome.Main"},
    {"name": "Messages", "package": "com.google.android.apps.messaging", "activity": ".ui.ConversationListActivity"},
    {"name": "Phone", "package": "com.samsung.android.dialer", "activity": ".DialtactsActivity"},
    {"name": "YouTube", "package": "com.google.android.youtube", "activity": ".app.honeycomb.Shell$HomeActivity"},
    {"name": "Camera", "package": "com.sec.android.app.camera", "activity": ".Camera"},
    {"name": "Gallery", "package": "com.sec.android.gallery3d", "activity": "com.samsung.android.gallery.app.activity.GalleryActivity"},
    {"name": "Play Store", "package": "com.android.vending", "activity": ".AssetBrowserActivity"},
    {"name": "Termux", "package": "com.termux", "activity": "com.termux.app.TermuxActivity"},
]

# Curated display names for common Samsung / Google / popular Android packages
KNOWN_APP_NAMES: Dict[str, str] = {
    "com.android.chrome": "Chrome",
    "com.android.settings": "Android Settings",
    "com.android.vending": "Play Store",
    "com.android.documentsui": "Files (Android)",
    "com.google.android.documentsui": "Files (Android)",
    "com.google.android.apps.nbu.files": "Files by Google",
    "com.google.android.youtube": "YouTube",
    "com.google.android.apps.maps": "Google Maps",
    "com.google.android.apps.messaging": "Messages",
    "com.google.android.gm": "Gmail",
    "com.google.android.apps.photos": "Google Photos",
    "com.google.android.apps.docs": "Google Drive",
    "com.google.android.apps.docs.editors.docs": "Google Docs",
    "com.google.android.apps.docs.editors.sheets": "Google Sheets",
    "com.google.android.apps.docs.editors.slides": "Google Slides",
    "com.google.android.apps.googlevoice": "Google Voice",
    "com.google.android.apps.tachyon": "Google Meet",
    "com.google.android.apps.walletnfcrel": "Google Wallet",
    "com.google.android.googlequicksearchbox": "Google",
    "com.google.android.calendar": "Google Calendar",
    "com.google.android.keep": "Google Keep",
    "com.google.android.apps.youtube.music": "YouTube Music",
    "com.sec.android.app.camera": "Camera",
    "com.sec.android.gallery3d": "Gallery",
    "com.sec.android.app.sbrowser": "Samsung Internet",
    "com.sec.android.app.music": "Samsung Music",
    "com.sec.android.app.shealth": "Samsung Health",
    "com.sec.android.app.clockpackage": "Clock",
    "com.sec.android.app.popupcalculator": "Calculator",
    "com.sec.android.app.myfiles": "My Files",
    "com.samsung.android.dialer": "Phone",
    "com.samsung.android.messaging": "Samsung Messages",
    "com.samsung.android.app.contacts": "Contacts",
    "com.samsung.android.calendar": "Calendar",
    "com.samsung.android.app.notes": "Samsung Notes",
    "com.samsung.android.oneconnect": "SmartThings",
    "com.samsung.android.app.tips": "Samsung Tips",
    "com.samsung.android.arzone": "AR Zone",
    "com.samsung.knox.securefolder": "Secure Folder",
    "com.termux": "Termux",
    "com.termux.api": "Termux:API",
    "com.github.android": "GitHub",
    "com.reddit.frontpage": "Reddit",
    "com.discord": "Discord",
    "com.spotify.music": "Spotify",
    "com.zhiliaoapp.musically": "TikTok",
    "com.instagram.android": "Instagram",
    "com.openai.chatgpt": "ChatGPT",
    "com.anthropic.claude": "Claude",
    "com.walmart.android": "Walmart",
    "com.squareup.cash": "Cash App",
    "com.ubercab.eats": "Uber Eats",
    "com.doordash.driverapp": "Dasher",
    "com.dd.doordash": "DoorDash",
    "com.pandora.android": "Pandora",
    "com.shazam.android": "Shazam",
    "com.linkedin.android": "LinkedIn",
    "tv.twitch.android.app": "Twitch",
    "com.visiblemobile.flagship": "Visible",
    "com.creditkarma.mobile": "Credit Karma",
    "com.adsk.sketchbook": "Sketchbook",
    "com.ups.mobile.android": "UPS",
    "com.tacobell.ordering": "Taco Bell",
    "com.subway.mobile.subwayapp03": "Subway",
    "com.clearchannel.iheartradio.controller": "iHeartRadio",
    "com.zidsoft.flashlight": "Flashlight",
    "com.amazon.mShop.android.shopping": "Amazon",
    "com.whatsapp": "WhatsApp",
    "org.telegram.messenger": "Telegram",
    "com.snapchat.android": "Snapchat",
    "com.facebook.katana": "Facebook",
    "com.facebook.orca": "Messenger",
    "com.twitter.android": "X",
}

# Packages to hide from the Android drawer (we're already inside Termux:X11!)
HIDDEN_PACKAGES = {
    "com.termux.x11",
}

# Accent colors for deterministic app badge styling
BADGE_PALETTE = [
    "#2EB872", "#3B82F6", "#8B5CF6", "#EC4899", "#F59E0B",
    "#10B981", "#06B6D4", "#6366F1", "#EF4444", "#14B8A6",
]


def _find_arun() -> Optional[str]:
    for c in ARUN_CANDIDATES:
        if c.is_file() and os.access(c, os.X_OK):
            return str(c)
    return None


def _run_on_android(args: List[str], timeout: float = 5.0) -> Tuple[int, str]:
    """Execute a command natively on Android/Termux host (via arun when inside Debian PRoot)."""
    in_proot = os.path.exists("/etc/debian_version")
    cmd = list(args)
    if in_proot:
        arun = _find_arun()
        if arun:
            cmd = [arun] + cmd
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, (proc.stdout or "")
    except Exception:
        return 1, ""


def _prettify_package_name(package: str, activity: str = "") -> str:
    if package in KNOWN_APP_NAMES:
        return KNOWN_APP_NAMES[package]
    noise = {
        "com", "org", "net", "io", "tv", "co", "de", "ru", "uk", "ai", "app", "apps",
        "android", "mobile", "client", "main", "sec", "samsung", "google",
        "frontpage", "flagship", "aosp", "free", "pro", "lite", "v2", "ui",
        "business", "controller", "ordering", "driverapp", "shell",
    }
    segs = [s for s in package.split(".") if s]
    candidates = [s for s in segs if s.lower() not in noise and not s.isdigit() and len(s) >= 2]
    raw = candidates[-1] if candidates else (segs[-1] if segs else package)
    if package.startswith("org.chromium.webapk.") or (len(raw) >= 14 and re.fullmatch(r"[0-9a-f_]+", raw.lower())):
        return ""
    pretty = re.sub(r"([a-z])([A-Z])", r"\1 \2", raw)
    pretty = re.sub(r"[_\-]+", " ", pretty).strip()
    if not pretty:
        return package
    if pretty.islower():
        pretty = pretty.title()
    return pretty[:28]


def app_badge_color(package: str) -> str:
    h = 0
    for ch in package:
        h = (h * 31 + ord(ch)) & 0xFFFFFFFF
    return BADGE_PALETTE[h % len(BADGE_PALETTE)]


def _read_bridge_json() -> Dict:
    for p in BRIDGE_JSON_CANDIDATES:
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
    return {}


def _discover_installed_android_apps() -> List[Dict[str, Any]]:
    """Query Android PackageManager for all real installed LAUNCHER activities + icon/label resIds."""
    rc, brief_out = _run_on_android(
        [
            "cmd", "package", "query-activities", "--user", "0", "--brief",
            "-a", "android.intent.action.MAIN",
            "-c", "android.intent.category.LAUNCHER",
        ],
        timeout=6.0,
    )
    if rc != 0 or not brief_out:
        return []

    # Also grab icon & label resource IDs from full query-activities output so we can extract real APK icons!
    res_map: Dict[str, Tuple[int, int]] = {}
    rc2, full_out = _run_on_android(
        [
            "cmd", "package", "query-activities", "--user", "0",
            "-a", "android.intent.action.MAIN",
            "-c", "android.intent.category.LAUNCHER",
        ],
        timeout=6.0,
    )
    if rc2 == 0 and full_out:
        cur_pkg = ""
        for line in full_out.splitlines():
            mp = re.search(r"packageName=(\S+)", line)
            if mp:
                cur_pkg = mp.group(1).strip()
            if cur_pkg:
                ml = re.search(r"labelRes=0x([0-9a-fA-F]+).*icon=0x([0-9a-fA-F]+)", line)
                if ml:
                    lr, ir = int(ml.group(1), 16), int(ml.group(2), 16)
                    prev = res_map.get(cur_pkg)
                    if prev is None or (prev[1] == 0 and ir != 0):
                        res_map[cur_pkg] = (lr, ir)

    # Preserve any previously resolved real labels from disk cache
    prev_labels: Dict[str, str] = {}
    if APPS_CACHE_PATH.is_file():
        try:
            old = json.loads(APPS_CACHE_PATH.read_text(encoding="utf-8"))
            if isinstance(old, list):
                for item in old:
                    if isinstance(item, dict) and item.get("package") and item.get("real_label"):
                        prev_labels[item["package"]] = str(item["real_label"])
        except Exception:
            pass

    seen_pkgs = set()
    discovered: List[Dict[str, Any]] = []
    for line in brief_out.splitlines():
        s = line.strip()
        if "/" not in s or " " in s:
            continue
        pkg, act = s.split("/", 1)
        pkg = pkg.strip()
        act = act.strip()
        if not pkg or pkg in HIDDEN_PACKAGES or pkg in seen_pkgs:
            continue
        name = prev_labels.get(pkg) or _prettify_package_name(pkg, act)
        if not name:
            continue
        seen_pkgs.add(pkg)
        lr, ir = res_map.get(pkg, (0, 0))
        entry: Dict[str, Any] = {
            "name": name,
            "package": pkg,
            "activity": act,
            "icon_res": ir,
            "label_res": lr,
        }
        if pkg in prev_labels:
            entry["real_label"] = prev_labels[pkg]
        discovered.append(entry)
    discovered.sort(key=lambda a: a["name"].lower())
    return discovered


def get_android_icon_path(package: str) -> Optional[Path]:
    try:
        import apk_icon_extractor
        p = apk_icon_extractor.icon_cache_path(package)
        if p.is_file() and p.stat().st_size > 100:
            return p
    except Exception:
        pass
    return None


def update_cached_app_label(package: str, real_label: str) -> None:
    if not package or not real_label or not APPS_CACHE_PATH.is_file():
        return
    try:
        items = json.loads(APPS_CACHE_PATH.read_text(encoding="utf-8"))
        if not isinstance(items, list):
            return
        changed = False
        for it in items:
            if isinstance(it, dict) and it.get("package") == package:
                if it.get("name") != real_label or it.get("real_label") != real_label:
                    it["name"] = real_label
                    it["real_label"] = real_label
                    changed = True
                break
        if changed:
            items.sort(key=lambda a: str(a.get("name", "")).lower())
            APPS_CACHE_PATH.write_text(json.dumps(items, indent=2), encoding="utf-8")
    except Exception:
        pass


def get_android_apps(force_refresh: bool = False) -> List[Dict[str, str]]:
    """Return all installed launchable Android apps (cached for fast App Drawer opening)."""
    # 1. If Touch Desktop Home APK bridge JSON exists with explicit labels, merge/prefer it
    bridge_apps = _read_bridge_json().get("apps")
    bridge_by_pkg: Dict[str, Dict[str, str]] = {}
    if isinstance(bridge_apps, list):
        for a in bridge_apps:
            if isinstance(a, dict) and a.get("package") and a.get("name"):
                bridge_by_pkg[a["package"]] = {
                    "name": str(a["name"]),
                    "package": str(a["package"]),
                    "activity": str(a.get("activity", "")),
                }

    # 2. Fast disk cache for PackageManager query
    if not force_refresh and APPS_CACHE_PATH.is_file():
        try:
            age = time.time() - APPS_CACHE_PATH.stat().st_mtime
            if age < APPS_CACHE_TTL_SEC:
                cached = json.loads(APPS_CACHE_PATH.read_text(encoding="utf-8"))
                if isinstance(cached, list) and len(cached) > 0:
                    return cached
        except Exception:
            pass

    discovered = _discover_installed_android_apps()
    if discovered:
        merged = []
        seen = set()
        for app in discovered:
            pkg = app["package"]
            if pkg in bridge_by_pkg:
                b = bridge_by_pkg[pkg]
                merged.append({
                    "name": b["name"] or app["name"],
                    "package": pkg,
                    "activity": b["activity"] or app["activity"],
                })
            else:
                merged.append(app)
            seen.add(pkg)
        for pkg, b in bridge_by_pkg.items():
            if pkg not in seen and pkg not in HIDDEN_PACKAGES:
                merged.append(b)
        merged.sort(key=lambda a: a["name"].lower())
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            APPS_CACHE_PATH.write_text(json.dumps(merged, indent=2), encoding="utf-8")
        except Exception:
            pass
        return merged

    if bridge_by_pkg:
        return sorted(bridge_by_pkg.values(), key=lambda a: a["name"].lower())
    return list(DEFAULT_ANDROID_APPS)


def get_quick_android_apps() -> List[Dict[str, str]]:
    """Return a curated row of top installed Android apps for 1-tap access on the Home Screen."""
    all_apps = get_android_apps()
    by_pkg = {a["package"]: a for a in all_apps}
    preferred_pkgs = [
        "com.samsung.android.dialer",
        "com.google.android.apps.messaging",
        "com.android.chrome",
        "com.google.android.youtube",
        "com.sec.android.app.camera",
        "com.android.settings",
    ]
    out = []
    for pkg in preferred_pkgs:
        if pkg in by_pkg:
            out.append(by_pkg[pkg])
    if len(out) < 5:
        for a in DEFAULT_ANDROID_APPS:
            if a["package"] not in {x["package"] for x in out}:
                out.append(a)
            if len(out) >= 5:
                break
    return out[:5]


def get_android_recents() -> List[Dict[str, str]]:
    seen = set()
    out: List[Dict[str, str]] = []
    data = _read_bridge_json()
    for r in data.get("recents", []):
        pkg = r.get("package", "")
        if pkg and pkg not in seen:
            seen.add(pkg)
            out.append({"name": r.get("name", pkg), "package": pkg, "activity": r.get("activity", "")})
    if LOCAL_RECENTS_PATH.is_file():
        try:
            loc = json.loads(LOCAL_RECENTS_PATH.read_text(encoding="utf-8"))
            if isinstance(loc, list):
                for r in loc:
                    pkg = r.get("package", "")
                    if pkg and pkg not in seen:
                        seen.add(pkg)
                        out.append({"name": r.get("name", pkg), "package": pkg, "activity": r.get("activity", "")})
        except Exception:
            pass
    return out[:10]


def _record_local_recent(name: str, package: str, activity: str = "") -> None:
    items = []
    if LOCAL_RECENTS_PATH.is_file():
        try:
            items = json.loads(LOCAL_RECENTS_PATH.read_text(encoding="utf-8"))
            if not isinstance(items, list):
                items = []
        except Exception:
            items = []
    items = [x for x in items if x.get("package") != package]
    items.insert(0, {"name": name, "package": package, "activity": activity, "ts": time.time()})
    try:
        LOCAL_RECENTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        LOCAL_RECENTS_PATH.write_text(json.dumps(items[:12], indent=2), encoding="utf-8")
    except Exception:
        pass


def _resolve_launcher_activity(package: str) -> str:
    rc, out = _run_on_android(
        [
            "cmd", "package", "resolve-activity", "--user", "0", "--brief",
            "-a", "android.intent.action.MAIN",
            "-c", "android.intent.category.LAUNCHER",
            package,
        ],
        timeout=3.0,
    )
    if rc == 0 and out:
        for line in reversed(out.splitlines()):
            s = line.strip()
            if "/" in s and " " not in s:
                return s.split("/", 1)[1].strip()
    return ""


def launch_android_app(package: str, name: str = "", activity: str = "") -> bool:
    """Launch an Android app reliably from Linux via arun + Termux's `am start`."""
    if not package:
        return False
    act = (activity or "").strip()
    if not act:
        # Look up cached activity first, then resolve live
        for a in get_android_apps():
            if a["package"] == package and a.get("activity"):
                act = a["activity"]
                break
        if not act:
            act = _resolve_launcher_activity(package)
    _record_local_recent(name or _prettify_package_name(package, act), package, act)

    am_bin = str(TERMUX_AM_BIN) if TERMUX_AM_BIN.exists() else "am"
    if act:
        comp = f"{package}/{act}" if "/" not in act else act
        am_args = [
            am_bin, "start", "--user", "0",
            "-a", "android.intent.action.MAIN",
            "-c", "android.intent.category.LAUNCHER",
            "-f", "0x10200000",
            "-n", comp,
        ]
    else:
        am_args = [
            am_bin, "start", "--user", "0",
            "-a", "android.intent.action.MAIN",
            "-c", "android.intent.category.LAUNCHER",
            "-f", "0x10200000",
            "-p", package,
        ]

    in_proot = os.path.exists("/etc/debian_version")
    arun = _find_arun() if in_proot else None
    cmd = ([arun] + am_args) if arun else am_args
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except Exception:
        return False


def _normalize_network_type(raw: str) -> str:
    """Extract active cellular network label (e.g. 'Unknown,LTE' -> 'LTE')."""
    parts = [p.strip() for p in (raw or "").split(",") if p.strip()]
    active = ""
    for p in parts:
        if p.lower() not in ("unknown", "none", ""):
            active = p
    if not active:
        return ""
    u = active.upper()
    mapping = {
        "LTE_CA": "LTE+",
        "LTE": "LTE",
        "NR": "5G",
        "NR_SA": "5G",
        "NR_NSA": "5G",
        "HSPAP": "H+",
        "HSPA+": "H+",
        "HSPA": "H",
        "HSDPA": "H",
        "UMTS": "3G",
        "EDGE": "E",
        "GPRS": "G",
        "IWLAN": "WiFi",
    }
    return mapping.get(u, u[:4])


def _parse_ril_signal_bars(raw: str, has_network: bool) -> Tuple[int, Optional[int]]:
    """Parse Samsung `ril.signal.param` (e.g. '255;255;255,255;255;27') into 0..4 signal bars."""
    vals: List[int] = []
    for slot in (raw or "").split(","):
        for tok in slot.split(";"):
            tok = tok.strip()
            if tok.lstrip("-").isdigit():
                v = int(tok)
                if 0 <= v < 99:
                    vals.append(v)
    if not vals:
        return (3 if has_network else 0), None
    sig = max(vals)
    if sig <= 0:
        bars = 0
    elif sig <= 7:
        bars = 1
    elif sig <= 15:
        bars = 2
    elif sig <= 23:
        bars = 3
    else:
        bars = 4
    return bars, sig


def get_android_status() -> Dict[str, Any]:
    """Fetch live Android battery %, charging state, LTE/5G signal bars, carrier, and Wi-Fi state."""
    status: Dict[str, Any] = {
        "battery_pct": -1,
        "charging": False,
        "net_type": "",
        "signal_bars": 0,
        "signal_raw": None,
        "carrier": "",
        "wifi_connected": False,
        "wifi_bars": 0,
    }
    # Single shell invocation over arun keeps overhead tiny (~150-300ms total)
    script = (
        'printf "NET=%s\\n" "$(getprop gsm.network.type)";'
        'printf "OP=%s\\n" "$(getprop gsm.operator.alpha)";'
        'printf "SIM=%s\\n" "$(getprop gsm.sim.state)";'
        'printf "SIG=%s\\n" "$(getprop ril.signal.param)";'
        'printf "BAT_BEGIN\\n";'
        'termux-battery-status 2>/dev/null || true;'
        'printf "\\nBAT_END\\n";'
        'printf "WIFI_BEGIN\\n";'
        'termux-wifi-connectioninfo 2>/dev/null || true;'
        'printf "\\nWIFI_END\\n"'
    )
    rc, out = _run_on_android(["sh", "-c", script], timeout=4.5)
    if rc != 0 and not out:
        return status

    net_raw = ""
    op_raw = ""
    sig_raw = ""
    for line in out.splitlines():
        if line.startswith("NET="):
            net_raw = line[4:]
        elif line.startswith("OP="):
            op_raw = line[3:]
        elif line.startswith("SIG="):
            sig_raw = line[4:]

    net_type = _normalize_network_type(net_raw)
    carriers = [c.strip() for c in op_raw.split(",") if c.strip()]
    carrier = carriers[-1] if carriers else ""
    bars, raw_sig = _parse_ril_signal_bars(sig_raw, bool(net_type))
    status["net_type"] = net_type
    status["carrier"] = carrier
    status["signal_bars"] = bars
    status["signal_raw"] = raw_sig

    # Parse battery JSON
    m_bat = re.search(r"BAT_BEGIN\s*(\{.*?\})\s*BAT_END", out, re.S)
    if m_bat:
        try:
            b = json.loads(m_bat.group(1))
            pct = int(b.get("percentage", b.get("level", -1)))
            if 0 <= pct <= 100:
                status["battery_pct"] = pct
            st = str(b.get("status", "")).upper()
            pl = str(b.get("plugged", "")).upper()
            status["charging"] = (st == "CHARGING") or (pl not in ("", "UNPLUGGED", "NONE"))
        except Exception:
            pass

    # Parse Wi-Fi JSON
    m_wifi = re.search(r"WIFI_BEGIN\s*(\{.*?\})\s*WIFI_END", out, re.S)
    if m_wifi:
        try:
            w = json.loads(m_wifi.group(1))
            rssi = int(w.get("rssi", -127))
            sup = str(w.get("supplicant_state", "")).upper()
            ip = str(w.get("ip", ""))
            if sup == "COMPLETED" and rssi > -120 and ip and ip != "0.0.0.0":
                status["wifi_connected"] = True
                if rssi >= -55:
                    status["wifi_bars"] = 4
                elif rssi >= -67:
                    status["wifi_bars"] = 3
                elif rssi >= -78:
                    status["wifi_bars"] = 2
                else:
                    status["wifi_bars"] = 1
        except Exception:
            pass

    return status
