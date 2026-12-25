"""Build docs/demo/big_chip: the map of the generated chip and five windows of it in 3D.

    python3 examples/big_chip/make_big_chip.py && python3 examples/big_chip/make_demo.py
"""
import base64
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import stackview as sv  # noqa: E402
from window import Layout  # noqa: E402

OUT = ROOT / "docs" / "demo" / "big_chip"
SIZE = 20
WINDOWS = [("Logic", 500, 760, "Rows of standard cells with random wires on met2 and met3."),
           ("Power straps", 780, 630, "Met4 and met5 straps bring VPWR and VGND down to the met1 rails."),
           ("Register array", 150, 150, "One flip-flop repeated 3,300 times. The file stores it once."),
           ("Clock dividers", 150, 1250, "The full-custom divide-by-2 from the other demo, repeated 288 times."),
           ("Edge of a block", 306, 300, "Where the register array ends and the rows begin.")]

PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>A big chip, one window at a time</title><link rel="icon" href="data:,">
<style>
 :root{--bg:#f4f4f2;--ink:#222;--mut:#66665f;--line:#d8d8d3;--acc:#1f5fbf;--hi:#d62728}
 *{box-sizing:border-box} body{margin:0;padding:20px;font:15px/1.5 system-ui,-apple-system,sans-serif;background:var(--bg);color:var(--ink)}
 main{max-width:1500px;margin:auto} h1{font-size:22px;margin:0 0 4px} p{max-width:75ch;color:var(--mut);margin:0 0 14px} a{color:var(--acc)}
 .g{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.25fr);gap:14px} .card{background:#fff;border:1px solid var(--line);border-radius:8px;overflow:hidden}
 #m{display:block;width:100%;aspect-ratio:1;cursor:pointer} iframe{display:block;border:0;width:100%;height:100%;min-height:420px}
 nav{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 14px} button{font:inherit;padding:6px 12px;border:1px solid #c4c4be;border-radius:6px;background:#fff;cursor:pointer} button.on{border-color:var(--hi);color:var(--hi)} button:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
 #t{padding:10px 14px;border-top:1px solid var(--line);min-height:66px} table{border-collapse:collapse;margin-top:18px} th,td{text-align:left;padding:6px 18px 6px 0;border-bottom:1px solid var(--line)} td.n,th.n{text-align:right;font-variant-numeric:tabular-nums} h2{font-size:17px;margin:26px 0 0}
 @media(max-width:900px){.g{grid-template-columns:minmax(0,1fr)} .v{height:70vh}}
</style></head><body><main>
<h1>A big chip, one window at a time</h1>
<p>This chip is 1.5 by 1.5 mm and has __SHAPES__ shapes. That is too much to show in 3D at once, so stackview shows a flat map first. Click a red square, and see that place in 3D. In the app you can click anywhere on the map.</p>
<nav id="n"></nav>
<div class="g"><div class="card"><canvas id="m" aria-label="Map of the chip with five marked windows"></canvas><div id="t" role="status"></div></div><div class="card v"><iframe id="v" title="3D view of the window"></iframe></div></div>
<h2>The windows</h2><div style="overflow-x:auto"><table><thead><tr><th>Window</th><th>Centre</th><th class="n">Shapes</th><th class="n">Nets</th><th class="n">Cut at the edge</th></tr></thead><tbody id="b"></tbody></table></div>
<p style="margin-top:14px">Each window is __SIZE__ by __SIZE__ µm. A net marked "cut" reaches the edge of the window, so it may go on outside. The chip is generated from open SKY130 cells with random placement and wiring. It is a test layout, not a working circuit, and it has not been DRC- or LVS-checked. <a href="https://github.com/hazem-yasser/stackview">stackview on GitHub</a>.</p>
</main><script>
"use strict";
const D=__DATA__, $=i=>document.getElementById(i); let sel=0;
const raw=atob(D.picture), base=document.createElement('canvas'); base.width=D.nx; base.height=D.ny;
{ const g=base.getContext('2d'), im=g.createImageData(D.nx,D.ny); for(let y=0;y<D.ny;y++) for(let x=0;x<D.nx;x++){ const v=raw.charCodeAt((D.ny-1-y)*D.nx+x)/255, i=4*(y*D.nx+x); im.data[i]=250-215*v; im.data[i+1]=250-165*v; im.data[i+2]=248-85*v; im.data[i+3]=255; } g.putImageData(im,0,0); }
const [bx,by,bX,bY]=D.bbox; let s=1, W=1; const X=x=>8+(x-bx)*s, Y=y=>W-8-(y-by)*s;
function draw(){ const c=$('m'), r=devicePixelRatio||1; W=c.clientWidth; c.width=c.height=Math.round(W*r); s=(W-16)/Math.max(bX-bx,bY-by); const g=c.getContext('2d'); g.setTransform(r,0,0,r,0,0); g.clearRect(0,0,W,W);
  g.drawImage(base,X(bx),Y(by+D.ny*D.tile),D.nx*D.tile*s,D.ny*D.tile*s); g.strokeStyle='#222'; g.strokeRect(X(bx),Y(bY),(bX-bx)*s,(bY-by)*s); g.font='12px system-ui,sans-serif'; g.textBaseline='middle';
  for(const [n,a,b,c2,d] of D.blocks){ g.strokeStyle='#8a4b00'; g.strokeRect(X(a),Y(d),(c2-a)*s,(d-b)*s); const w=g.measureText(n).width; if(w+8<(c2-a)*s){ g.fillStyle='rgba(255,255,255,.88)'; g.fillRect(X(a)+3,Y(d)+3,w+6,17); g.fillStyle='#6b3a00'; g.fillText(n,X(a)+6,Y(d)+12); } }
  D.windows.forEach((w,i)=>{ const x=X(w.x), y=Y(w.y), h=Math.max(9,D.size*s/2); g.lineWidth=2.5; g.strokeStyle='#d62728'; g.fillStyle=i===sel?'#d62728':'rgba(255,255,255,.9)'; g.fillRect(x-h,y-h,2*h,2*h); g.strokeRect(x-h,y-h,2*h,2*h); g.lineWidth=1; g.fillStyle=i===sel?'#fff':'#d62728'; g.textAlign='center'; g.font='600 12px system-ui,sans-serif'; g.fillText(i+1,x,y+.5); g.textAlign='left'; g.font='12px system-ui,sans-serif'; }); }
function pick(i){ sel=i; const w=D.windows[i]; $('v').src=w.file; [...$('n').children].forEach((b,k)=>{ b.classList.toggle('on',k===i); b.setAttribute('aria-pressed',k===i); }); $('t').textContent=`${w.name}, at (${w.x}, ${w.y}): ${w.shapes.toLocaleString('en')} shapes. ${w.text}`; draw(); }
D.windows.forEach((w,i)=>{ const b=document.createElement('button'); b.textContent=`${i+1}. ${w.name}`; b.onclick=()=>pick(i); $('n').appendChild(b); const r=$('b').insertRow(); [w.name,`(${w.x}, ${w.y})`,w.shapes.toLocaleString('en'),w.nets,w.cut].forEach((t,k)=>{ const c=r.insertCell(); c.textContent=t; if(k>1) c.className='n'; }); });
$('m').onclick=e=>{ let best=-1, d=26; D.windows.forEach((w,i)=>{ const q=Math.hypot(X(w.x)-e.offsetX,Y(w.y)-e.offsetY); if(q<d){ d=q; best=i; } }); if(best>=0) pick(best); };
new ResizeObserver(draw).observe($('m')); pick(0);
</script></body></html>
"""


def main():
    lay = Layout(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "out" / "big_chip.gds")
    m = lay.overview("big_chip")
    d = np.log1p(m["density"])
    pic = np.ceil(np.clip(d / np.percentile(d[d > 0], 99.5), 0, 1) * 255).astype(np.uint8)
    st = sv.load_stack(ROOT / "stacks" / "sky130.json")
    OUT.mkdir(parents=True, exist_ok=True)
    windows = []
    for name, x, y, text in WINDOWS:
        t = time.time()
        box = (x - SIZE / 2, y - SIZE / 2, x + SIZE / 2, y + SIZE / 2)
        n = lay.count("big_chip", box)
        model = sv.build_model(lay, st, "big_chip", bbox=box, hide={"PSUB", "PSUB_BULK", "STI"})
        for net in model.nets:                 # the supplies must stay apart
            ends = {a.rsplit("/", 1)[-1] for a in (net["name"], *net["aliases"])}
            assert not {"VPWR", "VGND"} <= ends, (name, net["name"])
        f = sv.write_html(model, OUT / name.lower().replace(" ", "_"))[0]
        windows.append({"name": name, "x": x, "y": y, "text": text, "file": f.name, "shapes": n, "nets": len(model.nets),
                        "cut": sum(1 for q in model.nets if q.get("cut"))})
        print(f"{name:16s} {n:6,} shapes  {f.stat().st_size / 1e6:.1f} MB  {time.time() - t:.1f} s")
    data = {k: m[k] for k in ("bbox", "tile", "nx", "ny", "blocks")} | {
        "picture": base64.b64encode(pic.tobytes()).decode(), "windows": windows, "size": SIZE}
    page = PAGE.replace("__SHAPES__", f"{m['shapes'] / 1e6:.1f} million").replace("__SIZE__", str(SIZE))
    (OUT / "index.html").write_text(page.replace("__DATA__", json.dumps(data, separators=(",", ":"))), encoding="utf-8")


if __name__ == "__main__":
    main()
