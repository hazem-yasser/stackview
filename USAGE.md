# stackview: terminal guide (v0.4)

This is the manual. Start with the folder map, then section 3 to make a model.

## 0. Folder map: what is where

```
LAYOUT/
├── Labs /Lab 3/gds/            your GDS files (input), streamed out from Virtuoso
└── stackview/                      the tool (this folder)
    ├── README.md               one-page overview (the GitHub front page)
    ├── USAGE.md                this manual: every command and option
    ├── DESIGN.md               why it works the way it does, assumptions, limits
    ├── stackview.py                the main command: GDS -> 3D files
    ├── itf2stack.py            second command: foundry ITF -> stack file
    ├── viewer_template.html    the 3D viewer; stackview fills it with your layout
    ├── pyproject.toml          install recipe (pip install -e .), version
    ├── requirements.txt        the Python packages it needs
    ├── stacks/                 layer heights ("stack files")
    │   ├── private_itf.json        DEFAULT: real heights, generated from the ITF  [private]
    │   ├── private_itf_map.json  you edit this: ITF names -> GDS layers, assumed depths
    ├── pdk/                    the copied ITF file + publishing checklist   [private]
    ├── tests/                  python3 -m pytest -q
    │   ├── make_test_gds.py    builds a small fake layout to test with
    │   └── test_stackview.py       the 10 checks
    ├── docs/demo/              example output made from the fake layout (for GitHub)
    └── out/                    everything stackview writes (safe to delete)       [ignored]
```

`[private]` and `[ignored]` folders are listed in `.gitignore`, so git never commits them.

**Where to go for what**

| I want to … | Go to |
|---|---|
| look at a layout in 3D | section 3: `stackview <file.gds> --open` |
| use the viewer (click, nets, ruler, cut) | section 4 |
| crop, pick layers, stretch heights | section 5 |
| change a layer's height, colour, or the well/substrate depth | edit `stacks/private_itf_map.json`, then run `itf2stack` (section 6) |
| quick colour change only | edit `stacks/private_itf.json` directly (it is overwritten next time you run `itf2stack`) |
| a layer says UNKNOWN | section 7 |
| check the tool still works after a change | section 8 |
| understand net names | section 9 |
| STI, well and substrate sizes | sections 10 and 11 |

Two commands:

| Command | What it does | How often you run it |
|---|---|---|
| `stackview` | GDS file → 3D model (viewer page + 3D files) | every time you want a model |
| `itf2stack` | foundry ITF file → stack file (real layer heights) | **once per PDK / metal option**, or after you edit the map file |

## 1. Install (once)

Needs Python 3.10+ (Anaconda's `python3` here is 3.11). Packages: gdstk (read GDS,
booleans), numpy, mapbox-earcut (triangles), trimesh (.glb/.stl), matplotlib (.png).

```bash
cd stackview
```

```bash
python3 -m pip install -e .
```

That installs the packages **and** the two commands `stackview` and `itf2stack`, usable from
any folder. (`-e` = "editable": the commands run the files in this folder, so edits take
effect at once. Do not move or delete the folder.) Check:

```bash
stackview --help
```

Without installing, the same works as `python3 stackview.py …` / `python3 itf2stack.py …`
from inside the folder, after `python3 -m pip install -r requirements.txt`.

## 2. Get a GDS from Virtuoso

```bash
# in your Virtuoso work area (Cadence), stream the cell out to GDS:
strmout -library <lib> -topCell <cell> -view layout -strmFile <cell>.gds \
  -layerMap <your PDK>.layermap -case Preserve
```

Any GDSII or OASIS-converted file works; KLayout and Magic can export GDS too.

## 3. Make the model

```bash
stackview "Labs /Lab 3/gds/Div2_top_sym.gds" --open
```

(run from `LAYOUT/`; `--open` opens the viewer in your browser when done). The terminal
prints every layer as **draw** (with z range), **off**, **ignore** (with reason) or
**UNKNOWN**, then the sub-cells it labelled. Files go to `stackview/out/` (or `--out`):

| File | Open with |
|---|---|
| `<cell>.html` | any browser, offline: the interactive viewer (section 4) |
| `<cell>.glb` | Blender, macOS Preview/Quick Look, online glTF viewers |
| `<cell>.obj` + `.mtl` | Blender, MeshLab, most 3D tools |
| `<cell>.stl` | 3D-printing slicers (one colour) |
| `<cell>.png` | still picture: 3D view + top view with sub-cell outlines |
| `<cell>.report.json` | what was drawn/ignored/unknown, z ranges, sub-cells, file hashes |

