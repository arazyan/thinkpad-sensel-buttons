#!/usr/bin/env python3
"""zones-ui — visual editor for tp-scroll-bridge button zones.

Draws the X1C12 forcepad (sensor aspect 3648x2112) with the two button
bands; drag the borders to resize the L/M/R zones of the dotted top row
and the bottom edge bar. Press Save: writes /etc/tp-scroll-bridge/zones.json
which the running daemon hot-reloads within ~0.5 s (no restart).

While the page is open, every REAL press you make on the pad flashes the
zone the daemon classified it into (green) or a marker at the raw touch if
it landed outside any band — tune, press, watch, repeat.

Run as root (writes /etc, reads /run):
    sudo ./zones-ui.py            # prints URL, tries to open a browser
    sudo ./zones-ui.py --no-browser
"""
import argparse
import json
import os
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CONFIG_PATH = "/etc/tp-scroll-bridge/zones.json"
LAST_PATH = "/run/tp-scroll-bridge/last.json"

DEFAULTS = {"y_strip": 0.85, "y_dots": 0.16,
            "x_mid_lo": 0.375, "x_mid_hi": 0.625,
            "x_top_lo": 0.32, "x_top_hi": 0.68,
            "dots_window": 0.45,
            "bottom": True}


def load_cfg():
    try:
        with open(CONFIG_PATH) as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return dict(DEFAULTS)
    cfg = dict(DEFAULTS)
    for k in cfg:
        v = raw.get(k)
        if isinstance(cfg[k], bool):
            if isinstance(v, bool):
                cfg[k] = v
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            cfg[k] = float(v)
    return cfg


def validate(cfg):
    try:
        lo_top, hi_top = cfg["x_top_lo"], cfg["x_top_hi"]
        lo_bot, hi_bot = cfg["x_mid_lo"], cfg["x_mid_hi"]
        return bool(0 < lo_top < hi_top < 1 and 0 < lo_bot < hi_bot < 1
                    and 0 < cfg["y_dots"] < cfg["y_strip"] < 1
                    and 0 < cfg["dots_window"] <= 2)
    except (KeyError, TypeError):
        return False


PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>tp-scroll-bridge zones</title>
<style>
 body{background:#0d0d0f;color:#c8c8cc;font:14px system-ui;display:flex;
      flex-direction:column;align-items:center;margin:0;padding:18px}
 h1{font-size:16px;font-weight:600;margin:0 0 4px}
 .sub{color:#777;margin:0 0 14px;font-size:12px}
 #pad{width:min(88vw,760px);aspect-ratio:3948/2430;filter:drop-shadow(0 8px 24px #0008)}
 .cell{fill:#5b8dff22;transition:fill .15s}
 .cellB{fill:#ffb04022;transition:fill .15s}
 .cell.flash{fill:#2ecc71aa}.cellB.flash{fill:#2ecc71aa}
 .h{stroke:#5b8dff;stroke-width:10;stroke-dasharray:18 12;cursor:ew-resize}
 .hB{stroke:#ffb040;stroke-width:10;stroke-dasharray:18 12;cursor:ew-resize}
 .d{stroke:#9cf;stroke-width:8;cursor:ns-resize}.dB{stroke:#fc6;stroke-width:8;cursor:ns-resize}
 text{fill:#9fb4e8;font:600 120px system-ui;pointer-events:none}
 text.b{fill:#e8c39f}
 .lbl{stroke:#2a2a30;fill:none}
 #marker{fill:#ff5b5b;stroke:#fff;stroke-width:6;opacity:0;transition:opacity .4s}
 #bar{display:flex;gap:18px;margin:14px;align-items:center;flex-wrap:wrap;justify-content:center}
 button{background:#234;border:1px solid #5b8dff66;color:#cfe;border-radius:8px;
        padding:8px 16px;font-size:14px;cursor:pointer}
 button:hover{background:#345}
 #stat{min-height:20px;font-size:13px;color:#9a9}
 #log{color:#777;font-size:12px;min-height:16px}
 .k{fill:#1a1a1d;stroke:#333;rx:14}
 .kt{fill:#aaa;font:600 60px system-ui;pointer-events:none}
</style></head><body>
<h1>tp-scroll-bridge — button zones</h1>
<p class="sub">drag borders — blue = dotted top row, orange = bottom edge bar — Save applies live (hot-reload ~0.5 s). Real presses flash the zone.</p>
<svg id="pad" viewBox="-150 -160 3948 2430">
  <!-- keyboard hint -->
  <rect class="k" x="-140" y="-150" width="520" height="120"/><text class="kt" x="120" y="-75">⊞  Alt</text>
  <rect class="k" x="1350" y="-150" width="1150" height="120"/><text class="kt" x="1830" y="-75">Alt Gr · Strg</text>
  <!-- bezel + pad -->
  <rect class="lbl" x="-30" y="-30" width="3708" height="2172" rx="90"/>
  <rect x="0" y="0" width="3648" height="2112" rx="55" fill="#141417"/>
  <g id="dots"></g>
  <g id="top">
    <rect class="cell" id="t0"/><rect class="cell" id="t1"/><rect class="cell" id="t2"/>
    <line class="h" id="ht0"/><line class="h" id="ht1"/>
    <text id="tt0"></text><text id="tt1"></text><text id="tt2"></text>
    <line class="d" id="hd"/><text id="hdt" fill="#9cf" font-size="90" font-weight="600"></text>
  </g>
  <g id="bot">
    <rect class="cellB" id="b0"/><rect class="cellB" id="b1"/><rect class="cellB" id="b2"/>
    <line class="hB" id="hb0"/><line class="hB" id="hb1"/>
    <text class="b" id="tb0"></text><text class="b" id="tb1"></text><text class="b" id="tb2"></text>
    <line class="dB" id="hb"/><text id="hbt" fill="#fc6" font-size="90" font-weight="600"></text>
  </g>
  <circle id="marker" r="55"/>
</svg>
<div id="bar">
  <button id="save">Save &amp; apply</button>
  <button id="reset">Reset defaults</button>
  <label style="display:flex;align-items:center;gap:6px;cursor:pointer">
    <input type="checkbox" id="botTgl" style="width:16px;height:16px;accent-color:#ffb040">
    bottom row L/M/R <span style="color:#777">(off: bottom presses = plain LMB)</span>
  </label>
  <span id="stat"></span>
</div>
<div id="log"></div>
<script>
const W=3648,H=2112,BTN={272:"LMB",273:"RMB",274:"MMB"};
let cfg,lastT=0,dirty=false;
const $=id=>document.getElementById(id);
const dots=$("dots");for(let i=0;i<14;i++){const c=document.createElementNS("http://www.w3.org/2000/svg","circle");
  c.setAttribute("cx",1500+i*46);c.setAttribute("cy",250);c.setAttribute("r",10);c.setAttribute("fill","#444");dots.appendChild(c);}
async function fetchJSON(u,o){const r=await fetch(u,o);return r.json();}
function render(){
  const yd=cfg.y_dots*H, ys=cfg.y_strip*H;
  const gb=$("bot");gb.style.opacity=cfg.bottom?1:0.18;gb.style.pointerEvents=cfg.bottom?"":"none";
  $("botTgl").checked=!!cfg.bottom;
  const xt=[0,cfg.x_top_lo*W,cfg.x_top_hi*W,W], xb=[0,cfg.x_mid_lo*W,cfg.x_mid_hi*W,W];
  for(let i=0;i<3;i++){
    for(const[p,yy,hh]of[["t",0,yd],["b",ys,H-ys]]){
      const r=$(p+i);r.setAttribute("x",xt[i]??xb[i]);r.setAttribute("y",yy);r.setAttribute("width",(p=="t"?xt[i+1]:xb[i+1])-(p=="t"?xt[i]:xb[i]));r.setAttribute("height",hh);
      const t=$(p=="t"?"tt"+i:"tb"+i);t.setAttribute("x",(p=="t"?xt[i]:xb[i])+(p=="t"?xt[i+1]:xb[i+1]-(p=="t"?xt[i]:xb[i]))/2-60);t.setAttribute("y",yy+hh/2+45);
      t.textContent=["L","M","R"][i];
    }
  }
  $("ht0").setAttribute("x1",xt[1]);$("ht0").setAttribute("x2",xt[1]);$("ht0").setAttribute("y1",0);$("ht0").setAttribute("y2",yd);
  $("ht1").setAttribute("x1",xt[2]);$("ht1").setAttribute("x2",xt[2]);$("ht1").setAttribute("y1",0);$("ht1").setAttribute("y2",yd);
  $("hb0").setAttribute("x1",xb[1]);$("hb0").setAttribute("x2",xb[1]);$("hb0").setAttribute("y1",ys);$("hb0").setAttribute("y2",H);
  $("hb1").setAttribute("x1",xb[2]);$("hb1").setAttribute("x2",xb[2]);$("hb1").setAttribute("y1",ys);$("hb1").setAttribute("y2",H);
  $("hd").setAttribute("x1",0);$("hd").setAttribute("x2",W);$("hd").setAttribute("y1",yd);$("hd").setAttribute("y2",yd);
  $("hdt").setAttribute("x",W-560);$("hdt").setAttribute("y",yd-30);$("hdt").textContent="top "+Math.round(cfg.y_dots*100)+"%";
  $("hb").setAttribute("x1",0);$("hb").setAttribute("x2",W);$("hb").setAttribute("y1",ys);$("hb").setAttribute("y2",ys);
  $("hbt").setAttribute("x",W-560);$("hbt").setAttribute("y",ys-30);$("hbt").textContent="bottom "+Math.round(cfg.y_strip*100)+"%";
}
function clamp(v,lo,hi){return Math.max(lo,Math.min(hi,v));}
function drag(el,min,max,set){
  el.addEventListener("pointerdown",e=>{e.target.setPointerCapture(e.pointerId);
    const svg=$("pad"),mv=e=>{const r=svg.getBoundingClientRect();
      const sc=3948/r.width;let v=((e.clientX-r.left)*sc+150)/W*100;
      v=clamp(v,min(),max());set(Math.round(v*2)/2);render();dirty=true;};
    const up=()=>{el.removeEventListener("pointermove",mv);el.removeEventListener("pointerup",up);};
    el.addEventListener("pointermove",mv);el.addEventListener("pointerup",up);});
}
drag($("ht0"),()=>0.03*100,()=>cfg.x_top_hi*100-4,v=>cfg.x_top_lo=v/100);
drag($("ht1"),()=>cfg.x_top_lo*100+4,()=>0.97*100,v=>cfg.x_top_hi=v/100);
drag($("hb0"),()=>0.03*100,()=>cfg.x_mid_hi*100-4,v=>cfg.x_mid_lo=v/100);
drag($("hb1"),()=>cfg.x_mid_lo*100+4,()=>0.97*100,v=>cfg.x_mid_hi=v/100);
drag($("hd"),()=>4,()=>cfg.y_strip*100-4,v=>cfg.y_dots=v/100);
drag($("hb"),()=>cfg.y_dots*100+4,()=>97,v=>cfg.y_strip=v/100);
$("botTgl").addEventListener("change",e=>{cfg.bottom=e.target.checked;render();dirty=true;});
$("save").onclick=async()=>{const r=await fetchJSON("/config",{method:"POST",body:JSON.stringify(cfg)});
  dirty=false;$("stat").textContent=r.ok_msg||r.error||"saved";
  $("log").textContent=r.log||"";};
$("reset").onclick=async()=>{const r=await fetchJSON("/config?defaults=1");cfg=r;render();
  $("stat").textContent="defaults loaded — Save to apply";dirty=true;};
async function poll(){try{
  const p=await fetchJSON("/last");
  if(p.t&&p.t!==lastT){lastT=p.t;
    const isTop=p.src==="dotted-bar";
    const xt=[0,cfg.x_top_lo,cfg.x_top_hi,1],xb=[0,cfg.x_mid_lo,cfg.x_mid_hi,1];
    let cell=null;
    if(isTop){cell=p.x<xt[1]?0:p.x<=xt[2]?1:2;flash("t"+cell);}
    else if(cfg.bottom&&p.y>=cfg.y_strip){cell=p.x<xb[1]?0:p.x<=xb[2]?1:2;flash("b"+cell);}
    const m=$("marker");m.setAttribute("cx",p.x*W);m.setAttribute("cy",p.y*H);
    m.style.opacity=cell===null?1:0.25;setTimeout(()=>m.style.opacity=0,2500);
    $("stat").textContent=`press ${BTN[p.btn]||p.btn} (${p.src}) at ${(p.x*100).toFixed(0)}%,${(p.y*100).toFixed(0)}%`+(cell!==null?" → flashed":" → outside zones");}
}catch(e){}}
function flash(id){const el=$(id);el.classList.add("flash");setTimeout(()=>el.classList.remove("flash"),600);}
fetchJSON("/config").then(c=>{cfg=c;render();setInterval(poll,350);}).catch(()=>{$("stat").textContent="config load failed";});window.addEventListener("beforeunload",e=>{if(dirty){e.preventDefault();e.returnValue="";}});
</script></body></html>
"""


class H(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        raw = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path.startswith("/config"):
            if "defaults=1" in self.path:
                self._send(200, json.dumps(DEFAULTS))
            else:
                self._send(200, json.dumps(load_cfg()))
        elif self.path.startswith("/last"):
            try:
                with open(LAST_PATH) as f:
                    self._send(200, f.read())
            except OSError:
                self._send(200, '{"t": 0}')
        else:
            self._send(200, PAGE, "text/html; charset=utf-8")

    def do_POST(self):
        if not self.path.startswith("/config"):
            self._send(404, '{"error":"404"}')
            return
        try:
            n = int(self.headers.get("Content-Length", 0))
            raw = json.loads(self.rfile.read(n))
        except (ValueError, OSError) as e:
            self._send(400, json.dumps({"error": f"bad body: {e}"}))
            return
        cfg = dict(DEFAULTS)
        for k in cfg:
            v = raw.get(k)
            if isinstance(cfg[k], bool):
                if isinstance(v, bool):
                    cfg[k] = v
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                cfg[k] = float(v)
        if not validate(cfg):
            self._send(400, json.dumps({"error": "invalid zone values", "cfg": cfg}))
            return
        try:
            os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
            with open(CONFIG_PATH + ".tmp", "w") as f:
                json.dump(cfg, f, indent=1)
            os.replace(CONFIG_PATH + ".tmp", CONFIG_PATH)
            os.chmod(CONFIG_PATH, 0o644)
        except OSError as e:
            self._send(500, json.dumps({"error": str(e)}))
            return
        self._send(200, json.dumps({"ok_msg": "saved ✓ (daemon hot-reloads ~0.5s)", "cfg": cfg}))

    def log_message(self, *a):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8123)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    if os.geteuid() != 0:
        print("run as root:  sudo ./zones-ui.py", file=sys.stderr)
        sys.exit(1)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"zones editor at {url}")
    print(f"  config -> {CONFIG_PATH}")
    print("  Ctrl-C to stop")
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    ThreadingHTTPServer(("127.0.0.1", args.port), H).serve_forever()


if __name__ == "__main__":
    main()
