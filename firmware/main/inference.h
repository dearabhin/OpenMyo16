// TFLite Micro wrapper for the streaming CNN+LSTM step graph.
#pragma once
namespace infer {
bool init();
void reset_state();
// feat: DSP_NFEAT baseline-corrected features for the newest 20 ms frame.
// Returns MODEL_NCLS probabilities, or nullptr until MODEL_CTX frames have been seen.
const float* step(const float* feat);
}  // namespace infer
