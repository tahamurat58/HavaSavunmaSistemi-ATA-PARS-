/*
 * ============================================================================
 * ATA-PARS Hava Savunma Sistemi - ESP32-CAM Düşük Isınmalı Canlı Wi-Fi Yayını
 * ============================================================================
 * Donanım: AI-Thinker ESP32-CAM (OV2640)
 * Çalışma Modu: Ev Wi-Fi'si (STA Modu)
 *
 * Yayın Adresleri (Bağlandıktan sonra Seri Monitör'de IP adresi yazar):
 *   - Canlı MJPEG Akışı (Python / wasd_kontrol.py / main.py için):
 *       http://<ESP32_IP>:81/stream
 *       veya http://atapars.local:81/stream
 *   - Tarayıcı Önizleme Sayfası:
 *       http://<ESP32_IP>/
 *   - Tek Kare Fotoğraf:
 *       http://<ESP32_IP>/capture
 *
 * ISINMA VE RENK KAYMASI AZALTMA ÖNLEMLERİ:
 *   1) CPU frekansı 240 MHz yerine 160 MHz'de çalışır.
 *   2) Wi-Fi çıkış gücü 11 dBm'e düşürülür (ev mesafesinde güçlü sinyal, düşük ısı).
 *   3) Kamera XCLK 16 MHz + VGA (640x480) + JPEG kalite 14 kullanılır.
 *   4) Hedef FPS (~18 FPS) sınırlandırılır; izleyen istemci yokken kamera kare
 *      çekmez (boşta ısınmaz).
 *   5) CAMERA_GRAB_LATEST ile her zaman en taze kare gönderilir (düşük gecikme).
 *   6) Parlak Flash LED (GPIO 4) kesinlikle kapalı tutulur.
 *
 * ARDUINO IDE YÜKLEME AYARLARI:
 *   - Kart             : AI Thinker ESP32-CAM
 *   - CPU Frequency    : 160MHz (WiFi/BT) (veya kod içinden otomatik ayarlanır)
 *   - Partition Scheme : Huge APP (3MB No OTA/1MB SPIFFS)
 *   - Yüklerken IO0 -> GND bağlayın; yükleme bitince IO0 kablosunu SÖKÜP
 *     ESP32-CAM üzerindeki RESET tuşuna basın.
 *
 * ÖNEMLİ BAĞLANTI NOTU (ÇALIŞMA ZAMANI):
 *   - Yükleme bittikten sonra ESP32-CAM'in TX/RX kablolarını Arduino Uno'dan
 *     MUTLAKA SÖKÜN! Çalışırken ESP32-CAM yalnızca 5V + GND besleme alır;
 *     görüntüyü Wi-Fi üzerinden PC'ye gönderir, Arduino Uno ise USB'den
 *     servoları ve lazeri sürer.
 * ============================================================================
 */

#include <Arduino.h>
#include <WiFi.h>
#include <ESPmDNS.h>
#include "esp_camera.h"
#include "esp_http_server.h"

// ============================================================================
// 1. KULLANICI WI-FI VE KAMERA AYARLARI (BURAYI KENDİ AĞINIZA GÖRE DÜZENLEYİN)
// ============================================================================
const char* WIFI_SSID     = "WIFI_ADINIZ";      // <-- 2.4 GHz Wi-Fi adınızı yazın
const char* WIFI_PASSWORD = "WIFI_SIFRENIZ";    // <-- Wi-Fi şifrenizi yazın

// Yerel ağ alan adı: http://atapars.local:81/stream şeklinde erişim sağlar
const char* MDNS_HOSTNAME = "atapars";

// Opsiyonel: Sabit IP kullanmak isterseniz true yapıp ağınıza göre ayarlayın
#define USE_STATIC_IP false
#if USE_STATIC_IP
IPAddress LOCAL_IP(192, 168, 1, 180);
IPAddress GATEWAY(192, 168, 1, 1);
IPAddress SUBNET(255, 255, 255, 0);
#endif

// Görüntü yönü (kamera ters monte edildiyse true yapın)
const bool CAMERA_VFLIP   = false;
const bool CAMERA_HMIRROR = false;

// Hedef kare hızı sınırı (15-20 FPS: akıcı canlı görüntü + düşük ısınma)
const uint32_t FRAME_INTERVAL_MS = 55;  // ~18 FPS

