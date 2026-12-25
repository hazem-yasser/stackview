# stackview: the commands

This is the guide for the terminal. To use the app instead, read [APP_GUIDE.md](APP_GUIDE.md).

## 1. Install

```bash
python3 -m pip install -e .
```

It needs Python 3.10 or newer. You get three commands: `stackview` (GDS to 3D files), `stackview-studio` (the app) and `itf2stack` (makes a stack file from an ITF file). Keep the folder: the commands run the files in it.

## 2. Get a GDS file

- **Virtuoso**: in the CIW, File, Export, Stream. Or `strmout -library <lib> -topCell <cell> -view layout -strmFile <cell>.gds`.
- **KLayout**: File, Save As, GDS2.
- **Magic**: `gds write <cell>.gds`.

## 3. Make the model

```bash
stackview examples/sky130/div4_sky130.gds --open
```

The terminal lists every layer as **draw**, **off**, **ignore** or **UNKNOWN**. The files go to `out/`:

| File | Open it with |
|---|---|
| `.html` | any browser, also offline |
| `.glb` | Blender, PowerPoint, online glTF viewers |
| `.obj` + `.mtl` | most 3D tools |
| `.stl` | 3D-printing slicers |
| `.png` | a 3D view and a top view with cell outlines |
| `.report.json` | layers, sub-cells, nets and the SHA-256 of every file |

## 4. The 3D page

| Do | How |
|---|---|
| turn, move, zoom | drag, shift-drag or right-drag, scroll |
| identify a shape, light up its net | click it |
| find a net | type part of its name in Nets |
| cross-section between two points | **C**, then click A and B |
| build up the layers | **B** |
| measure | **M**, then click two shapes |
| cut the model along x or y | **X** |
| top, 3D, front view | **T**, **I**, **F** |
| reset, save a picture | **R**, **S** |
| hide the panel | **H** |
| clear everything | **Esc** |

Another web page can hold this page in an iframe and drive it: `postMessage({stackview: 'select', net: 'CKOUT'}, '*')`.

## 5. All options

| Option | Meaning | Example |
|---|---|---|
| `--cell NAME` | cell to draw (default: biggest top cell) | `--cell sky130_fd_sc_hd__buf_2` |
| `--layers A,B` | draw only these layers | `--layers DIFF,POLY,LICON,LI1` |
| `--show A,B` | turn on layers that are off by default | `--show OXIDE` |
| `--hide A,B` | turn off layers | `--hide PSUB,PSUB_BULK,NWELL,STI,SI_N,SI_P` (all silicon) |
| `--bbox X0 Y0 X1 Y1` | build only this window, in µm (spaces or commas) | `--bbox 0 0 3 5.3` or `--bbox 0,0,3,5.3` |
| `--depth N` | flatten only N hierarchy levels | `--depth 1` |
| `--z-scale K` | stretch heights in the files | `--z-scale 3` |
| `--cells-skip REGEX` | sub-cell names not to label (default skips via and Pcell masters) | `--cells-skip "tap\|decap"` |
| `--no-cells` | no sub-cell labels | |
| `--no-nets` | skip net extraction (faster on big layouts) | |
| `--formats a,b` | which files (obj,glb,stl,html,png) | `--formats html` |
| `--out PREFIX` | output path prefix | `--out out/close_up` |
| `--open` | open the viewer when done | |

Examples:

```bash
stackview examples/sky130/div4_sky130.gds --layers DIFF,POLY,LICON,LI1 --bbox 0 0 5 3 --z-scale 3 --out out/close_up
```

```bash
stackview examples/sky130/div4_sky130.gds --hide PSUB,PSUB_BULK,STI --formats html --open
```

**A big chip.** Give a window with `--bbox`. Only the shapes in it are read out, and most of the time goes into opening the file. Use `--formats html`, because the picture is slow for big models. Without `--bbox`, a layout that is too big is refused.

```bash
stackview chip.gds --bbox 1575 1675 1625 1725 --formats html --open
```

With a window, the report counts only what touches it, and `cut_by_window` is the number of nets that reach its edge. Files ending in `.gds.gz` work too.

## 6. When a layer is UNKNOWN

The stack file does not list it. Look the number up in the layer map of your PDK. Add a real layer to `"layers"`, or a marker to `"ignore"` with a reason.

## 7. A stack from an ITF file

The app does this with a few clicks, see [APP_GUIDE.md](APP_GUIDE.md). Use the command when you want full control, for example of the well depths.

An ITF file (StarRC) holds the thickness of every conductor and oxide. Write a map file that says which conductor is which GDS layer, and look at the header of `itf2stack.py` for its format. Then:

```bash
itf2stack stacks/private_mytech_map.json --print
```

```bash
itf2stack stacks/private_mytech_map.json -o stacks/private_mytech.json
```

An ITF has no well or substrate depth, so you set those in the map. Names that start with `private_`, `*.itf` files and the `pdk/` folder are ignored by git. Keep them private.

## 8. Start values for the resistance tool

A stack can carry them, so the app fills them in:

```json
"resist": {"source": "where the numbers come from",
           "sheet": {"MET1": 0.125}, "via": {"VIA": 4.5}}
```

`sheet` is in ohm per square. `via` is ohm for one cut.

## 9. Net names

Shapes that touch through vias and contacts are one net. Diffusion is split by poly, so a source and a drain are different nets. The name is the text in the top cell, else the nearest pin of a placed cell such as `Latch#1/NAND#2/A`, else `n<number>`.
