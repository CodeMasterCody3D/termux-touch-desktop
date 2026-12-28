# Termux Touch Desktop — Full Build Log & End-to-End Tutorial Notes

> Living log of every component, Linux/Termux command, and Android OS step built so anyone already running `sabamdarif/termux-desktop` (Debian PRoot) can reproduce this full Android-style Linux Touch Desktop + standalone Linux Touch Keyboard (or install it with a 1-command installer).
>
> *Marked for a complete final audit of all earlier setup commands & files at the end of the build.*

---

## 1. Repositories & Architecture

1. **Full Touch Desktop Shell**: `https://github.com/CodeMasterCody3D/termux-touch-desktop`
2. **Standalone Linux Touch Keyboard**: `https://github.com/CodeMasterCody3D/linux-touch-keyboard`

### Environment Split (Important for Every Step!)
- **Android OS**: Runs Termux, Termux:X11 (`com.termux.x11`), Termux:API (`com.termux.api`), and `TouchDesktopHome.apk` (`dev.touchdesktop.launcher`).
- **Termux Host (`/data/data/com.termux/files/usr`)**: Runs `termux-x11`, `xfce4-session`, `xfwm4`, `xfce4-panel`, `am`, `termux-vibrate`, `termux-speech-to-text`, `termux-battery-status`, and `tx11start` / `pdrun`. Uses `$TMPDIR` (`/data/data/com.termux/files/usr/tmp`).
- **Debian 13 (trixie) PRoot (`/home/cody` → binds `/data/data/com.termux/files/home`)**: Runs PyQt6 Touch Desktop daemons (`android_shell.py`, `touch_keyboard.py`, `touch_scroll_shim.py`, `control_center.py`, `keyboard_settings.py`, `engine.py`, `android_bridge.py`, `apk_icon_extractor.py`). Bridges back out to Termux Host via `arun`.

---

## 2. Manual Android OS Steps Required

1. **Install Prerequisites on Android**:
   - **Termux** + **Termux:X11** + **Termux:API** (all from F-Droid / GitHub releases with matching signing keys).
2. **Allow Background Activity Launch (so Linux can open Android apps & vibration over Termux:X11)**:
   - Android **Settings → Apps → Termux → Appear on top → ON**
   - Android **Settings → Apps → Termux → Battery → Unrestricted**
   - Android **Settings → Apps → Termux:X11 → Battery → Unrestricted**
3. **Termux:X11 Recommended Settings**:
   - **Keyboard → Enforce char based input → OFF** (keeps Android keyboard autocorrect & suggestions working).
   - *(Optional)* **Settings → Accessibility → Installed apps → Termux:X11 → ON** (lets Termux:X11 intercept `Alt+Tab` / `Alt+F4` / `Meta` shortcuts without needing ADB).
4. **Set Termux:X11 as Your Android Home Launcher + Instant Keyboard/Taptic Bridge (Zero Root!)**:
   - Install `TouchDesktopHome-v1.1.apk` (`/sdcard/Download/TouchDesktopHome-v1.1.apk`, 17 KB, v2+v3 signed, built from `android-launcher/`).
   - Android **Settings → Apps → Choose default apps → Home app → Touch Desktop Home**.
   - Enable **Touch Desktop Keyboard & Taptic Bridge** (`TouchDesktopBridgeService`, localhost UDP `127.0.0.1:47291` — `"K"` opens Android keyboard via `GLOBAL_ACTION_BACK`, `"V"` fires native `VibrationEffect.EFFECT_TICK` taptic feedback) and optional **Usage data access**:
     - **Via Wireless ADB (1-shot, works permanently even after leaving Wi-Fi)**:
       ```bash
       adb connect <PHONE_IP>:<PORT>
       adb shell pm grant com.termux.x11 android.permission.WRITE_SECURE_SETTINGS
       adb shell appops set dev.touchdesktop.launcher ACCESS_RESTRICTED_SETTINGS allow
       adb shell appops set dev.touchdesktop.launcher GET_USAGE_STATS allow
       # Append dev.touchdesktop.launcher/dev.touchdesktop.launcher.TouchDesktopBridgeService to enabled_accessibility_services
       ```
     - **Or manually in Android Settings**: **Apps → Touch Desktop Home → ⋮ → Allow restricted settings**, then **Accessibility → Installed apps → Touch Desktop Keyboard & Taptic Bridge → ON**, and **Special access → Usage data access → Touch Desktop Home → Allow**.

---

## 3. Termux Host Commands (Run Outside PRoot)

- **Packages installed in Termux** (for APK building, Android bridge, vibration, speech-to-text):
  ```bash
  pkg install -y termux-api aapt d8 apksigner openjdk-17
  ```