## 4. The viewer (.html)

| Do | How |
|---|---|
| rotate / pan / zoom | drag / shift-drag or right-drag / wheel |
| hide or show the whole panel | **H**, or the × button (☰ brings it back) |
| layers | tick boxes; **show all / hide all** buttons |
| sub-cells (outline + name over each placed cell) | tick box per cell; **show all / hide all**; "cell names" turns all labels off. Cells placed more than 8 times (e.g. Div_cap ×40) start hidden |
| stretch heights | "z stretch" slider |
| pull layers apart | "explode" slider |
| cross-section | "cut" along x or y (key **X** cycles), "cut at" slider, "keep the other side" |
| standard views | buttons top / 3D / side, keys **T / I / F**, **R** reset |
| save a picture | "save PNG" or **S** (labels and ruler included) |
| **identify a shape** | click it: a box on the right shows layer, GDS number, net, sub-cell, size, z range. Its whole net lights up |
| **find a net** | "Nets" section: type part of a name (`CK`, `Latch#1/Q`), click a result; "also unnamed nets" lists `n12`-style nets too |
| **clear** | **Esc** or "clear highlight" |
| **measure** | "measure" or **M**, then click two shapes: distance in µm with dx, dy, dz (points sit on the top face of each shape). **M**/Esc stops |

## 5. All `stackview` options

| Option | Meaning | Example |
|---|---|---|
| `--cell NAME` | cell to draw (default: biggest top cell) | `--cell Div2_FF` |
| `--layers A,B` | draw only these layers | `--layers OD,PO,CO,M1` |
| `--show A,B` | turn on layers that are off by default | `--show OXIDE` |
| `--hide A,B` | turn off layers | `--hide PSUB,PSUB_BULK,NW,STI,SI_N,SI_P` (all silicon) |
| `--bbox X0 Y0 X1 Y1` | crop window in µm (spaces or commas) | `--bbox 0 0 3 5.3` or `--bbox 0,0,3,5.3` |
| `--depth N` | flatten only N hierarchy levels | `--depth 1` |
| `--z-scale K` | stretch heights in the files | `--z-scale 3` |
| `--cells-skip REGEX` | sub-cell names not to label (default skips via and Pcell masters) | `--cells-skip "_CDNS_|Div_cap"` |
| `--no-cells` | no sub-cell labels | |
| `--no-nets` | skip net extraction (faster on big layouts) | |
| `--formats a,b` | which files (obj,glb,stl,html,png) | `--formats html` |
| `--out PREFIX` | output path prefix | `--out out/sym_close` |
| `--open` | open the viewer when done | |

Recipes (from `LAYOUT/`):

```bash
stackview "Labs /Lab 3/gds/Div2_top_sym.gds" --layers OD,PO,CO,M1,STI,SI_N,SI_P,NW,PSUB,PSUB_BULK --bbox 0 0 3 5.3 --z-scale 3 --out stackview/out/Div2_top_sym_crop_FEOL
```

```bash
stackview "Labs /Lab 3/gds/Div2_top_sym.gds" --show OXIDE --hide PSUB,PSUB_BULK,NW --out stackview/out/Div2_top_sym_oxide --open
```

```bash
stackview "Labs /Lab 3/gds/Div2_top_sym.gds" --cell Div2_gated_SR_latch --open
```

## 6. `itf2stack`: real heights from the PDK

**What it is.** The PDK describes the chip's cross-section (every oxide and metal, from
the substrate to the passivation, with thickness) in an ITF file, which is what the
StarRC extractor reads. `itf2stack` turns that into the stack file `stackview` uses. You only
need it when the stack must change: a new PDK, another metal option, or edits to the map.

**Inputs.**
* the ITF from your PDK, copied to `pdk/process_typical.itf` (keep it private)
* the map file `stacks/private_itf_map.json`, the **only file you edit by hand**:
  which ITF conductor is which GDS layer and colour, plus the layers the ITF does not
  describe (N-well/substrate depth, STI, oxide) written as `"top:FOX_B"`, `"bottom:OD"`
  or numbers.

**Step 1: look at the cross-section** (prints, writes nothing). From `stackview/`:

```bash
itf2stack stacks/private_itf_map.json --print
```

**Step 2: write the stack file** that `stackview` uses by default:

```bash
itf2stack stacks/private_itf_map.json -o stacks/private_itf.json
```

**Step 3:** run `stackview` again (section 3); new heights apply.

Other metal option: copy its ITF into `pdk/`, copy the map to a new name, change `"itf"`
and the metal list, run `itf2stack` on it and pass the new stack with `--stack`.

