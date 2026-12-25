# How stackview works

## 1. A GDS has no third dimension

A GDS file holds flat polygons, each with a layer number and a datatype. It has no heights, and it does not say which layers are real and which are markers. So the rule is: **the GDS gives x and y, the stack file gives z, and nothing else is guessed.** A layer that the stack does not list is reported as unknown, never dropped in silence.

## 2. From polygons to solids

```
read GDS -> flatten -> merge each layer -> crop -> snap to a 0.1 nm grid
-> split into nets -> triangulate -> extrude -> write sorted output
```

- **Vias** have no height of their own. They run from the top of the layer they land on to the bottom of the layer above. A contact on poly is therefore shorter than one on diffusion.
- **Regions** (substrate, trench, silicon under the active area, oxide) are not in the GDS. They are computed with booleans from the layers that are.
- **Same input, same bytes.** Polygons are put in one standard form and sorted. There is no clock time or random number in the output.

**Windows of a big chip** (`window.py`). Flattening is what makes a chip slow, not reading it. So the file is read once and stays open. Each visited cell gets an index: the box of every shape and of every placed cell. A window walks down the hierarchy and leaves out each cell, and each copy of an array, whose box misses it. The shapes that are left go through the same merge and crop as before. Shapes are counted cell by cell and multiplied by the placements, which needs no flattening.

## 3. Nets

Every merged shape of a conducting layer is one piece. Diffusion is first cut by poly into source or drain pieces and channels. Each via joins the piece above its centre with the piece below it, using union-find. Names come from the text labels, with their path through the hierarchy.

To find the shape under a point, each layer is filed in a grid of squares. Only shapes near the point are checked, so the time does not explode with the size of the layout.

## 4. The app

| File | Job |
|---|---|
| `start.py` | makes `.venv/`, installs the packages, starts the app |
| `studio.py` | a small web server for this computer only |
| `studio.html` | the page: files, tabs, device lab |
| `viewer_template.html` | the 3D view (plain WebGL, no libraries) |
| `analysis.py` | transistors, tables, resistance, compare, made-up heights |
| `devicelab.py` | the parametric devices, on a made-up process |
| `macapp/` | an optional Mac window around the same page |

The server listens on 127.0.0.1 only. The address holds a random secret, and requests with another host name are refused, so other web pages cannot reach your layout. An export never replaces an older file.

## 5. Transistors

A transistor is a channel: a place where poly crosses diffusion. L is the distance between the two diffusion pieces beside it, and W is the area divided by L. It is a PMOS if its centre is in an N-well. Implants and threshold layers are not read. Fingers with the same type, L, gate and source/drain nets make one row. A device whose gate is tied to its own source or drain net, or whose source and drain are the same net, is listed last in grey.

## 6. Resistance

Each metal or poly piece of the net becomes a grid of square cells, about 8 across the narrowest wire. Neighbouring cells are joined by the sheet resistance, and each via is one resistor. A sparse solver then finds the voltage for 1 A between the two points. The tests compare it with known answers: a straight wire (within 2%), parallel vias (within 1%), and poly resistors in series and in parallel.

Left out: diffusion, current crowding inside a via, temperature, and the difference between drawn and real width.

## 7. The 3D view

- Each solid has a number. To see what is under the mouse, one pixel is drawn with the numbers as colours and read back.
- Highlighting a net changes one value on the graphics card. Nothing is uploaded again.
- The view is drawn at most once per screen refresh.
- The cross-section cuts the outline of each solid with the line A to B, and draws the pieces as rectangles.

## 8. Limits

- Walls are vertical and tops are flat.
- A contact lands on the layer under its centre.
- Nets joined only by a label count as separate, and wells carry no net.
- **Build up** shows a simple order: wells, active area, poly, then contacts and metals by height. It is not a process flow.
- The whole file is kept in memory, about 7 times its size. A chip with more than 600,000 shapes is shown window by window, not all at once.
