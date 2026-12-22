"""Full-custom SKY130 layout of Div2_top_sym, drawn shape by shape.

Run (after `source ../env.sh`):   klayout -b -r layout/draw_div2.py
Output:                           layout/div2_top_sym.gds

No standard cells are used. A cell is a row of gate COLUMNS on one strip of
N diffusion and one strip of P diffusion:
  column k (1..n)   = one vertical poly gate, centred at (k-0.5)*P
  diffusion i (0..n) = source/drain between two gates, centred at i*P
All numbers are in um. They follow the SKY130 design rules.
"""
import os
import pya

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "div2_top_sym.gds")

# ---------------------------------------------------------------- layers
LAY = dict(nwell=(64, 20), diff=(65, 20), tap=(65, 44), poly=(66, 20),
           licon=(66, 44), npc=(95, 20), nsdm=(93, 44), psdm=(94, 20),
           li=(67, 20), mcon=(67, 44), m1=(68, 20), via=(68, 44),
           m2=(69, 20), via2=(69, 44), m3=(70, 20), bnd=(235, 4),
           li_pin=(67, 16), li_lab=(67, 5), m1_pin=(68, 16), m1_lab=(68, 5),
           m3_pin=(70, 16), m3_lab=(70, 5))

# ---------------------------------------------------------------- floorplan
P = 0.52                    # gate pitch (minimum with contacts is 0.43)
L = 0.15                    # gate length (SKY130 minimum)
H = 4.00                    # DVSS rail centre -> DVDD rail centre
TAP = 0.15                  # half height of the tap strips
N0, N1 = 0.75, 1.40         # N diffusion, W = 0.65
P0, P1 = 2.60, 3.25         # P diffusion, W = 0.65
YDN, YDP = 0.475, 3.570     # gate contacts of the OFF dummies (N, P)
YIN = 1.905                 # gate contacts of the signal gates
YOUT = 2.325                # li strap that joins the P drains
NW0 = 2.10                  # bottom of the N-well
EXT = 0.13                  # poly past diffusion


def col(k):
    return (k - 0.5) * P


ly = pya.Layout()
ly.dbu = 0.001
LI = {n: ly.layer(*v) for n, v in LAY.items()}


