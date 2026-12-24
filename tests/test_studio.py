"""Tests for the app: analysis, device lab and the local server. They need no PDK files."""
import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import gdstk
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import analysis  # noqa: E402
import devicelab  # noqa: E402
import stackview as sv  # noqa: E402
import studio  # noqa: E402

TEACH = ROOT / "stacks" / "teaching.json"
SKY = ROOT / "examples" / "sky130" / "div4_sky130.gds"


def model_of(path):
    st = sv.load_stack(TEACH)
    return sv.build_model(path, st), st


def write(path, shapes, labels=()):
    lib = gdstk.Library(unit=1e-6, precision=1e-9)
    c = lib.new_cell("t")
    for layer, x0, y0, x1, y1 in shapes:
        c.add(gdstk.rectangle((x0, y0), (x1, y1), layer=devicelab.L[layer]))
    for t, layer, x, y in labels:
        c.add(gdstk.Label(t, (x, y), layer=devicelab.L[layer], texttype=5))
    lib.write_gds(str(path))
    return path


@pytest.mark.parametrize("nf", [1, 2, 3, 5])
@pytest.mark.parametrize("kind", ["NMOS", "PMOS"])
def test_mosfet_is_recognised(tmp_path, nf, kind):
    p = tmp_path / "m.gds"
    devicelab.build("mosfet", {"NF": nf, "W": 1.4, "L": 0.2, "type": kind}, p)
    m, st = model_of(p)
    d, = analysis.devices(m, st)
    assert (d["type"], d["fingers"], d["L"], d["gate"], d["sd"]) == (kind, nf, 0.2, "G", ["D", "S"])
    assert d["W"] == pytest.approx(1.4 * nf, abs=1e-3)


@pytest.mark.parametrize("style", devicelab.STYLES)
@pytest.mark.parametrize("route", ["none", "source", "drain", "both"])
def test_mosfet_routes_never_short(tmp_path, style, route):
    p = tmp_path / "m.gds"
    devicelab.build("mosfet", {"NF": 5, "style": style, "route": route}, p)
    m, _ = model_of(p)
    assert all(not ({"S", "D", "G"} & {n["name"], *n["aliases"]} - {n["name"]}) for n in m.nets)


@pytest.mark.parametrize("n", [1, 3, 4])
@pytest.mark.parametrize("how", ["series", "parallel"])
def test_resistor_matches_the_formula(tmp_path, n, how):
    p = tmp_path / "r.gds"
    _, facts = devicelab.build("resistor", {"kind": "salicided P+ poly", "segments": n, "connection": how}, p)
    m, st = model_of(p)
    pt = {t: (x, y) for t, x, y, *_ in m.pins}
    r = analysis.resistance(m, st, ("M1", *pt["A"]), ("M1", *pt["B"]), {"POLY": 7, "M1": 1e-3}, {"CONT": 1e-3})
    want = float(facts["Total, bodies only"].split()[0])
    assert want * 0.98 < r["ohm"] < want * 1.12          # the heads add a little


def test_mom_and_inductor_connectivity(tmp_path):
    p = tmp_path / "c.gds"
    devicelab.build("mom", {}, p)
    assert sorted(n["name"] for n in model_of(p)[0].nets) == ["MINUS", "PLUS"]
    for turns in (1, 2, 5):
        devicelab.build("inductor", {"turns": turns}, p)
        m, _ = model_of(p)
        assert len(m.nets) == 1                          # one wire from IN to OUT
        assert len(m.geo["shapes"]["MTOP"]) == 1


def test_resistance_known_cases(tmp_path):
    # 10 um by 0.1 um with contacts at both ends: close to 100 squares
    p = write(tmp_path / "w.gds", [("M1", 0, 0, 10, .1), ("M2", 0, 5, 10, 5.1)])
    m, st = model_of(p)
    r = analysis.resistance(m, st, ("M1", .05, .05), ("M1", 9.95, .05), {"M1": 1, "M2": 1}, {})
    assert r["ohm"] == pytest.approx(99, rel=0.02)
    with pytest.raises(ValueError, match="different nets"):
        analysis.resistance(m, st, ("M1", 5, .05), ("M2", 5, 5.05), {"M1": 1, "M2": 1}, {})
    # two vias side by side halve the via resistance
    def via(n):
        s = [("M1", 0, 0, .5, .2), ("M2", 0, 0, .5, .2)] + [("V1", .05 + .2 * i, .05, .15 + .2 * i, .15) for i in range(n)]
        mm, _ = model_of(write(tmp_path / f"v{n}.gds", s))
        return analysis.resistance(mm, st, ("M1", .45, .1), ("M2", .45, .1), {"M1": 1e-3, "M2": 1e-3}, {"V1": 100})["ohm"]
    assert via(1) == pytest.approx(100, rel=0.01) and via(2) == pytest.approx(50, rel=0.01)


def test_compare(tmp_path):
    a = write(tmp_path / "a.gds", [("M1", 0, 0, 1, 1), ("M2", 0, 0, 1, 1)])
    b = write(tmp_path / "b.gds", [("M1", 0, 0, 1, 1), ("M2", 0, 0, 1.2, 1)])
    assert analysis.compare(a, a)["same"]
    r = analysis.compare(a, b)
    ch, = [x for x in r["layers"] if x["added"] or x["removed"]]
    assert (ch["gds"], ch["added"], ch["removed"], ch["area"]) == ("208;0", 1, 0, 0.2)


