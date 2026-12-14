#!/usr/bin/env bash
# Full rollback of tp-scroll-bridge.
#   sudo ./uninstall.sh
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run as root:  sudo ./uninstall.sh" >&2; exit 1; }

systemctl disable --now tp-scroll-bridge 2>/dev/null || true
rm -f /etc/systemd/system/tp-scroll-bridge.service \
      /opt/tp-scroll-bridge/tp-scroll-bridge.py \
      /etc/libinput/local-overrides.quirks
rmdir /opt/tp-scroll-bridge 2>/dev/null || true
systemctl daemon-reload

cat <<'EOF'

Removed. Two follow-ups (or the pad is half-broken):
  1. RESTART KWIN or re-login — the BTN_LEFT strip quirk lingers in the
     running libinput context otherwise.
  2. Re-enable pad tap if you want it:
     System Settings -> Touchpad -> Tap to click
     (or delete TapToClick=false from ~/.config/kcminputrc, then re-login).
  DANGER of half-removal: daemon without quirk = double clicks;
  quirk without daemon = pad surface clicks dead. Remove BOTH at once.
EOF
