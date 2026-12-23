#include <driver/twai.h>
#include <WiFi.h>
#include <WiFiUdp.h>
#include <esp_cpu.h>
#include <esp_wifi.h>
#include <Preferences.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <LiquidCrystal_I2C.h>

// ============================================================================
// PBL3 - Nhom 3: Smart CAN-Wi-Fi Edge Gateway Full Option (Board 2 - DevKitM-1)
//   Khop 100% kien truc 3 tang & thuat toan Bao cao PBL3:
//     1. ID Whitelist Filtering (nhan 0x020,0x050,0x180,0x240,0x510; chan 0x6A0)
//     2. 3 Hang doi QoS (256 x 3) & FIFO (768)
//     3. Bo lap lich 5.0ms: FIFO / SPQ / AAPQ (Pbase+alpha*w, Guard=7.5ms) / AAPQ_BATCH
//     4. Opportunistic Micro-Batching (K <= 3) + Dong goi "CN" + CRC-16-CCITT (0x1021)
//     5. Wi-Fi UDP + Selective Retry lop High + RTT/2 do tre thuc + OLED/Coi/LED
// ============================================================================

#define CAN_TX_PIN  GPIO_NUM_3
#define CAN_RX_PIN  GPIO_NUM_1
#define BUZZER_PIN  10
#define LED_PIN     6
#define I2C_SDA_PIN 4
#define I2C_SCL_PIN 5
#define BOOT_BTN_PIN 9

unsigned long burstUntilMs = 0;
unsigned long lastCan020Ms = 0;
bool          benchBaselineActive = false;
uint32_t      stormRng = 2026UL;

// Cau hinh Wi-Fi mac dinh (co the doi qua Serial: WIFI TenWifi|MatKhau)
#define DEFAULT_WIFI_SSID  "NHA TRO CAM NANG DUONG"
#define DEFAULT_WIFI_PASS  ""
#define DEFAULT_SERVER_IP  "192.168.1.200"
#define UDP_PORT           19555

// Tham so thuat toan AAPQ (khop Slide 12 & Bao cao PBL3)
static const int64_t TX_SLOT_US        = 5000LL;  // 5.0 ms (200 khe/giay - Nut co chai C=200 pps)
static const float   GUARD_DEADLINE_MS = 7.5f;    // Deadline Guard 7.5 ms (khop Slide 12, P95 < 15ms, 0 vuot 25ms)
static const float   P_BASE[3]         = {120.0f, 55.0f, 15.0f};
static const float   ALPHA_RATE[3]     = {5.0f,   1.50f, 2.00f}; // Low=2.0, Med=1.5 chong doi triet de
static const int     MAX_BATCH_K       = 3;

enum PolicyMode : uint8_t {
  POL_FIFO = 0,
  POL_SPQ  = 1,
  POL_AAPQ = 2,
  POL_AAPQ_BATCH = 3,
  POL_RL_AAPQ = 4
};

static const char* POLICY_NAMES[5] = {"FIFO", "SPQ", "AAPQ", "AAPQ+Batch", "RL-AAPQ"};

// Bang policy 54 byte huan luyen tu Tabular Q-Learning (sim/train_rl_aapq.py)
// Co dinh Micro-Batching K_max=3; 6 hanh dong chi dieu chinh {alpha_scale_med_low, guard_deadline_ms}
static const uint8_t RL_ACT_K[6]     = {3, 3, 3, 3, 3, 3};
static const float   RL_ACT_ASC[6]   = {0.15f, 0.40f, 0.75f, 1.00f, 1.60f, 2.80f};
static const float   RL_ACT_GUARD[6] = {3.5f,  5.0f,  6.5f,  7.5f,  9.0f,  11.5f};
static const uint8_t RL_POLICY_LUT[54] = {
  0, 3, 3, 3, 2, 3, 1, 3, 3, 3, 0, 4, 3, 3, 3, 3, 0, 0,
  1, 3, 1, 3, 5, 3, 2, 3, 4, 3, 0, 0, 3, 3, 3, 3, 0, 0,
  1, 3, 5, 0, 5, 0, 1, 5, 0, 2, 0, 1, 0, 4, 0, 0, 1, 2,
};

struct QueuedFrame {
  int64_t  bus_done_us;
  uint16_t can_id;
  uint8_t  priority;
  uint8_t  dlc;
  uint8_t  data[8];
};

template <size_t CAP>
struct FrameRing {
  QueuedFrame buf[CAP];
  size_t head = 0;
  size_t tail = 0;
  size_t cnt  = 0;

  bool empty() const { return cnt == 0; }
  bool full()  const { return cnt == CAP; }
  size_t size() const { return cnt; }
  void clear() { head = tail = cnt = 0; }

  const QueuedFrame& front() const { return buf[head]; }

  bool pushDropOldest(const QueuedFrame& f, uint32_t& dropCounter) {
    bool dropped = false;
    if (cnt == CAP) {
      head = (head + 1) % CAP;
      cnt--;
      dropCounter++;
      dropped = true;
    }
    buf[tail] = f;
    tail = (tail + 1) % CAP;
    cnt++;
    return !dropped;
  }

  QueuedFrame pop() {
    QueuedFrame f = buf[head];
    head = (head + 1) % CAP;
    cnt--;
    return f;
  }
};

FrameRing<256> qPrio[3];
FrameRing<768> qFifo;

uint8_t  currentPolicy    = POL_AAPQ_BATCH;
uint32_t filteredOutCount = 0;
uint32_t agingPromotions  = 0;
uint32_t droppedTotal     = 0;
uint32_t udpSeqNum        = 0;
uint16_t retxCount        = 0;

// Thong ke cam bien thuc hien thi tren OLED
enum DisplayType { DISP_NONE = 0, DISP_OLED, DISP_LCD1602 };
DisplayType dispType = DISP_NONE;
Adafruit_SSD1306* oled = nullptr;
LiquidCrystal_I2C* lcd = nullptr;

