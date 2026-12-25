/*
 * ============================================================================
 * ATA-PARS Hava Savunma Sistemi - Çift MG996R 360° + Lazer + Pasif Buzzer (Uno)
 * ============================================================================
 * Donanım Bağlantı Düzeni (Arduino Uno):
 *   - Alt Servo (PAN  / Sağ-Sol)     : MG996R 360° -> Pin D10 (~10)
 *   - Üst Servo (TILT / Yukarı-Aşağı): MG996R 360° -> Pin D9  (~9)
 *   - 5V Lazer Modülü (KY-008)       : S -> Pin D7, orta -> 5V, '-' -> GND
 *   - Pasif Buzzer                   : (+) -> Pin D8 (öneri: 100-330 ohm direnç),
 *                                      (-) -> GND (ortak toprak)
 *
 * Zamanlayıcı (Timer) Uyumluluğu:
 *   Servo.h (D9, D10) Timer1'i, tone() (D8) Timer2'yi kullanır -> SIFIR çakışma!
 *
 * Seri Port Protokolü (115200 baud):
 *   1) Canlı kontrol paketi:
 *        K,<panDir>,<tiltDir>,<panSpeed>,<tiltSpeed>,<laser>,<buzzer>\n
 *          panDir    : -1 (sol), 0 (dur), +1 (sağ)
 *          tiltDir   : +1 (yukarı), 0 (dur), -1 (aşağı)
 *          panSpeed  : 5..45
 *          tiltSpeed : 5..35
 *          laser     : 0 (kapalı), 1 (açık)
 *          buzzer    : 0 = Sessiz
 *                      1 = El / Düşman Tespit (yükselen radar çift bip: 880->1175 Hz)
 *                      2 = Hedef Kilitlendi   (keskin çift kilit tonu: 1568->1760 Hz)
 *                      3 = Lazer Atışı        (ciddi askeri atış uyarısı: 2400 Hz hızlı darbe / sürekli)
 *   2) Acil durdur          : X\n veya R\n
 *   3) Tek harf hızlı test  : w / s / a / d / l / z (buzzer test) / x
 *
 * GÜVENLİK ÖZELLİKLERİ:
 *   - 250 ms Watchdog: Bağlantı koparsa her iki 360° servo, lazer ve buzzer ANINDA durur.
 *   - 50 ms Detach: Duran 360° servonun PWM sinyali kesilerek sıfır kayma/vızıldama sağlanır.
 *   - loop() içinde HİÇBİR YERDE delay() yoktur -> anlık tepki, akıcı tonlama.
 * ============================================================================
 */

#include <Servo.h>

// ============================================================================
// KULLANICI AYARLARI
// ============================================================================
const unsigned long BAUD_RATE = 115200;

// Pin tanımları
const uint8_t PIN_UST_TILT = 9;   // Üst eksen -> MG996R 360° (W: yukarı, S: aşağı)
const uint8_t PIN_ALT_PAN  = 10;  // Alt eksen -> MG996R 360° (A: sol, D: sağ)
const uint8_t PIN_LASER    = 7;   // 5V Lazer  -> S: D7, orta: 5V, '-': GND
const uint8_t PIN_BUZZER   = 8;   // Pasif Buzzer -> (+): D8, (-): GND

// Yön tersleme (donanım montajına göre kalıcı tersleme gerekirse true yapın)
const bool INVERT_PAN  = false;
const bool INVERT_TILT = false;

// --- ALT SERVO (MG996R 360° - Pin 10) AYARLARI ---
const int PAN_STOP          = 90;  // Tam durma noktası (hafif kayma varsa 88..92 deneyin)
const int PAN_DEFAULT_SPEED = 20;
const int PAN_MIN_SPEED     = 5;
const int PAN_MAX_SPEED     = 45;

// --- ÜST SERVO (MG996R 360° - Pin 9) AYARLARI ---
const int TILT_STOP          = 90;  // Tam durma noktası (hafif kayma varsa 88..92 deneyin)
const int TILT_DEFAULT_SPEED = 14;
const int TILT_MIN_SPEED     = 5;
const int TILT_MAX_SPEED     = 35;

// Durduktan sonra vızıldamayı/kaymayı kesmek için detach gecikmesi (ms)
const unsigned long DETACH_DELAY_MS = 50UL;

// Güvenlik zaman aşımı: 250 ms boyunca komut gelmezse her şeyi durdur
const unsigned long WATCHDOG_TIMEOUT_MS = 250UL;