def test_neutral_has_no_real_heights():
    for f in sv.STACK_DIR.glob("*.json"):
        try:
            st = sv.load_stack(f)
        except (KeyError, ValueError):
            continue
        n = analysis.neutral(st)
        assert [l.name for l in n.layers] == [l.name for l in st.layers]
        assert st.name not in n.name
        # heights depend only on the order of the layers
        z = [l.z for l in n.layers if l.kind == "metal"]
        assert sorted(z) == [round(0.4 * (i + 1), 2) for i in range(len(z))]


@pytest.fixture()
def server(tmp_path):
    srv, app, url = studio.serve(exports=tmp_path / "out")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield app, url
    srv.shutdown()


def post(url, what, body):
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url + what, data=data)) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {"code": e.code, **(json.loads(e.read()) if e.code != 403 else {})}


def test_server(server, tmp_path):
    app, url = server
    d = post(url, "open?name=x.gds", SKY.read_bytes())
    assert d["devices"] and d["stack"] == "sky130.json"
    assert b"<html" in urllib.request.urlopen(url + "view/" + d["id"]).read()[:200]
    first = post(url, "export", {"id": d["id"], "format": "html", "neutral": True})["path"]
    again = post(url, "export", {"id": d["id"], "format": "html", "neutral": True})["path"]
    assert first != again and Path(first).exists() and Path(again).exists()
    assert "not a GDS" in post(url, "open?name=x.gds", b"hello world")["error"]
    assert "not an export" in post(url, "reveal", {"path": "/etc/hosts"})["error"]
    assert ".gds" in post(url, "path", {"path": "/etc/hosts"})["error"]
    nan = post(url, "device", {"device": "mosfet", "params": {"W": 1e9, "NF": "2"}})
    assert nan["params"]["W"] == 5


def test_server_refuses_strangers(server):
    _, url = server
    base = url.rsplit("/", 2)[0]
    assert post(base + "/wrong/", "start", {})["code"] == 403
    req = urllib.request.Request(url, headers={"Host": "evil.example"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 403


ITF = Path(__file__).resolve().parents[1] / "examples" / "sky130_example.itf"


def test_itf_heights_in_the_app(server, tmp_path, monkeypatch):
    app, url = server
    folder = tmp_path / "stacks"
    folder.mkdir()
    for n in ("sky130.json", "teaching.json"):
        (folder / n).write_text((sv.STACK_DIR / n).read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(sv, "STACK_DIR", folder)
    text = ITF.read_text(encoding="utf-8")
    d = post(url, "open?name=x.gds&stack=sky130.json", SKY.read_bytes())
    info = post(url, "itf", {"id": d["id"], "name": ITF.name, "text": text})
    pick = {l["name"]: l["guess"] for l in info["layers"]}
    assert pick["DIFF"] == pick["TAP"] == "diff" and pick["LI1"] == "li1" and pick["MET5"] == "met5"
    new = post(url, "itf", {"id": d["id"], "name": ITF.name, "text": text, "map": pick})
    assert new["private"] and new["stack"].startswith("private_") and len(new["stacks"]) == 3
    # the example file holds the public SKY130 heights, so nothing may move
    a, b = (sv.load_stack(folder / f).by_name() for f in ("sky130.json", new["stack"]))
    assert list(a) == list(b)
    for n, l in a.items():
        assert l.is_via or (l.z == pytest.approx(b[n].z, abs=1e-4) and l.auto_top == b[n].auto_top
                            and (l.auto_top or l.thickness == pytest.approx(b[n].thickness, abs=1e-4))), n
    # one number changed in the file must move the layers above it, and only those
    thick = text.replace("DIELECTRIC ox_met1 {THICKNESS=0.63", "DIELECTRIC ox_met1 {THICKNESS=1.63")
    assert thick != text
    c = sv.load_stack(folder / post(url, "itf", {"id": d["id"], "name": "b.itf", "text": thick, "map": pick})["stack"]).by_name()
    assert c["MET1"].z == pytest.approx(a["MET1"].z, abs=1e-4) and c["MET2"].z == pytest.approx(a["MET2"].z + 1, abs=1e-4)
    assert sv.auto_stack(SKY)[0].name == "sky130.json"
    assert "choose an ITF layer for MET1" in post(url, "itf", {"id": d["id"], "name": "b.itf", "text": thick, "map": {**pick, "MET1": ""}})["error"]
    assert "ITF" in post(url, "itf", {"id": d["id"], "name": "b.itf", "text": "hello"})["error"]
    assert not list(folder.glob("*.new"))


def test_itf_parser_details():
    import itf2stack
    items, vias = itf2stack.parse_itf("$ CONDUCTOR no {THICKNESS=9}\nDIELECTRIC top {ER=4 THICKNESS=2}\n"
                                      "CONDUCTOR m1 {\n WMIN=0.1 ETCH { THICKNESS=7 {1 2} }\n THICKNESS=0.5 }\n"
                                      "DIELECTRIC low { THICKNESS=1 ER=4 }\nVIA v { FROM=m1 TO=m2 AREA=1 }")
    assert items == [("DIELECTRIC", "top", 2, None), ("CONDUCTOR", "m1", .5, None), ("DIELECTRIC", "low", 1, None)]
    assert vias == [("v", "m1", "m2")]
    assert itf2stack.cross_section(items)["m1"][:2] == (1, 1.5)
