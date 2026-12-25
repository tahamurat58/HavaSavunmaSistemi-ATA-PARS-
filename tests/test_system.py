# =============================================================================
# ATA-PARS Donanımsız Otomatik Doğrulama Testleri (tests/test_system.py)
# =============================================================================
# Çalıştırma:
#   python tests/test_system.py
# =============================================================================

import os
from pathlib import Path
import subprocess
import sys
import tempfile

import cv2
import numpy as np

# Proje kök dizinini Python arama yoluna ekle
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

import config
from modules.detector import BalloonDetector, Detection
from modules.hud import draw_hud
from modules.safety_logic import SafetyController
from modules.serial_comm import TurretCommunicator
from modules.servo_controller import ServoController


def make_det(is_enemy: bool, cx: int, cy: int, conf: float = 0.85, r: int = 30) -> Detection:
    """Test için sentetik Detection nesnesi üretir."""
    return Detection(
        class_name=config.ENEMY_CLASS_NAME if is_enemy else config.FRIEND_CLASS_NAME,
        is_enemy=is_enemy,
        is_friend=not is_enemy,
        conf=conf,
        bbox=(cx - r, cy - r, cx + r, cy + r),
        center=(cx, cy),
    )


def test_target_selection_and_hsv_detector() -> None:
    """En yakın düşman seçimi ve HSV renk tespit/doğrulamasını test eder."""
    aim = (320, 240)
    far_enemy = make_det(True, 50, 50)
    near_enemy = make_det(True, 340, 250)
    selected = BalloonDetector.select_closest_enemy([far_enemy, near_enemy], aim)
    assert selected is near_enemy, "Merkeze en yakın düşman seçilmedi!"
    assert BalloonDetector.select_closest_enemy([], aim) is None

    # Sentetik sarı (düşman) ve yeşil (dost) balon çizip HSV demo ile test et
    frame = np.full((480, 640, 3), 25, dtype=np.uint8)
    cv2.circle(frame, (320, 240), 42, (0, 235, 255), -1)  # BGR sarı
    cv2.circle(frame, (120, 120), 40, (0, 200, 0), -1)    # BGR yeşil

    det = BalloonDetector(backend="hsv_demo", conf_threshold=0.5)
    enemies, friends = det.detect(frame)
    assert len(enemies) == 1, f"1 sarı düşman bekleniyordu, bulunan: {len(enemies)}"
    assert len(friends) == 1, f"1 yeşil dost bekleniyordu, bulunan: {len(friends)}"
    assert abs(enemies[0].center[0] - 320) <= 3
    assert abs(friends[0].center[0] - 120) <= 3

    # Renk doğrulama filtresini doğrudan doğrula
    assert det._verify_color_hsv(frame, enemies[0].bbox, expect_yellow=True) is True
    assert det._verify_color_hsv(frame, enemies[0].bbox, expect_yellow=False) is False
    assert det._verify_color_hsv(frame, friends[0].bbox, expect_yellow=False) is True
    assert det._verify_color_hsv(frame, friends[0].bbox, expect_yellow=True) is False
    print("[OK] Hedef seçimi ve HSV tespit/doğrulama testi geçti.")


