#!/usr/bin/env python3
"""Build the stackview showcase: a divide-by-4 made of real SKY130 standard cells.

    python3 examples/sky130/make_div4.py                      # uses $PDK_ROOT
    python3 examples/sky130/make_div4.py --pdk /path/to/sky130A

The cells (tap, clkinv_2, dfxbp_1, buf_2, decap_4) are copied unchanged from the
open-source SkyWater library sky130_fd_sc_hd (Apache-2.0). Placement and routing are
done here by a few lines of Python, so the layout is NOT DRC- or LVS-checked; it is
a realistic picture of a small standard-cell block, made to show the tool.

Circuit:  CLKIN -> clkinv -> CLKB -> FF1 (D = Q_N) -> Q1 -> FF2 (D = Q_N) -> Q2
          Q1 -> buf -> CKOUT2        Q2 -> buf -> CKOUT4
Two rows: row 1 normal, row 2 mirrored, sharing the VPWR rail (as a placer does).
Signals: li1 pin -> mcon -> met1 -> via -> met2 (vertical) -> via2 -> met3 (horizontal).
Ports:   CLKIN on the left edge, CKOUT2 and CKOUT4 on the right edge, as met3 pins.
Power:   VGND rails joined by a met4 strap; VPWR and VGND brought up to met5 pads.
"""
import argparse
import datetime
import os
import sys
from pathlib import Path

import gdstk

HERE = Path(__file__).resolve().parent
LIB_REL = "libs.ref/sky130_fd_sc_hd/gds/sky130_fd_sc_hd.gds"
P = "sky130_fd_sc_hd__"
ROW_H = 2.72                                   # hd row height

# GDS layers (layer, datatype)
LI1, MCON, MET1, VIA1 = (67, 20), (67, 44), (68, 20), (68, 44)
MET2, VIA2, MET3, VIA3 = (69, 20), (69, 44), (70, 20), (70, 44)
MET4, VIA4, MET5 = (71, 20), (71, 44), (72, 20)
TEXT = {"li1": (67, 5), "met3": (70, 5), "met5": (72, 5)}
MET3_PIN = (70, 16)


def box(cell, layer, cx, cy, w, h=None):
    h = w if h is None else h
    cell.add(gdstk.rectangle((cx - w / 2, cy - h / 2), (cx + w / 2, cy + h / 2), layer=layer[0], datatype=layer[1]))


def wire(cell, layer, x0, y0, x1, y1, w):
    """Straight horizontal or vertical wire of width w between two centre points."""
    xa, xb, ya, yb = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
    cell.add(gdstk.rectangle((xa - w / 2, ya - w / 2), (xb + w / 2, yb + w / 2), layer=layer[0], datatype=layer[1]))


def pin_stack(cell, x, y):
    """li1 pin up to met2: mcon, met1 pad, via1, met2 pad."""
    box(cell, MCON, x, y, 0.17)
    box(cell, MET1, x, y, 0.32)
    box(cell, VIA1, x, y, 0.15)
    box(cell, MET2, x, y, 0.32)


def route(cell, pins, track_y):
    """Connect pins (x, y on li1) with met2 verticals and one met3 horizontal at track_y."""
    for x, y in pins:
        pin_stack(cell, x, y)
        wire(cell, MET2, x, y, x, track_y, 0.2)
        box(cell, VIA2, x, track_y, 0.2)
        box(cell, MET2, x, track_y, 0.32)
    xs = [x for x, _ in pins]
    wire(cell, MET3, min(xs), track_y, max(xs), track_y, 0.3)


def rail_stack(cell, x, y, top):
    """met1 power rail up to `top` (met4 or met5)."""
    box(cell, VIA1, x, y, 0.15); box(cell, MET2, x, y, 0.32)
    box(cell, VIA2, x, y, 0.2);  box(cell, MET3, x, y, 0.4)
    box(cell, VIA3, x, y, 0.2);  box(cell, MET4, x, y, 0.4)
    if top == "met5":
        box(cell, VIA4, x, y, 0.8); box(cell, MET5, x, y, 1.6)


def label(cell, text, kind, x, y):
    l, d = TEXT[kind]
    cell.add(gdstk.Label(text, (x, y), layer=l, texttype=d))


