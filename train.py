# =============================================================================
# ATA-PARS YOLO Balon Tespit Modeli Eğitim Betiği (train.py)
# =============================================================================
# Kullanım:
#   python train.py
#   python train.py --model yolov8n.pt --epochs 100 --imgsz 640 --batch 16
#
# GPU YOKSA / GOOGLE COLAB NOTU:
#   Bilgisayarınızda NVIDIA GPU (CUDA) yoksa CPU'da 100 epoch eğitim birkaç saat
#   sürebilir. Ücretsiz GPU (T4) için Google Colab kullanmanız önerilir:
#     1) dataset klasörünüzü zip yapıp Google Drive'a yükleyin.
#     2) Colab'da "Çalışma Zamanı -> Çalışma zamanı türünü değiştir -> T4 GPU" seçin.
#     3) Hücrede sırasıyla şu komutları çalıştırın:
#          !pip install ultralytics
#          !unzip /content/drive/MyDrive/dataset.zip -d /content/
#          !yolo detect train data=/content/data.yaml model=yolo11n.pt \
#                epochs=100 imgsz=640 batch=16 hsv_h=0.01 hsv_s=0.5 hsv_v=0.4
#     4) Eğitim bitince runs/detect/train/weights/best.pt dosyasını indirip
#        bu projedeki models/best.pt konumuna kopyalayın.
# =============================================================================

import argparse
from pathlib import Path
import shutil
import sys

import yaml

import config


def parse_args() -> argparse.Namespace:
    """Eğitim parametrelerini komut satırından veya config.py'den alır."""
    parser = argparse.ArgumentParser(
        description="ATA-PARS Sarı/Yeşil Balon YOLO Model Eğitim Betiği"
    )
    parser.add_argument(
        "--model",
        type=str,
        default=config.BASE_MODEL_NAME,
        help="Temel YOLO ağırlığı (örn. yolo11n.pt veya yolov8n.pt)",
    )
    parser.add_argument(
        "--data",
        type=str,
        default=config.DATA_YAML_PATH,
        help="data.yaml dosyasının yolu",
    )
    parser.add_argument(
        "--epochs", type=int, default=config.TRAIN_EPOCHS, help="Eğitim epoch sayısı"
    )
    parser.add_argument(
        "--imgsz", type=int, default=config.TRAIN_IMGSZ, help="Girdi görsel boyutu (örn. 640)"
    )
    parser.add_argument(
        "--batch",
        type=int,
        default=config.TRAIN_BATCH,
        help="Batch boyutu (GPU VRAM düşükse 8 yapın)",
    )
    parser.add_argument(
        "--device",
        type=str,
        default=config.YOLO_DEVICE,
        help="Cihaz: 'auto', '0' (GPU) veya 'cpu'",
    )
    return parser.parse_args()


def validate_dataset_structure(data_yaml_path: Path) -> None:
    """Eğitime başlamadan önce data.yaml ve görsel klasörlerini kontrol eder."""
    if not data_yaml_path.exists():
        raise FileNotFoundError(f"data.yaml bulunamadı: {data_yaml_path}")

    with open(data_yaml_path, "r", encoding="utf-8") as f:
        data_cfg = yaml.safe_load(f)

    root = Path(data_cfg.get("path", "."))
    if not root.is_absolute():
        root = (data_yaml_path.parent / root).resolve()

    train_dir = root / data_cfg.get("train", "images/train")
    val_dir = root / data_cfg.get("val", "images/val")

    img_exts = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
    train_imgs = [p for p in train_dir.glob("*") if p.suffix.lower() in img_exts] if train_dir.exists() else []
    val_imgs = [p for p in val_dir.glob("*") if p.suffix.lower() in img_exts] if val_dir.exists() else []

    if len(train_imgs) == 0 or len(val_imgs) == 0:
        raise RuntimeError(
            "Veri seti klasörlerinde yeterli görsel bulunamadı!\n"
            f"  Train klasörü ({train_dir}): {len(train_imgs)} görsel\n"
            f"  Val klasörü   ({val_dir}): {len(val_imgs)} görsel\n"
            "Lütfen 'docs/VERI_SETI_REHBERI.md' rehberini izleyerek sarı ve yeşil balon "
            "görsellerini ve etiketlerini ilgili klasörlere yerleştirin."
        )

    print(f"[BILGI] Veri seti doğrulandı -> Train: {len(train_imgs)} görsel, Val: {len(val_imgs)} görsel")
    print(f"[BILGI] Sınıflar: {data_cfg.get('names')}")


