// Raw-data sinks: USB stream to the PC recorder and microSD logging.
#pragma once
#include <stdint.h>

namespace usb_link {
void init();
int poll_command();                                   // one command byte from the host, or -1
void set_streaming(bool on);                          // also mutes ESP_LOG while binary data flows
bool streaming();
void push(uint32_t sample_index, const int32_t* counts);   // called at 2 kHz, never blocks
uint32_t dropped();
}  // namespace usb_link

namespace sd_log {
bool init();                                          // false if no card
bool start();                                         // opens the next /sd/emgNNNN.bin
void stop();
bool active();
void push(uint32_t sample_index, const int32_t* counts);   // called at 2 kHz, never blocks
uint32_t dropped();
}  // namespace sd_log
