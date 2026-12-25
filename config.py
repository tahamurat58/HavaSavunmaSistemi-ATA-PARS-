# =============================================================================
# ATA-PARS Hava Savunma Sistemi Maketi - Merkezi Yapılandırma Dosyası (config.py)
# =============================================================================
# Tüm kamera, yapay zeka, servo PID, lazer güvenliği, buzzer, seri haberleşme
# ve kalibrasyon parametreleri tek bir yerde toplanmıştır.
# =============================================================================

from pathlib import Path

# -----------------------------------------------------------------------------
# 1. PROJE YOLLARI
# -----------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
MODELS_DIR = BASE_DIR / "models"
DATASET_DIR = BASE_DIR / "dataset"

# Eğitilmiş YOLO model dosyası (eğitim sonrası train.py buraya kopyalar)
MODEL_PATH = str(MODELS_DIR / "best.pt")

# Eğitim için kullanılacak temel (önceden eğitilmiş) hafif YOLO modeli
# Seçenekler: "yolo11n.pt" (en güncel) veya "yolov8n.pt"
BASE_MODEL_NAME = "yolo11n.pt"
DATA_YAML_PATH = str(BASE_DIR / "data.yaml")

# -----------------------------------------------------------------------------
# 2. ÇALIŞMA MODU VE KAYNAK AYARLARI
# -----------------------------------------------------------------------------
# True  -> Donanım olmadan simülasyon modu (komutlar ekrana/terminale yazılır)
# False -> Gerçek Arduino bağlantısı ile çalışma
SIMULATION_MODE = True

# Kamera veya video kaynağı:
#   0, 1, ...        -> USB webcam indeksi
#   "test_video.mp4" -> Video dosyasından test
VIDEO_SOURCE = 0

# Video dosyası bittiğinde başa sarsın mı?
LOOP_VIDEO = True

# Kamera çözünürlüğü (performans için 640x480 önerilir)
FRAME_WIDTH = 640
FRAME_HEIGHT = 480
CAMERA_FPS = 30

# Windows'ta kamera açılışını hızlandırmak için DirectShow kullan
USE_DSHOW_ON_WINDOWS = True

# -----------------------------------------------------------------------------
# 3. YOLO TESPİT VE SINIF AYARLARI
# -----------------------------------------------------------------------------
# Tespit motoru:
#   "yolo"     -> Eğitilmiş YOLO modeli (varsayılan, asıl sistem)
#   "hsv_demo" -> Model eğitilmeden önce hızlı webcam testi için sadece HSV renk filtresi
DETECTION_BACKEND = "yolo"

# data.yaml dosyasındaki sınıf isimleriyle BİREBİR aynı olmalıdır!
FRIEND_CLASS_NAME = "yesil_balon"   # DOST  -> Asla hedef alınmaz, lazer yanmaz
ENEMY_CLASS_NAME = "sari_balon"     # DÜŞMAN -> Takip edilir ve kilitlenince işaretlenir

# Genel YOLO güven eşiği (0.0 - 1.0)
YOLO_CONF_THRESHOLD = 0.50

# YOLO girdi boyutu (küçültmek FPS artırır: 320, 416, 480, 640)
YOLO_IMGSZ = 640

# İşlem cihazı: "auto" (GPU varsa CUDA, yoksa CPU), "cpu", "0" (GPU 0)
YOLO_DEVICE = "auto"

# Opsiyonel HSV renk doğrulama (ışık kaynaklı sarı/yeşil karışıklığını azaltır)
ENABLE_HSV_VERIFICATION = False
HSV_MIN_COLOR_RATIO = 0.15  # Kutu içindeki ilgili renk piksel oranı eşiği

# OpenCV HSV aralıkları (H: 0-179, S: 0-255, V: 0-255)
HSV_YELLOW_LOWER = (18, 90, 80)
HSV_YELLOW_UPPER = (38, 255, 255)
HSV_GREEN_LOWER = (40, 60, 50)
HSV_GREEN_UPPER = (90, 255, 255)

# HSV demo modunda minimum balon alanı (piksel^2)
HSV_DEMO_MIN_AREA = 1200

