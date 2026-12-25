/*
 * ============================================================================
 * ATA-PARS Hava Savunma Sistemi Maketi - Arduino Uno Kontrol Kodu
 * ============================================================================
 * Seri Port Protokolü (115200 baud):
 *   Format : PAN,TILT,LASER,BUZZER\n
 *   Örnek  : 90,75,1,2\n
 *     PAN    : 0..180 (yatay servo açısı)
 *     TILT   : 0..180 (dikey servo açısı)
 *     LASER  : 0 = KAPALI, 1 = AÇIK (5V zarar vermeyen işaretleme pointer)
 *     BUZZER : 0 = Sessiz (TARAMA)
 *              1 = Yavaş aralıklı bip (DÜŞMAN TESPİT)
 *              2 = Hızlı bip veya sürekli ton (KİLİTLENDİ)
 *              3 = Tek kısa bip (DOST BALON GÖRÜLDÜ)
 *
 * ÖNEMLİ DONANIM VE GÜVENLİK NOTLARI:
 * 1) SERVO BESLEMESİ:
 *    Servoları ASLA Arduino'nun 5V pininden beslemeyin! İki servo aynı anda
 *    hareket edince akım sıçraması Arduino'yu resetler veya regülatöre zarar
 *    verir. Harici 5V-6V (en az 2A) güç kaynağı kullanın ve harici kaynağın
 *    GND hattı ile Arduino'nun GND pinini MUTLAKA ORTAK BAĞLAYIN (Common GND).
 *
 * 2) LAZER MODÜLÜ SÜRME (AKIM UYARISI):
 *    - KY-008 gibi standart düşük güçlü 5V lazer pointer modülleri (~20-30 mA)
 *      kısa süreli olarak doğrudan D7 pininden sürülebilir (Arduino pin limiti
 *      mutlak maks. 40 mA, önerilen sürekli 20 mA'dır).
 *    - DAHA GÜVENLİ VE ÖNERİLEN YÖNTEM: Lazer modülünüz 30 mA'den fazla
 *      çekiyorsa veya Arduino pinini korumak istiyorsanız bir NPN transistör
 *      (2N2222 / BC547) + 1k ohm baz direnci ile harici 5V'tan sürün:
 *        D7 -> [1k ohm] -> Transistör Baz (B)
 *        Transistör Emiter (E) -> GND
 *        Harici 5V -> Lazer (+) -> Lazer (-) -> Transistör Kolektör (C)
 *
 * 3) ZAMANLAYICI (TIMER) UYUMLULUĞU:
 *    Arduino Uno'da Servo.h kütüphanesi Timer1'i, tone() fonksiyonu Timer2'yi
 *    kullanır. Pan=D9, Tilt=D10, Lazer=D7, Buzzer=D8 seçimi çakışma yaratmaz.
 *
 * 4) WATCHDOG GÜVENLİĞİ:
 *    500 ms boyunca bilgisayardan yeni paket gelmezse (kablo kopması veya
 *    program çökmesi), lazer ve buzzer OTOMATİK kapatılır; servolar son
 *    konumunda sabit kalır.
 * ============================================================================
 */

#include <Servo.h>

// ============================================================================
// KULLANICI YAPILANDIRMA SABİTLERİ (İhtiyacınıza göre buradan düzenleyin)
// ============================================================================
const unsigned long BAUD_RATE = 115200;

// Pin tanımları (D0 ve D1 seri haberleşme içindir, kullanılmaz)
const uint8_t PIN_SERVO_PAN  = 9;   // Yatay (Pan) servo sinyal pini
const uint8_t PIN_SERVO_TILT = 10;  // Dikey (Tilt) servo sinyal pini
const uint8_t PIN_LASER      = 7;   // 5V lazer modülü kontrol pini
const uint8_t PIN_BUZZER     = 8;   // Buzzer pini

// Buzzer tipi seçimi:
//   true  -> PASİF buzzer (tone() ile farklı frekanslarda melodi/bip üretir)
//   false -> AKTİF buzzer (HIGH/LOW verince tek tonda öter)
#define BUZZER_PASSIVE true

// KİLİTLENDİ (kod=2) durumunda buzzer davranışı:
//   false -> Hızlı aralıklı bip (varsayılan)
//   true  -> Sürekli ton
#define LOCK_BUZZER_CONTINUOUS false

// Servo güvenli mekanik açı sınırları (config.py ile uyumlu, 0-180 içi)
const int PAN_MIN     = 15;
const int PAN_MAX     = 165;
const int PAN_CENTER  = 90;

const int TILT_MIN    = 35;
const int TILT_MAX    = 145;
const int TILT_CENTER = 90;

// İletişim kopma güvenlik süresi (milisaniye)
const unsigned long WATCHDOG_TIMEOUT_MS = 500UL;

