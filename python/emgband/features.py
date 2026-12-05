"""Reference implementation of the on-device DSP (firmware/main/dsp.cpp mirrors
it; tests/test_parity.py checks the two against each other).

Feature vector per 20 ms frame (288 values), for each of 6 bands b:
  [b*48 +  0 + i]  log auto-power of channel i (minus the rest baseline)
  [b*48 + 16 + i]  real coherency between channel i and i+1 (circular)
  [b*48 + 32 + i]  real coherency between channel i and i+2 (circular)
i.e. the diagonal and first two off-diagonals of a normalised cross-spectral
density matrix. This is a cheap stand-in for the paper's tangent-space mapping
(matrix log of the CSD), chosen so it runs in about a millisecond on an ESP32-S3.
"""
import numpy as np
from scipy.signal import sosfilt
from . import config as C


def highpass(x_uv):
    """x_uv: [T, NCH] microvolts. Zero initial state, like the firmware."""
    return sosfilt(C.hpf_sos(), np.asarray(x_uv, dtype=np.float64), axis=0)


def n_frames(n_samples):
    return 0 if n_samples < C.WIN else (n_samples - C.WIN) // C.HOP + 1


def frame_end_sample(f):
    """Index (exclusive) of the last sample that frame f has seen."""
    return f * C.HOP + C.WIN


def logp_index():
    """Indices of the NBASE log-power entries inside a feature vector."""
    return np.concatenate([b * C.NPER * C.NCH + np.arange(C.NCH) for b in range(C.NB)])


def mpf_features(x_filt, baseline=None):
    """x_filt: [T, NCH] high-passed microvolts -> [F, NFEAT] float32."""
    F = n_frames(len(x_filt))
    out = np.zeros((F, C.NFEAT), dtype=np.float32)
    w = C.hann().astype(np.float64)
    idx = (np.arange(C.NSEG) * C.SEG_HOP)[:, None] + np.arange(C.NFFT)[None, :]
    ar = np.arange(C.NCH)
    for f in range(F):
        win = x_filt[f * C.HOP: f * C.HOP + C.WIN]                  # [WIN, NCH]
        X = np.fft.rfft(win[idx] * w[None, :, None], axis=1)        # [NSEG, 33, NCH]
        for b, (lo, hi) in enumerate(C.BAND_BINS):
            Xb = X[:, lo:hi, :].reshape(-1, C.NCH)
            S = (Xb.T @ Xb.conj()) * C.PSD_SCALE                    # S[i,j] = sum X_i conj(X_j)
            p = np.real(np.diag(S)) + C.EPS
            base = b * C.NPER * C.NCH
            out[f, base: base + C.NCH] = np.log(p)
            for k, d in enumerate(C.OFFS):
                j = (ar + d) % C.NCH
                out[f, base + (k + 1) * C.NCH: base + (k + 2) * C.NCH] = \
                    np.real(S[ar, j]) / np.sqrt(p * p[j])
    if baseline is not None:
        out[:, logp_index()] -= np.asarray(baseline, dtype=np.float32)
    return out


def rest_baseline(feats, frame_labels):
    """Mean log-power over rest frames (label 0); the firmware's rest
    calibration computes the same thing on-device and stores it in NVS."""
    rest = feats[frame_labels == 0]
    if len(rest) < 10:
        rest = feats
    return rest[:, logp_index()].mean(axis=0).astype(np.float32)


def frame_labels(sample_labels):
    """Per-sample labels -> per-frame labels (majority over the newest HOP samples)."""
    F = n_frames(len(sample_labels))
    out = np.zeros(F, dtype=np.int64)
    for f in range(F):
        e = frame_end_sample(f)
        out[f] = np.bincount(sample_labels[e - C.HOP: e], minlength=C.NCLS).argmax()
    return out
