# =============================================================================
# ATA-PARS Ekstra Mod — Avuç İçi Otomatik Takip + Manuel Geçişli Komuta Merkezi
# (el_takip.py)
# =============================================================================
# Varsayılan olarak birleşik güzel ATA-PARS Komuta Merkezi arayüzünü doğrudan
# OTOMATİK (Avuç İçi Takip) modunda açar; pencere içinden tek tıkla (veya
# [1] / [2] / [Tab]) istediğin an MANUEL (WASD) moda geçebilirsin.
#
# Kullanım Örnekleri:
#   1) ESP32-CAM + Arduino (COM5 otomatik bağlanır):
#        python el_takip.py --source 192.168.1.102
#   2) PC Webcam + Arduino (COM5 otomatik bağlanır):
#        python el_takip.py --source 0 --mirror
#   3) Donanımsız görsel simülasyon (sanal kule göstergesi + avuç takibi):
#        python el_takip.py --sim --source 0 --mirror
# =============================================================================

import argparse
import time

import cv2

from modules.hand_tracker import (
    DEADZONE_X,
    FineCenter360Controller,
    HandDetection,
    PalmHandTracker,
)
from modules.mobile_server import DEFAULT_MOBILE_PORT, DEFAULT_NTFY_TOPIC
from wasd_kontrol import (
    CameraStreamReader,
    DEFAULT_PAN_SPEED,
    DEFAULT_TILT_SPEED,
    MODE_AUTO,
    ORIENTATIONS,
    WasdControlApp,
    WasdTurretLink,
    apply_orientation,
    guess_arduino_port,
    list_serial_ports,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="ATA-PARS Avuç İçi Takip + Manuel Geçişli Komuta Merkezi"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--sim", action="store_true", help="Donanım olmadan simülasyon modunda aç")
    mode.add_argument("--hardware", action="store_true", help="Gerçek Arduino Uno ile bağlan")

    parser.add_argument(
        "--source", "--cam",
        dest="source",
        type=str,
        default="0",
        help="Kamera kaynağı: ESP32-CAM IP (örn. 192.168.1.102), webcam '0' veya video yolu",
    )
    parser.add_argument("--port", type=str, default=None, help="Arduino COM portu (boşsa otomatik bulur)")
    parser.add_argument("--mirror", action="store_true", help="Görüntüyü yatay aynala (ön webcam için)")
    parser.add_argument(
        "--rotate", type=str, default=ORIENTATIONS[0], choices=ORIENTATIONS, help="Kamera yönü"
    )
    parser.add_argument("--invert-pan", action="store_true", help="Alt 360° (A/D) yönünü tersle")
    parser.add_argument("--invert-tilt", action="store_true", help="Üst 360° (W/S) yönünü tersle")
    parser.add_argument("--deadzone", type=int, default=DEADZONE_X, help="Tam-merkez kilit toleransı (px)")
    parser.add_argument("--speed-scale", type=float, default=1.0, help="Otomatik hız çarpanı (0.5 - 1.8)")
    parser.add_argument("--mobile-port", type=int, default=DEFAULT_MOBILE_PORT, help="Mobil web sunucu portu (8080)")
    parser.add_argument("--ntfy", type=str, default=DEFAULT_NTFY_TOPIC, help="ntfy telefon bildirim kanalı")
    parser.add_argument("--no-mobile", action="store_true", help="Mobil sunucuyu başlatma")
    parser.add_argument("--headless", action="store_true", help="Pencere açmadan çalıştır (otomatik testler için)")
    parser.add_argument("--max-frames", type=int, default=0, help="Headless modda belirli kareden sonra çık")
    return parser.parse_args()


def _run_headless(args: argparse.Namespace) -> None:
    """GUI açmadan uçtan uca test amaçlı headless takip döngüsü."""
    detected_port = args.port or guess_arduino_port(list_serial_ports())
    sim_mode = True if args.sim else (detected_port is None and not args.hardware)
    link = WasdTurretLink()
    link.connect(port=None if sim_mode else detected_port, simulation=sim_mode)

    tracker = PalmHandTracker()
    ctrl = FineCenter360Controller(
        deadzone_x=max(6, args.deadzone),
        deadzone_y=max(6, args.deadzone),
        speed_scale=args.speed_scale,
    )
    cam = CameraStreamReader()
    cam.start(args.source)

    last_seq = -1
    frames = 0
    t0 = time.monotonic()
    try:
        while True:
            frame, seq, _, _, status = cam.get_snapshot()
            if frame is None or seq == last_seq:
                if (time.monotonic() - t0) > 10.0:
                    raise RuntimeError(f"Kamera zaman aşımı: {status}")
                time.sleep(0.01)
                continue
            last_seq = seq
            proc = apply_orientation(frame, args.rotate)
            if args.mirror:
                proc = cv2.flip(proc, 1)
            h, w = proc.shape[:2]
            det: HandDetection = tracker.detect(proc)
            cmd = ctrl.compute(
                palm_point=det.smooth_palm,
                aim_point=(w // 2, h // 2),
                frame_size=(w, h),
                tracking_active=det.tracking_active,
                invert_pan=args.invert_pan,
                invert_tilt=args.invert_tilt,
            )
            if link.connected:
                link.send_control(
                    pan_dir=cmd.pan_dir,
                    tilt_dir=cmd.tilt_dir,
                    pan_speed=cmd.pan_speed if cmd.pan_dir != 0 else DEFAULT_PAN_SPEED,
                    tilt_speed=cmd.tilt_speed if cmd.tilt_dir != 0 else DEFAULT_TILT_SPEED,
                    laser=False,
                )
            frames += 1
            if args.max_frames > 0 and frames >= args.max_frames:
                break
    finally:
        cam.stop()
        link.disconnect()
        tracker.close()


def main() -> None:
    args = parse_args()
    if args.headless:
        _run_headless(args)
        return

    app = WasdControlApp(
        initial_port=args.port,
        initial_cam=args.source,
        initial_mode=MODE_AUTO,
        start_sim=args.sim,
        invert_pan=args.invert_pan,
        invert_tilt=args.invert_tilt,
        mirror_cam=args.mirror,
        rotate_cam=args.rotate,
        auto_start_cam=True,
        enable_mobile=not args.no_mobile,
        mobile_port=args.mobile_port,
        ntfy_topic=args.ntfy,
    )
    app.var_deadzone.set(max(10, min(40, int(args.deadzone))))
    app.var_auto_speed.set(max(0.5, min(1.8, float(args.speed_scale))))
    app.run()


if __name__ == "__main__":
    main()
