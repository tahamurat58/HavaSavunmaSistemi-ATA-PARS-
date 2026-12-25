# =============================================================================
# ATA-PARS Açık El & Avuç İçi Algılama + Kararlı 360° Adım-ve-Bekle Kontrolü
# (modules/hand_tracker.py)
# =============================================================================
# - MediaPipe HandLandmarker (21 eklem noktası) + OpenCV:
#     * 2 karelik onay + önceki avuç noktasına yapışkan takip (sahte sıçrama yok).
#     * Açık el (4-5 parmak) => DÜŞMAN; yumruk veya el yoksa ANINDA DURUR.
# - Çift MG996R 360° için gecikmeye dayanıklı ADIM-VE-BEKLE (Step-and-Look):
#     * Wi-Fi/ESP32-CAM gecikmesinde kontrol dışı savrulmayı ve sağa-sola
#       salınımı tamamen engeller: her kısa adımın ardından frenleyip kameradan
#       yeni konumu bekler.
#     * Yön değişiminde 180 ms fren beklemesi (ters yöne savrulmayı keser).
#     * Kilit histerezisi (merkeze ±20 px'de kilitlenir, ±28 px'e kadar kıpırdamaz).
#     * Uzaklaşma / Ters Yön Koruma Freni: servo 3 adım üst üste hedefi
#       merkezden uzaklaştırırsa otomatik frenler ve ters eksen uyarısı verir!
# =============================================================================

from dataclasses import dataclass, field
import math
from pathlib import Path
import time
from typing import List, Optional, Tuple
import urllib.request

import cv2
import numpy as np

try:
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision as mp_vision
except ImportError:
    mp = None
    mp_python = None
    mp_vision = None


# -----------------------------------------------------------------------------
# SABİTLER VE MODEL YOLU
# -----------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent.parent
HAND_MODEL_PATH = BASE_DIR / "models" / "hand_landmarker.task"
HAND_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/"
    "hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"
)

HAND_CONNECTIONS: Tuple[Tuple[int, int], ...] = (
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (0, 17), (17, 18), (18, 19), (19, 20),
)

# Açık avuç içi karar eşikleri
MIN_OPEN_FINGERS = 4
OPEN_CONFIRM_FRAMES = 2       # 2 ardışık kare onayı (~60 ms) -> sahte 1-kare sıçramaları eler
PALM_SMOOTH_ALPHA = 0.45      # Pürüzsüz avuç içi merkezi filtresi
MAX_SINGLE_JUMP_PX = 165.0    # Tek karede >165 px ani sıçramada 1 kare onay bekle
LOST_GRACE_FRAMES = 3

# Tam-merkez hizalama bölgeleri (640x480 için)
DEADZONE_X = 20               # ±20 px içinde kilitlenir ve DURUR
DEADZONE_Y = 20
LOCK_HYSTERESIS_PX = 8        # Kilitliyken ±28 px dışına çıkmadan tekrar kıpırdamaz
FINE_ZONE_X = 65              # 20..65 px: mikro-adım ince hizalama
FINE_ZONE_Y = 60
FAR_ZONE_X = 135              # >135 px: kontrollü büyük adım
FAR_ZONE_Y = 120

# Çift MG996R 360° güvenli hız sınırları (aşırı savrulmayı önlemek için dengeli)
PAN_FINE_SPEED = 12
PAN_MID_SPEED = 14
PAN_FAR_SPEED = 18

TILT_FINE_SPEED = 10
TILT_MID_SPEED = 12
TILT_FAR_SPEED = 15

# Adım-ve-Bekle (Step-and-Look) zamanlamaları (saniye)
# Her darbe sonrası bekleme süresi ESP32-CAM Wi-Fi gecikmesini (~100 ms) sönümler!
FINE_PULSE_ON_SEC = 0.042
FINE_SETTLE_SEC = 0.115

MID_PULSE_ON_SEC = 0.062
MID_SETTLE_SEC = 0.105

FAR_PULSE_ON_SEC = 0.088
FAR_SETTLE_SEC = 0.095

# Yön değiştirme öncesi zorunlu fren süresi (ters yöne savrulmayı engeller!)
REVERSAL_BRAKE_SEC = 0.18

# Ters yön (uzaklaşma) koruma eşiği: üst üste 3 adımda hata büyürse frenle ve uyar!
DIVERGENCE_LIMIT = 3
DIVERGENCE_COOLDOWN_SEC = 0.80
DIVERGENCE_DELTA_PX = 14.0