bool     canReady     = false;
bool     hasData      = false;
bool     alarmActive  = false;
bool     buzzerPassive = true;  // true = Coi thu dong (tone 2500Hz), false = Active LOW
bool     ledOn        = false;
uint8_t  tempC        = 0;
uint8_t  tempDec      = 0;
uint8_t  humPct       = 0;
uint8_t  brightPct    = 0;
uint16_t lightRaw     = 1680;
uint32_t rxCount      = 0;

// Mang Wi-Fi & UDP
Preferences prefs;
WiFiUDP udp;
bool     udpReady          = false;
String wifiSsid = DEFAULT_WIFI_SSID;
String wifiPass = DEFAULT_WIFI_PASS;
IPAddress serverIp;
bool     serverLocked      = false;
float    wifiOneWayMs      = 2.1f;
uint8_t  lastBurstToken    = 0;
bool     nodeBurstObserved = false;

// Selective Retry cho lop High
// Up to four 5 ms slots can have outstanding High datagrams in 15 ms.
static constexpr uint8_t RETRY_CAP = 8;
struct PendingRetry {
  uint8_t packet[64];
  size_t len;
  uint32_t seq;
  int64_t sentUs;
};
PendingRetry pendingRetries[RETRY_CAP] = {};
static constexpr uint8_t RL_ACTION_SLOTS = 2;
uint8_t rlSlotsLeft = 0;
uint8_t rlAction = 0;

int64_t       nextSlotUs       = 0;
unsigned long lastAlarmMs      = 0;
unsigned long lastBurstSeenMs  = 0;
unsigned long lastDrawMs       = 0;
unsigned long lastWifiTryMs    = 0;
unsigned long lastBeaconMs     = 0;
unsigned long lastStatsMs      = 0;
unsigned long lastServerAckMs  = 0;
unsigned long lastSerialLogMs  = 0;
bool          dirtyDisplay     = true;
String        serialCmdBuf     = "";

// ============================================================================
// CRC-16-CCITT (0x1021) - Khop 100% voi Python can_gateway_engine.py
// ============================================================================
uint32_t nextStormRand() {
  uint32_t x = stormRng;
  x ^= x << 13;
  x ^= x >> 17;
  x ^= x << 5;
  stormRng = x ? x : 2026UL;
  return stormRng;
}

uint16_t crc16_ccitt(const uint8_t* data, size_t len) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < len; i++) {
    crc ^= ((uint16_t)data[i]) << 8;
    for (int b = 0; b < 8; b++) {
      if (crc & 0x8000) {
        crc = (uint16_t)((crc << 1) ^ 0x1021);
      } else {
        crc = (uint16_t)(crc << 1);
      }
    }
  }
  return crc;
}

inline void writeU16BE(uint8_t* p, uint16_t v) {
  p[0] = (uint8_t)((v >> 8) & 0xFF);
  p[1] = (uint8_t)(v & 0xFF);
}

inline void writeU32BE(uint8_t* p, uint32_t v) {
  p[0] = (uint8_t)((v >> 24) & 0xFF);
  p[1] = (uint8_t)((v >> 16) & 0xFF);
  p[2] = (uint8_t)((v >> 8)  & 0xFF);
  p[3] = (uint8_t)(v & 0xFF);
}

inline void writeU64BE(uint8_t* p, uint64_t v) {
  for (int i = 7; i >= 0; i--) {
    p[7 - i] = (uint8_t)((v >> (i * 8)) & 0xFF);
  }
}

inline uint16_t readU16BE(const uint8_t* p) {
  return ((uint16_t)p[0] << 8) | p[1];
}

inline uint32_t readU32BE(const uint8_t* p) {
  return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | p[3];
}

inline uint64_t readU64BE(const uint8_t* p) {
  uint64_t v = 0;
  for (int i = 0; i < 8; i++) v = (v << 8) | p[i];
  return v;
}

// Bang quy hoach Whitelist CAN ID (khop IOT_NODES_SPEC)
// Che do chi nhan cam bien THAT: 0x020 (Khan cap), 0x240 (DHT11), 0x510 (Anh sang A0)
// Cac node gia lap (0x050 Qua dong, 0x180 RPM dong co) bi Whitelist loc bo
int8_t whitelistPriority(uint16_t canId) {
  switch (canId) {
    case 0x020: return 0; // High: Bao chay / Khan cap (Nut Boot / Qua nhiet)
    // case 0x050: return 0; // Node 2 gia lap - DA TAT
    // case 0x180: return 1; // Node 3 gia lap - DA TAT
    case 0x240: return 1; // Medium: DHT11 Nhiet & Am that
    case 0x510: return 2; // Low: Anh sang A0 that & Den LED
    default:    return -1; // Chan bo boi Whitelist (0x050, 0x180, 0x6A0...)
  }
}

void switchPolicy(uint8_t newPol) {
  if (newPol > POL_RL_AAPQ || newPol == currentPolicy) return;
  qFifo.clear();
  for (int c = 0; c < 3; c++) qPrio[c].clear();
  for (auto& retry : pendingRetries) retry.len = 0;
  rlSlotsLeft = 0;
  currentPolicy = newPol;
  dirtyDisplay = true;
  lastDrawMs = 0;
  Serial.printf("[GATEWAY] Chuyen thuat toan sang: %s\n", POLICY_NAMES[currentPolicy]);
  drawDisplay(); // Ve lai OLED/LCD ngay tuc thi khi doi thuat toan
}

void enqueueFrame(const twai_message_t& rx, int64_t nowUs) {
  uint16_t cid = rx.identifier & 0x7FF;
  int8_t prio = whitelistPriority(cid);
  if (prio < 0) {
    filteredOutCount++;
    return;
  }

  QueuedFrame f;
  f.bus_done_us = nowUs;
  f.can_id      = cid;
  f.priority    = (uint8_t)prio;
  f.dlc         = rx.data_length_code > 8 ? 8 : rx.data_length_code;
  memset(f.data, 0, 8);
  memcpy(f.data, rx.data, f.dlc);

  if (currentPolicy == POL_FIFO) {
    qFifo.pushDropOldest(f, droppedTotal);
  } else {
    qPrio[prio].pushDropOldest(f, droppedTotal);
  }
}

