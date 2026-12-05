"""Electrode <-> flex lane <-> FPC pin <-> ADC channel map. Imported by the netlist
generator and the flex generator so the two can never disagree.

Pods are numbered 0..15 around the wrist, pod 0 next to the ulna gap under the capsule.
Every pod has 3 pins on a proximal-distal line: P (+10 mm), BIAS (0), N (-10 mm).
Even pods route their pair in the upper half of the flex trunk, odd pods in the lower half.
"""
NPODS = 16
FPC_PINS = 40


def fpc_map():
    """Returns {pin_number: net_name} for the 40-pin 0.5 mm FPC tail (pin 1 at +y)."""
    m = {1: "SHLD", 2: "SHLD", 19: "SHLD", 20: "BIAS_ELEC", 21: "BIAS_ELEC", 22: "SHLD", 39: "SHLD", 40: "SHLD"}
    pin = 3
    for pod in range(0, NPODS, 2):            # upper half, outermost lane first
        m[pin], m[pin + 1] = f"E{pod}_N", f"E{pod}_P"
        pin += 2
    pin = 23
    for pod in range(NPODS - 1, 0, -2):       # lower half, innermost lane first
        m[pin], m[pin + 1] = f"E{pod}_N", f"E{pod}_P"
        pin += 2
    return m


def adc_of_pod(pod):
    """(device reference, channel 1..8). Firmware channel index = pod index."""
    return ("U1" if pod < 8 else "U2", pod % 8 + 1)


if __name__ == "__main__":
    for k, v in sorted(fpc_map().items()):
        print(k, v)
