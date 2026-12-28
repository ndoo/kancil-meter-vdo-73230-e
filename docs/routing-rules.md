# Routing rules for the rev B flex

These rules define a valid and acceptable track layout for the flex, given the board outline, the placed footprints and the netlist. A layout that breaks a hard rule, a width rule or a geometry rule is invalid, and among valid layouts the preferences decide which one is best. How the router finds such a layout is described in [the router's method guide](../router/docs/method.md).

Rules are numbered so that they can be cited (for example "R1" or "G3").

## Hard rules

- **R1 Clearance.** Tracks keep the design clearances in the table below from every pad and track of another net, and from every Edge.Cuts ring at its real shape: the board outline, the connector slots, the tab slits, the tach cutout, the mounting and stud holes, and the lamp openings with their keys. A lamp opening's keep-out applies to every net, including the nets of that lamp's own pads. Each design value is the fab limit plus a pullback that we choose for safety, and a pullback larger than zero may be reduced to 0.1 mm where W3 allows it. Mechanical-only mounting holes (H1–H12) and the ends of the two gauge-flap slits (inside arcs under 1 mm radius that turn a quarter circle or more) get an extra 2 mm of pullback, because the flex is stressed there. Mounting-hole clearance is measured from the 4.0 mm post circle; the petal slits do not add clearance, but copper never comes closer than 0.3 mm to a slit tip (3.15 mm from the post centre), even where W3 reduces the pullback. Lamp openings and the gauge, tach and speedometer stud holes keep the design value.

| Clearance | Fab limit | Design value | Pullback |
|---|---|---|---|
| Track to track, different nets | 0.102 mm (4 mil, 1 oz copper) | 0.3 mm | 0.2 mm |
| Track to exposed pad of another net | 0.15 mm | 0.3 mm | 0.15 mm |
| Track to board outline | 0.3 mm | 0.3 mm | none |
| Track to slots and inner cutouts (connector slots, tach cutout, lamp openings including keys) | 0.3 mm | 0.3 mm | none |
| Track to non-plated hole | 0.2 mm | 0.3 mm | 0.1 mm |

The outline, slots and cutouts have no pullback: the laser outline tolerance (±0.1 mm) is accepted. Holes have a 0.1 mm pullback to absorb the hole diameter tolerance (±0.08 mm). The fab limits and tolerances come from JLCPCB's flex PCB capabilities page (https://jlcpcb.com/capabilities/flex-pcb-capabilities, read 2026-12-23), which also gives a trace width tolerance of ±20 %.

COIL_NEG carries the ignition coil's switching spikes, typically 200-400 V, so it keeps 1.0 mm from every track and pad of another net. Where that does not fit, the tracks neck first, and the gap may then drop to 0.8 mm. The connector fingers and the tachometer studs keep the spacing of their footprints.

- **R2 Layers and parts.** The flex is single-sided 0.11 mm FPC with 1 oz (35 µm) copper, for lower voltage drop, more current margin in necks, and wear resistance at the lamp contacts and clamped stud rings. All copper is on F.Cu, with no vias, because the way the edge connectors are made leaves no way to cross to a bottom layer. There are no parts beyond those in the schematic.
- **R3 Connectivity.** Every net is connected exactly as the schematic states. No net is split into islands that only the car harness joins across the two edge connectors, because current would then return partly through the harness and form split current loops, and a connector contact disturbed by vibration would cut off part of the net and make its lamps flicker.
- **R4 Fixed footprints.** Every footprint's position, holes and pad shapes are fixed by the meter housing and the footprint, so routing never changes them. The one exception is the charge-lamp diode D1, whose pads (2.2 mm on 1.1 mm holes) may shrink to 1.6 mm, a 0.25 mm annular ring, where W3 allows it. The connector fingers are 2.0 mm wide, to take a full-width track, and the lamp contacts are 1.80 mm across.

## Width

- **W1 Widths.** Tracks are 2.0 mm wide, the width of a connector finger. A neck may take any width below that in 0.1 mm steps, and keeps one width along its length. Necks side by side share one width.
- **W2 Widest that fits.** Each track takes the widest width that fits. All tracks in a bundle (P1) share one width along the bundle, the widest that fits all of them, so a track that is wider elsewhere changes width where it joins or leaves the bundle.
- **W3 Necks.** Where a bottleneck forces a track or bundle narrower, it narrows only for the length of that bottleneck (a neck) and returns to its own width after it; a bundle necks all its tracks together. A track returns to a wider width only for a stretch of at least 10 mm; a shorter stretch between two necks stays at the neck's width. A stretch that ends on a pad has no minimum, so a neck opens up before the track reaches it. When the tracks still do not fit, the remedies are taken in this order, each only where the one before it is not enough:
  1. neck down to 1.0 mm;
  2. reduce the R1 pullbacks at that place to 0.1 mm;
  3. at D1, shrink its pads (R4);
  4. neck below 1.0 mm, down to 0.7 mm. A bundle splits instead of taking this step.
- **W4 Teardrops.** Every width change, every fork and every place a track meets a pad has a teardrop, so that bending the flex does not concentrate stress at the joint and crack the copper. The teardrop at a width change lies where the full width still fits. Inside corners at forks and pads are rounded with a fillet of 0.5 to 3 mm.

## Geometry

- **G1 Smooth tracks.** Tracks consist of straight segments and circular arcs that join tangentially. No arc has a centreline radius smaller than the track's own width. Bends are opened up towards a 20 mm radius as far as the clearances allow. Curves gentler than that are fine and are not forced straight.
- **G2 Tracks follow obstacles.** A track takes its direction from the obstacles it runs between, with no snapping to 45° or 90°, and runs parallel to a straight Edge.Cuts run it passes along. Where a track bends around an obstacle, the obstacle's keep-out limits how tight the bend can be, and the bend may open wider than that under G1. Tracks that bend together keep their bundle spacing through the bend where there is room, and need not share an exact centre.
- **G3 Joints.** A track meets a connector finger square; it meets every other pad, and another track at a fork, at any angle.
  - A track leaves a connector finger from the midpoint of its root edge, along the finger's axis. Tracks from adjacent fingers that head the same way converge until they are one clearance apart, with small bends of their own, then bend together as a bundle; they share one centre for their first turn only where they turn together without needing to converge.
  - Lamp contacts, stud and terminal rings, and the diode pads are joined at whatever angle the track arrives. On a stud ring the track's round end lies wholly on the copper. Where a ring is narrower than the track, as on the tach and speedometer, the end sits as close to the hole as R1 allows. On a lamp contact the round end of a 2.0 mm track starts at the contact's inner edge, so the 0.2 mm that does not fit pokes out on the side away from the opening. On a plated through-hole pad the track ends at the pad's centre.
  - At a fork the track that runs through the junction does not bend there; the branch meets it at any angle.

## Preferences

- **P1 Lowest cost.** The layout with the lowest cost wins: track length, less 0.33 mm for each millimetre run beside another track, plus 9 mm for each radian of bend. Tracks that head the same way, within 30° of each other, and run side by side for at least 10 mm form a bundle, one clearance apart.