void injectStressFrame(uint16_t cid, int8_t prio, int64_t nowUs) {
  QueuedFrame f;
  f.bus_done_us = nowUs;
  f.can_id      = cid;
  f.priority    = (uint8_t)prio;
  f.dlc         = 8;
  memset(f.data, 0, 8);
  if (cid == 0x020) {
    f.data[0] = 1; // Khan cap
    f.data[1] = tempC > 0 ? tempC : 28;
    f.data[2] = humPct > 0 ? humPct : 75;
    f.data[3] = brightPct;
  } else if (cid == 0x240) {
    f.data[0] = tempC > 0 ? tempC : 28;
    f.data[1] = tempDec;
    f.data[2] = humPct > 0 ? humPct : 75;
    f.data[3] = 1;
  } else if (cid == 0x510) {
    f.data[0] = brightPct;
    f.data[1] = ledOn ? 1 : 0;
    f.data[2] = (lightRaw >> 8) & 0xFF;
    f.data[3] = lightRaw & 0xFF;
  }
  if (currentPolicy == POL_FIFO) {
    qFifo.pushDropOldest(f, droppedTotal);
  } else {
    qPrio[prio].pushDropOldest(f, droppedTotal);
  }
}

bool popOneAapq(int64_t nowUs, QueuedFrame& out, float guardMs = GUARD_DEADLINE_MS, float alphaScale = 1.0f) {
  if (qPrio[0].empty() && qPrio[1].empty() && qPrio[2].empty()) return false;

  // Chot chan Deadline Guard: bao ve High < 25ms
  if (!qPrio[0].empty()) {
    float waitH = (float)(nowUs - qPrio[0].front().bus_done_us) / 1000.0f;
    if (waitH >= guardMs) {
      out = qPrio[0].pop();
      return true;
    }
  }

  int bestCls = -1;
  float bestScore = -1.0f;
  for (int c = 0; c < 3; c++) {
    if (!qPrio[c].empty()) {
      float waitMs = (float)(nowUs - qPrio[c].front().bus_done_us) / 1000.0f;
      if (waitMs < 0.0f) waitMs = 0.0f;
      float alpha = ALPHA_RATE[c] * ((c == 0) ? 1.0f : alphaScale);
      // Adaptive alpha khi hàng đợi dồn > 32 gói để giữ hàng đợi Low/Med dưới 1/3 dung lượng
      size_t qlen = qPrio[c].size();
      if (qlen > 32) {
        alpha *= (1.0f + (float)(qlen - 32) / 32.0f);
      }
      float score = P_BASE[c] + alpha * waitMs;
      if (score > bestScore) {
        bestScore = score;
        bestCls = c;
      }
    }
  }
  if (bestCls < 0) return false;
  if ((bestCls == 1 || bestCls == 2) && !qPrio[0].empty()) {
    agingPromotions++;
  }
  out = qPrio[bestCls].pop();
  return true;
}

static uint64_t rlInferCyclesSum = 0;
static uint32_t rlInferCalls = 0;
static inline uint32_t readCpuCycles() {
  return (uint32_t)esp_cpu_get_cycle_count();
}

uint8_t rlSelectAction(int64_t nowUs) {
  size_t qh = qPrio[0].size(), qm = qPrio[1].size(), ql = qPrio[2].size();
  float wh = (qh > 0) ? (float)(nowUs - qPrio[0].front().bus_done_us) / 1000.0f : 0.0f;
  float wl = (ql > 0) ? (float)(nowUs - qPrio[2].front().bus_done_us) / 1000.0f : 0.0f;
  uint8_t bh = (qh == 0) ? 0 : ((qh >= 6 || wh >= 8.0f) ? 2 : 1);
  uint8_t bm = (qm < 4) ? 0 : ((qm >= 20) ? 2 : 1);
  uint8_t bl = (ql < 4) ? 0 : ((ql >= 20 || wl >= 120.0f) ? 2 : 1);
  uint8_t bp = ((qh + qm + ql >= 32) || (wh >= 14.0f) || (wifiOneWayMs * 2.0f >= 8.0f)) ? 1 : 0;
  uint8_t idx = (uint8_t)(((bh * 3 + bm) * 3 + bl) * 2 + bp);
  return RL_POLICY_LUT[idx < 54 ? idx : 0];
}

int dequeueBatch(int64_t nowUs, QueuedFrame outBatch[MAX_BATCH_K]) {
  if (currentPolicy == POL_FIFO) {
    if (qFifo.empty()) return 0;
    outBatch[0] = qFifo.pop();
    return 1;
  }
  if (currentPolicy == POL_SPQ) {
    for (int c = 0; c < 3; c++) {
      if (!qPrio[c].empty()) {
        outBatch[0] = qPrio[c].pop();
        return 1;
      }
    }
    return 0;
  }

  int maxK = (currentPolicy == POL_AAPQ_BATCH) ? MAX_BATCH_K : 1;
  float guardMs = GUARD_DEADLINE_MS;
  float alphaScale = 1.0f;
  if (currentPolicy == POL_RL_AAPQ) {
    if (rlSlotsLeft == 0) {
      uint32_t c0 = readCpuCycles();
      rlAction = rlSelectAction(nowUs);
      rlInferCyclesSum += (uint32_t)(readCpuCycles() - c0);
      rlInferCalls++;
      rlSlotsLeft = RL_ACTION_SLOTS;
    }
    rlSlotsLeft--;
    maxK = RL_ACT_K[rlAction];
    alphaScale = RL_ACT_ASC[rlAction];
    guardMs = RL_ACT_GUARD[rlAction];
  }
  int n = 0;
  for (int i = 0; i < maxK; i++) {
    if (!popOneAapq(nowUs, outBatch[n], guardMs, alphaScale)) break;
    n++;
  }
  return n;
}

