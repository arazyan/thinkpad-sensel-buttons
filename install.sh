#!/usr/bin/env bash
# Deploy tp-scroll-bridge on the ThinkPad X1C Gen 12 (idempotent).
#   sudo ./install.sh
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
[ "$(id -u)" = 0 ] || { echo "run as root:  sudo ./install.sh" >&2; exit 1; }

install -Dm755 "$SRC/tp-scroll-bridge.py" /opt/tp-scroll-bridge/tp-scroll-bridge.py
install -Dm644 "$SRC/local-overrides.quirks" /etc/libinput/local-overrides.quirks
install -Dm644 "$SRC/tp-scroll-bridge.service" /etc/systemd/system/tp-scroll-bridge.service
systemctl daemon-reload
systemctl enable --now tp-scroll-bridge

cat <<'EOF'

Deployed. Read before testing:
  * The libinput quirk is read at libinput-context START: after installing
    or changing the quirk, RESTART KWIN or re-login. Stale-quirk symptom:
    pad clicks double (bridge + clickMethod-areas both fire).
  * Pad tap-to-click must stay OFF (kcminputrc.snippet).
  * Verify: systemctl is-active tp-scroll-bridge
    Then: middle (bottom bar OR dotted row) + stick = scroll;
          quick middle tap = paste; L/R = clicks.
  * Map debug: sudo systemctl set-environment TPSB_DEBUG=1
               sudo systemctl restart tp-scroll-bridge
               journalctl -u tp-scroll-bridge -f
               sudo systemctl unset-environment TPSB_DEBUG
               sudo systemctl restart tp-scroll-bridge
EOF