// Wi-Fi TX gücü: WIFI_POWER_11dBm (serin) | WIFI_POWER_15dBm (uzak modem için)
const wifi_power_t WIFI_TX_POWER = WIFI_POWER_11dBm;

// ============================================================================
// 2. AI-THINKER ESP32-CAM PIN TANIMLARI (DEĞİŞTİRMEYİN)
// ============================================================================
#define PWDN_GPIO_NUM     32
#define RESET_GPIO_NUM    -1
#define XCLK_GPIO_NUM      0
#define SIOD_GPIO_NUM     26
#define SIOC_GPIO_NUM     27

#define Y9_GPIO_NUM       35
#define Y8_GPIO_NUM       34
#define Y7_GPIO_NUM       39
#define Y6_GPIO_NUM       36
#define Y5_GPIO_NUM       21
#define Y4_GPIO_NUM       19
#define Y3_GPIO_NUM       18
#define Y2_GPIO_NUM        5
#define VSYNC_GPIO_NUM    25
#define HREF_GPIO_NUM     23
#define PCLK_GPIO_NUM     22

#define FLASH_LED_PIN      4   // Parlak beyaz LED (kapalı tutulur)
#define STATUS_LED_PIN    33   // Kart üstü küçük kırmızı LED (aktif LOW)

// ============================================================================
// 3. HTTP MJPEG AKIŞ SABİTLERİ VE SUNUCULAR
// ============================================================================
#define PART_BOUNDARY "123456789000000000000987654321"
static const char* STREAM_CONTENT_TYPE =
    "multipart/x-mixed-replace;boundary=" PART_BOUNDARY;
static const char* STREAM_BOUNDARY = "\r\n--" PART_BOUNDARY "\r\n";
static const char* STREAM_PART =
    "Content-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n";

httpd_handle_t index_httpd  = nullptr;
httpd_handle_t stream_httpd = nullptr;

// ============================================================================
// 4. HTTP İŞLEYİCİLERİ (ANA SAYFA, TEK KARE, CANLI MJPEG AKIŞI)
// ============================================================================
static esp_err_t index_handler(httpd_req_t* req) {
  static const char html[] =
      "<!doctype html><html><head><meta charset='utf-8'>"
      "<title>ATA-PARS ESP32-CAM</title>"
      "<style>body{background:#12161d;color:#eef2f7;font-family:sans-serif;"
      "text-align:center;margin:20px;}img{max-width:100%;border:2px solid #4cc9f0;"
      "border-radius:8px;}</style></head><body>"
      "<h2>ATA-PARS Canli Kamera (ESP32-CAM)</h2>"
      "<p>Stream URL: <code id='u'></code></p>"
      "<img id='cam' src=''/>"
      "<script>"
      "var s='http://'+location.hostname+':81/stream';"
      "document.getElementById('u').textContent=s;"
      "document.getElementById('cam').src=s;"
      "</script></body></html>";
  httpd_resp_set_type(req, "text/html");
  return httpd_resp_send(req, html, HTTPD_RESP_USE_STRLEN);
}

static esp_err_t capture_handler(httpd_req_t* req) {
  camera_fb_t* fb = esp_camera_fb_get();
  if (!fb) {
    httpd_resp_send_500(req);
    return ESP_FAIL;
  }
  httpd_resp_set_type(req, "image/jpeg");
  httpd_resp_set_hdr(req, "Content-Disposition", "inline; filename=capture.jpg");
  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  esp_err_t res = httpd_resp_send(req, (const char*)fb->buf, fb->len);
  esp_camera_fb_return(fb);
  return res;
}

