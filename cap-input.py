#!/usr/bin/env python3
"""Calibration capture for tp-scroll-bridge (ThinkPad X1C Gen 12 forcepad).

Watch raw pad/trackpoint/extra-key nodes + the Sensel hidraw, with a
countdown per phase and live echo of every touch/button, so you can answer:
  * which Y band does a given physical button report as? (bottom edge vs
    dotted row vs surface),
  * how fast does the firmware BTN_LEFT force-pulse follow BTN_TOUCH?
    (the dotted-bar vs surface discriminator, DOTS_WINDOW in the daemon)

Usage (needs root to open the nodes):
    sudo ./cap-input.py
Then follow the printed phases (~100 s). Re-run with different finger
placements while tuning Y_DOTS / Y_STRIP / DOTS_WINDOW in the daemon.
"""
import os, struct, time, glob, selectors

PAD_NAME = "SNSL0028:00 2C2F:0028 Touchpad"

def find(name_exact):
    for nd in glob.glob("/sys/class/input/event*/device/name"):
        if open(nd).read().strip() == name_exact:
            return "/dev/input/" + os.path.basename(os.path.dirname(os.path.dirname(nd)))
    return None

PADN = None
XMAX, YMAX = 3648, 2112
for nd in glob.glob("/sys/class/input/event*/device/name"):
    if PAD_NAME in open(nd).read().strip():
        PADN = "/dev/input/" + os.path.basename(os.path.dirname(os.path.dirname(nd)))
        break

E = struct.Struct("llHHi")
sel = selectors.DefaultSelector()
srcs = {}

def reg(tag, path):
    if not path:
        print(f"  !! skip {tag}: node not found", flush=True)
        return
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError as e:
        print(f"  !! skip {path}: {e}", flush=True)
        return
    sel.register(fd, selectors.EVENT_READ)
    srcs[fd] = tag

reg("HID", "/dev/hidraw3")
reg("PAD", PADN)
reg("KBD", find("AT Translated Set 2 keyboard"))
reg("EXTRA", find("ThinkPad Extra Buttons"))
reg("MOUSE", find("SNSL0028:00 2C2F:0028 Mouse"))
reg("TPS", find("TPPS/2 Elan TrackPoint"))
print("watching:", ", ".join(sorted(set(srcs.values()))), flush=True)

KEYN = {272: "BTN_LEFT", 273: "BTN_RIGHT", 274: "BTN_MIDDLE", 330: "TOUCH", 325: "FINGER"}

PHASES = [
    (8,  "W", "warmup - hands OFF everything"),
    (24, "L", "DOTTED LEFT button: press ~1s, release, wait ~2s  ->  4 times"),
    (24, "M", "DOTTED MIDDLE button: press ~1s, release, wait ~2s  ->  4 times"),
    (24, "R", "DOTTED RIGHT button: press ~1s, release, wait ~2s  ->  4 times"),
    (10, "C", "control: touch pad TOP-CENTER lightly once, hold ~2s"),
]

def poll():
    for key, _ in sel.select(timeout=0):
        tag = srcs[key.fd]
        try:
            data = os.read(key.fd, 4096)
        except BlockingIOError:
            continue
        ts = time.strftime("%H:%M:%S")
        if tag == "HID":
            for off in range(0, len(data) - 19, 20):
                rep = data[off:off + 20]
                if rep[0] not in (0x00, 0x03):
                    print(f"{ts}  >>>> RAW HID REPORT id={rep[0]:02x}: {rep.hex(' ')}", flush=True)
        else:
            for off in range(0, len(data) - 23, 24):
                _, _, t, code, val = E.unpack_from(data, off)
                if tag == "PAD" and t == 3 and code in (53, 54):
                    pct = 100 * val / (XMAX if code == 53 else YMAX)
                    ax = "X" if code == 53 else "Y"
                    lp = last_pos.get(ax, -99)
                    if abs(pct - lp) >= 2:
                        last_pos[ax] = pct
                        print(f"{ts}  >>>> PAD pos {ax}={pct:.0f}%", flush=True)
                elif tag == "PAD" and t == 3 and code == 57 and val >= 0:
                    print(f"{ts}  >>>> NEW TOUCH tracking_id={val}", flush=True)
                elif t == 1:
                    nm = KEYN.get(code, f"key{code}")
                    print(f"{ts}  >>>> [{tag}] {nm} {'DOWN' if val else 'up  '}", flush=True)

for dur, ph, msg in PHASES:
    last_pos = {}
    print()
    print("=" * 66, flush=True)
    print(f"  PHASE {ph}  ({dur}s):  {msg}", flush=True)
    print("=" * 66, flush=True)
    t_end = time.time() + dur
    last_count = -1
    while time.time() < t_end:
        poll()
        left = int(t_end - time.time())
        if left != last_count:
            last_count = left
            print(f"    ...[{ph}] {left:2d}s left", flush=True)
    time.sleep(0.3)
    poll()

print("\ncapture done - if you saw NOTHING after a PHASE banner while pressing,"
      "\nthat button emits nothing; otherwise compare X/Y bands per phase.\n", flush=True)
