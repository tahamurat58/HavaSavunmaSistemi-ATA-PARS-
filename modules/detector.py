# =============================================================================
# Balon Tespit ve Hedef Seçim Modülü (modules/detector.py)
# =============================================================================
# - Ultralytics YOLO (YOLOv8n / YOLO11n) ile 'yesil_balon' (DOST) ve
#   'sari_balon' (DÜŞMAN) tespiti yapar.
# - İsteğe bağlı olarak HSV renk doğrulaması ile sarı/yeşil karışıklığını azaltır.
# - Model eğitilmeden önce donanım/kamera testi için 'hsv_demo' yardımcı modunu destekler.
# =============================================================================

from dataclasses import dataclass
import math
from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import numpy as np

import config


@dataclass
class Detection:
    """Tespit edilen tek bir balonu temsil eden veri yapısı."""
    class_name: str
    is_enemy: bool
    is_friend: bool
    conf: float
    bbox: Tuple[int, int, int, int]  # (x1, y1, x2, y2)
    center: Tuple[int, int]          # (cx, cy)


class BalloonDetector:
    """YOLO (veya test amaçlı HSV demo) ile dost/düşman balon tespiti yapar."""

    def __init__(
        self,
        backend: str = config.DETECTION_BACKEND,
        model_path: str = config.MODEL_PATH,
        conf_threshold: float = config.YOLO_CONF_THRESHOLD,
        imgsz: int = config.YOLO_IMGSZ,
        device: str = config.YOLO_DEVICE,
        enable_hsv_verification: bool = config.ENABLE_HSV_VERIFICATION,
    ) -> None:
        self.backend = backend.lower().strip()
        self.model_path = model_path
        self.conf_threshold = conf_threshold
        self.imgsz = imgsz
        self.enable_hsv_verification = enable_hsv_verification
        self.model = None
        self.device = self._resolve_device(device)

        self._enemy_name = config.ENEMY_CLASS_NAME.lower().strip()
        self._friend_name = config.FRIEND_CLASS_NAME.lower().strip()

        if self.backend == "yolo":
            self._load_yolo_model()
        elif self.backend == "hsv_demo":
            print(
                "[UYARI] HSV-DEMO modu aktif! Bu mod yalnızca eğitilmiş 'best.pt' "
                "olmadan kamera/servo testi yapmak içindir. Gerçek kullanım için "
                "train.py ile YOLO modeli eğitin."
            )
        else:
            raise ValueError(
                f"Geçersiz DETECTION_BACKEND: '{self.backend}'. "
                "Geçerli seçenekler: 'yolo', 'hsv_demo'"
            )

    @staticmethod
    def _resolve_device(device_pref: str) -> str:
        """GPU (CUDA) varsa otomatik seçer, yoksa CPU kullanır."""
        if device_pref != "auto":
            return str(device_pref)
        try:
            import torch
            if torch.cuda.is_available():
                return "0"
        except Exception:
            pass
        return "cpu"

    def _load_yolo_model(self) -> None:
        """Eğitilmiş YOLO modelini diskten yükler."""
        path_obj = Path(self.model_path)
        if not path_obj.exists():
            raise FileNotFoundError(
                f"YOLO model dosyası bulunamadı: {self.model_path}\n"
                "Çözüm:\n"
                "  1) Önce veri setinizi hazırlayıp 'python train.py' ile model eğitin "
                "veya 'best.pt' dosyasını 'models/best.pt' konumuna kopyalayın.\n"
                "  2) Model eğitmeden sistemi hızlıca test etmek için:\n"
                "     python main.py --sim --hsv-demo"
            )

        from ultralytics import YOLO

        print(f"[BILGI] YOLO modeli yükleniyor: {self.model_path} (cihaz={self.device})")
        self.model = YOLO(str(path_obj))
        print(f"[BILGI] Model sınıfları: {self.model.names}")

    def detect(self, frame: np.ndarray) -> Tuple[List[Detection], List[Detection]]:
        """
        Kare içindeki tüm balonları tespit eder.

        Dönüş:
            (enemies, friends) -> Düşman (sarı) ve dost (yeşil) balon listeleri.
        """
        if self.backend == "hsv_demo":
            return self._detect_hsv_demo(frame)
        return self._detect_yolo(frame)

    def _detect_yolo(self, frame: np.ndarray) -> Tuple[List[Detection], List[Detection]]:
        """Ultralytics YOLO ile nesne tespiti yapar."""
        enemies: List[Detection] = []
        friends: List[Detection] = []

        results = self.model.predict(
            source=frame,
            conf=self.conf_threshold,
            imgsz=self.imgsz,
            device=self.device,
            verbose=False,
        )

        if not results:
            return enemies, friends

        result = results[0]
        names = result.names  # {0: 'yesil_balon', 1: 'sari_balon'}

        if result.boxes is None or len(result.boxes) == 0:
            return enemies, friends

        h, w = frame.shape[:2]

        for box in result.boxes:
            cls_id = int(box.cls[0].item())
            conf = float(box.conf[0].item())
            raw_name = str(names.get(cls_id, "")).lower().strip()

            is_enemy = raw_name == self._enemy_name
            is_friend = raw_name == self._friend_name

            # Tanımlı iki sınıf dışındaki olası etiketleri yoksay
            if not (is_enemy or is_friend):
                continue

            x1, y1, x2, y2 = box.xyxy[0].tolist()
            x1 = max(0, min(w - 1, int(round(x1))))
            y1 = max(0, min(h - 1, int(round(y1))))
            x2 = max(0, min(w - 1, int(round(x2))))
            y2 = max(0, min(h - 1, int(round(y2))))

            if x2 <= x1 or y2 <= y1:
                continue

            # Opsiyonel HSV renk doğrulaması (ışık kaynaklı yanlış sınıf ayrımını önler)
            if self.enable_hsv_verification:
                if not self._verify_color_hsv(frame, (x1, y1, x2, y2), is_enemy):
                    continue

            cx = (x1 + x2) // 2
            cy = (y1 + y2) // 2

            det = Detection(
                class_name=raw_name,
                is_enemy=is_enemy,
                is_friend=is_friend,
                conf=conf,
                bbox=(x1, y1, x2, y2),
                center=(cx, cy),
            )

            if is_enemy:
                enemies.append(det)
            else:
                friends.append(det)

        return enemies, friends

    def _verify_color_hsv(
        self,
        frame: np.ndarray,
        bbox: Tuple[int, int, int, int],
        expect_yellow: bool,
    ) -> bool:
        """
        YOLO kutusunun iç bölgesindeki baskın rengi HSV uzayında doğrular.
        Özellikle sarı balonla yeşil balonun ters ışıkta karışmasını engeller.
        """
        x1, y1, x2, y2 = bbox
        # Kenar arka planını azaltmak için kutunun orta %70'lik bölgesini kırp
        dx = int((x2 - x1) * 0.15)
        dy = int((y2 - y1) * 0.15)
        roi = frame[y1 + dy : max(y1 + dy + 1, y2 - dy), x1 + dx : max(x1 + dx + 1, x2 - dx)]
        if roi.size == 0:
            return False

        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        yellow_mask = cv2.inRange(
            hsv, np.array(config.HSV_YELLOW_LOWER), np.array(config.HSV_YELLOW_UPPER)
        )
        green_mask = cv2.inRange(
            hsv, np.array(config.HSV_GREEN_LOWER), np.array(config.HSV_GREEN_UPPER)
        )

        total_pixels = float(roi.shape[0] * roi.shape[1])
        yellow_ratio = float(cv2.countNonZero(yellow_mask)) / total_pixels
        green_ratio = float(cv2.countNonZero(green_mask)) / total_pixels

        if expect_yellow:
            return yellow_ratio >= config.HSV_MIN_COLOR_RATIO and yellow_ratio > green_ratio
        return green_ratio >= config.HSV_MIN_COLOR_RATIO and green_ratio > yellow_ratio

    def _detect_hsv_demo(
        self, frame: np.ndarray
    ) -> Tuple[List[Detection], List[Detection]]:
        """
        Yalnızca test/demo amaçlı basit HSV renk tabanlı balon tespiti.
        Eğitilmiş YOLO modeli hazır olmadan donanım ve simülasyon testi sağlar.
        """
        blurred = cv2.GaussianBlur(frame, (7, 7), 0)
        hsv = cv2.cvtColor(blurred, cv2.COLOR_BGR2HSV)
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))

        enemies = self._extract_color_detections(
            hsv, kernel, config.HSV_YELLOW_LOWER, config.HSV_YELLOW_UPPER, is_enemy=True
        )
        friends = self._extract_color_detections(
            hsv, kernel, config.HSV_GREEN_LOWER, config.HSV_GREEN_UPPER, is_enemy=False
        )
        return enemies, friends

    def _extract_color_detections(
        self,
        hsv: np.ndarray,
        kernel: np.ndarray,
        lower: Tuple[int, int, int],
        upper: Tuple[int, int, int],
        is_enemy: bool,
    ) -> List[Detection]:
        """HSV maskesinden kontur çıkarıp Detection listesi oluşturur."""
        mask = cv2.inRange(hsv, np.array(lower), np.array(upper))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)

        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        detections: List[Detection] = []

        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area < config.HSV_DEMO_MIN_AREA:
                continue

            perimeter = cv2.arcLength(cnt, True)
            circularity = (4.0 * math.pi * area / (perimeter * perimeter)) if perimeter > 0 else 0.0
            # Balon benzeri yuvarlak/oval şekiller için basit filtre
            if circularity < 0.35:
                continue

            x, y, w, h = cv2.boundingRect(cnt)
            # Demo modu için daireselliğe dayalı temsili güven skoru (0.65 - 0.96)
            pseudo_conf = min(0.96, 0.55 + circularity * 0.42)
            if pseudo_conf < self.conf_threshold:
                continue

            detections.append(
                Detection(
                    class_name=config.ENEMY_CLASS_NAME if is_enemy else config.FRIEND_CLASS_NAME,
                    is_enemy=is_enemy,
                    is_friend=not is_enemy,
                    conf=pseudo_conf,
                    bbox=(x, y, x + w, y + h),
                    center=(x + w // 2, y + h // 2),
                )
            )
        return detections

    @staticmethod
    def select_closest_enemy(
        enemies: List[Detection], aim_point: Tuple[int, int]
    ) -> Optional[Detection]:
        """
        Birden fazla düşman (sarı balon) varsa nişan noktasına (görüntü merkezine)
        Öklid mesafesi en yakın olanı seçer. Dost balonlar bu listeye asla girmez.
        """
        if not enemies:
            return None

        ax, ay = aim_point
        return min(
            enemies,
            key=lambda det: math.hypot(det.center[0] - ax, det.center[1] - ay),
        )
