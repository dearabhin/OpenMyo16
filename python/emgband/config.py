"""Single source of truth for every constant shared by Python and firmware.

`python gen_headers.py` turns this file into firmware/main/dsp_config.h, so the
MCU and the training pipeline can never drift apart.
"""
import numpy as np
from scipy.signal import butter

# --- acquisition -----------------------------------------------------------
FS = 2000                 # Hz, per channel
NCH = 16                  # bipolar channels (pod 0..15 around the wrist)
ADS_VREF = 4.5            # V, ADS1299 internal reference
ADS_GAIN = 24             # PGA gain
LSB_UV = ADS_VREF / ADS_GAIN / (2**23 - 1) * 1e6   # microvolts per ADC count

# --- DSP -------------------------------------------------------------------
HPF_HZ = 40.0             # motion-artifact high-pass (same cutoff as the paper)
HPF_ORDER = 4             # Butterworth, two biquads
WIN = 160                 # samples per feature window (80 ms)
HOP = 40                  # samples between windows (20 ms -> 50 Hz features)
NFFT = 64                 # Welch segment length (31.25 Hz bins)
SEG_HOP = 16              # Welch segment stride inside a window
NSEG = (WIN - NFFT) // SEG_HOP + 1
# FFT-bin ranges [lo, hi) for the 6 bands used in the paper:
# 0-62.5, 62.5-125, 125-250, 250-375, 375-687.5, 687.5-1000 Hz (DC bin dropped)
BAND_BINS = [(1, 2), (2, 4), (4, 8), (8, 12), (12, 22), (22, 33)]
NB = len(BAND_BINS)
OFFS = (1, 2)             # circumferential neighbour offsets kept from the CSD
NPER = 1 + len(OFFS)      # diagonal + off-diagonals
NFEAT = NB * NPER * NCH   # 288
NBASE = NB * NCH          # 96 rest-baseline values (log-power entries only)
EPS = 1e-3                # uV^2 floor inside log / sqrt

# --- model -----------------------------------------------------------------
CTX = 3                   # Conv1d kernel, in feature frames
CONV_CH = 64
HID = 64
NLAYERS = 3
CLASSES = ["rest", "index_pinch", "middle_pinch", "thumb_tap",
           "swipe_left", "swipe_right", "swipe_up", "swipe_down"]
NCLS = len(CLASSES)


def hpf_sos():
    """Butterworth high-pass as second-order sections, rows = b0 b1 b2 a0 a1 a2."""
    return butter(HPF_ORDER, HPF_HZ, btype="highpass", fs=FS, output="sos")


def hann():
    n = np.arange(NFFT)
    return (0.5 - 0.5 * np.cos(2 * np.pi * n / NFFT)).astype(np.float32)


PSD_SCALE = 1.0 / (NSEG * float(np.sum(hann().astype(np.float64) ** 2)))
