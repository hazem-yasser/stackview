"""Windows into big layouts: the fast way must give what flattening everything gives."""
import gzip
import json
import math
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

import gdstk
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import analysis  # noqa: E402
import stackview as sv  # noqa: E402
import studio  # noqa: E402
import window  # noqa: E402
from devicelab import L  # noqa: E402
from test_studio import post, server  # noqa: E402,F401
from window import Layout  # noqa: E402

TEACH = ROOT / "stacks" / "teaching.json"
SKY = ROOT / "examples" / "sky130" / "div4_sky130.gds"
DIV2 = [ROOT / "examples/sky130_div2" / v / "div2_top_sym.gds" for v in ("paired", "strap")]


def flat_then_crop(monkeypatch, path, stack, bbox, cell=None):
    """The old way: flatten the whole cell, then crop."""
    old = sv.read_layers
    with monkeypatch.context() as m:
        m.setattr(sv, "read_layers", lambda gds, c, d, b=None, t=None: old(gds, c, d))
        return sv.build_model(path, stack, cell, bbox=bbox)


def same(a, b):
    """Same shapes on every layer, same nets with the same names, same devices and sub-cells."""
    sa, sb = ({k: v for k, v in m.geo["shapes"].items() if v} for m in (a, b))
    assert set(sa) == set(sb)
    for k in sa:
        # nothing thicker than one grid step (0.1 nm): that is rounding where a slanted edge meets the window
        assert not gdstk.offset(gdstk.boolean(sa[k], sb[k], "xor", precision=1e-5), -0.6e-4, precision=1e-5), k
    names = lambda m: sorted((n["name"] if n["named"] else "", tuple(n["aliases"]), n["shapes"], bool(n.get("cut"))) for n in m.nets)
    assert names(a) == names(b)
    assert a.cells == b.cells and a.pins == b.pins
    # the same pieces are joined: compare the nets as sets of piece positions
    def joined(m):
        nets = {}
        for layer, polys in m.geo["pieces"].items():
            for p, n in zip(polys, m.geo["nets"][layer]):
                nets.setdefault(n, set()).add((layer, *np.round(p.min(0), 3).tolist(), *np.round(p.max(0), 3).tolist()))
        nets.pop(-1, None)
        return sorted(map(sorted, nets.values()))
    assert joined(a) == joined(b)


@pytest.mark.parametrize("path", [SKY, *DIV2], ids=["div4", "paired", "strap"])
def test_examples_same_as_flatten_then_crop(monkeypatch, path):
    st = sv.load_stack(sv.STACK_DIR / "sky130.json")
    lay = Layout(path)
    x0, y0, x1, y1 = lay.box(sv.pick_cell(lay.lib, None).name)
    w, h = x1 - x0, y1 - y0
    for f in ((.2, .2, .6, .7), (-.1, -.1, .3, .4), (.45, .05, .55, .95), (-1, -1, 2, 2)):
        b = (round(x0 + f[0] * w, 3), round(y0 + f[1] * h, 3), round(x0 + f[2] * w, 3), round(y0 + f[3] * h, 3))
        new, old = sv.build_model(lay, st, bbox=b), flat_then_crop(monkeypatch, path, st, b)
        same(new, old)
        assert analysis.devices(new, st) == analysis.devices(old, st)
        assert lay.count(new.cell, b) == sum(len(v) for v in lay.collect(new.cell, b)[0].values())