// ============================================================================
// Khoi tao & ve man hinh OLED / LCD1602
// ============================================================================
void initAutoDisplay() {
  Wire.setPins(I2C_SDA_PIN, I2C_SCL_PIN);
  Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN);
  Wire.setClock(100000);

  uint8_t foundAddr = 0;
  for (uint8_t addr = 1; addr < 127; addr++) {
    Wire.beginTransmission(addr);
    if (Wire.endTransmission() == 0) {
      if (addr == 0x3C || addr == 0x3D) {
        foundAddr = addr; dispType = DISP_OLED; break;
      } else if (addr == 0x27 || addr == 0x3F) {
        foundAddr = addr; dispType = DISP_LCD1602; break;
      }
    }
  }

  if (dispType == DISP_OLED) {
    Wire.setClock(800000); // I2C 800kHz tang toc ve OLED giam chan CPU
    oled = new Adafruit_SSD1306(128, 64, &Wire, -1);
    if (oled->begin(SSD1306_SWITCHCAPVCC, foundAddr)) {
      oled->clearDisplay();
      oled->setTextColor(SSD1306_WHITE);
      Serial.printf("[DISP] OLED SSD1306 OK (0x%02X)\n", foundAddr);
    } else {
      dispType = DISP_NONE;
    }
  } else if (dispType == DISP_LCD1602) {
    lcd = new LiquidCrystal_I2C(foundAddr, 16, 2);
    lcd->init();
    Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN);
    lcd->backlight();
    lcd->clear();
    Serial.printf("[DISP] LCD 1602 I2C OK (0x%02X)\n", foundAddr);
  }
}

void drawDisplay() {
  if (dispType == DISP_NONE) return;

  bool wifiOk = (WiFi.status() == WL_CONNECTED);
  bool srvOk  = wifiOk && serverLocked && (millis() - lastServerAckMs < 4000);

  if (dispType == DISP_OLED && oled != nullptr) {
    oled->clearDisplay();

    if (alarmActive) {
      oled->fillRect(0, 0, 128, 13, SSD1306_WHITE);
      oled->setTextColor(SSD1306_BLACK);
      oled->setTextSize(1);
      oled->setCursor(14, 3);
      oled->printf("KHAN CAP : %-4s", POLICY_NAMES[currentPolicy]);
      oled->setTextColor(SSD1306_WHITE);
    } else {
      oled->setTextSize(1);
      oled->setCursor(2, 3);
      oled->printf("CAN-IoT: %-10s", POLICY_NAMES[currentPolicy]);
      if (srvOk) {
        oled->fillCircle(122, 6, 2, SSD1306_WHITE);
      } else if (wifiOk) {
        oled->drawCircle(122, 6, 2, SSD1306_WHITE);
      }
      oled->drawFastHLine(0, 13, 128, SSD1306_WHITE);
    }

    if (!hasData) {
      oled->setTextSize(1);
      oled->setCursor(4, 20);
      oled->println("CAN Bus: 500 kbps");
      oled->setCursor(4, 34);
      oled->printf("WiFi   : %s\n", wifiOk ? "DA KET NOI" : "Dang cho...");
      oled->setCursor(4, 48);
      oled->println("Dang cho Board 1...");
    } else {
      oled->setTextSize(1);
      oled->setCursor(2, 17);
      oled->printf("Nhiet do : %2u", tempC);
      oled->drawCircle(83, 18, 1, SSD1306_WHITE);
      oled->setCursor(87, 17);
      oled->print("C");

      oled->setCursor(2, 29);
      oled->printf("Do am    : %2u %%", humPct);

      oled->setCursor(2, 41);
      oled->printf("Anh sang : %2u %%", brightPct);

      oled->setCursor(2, 53);
      oled->printf("Den: %-3s    Coi: %s", ledOn ? "BAT" : "TAT", alarmActive ? "KEU!" : "TAT");
    }
    oled->display();
  } else if (dispType == DISP_LCD1602 && lcd != nullptr) {
    char line0[17], line1[17];
    if (!hasData) {
      snprintf(line0, sizeof(line0), "%-16s", "CAN GATEWAY 500k");
      snprintf(line1, sizeof(line1), "%-16s", wifiOk ? "WiFi OK, Cho..." : "Cho Board 1...");
    } else if (alarmActive) {
      snprintf(line0, sizeof(line0), "%-16s", "!! KHAN CAP !!");
      snprintf(line1, sizeof(line1), "T:%2uC H:%2u%% COI!", tempC, humPct);
    } else {
      snprintf(line0, sizeof(line0), "T:%2uC H:%2u%% L:%2u", tempC, humPct, brightPct > 99 ? 99 : brightPct);
      snprintf(line1, sizeof(line1), "D:%-3s %-10s", ledOn ? "BAT" : "TAT", POLICY_NAMES[currentPolicy]);
    }
    lcd->setCursor(0, 0); lcd->print(line0);
    lcd->setCursor(0, 1); lcd->print(line1);
  }
}

// ============================================================================
// Ket noi Wi-Fi & Giao thuc UDP (CN, HI, ST, AK)
// ============================================================================
void ensureUdpStarted() {
  if (!udpReady && WiFi.status() == WL_CONNECTED) {
    if (udp.begin(UDP_PORT)) {
      udpReady = true;
      Serial.printf("[UDP] Da mo cong %d san sang giao tiep Web Dashboard!\n", UDP_PORT);
    }
  }
}

void startWifiConnect(bool waitBriefly) {
  if (wifiSsid.length() == 0 || wifiPass.length() == 0) return;
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false); // Giam do tre Wi-Fi xuong ~1-3 ms!
  esp_wifi_set_ps(WIFI_PS_NONE);
  WiFi.begin(wifiSsid.c_str(), wifiPass.c_str());
  Serial.printf("[WiFi] Dang ket noi SSID: %s ...\n", wifiSsid.c_str());
  if (waitBriefly) {
    unsigned long t0 = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - t0 < 5000) {
      delay(150);
    }
    if (WiFi.status() == WL_CONNECTED) {
      Serial.print("[WiFi] DA KET NOI! IP Gateway = ");
      Serial.println(WiFi.localIP());
      ensureUdpStarted();
    } else {
      Serial.println("[WiFi] Chua ket noi duoc (se tu thu lai ngam, khong chan CAN).");
    }
  }
}

