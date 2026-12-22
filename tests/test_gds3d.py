"""Tests for stackview. Run from the stackview folder:  python3 -m pytest -q

They use only the synthetic GDS (tests/make_test_gds.py) and the shareable
approximate stack, so they need no PDK files.
"""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import stackview  # noqa: E402
import make_test_gds  # noqa: E402  (same folder)

STACK = ROOT / "stacks" / "sky130.json"


@pytest.fixture(scope="session")
def gds(tmp_path_factory):
    p = tmp_path_factory.mktemp("g") / "test_inv.gds"
    make_test_gds.main(p)
    return p


def test_stack_files_load():
    stackview.load_stack(STACK)
    real = ROOT / "stacks" / "private_itf.json"   # your own private stack, if any
    if real.exists():
        st = stackview.load_stack(real)
        assert {"PSUB", "PSUB_BULK", "NW", "STI", "M1", "CO"} <= set(st.by_name())
        z = {l.name: (l.z, l.z + l.thickness) for l in st.layers if l.name in ("NW", "PSUB_BULK")}
        assert z["PSUB_BULK"][1] == pytest.approx(z["NW"][0])                  # the well sits inside the substrate


def test_stack_rejects_bad_via(tmp_path):
    d = json.loads(STACK.read_text())
    d["layers"].append({"name": "VX", "gds": [99, 0], "kind": "via", "land_on": ["NOPE"], "to": "M1"})
    f = tmp_path / "bad.json"
    f.write_text(json.dumps(d))
    with pytest.raises(ValueError):
        stackview.load_stack(f)


def test_canonical_keeps_keyhole_slits():
    # square with a square hole, joined by a zero-width slit along y = 1
    ring = np.array([[0, 0], [4, 0], [4, 4], [0, 4], [0, 1], [1, 1], [1, 3], [3, 3], [3, 1], [1, 1], [0, 1]], float)
    c = stackview.canonical(ring)
    assert abs(abs(stackview.signed_area(c)) - 12.0) < 1e-6    # 16 - 4: the hole survives


def test_extrude_is_closed():
    sq = stackview.canonical(np.array([[0, 0], [1, 0], [1, 2], [0, 2]], float))
    v, f = stackview.extrude(sq, 0.0, 0.5)
    edges = {}
    for t in f:
        for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
            edges[(a, b)] = edges.get((a, b), 0) + 1
    assert all(edges.get((b, a)) == 1 for (a, b) in edges)   # every edge used once each way


def test_model_layers_and_report(gds):
    m = stackview.build_model(gds, stackview.load_stack(STACK))
    names = [x.layer.name for x in m.meshes]
    assert {"DIFF", "POLY", "LICON", "LI1", "MCON", "MET1"} <= set(names)
    assert "200;0" in m.report["unknown"]
    assert "94;20" in m.report["ignored"]
    co = next(x for x in m.meshes if x.layer.name == "LICON")
    bottoms = set(np.round(co.vertices[:, 2], 3))
    assert {0.0, 0.18} <= bottoms                              # contacts land on OD and on poly


def test_subcells_found(gds):
    m = stackview.build_model(gds, stackview.load_stack(STACK))
    assert m.report["subcells"] == {"INV_T": 5}                 # 2 single + 1x3 array


def test_crop_and_layer_filter(gds):
    m = stackview.build_model(gds, stackview.load_stack(STACK), bbox=(0, 0, 2, 3.5), only={"POLY", "LI1"})
    assert sorted(x.layer.name for x in m.meshes) == ["LI1", "POLY"]
    v = np.vstack([x.vertices for x in m.meshes])
    assert v[:, 0].min() >= -1e-9 and v[:, 0].max() <= 2 + 1e-9


def test_outputs_are_deterministic(gds, tmp_path):
    hashes = []
    for run in ("a", "b"):
        out = tmp_path / run / "T"
        stackview.main([str(gds), "--stack", str(STACK), "--out", str(out), "--formats", "obj,glb,stl,html"])
        hashes.append({p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in sorted(out.parent.iterdir()) if p.suffix != ".json"})
    assert hashes[0] == hashes[1]


def test_nets_from_geometry_and_labels(gds):
    m = stackview.build_model(gds, stackview.load_stack(STACK))
    by_name = {n["name"]: n for n in m.nets}
    # the top-level label names the strap; the pin of the first inverter joins it
    assert "MID" in by_name and "INV_T#1/OUT" in by_name["MID"]["aliases"]
    assert "INV_T#2/OUT" in by_name and "INV_T#2/OUT" not in by_name["MID"]["aliases"]
    mid = [n["name"] for n in m.nets].index("MID")
    po = next(x for x in m.meshes if x.layer.name == "POLY")
    od = next(x for x in m.meshes if x.layer.name == "DIFF")
    assert mid in po.prism_net                                   # the strap drives inverter 2's gate
    assert -1 in od.prism_net                                    # transistor channels carry no net
    assert sum(od.prism_nv) == len(od.vertices) and len(od.prism_net) == len(od.prism_nv)
    names = [n["name"] for n in m.nets]
    assert len(names) == len(set(names))                         # no two nets share a name


