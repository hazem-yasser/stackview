# stackview: GDS to 3D, design note (first version)

A small Python tool that reads a GDSII file and builds a 3D model of the layout.
Main test case: the symmetric Lab 3 top cell `lab03/Div2_top_sym` (a commercial PDK);
also run on `lab03/Div2_top`.

Lives in `LAYOUT/stackview/`. The input GDS files stay with their lab, in
`LAYOUT/Labs /Lab 3/gds/`.

```
stackview/
  stackview.py              the tool (one file)
  itf2stack.py          builds a stack file from the foundry ITF (real thicknesses)
  stacks/private_itf.json   default stack, GENERATED from the foundry ITF (private: PDK data)
  stacks/private_itf_map.json  hand-edited: ITF names -> GDS layers, colours, substrate/STI/oxide
  pdk/                  your PDK files, e.g. the ITF (private, git-ignored)
  USAGE.md              terminal guide: install, options, recipes
  viewer_template.html  the interactive viewer (filled in by stackview)
  pyproject.toml        `pip install -e .` -> `stackview` and `itf2stack` commands
  tests/                synthetic test GDS + pytest checks
  tests/make_test_gds.py  makes a small synthetic GDS for testing
  out/                  results (Div2_top.*, Div2_top_sym.*, Div2_top_crop_FEOL.*, test/)
```

## 1. The problem: a GDS has no third dimension

A GDS file only holds 2D polygons, each tagged with a pair of numbers
(layer;datatype), for example 31;0. It has no height, no thickness, no
material, and it does not say which layers are real masks and which are only
markers (boundary, text, implant, dummy, LVS marker). So the 3D model cannot
come from the GDS alone. It always needs an outside description of the
process: the **stack**.

The rule that keeps it deterministic: **the GDS gives x and y, the stack gives
z, and nothing else is guessed.** Each polygon on a drawn layer is pushed
straight up ("extruded") from `z_bottom` to `z_top`. The same GDS plus the
same stack file always gives the same output, byte for byte.

## 2. Assumptions: the stack file

`stacks/private_itf.json` maps every GDS layer;datatype to one of three things:

| Case | What happens | Examples |
|---|---|---|
| **Drawn layer** | extruded between `z` and `z + thickness`, with a colour and opacity | NW 3;0, OD 6;0, PO 17;0, M1 31;0 … M9 39;60, AP 74;0 |
| **Via / contact** | no fixed height: it is a vertical connector from the top of the layer it lands on to the bottom of the layer above (`land_on`, `to`) | CO 30;0 (PO or OD to M1), VIA1 51;0 (M1 to M2) … RV 85;0 |
| **Ignored** | listed with a reason, counted in the report, never drawn | PP/NP implants 25/26, VT markers 12/13, PDK marker 75;0, prBoundary 108;0, text 127;0, pin shapes 131–139;0, dummies x;1 |

Anything in the GDS that is in none of these lists is **unknown**: it is
skipped and printed as `UNKNOWN 75;0 … add it to the stack file` (or the run
stops, if `"unknown_layers": "error"`). That is how the stack grows: the
Lab 3 run found 75;0, the layer map showed it is the `PDK drawing` device marker,
so it went into the ignore list.

**Update (v2): heights now come from the PDK's own files.** A PDK holds the
cross-section in several places that agree: the ITF (StarRC), the ICT (QRC/Assura) and
the Virtuoso techfile. `itf2stack.py` reads the ITF (typical corner), walks it from the
bottom up and writes the stack, with z = 0 at the silicon surface (top of OD).
Run `itf2stack stacks/private_itf_map.json --print` to see every layer.
Not in the ITF, so still assumed: well depth (1.0 µm under the STI bottom) and the
substrate slab drawn under the well (2.0 µm more).

**Substrate, wells and STI (v2)** are "region" layers: the tool computes them
from the GDS with boolean operations, so they are still deterministic:

| Region | Shape | z |
|---|---|---|
| PSUB | cell area + 0.5 µm margin, minus NW | 1.0 µm under the STI bottom (beside the well) |
| NW | the drawn N-well | same depth as PSUB |
| PSUB_BULK | cell area + margin | 2.0 µm under the well bottom, so the well is enclosed in substrate |
| SI_N / SI_P | silicon under each OD, inside / outside NW | STI bottom to OD bottom |
| STI | cell area minus OD | STI bottom to the silicon surface |
| OXIDE | cell area (off by default, `--show OXIDE`) | surface up to the highest drawn metal |

Vias get their heights from the metals, so changing M2's z moves VIA1 and
VIA2 with it, and the stack cannot drift out of step. CO checks which layer
sits under its centre: on poly it starts at the poly top (0.12 µm with the ITF stack), on OD at
the OD top (0 µm). In Div2_top that gives 287 contacts on OD and 80 on poly.

## 3. Determinism and generality

* **One editable file per process.** All assumptions are in the stack JSON.
  Another PDK (FreePDK45, SKY130, older commercial PDKs) = another JSON,
  passed with `--stack`. The code knows nothing about any one foundry.
* **Pure functions.** read GDS → flatten → group by layer → merge (boolean OR)
  → crop → snap to a 0.1 nm grid → extrude → write. No randomness, no clock
  time in the output, no dict/set ordering left to chance.
* **Sorted output.** Layers sorted by z then name; polygons put in a canonical
  form (counter-clockwise, starting at the lowest-left point, collinear points
  removed) and sorted by position. If several top cells exist, the biggest
  is chosen (ties by name), unless `--cell` is given.
* **Checked.** Every run writes `<cell>.report.json` with what was drawn,
  ignored or unknown, the z range per layer, and a hash of each output file.
  Two runs on Div2_top gave identical .obj/.glb/.stl/.html/.png bytes.
* **Stack is validated** on load: duplicate names, a layer both drawn and
  ignored, a via that refers to a missing layer, or a missing thickness all
  stop the run.

## 4. Libraries

| Job | Library | Why |
|---|---|---|
| read GDS, flatten, boolean merge/crop | **gdstk** | fast (C++), handles references, arrays, paths, Pcell sub-cells |
| triangulate polygon tops | **mapbox-earcut** | tiny, exact for Manhattan and 45° shapes, handles gdstk's keyholed holes |
| geometry math | **numpy** | |
| .glb / .stl export | **trimesh** | standard glTF writer with per-layer colour |
| .obj/.mtl | written by hand | plain text, opens everywhere (Blender, MeshLab, macOS Preview) |
| interactive viewer | **self-written WebGL page** (.html) | one file, no internet, no install: layer on/off, z stretch, top/3D view |
| still picture | **matplotlib** | quick PNG: 3D view + top view to compare with Virtuoso |

Install: `python3 -m pip install gdstk trimesh mapbox-earcut` (numpy and
matplotlib come with Anaconda).

## 5. Simplifications accepted in v1

* Polygons are extruded with vertical walls: no taper, no rounding, no
  conformal dielectric.
