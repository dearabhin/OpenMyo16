# openmyo16

An open, 16-channel, 2 kHz wrist sEMG band in the style of Meta's sEMG-RD research device:
48 gold pogo-pin electrodes (16 bipolar pairs + 16 bias/reference pins), two daisy-chained
ADS1299 converters, a XIAO ESP32-S3, on-device DSP and a CNN + 3x LSTM decoder that emits
BLE HID events.

Read **docs/DESIGN.md** for the engineering rationale and **docs/BRINGUP.md** for the build order.

## What is in this repository

| Path | Contents |
|---|---|
| `firmware/` | ESP-IDF / PlatformIO project (C++), plus `prebuilt/` binaries |
| `python/` | Feature extraction, PyTorch training, TFLite export, USB recorder, tests |
| `hardware/` | Capsule netlist + BOM as code, parametric flex generator, Gerbers for 4 band sizes |
| `mech/` | Parametric CadQuery source, STL / 3MF / STEP for pods, capsule, lid, ulna bridge |
| `docs/` | Design notes and bring-up procedure |

## Status: what has been checked and what has not

Checked on a PC while preparing this package:

- The firmware compiles and links against ESP-IDF v5.3.2 for esp32s3 (1.39 MB image, 3 MB app slot).
- The C++ DSP (`firmware/main/dsp.cpp`) and the Python reference agree to 2e-5 on the same input (`python/tests/test_parity.py`).
- The exported TFLite graph reproduces the PyTorch model to 3e-7 when run one step at a time (`python/export_tflite.py` asserts this on every export).
- The training loop runs end to end on synthetic data.
- The flex Gerbers pass the generator's own checks: minimum clearance 0.15 mm, copper to edge 0.23 mm, every electrode net reaches the ZIF pin that `pinmap.py` assigns.
- The capsule netlist passes its checks (all 64 pins of both ADS1299s accounted for, no single-node nets).
- All CAD solids are valid and export cleanly.

Not checked, because it needs hardware or tools that were not available:

- **Nothing has run on a real board.** SPI timing, BLE pairing, SD logging, noise floor and decode latency are unmeasured.
- **The capsule PCB is not laid out.** You get a verified netlist, BOM, stack-up and placement rules; routing a microvolt-level mixed-signal board is a job to do (and review) in KiCad, not something to trust from a script. Budget a few days.
- **The shipped `model_data.h` is a placeholder** trained on synthetic signals. It proves the toolchain; it decodes nothing real. You must record your own data and retrain.
- The PlatformIO build was not run (its registry was unreachable); the same sources were built with `idf.py`.
- The flex has not been through a fab's DFM check. Open the Gerbers in a viewer and send them for review before paying.

## Quick start (software only, no hardware needed)

```bash
cd python
pip install -r requirements.txt
python tests/test_parity.py              # C++ DSP == Python DSP
python train.py --synth 10 --out runs/synth.pt
python export_tflite.py runs/synth.pt    # writes firmware/main/model_data.h
cd ../firmware && pio run                # or: idf.py set-target esp32s3 && idf.py build
```

## With hardware

```bash
pio run -t upload                                    # flash
python record.py --port /dev/ttyACM0 --reps 10 --out data/s01.npz   # repeat for 5+ sessions, re-donning each time
python train.py --data "data/*.npz" --out runs/model.pt
python export_tflite.py runs/model.pt && (cd ../firmware && pio run -t upload)
```
Then send `C` over the USB serial port with your hand relaxed (rest calibration), pair "openmyo16"
over Bluetooth, and the gestures in `firmware/main/gesture_map.h` become mouse and key events.

## Safety

This device makes electrical contact with skin. Run it from its battery only. Do not wear it while it is
charging, and when streaming over USB keep the laptop on battery or use a USB isolator. It is a research
prototype, not a medical device.
