#include "ble_hid.h"
#include <string.h>
#include "esp_log.h"
#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"

void ble_store_config_init(void);

static const char* TAG = "ble_hid";
enum { RID_KEYBOARD = 1, RID_CONSUMER = 2, RID_MOUSE = 3 };
enum { CTX_INFO = 10, CTX_MAP, CTX_CTRL, CTX_PROTO, CTX_BATT, CTX_PNP, CTX_MFG,
       CTX_REPORT = 20, CTX_REPREF = 30 };

static const uint8_t REPORT_MAP[] = {
    // keyboard: 1 modifier byte, 1 reserved, 6 key slots
    0x05, 0x01, 0x09, 0x06, 0xA1, 0x01, 0x85, RID_KEYBOARD,
    0x05, 0x07, 0x19, 0xE0, 0x29, 0xE7, 0x15, 0x00, 0x25, 0x01, 0x75, 0x01, 0x95, 0x08, 0x81, 0x02,
    0x95, 0x01, 0x75, 0x08, 0x81, 0x01,
    0x95, 0x06, 0x75, 0x08, 0x15, 0x00, 0x25, 0x65, 0x05, 0x07, 0x19, 0x00, 0x29, 0x65, 0x81, 0x00,
    0xC0,
    // consumer control: one 16-bit usage
    0x05, 0x0C, 0x09, 0x01, 0xA1, 0x01, 0x85, RID_CONSUMER,
    0x15, 0x00, 0x26, 0xFF, 0x03, 0x19, 0x00, 0x2A, 0xFF, 0x03, 0x75, 0x10, 0x95, 0x01, 0x81, 0x00,
    0xC0,
    // mouse: 3 buttons + 5 pad bits, then X, Y, wheel as int8
    0x05, 0x01, 0x09, 0x02, 0xA1, 0x01, 0x85, RID_MOUSE, 0x09, 0x01, 0xA1, 0x00,
    0x05, 0x09, 0x19, 0x01, 0x29, 0x03, 0x15, 0x00, 0x25, 0x01, 0x95, 0x03, 0x75, 0x01, 0x81, 0x02,
    0x95, 0x01, 0x75, 0x05, 0x81, 0x01,
    0x05, 0x01, 0x09, 0x30, 0x09, 0x31, 0x09, 0x38, 0x15, 0x81, 0x25, 0x7F, 0x75, 0x08, 0x95, 0x03, 0x81, 0x06,
    0xC0, 0xC0,
};
static const uint8_t HID_INFO[] = {0x11, 0x01, 0x00, 0x02};            // HID 1.11, normally connectable
// PnP ID: vendor source 0x02 (USB-IF), VID 0x303A, PID 0x8200, version 1.0. Development values;
// use your own VID/PID for anything you distribute.
static const uint8_t PNP_ID[] = {0x02, 0x3A, 0x30, 0x00, 0x82, 0x00, 0x01};

static uint16_t s_conn = BLE_HS_CONN_HANDLE_NONE;
static uint8_t s_addr_type;
static uint8_t s_proto_mode = 1, s_battery = 100;
static uint16_t h_report[4], h_batt;
static uint8_t s_last[4][8];
static const uint8_t REPORT_LEN[4] = {0, 8, 2, 4};
static char s_name[24] = "openmyo16";

static int access_cb(uint16_t conn, uint16_t attr, struct ble_gatt_access_ctxt* c, void* arg) {
  int id = (int)(intptr_t)arg;
  if (c->op == BLE_GATT_ACCESS_OP_WRITE_CHR) {
    if (id == CTX_PROTO) ble_hs_mbuf_to_flat(c->om, &s_proto_mode, 1, NULL);
    return 0;                                                           // control point: nothing to do
  }
  const void* p = NULL;
  uint8_t ref[2];
  int n = 0;
  if (id == CTX_INFO) { p = HID_INFO; n = sizeof(HID_INFO); }
  else if (id == CTX_MAP) { p = REPORT_MAP; n = sizeof(REPORT_MAP); }
  else if (id == CTX_PROTO) { p = &s_proto_mode; n = 1; }
  else if (id == CTX_BATT) { p = &s_battery; n = 1; }
  else if (id == CTX_PNP) { p = PNP_ID; n = sizeof(PNP_ID); }
  else if (id == CTX_MFG) { p = "openmyo16"; n = 9; }
  else if (id >= CTX_REPREF) { ref[0] = (uint8_t)(id - CTX_REPREF); ref[1] = 0x01; p = ref; n = 2; }   // input report
  else if (id >= CTX_REPORT) { int r = id - CTX_REPORT; p = s_last[r]; n = REPORT_LEN[r]; }
  else return BLE_ATT_ERR_UNLIKELY;
  return os_mbuf_append(c->om, p, n) == 0 ? 0 : BLE_ATT_ERR_INSUFFICIENT_RES;
}

