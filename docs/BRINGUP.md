# Bring-up, in the order that finds problems cheapest

## A. Before buying anything
1. `python tests/test_parity.py`, `train.py --synth 10`, `export_tflite.py`, then build the firmware.
2. Pick the pogo pin. Put its dimensions into `mech/cad.py` and `hardware/flex_gen.py`, regenerate.
3. Print one pod_base and one pod_cap and test the pin press-fit before ordering 48 pins.
4. Lay out the capsule PCB from `hardware/out/netlist.txt` (rules in DESIGN.md section 5). Have someone review it.
5. Open the flex Gerbers in a viewer (KiCad GerbView, tracespace) and send them for the fab's DFM review.

## B. Capsule board on the bench, no flex attached
1. Power from a current-limited supply at 3.8 V. Expect under 150 mA. Check V5P4 (5.4 V), AVDD (5.00 V), DVDD (3.30 V), 2.048 MHz on CLK.
2. Flash. The log should show `U1 ID=0x3E CONFIG1=0x93 CONFIG3=0xEC` (upper ID bits may differ by silicon revision).
   A fast-blinking LED means the ADS1299 did not answer.
3. Send `I`: `samples` must rise by 2000 per second with `bad` and `missed` at or near zero.
4. Send `T`: all 16 channels should show about 3750 uV peak to peak. Channels 8 to 15 wrong means U2 or the daisy link.
5. Send `N`: inputs shorted internally. This is your noise floor; anything above about 1.5 uVrms over the full
   1 kHz bandwidth points at layout or supply noise. Send `R` to return to the electrodes.
6. Pair over Bluetooth, confirm the host sees a keyboard, mouse and battery level.
7. Insert a FAT32 card, send `L` twice (start, stop), convert with `python sd2npz.py`.

## C. Band assembly
1. Press pins into the 16 pod bases from the skin side, drop the flex over the tails (F_Cu toward the skin), solder on the outer side.
2. Check continuity from every pin to its ZIF finger with `python hardware/pinmap.py` as the reference.
3. Glue 13 caps, screw pods 0 to 2 under the capsule, thread the cord, fit the cord lock and ulna bridge.
4. With the band on and the hand relaxed, send `S` from a serial terminal briefly or run `record.py`; look for clean
   bursts on finger movement and under roughly 10 uVrms at rest. A channel that is all mains hum has a pin not touching skin.

## D. Data and model
1. Record at least 5 sessions of 10 repetitions per gesture, taking the band off between sessions.
2. `train.py --data "data/*.npz"`. Held-out gesture-frame accuracy below about 85 % usually means inconsistent
   gestures or poor contact, not a model problem.
3. Export, flash, send `C` at rest, test. Tune `on_threshold` and `hold_frames` in `dsp.h` for your false-trigger tolerance.

## USB commands
`S` stream raw data, `X` stop, `L` toggle SD logging, `C` rest calibration, `T` test signal, `N` noise test,
`R` normal inputs, `I` status.
