// openmyo16 firmware: 16-channel 2 kHz sEMG -> DSP -> CNN+LSTM -> BLE HID.
//
// Tasks
//   acq   (core 1, highest) woken by the DRDY interrupt at 2 kHz: SPI read, high-pass,
//                           framing, raw-data sinks. Never blocks on anything but DRDY.
//   infer (core 1, medium)  every 20 ms: CSD features, one TFLite Micro step, debounce.
//   hid   (core 0)          turns gesture events into BLE HID press/release pairs.
//   ctl   (core 0)          USB commands, battery, statistics.
//
// USB commands (single characters): S start raw stream, X stop stream, L toggle SD logging,
//   C rest calibration (keep the hand relaxed for 2 s), T internal test signal, N shorted-input
//   noise test, R back to electrodes, I status.
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "ads1299.h"
#include "ble_hid.h"
#include "board.h"
#include "dsp.h"
#include "gesture_map.h"
#include "inference.h"
#include "links.h"
#include "model_data.h"
#include "driver/gpio.h"
#include "esp_adc/adc_cali.h"
#include "esp_adc/adc_cali_scheme.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "nvs.h"
#include "nvs_flash.h"

static const char* TAG = "main";

static dsp::Highpass s_hp;
static dsp::Framer s_framer;
static dsp::GestureDecoder s_dec;
static TaskHandle_t s_acq_task, s_infer_task;
static QueueHandle_t s_hid_q;

// Triple buffer between acq (writer) and infer (reader): neither side ever waits.
static float s_win[3][DSP_WIN * EMG_NCH];
static int s_back = 0, s_ready = 1, s_front = 2;
static bool s_fresh = false;
static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;

static float s_baseline[DSP_NBASE];
static bool s_have_baseline = false;
static volatile int s_calib_left = 0;
static volatile int s_req_mode = -1;                   // pending ads::Mode change
static volatile int s_meas_left = 0;                   // samples left in a T/N measurement
static struct { uint32_t samples, bad, missed, frames, frames_dropped, infer_us_max; } s_stat;

static void led(bool on) { gpio_set_level((gpio_num_t)PIN_LED, on ? 0 : 1); }

// ------------------------------------------------------------------ acquisition
static void acq_task(void*) {
  int32_t counts[EMG_NCH];
  float raw[EMG_NCH], filt[EMG_NCH];
  static double m_sum[EMG_NCH], m_sq[EMG_NCH];
  static float m_min[EMG_NCH], m_max[EMG_NCH];
  uint32_t idx = 0;
  ads::Mode mode = ads::NORMAL;
  ads::start(mode, xTaskGetCurrentTaskHandle());
  for (;;) {
    uint32_t n = ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(100));
    if (s_req_mode >= 0) {
      mode = (ads::Mode)s_req_mode;
      s_req_mode = -1;
      ads::start(mode, xTaskGetCurrentTaskHandle());
      s_hp.reset();
      s_framer.reset();
      for (int c = 0; c < EMG_NCH; ++c) { m_sum[c] = m_sq[c] = 0; m_min[c] = 1e9f; m_max[c] = -1e9f; }
      s_meas_left = (mode == ads::NORMAL) ? 0 : 2 * EMG_FS + EMG_FS / 2;   // 0.5 s settle + 2 s measure
      continue;
    }
    if (n == 0) continue;
    if (n > 1) s_stat.missed += n - 1;
    idx += n;
    if (!ads::read_frame(counts)) { ++s_stat.bad; continue; }
    ++s_stat.samples;
    usb_link::push(idx, counts);
    sd_log::push(idx, counts);
    for (int c = 0; c < EMG_NCH; ++c) raw[c] = (float)counts[c] * EMG_LSB_UV;

    if (s_meas_left > 0) {                             // bring-up measurements, no decoding
      if (s_meas_left <= 2 * EMG_FS)
        for (int c = 0; c < EMG_NCH; ++c) {
          m_sum[c] += raw[c]; m_sq[c] += (double)raw[c] * raw[c];
          if (raw[c] < m_min[c]) m_min[c] = raw[c];
          if (raw[c] > m_max[c]) m_max[c] = raw[c];
        }
      int left = s_meas_left - 1;
      s_meas_left = left;
      if (left == 0) {
        const double N = 2.0 * EMG_FS;
        printf(mode == ads::TEST_SIGNAL ? "test signal, expect about 3750 uV p-p on every channel\n"
                                        : "inputs shorted, input-referred noise over 0-1 kHz\n");
        for (int c = 0; c < EMG_NCH; ++c) {
          double mean = m_sum[c] / N, var = m_sq[c] / N - mean * mean;
          printf("  ch%02d  p-p %9.1f uV   rms %7.3f uV\n", c, (double)(m_max[c] - m_min[c]), sqrt(var > 0 ? var : 0));
        }
      }
      continue;
    }

    s_hp.process(raw, filt);
    if (s_framer.push(filt, s_win[s_back])) {
      portENTER_CRITICAL(&s_mux);
      int t = s_back; s_back = s_ready; s_ready = t;
      if (s_fresh) ++s_stat.frames_dropped;
      s_fresh = true;
      portEXIT_CRITICAL(&s_mux);
      xTaskNotifyGive(s_infer_task);
    }
  }
}

