# Kancil Instrument Cluster PCB — VDO 73230E

KiCad reverse-engineering project for the **VDO 73230E** dashboard meter flex PCB found in the Perodua Kancil.

> [!IMPORTANT]
> Must be ordered as a **flex PCB**. The board bends to form the edge connectors and to reach the recessed mounting bolts of the temperature and fuel gauges.

## Compatibility

**M/T (manual transmission) Perodua Kancil**, square-lamp models ("lampu petak"):

| Generation | Years |
|---|---|
| Kancil 660 | 1994–1997 |
| Kancil 850 | 1997–2000 |
| Kancil EX/GX | 2000–2002 |

> [!CAUTION]
> Not compatible with 2002–2009 round-lamp models ("lampu bulat").

## PCB Preview

![PCB Preview](references/vdo-73230-e-pcb-preview.svg)

![Front scan, board-aligned](references/vdo-73230-e-front.png)

## Fabricated Board

![Fabricated PCB front](photos/IMG_6910.png)

![Fabricated PCB close-up](photos/IMG_6914.png)

![Fabricated PCB overview](photos/IMG_6904.png)

## Progress

- [x] Board scan (600 DPI, both sides)
- [x] Image deskew and alignment
- [x] Board outline — holes, connector fingers, grid-aligned
- [x] Copper — connector pads, bulb pads, gauge pads
- [x] Silkscreen — board text and labels
- [x] Copper traces
- [x] CHARGE lamp pad repair *(see Notes)*
- [x] CHARGE lamp diode through-hole pads *(see Notes)*
- [x] Fabrication
- [ ] Test fit
- [ ] Electrical test
- [ ] Functionality test

## Notes

### Approach

The schematic and footprints are generated from `tools/design.py`, which lists every component, its board position and the net on each pin. The nets come from the connectivity of the traced rev A copper and are named after the board's silkscreen labels. Footprints live in the project library `kancil-meter.pretty` and symbols in `kancil-meter.kicad_sym`, so the project opens without any external library; the schematic also carries copies of KiCad's stock `GND` and `PWR_FLAG` symbols, which `gen_sch.py` reads from the KiCad installation (override the path with `KICAD_POWER_LIB`). On the schematic, each connector fans out into one row per signal that runs to its lamp or terminal, IGN+ and GND use power symbols, and every other net carries a global label so that a later sheet, such as an expansion connector for an MCU, can tap the meter signals by name. To regenerate after editing `design.py`, run `tools/gen_lib.py .` and `tools/gen_sch.py .` with a Python that has the repository's dependencies, then `tools/build_board.py .` with KiCad's bundled Python. Silkscreen text sits on the silkscreen layer rather than on copper as on the original, which has no electrical consequence.

### Connectors

The board has two connectors. Each flex edge folds into a recessed housing moulded into the back of the meter body, and the wiring harness plugs directly onto it. The plugs belong to the Sumitomo Wiring Systems [MN series (MN-FPC)](http://prd.sws.co.jp/components/en/series.php?s1=39), an unsealed 3.0 mm pitch family made for flexible circuits ([catalogue](http://prd.sws.co.jp/components/series/pdf/en/mn.pdf)).

| Connector | Positions | Housing | Colour | Plug width | Drawing |
|---|---|---|---|---|---|
| A | 16 | 6158-9616 (MN-FPC16AY-GR) | gray | 58.5 mm | [S-24071](https://prd.sws.co.jp/components/products/draw_img/61589616.pdf) |
| B | 10 | 6158-8610 (MN-FPC10AY-L) | blue | 37.5 mm | [S-24106](https://prd.sws.co.jp/components/products/draw_img/61588610.pdf) |

Both housings take terminal 8100-0961 for 0.3–0.5 mm² wire or 8100-0960 for 0.5–1.25 mm² wire. The parts were matched from the catalogue; the marking on a car's plug has not yet been checked. Contact pitch, the 6.0 mm gap between contacts 8 and 9 of connector A, and the rib and latch positions agree with the meter housing. Sumitomo's published drawings cover the plug only, so the finger length, the fold position and the slot's depths, clearances and radii follow the scan of the original flex.

Each connector footprint carries the outline of its plug's nose on User.Drawings, taken from these drawings, so it moves and rotates with the footprint. The moulded recess in the meter body has the same shape plus fitting clearance, and extends further behind the latch. Sumitomo publishes no drawing of the recess itself.

The footprint also carries the flex cutout. `tools/gen_lib.py` derives its width and latch notch position from the plug dimensions and its tongue edges from the contact positions, and takes the remaining values from the `CUTOUTS` table and the constants above it.

### Mounting Holes

H1–H12 grip the 4.0 mm housing posts by friction. Each is a 3.7 mm hole with six radial slits, 0.3 mm wide and 1.0 mm long, so that the petals between the slits bend up as the flex is pushed onto the post. The 4.0 mm post diameter is inferred from the fit of the rev A holes, so measure a post before ordering, and check that the fab accepts 0.3 mm slits.

### CHARGE Lamp

One pad detached from the original board due to adhesive failure; its position is legible from the scan and should be straightforward to restore. Through-hole pads for a CHARGE lamp diode also need to be added.

## Ideas / Stretch Goals

- Replace bulbs with 12V-native addressable RGB LEDs (e.g. WS2815) via an automotive-rated 12V LDO — enables per-zone colour control, software dimming, and ambient-light-responsive brightness
- MCU with Wi-Fi/BLE for telemetry or CAN bus emulation (e.g. nRF52, ESP32)
- Shift light / rev alert at a configurable RPM threshold
- Battery voltage monitoring via RGB LED colour coding
- Custom warning indicators (oil pressure, coolant temp, etc.) using traffic-light colours in the RGB backlight
- Hall effect sensor on the speedo cable for wheel speed signal acquisition
- Reverse engineer the tachometer PCB

## Repository Contents

```
references/
  vdo-73230-e-pcb-scan-600dpi.pdf   flatbed scan of both sides (300 ppi JPEG pages)
  vdo-73230-e-front.png             front scan in board coordinates, 300 ppi, outline-masked
  vdo-73230-e-back.png              back scan, mirrored to the front view, same frame
  vdo-73230-e-pcb-preview.svg       KiCad PCB editor export

tools/
  scan_fit.py    fit board holes to the raw scan pages, report residuals, rectify
  edge_check.py  compare Edge.Cuts with the scan edge on both pages
  make_refs.py   write the board-aligned reference images and embed them
  sexp.py, geom.py  KiCad s-expression and geometry helpers

kancil-meter-vdo-73230-e.kicad_pro  KiCad project file
kancil-meter-vdo-73230-e.kicad_pcb  PCB layout
kancil-meter-vdo-73230-e.kicad_sch  Schematic (generated by tools/gen_sch.py)
```

## License

- The board, schematic, footprints and documentation are under the [CERN Open Hardware Licence Version 2 — Strongly Reciprocal (CERN-OHL-S-2.0)](LICENSE).
- The software in `router/` and `tools/` is under the [MIT License](router/LICENSE).

[REUSE.toml](REUSE.toml) records which licence applies to each path.
