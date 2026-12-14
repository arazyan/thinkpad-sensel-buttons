#!/usr/bin/env bash
# Snapshot the live tp-scroll-bridge zone config into ~/Documents/Backups/.
#   ./backup-config.sh
# Keeps a timestamped copy per run + a stable `zones.json` (always newest).
set -euo pipefail
SRC=/etc/tp-scroll-bridge/zones.json
DEST="$HOME/Documents/Backups/tp-scroll-bridge"
[ -f "$SRC" ] || { echo "no live config at $SRC (daemon never hot-loaded one?)" >&2; exit 1; }
python3 -c "import json;json.load(open('$SRC'))"   # refuse to back up garbage
mkdir -p "$DEST"
install -m644 "$SRC" "$DEST/zones.json"
cp "$SRC" "$DEST/zones-$(date +%Y%m%d-%H%M%S).json"
ls -l "$DEST"
echo "restored by:  sudo cp $DEST/zones.json $SRC   (daemon hot-reloads in ~0.5s)"
