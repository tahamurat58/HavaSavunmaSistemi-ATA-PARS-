# =============================================================================
# Lazer Güvenlik ve Buzzer Durum Makinesi (modules/safety_logic.py)
# =============================================================================
# Lazerin SADECE tüm güvenlik şartları aynı anda sağlandığında yanmasını garanti eder:
#   1) LASER_ENABLED == True ve haberleşme sağlıklı
#   2) Hedef sınıfı kesinlikle DÜŞMAN (sari_balon)
#   3) Dost balon (yesil_balon) nişan/hedef bölgesine girmemiş
#   4) Hedef ardışık LOCK_FRAMES (varsayılan 5) karedir ölü bölgede ve
#      güven skoru LASER_MIN_CONF üzerinde
#   5) Sürekli yanma sınırı (LASER_MAX_ON_SEC) aşılmamış ve soğuma bitmiş
#
# Buzzer mantığı tamamen zaman damgası (monotonic) tabanlıdır; döngüyü bloklamaz.
# =============================================================================

from dataclasses import dataclass
import time
from typing import List, Optional, Tuple

import config
from modules.detector import Detection


@dataclass
class SystemState:
    """Her karede hesaplanan mod, lazer ve buzzer durumu."""
    mode: str                    # "TARAMA", "TESPIT", "KILITLENDI"
    laser_on: bool               # True -> lazer yak, False -> lazer kapalı
    laser_status_text: str       # Ekranda gösterilecek durum açıklaması (ASCII)
    buzzer_code: int             # 0=sessiz, 1=yavaş, 2=hızlı, 3=dost bip
    buzzer_status_text: str      # Ekranda gösterilecek buzzer açıklaması (ASCII)
    lock_counter: int            # Ardışık hizalanma sayacı (0..LOCK_FRAMES)
    friend_in_danger_zone: bool  # Dost balon hedef bölgesinde mi?
    cooldown_remaining: float    # Kalan lazer soğuma süresi (sn)