// Lazer atış sesi stili (mod = 3):
//   false -> Ciddi hızlı askeri darbe (2400 Hz, 45 ms açık / 35 ms kapalı) [önerilen]
//   true  -> Kesintisiz düz uyarı tonu (2400 Hz sürekli)
#define LASER_TONE_CONTINUOUS false
const unsigned int LASER_FIRE_FREQ_HZ = 2400;

// Telemetri gönderim aralığı (ms)
const unsigned long STATUS_INTERVAL_MS = 200UL;

// ============================================================================
// 360° SERVO EKSEN DURUM YAPISI
// ============================================================================
struct ContinuousAxis {
  Servo servo;
  uint8_t pin;
  int stopAngle;
  int minSpeed;
  int maxSpeed;
  bool invert;

  bool attached;
  int logicalDir;
  int appliedDir;
  int appliedSpeed;
  bool pendingDetach;
  unsigned long stopMs;

  void begin(uint8_t servoPin, int stopVal, int minSpd, int maxSpd, bool inv) {
    pin = servoPin;
    stopAngle = stopVal;
    minSpeed = minSpd;
    maxSpeed = maxSpd;
    invert = inv;

    attached = false;
    logicalDir = 0;
    appliedDir = 0;
    appliedSpeed = minSpd;
    pendingDetach = false;
    stopMs = 0;

    servo.attach(pin);
    servo.write(stopAngle);
    delay(40);
    servo.detach();
  }

  void apply(int dir, int speed) {
    dir = constrain(dir, -1, 1);
    speed = constrain(speed, minSpeed, maxSpeed);
    logicalDir = dir;

    int effectiveDir = invert ? -dir : dir;

    if (effectiveDir == 0) {
      if (appliedDir != 0 || (attached && !pendingDetach)) {
        appliedDir = 0;
        if (attached) {
          servo.write(stopAngle);
          pendingDetach = true;
          stopMs = millis();
        }
      }
      return;
    }

    pendingDetach = false;
    bool wasAttached = attached;
    if (!attached) {
      servo.attach(pin);
      attached = true;
    }

    if (!wasAttached || effectiveDir != appliedDir || speed != appliedSpeed) {
      int pwmAngle = constrain(stopAngle + (effectiveDir * speed), 0, 180);
      servo.write(pwmAngle);
      appliedDir = effectiveDir;
      appliedSpeed = speed;
    }
  }

  void updateDetach() {
    if (pendingDetach && attached) {
      if ((millis() - stopMs) >= DETACH_DELAY_MS) {
        servo.detach();
        attached = false;
        pendingDetach = false;
      }
    }
  }
};

// ============================================================================
// NON-BLOCKING PASİF BUZZER SES MOTORU (millis() TABANLI — delay() YOK!)
// ============================================================================
// Modlar:
//   0 = Sessiz
//   1 = El / Düşman Tespit (yükselen radar çift bip: 880 Hz -> 1175 Hz)
//   2 = Hedef Kilitlendi   (keskin çift kilit tonu: 1568 Hz -> 1760 Hz)
//   3 = Lazer Atışı        (ciddi askeri 2400 Hz hızlı darbe veya sürekli ton)
// ============================================================================
int  currentBuzzerMode = 0;
uint8_t buzzerStage    = 0;
unsigned long buzzerStageMs = 0;
bool buzzerSilentNow   = true;

void silenceBuzzer() {
  if (!buzzerSilentNow) {
    noTone(PIN_BUZZER);
    buzzerSilentNow = true;
  }
}

void playTone(unsigned int freqHz) {
  tone(PIN_BUZZER, freqHz);
  buzzerSilentNow = false;
}

void setBuzzerMode(int mode) {
  mode = constrain(mode, 0, 3);
  if (mode == currentBuzzerMode) {
    return;
  }
  currentBuzzerMode = mode;
  buzzerStage = 0;
  buzzerStageMs = millis();

  if (mode == 0) {
    silenceBuzzer();
  } else if (mode == 1) {
    // El tespit: anında 1. radar notasıyla başla (880 Hz)
    playTone(880);
  } else if (mode == 2) {
    // Kilitlendi: keskin kilit notasıyla başla (1568 Hz)
    playTone(1568);
  } else if (mode == 3) {
    // Lazer atışı: ciddi, keskin sabit frekanslı askeri atış uyarısı
    playTone(LASER_FIRE_FREQ_HZ);
  }
}

