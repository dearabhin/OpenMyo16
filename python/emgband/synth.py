"""Synthetic sEMG so the whole toolchain can be exercised before hardware exists.
It is NOT a substitute for real recordings; a model trained on this is a placeholder."""
import numpy as np
from scipy.signal import butter, sosfilt
from . import config as C

_BANDS = [(60, 250), (150, 450), (80, 350), (200, 600), (60, 200), (250, 700), (100, 500), (120, 300)]


def make_recording(seconds=60, seed=0, gain_jitter=0.3):
    rng = np.random.default_rng(seed)
    T = int(seconds * C.FS)
    prof_rng = np.random.default_rng(1234)                 # gesture "anatomy" fixed across recordings
    centers = prof_rng.uniform(0, C.NCH, size=(C.NCLS, 2))
    widths = prof_rng.uniform(1.0, 2.5, size=(C.NCLS, 2))
    mixes = prof_rng.normal(0, 1, size=(C.NCLS, 3, C.NCH))
    ch = np.arange(C.NCH)
    labels = np.zeros(T, dtype=np.uint8)
    x = rng.normal(0, 2.0, size=(T, C.NCH))                # electrode + amplifier noise, about 2 uV rms
    x += 30.0 * np.sin(2 * np.pi * 50 * np.arange(T)[:, None] / C.FS + rng.uniform(0, 6.28))  # mains residue
    x += np.cumsum(rng.normal(0, 0.5, size=(T, C.NCH)), axis=0)                                # drift
    chan_gain = 1.0 + gain_jitter * rng.uniform(-1, 1, C.NCH)
    t = int(1.5 * C.FS)
    while t < T - C.FS:
        g = int(rng.integers(1, C.NCLS))
        n = int(rng.uniform(0.25, 0.6) * C.FS)
        prof = sum(np.exp(-0.5 * (np.minimum(abs(ch - c), C.NCH - abs(ch - c)) / w) ** 2)
                   for c, w in zip(centers[g], widths[g]))
        sos = butter(2, _BANDS[g % len(_BANDS)], btype="bandpass", fs=C.FS, output="sos")
        src = sosfilt(sos, rng.normal(0, 1, size=(n, 3)), axis=0)       # 3 shared "motor unit pools"
        mix = prof[None, :] * (src @ mixes[g] * 0.4 + src[:, :1])
        x[t:t + n] += 60.0 * rng.uniform(0.6, 1.4) * (np.hanning(n)[:, None] ** 0.5) * mix
        labels[t:t + n] = g
        t += n + int(rng.uniform(0.5, 1.5) * C.FS)
    return (x * chan_gain).astype(np.float32), labels
