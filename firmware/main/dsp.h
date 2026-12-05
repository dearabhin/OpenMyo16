// Portable DSP (no ESP-IDF dependencies, so it also builds on a PC for the parity test).
#pragma once
#include <stddef.h>
#include "dsp_config.h"

namespace dsp {

// 40 Hz Butterworth high-pass, one cascade of biquads per channel (DF2 transposed).
class Highpass {
 public:
  void reset();
  void process(const float* in_uv, float* out_uv);   // EMG_NCH samples in, EMG_NCH out
 private:
  float z_[EMG_NCH][DSP_NSOS][2];
};

// Collects filtered samples and hands out a time-ordered DSP_WIN x EMG_NCH
// window every DSP_HOP samples. push() is cheap enough for the 2 kHz task.
class Framer {
 public:
  void reset();
  // Returns true when a new window was copied into window_out[DSP_WIN * EMG_NCH].
  bool push(const float* sample, float* window_out);
 private:
  float ring_[DSP_WIN][EMG_NCH];
  int head_ = 0;
  long count_ = 0;
};

// Cross-spectral-density features for one window. baseline may be nullptr.
// Not reentrant (uses one static scratch buffer); call from a single task.
void mpf_init();
void mpf_compute(const float* window, const float* baseline /*DSP_NBASE*/, float* feat /*DSP_NFEAT*/);

// Turns per-frame class probabilities into discrete, debounced events.
class GestureDecoder {
 public:
  float on_threshold = 0.80f;
  float off_threshold = 0.40f;
  int hold_frames = 2;          // frames above on_threshold before firing (40 ms)
  float ema = 0.5f;             // smoothing factor for the newest frame
  void reset();
  // Returns the class index (>0) once per gesture onset, otherwise -1.
  int update(const float* probs);
  int active() const { return active_; }
 private:
  float p_[MODEL_NCLS];
  int cand_ = 0, cand_n_ = 0, active_ = 0;
};

}  // namespace dsp