// ------------------------------------------------------------------ inference
static void save_baseline() {
  nvs_handle_t h;
  if (nvs_open("omyo", NVS_READWRITE, &h) == ESP_OK) {
    nvs_set_blob(h, "base", s_baseline, sizeof(s_baseline));
    nvs_commit(h);
    nvs_close(h);
  }
}

static void infer_task(void*) {
  static float feat[DSP_NFEAT];
  static float acc[DSP_NBASE];
  int calib_total = 0;
  for (;;) {
    ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
    portENTER_CRITICAL(&s_mux);
    bool fresh = s_fresh;
    if (fresh) { int t = s_front; s_front = s_ready; s_ready = t; s_fresh = false; }
    portEXIT_CRITICAL(&s_mux);
    if (!fresh) continue;
    int64_t t0 = esp_timer_get_time();

    if (s_calib_left > 0) {                            // rest calibration: average raw log-power
      if (calib_total == 0) { memset(acc, 0, sizeof(acc)); calib_total = s_calib_left; }
      dsp::mpf_compute(s_win[s_front], nullptr, feat);
      for (int b = 0; b < DSP_NB; ++b)
        for (int c = 0; c < EMG_NCH; ++c) acc[b * EMG_NCH + c] += feat[b * DSP_NPER * EMG_NCH + c];
      int left = s_calib_left - 1;
      s_calib_left = left;
      if (left == 0) {
        for (int i = 0; i < DSP_NBASE; ++i) s_baseline[i] = acc[i] / calib_total;
        calib_total = 0;
        s_have_baseline = true;
        save_baseline();
        infer::reset_state();
        s_dec.reset();
        ESP_LOGI(TAG, "rest baseline stored");
        led(false);
      }
      continue;
    }

    dsp::mpf_compute(s_win[s_front], s_have_baseline ? s_baseline : nullptr, feat);
    const float* probs = infer::step(feat);
    ++s_stat.frames;
    uint32_t us = (uint32_t)(esp_timer_get_time() - t0);
    if (us > s_stat.infer_us_max) s_stat.infer_us_max = us;
    if (!probs) continue;
    int g = s_dec.update(probs);
    if (g > 0) xQueueSend(s_hid_q, &g, 0);
  }
}

// ------------------------------------------------------------------ HID output
static void hid_task(void*) {
  int g;
  for (;;) {
    if (xQueueReceive(s_hid_q, &g, portMAX_DELAY) != pdTRUE) continue;
    if (!usb_link::streaming()) printf("gesture: %s\n", g_class_names[g]);
    const HidAction a = GESTURE_MAP[g];
    led(true);
    switch (a.kind) {
      case HID_KEY: ble_hid_keyboard(0, (uint8_t)a.code); break;
      case HID_CONSUMER: ble_hid_consumer(a.code); break;
      case HID_MOUSE_BTN: ble_hid_mouse((uint8_t)a.code, 0, 0, 0); break;
      default: break;
    }
    vTaskDelay(pdMS_TO_TICKS(20));
    switch (a.kind) {
      case HID_KEY: ble_hid_keyboard(0, 0); break;
      case HID_CONSUMER: ble_hid_consumer(0); break;
      case HID_MOUSE_BTN: ble_hid_mouse(0, 0, 0, 0); break;
      default: break;
    }
    led(false);
  }
}

// ------------------------------------------------------------------ control
static adc_oneshot_unit_handle_t s_adc;
static adc_cali_handle_t s_cali;

static void battery_init() {
  adc_oneshot_unit_init_cfg_t ic = {};
  ic.unit_id = ADC_UNIT_1;
  adc_oneshot_new_unit(&ic, &s_adc);
  adc_oneshot_chan_cfg_t cc = {};
  cc.atten = ADC_ATTEN_DB_12;
  cc.bitwidth = ADC_BITWIDTH_DEFAULT;
  adc_oneshot_config_channel(s_adc, ADC_CHANNEL_0, &cc);       // GPIO1
  adc_cali_curve_fitting_config_t cal = {};
  cal.unit_id = ADC_UNIT_1;
  cal.chan = ADC_CHANNEL_0;
  cal.atten = ADC_ATTEN_DB_12;
  cal.bitwidth = ADC_BITWIDTH_DEFAULT;
  adc_cali_create_scheme_curve_fitting(&cal, &s_cali);
}