void updateBuzzer() {
  unsigned long now = millis();
  unsigned long elapsed = now - buzzerStageMs;

  switch (currentBuzzerMode) {
    case 0:  // Sessiz
      silenceBuzzer();
      break;

    case 1:  // EL / DÜŞMAN TESPİT — Yükselen Radar Çift Bipi (880 -> 1175 Hz)
      if (buzzerStage == 0 && elapsed >= 70UL) {
        playTone(1175);
        buzzerStage = 1;
        buzzerStageMs = now;
      } else if (buzzerStage == 1 && elapsed >= 85UL) {
        silenceBuzzer();
        buzzerStage = 2;
        buzzerStageMs = now;
      } else if (buzzerStage == 2 && elapsed >= 620UL) {
        playTone(880);
        buzzerStage = 0;
        buzzerStageMs = now;
      }
      break;

    case 2:  // HEDEF KİLİTLENDİ — Keskin Kilit Tonu (1568 -> 1760 Hz)
      if (buzzerStage == 0 && elapsed >= 55UL) {
        silenceBuzzer();
        buzzerStage = 1;
        buzzerStageMs = now;
      } else if (buzzerStage == 1 && elapsed >= 55UL) {
        playTone(1760);
        buzzerStage = 2;
        buzzerStageMs = now;
      } else if (buzzerStage == 2 && elapsed >= 65UL) {
        silenceBuzzer();
        buzzerStage = 3;
        buzzerStageMs = now;
      } else if (buzzerStage == 3 && elapsed >= 260UL) {
        playTone(1568);
        buzzerStage = 0;
        buzzerStageMs = now;
      }
      break;

    case 3:  // LAZER ATIŞI — Ciddi Askeri Atış Uyarısı (2400 Hz hızlı kesik darbe / sürekli)
#if LASER_TONE_CONTINUOUS
      if (buzzerSilentNow) {
        playTone(LASER_FIRE_FREQ_HZ);
      }
#else
      if (buzzerStage == 0 && elapsed >= 45UL) {
        silenceBuzzer();
        buzzerStage = 1;
        buzzerStageMs = now;
      } else if (buzzerStage == 1 && elapsed >= 35UL) {
        playTone(LASER_FIRE_FREQ_HZ);
        buzzerStage = 0;
        buzzerStageMs = now;
      }
#endif
      break;
  }
}

void playStartupChime() {
  // Açılışta buzzer'ın sağlam olduğunu gösteren kısa 3 notalı hazır melodisi
  tone(PIN_BUZZER, 660);  delay(60);
  tone(PIN_BUZZER, 880);  delay(60);
  tone(PIN_BUZZER, 1320); delay(90);
  noTone(PIN_BUZZER);
  buzzerSilentNow = true;
}

// ============================================================================
// İÇ DURUM DEĞİŞKENLERİ
// ============================================================================
ContinuousAxis panAxis;   // Pin 10 -> Alt MG996R 360° (A/D)
ContinuousAxis tiltAxis;  // Pin 9  -> Üst MG996R 360° (W/S)

int currentLaser = 0;

char    rxBuffer[56];
uint8_t rxIndex = 0;
unsigned long lastCommandMs = 0;
unsigned long lastStatusMs  = 0;

void sendStatus() {
  Serial.print(F("STAT,"));
  Serial.print(panAxis.logicalDir);
  Serial.print(',');
  Serial.print(tiltAxis.logicalDir);
  Serial.print(',');
  Serial.println(currentLaser);
  lastStatusMs = millis();
}

void applyLaser(int laserState) {
  int safeLaser = (laserState == 1) ? 1 : 0;
  if (safeLaser != currentLaser) {
    currentLaser = safeLaser;
    digitalWrite(PIN_LASER, currentLaser == 1 ? HIGH : LOW);
  }
}

void applyFailSafe() {
  bool hadActivity =
      (panAxis.logicalDir != 0 || tiltAxis.logicalDir != 0 ||
       currentLaser != 0 || currentBuzzerMode != 0);
  panAxis.apply(0, PAN_DEFAULT_SPEED);
  tiltAxis.apply(0, TILT_DEFAULT_SPEED);
  applyLaser(0);
  setBuzzerMode(0);
  if (hadActivity) {
    sendStatus();
  }
}