void sendUdpTargets(const uint8_t* buf, size_t len) {
  if (!udpReady || WiFi.status() != WL_CONNECTED) return;
  if (serverLocked) {
    udp.beginPacket(serverIp, UDP_PORT);
    udp.write(buf, len);
    udp.endPacket();
  } else {
    // Gui thu ca IP mac dinh lan Broadcast LAN de tu dong bat tay khong can cau hinh IP
    udp.beginPacket(serverIp, UDP_PORT);
    udp.write(buf, len);
    udp.endPacket();

    IPAddress bcast = WiFi.broadcastIP();
    udp.beginPacket(bcast, UDP_PORT);
    udp.write(buf, len);
    udp.endPacket();
  }
}

void sendCanBurstTriggerToNode(uint8_t durTenthsSec) {
  if (!canReady) return;
  twai_message_t tx = {};
  tx.identifier = 0x700;
  tx.data_length_code = 2;
  tx.data[0] = 1;
  tx.data[1] = durTenthsSec;
  twai_transmit(&tx, 0);
  Serial.printf("[GATEWAY -> CAN 0x700] Phat lenh kich hoat Burst %u ms xuong Node!\n", durTenthsSec * 100);
}

void sendDiscoveryBeacon(int64_t nowUs) {
  uint8_t pkt[14];
  pkt[0] = 'H'; pkt[1] = 'I';
  pkt[2] = 3; // dev_id = 3
  pkt[3] = currentPolicy;
  writeU64BE(&pkt[4], (uint64_t)nowUs);
  writeU16BE(&pkt[12], crc16_ccitt(pkt, 12));
  sendUdpTargets(pkt, sizeof(pkt));
}

void sendGatewayStats() {
  uint8_t pkt[30];
  pkt[0] = 'S'; pkt[1] = 'T';
  pkt[2] = currentPolicy;
  pkt[3] = nodeBurstObserved ? 1 : 0;
  writeU32BE(&pkt[4], filteredOutCount);
  writeU32BE(&pkt[8], agingPromotions);
  writeU32BE(&pkt[12], droppedTotal);
  writeU16BE(&pkt[16], (uint16_t)qPrio[0].size());
  writeU16BE(&pkt[18], (uint16_t)qPrio[1].size());
  writeU16BE(&pkt[20], (uint16_t)qPrio[2].size());
  writeU16BE(&pkt[22], (uint16_t)qFifo.size());
  uint16_t rttTenths = (uint16_t)constrain((int)roundf(wifiOneWayMs * 10.0f), 1, 5000);
  writeU16BE(&pkt[24], rttTenths);
  writeU16BE(&pkt[26], retxCount);
  writeU16BE(&pkt[28], crc16_ccitt(pkt, 28));
  sendUdpTargets(pkt, sizeof(pkt));
}

void sendBatchUdp(const QueuedFrame batch[MAX_BATCH_K], int count, int64_t nowUs) {
  if (count <= 0 || !udpReady || WiFi.status() != WL_CONNECTED) return;

  udpSeqNum++;
  uint8_t pkt[64];
  pkt[0] = 'C';
  pkt[1] = 'N';
  pkt[2] = (uint8_t)((1 << 4) | (count & 0x0F));
  pkt[3] = 3; // dev_id
  writeU32BE(&pkt[4], udpSeqNum);
  writeU64BE(&pkt[8], (uint64_t)nowUs);

  bool hasHigh = false;
  size_t pos = 16;
  for (int i = 0; i < count; i++) {
    const QueuedFrame& f = batch[i];
    if (f.priority == 0) hasHigh = true;
    int64_t waitUs = nowUs - f.bus_done_us;
    if (waitUs < 0) waitUs = 0;
    uint16_t waitTenths = (uint16_t)min(65535LL, (waitUs + 50LL) / 100LL);

    writeU16BE(&pkt[pos], f.can_id & 0x7FF);
    pkt[pos + 2] = f.priority;
    pkt[pos + 3] = f.dlc;
    writeU16BE(&pkt[pos + 4], waitTenths);
    memcpy(&pkt[pos + 6], f.data, 8);
    pos += 14;
  }

  writeU16BE(&pkt[pos], crc16_ccitt(pkt, pos));
  pos += 2;

  sendUdpTargets(pkt, pos);

  if (hasHigh && serverLocked) {
    for (auto& retry : pendingRetries) {
      if (retry.len != 0) continue;
      memcpy(retry.packet, pkt, pos);
      retry.len = pos;
      retry.seq = udpSeqNum;
      retry.sentUs = nowUs;
      break;
    }
  }
}

