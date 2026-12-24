#!/usr/bin/env python3
"""itf2stack - build a stackview stack file from a foundry ITF file (real thicknesses).

An ITF (Synopsys StarRC "Interconnect Technology File") lists the process
cross-section from the top of the chip down: every DIELECTRIC and CONDUCTOR
with its THICKNESS in um, and every VIA with FROM/TO conductors.

ITF placement rules used here (bottom-up walk):
  * a DIELECTRIC sits on the one below it, or on top of MEASURED_FROM=<name>;
    MEASURED_FROM=TOP_OF_CHIP means "conformal liner" and takes no height.
  * a CONDUCTOR starts at the top of the dielectric just below it and is
    embedded in the dielectric(s) above it (it does not add height itself).

The map file (JSON) says which ITF conductor/via is which GDS layer, its
colour, and adds layers an ITF does not describe (wells, substrate, STI,
oxide). Their heights are written as "top:NAME" / "bottom:NAME" / numbers,
so they follow the ITF too.

Usage:
    python3 itf2stack.py stacks/private_itf_map.json -o stacks/private_itf.json
    python3 itf2stack.py stacks/private_itf_map.json --print     # show the cross-section
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

NUM = r"([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)"


def parse_itf(text: str):
    """Return (items, vias). items: [(kind, name, thickness, measured_from)] top-down."""
    text = re.sub(r"\$[^\n]*", "", text)                    # comments
    heads = list(re.finditer(r"^\s*(DIELECTRIC|CONDUCTOR|VIA)\s+(\S+?)\s*\{", text, re.M))
    items, vias = [], []
    for m, nxt in zip(heads, [*heads[1:], None]):
        body = text[m.end():nxt.start() if nxt else len(text)]
        while re.search(r"\{[^{}]*\}", body):               # tables inside the block hold other numbers
            body = re.sub(r"\{[^{}]*\}", "", body)
        body = body.split("}")[0]
        get = lambda key, val: (re.search(rf"\b{key}\s*=\s*{val}", body) or [None, None])[1]
        if m[1] == "VIA":
            frm, to = get("FROM", r"(\S+)"), get("TO", r"(\S+)")
            if frm and to:
                vias.append((m[2], frm, to))
        elif (t := get("THICKNESS", NUM)) is not None:
            items.append((m[1], m[2], float(t), get("MEASURED_FROM", r"(\w+)")))
    if not items:
        raise SystemExit("no DIELECTRIC/CONDUCTOR lines found: is this an ITF file?")
    return items, vias


def cross_section(items) -> dict[str, tuple[float, float, str]]:
    """name -> (bottom, top, kind) in ITF coordinates (0 = bottom of the lowest dielectric)."""
    z = 0.0
    pos: dict[str, tuple[float, float, str]] = {}
    for kind, name, t, mf in reversed(items):          # walk bottom-up
        if kind == "CONDUCTOR":
            pos[name] = (z, z + t, "conductor")          # embedded, z does not move
        elif mf == "TOP_OF_CHIP":
            pos[name] = (z, z, "conformal")              # liner: no height in this model
        else:
            if mf and mf not in pos:
                raise SystemExit(f"{name} is measured from {mf}, which is not below it in the ITF")
            bottom = pos[mf][1] if mf else z
            pos[name] = (bottom, bottom + t, "dielectric")
            z = bottom + t
    return pos


def resolve(expr, pos, origin: float) -> float:
    """number, "top:NAME" or "bottom:NAME" -> z relative to the chosen origin.
    NAME is an ITF layer, or an extra layer listed earlier in the map."""
    if isinstance(expr, (int, float)):
        return float(expr)
    side, name = expr.split(":", 1)
    if name not in pos:
        raise SystemExit(f"map refers to {name!r}, which is not in the ITF")
    return round(pos[name][0 if side == "bottom" else 1] - origin, 6)


def build_stack(map_path: Path) -> tuple[dict, dict]:
    mp = json.loads(map_path.read_text(encoding="utf-8"))
    itf_path = (map_path.parent / mp["itf"]).resolve()
    items, vias = parse_itf(itf_path.read_text(encoding="utf-8", errors="replace"))
    pos = cross_section(items)
    origin = resolve(mp.get("z_origin", 0), pos, 0.0)

    layers = []
    for itf_name, spec in mp["conductors"].items():
        if itf_name not in pos:
            raise SystemExit(f"conductor {itf_name} not in ITF")
        b, t, _ = pos[itf_name]
        layers.append({**spec, "z": round(b - origin, 6), "thickness": round(t - b, 6)})
    by_itf = {k: v["name"] for k, v in mp["conductors"].items()}

    # vias: group ITF vias that share one GDS layer (e.g. polyCont + odCont -> CO)
    grouped: dict[str, dict] = {}
    for vname, frm, to in vias:
        spec = mp["vias"].get(vname)
        if spec is None:
            continue
        if frm not in by_itf or to not in by_itf:
            continue
        g = grouped.setdefault(spec["name"], {**spec, "kind": "via", "land_on": [], "to": by_itf[to]})
        if g["to"] != by_itf[to]:
            raise SystemExit(f"via layer {spec['name']} goes to two different layers")
        g["land_on"].append(by_itf[frm])
    for g in grouped.values():   # highest landing layer first: a contact on poly beats OD
        g["land_on"] = sorted(set(g["land_on"]), key=lambda n: -next(l["z"] for l in layers if l["name"] == n))
        layers.append(g)

    for e in mp.get("extra", []):
        e = dict(e)
        z0 = resolve(e.pop("z"), pos, origin) if "z" in e else None
        ztop = resolve(e.pop("z_top"), pos, origin) if "z_top" in e else None
        th = e.pop("thickness", None)
        if th == "auto":
            e.update(z=z0, thickness="auto")
        elif z0 is not None and ztop is not None:
            e.update(z=z0, thickness=round(ztop - z0, 6))
        elif ztop is not None and th is not None:
            e.update(z=round(ztop - th, 6), thickness=th)
        elif z0 is not None and th is not None:
            e.update(z=z0, thickness=th)
        else:
            raise SystemExit(f"extra layer {e.get('name')}: give two of z, z_top, thickness")
        if e["thickness"] != "auto":   # later extras may refer to it, e.g. "z_top": "bottom:NW"
            pos[e["name"]] = (e["z"] + origin, e["z"] + e["thickness"] + origin, "assumed")
        layers.append(e)

    tech = re.search(r"^\s*TECHNOLOGY\s*=\s*(\S+)", itf_path.read_text(encoding="utf-8", errors="replace"), re.M)
    stack = {
        "name": mp["name"],
        "note": (f"Generated by itf2stack.py from {itf_path.name} "
                 f"(TECHNOLOGY={tech.group(1) if tech else '?'}). Conductor heights and thicknesses "
                 "are the foundry's ITF values; layers marked 'assumed' in the map are not in the ITF. "
                 "z = 0 is " + str(mp.get("z_origin", 0)) + ". Contains PDK data: keep it private."),
        "units": "um",
        "unknown_layers": mp.get("unknown_layers", "warn"),
        "region_margin": mp.get("region_margin", 0.5),
        "layers": layers,
        "ignore": mp.get("ignore", []),
    }
    return stack, {k: (round(b - origin, 4), round(t - origin, 4), kind) for k, (b, t, kind) in pos.items()}


# --------------------------------------------------------------------------- used by the app
def plain(name: str) -> str:
    """The same layer has many names: metal1, MET1 and M1 all become "m1"."""
    n = re.sub(r"[^a-z0-9]", "", name.lower())
    if re.fullmatch(r"(od|aa|active|diff|diffusion|tap|ndiff|pdiff|nsd|psd)", n):
        return "diff"
    if re.fullmatch(r"(po|poly|gate|gc|polysilicon)", n):
        return "poly"
    if re.fullmatch(r"(li|li1|locali|local)", n):
        return "li"
    m = re.fullmatch(r"(?:m|me|met|metal)(\d+)", n)
    return f"m{m[1]}" if m else n


def read_itf(text: str, stack: dict, used: set[str]) -> dict:
    """What the ITF holds, and a first guess of which ITF layer is which layer of the stack."""
    items, _ = parse_itf(text)
    pos = cross_section(items)
    cond = [(n, *pos[n][:2]) for k, n, *_ in reversed(items) if k == "CONDUCTOR"]
    if not cond:
        raise SystemExit("this ITF has no CONDUCTOR lines")
    guess = {plain(n): n for n, *_ in cond}
    tech = re.search(r"^\s*TECHNOLOGY\s*=\s*(\S+)", text, re.M)
    return {"technology": tech[1] if tech else "",
            "conductors": [{"name": n, "thickness": round(t - b, 4)} for n, b, t in cond],
            "layers": [{"name": l["name"], "used": l["name"] in used, "guess": guess.get(plain(l["name"]), "")}
                       for l in stack["layers"] if l.get("kind", "metal") not in ("via", "region", "well")]}


def apply_itf(text: str, stack: dict, chosen: dict[str, str], used: set[str], title: str) -> dict:
    """A copy of `stack` with the ITF heights. Its colours, GDS numbers and assumed layers stay.
    Layers with no ITF layer are left out: an old height beside new ones would be wrong."""
    items, _ = parse_itf(text)
    pos = cross_section(items)
    names = {n for k, n, *_ in items if k == "CONDUCTOR"}
    old = {l["name"]: l for l in stack["layers"]}
    solid = [n for n, l in old.items() if l.get("kind", "metal") not in ("via", "region", "well")]
    chosen = {n: c for n, c in chosen.items() if n in solid and c}
    if bad := sorted(set(chosen.values()) - names):
        raise ValueError(f"not in the ITF: {', '.join(bad)}")
    if missing := [n for n in solid if n in used and n not in chosen]:
        raise ValueError(f"choose an ITF layer for {', '.join(missing)}: this layout uses it")
    if not chosen:
        raise ValueError("choose at least one ITF layer")
    # keep z = 0 where the stack has it: line up the top of the diffusion, else the lowest layer
    diff = next((n for n in chosen if old[n].get("kind") == "diffusion"), None)
    low = diff or min(chosen, key=lambda n: pos[chosen[n]][0])
    origin = pos[chosen[low]][1] - old[low]["z"] - old[low]["thickness"] if diff else pos[chosen[low]][0] - old[low]["z"]
    out, gone = [], {n for n in solid if n not in chosen}
    for l in stack["layers"]:
        l = dict(l)
        n, kind = l["name"], l.get("kind", "metal")
        if n in gone:
            continue
        if n in chosen:
            b, t, _ = pos[chosen[n]]
            l.update(z=round(b - origin, 6), thickness=round(t - b, 6))
            l.pop("assumed", None)
            if "cut_by" in l:
                l["cut_by"] = [c for c in l["cut_by"] if c not in gone]
        elif kind == "via":
            l["land_on"] = sorted((x for x in l["land_on"] if x not in gone), key=lambda x: -pos[chosen[x]][0])
            if not l["land_on"] or l["to"] in gone:
                continue
        elif kind == "region":
            r = dict(l["region"])
            base = [r["base"]] if isinstance(r.get("base", "bbox"), str) and r.get("base", "bbox") != "bbox" else r.get("base", "bbox")
            if base != "bbox":
                r["base"] = [x for x in base if x not in gone]
                if not r["base"]:
                    continue
            if set(r.get("and", [])) & gone:
                continue
            r["minus"] = [x for x in r.get("minus", []) if x not in gone]
            l["region"] = r
            if diff and l["thickness"] != "auto" and abs(l["z"] + l["thickness"] - old[diff]["z"]) < 1e-6:
                b = round(pos[chosen[diff]][0] - origin, 6)       # silicon that ends under the diffusion
                if b - l["z"] <= 0:
                    continue
                l["thickness"] = round(b - l["z"], 6)
        out.append(l)
    return {**stack, "name": title, "layers": out, "from_app": True,
            "note": "Made in the app from an ITF file. It may hold real heights from a PDK: keep it private. "
                    "Wells, substrate and trench are not in an ITF, so their depths are still assumed."}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("map", type=Path, help="map JSON (ITF names -> GDS layers)")
    ap.add_argument("-o", "--out", type=Path, help="stack JSON to write")
    ap.add_argument("--print", action="store_true", help="print the ITF cross-section")
    a = ap.parse_args(argv)
    stack, pos = build_stack(a.map)
    if a.print or not a.out:
        print(f"{'layer':12s} {'kind':10s} {'bottom':>8s} {'top':>8s} {'thick':>7s}   (um, z=0 at origin)")
        for name, (b, t, kind) in sorted(pos.items(), key=lambda kv: (-kv[1][1], -kv[1][0], kv[0])):
            print(f"{name:12s} {kind:10s} {b:8.4f} {t:8.4f} {t - b:7.4f}")
    if a.out:
        lines = ['{']
        head = {k: v for k, v in stack.items() if k not in ("layers", "ignore")}
        for k, v in head.items():
            lines.append(f"  {json.dumps(k)}: {json.dumps(v)},")
        for key in ("layers", "ignore"):
            lines.append(f'  "{key}": [')
            rows = [json.dumps(r, separators=(", ", ": ")) for r in stack[key]]
            lines += [f"    {r}," for r in rows[:-1]] + ([f"    {rows[-1]}"] if rows else [])
            lines.append("  ]," if key == "layers" else "  ]")
        lines.append("}")
        a.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("wrote", a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
