# tp-scroll-bridge — TrackPoint middle-button scroll for ThinkPad X1 Carbon Gen 12

Make **hold-middle + push stick = smooth scroll** work on Linux, including the
laptop's dotted upper TrackPoint button row, and let you tune every button
zone by eye in a web UI — no code edits, no reboots.

Tested: CachyOS, KDE Plasma 6 Wayland, libinput 1.32, kernel 7.3. Python 3
stdlib only, no dependencies.

---

## TL;DR (this machine)

```bash
cd ~/Git/Projects/tp-scroll-bridge
sudo systemctl is-active tp-scroll-bridge     # should say "active"
sudo ./zones-ui.py                            # http://127.0.0.1:8123 — tune zones
./backup-config.sh                            # snapshot good config to ~/Documents/Backups
```

Current working config (Fed, 2026-12-14): top band 20.5%, dotted X zones
0.32/0.68, bottom row OFF (`bottom: false`) — also in
`~/Documents/Backups/tp-scroll-bridge/zones.json`.

---

## 1. What it does and why

Measured on this machine with raw evdev captures (`cap-input.py`):

* Stick motion arrives on `TPPS/2 Elan TrackPoint` (REL_X/Y only — the
  buttons it declares NEVER fire).
* Every physical click — bottom pad-edge bar AND the dotted row above the
  pad — arrives on the Sensel forcepad node (`SNSL0028:00 2C2F:0028
  Touchpad`) as a multitouch contact plus a raw `BTN_LEFT` pulse:
  * bottom edge presses: contact in the BOTTOM strip (Y ≈ 2040/2112),
  * dotted row presses: contact in the TOP strip (Y 3–8%), X ≈ 19–25% /
    50–53% / 85–90% for L/M/R. The firmware force-click pulse follows
    `BTN_TOUCH` within ~0.4 s; a light surface touch pulses ~1 s or later.
* libinput `clickMethod-areas` turns the bottom-center contact into
  `BTN_MIDDLE` **on the pad node**. Press and motion are on different
  devices, and libinput's pointing-stick on-button scrolling pairs them
  per-device only → plain middle click → clipboard paste, no scroll.

The fix is a root daemon + one libinput quirk:

1. **Daemon** (`tp-scroll-bridge.py`) grabs the stick node (`EVIOCGRAB`)
   and re-emits motion through a uinput clone named `TrackPoint Bridge`
   with `INPUT_PROP_POINTING_STICK`. libinput hotplugs the clone and arms
   on-button scrolling (BTN_MIDDLE) natively — zero latency, and all the
   classic arbitration comes free: hold = scroll, quick tap = click
   (paste), left + stick = drag.
2. The daemon passively reads the pad node and mirrors presses onto the
   clone by zone (see §4 for the zone model and its live config).
3. **Quirk** (`local-overrides.quirks`) strips the raw `BTN_LEFT` from
   the pad node (`AttrEventCode=-BTN_LEFT`) so libinput stops
   synthesizing buttons from physical presses; tap and two-finger scroll
   are pure-touch and keep working.
4. Pad **tap-to-click must be OFF** while the bridge runs, else every
   physical click doubles (`kcminputrc.snippet`).

---

## 2. Files

| file | role | installs to |
|---|---|---|
| `tp-scroll-bridge.py` | the daemon | `/opt/tp-scroll-bridge/tp-scroll-bridge.py` |
| `tp-scroll-bridge.service` | systemd unit (`Restart=always`) | `/etc/systemd/system/` |
| `local-overrides.quirks` | libinput BTN_LEFT strip | `/etc/libinput/` |
| `kcminputrc.snippet` | required tap-to-click off | merge into `~/.config/kcminputrc` (user!) |
| `zones-ui.py` | visual zone editor (web) | run ad hoc: `sudo ./zones-ui.py` |
| `cap-input.py` | raw-input calibration capture | run ad hoc: `sudo ./cap-input.py` |
| `install.sh` / `uninstall.sh` | deploy / full rollback | — |
| `backup-config.sh` | config snapshot | → `~/Documents/Backups/tp-scroll-bridge/` |

Runtime state (not in the repo):

* `/etc/tp-scroll-bridge/zones.json` — **live zone config** (hot-reloaded)
* `/run/tp-scroll-bridge/last.json` — last classified press (UI feedback)

---

## 3. Install from scratch

```bash
git clone <this repo> && cd tp-scroll-bridge
sudo ./install.sh
```

