#include <driver/twai.h>
#include <DHT.h>

// ============================================================================
// PBL3 - Nhom 3: Node Cam bien CAN Full Option (Board 1 - ESP32-C3 100k)
//   Khop 100% kich ban & quy hoach CAN ID trong Bao cao Tien do:
//     - 0x020 (High)   : Bao chay / Khan cap (Nut Boot / Qua nhiet / Web Burst)
//     - 0x050 (High)   : Bao ve Qua dong / Ro-le
//     - 0x180 (Medium) : Rung dong & RPM Dong co
//     - 0x240 (Medium) : Nhiet do & Do am DHT11 THAT (GPIO 10)
//     - 0x510 (Low)    : Cam bien Anh sang A0 THAT (GPIO 0)
//     - 0x6A0 (Unreg)  : Khung chan doan noi bo (bi Gateway chan bang Whitelist)
//   Nhan lenh 0x700 tu Gateway qua CAN de kich hoat Burst tu Web Dashboard.
// ============================================================================

#define CAN_TX_PIN      GPIO_NUM_3
#define CAN_RX_PIN      GPIO_NUM_1
#define DHT_PIN         10
#define LIGHT_AO_PIN    0
#define BOOT_BTN_PIN    9

// Nguong anh sang co vung tre chong nhap nhay (Hysteresis)
const int THRESH_DARK   = 2650;
const int THRESH_BRIGHT = 2350;
const float TEMP_ALARM_C = 33.0f;

DHT dht(DHT_PIN, DHT11);

bool  canReady = false;
bool  dhtOk    = false;
uint8_t dhtFailStreak = 0;
bool  isDark   = false;
float lastTemp = 27.5f;
float lastHum  = 70.0f;
float emaLight = -1.0f;
uint16_t lastLightRaw = 1500;
uint8_t  lastBrightPct = 60;

unsigned long lastDhtSampleMs   = 0;
unsigned long lastLightSampleMs = 0;
unsigned long lastImmediateLdrMs = 0;
unsigned long lastTickUs        = 0;
unsigned long lastLogMs         = 0;
unsigned long burstUntilMs      = 0;

uint16_t seqMap[6] = {0};

// Bo tich luy pha (micro-giay) cho tung luong CAN -> chuan xac fps khong lech nhip
struct StreamAcc {
  uint16_t canId;
  uint32_t accUs;
};
StreamAcc streams[] = {
  {0x020, 0},
  {0x050, 0},
  {0x180, 0},
  {0x240, 0},
  {0x510, 0},
  {0x6A0, 0},
};

bool pushCanFrame(uint16_t canId, const uint8_t data[8]) {
  if (!canReady) return false;

  twai_status_info_t st;
  if (twai_get_status_info(&st) == ESP_OK) {
    if (st.state == TWAI_STATE_BUS_OFF) {
      twai_initiate_recovery();
      return false;
    }
    if (st.state == TWAI_STATE_RECOVERING) {
      return false;
    }
    if (st.state == TWAI_STATE_STOPPED) {
      twai_start();
    }
  }

  twai_message_t tx = {};
  tx.identifier = canId & 0x7FF;
  tx.extd = 0;
  tx.rtr  = 0;
  tx.data_length_code = 8;
  memcpy(tx.data, data, 8);
  return (twai_transmit(&tx, 0) == ESP_OK);
}

