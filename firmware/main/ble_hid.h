// BLE HID-over-GATT peripheral (keyboard + consumer control + mouse) on NimBLE.
#pragma once
#include <stdbool.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
void ble_hid_init(const char* device_name);
bool ble_hid_connected(void);
void ble_hid_keyboard(uint8_t modifiers, uint8_t keycode);   // keycode 0 = all released
void ble_hid_consumer(uint16_t usage);                       // usage 0 = released
void ble_hid_mouse(uint8_t buttons, int8_t dx, int8_t dy, int8_t wheel);
void ble_hid_set_battery(uint8_t percent);
#ifdef __cplusplus
}
#endif
