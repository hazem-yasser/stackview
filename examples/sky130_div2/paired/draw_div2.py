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
YDN, YDP = 0.475, 3.570     # contacts of the OFF dummies (N, P)
YC = 1.745                  # contacts of the signal gates
YS = 2.375                  # poly strap that pairs two P fingers, just under the P diffusion
YA, YO, YM = 2.16, 2.925, 1.075   # met1 bars: A, OUT, middle node of the NMOS stacks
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


# ---------------------------------------------------------------- the common body of every cell
def body(name, n, nsd, psd):
    """Taps, rails, diffusion, implants, well, and the source/drain contacts.
    nsd/psd: net of each diffusion ('0' = own rail, '.' = shared node, no contact)."""
    W = n * P
    c = Cell(name)
    c.W = W
    for y, imp in ((0.0, "psdm"), (H, "nsdm")):
        c.r("tap", -0.205, y - TAP, W + 0.205, y + TAP)
        c.r(imp, -0.33, y - TAP - 0.125, W + 0.33, y + TAP + 0.125)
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
    for nets, y0, y1, rail in ((nsd, N0, N1, 0.0), (psd, P0, P1, H)):
        for i, net in enumerate(nets):
            if net == ".":
                continue
            for yc in (y0 + 0.155, y1 - 0.155):
                c.sq("licon", i * P, yc, 0.17)
            a, b = y0 - 0.01, y1 + 0.01
            if net == "0":
                a, b = min(a, rail), max(b, rail)
            c.r("li", i * P - 0.085, a, i * P + 0.085, b)
    c.label("m1", "DVSS", P, 0.0)
    c.label("m1", "DVDD", P, H)
    return c


def dummies(c, side, k0, k1, at):
    """OFF gates k0..k1 share one poly bar, contacted on the li lines that already go to the rail.
    at: diffusion positions of those contacts."""
    y = YDN if side == "N" else YDP
    for k in range(k0, k1 + 1):
        if side == "N":
            c.r("poly", col(k) - L / 2, y, col(k) + L / 2, N1 + EXT)
        else:
            c.r("poly", col(k) - L / 2, P0 - EXT, col(k) + L / 2, y)
    xs = [i * P for i in at]
    c.r("poly", min(col(k0) - L / 2, xs[0] - 0.135), y - 0.165, max(col(k1) + L / 2, xs[-1] + 0.135), y + 0.165)
    c.r("npc", xs[0] - 0.185, y - 0.185, xs[-1] + 0.185, y + 0.185)
    for x in xs:
        c.sq("licon", x, y, 0.17)


def gate_contact(c, x, y, w, h):
    c.sq("poly", x, y, w, h)
    c.sq("licon", x, y, 0.17)
    c.sq("npc", x, y, 0.37)


def pair(c, kn, kp, xc):
    """One input of a NAND: gate kn runs through N and P, gate kp is P only.
    A thin poly strap under the P diffusion joins them; one contact steps aside at xc."""
    c.r("poly", col(kn) - L / 2, N0 - EXT, col(kn) + L / 2, P1 + EXT)
    c.r("poly", col(kp) - L / 2, YS - L / 2, col(kp) + L / 2, P1 + EXT)
    c.r("poly", col(min(kn, kp)) - L / 2, YS - L / 2, col(max(kn, kp)) + L / 2, YS + L / 2)
    gate_contact(c, xc, YC, 0.27, 0.33)


XB, XA = 1.24, 1.74         # contact x of B and A inside a NAND
O = "OUT"

# ---------------------------------------------------------------- inverter
inv = body("div_inv_2x", 4, ["0", "0", O, "0", "0"], ["0", "0", O, "0", "0"])
dummies(inv, "N", 1, 1, [0]); dummies(inv, "P", 1, 1, [0])
dummies(inv, "N", 4, 4, [4]); dummies(inv, "P", 4, 4, [4])
inv.r("poly", col(3) - L / 2, YDN, col(3) + L / 2, N1 + EXT)        # single OFF finger beside OUT
gate_contact(inv, col(3) + 0.08, YDN, 0.27, 0.33)
inv.r("li", col(3) - 0.085, YDN - 0.085, 3 * P, YDN + 0.085)
XI0, XI1, YNI, YPI, YI = col(2) - 0.08, col(3) + 0.08, YC, 2.225, 1.985
inv.r("poly", col(2) - L / 2, N0 - EXT, col(2) + L / 2, YNI)
for k, x in ((2, XI0), (3, XI1)):
    inv.r("poly", col(k) - L / 2, YPI, col(k) + L / 2, P1 + EXT)
    gate_contact(inv, x, YPI, 0.33, 0.27)
    inv.li_m1(x, YI)
