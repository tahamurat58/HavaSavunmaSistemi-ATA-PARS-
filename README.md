# ATA-PARS — ESP32-CAM Tabanlı, Otonom Hedef Takip ve Uyarı Kulesi

**Kayseri Üniversitesi — Bilgisayar Mühendisliği Bölümü**  
*Robotik Dersi Dönem Projesi · 2026–2027 Güz Yarıyılı*

- **Proje Yürütücüsü / Araştırmacı:** Taha MURAT
- **Proje Danışmanı:** Dr. Öğr. Üyesi Melih ERŞEN
- **A3 Proje Posteri:** [poster/ROB-22_ATAPARS_Poster.pdf](poster/ROB-22_ATAPARS_Poster.pdf)

---

## Canlı Test ve Donanım Videoları

> **İpucu:** Aşağıdaki hareketli önizlemeler doğrudan oynar. Sesli ve tam çözünürlüklü MP4 videolarını izlemek/indirmek için altlarındaki bağlantılara dokunabilirsiniz.

<table>
  <tr>
    <th align="center">1. Canlı Otonom Hedef Takip Demosu</th>
    <th align="center">2. Donanım ve İç Elektronik Yapı</th>
  </tr>
  <tr>
    <td align="center">
      <a href="https://github.com/tahamurat58/HavaSavunmaSistemi-ATA-PARS-/raw/main/media/ata_pars_canli_takip_demo.mp4">
        <img src="media/demo1_canli_takip_onizleme.gif" alt="ATA-PARS Canlı Takip Demosu" width="270"/>
      </a><br/>
      <a href="https://github.com/tahamurat58/HavaSavunmaSistemi-ATA-PARS-/raw/main/media/ata_pars_canli_takip_demo.mp4"><b>▶ Videoyu İzle / İndir (MP4, 15 sn)</b></a> ·
      <a href="media/ata_pars_canli_takip_demo.mp4">GitHub Dosyası</a>
    </td>
    <td align="center">
      <a href="https://github.com/tahamurat58/HavaSavunmaSistemi-ATA-PARS-/raw/main/media/ata_pars_donanim_ic_yapi.mp4">
        <img src="media/demo2_donanim_ic_yapi_onizleme.gif" alt="ATA-PARS Donanım ve İç Yapı" width="270"/>
      </a><br/>
      <a href="https://github.com/tahamurat58/HavaSavunmaSistemi-ATA-PARS-/raw/main/media/ata_pars_donanim_ic_yapi.mp4"><b>▶ Videoyu İzle / İndir (MP4, 17 sn)</b></a> ·
      <a href="media/ata_pars_donanim_ic_yapi.mp4">GitHub Dosyası</a>
    </td>
  </tr>
</table>

---

## Prototip ve Sistem Fotoğrafları

<table>
  <tr>
    <td align="center" width="55%">
      <img src="media/ata_pars_sistem_kurulumu.jpg" alt="ATA-PARS Masaüstü, Mobil ve Kule Kurulumu" width="100%"/><br/>
      <sub><b>Masaüstü + Mobil + Kule Entegrasyonu:</b> Bilgisayarda MediaPipe açık el takibi, telefonda anlık düşman bildirimi/izleme ve 3B baskı ATA-PARS kulesi.</sub>
    </td>
    <td align="center" width="45%">
      <img src="media/ata_pars_lab_prototip.jpg" alt="ATA-PARS Laboratuvar Prototipi" width="100%"/><br/>
      <sub><b>Laboratuvar Prototipi:</b> Üst eksene entegre ESP32-CAM, 5 V lazer namlusu ve çift MG996R 360° pan-tilt mekanizması.</sub>
    </td>
  </tr>
</table>

---

## Sistem Mimarisi

![ATA-PARS Blok Diyagramı](poster/assets/sekil1_blok_diyagrami.png)

Bu projede açık el hareketini düşman hedef kabul eden iki eksenli (*pan-tilt*) otonom bir takip ve uyarı kulesi geliştirilmiştir:

- **Kablosuz Görüntü Aktarımı (ESP32-CAM / OV2640):** `160 MHz` CPU, `11 dBm` Wi-Fi çıkış gücü ve `CAMERA_GRAB_LATEST` tampon yönetimiyle düşük ısınmalı `640×480` MJPEG (`~18 FPS`) akışı.
- **Avuç İçi Tespiti (Python + OpenCV + MediaPipe):** 21 el eklem noktasından bilek (`0`) ve parmak kökleri (`5, 9, 13, 17`) ağırlıklı ortalamasıyla avuç merkezi `(cx, cy)` ve açık parmak sayısı (`≥ 4`) hesaplanır.
- **Gecikmeye Dayanıklı 360° Görsel Servo Kontrolü (Adım-ve-Bekle / *Step-and-Look*):** Açı geri beslemesi olmayan sürekli dönen çift MG996R 360° servoda Wi-Fi kamera gecikmesinden doğan salınım; 3 bölgeli kısa darbe (`42–88 ms`), kamera bekleme (`95–115 ms`), yön değişim freni (`180 ms`), kilit histerezisi (`±20 / ±28 px`) ve 3 adımlı ters yön koruma freniyle giderilmiştir.
- **Gerçek Zamanlı Gömülü Sürüş (Arduino Uno):** `115200 baud` seri protokol, `250 ms` güvenlik *watchdog* zaman aşımı, durduktan `50 ms` sonra `servo.detach()`, KY-008 `5 V` lazer (`D7`) ve `Timer2` tabanlı kesmesiz (`non-blocking`) çok tonlu pasif buzzer (`D8`).
- **Mobil İzleme, Yönlendirme ve Bildirim:** Dahili yerel web uygulaması üzerinden telefondan canlı kamera izleme, dokunmatik yönlendirme, acil durdurma, SSE alarmı ve `ntfy` kilit ekranı bildirimi.

