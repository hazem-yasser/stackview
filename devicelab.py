"""Device lab: small parametric devices (like PCells) on the made-up 'teaching' stack.

Each function returns (gdstk.Cell, facts); facts are the numbers shown next to the 3D view.
Sizes are in um. The spacings are round teaching values, not the rules of any real process.
"""
from __future__ import annotations

import math

L = {k: v for k, v in zip("NWELL DIFF POLY SALBLK CONT M1 V1 M2 V2 M3 VT MTOP".split(), range(201, 213))}
STYLES = {"minimum": (0.10, 0.12), "DFM": (0.16, 0.18), "DFM + analog": (0.24, 0.26)}   # gate-contact space, end cap
CO = 0.10
EPS0 = 8.854e-3          # fF/um


def _cell(name):
    import gdstk
    c = gdstk.Cell(name)
    rect = lambda l, x0, y0, x1, y1: c.add(gdstk.rectangle((x0, y0), (x1, y1), layer=L[l]))
    text = lambda t, l, x, y: c.add(gdstk.Label(t, (x, y), layer=L[l], texttype=5))
    return c, rect, text


def _cuts(rect, layer, x0, y0, x1, y1, size=CO, space=0.12, enc=0.03):
    """Fill a box with square contacts, centred."""
    def line(a, b):
        n = max(1, int((b - a - 2 * enc + space + 1e-9) // (size + space)))
        s = (a + b - (n * size + (n - 1) * space)) / 2
        return [s + i * (size + space) for i in range(n)]
    for x in line(x0, x1):
        for y in line(y0, y1):
            rect(layer, x, y, x + size, y + size)


def mosfet(type="NMOS", W=1.0, L=0.10, NF=2, style="minimum", route="both"):
    W, Lg, NF = float(W), float(L), int(NF)
    c, rect, text = _cell("mosfet")
    sp, cap = STYLES[style]
    sd = CO + 2 * sp                       # diffusion between two gates
    end = CO + sp + 0.06                   # diffusion at the outside
    pitch = Lg + sd
    total = 2 * end + NF * Lg + (NF - 1) * sd
    rect("DIFF", 0, 0, total, W)
    bar0, bar1 = W + cap + 0.10, W + cap + 0.10 + 0.20
    for i in range(NF):
        x = end + i * pitch
        rect("POLY", x, -cap, x + Lg, bar1)
    rect("POLY", end, bar0, end + (NF - 1) * pitch + max(Lg, 0.2), bar1)
    rect("M1", end, bar0, end + (NF - 1) * pitch + max(Lg, 0.2), bar1)
    _cuts(rect, "CONT", end, bar0, end + (NF - 1) * pitch + max(Lg, 0.2), bar1)
    text("G", "M1", end + 0.05, (bar0 + bar1) / 2)
    xs = [0.06 + CO / 2] + [end + i * pitch + Lg + sd / 2 for i in range(NF - 1)] + [total - 0.06 - CO / 2]
    y_s, y_d = -cap - 0.45, -cap - 0.85
    for i, x in enumerate(xs):
        src = i % 2 == 0
        strap = route == "both" or (route == "source" and src) or (route == "drain" and not src)
        rect("M1", x - 0.08, 0, x + 0.08, W)
        _cuts(rect, "CONT", x - 0.08, 0, x + 0.08, W)
        if strap:
            y = y_s if src else y_d
            rect("M2", x - 0.08, y, x + 0.08, 0.2)
            rect("V1", x - 0.05, 0.05, x + 0.05, 0.15)
        text("S" if src else "D", "M1", x, W / 2)
    for on, y, idx in (("source", y_s, 0), ("drain", y_d, 1)):
        mine = xs[idx::2]
        if route in ("both", on) and mine:
            # source and drain straps cross, so the bars sit on M3
            for x in mine:
                rect("V2", x - 0.05, y + 0.05, x + 0.05, y + 0.15)
            rect("M3", mine[0] - 0.1, y, mine[-1] + 0.1, y + 0.2)
    if type == "PMOS":
        rect("NWELL", -0.35, -cap - 0.25, total + 0.35, bar1 + 0.2)
    ns, nd = (NF + 2) // 2, (NF + 1) // 2
    return c, {"Total width": f"{W * NF:.3g} um", "W/L": f"{W * NF / Lg:.3g}",
               "Diffusion size": f"{total:.3g} x {W:.3g} um", "Gate pitch": f"{pitch:.3g} um",
               "Source / drain strips": f"{ns} / {nd}",
               "Same terminal at both ends": "yes (even fingers)" if NF % 2 == 0 else "no (odd fingers)"}


RES = {"salicided P+ poly": (7, False), "P+ poly": (400, True), "N+ poly": (200, True), "high-R poly": (1000, True)}


def resistor(kind="P+ poly", W=0.5, L=5.0, segments=3, connection="series"):
    W, Ls, n = float(W), float(L), int(segments)
    c, rect, text = _cell("resistor")
    rs, block = RES[kind]
    head, gap = 0.35, 0.35
    for i in range(n):
        y = i * (W + gap)
        rect("POLY", -head, y, Ls + head, y + W)
        if block:
            rect("SALBLK", 0, y - 0.08, Ls, y + W + 0.08)
        for x in (-head, Ls):
            rect("M1", x, y, x + head, y + W)
            _cuts(rect, "CONT", x, y, x + head, y + W)
    H = (n - 1) * (W + gap) + W
    if connection == "parallel":
        rect("M1", -head, 0, 0, H)
        rect("M1", Ls, 0, Ls + head, H)
        text("A", "M1", -head / 2, W / 2)
        text("B", "M1", Ls + head / 2, W / 2)
    else:
        for i in range(n - 1):
            x = Ls if i % 2 == 0 else -head
            rect("M1", x, i * (W + gap), x + head, (i + 1) * (W + gap) + W)
        text("A", "M1", -head / 2, W / 2)
        text("B", "M1", (Ls if n % 2 else -head) + head / 2, H - W / 2)
    one = rs * Ls / W
    r = one * n if connection == "series" else one / n
    return c, {"Sheet resistance": f"{rs} ohm/sq (typical textbook value)", "Squares per segment": f"{Ls / W:.3g}",
               "One segment": f"{one:.4g} ohm", "Total, bodies only": f"{r:.4g} ohm",
               "Silicide block": "yes" if block else "no", "Size": f"{Ls + 2 * head:.3g} x {H:.3g} um"}


def mom(fingers=8, L=4.0, W=0.10, S=0.10, layers=3):
    n, Lf, W, S, m = int(fingers), float(L), float(W), float(S), int(layers)
    c, rect, text = _cell("mom_capacitor")
    bar, p = 0.3, W + S
    X = n * p - S
    names, vias = ["M1", "M2", "M3"][:m], ["V1", "V2"][:m - 1]
    for name in names:
        rect(name, 0, -S - bar, X, -S)
        rect(name, 0, Lf + S, X, Lf + S + bar)
        for i in range(n):
            x = i * p
            if i % 2 == 0:
                rect(name, x, -S - 0.01, x + W, Lf)
            else:
                rect(name, x, 0, x + W, Lf + S + 0.01)
    for v in vias:
        _cuts(rect, v, 0, -S - bar, X, -S, space=0.2)
        _cuts(rect, v, 0, Lf + S, X, Lf + S + bar, space=0.2)
    text("PLUS", "M1", 0.1, -S - bar / 2)
    text("MINUS", "M1", 0.1, Lf + S + bar / 2)
    cap = EPS0 * 3.9 * 0.2 * Lf / S * (n - 1) * m
    area = X * (Lf + 2 * (S + bar))
    return c, {"Side-wall capacitance": f"{cap:.4g} fF", "Density": f"{cap / area:.3g} fF/um2",
               "Finger pairs": f"{n - 1} per layer, {m} layers",
               "Model": "parallel plates between fingers, k = 3.9, 0.2 um thick; fringe left out"}


def inductor(turns=3, inner=20.0, W=3.0, S=2.0):
    import gdstk
    n, din, W, S = int(turns), float(inner), float(W), float(S)
    c, rect, text = _cell("inductor")
    p, r = W + S, din / 2 + W / 2
    pts = [(-r, -r)]                              # centre line, from the inside out
    for i in range(n):
        a = r + i * p
        pts += [(a, -a), (a, a), (-a - p, a), (-a - p, -a - p)]     # one turn, ending one pitch further out
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        rect("MTOP", min(x0, x1) - W / 2, min(y0, y1) - W / 2, max(x0, x1) + W / 2, max(y0, y1) + W / 2)
    rect("M3", -r - W / 2 - (n + 1) * p, -r - W / 2, -r + W / 2, -r + W / 2)   # underpass
    _cuts(rect, "VT", -r - W / 2, -r - W / 2, -r + W / 2, -r + W / 2, size=0.5, space=0.5, enc=0.2)
    text("IN", "M3", -r - (n + 1) * p, -r)
    text("OUT", "MTOP", -(r + n * p), -(r + n * p))
    dout = 2 * r + (2 * n - 1) * p + W
    davg, rho = (dout + din) / 2, (dout - din) / (dout + din)
    ind = 2.34 * 4e-7 * math.pi * n * n * davg * 1e-6 / (1 + 2.75 * rho) * 1e9
    wire = sum(abs(x1 - x0) + abs(y1 - y0) for (x0, y0), (x1, y1) in zip(pts, pts[1:]))
    return c, {"Inductance": f"{ind:.3g} nH (modified Wheeler formula, square)", "Outer size": f"{dout:.4g} um",
               "Wire length": f"{wire:.4g} um", "Fill ratio": f"{rho:.2f}",
               "Squares of metal": f"{wire / W:.4g}"}


num = lambda k, label, v, lo, hi, step: dict(k=k, label=label, v=v, min=lo, max=hi, step=step)
pick = lambda k, label, v, options: dict(k=k, label=label, v=v, options=list(options))
LAB = {
    "mosfet": dict(title="MOSFET", make=mosfet, params=[
        pick("type", "Type", "NMOS", ["NMOS", "PMOS"]), pick("style", "Sizing style", "minimum", STYLES),
        num("W", "Finger width", 1.0, .3, 5, .1), num("L", "Length", .1, .06, 1, .02), num("NF", "Fingers", 2, 1, 12, 1),
        pick("route", "S/D straps", "both", ["none", "source", "drain", "both"])],
        notes=["Current flows between source and drain, under the gate. L is the short side of the gate.",
               "With an even number of fingers both ends are the same terminal, so two devices can share an end.",
               "A bigger sizing style moves the contact away from the gate. It costs area and helps yield and matching.",
               "The PMOS sits in an N-well. The NMOS sits in the substrate."]),
    "resistor": dict(title="Poly resistor", make=resistor, params=[
        pick("kind", "Type", "P+ poly", RES), num("W", "Width", .5, .2, 3, .1), num("L", "Length", 5, 1, 30, .5),
        num("segments", "Segments", 3, 1, 10, 1), pick("connection", "Connection", "series", ["series", "parallel"])],
        notes=["R = Rs x L / W for each segment.",
               "The yellow layer blocks silicide, so the poly keeps its own high resistance. The heads stay silicided for good contacts.",
               "Poly sits on the field oxide, so it couples less to the substrate than a diffusion resistor."]),
    "mom": dict(title="MOM capacitor", make=mom, params=[
        num("fingers", "Fingers", 8, 2, 30, 1), num("L", "Finger length", 4, 1, 20, .5), num("W", "Finger width", .1, .06, .5, .02),
        num("S", "Spacing", .1, .06, .5, .02), num("layers", "Metal layers", 3, 1, 3, 1)],
        notes=["The capacitance is between the side walls of neighbouring fingers.", "It needs no extra mask.",
               "Smaller spacing and more metal layers give more capacitance in the same area."]),
    "inductor": dict(title="Spiral inductor", make=inductor, params=[
        num("turns", "Turns", 3, 1, 8, 1), num("inner", "Inner opening", 20, 5, 100, 1), num("W", "Wire width", 3, 1, 12, .5),
        num("S", "Spacing", 2, 1, 6, .5)],
        notes=["The spiral is on the thick top metal, to keep its resistance low.",
               "The inner end leaves through a lower metal, the underpass.",
               "Inductors are large: compare the outer size with a transistor."]),
}


def clean(device: str, given: dict) -> dict:
    """Keep only known parameters, inside their limits."""
    out = {}
    for p in LAB[device]["params"]:
        v = given.get(p["k"], p["v"])
        if "options" in p:
            out[p["k"]] = v if v in p["options"] else p["v"]
        else:
            v = float(v)
            if not math.isfinite(v):
                v = p["v"]
            out[p["k"]] = min(p["max"], max(p["min"], v))
    return out


def build(device: str, given: dict, path):
    import gdstk
    params = clean(device, given)
    cell, facts = LAB[device]["make"](**params)
    lib = gdstk.Library("device_lab", unit=1e-6, precision=1e-9)
    lib.add(cell)
    lib.write_gds(str(path))
    return params, facts
