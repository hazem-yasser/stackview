"""Open a big GDS once and take small windows out of it.

Flattening a whole chip is what makes it slow, not reading it. A Layout keeps the open file
and, for every cell it has visited, the box of each shape and each placed cell. A window then
walks down the hierarchy and leaves out everything whose box misses the window.
"""
from __future__ import annotations

import gzip
import math
import os
import shutil
import sys
import tempfile
import zlib
from pathlib import Path

import numpy as np

UNPACK_LIMIT = 4 * 1024 ** 3       # bytes a .gds.gz may unpack to
NUMBER_LIMIT = 3_000_000           # number the placed cells of a cell only up to this many
SHAPE_LIMIT = 600_000              # above this the 3D page passes 400 MB and browsers give up
BYTES_PER_SHAPE = 7_000            # measured: memory used while building, per flat shape
MAP_TILES = 640                    # tiles along the longer side of the density picture


class Cancelled(RuntimeError):
    """The user pressed Cancel."""


def no_tick(step: str):
    """The default for `tick`. A caller's own tick shows the step, and may raise Cancelled."""


def ram() -> int:
    """Memory of this computer in bytes."""
    try:
        if sys.platform == "win32":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (n, ctypes.c_ulonglong) for n in ("total", "free", "t1", "f1", "t2", "f2", "x")]
            st = Status(length=ctypes.sizeof(Status))
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
            return int(st.total) or 8 << 30
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (OSError, ValueError, AttributeError):
        return 8 << 30


def shape_limit() -> int:
    """The most flat shapes to build in 3D on this computer."""
    return int(min(SHAPE_LIMIT, 0.3 * ram() / BYTES_PER_SHAPE))


def check_size(size: int):
    """An open file and its index take up to 7 times the size of the file (measured)."""
    if 7 * size > 0.6 * ram():
        raise ValueError(f"the file is {size / 1e9:.1f} GB. Opening it needs about {7 * size / 1e9:.0f} GB of memory, "
                         f"and this computer has {ram() / 1e9:.0f} GB")


def is_gzip(path: Path) -> bool:
    with open(path, "rb") as f:
        return f.read(2) == b"\x1f\x8b"


def unpack(path: Path, limit: int = UNPACK_LIMIT, tick=no_tick) -> Path:
    """Unpack a .gds.gz to the temporary folder. The caller deletes the result."""
    fd, name = tempfile.mkstemp(prefix="stackview_", suffix=".gds")
    out = Path(name)
    try:
        done = 0
        with open(fd, "wb") as g, gzip.open(path, "rb") as f:
            while chunk := f.read(4 << 20):
                done += len(chunk)
                if done > limit:
                    raise ValueError(f"the file unpacks to more than {limit / 1e9:.1f} GB, which is the limit")
                if done > shutil.disk_usage(out.parent).free:
                    raise ValueError("not enough free disk space to unpack the file")
                g.write(chunk)
                tick(f"Unpacking, {done / 1e6:.0f} MB")
    except BaseException as e:             # the file is closed by now: Windows cannot delete an open one
        drop(out)
        if isinstance(e, (EOFError, gzip.BadGzipFile, zlib.error)):
            raise ValueError(f"the .gz file is damaged: {e}") from None
        raise
    return out


def drop(p: Path):
    """Delete a temporary file. Windows refuses while another program still reads it; then it stays until the end."""
    try:
        p.unlink(missing_ok=True)
    except OSError:
        pass


def _corners(boxes: np.ndarray, m: np.ndarray, o: np.ndarray) -> np.ndarray:
    """Boxes (n,4) through matrices (n,2,2) and origins (n,2): the box around the result."""
    x, y = boxes[:, [0, 2, 0, 2]], boxes[:, [1, 1, 3, 3]]
    X = m[:, 0, 0, None] * x + m[:, 0, 1, None] * y + o[:, 0, None]
    Y = m[:, 1, 0, None] * x + m[:, 1, 1, None] * y + o[:, 1, None]
    return np.column_stack([X.min(1), Y.min(1), X.max(1), Y.max(1)])


def matrices(rot, mag, flip) -> np.ndarray:
    """GDS placements as (n,2,2): mirror in x, magnify, rotate. Quarter turns are exact."""
    c, s = np.cos(rot), np.sin(rot)
    for v in (c, s):
        near = np.abs(v - np.rint(v)) < 1e-12
        v[near] = np.rint(v[near])
    fy = np.where(flip, -1.0, 1.0)
    return np.stack([np.stack([mag * c, -mag * s * fy], -1), np.stack([mag * s, mag * c * fy], -1)], -2)