// Pasif buzzer ses frekansları (Hz)
const unsigned int FREQ_SLOW_BEEP   = 1200;  // Düşman tespit (yavaş bip)
const unsigned int FREQ_FAST_BEEP   = 2400;  // Kilitlendi (hızlı/keskin uyarı)
const unsigned int FREQ_FRIEND_BEEP = 880;   // Dost balon (kısa yumuşak bip)

// Buzzer zamanlamaları (ms) - tamamı millis() tabanlı, delay() YOK
const unsigned long SLOW_ON_MS   = 120UL;
const unsigned long SLOW_OFF_MS  = 480UL;
const unsigned long FAST_ON_MS   = 75UL;
const unsigned long FAST_OFF_MS  = 75UL;
const unsigned long FRIEND_ON_MS = 100UL;

// ============================================================================
// İÇ DURUM DEĞİŞKENLERİ
// ============================================================================
Servo servoPan;
Servo servoTilt;

int currentPan  = PAN_CENTER;
int currentTilt = TILT_CENTER;
int currentLaser = 0;

int currentBuzzerMode = 0;
int lastReceivedBuzzerMode = 0;

// Non-blocking seri port okuma tamponu
char rxBuffer[32];
uint8_t rxIndex = 0;

// Watchdog zaman damgası
unsigned long lastCommandMs = 0;

// Buzzer millis() durum makinesi değişkenleri
bool buzzerOutputOn = false;
unsigned long buzzerLastToggleMs = 0;
bool friendBeepActive = false;
unsigned long friendBeepStartMs = 0;

// ============================================================================
// BUZZER DÜŞÜK SEVİYE YARDIMCI FONKSİYONLARI
// ============================================================================
void startBuzzerTone(unsigned int freqHz) {
#if BUZZER_PASSIVE
  tone(PIN_BUZZER, freqHz);
#else
  (void)freqHz;
  digitalWrite(PIN_BUZZER, HIGH);
#endif
  buzzerOutputOn = true;
}

void stopBuzzerTone() {
#if BUZZER_PASSIVE
  noTone(PIN_BUZZER);
#else
  digitalWrite(PIN_BUZZER, LOW);
#endif
  buzzerOutputOn = false;
}

// ============================================================================
// GÜVENLİK: LAZER VE BUZZER'I ANINDA KAPAT (SERVOLAR SON KONUMDA KALIR)
// ============================================================================
void applyFailSafe() {
  if (currentLaser != 0) {
    currentLaser = 0;
    digitalWrite(PIN_LASER, LOW);
  }
  currentBuzzerMode = 0;
  lastReceivedBuzzerMode = 0;
  friendBeepActive = false;
  if (buzzerOutputOn) {
    stopBuzzerTone();
  }
}

// ============================================================================
// SERİ KOMUT AYRIŞTIRMA VE UYGULAMA ("PAN,TILT,LASER,BUZZER")
// ============================================================================
void parseAndApplyCommand(const char* line) {
  int pan = currentPan;
  int tilt = currentTilt;
  int laser = 0;
  int buzzer = 0;

  // Tam olarak 4 tamsayı gelmediyse bozuk paketi yoksay
  if (sscanf(line, "%d,%d,%d,%d", &pan, &tilt, &laser, &buzzer) != 4) {
    return;
  }

  // Mutlak güvenlik sınırları (0..180 ve mekanik limitler içinde)
  int safePanMin  = max(0, PAN_MIN);
  int safePanMax  = min(180, PAN_MAX);
  int safeTiltMin = max(0, TILT_MIN);
  int safeTiltMax = min(180, TILT_MAX);

  pan    = constrain(pan, safePanMin, safePanMax);
  tilt   = constrain(tilt, safeTiltMin, safeTiltMax);
  laser  = (laser == 1) ? 1 : 0;
  buzzer = constrain(buzzer, 0, 3);

  // Servoları güncelle
  if (pan != currentPan) {
    currentPan = pan;
    servoPan.write(currentPan);
  }
  if (tilt != currentTilt) {
    currentTilt = tilt;
    servoTilt.write(currentTilt);
  }

  // Lazeri güncelle
  if (laser != currentLaser) {
    currentLaser = laser;
    digitalWrite(PIN_LASER, currentLaser == 1 ? HIGH : LOW);
  }

  // Buzzer modunu güncelle
  if (buzzer == 3) {
    // Dost bip kodu (3): yalnızca yeni tetiklemede (kenar algılama) 1 kez kısa çal
    if (lastReceivedBuzzerMode != 3 && !friendBeepActive) {
      friendBeepActive = true;
      friendBeepStartMs = millis();
      startBuzzerTone(FREQ_FRIEND_BEEP);
    }
    currentBuzzerMode = 3;
  } else {
    if (buzzer != currentBuzzerMode) {
      currentBuzzerMode = buzzer;
      friendBeepActive = false;
      buzzerLastToggleMs = millis();
      if (currentBuzzerMode == 0) {
        stopBuzzerTone();
      } else if (currentBuzzerMode == 1) {
        startBuzzerTone(FREQ_SLOW_BEEP);
      } else if (currentBuzzerMode == 2) {
        startBuzzerTone(FREQ_FAST_BEEP);
      }
    }
  }
  lastReceivedBuzzerMode = buzzer;

  // Geçerli komut alındı -> watchdog sayacını sıfırla
  lastCommandMs = millis();
}

