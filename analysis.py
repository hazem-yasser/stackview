"""Measurements on a layout that stackview has already read.

Everything here is geometry: it helps you look and compare. It is not DRC, LVS or PEX.
"""
from __future__ import annotations

import dataclasses
import math
from pathlib import Path

import numpy as np

import stackview as sv

EPS = 0.004      # um: how far outside a channel edge we look for its source / drain


def _bb(p):
    return float(p[:, 0].min()), float(p[:, 1].min()), float(p[:, 0].max()), float(p[:, 1].max())


# ------------------------------------------------------------------ transistors
def devices(model: sv.Model, stack: sv.Stack) -> list[dict]:
    """A transistor is where poly crosses diffusion. L is the distance between the two
    diffusion pieces, W is the other side. Fingers with the same type, L, gate and
    source/drain nets are one row."""
    geo, by = model.geo, stack.by_name()
    pieces, pnet = geo["pieces"], geo["nets"]
    wells = sv._Lookup([q for l in stack.layers if l.kind == "well" for q in geo["shapes"].get(l.name, [])])
    name = lambda n: model.nets[n]["name"] if n is not None and n >= 0 else "?"
    win = geo.get("bbox")
    rows: dict[tuple, dict] = {}
    for lname, polys in pieces.items():
        l = by[lname]
        if not l.cut_by:
            continue
        look = sv._Lookup(polys)
        edge = sv.edges(polys, win) if win is not None else [False] * len(polys)
        gates = [(g, sv._Lookup(pieces.get(g, []))) for g in l.cut_by]
        for poly, net, cut in zip(polys, pnet[lname], edge):
            if net >= 0:
                continue                       # source / drain piece, not a channel
            x0, y0, x1, y1 = _bb(poly)
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2

            def side(pt):
                nonlocal cut
                j = look.find(pt)
                if j is not None and edge[j]:  # its source or drain reaches the window edge
                    cut = True
                return pnet[lname][j] if j is not None and pnet[lname][j] >= 0 else None
            we = side((x0 - EPS, cy)), side((x1 + EPS, cy))
            sn = side((cx, y0 - EPS)), side((cx, y1 + EPS))
            horizontal = sum(v is not None for v in we) >= sum(v is not None for v in sn)
            sd = we if horizontal else sn
            length = (x1 - x0) if horizontal else (y1 - y0)
            width = abs(sv.signed_area(poly)) / length if length else 0.0
            gate = None
            for g, gl in gates:
                j = gl.find((cx, cy))
                if j is not None:
                    gate = pnet[g][j]
                    break
            kind = "PMOS" if wells.find((cx, cy)) is not None else "NMOS"
            ds = sorted((name(sd[0]), name(sd[1])))
            key = (kind, round(length, 4), name(gate), *ds, cut)
            r = rows.setdefault(key, {"type": kind, "L": round(length, 4), "gate": name(gate), "sd": ds,
                                      "fingers": 0, "W": 0.0, "boxes": [],
                                      "cut": cut,
                                      "off": ds[0] == ds[1] or name(gate) in ("?", *ds)})
            r["fingers"] += 1
            r["W"] += width
            r["boxes"].append([round(v, 4) for v in (x0, y0, x1, y1)])
    out = sorted(rows.values(), key=lambda r: (r["off"], r["type"], r["gate"], r["sd"], r["cut"]))
    for i, r in enumerate(out):
        r["W"] = round(r["W"], 4)
        r["id"] = i
    return out


# ------------------------------------------------------------------ per layer / per net numbers
def layer_table(model: sv.Model, stack: sv.Stack) -> list[dict]:
    polys = [p for l in stack.layers if not l.is_region for p in model.geo["shapes"].get(l.name, [])]
    if not polys:
        return []
    allp = np.vstack(polys)
    box = float(np.prod(allp.max(0) - allp.min(0)))
    rows = []
    for l in stack.layers:
        ps = model.geo["shapes"].get(l.name, [])
        if l.is_region or not ps:
            continue
        area = sum(abs(sv.signed_area(p)) for p in ps)
        rows.append({"layer": l.name, "kind": l.kind, "shapes": len(ps), "area": round(area, 4),
                     "density": round(100 * area / box, 2)})
    return rows


def net_table(model: sv.Model, stack: sv.Stack) -> list[dict]:
    rows = [{"net": n["name"], "named": n["named"], "shapes": 0, "vias": 0, "metal": 0.0, "layers": [],
             "cut": bool(n.get("cut"))}
            for n in model.nets]
    for l in stack.layers:
        for poly, n in zip(model.geo["pieces"].get(l.name, []), model.geo["nets"].get(l.name, [])):
            if n < 0:
                continue
            r = rows[n]
            r["shapes"] += 1
            if l.is_via:
                r["vias"] += 1
            elif l.kind == "metal":
                r["metal"] += abs(sv.signed_area(poly))
            if l.name not in r["layers"]:
                r["layers"].append(l.name)
    for r in rows:
        r["metal"] = round(r["metal"], 4)
    return [r for r in rows if r["named"]] + [r for r in rows if not r["named"]]