class _Index:
    """One cell: its own shapes, its labels and its placed cells, as arrays."""

    def __init__(self, layout: "Layout", cell, tick=no_tick):
        polys = cell.polygons
        for path in cell.paths:
            polys.extend(path.to_polygons())
        self.polys = polys
        if len(polys) > 200_000:
            tick(f"Indexing {len(polys):,} shapes of {cell.name}")
        parts = []
        for i in range(0, len(polys), 100_000):
            tick(None)
            part = polys[i:i + 100_000]
            parts.append(np.fromiter((v for p in part for q in p.bounding_box() for v in q), float, 4 * len(part)))
        self.pbox = np.concatenate(parts).reshape(-1, 4) if parts else np.zeros((0, 4))
        self.labels = cell.labels
        self.lxy = np.array([lb.origin for lb in self.labels], float).reshape(-1, 2)

        # placed cells; a reference to a cell that is missing or empty has nothing to show
        boxes = {}
        refs = []
        for r in cell.references:
            n = r.cell_name
            if n not in boxes:
                boxes[n] = layout.box(n)
            if boxes[n] is not None:
                refs.append(r)
        if len(refs) > 200_000:
            tick(f"Indexing {len(refs):,} placed cells of {cell.name}")
        self.names = sorted({r.cell_name for r in refs})
        rank = {n: i for i, n in enumerate(self.names)}
        k = len(refs)
        self.child = np.fromiter((rank[r.cell_name] for r in refs), np.int32, k)
        self.org = np.array([r.origin for r in refs], float).reshape(-1, 2)
        rot = np.fromiter((r.rotation for r in refs), float, k)
        mag = np.fromiter((r.magnification for r in refs), float, k)
        self.mat = matrices(rot, mag, np.fromiter((r.x_reflection for r in refs), bool, k))
        self.grid = {}                     # arrays only: reference -> (columns, rows, step 1, step 2) or offsets
        self.copies = np.ones(k, np.int64)
        table = np.array([boxes[n] for n in self.names], float).reshape(-1, 4)
        self.box = _corners(table[self.child], self.mat, self.org)      # box of the first copy
        self.full = self.box.copy()                                    # box of all copies
        tick(None)
        for i, r in enumerate(refs):
            if abs(self.mat[i, 0, 0] * self.mat[i, 0, 1]) > 1e-15:      # an odd angle: ask for the tight box
                one = r.copy()
                one.repetition = None
                (x0, y0), (x1, y1) = one.bounding_box()
                self.box[i] = self.full[i] = (x0, y0, x1, y1)
            rep = r.repetition
            if rep.size > 1:
                self.copies[i] = rep.size
                off = self._grid(i, rep)
                self.full[i] = self.box[i] + np.concatenate([off.min(0), off.max(0)])
        self.numbers = None

    def _grid(self, i: int, rep) -> np.ndarray:
        """Remember the array and return its extreme offsets."""
        if rep.columns and rep.rows:
            if rep.spacing is not None:
                a, b = (rep.spacing[0], 0.0), (0.0, rep.spacing[1])
            else:
                a, b = rep.v1, rep.v2
            a, b = np.array(a, float), np.array(b, float)
            self.grid[i] = (rep.columns, rep.rows, a, b)
            return np.array([[0, 0], a * (rep.columns - 1), b * (rep.rows - 1), a * (rep.columns - 1) + b * (rep.rows - 1)])
        self.grid[i] = np.asarray(rep.get_offsets(), float)
        return self.grid[i]

    def offsets(self, i: int, win=None) -> tuple[np.ndarray, np.ndarray]:
        """(number of the copy, offset) for the copies of reference i whose box touches the window."""
        g = self.grid.get(i)
        if g is None:
            return np.zeros(1, int), np.zeros((1, 2))
        if isinstance(g, tuple):
            nc, nr, a, b = g
            c0, c1, r0, r1 = 0, nc - 1, 0, nr - 1
            if win is not None:            # only the columns and rows that can reach the window
                x0, y0, x1, y1 = self.box[i]
                want = np.array([[x, y] for x in (win[0] - x1, win[2] - x0) for y in (win[1] - y1, win[3] - y0)])
                det = a[0] * b[1] - a[1] * b[0]
                if abs(det) > 1e-12:
                    u = (want[:, 0] * b[1] - want[:, 1] * b[0]) / det
                    v = (a[0] * want[:, 1] - a[1] * want[:, 0]) / det
                    c0, c1 = max(0, math.floor(u.min() - 1e-6)), min(nc - 1, math.ceil(u.max() + 1e-6))
                    r0, r1 = max(0, math.floor(v.min() - 1e-6)), min(nr - 1, math.ceil(v.max() + 1e-6))
            c, r = np.meshgrid(np.arange(c0, c1 + 1), np.arange(r0, r1 + 1), indexing="ij")
            c, r = c.ravel(), r.ravel()
            ids, off = c * nr + r, c[:, None] * a + r[:, None] * b
        else:
            ids, off = np.arange(len(g)), g
        if win is not None:
            x0, y0, x1, y1 = self.box[i]
            ok = ((off[:, 0] + x0 < win[2]) & (off[:, 0] + x1 > win[0])
                  & (off[:, 1] + y0 < win[3]) & (off[:, 1] + y1 > win[1]))
            ids, off = ids[ok], off[ok]
        return ids, off

    def number(self) -> tuple[np.ndarray, np.ndarray] | None:
        """Number every placed cell 1, 2, 3 ... per master, by position. So a cell keeps its number
        in every window. Returns (first slot of each reference, number of each slot)."""
        if self.numbers is None and self.copies.sum() <= NUMBER_LIMIT:
            start = np.concatenate([[0], np.cumsum(self.copies)])
            box, child = np.repeat(self.box, self.copies, 0), np.repeat(self.child, self.copies)
            for i in self.grid:
                ids, off = self.offsets(i)
                box[start[i] + ids] += np.hstack([off, off])
            key = np.rint(box * 1e4).astype(np.int64)
            order = np.lexsort((key[:, 3], key[:, 2], key[:, 1], key[:, 0], child))
            sorted_child = child[order]
            first = np.searchsorted(sorted_child, sorted_child, "left")
            num = np.empty(len(order), np.int32)
            num[order] = np.arange(len(order)) - first + 1
            self.numbers = (start, num)
        return self.numbers


