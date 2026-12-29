# How flexroute finds a layout

This explains what each stage of a build does and which settings it uses, for anyone tuning a board or changing the code. Names in `code` are settings from the parameter file or modules of the package.

## Input

The board file is the only source of geometry. `kicad_read.py` runs in KiCad's own Python and lists the pads, holes and outline, so a change to a footprint or the outline reaches the router with the next build. `board.py` applies the roles from `[parts]`, puts everything in a fixed order, and scales lengths so that a full-width track is 2 units wide. The solver's tolerances and step sizes are in those units, so they follow the track width.

## Topology

On one layer, the order of the tracks around each obstacle decides everything else, so it is settled before any geometry is computed (`search.py`, `refine.py`).

- **Mesh.** The pads, holes and outline points are triangulated. A route is the list of mesh edges it crosses and its place among the other tracks on each edge. The tracks on an edge must fit between the obstacles at its two ends, with their widths and clearances, including the larger clearance of a net listed under `[nets]`.
- **Negotiation.** Every net is first routed as if it may cross others at a price. Contested places get dearer each round until nothing crosses, for up to `rounds` rounds. This is repeated from `seeds` starting orders of the nets.
- **Pulling taut.** To compare results, each one is pulled to its shortest shape with a small linear program.
- **Cost.** The taut shape costs its length, less `bundle_weight` for every millimetre a track runs beside another, plus `turn_weight` for every radian it bends. The credit for running side by side fades from full at one clearance apart to nothing at `bundle_reach`. At a fork only the straightest pair of branches counts as bending.
- **Improving.** One net at a time is routed again in several ways, and the change that lowers the cost most is kept, for up to four passes. A layout that only a change of two nets together would improve is not found this way.
- **Choice.** The cheapest result over all starting orders goes on. The search only estimates whether tracks fit through a narrow place, so when the finished layout breaks a rule, the next three different results are finished as well. The cheapest one without a violation is kept, or the one with the fewest.

No earlier route is used as a starting point, so the same inputs give the same layout.

## Placement

`place.py` places all tracks together, inside the topology it is given, by solving one linear program per round.

- **Portals.** Each mesh edge a track crosses is a portal, on which the crossing may slide. Rays about the vertex between two crossings are portals too, so a track can follow the curve of an obstacle.
- **Clearance.** Order and spacing on each portal are linear constraints. Clearance between tracks that share no portal, and from tracks to the real shape of holes, pads and the outline, is added each round as separating lines at the closest points. Each crossing moves a limited distance per round until all come to rest.
- **Necks.** Width is a variable of the program, and narrowing costs more than length, so a track narrows only where the clearance needs it. Widths are then snapped down to `width_step`, first to `neck_floor`, then with the reduced clearances, then to `width_min`. Afterwards every stretch takes the widest step that fits, except that a stretch shorter than `neck_gap` between two necks stays narrow. Necks closer than `neck_group_gap` share one width.
- **Pad ends.** A track leaves an edge connector contact along its axis for at least `exit_lead`. On a cutout contact, and on a ring around an unplated hole, the end slides along the copper with the rest of the solution. On a plated hole the track ends at the centre.
- **Bundles.** Tracks within `bundle_reach` of each other and within `bundle_angle` in heading, for at least `bundle_min`, are pulled together until they are one clearance apart.

A place where the tracks do not fit does not stop the program. It is left as a violation, and the build lists it with its position.

## Curves

`curves.py` relaxes the placed tracks as chains of closely spaced nodes. One linear program per round trades curvature above 1/`bend_radius` against length, so bends open up as wide as their surroundings allow and bundled tracks open together. Widths are fitted again as the tracks move, and room is kept for the teardrops.

## Lines and arcs

`arcs.py` replaces the node chains by straight lines and tangent arcs that stay within a few thousandths of a track width of them. A bend tighter than the track's own width is fitted again with longer arcs.

## Teardrops and fillets

`teardrops.py` adds a teardrop of `teardrop_length` at each width change, following the curve of the track. `fillets.py` rounds the inside corners at forks and pads with the largest radius between `fillet_min` and `fillet_max` that keeps the clearance.

Teardrops are written as zones with KiCad's teardrop tag, and fillets as copper polygons with the track's net. Running KiCad's Edit Teardrops, or editing a track beside a teardrop, can replace or remove the teardrops. A new build restores them.

## Checks

The router checks its tracks for clearance, for bends tighter than the track width, and for the straight run out of edge connectors. KiCad's design rule check then measures the finished board, including the teardrops and fillets, so both have to pass.