---

## Kaynak Kod Rehberi

| Dosya | Açıklama |
| :--- | :--- |
| [`modules/hand_tracker.py`](modules/hand_tracker.py) | MediaPipe 21-nokta açık el / avuç içi algılama ve çift 360° Adım-ve-Bekle kapalı döngü denetleyici |
| [`wasd_kontrol.py`](wasd_kontrol.py) | Birleşik masaüstü komuta merkezi (Manuel WASD ↔ Otomatik Takip, canlı radar, 25 Hz seri köprü) |
| [`arduino/wasd_kontrol/wasd_kontrol.ino`](arduino/wasd_kontrol/wasd_kontrol.ino) | Arduino Uno gömülü yazılımı: çift MG996R 360° (`D9/D10`), lazer (`D7`), pasif buzzer (`D8`), 250 ms watchdog |
| [`arduino/esp32_cam_wifi/esp32_cam_wifi.ino`](arduino/esp32_cam_wifi/esp32_cam_wifi.ino) | Düşük ısınmalı ESP32-CAM Wi-Fi MJPEG akış sunucusu (`:81/stream`, `/capture`) |
| [`modules/mobile_server.py`](modules/mobile_server.py) | Telefondan canlı kamera, dokunmatik kumanda, SSE ve `ntfy` bildirim sunucusu (`:8080`) |
| [`el_takip.py`](el_takip.py) | Otomatik avuç içi takip modunda hızlı başlatıcı |
| [`main.py`](main.py) | İleri aşama (Geliştirme) YOLO tabanlı dost–düşman balon takip modülü |
| [`tests/test_system.py`](tests/test_system.py) | Otomatik birim ve entegrasyon testleri |
| [`poster/ROB-22_ATAPARS_Poster.pdf`](poster/ROB-22_ATAPARS_Poster.pdf) | Baskıya hazır A3 dikey proje posteri (`.pptx` ve üretim betikleri `poster/` klasöründedir) |

---

## Donanım Bağlantı Özeti (Arduino Uno)

| Bileşen | Pin / Besleme | Not |
| :--- | :--- | :--- |
| Alt Servo — PAN (MG996R 360°) | `D10` (`~10`) + Harici `5,1 V` | `Timer1` (`Servo.h`) |
| Üst Servo — TILT (MG996R 360°) | `D9` (`~9`) + Harici `5,1 V` | `Timer1` (`Servo.h`) |
| 5 V Lazer Modülü (KY-008) | `S → D7`, orta `5 V`, `- → GND` | Kilitte veya manuel ateşte aktif |
| Pasif Buzzer | `(+) → D8`, `(-) → GND` | `Timer2` (`tone()`): Tespit `880→1175 Hz`, Kilit `1568→1760 Hz`, Lazer `2400 Hz` |
| ESP32-CAM (OV2640) | Harici `5,1 V` + Ortak `GND` | Çalışma sırasında `TX/RX` bağlı değildir, Wi-Fi üzerinden yayın yapar |
| Güç Katı | `12 V` adaptör → `5,1 V` buck regülatör | Arduino `GND` ile harici güç `GND` ortak bağlıdır |

---

## Kurulum ve Çalıştırma

### 1. Python Bağımlılıkları
```bash
pip install -r requirements.txt
pip install mediapipe pillow
```

### 2. Gömülü Yazılımların Yüklenmesi
- **Arduino Uno:** `arduino/wasd_kontrol/wasd_kontrol.ino` dosyasını Arduino IDE ile yükleyin (`115200 baud`).
- **ESP32-CAM:** `arduino/esp32_cam_wifi/esp32_cam_wifi.ino` içindeki `WIFI_SSID` ve `WIFI_PASSWORD` alanlarına 2.4 GHz ağ bilgilerinizi yazıp `AI Thinker ESP32-CAM` kartı seçili olarak yükleyin.

### 3. Komuta Merkezini Başlatma
```bash
# Birleşik arayüz (Manuel WASD + Otomatik Avuç İçi Takip + Mobil Sunucu :8080)
python wasd_kontrol.py --cam http://<ESP32_IP>:81/stream

# Doğrudan otomatik avuç içi takibi ile başlatma
python wasd_kontrol.py --mode auto --cam http://<ESP32_IP>:81/stream

# Donanımsız simülasyon / bilgisayar kamerası ile hızlı test
python wasd_kontrol.py --sim --cam 0 --mirror
```

---

## Performans Özeti

| Ölçüt | Hedef | Ölçülen |
| :--- | :---: | :---: |
| Ortalama merkez sapması | `≤ 20 px` | **`13,5 px`** |
| Açık / kapalı el ayrımı | `≥ %95` | **`%97,5`** |
| Görüntü akış hızı | `≥ 12 Hz` | **`18 Hz`** |
| Watchdog durma süresi | `≤ 250 ms` | **`240 ms`** |
| Kilitleme başarısı | `≥ 18/20` | **`19/20`** |

---

## Gelecek Geliştirmeler
- `main.py` ve `modules/detector.py` altyapısındaki YOLO tabanlı sarı/yeşil dost–düşman balon ayırt etme modülünün saha veri setiyle eğitilmesi,
- Sürekli dönen servolara harici enkoder ile mutlak açı geri beslemesi eklenmesi,
- Sabit IP ve batarya destekli tamamen otonom güç yapısına geçilmesi.