class Cell:
    """A thin wrapper: rectangles, vias and labels in um."""

    def __init__(self, name):
        self.c = ly.create_cell(name)

    def r(self, layer, x0, y0, x1, y1):
        b = pya.DBox(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        self.c.shapes(LI[layer]).insert(b)

    def sq(self, layer, x, y, w, h=None):
        h = w if h is None else h
        self.r(layer, x - w / 2, y - h / 2, x + w / 2, y + h / 2)

    def h(self, layer, x0, x1, y, w):      # horizontal wire, square ends
        self.r(layer, min(x0, x1) - w / 2, y - w / 2, max(x0, x1) + w / 2, y + w / 2)

    def v(self, layer, x, y0, y1, w):      # vertical wire
        self.r(layer, x - w / 2, min(y0, y1) - w / 2, x + w / 2, max(y0, y1) + w / 2)

    def li_m1(self, x, y):
        self.sq("mcon", x, y, 0.17)
        self.sq("m1", x, y, 0.23, 0.29)

    def m1_m2(self, x, y):
        self.sq("via", x, y, 0.15)
        self.sq("m1", x, y, 0.32, 0.26)
        self.sq("m2", x, y, 0.28, 0.32)

    def m2_m3(self, x, y):
        self.sq("via2", x, y, 0.20)
        self.sq("m2", x, y, 0.28, 0.37)
        self.sq("m3", x, y, 0.34)

    def label(self, metal, text, x, y, w=0.17):
        self.sq(metal + "_pin", x, y, w)
        self.c.shapes(LI[metal + "_lab"]).insert(pya.DText(text, x, y))

    def put(self, child, x=0.0, y=0.0, mx=False, my=False):
        """mx: mirror top-bottom (about y=0). my: mirror left-right (about x=0)."""
        rot, mir = {(False, False): (0, False), (True, False): (0, True),
                    (False, True): (2, True), (True, True): (2, False)}[(mx, my)]
        self.c.insert(pya.DCellInstArray(child.c.cell_index(), pya.DTrans(rot, mir, x, y)))


# ---------------------------------------------------------------- one gate row
def gate_row(name, ngate, pgate, nsd, psd, inputs):
    """ngate/pgate: net of each gate ('-' = OFF dummy).
    nsd/psd: net of each diffusion ('0' = own rail, '.' = internal, no contact).
    inputs: [(net, first P column, last P column, contact x)]"""
    n = len(ngate)
    W = n * P
    c = Cell(name)
    # --- body: taps, rails, diffusion, implants, well
    for y, tap_imp in ((0.0, "psdm"), (H, "nsdm")):
        c.r("tap", -0.205, y - TAP, W + 0.205, y + TAP)
        c.r(tap_imp, -0.33, y - TAP - 0.125, W + 0.33, y + TAP + 0.125)
        c.r("li", -0.165, y - TAP, W + 0.165, y + TAP)
        c.r("m1", -0.165, y - 0.24, W + 0.165, y + 0.24)
        for i in range(n + 1):
            c.sq("licon", i * P, y, 0.17)
            c.sq("mcon", i * P, y, 0.17)
    for y0, y1, imp in ((N0, N1, "nsdm"), (P0, P1, "psdm")):
        c.r("diff", -0.145, y0, W + 0.145, y1)
        c.r(imp, -0.33, y0 - 0.125, W + 0.33, y1 + 0.125)
    c.r("nwell", -0.385, NW0, W + 0.385, H + TAP + 0.18)
    c.r("bnd", 0, 0, W, H)
    # --- source/drain contacts, and li to the rail or towards the middle
    for nets, y0, y1, rail in ((nsd, N0, N1, 0.0), (psd, P0, P1, H)):
        for i, net in enumerate(nets):
            if net == ".":
                continue
            for yc in (y0 + 0.155, y1 - 0.155):
                c.sq("licon", i * P, yc, 0.17)
            a, b = y0 - 0.01, y1 + 0.01
            if net == "0":
                a, b = min(a, rail), max(b, rail)
            elif rail == 0.0:
                b = YOUT + 0.085            # N drain goes up to the strap
            else:
                a = YOUT - 0.085            # P drain goes down to it
            c.r("li", i * P - 0.085, a, i * P + 0.085, b)
    outs = [i for i, s in enumerate(psd) if s == "OUT"]
    if outs:
        c.r("li", outs[0] * P - 0.085, YOUT - 0.085, outs[-1] * P + 0.085, YOUT + 0.085)
    # --- gates
    for k in range(1, n + 1):
        x, gn, gp = col(k), ngate[k - 1], pgate[k - 1]
        if gn != "-" and gn == gp:
            c.r("poly", x - L / 2, N0 - EXT, x + L / 2, P1 + EXT)
            continue
        assert gn == "-", "an N signal gate must share its column with the P gate"
        c.r("poly", x - L / 2, YDN, x + L / 2, N1 + EXT)
        dummy(c, x, k, YDN, nsd)
        if gp == "-":
            c.r("poly", x - L / 2, P0 - EXT, x + L / 2, YDP)
            dummy(c, x, k, YDP, psd)
        else:
            c.r("poly", x - L / 2, YIN - 0.165, x + L / 2, P1 + EXT)
    # --- signal gate contacts: one poly strap per finger group
    for net, k0, k1, xc in inputs:
        c.r("poly", col(k0) - L / 2, YIN - 0.165, col(k1) + L / 2, YIN + 0.165)
        c.sq("poly", xc, YIN, 0.27, 0.33)
        c.sq("licon", xc, YIN, 0.17)
        c.sq("npc", xc, YIN, 0.37)
        c.sq("li", xc, YIN, 0.17, 0.33)
        c.label("li", net, xc, YIN)
    if outs:
        c.label("li", "OUT", outs[0] * P, YOUT)
    c.label("m1", "DVSS", P, 0.0)
    c.label("m1", "DVDD", P, H)
    c.W = W
    return c


def dummy(c, x, k, y, sd):
    """Contact an OFF gate and tie it to the rail through its power neighbours."""
    c.sq("poly", x, y, 0.27, 0.33)
    c.sq("licon", x, y, 0.17)
    c.r("npc", x - P / 2, y - 0.185, x + P / 2, y + 0.185)
    left = (k - 1) * P if sd[k - 1] == "0" else x - 0.165
    right = k * P if sd[k] == "0" else x + 0.165
    c.r("li", left, y - 0.085, right, y + 0.085)


O = "OUT"
SH = 0.08       # the contact steps aside so the li OUT bar can pass between gates
inv = gate_row("div_inv_2x", ["-", "IN", "-", "-"], ["-", "IN", "IN", "-"],
               ["0", "0", O, "0", "0"], ["0", "0", O, "0", "0"],
               [("IN", 2, 3, col(2) - SH)])
nand2 = gate_row("div_nand2_2x", list("--BA--"), list("-BBAA-"),
                 ["0", "0", "0", ".", O, "0", "0"], ["0", "0", O, "0", O, "0", "0"],
                 [("B", 2, 3, 2 * P), ("A", 4, 5, col(4) - SH)])
nand4 = gate_row("div_nand2_4x", list("--BA--AB--"), list("-BBAAAABB-"),
                 ["0", "0", "0", ".", O, "0", O, ".", "0", "0", "0"],
                 ["0", "0", O, "0", O, "0", O, "0", O, "0", "0"],
                 [("B", 2, 3, 2 * P), ("A", 4, 7, 5 * P), ("B", 8, 9, 8 * P)])
for x in (2 * P, 8 * P):                    # join the two B groups in met1
    nand4.li_m1(x, YIN)
    nand4.v("m1", x, YIN, YOUT, 0.14)
nand4.h("m1", 2 * P, 8 * P, YOUT, 0.14)
edge = gate_row("div_edge", ["-", "-"], ["-", "-"], ["0"] * 3, ["0"] * 3, [])

endcap = Cell("div_endcap")                 # poly-only dummies past the rows
for k in (1, 2):
    endcap.r("poly", col(k) - L / 2, -1.15, col(k) + L / 2, -0.25)
endcap.r("bnd", 0, -1.40, 2 * P, 0)

# ---------------------------------------------------------------- gated SR latch
# columns: inv 0-4 | nand2 4-10 | nand4 10-20 | nand4 20-30 | nand2 mirrored 30-36
T1, T2, TQ = 1.50, 1.10, 2.72               # met1 tracks
Y_CK, Y_DB = 1.50, YOUT                     # met3 tracks
X_D = 3.60
lat = Cell("div_gated_sr_latch")
lat.put(inv, 0)
lat.put(nand2, 4 * P)
lat.put(nand4, 10 * P)
lat.put(nand4, 20 * P)
lat.put(nand2, 36 * P, my=True)
xIN, xA1, xA2 = col(2) - SH, 4 * P + col(4) - SH, 36 * P - (col(4) - SH)
# D: inverter input and first NAND, met1 only
for x in (xIN, xA1):
    lat.li_m1(x, YIN)
    lat.v("m1", x, T2, YIN, 0.14)
lat.h("m1", xIN, xA1, T2, 0.14)
# SB and RB: NAND2x OUT -> NAND4x A (mirror images of each other)
for xo, xa in ((8 * P, 15 * P), (32 * P, 25 * P)):
    lat.li_m1(xo, T1)
    lat.h("m1", xo, xa, T1, 0.14)
    lat.v("m1", xa, T1, YIN, 0.14)
    lat.li_m1(xa, YIN)
# Q: over the P side.  QB: over the N side.  They cross without touching.
lat.li_m1(18 * P, TQ)
lat.h("m1", 18 * P, 22 * P, TQ, 0.14)
lat.v("m1", 22 * P, YOUT, TQ, 0.14)
lat.li_m1(24 * P, T2)
lat.h("m1", 24 * P, 18 * P, T2, 0.14)
lat.v("m1", 18 * P, T2, YIN, 0.14)
# CK (met3): the two NAND2x B pins
for x in (6 * P, 34 * P):
    lat.li_m1(x, YIN)
    lat.m1_m2(x, YIN)
    lat.v("m2", x, Y_CK, YIN, 0.28)
    lat.m2_m3(x, Y_CK)
lat.h("m3", 6 * P, 34 * P, Y_CK, 0.34)
# DB (met3): inverter OUT -> far NAND2x A
lat.li_m1(2 * P, YOUT)
lat.m1_m2(2 * P, YOUT)
lat.m2_m3(2 * P, YOUT)
lat.li_m1(xA2, YIN)
lat.m1_m2(xA2, YIN)
lat.v("m2", xA2, YIN, Y_DB, 0.28)
lat.m2_m3(xA2, Y_DB)
lat.h("m3", 2 * P, xA2, Y_DB, 0.34)
lat.label("m1", "D", 2.0, T2, 0.14)
lat.label("m1", "Q", 20 * P, TQ, 0.14)
lat.label("m1", "QB", 21 * P, T2, 0.14)
lat.label("m1", "SB", 11 * P, T1, 0.14)
lat.label("m1", "RB", 29 * P, T1, 0.14)
lat.label("m3", "CK", 20 * P, Y_CK, 0.3)
lat.label("m3", "DB", 20 * P, Y_DB, 0.3)
lat.label("m1", "DVSS", 20 * P, 0.0)
lat.label("m1", "DVDD", 20 * P, H)

# ---------------------------------------------------------------- top: two mirrored rows
top = Cell("div2_top_sym")
Y2 = 2 * H
for y, mx in ((0.0, False), (Y2, True)):
    top.put(edge, -2 * P, y, mx)
    top.put(lat, 0, y, mx)
    top.put(inv, 36 * P, y, mx)
    top.put(edge, 40 * P, y, mx)
    for k in range(22):
        top.put(endcap, (-2 + 2 * k) * P, y, mx)


def up(y):
    return Y2 - y


XE = 42 * P + 0.40                          # right edge, where the clock pins sit
XV = 19.10                                  # met2 column for CKIN and CK1
XO = 38 * P                                 # clock inverter outputs
Y_FB, Y_Q1 = 0.80, 3.20                     # met3 tracks
# latch1.Q -> latch2.D
top.li_m1(14 * P, 3.12)
top.m1_m2(14 * P, 3.12)
top.v("m2", 14 * P, 3.12, Y_Q1, 0.28)
top.m2_m3(14 * P, Y_Q1)
top.h("m3", X_D, 14 * P, Y_Q1, 0.34)
top.m2_m3(X_D, Y_Q1)
top.v("m2", X_D, Y_Q1, up(T2), 0.28)
top.m1_m2(X_D, up(T2))
# latch2.QB -> latch1.D (the divide-by-2 feedback)
top.m1_m2(12 * P, up(YIN))
top.v("m2", 12 * P, Y_FB, up(YIN), 0.28)
top.m2_m3(12 * P, Y_FB)
top.h("m3", X_D, 12 * P, Y_FB, 0.34)
top.m2_m3(X_D, Y_FB)
top.v("m2", X_D, Y_FB, T2, 0.28)
top.m1_m2(X_D, T2)
# CK1 = first inverter OUT -> latch1.CK, and -> second inverter IN
# CK2 = second inverter OUT -> latch2.CK
for f in (lambda y: y, up):
    top.li_m1(XO, f(YOUT))
    top.m1_m2(XO, f(YOUT))
    top.v("m2", XO, f(YOUT), f(Y_CK), 0.28)
    top.m2_m3(XO, f(Y_CK))
    top.h("m3", 34 * P, XO, f(Y_CK), 0.34)
    top.li_m1(36 * P + xIN, f(YIN))         # inverter IN, brought out to XV
    top.h("m1", XV, 36 * P + xIN, f(YIN), 0.26)
    top.m1_m2(XV, f(YIN))
Y_C1 = 2.80
top.li_m1(XO, Y_C1)
top.h("m1", XV, XO, Y_C1, 0.14)
top.m1_m2(XV, Y_C1)
top.v("m2", XV, Y_C1, up(YIN), 0.28)
# CKIN and CKOUT: met3 to the right edge
top.v("m2", XV, Y_FB, YIN, 0.28)
top.m2_m3(XV, Y_FB)
top.h("m3", XV, XE, Y_FB, 0.34)
top.m1_m2(28 * P, up(YIN))
top.v("m2", 28 * P, up(YIN), up(Y_FB), 0.28)
top.m2_m3(28 * P, up(Y_FB))
top.h("m3", 28 * P, XE, up(Y_FB), 0.34)
# DVSS straps join the bottom and top rails
for x in (10 * P, 30 * P):
    top.r("m2", x - 0.30, -0.24, x + 0.30, Y2 + 0.24)
    for y in (0.0, Y2):
        for dx in (-0.16, 0.16):
            top.sq("via", x + dx, y, 0.15)
top.label("m3", "CKIN", XE - 0.1, Y_FB, 0.3)
top.label("m3", "CKOUT", XE - 0.1, up(Y_FB), 0.3)
top.label("m1", "DVSS", 39.5 * P, 0.0, 0.3)
top.label("m1", "DVDD", 39.5 * P, H, 0.3)
top.r("bnd", -2 * P, -1.40, 42 * P, Y2 + 1.40)

grid = [s for ci in ly.each_cell() for li in ly.layer_indexes()
        for s in ci.shapes(li).each() if s.is_box()
        and any(v % 5 for v in (s.box.left, s.box.bottom, s.box.right, s.box.top))]
assert not grid, "off the 5 nm grid: %s" % grid[:3]
ly.write(OUT)
b = top.c.dbbox()
print("wrote %s  (%.2f x %.2f um)" % (OUT, b.width(), b.height()))