// ============================================================================
// NON-BLOCKING SERİ PORT OKUMA (DÖNGÜYÜ ASLA BEKLETMEZ)
// ============================================================================
void readSerialNonBlocking() {
  while (Serial.available() > 0) {
    char c = (char)Serial.read();

    if (c == '\r') {
      continue;  // Windows satır sonu (\r\n) içindeki \r karakterini atla
    }

    if (c == '\n') {
      if (rxIndex > 0) {
        rxBuffer[rxIndex] = '\0';
        parseAndApplyCommand(rxBuffer);
        rxIndex = 0;
      }
    } else if (rxIndex < sizeof(rxBuffer) - 1) {
      rxBuffer[rxIndex++] = c;
    } else {
      // Tampon taşması olursa bozuk satırı sıfırla
      rxIndex = 0;
    }
  }
}

// ============================================================================
// NON-BLOCKING BUZZER DURUM MAKİNESİ (millis() TABANLI)
// ============================================================================
void updateBuzzer() {
  unsigned long now = millis();

  // Dost balon tek kısa bip aktifse süresini takip et
  if (friendBeepActive) {
    if ((now - friendBeepStartMs) >= FRIEND_ON_MS) {
      stopBuzzerTone();
      friendBeepActive = false;
    }
    return;
  }

  switch (currentBuzzerMode) {
    case 0:  // Sessiz (TARAMA)
      if (buzzerOutputOn) {
        stopBuzzerTone();
      }
      break;

    case 1:  // Yavaş aralıklı bip (DÜŞMAN TESPİT)
      if (buzzerOutputOn && (now - buzzerLastToggleMs) >= SLOW_ON_MS) {
        stopBuzzerTone();
        buzzerLastToggleMs = now;
      } else if (!buzzerOutputOn && (now - buzzerLastToggleMs) >= SLOW_OFF_MS) {
        startBuzzerTone(FREQ_SLOW_BEEP);
        buzzerLastToggleMs = now;
      }
      break;

    case 2:  // Hızlı bip veya sürekli ton (KİLİTLENDİ)
#if LOCK_BUZZER_CONTINUOUS
      if (!buzzerOutputOn) {
        startBuzzerTone(FREQ_FAST_BEEP);
      }
#else
      if (buzzerOutputOn && (now - buzzerLastToggleMs) >= FAST_ON_MS) {
        stopBuzzerTone();
        buzzerLastToggleMs = now;
      } else if (!buzzerOutputOn && (now - buzzerLastToggleMs) >= FAST_OFF_MS) {
        startBuzzerTone(FREQ_FAST_BEEP);
        buzzerLastToggleMs = now;
      }
#endif
      break;

    case 3:  // Dost bip tamamlandıysa sessiz bekle
    default:
      if (buzzerOutputOn) {
        stopBuzzerTone();
      }
      break;
  }
}

// ============================================================================
// ARDUINO BAŞLATMA (SETUP)
// ============================================================================
void setup() {
  // 1) İLK İŞ: Lazer ve buzzer'ı başlangıçta kesinlikle KAPALI konuma al
  pinMode(PIN_LASER, OUTPUT);
  digitalWrite(PIN_LASER, LOW);

  pinMode(PIN_BUZZER, OUTPUT);
  stopBuzzerTone();

  // 2) Servoları bağla ve güvenli merkez konumuna getir
  servoPan.attach(PIN_SERVO_PAN);
  servoTilt.attach(PIN_SERVO_TILT);
  servoPan.write(PAN_CENTER);
  servoTilt.write(TILT_CENTER);

  // 3) Seri haberleşmeyi başlat
  Serial.begin(BAUD_RATE);
  lastCommandMs = millis();
}

// ============================================================================
// ANA DÖNGÜ (LOOP) - HİÇBİR YERDE delay() YOKTUR
// ============================================================================
void loop() {
  // 1) Bilgisayardan gelen seri paketleri anlık oku
  readSerialNonBlocking();

  // 2) Watchdog kontrolü: 500 ms boyunca komut gelmezse lazer + buzzer kapat
  if ((millis() - lastCommandMs) >= WATCHDOG_TIMEOUT_MS) {
    applyFailSafe();
  }

  // 3) Buzzer bip zamanlamasını bloklamadan yürüt
  updateBuzzer();
}
