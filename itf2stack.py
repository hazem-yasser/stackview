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
    items = []
    for m in re.finditer(rf"^\s*(DIELECTRIC|CONDUCTOR)\s+(\S+)\s*\{{\s*THICKNESS\s*=\s*{NUM}([^\n]*)",
                         text, re.M):
        mf = re.search(r"MEASURED_FROM\s*=\s*(\w+)", m.group(4))
        items.append((m.group(1), m.group(2), float(m.group(3)), mf.group(1) if mf else None))
    vias = [(m.group(1), m.group(2), m.group(3)) for m in
            re.finditer(r"^\s*VIA\s+(\S+)\s*\{\s*FROM\s*=\s*(\S+)\s+TO\s*=\s*(\S+)", text, re.M)]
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
