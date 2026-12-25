# =============================================================================
# ATA-PARS Hava Savunma Sistemi Maketi - Ana Program (main.py)
# =============================================================================
# Çalıştırma Örnekleri:
#   1) Donanımsız simülasyon (eğitilmiş YOLO modeli ile):
#        python main.py --sim
#   2) Donanımsız simülasyon (model eğitmeden önce hızlı HSV renk testi):
#        python main.py --sim --hsv-demo
#   3) Video dosyasıyla test:
#        python main.py --sim --source ornek_video.mp4
#   4) Gerçek Arduino donanımı ile çalışma:
#        python main.py --hardware --port COM3
#   5) Lazer-kamera hizalama (kalibrasyon) yardımcısı:
#        python main.py --sim --hsv-demo --calibrate
# =============================================================================

import argparse
from datetime import datetime
from pathlib import Path
import sys
import time
from typing import Tuple, Union

import cv2

import config
from modules.detector import BalloonDetector
from modules.hud import draw_hud
from modules.safety_logic import SafetyController
from modules.serial_comm import TurretCommunicator
from modules.servo_controller import ServoController


def parse_args() -> argparse.Namespace:
    """Komut satırı parametrelerini okur (verilmeyenler config.py'den alınır)."""
    parser = argparse.ArgumentParser(
        description="ATA-PARS Hava Savunma Sistemi Maketi - Balon Takip ve İşaretleme"
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--sim", action="store_true", help="Donanım olmadan simülasyon modunda çalıştır"
    )
    mode_group.add_argument(
        "--hardware", action="store_true", help="Gerçek Arduino donanımı ile çalıştır"
    )

    parser.add_argument(
        "--source",
        type=str,
        default=str(config.VIDEO_SOURCE),
        help="Kamera indeksi (0, 1...) veya video dosyası yolu",
    )
    parser.add_argument(
        "--port", type=str, default=config.SERIAL_PORT, help="Arduino seri portu (örn. COM3)"
    )
    parser.add_argument(
        "--model", type=str, default=config.MODEL_PATH, help="YOLO best.pt model yolu"
    )
    parser.add_argument(
        "--conf",
        type=float,
        default=config.YOLO_CONF_THRESHOLD,
        help="YOLO güven eşiği (0.0 - 1.0)",
    )
    parser.add_argument(
        "--hsv-demo",
        action="store_true",
        help="YOLO modeli olmadan test için basit HSV renk tespitini kullan",
    )
    parser.add_argument(
        "--no-laser",
        action="store_true",
        help="Başlangıçta lazeri devre dışı bırak (mekanik test için güvenli)",
    )
    parser.add_argument(
        "--calibrate",
        action="store_true",
        help="Kalibrasyon modu: ekranda lazer noktasına tıklayarak ofset hesapla",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="OpenCV penceresi açmadan çalıştır (otomatik testler için)",
    )
    parser.add_argument(
        "--max-frames",
        type=int,
        default=0,
        help="0'dan büyükse belirtilen kare sayısından sonra otomatik çık",
    )
    return parser.parse_args()


def parse_video_source(source_str: str) -> Union[int, str]:
    """'0' gibi sayısal kaynakları kamera indeksine, dosya yollarını string'e çevirir."""
    if source_str.isdigit():
        return int(source_str)
    return source_str


def open_video_capture(source: Union[int, str]) -> Tuple[cv2.VideoCapture, bool]:
    """
    Webcam veya video dosyasını açar.
    Dönüş: (VideoCapture nesnesi, is_video_file)
    """
    is_video_file = isinstance(source, str)

    if not is_video_file:
        # Windows'ta DirectShow kullanımı kamera açılma süresini belirgin şekilde kısaltır
        if sys.platform.startswith("win") and config.USE_DSHOW_ON_WINDOWS:
            cap = cv2.VideoCapture(source, cv2.CAP_DSHOW)
            if not cap.isOpened():
                cap = cv2.VideoCapture(source)
        else:
            cap = cv2.VideoCapture(source)

        cap.set(cv2.CAP_PROP_FRAME_WIDTH, config.FRAME_WIDTH)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config.FRAME_HEIGHT)
        cap.set(cv2.CAP_PROP_FPS, config.CAMERA_FPS)
    else:
        if not Path(source).exists():
            raise FileNotFoundError(f"Video dosyası bulunamadı: {source}")
        cap = cv2.VideoCapture(source)

    if not cap.isOpened():
        raise RuntimeError(
            f"Görüntü kaynağı açılamadı: {source}\n"
            "Kontrol edin: Kamera bağlı mı? Başka bir uygulama kamerayı kullanıyor mu? "
            "Farklı bir indeks deneyin (--source 1)."
        )
    return cap, is_video_file


