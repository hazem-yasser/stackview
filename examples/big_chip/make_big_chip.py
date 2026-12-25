"""Make a big, open test chip for the map and window view.

    python3 examples/big_chip/make_big_chip.py out/big_chip.gds

1.5 mm by 1.5 mm, made only from cells that are already in this repository: rows of SKY130
standard cells, four register arrays, and one block of the full-custom clock divider. Placement
and wiring are random (the same every time with the same numpy), so it looks like a chip but it computes nothing.
It has not been DRC- or LVS-checked.
"""
import sys
from pathlib import Path

import gdstk
import numpy as np

HERE = Path(__file__).resolve().parent.parent
SIZE, ROW, SITE, TAP = 1500.0, 2.72, 0.46, 27.6
HD = "sky130_fd_sc_hd__"
MET1, MET2, MET3, MET4, MET5 = (68, 20), (69, 20), (70, 20), (71, 20), (72, 20)
MCON, VIA, VIA2, VIA3, VIA4 = (67, 44), (68, 44), (69, 44), (70, 44), (71, 44)
#          width in sites, inputs, outputs (from the li1 pin labels of the cells)
CELLS = {"dfxbp_1": (19, [(1.535, 1.19), (0.23, 1.19)], [(7.035, 0.51), (8.52, 1.61)]),
         "clkinv_2": (4, [(0.69, 1.19)], [(1.61, 0.85)]),
         "buf_2": (4, [(0.23, 1.19)], [(1.145, 1.87)])}


def box(cell, layer, x0, y0, x1, y1):
    cell.add(gdstk.rectangle((x0, y0), (x1, y1), layer=layer[0], datatype=layer[1]))


def square(cell, layer, w):
    box(cell, layer, -w / 2, -w / 2, w / 2, w / 2)


