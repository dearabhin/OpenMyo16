#include "inference.h"
#include <string.h>
#include "dsp_config.h"
#include "model_data.h"
#include "esp_log.h"
#include "tensorflow/lite/micro/micro_interpreter.h"
#include "tensorflow/lite/micro/micro_mutable_op_resolver.h"

namespace infer {
namespace {
const char* TAG = "infer";
constexpr int kArena = 48 * 1024;
constexpr int kStates = 2 * MODEL_NLAYERS;
alignas(16) uint8_t s_arena[kArena];
tflite::MicroInterpreter* s_interp = nullptr;
float s_ctx[MODEL_CTX][DSP_NFEAT];     // newest normalised frames, ring
int s_ctx_head = 0, s_ctx_fill = 0;
}  // namespace

bool init() {
  static_assert(MODEL_DATA_NFEAT == DSP_NFEAT && MODEL_DATA_NCLS == MODEL_NCLS,
                "model_data.h does not match dsp_config.h; re-run gen_headers.py and export_tflite.py");
  const tflite::Model* model = tflite::GetModel(g_model_data);
  if (model->version() != TFLITE_SCHEMA_VERSION) { ESP_LOGE(TAG, "schema mismatch"); return false; }
  static tflite::MicroMutableOpResolver<8> ops;
  ops.AddFullyConnected(); ops.AddConcatenation(); ops.AddSplit(); ops.AddLogistic();
  ops.AddTanh(); ops.AddMul(); ops.AddAdd(); ops.AddSoftmax();
  static tflite::MicroInterpreter interp(model, ops, s_arena, kArena);
  if (interp.AllocateTensors() != kTfLiteOk) { ESP_LOGE(TAG, "AllocateTensors failed"); return false; }
  s_interp = &interp;
  TfLiteTensor* x = interp.input(0);
  if (interp.inputs_size() != 1 + kStates || interp.outputs_size() != 1 + kStates ||
      x->type != kTfLiteFloat32 || x->bytes != sizeof(float) * MODEL_CTX * DSP_NFEAT) {
    ESP_LOGE(TAG, "unexpected model signature");
    return false;
  }
  reset_state();
  ESP_LOGI(TAG, "model %u bytes, arena used %u bytes%s", g_model_data_len,
           (unsigned)interp.arena_used_bytes(),
           MODEL_DATA_PLACEHOLDER ? "  ** PLACEHOLDER WEIGHTS: train on real recordings **" : "");
  return true;
}

void reset_state() {
  if (!s_interp) return;
  for (int k = 0; k < kStates; ++k) memset(s_interp->input(1 + k)->data.f, 0, s_interp->input(1 + k)->bytes);
  s_ctx_head = s_ctx_fill = 0;
}

const float* step(const float* feat) {
  float* dst = s_ctx[s_ctx_head];
  for (int i = 0; i < DSP_NFEAT; ++i) dst[i] = (feat[i] - g_feat_mean[i]) * g_feat_inv_std[i];
  s_ctx_head = (s_ctx_head + 1) % MODEL_CTX;
  if (s_ctx_fill < MODEL_CTX && ++s_ctx_fill < MODEL_CTX) return nullptr;
  float* x = s_interp->input(0)->data.f;               // oldest frame first
  for (int k = 0; k < MODEL_CTX; ++k)
    memcpy(x + k * DSP_NFEAT, s_ctx[(s_ctx_head + k) % MODEL_CTX], sizeof(float) * DSP_NFEAT);
  if (s_interp->Invoke() != kTfLiteOk) return nullptr;
  for (int k = 0; k < kStates; ++k)                    // carry the LSTM state to the next step
    memcpy(s_interp->input(1 + k)->data.f, s_interp->output(1 + k)->data.f, s_interp->output(1 + k)->bytes);
  return s_interp->output(0)->data.f;
}
}  // namespace infer