@pytest.fixture()
def tricky(tmp_path):
    """Turned, mirrored, scaled, nested and arrayed cells, a path, and a cell at an odd angle."""
    lib = gdstk.Library(unit=1e-6, precision=1e-9)
    leaf, mid, top = (lib.new_cell(n) for n in ("LEAF", "MID", "TOP"))
    leaf.add(gdstk.rectangle((0, 0), (1, .2), layer=L["M1"]), gdstk.rectangle((0, 0), (.2, .7), layer=L["M1"]),
             gdstk.rectangle((.05, .05), (.15, .15), layer=L["V1"]), gdstk.rectangle((0, 0), (.4, .2), layer=L["M2"]),
             gdstk.Label("A", (.5, .1), layer=L["M1"], texttype=5))
    mid.add(gdstk.Reference(leaf, (0, 0)), gdstk.Reference(leaf, (3, 1), rotation=math.pi / 2),
            gdstk.Reference(leaf, (1, 3), x_reflection=True, rotation=math.pi),
            gdstk.Reference(leaf, (0, 4), columns=4, rows=3, spacing=(1.3, 1.1)))
    mid.add(gdstk.FlexPath([(0, 8), (4, 8), (4, 9)], .15, simple_path=True, layer=L["M2"]))
    turned = gdstk.Reference(mid, (30, 0), rotation=math.pi / 2, x_reflection=True, magnification=1.5)
    turned.repetition = gdstk.Repetition(v1=(12.0, 0.0), v2=(2.0, 14.0), columns=3, rows=2)
    top.add(gdstk.Reference(mid, (0, 0)), gdstk.Reference(mid, (12, 0), x_reflection=True, rotation=-math.pi / 2), turned,
            gdstk.Reference(mid, (8, 14), rotation=0.6), gdstk.Reference(leaf, (0, 12), columns=5, rows=1, spacing=(1.5, 1)),
            gdstk.rectangle((-2, 10), (60, 10.3), layer=L["M2"]), gdstk.Label("BUS", (5, 10.1), layer=L["M2"], texttype=5))
    p = tmp_path / "tricky.gds"
    lib.write_gds(str(p))
    return p


def test_turned_nested_arrayed_cells(monkeypatch, tricky):
    st, lay = sv.load_stack(TEACH), Layout(tricky)
    x0, y0, x1, y1 = lay.box("TOP")
    seen = 0
    for i in range(6):
        for j in range(4):
            for s in (2.3, 7.7):
                cx, cy = x0 + (i + .5) * (x1 - x0) / 6, y0 + (j + .5) * (y1 - y0) / 4
                b = tuple(round(v, 3) for v in (cx - s / 2, cy - s / 2, cx + s / 2, cy + s / 2))
                try:
                    new = sv.build_model(lay, st, bbox=b)
                except ValueError:
                    new = None
                old = flat_then_crop(monkeypatch, tricky, st, b)
                if new is None:
                    assert not any(old.geo["shapes"][k] for k in ("M1", "M2", "V1") if k in old.geo["shapes"])
                    continue
                same(new, old)
                seen += 1
                # the count is made without collecting. Next to a cell at an odd angle it is on the high side
                got = sum(len(v) for v in lay.collect("TOP", b)[0].values())
                assert got <= lay.count("TOP", b) <= 3 * got + 12
    assert seen > 25
    everything = sum(len(v) for v in sv.read_layers(tricky, None, None)[1].values())
    assert lay.total("TOP") == lay.count("TOP", (-1e3, -1e3, 1e3, 1e3)) == everything


@pytest.mark.parametrize("depth", [0, 1, 2])
def test_depth_with_a_window(monkeypatch, tricky, depth):
    b = (-1, -1, 9, 12)
    st, old = sv.load_stack(TEACH), sv.read_layers
    new = sv.build_model(tricky, st, depth=depth, bbox=b)
    with monkeypatch.context() as m:
        m.setattr(sv, "read_layers", lambda gds, c, d, b=None, t=None: old(gds, c, d))
        same(new, sv.build_model(tricky, st, depth=depth, bbox=b))


def test_cells_keep_their_number_in_every_window(tricky):
    lay = Layout(tricky)
    whole = {(n, bb): k for n, k, bb, _ in sv.read_layers(lay, None, None)[3]}
    part = lay.collect("TOP", (29, -5, 45, 20))[2]
    assert part and all(whole[(n, bb)] == k for n, k, bb, _ in part)