`pdk/` and `stacks/private_itf.json` hold foundry data: keep them private (see `pdk/README.md`).

## 7. When it says UNKNOWN

```
UNKNOWN  75;0    80 polys  -> add it to the stack file
```

Look the number up in the layer map (your PDK's `.layermap` file), add it to `"ignore"` (marker or
logical layer) or to `"conductors"`/`"extra"` (real layer) in the map file, then repeat
section 6, step 2.

## 8. Tests

```bash
python3 -m pytest -q
```

from `stackview/`: 10 checks (stack validation, hole handling, closed meshes, contact landing,
sub-cells, nets and pin names, STI grow, crop/filter, byte-identical repeat runs) on a
synthetic GDS; no PDK needed.

## 9. Nets: how names are chosen, how to check them

The terminal line `nets 139 found, 15 named (top-level: CKIN, CKOUT, DVDD, DVSS)` comes
from geometry: shapes joined through CO and vias are one net; OD is cut by PO, so source and
drain are separate nets and the channel has none. Names, in order:

1. text in the top cell on the layer's `label_layers` (M1 131;0, M2 132;0 … in the stack);
2. the shallowest sub-cell pin, with its instance path: `Div2_gated_SR_latch#1/Div_2x_NAND#2/A`;
3. `n<number>` if nothing names it.

`#k` is the same number the viewer shows on the cell outline (placements sorted by name,
then position). The full list with aliases is in `<cell>.report.json` → `nets.named`.
Check one by hand: click the net in the viewer, then compare with the LVS report's net list.
Unnamed nets are internal nodes (between series transistors) and the floating poly/OD of
dummy and cap cells.

## 10. STI: how much area it takes

`STI` = (cell extents + `region_margin`, default 0.5 µm) **minus OD exactly**, from the
bottom of the FOX_C oxide up to the top of OD; this is how the real mask works (OD defines
active, the trench is everywhere else). To make the active area a bit bigger than drawn
(STI stops short of OD), add `"minus_grow"` in µm to the region in your stack file:

```json
{"name": "STI", "kind": "region", "region": {"base": "bbox", "minus": ["OD"], "minus_grow": 0.02}, ...}
```

A negative value shrinks OD instead. `--bbox` crops the region to the window.

## 11. Well and substrate: depths and how to change them

The ITF has no well or substrate depth, so these are assumptions in
`stacks/private_itf_map.json` → `extra` (each has an `"assumed"` note):

| Layer | z (µm, 0 = silicon surface) | What it is |
|---|---|---|
| STI | −0.30 … 0 | trench oxide, depth from the ITF |
| NW | −1.30 … −0.30 | N-well, about 1.3 µm deep from the surface (typical for deep-submicron CMOS: 1–1.5 µm) |
| PSUB | −1.30 … −0.30 | p-substrate beside the well |
| PSUB_BULK | −3.30 … −1.30 | p-substrate under everything: the well is a pocket inside it |

A real wafer is about 775 µm thick (100–300 µm after back-grinding). Drawing all of it
would hide the transistors, so only a 3.3 µm slab is drawn. To change it, edit
`"thickness"` of NW (well depth) or PSUB_BULK (bulk shown), then:

```bash
itf2stack stacks/private_itf_map.json --print
```
```bash
itf2stack stacks/private_itf_map.json -o stacks/private_itf.json
```

`"z_top": "bottom:NW"` means "the top of this layer is the bottom of NW", so the bulk
follows the well when you change its depth.

## 12. SKY130 showcase and automatic stack choice

```bash
stackview examples/sky130/div4_sky130.gds --open
```

A divide-by-4 built from real `sky130_fd_sc_hd` cells (Apache-2.0, see
`examples/sky130/NOTICE.md`). Ports CLKIN (left edge) and CKOUT2/CKOUT4 (right edge) are
met3 pins; the viewer shows top-level labels as dark tags (click one to light up its net;
"net labels" turns them off). Rebuild the GDS from your SKY130 install:

```bash
python3 examples/sky130/make_div4.py --pdk $PDK_ROOT/sky130A
```

Without `--stack`, stackview picks the file in `stacks/` that knows most of the GDS's layers and
prints its choice (SKY130 GDS → `sky130.json`, Lab 3 GDS → `private_itf.json`).

**Viewer speed** (Div2_top_sym, 22k triangles, full screen): about 0.5 ms per frame with
or without nets; nets add about 25 % to the file size (1.0 MB vs 0.8 MB). A click to identify takes about 3 ms; it only draws the pixel
under the mouse.