def test_servo_closed_loop_pid_and_limits() -> None:
    """Kapalı döngü PID yakınsama, ölü bölge, adım sınırı, tersleme ve tarama testleri."""
    servo = ServoController()
    aim = (320, 240)
    # 60 derece yatay, 45 derece dikey görüş açılı sanal kamera simülasyonu
    px_per_deg_x = 640.0 / 60.0
    px_per_deg_y = 480.0 / 45.0
    target_world_pan = 108.0
    target_world_tilt = 78.0

    # 80 kare boyunca kapalı döngü takip simülasyonu
    converged = False
    for _ in range(80):
        prev_pan, prev_tilt = servo.pan, servo.tilt
        tx = int(round(aim[0] + (target_world_pan - servo.pan) * px_per_deg_x))
        ty = int(round(aim[1] + (target_world_tilt - servo.tilt) * px_per_deg_y))
        res = servo.update_tracking((tx, ty), aim, (640, 480), dt=0.033)

        # Adım sınırı ve 0-180 limiti asla aşılmamalı
        assert abs(servo.pan - prev_pan) <= config.MAX_STEP_PAN + 1e-6
        assert abs(servo.tilt - prev_tilt) <= config.MAX_STEP_TILT + 1e-6
        assert config.PAN_MIN <= servo.pan <= config.PAN_MAX
        assert config.TILT_MIN <= servo.tilt <= config.TILT_MAX
        if res.in_deadzone:
            converged = True

    assert converged, "Kapalı döngü PID hedefi ölü bölgeye getiremedi!"

    # Ölü bölge içindeyken servo kıpırdamamalı (titreme yok)
    locked_pan, locked_tilt = servo.pan, servo.tilt
    res_dz = servo.update_tracking((aim[0] + 5, aim[1] - 5), aim, (640, 480), dt=0.033)
    assert res_dz.in_deadzone is True
    assert servo.pan == locked_pan and servo.tilt == locked_tilt, "Ölü bölgede servo titredi!"

    # INVERT_PAN ve INVERT_TILT yön tersleme testi
    orig_inv_pan, orig_inv_tilt = config.INVERT_PAN, config.INVERT_TILT
    try:
        config.INVERT_PAN = False
        config.INVERT_TILT = False
        s1 = ServoController()
        s1.update_tracking((500, 400), aim, (640, 480), dt=0.033)
        delta_normal_pan = s1.pan - config.PAN_CENTER
        delta_normal_tilt = s1.tilt - config.TILT_CENTER

        config.INVERT_PAN = True
        config.INVERT_TILT = True
        s2 = ServoController()
        s2.update_tracking((500, 400), aim, (640, 480), dt=0.033)
        delta_inv_pan = s2.pan - config.PAN_CENTER
        delta_inv_tilt = s2.tilt - config.TILT_CENTER

        assert delta_normal_pan * delta_inv_pan < 0, "INVERT_PAN yönü terslemedi!"
        assert delta_normal_tilt * delta_inv_tilt < 0, "INVERT_TILT yönü terslemedi!"
    finally:
        config.INVERT_PAN = orig_inv_pan
        config.INVERT_TILT = orig_inv_tilt

    # Tarama modu testi
    s_scan = ServoController()
    start_pan = s_scan.pan
    for _ in range(30):
        s_scan.update_no_target(dt=0.05, time_since_lost=2.0)
    assert s_scan.pan != start_pan, "SCAN modunda pan servosu tarama yapmadı!"
    pan_i, tilt_i = s_scan.get_int_angles()
    assert 0 <= pan_i <= 180 and 0 <= tilt_i <= 180
    print("[OK] Kapalı döngü PID, ölü bölge, limit ve tarama testleri geçti.")


def test_laser_and_buzzer_safety() -> None:
    """Tüm lazer güvenlik koşullarını, soğuma süresini ve buzzer mantığını test eder."""
    safety = SafetyController()
    aim = (320, 240)
    enemy_good = make_det(True, 320, 240, conf=0.85)
    enemy_low_conf = make_det(True, 320, 240, conf=0.52)
    friend_far = make_det(False, 60, 60, conf=0.90)
    friend_in_zone = make_det(False, 330, 245, conf=0.90)

    t = 100.0
    # 1) Başlangıçta hedef yok -> TARAMA, lazer KAPALI, buzzer SESSIZ
    st = safety.update(None, [], aim, False, True, now=t)
    assert st.mode == "TARAMA" and st.laser_on is False and st.buzzer_code == config.BUZZER_OFF

    # 2) Dost balon görününce -> lazer KAPALI, dost bip (3), sonra cooldown
    st = safety.update(None, [friend_far], aim, False, True, now=t + 1.0)
    assert st.laser_on is False and st.buzzer_code == config.BUZZER_FRIEND_BEEP
    st = safety.update(None, [friend_far], aim, False, True, now=t + 1.5)
    assert st.buzzer_code == config.BUZZER_OFF, "Dost bip cooldown'da susmadı!"

    # 3) Düşük güven skorlu düşman -> kilitlenmemeli, lazer KAPALI, yavaş bip
    for i in range(config.LOCK_FRAMES + 2):
        st = safety.update(enemy_low_conf, [], aim, True, True, now=t + 2.0 + i * 0.04)
        assert st.laser_on is False and st.mode == "TESPIT"
        assert st.buzzer_code == config.BUZZER_SLOW_BEEP

    # 4) Ardışık LOCK_FRAMES (5) kare hizalı + yüksek güven -> 5. karede KİLİTLEN + LAZER AÇ
    for i in range(config.LOCK_FRAMES - 1):
        st = safety.update(enemy_good, [], aim, True, True, now=t + 5.0 + i * 0.04)
        assert st.laser_on is False, f"{i + 1}. karede lazer erken açıldı!"
        assert st.mode == "TESPIT"

    t_lock = t + 5.0 + (config.LOCK_FRAMES - 1) * 0.04
    st = safety.update(enemy_good, [], aim, True, True, now=t_lock)
    assert st.mode == "KILITLENDI" and st.laser_on is True and st.buzzer_code == config.BUZZER_FAST_BEEP

    # 5) Sürekli yanma sınırı (LASER_MAX_ON_SEC) dolunca lazer kapanıp soğumaya geçmeli
    st = safety.update(enemy_good, [], aim, True, True, now=t_lock + config.LASER_MAX_ON_SEC + 0.05)
    assert st.laser_on is False and st.cooldown_remaining > 0.0, "Max yanma sonrası soğuma başlamadı!"

    # Soğuma bitince tekrar yanabilmeli
    t_after_cd = t_lock + config.LASER_MAX_ON_SEC + config.LASER_COOLDOWN_SEC + 0.2
    st = safety.update(enemy_good, [], aim, True, True, now=t_after_cd)
    assert st.laser_on is True, "Soğuma bittikten sonra lazer tekrar izin vermedi!"

    # 6) Dost balon hedef bölgesine girerse lazer ANINDA kapanmalı!
    st = safety.update(enemy_good, [friend_in_zone], aim, True, True, now=t_after_cd + 0.1)
    assert st.laser_on is False and st.friend_in_danger_zone is True and st.lock_counter == 0

    # Tekrar kilitle
    for i in range(config.LOCK_FRAMES):
        st = safety.update(enemy_good, [], aim, True, True, now=t_after_cd + 1.0 + i * 0.04)
    assert st.laser_on is True

    # 7) Seri haberleşme koparsa lazer ANINDA kapanmalı!
    st = safety.update(enemy_good, [], aim, True, comm_healthy=False, now=t_after_cd + 1.5)
    assert st.laser_on is False and st.buzzer_code == config.BUZZER_OFF

    # 8) Hedef kaybolursa lazer ANINDA kapanmalı!
    st = safety.update(None, [], aim, False, comm_healthy=True, now=t_after_cd + 1.6)
    assert st.laser_on is False and st.mode == "TARAMA"

    # 9) LASER_ENABLED = False iken lazer asla yanmamalı
    safety.laser_enabled = False
    for i in range(config.LOCK_FRAMES + 2):
        st = safety.update(enemy_good, [], aim, True, True, now=t_after_cd + 3.0 + i * 0.04)
        assert st.laser_on is False
    print("[OK] Lazer güvenliği, soğuma, dost engeli ve buzzer testleri geçti.")


