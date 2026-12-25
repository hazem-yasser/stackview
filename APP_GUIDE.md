# stackview studio: how to use the app

## Start it

| Computer | Do this |
| --- | --- |
| Windows | double-click `Start on Windows.bat` |
| macOS | right-click `Start on Mac.command`, then Open |
| Linux | run `./start_on_linux.sh` |

If macOS blocks the file, open Terminal in this folder and run `python3 start.py`. That works on every system.

You need Python 3.10 or newer. The first start needs the internet, because it downloads the packages into `.venv/` in this folder. The app opens in your browser. Keep the small terminal window open while you use it.

**A Mac app with its own window.** Run this once, and again if you move the folder. It needs Apple's command line tools (`xcode-select --install`).

```bash
./macapp/build_app.sh
```

Then double-click **Stackview Studio.app**. You can also right-click a `.gds` file, choose Open With, then Stackview Studio.

**Copying it to another computer.** Copy the whole folder without `.venv/` and without the `.app`. Files that start with `private_` are not on GitHub, so copy them yourself if you need them.

## Get a GDS out of Virtuoso

In the CIW: File, Export, Stream. Choose the library, the top cell and the layout view, then Translate. Copy the `.gds` file to your computer.

## Open a layout

Click **Open GDS file**, or drop the file on the window. A `.gds.gz` file works too. Two lists then appear:

- **Cell**: which cell of the file to show.
- **Layer heights (stack)**: the file that gives each layer its height and thickness. The app picks the one that fits best. A GDS file has no heights in it.

## Big layouts: the map

A layout with more than 100,000 shapes opens as a flat map. Darker means more shapes, and the big blocks have their names on them.

1. Scroll to zoom and drag to move.
2. Click a place, or type X and Y. Choose a window of 25, 50, 100 or 200 µm.
3. The line above the map gives the number of shapes and the time to expect. A window that does not fit in memory is refused.
4. Click **Open in 3D**. **Back to map** brings you back.

- The window stays when you change the stack or the heights, and in every export. Compare looks at the same window of both files.
- A net that reaches the window edge is marked **cut**: it may go on outside, and two cut nets can be one net on the chip. A transistor at the edge is marked **incomplete**: its W, L and fingers can be wrong.
- A cell keeps its number, such as `buf_1#1354`, in every window.
- While the app works it shows the step. **Cancel** stops it after that step. Reading the file itself takes a few seconds and cannot be interrupted.
- If the picture export says the model is too big, click the 3D view and press **S**.

## Real heights from an ITF file

The colours and layer numbers come from the stack you chose. The heights can come from your PDK instead:

1. Open a layout. The stack must already know its layers.
2. Click **Real heights from an ITF file** and choose the `.itf` file, or drop it on the window.
3. Check the list. It shows which ITF layer the app matched with each of your layers. Fix a wrong one in its menu.
4. Click **Use these heights**.

To try it, open a SKY130 example and use `examples/sky130_example.itf`. That file holds the public SKY130 heights, so the model does not change. Change a number in the file and load it again to see a layer move.

- The file is read on your computer and is not sent anywhere. The result is saved as a stack whose name starts with `private_app_`, and git ignores those.
- An ITF has no wells, substrate or trench, so their depths are still assumed.
- Keep **Use made-up heights** ticked when you export something for other people.

## Move around

| To do this | Do this |
| --- | --- |
| Turn | drag |
| Move sideways | shift + drag, or right-drag |
| Zoom | scroll |
| Select a net | click a shape |
| Hide layers, cut the model, pull layers apart | **Layers and cut** |

## The buttons at the top

- **Cross-section**: click point A, then point B. You see the side view along that line. Click a piece in it to select its net.
- **Build up**: adds the layers one by one, from the substrate up. It is a simple order, not the full fabrication flow.
- **Measure**: click two shapes to get the distance.
- **Clear**: removes the selection and any marks.

## The tabs on the right

- **Devices**: every transistor, with type, total W, L, fingers and nets. Click one to see it. Grey rows are tied off, like dummies.
- **Nets**: shapes, vias and metal area of each net. Type in the box to find one.
- **Resistance**: click two points on one net. The app splits the shapes into small squares and solves the resistor network. Type your own sheet and via resistances below it.
- **Layers**: area and density of each layer.
- **Compare**: choose an older GDS file to see what changed, layer by layer.
- **Export**: 3D page, 3D model, 3D print, picture or GDS. Files go to `Downloads/stackview`.

## Device lab

Build a MOSFET, a poly resistor, a MOM capacitor or a spiral inductor with sliders. The 3D view and the numbers follow. The process is made up for teaching, so do not copy its sizes into a real design.

## Limits

- One 3D model can hold up to 600,000 shapes, or fewer on a computer with little memory. An open file takes about 7 times its size in memory.
- It is not DRC, LVS or PEX. Use Calibre for those.
- PMOS or NMOS is decided by the N-well only. Threshold flavours are not read.
- The resistance leaves out diffusion. A result depends on the values you type.
- Two pieces of a net joined only by a label count as two nets.

## Before you share a file

Heights that come from a foundry PDK are under NDA. When a stack whose name starts with `private_` is open, the Export tab ticks **Use made-up heights** for you. Leave it ticked. Never share `pdk/` or `stacks/private_*.json`.

## The files

| File | What it does |
| --- | --- |
| `stackview.py` | reads the GDS, finds nets, makes the 3D shapes |
| `window.py` | keeps a big file open, counts its shapes, draws the map and cuts windows out |
| `viewer_template.html` | the 3D view |
| `analysis.py` | transistors, tables, resistance, compare, made-up heights |
| `devicelab.py` | the four devices |
| `start.py` | installs the packages and starts the app |
| `studio.py`, `studio.html` | the app: a server on this computer only, and its page |
| `macapp/` | the Mac window |
| `tests/` | run with `python3 -m pytest -q` |
