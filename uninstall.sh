#!/usr/bin/env bash
set -euo pipefail

echo "[*] Stopping Touch Desktop services..."
pkill -f "[a]ndroid_shell.py" 2>/dev/null || true
pkill -f "[t]ouch_keyboard.py" 2>/dev/null || true
pkill -f "[i]me_hook.py" 2>/dev/null || true

# Restore original XFCE4 backup if present
if [ -f "$HOME/.local/share/touch-desktop/engine.py" ]; then
  python3 -c 'import sys; from pathlib import Path; sys.path.insert(0, str(Path.home()/".local/share/touch-desktop")); import engine; print(engine.restore_backup())' || true
fi

rm -rf "$HOME/.local/share/touch-desktop"
rm -f "$HOME/.local/bin"/touch-{boot,shell,keyboard,settings,mode,input-toggle,spaces-toggle,desktop-apply}
rm -f "$HOME/.config/autostart/touch-desktop-boot.desktop"
rm -f "$HOME/.local/share/applications/touch-settings.desktop"

echo "[✓] Termux Touch Desktop uninstalled and original XFCE backup restored."