def test_region_minus_grow(gds, tmp_path):
    def sti_area(grow):
        d = json.loads(STACK.read_text())
        d["layers"].append({"name": "STI2", "kind": "region", "z": -0.3, "thickness": 0.3, "color": "#cccccc",
                            "region": {"base": "bbox", "minus": ["DIFF"], "minus_grow": grow}})
        f = tmp_path / f"s{grow}.json"
        f.write_text(json.dumps(d))
        m = stackview.build_model(gds, stackview.load_stack(f), only={"STI2"})
        return sum(abs(stackview.signed_area(q)) for q in m.meshes[0].polys)
    a0, a1 = sti_area(0.0), sti_area(0.05)
    # 10 OD boxes of 1.2 x 0.6 or 1.2 x 0.9, each grown by 0.05 on every side
    grown = 5 * ((1.3 * 0.7 - 1.2 * 0.6) + (1.3 * 1.0 - 1.2 * 0.9))
    assert abs((a0 - a1) - grown) < 1e-3


# ---- SKY130 showcase (real open-source cells, no private PDK needed) ----
SKY = ROOT / "stacks" / "sky130.json"
DIV4 = ROOT / "examples" / "sky130" / "div4_sky130.gds"


@pytest.mark.skipif(not DIV4.exists(), reason="run examples/sky130/make_div4.py first")
def test_sky130_showcase_nets():
    m = stackview.build_model(DIV4, stackview.load_stack(SKY))
    assert m.report["unknown"] == {}
    nets = {n["name"]: n for n in m.nets}
    for name in ("CLKIN", "CLKB", "Q1", "QB1", "Q2", "QB2", "CKOUT2", "CKOUT4", "VPWR", "VGND"):
        assert name in nets, name
    short = lambda n: sorted(a.split("__")[-1] for a in nets[n]["aliases"])
    assert short("CLKB") == ["clkinv_2#1/Y", "dfxbp_1#2/CLK"]
    assert short("QB1") == ["dfxbp_1#2/D", "dfxbp_1#2/Q_N"]               # each flip-flop: D = Q_N
    assert short("Q1") == ["buf_2#2/A", "dfxbp_1#1/CLK", "dfxbp_1#2/Q"]   # FF1 output clocks FF2
    vgnd, vpwr = set(nets["VGND"]["aliases"]), set(nets["VPWR"]["aliases"])
    assert len(vgnd) == len(vpwr) == 10                                    # 6 cells + 4 taps on each rail
    assert all(a.endswith("/VGND") for a in vgnd) and all(a.endswith("/VPWR") for a in vpwr)   # no short
    names = {x.layer.name for x in m.meshes}
    assert {"SI_N", "SI_P", "PSUB_BULK", "MET5"} <= names                 # list base and full stack


def test_also_gds_merges_pin_shapes(tmp_path):
    import gdstk
    lib = gdstk.Library()
    c = lib.new_cell("T")
    c.add(gdstk.rectangle((0, 0), (1, 0.2), layer=68, datatype=20))
    c.add(gdstk.rectangle((1, 0), (2, 0.2), layer=68, datatype=16))      # rail drawn on the pin layer only
    p = tmp_path / "t.gds"
    lib.write_gds(str(p))
    m = stackview.build_model(p, stackview.load_stack(SKY), only={"MET1"}, nets=False, cells=False)
    assert m.meshes[0].n_polys == 1                                        # one merged rail 2 um long


@pytest.mark.skipif(not DIV4.exists(), reason="run examples/sky130/make_div4.py first")
def test_auto_stack_picks_sky130():
    f, known, used = stackview.auto_stack(DIV4)
    assert f.name == "sky130.json" and known == used


@pytest.mark.parametrize("impl", ["paired", "strap"])
def test_full_custom_divider_nets(impl):
    """The hand-drawn divider: the loop is closed, and nothing is shorted."""
    m = stackview.build_model(ROOT / "examples/sky130_div2" / impl / "div2_top_sym.gds", stackview.load_stack(ROOT / "stacks/sky130.json"),
                       cell="div2_top_sym")
    nets = {n["name"]: set(n["aliases"]) for n in m.nets if n.get("aliases")}
    lat = "div_gated_sr_latch#"
    assert lat + "2/QB" in nets[lat + "1/D"]          # feedback
    assert lat + "2/D" in nets[lat + "1/Q"]           # latch 1 -> latch 2
    assert "div_inv_2x#2/IN" in nets[lat + "1/CK"]    # CK1 -> second clock inverter
    assert {"CKIN", "CKOUT", "DVDD", "DVSS"} <= {n["name"] for n in m.nets}