# ------------------------------------------------------------------ resistance between two points
def _inside(pts, poly):
    import gdstk
    return np.asarray(gdstk.inside(pts, [poly]))


def resistance(model: sv.Model, stack: sv.Stack, a, b, sheet: dict, via: dict,
               max_nodes: int = 160_000) -> dict:
    """Resistance between points a and b = (layer, x, y) of one net.

    Each metal or poly piece becomes a grid of square cells joined by its sheet resistance,
    each via is one resistor between the cells it covers. The probe is the via or contact
    under the point if there is one, else a square as wide as the wire. Diffusion is left out."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.sparse.linalg import spsolve
    geo, by = model.geo, stack.by_name()
    for lname, *_ in (a, b):
        if lname not in by or by[lname].is_via or by[lname].kind not in ("metal", "poly"):
            raise ValueError("click on metal or poly shapes, not on " + lname)

    def net_at(pt):
        ps = geo["pieces"].get(pt[0], [])
        j = sv._Lookup(ps).find((pt[1], pt[2]))
        if j is None:
            raise ValueError(f"no {pt[0]} shape at ({pt[1]:.3f}, {pt[2]:.3f})")
        return geo["nets"][pt[0]][j]
    n = net_at(a)
    if n != net_at(b):
        raise ValueError("the two points are on different nets")
    parts = {l.name: [p for p, k in zip(geo["pieces"].get(l.name, []), geo["nets"].get(l.name, [])) if k == n]
             for l in stack.layers if l.name in geo["pieces"]}
    wires = {k: v for k, v in parts.items() if v and by[k].kind in ("metal", "poly")}
    missing = [k for k in wires if not sheet.get(k)]
    if missing:
        raise ValueError("give a sheet resistance for " + ", ".join(missing))
    area = sum(abs(sv.signed_area(p)) for ps in wires.values() for p in ps)
    narrow = min(min(_bb(p)[2] - _bb(p)[0], _bb(p)[3] - _bb(p)[1]) for ps in wires.values() for p in ps)
    h = max(narrow / 8, math.sqrt(area / max_nodes), 0.001)

    index: dict[tuple, int] = {}          # (layer, ix, iy) -> node
    rows, cols, vals = [], [], []

    def link(i, j, g):
        rows.extend((i, j, i, j)); cols.extend((i, j, j, i)); vals.extend((g, g, -g, -g))

    for lname, ps in wires.items():
        g = 1.0 / sheet[lname]
        for p in ps:
            x0, y0, x1, y1 = _bb(p)
            ix = np.arange(math.floor(x0 / h), math.ceil(x1 / h) + 1)
            iy = np.arange(math.floor(y0 / h), math.ceil(y1 / h) + 1)
            gx, gy = np.meshgrid(ix, iy)
            pts = np.column_stack([(gx.ravel() + .5) * h, (gy.ravel() + .5) * h])
            for (i, j), ok in zip(np.column_stack([gx.ravel(), gy.ravel()]).tolist(), _inside(pts, p)):
                if ok:
                    index.setdefault((lname, i, j), len(index))
        for (ln, i, j), k in list(index.items()):
            if ln != lname:
                continue
            for q in ((ln, i + 1, j), (ln, i, j + 1)):
                if q in index:
                    link(k, index[q], g)

    def covered(lname, box):
        x0, y0, x1, y1 = box
        got = [index[(lname, i, j)]
               for i in range(math.floor(x0 / h), math.ceil(x1 / h) + 1)
               for j in range(math.floor(y0 / h), math.ceil(y1 / h) + 1)
               if (lname, i, j) in index and x0 <= (i + .5) * h <= x1 and y0 <= (j + .5) * h <= y1]
        return got or [index[k] for k in [(lname, math.floor((x0 + x1) / 2 / h), math.floor((y0 + y1) / 2 / h))]
                       if k in index]

    strong = 1e5 / min(sheet[k] for k in wires)      # joins the cells under one via into one node
    extra = len(index)
    nvia = 0
    for lname, ps in parts.items():
        l = by[lname]
        if not l.is_via or l.to not in wires:
            continue
        for p in ps:
            box = _bb(p)
            top = covered(l.to, box)
            low = next((c for c in (covered(o, box) for o in l.land_on if o in wires) if c), None)
            if not top or not low:
                continue
            nt, nl = extra, extra + 1
            extra += 2
            for k in top:
                link(nt, k, strong / len(top))
            for k in low:
                link(nl, k, strong / len(low))
            link(nt, nl, 1.0 / max(via.get(lname, 0) or 1e-6, 1e-6))
            nvia += 1

    def probe(pt):
        lname, x, y = pt
        for v, ps in parts.items():
            l = by[v]
            if l.is_via and (l.to == lname or lname in l.land_on):
                for p in ps:
                    x0, y0, x1, y1 = _bb(p)
                    if x0 <= x <= x1 and y0 <= y <= y1:
                        return covered(lname, (x0, y0, x1, y1))
        poly = next(p for p in wires[lname] if _inside([(x, y)], p)[0])
        s = h
        while s < 5 and _inside([(x + dx * s, y + dy * s) for dx in (-1, 1) for dy in (-1, 1)], poly).all():
            s += h
        return covered(lname, (x - s, y - s, x + s, y + s))
    cut = bool(model.nets[n].get("cut"))
    ta, tb = probe(a), probe(b)
    if set(ta) & set(tb):
        return {"ohm": 0.0, "net": model.nets[n]["name"], "cells": len(index), "cell_um": round(h, 4), "vias": nvia, "cut": cut}
    na, nb = extra, extra + 1
    extra += 2
    for k in ta:
        link(na, k, strong / len(ta))
    for k in tb:
        link(nb, k, strong / len(tb))
    G = coo_matrix((vals, (rows, cols)), shape=(extra, extra)).tocsr()
    _, comp = connected_components(G, directed=False)
    if comp[na] != comp[nb]:
        raise ValueError("the points are joined only through diffusion, which this estimate leaves out")
    keep = np.nonzero((comp == comp[na]) & (np.arange(extra) != nb))[0]
    rhs = np.zeros(len(keep))
    rhs[np.searchsorted(keep, na)] = 1.0
    v = spsolve(G[keep][:, keep].tocsc(), rhs)
    return {"ohm": float(v[np.searchsorted(keep, na)]), "net": model.nets[n]["name"],
            "cells": len(index), "cell_um": round(h, 4), "vias": nvia, "cut": cut}


# ------------------------------------------------------------------ compare two layouts
def compare(old, new, cell_old=None, cell_new=None, bbox=None, tick=sv.no_tick) -> dict:
    """Layer by layer XOR: what was removed (only in old) and what was added (only in new).
    With a bbox both layouts are cropped to that window first."""
    import gdstk
    na, ga, *_ = sv.read_layers(old, cell_old, None, bbox, tick)
    nb, gb, *_ = sv.read_layers(new, cell_new, None, bbox, tick)
    rows = []
    for k in sorted(set(ga) | set(gb)):
        pa = [gdstk.Polygon(p) for p in ga.get(k, [])]
        pb = [gdstk.Polygon(p) for p in gb.get(k, [])]
        tick(f"Comparing layer {k[0]};{k[1]}")
        if bbox is not None:
            win = gdstk.rectangle(tuple(bbox[:2]), tuple(bbox[2:]))
            pa, pb = (gdstk.boolean(q, win, "and", precision=sv.GRID) for q in (pa, pb))
        gone = gdstk.boolean(pa, pb, "not", precision=sv.GRID)
        added = gdstk.boolean(pb, pa, "not", precision=sv.GRID)
        tiny = sv.GRID * 2
        f = lambda ps: [p.points for p in ps if p.area() > tiny * tiny]
        gone, added = f(gone), f(added)
        rows.append({"gds": f"{k[0]};{k[1]}", "removed": len(gone), "added": len(added),
                     "area": round(sum(abs(sv.signed_area(p)) for p in gone + added), 5),
                     "removed_boxes": [[round(v, 4) for v in _bb(p)] for p in gone[:200]],
                     "added_boxes": [[round(v, 4) for v in _bb(p)] for p in added[:200]]})
    return {"old": na, "new": nb, "same": not any(r["removed"] or r["added"] for r in rows), "layers": rows}


# ------------------------------------------------------------------ heights that are safe to share
def neutral(stack: sv.Stack) -> sv.Stack:
    """The same layers in the same order, with equal made-up heights. Use it for files you
    give away when the real heights come from a PDK under NDA."""
    flat = sorted((l for l in stack.layers if l.kind in ("metal", "poly")), key=lambda l: l.z)
    z = {}
    for i, l in enumerate(l for l in flat if l.kind == "metal"):
        z[l.name] = (round(0.4 * (i + 1), 2), 0.2)
    out = []
    for l in stack.layers:
        if l.is_via:
            out.append(l)
            continue
        if l.name in z:
            z0, t = z[l.name]
        elif l.kind == "poly":
            z0, t = 0.05, 0.1
        elif l.kind == "diffusion":
            z0, t = -0.1, 0.1
        elif l.auto_top:
            z0, t = 0.0, None
        elif l.kind == "well" or l.name == "PSUB":
            z0, t = -1.0, 0.8
        elif l.name == "PSUB_BULK":
            z0, t = -2.0, 1.0
        elif l.name == "STI":
            z0, t = -0.2, 0.2
        else:
            z0, t = -0.2, 0.1
        out.append(dataclasses.replace(l, z=z0, thickness=t))
    return dataclasses.replace(stack, name="neutral heights", layers=tuple(out))