@dataclass
class HandDetection:
    """Tek karelik el ve avuç içi tespiti sonucu."""

    hand_found: bool = False
    is_open: bool = False
    tracking_active: bool = False
    palm_center: Optional[Tuple[int, int]] = None
    smooth_palm: Optional[Tuple[int, int]] = None
    palm_radius: float = 0.0
    open_fingers: int = 0
    handedness: str = ""
    landmarks_px: List[Tuple[int, int]] = field(default_factory=list)
    bbox: Optional[Tuple[int, int, int, int]] = None
    status_text: str = "EL YOK (DUR)"


@dataclass
class TurretTrackCommand:
    """Çift MG996R 360° servo için kararlı adım-ve-bekle hizalama komutu."""

    pan_dir: int = 0
    tilt_dir: int = 0
    pan_speed: int = 0
    tilt_speed: int = 0
    err_x: int = 0
    err_y: int = 0
    locked: bool = False
    fine_mode: bool = False
    warning_text: str = ""    # Ters eksen / uzaklaşma tespit edilirse uyarı


def ensure_hand_model(model_path: Path = HAND_MODEL_PATH) -> Path:
    if model_path.exists() and model_path.stat().st_size > 100_000:
        return model_path
    model_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"[BILGI] MediaPipe el modeli indiriliyor -> {model_path} ...")
    urllib.request.urlretrieve(HAND_MODEL_URL, str(model_path))
    return model_path


def analyze_hand_landmarks(
    landmarks_px: List[Tuple[int, int]],
    min_open_fingers: int = MIN_OPEN_FINGERS,
) -> Tuple[bool, int, Tuple[int, int], float]:
    """21 piksel eklem noktasından açık parmak sayısı ve avuç içi tam merkezini hesaplar."""
    if len(landmarks_px) < 21:
        return False, 0, (0, 0), 0.0

    def dist(i: int, j: int) -> float:
        return math.hypot(landmarks_px[i][0] - landmarks_px[j][0], landmarks_px[i][1] - landmarks_px[j][1])

    weights = ((0, 0.28), (5, 0.18), (9, 0.20), (13, 0.18), (17, 0.16))
    px = sum(landmarks_px[idx][0] * w for idx, w in weights)
    py = sum(landmarks_px[idx][1] * w for idx, w in weights)
    palm_center = (int(round(px)), int(round(py)))
    palm_r = float(
        np.mean([math.hypot(landmarks_px[idx][0] - px, landmarks_px[idx][1] - py) for idx, _ in weights])
    )

    def dist_to_palm(i: int) -> float:
        return math.hypot(landmarks_px[i][0] - px, landmarks_px[i][1] - py)

    open_count = 0
    for pip_idx, tip_idx in ((6, 8), (10, 12), (14, 16), (18, 20)):
        if dist(0, tip_idx) > dist(0, pip_idx) * 1.12 and dist_to_palm(tip_idx) > dist_to_palm(pip_idx) * 1.08:
            open_count += 1

    if dist(17, 4) > dist(17, 2) * 1.12 and dist(5, 4) > dist(5, 3) * 1.05:
        open_count += 1

    return open_count >= min_open_fingers, open_count, palm_center, palm_r


