# =============================================================================
# ATA-PARS Komuta Merkezi — Birleşik Manuel (WASD) + Otomatik (Avuç İçi Takip)
# (wasd_kontrol.py)
# =============================================================================
# Özellikler:
#   - Tek tıkla (veya [1] / [2] / [Tab]) mod geçişi:
#       * MANUEL (WASD)        : W/S (Üst 360°), A/D (Alt 360°), F/L (D7 Lazer)
#       * OTOMATİK (AVUÇ İÇİ)  : MediaPipe 21-nokta + OpenCV ile açık avuç içi
#                                merkezini tam kamera ortasına mikro-adımla hizalar
#   - Canlı ESP32-CAM Wi-Fi (sıfır tampon gecikmeli MJPEG + /capture yedek) veya
#     PC webcam (0) desteği
#   - Canlı sanal kule göstergesi (360° Azimut radarı + Dikey eğim göstergesi)
#   - Arduino Uno üzerindeki 'wasd_kontrol.ino' (çift MG996R 360° + D7 Lazer)
#     ile birebir uyumludur; takılı COM5 portu otomatik bağlanır.
#
# Kullanım:
#   python wasd_kontrol.py
#   python wasd_kontrol.py --mode auto --cam 192.168.1.106
#   python wasd_kontrol.py --sim --cam 0 --mirror
# =============================================================================

import argparse
import ctypes
import math
from pathlib import Path
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk
from typing import List, Optional, Tuple
import urllib.parse
import urllib.request

import cv2
import numpy as np

try:
    from PIL import Image, ImageTk
except ImportError:
    Image = None
    ImageTk = None

try:
    import serial
    import serial.tools.list_ports
except ImportError:
    serial = None

from modules.hand_tracker import (
    DEADZONE_X,
    FINE_ZONE_X,
    FINE_ZONE_Y,
    HAND_CONNECTIONS,
    FineCenter360Controller,
    HandDetection,
    PalmHandTracker,
    TurretTrackCommand,
)
from modules.mobile_server import (
    DEFAULT_MOBILE_PORT,
    DEFAULT_NTFY_TOPIC,
    MobileBridgeServer,
    MobileCommandHub,
)


# -----------------------------------------------------------------------------
# SABİTLER (Arduino wasd_kontrol.ino ile birebir uyumlu)
# -----------------------------------------------------------------------------
DEFAULT_BAUDRATE = 115200

DEFAULT_PAN_SPEED = 20
PAN_MIN_SPEED = 5
PAN_MAX_SPEED = 45

DEFAULT_TILT_SPEED = 14
TILT_MIN_SPEED = 5
TILT_MAX_SPEED = 35

POLL_INTERVAL_MS = 25          # Klavye ve arayüz döngüsü (~40 Hz)
HEARTBEAT_INTERVAL_SEC = 0.04  # Arduino 250 ms watchdog için 25 Hz canlı paket
ARDUINO_BOOT_WAIT_SEC = 2.0

DEFAULT_CAM_URL = "http://192.168.1.102:81/stream"
CAM_DISPLAY_W = 640
CAM_DISPLAY_H = 480

ORIENTATIONS = ("Normal", "180° Ters", "90° Sağ", "90° Sol")

MODE_MANUAL = "MANUAL"
MODE_AUTO = "AUTO"

# Windows Sanal Tuş Kodları (GetAsyncKeyState)
VK_W = 0x57
VK_A = 0x41
VK_S = 0x53
VK_D = 0x44
VK_F = 0x46
VK_B = 0x42
VK_L = 0x4C
VK_1 = 0x31
VK_2 = 0x32
VK_TAB = 0x09
VK_SPACE = 0x20
VK_ESCAPE = 0x1B

if sys.platform.startswith("win"):
    _user32 = ctypes.windll.user32
else:
    _user32 = None


# -----------------------------------------------------------------------------
# YARDIMCI FONKSİYONLAR VE PROTOKOL
# -----------------------------------------------------------------------------
def resolve_directions(
    w_down: bool,
    s_down: bool,
    a_down: bool,
    d_down: bool,
    invert_pan: bool = False,
    invert_tilt: bool = False,
) -> Tuple[int, int]:
    """Basılı WASD tuşlarından (pan_dir, tilt_dir) hesaplar."""
    if a_down and not d_down:
        pan_dir = -1
    elif d_down and not a_down:
        pan_dir = 1
    else:
        pan_dir = 0

    if w_down and not s_down:
        tilt_dir = 1
    elif s_down and not w_down:
        tilt_dir = -1
    else:
        tilt_dir = 0

    if invert_pan:
        pan_dir = -pan_dir
    if invert_tilt:
        tilt_dir = -tilt_dir

    return pan_dir, tilt_dir


def format_control_packet(
    pan_dir: int,
    tilt_dir: int,
    pan_speed: int = DEFAULT_PAN_SPEED,
    tilt_speed: int = DEFAULT_TILT_SPEED,
    laser: bool = False,
    buzzer_code: int = 0,
) -> str:
    """Arduino wasd_kontrol.ino (çift 360° + D7 lazer + D8 pasif buzzer) K paketini üretir."""
    p = max(-1, min(1, int(pan_dir)))
    t = max(-1, min(1, int(tilt_dir)))
    p_spd = max(PAN_MIN_SPEED, min(PAN_MAX_SPEED, int(pan_speed)))
    t_spd = max(TILT_MIN_SPEED, min(TILT_MAX_SPEED, int(tilt_speed)))
    las = 1 if laser else 0
    buz = max(0, min(3, int(buzzer_code)))
    return f"K,{p},{t},{p_spd},{t_spd},{las},{buz}\n"


def parse_status_line(line: str) -> Optional[Tuple[int, int, int]]:
    """Arduino'dan gelen 'STAT,<panDir>,<tiltDir>,<laser>' satırını ayrıştırır."""
    text = line.strip()
    if not text.startswith("STAT,"):
        return None
    parts = text.split(",")
    if len(parts) != 4:
        return None
    try:
        return int(parts[1]), int(parts[2]), int(parts[3])
    except ValueError:
        return None


def apply_orientation(frame: np.ndarray, orientation: str) -> np.ndarray:
    """Kamera montaj açısına göre görüntüyü döndürür."""
    if orientation == "180° Ters":
        return cv2.rotate(frame, cv2.ROTATE_180)
    if orientation == "90° Sağ":
        return cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
    if orientation == "90° Sol":
        return cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return frame


def normalize_stream_url(raw: str) -> str:
    """Sadece IP yazıldıysa otomatik http://<IP>:81/stream biçimine çevirir; yerel dosya ve indeksi korur."""
    text = raw.strip().strip("[]()\"' ")
    if not text or text.isdigit():
        return text
    if Path(text).exists() or (len(text) >= 2 and text[1] == ":" and ("\\" in text or "/" in text)):
        return text
    if not text.startswith(("http://", "https://", "rtsp://")):
        text = "http://" + text
    if text.startswith("http://"):
        after_scheme = text[len("http://"):]
        if "/" not in after_scheme and ":" not in after_scheme:
            text = f"http://{after_scheme}:81/stream"
    return text