# -----------------------------------------------------------------------------
# 4. NİŞAN KALİBRASYONU (LAZER - KAMERA HİZALAMA OFSETİ)
# -----------------------------------------------------------------------------
# Lazer noktası görüntü merkezinden kayıksa bu ofsetlerle düzeltin:
#   AIM_OFFSET_X = lazer_noktasi_x - (FRAME_WIDTH / 2)
#   AIM_OFFSET_Y = lazer_noktasi_y - (FRAME_HEIGHT / 2)
# Pozitif X -> sağa kaydırır, Pozitif Y -> aşağı kaydırır.
AIM_OFFSET_X = 0
AIM_OFFSET_Y = 0

# -----------------------------------------------------------------------------
# 5. SERVO KONTROL VE PID PARAMETRELERİ (KAPALI DÖNGÜ)
# -----------------------------------------------------------------------------
# Servo güvenli açı sınırları (mekanik çarpmayı önlemek için; her zaman 0-180 içinde)
PAN_MIN = 15.0
PAN_MAX = 165.0
PAN_CENTER = 90.0

TILT_MIN = 35.0
TILT_MAX = 145.0
TILT_CENTER = 90.0

# Servo yön tersleme (servo hedeften ters yöne kaçıyorsa True yapın)
INVERT_PAN = False
INVERT_TILT = False

# Ölü bölge (Deadzone) - piksel cinsinden (nişan merkezinden ± kaç piksel içi)
# Hedef bu bölgenin içindeyse servo kıpırdamaz (titremeyi önler) ve kilit sayacı artar.
DEADZONE_X = 28
DEADZONE_Y = 28

# PID katsayıları (normalize hata [-1.0, +1.0] üzerinden çalışır)
# Başlangıç için P ağırlıklı, küçük D ve sıfır I ile titreşimsiz kararlı ayar:
KP_PAN = 8.0
KI_PAN = 0.0
KD_PAN = 0.4

KP_TILT = 7.0
KI_TILT = 0.0
KD_TILT = 0.35

# İntegral birikme sınırı (Anti-windup)
PID_INTEGRAL_LIMIT = 0.5

# Yumuşatma ve ani hareket sınırı
MAX_STEP_PAN = 3.5     # Tek karede maksimum pan değişimi (derece)
MAX_STEP_TILT = 3.0    # Tek karede maksimum tilt değişimi (derece)
SERVO_SMOOTHING = 0.35 # Düşük geçiren filtre (0.05 = çok yumuşak, 1.0 = filtresiz)

# -----------------------------------------------------------------------------
# 6. HEDEF YOKKEN DAVRANIŞ (TARAMA / MERKEZDE BEKLEME)
# -----------------------------------------------------------------------------
# Seçenekler:
#   "SCAN"   -> Servolar yavaşça sağa-sola tarama yapar
#   "CENTER" -> Servolar merkez açıya dönüp bekler
NO_TARGET_MODE = "SCAN"

# Hedef kaybolduktan sonra taramaya/merkeze geçmeden önce bekleme (saniye)
# Not: Lazer hedef kaybında HİÇ BEKLEMEDEN anında kapanır; bu süre sadece servo içindir.
SCAN_DELAY_AFTER_LOST_SEC = 0.8

# Tarama açıları ve hızı
SCAN_MIN_PAN = 35.0
SCAN_MAX_PAN = 145.0
SCAN_TILT_ANGLE = 90.0
SCAN_SPEED_DEG_PER_SEC = 22.0  # Derece / saniye (yavaş ve akıcı tarama)

# -----------------------------------------------------------------------------
# 7. LAZER GÜVENLİK MANTIĞI
# -----------------------------------------------------------------------------
# Test sırasında lazeri tamamen devre dışı bırakmak için False yapın
LASER_ENABLED = True

# Lazerin yanması için hedefin ölü bölgede ardışık kalması gereken kare sayısı
LOCK_FRAMES = 5

# Lazerin yanması için gereken minimum YOLO güven skoru
LASER_MIN_CONF = 0.65