static esp_err_t stream_handler(httpd_req_t* req) {
  esp_err_t res = httpd_resp_set_type(req, STREAM_CONTENT_TYPE);
  if (res != ESP_OK) {
    return res;
  }
  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store, no-cache, must-revalidate");

  char part_buf[64];
  uint32_t last_frame_ms = 0;

  while (true) {
    // Hedef FPS sınırı (sensörü ve Wi-Fi'ı aşırı ısıtmamak için)
    uint32_t now_ms = millis();
    if (last_frame_ms != 0 && (now_ms - last_frame_ms) < FRAME_INTERVAL_MS) {
      delay(FRAME_INTERVAL_MS - (now_ms - last_frame_ms));
    }
    last_frame_ms = millis();

    camera_fb_t* fb = esp_camera_fb_get();
    if (!fb) {
      Serial.println("[UYARI] Kameradan kare alinamadi!");
      delay(50);
      continue;
    }

    size_t hlen = snprintf(part_buf, sizeof(part_buf), STREAM_PART, (unsigned int)fb->len);
    res = httpd_resp_send_chunk(req, STREAM_BOUNDARY, strlen(STREAM_BOUNDARY));
    if (res == ESP_OK) {
      res = httpd_resp_send_chunk(req, part_buf, hlen);
    }
    if (res == ESP_OK) {
      res = httpd_resp_send_chunk(req, (const char*)fb->buf, fb->len);
    }

    esp_camera_fb_return(fb);

    if (res != ESP_OK) {
      // İstemci bağlantıyı kapattı -> döngüden çık (boşta kare çekilmez!)
      break;
    }
  }
  return res;
}

void startCameraServers() {
  // Port 80: Önizleme sayfası ve tek kare (/capture)
  httpd_config_t config = HTTPD_DEFAULT_CONFIG();
  config.server_port = 80;
  config.ctrl_port   = 32768;

  httpd_uri_t index_uri = {
      .uri = "/", .method = HTTP_GET, .handler = index_handler, .user_ctx = nullptr};
  httpd_uri_t capture_uri = {
      .uri = "/capture", .method = HTTP_GET, .handler = capture_handler, .user_ctx = nullptr};

  if (httpd_start(&index_httpd, &config) == ESP_OK) {
    httpd_register_uri_handler(index_httpd, &index_uri);
    httpd_register_uri_handler(index_httpd, &capture_uri);
  }

  // Port 81: Düşük gecikmeli canlı MJPEG akışı (/stream)
  httpd_config_t stream_cfg = HTTPD_DEFAULT_CONFIG();
  stream_cfg.server_port = 81;
  stream_cfg.ctrl_port   = 32769;

  httpd_uri_t stream_uri = {
      .uri = "/stream", .method = HTTP_GET, .handler = stream_handler, .user_ctx = nullptr};

  if (httpd_start(&stream_httpd, &stream_cfg) == ESP_OK) {
    httpd_register_uri_handler(stream_httpd, &stream_uri);
  }
}

// ============================================================================
// 5. KAMERA BAŞLATMA (OV2640 - DÜŞÜK ISINMA VE DÜŞÜK GECİKME AYARLARI)
// ============================================================================
bool initCamera() {
  camera_config_t config;
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer   = LEDC_TIMER_0;
  config.pin_d0       = Y2_GPIO_NUM;
  config.pin_d1       = Y3_GPIO_NUM;
  config.pin_d2       = Y4_GPIO_NUM;
  config.pin_d3       = Y5_GPIO_NUM;
  config.pin_d4       = Y6_GPIO_NUM;
  config.pin_d5       = Y7_GPIO_NUM;
  config.pin_d6       = Y8_GPIO_NUM;
  config.pin_d7       = Y9_GPIO_NUM;
  config.pin_xclk     = XCLK_GPIO_NUM;
  config.pin_pclk     = PCLK_GPIO_NUM;
  config.pin_vsync    = VSYNC_GPIO_NUM;
  config.pin_href     = HREF_GPIO_NUM;
  config.pin_sccb_sda = SIOD_GPIO_NUM;
  config.pin_sccb_scl = SIOC_GPIO_NUM;
  config.pin_pwdn     = PWDN_GPIO_NUM;
  config.pin_reset    = RESET_GPIO_NUM;

  // 16 MHz XCLK: 20 MHz'e göre OV2640 daha serin ve renk kayması daha az olur
  config.xclk_freq_hz = 16000000;
  config.pixel_format = PIXFORMAT_JPEG;

  if (psramFound()) {
    config.frame_size   = FRAMESIZE_VGA;       // 640x480 (YOLO ve canlı izleme için ideal)
    config.jpeg_quality = 14;                  // 10-63 (düşük = daha kaliteli, 14 dengeli)
    config.fb_count     = 2;
    config.fb_location  = CAMERA_FB_IN_PSRAM;
    config.grab_mode    = CAMERA_GRAB_LATEST;  // Eski tampon kareleri at -> anlık görüntü!
  } else {
    config.frame_size   = FRAMESIZE_QVGA;      // 320x240 (PSRAM yoksa güvenli yedek)
    config.jpeg_quality = 16;
    config.fb_count     = 1;
    config.fb_location  = CAMERA_FB_IN_DRAM;
    config.grab_mode    = CAMERA_GRAB_WHEN_EMPTY;
  }

  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("[HATA] Kamera baslatilamadi! Kod: 0x%x\n", err);
    return false;
  }

  sensor_t* s = esp_camera_sensor_get();
  if (s != nullptr) {
    s->set_vflip(s, CAMERA_VFLIP ? 1 : 0);
    s->set_hmirror(s, CAMERA_HMIRROR ? 1 : 0);
    // Beyaz dengesi ve renk kararlılığı (ısınmaya bağlı renk kaymasını dengeler)
    s->set_whitebal(s, 1);
    s->set_awb_gain(s, 1);
    s->set_exposure_ctrl(s, 1);
    s->set_aec2(s, 1);
    s->set_gain_ctrl(s, 1);
    s->set_lenc(s, 1);
  }
  return true;
}