class SafetyController:
    """Lazer güvenliği, kilitlenme sayacı, soğuma ve buzzer mantığını yönetir."""

    def __init__(self) -> None:
        # Başlangıçta lazer her zaman KAPALI
        self.laser_enabled: bool = config.LASER_ENABLED
        self.buzzer_enabled: bool = config.BUZZER_ENABLED

        self.lock_counter: int = 0
        self._laser_on_start: Optional[float] = None
        self._cooldown_until: float = 0.0

        # Dost balon bip cooldown zamanlayıcıları
        self._last_friend_beep_time: float = -1e9
        self._friend_beep_until: float = 0.0

    def reset_lock(self) -> None:
        """Kilit sayacını ve aktif lazer zamanlayıcısını anında sıfırlar."""
        self.lock_counter = 0
        self._laser_on_start = None

    @staticmethod
    def is_friend_in_aim_zone(
        friends: List[Detection], aim_point: Tuple[int, int]
    ) -> bool:
        """
        Herhangi bir dost (yeşil) balonun, nişan noktası etrafındaki ölü bölge +
        güvenlik payı alanına girip girmediğini kontrol eder.
        """
        if not friends:
            return False

        ax, ay = aim_point
        margin_x = config.DEADZONE_X + config.FRIEND_SAFETY_MARGIN_PX
        margin_y = config.DEADZONE_Y + config.FRIEND_SAFETY_MARGIN_PX

        zone_x1 = ax - margin_x
        zone_y1 = ay - margin_y
        zone_x2 = ax + margin_x
        zone_y2 = ay + margin_y

        for friend in friends:
            fx1, fy1, fx2, fy2 = friend.bbox
            # Dikdörtgen çakışma (AABB) kontrolü
            if fx1 <= zone_x2 and fx2 >= zone_x1 and fy1 <= zone_y2 and fy2 >= zone_y1:
                return True
        return False

    def update(
        self,
        target_enemy: Optional[Detection],
        friends: List[Detection],
        aim_point: Tuple[int, int],
        in_deadzone: bool,
        comm_healthy: bool,
        now: Optional[float] = None,
    ) -> SystemState:
        """
        Mevcut kare verilerine göre sistem modunu, lazeri ve buzzer komutunu belirler.
        """
        now = time.monotonic() if now is None else now
        friend_in_danger = self.is_friend_in_aim_zone(friends, aim_point)

        # ---------------------------------------------------------------------
        # 1. HEDEF VE KİLİTLENME KONTROLÜ
        # ---------------------------------------------------------------------
        has_valid_enemy = target_enemy is not None and target_enemy.is_enemy

        if not has_valid_enemy:
            # Hedef yoksa kilit ve lazer ANINDA sıfırlanır
            self.reset_lock()
            mode = "TARAMA"
        else:
            # Kilitlenme için: düşman ölü bölgede + yeterli güven + dost engeli yok
            can_count_lock = (
                in_deadzone
                and (target_enemy.conf >= config.LASER_MIN_CONF)
                and (not friend_in_danger)
            )
            if can_count_lock:
                self.lock_counter = min(self.lock_counter + 1, config.LOCK_FRAMES)
            else:
                self.lock_counter = 0

            mode = "KILITLENDI" if self.lock_counter >= config.LOCK_FRAMES else "TESPIT"

        # ---------------------------------------------------------------------
        # 2. LAZER GÜVENLİK KARARI (TÜM KOŞULLAR VE SÜRE SINIRI)
        # ---------------------------------------------------------------------
        # Sürekli yanma süresi dolduysa soğumayı başlat
        if self._laser_on_start is not None:
            elapsed_on = now - self._laser_on_start
            if elapsed_on >= config.LASER_MAX_ON_SEC:
                self._cooldown_until = now + config.LASER_COOLDOWN_SEC
                self._laser_on_start = None

        cooldown_remaining = max(0.0, self._cooldown_until - now)
        in_cooldown = cooldown_remaining > 0.0

        laser_on = False
        laser_status = "KAPALI"

        if not self.laser_enabled:
            self._laser_on_start = None
            laser_status = "DEVRE DISI"
        elif not comm_healthy:
            self._laser_on_start = None
            laser_status = "BAGLANTI YOK"
        elif friend_in_danger:
            # Dost balon hedef bölgesinde -> lazer DERHAL kapalı!
            self._laser_on_start = None
            self.lock_counter = 0
            laser_status = "DOST ENGELI"
        elif in_cooldown:
            self._laser_on_start = None
            laser_status = f"SOGUMA ({cooldown_remaining:.1f}s)"
        elif (
            has_valid_enemy
            and mode == "KILITLENDI"
            and in_deadzone
            and target_enemy.conf >= config.LASER_MIN_CONF
        ):
            laser_on = True
            if self._laser_on_start is None:
                self._laser_on_start = now
            remaining_on = max(0.0, config.LASER_MAX_ON_SEC - (now - self._laser_on_start))
            laser_status = f"ACIK ({remaining_on:.1f}s)"
        else:
            self._laser_on_start = None
            laser_status = "KAPALI"

        # ---------------------------------------------------------------------
        # 3. BUZZER KARARI (ÖNCELİK: KİLİTLENDİ > TESPİT > DOST BİP > SESSİZ)
        # ---------------------------------------------------------------------
        if not self.buzzer_enabled:
            buzzer_code = config.BUZZER_OFF
            buzzer_status = "DEVRE DISI"
        elif not comm_healthy:
            buzzer_code = config.BUZZER_OFF
            buzzer_status = "SESSIZ"
        elif mode == "KILITLENDI":
            buzzer_code = config.BUZZER_FAST_BEEP
            buzzer_status = "HIZLI BIP"
        elif mode == "TESPIT":
            buzzer_code = config.BUZZER_SLOW_BEEP
            buzzer_status = "YAVAS BIP"
        else:
            # TARAMA modunda: dost balon görülürse cooldown'lu tek kısa bip
            if friends and (now - self._last_friend_beep_time) >= config.FRIEND_BEEP_COOLDOWN_SEC:
                self._last_friend_beep_time = now
                self._friend_beep_until = now + config.FRIEND_BEEP_PULSE_SEC

            if now < self._friend_beep_until:
                buzzer_code = config.BUZZER_FRIEND_BEEP
                buzzer_status = "DOST BIP"
            else:
                buzzer_code = config.BUZZER_OFF
                buzzer_status = "SESSIZ"

        return SystemState(
            mode=mode,
            laser_on=laser_on,
            laser_status_text=laser_status,
            buzzer_code=buzzer_code,
            buzzer_status_text=buzzer_status,
            lock_counter=self.lock_counter,
            friend_in_danger_zone=friend_in_danger,
            cooldown_remaining=cooldown_remaining,
        )
