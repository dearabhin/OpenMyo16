// What each decoded gesture does over BLE HID. Edit freely; class order comes
// from python/emgband/config.py CLASSES.
#pragma once
#include <stdint.h>
enum HidKind : uint8_t { HID_NONE, HID_KEY, HID_CONSUMER, HID_MOUSE_BTN };
struct HidAction { HidKind kind; uint16_t code; };
static const HidAction GESTURE_MAP[] = {
    {HID_NONE, 0},            // rest
    {HID_MOUSE_BTN, 0x01},    // index_pinch  -> left click
    {HID_MOUSE_BTN, 0x02},    // middle_pinch -> right click
    {HID_CONSUMER, 0x00CD},   // thumb_tap    -> play / pause
    {HID_KEY, 0x50},          // swipe_left   -> left arrow
    {HID_KEY, 0x4F},          // swipe_right  -> right arrow
    {HID_KEY, 0x52},          // swipe_up     -> up arrow
    {HID_KEY, 0x51},          // swipe_down   -> down arrow
};