static int battery_mv() {
  int raw = 0, mv = 0;
  adc_oneshot_read(s_adc, ADC_CHANNEL_0, &raw);
  if (s_cali) adc_cali_raw_to_voltage(s_cali, raw, &mv);
  return mv * 2;                                               // 1M / 1M divider
}

static void print_status() {
  printf("samples %lu  bad %lu  missed %lu | frames %lu  dropped %lu  infer max %lu us | "
         "usb drop %lu  sd drop %lu | ble %s  baseline %s  vbat %d mV\n",
         (unsigned long)s_stat.samples, (unsigned long)s_stat.bad, (unsigned long)s_stat.missed,
         (unsigned long)s_stat.frames, (unsigned long)s_stat.frames_dropped,
         (unsigned long)s_stat.infer_us_max, (unsigned long)usb_link::dropped(),
         (unsigned long)sd_log::dropped(), ble_hid_connected() ? "connected" : "advertising",
         s_have_baseline ? "yes" : "NO (send C)", battery_mv());
  s_stat.infer_us_max = 0;
}

static void ctl_task(void*) {
  TickType_t last = xTaskGetTickCount();
  for (;;) {
    int c = usb_link::poll_command();
    switch (c) {
      case 'S': usb_link::set_streaming(true); break;
      case 'X': usb_link::set_streaming(false); break;
      case 'L': if (sd_log::active()) sd_log::stop(); else sd_log::start(); break;
      case 'C': led(true); s_calib_left = 100; break;       // 100 frames = 2 s
      case 'T': s_req_mode = ads::TEST_SIGNAL; break;
      case 'N': s_req_mode = ads::SHORTED; break;
      case 'R': s_req_mode = ads::NORMAL; break;
      case 'I': print_status(); break;
      default: break;
    }
    if (xTaskGetTickCount() - last > pdMS_TO_TICKS(10000)) {
      last = xTaskGetTickCount();
      int mv = battery_mv();
      int pct = (mv - 3300) * 100 / (4150 - 3300);
      ble_hid_set_battery((uint8_t)(pct < 0 ? 0 : pct > 100 ? 100 : pct));
      if (!usb_link::streaming()) print_status();
    }
    vTaskDelay(pdMS_TO_TICKS(20));
  }
}

extern "C" void app_main(void) {
  esp_err_t e = nvs_flash_init();
  if (e == ESP_ERR_NVS_NO_FREE_PAGES || e == ESP_ERR_NVS_NEW_VERSION_FOUND) {
    nvs_flash_erase();
    nvs_flash_init();
  }
  gpio_config_t lc = {};
  lc.pin_bit_mask = 1ULL << PIN_LED;
  lc.mode = GPIO_MODE_OUTPUT;
  gpio_config(&lc);
  led(false);

  usb_link::init();
  battery_init();
  nvs_handle_t h;
  if (nvs_open("omyo", NVS_READONLY, &h) == ESP_OK) {
    size_t n = sizeof(s_baseline);
    s_have_baseline = nvs_get_blob(h, "base", s_baseline, &n) == ESP_OK && n == sizeof(s_baseline);
    nvs_close(h);
  }
  s_hp.reset();
  s_framer.reset();
  s_dec.reset();
  dsp::mpf_init();
  s_hid_q = xQueueCreate(8, sizeof(int));
  ble_hid_init("openmyo16");
  sd_log::init();
  if (!infer::init()) ESP_LOGE(TAG, "model failed to load; streaming and logging still work");

  xTaskCreatePinnedToCore(hid_task, "hid", 4096, nullptr, 8, nullptr, 0);
  xTaskCreatePinnedToCore(ctl_task, "ctl", 4096, nullptr, 3, nullptr, 0);
  if (ads::init() != ESP_OK) {
    ESP_LOGE(TAG, "ADS1299 init failed; halting acquisition");
    for (;;) { led(true); vTaskDelay(pdMS_TO_TICKS(100)); led(false); vTaskDelay(pdMS_TO_TICKS(100)); }
  }
  xTaskCreatePinnedToCore(infer_task, "infer", 8192, nullptr, 10, &s_infer_task, 1);
  xTaskCreatePinnedToCore(acq_task, "acq", 4096, nullptr, configMAX_PRIORITIES - 2, &s_acq_task, 1);
}
