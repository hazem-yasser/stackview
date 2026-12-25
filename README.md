# stackview

**See a chip layout in 3D. Open a GDSII file, then turn it, cut it, trace its nets and measure it. No CAD tool needed.**

![stackview studio with a SKY130 clock divider](docs/demo/studio.gif)

The video above, in better quality: [studio.mp4](docs/demo/studio.mp4). You can also try the 3D view in your browser, with nothing to install: **[live demo](https://hazem-yasser.github.io/stackview/docs/demo/div2_sky130/)**.

## Start the app

You need [Python 3.10 or newer](https://www.python.org/downloads/). Download this repository (Code, then Download ZIP), unpack it, and:

| Computer | Do this |
|---|---|
| Windows | double-click `Start on Windows.bat` |
| macOS | right-click `Start on Mac.command`, then Open |
| Linux | run `./start_on_linux.sh` |

If macOS blocks the file, or for any system, this does the same in a terminal: `python3 start.py`.

The first start downloads the Python packages into a folder inside this one. It needs the internet and takes a minute or two. Later starts need no internet. The app opens in your browser, but it runs only on your computer: your layout is not sent anywhere.

On a Mac you can also build an app with its own window: `./macapp/build_app.sh`.

Then click an example, or drop your own `.gds` file on the window. The full guide is [APP_GUIDE.md](APP_GUIDE.md).

## What it does

| Tool | What you get |
|---|---|
| **Big chips** | a flat map of the whole chip; click a place and only that window is built in 3D |
| **3D view** | click a shape to light up its whole net; hide layers, pull them apart, cut the model |
| **Cross-section** | click two points and see the side view along that line |
| **Build up** | the layers appear one by one, from the substrate up |
| **Devices** | every transistor with its type, W, L, fingers and nets |
| **Resistance** | click two points on a net to estimate the resistance between them |
| **Compare** | what changed between two versions of a layout, layer by layer |
| **Real heights** | give the app an ITF file from your PDK; the file stays on your computer |
| **Device lab** | build a MOSFET, resistor, MOM capacitor or inductor with sliders |
| **Export** | a 3D page that opens in any browser, `.glb`, `.stl`, `.png` |

It is for looking, checking and learning. It is **not** DRC, LVS or PEX.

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

## Use it from the terminal

```bash
python3 -m pip install -e .
```

```bash
stackview my_layout.gds --open
```

This writes the 3D page, the 3D models, a picture and a report. The same GDS and the same stack always give byte-identical files. Every option is in [USAGE.md](USAGE.md).

## The stack file

A GDS file has no heights in it. They come from a *stack*: a JSON list of layers in `stacks/`. The tool picks the stack that knows the most layers of your file, or you choose one. `sky130.json` is included. For another process, write one like this:

```json
{"name": "MET1", "gds": [68, 20], "kind": "metal", "z": 1.0499, "thickness": 0.36,
 "color": "#3a6fd8", "label_layers": [[68, 5]]},
{"name": "VIA", "gds": [68, 44], "kind": "via", "land_on": ["MET1"], "to": "MET2"},
{"name": "STI", "kind": "region", "z": -0.33, "thickness": 0.33,
 "region": {"base": "bbox", "minus": ["DIFF", "TAP"]}}
```

- **metal / poly / diffusion / well:** a fixed z and thickness.
- **via:** it spans from the top of the layer it lands on (the first `land_on` layer found under the via centre) to the bottom of `to`. So a contact on poly is shorter than a contact on diffusion.
- **region:** a computed layer that is not in the GDS: substrate, STI, the silicon under the active area, or oxide. It is built with booleans: `base` (`bbox` or a layer), then `and`, then `minus`. `minus_grow` grows the subtracted shapes first. `"thickness": "auto"` fills up to the top of the drawn layers.
- **label_layers:** the text layers that name the nets on this layer.
- **also_gds:** more GDS numbers drawn as this layer, for example pin shapes (68;16 joins met1). Some SKY130 cells draw their power rails only on the pin layer.
- **cut_by:** splits the layer where another crosses it. Diffusion cut by poly gives separate source and drain nets, and a channel that belongs to no net.
- `ignore` lists the layers to skip without warning (implants, markers). Any other unlisted layer is reported as **UNKNOWN**, so nothing is lost silently.

If your PDK has a StarRC `.itf` file, the app can take the heights from it: open a layout, then click **Real heights from an ITF file**. Try it with `examples/sky130_example.itf`. The command `itf2stack` does the same with a map file, see [USAGE.md](USAGE.md).

> A stack made from a commercial PDK holds confidential data. Name it `private_<something>.json`: git then ignores it, and the app offers made-up heights when you export.

## Nets (connectivity from geometry)

stackview joins shapes that touch through vias and contacts. A via joins the piece of its `to` layer above it with the piece of its `land_on` layer below it. Each net gets a name in this order:

1. a **text label in the top cell** on that layer's `label_layers`, for example `CKOUT`;
2. else the shallowest **pin of a placed sub-cell**, named by its instance path, for example `Latch#1/NAND#2/A`;
3. else `n<number>`.

Other names found on the same net are listed as aliases. This is **not LVS**: it does not know about devices, and it treats each well as one piece, not a net. It is meant for seeing and checking, not for sign-off.

## Speed

Measured on an Intel Mac laptop, with a layout at 0.07 mm by 0.04 mm as the large case:

| Layout | Triangles | Time to open | While turning |
|---|---|---|---|
| small block | 22 thousand | 0.5 s | 53 frames/s |
| the same block, 25 times | 557 thousand | 12 s | 52 frames/s |

The test setup itself could not show more than 59 frames per second.

**A full chip** opens as a flat map. Click a place, and only that window is built in 3D: **[live demo](https://hazem-yasser.github.io/stackview/docs/demo/big_chip/)**.

![The map of a generated chip in the app](docs/demo/big_chip/map.jpg)

Measured on the same laptop (16 GB of memory) with this generated chip: 1.5 by 1.5 mm, 312,242 standard cells, 18 million shapes.

| Step | Shapes | Time | Memory of the app's engine |
|---|---|---|---|
| map of the whole chip | 18 million, counted but not flattened | 2.4 s | 0.4 GB |
| 50 µm window | 22,322 | 1.7 s | 0.4 GB |
| 100 µm window | 87,204 | 6.4 s | 1.0 GB |
| 200 µm window | 353,222 | 29 s | 1.6 GB |

The time is the engine's. The browser needs a few seconds more to draw a big window, and its own memory. Showing a whole chip in 3D at once is not possible yet.

The chip is made of the open cells in this repository, with random placement and wiring. It is not a working circuit. Build it yourself, then open the file in the app:

```bash
python3 examples/big_chip/make_big_chip.py out/big_chip.gds
```

## Tested on

Every push runs on Windows, Ubuntu and macOS, with Python 3.10 and 3.13: first start with `start.py`, all tests, and a window of the big chip ([results](https://github.com/hazem-yasser/stackview/actions/workflows/tests.yml)).

The page itself was checked by hand on macOS only. If something looks wrong on Windows or Linux, please open an issue.

Run the tests with `python3 -m pytest -q`. How it works inside, and its limits, are in [DESIGN.md](DESIGN.md).

## License

MIT (see [LICENSE](LICENSE)). The SKY130 cells in `examples/sky130/`, also used in the big-chip demo, are Apache-2.0 (see its NOTICE.md).
