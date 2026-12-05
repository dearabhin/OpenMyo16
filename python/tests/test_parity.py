#!/usr/bin/env python3
"""Check that the C++ firmware DSP and the Python reference produce the same features."""
import os, subprocess, sys, tempfile
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from emgband import config as C, features as Fx, synth

root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
fw = os.path.join(root, "firmware")
tmp = tempfile.mkdtemp()
exe = os.path.join(tmp, "host_dsp_test")
subprocess.check_call(["g++", "-O2", "-I" + os.path.join(fw, "main"),
                       os.path.join(fw, "test", "host_dsp_test.cpp"),
                       os.path.join(fw, "main", "dsp.cpp"), "-o", exe])
x, _ = synth.make_recording(seconds=10, seed=7)
x.astype(np.float32).tofile(os.path.join(tmp, "in.f32"))
subprocess.check_call([exe, os.path.join(tmp, "in.f32"), os.path.join(tmp, "out.f32")])
c = np.fromfile(os.path.join(tmp, "out.f32"), dtype=np.float32).reshape(-1, C.NFEAT)
p = Fx.mpf_features(Fx.highpass(x))
assert c.shape == p.shape, (c.shape, p.shape)
# skip the first 0.5 s (float32 vs float64 filter start-up transient on the drift term)
err = np.abs(c - p)[25:]
print("frames", len(p), "max abs err", err.max(), "mean abs err", err.mean())
assert err.max() < 1e-3, "C++ and Python features disagree"
print("PARITY OK")
