#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
DATA_DIR="$HOME/.local/share/touch-desktop"
BIN_DIR="$HOME/.local/bin"
CFG_DIR="$HOME/.config/touch-desktop"
BACKUP_DIR="$CFG_DIR/backup-initial"

echo "[*] Backing up existing XFCE4 / GTK configs..."
mkdir -p "$BACKUP_DIR" "$DATA_DIR" "$BIN_DIR" "$HOME/.config/autostart" "$HOME/.local/share/applications"
if [ ! -d "$BACKUP_DIR/xfce-perchannel-xml" ] && [ -d "$HOME/.config/xfce4/xfconf/xfce-perchannel-xml" ]; then
  cp -a "$HOME/.config/xfce4/xfconf/xfce-perchannel-xml" "$BACKUP_DIR/" || true
  cp -a "$HOME/.config/gtk-3.0" "$BACKUP_DIR/" 2>/dev/null || true
  cp -a "$HOME/.Xresources" "$BACKUP_DIR/" 2>/dev/null || true
fi

echo "[*] Installing Touch Desktop core modules..."
cp "$REPO_DIR"/src/*.py "$DATA_DIR/"
chmod +x "$DATA_DIR"/*.py

echo "[*] Installing CLI launchers..."
cp "$REPO_DIR"/bin/touch-* "$BIN_DIR/"
chmod +x "$BIN_DIR"/touch-*

cat > "$HOME/.config/autostart/touch-desktop-boot.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Touch Desktop Boot
Comment=Start Touch Desktop Android Shell, Linux Touch Keyboard, and DPI Sync
Exec=$BIN_DIR/touch-boot
OnlyShowIn=XFCE;
X-GNOME-Autostart-enabled=true
EOF

if [ "${TOUCH_DESKTOP_SKIP_APPLY:-0}" != "1" ] && [ "${1:-}" != "--no-apply" ]; then
  echo "[*] Applying normalized Comfortable (Phone) profile..."
  "$BIN_DIR/touch-desktop-apply" comfortable --panels || true
else
  echo "[*] Skipping live desktop apply (--no-apply / TOUCH_DESKTOP_SKIP_APPLY=1)."
fi
echo "[✓] Termux Touch Desktop installed! Run 'touch-settings' or 'tx11start'."
