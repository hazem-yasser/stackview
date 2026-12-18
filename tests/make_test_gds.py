#!/usr/bin/env python3
"""Make a small synthetic GDS with SKY130 layer numbers, to test stackview.

NOT a real or DRC-clean layout: a rough inverter cell (NW, OD, PO, CO, M1,
implants, pins, text, prBoundary), used 2x in a top cell joined by M2 with
VIA1, plus one array reference and one unknown layer (200;0).
"""
import sys
from pathlib import Path

import gdstk

R = gdstk.rectangle


def inverter() -> gdstk.Cell:
    c = gdstk.Cell("INV_T")
    c.add(R((-0.3, 1.4), (1.9, 3.2), layer=64, datatype=20))       # NW
    c.add(R((0.2, 0.3), (1.4, 0.9), layer=65, datatype=20))        # OD nmos
    c.add(R((0.2, 1.9), (1.4, 2.8), layer=65, datatype=20))        # OD pmos
    c.add(R((0.75, 0.1), (0.85, 3.0), layer=66, datatype=20))     # PO gate
    c.add(R((0.65, 1.3), (1.0, 1.6), layer=66, datatype=20))      # PO landing pad
    c.add(R((0.0, 1.6), (1.6, 3.0), layer=94, datatype=20))       # PP (ignored)
    c.add(R((0.0, 0.1), (1.6, 1.1), layer=93, datatype=44))       # NP (ignored)
    for x in (0.35, 1.15):                                       # CO on OD
        for y in (0.5, 2.2, 2.5):
            c.add(R((x, y), (x + 0.09, y + 0.09), layer=66, datatype=44))
    c.add(R((0.78, 1.40), (0.87, 1.49), layer=66, datatype=44))   # CO on PO
    c.add(R((-0.2, -0.1), (1.8, 0.2), layer=67, datatype=20))     # M1 VSS
    c.add(R((-0.2, 3.0), (1.8, 3.3), layer=67, datatype=20))      # M1 VDD
    c.add(R((0.3, 0.2), (0.49, 0.65), layer=67, datatype=20))     # M1 to VSS
    c.add(R((0.3, 2.15), (0.49, 3.0), layer=67, datatype=20))     # M1 to VDD
    c.add(gdstk.Polygon([(1.1, 0.4), (1.3, 0.4), (1.3, 2.7), (1.1, 2.7)], layer=67, datatype=20))  # M1 out
    c.add(R((0.6, 1.33), (0.95, 1.56), layer=67, datatype=20))    # M1 in
    c.add(R((1.1, 1.3), (1.3, 1.6), layer=67, datatype=16))      # M1 pin (ignored)
    c.add(R((-0.2, -0.1), (1.8, 3.3), layer=235, datatype=4))    # prBoundary (ignored)
    c.add(gdstk.Label("OUT", (1.2, 1.45), layer=67, texttype=5))
    return c


def main(out: Path):
    lib = gdstk.Library("TESTLIB", unit=1e-6, precision=1e-9)
    inv = inverter()
    top = gdstk.Cell("TEST_TOP")
    top.add(gdstk.Reference(inv, (0, 0)))
    top.add(gdstk.Reference(inv, (2.0, 0)))
    top.add(gdstk.Reference(inv, (0, 4.0), columns=3, rows=1, spacing=(2.0, 0)))  # array ref
    # M2 strap from first inverter output to second inverter input, with VIA1 at both ends
    top.add(R((1.1, 1.85), (2.95, 2.05), layer=68, datatype=20))
    top.add(R((1.15, 1.9), (1.25, 2.0), layer=67, datatype=44))
    top.add(R((1.15 + 0.1, 1.33), (1.25 + 0.1, 1.43), layer=67, datatype=44))  # lands on M1 out
    top.add(R((2.65, 1.40), (2.75, 1.50), layer=67, datatype=44))
    top.add(R((2.6, 1.40), (2.8, 2.05), layer=68, datatype=20))
    top.add(gdstk.FlexPath([(0, 3.6), (6, 3.6)], 0.2, layer=68, datatype=20))  # a path, not a polygon
    top.add(R((5.0, 0.0), (5.5, 0.5), layer=200, datatype=0))    # unknown layer
    top.add(gdstk.Label("MID", (2.0, 1.95), layer=68, texttype=5))          # top-level net name on M2
    lib.add(inv, top)
    out.parent.mkdir(parents=True, exist_ok=True)
    lib.write_gds(str(out), timestamp=__import__("datetime").datetime(2026, 1, 1))
    print("wrote", out)


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("test_inv.gds"))
