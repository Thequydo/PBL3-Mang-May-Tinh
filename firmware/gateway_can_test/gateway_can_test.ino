#include <driver/twai.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <LiquidCrystal_I2C.h>

// ============================================================================
// PBL3 - Nhom 3: Edge Gateway CAN + Man hinh (Board 2 - ESP32-C3 DevKitM-1)
//   - GPIO 3  -> SN65HVD230 CTX
//   - GPIO 1  -> SN65HVD230 CRX
//   - GPIO 10 -> Coi J19 (kich muc LOW = KEU, HIGH = TAT)
//   - GPIO 6  -> Bong LED ngoai qua dien tro 220R-1k (HIGH = SANG)
//   - GPIO 4  -> Man hinh I2C SDA (tu nhan OLED SSD1306 hoac LCD 1602 I2C)
//   - GPIO 5  -> Man hinh I2C SCL
// ============================================================================

#define CAN_TX_PIN  GPIO_NUM_3
#define CAN_RX_PIN  GPIO_NUM_1
#define BUZZER_PIN  10
#define LED_PIN     6
#define I2C_SDA_PIN 4
#define I2C_SCL_PIN 5

enum DisplayType { DISP_NONE = 0, DISP_OLED, DISP_LCD1602 };
DisplayType dispType = DISP_NONE;

Adafruit_SSD1306* oled = nullptr;
LiquidCrystal_I2C* lcd = nullptr;

bool canReady      = false;
bool hasData       = false;
bool alarmActive   = false;
bool dhtOk         = false;
bool ledOn         = false;
uint8_t  tempC     = 0;
uint8_t  humPct    = 0;
uint8_t  brightPct = 0;
uint16_t lightRaw  = 0;
uint32_t rxCount   = 0;

unsigned long lastAlarmMs  = 0;
unsigned long lastDrawMs   = 0;
bool          dirtyDisplay = true;

void initAutoDisplay() {
  Wire.setPins(I2C_SDA_PIN, I2C_SCL_PIN);
  Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN);
  Wire.setClock(100000);

  uint8_t foundAddr = 0;
  Serial.printf("[I2C] Dang quet tren SDA=GPIO%d, SCL=GPIO%d...\n", I2C_SDA_PIN, I2C_SCL_PIN);
  for (uint8_t addr = 1; addr < 127; addr++) {
    Wire.beginTransmission(addr);
    if (Wire.endTransmission() == 0) {
      Serial.printf("[I2C] Tim thay thiet bi tai dia chi 0x%02X\n", addr);
      if (addr == 0x3C || addr == 0x3D) {
        foundAddr = addr;
        dispType = DISP_OLED;
        break;
      } else if (addr == 0x27 || addr == 0x3F) {
        foundAddr = addr;
        dispType = DISP_LCD1602;
        break;
      }
    }
  }

  if (dispType == DISP_OLED) {
    oled = new Adafruit_SSD1306(128, 64, &Wire, -1);
    if (oled->begin(SSD1306_SWITCHCAPVCC, foundAddr)) {
      oled->clearDisplay();
      oled->setTextColor(SSD1306_WHITE);
      Serial.printf("[DISP] Da kich hoat OLED SSD1306 (0x%02X)\n", foundAddr);
    } else {
      dispType = DISP_NONE;
      Serial.println("[DISP] Loi khoi tao OLED SSD1306!");
    }
  } else if (dispType == DISP_LCD1602) {
    lcd = new LiquidCrystal_I2C(foundAddr, 16, 2);
    lcd->init();
    Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN); // Giu chac chan 4/5 sau khi init
    lcd->backlight();
    lcd->clear();
    Serial.printf("[DISP] Da kich hoat LCD 1602 I2C (0x%02X)\n", foundAddr);
  } else {
    Serial.println("[DISP] Chua thay OLED/LCD nao tren GPIO4/GPIO5 (tiep tuc chay Serial/CAN).");
  }
}

