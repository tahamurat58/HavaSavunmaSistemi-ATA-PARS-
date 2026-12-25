# =============================================================================
# Kapalı Döngü Pan-Tilt Servo Kontrol Modülü (modules/servo_controller.py)
# =============================================================================
# - Kamera pan-tilt mekanizması üzerinde olduğu için kapalı döngü (closed-loop) çalışır.
# - Piksel hatasını normalize ederek PID kontrol uygular.
# - Ölü bölge (deadzone) ile merkez çevresinde servo titremesini engeller.
# - Adım sınırı (MAX_STEP) ve düşük geçiren filtre (SERVO_SMOOTHING) ile yumuşatır.
# - Açı sınırlarını (0-180 içinde) garanti eder ve hedef yoksa TARAMA/MERKEZ modunu yürütür.
# =============================================================================

from dataclasses import dataclass
from typing import Optional, Tuple

import config


def _clamp(value: float, low: float, high: float) -> float:
    """Değeri [low, high] aralığına sınırlar."""
    return max(low, min(high, value))


@dataclass
class TrackingResult:
    """Bir karelik servo kontrol döngüsünün çıktısı."""
    pan: float
    tilt: float
    err_x: int
    err_y: int
    in_deadzone: bool


class ServoController:
    """Pan (yatay) ve Tilt (dikey) servoları için PID + tarama denetleyicisi."""

    def __init__(self) -> None:
        # Mutlak güvenlik: açı sınırları her zaman 0..180 aralığında olmalı
        self.pan_min = _clamp(config.PAN_MIN, 0.0, 180.0)
        self.pan_max = _clamp(config.PAN_MAX, 0.0, 180.0)
        self.tilt_min = _clamp(config.TILT_MIN, 0.0, 180.0)
        self.tilt_max = _clamp(config.TILT_MAX, 0.0, 180.0)

        # Başlangıç açıları (merkez)
        self.pan = _clamp(config.PAN_CENTER, self.pan_min, self.pan_max)
        self.tilt = _clamp(config.TILT_CENTER, self.tilt_min, self.tilt_max)

        # Tarama açıları (güvenli sınırlar içinde kalacak şekilde)
        self.scan_min_pan = _clamp(config.SCAN_MIN_PAN, self.pan_min, self.pan_max)
        self.scan_max_pan = _clamp(config.SCAN_MAX_PAN, self.pan_min, self.pan_max)
        self.scan_tilt = _clamp(config.SCAN_TILT_ANGLE, self.tilt_min, self.tilt_max)
        self._scan_direction = 1.0  # +1: sağa/artış, -1: sola/azalış

        # PID iç durum değişkenleri
        self._integral_x = 0.0
        self._integral_y = 0.0
        self._prev_norm_x: Optional[float] = None
        self._prev_norm_y: Optional[float] = None

        # Yumuşatma filtresi (son uygulanan adım)
        self._smooth_step_pan = 0.0
        self._smooth_step_tilt = 0.0

    def reset_pid(self) -> None:
        """Hedef kaybolduğunda veya merkezleme yapıldığında PID geçmişini sıfırlar."""
        self._integral_x = 0.0
        self._integral_y = 0.0
        self._prev_norm_x = None
        self._prev_norm_y = None
        self._smooth_step_pan = 0.0
        self._smooth_step_tilt = 0.0

    def reset_to_center(self) -> None:
        """Servoları anında merkez açıya ve temiz PID durumuna sıfırlar."""
        self.pan = _clamp(config.PAN_CENTER, self.pan_min, self.pan_max)
        self.tilt = _clamp(config.TILT_CENTER, self.tilt_min, self.tilt_max)
        self.reset_pid()

    def update_tracking(
        self,
        target_center: Tuple[int, int],
        aim_point: Tuple[int, int],
        frame_size: Tuple[int, int],
        dt: float,
    ) -> TrackingResult:
        """
        Seçilen düşman balonun merkezini nişan noktasına getirmek için
        pan ve tilt açılarını kapalı döngü PID ile günceller.
        """
        # Aşırı küçük/büyük dt değerlerini kararlılık için sınırla
        dt = _clamp(dt, 0.005, 0.20)
        frame_w, frame_h = frame_size
        tx, ty = target_center
        ax, ay = aim_point

        # Piksel hatası:
        #   err_x > 0 -> hedef nişan merkezinin SAĞINDA
        #   err_y > 0 -> hedef nişan merkezinin ALTINDA
        err_x = tx - ax
        err_y = ty - ay

        in_deadzone_x = abs(err_x) <= config.DEADZONE_X
        in_deadzone_y = abs(err_y) <= config.DEADZONE_Y
        in_deadzone = in_deadzone_x and in_deadzone_y

        # Normalize hata [-1.0, +1.0] (çözünürlük değişse de PID katsayıları tutarlı kalır)
        half_w = max(1.0, frame_w / 2.0)
        half_h = max(1.0, frame_h / 2.0)
        norm_x = 0.0 if in_deadzone_x else _clamp(err_x / half_w, -1.0, 1.0)
        norm_y = 0.0 if in_deadzone_y else _clamp(err_y / half_h, -1.0, 1.0)

        # ---- PAN (Yatay) PID ----
        if in_deadzone_x:
            self._prev_norm_x = 0.0
            self._smooth_step_pan = 0.0
            step_pan = 0.0
        else:
            self._integral_x = _clamp(
                self._integral_x + norm_x * dt,
                -config.PID_INTEGRAL_LIMIT,
                config.PID_INTEGRAL_LIMIT,
            )
            deriv_x = 0.0 if self._prev_norm_x is None else (norm_x - self._prev_norm_x) / dt
            self._prev_norm_x = norm_x

            raw_pan = (
                config.KP_PAN * norm_x
                + config.KI_PAN * self._integral_x
                + config.KD_PAN * deriv_x
            )
            # Adım sınırı + üstel yumuşatma
            clamped_pan = _clamp(raw_pan, -config.MAX_STEP_PAN, config.MAX_STEP_PAN)
            alpha = _clamp(config.SERVO_SMOOTHING, 0.05, 1.0)
            self._smooth_step_pan = alpha * clamped_pan + (1.0 - alpha) * self._smooth_step_pan
            step_pan = _clamp(self._smooth_step_pan, -config.MAX_STEP_PAN, config.MAX_STEP_PAN)

        # ---- TILT (Dikey) PID ----
        if in_deadzone_y:
            self._prev_norm_y = 0.0
            self._smooth_step_tilt = 0.0
            step_tilt = 0.0
        else:
            self._integral_y = _clamp(
                self._integral_y + norm_y * dt,
                -config.PID_INTEGRAL_LIMIT,
                config.PID_INTEGRAL_LIMIT,
            )
            deriv_y = 0.0 if self._prev_norm_y is None else (norm_y - self._prev_norm_y) / dt
            self._prev_norm_y = norm_y

            raw_tilt = (
                config.KP_TILT * norm_y
                + config.KI_TILT * self._integral_y
                + config.KD_TILT * deriv_y
            )
            clamped_tilt = _clamp(raw_tilt, -config.MAX_STEP_TILT, config.MAX_STEP_TILT)
            alpha = _clamp(config.SERVO_SMOOTHING, 0.05, 1.0)
            self._smooth_step_tilt = alpha * clamped_tilt + (1.0 - alpha) * self._smooth_step_tilt
            step_tilt = _clamp(self._smooth_step_tilt, -config.MAX_STEP_TILT, config.MAX_STEP_TILT)

        # Yön tersleme ayarları (servo montaj yönüne göre config'ten çevrilebilir)
        pan_sign = -1.0 if config.INVERT_PAN else 1.0
        tilt_sign = -1.0 if config.INVERT_TILT else 1.0

        # Yeni açıları güvenli sınırlar ve mutlak [0, 180] içinde güncelle
        self.pan = _clamp(self.pan + pan_sign * step_pan, self.pan_min, self.pan_max)
        self.tilt = _clamp(self.tilt + tilt_sign * step_tilt, self.tilt_min, self.tilt_max)

        return TrackingResult(
            pan=self.pan,
            tilt=self.tilt,
            err_x=err_x,
            err_y=err_y,
            in_deadzone=in_deadzone,
        )

    def update_no_target(self, dt: float, time_since_lost: float) -> Tuple[float, float]:
        """
        Düşman hedef yokken servoları yönetir:
        - SCAN_DELAY_AFTER_LOST_SEC boyunca mevcut konumda bekler (ani kopmaları sönümler)
        - Sonrasında NO_TARGET_MODE ayarına göre yavaş tarama (SCAN) veya merkezleme (CENTER) yapar.
        """
        dt = _clamp(dt, 0.005, 0.20)
        self.reset_pid()

        if time_since_lost < config.SCAN_DELAY_AFTER_LOST_SEC:
            return self.pan, self.tilt

        step = config.SCAN_SPEED_DEG_PER_SEC * dt
        mode = config.NO_TARGET_MODE.upper().strip()

        if mode == "SCAN":
            # Pan servosunu sağa-sola yumuşakça tara
            self.pan += self._scan_direction * step
            if self.pan >= self.scan_max_pan:
                self.pan = self.scan_max_pan
                self._scan_direction = -1.0
            elif self.pan <= self.scan_min_pan:
                self.pan = self.scan_min_pan
                self._scan_direction = 1.0

            # Tilt servosunu tarama yüksekliğine yumuşakça getir
            self.tilt = self._move_towards(self.tilt, self.scan_tilt, step)
        else:
            # CENTER modu: servoları yumuşakça merkez konumuna getirip beklet
            self.pan = self._move_towards(self.pan, config.PAN_CENTER, step)
            self.tilt = self._move_towards(self.tilt, config.TILT_CENTER, step)

        self.pan = _clamp(self.pan, self.pan_min, self.pan_max)
        self.tilt = _clamp(self.tilt, self.tilt_min, self.tilt_max)
        return self.pan, self.tilt

    @staticmethod
    def _move_towards(current: float, target: float, max_step: float) -> float:
        """Mevcut açıyı hedef açıya en fazla max_step kadar yaklaştırır."""
        diff = target - current
        if abs(diff) <= max_step:
            return target
        return current + (max_step if diff > 0 else -max_step)

    def get_int_angles(self) -> Tuple[int, int]:
        """Arduino'ya gönderilmek üzere 0-180 aralığında tamsayı (pan, tilt) döner."""
        pan_int = int(_clamp(round(self.pan), 0, 180))
        tilt_int = int(_clamp(round(self.tilt), 0, 180))
        return pan_int, tilt_int
