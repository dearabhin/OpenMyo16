# Design notes

## 1. Where this matches Meta's device and where it does not

| | Meta sEMG-RD (Nature 2025) | openmyo16 |
|---|---|---|
| Channels, rate | 16 bipolar, 2 kHz | same |
| Electrode geometry | 20 mm pair spacing, 10.6 to 15 mm around the wrist, gap at the ulna | same |
| Electrodes | 48 gold-plated pins, 6.5 mm heads | 48 gold pogo pins; use round-head pins of 3 mm or more |
| Front end | active low-noise amplifier in every pod, 10 TOhm input | passive electrodes on a shielded flex into ADS1299 (about 1 GOhm) |
| Noise | 2.46 uVrms | ADS1299 at 2 kSPS, gain 24 is well under 1 uVrms on the bench; in use the dry electrodes dominate |
| Decoder | conv + 3 LSTM (128 to 512 units) on a PC, trained on thousands of people | conv + 3 LSTM (64 units) on the MCU, trained on you |

Two honest consequences:

1. **Signal chain parity is realistic, decoder parity is not automatic.** Meta's out-of-the-box accuracy comes from
   data from thousands of participants. A personal model trained on 5 to 10 of your own sessions can be very
   accurate for you on a small gesture set, and will not transfer to other people. Because the electrode geometry
   and sampling rate match, Meta's public 16-channel 2 kHz recordings (the generic-neuromotor-interface data
   release, emg2qwerty, emg2pose) are usable for pre-training; check their licences and expect to map channel order and handedness.
2. **Passive electrodes are the main technical risk.** Dry pins have 0.1 to 1 MOhm source impedance. With roughly
   100 to 200 pF of flex capacitance per line that is fine for the 20 to 850 Hz EMG band, but impedance mismatch
   between the two pins of a pair turns common-mode mains pickup into differential signal. The mitigations here are
   the driven bias on 16 centre pins, a ground shield layer over every sense trace, pair-wise adjacent routing and
   2.2 k / 1 nF input filters. If mains pickup is still too high on your wrist, the upgrade path is a unity-gain
   buffer per electrode in each pod (a dual low-noise CMOS op-amp per pod), which is what Meta effectively does.

## 2. System architecture

```
 48 pogo pins -> 2-layer flex (shielded) -> 40-pin ZIF -> 32 x (2.2k + 1nF) -> U1, U2 ADS1299
                                                                               | daisy chain, one SPI bus, one DRDY
 LiPo -> TPS61023 (5.4 V) -> ferrite -> TPS7A2050 (AVDD 5.0 V)                 v
                                    \-> TPS7A2033 (DVDD 3.3 V)        XIAO ESP32-S3 -- BLE HID
                                                                       |   \-- USB (raw stream, commands)
 DSC1001 2.048 MHz -> CLK of both ADS1299                              \-- SPI3 -> microSD
```

Decisions worth knowing about:

- **External 2.048 MHz oscillator instead of ADS internal clock.** In a daisy chain both converters receive identical
  register writes. If U1 supplied the clock from its CLK pin, a reset would stop U2's clock mid-command. One shared
  oscillator makes both devices sample on the same edge and reset cleanly.
- **True daisy chain as requested** (U2.DOUT to U1.DAISY_IN, shared CS). The cost is that only U1's registers can be
  read back. The firmware compensates with a `T` command that switches both chips to the internal test square wave and
  prints the amplitude of all 16 channels, which proves U2 is configured.
- **Only U1's bias amplifier drives the body.** U2's is enabled by the shared register write but its output only sees
  its own feedback network.
- **SD card on its own SPI host.** The ADS1299 has no FIFO; a card stall on a shared bus would drop samples.
- **5.4 V boost then LDO.** The ADS1299 needs 4.75 to 5.25 V analog. The boost is the noisiest part on the board;
  it gets a ferrite, the LDO, and physical distance from the inputs.
- **All 11 XIAO pins are used** (see `firmware/main/board.h`). There is no IMU and no button; power is a slide switch.

## 3. Signal processing and model

All constants live in `python/emgband/config.py`; `gen_headers.py` writes them into the firmware.

1. 4th-order Butterworth high-pass at 40 Hz per channel (motion artifact removal, the cutoff used in the paper).
2. Every 40 samples (20 ms) take the last 160 samples, compute 64-point FFTs at stride 16, and accumulate the
   cross-spectral density in the paper's 6 bands.
3. Keep, per band, the log auto-power of each channel and the real coherency with its two circumferential neighbours:
   6 x 3 x 16 = 288 features. This is the diagonal and first two off-diagonals of a normalised CSD matrix. The paper
   maps the full matrix through a matrix logarithm (Riemannian tangent space) first; that is the obvious upgrade if
   you move compute to a larger MCU.
4. Subtract a per-channel rest baseline from the log-power terms (measured in 2 s with the `C` command, stored in
   NVS). This absorbs day-to-day contact and gain differences.
5. Conv1d over 3 frames (64 filters) then 3 LSTM layers of 64 units then a linear layer over 8 classes.