void drawDisplay() {
  if (dispType == DISP_NONE) return;

  if (dispType == DISP_OLED && oled != nullptr) {
    oled->clearDisplay();

    // Tieu de tren cung
    if (alarmActive) {
      oled->fillRect(0, 0, 128, 13, SSD1306_WHITE);
      oled->setTextColor(SSD1306_BLACK);
      oled->setTextSize(1);
      oled->setCursor(7, 3);
      oled->print("!! CANH BAO KHAN !!");
      oled->setTextColor(SSD1306_WHITE);
    } else {
      oled->setTextSize(1);
      oled->setCursor(10, 3);
      oled->print("GIAM SAT CAN - IoT");
      oled->drawFastHLine(0, 13, 128, SSD1306_WHITE);
    }

    if (!hasData) {
      oled->setTextSize(1);
      oled->setCursor(14, 24);
      oled->println("Dang cho du lieu");
      oled->setCursor(14, 40);
      oled->println("CAN Bus 500 kbps");
    } else {
      oled->setTextSize(1);

      oled->setCursor(2, 18);
      oled->printf("Nhiet do : %2u", tempC);
      oled->drawCircle(83, 19, 1, SSD1306_WHITE);
      oled->setCursor(87, 18);
      oled->print("C");

      oled->setCursor(2, 30);
      oled->printf("Do am    : %2u %%", humPct);

      oled->setCursor(2, 42);
      oled->printf("Anh sang : %2u %%", brightPct);

      oled->setCursor(2, 54);
      oled->printf("Den: %-3s  Coi: %s", ledOn ? "BAT" : "TAT", alarmActive ? "KEU!" : "TAT");
    }
    oled->display();
  }
  else if (dispType == DISP_LCD1602 && lcd != nullptr) {
    char line0[17];
    char line1[17];
    if (!hasData) {
      snprintf(line0, sizeof(line0), "%-16s", "CAN GATEWAY 500k");
      snprintf(line1, sizeof(line1), "%-16s", "Cho Board 1...");
    } else if (alarmActive) {
      snprintf(line0, sizeof(line0), "%-16s", "!! KHAN CAP !!");
      snprintf(line1, sizeof(line1), "T:%2uC H:%2u%% COI!", tempC, humPct);
    } else {
      snprintf(line0, sizeof(line0), "T:%2uC H:%2u%% L:%2u", tempC, humPct, brightPct > 99 ? 99 : brightPct);
      snprintf(line1, sizeof(line1), "LED:%-3s RX:%-5lu", ledOn ? "ON" : "OFF", (unsigned long)(rxCount % 100000));
    }
    lcd->setCursor(0, 0);
    lcd->print(line0);
    lcd->setCursor(0, 1);
    lcd->print(line1);
  }
}

void setup() {
  Serial.begin(115200);
  delay(600);
  Serial.println("\n=== [BOARD 2 - EDGE GATEWAY CAN] KHOI DONG ===");

  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(LED_PIN, OUTPUT);

  // Tu kiem tra Coi + LED nhanh (80ms)
  digitalWrite(LED_PIN, HIGH);
  digitalWrite(BUZZER_PIN, LOW);
  delay(80);
  digitalWrite(BUZZER_PIN, HIGH);
  digitalWrite(LED_PIN, LOW);

  initAutoDisplay();

  twai_general_config_t g_cfg = TWAI_GENERAL_CONFIG_DEFAULT(CAN_TX_PIN, CAN_RX_PIN, TWAI_MODE_NORMAL);
  g_cfg.rx_queue_len = 16;
  twai_timing_config_t  t_cfg = TWAI_TIMING_CONFIG_500KBITS();
  twai_filter_config_t  f_cfg = TWAI_FILTER_CONFIG_ACCEPT_ALL();

  if (twai_driver_install(&g_cfg, &t_cfg, &f_cfg) == ESP_OK && twai_start() == ESP_OK) {
    canReady = true;
    Serial.println("[GATEWAY] CAN TWAI 500 kbps DANG LANG NGHE (TX=GPIO3, RX=GPIO1)...");
  } else {
    Serial.println("[GATEWAY] LOI KHOI TAO TWAI!");
  }

  drawDisplay();
}

void loop() {
  if (!canReady) {
    delay(500);
    return;
  }

  twai_status_info_t st;
  if (twai_get_status_info(&st) == ESP_OK) {
    if (st.state == TWAI_STATE_BUS_OFF) {
      twai_initiate_recovery();
    } else if (st.state == TWAI_STATE_STOPPED) {
      twai_start();
    }
  }

  twai_message_t rx;
  if (twai_receive(&rx, pdMS_TO_TICKS(25)) == ESP_OK) {
    hasData = true;
    rxCount++;
    dirtyDisplay = true;

    if (rx.identifier == 0x020 && rx.data_length_code >= 3) {
      lastAlarmMs = millis();
      alarmActive = true;
      tempC  = rx.data[1];
      humPct = rx.data[2];
      digitalWrite(BUZZER_PIN, LOW); // Keu coi ngay!
      Serial.printf("[GW <- 0x020 HIGH] KHAN CAP! Temp=%uC | Hum=%u%%\n", tempC, humPct);
    } else if (rx.identifier == 0x240 && rx.data_length_code >= 3) {
      tempC  = rx.data[0];
      humPct = rx.data[1];
      dhtOk  = (rx.data[2] == 1);
      Serial.printf("[GW <- 0x240 MED ] Nhiet=%uC | Am=%u%% | DHT=%s\n",
                    tempC, humPct, dhtOk ? "OK" : "ERR");
    } else if (rx.identifier == 0x510 && rx.data_length_code >= 4) {
      brightPct = rx.data[0];
      ledOn     = (rx.data[1] == 1);
      lightRaw  = (uint16_t)((rx.data[2] << 8) | rx.data[3]);
      digitalWrite(LED_PIN, ledOn ? HIGH : LOW);
      Serial.printf("[GW <- 0x510 LOW ] Sang=%u%% (raw=%u) -> LED %s\n",
                    brightPct, lightRaw, ledOn ? "ON" : "OFF");
    }
  }

  if (alarmActive && (millis() - lastAlarmMs > 350)) {
    alarmActive = false;
    digitalWrite(BUZZER_PIN, HIGH);
    dirtyDisplay = true;
  }

  if (dirtyDisplay && (millis() - lastDrawMs >= 200)) {
    lastDrawMs = millis();
    dirtyDisplay = false;
    drawDisplay();
  }
}