gate_contact(inv, XI0, YNI, 0.33, 0.27)
inv.r("npc", XI0 - 0.185, YNI - 0.185, XI0 + 0.185, YPI + 0.185)   # one npc for both contacts
inv.r("li", XI0 - 0.085, YNI - 0.165, XI0 + 0.085, YPI + 0.165)
inv.r("li", XI1 - 0.085, YI - 0.165, XI1 + 0.085, YPI + 0.165)
inv.r("m1", XI0 - 0.115, YI - 0.145, XI1 + 0.115, YI + 0.145)       # joins the two halves of IN
inv.r("li", 2 * P - 0.085, N1, 2 * P + 0.085, P0)
inv.label("li", "IN", XI0, YI)
inv.label("li", "OUT", 2 * P, YI)

# ---------------------------------------------------------------- NAND 2x
nand2 = body("div_nand2_2x", 6, ["0", "0", "0", ".", O, "0", "0"], ["0", "0", O, "0", O, "0", "0"])
dummies(nand2, "N", 1, 2, [0]); dummies(nand2, "N", 5, 6, [6])
dummies(nand2, "P", 1, 1, [0]); dummies(nand2, "P", 6, 6, [6])
pair(nand2, 3, 2, XB); pair(nand2, 4, 5, XA)
nand2.r("npc", XB - 0.185, YC - 0.185, XA + 0.185, YC + 0.185)
nand2.r("li", 2 * P - 0.085, YC - 0.085, XB + 0.165, YC + 0.085)    # B, brought out to the left
nand2.r("li", XA - 0.085, 1.165, XA + 0.085, YC + 0.165)            # A, brought down
nand2.r("li", 4 * P - 0.085, N1, 4 * P + 0.085, P0)                 # OUT: L-shaped li
nand2.r("li", 2 * P - 0.085, YA - 0.07, 4 * P + 0.085, YA + 0.10)
nand2.r("li", 2 * P - 0.085, YA - 0.07, 2 * P + 0.085, P0)
nand2.label("li", "B", 2 * P, YC)
nand2.label("li", "A", XA, 1.25)
nand2.label("li", "OUT", 4 * P, YA)

# ---------------------------------------------------------------- NAND 4x: two mirrored halves
nand4 = body("div_nand2_4x", 10, ["0", "0", "0", "mid", O, "0", O, "mid", "0", "0", "0"],
             ["0", "0", O, "0", O, "0", O, "0", O, "0", "0"])
W4 = 10 * P
dummies(nand4, "N", 1, 2, [0, 1]); dummies(nand4, "N", 9, 10, [9, 10])
dummies(nand4, "N", 5, 6, [5])
dummies(nand4, "P", 1, 1, [0]); dummies(nand4, "P", 10, 10, [10])
pair(nand4, 3, 2, XB); pair(nand4, 4, 5, XA)
pair(nand4, 7, 6, W4 - XA); pair(nand4, 8, 9, W4 - XB)
for m in (lambda x: x, lambda x: W4 - x):
    nand4.r("npc", m(XB - 0.185), YC - 0.185, m(XA + 0.185), YC + 0.185)
    nand4.r("li", m(2 * P - 0.085), YC - 0.085, m(XB + 0.165), YC + 0.085)
    nand4.r("li", m(XA - 0.085), YC - 0.165, m(XA + 0.085), YA + 0.085)
    nand4.r("li", m(4 * P - 0.085), N1, m(4 * P + 0.085), P0)
    nand4.li_m1(m(2 * P), YC)
    nand4.li_m1(m(XA), YA)
    nand4.li_m1(m(3 * P), YM)
    nand4.li_m1(m(2 * P), YO)
    nand4.li_m1(m(4 * P), YO)
nand4.h("m1", 2 * P, 8 * P, YO, 0.14)       # OUT
nand4.h("m1", XA, W4 - XA, YA, 0.14)        # A
nand4.h("m1", 2 * P, 8 * P, YC, 0.14)       # B
nand4.h("m1", 3 * P, 7 * P, YM, 0.14)       # middle node of the two NMOS stacks
nand4.label("li", "B", 2 * P, YC)
nand4.label("li", "A", XA, YA)
nand4.label("li", "OUT", 4 * P, YA)

# ---------------------------------------------------------------- edge cell and poly end caps
edge = body("div_edge", 2, ["0"] * 3, ["0"] * 3)
dummies(edge, "N", 1, 2, [0, 2]); dummies(edge, "P", 1, 2, [0, 2])

endcap = Cell("div_endcap")                 # poly-only dummies past the rows
for k in (1, 2):
    endcap.r("poly", col(k) - L / 2, -1.15, col(k) + L / 2, -0.25)
endcap.r("bnd", 0, -1.40, 2 * P, 0)

# ---------------------------------------------------------------- gated SR latch
# columns: inv 0-4 | nand2 4-10 | nand4 10-20 | nand4 20-30 | nand2 mirrored 30-36
# met2 is vertical, met3 is horizontal. met3 tracks, bottom to top:
TFB, TQ, TDB, TQB, TCK, TQT = 0.55, 1.19, 1.83, 2.47, 3.11, 3.75
YD = 0.80                                   # met1 wire of D
MID = 20 * P                                # centre line between the two NAND4
XQB, XQ = MID - 2.60, MID - 1.56            # met2 drops, mirrored about the centre
lat = Cell("div_gated_sr_latch")
lat.put(inv, 0)
lat.put(nand2, 4 * P)
lat.put(nand4, 10 * P)
lat.put(nand4, 20 * P)
lat.put(nand2, 36 * P, my=True)