def main() -> None:
    """Ana takip, güvenlik ve görselleştirme döngüsü."""
    args = parse_args()

    # Çalışma modunu belirle (CLI bayrağı önceliklidir)
    if args.sim:
        simulation_mode = True
    elif args.hardware:
        simulation_mode = False
    else:
        simulation_mode = config.SIMULATION_MODE

    backend = "hsv_demo" if args.hsv_demo else config.DETECTION_BACKEND
    source = parse_video_source(args.source)

    # Kalibrasyon ofsetleri (kalibrasyon modunda fare tıklamasıyla canlı güncellenebilir)
    aim_offset = {"x": int(config.AIM_OFFSET_X), "y": int(config.AIM_OFFSET_Y)}
    frame_dim = {"w": config.FRAME_WIDTH, "h": config.FRAME_HEIGHT}

    def on_mouse_click(event: int, x: int, y: int, _flags: int, _param: object) -> None:
        """Kalibrasyon modunda lazer noktasına tıklanınca ofseti hesaplar."""
        if args.calibrate and event == cv2.EVENT_LBUTTONDOWN:
            new_ox = x - (frame_dim["w"] // 2)
            new_oy = y - (frame_dim["h"] // 2)
            aim_offset["x"] = new_ox
            aim_offset["y"] = new_oy
            print("\n" + "=" * 60)
            print("[KALIBRASYON] Yeni nişan ofseti hesaplandı!")
            print(f"  Tıklanan nokta : ({x}, {y})")
            print(f"  Görüntü merkezi: ({frame_dim['w'] // 2}, {frame_dim['h'] // 2})")
            print("  config.py dosyanıza şu satırları yazın:")
            print(f"    AIM_OFFSET_X = {new_ox}")
            print(f"    AIM_OFFSET_Y = {new_oy}")
            print("=" * 60 + "\n")

    # Alt sistemleri başlat
    detector = BalloonDetector(
        backend=backend,
        model_path=args.model,
        conf_threshold=args.conf,
    )
    servo = ServoController()
    safety = SafetyController()
    if args.no_laser:
        safety.laser_enabled = False
        print("[BILGI] --no-laser bayrağı aktif: Lazer başlangıçta devre dışı.")

    comm = TurretCommunicator(
        simulation_mode=simulation_mode,
        port=args.port,
        baudrate=config.SERIAL_BAUDRATE,
    )

    cap = None
    try:
        # Donanım bağlantısını aç (simülasyonda sanal olarak bağlanır)
        if not comm.connect() and not simulation_mode:
            print(
                "[UYARI] Arduino bağlantısı kurulamadı! Güvenlik gereği lazer ve "
                "buzzer pasif kalacak; yalnızca görüntü izleme devam edecek."
            )

        cap, is_video_file = open_video_capture(source)
        print("[BILGI] Sistem çalışıyor. Çıkmak için pencerede 'q' veya ESC tuşuna basın.")

        if not args.headless:
            cv2.namedWindow(config.WINDOW_NAME, cv2.WINDOW_NORMAL)
            if args.calibrate:
                cv2.setMouseCallback(config.WINDOW_NAME, on_mouse_click)
                print("[KALIBRASYON] Ekranda gördüğünüz lazer noktasına sol tıklayın.")

        prev_time = time.monotonic()
        last_enemy_seen_time = prev_time - config.SCAN_DELAY_AFTER_LOST_SEC
        fps_smooth = 0.0
        frame_count = 0

        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                if is_video_file and config.LOOP_VIDEO:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    continue
                print("[BILGI] Görüntü akışı sona erdi.")
                break

            now = time.monotonic()
            dt = max(0.001, now - prev_time)
            prev_time = now
            inst_fps = 1.0 / dt
            fps_smooth = inst_fps if fps_smooth == 0.0 else (0.90 * fps_smooth + 0.10 * inst_fps)

            h, w = frame.shape[:2]
            frame_dim["w"], frame_dim["h"] = w, h

            # Kalibreli nişan noktası (görüntü merkezi + ofset)
            aim_x = max(0, min(w - 1, (w // 2) + aim_offset["x"]))
            aim_y = max(0, min(h - 1, (h // 2) + aim_offset["y"]))
            aim_point = (aim_x, aim_y)

            # 1) YOLO (veya demo HSV) ile tüm balonları tespit et
            enemies, friends = detector.detect(frame)

            # 2) Sadece düşman balonlar (sari_balon) arasından nişan merkezine en yakınını seç
            selected_enemy = detector.select_closest_enemy(enemies, aim_point)

            # 3) Servo kontrolü (kapalı döngü PID veya TARAMA/MERKEZ modu)
            if selected_enemy is not None:
                last_enemy_seen_time = now
                track_res = servo.update_tracking(
                    target_center=selected_enemy.center,
                    aim_point=aim_point,
                    frame_size=(w, h),
                    dt=dt,
                )
                in_deadzone = track_res.in_deadzone
            else:
                in_deadzone = False
                time_since_lost = now - last_enemy_seen_time
                servo.update_no_target(dt=dt, time_since_lost=time_since_lost)

            # 4) Lazer güvenliği ve buzzer karar mekanizması
            state = safety.update(
                target_enemy=selected_enemy,
                friends=friends,
                aim_point=aim_point,
                in_deadzone=in_deadzone,
                comm_healthy=comm.connected,
                now=now,
            )

            # 5) Arduino'ya (veya simülasyona) PAN,TILT,LASER,BUZZER paketini gönder
            pan_int, tilt_int = servo.get_int_angles()
            comm.send_command(
                pan=pan_int,
                tilt=tilt_int,
                laser=state.laser_on,
                buzzer_code=state.buzzer_code,
            )

            # 6) Ekrana kutular, artı işareti, sanal lazer ve telemetri bilgilerini çiz
            if not args.headless:
                display_frame = draw_hud(
                    frame=frame,
                    enemies=enemies,
                    friends=friends,
                    selected_enemy=selected_enemy,
                    aim_point=aim_point,
                    pan_angle=servo.pan,
                    tilt_angle=servo.tilt,
                    state=state,
                    fps=fps_smooth,
                    simulation_mode=simulation_mode,
                    backend_name=backend,
                    calibrate_mode=args.calibrate,
                )
                cv2.imshow(config.WINDOW_NAME, display_frame)

                # Klavye kontrolleri
                key = cv2.waitKey(1) & 0xFF
                if key in (ord("q"), ord("Q"), 27):  # q veya ESC
                    print("[BILGI] Kullanıcı çıkış istedi.")
                    break
                elif key in (ord("l"), ord("L")):
                    safety.laser_enabled = not safety.laser_enabled
                    durum = "ETKIN" if safety.laser_enabled else "DEVRE DISI"
                    print(f"[KONTROL] Lazer anahtarı değiştirildi -> {durum}")
                elif key in (ord("b"), ord("B")):
                    safety.buzzer_enabled = not safety.buzzer_enabled
                    durum = "ETKIN" if safety.buzzer_enabled else "DEVRE DISI"
                    print(f"[KONTROL] Buzzer anahtarı değiştirildi -> {durum}")
                elif key in (ord("r"), ord("R")):
                    servo.reset_to_center()
                    safety.reset_lock()
                    print("[KONTROL] Servolar merkez konumuna sıfırlandı.")
                elif key in (ord("s"), ord("S")):
                    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                    shot_path = config.BASE_DIR / f"ekran_goruntusu_{ts}.png"
                    cv2.imwrite(str(shot_path), display_frame)
                    print(f"[BILGI] Ekran görüntüsü kaydedildi: {shot_path}")

            frame_count += 1
            if args.max_frames > 0 and frame_count >= args.max_frames:
                print(f"[BILGI] Hedef kare sayısına ({args.max_frames}) ulaşıldı, çıkılıyor.")
                break

    except KeyboardInterrupt:
        print("\n[BILGI] Ctrl+C algılandı, güvenli kapatma yapılıyor...")
    finally:
        # GÜVENLİK GARANTİSİ: Program nasıl biterse bitsin lazer ve buzzer HEMEN kapatılır!
        comm.safe_shutdown()
        if cap is not None:
            cap.release()
        if not args.headless:
            cv2.destroyAllWindows()
        print("[BILGI] Sistem güvenli şekilde kapatıldı.")


if __name__ == "__main__":
    main()
