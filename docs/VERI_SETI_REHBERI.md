# 1. Veri Seti Hazırlama Rehberi (Sarı ve Yeşil Balon)

Bu rehber, ATA-PARS hava savunma sistemi maketinde kullanılacak **YOLO (`yesil_balon` / `sari_balon`)** modelinin yüksek doğrulukla çalışması için veri setini adım adım nasıl hazırlayacağınızı anlatır.

---

## 1.1. Fotoğraf Toplama Stratejisi

- **Hedef görsel sayısı:** Sınıf başına **en az 300 – 500 fotoğraf** (toplamda **600 – 1000+ görsel**).
- **Negatif (boş) örnekler:** Toplam verinin yaklaşık **%5 – %10'u** balon içermeyen boş oda/arka plan fotoğrafları olsun (etiket `.txt` dosyası boş bırakılır). Bu, modelin sarı tişört veya yeşil bitkiyi balon sanmasını ciddi ölçüde azaltır.
- **Kendi kameranızla çekin:** Eğitim görsellerinin en az %70'ini sistemde kullanacağınız **USB webcam** ile çekin. Telefon kamerasıyla çekilen görüntülerle webcam görüntülerinin renk dengesi ve lens bozulması farklı olabilir.
- **Hızlı toplama ipucu:** Balonları elde veya ipte hareket ettirirken 1-2 dakikalık kısa videolar çekin, ardından her 10-15 kareden 1 kare çıkartarak yüzlerce gerçekçi (hafif hareket bulanıklığı da içeren) fotoğraf elde edin.

### Mutlaka Çeşitlendirmeniz Gereken Koşullar
| Koşul | Ne Çekmelisiniz? |
|---|---|
| **Işık** | Gün ışığı, floresan/sarı LED oda ışığı, gölgeli alan, pencere önü (ters ışık / backlight), hafif loş ortam |
| **Arka Plan** | Düz duvar, sınıf/laboratuvar, masa/kitaplık, arka planda sarı veya yeşil başka nesneler varken |
| **Mesafe** | Yakın (0.5 m – büyük balon), orta (1.5–3 m), uzak (4–6 m – küçük balon) |
| **Açı & Konum** | Ekranın tam ortası, köşeler, üst/alt kenarlar, kısmen kadraj dışına taşmış balonlar |
| **Kombinasyon** | Sadece sarı, sadece yeşil, **sarı ve yeşil yan yana / kısmen birbirini kapatırken**, birden fazla sarı balon |
| **Balon Tonu** | Mümkünse farklı marka/tonlarda (açık sarı, koyu sarı, fıstık yeşili, koyu yeşil) balonlar |

---

## 1.2. Etiketleme Araçları ve Öneri

1. **Roboflow (Öğrenci projeleri için EN ÖNERİLEN):**
   - Tarayıcı üzerinden çalışır, kurulum gerektirmez.
   - Görselleri yükleyip dikdörtgen (Bounding Box) çizersiniz.
   - Otomatik **Train (%80) / Valid (%15) / Test (%5)** bölmesi yapar ve doğrudan **YOLOv8 / YOLO11 formatında** zip + `data.yaml` indirmenizi sağlar.
2. **CVAT (Açık kaynak / Ekip çalışması):**
   - Video yükleyip kareler arası otomatik takip (interpolation) ile çok hızlı etiketleme yapabilirsiniz.
3. **LabelImg / X-AnyLabeling (Tamamen çevrimdışı / Yerel):**
   - İnternetsiz ortamda masaüstünde çalışır. Kayıt formatını **YOLO** olarak seçin.

### Etiketleme Altın Kuralları
- Kutuyu balonun **tam kenarlarına sıfır** çizin (ne çok boşluk bırakın ne de balonu kesin).
- İp veya elinizi kutuya dahil etmeyin, sadece balonun gövdesini çerçeveleyin.
- Bir balon başka bir balonun arkasında kısmen gizlendiyse, sadece görünen kısmını etiketleyin.

---

## 1.3. YOLO Etiket Formatı ve Klasör Yapısı

YOLO formatında her fotoğrafın (`.jpg`/`.png`) aynı isimde bir `.txt` etiket dosyası bulunur:

```text
dataset/
├── images/
│   ├── train/   (Görsellerin %80'i: img_001.jpg, img_002.jpg, ...)
│   └── val/     (Görsellerin %20'si: img_501.jpg, img_502.jpg, ...)
└── labels/
    ├── train/   (img_001.txt, img_002.txt, ...)
    └── val/     (img_501.txt, img_502.txt, ...)
```

Her `.txt` dosyasındaki her satır **tek bir balonu** temsil eder:

```text
<sinif_id> <x_merkez> <y_merkez> <genislik> <yukseklik>
```

Tüm koordinatlar `0.0` ile `1.0` arasına normalize edilmiştir (görsel genişlik/yüksekliğine bölünmüştür).

**Örnek `img_001.txt` (1 yeşil dost + 1 sarı düşman balon):**
```text
0 0.312500 0.480000 0.145000 0.210000
1 0.684000 0.525000 0.160000 0.235000
```
- `0` -> `yesil_balon` (DOST)
- `1` -> `sari_balon` (DÜŞMAN)

> **DİKKAT:** Sınıf numaraları (`0` ve `1`) `data.yaml` dosyasındaki sırayla **birebir aynı** olmalıdır!

---

## 1.4. Veri Artırma (Data Augmentation) Önerileri

Balon projesinde **renk kritik sınıf ayırt edicisi** olduğu için veri artırma dikkatli yapılmalıdır:

- **Parlaklık (Brightness / `hsv_v`):** ±%35 – %40 uygulayın. Oda ışığı ve güneş değişimlerine karşı çok faydalıdır.
- **Doygunluk (Saturation / `hsv_s`):** ±%40 – %50 uygulayın. Mat/parlak balonlar ve webcam beyaz dengesi farklarını tolere eder.
- **Renk Tonu (Hue / `hsv_h`) — KRİTİK UYARI:** `hsv_h` değerini **ÇOK KÜÇÜK (`0.01` veya Roboflow'da maks. ±%3)** tutun! Büyük Hue kayması **sarı balonu yeşile**, **yeşil balonu sarıya** dönüştürür ve model dost-düşman ayrımını bozar! (`train.py` içinde `hsv_h=0.01` otomatik ayarlanmıştır.)
- **Geometrik Artırmalar:**
  - Yatay çevirme (`Horizontal Flip`): Açık (%50)
  - Hafif döndürme (`Rotation`): ±15°
  - Ölçekleme (`Scale`): ±%50 (farklı mesafeler için)
  - Hafif bulanıklık (Blur ≤ 1.5 px) ve hafif gürültü: Hareketli balonlarda tespit kararlılığını artırır.
  - **Mosaic:** Ultralytics eğitiminde otomatik açıktır; son 10 epoch'ta kapatılır (`close_mosaic=10`).

---

## 1.5. `data.yaml` Örneği

Proje kök dizininde hazır bulunan `data.yaml` dosyasının içeriği:

```yaml
path: ./dataset
train: images/train
val: images/val

nc: 2
names:
  0: yesil_balon
  1: sari_balon
```
