// Driver for two daisy-chained ADS1299 (16 channels, one SPI bus, one CS, one DRDY).
#pragma once
#include <stdint.h>
#include "esp_err.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

namespace ads {
esp_err_t init();                       // bus + reset + register setup + ID check of device 1
enum Mode { NORMAL = 0, TEST_SIGNAL = 1, SHORTED = 2 };   // electrodes, internal square wave, inputs shorted
esp_err_t start(Mode mode, TaskHandle_t notify_on_drdy);
void stop();
// Call once per DRDY notification. Fills 16 signed 24-bit counts (pod 0..15).
// Returns false if either status word is malformed (frame should be dropped).
bool read_frame(int32_t* counts);
}  // namespace ads