#define REPORT_CHR(rid)                                                                       \
  { .uuid = BLE_UUID16_DECLARE(0x2A4D), .access_cb = access_cb,                               \
    .arg = (void*)(intptr_t)(CTX_REPORT + rid), .val_handle = &h_report[rid],                 \
    .flags = BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_READ_ENC | BLE_GATT_CHR_F_NOTIFY,           \
    .descriptors = (struct ble_gatt_dsc_def[]){                                               \
        {.uuid = BLE_UUID16_DECLARE(0x2908), .att_flags = BLE_ATT_F_READ | BLE_ATT_F_READ_ENC, \
         .access_cb = access_cb, .arg = (void*)(intptr_t)(CTX_REPREF + rid)},                 \
        {0}} }

static const struct ble_gatt_svc_def SERVICES[] = {
    {.type = BLE_GATT_SVC_TYPE_PRIMARY, .uuid = BLE_UUID16_DECLARE(0x180A),
     .characteristics = (struct ble_gatt_chr_def[]){
         {.uuid = BLE_UUID16_DECLARE(0x2A50), .access_cb = access_cb, .arg = (void*)CTX_PNP, .flags = BLE_GATT_CHR_F_READ},
         {.uuid = BLE_UUID16_DECLARE(0x2A29), .access_cb = access_cb, .arg = (void*)CTX_MFG, .flags = BLE_GATT_CHR_F_READ},
         {0}}},
    {.type = BLE_GATT_SVC_TYPE_PRIMARY, .uuid = BLE_UUID16_DECLARE(0x180F),
     .characteristics = (struct ble_gatt_chr_def[]){
         {.uuid = BLE_UUID16_DECLARE(0x2A19), .access_cb = access_cb, .arg = (void*)CTX_BATT,
          .val_handle = &h_batt, .flags = BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_NOTIFY},
         {0}}},
    {.type = BLE_GATT_SVC_TYPE_PRIMARY, .uuid = BLE_UUID16_DECLARE(0x1812),
     .characteristics = (struct ble_gatt_chr_def[]){
         {.uuid = BLE_UUID16_DECLARE(0x2A4A), .access_cb = access_cb, .arg = (void*)CTX_INFO, .flags = BLE_GATT_CHR_F_READ},
         {.uuid = BLE_UUID16_DECLARE(0x2A4B), .access_cb = access_cb, .arg = (void*)CTX_MAP,
          .flags = BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_READ_ENC},
         {.uuid = BLE_UUID16_DECLARE(0x2A4C), .access_cb = access_cb, .arg = (void*)CTX_CTRL, .flags = BLE_GATT_CHR_F_WRITE_NO_RSP},
         {.uuid = BLE_UUID16_DECLARE(0x2A4E), .access_cb = access_cb, .arg = (void*)CTX_PROTO,
          .flags = BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_WRITE_NO_RSP},
         REPORT_CHR(RID_KEYBOARD), REPORT_CHR(RID_CONSUMER), REPORT_CHR(RID_MOUSE),
         {0}}},
    {0},
};

static int gap_event(struct ble_gap_event* ev, void* arg);

static void advertise(void) {
  struct ble_hs_adv_fields f = {0};
  f.flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP;
  f.appearance = 0x03C0;                                                // generic HID
  f.appearance_is_present = 1;
  f.name = (uint8_t*)s_name;
  f.name_len = (uint8_t)strlen(s_name);
  f.name_is_complete = 1;
  f.uuids16 = (ble_uuid16_t[]){BLE_UUID16_INIT(0x1812)};
  f.num_uuids16 = 1;
  f.uuids16_is_complete = 1;
  ble_gap_adv_set_fields(&f);
  struct ble_gap_adv_params p = {0};
  p.conn_mode = BLE_GAP_CONN_MODE_UND;
  p.disc_mode = BLE_GAP_DISC_MODE_GEN;
  int rc = ble_gap_adv_start(s_addr_type, NULL, BLE_HS_FOREVER, &p, gap_event, NULL);
  if (rc && rc != BLE_HS_EALREADY) ESP_LOGW(TAG, "adv start rc=%d", rc);
}