def test_edges_are_marked(tmp_path):
    lib = gdstk.Library(unit=1e-6, precision=1e-9)
    c = lib.new_cell("T")
    for x in (0, 5):                           # two transistors, the window cuts the second one
        c.add(gdstk.rectangle((x, 0), (x + 1, 2), layer=L["DIFF"]), gdstk.rectangle((x + .4, -.3), (x + .6, 2.3), layer=L["POLY"]))
    p = tmp_path / "t.gds"
    lib.write_gds(str(p))
    st = sv.load_stack(TEACH)
    m = sv.build_model(p, st, bbox=(-1, -1, 5.8, 1.5))
    whole = sv.build_model(p, st)
    assert not any(n.get("cut") for n in whole.nets) and not any(d["cut"] for d in analysis.devices(whole, st))
    assert all(d["cut"] for d in analysis.devices(m, st))                  # both are cut at y = 1.5
    m = sv.build_model(p, st, bbox=(-1, -1, 5.8, 3))
    assert sorted(d["cut"] for d in analysis.devices(m, st)) == [False, True]
    assert sum(1 for n in m.nets if n.get("cut")) == 1                     # the right side of the second one
    json.dumps([analysis.devices(m, st), analysis.net_table(m, st)])       # plain numbers, ready for the app


def test_batches_give_what_one_by_one_gives():
    rng = np.random.default_rng(1)
    polys = []
    for k in range(300):
        x, y, w, h = rng.integers(0, 400, 4) / 10 * (1, 1, .1, .1)
        polys += [gdstk.rectangle((x, y), (x + w, y + h)).points[::rng.choice([-1, 1])],
                  gdstk.regular_polygon((x, y), .3, int(rng.integers(3, 9)), rotation=k).points]
    polys.append(np.array([[0, 0], [1, 0], [1, 0], [0, 0]]))                   # no area
    polys.append(gdstk.boolean(gdstk.rectangle((-5, -5), (50, 50)), gdstk.rectangle((3, 3), (30, 40)), "not")[0].points)
    # sorting
    one = [p for p in map(sv.canonical, polys) if len(p) >= 3 and abs(sv.signed_area(p)) > sv.GRID ** 2]
    one.sort(key=lambda p: (round(p[:, 0].min(), 4), round(p[:, 1].min(), 4), len(p), p.tobytes()))
    many = sv.tidy(polys)
    assert len(one) == len(many) and all(np.array_equal(a, b) for a, b in zip(one, many))
    # which shape is under a point, on edges and corners too
    look = sv._Lookup(many)
    pts = np.vstack([rng.uniform(-6, 51, (1500, 2)), [p[0] for p in many], [(p[0] + p[1]) / 2 for p in many]])
    assert sv.owners(look, pts).tolist() == [-1 if (j := look.find(p)) is None else j for p in pts]
    # solids
    z0, z1 = rng.uniform(0, 1, len(many)), rng.uniform(2, 3, len(many))
    v, f, e, n = sv.solids(many, z0, z1)
    parts, at = [sv.extrude(p, a, b) for p, a, b in zip(many, z0, z1)], np.concatenate([[0], np.cumsum(n)[:-1]])
    assert np.array_equal(v, np.vstack([a for a, _ in parts]))
    assert np.array_equal(f, np.vstack([b + k for (_, b), k in zip(parts, at)]))
    assert len(e) * 2 == len(v) * 3


def test_nothing_deletes_an_open_file(tmp_path, monkeypatch):
    """Windows refuses to delete an open file. Act like that here, on every system."""
    opened, unlink = [], Path.unlink

    def watch(real):
        def watched(*a, **k):
            opened.append(real(*a, **k))
            return opened[-1]
        return watched

    def strict(self, missing_ok=False):
        assert all(getattr(f, "file", f).closed for f in opened), f"{self} is still open"
        unlink(self, missing_ok=missing_ok)
    monkeypatch.setattr(window, "open", watch(open), raising=False)
    monkeypatch.setattr(tempfile, "NamedTemporaryFile", watch(tempfile.NamedTemporaryFile))
    monkeypatch.setattr(Path, "unlink", strict)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "t"))
    (tmp_path / "t").mkdir()
    z = tmp_path / "a.gds.gz"

    def cancel(step):
        raise window.Cancelled()
    z.write_bytes(gzip.compress(SKY.read_bytes()))
    with pytest.raises(window.Cancelled):
        window.unpack(z, tick=cancel)
    with pytest.raises(ValueError, match="more than"):
        window.unpack(z, limit=1000)
    window.Layout(z)
    z.write_bytes(z.read_bytes()[:-3000])
    with pytest.raises(ValueError, match="damaged"):
        window.unpack(z)
    assert opened and not list((tmp_path / "t").iterdir())


