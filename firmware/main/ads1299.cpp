#include "ads1299.h"
#include <string.h>
#include "board.h"
#include "dsp_config.h"
#include "driver/gpio.h"
#include "driver/spi_master.h"
#include "esp_attr.h"
#include "esp_log.h"
#include "esp_rom_sys.h"

namespace ads {
namespace {
const char* TAG = "ads1299";
enum : uint8_t { CMD_WAKEUP = 0x02, CMD_RESET = 0x06, CMD_START = 0x08, CMD_STOP = 0x0A,
                 CMD_RDATAC = 0x10, CMD_SDATAC = 0x11, CMD_RREG = 0x20, CMD_WREG = 0x40 };
enum : uint8_t { REG_ID = 0x00, REG_CONFIG1 = 0x01, REG_CONFIG2 = 0x02, REG_CONFIG3 = 0x03,
                 REG_LOFF = 0x04, REG_CH1SET = 0x05, REG_BIAS_SENSP = 0x0D, REG_BIAS_SENSN = 0x0E,
                 REG_MISC1 = 0x15, REG_CONFIG4 = 0x17 };
constexpr int FRAME_BYTES = 2 * 27;      // per device: 24 status bits + 8 x 24 data bits

spi_device_handle_t s_cfg = nullptr;     // 1 MHz: leaves > 4 tCLK between command bytes
spi_device_handle_t s_data = nullptr;    // 4 MHz: 432 bits in 108 us
TaskHandle_t s_task = nullptr;
bool s_streaming = false;
DRAM_ATTR uint8_t s_zero[FRAME_BYTES] = {0};
DRAM_ATTR uint8_t s_rx[FRAME_BYTES];

inline void cs(int level) { gpio_set_level((gpio_num_t)PIN_ADS_CS, level); }

void xfer(spi_device_handle_t dev, const uint8_t* tx, uint8_t* rx, int n) {
  spi_transaction_t t = {};
  t.length = n * 8;
  t.tx_buffer = tx;
  t.rx_buffer = rx;
  cs(0);
  spi_device_polling_transmit(dev, &t);
  cs(1);
}

void cmd(uint8_t c) {
  xfer(s_cfg, &c, nullptr, 1);
  esp_rom_delay_us(20);
}

void wreg(uint8_t addr, const uint8_t* v, int n) {
  uint8_t tx[2 + 12];
  tx[0] = CMD_WREG | addr;
  tx[1] = (uint8_t)(n - 1);
  memcpy(tx + 2, v, n);
  xfer(s_cfg, tx, nullptr, 2 + n);
  esp_rom_delay_us(20);
}
void wreg1(uint8_t addr, uint8_t v) { wreg(addr, &v, 1); }

// In a daisy chain only device 1 (U1) can be read back.
uint8_t rreg(uint8_t addr) {
  uint8_t tx[3] = {(uint8_t)(CMD_RREG | addr), 0, 0}, rx[3] = {0};
  xfer(s_cfg, tx, rx, 3);
  return rx[2];
}

void IRAM_ATTR drdy_isr(void*) {
  BaseType_t hp = pdFALSE;
  if (s_task) vTaskNotifyGiveFromISR(s_task, &hp);
  if (hp) portYIELD_FROM_ISR();
}
}  // namespace

esp_err_t init() {
  gpio_config_t out = {};
  out.pin_bit_mask = (1ULL << PIN_ADS_CS) | (1ULL << PIN_ADS_NRST);
  out.mode = GPIO_MODE_OUTPUT;
  gpio_config(&out);
  cs(1);
  gpio_config_t in = {};
  in.pin_bit_mask = 1ULL << PIN_ADS_DRDY;
  in.mode = GPIO_MODE_INPUT;
  in.pull_up_en = GPIO_PULLUP_ENABLE;
  in.intr_type = GPIO_INTR_NEGEDGE;
  gpio_config(&in);

  spi_bus_config_t bus = {};
  bus.sclk_io_num = PIN_ADS_SCLK;
  bus.mosi_io_num = PIN_ADS_MOSI;
  bus.miso_io_num = PIN_ADS_MISO;
  bus.quadwp_io_num = -1;
  bus.quadhd_io_num = -1;
  bus.max_transfer_sz = 64;
  esp_err_t e = spi_bus_initialize(SPI2_HOST, &bus, SPI_DMA_DISABLED);   // <= 64 bytes, no DMA needed
  if (e != ESP_OK) return e;
  spi_device_interface_config_t dc = {};
  dc.mode = 1;                       // CPOL = 0, CPHA = 1
  dc.spics_io_num = -1;              // CS is driven by hand so it frames multi-byte commands
  dc.queue_size = 1;
  dc.clock_speed_hz = 1000000;
  if ((e = spi_bus_add_device(SPI2_HOST, &dc, &s_cfg)) != ESP_OK) return e;
  dc.clock_speed_hz = 4000000;
  if ((e = spi_bus_add_device(SPI2_HOST, &dc, &s_data)) != ESP_OK) return e;

  // RESET and PWDN are tied together: low = power down, high = run.
  gpio_set_level((gpio_num_t)PIN_ADS_NRST, 0);
  vTaskDelay(pdMS_TO_TICKS(20));
  gpio_set_level((gpio_num_t)PIN_ADS_NRST, 1);
  vTaskDelay(pdMS_TO_TICKS(250));    // tPOR = 2^18 tCLK = 128 ms, plus margin
  cmd(CMD_RESET);
  vTaskDelay(pdMS_TO_TICKS(2));
  cmd(CMD_SDATAC);

  // Both devices receive identical register writes (shared DIN and CS).
  wreg1(REG_CONFIG3, 0xEC);          // internal 4.5 V reference on, internal BIASREF, bias buffer on
  vTaskDelay(pdMS_TO_TICKS(200));    // reference settling
  wreg1(REG_CONFIG1, 0x93);          // daisy-chain mode, external clock, 2000 SPS
  wreg1(REG_CONFIG2, 0xC0);          // test signal off
  wreg1(REG_LOFF, 0x00);
  uint8_t ch[8];
  memset(ch, 0x60, sizeof(ch));      // gain 24, normal electrode input
  wreg(REG_CH1SET, ch, 8);
  wreg1(REG_BIAS_SENSP, 0xFF);       // bias (driven right leg) derived from all inputs
  wreg1(REG_BIAS_SENSN, 0xFF);
  wreg1(REG_MISC1, 0x00);
  wreg1(REG_CONFIG4, 0x00);

  uint8_t id = rreg(REG_ID), c1 = rreg(REG_CONFIG1), c3 = rreg(REG_CONFIG3);
  ESP_LOGI(TAG, "U1 ID=0x%02X CONFIG1=0x%02X CONFIG3=0x%02X", id, c1, c3);
  if ((id & 0x1F) != 0x1E || c1 != 0x93 || (c3 & 0xFE) != 0xEC) {
    ESP_LOGE(TAG, "ADS1299 not responding as expected (check power, clock, SPI wiring)");
    return ESP_ERR_NOT_FOUND;
  }
  gpio_install_isr_service(0);
  return ESP_OK;
}

esp_err_t start(Mode mode, TaskHandle_t notify) {
  if (s_streaming) stop();
  uint8_t ch[8];
  // gain 24 with MUX = electrodes (0x60), test square wave (0x65) or shorted inputs (0x61)
  memset(ch, mode == TEST_SIGNAL ? 0x65 : mode == SHORTED ? 0x61 : 0x60, sizeof(ch));
  wreg1(REG_CONFIG2, mode == TEST_SIGNAL ? 0xD0 : 0xC0);
  wreg(REG_CH1SET, ch, 8);
  s_task = notify;
  gpio_isr_handler_add((gpio_num_t)PIN_ADS_DRDY, drdy_isr, nullptr);
  cmd(CMD_START);                    // START pins are tied low; both devices start on the same edge
  cmd(CMD_RDATAC);
  spi_device_acquire_bus(s_data, portMAX_DELAY);       // keeps polling transactions short
  s_streaming = true;
  return ESP_OK;
}

void stop() {
  if (!s_streaming) return;
  gpio_isr_handler_remove((gpio_num_t)PIN_ADS_DRDY);
  spi_device_release_bus(s_data);
  cmd(CMD_SDATAC);
  cmd(CMD_STOP);
  s_streaming = false;
}

bool IRAM_ATTR read_frame(int32_t* counts) {
  xfer(s_data, s_zero, s_rx, FRAME_BYTES);             // DIN must stay low in RDATAC mode
  // Each device sends 1100 + LOFF_STATP + LOFF_STATN + GPIO[7:4], then CH1..CH8 MSB first.
  if ((s_rx[0] & 0xF0) != 0xC0 || (s_rx[27] & 0xF0) != 0xC0) return false;
  for (int d = 0; d < 2; ++d) {
    const uint8_t* p = s_rx + d * 27 + 3;
    for (int c = 0; c < 8; ++c, p += 3) {
      int32_t v = ((int32_t)p[0] << 16) | ((int32_t)p[1] << 8) | p[2];
      counts[d * 8 + c] = (v ^ 0x800000) - 0x800000;   // sign-extend 24 -> 32 bit
    }
  }
  return true;
}
}  // namespace ads
