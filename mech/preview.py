#!/usr/bin/env python3
"""Render out/preview.png from the generated STLs (quick visual check, no CAD viewer needed)."""
import os, struct
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

def load(path):
    d = open(path, "rb").read()
    if d[:5] == b"solid" and b"facet" in d[:300]:
        v = [list(map(float, l.split()[1:])) for l in d.decode().splitlines() if l.strip().startswith("vertex")]
        return np.array(v).reshape(-1, 3, 3)
    n = struct.unpack("<I", d[80:84])[0]
    a = np.frombuffer(d, dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), count=n, offset=84)
    return a["v"].astype(float)

here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
names = ["pod_base", "pod_cap", "capsule_base_M", "capsule_lid", "ulna_bridge"]
fig = plt.figure(figsize=(20, 9))
for i, n in enumerate(names):
    for row, (el, az) in enumerate(((28, -58), (-32, -58))):
        ax = fig.add_subplot(2, len(names), row * len(names) + i + 1, projection="3d")
        t = load(os.path.join(here, n + ".stl"))
        nrm = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-12
        shade = 0.45 + 0.5 * np.clip(nrm @ np.array([0.3, -0.5, 0.8 if row == 0 else -0.8]), 0, 1)
        ax.add_collection3d(Poly3DCollection(t, facecolors=np.stack([shade * 0.75, shade * 0.82, shade], 1), edgecolors="none"))
        lo, hi = t.reshape(-1, 3).min(0), t.reshape(-1, 3).max(0)
        c, r = (lo + hi) / 2, (hi - lo).max() / 2
        ax.set_xlim(c[0] - r, c[0] + r); ax.set_ylim(c[1] - r, c[1] + r); ax.set_zlim(c[2] - r, c[2] + r)
        ax.view_init(el, az); ax.set_axis_off()
        ax.set_title(n + (" (top)" if row == 0 else " (underside)"), fontsize=10)
fig.tight_layout(); fig.savefig(os.path.join(here, "preview.png"), dpi=80)
