# flexroute

flexroute is an autorouter for single-layer KiCad boards that draws curved, bundled tracks in the style of a hand-laid flex circuit. Tracks follow the obstacles they pass at any angle, run side by side where they head the same way, neck down only where a gap requires it, and get teardrops and rounded joints. One command turns a placed board and a short settings file into a routed board, and the same inputs give the same file.

It suits flex circuits, membrane panels, LED boards and other single-sided boards with a few dozen nets.

| Button panel: through-hole, 0.6 mm tracks | LED flex: surface mount, 0.3 mm tracks |
|---|---|
| ![Routed button panel](examples/button-panel/routed.svg) | ![Routed LED flex](examples/led-flex/routed.svg) |

A larger board, with necks, edge connectors and bulb holders, is the [instrument cluster flex](../README.md) that flexroute was first written for.

## Requirements

- macOS or Linux
- KiCad 10, whose Python module reads the board and whose `kicad-cli` checks the result
- Python 3.11 or newer; the other packages are installed with flexroute

On macOS KiCad is found in `/Applications`. Elsewhere, set `FLEXROUTE_KICAD_PYTHON` to a Python that can `import pcbnew`, and `FLEXROUTE_KICAD_CLI` to `kicad-cli` if it is not on the path.

## Getting started

Install it from this folder and route an example:

```sh
pip install .
flexroute build examples/button-panel/routing.toml -o routed.kicad_pcb
```

The examples have no KiCad project file, so the build notes that KiCad's default limits are stricter than their rules. The check passes all the same.

For your own board, place the footprints, draw the outline, and update the board from the schematic so that the pads carry nets. Then write a settings file beside it:

```toml
board = "my-board.kicad_pcb"
layer = "F.Cu"

[rules]                       # millimetres
width = 0.5
clearance = 0.2
```

`flexroute build routing.toml` updates the board in place, or writes another file with `-o`. Close the board in KiCad first and reload it afterwards. The router owns the tracks and teardrops on its layer and replaces them, including tracks drawn by hand; everything else in the file stays as it was.

| Command | Purpose |
|---|---|
| `flexroute build CONFIG` | Route the board, write it and run KiCad's design rule check |
| `flexroute check CONFIG` | Run only the design rule check |
| `flexroute params [CONFIG]` | List every rule with its default, or with its value in CONFIG |

The exit status is 0 only when the router left no rule violation and the design rule check is clean. The examples take a few minutes each and the instrument cluster about half an hour on a 10-core laptop.

## Settings

### Rules

Only `width` and `clearance` are required. The other rules follow from them, so a board with finer tracks gets finer necks, bends and teardrops. `flexroute params` lists them all. These are the ones most worth setting:

| Rule | Default | Meaning |
|---|---|---|
| `neck_floor` | half of `width` | Narrowest neck in normal use |
| `width_min`, `clearance_reduced`, `pad_clearance_reduced` | no reduction | Tighter limits for places where a neck alone does not fit; take them from your board house |
| `bend_radius` | 10 × `width` | Radius that bends are opened towards |
| `relief_clearance` | 0 | Extra distance from mounting holes and slit ends, where a flex is stressed |

A misspelt or impossible setting, or a part or net that is not on the board, stops the build with a message that names it, and a build says so when KiCad's own board setup asks for more than the rules give.

### Nets that need more clearance

A net that carries a higher voltage or noise can keep a larger distance from the pads, tracks, teardrops and fillets of every other net. Write the net's full name as KiCad shows it, including the leading `/` of a local label, or use `*` to match several nets. Between two nets the larger clearance counts.

```toml
[nets."HV_*"]
clearance = 1.0
```

Holes and board edges keep the ordinary clearance. Where two pads of one part are closer than this, tracks beside them keep about the spacing that the part leaves. Give the net the same clearance in a KiCad net class, so that KiCad's design rule check enforces it too.

### Parts that need special treatment

Pads need no setting unless they belong to one of these groups. Footprints are given by reference or footprint name, and `*` matches anything.

```toml
[parts]
edge_connectors = ["J1"]      # contacts that tracks leave straight along their axis
cutouts = ["LA*"]             # two contacts around an opening in the board, such as a bulb holder

[parts.holes]                 # treated as a plain hole of this diameter, whatever its outline
"MountingHole_Post*" = 4.0
```

### Choosing between routes

Several ways round the obstacles are usually possible, and the build keeps the one with the lowest cost. The cost is the track length, less `bundle_weight` for every millimetre that a track runs beside another, plus `turn_weight` millimetres for every radian it bends. A higher `bundle_weight` keeps tracks together over longer detours. A higher `turn_weight` gives straighter tracks. Try both in small steps, because a small change can move several nets to the other side of an obstacle.

If the cheapest route cannot be finished within the rules, the build finishes the next three as well and keeps the cheapest that breaks none.

```toml
[search]
seeds = 24                    # starting orders tried; fewer is faster, more can find a better route
rounds = 40                   # attempts at untangling each of them
```

## How it works

1. **Read** the pads, outline and holes.
2. **Topology:** decide which way each net passes every obstacle.
3. **Placement:** place all tracks together, with their widths and clearances.
4. **Curves:** open the bends up towards the bend radius.
5. **Layout:** fit tangent lines and arcs.
6. **Write** the tracks, teardrops and fillets, then check the board.

[docs/method.md](docs/method.md) describes each stage. Results of steps 2 to 5 are kept in a `routing/` folder beside the settings file, or in the folder given with `-w`, and a step runs again only when something it depends on has changed.

## Limits

- One copper layer, without vias, so the nets must be able to reach their pads without crossing
- One board outline, drawn with lines, arcs, circles, rectangles, polygons or Bézier curves
- A board with vias, locked tracks, or copper zones or keep-out areas on the layer is refused, so add ground pours after routing
- Drawings and text on the copper layer are not routed around; the build says how many there are, and KiCad's check finds any that a track touches
- A cutout has two contacts around one opening
- KiCad's check uses the rules in the `.kicad_pro` file with the same name as the board, so when `-o` names another file, copy the project and schematic files beside it under that name

## Development

`pip install -e '.[dev]'` installs the test and lint tools. `python -m pytest` in this folder runs the tests in about a minute. They route a small board with 0.5 mm tracks and do not need KiCad. `flake8` checks the style.

The modules follow the steps above: `kicad_read` and `board`; `search`, `search_nb` and `refine`; `sleeves`, `portals` and `place`; `curves`; `arcs`; `teardrops`, `fillets` and `write`.

## Licence

[MIT](LICENSE)
