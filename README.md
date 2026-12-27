# Termux Touch Desktop

An **Android-style Touch Desktop Shell + Unified DPI/Icon/Theme Control Center + Linux Touch Keyboard** for Termux:X11 + PRoot Linux (phones, tablets, and rooted bare-metal Android setups).

## Features
- **Unified DPI, Icon, Font & Chrome Normalization (`engine.py` + `theme_gen.py`)**: One Control Center (`touch-settings`) syncs XFCE4, GTK3/GTK4, `~/.Xresources`, custom scalable `TouchDark`/`TouchLight` XFWM4 titlebars, wide touch scrollbars, and PRoot Qt/GTK scaling (`env.sh`).
- **Android-Style Phone Shell (`android_shell.py`)**:
  - Bottom 3-Button Nav Bar (`▢` Recents | `○` Home | `◁` Smart Back | `⌨` Keyboard) with fullscreen video immersive auto-hide + bottom-edge swipe-up reveal.
  - 4-column Android Home Launcher with search & favorites dock.
  - 1-finger swipeable Android Recents carousel (1 centered card + side slivers, persistent disk previews, swipe-up close confirmation).
  - **Per-App Fullscreen Mode** (preserves in-app popups via `WM_TRANSIENT_FOR`) + top-bar **Combine Spaces** freeform toggle + **Direct Touch ↔ Trackpad** toggle.
  - **Android Split-Screen** with 1-finger draggable divider bar.
  - **Android Floating Apps** with glowing resizable border, top-middle drag handle, and minimizable draggable Floating Bubble icon.
  - **Universal 520ms Long-Press** floating `[Copy | Paste | Cut | Select All]` pill.
- **1-Tap Phone Mode ↔ Desktop Mode** & **Linux Keyboard ↔ Android Keyboard** switching.
- **Built-in Swype + Hacker's Touch Keyboard** (`touch_keyboard.py` + `swype_engine.py`).

## Quick Install
```bash
./install.sh
```
Original XFCE4/GTK configs are automatically backed up to `~/.config/touch-desktop/backup-initial` before any changes are applied.
