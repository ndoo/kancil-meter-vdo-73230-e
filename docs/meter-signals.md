# Combination meter signals (VDO 73230E, Perodua Kancil)

This note describes, for each net on the VDO 73230E flex, what drives it in the car, its polarity and its signal form. It is for designing an MCU interface (expansion connector) that reads the meter signals without disturbing the meter.

The main source is the scanned "Perodua Kancil MK1 Factory Service Manual 1990-2001" PDF (914 pages). Citations give the PDF page and the manual's page code. The PDF holds three documents:

- pages 1-678: L200 service manual (Kancil 660, EF-CL engine, 659 cc, carburettor, breaker-point ignition);
- pages 679-778: L201 supplement (Kancil 850, ED-10 engine, 847 cc, carburettor, full-transistor ignition), which contains the only complete vehicle wiring diagram in this scan, "Wiring Diagram for D369 (ED-10 Engine)", p.776 / HW-2 (L201);
- pages 779-914: an owner's manual for a later model with an immobiliser.

The owner's car is an L201, from the model field of its vehicle identification number. The L201 supplement decodes the model code as L2 Kancil, 0 2WD, 1 850 cc engine, with S for a carburettor engine, and lists only ED-10 carburettor models (p.684 / GI-4 (L201)); the L200 code has 0 for the 660 cc engine (p.7 / GI-4). This note therefore describes the car-side circuits of the L201, and its wiring diagram p.776 / HW-2 (L201) is the drawing for the owner's model.

The L201 supplement covers only the sections that differ from the L200: general information, engine, carburettor and emission control, ignition, clutch, manual transmission, front axle and the wiring diagram (section headers, p.681-776). It has no charging, body electrical or meter section, so the L200 pages for the alternator, lamps, switches, senders and gauges apply to both models and are cited here for those shared parts. The L200 manual's own wiring diagram (HW-19) is missing from the scan: the HW table of contents on p.661 lists it, but p.679 is already the L201 cover. The L200 wire connection tables (p.674-678 / HW-14 to HW-18) are present and use the same connector codes as p.776 for the wires cited here (N4-N5 at the coil, A18 for the high beam indicator, F7 and F12 for the turn indicators).

One later manual from the same collection (`Service Manuals/Perodua/Kancil Service Manual/Clean PDFs/`) is cited for the speed pickup: "Service Manual Perodua Supplement Kancil (ED-DE)", L200-SM-11, published December 2002 (file `04 - SERVICE MANUAL SUPPLEMENT L201 ED-DE ENGINE (clean).pdf`, 184 pages; cited as "ED-DE p.N"), for the fuel-injected 850. The same collection's D18A supplement (L200/201-SM-10, 2002) describes the facelift's electronic meter, whose harness differs from this meter's, so it is not used here.

No manual shows the VDO 73230E itself, with its two edge connectors (16 + 10) and stud terminals. The L200/L201 meter drawings show a later Daihatsu-style cluster with a single 22-pin connector and no tachometer (p.628 / BE-8, p.629 / BE-9, p.670 / HW-10, p.776 / HW-2 (L201)). The car-side circuits (switches, senders, alternator, ignition coil) are the same parts for both clusters, so the source, polarity and wire colour for each signal come from those drawings. The mapping onto VDO flex pins is by net function and the flex copper, and is marked "inferred" where no manual states it.

Wire colours use the manual's code (p.666 / HW-6): B black, W white, R red, G green, Y yellow, L blue, Br brown, O orange, Lg light green, P pink, V violet, Gr grey. "B-W" is black with a white tracer, and a leading number is the cross-section in mm² (for example 0.3 G).

## Net table

"IG" below is the switched ignition supply: about 12 V with the engine stopped and 14.2-14.8 V while charging (p.338 / CH-7). Lamp polarity is described from the car side of the connector.

