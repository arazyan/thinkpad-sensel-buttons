# tp-scroll-bridge — TrackPoint middle-button scroll for ThinkPad X1 Carbon Gen 12

Linux (tested: CachyOS, KDE Plasma 6 Wayland, libinput 1.32, kernel 7.3) fix
for: **middle click pastes the clipboard instead of scrolling**, and the
TrackPoint's upper dotted button row doing nothing.

## The problem (measured with raw evdev captures, see cap-input.py)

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
  per-device only → plain middle click → paste, and no scroll anywhere.

## The fix

A root daemon + one libinput quirk + tap-to-click off:

1. `tp-scroll-bridge.py` grabs the stick node (`EVIOCGRAB`) and re-emits
   REL through a uinput clone named `TrackPoint Bridge` with
   `INPUT_PROP_POINTING_STICK`. libinput hotplugs the clone and arms
   on-button scrolling (BTN_MIDDLE) natively — zero latency, and all the
   classic arbitration is free: hold = scroll, quick tap = click, left +
   stick = drag.
2. The daemon passively reads the pad node and mirrors presses onto the
   clone by zone:
   * bottom strip (Y ≥ 85%): L < 37.5%, M 37.5–62.5%, R > 62.5% of X
     (same math as libinput areas),
   * top strip (Y ≤ 12%) **when `BTN_LEFT` lands within `DOTS_WINDOW`
     (0.45 s) of the last `BTN_TOUCH` down**: same X zones → dotted row
     becomes L/M/R. Later pulses = surface force-click → plain L.
3. `local-overrides.quirks` strips the raw `BTN_LEFT` from the pad node
   (`AttrEventCode=-BTN_LEFT`) so libinput stops synthesizing buttons from
   physical presses (tap and two-finger scroll are pure-touch and keep
   working).
4. `kcminputrc.snippet` — pad tap-to-click must be OFF while the bridge
   runs, else every physical click doubles.
5. All zone sizes live in `/etc/tp-scroll-bridge/zones.json`
   (`y_strip`, `y_dots`, `x_mid_*` bottom-row, `x_top_*` dotted-row,
   `dots_window`, `bottom`). The daemon hot-reloads it (mtime poll ~0.5 s,
   no restart). `bottom: false` disables the bottom edge row entirely —
   dotted row is then the only mouse-button row, bottom presses act as
   plain LMB (no duplicate).
6. `zones-ui.py` — visual editor for that JSON: pad-shaped page, drag the
   L/M/R borders of both bands, toggle the bottom row, Save applies live.
   While open it also flashes which zone your REAL presses land in
   (daemon writes `/run/tp-scroll-bridge/last.json`), so tuning is
   see-what-happens, not guesswork.

Result: hold middle (either row) + push stick = smooth scroll; quick
middle tap = paste; L/R both rows = clicks.

## Files

| file | installs to |
|---|---|
| `tp-scroll-bridge.py` | `/opt/tp-scroll-bridge/tp-scroll-bridge.py` |
| `tp-scroll-bridge.service` | `/etc/systemd/system/` |
| `local-overrides.quirks` | `/etc/libinput/` |
| `kcminputrc.snippet` | merge into `~/.config/kcminputrc` (user!) |
| `zones-ui.py` | run ad hoc: `sudo ./zones-ui.py` → http://127.0.0.1:8123 |
| `backup-config.sh` | snapshot `/etc/tp-scroll-bridge/zones.json` → `~/Documents/Backups/tp-scroll-bridge/` |
| `cap-input.py` | run ad hoc for calibration/debug |

## Install / remove

```bash
sudo ./install.sh        # deploy + enable (see warnings it prints)
sudo ./uninstall.sh      # full rollback (quirk AND daemon together!)
```

Quirk changes need a KWin restart / re-login — libinput reads them only
at context start.

## Debug / recalibrate

```bash
sudo ./zones-ui.py            # visual zone editor (drag borders, Save = live)
sudo systemctl set-environment TPSB_DEBUG=1 && sudo systemctl restart tp-scroll-bridge
journalctl -u tp-scroll-bridge -f     # DBG press 272 (dotted-bar) at 20%,4%
sudo systemctl unset-environment TPSB_DEBUG && sudo systemctl restart tp-scroll-bridge
```

Re-open the node map with `sudo ./cap-input.py` (phased countdown; one
button per phase!). Tune `Y_STRIP`, `Y_DOTS`, `X_MID_*`, `DOTS_WINDOW` at
the top of `tp-scroll-bridge.py`, then `sudo cp tp-scroll-bridge.py
/opt/tp-scroll-bridge/ && sudo systemctl restart tp-scroll-bridge`.

## Gotchas (all learned the hard way)

* Half-removal breaks things: daemon without quirk = double clicks; quirk
  without daemon = pad clicks dead. Always remove as a pair.
* `MT-B` sends `ABS_MT_TRACKING_ID` before the new contact's X/Y — anchor
  touchdown on `BTN_TOUCH`, not on TID.
* A naive "press the dotted row" capture with all three buttons in one
  phase looks like "firmware sends nothing" — you need one button per
  phase and spaced presses to attribute contacts.
* uinput note: `uinput_user_dev` is exactly 1116 bytes
  (name[80] + id[8] + `u32 ff_effects_max` + 4×64×4 abs fields, no
  ff_effect array); wrong size reads as EINVAL.
* `EVIOCGABS(axis)` = `0x80184540 + axis`; `EVIOCGRAB` = `0x40044590`;
  `UI_SET_PROPBIT` = `0x4004556e`.
* Daemon dies → stick frozen ~1 s until systemd restarts it (grab
  auto-releases when the fd closes). Taps/pad scroll unaffected.