// ============================================================================
// 6. WI-FI BAĞLANTISI (EV WI-FI - STA MODU)
// ============================================================================
void connectWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);  // Anlık görüntü için Wi-Fi uyku gecikmesini kapat

#if USE_STATIC_IP
  WiFi.config(LOCAL_IP, GATEWAY, SUBNET);
#endif

  Serial.printf("[BILGI] Ev Wi-Fi agina baglaniliyor: %s\n", WIFI_SSID);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  WiFi.setTxPower(WIFI_TX_POWER);

  uint32_t startMs = millis();
  while (WiFi.status() != WL_CONNECTED) {
    delay(300);
    Serial.print('.');
    // Bağlanırken arka kırmızı LED yavaşça yanıp sönsün
    digitalWrite(STATUS_LED_PIN, !digitalRead(STATUS_LED_PIN));
    if ((millis() - startMs) > 20000UL) {
      Serial.println("\n[UYARI] Baglanti zaman asimi, yeniden deneniyor...");
      WiFi.disconnect();
      WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
      startMs = millis();
    }
  }
  digitalWrite(STATUS_LED_PIN, HIGH);  // Bağlanınca LED'i söndür (aktif LOW)

  if (MDNS.begin(MDNS_HOSTNAME)) {
    MDNS.addService("http", "tcp", 80);
    MDNS.addService("http", "tcp", 81);
  }

  Serial.println("\n====================================================");
  Serial.println("[HAZIR] ATA-PARS ESP32-CAM Ev Wi-Fi Baglantisi OK!");
  Serial.print("  IP Adresi        : ");
  Serial.println(WiFi.localIP());
  Serial.print("  Canli Yayin URL  : http://");
  Serial.print(WiFi.localIP());
  Serial.println(":81/stream");
  Serial.printf("  Alternatif URL   : http://%s.local:81/stream\n", MDNS_HOSTNAME);
  Serial.print("  Tarayici Testi   : http://");
  Serial.println(WiFi.localIP());
  Serial.println("====================================================");
}

// ============================================================================
// 7. SETUP & LOOP
// ============================================================================
void setup() {
  // Daha serin çalışma için CPU'yu 160 MHz'e ayarla
  setCpuFrequencyMhz(160);

  // Flash LED'i kesinlikle kapalı tut
  pinMode(FLASH_LED_PIN, OUTPUT);
  digitalWrite(FLASH_LED_PIN, LOW);

  pinMode(STATUS_LED_PIN, OUTPUT);
  digitalWrite(STATUS_LED_PIN, HIGH);

  Serial.begin(115200);
  Serial.setDebugOutput(false);
  delay(200);
  Serial.println("\n[BILGI] ATA-PARS ESP32-CAM baslatiliyor (160 MHz)...");

  if (!initCamera()) {
    Serial.println("[HATA] Kamera baslatilamadigi icin 5 sn sonra yeniden baslatilacak...");
    delay(5000);
    ESP.restart();
  }

  connectWifi();
  startCameraServers();
}

void loop() {
  // Wi-Fi düşerse otomatik tekrar bağlan
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("[UYARI] Wi-Fi baglantisi koptu, yeniden baglaniliyor...");
    connectWifi();
  }
  delay(2000);
}