def test_gz_and_bad_files(tmp_path, monkeypatch):
    z = tmp_path / "a.gds.gz"
    z.write_bytes(gzip.compress(SKY.read_bytes()))
    monkeypatch.setattr(window.tempfile, "tempdir", str(tmp_path / "t"))
    (tmp_path / "t").mkdir()
    assert Layout(z).total("div4_sky130") == Layout(SKY).total("div4_sky130")
    with pytest.raises(ValueError, match="limit"):
        Layout(z, limit=1000)
    z.write_bytes(z.read_bytes()[:-200])
    with pytest.raises(ValueError, match="damaged"):
        Layout(z)
    z.write_bytes(gzip.compress(b"not a layout"))
    with pytest.raises(ValueError, match="not a GDS"):
        Layout(z)
    assert not list((tmp_path / "t").iterdir())                            # nothing is left behind


@pytest.fixture(scope="module")
def big(tmp_path_factory):
    """300,000 placed cells: a block of rows, 25 by 20 'macros', and an empty strip."""
    lib = gdstk.Library(unit=1e-6, precision=1e-9)
    std, bit, macro, top = (lib.new_cell(n) for n in ("STD", "BIT", "MACRO", "CHIP"))
    std.add(*[gdstk.rectangle((.1 + .3 * i, 0), (.2 + .3 * i, 1.8), layer=L["M1"]) for i in range(5)],
            gdstk.Label("Z", (.15, .5), layer=L["M1"], texttype=5))
    bit.add(gdstk.rectangle((0, 0), (.3, .4), layer=L["M1"]), gdstk.rectangle((.1, 0), (.2, .5), layer=L["M2"]))
    macro.add(gdstk.Reference(bit, (0, 0), columns=300, rows=200, spacing=(.5, .6)))
    top.add(*[gdstk.Reference(std, (2 * (i % 600), 2 * (i // 600)), x_reflection=bool(i % 2)) for i in range(300_000)])
    top.add(gdstk.Reference(macro, (20, 1020)), gdstk.Reference(macro, (400, 1020), rotation=math.pi / 2))
    p = tmp_path_factory.mktemp("big") / "chip.gds"
    lib.write_gds(str(p))
    return p


def test_big_layout_in_the_app(server, big, tmp_path):  # noqa: F811
    app, url = server
    t = time.time()
    d = post(url, "path", {"path": str(big)})
    m = d["map"]
    assert m["shapes"] == 300_000 * 5 + 2 * 60_000 * 2 and m["whole"] is None and time.time() - t < 30
    assert [b[0] for b in m["blocks"]] == ["MACRO", "MACRO"] and len(json.dumps(d)) < 2_000_000
    first = app.current
    assert "open a window" in post(url, "export", {"id": d["id"], "format": "html"})["error"]
    assert "do not fit" in post(url, "reopen", {"id": d["id"], "whole": True})["error"]
    assert "empty" in post(url, "reopen", {"id": d["id"], "bbox": [900, 1100, 950, 1150]})["error"]
    assert "position and a size" in post(url, "reopen", {"id": d["id"], "bbox": [5, 5, 5, 5]})["error"]
    win = [600, 500, 625, 525]
    c = post(url, "count", {"id": d["id"], "bbox": win})
    w = post(url, "reopen", {"id": d["id"], "bbox": win})
    assert w["window"] == win and w["shapes"] == c["shapes"] and c["fits"] and app.current is first      # not read again
    assert any(n["cut"] for n in w["nets"]) and any(not n["cut"] for n in w["nets"])
    # every export and every reopen keeps the window
    for fmt, neutral in (("html", True), ("glb", True), ("stl", False), ("png", False)):
        assert "_window_612p5_512p5_25um" in post(url, "export", {"id": w["id"], "format": fmt, "neutral": neutral})["path"]
    built = []
    real, sv.build_model = sv.build_model, lambda *a, **k: built.append(k["bbox"]) or real(*a, **k)
    try:
        post(url, "export", {"id": w["id"], "format": "html", "neutral": True})
        again = post(url, "reopen", {"id": w["id"], "stack": "teaching.json", "cell": "CHIP"})
    finally:
        sv.build_model = real
    assert built == [tuple(win)] * 2 and again["window"] == win
    cut = post(url, "export", {"id": w["id"], "format": "gds"})["path"]
    lay = Layout(Path(cut))
    x0, y0, x1, y1 = lay.box("CHIP_window")
    assert x0 >= 600 and y0 >= 500 and x1 <= 625 and y1 <= 525
    # compare: the same window of both files, then the piece alone against the window
    r = post(url, "compare?name=b.gds&id=" + w["id"], big.read_bytes())
    assert r["same"] and r["window"]
    r = post(url, "compare?name=b.gds&id=" + w["id"], Path(cut).read_bytes())
    assert r["same"], r
    # back to the map, inside a macro made of one big array
    assert "map" in post(url, "reopen", {"id": w["id"], "map": True})
    s = post(url, "reopen", {"id": d["id"], "bbox": [60, 1050, 70, 1060]})
    assert s["shapes"] < 1000 and s["devices"] == []
    assert sum(x["shapes"] for x in app.docs.values()) <= studio.KEEP_SHAPES


def test_cancel_and_progress(server, big):  # noqa: F811
    app, url = server
    got, steps = {}, set()
    t = threading.Thread(target=lambda: got.update(post(url, "path", {"path": str(big)})))
    t.start()
    while t.is_alive():
        s = json.loads(urllib.request.urlopen(url + "status").read())["step"]
        steps.add(s)
        if s.startswith(("Indexing", "Drawing")):
            post(url, "cancel", {})
        time.sleep(.01)
    assert got["error"] == "cancelled" and any(s.startswith(("Indexing", "Drawing")) for s in steps)
    assert not app.docs and json.loads(urllib.request.urlopen(url + "status").read())["step"] == ""
    assert "map" in post(url, "path", {"path": str(big)})                  # and it still works


def test_upload_goes_to_disk_and_is_cleaned(server, tmp_path):  # noqa: F811
    app, url = server
    z = gzip.compress(SKY.read_bytes())
    d = post(url, "open?name=x.gds.gz", z)
    assert d["devices"] and "map" not in d and d["window"] is None
    assert Path(post(url, "export", {"id": d["id"], "format": "gds"})["path"]).name.endswith(".gds.gz")
    for _ in range(7):
        post(url, "device", {"device": "mom"})
    assert not app.uploads and not list(app.tmp.glob("*.gz"))
    n = len(list(app.tmp.iterdir()))
    assert "not a GDS" in post(url, "open?name=x.gds", b"hello world")["error"] and len(list(app.tmp.iterdir())) == n


def test_command_line(big, tmp_path, capsys):
    out = tmp_path / "w"
    with pytest.raises(SystemExit, match="too many"):
        sv.main([str(big), "--stack", str(TEACH), "--formats", "html", "--out", str(out)])
    assert sv.main([str(big), "--stack", str(TEACH), "--bbox", "100 100 110 110", "--formats", "html", "--out", str(out)]) == 0
    r = json.loads((tmp_path / "w.report.json").read_text())
    assert r["nets"]["cut_by_window"] > 0 and r["drawn"]["M1"]["polygons_in"] < 200
    with pytest.raises(SystemExit, match="empty"):
        sv.main([str(big), "--stack", str(TEACH), "--bbox", "5000 5000 5010 5010", "--out", str(out)])
