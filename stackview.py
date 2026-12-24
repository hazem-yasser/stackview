#!/usr/bin/env python3
"""stackview - turn a GDSII layout into a simple 3D model, deterministically.

Every process assumption (which GDS layer is what, its height, thickness,
colour, and whether to draw it) lives in a stack JSON file. The code only
reads the 2D polygons, flattens the hierarchy, merges each layer, and pushes
each polygon straight up between z_bottom and z_top ("extrusion").

Usage (see --help):
    python3 stackview.py layout.gds                       # top cell, default stack
    python3 stackview.py layout.gds --cell INV --layers DIFF,POLY,LICON,LI1,MCON,MET1
    python3 stackview.py big.gds --bbox 0 0 20 20 --depth 3 --formats glb,png

Outputs (next to --out prefix): .obj/.mtl, .glb, .stl, .html (3D viewer
in the browser), .png (quick still picture), .report.json (what was drawn,
ignored or unknown).
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
STACK_DIR = HERE / "stacks"
GRID = 1e-4          # um; every coordinate is rounded to this so runs are bit-identical
ALL_FORMATS = ("obj", "glb", "stl", "html", "png")
VIEWER = HERE / "viewer_template.html"
# sub-cells not worth a label: via cells (M2_M1, M1_PO ...) and Pcell sub-masters (..._CDNS_...)
DEFAULT_CELL_SKIP = r"_CDNS_|^M\d+_(M\d+|PO|OD)$|^(nch|pch)_"
CELL_HIDE_OVER = 8   # masters placed more often than this start hidden in the viewer
CELL_COLORS = ("#d62728", "#1f77b4", "#2ca02c", "#9467bd", "#ff7f0e",
               "#17becf", "#8c564b", "#e377c2", "#7f7f7f", "#bcbd22")


# --------------------------------------------------------------------------- stack
@dataclass(frozen=True)
class Layer:
    name: str
    gds: tuple[int, int] | None       # None for "region" layers (computed, not read from GDS)
    kind: str
    color: str
    opacity: float
    render: bool
    z: float | None = None            # bottom, for non-via layers
    thickness: float | None = None
    land_on: tuple[str, ...] = ()     # vias: candidate bottom layers, first match wins
    to: str | None = None             # vias: layer whose bottom is the via top
    region: dict | None = None        # regions: {"base": "bbox"|LAYER, "and": [...], "minus": [...]}
    auto_top: bool = False            # regions: top = highest drawn layer
    label_layers: tuple = ()          # GDS (layer, texttype) of text labels that name this layer's nets
    cut_by: tuple = ()                # layers that split this one into separate nets (OD cut by PO)
    also_gds: tuple = ()              # more GDS (layer, datatype) drawn as this layer, e.g. pin shapes

    @property
    def is_via(self) -> bool:
        return self.kind == "via"

    @property
    def is_region(self) -> bool:
        return self.kind == "region"


@dataclass(frozen=True)
class Stack:
    name: str
    layers: tuple[Layer, ...]
    ignore: dict[tuple[int, int], str]
    unknown_policy: str = "warn"      # "warn" or "error"
    region_margin: float = 0.5        # um added around the cell for region layers

    def by_name(self) -> dict[str, Layer]:
        return {l.name: l for l in self.layers}

    def by_gds(self) -> dict[tuple[int, int], Layer]:
        out = {l.gds: l for l in self.layers if l.gds is not None}
        out.update({g: l for l in self.layers for g in l.also_gds})
        return out

    def top(self, name: str) -> float:
        l = self.by_name()[name]
        return l.z + l.thickness

    def bottom(self, name: str) -> float:
        return self.by_name()[name].z


def load_stack(path: Path) -> Stack:
    """Read and check a stack JSON file. Fails loudly on anything inconsistent."""
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    layers = []
    for e in d["layers"]:
        kind = e.get("kind", "metal")
        auto = e.get("thickness") == "auto"
        layers.append(Layer(
            name=e["name"], gds=tuple(e["gds"]) if "gds" in e else None, kind=kind,
            color=e.get("color", "#888888"), opacity=float(e.get("opacity", 1.0)),
            render=bool(e.get("render", True)),
            z=e.get("z"), thickness=None if auto else e.get("thickness"),
            land_on=tuple(e.get("land_on", [])), to=e.get("to"),
            region=e.get("region", {}) if kind == "region" else None, auto_top=auto,
            label_layers=tuple(tuple(x) for x in e.get("label_layers", [])),
            cut_by=tuple(e.get("cut_by", [])),
            also_gds=tuple(tuple(x) for x in e.get("also_gds", []))))
    names = [l.name for l in layers]
    if len(set(names)) != len(names):
        raise ValueError("stack: duplicate layer names")
    gds_layers = [l for l in layers if not l.is_region]
    if any(l.gds is None for l in gds_layers):
        raise ValueError("stack: every non-region layer needs 'gds'")
    all_gds = [l.gds for l in gds_layers] + [g for l in layers for g in l.also_gds]
    if len(set(all_gds)) != len(all_gds):
        raise ValueError("stack: two layers share one GDS layer/datatype")
    known = set(names)
    for l in layers:
        for ref in l.cut_by:
            if ref not in known:
                raise ValueError(f"stack: layer {l.name} is cut by unknown layer {ref}")
        if l.is_region:
            base = l.region.get("base", "bbox")
            refs = ([] if base == "bbox" else [base] if isinstance(base, str) else list(base)) \
                + l.region.get("and", []) + l.region.get("minus", [])
            for ref in refs:
                if ref not in known or ref in {x.name for x in layers if x.is_region}:
                    raise ValueError(f"stack: region {l.name} uses {ref}, which is not a GDS layer of the stack")
            if l.z is None or (not l.auto_top and (l.thickness is None or l.thickness <= 0)):
                raise ValueError(f"stack: region {l.name} needs z and a thickness (or \"auto\")")
        elif l.is_via:
            if not l.land_on or l.to is None:
                raise ValueError(f"stack: via {l.name} needs 'land_on' and 'to'")
            for ref in (*l.land_on, l.to):
                if ref not in known:
                    raise ValueError(f"stack: via {l.name} refers to unknown layer {ref}")
        elif l.z is None or l.thickness is None or l.thickness <= 0:
            raise ValueError(f"stack: layer {l.name} needs z and a positive thickness")
    ignore = {tuple(e["gds"]): e.get("reason", "") for e in d.get("ignore", [])}
    clash = set(ignore) & set(all_gds)
    if clash:
        raise ValueError(f"stack: layers both drawn and ignored: {sorted(clash)}")
    return Stack(d.get("name", Path(path).stem), tuple(layers), ignore,
                 d.get("unknown_layers", "warn"), float(d.get("region_margin", 0.5)))


# --------------------------------------------------------------------------- geometry (pure)
def _shift(a: np.ndarray, k: int) -> np.ndarray:
    """Start the ring at element k (np.roll by -k, but much faster on short arrays)."""
    return np.concatenate((a[k:], a[:k]))


def canonical(points: np.ndarray) -> np.ndarray:
    """Round to GRID, drop repeated/collinear points, make CCW, start at the
    lowest-left point. Same shape in -> same array out, always."""
    p = np.round(np.asarray(points, float) / GRID) * GRID
    if len(p) == 4:           # most shapes are plain rectangles: a short way to the same answer
        (ax, ay), (bx, by), (cx, cy), (dx, dy) = p.tolist()
        if ax != cx and ay != cy and ((ax == bx and by == cy and cx == dx and dy == ay)
                                      or (ay == by and bx == cx and cy == dy and dx == ax)):
            x0, x1, y0, y1 = min(ax, cx), max(ax, cx), min(ay, cy), max(ay, cy)
            return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]])
    keep = np.any(p != _shift(p, -1), axis=1)
    p = p[keep]
    if len(p) >= 3:   # remove collinear points (common after merging rectangles)
        a, b, c = _shift(p, -1), p, _shift(p, 1)
        u, w = b - a, c - b
        cross = u[:, 0] * w[:, 1] - u[:, 1] * w[:, 0]
        dot = (u * w).sum(1)
        # drop a point only when the outline goes straight on through it; keep
        # 180-degree turns, which are the slits gdstk uses to join holes to the outside
        p = p[~((np.abs(cross) <= GRID * GRID * 1e-3) & (dot > 0))]
    if len(p) < 3:
        return p
    if signed_area(p) < 0:
        p = p[::-1]
    start = np.lexsort((p[:, 1], p[:, 0]))[0]
    return _shift(p, start)


def signed_area(p: np.ndarray) -> float:
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.dot(x, _shift(y, 1)) - np.dot(y, _shift(x, 1)))


def sort_polys(polys: list[np.ndarray]) -> list[np.ndarray]:
    polys = [p for p in polys if len(p) >= 3 and abs(signed_area(p)) > GRID * GRID]
    return sorted(polys, key=lambda p: (round(p[:, 0].min(), 4), round(p[:, 1].min(), 4),
                                        len(p), p.tobytes()))


def triangulate(p: np.ndarray) -> np.ndarray:
    """Triangles (k,3) of indices into p. Manhattan polygons, keyholed holes ok."""
    import mapbox_earcut as earcut
    tri = earcut.triangulate_float64(p.astype(np.float64), np.array([len(p)], dtype=np.uint32))
    return np.asarray(tri, dtype=np.int64).reshape(-1, 3)


_BOX: list[np.ndarray] = []


def extrude(p: np.ndarray, z0: float, z1: float) -> tuple[np.ndarray, np.ndarray]:
    """Prism from a CCW polygon. Returns (vertices (2n,3), faces (m,3)), outward normals."""
    n = len(p)
    v = np.empty((2 * n, 3))
    v[:n, :2] = v[n:, :2] = p
    v[:n, 2], v[n:, 2] = z0, z1
    box = n == 4 and p[0, 1] == p[1, 1] and p[1, 0] == p[2, 0] and p[2, 1] == p[3, 1] and p[3, 0] == p[0, 0]
    if box and _BOX:
        return v, _BOX[0]                  # every rectangle has the same faces
    tri = triangulate(p)
    # earcut does not promise a winding; force top faces to point up (+z).
    a, b, c = p[tri[:, 0]], p[tri[:, 1]], p[tri[:, 2]]
    flip = ((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])) < 0
    tri[flip] = tri[flip][:, ::-1]
    top = tri + n
    bottom = tri[:, ::-1]
    i = np.arange(n)
    j = (i + 1) % n
    sides = np.vstack([np.column_stack([i, j, j + n]), np.column_stack([i, j + n, i + n])])
    f = np.vstack([bottom, top, sides])
    if box:
        _BOX.append(f)
    return v, f


# --------------------------------------------------------------------------- GDS reading
def auto_stack(gds: Path, folder: Path = STACK_DIR) -> tuple[Path, int, int]:
    """The stack file in `folder` that knows the most of the GDS's (layer, datatype)
    pairs (drawn or ignored). Only the file header is read, not the geometry.
    Ties go to the file name that sorts first, so the choice is deterministic."""
    import gdstk
    used = {tuple(x) for x in gdstk.gds_info(str(gds))["layers_and_datatypes"]}
    best = None
    for f in sorted(folder.glob("*.json")):
        try:
            st = load_stack(f)
            if json.loads(f.read_text(encoding="utf-8")).get("from_app"):
                continue                 # made from an ITF in the app: only used when chosen
        except (ValueError, KeyError, json.JSONDecodeError):
            continue                     # map files and broken stacks are not stacks
        known = len(used & (set(st.by_gds()) | set(st.ignore)))
        if best is None or known > best[1]:
            best = (f, known)
    if best is None:
        raise SystemExit(f"no stack files in {folder}")
    return best[0], best[1], len(used)


def pick_cell(lib, name: str | None):
    import gdstk
    cells = {c.name: c for c in lib.cells}
    if name:
        if name not in cells:
            raise SystemExit(f"cell {name!r} not in GDS. Cells: {', '.join(sorted(cells))}")
        return cells[name]
    tops = lib.top_level()
    if not tops:
        raise SystemExit("GDS has no top-level cell")

    def area(c):
        bb = c.bounding_box()
        return 0.0 if bb is None else (bb[1][0] - bb[0][0]) * (bb[1][1] - bb[0][1])
    # biggest top cell first, then name, so the choice never depends on file order
    return sorted(tops, key=lambda c: (-round(area(c), 6), c.name))[0]


def read_layers(gds: Path, cell_name: str | None, depth: int | None):
    """Flattened polygons grouped by (layer, datatype), in micrometres, plus the
    sub-cells placed directly in the chosen cell (name + bounding box)."""
    import gdstk
    lib = gdstk.read_gds(str(gds), unit=1e-6)
    cell = pick_cell(lib, cell_name)
    groups: dict[tuple[int, int], list[np.ndarray]] = {}
    for poly in cell.get_polygons(depth=depth):
        groups.setdefault((poly.layer, poly.datatype), []).append(np.asarray(poly.points))
    nlabels = len(cell.get_labels(depth=depth))
    inst = list_instances(cell)
    # text labels: the cell's own (net names) and each placed sub-cell's (pin names)
    labels = [(lb.text, (lb.layer, lb.texttype), tuple(lb.origin), None) for lb in cell.get_labels(depth=0)]
    labels += hier_labels(cell, inst, depth)
    return cell.name, groups, nlabels, inst, labels


def _ref_xf(ref):
    """GDS placement as a 2x3 matrix: mirror in x, magnify, rotate, move."""
    c, s = math.cos(ref.rotation), math.sin(ref.rotation)
    m, fy = ref.magnification, (-1.0 if ref.x_reflection else 1.0)
    return np.array([[m * c, -m * s * fy, ref.origin[0]], [m * s, m * c * fy, ref.origin[1]]])


def hier_labels(cell, inst, depth=None, xf=None, path="", level=1) -> list:
    """Every text label below `cell`, placed in top-cell coordinates and tagged with
    the instance path that owns it, e.g. 'Latch#1/NAND#2'. Instances inside a master
    are numbered the same way as at the top (sorted, arrays expanded)."""
    out = []
    xf = np.array([[1.0, 0, 0], [0, 1.0, 0]]) if xf is None else xf
    for name, k, _bb, ref in inst:
        here = np.vstack([xf, [0, 0, 1]]) @ np.vstack([_ref_xf(ref), [0, 0, 1]])
        here = here[:2]
        p = f"{path}{name}#{k}"
        for lb in ref.cell.get_labels(depth=0):
            x, y = here @ np.array([lb.origin[0], lb.origin[1], 1.0])
            out.append((lb.text, (lb.layer, lb.texttype), (float(x), float(y)), p))
        if depth is None or level < depth:
            out += hier_labels(ref.cell, list_instances(ref.cell), depth, here, p + "/", level + 1)
    return out


def list_instances(cell) -> list[tuple]:
    """(master name, k, (x0, y0, x1, y1), reference) for every placement one level
    down, arrays expanded, sorted by name then position; k numbers the placements
    of one master 1, 2, 3 ... in that order, so it never depends on the file."""
    out = []
    for ref in cell.references:
        first = ref.copy()
        for r in [first] + list(first.apply_repetition()):
            bb = r.bounding_box()
            if bb is None:
                continue
            out.append((r.cell_name, tuple(round(float(v), 4) for v in (*bb[0], *bb[1])), r))
    out.sort(key=lambda t: (t[0], t[1]))
    count: dict[str, int] = {}
    numbered = []
    for name, bb, r in out:
        count[name] = count.get(name, 0) + 1
        numbered.append((name, count[name], bb, r))
    return numbered


def group_instances(inst, bbox, skip: str | None) -> list[dict]:
    """Instances -> one entry per master: name, count, colour, boxes (cropped)."""
    import re
    rx = re.compile(skip) if skip else None
    masters: dict[str, list] = {}
    for name, k, (x0, y0, x1, y1), _ref in inst:
        if rx and rx.search(name):
            continue
        if bbox is not None:
            x0, y0 = max(x0, bbox[0]), max(y0, bbox[1])
            x1, y1 = min(x1, bbox[2]), min(y1, bbox[3])
            if x1 <= x0 or y1 <= y0:
                continue
        masters.setdefault(name, []).append((k, [x0, y0, x1, y1]))
    return [{"name": n, "count": len(b), "color": CELL_COLORS[i % len(CELL_COLORS)],
             "hidden": len(b) > CELL_HIDE_OVER, "ids": [k for k, _ in b], "boxes": [bb for _, bb in b]}
            for i, (n, b) in enumerate(sorted(masters.items()))]


def merge_and_crop(polys: list[np.ndarray], bbox) -> list[np.ndarray]:
    import gdstk
    if not polys:
        return []
    merged = gdstk.boolean(polys, [], "or", precision=GRID)
    if bbox is not None:
        (x0, y0, x1, y1) = bbox
        merged = gdstk.boolean(merged, gdstk.rectangle((x0, y0), (x1, y1)), "and", precision=GRID)
    return sort_polys([canonical(p.points) for p in merged])


def via_bottom(stack: Stack, via: Layer, poly: np.ndarray, look: dict[str, "_Lookup"]) -> float:
    """Via starts on top of the first 'land_on' layer that is under its centre."""
    c = poly.mean(axis=0)
    for name in via.land_on:
        if name in look and look[name].find(c) is not None:
            return stack.top(name)
    return stack.top(via.land_on[-1])


# --------------------------------------------------------------------------- model building
@dataclass
class LayerMesh:
    layer: Layer
    vertices: np.ndarray
    faces: np.ndarray
    n_polys: int
    z_range: tuple[float, float]
    polys: list = field(default_factory=list)   # merged 2D outlines, for the top view
    edges: np.ndarray | None = None              # (k,2) vertex pairs: prism outlines
    prism_net: list = field(default_factory=list)   # net id per prism (-1: none)
    prism_nv: list = field(default_factory=list)    # vertex count per prism


@dataclass
class Model:
    cell: str
    meshes: list[LayerMesh]
    report: dict = field(default_factory=dict)
    cells: list[dict] = field(default_factory=list)   # sub-cell labels
    nets: list[dict] = field(default_factory=list)    # extracted nets
    pins: list = field(default_factory=list)          # top-level labels: (text, x, y, z, layer)
    geo: dict = field(default_factory=dict)           # merged shapes + net of every piece, for analysis.py


def region_shapes(l: Layer, shapes: dict[str, list], domain) -> list[np.ndarray]:
    """A computed layer: base ("bbox" = the domain rectangle, a layer, or a list of layers),
    AND every layer in "and", MINUS every layer in "minus"."""
    import gdstk
    (x0, y0, x1, y1) = domain
    rect = gdstk.rectangle((x0, y0), (x1, y1))
    base = l.region.get("base", "bbox")
    if base == "bbox":
        cur = [rect]
    else:   # one layer, or a list of layers taken together
        src = [q for name in ([base] if isinstance(base, str) else base) for q in shapes.get(name, [])]
        cur = gdstk.boolean(src, rect, "and", precision=GRID) if src else []
    for name in l.region.get("and", []):
        cur = gdstk.boolean(cur, shapes.get(name, []), "and", precision=GRID) if cur else []
    cut = [q for name in l.region.get("minus", []) for q in shapes.get(name, [])]
    grow = float(l.region.get("minus_grow", 0.0))   # e.g. STI that stops short of OD
    if cut and grow:
        cut = gdstk.offset(cut, grow, join="miter", use_union=True, precision=GRID)
    if cut and cur:
        cur = gdstk.boolean(cur, cut, "not", precision=GRID)
    return sort_polys([canonical(q.points if hasattr(q, "points") else q) for q in cur])


CONDUCTING = ("metal", "poly", "diffusion", "via")


class _Lookup:
    """Which polygon of a layer contains a point. The shapes are filed in a grid of
    squares, so a search looks at the few shapes near the point, not at all of them."""
    def __init__(self, polys):
        self.polys = polys
        self.bb = [(*q.min(0).tolist(), *q.max(0).tolist()) for q in polys]
        self.rect = [len(q) == 4 and all((q[k] == q[k - 1]).any() for k in range(4)) for q in polys]
        self.wide, self.bins, self.step = [], {}, 1.0      # wide: shapes that cover many squares
        if not polys:
            return
        b = np.array(self.bb)
        self.step = max(float((b[:, 2:].max(0) - b[:, :2].min(0)).max()) / math.ceil(math.sqrt(len(polys))), 1e-3)
        for i, (x0, y0, x1, y1) in enumerate(self.bb):
            c0, r0, c1, r1 = (int(v // self.step) for v in (x0, y0, x1, y1))
            if (c1 - c0 + 1) * (r1 - r0 + 1) > 64:
                self.wide.append(i)
                continue
            for c in range(c0, c1 + 1):
                for r in range(r0, r1 + 1):
                    self.bins.setdefault((c, r), []).append(i)

    def find(self, pt) -> int | None:
        import gdstk
        x, y = float(pt[0]), float(pt[1])
        near = self.bins.get((int(x // self.step), int(y // self.step)), [])
        for i in (sorted(near + self.wide) if self.wide else near):      # lowest number first
            x0, y0, x1, y1 = self.bb[i]
            if not (x0 <= x <= x1 and y0 <= y <= y1):
                continue
            if self.rect[i] and x0 < x < x1 and y0 < y < y1:
                return i                       # well inside a plain rectangle: no need to ask gdstk
            if gdstk.inside([(x, y)], [self.polys[i]])[0]:
                return i
        return None


def extract_nets(stack: Stack, shapes: dict[str, list], labels) -> tuple[dict, dict, list, int]:
    """Connectivity from geometry alone (no LVS): every merged shape of a conducting
    layer is one piece; a layer with cut_by is split there (OD minus PO = source/drain
    pieces, OD and PO = channel, no net); a via joins the piece under its centre on
    its first matching land_on layer with the piece under it on its 'to' layer.
    Returns (pieces, piece_net, nets, unmatched_labels); piece_net[(layer, i)] = net id or -1."""
    import gdstk
    order = [l for l in stack.layers if l.kind in CONDUCTING and shapes.get(l.name)]
    pieces: dict[str, list] = {}
    channel: dict[str, list] = {}
    for l in order:
        polys = shapes[l.name]
        cutters = [q for c in l.cut_by for q in shapes.get(c, [])]
        if cutters:
            pieces[l.name] = sort_polys([canonical(q.points) for q in gdstk.boolean(polys, cutters, "not", precision=GRID)])
            channel[l.name] = sort_polys([canonical(q.points) for q in gdstk.boolean(polys, cutters, "and", precision=GRID)])
        else:
            pieces[l.name] = polys
    look = {name: _Lookup(ps) for name, ps in pieces.items()}
    parent: dict[tuple, tuple] = {}

    def root(a):
        while parent.setdefault(a, a) != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = root(a), root(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    rank = {l.name: i for i, l in enumerate(stack.layers)}
    for l in order:
        for i in range(len(pieces[l.name])):
            root((rank[l.name], i))
        if not l.is_via:
            continue
        for i, q in enumerate(pieces[l.name]):
            c = ((q[:, 0].min() + q[:, 0].max()) / 2, (q[:, 1].min() + q[:, 1].max()) / 2)
            if l.to in look and (j := look[l.to].find(c)) is not None:
                union((rank[l.name], i), (rank[l.to], j))
            for name in l.land_on:
                if name in look and (j := look[name].find(c)) is not None:
                    union((rank[l.name], i), (rank[name], j))
                    break
    groups: dict[tuple, list] = {}
    for a in sorted(parent):
        groups.setdefault(root(a), []).append(a)
    roots = sorted(groups)                       # numbered by their lowest (layer, piece)
    net_of_root = {r: n for n, r in enumerate(roots)}
    names = [{"top": set(), "pins": set()} for _ in roots]
    by_label = {lt: l.name for l in order for lt in l.label_layers}
    unmatched = 0
    for text, lt, pt, inst in labels:
        lname = by_label.get(lt)
        if lname is None:
            continue
        j = look[lname].find(pt)
        if j is None:
            unmatched += 1
            continue
        n = net_of_root[root((rank[lname], j))]
        if inst is None:
            names[n]["top"].add(text)
        else:
            names[n]["pins"].add(f"{inst}/{text}")
    nets = []
    for n, r in enumerate(roots):
        top = sorted(names[n]["top"])
        pins = sorted(names[n]["pins"], key=lambda t: (t.count("/"), t))   # shallowest pin first
        allnames = top + pins                      # top-level labels win over sub-cell pins
        nets.append({"name": allnames[0] if allnames else f"n{n}", "aliases": allnames[1:],
                     "shapes": len(groups[r]), "named": bool(allnames)})
    piece_net = {}
    names_by_rank = {i: l.name for l, i in ((l, rank[l.name]) for l in order)}
    for a, members in groups.items():
        for (ri, i) in members:
            piece_net[(names_by_rank[ri], i)] = net_of_root[a]
    render = {name: pieces[name] + channel.get(name, []) for name in pieces}
    pnet = {name: [piece_net[(name, i)] for i in range(len(pieces[name]))] + [-1] * len(channel.get(name, []))
            for name in pieces}
    return render, pnet, nets, unmatched


def build_model(gds: Path, stack: Stack, cell=None, depth=None, bbox=None,
                only: set[str] | None = None, z_scale: float = 1.0,
                show: set[str] = frozenset(), hide: set[str] = frozenset(),
                cell_skip: str | None = DEFAULT_CELL_SKIP, cells: bool = True,
                nets: bool = True) -> Model:
    cell_name, groups, nlabels, inst, labels = read_layers(gds, cell, depth)
    subcells = group_instances(inst, bbox, cell_skip) if cells else []
    by_gds = stack.by_gds()

    def wanted(l: Layer) -> bool:
        on = (l.render or l.name in show) and l.name not in hide
        return on and (only is None or l.name in only)

    drawn, ignored, unknown, skipped = {}, {}, {}, {}
    shapes: dict[str, list[np.ndarray]] = {}
    raw: dict[str, list] = {}
    for key in sorted(groups):
        polys = groups[key]
        if key in by_gds:
            l = by_gds[key]
            raw.setdefault(l.name, []).extend(polys)      # also_gds shapes join their layer
            drawn[l.name] = drawn.get(l.name, 0) + len(polys)
            if not wanted(l):
                skipped[l.name] = drawn[l.name]
        elif key in stack.ignore:
            ignored[f"{key[0]};{key[1]}"] = {"count": len(polys), "reason": stack.ignore[key]}
        else:
            unknown[f"{key[0]};{key[1]}"] = len(polys)
    for name in sorted(raw):
        shapes[name] = merge_and_crop(raw[name], bbox)    # kept even if hidden: vias may land on it
    if unknown and stack.unknown_policy == "error":
        raise SystemExit(f"unknown GDS layers (add them to the stack): {unknown}")

    render, pnet, netlist, unmatched = (extract_nets(stack, shapes, labels) if nets
                                        else ({}, {}, [], 0))

    # area used by region layers: the crop window, or everything in the cell plus a margin
    if bbox is not None:
        domain0 = tuple(bbox)
    else:
        allp = np.vstack([q for polys in groups.values() for q in polys])
        domain0 = (*allp.min(0), *allp.max(0))

    meshes = []
    under = {n: _Lookup(shapes[n]) for l in stack.layers if l.is_via for n in l.land_on if shapes.get(n)}
    order = sorted(stack.layers, key=lambda l: (l.is_region and l.auto_top, layer_z(stack, l)[0], l.name))
    for l in order:
        if l.is_region:
            if not wanted(l):
                skipped[l.name] = 0
                continue
            m = 0.0 if bbox is not None else stack.region_margin
            dom = (domain0[0] - m, domain0[1] - m, domain0[2] + m, domain0[3] + m)
            shapes[l.name] = region_shapes(l, shapes, dom)
            drawn[l.name] = len(shapes[l.name])
        polys = render.get(l.name, shapes.get(l.name))
        if not polys or l.name in skipped:
            continue
        pn_all = pnet.get(l.name, [-1] * len(polys))
        vs, fs, es, off, pn, pc = [], [], [], 0, [], []
        zmin, zmax = math.inf, -math.inf
        for p, net in zip(polys, pn_all):
            if l.is_via:
                z0, z1 = via_bottom(stack, l, p, under), stack.bottom(l.to)
            elif l.auto_top:   # e.g. oxide: from its z up to the highest layer drawn so far
                z0 = l.z
                z1 = max([mm.z_range[1] for mm in meshes if not mm.layer.is_region] or [l.z])
            else:
                z0, z1 = l.z, l.z + l.thickness
            if z1 <= z0:
                continue
            v, f = extrude(p, z0 * z_scale, z1 * z_scale)
            n = len(p); i = np.arange(n); j = (i + 1) % n
            es.append(np.vstack([np.column_stack([i, j]), np.column_stack([i + n, j + n]),
                                 np.column_stack([i, i + n])]) + off)
            vs.append(v); fs.append(f + off); off += len(v)
            pn.append(net); pc.append(len(v))
            zmin, zmax = min(zmin, z0), max(zmax, z1)
        if vs:
            meshes.append(LayerMesh(l, np.round(np.vstack(vs), 6), np.vstack(fs),
                                    len(polys), (zmin, zmax), polys, np.vstack(es), pn, pc))
    meshes.sort(key=lambda mm: (layer_z(stack, mm.layer)[0], mm.layer.name))
    drawn_out = {m.layer.name: {"gds": gds_str(m.layer),
                                "polygons_in": drawn[m.layer.name],
                                "polygons_merged": m.n_polys,
                                "z_um": [round(m.z_range[0], 4), round(m.z_range[1], 4)],
                                "triangles": int(len(m.faces))} for m in meshes}
    allv = np.vstack([m.vertices for m in meshes]) if meshes else np.zeros((0, 3))
    report = {
        "gds": str(gds), "cell": cell_name, "stack": stack.name,
        "options": {"depth": depth, "bbox_um": bbox, "layers": sorted(only) if only else None,
                    "z_scale": z_scale, "show": sorted(show), "hide": sorted(hide)},
        "bbox_um": None if not len(allv) else [round(float(x), 4) for x in
                                               (*allv[:, :2].min(0), *allv[:, :2].max(0))],
        "drawn": drawn_out,
        "known_but_not_drawn": dict(sorted(skipped.items())),
        "ignored": ignored, "unknown": unknown, "text_labels_skipped": nlabels,
        "subcells": {c["name"]: c["count"] for c in subcells},
        "nets": {"count": len(netlist), "labels_not_on_a_shape": unmatched,
                 "named": {n["name"]: n["aliases"] for n in netlist if n["named"]}},
    }
    # top-level text on a layer's label_layers: shown as tags in the viewer
    lab_layer = {lt: l for l in stack.layers for lt in l.label_layers}
    pins = sorted({(t, round(float(x), 4), round(float(y), 4), round(layer_z(stack, lab_layer[lt])[1] * z_scale, 4),
                    lab_layer[lt].name)
                   for t, lt, (x, y), inst in labels
                   if inst is None and lt in lab_layer
                   and (bbox is None or (bbox[0] <= x <= bbox[2] and bbox[1] <= y <= bbox[3]))})
    return Model(cell_name, meshes, report, subcells, netlist, [list(q) for q in pins],
                 {"shapes": shapes, "pieces": render, "nets": pnet})


def gds_str(l: Layer) -> str:
    return "region" if l.gds is None else f"{l.gds[0]};{l.gds[1]}"


def layer_z(stack: Stack, l: Layer) -> tuple[float, float]:
    if l.auto_top:
        return l.z, l.z
    if l.is_via:
        return stack.top(l.land_on[-1]), stack.bottom(l.to)
    return l.z, l.z + l.thickness


# --------------------------------------------------------------------------- writers
def rgb(hexcol: str) -> tuple[float, float, float]:
    h = hexcol.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def write_obj(model: Model, out: Path) -> list[Path]:
    obj, mtl = out.with_suffix(".obj"), out.with_suffix(".mtl")
    m_lines = ["# stackview materials"]
    o_lines = [f"# stackview  cell={model.cell}  units=um", f"mtllib {mtl.name}"]
    base = 1
    for m in model.meshes:
        r, g, b = rgb(m.layer.color)
        m_lines += [f"newmtl {m.layer.name}", f"Kd {r:.4f} {g:.4f} {b:.4f}", f"d {m.layer.opacity:.3f}", ""]
        o_lines += [f"o {m.layer.name}", f"usemtl {m.layer.name}"]
        o_lines += [f"v {x:.4f} {y:.4f} {z:.4f}" for x, y, z in m.vertices]
        o_lines += [f"f {a + base} {b_ + base} {c + base}" for a, b_, c in m.faces]
        base += len(m.vertices)
    mtl.write_text("\n".join(m_lines) + "\n", encoding="utf-8")
    obj.write_text("\n".join(o_lines) + "\n", encoding="utf-8")
    return [obj, mtl]


def to_trimesh(m: LayerMesh):
    import trimesh
    r, g, b = rgb(m.layer.color)
    mat = trimesh.visual.material.PBRMaterial(
        name=m.layer.name, baseColorFactor=[r, g, b, m.layer.opacity],
        alphaMode="BLEND" if m.layer.opacity < 1 else "OPAQUE",
        metallicFactor=0.1, roughnessFactor=0.7, doubleSided=True)
    tm = trimesh.Trimesh(m.vertices, m.faces, process=False)
    tm.visual = trimesh.visual.TextureVisuals(material=mat)
    return tm


def write_glb(model: Model, out: Path) -> list[Path]:
    import trimesh
    scene = trimesh.Scene()
    for m in model.meshes:
        scene.add_geometry(to_trimesh(m), node_name=m.layer.name, geom_name=m.layer.name)
    p = out.with_suffix(".glb")
    p.write_bytes(scene.export(file_type="glb"))
    return [p]


def write_stl(model: Model, out: Path) -> list[Path]:
    import trimesh
    tm = trimesh.util.concatenate([trimesh.Trimesh(m.vertices, m.faces, process=False)
                                   for m in model.meshes])
    p = out.with_suffix(".stl")
    p.write_bytes(tm.export(file_type="stl"))
    return [p]


def b64i(a) -> str:
    """Whole numbers as base64 int32 (little-endian): small, and quick for the browser to read."""
    return base64.b64encode(np.rint(a).astype("<i4").tobytes()).decode()


def write_html(model: Model, out: Path) -> list[Path]:
    """One self-contained file: plain WebGL, no internet, no libraries."""
    allv = np.vstack([m.vertices for m in model.meshes])
    data = {"cell": model.cell, "stack": model.report.get("stack", ""),
            "ztop": round(float(allv[:, 2].max()), 4), "cells": model.cells,
            "nets": [[n["name"], n["aliases"]] for n in model.nets], "pins": model.pins, "layers": [{
        "name": m.layer.name, "gds": gds_str(m.layer), "kind": m.layer.kind, "auto": m.layer.auto_top,
        "color": m.layer.color, "opacity": m.layer.opacity, "z0": m.z_range[0],
        "v": b64i(m.vertices / 1e-4), "f": b64i(m.faces), "e": b64i(m.edges),      # v in 0.1 nm steps
        "pn": [int(i) for i in m.prism_net], "pc": [int(i) for i in m.prism_nv]} for m in model.meshes]}
    blob = base64.b64encode(json.dumps(data, separators=(",", ":")).encode()).decode()
    p = out.with_suffix(".html")
    p.write_text(VIEWER.read_text(encoding="utf-8").replace("__CELL__", model.cell).replace("__DATA__", blob), encoding="utf-8")
    return [p]


def lib_prefix(names: list[str]) -> str:
    """A library prefix every name shares, ending in '__' (e.g. 'sky130_fd_sc_hd__'),
    left out of labels. Same rule as the viewer."""
    if len(names) < 2:
        return ""
    import os.path
    p = os.path.commonprefix(names)
    cut = p.rfind("__") + 2 if "__" in p else 0
    return p[:cut] if cut and all(len(n) > cut for n in names) else ""


def write_png(model: Model, out: Path) -> list[Path]:
    """Two panels: an angled 3D view and a top view (to compare with Virtuoso)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.ticker
    import matplotlib.pyplot as plt
    from matplotlib.patches import Polygon as MPoly
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    fig = plt.figure(figsize=(13, 13), dpi=130)
    ax = fig.add_subplot(2, 1, 1, projection="3d")
    # matplotlib cannot depth-sort big solid blocks against thin layers, so the
    # computed silicon layers (substrate, STI ...) are left to the HTML/GLB views
    m3d = [m for m in model.meshes if not m.layer.is_region] or model.meshes
    allv = np.vstack([m.vertices for m in m3d])
    for m in m3d:
        r, g, b = rgb(m.layer.color)
        col = Poly3DCollection(m.vertices[m.faces], facecolor=(r, g, b, max(m.layer.opacity, 0.15)),
                               edgecolor=(0, 0, 0, 0.06), linewidths=0.2)
        ax.add_collection3d(col)
    lo, hi = allv.min(0), allv.max(0)
    dx, dy, dz = np.maximum(hi - lo, 1e-3)
    ax.set_xlim(lo[0], hi[0]); ax.set_ylim(lo[1], hi[1]); ax.set_zlim(lo[2], hi[2])
    # true x:y:z scale, except that a very flat stack is shown at least 15 % tall
    ax.set_box_aspect((dx, dy, max(dz, 0.15 * max(dx, dy))), zoom=1.25)
    ax.zaxis.set_major_locator(matplotlib.ticker.MaxNLocator(4))
    ax.view_init(elev=32, azim=-62)
    ax.set_xlabel("x (um)"); ax.set_ylabel("y (um)"); ax.set_zlabel("z (um)")
    zs = model.report["options"]["z_scale"]
    ax.set_title((f"{model.cell}: 3D view (z stretched x{zs})" if zs != 1 else f"{model.cell}: 3D view")
                 + ("\nsubstrate / STI drawn in the .html and .glb only" if len(m3d) < len(model.meshes) else ""))

    ax2 = fig.add_subplot(2, 1, 2)
    for m in model.meshes:
        if m.layer.is_region:
            continue
        a = 0.12 if m.layer.kind == "well" else 0.4
        for p in m.polys:
            ax2.add_patch(MPoly(p, closed=True, facecolor=(*rgb(m.layer.color), a),
                                edgecolor=m.layer.color, linewidth=0.4))
    pfx = lib_prefix([c["name"] for c in model.cells])
    for c in model.cells:
        if c["hidden"]:
            continue
        for k, (x0, y0, x1, y1) in zip(c["ids"], c["boxes"]):
            ax2.add_patch(plt.Rectangle((x0, y0), x1 - x0, y1 - y0, fill=False, linestyle="--",
                                        linewidth=1.2, edgecolor=c["color"]))
            text = c["name"][len(pfx):] + (f" #{k}" if c["count"] > 1 else "")
            ax2.text((x0 + x1) / 2, y1, text, color=c["color"], fontsize=8, ha="center",
                     va="bottom", fontweight="bold")
    ax2.set_xlim(lo[0], hi[0]); ax2.set_ylim(lo[1], hi[1]); ax2.set_aspect("equal")
    ax2.set_title("top view (all drawn layers)"); ax2.set_xlabel("x (um)"); ax2.set_ylabel("y (um)")
    handles = [plt.Rectangle((0, 0), 1, 1, color=m.layer.color) for m in model.meshes]
    ax2.legend(handles, [m.layer.name + (" (3D only)" if m.layer.is_region else "") for m in model.meshes], loc="upper left",
               bbox_to_anchor=(1.01, 1), fontsize=9)
    fig.tight_layout()
    p = out.with_suffix(".png")
    fig.savefig(p, metadata={"Software": None}, bbox_inches="tight")
    plt.close(fig)
    return [p]


