#!/usr/bin/env python3
"""tp-scroll-bridge — TrackPoint middle-button scroll + dotted-bar buttons,
ThinkPad X1C Gen 12.

PROBLEM (measured 2026-12-14, raw evdev capture on this machine):
  * stick motion -> node "TPPS/2 Elan TrackPoint" (REL_X/Y only; the
    buttons it declares NEVER fire),
  * every physical click (TrackPoint bar presses AND pad-surface presses)
    -> node "SNSL0028:00 2C2F:0028 Touchpad": MT touch + BTN_LEFT pulse.
    - bottom pad-edge presses: synthetic touches in the pad's BOTTOM strip
      (Y ~2040/2112, X picks the bar),
    - the DOTTED TrackPoint button row above the pad: touches in the TOP
      strip (Y 3-8%) at X ~24% (left) / ~51% (middle) / ~87% (right) —
      all 12/12 presses reported; the firmware force-click pulse
      (BTN_LEFT) arrives in the SAME event batch as touch-down.
    - a light surface touch near the top edge may pulse BTN_LEFT ~1 s
      later (force threshold), never in the touch-down batch,
  * libinput clickMethod-areas turns the strip touch into BTN_MIDDLE on
    the PAD node. Press and motion are on different devices; libinput's
    pointing-stick button-scroll pairs them per-device only
    -> plain middle click -> CLIPBOARD PASTE instead of scrolling.

SOLUTION (pair with /etc/libinput/local-overrides.quirks, which strips
the raw BTN_LEFT from the pad node so libinput stops synthesizing
buttons from physical presses; tap-to-click and two-finger scroll are
pure-touch and keep working):

  This daemon (root service):
    1. EVIOCGRABs the trackpoint node and mirrors REL (and any buttons
       it may emit) into a uinput clone: INPUT_PROP_POINTER +
       INPUT_PROP_POINTING_STICK + BTN_L/R/M, named "TrackPoint Bridge"
       (virtual 17EF:ABCD). libinput hotplugs the clone, recognizes it
       as a pointing stick (device property, not name), and arms
       On-Button scrolling with BTN_MIDDLE by default. libinput then
       does ALL the classic arbitration natively:
         hold middle + push stick  = scroll (client sees scroll only)
         quick middle tap          = click  (paste preserved)
         left press + stick        = drag
       The name deliberately avoids "TrackPoint"/"Trackball" so no hwdb
       or quirks entry matches it.
    2. Watches the pad node (passively, no grab) and mirrors physical
       button presses onto the clone:
         - BOTTOM strip (Y>=85%): L <37.5%, M 37.5..62.5%, R >62.5%
           (replicates libinput's area-zone math),
         - TOP strip (Y<=12%) when the BTN_LEFT pulse lands within
           0.1 s of the touch-down: the DOTTED row -> same X zones.
           Later pulses = surface force-click -> plain L.
       Press follows press, release follows release.

  Failure modes: if the daemon dies, the stick freezes for ~1 s until
  systemd restarts it (grab auto-releases on exit); taps and pad
  scrolling are never affected. Rollback:
    systemctl disable --now tp-scroll-bridge
    rm /etc/libinput/local-overrides.quirks      # then re-login

Debug: TPSB_DEBUG=1  (journalctl -u tp-scroll-bridge -f)
"""
import os
import json
import struct
import sys
import time
import glob
import fcntl
import selectors

NAME_TP = "TPPS/2 Elan TrackPoint"
NAME_PAD = "SNSL0028:00 2C2F:0028 Touchpad"
CLONE_NAME = "TrackPoint Bridge"
CLONE_VID, CLONE_PID = 0x17EF, 0xABCD

Y_STRIP = 0.85                   # libinput bottom-area edge (10mm or 15%)
Y_DOTS = 0.16                    # dotted-bar top strip depth (sensor flex
                                 # measured to Y<=8%; margin below is roomier)
