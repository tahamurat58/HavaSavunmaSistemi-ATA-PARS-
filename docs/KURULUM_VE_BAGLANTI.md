# 2. Kurulum, Bağlantı Şeması, Kalibrasyon ve Sorun Giderme

---

## 2.1. Proje Varsayımları

Donanım listesinde belirtilmeyen iki parametre için aşağıdaki güvenli varsayımlar yapılmıştır (hepsi tek satırla değiştirilebilir):

1. **Pin Numaraları (Arduino Uno):**
   - **Servo PAN (Yatay):** `D9`
   - **Servo TILT (Dikey):** `D10`
   - **5V Lazer Modülü:** `D7`
   - **Buzzer:** `D8`
   - *(D0 ve D1 pinleri USB seri haberleşmeye ayrıldığı için kullanılmaz. `Servo.h` Timer1'i, `tone()` Timer2'yi kullandığı için bu pin diziliminde hiçbir zamanlayıcı çakışması yoktur.)*
2. **Buzzer Tipi:**
   - Varsayılan olarak **PASİF buzzer** (`#define BUZZER_PASSIVE true`) seçilmiştir (farklı frekanslarda net uyarı sesleri üretir).
   - Elinizdeki **AKTİF buzzer** ise `arduino/hava_savunma/hava_savunma.ino` dosyasının en üstündeki satırı `#define BUZZER_PASSIVE false` yapmanız yeterlidir.

---

## 2.2. Adım Adım Kurulum ve Çalıştırma (Windows)

### A) Python Ortamının Kurulumu (Python 3.10+)

PowerShell'i proje klasöründe (`c:\Projelerim\ATA-PARS`) açın:

```powershell
# 1. Sanal ortam oluştur (önerilir)
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Gerekli kütüphaneleri kur
pip install --upgrade pip
pip install -r requirements.txt
```