def drop(c, x, y1, y3):
    """met1 at y1 -> met2 -> met3 at y3"""
    c.m1_m2(x, y1)
    c.v("m2", x, y1, y3, 0.28)
    c.m2_m3(x, y3)


# D: inverter IN -> first NAND A, a met1 wire along the bottom
xA1, xA2 = 4 * P + XA, 36 * P - XA
lat.v("m1", XI0, YD, YI, 0.20)
lat.h("m1", XI0, xA1, YD, 0.20)
lat.v("m1", xA1, YD, 1.25, 0.20)
lat.li_m1(xA1, 1.25)
# SB, RB: NAND2x OUT straight into the A bar of its NAND4x
for xo, xa in ((8 * P, 10 * P + XA), (32 * P, 30 * P - XA)):
    lat.li_m1(xo, YA)
    lat.h("m1", xo, xa, YA, 0.14)
# Q and QB: the cross-coupled pair, met3 bars with met2 drops
drop(lat, XQ, YO, TQ)                       # left OUT bar
drop(lat, 2 * MID - XQ, YC, TQ)             # right B bar
lat.h("m3", XQ, 2 * MID - XQ, TQ, 0.34)
drop(lat, XQB, YC, TQB)                     # left B bar
drop(lat, 2 * MID - XQB, YO, TQB)           # right OUT bar
lat.h("m3", XQB, 2 * MID - XQB, TQB, 0.34)
# DB: inverter OUT -> far NAND2x A
lat.li_m1(2 * P, YO)
drop(lat, 2 * P, YO, TDB)
lat.li_m1(xA2, 1.25)
drop(lat, xA2, 1.25, TDB)
lat.h("m3", 2 * P, xA2, TDB, 0.34)
# CK: both NAND2x B
for x in (6 * P, 34 * P):
    lat.li_m1(x, YC)
    drop(lat, x, YC, TCK)
lat.h("m3", 6 * P, 34 * P, TCK, 0.34)
lat.label("m1", "D", 2.0, YD, 0.14)
lat.label("m3", "Q", MID, TQ, 0.3)
lat.label("m3", "QB", MID + 0.5, TQB, 0.3)
lat.label("m1", "SB", 11 * P, YA, 0.14)
lat.label("m1", "RB", 29 * P, YA, 0.14)
lat.label("m3", "CK", MID, TCK, 0.3)
lat.label("m3", "DB", MID, TDB, 0.3)
lat.label("m1", "DVSS", MID, 0.0)
lat.label("m1", "DVDD", MID, H)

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
XI = 38 * P                                 # centre of the clock inverters
# latch1.Q -> latch2.D: up from the Q drop, left on met3, up on met2 across DVDD
XQD, XFB = 2.40, 3.30
top.v("m2", XQ, YO, TQT, 0.28)
top.m2_m3(XQ, TQT)
top.h("m3", XQD, XQ, TQT, 0.34)
top.m2_m3(XQD, TQT)
top.v("m2", XQD, TQT, up(YD), 0.28)
top.m1_m2(XQD, up(YD))
# latch2.QB -> latch1.D: the feedback, down the centre line
top.m2_m3(MID, up(TQB))
top.v("m2", MID, TFB, up(TQB), 0.28)
top.m2_m3(MID, TFB)
top.h("m3", XFB, MID, TFB, 0.34)
drop(top, XFB, YD, TFB)
# clock inverters: OUT up to the CK track of their own row
for f in (lambda y: y, up):
    top.li_m1(XI, f(YO))
    drop(top, XI, f(YO), f(TCK))
    top.h("m3", 34 * P, XI, f(TCK), 0.34)
# CK1 -> second inverter IN
XC = XI + 0.44
top.h("m3", XI, XC, TCK, 0.34)
top.m2_m3(XC, TCK)
top.v("m2", XC, TCK, up(YI), 0.28)
top.m1_m2(XC, up(YI))
top.r("m1", XI, up(YI) - 0.145, XC + 0.16, up(YI) + 0.145)
# CKIN and CKOUT: met3 to the right edge
drop(top, XI, YI, TFB)
top.h("m3", XI, XE, TFB, 0.34)
top.h("m3", 2 * MID - XQ, XE, up(TQ), 0.34)
# DVSS straps join the bottom and top rails
for x in (10 * P, 30 * P):
    top.r("m2", x - 0.30, -0.24, x + 0.30, Y2 + 0.24)
    for y in (0.0, Y2):
        for dx in (-0.16, 0.16):
            top.sq("via", x + dx, y, 0.15)
top.label("m3", "CKIN", XE - 0.1, TFB, 0.3)
top.label("m3", "CKOUT", XE - 0.1, up(TQ), 0.3)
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