void emitStreamFrame(int idx, uint8_t alarmSrc) {
  uint16_t id = streams[idx].canId;
  uint16_t s = seqMap[idx]++;
  uint8_t p[8] = {0};

  uint8_t tInt = (uint8_t)constrain((int)lastTemp, 0, 99);
  uint8_t tDec = (uint8_t)constrain((int)roundf((lastTemp - tInt) * 10.0f), 0, 9);
  uint8_t hInt = (uint8_t)constrain((int)roundf(lastHum), 0, 100);

  if (id == 0x020) {
    p[0] = alarmSrc; // 1=Nut Boot, 2=Qua nhiet DHT11, 3=Web Burst
    p[1] = tInt;
    p[2] = hInt;
    p[3] = lastBrightPct;
    p[4] = (s >> 8) & 0xFF;
    p[5] = s & 0xFF;
    p[6] = 0xDE;
    p[7] = 0xAD;
  } else if (id == 0x050) {
    uint16_t currentMa = (alarmSrc > 0) ? 920 : 410 + (s % 35);
    p[0] = (currentMa >> 8) & 0xFF;
    p[1] = currentMa & 0xFF;
    p[2] = (alarmSrc > 0) ? 0 : 1; // 1=OK, 0=Overload
    p[3] = 0;
    p[4] = (s >> 8) & 0xFF;
    p[5] = s & 0xFF;
  } else if (id == 0x180) {
    uint16_t rpm = (alarmSrc > 0) ? 2850 : 1450 + (s % 60);
    p[0] = (rpm >> 8) & 0xFF;
    p[1] = rpm & 0xFF;
    p[2] = 12 + (s % 5); // Rung (0.1 mm/s)
    p[4] = (s >> 8) & 0xFF;
    p[5] = s & 0xFF;
  } else if (id == 0x240) {
    p[0] = tInt;
    p[1] = tDec;
    p[2] = hInt;
    p[3] = dhtOk ? 1 : 0;
    p[4] = (s >> 8) & 0xFF;
    p[5] = s & 0xFF;
  } else if (id == 0x510) {
    p[0] = lastBrightPct;
    p[1] = isDark ? 1 : 0;
    p[2] = (lastLightRaw >> 8) & 0xFF;
    p[3] = lastLightRaw & 0xFF;
    p[4] = (s >> 8) & 0xFF;
    p[5] = s & 0xFF;
  } else if (id == 0x6A0) {
    // Khung chan doan noi bo (Unregistered -> Gateway se loc bo)
    p[0] = 0x6A;
    p[1] = 0x00;
    p[2] = (s >> 8) & 0xFF;
    p[3] = s & 0xFF;
    p[4] = 0xFF;
  }

  pushCanFrame(id, p);
}

void setup() {
  Serial.begin(115200);
  delay(600);
  Serial.println("\n=== [BOARD 1 - NODE CAN PBL3 FULL] KHOI DONG ===");

  pinMode(BOOT_BTN_PIN, INPUT_PULLUP);
  analogReadResolution(12);
  dht.begin();

  twai_general_config_t g_cfg = TWAI_GENERAL_CONFIG_DEFAULT(CAN_TX_PIN, CAN_RX_PIN, TWAI_MODE_NORMAL);
  g_cfg.tx_queue_len = 32;
  g_cfg.rx_queue_len = 16;
  twai_timing_config_t  t_cfg = TWAI_TIMING_CONFIG_500KBITS();
  twai_filter_config_t  f_cfg = TWAI_FILTER_CONFIG_ACCEPT_ALL();

  if (twai_driver_install(&g_cfg, &t_cfg, &f_cfg) == ESP_OK && twai_start() == ESP_OK) {
    canReady = true;
    Serial.println("[NODE] CAN TWAI 500 kbps SAN SANG (6 luong ID: 0x020..0x6A0)");
  } else {
    Serial.println("[NODE] LOI KHOI TAO TWAI!");
  }

  lastTickUs = micros();
}