void pollUdpAck(int64_t nowUs) {
  if (!udpReady || WiFi.status() != WL_CONNECTED) return;
  unsigned long nowMs = millis();
  if (serverLocked && lastServerAckMs > 0 && (nowMs - lastServerAckMs > 3500)) {
    serverLocked = false; // Tu dong mo khoa de phat Broadcast bat tay lai lap tuc khi Dashboard khoi dong lai
    Serial.println("[UDP] Server tat ket noi > 3.5s -> Tu dong mo khoa Broadcast bat tay lai!");
  }
  int pktSize;
  while ((pktSize = udp.parsePacket()) > 0) {
    uint8_t buf[32];
    int n = udp.read(buf, min((int)sizeof(buf), pktSize));
    if (n == 18 && buf[0] == 'A' && buf[1] == 'K') {
      uint16_t rCrc = readU16BE(&buf[16]);
      if (crc16_ccitt(buf, 16) != rCrc) continue;

      if (!serverLocked || serverIp != udp.remoteIP()) {
        serverIp = udp.remoteIP();
        serverLocked = true;
        Serial.print("[UDP] Da khoa IP IoT Server: ");
        Serial.println(serverIp);
      }
      lastServerAckMs = millis();

      uint32_t ackSeq = readU32BE(&buf[2]);
      for (auto& retry : pendingRetries) {
        if (retry.len != 0 && ackSeq == retry.seq) retry.len = 0;
      }

      uint64_t echoUs = readU64BE(&buf[6]);
      if (echoUs > 0 && (uint64_t)nowUs > echoUs) {
        uint64_t rttUs = (uint64_t)nowUs - echoUs;
        if (rttUs < 250000ULL) {
          float oneWay = (float)rttUs / 2000.0f;
          if (oneWay < 0.3f) oneWay = 0.3f;
          if (oneWay <= 12.0f) {
            wifiOneWayMs = 0.8f * wifiOneWayMs + 0.2f * oneWay;
          }
        }
      }

      uint8_t polCmd = buf[14];
      if (polCmd <= POL_RL_AAPQ && polCmd != currentPolicy) {
        switchPolicy(polCmd);
      }

      benchBaselineActive = ((buf[15] & 0x80) != 0);
      uint8_t burstTok = buf[15] & 0x7F;
      if (burstTok != 0 && burstTok != lastBurstToken) {
        lastBurstToken = burstTok;
        stormRng = 2026UL; // Reset seed co dinh de ca 3 thuat toan nhan cung luong tai
        burstUntilMs = millis() + 1500UL; // Bao 1.5s chuan
        alarmActive = true;
        lastAlarmMs = millis();
        nodeBurstObserved = true;
        if (buzzerPassive) tone(BUZZER_PIN, 2500);
        else digitalWrite(BUZZER_PIN, LOW);
        if (qPrio[0].empty() && qFifo.empty()) {
          drawDisplay();
          lastDrawMs = millis();
          dirtyDisplay = false;
        } else {
          dirtyDisplay = true;
        }
      }
    }
  }
}

void handleSerialCmd() {
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c != '\n') {
      if (serialCmdBuf.length() < 120) serialCmdBuf += c;
      continue;
    }
    serialCmdBuf.trim();
    if (serialCmdBuf.startsWith("WIFI ")) {
      String rest = serialCmdBuf.substring(5);
      int bar = rest.indexOf('|');
      if (bar > 0) {
        wifiSsid = rest.substring(0, bar);
        wifiPass = rest.substring(bar + 1);
        prefs.begin("pbl3_cfg", false);
        prefs.putString("ssid", wifiSsid);
        prefs.putString("pass", wifiPass);
        prefs.end();
        serverLocked = false;
        Serial.printf("[CFG] Da luu WiFi moi: %s\n", wifiSsid.c_str());
        startWifiConnect(true);
      }
    } else if (serialCmdBuf.startsWith("IP ")) {
      IPAddress ip;
      if (ip.fromString(serialCmdBuf.substring(3))) {
        serverIp = ip;
        serverLocked = true;
        prefs.begin("pbl3_cfg", false);
        prefs.putString("srv", serverIp.toString());
        prefs.end();
        Serial.print("[CFG] Da khoa Server IP: "); Serial.println(serverIp);
      }
    } else if (serialCmdBuf.startsWith("POLICY ")) {
      String p = serialCmdBuf.substring(7); p.toUpperCase();
      if (p == "FIFO") switchPolicy(POL_FIFO);
      else if (p == "SPQ") switchPolicy(POL_SPQ);
      else if (p == "AAPQ") switchPolicy(POL_AAPQ);
      else if (p == "AAPQ_BATCH") switchPolicy(POL_AAPQ_BATCH);
      else if (p == "RL_AAPQ" || p == "RL-AAPQ") switchPolicy(POL_RL_AAPQ);
    } else if (serialCmdBuf == "TESTBEEP") {
      Serial.println("[TEST] Kich hoat coi ACTIVE LOW trong 600ms...");
      noTone(BUZZER_PIN);
      pinMode(BUZZER_PIN, OUTPUT);
      digitalWrite(BUZZER_PIN, LOW);
      delay(600);
      digitalWrite(BUZZER_PIN, HIGH);
      Serial.println("[TEST] Xong TESTBEEP.");
    } else if (serialCmdBuf == "TESTTONE") {
      Serial.println("[TEST] Phat xung PWM 2500Hz (PASSIVE) trong 600ms...");
      tone(BUZZER_PIN, 2500);
      delay(600);
      noTone(BUZZER_PIN);
      pinMode(BUZZER_PIN, OUTPUT);
      digitalWrite(BUZZER_PIN, HIGH);
      Serial.println("[TEST] Xong TESTTONE.");
    } else if (serialCmdBuf == "BUZZER PASSIVE") {
      buzzerPassive = true;
      Serial.println("[CFG] Da bat che do coi PASSIVE (tone 2500Hz).");
    } else if (serialCmdBuf == "BUZZER ACTIVE") {
      buzzerPassive = false;
      Serial.println("[CFG] Da bat che do coi ACTIVE LOW.");
    } else if (serialCmdBuf == "STATUS") {
      Serial.printf("[STATUS] Pol=%s | WiFi=%s (%s) | Srv=%s (%s) | Filter=%lu | Promo=%lu | RTT/2=%.2fms\n",
                    POLICY_NAMES[currentPolicy],
                    WiFi.status() == WL_CONNECTED ? "ON" : "OFF",
                    WiFi.localIP().toString().c_str(),
                    serverIp.toString().c_str(),
                    serverLocked ? "LOCKED" : "AUTO",
                    (unsigned long)filteredOutCount,
                    (unsigned long)agingPromotions,
                    wifiOneWayMs);
    }
    serialCmdBuf = "";
  }
}

