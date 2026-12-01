#include <driver/twai.h>
#include <DHT.h>

// ============================================================================
// PBL3 - Nhom 3: Node Cam bien CAN (Board 1 - ESP32-C3 100k, day pin ben TRAI)
//   - GPIO 3  -> SN65HVD230 CTX
//   - GPIO 1  -> SN65HVD230 CRX
//   - GPIO 10 -> DHT11 DATA
//   - GPIO 0  -> Cam bien anh sang A0 (bo trong D0)
//   - GPIO 9  -> Nut Boot co san (nhan giu de gui canh bao khan cap 0x020)
// ============================================================================

#define CAN_TX_PIN      GPIO_NUM_3
#define CAN_RX_PIN      GPIO_NUM_1
#define DHT_PIN         10
#define LIGHT_AO_PIN    0
#define BOOT_BTN_PIN    9

// Nguong co vung tre chong nhap nhay (Hysteresis): >2200 Bat den, <1800 Tat den
const int THRESH_DARK   = 2200;
const int THRESH_BRIGHT = 1800;
#define TEMP_ALARM_C    33.0f  // Nguong qua nhiet tu dong bat bao dong

DHT dht(DHT_PIN, DHT11);

unsigned long lastDhtMs   = 0;
unsigned long lastLightMs = 0;
unsigned long lastAlarmMs = 0;
float lastTemp = 25.0f;
float lastHum  = 60.0f;
bool  dhtOk    = false;
bool  canReady = false;
bool  isDark   = false;
uint8_t seq    = 0;

bool sendCanFrame(uint16_t id, uint8_t d0, uint8_t d1, uint8_t d2, uint8_t d3, const char** statusMsg) {
  if (!canReady) {
    *statusMsg = "TWAI_NOT_INIT";
    return false;
  }

  twai_status_info_t st;
  if (twai_get_status_info(&st) == ESP_OK) {
    if (st.state == TWAI_STATE_BUS_OFF) {
      twai_initiate_recovery();
      *statusMsg = "BUS_OFF_RECOVERING";
      return false;
    }
    if (st.state == TWAI_STATE_RECOVERING) {
      *statusMsg = "RECOVERING";
      return false;
    }
    if (st.state == TWAI_STATE_STOPPED) {
      twai_start();
    }
  }

  twai_message_t tx = {};
  tx.identifier = id;
  tx.extd = 0;
  tx.rtr  = 0;
  tx.data_length_code = 4;
  tx.data[0] = d0;
  tx.data[1] = d1;
  tx.data[2] = d2;
  tx.data[3] = d3;

  esp_err_t res = twai_transmit(&tx, pdMS_TO_TICKS(20));
  if (res == ESP_OK) {
    *statusMsg = "OK";
    return true;
  } else if (res == ESP_ERR_TIMEOUT) {
    *statusMsg = "Cho Board 2 (chua co ACK)";
    return false;
  } else {
    *statusMsg = esp_err_to_name(res);
    return false;
  }
}

void setup() {
  Serial.begin(115200);
  delay(600);
  Serial.println("\n=== [BOARD 1 - NODE CAN] KHOI DONG ===");

  pinMode(BOOT_BTN_PIN, INPUT_PULLUP);
  analogReadResolution(12);
  dht.begin();

  twai_general_config_t g_cfg = TWAI_GENERAL_CONFIG_DEFAULT(CAN_TX_PIN, CAN_RX_PIN, TWAI_MODE_NORMAL);
  g_cfg.tx_queue_len = 8;
  twai_timing_config_t  t_cfg = TWAI_TIMING_CONFIG_500KBITS();
  twai_filter_config_t  f_cfg = TWAI_FILTER_CONFIG_ACCEPT_ALL();

  if (twai_driver_install(&g_cfg, &t_cfg, &f_cfg) == ESP_OK && twai_start() == ESP_OK) {
    canReady = true;
    Serial.println("[NODE] CAN TWAI 500 kbps SAN SANG (TX=GPIO3, RX=GPIO1)");
  } else {
    Serial.println("[NODE] LOI KHOI TAO TWAI!");
  }
}

void loop() {
  unsigned long now = millis();

  // 1. Doc DHT11 moi 1000 ms (Lop Medium - ID 0x240)
  if (now - lastDhtMs >= 1000) {
    lastDhtMs = now;
    float t = dht.readTemperature();
    float h = dht.readHumidity();
    dhtOk = !(isnan(t) || isnan(h));
    if (dhtOk) {
      lastTemp = t;
      lastHum  = h;
    }

    const char* canSt = "";
    sendCanFrame(0x240, (uint8_t)lastTemp, (uint8_t)lastHum, dhtOk ? 1 : 0, seq++, &canSt);
    Serial.printf("[NODE 0x240] DHT: %.1fC / %.0f%% (%s) | CAN: %s\n",
                  lastTemp, lastHum, dhtOk ? "OK" : "Chua doc duoc", canSt);
  }

  // 2. Doc cam bien anh sang A0 moi 300 ms (Lop Low - ID 0x510)
  if (now - lastLightMs >= 300) {
    lastLightMs = now;
    int raw = analogRead(LIGHT_AO_PIN); // 0..4095
    if (raw > THRESH_DARK) {
      isDark = true;
    } else if (raw < THRESH_BRIGHT) {
      isDark = false;
    }
    int brightPct = constrain(map(raw, 4095, 0, 0, 100), 0, 100);

    const char* canSt = "";
    sendCanFrame(0x510, (uint8_t)brightPct, isDark ? 1 : 0, (raw >> 8) & 0xFF, raw & 0xFF, &canSt);
    Serial.printf("[NODE 0x510] LightRaw=%4d (%3d%% %s) | CAN: %s\n",
                  raw, brightPct, isDark ? "TOI->LED ON" : "SANG", canSt);
  }

  // 3. Canh bao khan cap moi 150 ms khi giu Boot hoac qua nhiet (Lop High - ID 0x020)
  bool alarm = (digitalRead(BOOT_BTN_PIN) == LOW) || (dhtOk && lastTemp >= TEMP_ALARM_C);
  if (alarm && (now - lastAlarmMs >= 150)) {
    lastAlarmMs = now;
    const char* canSt = "";
    sendCanFrame(0x020, 1, (uint8_t)lastTemp, (uint8_t)lastHum, seq++, &canSt);
    Serial.printf("[NODE 0x020] >>> KHAN CAP! CAN: %s\n", canSt);
  }
}
