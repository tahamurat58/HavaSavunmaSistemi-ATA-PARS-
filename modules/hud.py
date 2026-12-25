# =============================================================================
# Görselleştirme ve HUD Çizim Modülü (modules/hud.py)
# =============================================================================
# - Dost (yeşil) ve düşman (kırmızı) balon kutularını çizer.
# - Görüntü merkezine / kalibreli nişan noktasına artı işareti ve ölü bölge çizer.
# - Simülasyon modunda lazer aktifken ekranda parlayan sanal lazer noktası gösterir.
# - FPS, mod, hedef koordinatı, servo açıları, lazer ve buzzer durumunu yazar.
#
# Not: OpenCV'nin yerleşik Hershey fontu Türkçe özel karakterleri (ş,ğ,ı,ü,ö,ç)
# çizemediği için ekrandaki HUD metinlerinde sade ASCII karşılıklar kullanılır.
# =============================================================================

from typing import List, Optional, Tuple

import cv2
import numpy as np

import config
from modules.detector import Detection
from modules.safety_logic import SystemState


def draw_hud(
    frame: np.ndarray,
    enemies: List[Detection],
    friends: List[Detection],
    selected_enemy: Optional[Detection],
    aim_point: Tuple[int, int],
    pan_angle: float,
    tilt_angle: float,
    state: SystemState,
    fps: float,
    simulation_mode: bool,
    backend_name: str,
    calibrate_mode: bool = False,
) -> np.ndarray:
    """Tüm tespit kutularını, nişangahı ve telemetri panelini kare üzerine çizer."""
    out = frame.copy()
    h, w = out.shape[:2]
    ax, ay = aim_point

    # 1. Ölü bölge (deadzone) dikdörtgeni ve merkez artı işareti
    _draw_crosshair_and_deadzone(out, ax, ay, w, h, state)

    # 2. Dost balonları çiz (YEŞİL kutu + "DOST" etiketi)
    for friend in friends:
        _draw_box(out, friend, "DOST", config.COLOR_FRIEND, thickness=2)

    # 3. Düşman balonları çiz (KIRMIZI kutu + "DUSMAN" etiketi)
    for enemy in enemies:
        is_selected = selected_enemy is not None and enemy is selected_enemy
        color = config.COLOR_LOCKED if (is_selected and state.mode == "KILITLENDI") else config.COLOR_ENEMY
        thickness = 3 if is_selected else 2
        label = "HEDEF-DUSMAN" if is_selected else "DUSMAN"
        _draw_box(out, enemy, label, color, thickness=thickness)

        if is_selected:
            tx, ty = enemy.center
            # Nişan merkezinden seçili düşman merkezine takip çizgisi
            cv2.line(out, (ax, ay), (tx, ty), color, 1, cv2.LINE_AA)
            cv2.circle(out, (tx, ty), 5, color, -1)

    # 4. Simülasyon modunda sanal lazer noktası (lazer aktifse)
    if simulation_mode and state.laser_on:
        _draw_virtual_laser(out, ax, ay)

    # 5. Sol üst telemetri bilgi paneli
    _draw_telemetry_panel(
        out, selected_enemy, aim_point, pan_angle, tilt_angle, state, fps
    )

    # 6. Sağ üstte simülasyon / kalibrasyon etiketi ve servo açı çubukları
    _draw_servo_bars(out, pan_angle, tilt_angle, w, h)
    _draw_status_badges(out, simulation_mode, backend_name, calibrate_mode, state, w)

    # 7. Alt kısımda klavye kısayol çubuğu
    _draw_footer_bar(out, w, h, calibrate_mode)

    return out