void setup() {
  Serial.begin(115200);
  delay(600);
  Serial.println("\n=== [BOARD 2 - SMART GATEWAY PBL3 FULL] KHOI DONG ===");

  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(LED_PIN, OUTPUT);
  pinMode(BOOT_BTN_PIN, INPUT_PULLUP);
  digitalWrite(BUZZER_PIN, HIGH);
  digitalWrite(LED_PIN, HIGH);
  if (buzzerPassive) {
    tone(BUZZER_PIN, 2500);
    delay(100);
    noTone(BUZZER_PIN);
    pinMode(BUZZER_PIN, OUTPUT);
  } else {
    digitalWrite(BUZZER_PIN, LOW);
    delay(80);
  }
  digitalWrite(BUZZER_PIN, HIGH);
  digitalWrite(LED_PIN, LOW);

  initAutoDisplay();

  prefs.begin("pbl3_cfg", true);
  String s = prefs.getString("ssid", DEFAULT_WIFI_SSID);
  String p = prefs.getString("pass", DEFAULT_WIFI_PASS);
  String srv = prefs.getString("srv", DEFAULT_SERVER_IP);
  prefs.end();
  wifiSsid = s;
  wifiPass = p;
  serverIp.fromString(srv);

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  if (wifiPass.length() > 0) {
    startWifiConnect(true);
  } else {
    Serial.println("[WiFi] Chua co mat khau WiFi (go: WIFI TenWifi|MatKhau hoac nap qua code).");
  }

  twai_general_config_t g_cfg = TWAI_GENERAL_CONFIG_DEFAULT(CAN_TX_PIN, CAN_RX_PIN, TWAI_MODE_NORMAL);
  g_cfg.rx_queue_len = 64;
  g_cfg.tx_queue_len = 8;
  twai_timing_config_t  t_cfg = TWAI_TIMING_CONFIG_500KBITS();
  twai_filter_config_t  f_cfg = TWAI_FILTER_CONFIG_ACCEPT_ALL();

  if (twai_driver_install(&g_cfg, &t_cfg, &f_cfg) == ESP_OK && twai_start() == ESP_OK) {
    canReady = true;
    Serial.println("[GATEWAY] CAN TWAI 500 kbps SAN SANG (Whitelist + AAPQ + Batch K<=3 + CRC16)");
  } else {
    Serial.println("[GATEWAY] LOI KHOI TAO TWAI!");
  }

  nextSlotUs = esp_timer_get_time() + TX_SLOT_US;
  drawDisplay();
}

