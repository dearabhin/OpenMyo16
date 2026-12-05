// Pin map: Seeed Studio XIAO ESP32-S3 on the openmyo16 capsule board.
#pragma once
// ADS1299 x2, daisy-chained, SPI2
#define PIN_ADS_SCLK   7   // D8
#define PIN_ADS_MISO   8   // D9   <- U1.DOUT (U2.DOUT feeds U1.DAISY_IN)
#define PIN_ADS_MOSI   9   // D10  -> DIN of both
#define PIN_ADS_CS     4   // D3   -> CS of both
#define PIN_ADS_DRDY   2   // D1   <- U1.DRDY
#define PIN_ADS_NRST   3   // D2   -> RESET + PWDN of both (low = powered down)
// microSD, SPI3 (separate bus so card write stalls can never delay the ADC read)
#define PIN_SD_SCK     5   // D4
#define PIN_SD_MOSI    6   // D5
#define PIN_SD_MISO    44  // D7
#define PIN_SD_CS      43  // D6
// misc
#define PIN_VBAT_ADC   1   // D0, ADC1_CH0, VBAT through a 1M/1M divider
#define PIN_LED        21  // XIAO user LED, active low