void loop() {
  unsigned long nowMs = millis();
  unsigned long nowUs = micros();

  // Tu dong phuc hoi TWAI Bus-Off neu day CAN chap chon hoac Gateway reset
  static unsigned long lastTwaiCheckMs = 0;
  if (canReady && (nowMs - lastTwaiCheckMs >= 200)) {
    lastTwaiCheckMs = nowMs;
    twai_status_info_t st = {};
    if (twai_get_status_info(&st) == ESP_OK) {
      if (st.state == TWAI_STATE_BUS_OFF) {
        twai_initiate_recovery();
      } else if (st.state == TWAI_STATE_STOPPED) {
        twai_start();
      }
    }
  }

  // 0. Nhan lenh dieu khien tu Gateway qua CAN (ID 0x700: kich hoat Burst tu Web)
  twai_message_t rx;
  while (canReady && twai_receive(&rx, 0) == ESP_OK) {
    if (rx.identifier == 0x700 && rx.data_length_code >= 2 && rx.data[0] == 1) {
      uint16_t durMs = (uint16_t)rx.data[1] * 100U;
      if (durMs < 800) durMs = 2000;
      burstUntilMs = nowMs + durMs;
      Serial.printf("[NODE <- CAN 0x700] Kich hoat BAO CANH BAO (%u ms)\n", durMs);
    }
  }

  // 1. Doc cam bien DHT11 that moi 1050 ms (force=true de vuot gioi han 2000ms mac dinh cua thu vien DHT)
  bool dhtChanged = false;
  if (nowMs - lastDhtSampleMs >= 1050) {
    lastDhtSampleMs = nowMs;
    float t = dht.readTemperature(false, true);
    float h = dht.readHumidity(false);
    if (!(isnan(t) || isnan(h))) {
      dhtOk = true;
      dhtFailStreak = 0;
      if (fabsf(t - lastTemp) >= 0.1f || fabsf(h - lastHum) >= 0.5f) {
        dhtChanged = true;
      }
      lastTemp = t;
      lastHum  = h;
    } else if (dhtFailStreak < 3) {
      dhtFailStreak++;
      if (dhtFailStreak >= 3) dhtOk = false;
    }
  }

  // 2. Doc cam bien anh sang A0 moi 20 ms (phan ung tuc thi khi che tay / chieu den)
  bool ldrChanged = false;
  if (nowMs - lastLightSampleMs >= 20) {
    lastLightSampleMs = nowMs;
    int raw = analogRead(LIGHT_AO_PIN);
    if (emaLight < 0.0f) emaLight = (float)raw;
    else emaLight = 0.7f * (float)raw + 0.3f * emaLight;
    int smoothRaw = constrain((int)roundf(emaLight), 0, 4095);
    bool prevDark = isDark;
    uint8_t prevBright = lastBrightPct;

    lastLightRaw = (uint16_t)smoothRaw;
    if (smoothRaw > THRESH_DARK) {
      isDark = true;
    } else if (smoothRaw < THRESH_BRIGHT) {
      isDark = false;
    }
    lastBrightPct = (uint8_t)constrain(map(smoothRaw, 4095, 0, 0, 100), 0, 100);
    if (isDark != prevDark || abs((int)lastBrightPct - (int)prevBright) >= 2) {
      ldrChanged = true;
    }
  }

  // 3. Kiem tra dieu kien Khan cap / Burst (Nut Boot, Qua nhiet DHT11, hoac Web Burst)
  bool btnPressed = (digitalRead(BOOT_BTN_PIN) == LOW);
  bool overTemp   = (dhtOk && lastTemp >= TEMP_ALARM_C);
  if (btnPressed) {
    burstUntilMs = max(burstUntilMs, nowMs + 900UL);
  }
  bool inBurst = overTemp || (nowMs < burstUntilMs);
  uint8_t alarmSrc = btnPressed ? 1 : (overTemp ? 2 : (inBurst ? 3 : 0));

  // Gui ngay lap tuc khung CAN khi cam bien thay doi gia tri de Gateway & LED phan ung < 25ms
  if (dhtChanged) emitStreamFrame(3, alarmSrc);
  if (ldrChanged && (nowMs - lastImmediateLdrMs >= 25)) {
    lastImmediateLdrMs = nowMs;
    emitStreamFrame(4, alarmSrc);
  }

  // 4. Phat cac luong CAN theo dung tan so Slide 12:
  // Chi phat cam bien that: 0x020 (khi co su co), 0x240 (DHT11 5fps), 0x510 (Anh sang A0 10fps)
  const uint16_t ratesNormal[6] = {0,   0,  0,  5, 10,  0};
  const uint16_t ratesBurst[6]  = {150, 0,  0, 20, 15,  0};
  const uint16_t* activeRates   = inBurst ? ratesBurst : ratesNormal;

  uint32_t dtUs = (uint32_t)(nowUs - lastTickUs);
  if (dtUs > 50000UL) dtUs = 50000UL;
  lastTickUs = nowUs;

  for (int i = 0; i < 6; i++) {
    uint16_t fps = activeRates[i];
    if (fps == 0) continue;
    streams[i].accUs += fps * dtUs;
    // Gioi han toi da 2 khung/luong moi vong lap de khong nghen bus dot ngot
    int sent = 0;
    while (streams[i].accUs >= 1000000UL && sent < 2) {
      streams[i].accUs -= 1000000UL;
      emitStreamFrame(i, alarmSrc);
      sent++;
    }
    if (streams[i].accUs >= 2000000UL) {
      streams[i].accUs = 1000000UL;
    }
  }

  // 5. In trang thai gon ra Serial moi 1000 ms
  if (nowMs - lastLogMs >= 1000) {
    lastLogMs = nowMs;
    twai_status_info_t st = {};
    int cSt = (canReady && twai_get_status_info(&st) == ESP_OK) ? (int)st.state : -1;
    Serial.printf("[NODE] %s | DHT=%.1fC/%.0f%%(%s) | Sang=%u%%(raw=%u,%s) | CAN(st=%d,e=%lu/%lu)\n",
                  inBurst ? "BURST-225FPS" : "BINH-THUONG ",
                  lastTemp, lastHum, dhtOk ? "OK" : "ERR",
                  lastBrightPct, lastLightRaw, isDark ? "TOI->LED" : "SANG",
                  cSt, (unsigned long)st.tx_error_counter, (unsigned long)st.rx_error_counter);
  }

  delay(1);
}