- **Boot & GPU Integration**:
  - Updated `$PREFIX/bin/tx11start` and `$PREFIX/bin/pdrun` with Freedreno Turnip/Zink OpenGL 4.6 + `WEBKIT_DISABLE_DMABUF_RENDERER=1` exports (verified with OrcaSlicer) and auto-launch of `~/.local/bin/touch-boot`.
  - Enable external apps in `~/.termux/termux.properties`:
    ```ini
    allow-external-apps = true
    ```
- **Native Android App Launch Pattern** (verified working from PRoot via `arun`):
  ```bash
  arun /data/data/com.termux/files/usr/bin/am start --user 0 -n '<package>/<activity>'
  ```
- **Zero-ADB Android Soft Keyboard Broadcast**:
  ```bash
  arun /data/data/com.termux/files/usr/bin/am broadcast -p com.termux.x11 -a com.termux.x11.ACTION_CUSTOM --es what "toggle soft keyboard"
  ```
- **On-Device APK Build Pipeline** (`android-launcher/` → `TouchDesktopHome.apk`, 13 KB, v2+v3 signed):
  - Uses `aapt package`, `javac --release 11`, `d8 --min-api 26`, `aapt add`, `keytool`, and `apksigner sign` against `android-34.jar`.

---

## 4. Linux (Debian PRoot) Components Installed

- **Normalization & Theme Engine**: `engine.py`, `theme_gen.py`
  - Unified DPI/font/icon scaling (`156 DPI / 11pt` baseline, `GDK_DPI_SCALE=1`, `breeze-dark` icons, dynamic `TouchDark`/`TouchLight` XFWM4 themes).
  - Phone Mode vs Desktop Mode toggle (`panel-1` length `74%` in Phone Mode so Clipboard/Sound/Notifications never hide under LTE/Battery; `100%` in Desktop Mode).
- **Android-Style Phone Shell**: `android_shell.py`, `android_bridge.py`, `apk_icon_extractor.py`
  - Permanent desktop-layer One UI Home Screen (never exposes bare XFCE desktop in Phone Mode) with Android-sized `60×60` icons, Swipe-Up Anywhere App Drawer, Unified Linux+Android search, and `228+` extracted real Android APK squircle icons.
  - Persistent top-right `LTE / Signal + Battery` status cluster docked seamlessly in the right `26%` of the top bar.
  - Bottom 3-Button Android Nav Bar (`▢` Recents | `○` Home | `◁` Back [closes keyboard first] | `⌨` Keyboard) + immersive fullscreen video swipe-up reveal.
  - 1-finger swipeable Recents carousel, orientation-aware Split-Screen, Floating App Bubbles with resizable glowing border, atomic EWMH `_NET_WM_STATE` maximize enforcement, and universal 520ms long-press `[Copy | Paste | Cut | Select All]` pill (excluding keyboard bounds).
- **Standalone Linux Touch Keyboard**: `touch_keyboard.py`, `swype_engine.py`, `keyboard_settings.py`, `ime_hook.py`
  - In-process `libXtst` (`XTestFakeKeyEvent`) sub-ms typing + `8ms` modifier settle for `Shift+Return` newlines + 320ms long-press `↵` newline.
  - Context-aware Swype glide-typing + adaptive next-word learning, 5-row Hacker's Keyboard, categorized Emoji picker, Spacebar cursor swipe, continuous buffered Mic (`termux-speech-to-text` with warmup indicator), zero-lag coalescing taptic vibration (`termux-vibrate -f -d 18`), and zero-ADB Android Keyboard mode toggle.
- **Universal Non-Qt Scroll Shim**: `touch_scroll_shim.py` (1-finger drag-to-wheel for GTK/Electron/X11 apps).
- **Settings GUIs**: `control_center.py` (`touch-settings`) and `keyboard_settings.py` (`touch-keyboard-settings`, opens instantly maximized in Phone Mode).
- **Crash-Recovery Watchdog**: `touch-watchdog` (runs on Termux host via `touch-boot`; retries crashed services max 5 times, 3s apart, resets after 30s healthy, notifies via `termux-notification` if exhausted).
- **Programmatic Regression Auditor**: `regression-auditor` (`scan` / `snapshot` / `verify` AST + reverse call-graph tracer) + Pi Harness auto-hook `regression-auditor-hook.mjs`.

---

## 5. Pending Final Audit Checklist
- [ ] Audit all earlier Debian `apt` packages installed (`python3-pyqt6`, `python3-pil`, `xdotool`, `x11-utils`, `wmctrl`, `libxtst6`, `libxfixes3`, `breeze-icon-theme`, etc.) and verify 1-command `install.sh` installs every dependency cleanly from a fresh `sabamdarif/termux-desktop` Debian PRoot.
- [ ] Include `arun` setup + `TouchDesktopHome.apk` build/install step in the 1-command installer & tutorial.
- [ ] Audit & document all `tx11start` / `pdrun` patches cleanly as an automated patch script.