static int gap_event(struct ble_gap_event* ev, void* arg) {
  switch (ev->type) {
    case BLE_GAP_EVENT_CONNECT:
      if (ev->connect.status == 0) {
        s_conn = ev->connect.conn_handle;
        ble_gap_security_initiate(s_conn);                              // bond, then encrypt
        // 7.5 to 15 ms connection interval keeps HID latency low
        struct ble_gap_upd_params up = {.itvl_min = 6, .itvl_max = 12, .latency = 0, .supervision_timeout = 200};
        ble_gap_update_params(s_conn, &up);
        ESP_LOGI(TAG, "connected");
      } else {
        advertise();
      }
      break;
    case BLE_GAP_EVENT_DISCONNECT:
      s_conn = BLE_HS_CONN_HANDLE_NONE;
      ESP_LOGI(TAG, "disconnected (reason %d)", ev->disconnect.reason);
      advertise();
      break;
    case BLE_GAP_EVENT_ADV_COMPLETE:
      advertise();
      break;
    case BLE_GAP_EVENT_REPEAT_PAIRING: {                                // host forgot us: drop the stale bond
      struct ble_gap_conn_desc d;
      if (ble_gap_conn_find(ev->repeat_pairing.conn_handle, &d) == 0) ble_store_util_delete_peer(&d.peer_id_addr);
      return BLE_GAP_REPEAT_PAIRING_RETRY;
    }
    default:
      break;
  }
  return 0;
}

static void on_sync(void) {
  ble_hs_util_ensure_addr(0);
  ble_hs_id_infer_auto(0, &s_addr_type);
  advertise();
}

static void host_task(void* arg) {
  nimble_port_run();
  nimble_port_freertos_deinit();
}

void ble_hid_init(const char* name) {
  if (name) strlcpy(s_name, name, sizeof(s_name));
  if (nimble_port_init() != ESP_OK) { ESP_LOGE(TAG, "nimble init failed"); return; }
  ble_hs_cfg.sync_cb = on_sync;
  ble_hs_cfg.store_status_cb = ble_store_util_status_rr;
  ble_hs_cfg.sm_io_cap = BLE_HS_IO_NO_INPUT_OUTPUT;                     // "just works" pairing
  ble_hs_cfg.sm_bonding = 1;
  ble_hs_cfg.sm_sc = 1;
  ble_hs_cfg.sm_our_key_dist = BLE_SM_PAIR_KEY_DIST_ENC | BLE_SM_PAIR_KEY_DIST_ID;
  ble_hs_cfg.sm_their_key_dist = BLE_SM_PAIR_KEY_DIST_ENC | BLE_SM_PAIR_KEY_DIST_ID;
  ble_svc_gap_init();
  ble_svc_gatt_init();
  ble_svc_gap_device_name_set(s_name);
  ble_svc_gap_device_appearance_set(0x03C0);
  ble_gatts_count_cfg(SERVICES);
  ble_gatts_add_svcs(SERVICES);
  ble_store_config_init();
  nimble_port_freertos_init(host_task);
}

bool ble_hid_connected(void) { return s_conn != BLE_HS_CONN_HANDLE_NONE; }

static void send(int rid, const uint8_t* data) {
  memcpy(s_last[rid], data, REPORT_LEN[rid]);
  if (s_conn == BLE_HS_CONN_HANDLE_NONE) return;
  struct os_mbuf* om = ble_hs_mbuf_from_flat(data, REPORT_LEN[rid]);
  if (om) ble_gatts_notify_custom(s_conn, h_report[rid], om);
}

void ble_hid_keyboard(uint8_t mods, uint8_t key) {
  uint8_t r[8] = {mods, 0, key, 0, 0, 0, 0, 0};
  send(RID_KEYBOARD, r);
}
void ble_hid_consumer(uint16_t usage) {
  uint8_t r[2] = {(uint8_t)usage, (uint8_t)(usage >> 8)};
  send(RID_CONSUMER, r);
}
void ble_hid_mouse(uint8_t buttons, int8_t dx, int8_t dy, int8_t wheel) {
  uint8_t r[4] = {buttons, (uint8_t)dx, (uint8_t)dy, (uint8_t)wheel};
  send(RID_MOUSE, r);
}
void ble_hid_set_battery(uint8_t pct) {
  if (pct == s_battery) return;
  s_battery = pct;
  if (s_conn != BLE_HS_CONN_HANDLE_NONE) ble_gatts_chr_updated(h_batt);
}