X_MID_LO, X_MID_HI = 0.375, 0.625  # bottom-row middle zone (libinput math)
X_TOP_LO, X_TOP_HI = 0.32, 0.68    # dotted-row middle zone (roomier: finger
                                 # landings spread 19-25 / 50-53 / 85-90%)
DOTS_WINDOW = 0.45               # s: force pulse after BTN_TOUCH that still
                                 # means a dotted-bar press (measured: dotted
                                 # <= ~0.4s, surface force-click >= ~1.0s)

# zones-ui.py writes the JSON; the daemon mtime-polls and hot-reloads.
# last.json = latest classified press, for the UI's live zone flash.
CONFIG_PATH = "/etc/tp-scroll-bridge/zones.json"
LAST_PATH = "/run/tp-scroll-bridge/last.json"

DEFAULT_CFG = {"y_strip": Y_STRIP, "y_dots": Y_DOTS,
               "x_mid_lo": X_MID_LO, "x_mid_hi": X_MID_HI,
               "x_top_lo": X_TOP_LO, "x_top_hi": X_TOP_HI,
               "dots_window": DOTS_WINDOW,
               "bottom": True}   # bottom edge row emits L/M/R; False = the
                                 # dotted row is the only mouse-button row
                                 # (bottom presses act as plain LMB)

EVIOCGRAB = 0x40044590
EVIOCGABS0 = 0x80184540  # _IOC(_IOC_READ, 'E', 0x40, 24)
UI_SET_EVBIT = 0x40045564
UI_SET_KEYBIT = 0x40045565
UI_SET_RELBIT = 0x40045566
UI_SET_PROPBIT = 0x4004556e
UI_DEV_CREATE = 0x5501
UI_DEV_DESTROY = 0x5502

INPUT_PROP_POINTER = 0x00
INPUT_PROP_POINTING_STICK = 0x05
BTN_L, BTN_R, BTN_M = 272, 273, 274
BTN_TOUCH = 330
ABS_MT_SLOT, ABS_MT_POSITION_X, ABS_MT_POSITION_Y, ABS_MT_TRACKING_ID = 47, 53, 54, 57

E = struct.Struct("llHHi")
DEBUG = bool(os.environ.get("TPSB_DEBUG"))


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def dbg(*a):
    if DEBUG:
        log("DBG", *a)


def find_node(want):
    for nd in sorted(glob.glob("/sys/class/input/event*/device/name")):
        try:
            if open(nd).read().strip() != want:
                continue
            node_dir = os.path.dirname(nd)          # .../input/eventNN/device
            base = os.path.dirname(node_dir)        # .../input/eventNN
            # only the real psmouse trackpoint has phys=isa0060/serio1
            if want == NAME_TP and not open(f"{node_dir}/phys").read().strip().startswith("isa0060"):
                continue
        except OSError:
            continue
        return "/dev/input/" + os.path.basename(base)
    return None


def abs_max(fd, axis):
    buf = fcntl.ioctl(fd, EVIOCGABS0 + axis, b"\0" * 24)
    return struct.unpack("6i", buf)[2]


class UInput:
    def __init__(self):
        self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        fcntl.ioctl(self.fd, UI_SET_EVBIT, 1)
        fcntl.ioctl(self.fd, UI_SET_EVBIT, 2)
        for b in (BTN_L, BTN_R, BTN_M):
            fcntl.ioctl(self.fd, UI_SET_KEYBIT, b)
        for r in (0, 1):
            fcntl.ioctl(self.fd, UI_SET_RELBIT, r)
        for p in (INPUT_PROP_POINTER, INPUT_PROP_POINTING_STICK):
            fcntl.ioctl(self.fd, UI_SET_PROPBIT, p)
        name = CLONE_NAME.encode() + b"\0" * (80 - len(CLONE_NAME))
        buf = name + struct.pack("4H", 0x06, CLONE_VID, CLONE_PID, 1)  # BUS_VIRTUAL
        buf += struct.pack("I", 0) + b"\0" * (4 * 64 * 4)
        os.write(self.fd, buf)
        fcntl.ioctl(self.fd, UI_DEV_CREATE, 0)

    def ev(self, t, code, val):
        os.write(self.fd, struct.pack("llHHi", 0, 0, t, code, val))

    def button(self, code, down):
        self.ev(1, code, 1 if down else 0)
        self.ev(0, 0, 0)

    def rel(self, dx, dy):
        if dx:
            self.ev(2, 0, dx)
        if dy:
            self.ev(2, 1, dy)
        self.ev(0, 0, 0)

    def close(self):
        try:
            fcntl.ioctl(self.fd, UI_DEV_DESTROY, 0)
        finally:
            os.close(self.fd)


