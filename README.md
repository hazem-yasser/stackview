# stackview

**Turn a GDSII layout into a 3D model you can spin, cut, measure and click on, in one command, with no CAD tool.**

```bash
stackview my_layout.gds --open
```

stackview reads a GDS file and a small JSON *process stack* (the height and thickness of each layer). It writes:

| File | What it is |
|---|---|
| `.html` | A self-contained 3D viewer. It is one file, works offline and needs no install, so you can mail it to anyone. |
| `.glb` | glTF 2.0, with one coloured mesh per layer, for Blender, PowerPoint or any 3D app |
| `.obj` + `.mtl`, `.stl` | for other 3D tools and 3D printing |
| `.png` | a 3D view plus a top view with cell outlines, for reports |
| `.report.json` | what was drawn, ignored or unknown, sub-cells, nets and the SHA-256 of every output |

The same GDS and the same stack always give **byte-identical** files.

![SKY130 divide-by-4 in stackview](docs/demo/div4_sky130.png)

## Schematic to layout: a full-custom clock divider

A divide-by-2 drawn transistor by transistor in SKY130 (no standard cells), next to its
schematic. Click a wire in the schematic and the same net lights up in 3D, or click metal in 3D
to find it in the schematic:
**[live demo](https://hazem-yasser.github.io/stackview/docs/demo/div2_sky130/)**

![Full-custom SKY130 clock divider](docs/demo/div2_sky130/div2_top_sym.png)

Two gated SR latches in a loop and two clock inverters, in two mirrored rows that share DVDD
and one N-well, with OFF dummies around every gate and poly end caps. The same circuit is laid
out in two ways:

| | [paired](https://hazem-yasser.github.io/stackview/docs/demo/div2_sky130/) (main) | [strap](https://hazem-yasser.github.io/stackview/docs/demo/div2_sky130_strap/) (alternative) |
|---|---|---|
| Inputs of the 4x NAND | finger pairs, two contacts each | input A on one poly strap, one contact |
| Output of the 4x NAND | met1 bar | li1 strap |
| Q / QB | met3, crossing on the centre line | met1 only |
| Good for | low resistance, redundancy | less metal, more room to route |
| DRC / LVS (KLayout SKY130 decks) | clean / match | clean / match |
| Simulation | 1 GHz in, 500 MHz out (ss, tt, ff) | 1 GHz in, 500 MHz out (ss, tt, ff) |

The simulation covers the transistors only, without wire parasitics. Each layout is one Python
script: [paired](examples/sky130_div2/paired/draw_div2.py),
[strap](examples/sky130_div2/strap/draw_div2.py) (`klayout -b -r draw_div2.py`).

A page of your own can drive the viewer the same way. Put the `.html` in an iframe and send
`postMessage({stackview: 'select', net: 'CKOUT'}, '*')`. It answers with
`{stackview: 'selected', net: ...}` when the user clicks a shape.

## Try it: a SKY130 divide-by-4

The showcase is a small block made of **real cells from the open-source SkyWater SKY130
library** (`sky130_fd_sc_hd`, Apache-2.0): two `dfxbp_1` flip-flops, each with Q_N fed
back to D, a clock inverter and two output buffers. They sit in two mirrored rows and are
routed li1 → met3, with power brought up to met5. Open the result straight away:
[docs/demo/div4_sky130.html](docs/demo/div4_sky130.html), or build it yourself:

```bash
stackview examples/sky130/div4_sky130.gds --open
```

The layer heights in [stacks/sky130.json](stacks/sky130.json) come from the PDK's own
extraction file (`sky130A-extract.tech`). The net extraction finds the circuit on its own:
`CLKB`, `Q1`, `QB1`, `Q2`, `QB2`, `CKOUT2` and `CKOUT4`, with VPWR and VGND kept apart. To
rebuild the GDS from your own SKY130 install, use
[examples/sky130/make_div4.py](examples/sky130/make_div4.py)
(`--pdk /path/to/sky130A` or `$PDK_ROOT`).

## What you can do in the viewer

- **Click any shape** to see its layer, GDS number, **net name**, the sub-cell it sits in, its size and its z range. Its whole net lights up and everything else fades.
- **Nets panel:** search by net or pin name and click a result to light up the net.
- **Measure (M):** click two shapes to read the distance, with dx, dy and dz in µm.
- **Cut plane (X):** slice along x or y to see the cross-section (well, STI, gate stack, vias).
- **Explode / z-stretch:** pull layers apart, or stretch the vertical scale.
- **Sub-cell outlines and names:** for example `Latch #1` or `NAND #2`. Show or hide each master, or all of them.
- **Layers panel:** show or hide each layer, or all of them. **H** hides the whole panel.
- **Views:** **T** top, **I** 3D, **F** side, **R** reset. **S** saves a PNG that includes the labels and the ruler.

The full manual, with a map of the folder, is [USAGE.md](USAGE.md).

## Install

```bash
cd stackview
python3 -m pip install -e .            # installs the commands stackview and itf2stack
```

This needs Python 3.10 or newer, plus `gdstk numpy mapbox-earcut trimesh matplotlib` (pip installs them). Add `pytest` to run the tests.

## Use

```bash
stackview chip.gds                                   # all formats, into out/<cell>/
stackview chip.gds --open                            # ... and open the viewer
stackview chip.gds --cell INV --depth 1              # a chosen cell, only 1 level down
stackview chip.gds --bbox 0,0,5,5 --layers OD,PO,CO,M1   # crop and pick layers
stackview chip.gds --stack stacks/mytech.json        # your own stack file (default: auto-pick)
stackview chip.gds --hide PSUB,PSUB_BULK,STI --z-scale 2   # hide layers, stretch z
stackview chip.gds --no-nets --no-cells              # faster, with no extra info
stackview --help
```

## The stack file

The stack is a JSON list of layers. Every height comes from this file; nothing is guessed from the GDS.
Without `--stack`, stackview looks at which GDS layers the file uses and picks the stack in
`stacks/` that knows the most of them. It prints which one it picked.

```json
{"name": "M1",  "gds": [31, 0], "kind": "metal", "z": 0.29, "thickness": 0.18,
 "color": "#3a6fd8", "label_layers": [[131, 0]]},
{"name": "VIA1","gds": [51, 0], "kind": "via", "land_on": ["M1"], "to": "M2"},
{"name": "STI", "kind": "region", "z": -0.3, "thickness": 0.3,
 "region": {"base": "bbox", "minus": ["OD"], "minus_grow": 0.0}}
```

- **metal / poly / diffusion / well:** a fixed z and thickness.
- **via:** it spans from the top of the layer it lands on (the first `land_on` layer found under the via centre) to the bottom of `to`. So a contact on poly is shorter than a contact on diffusion.
- **region:** a computed layer that is not in the GDS: substrate, STI, the silicon under the active area, or oxide. It is built with booleans: `base` (`bbox` or a layer), then `and`, then `minus`. `minus_grow` grows the subtracted shapes first. `"thickness": "auto"` fills up to the top of the drawn layers.
- **label_layers:** the text layers that name the nets on this layer.
- **also_gds:** more GDS numbers drawn as this layer, for example pin shapes (68/16 joins met1). Some SKY130 cells draw their power rails only on the pin layer.
- **cut_by:** splits the layer where another crosses it. Diffusion cut by poly gives separate source and drain nets, and a channel that belongs to no net.
- `ignore` lists the layers to skip without warning (implants, markers). Any other unlisted layer is reported as **UNKNOWN**, so nothing is lost silently.

### Make a stack from your PDK's ITF file

If your PDK ships a StarRC `.itf` file, `itf2stack` turns its real thicknesses into a stack:

```bash
itf2stack stacks/mytech_itf_map.json --print       # check the cross-section
itf2stack stacks/mytech_itf_map.json -o stacks/mytech.json
```

The map file says which ITF conductor and via is which GDS layer, and where z = 0 is. See [USAGE.md](USAGE.md).

> A stack generated from a PDK holds PDK data. Keep it out of public repos; this repo's `.gitignore` does that.

## Nets (connectivity from geometry)

stackview joins shapes that touch through vias and contacts. A via joins the piece of its `to` layer above it with the piece of its `land_on` layer below it. Each net gets a name in this order:

1. a **text label in the top cell** on that layer's `label_layers`, for example `CKOUT`;
2. else the shallowest **pin of a placed sub-cell**, named by its instance path, for example `Latch#1/NAND#2/A`;
3. else `n<number>`.

Other names found on the same net are listed as aliases. This is **not LVS**: it does not know about devices, and it treats each well as one piece, not a net. It is meant for seeing and checking, not for sign-off.

## How it works

```
read GDS → flatten → merge each layer (boolean OR) → crop → snap to a 0.1 nm grid
→ split into nets → triangulate (earcut) → extrude to prisms → write sorted output
```

The full design, its assumptions and its limits are in [DESIGN.md](DESIGN.md).

## Tests

```bash
python3 -m pytest -q
```

The tests build a small synthetic layout (`tests/make_test_gds.py`). They check the stack checks, holes in polygons, closed meshes, via landing, sub-cells, nets and pin names, `minus_grow`, cropping, and that outputs are byte-identical.

## Limitations (short list)

- Shapes are flat-topped prisms: no CMP dishing and no conformal dielectrics.
- Region depths such as substrate and well depth are assumptions you set in the stack.
- Nets are geometric only (not LVS), and wells carry no net.
- The viewer keeps every triangle in memory. Very large layouts should be cropped with `--bbox`.

## License

MIT (see [LICENSE](LICENSE)). The SKY130 cells in `examples/sky130/` are Apache-2.0 (see its NOTICE.md).
