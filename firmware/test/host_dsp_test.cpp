// PC-side harness: raw float32 microvolts [T x 16] in, features [F x 288] out.
// Build: g++ -O2 -I../main host_dsp_test.cpp ../main/dsp.cpp -o host_dsp_test
#include <stdio.h>
#include <vector>
#include "dsp.h"

int main(int argc, char** argv) {
  if (argc < 3) { fprintf(stderr, "usage: %s in.f32 out.f32\n", argv[0]); return 1; }
  FILE* fi = fopen(argv[1], "rb");
  FILE* fo = fopen(argv[2], "wb");
  if (!fi || !fo) return 2;
  dsp::Highpass hp; hp.reset();
  dsp::Framer fr; fr.reset();
  dsp::mpf_init();
  std::vector<float> win(DSP_WIN * EMG_NCH);
  float raw[EMG_NCH], filt[EMG_NCH], feat[DSP_NFEAT];
  long frames = 0;
  while (fread(raw, sizeof(float), EMG_NCH, fi) == EMG_NCH) {
    hp.process(raw, filt);
    if (fr.push(filt, win.data())) {
      dsp::mpf_compute(win.data(), nullptr, feat);
      fwrite(feat, sizeof(float), DSP_NFEAT, fo);
      ++frames;
    }
  }
  fclose(fi); fclose(fo);
  printf("%ld frames\n", frames);
  return 0;
}