WRITERS = {"obj": write_obj, "glb": write_glb, "stl": write_stl, "html": write_html, "png": write_png}


# --------------------------------------------------------------------------- CLI
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("gds", type=Path)
    ap.add_argument("--stack", type=Path, default=None, help="stack JSON (default: the file in stacks/ that knows most of the GDS's layers)")
    ap.add_argument("--cell", help="cell to draw (default: biggest top-level cell)")
    ap.add_argument("--depth", type=int, default=None, help="hierarchy levels to flatten (default: all)")
    ap.add_argument("--bbox", nargs="+", metavar="X0 Y0 X1 Y1",
                    help="crop to this window, in um: '0 0 3 5.3' or '0,0,3,5.3'")
    ap.add_argument("--layers", help="comma list of stack layer names to draw, e.g. OD,PO,CO,M1")
    ap.add_argument("--show", default="", help="turn on stack layers that have render=false, e.g. OXIDE")
    ap.add_argument("--hide", default="", help="turn off stack layers, e.g. PSUB,STI")
    ap.add_argument("--cells-skip", default=DEFAULT_CELL_SKIP, metavar="REGEX",
                    help="sub-cell names not to label (default: via cells and Pcell masters)")
    ap.add_argument("--no-cells", action="store_true", help="do not label sub-cells")
    ap.add_argument("--no-nets", action="store_true", help="skip connectivity / net extraction")
    ap.add_argument("--open", action="store_true", help="open the .html viewer when done")
    ap.add_argument("--z-scale", type=float, default=1.0, help="stretch heights (default 1)")
    ap.add_argument("--formats", default=",".join(ALL_FORMATS), help=f"any of {','.join(ALL_FORMATS)}")
    ap.add_argument("--out", type=Path, help="output prefix (default: out/<cell>)")
    a = ap.parse_args(argv)

    if a.bbox:
        try:
            a.bbox = [float(x) for x in " ".join(a.bbox).replace(",", " ").split()]
        except ValueError:
            a.bbox = []
        if len(a.bbox) != 4 or a.bbox[2] <= a.bbox[0] or a.bbox[3] <= a.bbox[1]:
            raise SystemExit("--bbox: give X0 Y0 X1 Y1 in um with X1 > X0 and Y1 > Y0")
    if a.stack is None:
        a.stack, known, used = auto_stack(a.gds)
        print(f"stack  {a.stack.name} (picked: knows {known} of the {used} layers in the GDS; use --stack to choose)")
    stack = load_stack(a.stack)
    only = None
    if a.layers:
        only = {s.strip() for s in a.layers.split(",") if s.strip()}
        bad = only - set(stack.by_name())
        if bad:
            raise SystemExit(f"--layers: not in stack: {sorted(bad)}")
    names = set(stack.by_name())
    show = {x.strip() for x in a.show.split(",") if x.strip()}
    hide = {x.strip() for x in a.hide.split(",") if x.strip()}
    if (show | hide) - names:
        raise SystemExit(f"--show/--hide: not in stack: {sorted((show | hide) - names)}")
    model = build_model(a.gds, stack, a.cell, a.depth, a.bbox, only, a.z_scale, show, hide,
                        a.cells_skip or None, not a.no_cells, not a.no_nets)
    if not model.meshes:
        raise SystemExit("nothing to draw (check --layers / --bbox / the stack)")
    out = a.out or (HERE / "out" / model.cell)
    out.parent.mkdir(parents=True, exist_ok=True)
    written = []
    for fmt in [f.strip() for f in a.formats.split(",") if f.strip()]:
        if fmt not in WRITERS:
            raise SystemExit(f"unknown format {fmt}")
        written += WRITERS[fmt](model, out)
    rep = out.parent / (out.name + ".report.json")
    model.report["outputs"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()[:16] for p in written}
    rep.write_text(json.dumps(model.report, indent=2) + "\n", encoding="utf-8")
    r = model.report
    print(f"cell {r['cell']}  bbox {r['bbox_um']} um")
    for k, v in r["drawn"].items():
        print(f"  draw   {k:6s} {v['gds']:>6s}  {v['polygons_in']:5d} -> {v['polygons_merged']:4d} polys  z {v['z_um']}")
    for k, v in r["known_but_not_drawn"].items():
        print(f"  off    {k:6s}  {v} polys (render=false or not in --layers)")
    for k, v in r["ignored"].items():
        print(f"  ignore {k:>6s}  {v['count']:5d} polys  ({v['reason']})")
    for k, v in r["unknown"].items():
        print(f"  UNKNOWN {k:>6s} {v:5d} polys  -> add it to the stack file")
    for c in model.cells:
        print(f"  cell   {c['name']:24s} x{c['count']:<3d}{'  (hidden at start)' if c['hidden'] else ''}")
    if model.nets:
        named = [n["name"] for n in model.nets if n["named"]]
        print(f"  nets   {len(model.nets)} found, {len(named)} named"
              + (f" (top-level: {', '.join(sorted(x for x in named if '/' not in x)) or '-'})"))
    print("wrote", ", ".join(str(p) for p in written + [rep]))
    html = [p for p in written if p.suffix == ".html"]
    if a.open and html:
        import webbrowser
        webbrowser.open(html[0].resolve().as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