def build(lib_path: Path) -> gdstk.Library:
    src = {c.name: c for c in gdstk.read_gds(str(lib_path)).cells}
    need = ["tapvpwrvgnd_1", "clkinv_2", "dfxbp_1", "buf_2", "decap_4"]
    cells = {n: src[P + n] for n in need}
    out = gdstk.Library("stackview_demo_sky130", unit=1e-6, precision=1e-9)
    for c in cells.values():
        out.add(c)
    top = gdstk.Cell("div4_sky130")

    def place(row, x, name):
        if row == 1:
            top.add(gdstk.Reference(cells[name], (x, 0)))
        else:                                   # row 2: mirrored about its bottom edge
            top.add(gdstk.Reference(cells[name], (x, 2 * ROW_H), x_reflection=True))

    # cell widths on the 0.46 um site grid (boundary, not the n-well overhang)
    width = {"tapvpwrvgnd_1": 0.46, "clkinv_2": 1.84, "dfxbp_1": 8.74, "buf_2": 1.84, "decap_4": 1.84}
    x1 = {}
    x = 0.0
    for n in ["tapvpwrvgnd_1", "clkinv_2", "dfxbp_1", "buf_2", "tapvpwrvgnd_1"]:
        place(1, x, n); x1.setdefault(n, x); x += width[n]
    x2 = {}
    x = 0.0
    for n in ["tapvpwrvgnd_1", "dfxbp_1", "buf_2", "decap_4", "tapvpwrvgnd_1"]:
        place(2, x, n); x2.setdefault(n, x); x += width[n]
    W = x

    r2 = lambda y: 2 * ROW_H - y               # mirror a cell y into row 2
    inv, ff1, b1 = x1["clkinv_2"], x1["dfxbp_1"], x1["buf_2"]
    ff2, b2 = x2["dfxbp_1"], x2["buf_2"]
    # pin points from the cells' own li1 labels
    CLKB = [(inv + 1.61, 1.19), (ff1 + 0.23, 1.19)]
    QB1 = [(ff1 + 8.52, 1.61), (ff1 + 1.535, 1.19)]
    Q1 = [(ff1 + 7.035, 0.51), (b1 + 0.23, 1.19), (ff2 + 0.23, r2(1.19))]
    QB2 = [(ff2 + 8.52, r2(1.61)), (ff2 + 1.535, r2(1.19))]
    Q2 = [(ff2 + 7.035, r2(0.51)), (b2 + 0.23, r2(1.19))]
    tracks = {"CLKB": (CLKB, 1.19), "QB1": (QB1, 1.50), "Q1": (Q1, 2.15),
              "QB2": (QB2, r2(1.74)), "Q2": (Q2, r2(0.84))}
    for name, (pins, ty) in tracks.items():
        route(top, pins, ty)
        xs = [p[0] for p in pins]
        label(top, name, "met3", (min(xs) + max(xs)) / 2, ty)

    # I/O: bring each port out to the block edge on met3, ending in a pin shape + label
    def port(name, pin, track_y, edge_x):
        route(top, [pin], track_y)
        wire(top, MET3, pin[0], track_y, edge_x, track_y, 0.3)
        box(top, MET3_PIN, edge_x, track_y, 0.3)
        label(top, name, "met3", edge_x, track_y)

    port("CLKIN", (inv + 0.23, 1.19), 1.19, -0.6)              # left edge
    port("CKOUT2", (b1 + 1.145, 1.87), 1.87, W + 0.6)          # right edge
    port("CKOUT4", (b2 + 1.145, r2(0.51)), r2(0.51), W + 0.6)

    # power: join the two VGND rails with a met4 strap over the left tap, bring both nets to met5
    gx, px = 0.23, W - 0.23
    rail_stack(top, gx, 0.0, "met4")
    rail_stack(top, gx, 2 * ROW_H, "met4")
    wire(top, MET4, gx, 0.0, gx, 2 * ROW_H, 0.4)
    box(top, VIA4, gx, ROW_H, 0.8); box(top, MET5, gx, ROW_H, 1.6)
    rail_stack(top, px, ROW_H, "met5")
    label(top, "VGND", "met5", gx, ROW_H)
    label(top, "VPWR", "met5", px, ROW_H)
    out.add(top)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--pdk", type=Path, help="sky130A folder (default: $PDK_ROOT/sky130A)")
    ap.add_argument("-o", "--out", type=Path, default=HERE / "div4_sky130.gds")
    a = ap.parse_args(argv)
    pdk = a.pdk or (Path(os.environ["PDK_ROOT"]) / "sky130A" if "PDK_ROOT" in os.environ else None)
    if pdk is None or not (pdk / LIB_REL).exists():
        sys.exit(f"cannot find {LIB_REL}; give --pdk /path/to/sky130A or set PDK_ROOT")
    lib = build(pdk / LIB_REL)
    lib.write_gds(str(a.out), timestamp=datetime.datetime(2026, 1, 1))
    print("wrote", a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