def detect_compute_device(device_pref: str) -> str:
    """CUDA GPU varlığını kontrol eder ve kullanıcıyı bilgilendirir."""
    import torch

    if device_pref != "auto":
        return device_pref

    if torch.cuda.is_available():
        gpu_name = torch.cuda.get_device_name(0)
        print(f"[BILGI] NVIDIA GPU tespit edildi: {gpu_name} (CUDA ile hızlı eğitim)")
        return "0"

    print("=" * 70)
    print("[UYARI] CUDA destekli GPU bulunamadı! Eğitim CPU üzerinde çalışacak.")
    print("  - CPU üzerinde 100 epoch çok uzun sürebilir.")
    print("  - Daha hızlı test için: python train.py --epochs 30 --imgsz 416 --batch 8")
    print("  - En iyi çözüm: Ücretsiz T4 GPU için Google Colab kullanın (train.py üstündeki notlara bakın).")
    print("=" * 70)
    return "cpu"


def main() -> None:
    """YOLO modelini eğitir, doğrular ve en iyi ağırlığı models/best.pt olarak kaydeder."""
    args = parse_args()
    data_yaml = Path(args.data).resolve()

    try:
        validate_dataset_structure(data_yaml)
    except Exception as exc:
        print(f"[HATA] {exc}")
        sys.exit(1)

    device = detect_compute_device(args.device)

    from ultralytics import YOLO

    print(f"[BILGI] Temel model yükleniyor: {args.model}")
    model = YOLO(args.model)

    print("[BILGI] Eğitim başlatılıyor...")
    # ÖNEMLİ: Sarı ve yeşil renk tonlarının birbirine karışmaması için
    # hsv_h (hue/renk tonu kayması) değeri bilerek çok düşük (0.01) tutulmuştur!
    # Parlaklık (hsv_v) ve doygunluk (hsv_s) ise farklı ışık koşullarına dayanıklılık için yüksektir.
    results = model.train(
        data=str(data_yaml),
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        device=device,
        patience=config.TRAIN_PATIENCE,
        project=config.TRAIN_PROJECT,
        name=config.TRAIN_RUN_NAME,
        exist_ok=True,
        # Veri artırma (Data Augmentation) ayarları
        hsv_h=0.01,       # Renk tonu kayması ÇOK KÜÇÜK (sarı <-> yeşil karışmasını önler!)
        hsv_s=0.50,       # Renk doygunluğu değişimi (mat/parlak balonlar)
        hsv_v=0.40,       # Parlaklık değişimi (gölge, güneş ışığı, loş oda)
        degrees=15.0,     # Hafif döndürme
        translate=0.10,   # Konum kaydırma
        scale=0.50,       # Yakın/uzak mesafe simülasyonu
        fliplr=0.50,      # Yatay aynalama
        mosaic=1.0,       # Çoklu balon ve karmaşık arka plan öğrenimi
        close_mosaic=10,  # Son 10 epoch'ta mosaic kapatılarak hassas ince ayar yapılır
    )

    # Eğitilen en iyi ağırlık dosyasının yolunu bul
    save_dir = Path(results.save_dir)
    best_pt_src = save_dir / "weights" / "best.pt"

    if not best_pt_src.exists():
        print(f"[HATA] best.pt dosyası oluşturulamadı: {best_pt_src}")
        sys.exit(1)

    # 1) Eğitim sonrası doğrulama (Validation)
    print("\n[BILGI] En iyi model (best.pt) üzerinde doğrulama çalıştırılıyor...")
    best_model = YOLO(str(best_pt_src))
    val_metrics = best_model.val(data=str(data_yaml), imgsz=args.imgsz, device=device)

    print("\n" + "=" * 60)
    print("DOĞRULAMA SONUÇLARI (best.pt)")
    print("=" * 60)
    print(f"  mAP@50      : {val_metrics.box.map50:.4f}")
    print(f"  mAP@50-95   : {val_metrics.box.map:.4f}")
    print(f"  Precision   : {val_metrics.box.mp:.4f}")
    print(f"  Recall      : {val_metrics.box.mr:.4f}")
    print("=" * 60)

    # 2) best.pt dosyasını otomatik olarak models/best.pt konumuna kopyala
    config.MODELS_DIR.mkdir(parents=True, exist_ok=True)
    target_best_pt = Path(config.MODEL_PATH)
    shutil.copy2(best_pt_src, target_best_pt)

    print(f"\n[BASARILI] Model hazır: {target_best_pt}")
    print("Artık ana programı çalıştırabilirsiniz:")
    print("  Simülasyon : python main.py --sim")
    print("  Donanım    : python main.py --hardware --port COM3")


if __name__ == "__main__":
    main()