*(NVIDIA GPU'nuz varsa, CUDA destekli PyTorch kurulumu için https://pytorch.org adresinden uygun `pip install torch torchvision ...` komutunu çalıştırın.)*

### B) Arduino Uno Kodunun Yüklenmesi

1. **Arduino IDE**'yi açın ve `arduino/hava_savunma/hava_savunma.ino` dosyasını açın.
2. Gerekirse en üstteki `PIN_*`, `BUZZER_PASSIVE` veya açı limitlerini düzenleyin.
3. **Araçlar -> Kart -> Arduino Uno** ve doğru **Port (COMx)** seçimini yapın.
4. **Yükle (Upload)** butonuna basın.
5. Yükleme bittikten sonra **Arduino IDE Seri Monitörü MUTLAKA KAPATIN** (açık kalırsa Python COM porta bağlanamaz).

### C) Model Eğitimi (veya Hazır Test)

- **YOLO Eğitimi:** `dataset/` klasörünü doldurduktan sonra:
  ```powershell
  python train.py
  ```
  Eğitim bitince en iyi model otomatik olarak `models/best.pt` konumuna kopyalanır.

- **Donanımsız Hızlı Test (Simülasyon Modu):**
  - Eğitilmiş `models/best.pt` varsa:
    ```powershell
    python main.py --sim
    ```
  - Henüz model eğitmediyseniz (sadece webcam + sarı/yeşil balonla anında denemek için):
    ```powershell
    python main.py --sim --hsv-demo
    ```
  - Video dosyasıyla test:
    ```powershell
    python main.py --sim --source ornek_video.mp4
    ```

- **Gerçek Donanım ile Çalıştırma:**
  1. Önce lazer kapalı mekanik test yapın (`--no-laser`):
     ```powershell
     python main.py --hardware --port COM3 --no-laser
     ```
  2. Servoların doğru yöne döndüğünü ve titremediğini doğruladıktan sonra tam sistemi başlatın:
     ```powershell
     python main.py --hardware --port COM3
     ```
     *(Ayrıca `config.py` içinde `SIMULATION_MODE = False` ve `SERIAL_PORT = "COM3"` yapıp doğrudan `python main.py` de çalıştırabilirsiniz.)*

---

## 2.3. Devre Bağlantı Şeması (Arduino Uno)

### Pin Bağlantı Tablosu

| Bileşen | Bileşen Pini | Bağlanacağı Yer | Not |
|---|---|---|---|
| **Pan Servo (Yatay)** | Sinyal (Sarı/Turuncu) | Arduino **D9** | PWM kontrol sinyali |
| **Pan Servo (Yatay)** | VCC (Kırmızı) | **Harici 5V-6V (+)** | **Arduino 5V'a BAĞLAMA!** |
| **Pan Servo (Yatay)** | GND (Kahverengi/Siyah) | **Ortak GND** | Arduino GND + Harici GND birleşik |
| **Tilt Servo (Dikey)** | Sinyal (Sarı/Turuncu) | Arduino **D10** | PWM kontrol sinyali |
| **Tilt Servo (Dikey)** | VCC (Kırmızı) | **Harici 5V-6V (+)** | **Arduino 5V'a BAĞLAMA!** |
| **Tilt Servo (Dikey)** | GND (Kahverengi/Siyah) | **Ortak GND** | Arduino GND + Harici GND birleşik |
| **Buzzer (Pasif/Aktif)** | (+) / Sinyal | Arduino **D8** | (Pasif ise 100Ω seri direnç önerilir) |
| **Buzzer** | (-) / GND | **Ortak GND** | Arduino GND |
| **5V Lazer (Doğrudan - ≤25mA)** | Sinyal / (+) | Arduino **D7** | KY-008 (~20-30 mA) kısa süreli |
| **5V Lazer (Doğrudan)** | (-) / GND | **Ortak GND** | Arduino GND |

### Metin Bağlantı Şeması (Harici Güç + Ortak GND)

```text
  [USB Kablosu] <===> [PC (Python / main.py)]
         |
   +-----+------------------+
   |      ARDUINO UNO       |
   |                        |
   |  D9  ------------------+-------------------> [PAN Servo Sinyal]
   |  D10 ------------------+-------------------> [TILT Servo Sinyal]
   |  D8  ------------------+---> [100 ohm] ----> [Buzzer (+)] ---> GND
   |  D7  ------------------+---> (Lazer sürüş - aşağıda 2 seçenek)
   |                        |
   |  GND ------------------+-----+-------------> [ORTAK GND HATTI]
   +------------------------+     |                      |
                                  |                      |
   [Harici 5V-6V 2A-3A Güç]       |                      |
      (+) ------------------------+-----> [PAN Servo VCC] & [TILT Servo VCC]
      (-) ------------------------+-----> [ORTAK GND HATTI] <-- [Servo GND'leri]
```

> **KRİTİK GÜÇ UYARISI:**
> 1. İki servo aynı anda hareket ettiğinde 1A – 2A anlık akım çekebilir. Arduino Uno'nun dahili 5V pini bunu karşılayamaz; kart resetlenir ve seri bağlantı kopar. **Mutlaka harici 5V–6V (en az 2A) adaptör, UBEC veya 4xAA pil paketi kullanın.**
> 2. Harici güç kaynağının eksi `(-)` ucu ile Arduino'nun `GND` pinini **kesinlikle birbirine bağlayın (Ortak GND)**; aksi hâlde servolar düzensiz titrer veya hiç dönmez.
> 3. Servo besleme hattına (+ ve GND arasına) **470µF – 1000µF (10V+)** bir elektrolitik kondansatör eklemek voltaj düşümlerini ve servo titremesini belirgin şekilde azaltır.

### Önerilen Transistörlü Lazer Bağlantısı (Arduino Pinini Korumak İçin)

KY-008 (~20-30 mA) lazer modülleri kısa süreli doğrudan `D7`'den sürülebilir; ancak Arduino pinini tamamen korumak ve 30 mA üzeri modülleri güvenle sürmek için **NPN transistör (2N2222 veya BC547)** kullanın:

```text
                    Harici 5V (+)
                         |
                    [Lazer (+)]
                    [Lazer (-)]
                         |
                         +----> Kolektör (C)
                                   /
  Arduino D7 ---[1k ohm]---> Baz (B)  NPN (2N2222 / BC547)
                                   \
                         +----> Emiter (E)
                         |
                    [ORTAK GND]
```

---

## 2.4. Lazer – Kamera Hizalama (Kalibrasyon) Yöntemi

Lazer modülü kameranın birkaç santimetre üstüne, altına veya yanına monte edildiği için **paralaks ofseti** oluşur: lazer noktası tam görüntü merkezine düşmeyebilir. Bunu `AIM_OFFSET_X` ve `AIM_OFFSET_Y` ile yazılımsal olarak tam hizalayabilirsiniz:

### Adım Adım Kalibrasyon
1. Sistemi, balonları takip edeceğiniz **tipik çalışma mesafesinde** (örneğin **2 – 3 metre**) düz bir duvara veya beyaz kağıda doğrultun.
2. Lazeri geçici olarak yakıp duvardaki kırmızı lazer noktasının kamera görüntüsünde nereye düştüğünü görün.
3. Kalibrasyon modunu başlatın:
   ```powershell
   python main.py --sim --hsv-demo --calibrate
   ```
4. Açılan pencerede **duvardaki kırmızı lazer noktasının tam üstüne fare ile sol tıklayın**.
5. Terminalde size özel hesaplanan şu iki satır yazdırılacaktır:
   ```python
   AIM_OFFSET_X = 14
   AIM_OFFSET_Y = -22
   ```
6. Bu iki değeri `config.py` dosyanıza kopyalayıp kaydedin. Artık nişangah artı işareti tam lazerin vurduğu noktaya kayacak ve servolar düşman balonu doğrudan lazer noktasına hizalayacaktır!

*(Not: Lazeri kameranın lensine fiziksel olarak mümkün olduğunca yakın monte etmek, mesafe değişimlerinde paralaks hatasını en aza indirir.)*

---

## 2.5. Sık Karşılaşılan Sorunlar ve Çözümleri

| Sorun | Olası Neden | Çözüm |
|---|---|---|
| **Kamera açılmıyor** | Yanlış indeks, başka uygulama kamerayı tutuyor veya DirectShow uyumsuzluğu | `--source 1` deneyin; Zoom/Teams/Kamera uygulamasını kapatın; gerekirse `config.py`'de `USE_DSHOW_ON_WINDOWS = False` yapın. |
| **Servolar sürekli titriyor / salınım yapıyor** | Ölü bölge dar, `KP` yüksek, güç yetersiz veya ortak GND eksik | 1) Harici 5V 2A besleme + ortak GND'yi doğrulayın.<br>2) `DEADZONE_X` ve `DEADZONE_Y` değerlerini `35-45` piksele çıkarın.<br>3) `KP_PAN`/`KP_TILT` değerlerini azaltın (örn. `5.0`), `SERVO_SMOOTHING` değerini `0.25` yapın. |
| **Servo hedeften ters yöne kaçıyor** | Servo montaj yönü farklı | Yatayda tersse `config.py`'de `INVERT_PAN = True`, dikeyde tersse `INVERT_TILT = True` yapın. |
| **Lazer balona değil yanına vuruyor** | Kamera-lazer mekanik ofseti (paralaks) | Bölüm 2.4'teki `--calibrate` adımıyla `AIM_OFFSET_X` ve `AIM_OFFSET_Y` değerlerini ayarlayın. |
| **FPS çok düşük (<10 FPS)** | CPU üzerinde büyük `imgsz` veya yüksek kamera çözünürlüğü | `config.py`'de `YOLO_IMGSZ = 320` veya `416`, `FRAME_WIDTH = 640`, `FRAME_HEIGHT = 480` yapın; `yolo11n`/`yolov8n` modelini **ONNX / OpenVINO** formatına dışa aktarın. |
| **Seri port açılamıyor (`Access is denied`)** | Arduino IDE Seri Monitör açık veya yanlış COM portu | Arduino IDE'yi / Seri Monitörü kapatın; Windows Aygıt Yöneticisi -> Bağlantı Noktaları (COM ve LPT) altından doğru `COMx` numarasını kontrol edin. |
| **Sarı balon ile yeşil balon karışıyor** | Eğitim verisinde aşırı `hsv_h` veya ters ışık | `train.py`'de `hsv_h=0.01` ile yeniden eğitin ve `config.py`'de `ENABLE_HSV_VERIFICATION = True` yaparak çift doğrulama açın. |
