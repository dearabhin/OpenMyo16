"""Recording I/O. One recording = one .npz with
   emg_uv [T,16] float32 raw microvolts, labels [T] uint8, fs."""
import glob
import numpy as np
from . import config as C
from . import features as Fx


def save(path, emg_uv, labels):
    np.savez_compressed(path, emg_uv=emg_uv.astype(np.float32), labels=labels.astype(np.uint8), fs=C.FS)


def featurise(emg_uv, labels):
    """Raw recording -> (features [F,288] baseline-corrected, frame labels [F], baseline [96])."""
    feats = Fx.mpf_features(Fx.highpass(emg_uv))
    fl = Fx.frame_labels(labels)
    base = Fx.rest_baseline(feats, fl)
    feats[:, Fx.logp_index()] -= base
    return feats, fl, base


def load_dir(pattern):
    out = []
    for p in sorted(glob.glob(pattern)):
        d = np.load(p)
        assert int(d["fs"]) == C.FS and d["emg_uv"].shape[1] == C.NCH, p
        out.append(featurise(d["emg_uv"], d["labels"])[:2])
    return out


def refine_labels(emg_uv, cue_labels, k_sigma=4.0, pad_ms=40):
    """Prompted recordings label the whole cue window. Shrink each cue window to the
    part where muscle activity actually rises above the rest floor, so the network
    is not taught that reaction-time silence is a gesture."""
    x = Fx.highpass(emg_uv)
    n = int(0.05 * C.FS)
    env = np.sqrt(np.convolve((x ** 2).mean(axis=1), np.ones(n) / n, mode="same"))
    rest = env[cue_labels == 0]
    thr = rest.mean() + k_sigma * rest.std()
    out = np.zeros_like(cue_labels)
    edges = np.flatnonzero(np.diff(np.concatenate([[0], cue_labels, [0]])))
    pad = int(pad_ms * C.FS / 1000)
    for a, b in zip(edges[::2], edges[1::2]):
        act = np.flatnonzero(env[a:b] > thr)
        if len(act):
            out[max(a, a + act[0] - pad): min(b, a + act[-1] + pad)] = cue_labels[a]
    return out