The exported TFLite graph is one time step with explicit LSTM state inputs and outputs, built directly as a
flatbuffer (no TensorFlow install). The firmware copies state outputs back to state inputs after each `Invoke()`.
It is kept in float32: the ESP32-S3 has an FPU, one step is about 100 k multiply-adds, and float avoids quantising
recurrent state. Expect a few milliseconds per step; the `I` command reports the measured maximum.

End-to-end latency budget: 80 ms analysis window (40 ms group delay) + 2 frames of debounce (40 ms) + BLE
connection interval (7.5 to 15 ms).

## 4. Electrode flex (`hardware/flex_gen.py`)

- 2 layers. F_Cu faces the skin and carries the 32 sense lanes, the bias spine and the ZIF fingers. B_Cu faces
  outward and is a ground shield, cross-hatched between pods so it bends.
- Each pod is a stiffened bar with three plated holes on a 10 mm pitch. The far pin of each pair hops under the
  trunk on B_Cu so that P and N of a channel run side by side all the way to the connector.
- Even pods use the upper half of the trunk, odd pods the lower half, 0.13 mm traces on a 0.30 mm pitch.
- The tail leaves pod 0 (next to the ulna gap), rises through a slot in the capsule floor and plugs into the ZIF on
  the underside of the capsule PCB. With this S-bend the contacts face away from the PCB, hence the top-contact
  ZIF in the BOM. **Check contact side and pin-1 side against your layout before ordering either part**; a
  dual-contact ZIF removes the question.
- Four pre-generated sizes; the number is the pod pitch on the flat flex, which is the maximum pitch when worn:
  S 11.0, M 12.5, L 14.0, XL 15.0 mm. Wrist circumference is roughly 16 x worn pitch + 20 mm gap.
- Defaults assume a pogo pin with a 0.9 mm solder tail (1.0 mm hole, 2.0 mm pad). Pass `--pin-hole/--pin-pad` for yours.

## 5. Capsule PCB (to be laid out)

`hardware/netlist.py` is the schematic: run it to regenerate `out/netlist.csv`, `out/netlist.txt` and `out/bom.csv`.

- Outline 38 x 32 mm with 4 mm corner notches (lid screw posts), 4 layers: signal / solid ground / power / signal, 1.0 mm.
- Bottom side: J1 at the -x edge, the 64 input passives directly behind it, then U1 and U2 with inputs facing J1.
  Route each P/N pair together, same length, over unbroken ground.
- Top side: XIAO at the +x edge with USB-C facing out, microSD, boost converter and inductor in the +x corner,
  as far from J1 as the board allows.
- One ground plane, no split. Keep SPI, clock and boost switching currents out of the area under the inputs.
- VCAP1 (100 uF) and VREFP capacitors right at the pins. Guard the BIASINV node; it is high impedance.
- Add test pads for AVDD, DVDD, V5P4, CLK, DRDY, and both DRDY lines.

## 6. Mechanics (`mech/cad.py`)

- **pod_base** (16x): 9.4 x 28 mm, skin-side fillets, three press-fit bores, a pocket for the flex bar and trunk, four pegs.
- **pod_cap** (13x): glues onto the pegs, clamps the flex, carries the two 2 mm elastic cord bores.
- **capsule_base_S/M/L/XL** (1x): 42 x 36 x 15.3 mm. Its floor replaces the caps of pods 0 to 2, so the capsule sits
  flat on the back of the wrist beside the ulna. Flex-tail slot, PCB rails, USB-C window, M2 screw posts.
- **capsule_lid** (1x), **ulna_bridge** (1x, an arched spacer that rides the cords across the un-instrumented gap).
- One continuous elastic cord threads the distal bores, crosses the gap, returns through the proximal bores and is
  closed with a 2-hole cord lock at the gap. That is the tensioner and the clasp.
- Print in MJF or SLS PA12 (what Meta used) or a skin-safe resin. FDM will struggle with the 1.5 mm pegs.
- The bore, counterbore and pocket depths are parameters at the top of `cad.py`; set them from your pin's datasheet.

## 7. Bill of materials (indicative)

Exact part list: `hardware/out/bom.csv`. Rough single-unit cost, 2026 distributor prices, treat as estimates:

| Item | Approx. USD |
|---|---|
| 2 x ADS1299IPAG | 100 to 120 |
| XIAO ESP32-S3 | 8 |
| Capsule PCB, 4-layer, assembled (5 pcs minimum, per unit) | 30 to 50 |
| Electrode flex with stiffeners (5 pcs minimum, per unit) | 15 to 30 |
| 48 gold pogo pins | 20 to 50 |
| LDOs, boost, oscillator, ZIF, SD socket, passives | 15 |
| LiPo 350 to 400 mAh (about 5 x 25 x 30 mm) | 5 |
| MJF nylon prints | 20 to 30 |
| **Total** | **roughly 220 to 300** |

The two ADS1299s are half the cost. Estimated draw is about 110 mA (ESP32-S3 with BLE about 80 mA, analog front end
about 25 mA at the battery), so a 400 mAh cell gives around 3.5 hours.

Pogo pins: any gold-plated through-hole spring pin with a 0.8 to 1.0 mm tail, 1.5 mm barrel, about 1 mm working
travel and a rounded head, for example the Mill-Max 0906 family or equivalents from CFE or Top-Link. Confirm
dimensions on the datasheet and update `cad.py` and `flex_gen.py` before ordering anything.
