#include "links.h"
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "board.h"
#include "dsp_config.h"
#include "driver/sdspi_host.h"
#include "driver/spi_master.h"
#include "driver/usb_serial_jtag.h"
#include "driver/usb_serial_jtag_vfs.h"
#include "esp_log.h"
#include "esp_vfs_fat.h"
#include "freertos/FreeRTOS.h"
#include "freertos/stream_buffer.h"
#include "freertos/task.h"
#include "sdmmc_cmd.h"

static inline void put24(uint8_t* p, int32_t v) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); p[2] = (uint8_t)(v >> 16); }

// ---------------------------------------------------------------- USB --------
namespace usb_link {
namespace {
constexpr int kPerPacket = 20;                         // 10 ms of data per packet
constexpr int kPacket = 8 + kPerPacket * EMG_NCH * 3;
StreamBufferHandle_t s_sb;
volatile bool s_on = false;
uint32_t s_drop = 0;
uint8_t s_pkt[kPacket];
int s_n = 0;

void tx_task(void*) {
  static uint8_t buf[kPacket];
  for (;;) {
    size_t n = xStreamBufferReceive(s_sb, buf, sizeof(buf), portMAX_DELAY);
    if (n) usb_serial_jtag_write_bytes(buf, n, pdMS_TO_TICKS(50));
  }
}
}  // namespace

void init() {
  usb_serial_jtag_driver_config_t cfg = {};
  cfg.tx_buffer_size = 8192;
  cfg.rx_buffer_size = 256;
  usb_serial_jtag_driver_install(&cfg);
  usb_serial_jtag_vfs_use_driver();                    // keep printf/ESP_LOG working through the driver
  s_sb = xStreamBufferCreate(16 * kPacket, 1);
  xTaskCreatePinnedToCore(tx_task, "usb_tx", 3072, nullptr, 6, nullptr, 0);
}

int poll_command() {
  uint8_t c;
  return usb_serial_jtag_read_bytes(&c, 1, 0) == 1 ? c : -1;
}

void set_streaming(bool on) {
  esp_log_level_set("*", on ? ESP_LOG_NONE : ESP_LOG_INFO);
  s_n = 0;
  s_on = on;
}
bool streaming() { return s_on; }
uint32_t dropped() { return s_drop; }

void push(uint32_t idx, const int32_t* counts) {
  if (!s_on) return;
  if (s_n == 0) {
    s_pkt[0] = 0xA5; s_pkt[1] = 0x5A; s_pkt[2] = 0x01; s_pkt[3] = kPerPacket;
    memcpy(s_pkt + 4, &idx, 4);
  }
  uint8_t* p = s_pkt + 8 + s_n * EMG_NCH * 3;
  for (int c = 0; c < EMG_NCH; ++c) put24(p + 3 * c, counts[c]);
  if (++s_n == kPerPacket) {
    s_n = 0;
    if (xStreamBufferSpacesAvailable(s_sb) >= (size_t)kPacket) xStreamBufferSend(s_sb, s_pkt, kPacket, 0);
    else s_drop += kPerPacket;
  }
}
}  // namespace usb_link

// ---------------------------------------------------------------- SD ---------
namespace sd_log {
namespace {
const char* TAG = "sd";
constexpr int kRec = 4 + EMG_NCH * 3;                  // u32 sample index + 16 x int24
StreamBufferHandle_t s_sb;
FILE* s_f = nullptr;
volatile bool s_on = false;
bool s_mounted = false;
uint32_t s_drop = 0;

void writer_task(void*) {
  static uint8_t buf[4096];
  TickType_t last_sync = xTaskGetTickCount();
  for (;;) {
    size_t n = xStreamBufferReceive(s_sb, buf, sizeof(buf), pdMS_TO_TICKS(200));
    if (n && s_f) fwrite(buf, 1, n, s_f);
    if (s_f && xTaskGetTickCount() - last_sync > pdMS_TO_TICKS(2000)) {
      fflush(s_f);
      fsync(fileno(s_f));
      last_sync = xTaskGetTickCount();
    }
    if (!s_on && s_f && xStreamBufferIsEmpty(s_sb)) { fclose(s_f); s_f = nullptr; }
  }
}
}  // namespace

bool init() {
  spi_bus_config_t bus = {};
  bus.sclk_io_num = PIN_SD_SCK;
  bus.mosi_io_num = PIN_SD_MOSI;
  bus.miso_io_num = PIN_SD_MISO;
  bus.quadwp_io_num = -1;
  bus.quadhd_io_num = -1;
  bus.max_transfer_sz = 4096;
  if (spi_bus_initialize(SPI3_HOST, &bus, SDSPI_DEFAULT_DMA) != ESP_OK) return false;
  sdmmc_host_t host = SDSPI_HOST_DEFAULT();
  host.slot = SPI3_HOST;
  sdspi_device_config_t slot = SDSPI_DEVICE_CONFIG_DEFAULT();
  slot.gpio_cs = (gpio_num_t)PIN_SD_CS;
  slot.host_id = SPI3_HOST;
  esp_vfs_fat_sdmmc_mount_config_t mc = {};
  mc.max_files = 2;
  mc.allocation_unit_size = 32 * 1024;
  sdmmc_card_t* card = nullptr;
  if (esp_vfs_fat_sdspi_mount("/sd", &host, &slot, &mc, &card) != ESP_OK) {
    ESP_LOGW(TAG, "no SD card; logging disabled");
    return false;
  }
  s_sb = xStreamBufferCreate(1024 * kRec, 1);          // about half a second of slack for card stalls
  xTaskCreatePinnedToCore(writer_task, "sd_wr", 4096, nullptr, 4, nullptr, 0);
  s_mounted = true;
  return true;
}

bool start() {
  if (!s_mounted || s_f) return false;
  char path[32];
  struct stat st;
  for (int i = 0; i < 10000; ++i) {
    snprintf(path, sizeof(path), "/sd/emg%04d.bin", i);
    if (stat(path, &st) != 0) break;
  }
  FILE* f = fopen(path, "wb");
  if (!f) return false;
  // 32-byte header, see python/sd2npz.py
  uint8_t h[32] = {'O', 'M', 'Y', 'O', '1', '6', 0, 0};
  uint32_t v[4] = {1, EMG_FS, EMG_NCH, (uint32_t)kRec};
  float lsb = EMG_LSB_UV;
  memcpy(h + 8, v, 16);
  memcpy(h + 24, &lsb, 4);
  fwrite(h, 1, sizeof(h), f);
  xStreamBufferReset(s_sb);
  s_f = f;
  s_on = true;
  ESP_LOGI(TAG, "logging to %s", path);
  return true;
}

void stop() { s_on = false; }
bool active() { return s_on; }
uint32_t dropped() { return s_drop; }

void push(uint32_t idx, const int32_t* counts) {
  if (!s_on) return;
  uint8_t r[kRec];
  memcpy(r, &idx, 4);
  for (int c = 0; c < EMG_NCH; ++c) put24(r + 4 + 3 * c, counts[c]);
  if (xStreamBufferSpacesAvailable(s_sb) >= (size_t)kRec) xStreamBufferSend(s_sb, r, kRec, 0);
  else ++s_drop;
}
}  // namespace sd_log