What install.sh does: copies daemon → `/opt/tp-scroll-bridge/`, quirk →
`/etc/libinput/local-overrides.quirks`, unit → systemd, then
`systemctl enable --now tp-scroll-bridge`.

**Then two manual steps:**

1. **KWin restart / re-login** — libinput reads the quirk only at context
   start. Without this you get double clicks (bridge + libinput areas).
2. **Tap off** — append `kcminputrc.snippet` to `~/.config/kcminputrc`
   (or System Settings → Touchpad → tap off), then re-login.

Verify after:

```bash
systemctl is-active tp-scroll-bridge          # active
# functional: middle tap = paste; hold middle + stick = scroll;
# L/R both rows = clicks; pad two-finger scroll unaffected.
```

---

## 4. Button zones — model & manual config

The pad sensor is a rectangle `X 0..3648, Y 0..2112`. The daemon classifies
each physical press (`BTN_TOUCH` + `BTN_LEFT` pulse) by contact position:

```
Y=0    +--------------------------------+
       |   DOTTED ROW  (top strip)      |  Y <= y_dots*Ymax
       |   L | <-x_top_lo..x_top_hi-> | R|  → zone_top() = L / M / R
Y=y_dots+--------------------------------+
       |                                |
       |      plain pad surface         |  → plain LMB
       |                                |
Y=y_strip+-------------------------------+
       |   BOTTOM EDGE BAR              |  Y >= y_strip*Ymax
       |   L | <-x_mid_lo..x_mid_hi-> | R|  → zone_bottom() = L / M / R
Y=Ymax +--------------------------------+
```

Two extra rules:

* A top-strip press counts as the dotted row only if the `BTN_LEFT`
  pulse arrives within `dots_window` seconds of `BTN_TOUCH` down
  (firmware force-click). Later pulse = a light surface touch you pressed
  hard → plain LMB. Raise `dots_window` if fast dotted taps misfire as
  surface; lower it if pad-top edge touches steal your clicks.
* `bottom: false` disables the bottom row entirely: bottom-edge presses
  mirror as plain LMB instead of L/M/R (dotted row is then the only
  mouse-button row).

Live config file — `/etc/tp-scroll-bridge/zones.json`:

```json
{
 "y_strip": 0.85,      // bottom band starts at 85% of pad height
 "y_dots": 0.205,      // top band ends at 20.5%  (bigger = easier dotted presses)
 "x_mid_lo": 0.375,    // bottom  M zone: 37.5%..62.5% of width
 "x_mid_hi": 0.625,
 "x_top_lo": 0.32,     // dotted  M zone: 32%..68%  (wider than libinput default)
 "x_top_hi": 0.68,
 "dots_window": 0.45,  // seconds, force-pulse window for dotted classification
 "bottom": false       // false = bottom edge row off (plain LMB)
}
```

**Edit by hand** (constraints: `0 < x_top_lo < x_top_hi < 1`, same for
`x_mid_*`, `0 < y_dots < y_strip < 1`, `0 < dots_window <= 2`):

```bash
sudo nano /etc/tp-scroll-bridge/zones.json
# daemon notices mtime within ~0.5s, NO restart needed:
journalctl -u tp-scroll-bridge -n 1        # expect: "zones loaded: {...}"
```

Invalid JSON or out-of-range values are rejected by the daemon with a
warning (`journalctl -u tp-scroll-bridge`); it keeps the previously
loaded values. Compiled defaults (top 16%, dotted 32/68, bottom on) are
used only at daemon start when no config file exists yet.

---

## 5. Visual editor (web UI)

```bash
sudo ~/Git/Projects/tp-scroll-bridge/zones-ui.py
# zones editor at http://127.0.0.1:8123/
```

Open `http://127.0.0.1:8123/` in a browser. Options: `--port N`
(default 8123), `--no-browser`. Stop with Ctrl-C; the daemon keeps
running, config keeps whatever you last Saved.

In the page:

* **Blue band (top)** = dotted row zones; drag the two vertical dashed
  borders to resize L/M/R, drag the horizontal border for band height
  (`y_dots`).
* **Orange band (bottom)** = edge bar zones (same idea).
* **Checkbox "bottom row L/M/R"** = the `bottom` toggle; off → band
  dims and bottom presses become plain LMB.
* **Save & apply** writes `/etc/tp-scroll-bridge/zones.json`; the daemon
  hot-reloads in ~0.5 s. **Reset defaults** only loads defaults into the
  editor — Save to apply.