class Bridge:
    def __init__(self):
        self.tp = find_node(NAME_TP)
        self.pad = find_node(NAME_PAD)
        if not self.tp or not self.pad:
            sys.exit(f"nodes not found: tp={self.tp} pad={self.pad}")

        self.fd_pad = os.open(self.pad, os.O_RDONLY | os.O_NONBLOCK)
        y_max = abs_max(self.fd_pad, 1) or 2112
        x_max = abs_max(self.fd_pad, 0) or 3648
        self.x_max, self.y_max = x_max, y_max
        self.cfg = dict(DEFAULT_CFG)
        self.cfg_mtime = 0.0

        self.ui = UInput()
        self.fd_tp = os.open(self.tp, os.O_RDONLY | os.O_NONBLOCK)
        fcntl.ioctl(self.fd_tp, EVIOCGRAB, 1)

        # pad MT state (protocol B)
        self.slots = {}
        self.cur_slot = 0
        self.newest = (0, 0)
        self.press = None          # clone button mirrored from BTN_LEFT
        self.touch_down = (-1.0, (0, 0))  # (monotonic, pos) of last BTN_TOUCH-down

        try:
            os.makedirs(os.path.dirname(LAST_PATH), exist_ok=True)
            os.chmod(os.path.dirname(LAST_PATH), 0o755)
        except OSError as e:
            log(f"warn: telemetry dir: {e}")
        self.load_config()

        log(f"tp={self.tp} pad={self.pad} clone='{CLONE_NAME}' "
            f"{CLONE_VID:04x}:{CLONE_PID:04x}")

    def load_config(self):
        try:
            m = os.stat(CONFIG_PATH).st_mtime
        except OSError:
            return
        if m == self.cfg_mtime:
            return
        self.cfg_mtime = m
        try:
            with open(CONFIG_PATH) as f:
                raw = json.load(f)
            cfg = dict(DEFAULT_CFG)
            for k in cfg:
                v = raw.get(k)
                if isinstance(cfg[k], bool):
                    if isinstance(v, bool):
                        cfg[k] = v
                elif isinstance(v, (int, float)) and not isinstance(v, bool):
                    cfg[k] = float(v)
            lo_top, hi_top = cfg["x_top_lo"], cfg["x_top_hi"]
            lo_bot, hi_bot = cfg["x_mid_lo"], cfg["x_mid_hi"]
            if not (0 < lo_top < hi_top < 1 and 0 < lo_bot < hi_bot < 1
                    and 0 < cfg["y_dots"] < cfg["y_strip"] < 1
                    and 0 < cfg["dots_window"] <= 2):
                raise ValueError(f"out of range: {raw}")
            self.cfg = cfg
            log(f"zones loaded: {cfg}")
        except Exception as e:
            log(f"warn: bad {CONFIG_PATH} ({e}); keeping current zones")

    def zone_bottom(self, x):
        lo, hi = self.cfg["x_mid_lo"] * self.x_max, self.cfg["x_mid_hi"] * self.x_max
        if x < lo:
            return BTN_L
        if x <= hi:
            return BTN_M
        return BTN_R

    def zone_top(self, x):
        lo, hi = self.cfg["x_top_lo"] * self.x_max, self.cfg["x_top_hi"] * self.x_max
        if x < lo:
            return BTN_L
        if x <= hi:
            return BTN_M
        return BTN_R

    def zone(self, x, y):
        if (self.cfg["bottom"]
                and y >= self.cfg["y_strip"] * self.y_max):  # bottom edge bar
            return self.zone_bottom(x)
        return BTN_L                                # surface press -> left

    def publish(self, btn, src, x, y):
        """last.json: the UI flashes the zone a real press landed in."""
        try:
            with open(LAST_PATH + ".tmp", "w") as f:
                json.dump({"btn": btn, "src": src,
                           "x": round(x / self.x_max, 4),
                           "y": round(y / self.y_max, 4),
                           "t": time.time()}, f)
            os.replace(LAST_PATH + ".tmp", LAST_PATH)
            os.chmod(LAST_PATH, 0o644)
        except OSError:
            pass

    def handle_tp(self):
        data = os.read(self.fd_tp, 8192)
        dx = dy = 0
        for off in range(0, len(data) - 23, 24):
            _, _, t, code, value = E.unpack_from(data, off)
            if t == 2:
                if code == 0:
                    dx += value
                elif code == 1:
                    dy += value
            elif t == 1:
                self.ui.button(code, value)   # if psmouse ever emits buttons
            elif t == 0 and (dx or dy):
                self.ui.rel(dx, dy)
                dx = dy = 0
        if dx or dy:
            self.ui.rel(dx, dy)

    def handle_pad(self):
        data = os.read(self.fd_pad, 8192)
        for off in range(0, len(data) - 23, 24):
            _, _, t, code, value = E.unpack_from(data, off)
            if t == 3:
                if code == ABS_MT_SLOT:
                    self.cur_slot = value
                elif code in (ABS_MT_POSITION_X, ABS_MT_POSITION_Y):
                    px, py = self.slots.get(self.cur_slot, (0, 0))
                    self.slots[self.cur_slot] = (value, py) if code == ABS_MT_POSITION_X else (px, value)
                    self.newest = self.slots[self.cur_slot]
                elif code == ABS_MT_TRACKING_ID:
                    if value < 0:
                        self.slots.pop(self.cur_slot, None)
                    else:
                        self.slots.setdefault(self.cur_slot, self.newest)
            elif t == 1:
                if code == BTN_L:
                    if value:
                        x, y = self.newest
                        if (y <= self.cfg["y_dots"] * self.y_max
                                and time.monotonic() - self.touch_down[0]
                                <= self.cfg["dots_window"]):
                            btn, src = self.zone_top(x), "dotted-bar"
                        else:
                            btn, src = self.zone(x, y), "surface"
                        self.press = btn
                        self.ui.button(btn, True)
                        self.publish(btn, src, x, y)
                        dbg(f"press {btn} ({src}) at {(100*x/self.x_max):.0f}%,{(100*y/self.y_max):.0f}%")
                    elif self.press is not None:
                        self.ui.button(self.press, False)
                        dbg(f"release {self.press}")
                        self.press = None
                elif code == BTN_TOUCH and value:
                    # X/Y are already set (they precede BTN_TOUCH in the batch);
                    # a BTN_LEFT in the same batch = firmware force-click of a
                    # dotted-bar or edge press, not a delayed surface click.
                    self.touch_down = (time.monotonic(), self.newest)

    def run(self):
        sel = selectors.DefaultSelector()
        sel.register(self.fd_tp, selectors.EVENT_READ)
        sel.register(self.fd_pad, selectors.EVENT_READ)
        try:
            while True:
                try:
                    for key, _ in sel.select(0.5):
                        if key.fd == self.fd_tp:
                            self.handle_tp()
                        else:
                            self.handle_pad()
                    self.load_config()   # stat-only unless zones.json changed
                except OSError as e:
                    log(f"io error ({e}); exiting for clean restart")
                    return
        finally:
            if self.press is not None:
                try:
                    self.ui.button(self.press, False)
                except OSError:
                    pass
            for fd in (self.fd_tp, self.fd_pad):
                try:
                    os.close(fd)
                except OSError:
                    pass
            self.ui.close()
            log("released grab, destroyed clone")


if __name__ == "__main__":
    Bridge().run()