def _draw_box(
    img: np.ndarray,
    det: Detection,
    label_prefix: str,
    color: Tuple[int, int, int],
    thickness: int = 2,
) -> None:
    """Tek bir tespit kutusunu ve etiketini çizer."""
    x1, y1, x2, y2 = det.bbox
    cv2.rectangle(img, (x1, y1), (x2, y2), color, thickness)

    text = f"{label_prefix} {det.conf:.2f}"
    (tw, th), baseline = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 2)
    ty = max(th + 6, y1 - 6)
    cv2.rectangle(img, (x1, ty - th - 6), (x1 + tw + 8, ty + baseline - 2), color, -1)
    cv2.putText(
        img, text, (x1 + 4, ty - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2, cv2.LINE_AA
    )


def _draw_crosshair_and_deadzone(
    img: np.ndarray,
    ax: int,
    ay: int,
    w: int,
    h: int,
    state: SystemState,
) -> None:
    """Görüntü merkezine / kalibreli nişan noktasına artı işareti ve ölü bölge çizer."""
    # Kalibrasyon ofseti girildiyse ham geometrik merkezi küçük gri nokta ile göster
    raw_cx, raw_cy = w // 2, h // 2
    if raw_cx != ax or raw_cy != ay:
        cv2.circle(img, (raw_cx, raw_cy), 3, (140, 140, 140), -1)

    # Ölü bölge dikdörtgeni
    dz_color = config.COLOR_LOCKED if state.mode == "KILITLENDI" else config.COLOR_DEADZONE
    if state.friend_in_danger_zone:
        dz_color = config.COLOR_FRIEND

    cv2.rectangle(
        img,
        (ax - config.DEADZONE_X, ay - config.DEADZONE_Y),
        (ax + config.DEADZONE_X, ay + config.DEADZONE_Y),
        dz_color,
        1,
    )

    # Artı işareti (crosshair)
    arm = 16
    gap = 4
    ch_color = config.COLOR_CROSSHAIR
    cv2.line(img, (ax - arm, ay), (ax - gap, ay), ch_color, 2)
    cv2.line(img, (ax + gap, ay), (ax + arm, ay), ch_color, 2)
    cv2.line(img, (ax, ay - arm), (ax, ay - gap), ch_color, 2)
    cv2.line(img, (ax, ay + gap), (ax, ay + arm), ch_color, 2)
    cv2.circle(img, (ax, ay), 2, ch_color, -1)


def _draw_virtual_laser(img: np.ndarray, ax: int, ay: int) -> None:
    """Simülasyon modunda lazer açıkken nişan noktasında sanal kırmızı lazer çizer."""
    overlay = img.copy()
    cv2.circle(overlay, (ax, ay), 18, (0, 0, 255), -1)
    cv2.addWeighted(overlay, 0.35, img, 0.65, 0, img)
    cv2.circle(img, (ax, ay), 8, (0, 0, 255), -1)
    cv2.circle(img, (ax, ay), 3, (220, 220, 255), -1)
    cv2.putText(
        img,
        "SANAL LAZER",
        (ax + 14, ay - 12),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.5,
        (0, 0, 255),
        2,
        cv2.LINE_AA,
    )


def _draw_telemetry_panel(
    img: np.ndarray,
    selected_enemy: Optional[Detection],
    aim_point: Tuple[int, int],
    pan_angle: float,
    tilt_angle: float,
    state: SystemState,
    fps: float,
) -> None:
    """Sol üst köşeye yarı saydam telemetri paneli çizer."""
    panel_w, panel_h = 285, 178
    overlay = img.copy()
    cv2.rectangle(overlay, (8, 8), (8 + panel_w, 8 + panel_h), (20, 20, 20), -1)
    cv2.addWeighted(overlay, 0.68, img, 0.32, 0, img)
    cv2.rectangle(img, (8, 8), (8 + panel_w, 8 + panel_h), (90, 90, 90), 1)

    if state.mode == "KILITLENDI":
        mode_color = (0, 120, 255)
    elif state.mode == "TESPIT":
        mode_color = (0, 230, 255)
    else:
        mode_color = (220, 220, 220)

    if selected_enemy is not None:
        tx, ty = selected_enemy.center
        dx = tx - aim_point[0]
        dy = ty - aim_point[1]
        target_line = f"HEDEF  : ({tx:3d},{ty:3d}) d=({dx:+d},{dy:+d})"
    else:
        target_line = "HEDEF  : YOK"

    laser_color = (0, 0, 255) if state.laser_on else (180, 180, 180)
    if state.friend_in_danger_zone:
        laser_color = config.COLOR_FRIEND

    lines = [
        (f"MOD    : {state.mode} [{state.lock_counter}/{config.LOCK_FRAMES}]", mode_color),
        (f"FPS    : {fps:5.1f}", config.COLOR_TEXT),
        (target_line, config.COLOR_TEXT),
        (f"SERVO  : PAN {pan_angle:5.1f}  TILT {tilt_angle:5.1f}", config.COLOR_TEXT),
        (f"LAZER  : {state.laser_status_text}", laser_color),
        (f"BUZZER : {state.buzzer_status_text}", (180, 230, 255)),
    ]

    y = 32
    for text, color in lines:
        cv2.putText(
            img, text, (18, y), cv2.FONT_HERSHEY_SIMPLEX, 0.50, color, 1, cv2.LINE_AA
        )
        y += 26


def _draw_servo_bars(
    img: np.ndarray, pan_angle: float, tilt_angle: float, w: int, h: int
) -> None:
    """Pan (alt-sağ) ve Tilt (sağ kenar) açı göstergelerini görsel bar olarak çizer."""
    # Yatay PAN çubuğu
    bar_w = 150
    bx1 = w - bar_w - 18
    by1 = h - 48
    cv2.rectangle(img, (bx1, by1), (bx1 + bar_w, by1 + 10), (70, 70, 70), -1)
    pan_pos = int(bx1 + (max(0.0, min(180.0, pan_angle)) / 180.0) * bar_w)
    cv2.circle(img, (pan_pos, by1 + 5), 6, config.COLOR_CROSSHAIR, -1)
    cv2.putText(
        img, f"PAN {int(round(pan_angle))}", (bx1, by1 - 5),
        cv2.FONT_HERSHEY_SIMPLEX, 0.42, (220, 220, 220), 1, cv2.LINE_AA
    )

    # Dikey TILT çubuğu
    bar_h = 120
    tx1 = w - 24
    ty1 = h - 190
    cv2.rectangle(img, (tx1, ty1), (tx1 + 10, ty1 + bar_h), (70, 70, 70), -1)
    tilt_pos = int(ty1 + (max(0.0, min(180.0, tilt_angle)) / 180.0) * bar_h)
    cv2.circle(img, (tx1 + 5, tilt_pos), 6, config.COLOR_CROSSHAIR, -1)
    cv2.putText(
        img, f"T:{int(round(tilt_angle))}", (tx1 - 32, ty1 - 6),
        cv2.FONT_HERSHEY_SIMPLEX, 0.42, (220, 220, 220), 1, cv2.LINE_AA
    )


def _draw_status_badges(
    img: np.ndarray,
    simulation_mode: bool,
    backend_name: str,
    calibrate_mode: bool,
    state: SystemState,
    w: int,
) -> None:
    """Sağ üstte çalışma modu ve uyarı rozetlerini gösterir."""
    badge_text = "SIMULASYON MODU" if simulation_mode else f"DONANIM ({config.SERIAL_PORT})"
    badge_color = (200, 130, 0) if simulation_mode else (0, 140, 0)
    (tw, th), _ = cv2.getTextSize(badge_text, cv2.FONT_HERSHEY_SIMPLEX, 0.52, 2)
    x1 = w - tw - 20
    cv2.rectangle(img, (x1, 10), (w - 10, 10 + th + 12), badge_color, -1)
    cv2.putText(
        img, badge_text, (x1 + 5, 10 + th + 5),
        cv2.FONT_HERSHEY_SIMPLEX, 0.52, (255, 255, 255), 2, cv2.LINE_AA
    )

    sub_text = f"MOTOR: {backend_name.upper()}"
    cv2.putText(
        img, sub_text, (x1, 10 + th + 30),
        cv2.FONT_HERSHEY_SIMPLEX, 0.45, (220, 220, 220), 1, cv2.LINE_AA
    )

    if state.friend_in_danger_zone:
        warn = "DOST HEDEF BOLGESINDE - LAZER KESTI!"
        (ww, _), _ = cv2.getTextSize(warn, cv2.FONT_HERSHEY_SIMPLEX, 0.58, 2)
        wx = (w - ww) // 2
        cv2.rectangle(img, (wx - 8, 12), (wx + ww + 8, 42), (0, 160, 0), -1)
        cv2.putText(
            img, warn, (wx, 33),
            cv2.FONT_HERSHEY_SIMPLEX, 0.58, (255, 255, 255), 2, cv2.LINE_AA
        )
    elif calibrate_mode:
        cal = "KALIBRASYON: Lazer noktasina fare ile tiklayin"
        (cw, _), _ = cv2.getTextSize(cal, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 2)
        cx = (w - cw) // 2
        cv2.rectangle(img, (cx - 8, 12), (cx + cw + 8, 42), (180, 90, 0), -1)
        cv2.putText(
            img, cal, (cx, 33),
            cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2, cv2.LINE_AA
        )


def _draw_footer_bar(img: np.ndarray, w: int, h: int, calibrate_mode: bool) -> None:
    """Alt kenarda klavye kısayollarını gösterir."""
    overlay = img.copy()
    cv2.rectangle(overlay, (0, h - 26), (w, h), (15, 15, 15), -1)
    cv2.addWeighted(overlay, 0.72, img, 0.28, 0, img)

    footer = "[Q] Cikis | [L] Lazer Ac/Kapa | [B] Buzzer Ac/Kapa | [R] Merkez | [S] Ekran Goruntusu"
    if calibrate_mode:
        footer = "[TIKLA] Lazer Noktasi Sec | [Q] Cikis"
    cv2.putText(
        img, footer, (10, h - 8),
        cv2.FONT_HERSHEY_SIMPLEX, 0.43, (210, 210, 210), 1, cv2.LINE_AA
    )
