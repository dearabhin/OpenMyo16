#include "dsp.h"
#include <math.h>
#include <string.h>

namespace dsp {

void Highpass::reset() { memset(z_, 0, sizeof(z_)); }

void Highpass::process(const float* in, float* out) {
  for (int c = 0; c < EMG_NCH; ++c) {
    float x = in[c];
    for (int s = 0; s < DSP_NSOS; ++s) {
      const float* k = DSP_SOS[s];
      float y = k[0] * x + z_[c][s][0];
      z_[c][s][0] = k[1] * x - k[3] * y + z_[c][s][1];
      z_[c][s][1] = k[2] * x - k[4] * y;
      x = y;
    }
    out[c] = x;
  }
}

void Framer::reset() {
  memset(ring_, 0, sizeof(ring_));
  head_ = 0;
  count_ = 0;
}

bool Framer::push(const float* s, float* window_out) {
  memcpy(ring_[head_], s, sizeof(float) * EMG_NCH);
  head_ = (head_ + 1) % DSP_WIN;
  ++count_;
  if (count_ < DSP_WIN || ((count_ - DSP_WIN) % DSP_HOP) != 0) return false;
  // head_ now points at the oldest sample: unroll the ring in time order.
  const size_t row = sizeof(float) * EMG_NCH;
  memcpy(window_out, ring_[head_], row * (DSP_WIN - head_));
  if (head_) memcpy(window_out + (DSP_WIN - head_) * EMG_NCH, ring_[0], row * head_);
  return true;
}

// ---- 64-point radix-2 FFT ---------------------------------------------------
static float s_cos[DSP_NFFT / 2], s_sin[DSP_NFFT / 2];
static uint8_t s_rev[DSP_NFFT];
static bool s_init = false;
// X[seg][ch][bin] for bins 0..NFFT/2
static float s_re[DSP_NSEG][EMG_NCH][DSP_NFFT / 2 + 1];
static float s_im[DSP_NSEG][EMG_NCH][DSP_NFFT / 2 + 1];

void mpf_init() {
  int bits = 0;
  while ((1 << bits) < DSP_NFFT) ++bits;
  for (int i = 0; i < DSP_NFFT; ++i) {
    int r = 0;
    for (int b = 0; b < bits; ++b) if (i & (1 << b)) r |= 1 << (bits - 1 - b);
    s_rev[i] = (uint8_t)r;
  }
  for (int i = 0; i < DSP_NFFT / 2; ++i) {
    s_cos[i] = cosf(2.0f * (float)M_PI * i / DSP_NFFT);
    s_sin[i] = -sinf(2.0f * (float)M_PI * i / DSP_NFFT);
  }
  s_init = true;
}

static void fft(float* re, float* im) {
  for (int i = 0; i < DSP_NFFT; ++i) {
    int j = s_rev[i];
    if (j > i) { float t = re[i]; re[i] = re[j]; re[j] = t; t = im[i]; im[i] = im[j]; im[j] = t; }
  }
  for (int len = 2; len <= DSP_NFFT; len <<= 1) {
    int half = len >> 1, step = DSP_NFFT / len;
    for (int i = 0; i < DSP_NFFT; i += len) {
      for (int k = 0; k < half; ++k) {
        float wr = s_cos[k * step], wi = s_sin[k * step];
        float ur = re[i + k], ui = im[i + k];
        float vr = re[i + k + half] * wr - im[i + k + half] * wi;
        float vi = re[i + k + half] * wi + im[i + k + half] * wr;
        re[i + k] = ur + vr; im[i + k] = ui + vi;
        re[i + k + half] = ur - vr; im[i + k + half] = ui - vi;
      }
    }
  }
}

void mpf_compute(const float* window, const float* baseline, float* feat) {
  if (!s_init) mpf_init();
  float re[DSP_NFFT], im[DSP_NFFT];
  for (int seg = 0; seg < DSP_NSEG; ++seg) {
    const float* base = window + (size_t)seg * DSP_SEG_HOP * EMG_NCH;
    for (int c = 0; c < EMG_NCH; ++c) {
      for (int n = 0; n < DSP_NFFT; ++n) { re[n] = base[n * EMG_NCH + c] * DSP_HANN[n]; im[n] = 0.0f; }
      fft(re, im);
      memcpy(s_re[seg][c], re, sizeof(float) * (DSP_NFFT / 2 + 1));
      memcpy(s_im[seg][c], im, sizeof(float) * (DSP_NFFT / 2 + 1));
    }
  }
  for (int b = 0; b < DSP_NB; ++b) {
    float p[EMG_NCH];
    float* out = feat + b * DSP_NPER * EMG_NCH;
    for (int c = 0; c < EMG_NCH; ++c) {
      float acc = 0.0f;
      for (int seg = 0; seg < DSP_NSEG; ++seg)
        for (int k = DSP_BAND_LO[b]; k < DSP_BAND_HI[b]; ++k)
          acc += s_re[seg][c][k] * s_re[seg][c][k] + s_im[seg][c][k] * s_im[seg][c][k];
      p[c] = acc * DSP_PSD_SCALE + DSP_EPS;
      out[c] = logf(p[c]) - (baseline ? baseline[b * EMG_NCH + c] : 0.0f);
    }
    for (int o = 0; o < DSP_NOFF; ++o) {
      for (int c = 0; c < EMG_NCH; ++c) {
        int j = (c + DSP_OFFS[o]) % EMG_NCH;
        float acc = 0.0f;   // Re(X_c * conj(X_j))
        for (int seg = 0; seg < DSP_NSEG; ++seg)
          for (int k = DSP_BAND_LO[b]; k < DSP_BAND_HI[b]; ++k)
            acc += s_re[seg][c][k] * s_re[seg][j][k] + s_im[seg][c][k] * s_im[seg][j][k];
        out[(o + 1) * EMG_NCH + c] = acc * DSP_PSD_SCALE / sqrtf(p[c] * p[j]);
      }
    }
  }
}

void GestureDecoder::reset() {
  memset(p_, 0, sizeof(p_));
  p_[0] = 1.0f;
  cand_ = cand_n_ = active_ = 0;
}

int GestureDecoder::update(const float* probs) {
  int best = 0;
  for (int c = 0; c < MODEL_NCLS; ++c) {
    p_[c] += ema * (probs[c] - p_[c]);
    if (p_[c] > p_[best]) best = c;
  }
  if (active_) {                       // wait for the gesture to end before re-arming
    if (p_[active_] < off_threshold) { active_ = 0; cand_n_ = 0; }
    return -1;
  }
  if (best != 0 && p_[best] > on_threshold) {
    cand_n_ = (best == cand_) ? cand_n_ + 1 : 1;
    cand_ = best;
    if (cand_n_ >= hold_frames) { active_ = best; cand_n_ = 0; return best; }
  } else {
    cand_n_ = 0;
  }
  return -1;
}

}  // namespace dsp