def test_serial_protocol_and_hud() -> None:
    """Seri paket formatını, sınır korumasını ve HUD çizimini test eder."""
    assert TurretCommunicator.format_packet(90, 75, True, 2) == "90,75,1,2\n"
    assert TurretCommunicator.format_packet(-10, 250, False, 9) == "0,180,0,3\n"

    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    enemy = make_det(True, 320, 240, conf=0.91)
    friend = make_det(False, 100, 100, conf=0.88)
    safety = SafetyController()
    for i in range(config.LOCK_FRAMES):
        st = safety.update(enemy, [friend], (320, 240), True, True, now=10.0 + i * 0.03)

    hud_img = draw_hud(
        frame=frame,
        enemies=[enemy],
        friends=[friend],
        selected_enemy=enemy,
        aim_point=(320, 240),
        pan_angle=90.0,
        tilt_angle=88.5,
        state=st,
        fps=30.0,
        simulation_mode=True,
        backend_name="yolo",
        calibrate_mode=False,
    )
    assert hud_img.shape == frame.shape
    print("[OK] Seri protokol ve HUD çizim testleri geçti.")


def test_main_end_to_end_with_synthetic_video() -> None:
    """Sentetik video oluşturup main.py'yi simülasyon + headless modda uçtan uca test eder."""
    with tempfile.TemporaryDirectory() as tmpdir:
        video_path = os.path.join(tmpdir, "test_balon.avi")
        fourcc = cv2.VideoWriter_fourcc(*"MJPG")
        writer = cv2.VideoWriter(video_path, fourcc, 25.0, (640, 480))
        assert writer.isOpened(), "Test videosu oluşturulamadı!"

        # 30 kare: İlk 10 karede sarı balon sağdan merkeze gelir, sonraki 20 kare merkezde kalır
        for i in range(30):
            img = np.full((480, 640, 3), 30, dtype=np.uint8)
            cx = 440 - i * 12 if i < 10 else 320
            cv2.circle(img, (cx, 240), 42, (0, 235, 255), -1)  # Sarı düşman
            cv2.circle(img, (90, 90), 35, (0, 200, 0), -1)     # Yeşil dost
            writer.write(img)
        writer.release()

        cmd = [
            sys.executable,
            str(ROOT_DIR / "main.py"),
            "--sim",
            "--hsv-demo",
            "--source",
            video_path,
            "--headless",
            "--max-frames",
            "25",
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        assert proc.returncode == 0, f"main.py hata verdi:\n{proc.stderr}\n{proc.stdout}"
        assert "LAZER=ACIK" in proc.stdout, f"Beklenen kilitlenme/lazer logu görülmedi:\n{proc.stdout}"
        assert "GÜVENLİ KAPATMA" in proc.stdout, "try/finally güvenli kapatma çalışmadı!"
    print("[OK] main.py sentetik video ile uçtan uca simülasyon testi geçti.")


if __name__ == "__main__":
    test_target_selection_and_hsv_detector()
    test_servo_closed_loop_pid_and_limits()
    test_laser_and_buzzer_safety()
    test_serial_protocol_and_hud()
    test_main_end_to_end_with_synthetic_video()
    print("\nTÜM OTOMATİK TESTLER BAŞARIYLA GEÇTİ!")