def _touch(b: np.ndarray, w) -> np.ndarray:
    return np.nonzero((b[:, 0] < w[2]) & (b[:, 2] > w[0]) & (b[:, 1] < w[3]) & (b[:, 3] > w[1]))[0]


def _back(m, o, win):
    """The window seen from inside a placed cell."""
    inv = np.linalg.inv(m)
    p = (np.array([[win[i], win[j]] for i in (0, 2) for j in (1, 3)]) - o) @ inv.T
    return (*p.min(0), *p.max(0))


class Layout:
    """An open GDS file. Read once, then used for every window."""

    def __init__(self, path: Path, tick=no_tick, limit: int = UNPACK_LIMIT):
        import gdstk
        self.path = Path(path)
        s = self.path.stat()
        self.stamp = (str(self.path), s.st_mtime_ns, s.st_size)
        src = unpack(self.path, limit, tick) if is_gzip(self.path) else self.path
        try:
            with open(src, "rb") as f:
                if f.read(4)[2:4] != b"\x00\x02":
                    raise ValueError(f"{self.path.name} is not a GDS file")
            check_size(src.stat().st_size)
            tick(f"Reading the file, {src.stat().st_size / 1e6:.0f} MB")
            self.layers = {tuple(x) for x in gdstk.gds_info(str(src))["layers_and_datatypes"]}
            tick(None)
            self.lib = gdstk.read_gds(str(src), unit=1e-6)
        finally:
            if src != self.path:
                drop(src)
        tick(None)
        self.cells = {c.name: c for c in self.lib.cells}
        self._index: dict[str, _Index] = {}
        self._box: dict[str, tuple | None] = {}
        self._total: dict[str, int] = {}
        self._map: dict[str, dict] = {}

    def fresh(self) -> bool:
        try:
            s = self.path.stat()
        except OSError:
            return True                    # the file went away, the copy in memory is still good
        return self.stamp == (str(self.path), s.st_mtime_ns, s.st_size)

    def box(self, name: str):
        if name not in self._box:
            c = self.cells.get(name)
            bb = c.bounding_box() if c is not None else None
            self._box[name] = None if bb is None else (*bb[0], *bb[1])
        return self._box[name]

    def index(self, name: str, tick=no_tick) -> _Index:
        if name not in self._index:
            self._index[name] = _Index(self, self.cells[name], tick)
        return self._index[name]

    def total(self, name: str) -> int:
        """Shapes of a cell when flattened, counted without flattening."""
        if name not in self._total:
            c = self.cells.get(name)
            n = 0
            if c is not None:
                n = len(c.polygons) + sum(p.num_paths for p in c.paths)
                for r in c.references:
                    n += max(1, r.repetition.size) * self.total(r.cell_name)
            self._total[name] = n
        return self._total[name]

    def count(self, name: str, win, tick=no_tick, stop: int | None = None) -> int:
        """Shapes that touch a window. A placed cell that is all inside is not opened."""
        ix = self.index(name, tick)
        n = len(_touch(ix.pbox, win))
        for i in _touch(ix.full, win).tolist():
            child = ix.names[ix.child[i]]
            _, off = ix.offsets(i, win)
            x0, y0, x1, y1 = ix.box[i]
            inside = ((off[:, 0] + x0 >= win[0]) & (off[:, 0] + x1 <= win[2])
                      & (off[:, 1] + y0 >= win[1]) & (off[:, 1] + y1 <= win[3]))
            n += int(inside.sum()) * self.total(child)
            for d in off[~inside]:
                if stop is not None and n > stop:
                    return n
                n += self.count(child, _back(ix.mat[i], ix.org[i] + d, win), tick, stop)
        return n

    def collect(self, name: str, win, depth: int | None = None, tick=no_tick):
        """The shapes, labels and placed cells that touch the window, in the form of
        stackview.read_layers(): (groups, number of labels, instances, labels)."""
        groups: dict[tuple[int, int], list[np.ndarray]] = {}
        inst, labels = [], []
        wx0, wy0, wx1, wy1 = win
        seen = 0

        def walk(cell, m, o, level, path):
            nonlocal seen
            ix = self.index(cell, tick)
            top = m is None
            w = win if top else _back(m, o, win)
            if depth is None or level <= depth:
                for i in _touch(ix.pbox, w).tolist():
                    p = ix.polys[i]
                    pts = p.points if top else p.points @ m.T + o
                    if not top:            # the turned window is a little generous: check again
                        (x0, y0), (x1, y1) = pts.min(0), pts.max(0)
                        if not (x0 < wx1 and x1 > wx0 and y0 < wy1 and y1 > wy0):
                            continue
                    groups.setdefault((p.layer, p.datatype), []).append(pts)
                    seen += 1
                    if seen % 5000 == 0:
                        tick(f"Collecting shapes, {seen:,} so far")
            if len(ix.lxy) and (depth is None or level <= max(depth, 1)):
                xy = ix.lxy if top else ix.lxy @ m.T + o
                for i in np.nonzero((xy[:, 0] >= wx0) & (xy[:, 0] <= wx1) & (xy[:, 1] >= wy0) & (xy[:, 1] <= wy1))[0]:
                    lb = ix.labels[i]
                    labels.append((lb.text, (lb.layer, lb.texttype), (float(xy[i, 0]), float(xy[i, 1])), path))
            if not top and depth is not None and level >= max(depth, 1):
                return
            hits = _touch(ix.full, w).tolist()
            if not hits:
                return
            num = ix.number()
            local: dict[str, int] = {}     # a cell with too many placements: count inside the window
            for i in hits:
                child = ix.names[ix.child[i]]
                ids, off = ix.offsets(i, w)
                for k, d in zip(ids.tolist(), off):
                    if num is not None:
                        n = int(num[1][num[0][i] + k])
                    else:
                        n = local[child] = local.get(child, 0) + 1
                    if top:
                        inst.append((child, n, tuple(round(float(v), 4) for v in ix.box[i] + np.concatenate([d, d])), None))
                    cm, co = ix.mat[i], ix.org[i] + d
                    if not top:
                        cm, co = m @ cm, m @ co + o
                    walk(child, cm, co, level + 1, f"{path}/{child}#{n}" if path else f"{child}#{n}")

        walk(name, None, None, 0, None)
        inst.sort(key=lambda t: t[:3])
        return groups, len(labels), inst, labels

    def cut(self, name: str, win, out: Path, tick=no_tick):
        """Write only the window as a new, flat GDS file."""
        import gdstk
        _, _, _, labels = got = self.collect(name, win, None, tick)
        lib = gdstk.Library(unit=1e-6, precision=self.lib.precision)
        cell = lib.new_cell(f"{name}_window")
        box = gdstk.rectangle(win[:2], win[2:])
        for (layer, dt), polys in sorted(got[0].items()):
            tick(f"Cutting layer {layer};{dt}")
            edge = []
            for p in polys:
                (x0, y0), (x1, y1) = p.min(0), p.max(0)
                if x0 >= win[0] and y0 >= win[1] and x1 <= win[2] and y1 <= win[3]:
                    cell.add(gdstk.Polygon(p, layer, dt))
                else:
                    edge.append(p)
            if edge:
                cell.add(*gdstk.boolean(edge, box, "and", precision=1e-4, layer=layer, datatype=dt))
        for text, (layer, tt), xy, inst in labels:
            if inst is None:
                cell.add(gdstk.Label(text, xy, layer=layer, texttype=tt))
        lib.write_gds(str(out), max_points=8190)

    # ------------------------------------------------------------------ the flat map
    def overview(self, name: str, tick=no_tick) -> dict:
        """The chip as a picture: how many shapes there are per square um, and the big blocks by name."""
        if name in self._map:
            return self._map[name]
        x0, y0, x1, y1 = self.box(name)
        w, h = max(x1 - x0, 1e-3), max(y1 - y0, 1e-3)
        tile = max(w, h) / MAP_TILES
        nx, ny = max(1, math.ceil(w / tile - 1e-9)), max(1, math.ceil(h / tile - 1e-9))
        grid = np.zeros((ny, nx))
        blocks = []

        def points(cx, cy, weight):
            ix = np.clip(((cx - x0) / tile).astype(int), 0, nx - 1)
            iy = np.clip(((cy - y0) / tile).astype(int), 0, ny - 1)
            np.add.at(grid, (iy, ix), weight)

        def spread(b, weight):             # a big box: share its shapes over the tiles it covers
            ax = np.clip(np.minimum(b[2], x0 + tile * np.arange(1, nx + 1)) - np.maximum(b[0], x0 + tile * np.arange(nx)), 0, None)
            ay = np.clip(np.minimum(b[3], y0 + tile * np.arange(1, ny + 1)) - np.maximum(b[1], y0 + tile * np.arange(ny)), 0, None)
            i, j = np.nonzero(ax)[0], np.nonzero(ay)[0]
            a = ax.sum() * ay.sum()
            if a > 0:
                grid[j[0]:j[-1] + 1, i[0]:i[-1] + 1] += weight * np.outer(ay[j[0]:j[-1] + 1], ax[i[0]:i[-1] + 1]) / a

        def walk(cell, m, o, level):
            ix = self.index(cell, tick)
            tick("Drawing the map")
            one = lambda n: (np.broadcast_to(m, (n, 2, 2)), np.broadcast_to(o, (n, 2)))
            if len(ix.pbox):
                b = _corners(ix.pbox, *one(len(ix.pbox)))
                points((b[:, 0] + b[:, 2]) / 2, (b[:, 1] + b[:, 3]) / 2, 1.0)
            if not len(ix.child):
                return
            b = _corners(ix.full, *one(len(ix.full)))
            size = np.array([self.total(n) for n in ix.names], float)[ix.child] * ix.copies
            side = np.maximum(b[:, 2] - b[:, 0], b[:, 3] - b[:, 1])
            big = side > 6 * tile
            s = ~big
            points((b[s, 0] + b[s, 2]) / 2, (b[s, 1] + b[s, 3]) / 2, size[s])
            for i in np.nonzero(big)[0].tolist():
                child, bb = ix.names[ix.child[i]], b[i]
                # a cell that is most of the chip is not a block in it: look inside
                if ix.copies[i] == 1 and level < 8 and (bb[2] - bb[0]) * (bb[3] - bb[1]) > 0.3 * w * h:
                    walk(child, m @ ix.mat[i], m @ ix.org[i] + o, level + 1)
                    continue
                spread(bb, size[i])
                if size[i] >= 500 and min(bb[2] - bb[0], bb[3] - bb[1]) > 2 * tile:
                    label = child + (f" x{ix.copies[i]:,}" if ix.copies[i] > 1 else "")
                    blocks.append([label, *(round(float(v), 3) for v in bb)])

        walk(name, np.eye(2), np.zeros(2), 0)
        blocks.sort(key=lambda t: (-(t[3] - t[1]) * (t[4] - t[2]), t))
        out = {"bbox": [round(float(v), 4) for v in (x0, y0, x1, y1)], "tile": tile, "nx": nx, "ny": ny,
               "density": grid / tile ** 2, "blocks": blocks[:400], "shapes": self.total(name)}
        self._map[name] = out
        return out