* The hierarchy is always flattened (`--depth N` limits how deep it goes;
  `--depth 0` keeps only the top cell's own shapes).
* Each layer is merged into one solid, so net identity is lost (no per-net colour).
* `--bbox X0 Y0 X1 Y1` crops to a window in µm and `--layers OD,PO,CO,M1` draws
  only chosen layers, so big GDS files stay manageable.
* `--z-scale` stretches heights for viewing (the viewer has a slider too).

## How to run it (reproducible by hand)

1. Stream the cell out to GDS (Virtuoso `strmout`, KLayout or Magic).
2. Put the GDS anywhere.
3. Build the model (from `LAYOUT/stackview/`): `python3 stackview.py "../Labs /Lab 3/gds/Div2_top_sym.gds"`
4. Open `out/Div2_top_sym.html` in a browser (drag = rotate, wheel = zoom,
   untick layers to look inside).

Useful variants:

```
python3 stackview.py "../Labs /Lab 3/gds/Div2_top.gds" --layers OD,PO,CO,M1 --bbox 0 0 3 4.7 --z-scale 3 --out out/Div2_top_crop_FEOL
python3 stackview.py "../Labs /Lab 3/gds/Div2_top.gds" --formats glb       # only the glTF file
python3 stackview.py other.gds --stack stacks/my_pdk.json --cell TOP
```

## Results on Lab 3

**Test case: `Div2_top_sym`** (12.0 × 5.9 µm with its dummy poly rows): 11 layers
drawn, 3,968 input shapes merged into 1,130 solids, 8 layer;datatype pairs
ignored, 0 unknown, all meshes watertight, two runs byte-identical.
Files: `out/Div2_top_sym.{html,glb,obj,stl,png,report.json}` and the
front-end close-up `out/Div2_top_sym_crop_FEOL.*`. To get the GDS, stream out
`-topCell Div2_top_sym` with the same command as above.

**Also run on `Div2_top`:**

`Div2_top` (12.0 × 4.8 µm; the GDS has 33 structures: Div2_FF, the SR latch,
NAND and inverter cells, via cells M1_PO … M4_M3, and nch_lvt/pch_lvt Pcells):
11 layers drawn (NW, OD, PO, CO, M1–M4, VIA1–VIA3), 3,508 input shapes
merged into 996 solids. 8 layer;datatype pairs ignored (implants, VT,
PDK marker, pins), 0 unknown. All layer meshes are watertight.
Files: `out/Div2_top.{html,glb,obj,stl,png,report.json}`, also `Div2_top_sym.*`
and a front-end close-up `Div2_top_crop_FEOL.*`.

## What it simplifies or gets wrong (v1)

1. **Heights (v2): conductor and oxide heights are the PDK's typical-corner ITF values.**
   Well depth and substrate depth are still assumed, and the real fab varies around
   the typical corner.
2. **Substrate, wells, STI and gate oxide are now drawn (v2)**, but as simple blocks.
   No silicide, no junction shapes, no spacers or liners, and the inter-metal oxide
   is one see-through box (`--show OXIDE`), not the ITF's many sub-layers.
3. **Vertical walls, flat tops.** Real metal is trapezoid-shaped and the upper
   levels are not planar over steps.
4. **Contact landing uses the contact's centre point only.** A contact
   half on poly and half on OD takes the first match (poly).
5. **Logical layers are thrown away:** implants (PP/NP), VT layers, pins,
   text labels, boundaries, dummy fill. So the model cannot show NMOS vs PMOS
   by implant, or net names.
6. **One merged solid per layer:** no per-net colours, and touching shapes
   of different nets on the same layer cannot touch on silicon anyway, so this
   only matters for highlighting.
7. **Lab 2's changed layer map** (12/13 read as HVT) is not handled
   separately. Both are implant markers and are ignored either way.
8. **The PNG's 3D panel** uses matplotlib, which sorts faces badly, so some
   shapes look like they are in front when they are not. Use the HTML or
   GLB for the true picture. The PNG's top view is fine.
9. **Big chips:** everything is flattened into memory and the HTML file
   embeds every vertex (Div2_top: 0.66 MB). Tested only on small cells; for a
   full chip use `--bbox`, `--layers` and `--depth`.
10. **Pin-only metal**: a shape drawn only on a pin purpose (131;0 …) and not on
    drawing would be missing. That is rare in commercial flows, because pins sit on top of drawing shapes.

## v0.3 additions (viewer and packaging)

* **Sub-cell labels.** Before flattening, the tool lists every cell placed directly in
  the drawn cell (arrays expanded) with its bounding box. Via cells and Pcell masters are
  skipped (`--cells-skip`). The viewer draws a coloured outline above each placement with
  its name and number; the PNG top view shows the same outlines. Only one level is labelled;
  to see the next level, draw that cell with `--cell`.
* **Viewer:** a panel you can hide (H), show all / hide all for layers and for cells, an
  exploded view, a cross-section cut along x or y, top/3D/side views, keyboard shortcuts,
  and a PNG export with the labels.
* **Commands:** `pip install -e .` gives `stackview` and `itf2stack` everywhere; `--open` opens
  the viewer. Tests: `python3 -m pytest -q`.
* The viewer is a separate template (`viewer_template.html`); the generated .html still
  embeds everything and works offline.

Known viewer limits: the cut leaves the solids open (no cap face on the cut), labels can
overlap when cells are small, very large designs make a large .html (Div2_top_sym: 0.8 MB),
and the PNG's 3D panel leaves out the silicon blocks because matplotlib cannot sort them.

## v0.4 additions (nets, picking, ruler, STI grow)

* **Net extraction from geometry** (`extract_nets`). Every merged shape of a conducting
  layer (metal, poly, diffusion, via) is a piece. A layer with `cut_by` is split first:
  OD − PO = source/drain pieces, OD ∩ PO = channel pieces with no net. Each via polygon's
  centre is looked up (bounding-box pre-filter, then point-in-polygon) in its `to` layer
  and in the first `land_on` layer that has a shape there; the two pieces are joined in a
  union-find. Nets are numbered by their lowest (layer, piece), so the numbering is
  deterministic.
* **Names.** Labels are collected with their instance path by walking the hierarchy and
  composing each placement's transform (mirror, magnify, rotate, move). Top-cell text wins;
  else the pin with the fewest `/` in its path; the rest are aliases. Only text on a layer's
  `label_layers` counts (Pcell info text 63;63 and device text 127;0 are skipped). A first
  try used flattened labels with only the top-level instance as path; that gave several
  different nets the same name (`latch#1/A` was really the `A` pin of two different NAND
  gates inside it). Full paths fixed it.
* **Lab 3 result.** Div2_top_sym: 139 nets, 15 named. The named ones show the real
  divide-by-2: `latch#1/Q = latch#2/D`, `latch#2/QB = latch#1/D`, `CKOUT = latch#2/Q`,
  the two inverters make CK for each latch. LVS reports 15 nets after its gate
  recognition; the other 124 here are internal series nodes and the floating poly/OD of
  the dummy/cap/edge cells, which LVS also merges or drops.
* **Viewer picking.** Each prism gets an id; a second render writes id + 1 as a colour
  into an offscreen framebuffer and one pixel is read back on click, so picking respects
  the cut plane, explode and z-stretch exactly. Each vertex also carries its net id, so
  highlighting a net is one shader uniform (no re-upload).
* **Ruler.** The click ray is intersected with the plane of the picked shape's top face;
  distances are reported in real µm (z-stretch and explode removed).
* **STI `minus_grow`.** Subtracted shapes are grown with `gdstk.offset` (miter joins) before
  the boolean; tested against the exact area change.
* **Repo prep.** README, `.gitignore` (PDK files, the generated stack and `out/` are
  ignored), `docs/demo` made from the synthetic GDS only, `git init` with no commit.

## Ideas not built yet

1. Capped cross-sections (closed cut faces), like a TEM/SEM slice picture.
2. Deeper cell hierarchy in the panel (a tree), with click-to-isolate.
3. Read Calibre LVS net names (`.ixf/.nxf`, or the SVDB) to match the schematic names.
4. Device recognition (MOS = PO over OD) to list transistors and their W/L.
5. OASIS input and a level-of-detail mode for full chips (only the window you look at).

## Next steps (older list)

* Read real thicknesses from the PEX rule deck or ICT file into the stack.
* Colour by net using the LVS-extracted layout (or GDS text labels).
* Optional substrate and dielectric slabs, and an "exploded" view.
* OASIS input (gdstk can read it already: `gdstk.read_oas`).

## v0.5 (SKY130 showcase)

* `stacks/sky130.json`: heights from the PDK's `sky130A-extract.tech`, shifted so that z = 0 is the
  top of diffusion; the well depth and the bulk substrate are assumed.
* `also_gds`: SKY130 cells draw some met1 rails only on the pin layer 68/16, so pin shapes are merged into their metal.
* A region `base` can be a list of layers (DIFF + TAP).
* `auto_stack`: picks the stack from the GDS header (`gdstk.gds_info`), with ties broken by file name.
* Viewer: the view fits the window and the panel (it refits on resize until you move the camera);
  the library prefix is dropped from labels; top-level text shows as clickable tags; picking uses
  a 1-pixel scissor (130 ms down to 3 ms per click).
