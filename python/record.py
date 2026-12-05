#!/usr/bin/env python3
"""Prompted dataset recorder over USB.
   python record.py --port /dev/ttyACM0 --reps 10 --out data/session01.npz
Wear the band, keep the laptop on battery (or use a USB isolator), follow the prompts.

Wire format from the firmware (little endian):
   A5 5A | type=0x01 | n | first_sample_index u32 | n * 16 * int24
"""
import argparse, random, sys, threading, time
import numpy as np
import serial
from emgband import config as C, dataset


class Reader(threading.Thread):
    def __init__(self, port):
        super().__init__(daemon=True)
        self.ser = serial.Serial(port, 115200, timeout=0.2)
        self.blocks, self.next_idx, self.lost, self.run_flag = [], None, 0, True
        self.lock = threading.Lock()

    def count(self):
        with self.lock:
            return sum(len(b) for b in self.blocks)

    def run(self):
        buf = bytearray()
        while self.run_flag:
            buf += self.ser.read(4096)
            while True:
                i = buf.find(b"\xA5\x5A")
                if i < 0:
                    del buf[:-1]; break
                if len(buf) < i + 8:
                    break
                n = buf[i + 3]
                size = 8 + n * C.NCH * 3
                if buf[i + 2] != 1 or n == 0:
                    del buf[:i + 2]; continue
                if len(buf) < i + size:
                    break
                first = int.from_bytes(buf[i + 4:i + 8], "little")
                raw = np.frombuffer(bytes(buf[i + 8:i + size]), dtype=np.uint8).reshape(n, C.NCH, 3).astype(np.int32)
                v = raw[..., 0] | (raw[..., 1] << 8) | (raw[..., 2] << 16)
                v = np.where(v & 0x800000, v - (1 << 24), v)
                with self.lock:
                    if self.next_idx is not None and first != self.next_idx:
                        gap = (first - self.next_idx) & 0xFFFFFFFF
                        self.lost += gap
                        if 0 < gap < 4 * C.FS:                     # keep the timeline intact
                            self.blocks.append(np.zeros((gap, C.NCH), np.int32))
                    self.blocks.append(v)
                    self.next_idx = (first + n) & 0xFFFFFFFF
                del buf[:i + size]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", required=True)
    ap.add_argument("--reps", type=int, default=10)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cue", type=float, default=1.5, help="seconds per gesture prompt")
    a = ap.parse_args()
    rd = Reader(a.port); rd.start()
    rd.ser.write(b"S")
    time.sleep(1.0)
    if rd.count() == 0:
        sys.exit("no data from the band; is it in USB mode and running?")
    cues = []                                                       # (start_sample, end_sample, class)
    print("Relax your hand. Starting in 3 s."); time.sleep(3)
    order = [g for g in range(1, C.NCLS) for _ in range(a.reps)]
    random.shuffle(order)
    for k, g in enumerate(order):
        print(f"[{k + 1}/{len(order)}]  rest...", end="", flush=True); time.sleep(random.uniform(1.5, 2.5))
        s = rd.count()
        print(f"\r[{k + 1}/{len(order)}]  >>> {C.CLASSES[g].upper()} <<<      ", flush=True)
        time.sleep(a.cue)
        cues.append((s, rd.count(), g))
    time.sleep(1.0)
    rd.ser.write(b"X"); rd.run_flag = False; time.sleep(0.4)
    emg = np.concatenate(rd.blocks).astype(np.float32) * C.LSB_UV
    lab = np.zeros(len(emg), np.uint8)
    for s, e, g in cues:
        lab[s:e] = g
    lab = dataset.refine_labels(emg, lab)
    dataset.save(a.out, emg, lab)
    print(f"saved {a.out}: {len(emg) / C.FS:.1f} s, {rd.lost} samples lost, "
          f"{int((np.diff(lab.astype(int)) > 0).sum())}/{len(cues)} gestures detected")


if __name__ == "__main__":
    main()