// ============================================================================
// SERİ KOMUT AYRIŞTIRMA
// ============================================================================
void parseCommand(const char* line) {
  if (line[0] == '\0') {
    return;
  }

  // 1) Canlı kontrol paketi: K,<panDir>,<tiltDir>,<panSpeed>,<tiltSpeed>,<laser>,<buzzer>
  if (line[0] == 'K' && line[1] == ',') {
    int panDir    = 0;
    int tiltDir   = 0;
    int panSpeed  = PAN_DEFAULT_SPEED;
    int tiltSpeed = TILT_DEFAULT_SPEED;
    int laser     = 0;
    int buzzer    = -1;

    int matched = sscanf(
        line + 2, "%d,%d,%d,%d,%d,%d",
        &panDir, &tiltDir, &panSpeed, &tiltSpeed, &laser, &buzzer);

    if (matched == 4) {
      // Eski 4 parametreli format: 4. değer lazerdir
      laser = tiltSpeed;
      tiltSpeed = TILT_DEFAULT_SPEED;
      buzzer = (laser == 1) ? 3 : 0;
    } else if (matched == 5) {
      // Eski 5 parametreli format: lazer açıksa otomatik lazer tonu çal
      buzzer = (laser == 1) ? 3 : 0;
    } else if (matched < 2) {
      return;
    }

    int prevPan = panAxis.logicalDir;
    int prevTilt = tiltAxis.logicalDir;
    int prevLaser = currentLaser;

    panAxis.apply(panDir, panSpeed);
    tiltAxis.apply(tiltDir, tiltSpeed);
    applyLaser(laser);
    setBuzzerMode(buzzer < 0 ? 0 : buzzer);
    lastCommandMs = millis();

    if (prevPan != panAxis.logicalDir || prevTilt != tiltAxis.logicalDir ||
        prevLaser != currentLaser) {
      sendStatus();
    }
    return;
  }

  // 2) Seri Monitör'den tek harfle hızlı test (w/s/a/d/l/z/x)
  if (line[1] == '\0') {
    char ch = line[0];
    if (ch == 'w' || ch == 'W') {
      tiltAxis.apply(1, TILT_DEFAULT_SPEED);
      lastCommandMs = millis();
      sendStatus();
    } else if (ch == 's' || ch == 'S') {
      tiltAxis.apply(-1, TILT_DEFAULT_SPEED);
      lastCommandMs = millis();
      sendStatus();
    } else if (ch == 'a' || ch == 'A') {
      panAxis.apply(-1, PAN_DEFAULT_SPEED);
      lastCommandMs = millis();
      sendStatus();
    } else if (ch == 'd' || ch == 'D') {
      panAxis.apply(1, PAN_DEFAULT_SPEED);
      lastCommandMs = millis();
      sendStatus();
    } else if (ch == 'l' || ch == 'L') {
      int nextLaser = (currentLaser == 1) ? 0 : 1;
      applyLaser(nextLaser);
      setBuzzerMode(nextLaser == 1 ? 3 : 0);
      lastCommandMs = millis();
      sendStatus();
    } else if (ch == 'z' || ch == 'Z') {
      // Buzzer modlarını sırayla test et (1 -> 2 -> 3 -> 0)
      setBuzzerMode((currentBuzzerMode + 1) % 4);
      lastCommandMs = millis();
    } else if (ch == 'x' || ch == 'X' || ch == 'r' || ch == 'R' || ch == ' ') {
      applyFailSafe();
      lastCommandMs = millis();
    }
  }
}

void readSerialNonBlocking() {
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\r') {
      continue;
    }
    if (c == '\n') {
      if (rxIndex > 0) {
        rxBuffer[rxIndex] = '\0';
        parseCommand(rxBuffer);
        rxIndex = 0;
      }
    } else if (rxIndex < sizeof(rxBuffer) - 1) {
      rxBuffer[rxIndex++] = c;
    } else {
      rxIndex = 0;
    }
  }
}

// ============================================================================
// BAŞLATMA (SETUP)
// ============================================================================
void setup() {
  pinMode(PIN_LASER, OUTPUT);
  digitalWrite(PIN_LASER, LOW);

  pinMode(PIN_BUZZER, OUTPUT);
  noTone(PIN_BUZZER);

  // Her iki 360° MG996R servoyu durdur ve detach et
  panAxis.begin(PIN_ALT_PAN, PAN_STOP, PAN_MIN_SPEED, PAN_MAX_SPEED, INVERT_PAN);
  tiltAxis.begin(PIN_UST_TILT, TILT_STOP, TILT_MIN_SPEED, TILT_MAX_SPEED, INVERT_TILT);

  // Kısa açılış hazır sesi (pasif buzzer çalıştığını hemen duyarsınız)
  playStartupChime();

  Serial.begin(BAUD_RATE);
  lastCommandMs = millis();
  lastStatusMs = millis();

  Serial.println(F("READY,ATA-PARS-WASD-DUAL360-BUZZER"));
  sendStatus();
}

// ============================================================================
// ANA DÖNGÜ (LOOP) - delay() YOK
// ============================================================================
void loop() {
  readSerialNonBlocking();

  if ((millis() - lastCommandMs) >= WATCHDOG_TIMEOUT_MS) {
    applyFailSafe();
  }

  panAxis.updateDetach();
  tiltAxis.updateDetach();
  updateBuzzer();

  if ((millis() - lastStatusMs) >= STATUS_INTERVAL_MS) {
    sendStatus();
  }
}