class PalmHandTracker:
    """MediaPipe HandLandmarker + OpenCV ile kararlı, sıçrama korumalı avuç içi takipçisi."""

    def __init__(
        self,
        model_path: Path = HAND_MODEL_PATH,
        min_open_fingers: int = MIN_OPEN_FINGERS,
        min_detection_conf: float = 0.58,
    ) -> None:
        if mp is None or mp_python is None or mp_vision is None:
            raise RuntimeError(
                "MediaPipe kurulu değil! Kurmak için: pip install absl-py sounddevice && pip install --no-deps mediapipe"
            )

        resolved_model = ensure_hand_model(model_path)
        self.min_open_fingers = min_open_fingers

        options = mp_vision.HandLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(resolved_model)),
            running_mode=mp_vision.RunningMode.VIDEO,
            num_hands=2,
            min_hand_detection_confidence=min_detection_conf,
            min_hand_presence_confidence=0.52,
            min_tracking_confidence=0.52,
        )
        self._landmarker = mp_vision.HandLandmarker.create_from_options(options)
        self._last_ts_ms = 0

        self._smooth_x: Optional[float] = None
        self._smooth_y: Optional[float] = None
        self._open_streak = 0
        self._lost_frames = 0
        self._jump_candidate: Optional[Tuple[int, int]] = None

    def close(self) -> None:
        try:
            self._landmarker.close()
        except Exception:
            pass

    def reset_tracking_state(self) -> None:
        self._smooth_x = None
        self._smooth_y = None
        self._open_streak = 0
        self._lost_frames = 0
        self._jump_candidate = None

    def detect(self, frame_bgr: np.ndarray) -> HandDetection:
        h, w = frame_bgr.shape[:2]
        rgb = np.ascontiguousarray(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB))
        mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)

        now_ms = int(time.monotonic() * 1000)
        ts_ms = max(self._last_ts_ms + 1, now_ms)
        self._last_ts_ms = ts_ms

        result = self._landmarker.detect_for_video(mp_img, ts_ms)

        if not result.hand_landmarks:
            self._open_streak = 0
            self._jump_candidate = None
            self._lost_frames += 1
            if self._lost_frames >= LOST_GRACE_FRAMES:
                self._smooth_x = None
                self._smooth_y = None
            return HandDetection(status_text="EL YOK (DUR)")

        # Önceki takip edilen ele yapışkan referans (2 el arasında zıplamayı engeller)
        ref_x = self._smooth_x if self._smooth_x is not None else (w / 2.0)
        ref_y = self._smooth_y if self._smooth_y is not None else (h / 2.0)

        candidates: List[HandDetection] = []
        for idx, lm_list in enumerate(result.hand_landmarks):
            pts_px = [
                (
                    max(0, min(w - 1, int(round(lm.x * w)))),
                    max(0, min(h - 1, int(round(lm.y * h)))),
                )
                for lm in lm_list
            ]
            is_open, open_cnt, palm_center, palm_r = analyze_hand_landmarks(
                pts_px, min_open_fingers=self.min_open_fingers
            )
            xs = [p[0] for p in pts_px]
            ys = [p[1] for p in pts_px]
            hand_label = ""
            if result.handedness and idx < len(result.handedness) and result.handedness[idx]:
                hand_label = result.handedness[idx][0].category_name

            candidates.append(
                HandDetection(
                    hand_found=True,
                    is_open=is_open,
                    tracking_active=False,
                    palm_center=palm_center,
                    palm_radius=palm_r,
                    open_fingers=open_cnt,
                    handedness=hand_label,
                    landmarks_px=pts_px,
                    bbox=(min(xs), min(ys), max(xs), max(ys)),
                    status_text="AVUC ACIK" if is_open else "EL KAPALI (DUR)",
                )
            )

        open_hands = [c for c in candidates if c.is_open]
        if open_hands:
            chosen = min(
                open_hands,
                key=lambda c: math.hypot(c.palm_center[0] - ref_x, c.palm_center[1] - ref_y),
            )
            self._lost_frames = 0
            px, py = chosen.palm_center

            # Tek karede aşırı sıçrama koruması (yanlış tespit / başka el parlaması)
            if self._smooth_x is not None and self._smooth_y is not None:
                jump = math.hypot(px - self._smooth_x, py - self._smooth_y)
                if jump > MAX_SINGLE_JUMP_PX:
                    if self._jump_candidate is not None and math.hypot(
                        px - self._jump_candidate[0], py - self._jump_candidate[1]
                    ) <= 75.0:
                        # Yeni konum 2. karede de doğrulandı -> güvenle geç
                        self._smooth_x, self._smooth_y = float(px), float(py)
                        self._jump_candidate = None
                    else:
                        # İlk ani sıçramayı yoksay, mevcut kararlı noktayı koru
                        self._jump_candidate = (px, py)
                        chosen.smooth_palm = (int(round(self._smooth_x)), int(round(self._smooth_y)))
                        chosen.tracking_active = self._open_streak >= OPEN_CONFIRM_FRAMES
                        chosen.status_text = "AVUC ACIK - ODAKLANIYOR" if chosen.tracking_active else "ONAYLANIYOR"
                        return chosen
                else:
                    self._jump_candidate = None
                    a = PALM_SMOOTH_ALPHA
                    self._smooth_x = a * px + (1.0 - a) * self._smooth_x
                    self._smooth_y = a * py + (1.0 - a) * self._smooth_y
            else:
                self._smooth_x, self._smooth_y = float(px), float(py)
                self._jump_candidate = None

            self._open_streak += 1
            chosen.smooth_palm = (int(round(self._smooth_x)), int(round(self._smooth_y)))
            chosen.tracking_active = self._open_streak >= OPEN_CONFIRM_FRAMES
            chosen.status_text = (
                "AVUC ACIK - ODAKLANIYOR"
                if chosen.tracking_active
                else f"ACIK EL ONAY [{self._open_streak}/{OPEN_CONFIRM_FRAMES}]"
            )
            return chosen

        # Kapalı yumruk -> HİÇ BEKLEMEDEN sıfırla ve durdur
        chosen = candidates[0]
        self.reset_tracking_state()
        chosen.smooth_palm = chosen.palm_center
        chosen.tracking_active = False
        chosen.status_text = f"EL KAPALI ({chosen.open_fingers}/5) — DUR"
        return chosen