def derive_capture_url(stream_url: str) -> Optional[str]:
    """http://<host>:81/stream adresinden Port 80 yedek http://<host>/capture üretir."""
    try:
        parsed = urllib.parse.urlparse(stream_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return None
        if parsed.path.rstrip("/") == "/capture":
            return None
        return f"{parsed.scheme}://{parsed.hostname}/capture"
    except Exception:
        return None


def list_serial_ports() -> List[Tuple[str, str]]:
    """Sistemdeki seri portları [(port_adi, aciklama), ...] olarak listeler."""
    if serial is None:
        return []
    return [(p.device, p.description or p.device) for p in serial.tools.list_ports.comports()]


def guess_arduino_port(ports: List[Tuple[str, str]]) -> Optional[str]:
    """Port listesinden Arduino / USB-Seri kartını otomatik tahmin eder."""
    keywords = ("arduino", "ch340", "cp210", "usb seri", "usb-serial", "ftdi")
    for device, desc in ports:
        if any(k in desc.lower() for k in keywords):
            return device
    return ports[0][0] if ports else None


# -----------------------------------------------------------------------------
# ARKA PLAN KAMERA OKUYUCUSU (ESP32-CAM MJPEG + /capture YEDEK + WEBCAM)
# -----------------------------------------------------------------------------
class CameraStreamReader:
    """Sıfır tampon gecikmeli arka plan kamera okuyucusu."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self._latest_frame: Optional[np.ndarray] = None
        self._frame_seq: int = 0
        self._fps: float = 0.0
        self._status: str = "Kamera kapalı"
        self._connected: bool = False

    def start(self, source: str) -> None:
        self.stop()
        clean_src = normalize_stream_url(source)
        if not clean_src:
            with self._lock:
                self._status = "Geçerli bir kamera adresi veya 0 (webcam) girin."
            return

        self._stop_event.clear()
        with self._lock:
            self._latest_frame = None
            self._fps = 0.0
            self._connected = False
            self._status = f"Bağlanılıyor: {clean_src} ..."

        self._thread = threading.Thread(
            target=self._run_loop, args=(clean_src,), daemon=True, name="CameraStreamReader"
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None
        with self._lock:
            self._connected = False
            self._fps = 0.0
            self._status = "Kamera kapalı"

    def get_snapshot(self) -> Tuple[Optional[np.ndarray], int, float, bool, str]:
        with self._lock:
            frame = None if self._latest_frame is None else self._latest_frame.copy()
            return frame, self._frame_seq, self._fps, self._connected, self._status

    def _publish_frame(self, frame: np.ndarray, prev_time: float, src_label: str) -> float:
        now = time.monotonic()
        dt = max(0.001, now - prev_time)
        inst_fps = 1.0 / dt
        with self._lock:
            self._latest_frame = frame
            self._frame_seq += 1
            self._fps = inst_fps if self._fps == 0.0 else (0.85 * self._fps + 0.15 * inst_fps)
            self._connected = True
            h, w = frame.shape[:2]
            self._status = f"CANLI {w}x{h} • {self._fps:.1f} FPS — {src_label}"
        return now

    def _run_loop(self, source: str) -> None:
        if source.startswith(("http://", "https://")):
            self._run_http_mjpeg(source)
        else:
            self._run_opencv_capture(source)

    def _run_http_mjpeg(self, url: str) -> None:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        capture_url = derive_capture_url(url)

        while not self._stop_event.is_set():
            resp = None
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "ATA-PARS/2.0"})
                resp = opener.open(req, timeout=4.0)
                buf = bytearray()
                prev_time = time.monotonic()

                while not self._stop_event.is_set():
                    chunk = resp.read(4096)
                    if not chunk:
                        raise ConnectionError("Akış sona erdi")
                    buf.extend(chunk)

                    if len(buf) > 512 * 1024:
                        last_soi = buf.rfind(b"\xff\xd8")
                        buf = bytearray(buf[last_soi:]) if last_soi != -1 else bytearray()

                    while True:
                        soi = buf.find(b"\xff\xd8")
                        if soi == -1:
                            if len(buf) > 2:
                                buf = buf[-2:]
                            break
                        eoi = buf.find(b"\xff\xd9", soi + 2)
                        if eoi == -1:
                            if soi > 0:
                                del buf[:soi]
                            break

                        jpg_bytes = bytes(buf[soi : eoi + 2])
                        del buf[: eoi + 2]

                        arr = np.frombuffer(jpg_bytes, dtype=np.uint8)
                        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                        if frame is not None:
                            prev_time = self._publish_frame(frame, prev_time, url)
            except Exception as exc:
                if self._stop_event.is_set():
                    break
                if capture_url and self._try_capture_fallback(opener, capture_url):
                    continue
                with self._lock:
                    self._connected = False
                    self._fps = 0.0
                    self._status = (
                        f"Bağlanamadı ({exc}) — Chrome kamera sekmesini kapatıp ESP32 gücünü/IP'yi kontrol edin."
                    )
                self._stop_event.wait(2.0)
            finally:
                if resp is not None:
                    try:
                        resp.close()
                    except Exception:
                        pass

    def _try_capture_fallback(self, opener: urllib.request.OpenerDirector, capture_url: str) -> bool:
        got_any = False
        prev_time = time.monotonic()
        last_stream_retry = prev_time

        while not self._stop_event.is_set():
            try:
                req = urllib.request.Request(capture_url, headers={"User-Agent": "ATA-PARS/2.0"})
                with opener.open(req, timeout=2.0) as resp:
                    jpg_bytes = resp.read()
                arr = np.frombuffer(jpg_bytes, dtype=np.uint8)
                frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                if frame is None:
                    return got_any
                got_any = True
                prev_time = self._publish_frame(
                    frame, prev_time, "YEDEK (/capture) — Chrome sekmesini kapatın"
                )
                if (time.monotonic() - last_stream_retry) >= 10.0:
                    return True
                self._stop_event.wait(0.06)
            except Exception:
                return got_any
        return got_any

    def _run_opencv_capture(self, source: str) -> None:
        src_val = int(source) if source.isdigit() else source
        cap = None
        try:
            if isinstance(src_val, int) and sys.platform.startswith("win"):
                cap = cv2.VideoCapture(src_val, cv2.CAP_DSHOW)
                if not cap.isOpened():
                    cap = cv2.VideoCapture(src_val)
            else:
                cap = cv2.VideoCapture(src_val)

            if not cap.isOpened():
                with self._lock:
                    self._status = f"Kamera açılamadı: {source}"
                return

            is_file = isinstance(src_val, str)
            if not is_file:
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            label = f"Video {Path(source).name}" if is_file else f"Webcam {source}"
            prev_time = time.monotonic()

            while not self._stop_event.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    if is_file:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        time.sleep(0.02)
                        continue
                    time.sleep(0.03)
                    continue
                prev_time = self._publish_frame(frame, prev_time, label)
                if is_file:
                    self._stop_event.wait(0.033)
        except Exception as exc:
            with self._lock:
                self._status = f"Kamera hatası: {exc}"
        finally:
            if cap is not None:
                cap.release()


# -----------------------------------------------------------------------------
# ARDUINO SERİ HABERLEŞME / SİMÜLASYON BAĞLANTISI
# -----------------------------------------------------------------------------
class WasdTurretLink:
    """Arduino Uno seri bağlantısı veya donanımsız simülasyon katmanı (çift 360° servo)."""

    def __init__(self, baudrate: int = DEFAULT_BAUDRATE) -> None:
        self.baudrate = baudrate
        self.port: Optional[str] = None
        self.simulation_mode: bool = False
        self.connected: bool = False

        self._ser = None
        self._rx_buf = ""
        self._last_send_time = 0.0
        self._last_state: Optional[Tuple[int, int, int, int, bool, int]] = None

        self.reported_pan_dir: int = 0
        self.reported_tilt_dir: int = 0
        self.reported_laser: int = 0
        self.reported_buzzer: int = 0

    def connect(self, port: Optional[str], simulation: bool = False) -> Tuple[bool, str]:
        self.disconnect()
        self.simulation_mode = simulation
        self.port = port

        if simulation:
            self.connected = True
            self.reported_pan_dir = 0
            self.reported_tilt_dir = 0
            self.reported_laser = 0
            return True, "Simülasyon Modu Aktif (Sanal Kule Canlı)"

        if serial is None:
            return False, "pyserial kurulu değil! Kurmak için: pip install pyserial"

        if not port:
            return False, "Bağlanılacak COM portu seçilmedi."

        try:
            self._ser = serial.Serial(
                port=port,
                baudrate=self.baudrate,
                timeout=0.01,
                write_timeout=0.1,
            )
            time.sleep(ARDUINO_BOOT_WAIT_SEC)
            self._ser.reset_input_buffer()
            self._ser.reset_output_buffer()
            self._rx_buf = ""
            self.connected = True
            self._last_state = None
            self.send_control(0, 0, DEFAULT_PAN_SPEED, DEFAULT_TILT_SPEED, False, force=True)
            return True, f"Arduino Bağlı: {port} ({self.baudrate} baud)"
        except Exception as exc:
            self._ser = None
            self.connected = False
            return False, f"{port} açılamadı: {exc} (Seri Monitör kapalı olmalı)"

    def send_control(
        self,
        pan_dir: int,
        tilt_dir: int,
        pan_speed: int,
        tilt_speed: int = DEFAULT_TILT_SPEED,
        laser: bool = False,
        buzzer_code: int = 0,
        force: bool = False,
    ) -> bool:
        now = time.monotonic()
        state = (int(pan_dir), int(tilt_dir), int(pan_speed), int(tilt_speed), bool(laser), int(buzzer_code))
        changed = state != self._last_state

        if self.simulation_mode:
            self.reported_pan_dir = state[0]
            self.reported_tilt_dir = state[1]
            self.reported_laser = 1 if state[4] else 0
            self.reported_buzzer = state[5]
            self._last_state = state
            self._last_send_time = now
            return True

        if not self.connected or self._ser is None or not self._ser.is_open:
            self.connected = False
            return False

        if not force and not changed and (now - self._last_send_time) < HEARTBEAT_INTERVAL_SEC:
            return True

        packet = format_control_packet(state[0], state[1], state[2], state[3], state[4], state[5])
        try:
            self._ser.write(packet.encode("ascii"))
            self._last_send_time = now
            self._last_state = state
            self.reported_buzzer = state[5]
            return True
        except Exception:
            self.connected = False
            return False

    def send_emergency_stop(self) -> bool:
        if self.simulation_mode:
            self.reported_pan_dir = 0
            self.reported_tilt_dir = 0
            self.reported_laser = 0
            self.reported_buzzer = 0
            return True
        if not self.connected or self._ser is None or not self._ser.is_open:
            return False
        try:
            self._ser.write(b"X\n")
            self._last_send_time = time.monotonic()
            self._last_state = None
            return True
        except Exception:
            self.connected = False
            return False

    def poll_telemetry(self) -> None:
        if self.simulation_mode or not self.connected or self._ser is None:
            return
        try:
            waiting = self._ser.in_waiting
            if waiting <= 0:
                return
            chunk = self._ser.read(waiting).decode("ascii", errors="ignore")
            self._rx_buf += chunk
            while "\n" in self._rx_buf:
                line, self._rx_buf = self._rx_buf.split("\n", 1)
                parsed = parse_status_line(line)
                if parsed is not None:
                    self.reported_pan_dir, self.reported_tilt_dir, self.reported_laser = parsed
        except Exception:
            pass

    def disconnect(self) -> None:
        if self._ser is not None and self._ser.is_open:
            try:
                stop_pkt = format_control_packet(
                    0, 0, DEFAULT_PAN_SPEED, DEFAULT_TILT_SPEED, False, 0
                ).encode("ascii")
                for _ in range(3):
                    self._ser.write(stop_pkt)
                    self._ser.flush()
                    time.sleep(0.025)
            except Exception:
                pass
            try:
                self._ser.close()
            except Exception:
                pass
        self._ser = None
        self.connected = False
        self._last_state = None
        self.reported_pan_dir = 0
        self.reported_tilt_dir = 0


# -----------------------------------------------------------------------------
# TAKTİK KAMERA HUD ÇİZİMİ (MANUEL + OTOMATİK BİRLEŞİK)
# -----------------------------------------------------------------------------
def draw_camera_overlay(
    frame: np.ndarray,
    laser_on: bool,
    pan_dir: int,
    tilt_dir: int,
    fps: float,
    mode: str = MODE_MANUAL,
    hand_det: Optional[HandDetection] = None,
    track_cmd: Optional[TurretTrackCommand] = None,
    deadzone: int = DEADZONE_X,
) -> np.ndarray:
    """
    Canlı kamera görüntüsüne taktik vizör köşeleri, hassas merkez nişangâhı,
    otomatik modda 21-nokta el iskeleti + avuç içi hedef halkası ve telemetri çizer.
    """
    orig_h, orig_w = frame.shape[:2]
    out = cv2.resize(frame, (CAM_DISPLAY_W, CAM_DISPLAY_H), interpolation=cv2.INTER_LINEAR)
    h, w = out.shape[:2]
    sx = w / max(1.0, float(orig_w))
    sy = h / max(1.0, float(orig_h))
    cx, cy = w // 2, h // 2

    is_auto = (mode == MODE_AUTO)
    enemy_open = bool(hand_det and hand_det.hand_found and hand_det.is_open)
    is_locked = bool(is_auto and hand_det and hand_det.tracking_active and track_cmd and track_cmd.locked)

    # 1) Köşe vizör braketleri (düşman görünce kırmızı, kilitlenince yeşil!)
    br_col = (
        (50, 220, 120) if is_locked
        else ((50, 65, 255) if enemy_open else ((248, 189, 56) if is_auto else (220, 185, 65)))
    )
    blen = 22
    m = 10
    for (x0, y0, dx, dy) in (
        (m, m, 1, 1),
        (w - m, m, -1, 1),
        (m, h - m, 1, -1),
        (w - m, h - m, -1, -1),
    ):
        cv2.line(out, (x0, y0), (x0 + dx * blen, y0), br_col, 2, cv2.LINE_AA)
        cv2.line(out, (x0, y0), (x0, y0 + dy * blen), br_col, 2, cv2.LINE_AA)

    # 2) Otomatik mod ince hizalama ve kilit bölgeleri
    if is_auto:
        fx = int(round(FINE_ZONE_X * sx))
        fy = int(round(FINE_ZONE_Y * sy))
        dz_x = int(round(deadzone * sx))
        dz_y = int(round(deadzone * sy))
        cv2.rectangle(out, (cx - fx, cy - fy), (cx + fx, cy + fy), (75, 90, 110), 1)
        lock_ring_col = (60, 240, 110) if is_locked else (248, 189, 56)
        cv2.rectangle(out, (cx - dz_x, cy - dz_y), (cx + dz_x, cy + dz_y), lock_ring_col, 2)

    # 3) Merkez nişangâh artısı
    ch_color = (60, 75, 255) if laser_on else ((60, 240, 110) if is_locked else (248, 200, 60))
    arm, gap = 20, 6
    cv2.line(out, (cx - arm, cy), (cx - gap, cy), ch_color, 2, cv2.LINE_AA)
    cv2.line(out, (cx + gap, cy), (cx + arm, cy), ch_color, 2, cv2.LINE_AA)
    cv2.line(out, (cx, cy - arm), (cx, cy - gap), ch_color, 2, cv2.LINE_AA)
    cv2.line(out, (cx, cy + gap), (cx, cy + arm), ch_color, 2, cv2.LINE_AA)
    cv2.circle(out, (cx, cy), 4 if laser_on else 2, ch_color, -1, cv2.LINE_AA)
    if not is_auto:
        cv2.circle(out, (cx, cy), 30, ch_color, 1, cv2.LINE_AA)

    # 4) Açık el = DÜŞMAN hedef kutusu + 21-nokta el iskeleti + avuç içi hedef retikülü
    if hand_det is not None and hand_det.hand_found and hand_det.landmarks_px:
        pts_scaled = [(int(round(px * sx)), int(round(py * sy))) for (px, py) in hand_det.landmarks_px]
        bone_col = (60, 80, 255) if hand_det.is_open else (120, 128, 140)
        for i, j in HAND_CONNECTIONS:
            cv2.line(out, pts_scaled[i], pts_scaled[j], bone_col, 2, cv2.LINE_AA)
        for pt in pts_scaled:
            cv2.circle(out, pt, 3, (235, 245, 255) if hand_det.is_open else (155, 160, 170), -1, cv2.LINE_AA)

        # Açık el ise DÜŞMAN kırmızı hedef kutusu çiz
        if hand_det.is_open and hand_det.bbox is not None:
            bx1, by1, bx2, by2 = hand_det.bbox
            rx1 = max(2, int(round(bx1 * sx)) - 10)
            ry1 = max(2, int(round(by1 * sy)) - 10)
            rx2 = min(w - 2, int(round(bx2 * sx)) + 10)
            ry2 = min(h - 2, int(round(by2 * sy)) + 10)
            box_col = (60, 240, 110) if is_locked else (45, 55, 250)
            cv2.rectangle(out, (rx1, ry1), (rx2, ry2), box_col, 2)
            lbl_txt = "DUSMAN KILITLENDI!" if is_locked else f"DUSMAN (EL ACIK {hand_det.open_fingers}/5)"
            (tw, th), _ = cv2.getTextSize(lbl_txt, cv2.FONT_HERSHEY_SIMPLEX, 0.50, 2)
            ty1 = max(th + 8, ry1 - 4)
            cv2.rectangle(out, (rx1, ty1 - th - 6), (rx1 + tw + 10, ty1 + 2), box_col, -1)
            cv2.putText(out, lbl_txt, (rx1 + 5, ty1 - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (255, 255, 255), 2, cv2.LINE_AA)

        t_pt = hand_det.smooth_palm or hand_det.palm_center
        if t_pt is not None:
            tx = int(round(t_pt[0] * sx))
            ty = int(round(t_pt[1] * sy))
            pr = max(14, int(round(hand_det.palm_radius * 0.68 * ((sx + sy) * 0.5))))
            ret_col = (60, 245, 110) if is_locked else ((50, 65, 255) if hand_det.is_open else (140, 145, 155))

            cv2.circle(out, (tx, ty), pr, (0, 220, 255) if hand_det.is_open else (120, 125, 135), 2, cv2.LINE_AA)
            cv2.circle(out, (tx, ty), 7, ret_col, -1, cv2.LINE_AA)
            cv2.circle(out, (tx, ty), 13, (255, 255, 255), 2, cv2.LINE_AA)

            if hand_det.is_open and not is_locked:
                cv2.arrowedLine(out, (cx, cy), (tx, ty), (0, 165, 255), 2, cv2.LINE_AA, tipLength=0.14)

    # 5) Sol üst yarı saydam mod & durum rozeti
    ov = out.copy()
    cv2.rectangle(ov, (16, 16), (345, 46), (13, 17, 23), -1)
    cv2.addWeighted(ov, 0.72, out, 0.28, 0, out)
    mode_tag = "OTO: DUSMAN TAKIP" if is_auto else "MANUEL: WASD"
    pan_lbl = "SOL" if pan_dir < 0 else ("SAG" if pan_dir > 0 else "DUR")
    tilt_lbl = "YUKARI" if tilt_dir > 0 else ("ASAGI" if tilt_dir < 0 else "DUR")
    info = f"{mode_tag} | {fps:4.1f} FPS | ALT:{pan_lbl} UST:{tilt_lbl}"
    cv2.putText(out, info, (24, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (230, 240, 250), 1, cv2.LINE_AA)

    # 6) Sağ üst durum rozetleri (LAZER / DÜŞMAN KİLİTLİ / DÜŞMAN TESPİT)
    if laser_on:
        cv2.rectangle(out, (w - 150, 16), (w - 16, 46), (40, 40, 220), -1)
        cv2.putText(out, "LAZER ATES", (w - 138, 37), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (255, 255, 255), 2, cv2.LINE_AA)
    elif is_locked:
        cv2.rectangle(out, (w - 178, 16), (w - 16, 46), (35, 160, 75), -1)
        cv2.putText(out, "DUSMAN KILITLI", (w - 168, 37), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (255, 255, 255), 2, cv2.LINE_AA)
    elif enemy_open:
        cv2.rectangle(out, (w - 178, 16), (w - 16, 46), (40, 40, 215), -1)
        cv2.putText(out, "DUSMAN TESPIT!", (w - 168, 37), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (255, 255, 255), 2, cv2.LINE_AA)

    # 7) Alt durum şeridi + Ters yön uyarısı
    if is_auto and track_cmd is not None and track_cmd.warning_text:
        cv2.rectangle(out, (16, h - 74), (w - 16, h - 46), (20, 95, 220), -1)
        cv2.putText(
            out, f"UYARI: {track_cmd.warning_text}", (24, h - 55),
            cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 2, cv2.LINE_AA
        )

    if hand_det is not None:
        ov2 = out.copy()
        cv2.rectangle(ov2, (16, h - 42), (w - 16, h - 14), (13, 17, 23), -1)
        cv2.addWeighted(ov2, 0.72, out, 0.28, 0, out)
        d_txt = "DUSMAN TESPIT EDILDI (ACIK EL)" if enemy_open else "DUSMAN YOK"
        sub = f"{d_txt}   |   PARMAK: {hand_det.open_fingers}/5"
        if is_auto and track_cmd and track_cmd.fine_mode and enemy_open:
            sub += "   |   INCE HIZALAMA"
        cv2.putText(out, sub, (24, h - 23), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (255, 165, 165) if enemy_open else (200, 215, 230), 1, cv2.LINE_AA)

    return out


# -----------------------------------------------------------------------------
# SANAL KULE RADAR & EĞİM GÖSTERGESİ (TKINTER CANVAS)
# -----------------------------------------------------------------------------
class TurretRadarWidget(tk.Frame):
    """Alt 360° Azimut Pusulası + Üst 360° Eğim Göstergesi (simülasyon & donanımda canlı)."""

    def __init__(self, parent: tk.Widget, bg: str = "#161b22") -> None:
        super().__init__(parent, bg=bg)
        self.bg = bg
        self.canvas = tk.Canvas(
            self, width=456, height=136, bg="#0d1117", highlightthickness=1, highlightbackground="#263042"
        )
        self.canvas.pack(fill="x")

        # Sanal görsel açılar (360° dönünce canlı animasyon!)
        self.virtual_pan_deg = 0.0
        self.virtual_tilt_deg = 0.0
        self._last_time = time.monotonic()
        self.redraw(0, 0, False, MODE_MANUAL, False)

    def reset_virtual_pose(self) -> None:
        self.virtual_pan_deg = 0.0
        self.virtual_tilt_deg = 0.0

    def update_state(
        self,
        pan_dir: int,
        pan_speed: int,
        tilt_dir: int,
        tilt_speed: int,
        laser_on: bool,
        mode: str,
        locked: bool,
    ) -> None:
        now = time.monotonic()
        dt = max(0.0, min(0.15, now - self._last_time))
        self._last_time = now

        if pan_dir != 0:
            self.virtual_pan_deg = (self.virtual_pan_deg + pan_dir * (pan_speed * 3.8) * dt) % 360.0
        if tilt_dir != 0:
            self.virtual_tilt_deg = max(
                -55.0, min(55.0, self.virtual_tilt_deg + tilt_dir * (tilt_speed * 3.2) * dt)
            )
        self.redraw(pan_dir, tilt_dir, laser_on, mode, locked)

    def redraw(self, pan_dir: int, tilt_dir: int, laser_on: bool, mode: str, locked: bool) -> None:
        c = self.canvas
        c.delete("all")

        # --- SOL: ALT 360° PAN PUSULASI ---
        cx1, cy1, r1 = 96, 72, 46
        c.create_text(cx1, 14, text="ALT 360° (PAN - D10)", fill="#8b949e", font=("Segoe UI", 8, "bold"))
        c.create_oval(cx1 - r1, cy1 - r1, cx1 + r1, cy1 + r1, outline="#263042", width=2)
        c.create_oval(cx1 - 26, cy1 - 26, cx1 + 26, cy1 + 26, outline="#1c2432", width=1)
        c.create_line(cx1 - r1, cy1, cx1 + r1, cy1, fill="#1c2432")
        c.create_line(cx1, cy1 - r1, cx1, cy1 + r1, fill="#1c2432")

        # Dönen yön oku
        rad = math.radians(self.virtual_pan_deg - 90.0)
        nx = cx1 + math.cos(rad) * (r1 - 6)
        ny = cy1 + math.sin(rad) * (r1 - 6)
        needle_col = "#ef4444" if laser_on else ("#f59e0b" if pan_dir != 0 else "#38bdf8")
        c.create_line(cx1, cy1, nx, ny, fill=needle_col, width=3, arrow=tk.LAST)
        c.create_oval(cx1 - 5, cy1 - 5, cx1 + 5, cy1 + 5, fill=needle_col, outline="")

        pan_lbl = "<< SOL" if pan_dir < 0 else ("SAĞ >>" if pan_dir > 0 else "DUR")
        c.create_text(cx1, 126, text=f"{pan_lbl} ({int(self.virtual_pan_deg)}°)", fill=needle_col, font=("Consolas", 8, "bold"))

        # --- ORTA: KULE DURUM ROZETİ ---
        mx = 228
        mode_col = "#22c55e" if mode == MODE_AUTO else "#38bdf8"
        c.create_text(mx, 28, text="AKTİF MOD", fill="#8b949e", font=("Segoe UI", 8, "bold"))
        c.create_text(
            mx, 48,
            text="OTOMATİK\nAVUÇ TAKİP" if mode == MODE_AUTO else "MANUEL\nWASD",
            fill=mode_col, font=("Segoe UI", 10, "bold"), justify="center"
        )
        if laser_on:
            c.create_oval(mx - 12, 74, mx + 12, 98, fill="#ef4444", outline="#fca5a5", width=2)
            c.create_text(mx, 114, text="LAZER AÇIK", fill="#ef4444", font=("Segoe UI", 8, "bold"))
        elif locked and mode == MODE_AUTO:
            c.create_oval(mx - 12, 74, mx + 12, 98, fill="#22c55e", outline="#86efac", width=2)
            c.create_text(mx, 114, text="TAM ORTADA", fill="#22c55e", font=("Segoe UI", 8, "bold"))
        else:
            c.create_oval(mx - 9, 77, mx + 9, 95, fill="#1f2937", outline="#374151", width=2)
            c.create_text(mx, 114, text="LAZER KAPALI", fill="#6b7280", font=("Segoe UI", 8))

        # --- SAĞ: ÜST 360° TILT EĞİM GÖSTERGESİ ---
        cx2, cy2, r2 = 360, 72, 46
        c.create_text(cx2, 14, text="ÜST 360° (TILT - D9)", fill="#8b949e", font=("Segoe UI", 8, "bold"))
        c.create_arc(cx2 - r2, cy2 - r2, cx2 + r2, cy2 + r2, start=-60, extent=120, style=tk.ARC, outline="#263042", width=2)
        c.create_line(cx2 - 14, cy2, cx2 + r2, cy2, fill="#1c2432", dash=(3, 3))

        # Namlu çizimi (sağa bakan yan profil)
        trad = math.radians(-self.virtual_tilt_deg)
        bx = cx2 + math.cos(trad) * (r2 - 4)
        by = cy2 + math.sin(trad) * (r2 - 4)
        tilt_col = "#ef4444" if laser_on else ("#f59e0b" if tilt_dir != 0 else "#22c55e")
        c.create_rectangle(cx2 - 10, cy2 - 8, cx2 + 10, cy2 + 8, fill="#334155", outline="#64748b")
        c.create_line(cx2, cy2, bx, by, fill=tilt_col, width=4)
        if laser_on:
            lx = cx2 + math.cos(trad) * (r2 + 16)
            ly = cy2 + math.sin(trad) * (r2 + 16)
            c.create_line(bx, by, lx, ly, fill="#ef4444", width=2, dash=(4, 2))
        c.create_oval(cx2 - 4, cy2 - 4, cx2 + 4, cy2 + 4, fill="#e2e8f0", outline="")

        tilt_lbl = "▲ YUKARI" if tilt_dir > 0 else ("▼ AŞAĞI" if tilt_dir < 0 else "DUR")
        c.create_text(cx2, 126, text=f"{tilt_lbl} ({self.virtual_tilt_deg:+.0f}°)", fill=tilt_col, font=("Consolas", 8, "bold"))


# -----------------------------------------------------------------------------
# ANA BİRLEŞİK KOMUTA MERKEZİ UYGULAMASI
# -----------------------------------------------------------------------------
class WasdControlApp:
    """ATA-PARS Birleşik Manuel (WASD) + Otomatik (Avuç İçi) Komuta Merkezi."""

    def __init__(
        self,
        initial_port: Optional[str] = None,
        initial_cam: Optional[str] = None,
        initial_mode: str = MODE_MANUAL,
        start_sim: bool = False,
        initial_pan_speed: int = DEFAULT_PAN_SPEED,
        initial_tilt_speed: int = DEFAULT_TILT_SPEED,
        invert_pan: bool = False,
        invert_tilt: bool = False,
        mirror_cam: bool = False,
        rotate_cam: str = ORIENTATIONS[0],
        auto_start_cam: bool = False,
        enable_mobile: bool = True,
        mobile_port: int = DEFAULT_MOBILE_PORT,
        ntfy_topic: str = DEFAULT_NTFY_TOPIC,
    ) -> None:
        self.link = WasdTurretLink()
        self.camera = CameraStreamReader()
        self.auto_controller = FineCenter360Controller()
        self._palm_tracker: Optional[PalmHandTracker] = None
        self._palm_tracker_error: Optional[str] = None

        self.mobile_hub = MobileCommandHub(port=mobile_port, ntfy_topic=ntfy_topic)
        self.mobile_server = MobileBridgeServer(self.mobile_hub, port=mobile_port) if enable_mobile else None

        self.mode = MODE_AUTO if initial_mode.upper() == MODE_AUTO else MODE_MANUAL

        self.root = tk.Tk()
        self.root.title("ATA-PARS Komuta Merkezi — Manuel, Otomatik & Mobil Kontrol")
        self.root.geometry("1230x765")
        self.root.minsize(1140, 700)
        self.root.configure(bg="#0d1117")

        # Tema stilleri
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "TCombobox",
            fieldbackground="#0d1117",
            background="#1f2937",
            foreground="#e6edf3",
            arrowcolor="#38bdf8",
            bordercolor="#263042",
        )

        # Klavye & akış durumları
        self._window_focused = True
        self._tk_keys_down = set()
        self._mouse_keys_down = set()
        self._prev_l_down = False
        self._prev_b_down = False
        self._prev_stop_down = False
        self._prev_1_down = False
        self._prev_2_down = False
        self._prev_tab_down = False

        self._last_drawn_seq = -1
        self._last_frame_time = time.monotonic()
        self._last_hand_det = HandDetection()
        self._last_track_cmd = TurretTrackCommand()
        self._last_frame_size = (640, 480)
        self._tk_cam_img = None

        # Tk Değişkenleri
        self.var_port = tk.StringVar(value=initial_port or "")
        self.var_cam_url = tk.StringVar(value=initial_cam or DEFAULT_CAM_URL)
        self.var_orientation = tk.StringVar(value=rotate_cam if rotate_cam in ORIENTATIONS else ORIENTATIONS[0])
        self.var_mirror = tk.BooleanVar(value=mirror_cam)
        self.var_pan_speed = tk.IntVar(value=max(PAN_MIN_SPEED, min(PAN_MAX_SPEED, initial_pan_speed)))
        self.var_tilt_speed = tk.IntVar(value=max(TILT_MIN_SPEED, min(TILT_MAX_SPEED, initial_tilt_speed)))
        self.var_auto_speed = tk.DoubleVar(value=1.0)
        self.var_deadzone = tk.IntVar(value=DEADZONE_X)
        self.var_invert_pan = tk.BooleanVar(value=invert_pan)
        self.var_invert_tilt = tk.BooleanVar(value=invert_tilt)
        self.var_laser = tk.BooleanVar(value=False)
        self.var_buzzer = tk.BooleanVar(value=True)
        self.var_enemy_watch = tk.BooleanVar(value=True)
        self.var_ntfy_topic = tk.StringVar(value=ntfy_topic)
        self.var_ntfy_enabled = tk.BooleanVar(value=bool(ntfy_topic.strip()))

        self.var_status = tk.StringVar(value="Arduino bağlantısı hazırlanıyor...")
        self.var_cam_status = tk.StringVar(value="Kamera kapalı — IP (ör. 192.168.1.102) veya 0 yazıp 'Aç' deyin.")
        self.var_mobile_url = tk.StringVar(value=self.mobile_hub.server_url)
        self.var_mobile_info = tk.StringVar(value="Mobil sunucu başlatılıyor...")
        self.var_pill_conn = tk.StringVar(value="BAĞLANTI YOK")
        self.var_pill_cam = tk.StringVar(value="KAMERA KAPALI")
        self.var_pill_mobile = tk.StringVar(value="MOBİL HAZIR")
        self.var_pill_mode = tk.StringVar(value="MANUEL")

        self._build_ui()
        self._bind_events()
        self._refresh_ports(preferred_port=initial_port)
        self._apply_mode_ui()

        # Mobil web/PWA sunucusunu arka planda başlat
        if self.mobile_server is not None:
            ok_m, msg_m = self.mobile_server.start()
            self.var_mobile_url.set(self.mobile_hub.server_url)
            self.var_mobile_info.set(
                f"Telefondan aç: {msg_m}" if ok_m else msg_m
            )
            self.var_pill_mobile.set("MOBİL: HAZIR" if ok_m else "MOBİL HATA")
        else:
            self.var_mobile_info.set("Mobil sunucu kapalı (--no-mobile)")
            self.var_pill_mobile.set("MOBİL KAPALI")

        # Arduino veya Simülasyon başlangıcı
        if start_sim:
            self._connect_sim()
        elif self.var_port.get():
            self._connect_serial()
        else:
            self._connect_sim()

        if self.mode == MODE_AUTO or self.var_enemy_watch.get():
            self._ensure_palm_tracker()

        if initial_cam or auto_start_cam:
            self._start_camera()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(POLL_INTERVAL_MS, self._tick)

    def _build_ui(self) -> None:
        bg = "#0d1117"
        card = "#161b22"
        border = "#263042"
        fg = "#e6edf3"
        muted = "#8b949e"

        # ==================== ÜST KOMUTA ŞERİDİ ====================
        topbar = tk.Frame(self.root, bg="#11161f", height=58, highlightthickness=1, highlightbackground=border)
        topbar.pack(fill="x", padx=14, pady=(10, 8))
        topbar.pack_propagate(False)

        title_box = tk.Frame(topbar, bg="#11161f")
        title_box.pack(side="left", padx=14)
        tk.Label(
            title_box, text="ATA-PARS", font=("Segoe UI", 15, "bold"), fg="#38bdf8", bg="#11161f"
        ).pack(side="left")
        tk.Label(
            title_box,
            text="  KOMUTA MERKEZİ  •  Çift MG996R 360° + D7 Lazer + D8 Buzzer",
            font=("Segoe UI", 9, "bold"),
            fg=muted,
            bg="#11161f",
        ).pack(side="left", pady=(3, 0))

        # Mod geçiş butonları (ortada belirgin)
        mode_box = tk.Frame(topbar, bg="#0d1117", padx=4, pady=4, highlightthickness=1, highlightbackground=border)
        mode_box.pack(side="left", padx=18)

        self.btn_mode_manual = tk.Button(
            mode_box,
            text="[1]  MANUEL (WASD)",
            command=lambda: self.set_mode(MODE_MANUAL),
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=14,
            pady=5,
            cursor="hand2",
        )
        self.btn_mode_manual.pack(side="left", padx=2)

        self.btn_mode_auto = tk.Button(
            mode_box,
            text="[2]  OTOMATİK (AVUÇ TAKİP)",
            command=lambda: self.set_mode(MODE_AUTO),
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=14,
            pady=5,
            cursor="hand2",
        )
        self.btn_mode_auto.pack(side="left", padx=2)

        # Sağ üst durum rozetleri
        pills = tk.Frame(topbar, bg="#11161f")
        pills.pack(side="right", padx=12)

        self.lbl_pill_conn = tk.Label(
            pills, textvariable=self.var_pill_conn, font=("Consolas", 8, "bold"),
            bg="#1f2937", fg="#f59e0b", padx=9, pady=4
        )
        self.lbl_pill_conn.pack(side="left", padx=4)

        self.lbl_pill_cam = tk.Label(
            pills, textvariable=self.var_pill_cam, font=("Consolas", 8, "bold"),
            bg="#1f2937", fg="#94a3b8", padx=9, pady=4
        )
        self.lbl_pill_cam.pack(side="left", padx=4)

        self.lbl_pill_mobile = tk.Label(
            pills, textvariable=self.var_pill_mobile, font=("Consolas", 8, "bold"),
            bg="#1f2937", fg="#38bdf8", padx=9, pady=4
        )
        self.lbl_pill_mobile.pack(side="left", padx=4)

        # ==================== ANA 2 SÜTUNLU ALAN ====================
        body = tk.Frame(self.root, bg=bg)
        body.pack(fill="both", expand=True, padx=14, pady=(0, 12))

        left_col = tk.Frame(body, bg=bg)
        left_col.pack(side="left", fill="both", expand=True, padx=(0, 10))

        right_col = tk.Frame(body, bg=bg, width=492)
        right_col.pack(side="right", fill="y")
        right_col.pack_propagate(False)

        # ================== SOL SÜTUN: TAKTİK KAMERA EKRANI ==================
        cam_card = tk.Frame(left_col, bg=card, padx=10, pady=8, highlightthickness=1, highlightbackground=border)
        cam_card.pack(fill="x", pady=(0, 8))

        cam_row1 = tk.Frame(cam_card, bg=card)
        cam_row1.pack(fill="x")
        tk.Label(cam_row1, text="Kamera Kaynağı:", fg=fg, bg=card, font=("Segoe UI", 9, "bold")).pack(side="left")
        self.ent_cam = tk.Entry(
            cam_row1,
            textvariable=self.var_cam_url,
            bg="#0d1117",
            fg="#e6edf3",
            insertbackground="#38bdf8",
            relief="flat",
            highlightthickness=1,
            highlightbackground="#30363d",
            font=("Consolas", 9),
        )
        self.ent_cam.pack(side="left", fill="x", expand=True, padx=8, ipady=4)
        self.ent_cam.bind("<Return>", lambda _e: self._start_camera())

        tk.Button(
            cam_row1, text="Aç", command=self._start_camera, bg="#16a34a", fg="white",
            activebackground="#15803d", relief="flat", padx=12, pady=3, font=("Segoe UI", 9, "bold"), cursor="hand2"
        ).pack(side="left", padx=2)
        tk.Button(
            cam_row1, text="Webcam (0)", command=self._quick_webcam, bg="#2563eb", fg="white",
            activebackground="#1d4ed8", relief="flat", padx=9, pady=3, font=("Segoe UI", 8, "bold"), cursor="hand2"
        ).pack(side="left", padx=2)
        tk.Button(
            cam_row1, text="Kapat", command=self._stop_camera, bg="#991b1b", fg="white",
            activebackground="#7f1d1d", relief="flat", padx=9, pady=3, font=("Segoe UI", 9, "bold"), cursor="hand2"
        ).pack(side="left", padx=2)

        cam_row2 = tk.Frame(cam_card, bg=card)
        cam_row2.pack(fill="x", pady=(6, 0))
        self.lbl_cam_status = tk.Label(
            cam_row2, textvariable=self.var_cam_status, fg="#f59e0b", bg=card, font=("Segoe UI", 8, "bold")
        )
        self.lbl_cam_status.pack(side="left")

        tk.Checkbutton(
            cam_row2, text="Ayna", variable=self.var_mirror, bg=card, fg=fg,
            selectcolor="#0d1117", activebackground=card, activeforeground=fg, font=("Segoe UI", 8)
        ).pack(side="right", padx=(8, 0))
        ttk.Combobox(
            cam_row2, textvariable=self.var_orientation, values=ORIENTATIONS, width=10, state="readonly"
        ).pack(side="right")
        tk.Label(cam_row2, text="Yön:", fg=muted, bg=card, font=("Segoe UI", 8)).pack(side="right", padx=(0, 4))

        # Canlı video ekranı
        cam_viewport = tk.Frame(left_col, bg="#080b10", highlightthickness=1, highlightbackground=border)
        cam_viewport.pack(fill="both", expand=True)
        self.lbl_video = tk.Label(
            cam_viewport,
            text="ATA-PARS TAKTİK GÖRÜNTÜ EKRANI\n\n"
            "• ESP32-CAM için IP yazıp 'Aç' butonuna basın (ör. 192.168.1.102)\n"
            "• Laptop kamerası için 'Webcam (0)' butonuna tıklayın\n\n"
            "Üstten [1] MANUEL (WASD) veya [2] OTOMATİK (AVUÇ TAKİP) modunu anında seçebilirsiniz.",
            fg="#64748b",
            bg="#080b10",
            font=("Segoe UI", 10),
            justify="center",
        )
        self.lbl_video.pack(fill="both", expand=True)
        self.lbl_video.bind("<Button-1>", lambda _e: self.root.focus_set())

        # Mobil Uygulama & Düşman Bildirim Kartı (Kamera altında)
        mob_card = tk.Frame(left_col, bg=card, padx=10, pady=8, highlightthickness=1, highlightbackground=border)
        mob_card.pack(fill="x", pady=(8, 0))

        mob_r1 = tk.Frame(mob_card, bg=card)
        mob_r1.pack(fill="x")
        tk.Label(
            mob_r1, text="📱 MOBİL UYGULAMA:", fg="#38bdf8", bg=card, font=("Segoe UI", 8, "bold")
        ).pack(side="left")
        tk.Label(
            mob_r1, textvariable=self.var_mobile_url, fg="#e6edf3", bg="#0d1117",
            font=("Consolas", 9, "bold"), padx=8, pady=2
        ).pack(side="left", padx=6)
        tk.Button(
            mob_r1, text="Kopyala", command=self._copy_mobile_url, bg="#263042", fg=fg,
            relief="flat", padx=8, pady=2, font=("Segoe UI", 8, "bold"), cursor="hand2"
        ).pack(side="left", padx=2)
        tk.Button(
            mob_r1, text="🔔 Test Bildirimi", command=self._send_test_alert, bg="#b91c1c", fg="white",
            relief="flat", padx=9, pady=2, font=("Segoe UI", 8, "bold"), cursor="hand2"
        ).pack(side="right")

        mob_r2 = tk.Frame(mob_card, bg=card)
        mob_r2.pack(fill="x", pady=(6, 0))
        tk.Checkbutton(
            mob_r2, text="Açık El = DÜŞMAN Bildir", variable=self.var_enemy_watch, bg=card, fg="#fca5a5",
            selectcolor="#0d1117", activebackground=card, activeforeground="#fca5a5", font=("Segoe UI", 8, "bold")
        ).pack(side="left", padx=(0, 10))
        tk.Checkbutton(
            mob_r2, text="ntfy Kilit Ekranı:", variable=self.var_ntfy_enabled,
            command=self._sync_ntfy_config, bg=card, fg=fg,
            selectcolor="#0d1117", activebackground=card, activeforeground=fg, font=("Segoe UI", 8)
        ).pack(side="left")
        ent_ntfy = tk.Entry(
            mob_r2, textvariable=self.var_ntfy_topic, width=20, bg="#0d1117", fg="#38bdf8",
            insertbackground="#38bdf8", relief="flat", highlightthickness=1, highlightbackground="#30363d",
            font=("Consolas", 8),
        )
        ent_ntfy.pack(side="left", padx=5, ipady=2)
        ent_ntfy.bind("<Return>", lambda _e: (self._sync_ntfy_config(), self.root.focus_set()))
        ent_ntfy.bind("<FocusOut>", lambda _e: self._sync_ntfy_config())
        tk.Label(
            mob_r2, textvariable=self.var_mobile_info, fg=muted, bg=card, font=("Segoe UI", 8)
        ).pack(side="right")

        # ================== SAĞ SÜTUN: KONTROL VE TELEMETRİ ==================
        # 1) Arduino / Simülasyon Bağlantı Kartı
        conn_card = tk.Frame(right_col, bg=card, padx=10, pady=8, highlightthickness=1, highlightbackground=border)
        conn_card.pack(fill="x", pady=(0, 6))

        conn_row = tk.Frame(conn_card, bg=card)
        conn_row.pack(fill="x")
        tk.Label(conn_row, text="Arduino:", fg=fg, bg=card, font=("Segoe UI", 9, "bold")).pack(side="left")
        self.cmb_port = ttk.Combobox(conn_row, textvariable=self.var_port, width=8, state="readonly")
        self.cmb_port.pack(side="left", padx=5)
        tk.Button(
            conn_row, text="Yenile", command=self._refresh_ports, bg="#263042", fg=fg,
            relief="flat", padx=7, pady=2, font=("Segoe UI", 8), cursor="hand2"
        ).pack(side="left", padx=2)
        tk.Button(
            conn_row, text="Bağlan", command=self._connect_serial, bg="#16a34a", fg="white",
            relief="flat", padx=9, pady=2, font=("Segoe UI", 8, "bold"), cursor="hand2"
        ).pack(side="left", padx=3)
        tk.Button(
            conn_row, text="Simülasyon", command=self._connect_sim, bg="#0284c7", fg="white",
            relief="flat", padx=8, pady=2, font=("Segoe UI", 8, "bold"), cursor="hand2"
        ).pack(side="left", padx=2)
        tk.Button(
            conn_row, text="Kes", command=self._disconnect, bg="#7f1d1d", fg="white",
            relief="flat", padx=7, pady=2, font=("Segoe UI", 8, "bold"), cursor="hand2"
        ).pack(side="left", padx=2)

        self.lbl_status = tk.Label(
            conn_card, textvariable=self.var_status, fg="#f59e0b", bg=card, font=("Segoe UI", 8, "bold")
        )
        self.lbl_status.pack(anchor="w", pady=(5, 0))

        # 2) Canlı Sanal Kule Radarı & Eğim Göstergesi
        radar_card = tk.Frame(right_col, bg=card, padx=8, pady=8, highlightthickness=1, highlightbackground=border)
        radar_card.pack(fill="x", pady=(0, 6))
        self.radar = TurretRadarWidget(radar_card, bg=card)
        self.radar.pack(fill="x")

        # 3) Manuel WASD + F Lazer Kontrol Paneli
        pad_card = tk.Frame(right_col, bg=card, padx=10, pady=8, highlightthickness=1, highlightbackground=border)
        pad_card.pack(fill="x", pady=(0, 6))

        pad_hdr = tk.Frame(pad_card, bg=card)
        pad_hdr.pack(fill="x", pady=(0, 4))
        tk.Label(
            pad_hdr, text="MANUEL KONTROL PANELİ", fg="#38bdf8", bg=card, font=("Segoe UI", 8, "bold")
        ).pack(side="left")
        self.lbl_pad_hint = tk.Label(
            pad_hdr, text="WASD + F aktif", fg="#22c55e", bg=card, font=("Segoe UI", 8, "bold")
        )
        self.lbl_pad_hint.pack(side="right")

        grid = tk.Frame(pad_card, bg=card)
        grid.pack()

        self.key_buttons = {}
        self._make_key_button(grid, "W", "W\nYUKARI\n(Üst 360°)", 0, 1)
        self._make_key_button(grid, "A", "A\nSOL\n(Alt 360°)", 1, 0)
        self._make_key_button(grid, "S", "S\nAŞAĞI\n(Üst 360°)", 1, 1)
        self._make_key_button(grid, "D", "D\nSAĞ\n(Alt 360°)", 1, 2)
        self._make_key_button(grid, "F", "F\nLAZER\n(BASILI TUT)", 0, 2)

        # 4) Hassas Ayarlar Kartı (Manuel hızlar + Otomatik hizalama)
        cfg = tk.Frame(right_col, bg=card, padx=10, pady=8, highlightthickness=1, highlightbackground=border)
        cfg.pack(fill="x", pady=(0, 6))

        self._add_slider(cfg, "Manuel Alt Hız (A/D):", self.var_pan_speed, PAN_MIN_SPEED, PAN_MAX_SPEED, 1)
        self._add_slider(cfg, "Manuel Üst Hız (W/S):", self.var_tilt_speed, TILT_MIN_SPEED, TILT_MAX_SPEED, 1)
        self._add_slider(cfg, "Oto Takip Hız Çarpanı:", self.var_auto_speed, 0.5, 1.8, 0.1)
        self._add_slider(cfg, "Merkez Kilit Bölgesi (±px):", self.var_deadzone, 10, 40, 2)

        chk_row = tk.Frame(cfg, bg=card)
        chk_row.pack(fill="x", pady=(5, 0))
        tk.Checkbutton(
            chk_row, text="A/D Tersle", variable=self.var_invert_pan,
            command=self.auto_controller.reset, bg=card, fg=fg,
            selectcolor="#0d1117", activebackground=card, activeforeground=fg, font=("Segoe UI", 8)
        ).pack(side="left", padx=(0, 6))
        tk.Checkbutton(
            chk_row, text="W/S Tersle", variable=self.var_invert_tilt,
            command=self.auto_controller.reset, bg=card, fg=fg,
            selectcolor="#0d1117", activebackground=card, activeforeground=fg, font=("Segoe UI", 8)
        ).pack(side="left", padx=(0, 6))
        tk.Checkbutton(
            chk_row, text="[B] Buzzer (D8)", variable=self.var_buzzer, bg=card, fg="#facc15",
            selectcolor="#0d1117", activebackground=card, activeforeground="#facc15", font=("Segoe UI", 8, "bold")
        ).pack(side="left", padx=(0, 6))
        tk.Checkbutton(
            chk_row, text="[L] Lazer", variable=self.var_laser, bg=card, fg="#f87171",
            selectcolor="#0d1117", activebackground=card, activeforeground="#f87171", font=("Segoe UI", 8, "bold")
        ).pack(side="right")

        # 5) Acil Durdur Butonu
        tk.Button(
            right_col,
            text="[SPACE / ESC]  ACİL DURDUR  (SERVOLAR + LAZER KAPAT)",
            command=self._emergency_stop,
            bg="#dc2626",
            fg="white",
            activebackground="#b91c1c",
            relief="flat",
            pady=8,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        ).pack(fill="x")

        tk.Label(
            right_col,
            text="Kısayollar: [1] Manuel | [2] Otomatik | [Tab] Mod Değiştir | [F] Anlık Lazer | [L] Lazer İzni",
            fg=muted,
            bg=bg,
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=(5, 0))

    @staticmethod
    def _add_slider(
        parent: tk.Frame,
        label: str,
        var: tk.Variable,
        from_: float,
        to: float,
        res: float,
    ) -> None:
        row = tk.Frame(parent, bg="#161b22")
        row.pack(fill="x", pady=1)
        tk.Label(row, text=label, fg="#cbd5e1", bg="#161b22", font=("Segoe UI", 8, "bold")).pack(side="left")
        tk.Scale(
            row,
            from_=from_,
            to=to,
            resolution=res,
            orient="horizontal",
            variable=var,
            bg="#161b22",
            fg="#38bdf8",
            troughcolor="#0d1117",
            activebackground="#38bdf8",
            highlightthickness=0,
            sliderlength=16,
            length=215,
            showvalue=True,
            font=("Consolas", 8),
        ).pack(side="right")

    def _make_key_button(self, parent: tk.Frame, key: str, label: str, row: int, col: int) -> None:
        btn = tk.Label(
            parent,
            text=label,
            width=11,
            height=3,
            bg="#1f2937",
            fg="#e6edf3",
            font=("Segoe UI", 9, "bold"),
            relief="raised",
            bd=2,
            cursor="hand2",
        )
        btn.grid(row=row, column=col, padx=5, pady=4)
        btn.bind("<ButtonPress-1>", lambda _e, k=key: self._on_mouse_key_down(k))
        btn.bind("<ButtonRelease-1>", lambda _e, k=key: self._mouse_keys_down.discard(k))
        btn.bind("<Leave>", lambda _e, k=key: self._mouse_keys_down.discard(k))
        self.key_buttons[key] = btn

    def _on_mouse_key_down(self, key: str) -> None:
        self.root.focus_set()
        if self.mode != MODE_MANUAL:
            self.set_mode(MODE_MANUAL)
        self._mouse_keys_down.add(key)

    def _ensure_palm_tracker(self) -> bool:
        if self._palm_tracker is not None:
            return True
        if self._palm_tracker_error is not None:
            return False
        try:
            self.var_status.set("MediaPipe 21-nokta el modeli yükleniyor...")
            self.root.update_idletasks()
            self._palm_tracker = PalmHandTracker()
            return True
        except Exception as exc:
            self._palm_tracker_error = str(exc)
            self.var_status.set(f"Otomatik el modeli başlatılamadı: {exc}")
            self.lbl_status.configure(fg="#f87171")
            return False

    def set_mode(self, new_mode: str) -> None:
        target = MODE_AUTO if new_mode == MODE_AUTO else MODE_MANUAL
        if target == MODE_AUTO and not self._ensure_palm_tracker():
            target = MODE_MANUAL

        if target != self.mode:
            self.mode = target
            self._mouse_keys_down.clear()
            self._tk_keys_down.clear()
            if self._palm_tracker is not None:
                self._palm_tracker.reset_tracking_state()
            self.auto_controller.reset()
            self._last_hand_det = HandDetection()
            self._last_track_cmd = TurretTrackCommand()
            # Mod geçişinde servoları ve sesi anlık sıfırla
            if self.link.connected:
                self.link.send_control(0, 0, self.var_pan_speed.get(), self.var_tilt_speed.get(), False, 0, force=True)

        self._apply_mode_ui()
        self.root.focus_set()

    def _apply_mode_ui(self) -> None:
        if self.mode == MODE_MANUAL:
            self.btn_mode_manual.configure(bg="#0284c7", fg="white")
            self.btn_mode_auto.configure(bg="#161b22", fg="#8b949e")
            self.lbl_pad_hint.configure(text="WASD + F aktif (klavye / fare)", fg="#22c55e")
            self.var_pill_mode.set("MANUEL")
        else:
            self.btn_mode_manual.configure(bg="#161b22", fg="#8b949e")
            self.btn_mode_auto.configure(bg="#16a34a", fg="white")
            self.lbl_pad_hint.configure(text="Otomatik modda (tıklarsan Manuele geçer)", fg="#f59e0b")
            self.var_pill_mode.set("OTOMATİK")

    def _bind_events(self) -> None:
        self.root.bind("<FocusIn>", lambda _e: setattr(self, "_window_focused", True))
        self.root.bind("<FocusOut>", self._on_focus_out)
        self.root.bind("<KeyPress>", self._on_key_press)
        self.root.bind("<KeyRelease>", self._on_key_release)

    def _is_typing_in_entry(self) -> bool:
        try:
            return isinstance(self.root.focus_get(), (tk.Entry, ttk.Entry))
        except Exception:
            return False

    def _on_focus_out(self, _event: tk.Event) -> None:
        self._window_focused = False
        self._tk_keys_down.clear()
        self._mouse_keys_down.clear()

    def _on_key_press(self, event: tk.Event) -> None:
        if self._is_typing_in_entry():
            return
        k = (event.keysym or "").upper()
        if k in ("W", "A", "S", "D", "F"):
            self._tk_keys_down.add(k)
        elif k in ("SPACE", "ESCAPE"):
            self._emergency_stop()
        elif _user32 is None:
            if k == "1":
                self.set_mode(MODE_MANUAL)
            elif k == "2":
                self.set_mode(MODE_AUTO)
            elif k == "TAB":
                self.set_mode(MODE_AUTO if self.mode == MODE_MANUAL else MODE_MANUAL)
            elif k == "L":
                self.var_laser.set(not self.var_laser.get())
            elif k == "B":
                self.var_buzzer.set(not self.var_buzzer.get())

    def _on_key_release(self, event: tk.Event) -> None:
        k = (event.keysym or "").upper()
        self._tk_keys_down.discard(k)

    def _is_window_active(self) -> bool:
        if _user32 is not None:
            try:
                fg = _user32.GetForegroundWindow()
                if not fg:
                    return False
                root_hwnd = _user32.GetAncestor(self.root.winfo_id(), 2)
                return fg == root_hwnd
            except Exception:
                return self._window_focused
        return self._window_focused

    @staticmethod
    def _win_key_down(vk_code: int) -> bool:
        if _user32 is None:
            return False
        return bool(_user32.GetAsyncKeyState(vk_code) & 0x8000)

    def _read_inputs(self) -> Tuple[bool, bool, bool, bool, bool]:
        w_m = "W" in self._mouse_keys_down
        s_m = "S" in self._mouse_keys_down
        a_m = "A" in self._mouse_keys_down
        d_m = "D" in self._mouse_keys_down
        f_m = "F" in self._mouse_keys_down

        if not self._is_window_active() or self._is_typing_in_entry():
            self._prev_l_down = False
            self._prev_b_down = False
            self._prev_stop_down = False
            self._prev_1_down = False
            self._prev_2_down = False
            self._prev_tab_down = False
            return w_m, s_m, a_m, d_m, f_m

        if _user32 is not None:
            stop_down = self._win_key_down(VK_SPACE) or self._win_key_down(VK_ESCAPE)
            if stop_down:
                if not self._prev_stop_down:
                    self._emergency_stop()
                self._prev_stop_down = True
                return False, False, False, False, False
            self._prev_stop_down = False

            k1 = self._win_key_down(VK_1)
            if k1 and not self._prev_1_down:
                self.set_mode(MODE_MANUAL)
            self._prev_1_down = k1

            k2 = self._win_key_down(VK_2)
            if k2 and not self._prev_2_down:
                self.set_mode(MODE_AUTO)
            self._prev_2_down = k2

            ktab = self._win_key_down(VK_TAB)
            if ktab and not self._prev_tab_down:
                self.set_mode(MODE_AUTO if self.mode == MODE_MANUAL else MODE_MANUAL)
            self._prev_tab_down = ktab

            l_down = self._win_key_down(VK_L)
            if l_down and not self._prev_l_down:
                self.var_laser.set(not self.var_laser.get())
            self._prev_l_down = l_down

            b_down = self._win_key_down(VK_B)
            if b_down and not self._prev_b_down:
                self.var_buzzer.set(not self.var_buzzer.get())
            self._prev_b_down = b_down

            return (
                w_m or self._win_key_down(VK_W),
                s_m or self._win_key_down(VK_S),
                a_m or self._win_key_down(VK_A),
                d_m or self._win_key_down(VK_D),
                f_m or self._win_key_down(VK_F),
            )

        return (
            w_m or ("W" in self._tk_keys_down),
            s_m or ("S" in self._tk_keys_down),
            a_m or ("A" in self._tk_keys_down),
            d_m or ("D" in self._tk_keys_down),
            f_m or ("F" in self._tk_keys_down),
        )

    def _quick_webcam(self) -> None:
        self.var_cam_url.set("0")
        self.var_mirror.set(True)
        self._start_camera()

    def _start_camera(self) -> None:
        raw = self.var_cam_url.get().strip()
        normalized = normalize_stream_url(raw)
        if normalized:
            self.var_cam_url.set(normalized)
        self.root.focus_set()
        self._last_drawn_seq = -1
        self.camera.start(normalized)

    def _stop_camera(self) -> None:
        self.camera.stop()
        self._tk_cam_img = None
        self.var_pill_cam.set("KAMERA KAPALI")
        self.lbl_pill_cam.configure(fg="#94a3b8")
        self.lbl_video.configure(
            image="",
            text="Kamera kapatıldı.\nTekrar açmak için IP yazıp 'Aç' veya 'Webcam (0)' butonuna basın.",
        )

    def _refresh_ports(self, preferred_port: Optional[str] = None) -> None:
        ports = list_serial_ports()
        names = [dev for dev, _ in ports]
        self.cmb_port["values"] = names
        if preferred_port:
            self.var_port.set(preferred_port)
        else:
            guess = guess_arduino_port(ports)
            if guess:
                self.var_port.set(guess)
            elif not names:
                self.var_port.set("")

    def _connect_serial(self) -> None:
        port = self.var_port.get().strip()
        self.var_status.set(f"{port} bağlanıyor (Arduino açılış bekleniyor)...")
        self.root.update_idletasks()
        ok, msg = self.link.connect(port=port, simulation=False)
        self.var_status.set(msg)
        self.lbl_status.configure(fg="#22c55e" if ok else "#f87171")
        self.var_pill_conn.set(f"ARDUINO {port}" if ok else "BAĞLANTI HATASI")
        self.lbl_pill_conn.configure(fg="#22c55e" if ok else "#f87171")
        self.root.focus_set()

    def _connect_sim(self) -> None:
        ok, msg = self.link.connect(port=None, simulation=True)
        self.var_status.set(msg)
        self.lbl_status.configure(fg="#38bdf8")
        self.var_pill_conn.set("SİMÜLASYON")
        self.lbl_pill_conn.configure(fg="#38bdf8")
        self.root.focus_set()

    def _disconnect(self) -> None:
        self.link.disconnect()
        self.var_status.set("Bağlantı kesildi (her iki 360° servo güvenli durduruldu).")
        self.lbl_status.configure(fg="#f59e0b")
        self.var_pill_conn.set("BAĞLI DEĞİL")
        self.lbl_pill_conn.configure(fg="#f59e0b")

    def _emergency_stop(self) -> None:
        self._mouse_keys_down.clear()
        self._tk_keys_down.clear()
        self.var_laser.set(False)
        if self.mode == MODE_AUTO:
            self.mode = MODE_MANUAL
            self._apply_mode_ui()
        if self._palm_tracker is not None:
            self._palm_tracker.reset_tracking_state()
        self.auto_controller.reset()
        self._last_hand_det = HandDetection()
        self._last_track_cmd = TurretTrackCommand()
        if self.link.connected:
            self.link.send_emergency_stop()
        self.var_status.set("ACİL DURDUR! Her iki 360° servo ve lazer kapatıldı (Manuel moda geçildi).")
        self.lbl_status.configure(fg="#f87171")

    def _update_key_highlights(self, w: bool, s: bool, a: bool, d: bool, laser_on: bool) -> None:
        manual = (self.mode == MODE_MANUAL)
        states = {"W": w and manual, "S": s and manual, "A": a and manual, "D": d and manual}
        for key, active in states.items():
            btn = self.key_buttons[key]
            if active:
                btn.configure(bg="#16a34a", fg="white", relief="sunken")
            elif manual:
                btn.configure(bg="#1f2937", fg="#e6edf3", relief="raised")
            else:
                btn.configure(bg="#131820", fg="#4b5563", relief="flat")

        f_btn = self.key_buttons["F"]
        if laser_on:
            f_btn.configure(bg="#dc2626", fg="white", relief="sunken")
        elif manual:
            f_btn.configure(bg="#361c22", fg="#fca5a5", relief="raised")
        else:
            f_btn.configure(bg="#1e1418", fg="#6b4b52", relief="flat")

    def _copy_mobile_url(self) -> None:
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.mobile_hub.server_url)
            self.var_mobile_info.set("Adres kopyalandı!")
        except Exception:
            pass
        self.root.focus_set()

    def _sync_ntfy_config(self) -> None:
        self.mobile_hub.set_ntfy_config(self.var_ntfy_topic.get(), self.var_ntfy_enabled.get())

    def _send_test_alert(self) -> None:
        self._sync_ntfy_config()
        self.mobile_hub.emit_alert(
            title="TEST BİLDİRİMİ (DÜŞMAN SİMÜLASYONU)",
            detail="Telefon bağlantısı ve bildirim akışı sorunsuz çalışıyor!",
            kind="test",
        )
        self.var_mobile_info.set("Test bildirimi gönderildi!")
        self.root.focus_set()

    def _process_mobile_actions(self) -> None:
        for action, payload in self.mobile_hub.drain_actions():
            if action == "set_mode" and payload in (MODE_MANUAL, MODE_AUTO):
                self.set_mode(payload)
            elif action == "emergency_stop":
                self._emergency_stop()
            elif action == "update_settings" and isinstance(payload, dict):
                if "pan_speed" in payload:
                    self.var_pan_speed.set(max(PAN_MIN_SPEED, min(PAN_MAX_SPEED, int(payload["pan_speed"]))))
                if "tilt_speed" in payload:
                    self.var_tilt_speed.set(max(TILT_MIN_SPEED, min(TILT_MAX_SPEED, int(payload["tilt_speed"]))))
                if "invert_pan" in payload:
                    self.var_invert_pan.set(bool(payload["invert_pan"]))
                    self.auto_controller.reset()
                if "invert_tilt" in payload:
                    self.var_invert_tilt.set(bool(payload["invert_tilt"]))
                    self.auto_controller.reset()
                if "laser_enabled" in payload:
                    self.var_laser.set(bool(payload["laser_enabled"]))
                if "buzzer_enabled" in payload:
                    self.var_buzzer.set(bool(payload["buzzer_enabled"]))

    def _tick(self) -> None:
        now = time.monotonic()
        self._process_mobile_actions()
        w, s, a, d, f_fire = self._read_inputs()

        # Telefondan gelen basılı tutma yönlendirmesini oku (450 ms watchdog korumalı)
        mob_active, mob_pan, mob_tilt, mob_fire = self.mobile_hub.get_active_mobile_control()
        if mob_active and (mob_pan != 0 or mob_tilt != 0) and self.mode != MODE_MANUAL:
            self.set_mode(MODE_MANUAL)

        # Kamera karesini al
        raw_frame, seq, fps, cam_conn, cam_status = self.camera.get_snapshot()
        self.var_cam_status.set(cam_status)
        self.lbl_cam_status.configure(fg="#22c55e" if cam_conn else "#f59e0b")
        if cam_conn:
            self.var_pill_cam.set(f"KAMERA {fps:.0f} FPS")
            self.lbl_pill_cam.configure(fg="#22c55e")
        else:
            self.var_pill_cam.set("KAMERA KAPALI")
            self.lbl_pill_cam.configure(fg="#94a3b8")

        # Mobil bağlı cihaz göstergesi
        m_clients = self.mobile_hub.get_client_count()
        if self.mobile_server is not None and self.mobile_server.running:
            self.var_pill_mobile.set(f"MOBİL: {m_clients} BAĞLI" if m_clients > 0 else "MOBİL: HAZIR")
            self.lbl_pill_mobile.configure(fg="#22c55e" if m_clients > 0 else "#38bdf8")

        proc_frame = None
        new_frame_arrived = (raw_frame is not None and seq != self._last_drawn_seq)
        if new_frame_arrived:
            self._last_drawn_seq = seq
            self._last_frame_time = now
            proc_frame = apply_orientation(raw_frame, self.var_orientation.get())
            if self.var_mirror.get():
                proc_frame = cv2.flip(proc_frame, 1)
            fh, fw = proc_frame.shape[:2]
            self._last_frame_size = (fw, fh)

            # Açık el = DÜŞMAN tespiti (Otomatik modda veya Düşman Bildir açıksa her iki modda çalışır)
            want_detect = (self.mode == MODE_AUTO) or self.var_enemy_watch.get()
            if want_detect and self._palm_tracker is None and self._palm_tracker_error is None:
                self._ensure_palm_tracker()
            if want_detect and self._palm_tracker is not None:
                self._last_hand_det = self._palm_tracker.detect(proc_frame)
            else:
                self._last_hand_det = HandDetection()

        cam_fresh = (raw_frame is not None) and ((now - self._last_frame_time) < 0.35)
        enemy_open = bool(cam_fresh and self._last_hand_det.hand_found and self._last_hand_det.is_open)

        # Aktif moda göre servo & lazer komutlarını hesapla
        if self.mode == MODE_MANUAL:
            if mob_active and (mob_pan != 0 or mob_tilt != 0):
                pan_dir = -mob_pan if self.var_invert_pan.get() else mob_pan
                tilt_dir = -mob_tilt if self.var_invert_tilt.get() else mob_tilt
            else:
                pan_dir, tilt_dir = resolve_directions(
                    w_down=w,
                    s_down=s,
                    a_down=a,
                    d_down=d,
                    invert_pan=self.var_invert_pan.get(),
                    invert_tilt=self.var_invert_tilt.get(),
                )
            pan_spd = self.var_pan_speed.get()
            tilt_spd = self.var_tilt_speed.get()
            laser_active = self.var_laser.get() or f_fire or mob_fire
            locked = False
            self._last_track_cmd = TurretTrackCommand()
        else:
            # OTOMATİK DÜŞMAN (AVUÇ İÇİ) TAKİP MODU
            dz = int(self.var_deadzone.get())
            self.auto_controller.deadzone_x = dz
            self.auto_controller.deadzone_y = dz
            self.auto_controller.speed_scale = float(self.var_auto_speed.get())

            fw, fh = self._last_frame_size
            aim_pt = (fw // 2, fh // 2)

            if enemy_open and self._last_hand_det.tracking_active:
                # Ayna görüntüsü yalnızca ekranda yatayı çevirir; fiziksel PAN yönünü bozmaz!
                eff_inv_pan = self.var_invert_pan.get() ^ self.var_mirror.get()
                cmd = self.auto_controller.compute(
                    palm_point=self._last_hand_det.smooth_palm,
                    aim_point=aim_pt,
                    frame_size=(fw, fh),
                    tracking_active=True,
                    invert_pan=eff_inv_pan,
                    invert_tilt=self.var_invert_tilt.get(),
                    now=now,
                    new_frame=new_frame_arrived,
                )
            else:
                self.auto_controller.reset()
                cmd = TurretTrackCommand()

            self._last_track_cmd = cmd
            pan_dir = cmd.pan_dir
            tilt_dir = cmd.tilt_dir
            pan_spd = cmd.pan_speed if pan_dir != 0 else DEFAULT_PAN_SPEED
            tilt_spd = cmd.tilt_speed if tilt_dir != 0 else DEFAULT_TILT_SPEED
            locked = bool(enemy_open and self._last_hand_det.tracking_active and cmd.locked)
            laser_active = bool((self.var_laser.get() and locked) or f_fire or mob_fire)

        # Pasif Buzzer (D8) çoklu ton seçimi:
        #   3 = Lazer atışı (taktik lazer frekans tarama sesi)
        #   2 = Hedef tam ortada kilitli (keskin çift kilit tonu)
        #   1 = El / Düşman tespit edildi (yükselen radar çift bipi)
        #   0 = Sessiz
        if not self.var_buzzer.get():
            buzzer_code = 0
        elif laser_active:
            buzzer_code = 3
        elif enemy_open and locked:
            buzzer_code = 2
        elif enemy_open:
            buzzer_code = 1
        else:
            buzzer_code = 0

        # Arduino / Simülasyon gönderimi
        if self.link.connected:
            ok = self.link.send_control(
                pan_dir=pan_dir,
                tilt_dir=tilt_dir,
                pan_speed=pan_spd,
                tilt_speed=tilt_spd,
                laser=laser_active,
                buzzer_code=buzzer_code,
            )
            if not ok:
                self.var_status.set("Arduino bağlantısı koptu! Kabloyu kontrol edip tekrar bağlanın.")
                self.lbl_status.configure(fg="#f87171")
                self.var_pill_conn.set("KOPTU")
                self.lbl_pill_conn.configure(fg="#f87171")
            else:
                self.link.poll_telemetry()

        # Fiziksel yön göstergeleri
        raw_pan = self.link.reported_pan_dir if self.link.connected else pan_dir
        raw_tilt = self.link.reported_tilt_dir if self.link.connected else tilt_dir
        shown_pan = -raw_pan if self.var_invert_pan.get() else raw_pan
        shown_tilt = -raw_tilt if self.var_invert_tilt.get() else raw_tilt
        shown_laser = bool(self.link.reported_laser) if self.link.connected else laser_active

        # Mobil telemetri ve DÜŞMAN bildirim tetikleyicisini güncelle
        self.mobile_hub.update_status(
            mode=self.mode,
            arduino_connected=self.link.connected,
            simulation_mode=self.link.simulation_mode,
            cam_connected=cam_conn,
            fps=round(fps, 1),
            pan_dir=shown_pan,
            tilt_dir=shown_tilt,
            pan_speed=self.var_pan_speed.get(),
            tilt_speed=self.var_tilt_speed.get(),
            auto_speed=round(float(self.var_auto_speed.get()), 1),
            deadzone=int(self.var_deadzone.get()),
            invert_pan=self.var_invert_pan.get(),
            invert_tilt=self.var_invert_tilt.get(),
            laser_on=shown_laser,
            laser_enabled=self.var_laser.get(),
            buzzer_enabled=self.var_buzzer.get(),
            buzzer_code=buzzer_code,
            enemy_detected=enemy_open,
            enemy_locked=locked,
            open_fingers=self._last_hand_det.open_fingers if cam_fresh else 0,
            err_x=self._last_track_cmd.err_x,
            err_y=self._last_track_cmd.err_y,
            enemy_status="DÜŞMAN TESPİT EDİLDİ!" if enemy_open else "DÜŞMAN YOK",
        )

        # Tuş vurguları + Canlı Sanal Kule Radarı güncelle
        self._update_key_highlights(w or (mob_tilt > 0), s or (mob_tilt < 0), a or (mob_pan < 0), d or (mob_pan > 0), shown_laser)
        self.radar.update_state(
            pan_dir=shown_pan,
            pan_speed=pan_spd if shown_pan != 0 else 0,
            tilt_dir=shown_tilt,
            tilt_speed=tilt_spd if shown_tilt != 0 else 0,
            laser_on=shown_laser,
            mode=self.mode,
            locked=locked,
        )

        # Yeni kare geldiyse taktik HUD'u çizip hem PC'de hem telefonda göster
        if new_frame_arrived and proc_frame is not None:
            annotated = draw_camera_overlay(
                proc_frame,
                laser_on=shown_laser,
                pan_dir=shown_pan,
                tilt_dir=shown_tilt,
                fps=fps,
                mode=self.mode,
                hand_det=self._last_hand_det if (self.mode == MODE_AUTO or self.var_enemy_watch.get()) else None,
                track_cmd=self._last_track_cmd if self.mode == MODE_AUTO else None,
                deadzone=int(self.var_deadzone.get()),
            )
            self.mobile_hub.update_frame(annotated)

            rgb = cv2.cvtColor(annotated, cv2.COLOR_BGR2RGB)
            if Image is not None and ImageTk is not None:
                tk_img = ImageTk.PhotoImage(Image.fromarray(rgb))
            else:
                ok_ppm, ppm = cv2.imencode(".ppm", annotated)
                tk_img = tk.PhotoImage(data=ppm.tobytes()) if ok_ppm else None
            if tk_img is not None:
                self._tk_cam_img = tk_img
                self.lbl_video.configure(image=tk_img, text="")

        self.root.after(POLL_INTERVAL_MS, self._tick)

    def _on_close(self) -> None:
        if self.mobile_server is not None:
            self.mobile_server.stop()
        self.camera.stop()
        self.link.disconnect()
        if self._palm_tracker is not None:
            self._palm_tracker.close()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="ATA-PARS Komuta Merkezi — Manuel (WASD) + Otomatik (Avuç İçi Takip)"
    )
    parser.add_argument("--port", type=str, default=None, help="Arduino COM portu (örn. COM5)")
    parser.add_argument(
        "--cam", "--source",
        dest="cam",
        type=str,
        default=None,
        help="ESP32-CAM IP/URL (örn. 192.168.1.102) veya webcam '0'",
    )
    parser.add_argument(
        "--mode",
        type=str,
        default="manual",
        choices=("manual", "auto"),
        help="Başlangıç modu: 'manual' (WASD) veya 'auto' (Avuç içi takip)",
    )
    parser.add_argument("--sim", action="store_true", help="Donanım olmadan simülasyon modunda aç")
    parser.add_argument("--mirror", action="store_true", help="Kamera görüntüsünü aynala")
    parser.add_argument("--rotate", type=str, default=ORIENTATIONS[0], choices=ORIENTATIONS, help="Kamera yönü")
    parser.add_argument("--pan-speed", type=int, default=DEFAULT_PAN_SPEED, help="Manuel alt 360° hızı")
    parser.add_argument("--tilt-speed", type=int, default=DEFAULT_TILT_SPEED, help="Manuel üst 360° hızı")
    parser.add_argument("--invert-pan", action="store_true", help="A/D yönünü ters çevir")
    parser.add_argument("--invert-tilt", action="store_true", help="W/S yönünü ters çevir")
    parser.add_argument("--mobile-port", type=int, default=DEFAULT_MOBILE_PORT, help="Mobil web sunucu portu (varsayılan 8080)")
    parser.add_argument("--ntfy", type=str, default=DEFAULT_NTFY_TOPIC, help="ntfy telefon bildirim kanalı adı")
    parser.add_argument("--no-mobile", action="store_true", help="Mobil sunucuyu başlatma")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    app = WasdControlApp(
        initial_port=args.port,
        initial_cam=args.cam,
        initial_mode=MODE_AUTO if args.mode == "auto" else MODE_MANUAL,
        start_sim=args.sim,
        initial_pan_speed=args.pan_speed,
        initial_tilt_speed=args.tilt_speed,
        invert_pan=args.invert_pan,
        invert_tilt=args.invert_tilt,
        mirror_cam=args.mirror,
        rotate_cam=args.rotate,
        enable_mobile=not args.no_mobile,
        mobile_port=args.mobile_port,
        ntfy_topic=args.ntfy,
    )
    app.run()


if __name__ == "__main__":
    main()
