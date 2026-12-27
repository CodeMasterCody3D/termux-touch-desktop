# Touch Desktop Android Home Launcher (APK)

Lightweight zero-dependency Android Home Launcher (`CATEGORY_HOME`) that turns **Termux:X11 Touch Desktop** into your Android home screen and bridges **Android installed apps & Android Recent Apps** into Linux's `android_shell.py`.

## How It Works
1. Pressing the Android **Home** button immediately focuses `com.termux.x11/com.termux.x11.MainActivity` (or starts `tx11start` via Termux `RUN_COMMAND` if not running).
2. Exports installed Android launcher apps + recent Android apps (`UsageStatsManager`) to `/sdcard/Download/touch-desktop-android-bridge.json`, which `android_bridge.py` reads live inside Linux's Home Launcher and Recent Apps carousel.

## Build & Install (on a laptop with Android SDK / Gradle)
```bash
./gradlew assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```
Then on Android:
1. **Settings → Apps → Default apps → Home app → Touch Desktop Home**
2. Optional (for live Android Recents): **Settings → Special app access → Usage data access → Touch Desktop Home → Allow**
3. Optional (for auto-starting `tx11start`): Enable `allow-external-apps = true` in `~/.termux/termux.properties`.