# -----------------------------------------------------------------------------
# TEK EKSENLİ ADIM-VE-BEKLE (STEP-AND-LOOK) + TERS YÖN KORUMA DURUM MAKİNESİ
# -----------------------------------------------------------------------------
class _AxisStepState:
    """Bir 360° servo ekseni için aşım/savrulma ve ters-yön korumalı adım makinesi."""

    def __init__(self, axis_name: str, fine_zone: int, far_zone: int, fine_spd: int, mid_spd: int, far_spd: int) -> None:
        self.axis_name = axis_name
        self.fine_zone = fine_zone
        self.far_zone = far_zone
        self.fine_spd = fine_spd
        self.mid_spd = mid_spd
        self.far_spd = far_spd
        self.reset()

    def reset(self) -> None:
        self.locked = False
        self.phase = "IDLE"          # IDLE | PULSE | SETTLE
        self.phase_end_ts = 0.0
        self.active_dir = 0          # Mevcut darbenin mantıksal yönü (-1, 0, +1)
        self.active_speed = 0
        self.last_nonzero_dir = 0
        self.last_move_end_ts = 0.0
        self.pulse_start_abs_err: Optional[float] = None
        self.diverge_count = 0
        self.diverge_pause_until = 0.0
        self.warning = ""

    def step(
        self,
        err: int,
        desired_dir: int,
        deadzone: int,
        speed_scale: float,
        now: float,
        new_frame: bool,
    ) -> Tuple[int, int, bool, bool]:
        """Dönüş: (mantıksal_yön, hız, kilitli_mi, ince_mod_mu)."""
        abs_err = abs(err)

        # 1) Kilit histerezisi: merkeze girdiyse çıkış eşiğine kadar kıpırdama!
        exit_dz = deadzone + LOCK_HYSTERESIS_PX
        if self.locked:
            if abs_err <= exit_dz:
                self.phase = "IDLE"
                self.active_dir = 0
                self.active_speed = 0
                self.diverge_count = 0
                self.warning = ""
                return 0, 0, True, False
            self.locked = False

        if abs_err <= deadzone or desired_dir == 0:
            self.locked = True
            self.phase = "IDLE"
            self.active_dir = 0
            self.active_speed = 0
            self.diverge_count = 0
            self.warning = ""
            return 0, 0, True, False

        # 2) Ters yön / uzaklaşma koruma freni aktifse bekle
        if now < self.diverge_pause_until:
            self.phase = "IDLE"
            self.active_dir = 0
            return 0, 0, False, False

        # 3) Devam eden DARBE (PULSE) aşamasındaysak:
        if self.phase == "PULSE":
            # Yeni kare hedefin ters tarafa geçtiğini gösteriyorsa darbeyi ERKEN KES!
            if new_frame and desired_dir != self.active_dir:
                self.phase = "SETTLE"
                self.phase_end_ts = now + REVERSAL_BRAKE_SEC
                self.last_move_end_ts = now
                self.active_dir = 0
                return 0, 0, False, (abs_err <= self.fine_zone)

            if now < self.phase_end_ts:
                return self.active_dir, self.active_speed, False, (abs_err <= self.fine_zone)

            # Darbe bitti -> zorunlu FREN & KAMERA BEKLEME (SETTLE) fazına geç
            settle = (
                FINE_SETTLE_SEC if abs_err <= self.fine_zone
                else (MID_SETTLE_SEC if abs_err <= self.far_zone else FAR_SETTLE_SEC)
            )
            self.phase = "SETTLE"
            self.phase_end_ts = now + settle
            self.last_move_end_ts = now
            self.active_dir = 0
            return 0, 0, False, (abs_err <= self.fine_zone)

        # 4) FREN & BEKLEME (SETTLE) aşamasındaysak -> servo durur, kamera taze kare yakalar
        if self.phase == "SETTLE":
            if now < self.phase_end_ts:
                return 0, 0, False, (abs_err <= self.fine_zone)

            # Bekleme bitti: bir önceki adım hedefi yakınlaştırdı mı yoksa uzaklaştırdı mı?
            if self.pulse_start_abs_err is not None and new_frame:
                if abs_err > (self.pulse_start_abs_err + DIVERGENCE_DELTA_PX):
                    self.diverge_count += 1
                    if self.diverge_count >= DIVERGENCE_LIMIT:
                        self.diverge_pause_until = now + DIVERGENCE_COOLDOWN_SEC
                        self.diverge_count = 0
                        self.warning = f"{self.axis_name} TERS YON? Tersle kutusunu deneyin!"
                        self.phase = "IDLE"
                        self.pulse_start_abs_err = None
                        return 0, 0, False, False
                else:
                    self.diverge_count = 0
                    self.warning = ""
                self.pulse_start_abs_err = None
            self.phase = "IDLE"

        # 5) Yeni darbe başlatmak için yalnızca taze kare onayı + yön-değişim freni kontrolü
        if not new_frame:
            return 0, 0, False, (abs_err <= self.fine_zone)

        if self.last_nonzero_dir != 0 and desired_dir != self.last_nonzero_dir:
            if (now - self.last_move_end_ts) < REVERSAL_BRAKE_SEC:
                return 0, 0, False, (abs_err <= self.fine_zone)

        # 3 bölgeli güvenli darbe süresi ve hızı seç
        if abs_err <= self.fine_zone:
            pulse_dur = FINE_PULSE_ON_SEC
            base_spd = self.fine_spd
            fine = True
        elif abs_err <= self.far_zone:
            pulse_dur = MID_PULSE_ON_SEC
            base_spd = self.mid_spd
            fine = False
        else:
            pulse_dur = FAR_PULSE_ON_SEC
            base_spd = self.far_spd
            fine = False

        spd = max(8, min(36, int(round(base_spd * speed_scale))))
        self.phase = "PULSE"
        self.phase_end_ts = now + pulse_dur
        self.active_dir = desired_dir
        self.active_speed = spd
        self.last_nonzero_dir = desired_dir
        self.pulse_start_abs_err = float(abs_err)
        return desired_dir, spd, False, fine


