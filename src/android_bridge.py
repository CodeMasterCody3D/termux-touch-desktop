#!/usr/bin/env python3
"""
Android <-> Linux Apps & Recents Bridge (android_bridge.py)

Reads Android installed apps & Android Recent Apps exported by the
Touch Desktop Home Launcher APK (/sdcard/Download/touch-desktop-android-bridge.json),
merges with a customizable default Android favorites list, and launches
Android apps directly from Linux via Termux's `termux-am`.
"""

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Dict, List

TERMUX_AM = Path("/data/data/com.termux/files/usr/bin/termux-am")
BRIDGE_JSON_CANDIDATES = [
    Path("/sdcard/Download/touch-desktop-android-bridge.json"),
    Path("/storage/emulated/0/Download/touch-desktop-android-bridge.json"),
    Path.home() / "Downloads" / "touch-desktop-android-bridge.json",
]
LOCAL_RECENTS_PATH = Path.home() / ".cache" / "touch-desktop" / "android_recents_local.json"

DEFAULT_ANDROID_APPS: List[Dict[str, str]] = [
    {"name": "Android Settings", "package": "com.android.settings", "activity": ""},
    {"name": "Termux", "package": "com.termux", "activity": "com.termux.app.TermuxActivity"},
    {"name": "Chrome", "package": "com.android.chrome", "activity": ""},
    {"name": "YouTube", "package": "com.google.android.youtube", "activity": ""},
    {"name": "Files (Android)", "package": "com.google.android.documentsui", "activity": ""},
    {"name": "Camera", "package": "com.sec.android.app.camera", "activity": ""},
    {"name": "Gallery", "package": "com.sec.android.gallery3d", "activity": ""},
    {"name": "Play Store", "package": "com.android.vending", "activity": ""},
]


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


def get_android_apps() -> List[Dict[str, str]]:
    data = _read_bridge_json()
    apps = data.get("apps")
    if isinstance(apps, list) and apps:
        return sorted(
            [a for a in apps if isinstance(a, dict) and a.get("name") and a.get("package")],
            key=lambda a: a["name"].lower(),
        )
    return list(DEFAULT_ANDROID_APPS)


def get_android_recents() -> List[Dict[str, str]]:
    seen = set()
    out: List[Dict[str, str]] = []
    # 1. Live Android recents exported by Touch Desktop Home APK
    data = _read_bridge_json()
    for r in data.get("recents", []):
        pkg = r.get("package", "")
        if pkg and pkg not in seen:
            seen.add(pkg)
            out.append({"name": r.get("name", pkg), "package": pkg, "activity": r.get("activity", "")})
    # 2. Locally launched Android apps from Linux Touch Shell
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


def launch_android_app(package: str, name: str = "", activity: str = "") -> bool:
    """Launch an Android app cleanly from Linux via termux-am."""
    if not package:
        return False
    _record_local_recent(name or package, package, activity)
    am_bin = str(TERMUX_AM) if TERMUX_AM.exists() else "am"
    if activity:
        comp = f"{package}/{activity}" if "/" not in activity else activity
        cmd = [am_bin, "start", "--user", "0", "-n", comp]
    else:
        cmd = [am_bin, "start", "--user", "0", "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER", "-p", package]
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except Exception:
        return False