def main(out: Path):
    rng = np.random.default_rng(130)
    lib = gdstk.Library("BIG_CHIP", unit=1e-6, precision=1e-9)
    std = {c.name: c for c in gdstk.read_gds(str(HERE / "sky130/div4_sky130.gds")).cells if c.name.startswith(HD)}
    div = gdstk.read_gds(str(HERE / "sky130_div2/paired/div2_top_sym.gds")).cells
    lib.add(*std.values(), *div)
    top = lib.new_cell("big_chip")
    cell = lambda n: std[HD + n]

    # ---- via stacks
    pin_via, turn_via, rail_via, strap_via = (lib.new_cell(n) for n in ("PIN_VIA", "TURN_VIA", "RAIL_VIA", "STRAP_VIA"))
    for layer, w in ((MCON, .17), (MET1, .32), (VIA, .15), (MET2, .32)):
        square(pin_via, layer, w)
    for layer, w in ((MET2, .32), (VIA2, .2), (MET3, .38)):
        square(turn_via, layer, w)
    for layer, h in ((MET2, .36), (MET3, .4)):
        box(rail_via, layer, -.7, -h / 2, .7, h / 2)
    for x in (-.4, 0, .4):
        for layer, w in ((VIA, .15), (VIA2, .2), (VIA3, .2)):
            box(rail_via, layer, x - w / 2, -w / 2, x + w / 2, w / 2)
    square(strap_via, VIA4, .8)

    # ---- blocks
    regs = lib.new_cell("REGISTER_ARRAY")
    for ref in (gdstk.Reference(cell("dfxbp_1"), (0, 0)), gdstk.Reference(cell("dfxbp_1"), (0, 2 * ROW), x_reflection=True)):
        ref.repetition = gdstk.Repetition(columns=30, rows=55, spacing=(8.74, 2 * ROW))    # both arrays grow upwards
        regs.add(ref)
    divs = lib.new_cell("DIVIDER_ARRAY")
    divs.add(gdstk.Reference(next(c for c in div if c.name == "div2_top_sym"), (0, 0), columns=12, rows=24, spacing=(25.3, 12.3)))
    blocks = [(regs, 40, 40), (regs, 360, 40), (regs, 1200, 1160), (regs, 1200, 800), (divs, 60, 1160)]
    keep = []
    for c, x, y in blocks:
        y = round(y / (2 * ROW)) * 2 * ROW
        top.add(gdstk.Reference(c, (x, y)))
        (x0, y0), (x1, y1) = c.bounding_box()
        keep.append((x + x0 - 6, y + y0 - 6, x + x1 + 6, y + y1 + 6))

    # ---- rows. Busy and quiet areas come from a few soft hills
    hills = rng.uniform((150, 150, 70), (1350, 1350, 190), (9, 3))
    busy = lambda x, y: min(.95, .12 + .55 * sum(np.exp(-((x - a) ** 2 + (y - b) ** 2) / (2 * s * s)) for a, b, s in hills))
    ins, outs, placed = [], [], 0
    nsite = int(SIZE / SITE)
    for r in range(int(SIZE / ROW)):
        y, flip = r * ROW, r % 2 == 1
        free = np.ones(nsite, bool)
        for x0, y0, x1, y1 in keep:
            if y < y1 and y + ROW > y0:
                free[max(0, int(x0 / SITE)):int(np.ceil(x1 / SITE))] = False
        s = 0
        while s < nsite:
            if not free[s]:
                s += 1
                continue
            tap = s % round(TAP / SITE)
            name = "tapvpwrvgnd_1"
            if tap:
                room = min(round(TAP / SITE) - tap, 19)
                n = 0
                while n < room and s + n < nsite and free[s + n]:
                    n += 1
                p = rng.random()
                if n >= 4:
                    name = ("decap_4" if p > busy(s * SITE, y) else "dfxbp_1" if n >= 19 and p < .12 else
                            "clkinv_2" if rng.random() < .5 else "buf_2")
            x = s * SITE
            top.add(gdstk.Reference(cell(name), (x, y + ROW if flip else y), x_reflection=flip))
            placed += 1
            w, i, o = CELLS.get(name, (1 if name[0] == "t" else 4, [], []))
            at = lambda q: (x + q[0], y + (ROW - q[1] if flip else q[1]))
            ins += [at(q) for q in i]
            outs += [at(q) for q in o]
            s += w

    # ---- power: met4 straps over the rows, met5 straps across
    m2, m3 = (np.zeros((int(SIZE * 2) + 4,) * 2, bool) for _ in range(2))       # taken places, 0.5 um squares
    inside = lambda x, y: any(a < x < c and b < y < d for a, b, c, d in keep)
    xs, ys = np.arange(20, SIZE, 40.0), np.arange(30, SIZE, 60.0)
    for i, x in enumerate(xs):
        box(top, MET4, x - .8, 0, x + .8, SIZE)
        for k in range(i % 2, int(SIZE / ROW), 2):          # even rails are VGND, odd ones VPWR
            if not inside(x, k * ROW):
                top.add(gdstk.Reference(rail_via, (x, k * ROW)))
        m2[int(2 * x) - 3:int(2 * x) + 4], m3[:, int(2 * x) - 3:int(2 * x) + 4] = True, True
    for j, y in enumerate(ys):
        box(top, MET5, 0, y - .8, SIZE, y + .8)
        top.add(gdstk.Label("VPWR" if j % 2 else "VGND", (1, y), layer=72, texttype=5))
        for i, x in enumerate(xs):
            if i % 2 == j % 2:
                top.add(gdstk.Reference(strap_via, (x, y)))
    for a, b, c, d in keep:
        a, b, c, d = (max(0, int(2 * v)) for v in (a, b, c, d))
        m2[a:c, b:d] = m3[b:d, a:c] = True

    # ---- wires: up or down on met2, across on met3, then met2 again. No two wires share a square
    ins, outs = np.array(ins), rng.permutation(np.array(outs))
    order = np.argsort(ins[:, 1])
    ins = ins[order]
    used, wires = np.zeros(len(ins), bool), 0
    sq = lambda v: int(2 * v)

    def clear(m, i, lo, hi):
        return not m[max(i - 1, 0):i + 2, max(min(lo, hi) - 1, 0):max(lo, hi) + 2].any()

    def take(m, i, lo, hi):
        m[i, min(lo, hi):max(lo, hi) + 1] = True

    for x0, y0 in outs.tolist():
        reach = rng.choice([12, 40, 150], p=[.6, .33, .07])
        lo, hi = np.searchsorted(ins[:, 1], [y0 - reach, y0 + reach])
        if hi <= lo:
            continue
        for k in rng.integers(lo, hi, 30).tolist():
            x1, y1 = ins[k].tolist()
            if used[k] or not 1.5 < abs(x1 - x0) < reach:
                continue
            yt = round(rng.uniform(min(y0, y1), max(y0, y1)) * 2) / 2 + .25
            if (clear(m2, sq(x0), sq(y0), sq(yt)) and clear(m2, sq(x1), sq(y1), sq(yt)) and clear(m3, sq(yt), sq(x0), sq(x1))):
                take(m2, sq(x0), sq(y0), sq(yt)); take(m2, sq(x1), sq(y1), sq(yt)); take(m3, sq(yt), sq(x0), sq(x1))
                for x, y in ((x0, y0), (x1, y1)):
                    top.add(gdstk.Reference(pin_via, (x, y)), gdstk.Reference(turn_via, (x, yt)))
                    box(top, MET2, x - .1, min(y, yt), x + .1, max(y, yt))
                box(top, MET3, min(x0, x1), yt - .15, max(x0, x1), yt + .15)
                used[k] = True
                wires += 1
                break
    out.parent.mkdir(parents=True, exist_ok=True)
    lib.write_gds(str(out), timestamp=__import__("datetime").datetime(2020, 1, 1))
    print(f"{out}: {placed:,} standard cells, {len(blocks)} blocks, {wires:,} wires, {out.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent / "out" / "big_chip.gds")