class FineCenter360Controller:
    """
    Çift MG996R 360° servo için gecikmeye dayanıklı Adım-ve-Bekle (Step-and-Look)
    tam-merkez hizalama denetleyicisi.
    """

    def __init__(
        self,
        deadzone_x: int = DEADZONE_X,
        deadzone_y: int = DEADZONE_Y,
        speed_scale: float = 1.0,
    ) -> None:
        self.deadzone_x = deadzone_x
        self.deadzone_y = deadzone_y
        self.speed_scale = speed_scale
        self._pan = _AxisStepState("ALT (A/D)", FINE_ZONE_X, FAR_ZONE_X, PAN_FINE_SPEED, PAN_MID_SPEED, PAN_FAR_SPEED)
        self._tilt = _AxisStepState("UST (W/S)", FINE_ZONE_Y, FAR_ZONE_Y, TILT_FINE_SPEED, TILT_MID_SPEED, TILT_FAR_SPEED)

    def reset(self) -> None:
        self._pan.reset()
        self._tilt.reset()

    def compute(
        self,
        palm_point: Optional[Tuple[int, int]],
        aim_point: Tuple[int, int],
        frame_size: Tuple[int, int],
        tracking_active: bool,
        invert_pan: bool = False,
        invert_tilt: bool = False,
        now: Optional[float] = None,
        new_frame: bool = True,
    ) -> TurretTrackCommand:
        if not tracking_active or palm_point is None:
            self.reset()
            return TurretTrackCommand()

        t_now = time.monotonic() if now is None else now
        px, py = palm_point
        ax, ay = aim_point
        err_x = px - ax
        err_y = py - ay

        scale = max(0.5, min(1.6, self.speed_scale))

        # İstenen fiziksel yön (görüntü koordinatı -> kule yönü)
        want_pan = 1 if err_x > 0 else (-1 if err_x < 0 else 0)
        want_tilt = -1 if err_y > 0 else (1 if err_y < 0 else 0)

        pan_dir, pan_spd, pan_locked, pan_fine = self._pan.step(
            err_x, want_pan, self.deadzone_x, scale, t_now, new_frame
        )
        tilt_dir, tilt_spd, tilt_locked, tilt_fine = self._tilt.step(
            err_y, want_tilt, self.deadzone_y, scale, t_now, new_frame
        )

        if invert_pan:
            pan_dir = -pan_dir
        if invert_tilt:
            tilt_dir = -tilt_dir

        warn = self._pan.warning or self._tilt.warning
        locked = pan_locked and tilt_locked
        return TurretTrackCommand(
            pan_dir=pan_dir,
            tilt_dir=tilt_dir,
            pan_speed=pan_spd,
            tilt_speed=tilt_spd,
            err_x=err_x,
            err_y=err_y,
            locked=locked,
            fine_mode=(pan_fine or tilt_fine) and not locked,
            warning_text=warn,
        )