| Net | Flex pin | Source in the car | Polarity / active level | Signal type | Source page |
|---|---|---|---|---|---|
| TURN_R | A1 | Flasher relay output via turn/hazard switch, R side, wire 0.3 G | Indicator lamp + side; returns to GND in the meter. Pin at +12 V while the flasher output is on. In the flasher's off phase and with the stalk off, the pin is held at 0 V through the RH front, rear and side turn bulbs and the meter lamp, so it is never left floating | Two levels, 12 V and 0 V: pulsed while the stalk or hazard switch is on, 0 V otherwise; rate set by the relay (not in manual) | p.776 / HW-2 (L201); p.642 / BE-22 |
| HI_BEAM | A2 | Headlamp low-beam filament return (LH), wire R-G, connection A10 to A18 "Meter (High beam indicator (+))" | +12 V (fed through the low-beam filament) when high beam or passing is selected; 0 V when low beam is selected (dimmer switch grounds this wire) or headlamps are off | Steady level, 12 V | p.776 / HW-2 (L201); p.675 / HW-15 |
| TURN_L | A3 | Flasher relay output via turn/hazard switch, L side, wire 0.3 G-B | As TURN_R, with the LH bulbs | As TURN_R | p.776 / HW-2 (L201); p.642 / BE-22 |
| ILL | A4 | TAIL 15A fuse via the tail (light) switch, wire 0.3 R-L | +12 V when the side/tail lamps are on. A dimmer module sits in the meter illumination path on the later cluster | Steady level, 12 V (lower if dimmed, inferred) | p.776 / HW-2 (L201); p.629 / BE-9 |
| IGN+ | A7 | GAUGE 10A fuse from IG1, wire B-W (meter terminal H2) | Supply into the meter | DC, 12-14.8 V, present with key at ON/START | p.776 / HW-2 (L201); p.334 / CH-3 |
| COIL_NEG | A8 | Ignition coil negative terminal, the B-R splice N4-N5 between coil (−) and distributor. The harness carries the COIL_NEG name from the coil to the meter (owner's observation), and the flex copper runs A8 to the tachometer stud silkscreened IGN(-) | Coil primary switched to ground by the full-transistor igniter in the distributor (L201; the L200 uses breaker points); rests at about IG through the primary while the igniter is off, with an inductive spike at each turn-off | Pulsed, 1.5 pulses per crank revolution; see Tachometer for the waveform | p.748 / IG-2 (L201); p.776 / HW-2 (L201); p.675 / HW-15; owner's observation |
| OIL_SW | A10 | Oil pressure switch on the cylinder block (right rear), wire Y-R | Low-side switch: closes to ground with no oil pressure (engine stopped), open when the engine runs. Lamp lit = pin at ground | Steady level; IG through lamp when open | p.638 / BE-18; p.776 / HW-2 (L201) |
| FUEL_SENDER | A12 | Fuel tank sender, variable resistor to ground, wire Y-L | Resistance to ground: about 7 ohm full, 32.5 ohm half, 120 ohm empty | Analogue resistance | p.633 / BE-13; p.776 / HW-2 (L201) |
| GAUGE_GND | A14 | Meter earth for the fuel and temperature gauges (terminal A on the later cluster's regulator, "GND" line on HW-2) | Ground reference for the gauges | Ground | p.632 / BE-12; p.776 / HW-2 (L201) |
| ALT_L | A16 | Alternator terminal L (IC regulator), wire W-R | Lamp lit when L is pulled to ground by the regulator (not charging, or key on with engine stopped); L rises to system voltage when the alternator charges, so the lamp goes out | Steady level; 0-2 V (lamp on, inferred) or 12-14.8 V (lamp off) | p.334 / CH-3; p.776 / HW-2 (L201) |
| TEMP_SENDER | B1 | Water temperature sender, rear left upper side of the cylinder block, wire Y | Resistance to ground, NTC: 226 ohm at 50 °C, 26.4 ohm at 115 °C | Analogue resistance | p.634 / BE-14; p.776 / HW-2 (L201) |
| BRAKE_SW | B2 | Brake fluid level switch (float) and parking brake switch, in parallel to ground, wire R | Low-side switch: lamp lit (pin at ground) when the fluid is low or the parking brake lever is pulled | Steady level | p.630 / BE-10; p.638 / BE-18; p.776 / HW-2 (L201) |
| DOOR_1 | B3 | Most likely the optional alarm harness (owner's observation); the L200/L201 wire tables list no meter door connection. The flex copper puts the door lamp between DOOR_1 and DOOR_2, with neither side on IGN+. The owner's meter has no door bulb and no door icon, so the car harness may leave this pin unwired | Unknown | Steady level when wired | flex copper; owner's observation |
| DOOR_2 | B4 | As DOOR_1: other side of the door lamp, most likely from the alarm harness, and possibly unwired | Unknown | Steady level when wired | flex copper; owner's observation |
| SPEED_1 | B6 | Not fitted on this car: the screw posts are empty and the speedometer is cable-driven. Inferred: one end of a speed pickup (reed switch) in the speedometer, for an engine ECU | Inferred: contact closure | Pulsed contact, frequency proportional to road speed | inferred; see Speedometer |
| SPEED_2 | B7 | Not fitted on this car. Inferred: other end of the speed pickup; the 22-pin harness ties "Meter (Speed (-))" to body earth | Inferred: ground | Ground | p.676 / HW-16 (Z3 to Z15) |
| CHECK_ENG | B8 | Unused on this car: the check engine lamp serves EFI models only, and the owner's carburettor car has no bulb and no faceplate icon for it (owner's observation). The owner's manual describes a check engine light that "goes on if the engine electronic control system should malfunction". The flex copper ties the lamp's other side to IGN+ | On EFI models, inferred from the copper: low-side drive from the engine control unit; lamp lit = pin at ground | Steady level (EFI models) | p.820 / 5-4 (owner's manual); flex copper; owner's observation |
| GND | B10 | Meter general earth (body earth, junction Z-series) | Ground | Ground | p.776 / HW-2 (L201); p.676 / HW-16 |

Four more pins have tracks on the factory flex that lead only to lamp positions this variant does not use, where the flex has contact copper but no lamp opening (read from the scan, board coordinates in mm):

- A5 and A6 run to the two contacts of a lamp position near (200, 133), with neither side on IGN+.
- A15 runs to a second diode position below the CHARGE diode, and from there to the lamp position silkscreened FOG near (74, 135), whose other contact is on IGN+. The later owner's manual describes a rear fog light switch with an indicator (p.815 / 4-7), so this is probably a fog indicator for another variant (inferred).
- B5 runs to a lamp position near (307, 139), whose other contact is on IGN+.

The rev B board leaves out these tracks and lamp positions, so A5, A6, A15 and B5 are unconnected on it. A9, A11, A13 and B9 are bare contact fingers with no track on the factory flex or on rev B.

## Gauges (fuel and water temperature)

### The VDO gauges are air-core movements

The fuel and temperature gauges in the VDO 73230E are air-core (cross-coil) movements: each has two coils wound at 90° to each other around a magnetised rotor that carries the needle (observed on the meter; no manual describes them). The flex gives each gauge three studs, IGN+, GAUGE_GND and SENDER, and the meter has no gauge voltage regulator.

The needle settles where the rotor magnet lines up with the vector sum of the two coil fields. With coil currents I1 and I2 in coils 90° apart, the field angle is θ ≈ atan(I2 / I1), so the reading depends on the ratio of the two currents and not on their size. This is why an air-core gauge reads the same at 12 V and 14.5 V and needs no regulator.

The three studs set that ratio through the sender:

- One coil runs from IGN+ to the SENDER stud, so all of the gauge current passes through it on its way to the sender node.
- The second coil runs from the SENDER stud to GAUGE_GND, in parallel with the sender, which is a variable resistance from the SENDER wire to chassis ground.
- A low sender resistance takes most of the current away from the second coil, so the first coil's field dominates and the needle sits at one end; a high resistance lets more current flow through the second coil and swings the needle toward the other end. Many movements add a series resistor or a third bucking coil to spread the travel past 90°, and a small magnet or the rotor's offset returns the needle when power is removed (general description of three-terminal air-core gauges; the coil arrangement inside the VDO movement has not been measured).

The two coils are in quadrature only in the geometric sense: they sit 90° apart, so their fields act as the cosine and sine components of the needle angle. Both coils carry DC from the same supply, in phase, with no 90° phase shift between them as in a two-phase stepper motor or a synchro. The current ratio, set by the sender resistance, alone determines the angle, and the VDO 73230E has no electronics between the sender and the coils.

For the MCU, the sender node voltage between SENDER and GAUGE_GND is a monotonic function of the sender resistance, set by the gauge coil resistances and IGN+. Measure it with a high-impedance input and divide by IGN+ (ratiometric reading) to remove the supply variation, as the gauge does.

### What the manuals describe

The L200 manual describes thermal (bimetal) receiver gauges for the later 22-pin cluster (p.632 / BE-12): a bimetal voltage regulator pulses the supply, and each receiver gauge is a heater coil on a bimetal strip in series with the sender. The unit check gives about 55 ohm between gauge terminals B and C, terminal B fluctuating between 2 and 7 V, and an in-vehicle test with a 3.4 W lamp in place of the sender that lights, then flashes as the regulator cycles, while the needle rises slowly (p.633 / BE-13). None of this applies to the air-core VDO 73230E gauges, but the senders are the same car parts.

Sender values:

| Fuel float position | Resistance | Float dimension |
|---|---|---|
| F (full) | 7 ± 2 ohm | 58.2 mm |
| 1/2 | 32.5 ± 4 ohm | 120.8 mm |
| E (empty) | 120 ± 7 ohm | 184.5 mm |

(p.633 / BE-13)

| Water temperature | Sender resistance |
|---|---|
| 50 °C | 226 ohm |
| 115 °C | 26.4 ohm |

(p.634 / BE-14; the sender sits in the rear left upper part of the cylinder block)

### Back-calculating the coil network from the sender values

The sender tables and the dial marks fix part of the coil network, because the gauge must put 7, 32.5 and 120 ohm at F, 1/2 and E. The scripts for this section are kept outside the repository; the equations below are enough to repeat it.

Take the shunt arrangement described above: coil A (resistance R_A, turns N_A) from IGN+ to SENDER, coil B (R_B, N_B) from SENDER to GAUGE_GND, and the sender R_s from SENDER to ground. Coil B and the sender share the voltage across them, so

    I_B / I_A = R_s / (R_s + R_B)
    tan θ = k · R_s / (R_s + R_B),    k = N_B / N_A

where θ is measured from coil A's field axis. R_A and the supply voltage cancel, so the needle position depends only on R_B (in ohms, because the sender sets the scale) and on the turns ratio k. The dial adds one more unknown, the angle θ_F at which the F mark is printed. With the dial's F-to-E span S, and the 1/2 mark at the middle of the span, the three sender points give three equations in k, R_B and θ_F:

    θ(7 Ω) = θ_F,   θ(32.5 Ω) = θ_F + S/2,   θ(120 Ω) = θ_F + S

The dial span is not known from the photos or the manuals, so the table gives the solution for several spans (scipy `fsolve`):

| Dial span S (F to E) | k = N_B / N_A | R_B | θ_F |
|---|---|---|---|
| 40° | 1.90 | 80 ohm | 8.6° |
| 50° | 3.82 | 145 ohm | 10.0° |
| 55° | 6.7 | 246 ohm | 10.5° |
| 60° | 21.7 | 782 ohm | 10.9° |

The two-coil shunt model has no solution above about 62°: as S approaches that limit, k and R_B both grow without bound and the response tends to θ ≈ atan(R_s / R_0), set by the curve shape of the sender table. A two-coil movement whose currents keep the same sign also cannot swing more than 90° in total. A dial span of about 90° or more therefore needs a third coil wired with coil B and opposing coil A. With a field of I_A − a·I_B on coil A's axis and b·I_B across it, the needle passes 90° once a·I_B / I_A exceeds 1, which at E (I_B / I_A = 120 / (120 + R_B) < 1) requires a > 1. That model has four unknowns for three sender points, so it leaves a one-parameter family; for example, with a = 1.5, a 90° span gives b = 0.96 and R_B = 37 ohm, and a 110° span gives b = 0.52 and R_B = 24 ohm.

The alternative series arrangement, with coil A straight across IGN+ and GAUGE_GND as a reference and coil B in series with the sender, gives tan θ = c / (R_B + R_s) with c = k·R_A. It fits the same three points with R_B = 17.5, 9.3 and 1.7 ohm and c = 33, 36 and 36 ohm for spans of 40°, 50° and 60°, and has the same ceiling near 62°. The 1/2-mark tolerance of ± 4 ohm alone moves the shunt-model R_B for a 50° span from 106 to 213 ohm, so the fit gives the form of the network and the order of R_B, and the absolute values need the bench check below.

The water temperature sender has two points only. A β-model through them gives β ≈ 4140 K and R(T) = 226 · exp(β (1/T − 1/323.15 K)), which predicts about 840 ohm at 20 °C, 527 ohm at 30 °C, 107 ohm at 70 °C, 55 ohm at 90 °C and 23 ohm at 120 °C (inferred; the manual gives no other points). The dial positions of 50 °C and 115 °C are not printed on the gauge, so the two points give two equations for three unknowns; one needle position observed at a known coolant temperature, such as a cold start at ambient temperature, closes the fit with the same equations as the fuel gauge.

What the needle cannot reveal is R_A: it cancels from the angle in the shunt model and appears only as the product k·R_A in the series model. R_A sets the gauge current and the sender node voltage the MCU reads, V_SENDER / V_IGN+ = R_p / (R_A + R_p) with R_p = R_B ∥ R_s, so the MCU calibration depends on it. One bench check with the meter out of the car settles both the arrangement and the values: an ohmmeter across the three stud pairs of each gauge reads R_A, R_B and R_A + R_B (shunt: IGN+ to SENDER is R_A, SENDER to GND is R_B; series: IGN+ to GND is R_A, IGN+ to SENDER is R_B, SENDER to GND is the sum), and a protractor reading of the F, 1/2 and E marks gives S for the table.

## Tachometer

The tachometer has three studs on the flex: GND, IGN+ (supply) and a signal stud silkscreened IGN(-), which the copper runs to A8 (COIL_NEG). The meter's COIL_NEG pin is the ignition coil negative line, which carries the COIL_NEG name from the coil to the meter (owner's observation). On the owner's L201 that line is:

- In the L201 ignition circuit (p.748 / IG-2 (L201)) IG feeds the coil positive terminal directly, with no ballast resistor, and a full-transistor igniter inside the distributor, grounded there, switches the coil negative terminal to ground. The wiring diagram draws the coil feed as 0.85 W, the coil negative wire as B-R from N5 at the coil to N4 at the "DISTRIBUTOR (FULL-Tr)", and a W feed into the distributor for the igniter (p.776 / HW-2 (L201)).
- The L200 cowl table has the same splice, "E/G (Distributor) N4 → N5 IG Coil (−)", and taps it for the A/C amplifier's engine-speed input ("Connect to N4~N5, K67 → K77 A/C Amplifier (0)"), p.675 / HW-15.
- The L201 precautions connect shop tachometers to the coil negative terminal through the SST, warn that some tachometers are not compatible with this ignition system, and say "Never allow the ignition coil terminals to touch ground. It could result in damage to the ignitor and/or the ignition coil"; they also say not to leave the key at ON for more than ten minutes with the engine stopped (p.749 / IG-3 (L201); also p.750 / IG-4 (L201)). The SST is the tachometer pulse pickup wire 09991-87604-000 (p.757 / IG-11 (L201)).

The L200 (EF-CL) ignition is a breaker-point system instead: IG feeds the coil primary through an external resistor, bypassed by a diode on ST, the points in the distributor switch the coil negative terminal to ground, and a condenser sits across the points (p.291 / IG-2, p.310 / IG-21). None of those parts are on the L201.

The meter's internal tachometer circuit will be traced from photos the owner provides of the movement and its board. The trace covers the input network behind the IGN(-) stud, any clamp or protection parts, the GND and IGN+ studs, the screw posts and terminals around the speedometer (the J6 area on the schematic) and what each connects to inside the meter, and the "221.2K" marking printed on the flex beside the tachometer traces. It should establish:

- the input impedance and the clamp or protection seen from COIL_NEG, which sets how much the meter loads the coil node and what an MCU input in parallel shares;
- whether the meter triggers on the turn-off spike or on the low (igniter conducting) period, which tells which edge the meter counts and whether it uses the IG-level rest voltage;
- how the circuit is supplied (from IGN+ directly or through a regulator or resistor) and whether its GND stud is tied to GND or GAUGE_GND.

Ignition by engine (the owner's car is the L201):

| | L201 Kancil 850 (owner's car) | L200 Kancil 660 |
|---|---|---|
| Engine | ED-10, 847 cc, 3 cyl, 4-stroke, carburettor (p.688 / GI-8 (L201)) | EF-CL, 659 cc, 3 cyl, 4-stroke, carburettor (p.16 / GI-13) |
| Ignition | Full-transistor igniter inside the distributor (p.748 / IG-2 (L201); "DISTRIBUTOR (FULL-Tr)" on p.776) | Conventional, breaker-point distributor with condenser (p.291 / IG-2, p.310 / IG-21) |
| Coil feed | IG direct, 0.85 W, no ballast resistor (p.748 / IG-2 (L201); p.776) | External ballast resistor 1.5-1.9 ohm, bypassed by a diode on ST (p.291 / IG-2; p.298 / IG-9) |
| Coil primary | 1.35-1.65 ohm at 20 °C; secondary 22-30 kohm (p.756 / IG-10 (L201), p.757 / IG-11 (L201)) | 1.08-1.32 ohm at 20 °C (p.313 / IG-24) |
| Dwell | Set by the igniter (not in the manual) | 62° ± 3° distributor (p.298 / IG-9) |
| Firing order | 1-2-3 | 1-2-3 |
| Idle | 900 rpm (timing spec 5° ± 2° BTDC / 900 rpm, p.688 / GI-8 (L201)) | 900 +100/-50 rpm (p.15 / GI-12) |
| Max power | 27.5 kW at 5500 rpm (p.688 / GI-8 (L201)) | 22.8 kW at 6400 rpm (p.16 / GI-13) |

Both engines have one coil and a distributor feeding three cylinders on a four-stroke cycle, so the coil fires three times per two crankshaft revolutions: 1.5 pulses per crank revolution (from the IG-2 diagrams: one coil, one distributor, three plug leads; the arithmetic is inferred). The frequency is f = rpm × 1.5 / 60 = rpm / 40:

| rpm | Pulse rate |
|---|---|
| 900 (idle) | 22.5 Hz |
| 3000 | 75 Hz |
| 6400 | 160 Hz |
| 8000 | 200 Hz |

The car does not drive a high voltage onto the meter wire as a signal; COIL_NEG is the low side of the coil primary, which the igniter switches to ground. Anything connected to COIL_NEG still sees the primary's inductive spike, because it sits on the same node. Each firing period at COIL_NEG on the L201 has three parts (amplitudes from general knowledge of transistor inductive ignitions; the manuals give no voltages or dwell):

- Igniter on: COIL_NEG is held near ground at the igniter transistor's saturation voltage, typically 1-2 V for a Darlington output, while the primary current builds. The igniter sets the on time.
- Turn-off: the collapsing primary current drives COIL_NEG positive, typically 200-400 V peak, limited by the igniter's internal clamp and by the spark gap breaking down on the secondary side; the L201 has no condenser. The node then rings for about 1-1.5 ms while the spark burns, with swings that can go below ground.
- Igniter off, after the ringing: no current flows in the primary, so COIL_NEG sits at about IG voltage, pulled up through the 1.35-1.65 ohm primary. The pin does not float.

The falling edge (igniter turning on) and the rising edge (igniter turning off, the spark) both occur once per cylinder firing, and the rising edge is the timing event. The level with the key at ON and the engine stopped depends on whether the igniter leaves the primary energised; the ten-minute key-on precaution on p.749 / IG-3 (L201) suggests it can pass current while stopped (inferred), so measure the resting level before relying on it.

On the L200 the breaker points take the place of the igniter: the low time is 62/120 of each firing period (about 3.4 ms at 6000 rpm), the condenser limits the spike, the off level is IG through the primary and ballast resistor, and contact bounce can add short extra edges at closing.

## Speedometer

This car has a cable-driven speedometer, and the SPEED_1 and SPEED_2 screw posts on the meter are not fitted, so SPEED_1 and SPEED_2 carry nothing here. The L200 manual shows the cable receptacle on its cluster (p.628 / BE-8), and the owner's manual describes the mechanical odometer and trip meter (p.821 / 5-5).

SPEED_1 and SPEED_2 are most likely the two ends of a speed pickup (reed switch) in the speedometer head, worked by a magnet on the cable input, with one side grounded (inferred). The manuals support this layout for other meters:

- The 22-pin L200 harness ties a "Meter (Speed (-))" terminal, Z15, to body earth at Z3 (p.676 / HW-16).
- The ED-DE (EFI) manual's "Vehicle speed sensor & circuit" page draws a cable from the transaxle to the combination meter and a "4-pulse" signal from the meter to the engine ECU's SPD input (terminal 30), measured as "0 ↔ 12 V for pulse signal" against ECU ground (terminal 18), and its trouble-shooting chart calls the part a "speed sensor (reed switch)" (ED-DE p.137 / EF-39, p.138 / EF-40).

The only pulse figure in the manuals is the "4-pulse" label on ED-DE p.137 / EF-39, which matches the usual Japanese convention of 4 pulses per speedometer cable revolution. Cable revolutions per km are not in any of the manuals; the Japanese standard of 637 cable revolutions per km gives 2548 pulses/km, so 1 Hz is about 1.41 km/h (general knowledge, not from these manuals). The A/T specification lists a speedometer gear ratio of 19/18 (ED-DE p.160 / AT-2) without the drive gear details needed to derive the cable speed. Measure the rate on the car: count pulses over a known distance, or turn the cable input one revolution by hand with an ohmmeter on the pickup.

## Lamps

The flex copper ties one side of each warning lamp to IGN+, except the door lamp, which sits between DOOR_1 and DOOR_2.

- OIL_SW and BRAKE_SW are low-side switched: the car-side device closes to ground to light the lamp. With the lamp off, the pin is pulled up to IG through the bulb filament (a few tens of ohms cold), so it reads about IG voltage.
- ALT_L: IGN+ → lamp → diode (anode at lamp, cathode at A16) → alternator terminal L (p.776 / HW-2 (L201) shows the diode as G15). With the key on and the engine stopped, the IC regulator holds L near ground and the lamp lights. Once the alternator charges, L rises to about the B terminal voltage and the lamp goes out (p.334 / CH-3 circuit; behaviour per the CH-3 trouble-shooting table: the lamp lights with key on and goes out once the engine runs). The diode stops current flowing back into the meter from L. The alternator's P terminal (stator phase) is not wired to the meter.
- TURN_R, TURN_L, HI_BEAM and ILL are high-side driven: the car applies +12 V to the meter pin and the lamp returns to GND inside the meter.
- TURN_R and TURN_L: the flasher relay has three terminals, its supply, its output and a ground (p.642 / BE-22). The turn switch and the hazard switch each have two sections: one feeds the relay supply (from the TURN BACK 15A fuse or the HORN HAZARD 15A fuse), and the other connects the relay output to the RH group, the LH group, or both for the hazard switch (p.642 / BE-22; p.776 / HW-2 (L201)). Each group is the front, rear and side turn bulbs and the meter indicator lamp, all wired from the group line to ground, with the meter lamp in parallel with the turn bulbs. The meter carries only the indicator lamps and has no flasher logic.
- The three conditions of a turn line follow from that circuit. With the stalk and hazard switch off, the line connects to nothing but its own bulbs, so it is held at 0 V through them. With the stalk on, in the bright phase the relay output drives the selected line to about IG. In the dark phase the relay output opens and the selected line is again held at 0 V by its bulbs, as is the other side's line throughout. Each side's bulbs are 21 W front, 21 W rear and 5 W side (p.689 / GI-9 (L201)), about 3 ohm in parallel when lit and roughly a tenth of that cold (tungsten, general knowledge), so the line is a low-impedance 0 V in both the off state and the dark phase. The meter pins therefore carry two states, 12 V and 0 V, and only a missing or blown set of bulbs on that side would leave a pin floating.
- The manuals give no flash rate or flasher relay specification; the owner's manual notes "If the lights flash faster than normal, a bulb may be burned out" (p.811 / 4-3), which is the relay's response to a lower lamp load.
- HI_BEAM: the dimmer switch grounds either the high- or low-beam filament returns, with the fuses on the supply side (p.776 / HW-2 (L201), headlamp block). The high-beam indicator connects to the LH low-beam filament return (A10 to A18 on p.675 / HW-15), so when high beam is selected that wire floats up to +12 V through the unlit low-beam filament and lights the indicator; on low beam the switch grounds it.
- CHECK_ENG: the check engine lamp serves EFI models only, where the engine control unit would switch B8 to ground against the IGN+ side in the flex copper. The owner's carburettor car has no bulb in this position and no icon on the faceplate, so CHECK_ENG is unused on this car (owner's observation).
- DOOR lamp: the L200/L201 wire tables list no meter door connection, and the lamp most likely traces back to the optional alarm harness (owner's observation). The owner's meter has no door bulb and no door icon on the faceplate, so the car harness may leave DOOR_1 and DOOR_2 unwired. Their supply and polarity are unknown; measure them on a car with the alarm harness fitted.
- Bulbs: 3.4 W test lamp in the gauge tests (p.632 / BE-12). Indicator bulbs in the VDO cluster are B8.5d twist-lock types (flex footprint), typically 1.2-3 W.

## Decoding considerations

- Tachometer input (COIL_NEG): the input sees about IG voltage with the igniter off, about 1-2 V while the igniter conducts, and a 200-400 V spike with ringing, including swings below ground, at each turn-off. Use a series resistor of 47-100 kohm rated for at least 500 V (or two in series), a clamp to the logic rail (zener, or the input protection diodes with the current the resistor allows), and an RC low-pass of about 5-10 kHz, followed by a Schmitt trigger or an opto-coupler; an opto-coupler isolates the interface from the ignition primary, the noisiest net in the car. Detect the rising edge (igniter turn-off) and apply a lockout of about 2 ms, longer than the ringing and shorter than the 5 ms period at 8000 rpm. A comparator threshold above IG voltage (for example 20-30 V at the pin) responds only to the spike, while a threshold of a few volts detects every turn-on and turn-off. RPM = 40 × pulse frequency (Hz). Keep the input impedance high and never load COIL_NEG to ground; size it against the meter's own input once the tachometer trace is done.
- Low-side switched lamp signals (OIL_SW, BRAKE_SW, ALT_L): the meter bulb already pulls each line up to IGN+ when the switch is open, so a resistor divider (for example 100 kohm / 22 kohm) with a clamp into a 3.3 V input reads them; active = low. ALT_L is read on the alternator side of the diode (A16), where it sits at 0-2 V with the lamp on and near 14 V with the lamp off. If the meter is unplugged, add a weak pull-up to IGN+ so the inputs are defined. CHECK_ENG is unused on this carburettor car; on an EFI car it takes the same divider and clamp. DOOR_1/DOOR_2 have no bulb on this meter and may be unwired in the harness, so they read as floating unless an alarm harness drives them; a weak pull-up or pull-down keeps the input defined, and the same divider and clamp apply once their polarity is known.
- High-side lamp signals (TURN_R, TURN_L, HI_BEAM, ILL): read them with the same divider and clamp; active = high. ILL may carry a dimmed (lower or PWM) voltage.
- Turn signals: TURN_R and TURN_L carry the flasher relay's 12 V pulses whenever an indicator or the hazard lamps are on, and sit at 0 V through the turn bulbs both between pulses and with the stalk off (see Lamps). A three-state input (pull-up and pull-down to tell floating from driven low) reads the same 0 V in the dark phase and with the stalk off, so it cannot tell them apart at the meter pins; the decoder has to use timing. Flasher relays commonly run at 60-120 flashes per minute (general knowledge; no rate is in the manuals), so sample at 50 Hz or more, report a side as active from the first rising edge, and hold it active until no rising edge has arrived for 1.5 s, longer than one period at 60 per minute. Both pins pulsing in phase indicates the hazard lamps. A period much shorter than normal signals a failed bulb, as the owner's manual notes (p.811 / 4-3).
- The relay output line between the flasher relay and the turn/hazard switch has the three states the meter pins lack: with both switches off the relay has no supply and its output connects to no bulbs, so it floats; it reads about 12 V in the bright phase and 0 V through the selected bulbs in the dark phase (inferred from p.642 / BE-22 and p.776 / HW-2 (L201)). Reading it needs a tap at the flasher relay outside the meter harness, and the relay's own leakage in the off state is not in the manuals, so measure the off-state level before relying on it.
- Senders (FUEL_SENDER, TEMP_SENDER): the air-core gauge biases each sender through its coils, so the sender node voltage relative to GAUGE_GND rises with sender resistance. Read it with a high-impedance buffered ADC input (input current well under 1 µA, so the gauge reading is undisturbed), referenced to GAUGE_GND, and read IGN+ on a second channel so the ratio V_sender / V_IGN+ cancels supply variation. The node is DC, without the 2-7 V pulsing of a bimetal regulator, so a filter of a few hundred milliseconds is enough for noise; fuel slosh still needs averaging over several seconds in software. The ratio follows R_p / (R_A + R_p) from the back-calculation above, so the ohmmeter check of R_A and R_B gives the curve; confirm it with the gauge in circuit by substituting known resistors for the sender (for example 7, 33 and 120 ohm for fuel; 26, 55, 107 and 226 ohm for temperature).
- Speed: on this car the SPEED_1/SPEED_2 posts are not fitted and there is no electrical speed signal; road speed would need a pickup added to the cable drive. On a meter with the pickup fitted, treat it as a dry contact: pull SPEED_1 up to 3.3-5 V through 10 kohm with SPEED_2 grounded (after confirming which side is grounded), debounce, and count pulses, expecting 4 pulses per cable revolution.
- Supply and transients: IGN+ sees load-dump and cranking transients; protect the interface supply with a TVS and reverse-polarity protection. Keep GAUGE_GND and GND separate on the interface board and tie the ADC reference to GAUGE_GND for the sender readings.

## Still uncertain

- No manual shows the VDO 73230E or its wiring. Pin assignments come from the flex copper, and car-side sources come from the L201 wiring diagram (p.776 / HW-2 (L201)) and the L200 22-pin meter drawings and wire tables for the shared parts.
- Gauges: the coil arrangement (two-coil shunt, series, or with a bucking coil), the resistance of coil B and the IGN+-side coil resistance R_A, which the needle position cannot reveal. The ohmmeter check across the gauge studs and the dial span settle these, and the temperature fit needs one needle reading at a known coolant temperature.
- The meter's internal tachometer circuit, pending the trace from photos.
- The SPEED_1/SPEED_2 pickup type and which side is grounded and the cable revolutions per km are not in the manuals.
- DOOR_1/DOOR_2: whether the car harness wires them at all, and their supply and polarity when an alarm harness drives them.
- Flyback amplitude and the igniter's dwell are not in the manuals, and the COIL_NEG level with the key at ON and the engine stopped needs a measurement on the car.
- The flasher relay's flash rate and its output level in the off state are not in the manuals.