* **Live feedback:** while the page is open, every REAL press on the pad
  flashes the zone the daemon classified it into (green). Red dot = your
  touch landed outside any active band, with a readout like
  `press MMB (dotted-bar) at 51%,4%`. Tune → press → watch, repeat.

Tuning loop for "middle button zone is too tight": widen `x_top` borders
until every real middle press flashes green, then Save + backup.

---

## 6. Calibration capture (when positions don't match)

After a kernel/firmware update, or on a different X1C12, the touch bands
may move. `cap-input.py` shows exactly what the hardware reports:

```bash
sudo ~/Git/Projects/tp-scroll-bridge/cap-input.py
```

Phased countdown: W warmup → L / M / R dotted row (4 slow presses each,
~1 s hold, ~2 s apart) → C pad-top control touch. Every touch/button is
echoed with `X%`/`Y%` — read off the bands, then set `y_dots`,
`x_top_*` accordingly (§4 or the UI).

**Important:** one button per phase and spaced presses. Pressing all
three inside one phase makes contacts unattributable (this once produced
a false "the dotted row is dead in firmware").

---

## 7. Debug & diagnose

```bash
# classify every press live:
sudo systemctl set-environment TPSB_DEBUG=1
sudo systemctl restart tp-scroll-bridge
journalctl -u tp-scroll-bridge -f
#   DBG press 272 (dotted-bar) at 20%,4%     <- 272/273/274 = L/R/M
sudo systemctl unset-environment TPSB_DEBUG
sudo systemctl restart tp-scroll-bridge
```

Symptoms → cause:

| symptom | check / fix |
|---|---|
| middle click pastes, no scroll | daemon dead? `systemctl status tp-scroll-bridge`; `io error` in journal = it self-restarted, retest |
| every click doubles | daemon restarted but quirk gone (`/etc/libinput/local-overrides.quirks` missing, or KWin not restarted since install) |
| pad surface clicks dead | quirk active but daemon dead — restart daemon (they're a pair) |
| dotted press → `press ... (surface)` in DBG | press firmer (need the force pulse), or raise `dots_window` (≤0.6); also confirm `y_dots` covers your press Y |
| top-edge pad touch steals L/M/R | lower `y_dots` or `dots_window` |
| dotted M presses land as L/R | widen `x_top_lo`/`x_top_hi` (watch the UI flash) |
| zones.json edits do nothing | journalctl must show `zones loaded:` — if not, file is invalid (warn logged) or you edited the wrong path |
| stick frozen >1 s | daemon crash-looping: `journalctl -u tp-scroll-bridge -n 30` |

---

## 8. Backup / restore

```bash
./backup-config.sh     # snapshot live config
# → ~/Documents/Backups/tp-scroll-bridge/zones.json (latest) + zones-YYYYMMDD-HHMMSS.json
sudo cp ~/Documents/Backups/tp-scroll-bridge/zones.json /etc/tp-scroll-bridge/zones.json
# hot-reloads in ~0.5s
```

Run `backup-config.sh` after every tuning session you like.

---

## 9. Uninstall / rollback

```bash
sudo ./uninstall.sh    # removes daemon + quirk together (required pair!)
```

Then re-login (quirk lingers in the running libinput context) and
re-enable pad tap if you want it. Half-removal breaks things either way:
daemon without quirk = double clicks; quirk without daemon = pad clicks
dead.

---

## 10. Notes for hackers

* `MT-B` sends `ABS_MT_TRACKING_ID` before the new contact's X/Y — the
  daemon anchors touchdown timing on `BTN_TOUCH`, not on TID.
* uinput `uinput_user_dev` is exactly 1116 bytes: `name[80] + id[8] +
  u32 ff_effects_max + 4×64×4 abs fields`, no ff_effect array; wrong
  size = `EINVAL`.
* ioctl numbers: `EVIOCGABS(axis) = 0x80184540 + axis`,
  `EVIOCGRAB = 0x40044590`, `UI_SET_PROPBIT = 0x4004556e`.
* The clone's name deliberately avoids "TrackPoint"/"Trackball" — hwdb
  entries (`70-mouse`, `10-generic-trackball.quirks`) match by name; the
  clone's pointing-stick behavior comes from `INPUT_PROP_POINTING_STICK`.
* Driver rebind (quirk reload for NEW devices only):
  `echo i2c-SNSL0028:00 | sudo tee /sys/bus/i2c/drivers/i2c_hid_acpi/{unbind,bind}`
  — the `i2c-` prefix is mandatory.
