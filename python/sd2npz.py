#!/usr/bin/env python3
"""Convert an SD-card log (/sd/emgNNNN.bin) to the .npz recording format (labels all zero).
   python sd2npz.py emg0000.bin out.npz"""
import struct, sys
import numpy as np
from emgband import config as C, dataset

d = open(sys.argv[1], "rb").read()
assert d[:6] == b"OMYO16", "not an openmyo16 log"
ver, fs, nch, rec = struct.unpack("<4I", d[8:24])
lsb = struct.unpack("<f", d[24:28])[0]
assert fs == C.FS and nch == C.NCH
body = np.frombuffer(d[32:32 + (len(d) - 32) // rec * rec], dtype=np.uint8).reshape(-1, rec)
idx = body[:, :4].copy().view("<u4")[:, 0]
raw = body[:, 4:].reshape(-1, nch, 3).astype(np.int32)
v = raw[..., 0] | (raw[..., 1] << 8) | (raw[..., 2] << 16)
v = np.where(v & 0x800000, v - (1 << 24), v)
print(f"{len(v)} samples, {int((np.diff(idx.astype(np.int64)) != 1).sum())} discontinuities")
dataset.save(sys.argv[2], v.astype(np.float32) * lsb, np.zeros(len(v), np.uint8))