# Sürekli yanma sınırı ve soğuma süresi (saniye)
LASER_MAX_ON_SEC = 3.0      # En fazla 3 saniye kesintisiz yanar
LASER_COOLDOWN_SEC = 2.0    # Sonrasında 2 saniye zorunlu bekleme/soğuma

# Dost balon (yeşil) nişan/ölü bölge çevresine bu güvenlik payı (piksel) kadar
# yaklaşırsa lazer DERHAL kesilir ve kilit sıfırlanır.
FRIEND_SAFETY_MARGIN_PX = 25

# -----------------------------------------------------------------------------
# 8. BUZZER MANTIĞI
# -----------------------------------------------------------------------------
# Buzzer'ı tamamen susturmak için False yapın
BUZZER_ENABLED = True

# Buzzer komut kodları (Arduino ile birebir eşleşmelidir)
BUZZER_OFF = 0          # Sessiz (TARAMA modu)
BUZZER_SLOW_BEEP = 1    # Yavaş aralıklı bip (Düşman tespit edildi, takip ediliyor)
BUZZER_FAST_BEEP = 2    # Hızlı bip / sürekli uyarı (Düşmana KILITLENDI)
BUZZER_FRIEND_BEEP = 3  # Tek kısa bip (Dost balon görüldü)

# Dost balon görüldüğünde bip tekrarı için bekleme süresi (saniye)
FRIEND_BEEP_COOLDOWN_SEC = 5.0
# Arduino'ya dost bip tetik kodunun (3) gönderileceği kısa pencere süresi (saniye)
FRIEND_BEEP_PULSE_SEC = 0.30

# -----------------------------------------------------------------------------
# 9. ARDUINO SERİ HABERLEŞME AYARLARI
# -----------------------------------------------------------------------------
SERIAL_PORT = "COM3"        # Windows Aygıt Yöneticisi'nden kontrol edin (örn. COM3, COM4)
SERIAL_BAUDRATE = 115200    # Arduino kodundaki BAUD_RATE ile aynı olmalı
SERIAL_TIMEOUT = 0.05       # Okuma/yazma zaman aşımı (saniye)
ARDUINO_BOOT_WAIT_SEC = 2.0 # Arduino Uno seri port açılınca resetlenir, açılış beklemesi
SERIAL_SEND_INTERVAL = 0.04 # Komut gönderme aralığı (~25 Hz; watchdog=500ms için çok güvenli)

# Simülasyon modunda terminal çıktı aralığı (saniye) - terminalin akıp gitmesini önler
SIM_LOG_INTERVAL_SEC = 0.50

# -----------------------------------------------------------------------------
# 10. EĞİTİM (train.py) VARSAYILAN PARAMETRELERİ
# -----------------------------------------------------------------------------
TRAIN_EPOCHS = 100
TRAIN_IMGSZ = 640
TRAIN_BATCH = 16            # GPU VRAM yetersizse 8 yapın, CPU'da 8 önerilir
TRAIN_PATIENCE = 20         # 20 epoch boyunca iyileşme olmazsa erken durdur
TRAIN_PROJECT = str(BASE_DIR / "runs" / "detect")
TRAIN_RUN_NAME = "balon_hava_savunma"

# -----------------------------------------------------------------------------
# 11. GÖRSELLEŞTİRME (HUD) RENKLERİ (BGR FORMATINDA)
# -----------------------------------------------------------------------------
COLOR_FRIEND = (0, 220, 0)      # Yeşil (DOST)
COLOR_ENEMY = (0, 0, 255)       # Kırmızı (DÜŞMAN)
COLOR_LOCKED = (0, 165, 255)    # Turuncu-Altın (KİLİTLENDİ vurgusu)
COLOR_CROSSHAIR = (255, 255, 0) # Camgöbeği (Merkez artı işareti)
COLOR_DEADZONE = (200, 200, 200)# Gri (Ölü bölge sınırı)
COLOR_TEXT = (255, 255, 255)    # Beyaz (HUD yazıları)
COLOR_LASER_SIM = (0, 0, 255)   # Parlak kırmızı (Sanal lazer noktası)
WINDOW_NAME = "ATA-PARS Hava Savunma Sistemi Maketi"