void loop() {
  handleSerialCmd();

  unsigned long nowMs = millis();
  int64_t nowUs = esp_timer_get_time();

  // 0. Duy tri Wi-Fi ngam (ho tro ca mang mo & co mat khau, khong lam gian doan CAN)
  if (wifiSsid.length() > 0) {
    if (WiFi.status() == WL_CONNECTED) {
      ensureUdpStarted();
    } else if (nowMs - lastWifiTryMs >= 10000) {
      lastWifiTryMs = nowMs;
      startWifiConnect(false);
    }
  }

  // 1. Nhan toan bo khung CAN dang cho tren bus TWAI (kem tu hoi phuc Bus-Off)
  if (canReady) {
    twai_status_info_t st;
    if (twai_get_status_info(&st) == ESP_OK) {
      if (st.state == TWAI_STATE_BUS_OFF) {
        twai_initiate_recovery();
        Serial.println("[CAN] Phat hien Bus-Off -> Tu dong khoi phuc TWAI...");
      } else if (st.state == TWAI_STATE_STOPPED) {
        twai_start();
      }
    }

    twai_message_t rx;
    while (twai_receive(&rx, 0) == ESP_OK) {
      nowUs = esp_timer_get_time();
      rxCount++;

      // Cap nhat trang thai cam bien & co cau chap hanh tai cho ngay lap tuc
      if (rx.identifier == 0x020 && rx.data_length_code >= 3) {
        hasData = true;
        lastCan020Ms = nowMs;
        lastAlarmMs = nowMs;
        lastBurstSeenMs = nowMs;
        bool wasAlarm = alarmActive;
        alarmActive = true;
        nodeBurstObserved = true;
        tempC  = rx.data[1];
        humPct = rx.data[2];
        if (!wasAlarm) {
          if (buzzerPassive) tone(BUZZER_PIN, 2500);
          else digitalWrite(BUZZER_PIN, LOW);
          dirtyDisplay = true;
        }
      } else if (rx.identifier == 0x240 && rx.data_length_code >= 4) {
        bool firstData = !hasData;
        hasData = true;
        uint8_t newT = rx.data[0];
        uint8_t newD = rx.data[1];
        uint8_t newH = rx.data[2];
        if (firstData || newT != tempC || newH != humPct) {
          dirtyDisplay = true;
        }
        tempC   = newT;
        tempDec = newD;
        humPct  = newH;
      } else if (rx.identifier == 0x510 && rx.data_length_code >= 2) {
        bool firstData = !hasData;
        hasData = true;
        uint8_t newB = rx.data[0];
        bool newLed  = (rx.data[1] == 1);
        if (rx.data_length_code >= 4) {
          lightRaw = ((uint16_t)rx.data[2] << 8) | rx.data[3];
        }
        if (firstData || newB != brightPct || newLed != ledOn) {
          dirtyDisplay = true;
        }
        brightPct = newB;
        ledOn     = newLed;
        digitalWrite(LED_PIN, ledOn ? HIGH : LOW);
      }

      // Dua vao Whitelist Filter + Hang doi Gateway
      enqueueFrame(rx, nowUs);
    }
  }

  // 1.5. Nut Boot vat ly & Bo sinh tai khach quan dong bo Seed=2026 (chung tai cho FIFO / SPQ / AAPQ)
  bool bootPressed = (digitalRead(BOOT_BTN_PIN) == LOW);
  if (bootPressed) {
    if (nowMs >= burstUntilMs) stormRng = 2026UL;
    burstUntilMs = nowMs + 1500UL;
    bool wasAlarm = alarmActive;
    alarmActive = true;
    lastAlarmMs = nowMs;
    nodeBurstObserved = true;
    if (!wasAlarm) {
      if (buzzerPassive) tone(BUZZER_PIN, 2500);
      else digitalWrite(BUZZER_PIN, LOW);
      sendCanBurstTriggerToNode(15); // Phat lenh bão 1.5s xuong Node 1 CAN
      sendGatewayStats();           // Dong bo trang thai bão len Web Dashboard lap tuc
    }
    dirtyDisplay = true;
  }

  static uint32_t stressAccUs = 0;
  static int64_t  lastStressUs = 0;
  bool inBurstNow = (nowMs < burstUntilMs);
  // Luon duy tri tai nen 75 fps lien tuc; khi nhan BOOT/Bao canh bao thi bung no 225 fps
  if (true) {
    if (lastStressUs == 0) lastStressUs = nowUs;
    uint32_t dtStress = (uint32_t)(nowUs - lastStressUs);
    if (dtStress > 50000UL) dtStress = 50000UL;
    lastStressUs = nowUs;

    // Bao: 225 fps (185 High + 15 Med + 25 Low) -> vuot C=200 pps de SPQ bo doi Low, FIFO nghen ~190ms
    // Nen:  75 fps (30 High + 25 Med + 20 Low)  -> 37.5% C=200 pps
    uint32_t genRateFps = inBurstNow ? 225UL : 75UL;
    stressAccUs += genRateFps * dtStress;
    int injected = 0;
    while (stressAccUs >= 1000000UL && injected < 6) {
      stressAccUs -= 1000000UL;
      uint32_t r = nextStormRand() % 1000U;
      if (inBurstNow) {
        if (r < 822U) {
          // Tranh bom trung neu Node 1 dang gui 0x020 that tren bus CAN trong 50ms qua
          if (nowMs - lastCan020Ms > 50UL) injectStressFrame(0x020, 0, nowUs);
        } else if (r < 889U) {
          injectStressFrame(0x240, 1, nowUs);
        } else {
          injectStressFrame(0x510, 2, nowUs);
        }
      } else {
        if (r < 400U) {
          injectStressFrame(0x020, 0, nowUs);
        } else if (r < 733U) {
          injectStressFrame(0x240, 1, nowUs);
        } else {
          injectStressFrame(0x510, 2, nowUs);
        }
      }
      injected++;
    }
  } else {
    lastStressUs = nowUs;
    stressAccUs = 0;
  }

  // 2. Khe lap lich Gateway co dinh moi 5.0 ms (C = 200 pps)
  nowUs = esp_timer_get_time();
  int slots = 0;
  while ((nowUs - nextSlotUs) >= 0 && slots < 3) {
    QueuedFrame batch[MAX_BATCH_K];
    int count = dequeueBatch(nowUs, batch);
    if (count > 0) {
      sendBatchUdp(batch, count, nowUs);
    }
    nextSlotUs += TX_SLOT_US;
    slots++;
  }
  if ((nowUs - nextSlotUs) > 25000LL) {
    nextSlotUs = nowUs + TX_SLOT_US;
  }

  // 3. Kiem tra ACK UDP tu Laptop Server + Selective Retry cho goi High (Slide 17)
  pollUdpAck(nowUs);
  for (auto& retry : pendingRetries) {
    if (retry.len == 0 || nowUs - retry.sentUs < 15000LL) continue;
    if (udpReady && WiFi.status() == WL_CONNECTED && serverLocked) {
      sendUdpTargets(retry.packet, retry.len);
      retxCount++;
    }
    retry.len = 0;
  }

  // 4. Discovery beacon (khi chua thay Server) & Thong ke Gateway "ST" moi 200ms
  if (udpReady && WiFi.status() == WL_CONNECTED) {
    if (!serverLocked && (nowMs - lastBeaconMs >= 1000)) {
      lastBeaconMs = nowMs;
      sendDiscoveryBeacon(nowUs);
    }
    if (nowMs - lastStatsMs >= 200) {
      lastStatsMs = nowMs;
      sendGatewayStats();
    }
  }

  // 5. Tat coi & trang thai Burst sau 350ms neu Node ngung canh bao va da het bão
  if (alarmActive && (nowMs - lastAlarmMs > 350) && (nowMs >= burstUntilMs)) {
    alarmActive = false;
    if (buzzerPassive) {
      noTone(BUZZER_PIN);
      pinMode(BUZZER_PIN, OUTPUT);
    }
    digitalWrite(BUZZER_PIN, HIGH);
    dirtyDisplay = true;
  }
  if (nodeBurstObserved && (nowMs - lastBurstSeenMs > 500) && (nowMs >= burstUntilMs)) {
    nodeBurstObserved = false;
  }

  // 6. Cap nhat OLED khi gia tri thay doi va hang doi High/FIFO rong (120ms de phan hoi nhanh, khong spam I2C)
  bool queuesSafeForOled = (nowMs >= burstUntilMs) && qPrio[0].empty() && qFifo.empty();
  if (dirtyDisplay && queuesSafeForOled && (lastDrawMs == 0 || (nowMs - lastDrawMs >= 120))) {
    lastDrawMs = nowMs;
    dirtyDisplay = false;
    drawDisplay();
  }

  // 7. In log nhe ra Serial moi 1000ms khi khong ban
  if (queuesSafeForOled && (nowMs - lastSerialLogMs >= 1000)) {
    lastSerialLogMs = nowMs;
    twai_status_info_t cst = {};
    int cState = (canReady && twai_get_status_info(&cst) == ESP_OK) ? (int)cst.state : -1;
    Serial.printf("[GW %s] T=%uC H=%u%% Sang=%u%% LED=%s | CAN_RX=%lu(st=%d,e=%lu/%lu) Loc=%lu | WiFi=%s\n",
                  POLICY_NAMES[currentPolicy],
                  tempC, humPct, brightPct, ledOn ? "ON" : "OFF",
                  (unsigned long)rxCount, cState,
                  (unsigned long)cst.tx_error_counter, (unsigned long)cst.rx_error_counter,
                  (unsigned long)filteredOutCount,
                  (WiFi.status() == WL_CONNECTED) ? (serverLocked ? "UDP-OK" : "Cho-Web") : "Chua-WiFi");
    if (rlInferCalls > 0) {
      Serial.printf("[RL-PROF] calls=%lu avg_cyc=%lu avg_us=%.3f\n",
                    (unsigned long)rlInferCalls,
                    (unsigned long)(rlInferCyclesSum / rlInferCalls),
                    (float)(rlInferCyclesSum / rlInferCalls) / 160.0f);
    }
  }

  if (qPrio[0].empty() && qPrio[1].empty() && qPrio[2].empty() && qFifo.empty()) {
    delay(1);
  } else {
    yield();
  }
}
