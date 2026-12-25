# =============================================================================
# ATA-PARS Mobil Uygulama Sunucusu & Düşman Bildirim Merkezi
# (modules/mobile_server.py)
# =============================================================================
# PC üzerinde hafif bir HTTP + MJPEG + SSE sunucusu açar (ek pip paketi yok):
#   - GET  /               : Mobil dokunmatik PWA uygulaması (Ana Ekrana Ekle)
#   - GET  /manifest.json  : PWA kurulum manifesti (tam ekran uygulama ikonu)
#   - GET  /stream         : Canlı işlenmiş kamera MJPEG akışı (çoklu istemci)
#   - GET  /api/status     : Canlı telemetri, mod ve son düşman uyarıları (JSON)
#   - GET  /api/events     : Anlık Server-Sent Events (SSE) düşman alarm kanalı
#   - POST /api/control    : Telefondan basılı tutarak 360° pan/tilt & lazer
#   - POST /api/mode       : MANUEL <-> OTOMATİK mod geçişi
#   - POST /api/stop       : Acil durdur (servolar + lazer anında kapanır)
#   - POST /api/settings   : Hız, yön tersleme, lazer izni ayarları
#   - POST /api/test_alert : Test bildirimi (uygulama içi + ntfy kilit ekranı)
#
# Kilit Ekranı Gerçek Telefon Bildirimi:
#   - Ücretsiz ve hesapsız 'ntfy' (Android/iOS) uygulamasıyla çalışır.
#   - PC'de el açılıp DÜŞMAN tespit edildiğinde https://ntfy.sh/<kanal>
#     üzerinden telefona anlık sesli/titreşimli bildirim gider; bildirime
#     dokununca doğrudan ATA-PARS Mobil canlı kamera ve kumanda açılır.
# =============================================================================

from collections import deque
from datetime import datetime
import http.server
import json
import queue
import socket
import threading
import time
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple
import urllib.request

import cv2
import numpy as np


DEFAULT_MOBILE_PORT = 8080
DEFAULT_NTFY_TOPIC = "ata-pars-savunma"
MOBILE_CONTROL_WATCHDOG_SEC = 0.45   # Telefonda bağlantı koparsa 450 ms'de servolar durur
ALERT_COOLDOWN_SEC = 7.0             # Aynı el açık kalırken tekrar bildirim bekleme süresi
ENEMY_REARM_CLEAR_SEC = 2.0          # El kapandıktan 2 sn sonra yeni bildirim tekrar kurulur
STREAM_JPEG_QUALITY = 72
STREAM_MIN_INTERVAL_SEC = 0.055      # ~18 FPS mobil akış (akıcı + düşük Wi-Fi yükü)


def get_local_lan_ip() -> str:
    """Bilgisayarın VMware/sanal adaptör yerine gerçek Wi-Fi LAN IP adresini bulur."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    finally:
        sock.close()
    try:
        return socket.gethostbyname(socket.gethostname())
    except Exception:
        return "127.0.0.1"


def send_ntfy_push(
    topic: str,
    title: str,
    message: str,
    click_url: str = "",
    priority: str = "high",
    tags: str = "rotating_light,warning",
) -> Tuple[bool, str]:
    """ntfy.sh üzerinden telefon kilit ekranına gerçek push bildirimi gönderir."""
    clean_topic = topic.strip().strip("/")
    if not clean_topic:
        return False, "ntfy kanalı boş"
    url = f"https://ntfy.sh/{clean_topic}"
    headers = {
        "Title": title.encode("utf-8").decode("latin-1", errors="ignore") or "ATA-PARS UYARI",
        "Priority": priority,
        "Tags": tags,
        "Content-Type": "text/plain; charset=utf-8",
    }
    if click_url:
        headers["Click"] = click_url
    try:
        req = urllib.request.Request(
            url,
            data=message.encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            if 200 <= resp.status < 300:
                return True, f"ntfy bildirimi gönderildi ({clean_topic})"
            return False, f"ntfy HTTP {resp.status}"
    except Exception as exc:
        return False, f"ntfy hatası: {exc}"


# -----------------------------------------------------------------------------
# PAYLAŞILAN DURUM VE OLAY MERKEZİ (PC <-> TELEFON KÖPRÜSÜ)
# -----------------------------------------------------------------------------
class MobileCommandHub:
    """PC arayüzü ile mobil istemciler arasında thread-safe durum/komut köprüsü."""

    def __init__(self, port: int = DEFAULT_MOBILE_PORT, ntfy_topic: str = DEFAULT_NTFY_TOPIC) -> None:
        self.port = port
        self.lan_ip = get_local_lan_ip()
        self._lock = threading.Lock()

        # En güncel JPEG kare (MJPEG akışı için)
        self._latest_jpeg: Optional[bytes] = None
        self._jpeg_seq: int = 0
        self._last_encode_time: float = 0.0
        self._frame_cond = threading.Condition(self._lock)

        # Telefondan gelen canlı dokunmatik yönlendirme
        self._mobile_pan: int = 0
        self._mobile_tilt: int = 0
        self._mobile_laser_hold: bool = False
        self._mobile_control_ts: float = 0.0

        # Telefondan gelen tek seferlik istekler (PC ana döngüsü işler)
        self._pending_actions: Deque[Tuple[str, Any]] = deque(maxlen=32)

        # PC -> Telefon canlı telemetri
        self._status: Dict[str, Any] = {
            "mode": "MANUAL",
            "arduino_connected": False,
            "simulation_mode": True,
            "cam_connected": False,
            "fps": 0.0,
            "pan_dir": 0,
            "tilt_dir": 0,
            "pan_speed": 20,
            "tilt_speed": 14,
            "auto_speed": 1.0,
            "deadzone": 18,
            "invert_pan": False,
            "invert_tilt": False,
            "laser_on": False,
            "laser_enabled": False,
            "buzzer_enabled": True,
            "buzzer_code": 0,
            "enemy_detected": False,
            "enemy_locked": False,
            "open_fingers": 0,
            "err_x": 0,
            "err_y": 0,
            "enemy_status": "DÜŞMAN YOK",
            "server_url": f"http://{self.lan_ip}:{self.port}",
            "ntfy_topic": ntfy_topic,
            "ntfy_enabled": bool(ntfy_topic.strip()),
        }

        # Düşman bildirim geçmişi ve SSE aboneleri
        self._alert_seq: int = 0
        self._alerts: Deque[Dict[str, Any]] = deque(maxlen=25)
        self._sse_clients: List[queue.Queue] = []
        self._active_stream_clients: int = 0

        # Düşman bildirim tekrar kontrolü (spam önleme)
        self._enemy_alert_armed: bool = True
        self._last_enemy_alert_ts: float = 0.0
        self._enemy_absent_since: Optional[float] = None
        self._last_ntfy_result: str = "Hazır"

    @property
    def server_url(self) -> str:
        return f"http://{self.lan_ip}:{self.port}"

    def set_ntfy_config(self, topic: str, enabled: bool) -> None:
        with self._lock:
            self._status["ntfy_topic"] = topic.strip()
            self._status["ntfy_enabled"] = bool(enabled and topic.strip())

    def get_client_count(self) -> int:
        with self._lock:
            return max(len(self._sse_clients), self._active_stream_clients)

    def get_last_ntfy_result(self) -> str:
        with self._lock:
            return self._last_ntfy_result

    def update_frame(self, frame_bgr: np.ndarray) -> None:
        """PC'nin çizdiği taktik kareyi mobil MJPEG akışı için JPEG olarak günceller."""
        now = time.monotonic()
        with self._lock:
            if (now - self._last_encode_time) < STREAM_MIN_INTERVAL_SEC:
                return
            self._last_encode_time = now

        ok, enc = cv2.imencode(".jpg", frame_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), STREAM_JPEG_QUALITY])
        if not ok:
            return
        jpg = enc.tobytes()
        with self._frame_cond:
            self._latest_jpeg = jpg
            self._jpeg_seq += 1
            self._frame_cond.notify_all()

    def get_next_jpeg(self, last_seq: int, timeout: float = 1.5) -> Tuple[Optional[bytes], int]:
        with self._frame_cond:
            if self._jpeg_seq == last_seq:
                self._frame_cond.wait(timeout=timeout)
            return self._latest_jpeg, self._jpeg_seq

    def update_status(self, **kwargs: Any) -> None:
        """PC'den gelen güncel telemetriyi kaydeder ve düşman algılandıysa bildirim tetikler."""
        now = time.monotonic()
        should_notify = False
        fingers = 0
        locked = False
        err_x = 0
        err_y = 0

        with self._lock:
            self._status.update(kwargs)
            enemy_now = bool(self._status.get("enemy_detected", False))
            fingers = int(self._status.get("open_fingers", 0))
            locked = bool(self._status.get("enemy_locked", False))
            err_x = int(self._status.get("err_x", 0))
            err_y = int(self._status.get("err_y", 0))

            if enemy_now:
                self._enemy_absent_since = None
                cooldown_ok = (now - self._last_enemy_alert_ts) >= ALERT_COOLDOWN_SEC
                if self._enemy_alert_armed or cooldown_ok:
                    should_notify = True
                    self._enemy_alert_armed = False
                    self._last_enemy_alert_ts = now
            else:
                if self._enemy_absent_since is None:
                    self._enemy_absent_since = now
                elif (now - self._enemy_absent_since) >= ENEMY_REARM_CLEAR_SEC:
                    self._enemy_alert_armed = True

        if should_notify:
            lock_txt = "TAM ORTADA KİLİTLİ" if locked else f"Konum sapması ({err_x:+d}, {err_y:+d})"
            self.emit_alert(
                title="DÜŞMAN TESPİT EDİLDİ!",
                detail=f"Açık el hedefi algılandı ({fingers}/5 parmak) — {lock_txt}",
                kind="enemy",
            )

    def emit_alert(self, title: str, detail: str, kind: str = "enemy") -> Dict[str, Any]:
        """Hem bağlı telefon ekranlarına (SSE) hem ntfy kilit ekranına anlık bildirim yollar."""
        ts_str = datetime.now().strftime("%H:%M:%S")
        with self._lock:
            self._alert_seq += 1
            alert = {
                "id": self._alert_seq,
                "time": ts_str,
                "kind": kind,
                "title": title,
                "detail": detail,
            }
            self._alerts.appendleft(alert)
            clients = list(self._sse_clients)
            ntfy_enabled = bool(self._status.get("ntfy_enabled", False))
            ntfy_topic = str(self._status.get("ntfy_topic", "")).strip()
            click_url = self.server_url

        # 1) Açık mobil uygulamalara anında SSE olayı it
        payload = f"event: alert\ndata: {json.dumps(alert, ensure_ascii=False)}\n\n"
        for q in clients:
            try:
                q.put_nowait(payload)
            except queue.Full:
                pass

        # 2) Ekran kilitliyken bile düşmesi için arka planda ntfy push gönder
        if ntfy_enabled and ntfy_topic:
            threading.Thread(
                target=self._send_ntfy_async,
                args=(ntfy_topic, f"ATA-PARS: {title}", f"[{ts_str}] {detail}", click_url),
                daemon=True,
            ).start()

        return alert

    def _send_ntfy_async(self, topic: str, title: str, message: str, click_url: str) -> None:
        ok, info = send_ntfy_push(topic=topic, title=title, message=message, click_url=click_url)
        with self._lock:
            self._last_ntfy_result = info if ok else f"Uyarı: {info}"

    def get_status_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            snap = dict(self._status)
            snap["alerts"] = list(self._alerts)
            snap["clients"] = max(len(self._sse_clients), self._active_stream_clients)
            snap["last_ntfy"] = self._last_ntfy_result
            return snap

    # --- Telefondan PC'ye yönlendirme ve aksiyonlar ---
    def set_mobile_control(self, pan: int, tilt: int, laser_hold: bool) -> None:
        p = max(-1, min(1, int(pan)))
        t = max(-1, min(1, int(tilt)))
        with self._lock:
            self._mobile_pan = p
            self._mobile_tilt = t
            self._mobile_laser_hold = bool(laser_hold)
            self._mobile_control_ts = time.monotonic()

    def get_active_mobile_control(self) -> Tuple[bool, int, int, bool]:
        """
        Telefondan son 450 ms içinde yönlendirme geldiyse (aktif, pan, tilt, laser_hold) döner.
        Süre aşımında güvenlik gereği (False, 0, 0, False) döner.
        """
        now = time.monotonic()
        with self._lock:
            if (now - self._mobile_control_ts) > MOBILE_CONTROL_WATCHDOG_SEC:
                self._mobile_pan = 0
                self._mobile_tilt = 0
                self._mobile_laser_hold = False
                return False, 0, 0, False
            active = (self._mobile_pan != 0) or (self._mobile_tilt != 0) or self._mobile_laser_hold
            return active, self._mobile_pan, self._mobile_tilt, self._mobile_laser_hold

    def push_action(self, action_name: str, payload: Any = None) -> None:
        with self._lock:
            self._pending_actions.append((action_name, payload))

    def drain_actions(self) -> List[Tuple[str, Any]]:
        with self._lock:
            items = list(self._pending_actions)
            self._pending_actions.clear()
            return items

    def register_sse(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=20)
        with self._lock:
            self._sse_clients.append(q)
        return q

    def unregister_sse(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._sse_clients:
                self._sse_clients.remove(q)

    def change_stream_clients(self, delta: int) -> None:
        with self._lock:
            self._active_stream_clients = max(0, self._active_stream_clients + delta)


# -----------------------------------------------------------------------------
# MOBİL PWA ARAYÜZÜ (HTML + CSS + JS — TELEFON İÇİN DOKUNMATİK TASARIM)
# -----------------------------------------------------------------------------
PWA_ICON_SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 192 192'>"
    "<rect width='192' height='192' rx='36' fill='#0d1117'/>"
    "<circle cx='96' cy='96' r='64' fill='none' stroke='#38bdf8' stroke-width='8'/>"
    "<circle cx='96' cy='96' r='28' fill='none' stroke='#ef4444' stroke-width='6'/>"
    "<line x1='96' y1='18' x2='96' y2='54' stroke='#38bdf8' stroke-width='8' stroke-linecap='round'/>"
    "<line x1='96' y1='138' x2='96' y2='174' stroke='#38bdf8' stroke-width='8' stroke-linecap='round'/>"
    "<line x1='18' y1='96' x2='54' y2='96' stroke='#38bdf8' stroke-width='8' stroke-linecap='round'/>"
    "<line x1='138' y1='96' x2='174' y2='96' stroke='#38bdf8' stroke-width='8' stroke-linecap='round'/>"
    "<circle cx='96' cy='96' r='9' fill='#ef4444'/>"
    "</svg>"
)

MOBILE_APP_HTML = r"""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover">
<meta name="theme-color" content="#0d1117">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<title>ATA-PARS Mobil Komuta</title>
<link rel="manifest" href="/manifest.json">
<style>
  :root {
    --bg: #0b0f16;
    --card: #151c27;
    --border: #253045;
    --text: #eef4fa;
    --muted: #8b9bb4;
    --cyan: #38bdf8;
    --green: #22c55e;
    --amber: #f59e0b;
    --red: #ef4444;
  }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  html, body {
    margin: 0; padding: 0; background: var(--bg); color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    overscroll-behavior: none;
  }
  .wrap { max-width: 540px; margin: 0 auto; padding: 10px 12px 28px; }
  .topbar {
    display: flex; align-items: center; justify-content: space-between;
    background: var(--card); border: 1px solid var(--border);
    border-radius: 14px; padding: 10px 12px; margin-bottom: 10px;
  }
  .brand { font-weight: 800; font-size: 16px; color: var(--cyan); letter-spacing: .5px; }
  .brand small { display: block; font-size: 10px; color: var(--muted); font-weight: 600; }
  .pills { display: flex; gap: 6px; align-items: center; }
  .pill {
    font-size: 10px; font-weight: 700; padding: 4px 8px; border-radius: 999px;
    background: #1f2937; color: var(--muted); border: 1px solid var(--border);
  }
  .pill.ok { color: var(--green); border-color: rgba(34,197,94,.4); }
  .pill.sim { color: var(--cyan); border-color: rgba(56,189,248,.4); }
  .pill.err { color: var(--red); border-color: rgba(239,68,68,.5); }
  .sound-btn {
    background: #1f2937; color: var(--amber); border: 1px solid var(--border);
    border-radius: 10px; padding: 6px 9px; font-size: 12px; font-weight: 700; cursor: pointer;
  }
  .sound-btn.on { background: rgba(34,197,94,.16); color: var(--green); border-color: var(--green); }

  /* DÜŞMAN ALARM ŞERİDİ */
  .alert-banner {
    display: none; background: linear-gradient(90deg, #b91c1c, #ef4444);
    color: #fff; border-radius: 14px; padding: 12px 14px; margin-bottom: 10px;
    box-shadow: 0 0 22px rgba(239,68,68,.45); animation: pulse 1s infinite alternate;
  }
  .alert-banner.show { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
  .alert-banner h3 { margin: 0 0 2px; font-size: 14px; }
  .alert-banner p { margin: 0; font-size: 11px; opacity: .92; }
  @keyframes pulse { from { filter: brightness(1); } to { filter: brightness(1.18); } }

  /* KAMERA KARTI */
  .cam-card {
    position: relative; background: #05070b; border: 1px solid var(--border);
    border-radius: 16px; overflow: hidden; margin-bottom: 10px; aspect-ratio: 4/3;
    display: flex; align-items: center; justify-content: center;
  }
  .cam-card.enemy { border-color: var(--red); box-shadow: 0 0 18px rgba(239,68,68,.4); }
  .cam-card img { width: 100%; height: 100%; object-fit: contain; display: block; }
  .cam-fallback {
    position: absolute; inset: 0; display: flex; flex-direction: column;
    align-items: center; justify-content: center; text-align: center;
    padding: 18px; color: var(--muted); font-size: 13px; background: #070a10;
  }
  .cam-badge {
    position: absolute; top: 8px; left: 8px; background: rgba(11,15,22,.78);
    border: 1px solid rgba(255,255,255,.12); border-radius: 8px;
    padding: 4px 8px; font-size: 11px; font-weight: 700;
  }
  .cam-reload {
    position: absolute; top: 8px; right: 8px; background: rgba(11,15,22,.8);
    color: var(--cyan); border: 1px solid var(--border); border-radius: 8px;
    padding: 4px 9px; font-size: 11px; font-weight: 700; cursor: pointer;
  }

  /* MOD SEÇİCİ */
  .mode-bar {
    display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 10px;
  }
  .mode-btn {
    border: 1px solid var(--border); background: var(--card); color: var(--muted);
    border-radius: 12px; padding: 12px 8px; font-weight: 800; font-size: 13px; cursor: pointer;
  }
  .mode-btn.active-manual {
    background: #0284c7; color: #fff; border-color: #38bdf8;
    box-shadow: 0 4px 16px rgba(2,132,199,.35);
  }
  .mode-btn.active-auto {
    background: #16a34a; color: #fff; border-color: #4ade80;
    box-shadow: 0 4px 16px rgba(22,163,74,.35);
  }

  /* KONTROL PANELİ */
  .ctrl-card {
    background: var(--card); border: 1px solid var(--border);
    border-radius: 16px; padding: 14px 12px; margin-bottom: 10px;
    touch-action: none; user-select: none; -webkit-user-select: none;
  }
  .ctrl-grid {
    display: grid; grid-template-columns: 1.25fr 0.95fr; gap: 12px; align-items: center;
  }
  .dpad {
    display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px;
    max-width: 230px; margin: 0 auto;
  }
  .pad-btn {
    height: 62px; border-radius: 14px; border: 1px solid #334155;
    background: #1e293b; color: var(--text); font-weight: 800; font-size: 18px;
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    cursor: pointer; touch-action: none; user-select: none;
  }
  .pad-btn span { font-size: 9px; color: var(--muted); margin-top: 2px; font-weight: 700; }
  .pad-btn.pressed { background: var(--green); border-color: #86efac; color: #fff; transform: scale(.96); }
  .pad-btn.pressed span { color: #ecfdf5; }
  .pad-empty { visibility: hidden; }
  .pad-center {
    background: #0f172a; border-color: #1e293b; font-size: 10px; color: var(--cyan);
  }

  .fire-col { display: flex; flex-direction: column; gap: 8px; }
  .fire-btn {
    height: 66px; border-radius: 14px; border: 1px solid #7f1d1d;
    background: #3b1720; color: #fecaca; font-weight: 800; font-size: 13px;
    cursor: pointer; touch-action: none; user-select: none;
  }
  .fire-btn.pressed { background: var(--red); color: #fff; border-color: #fca5a5; transform: scale(.97); }
  .toggle-btn {
    padding: 11px 8px; border-radius: 12px; border: 1px solid var(--border);
    background: #1f2937; color: var(--text); font-weight: 700; font-size: 12px; cursor: pointer;
  }
  .toggle-btn.on { background: rgba(239,68,68,.22); border-color: var(--red); color: #fca5a5; }
  .stop-btn {
    width: 100%; margin-top: 10px; padding: 13px; border-radius: 12px; border: none;
    background: #dc2626; color: #fff; font-weight: 800; font-size: 14px; cursor: pointer;
  }

  /* AYARLAR & BİLDİRİM LOGU */
  .card {
    background: var(--card); border: 1px solid var(--border);
    border-radius: 14px; padding: 12px; margin-bottom: 10px;
  }
  .card h4 { margin: 0 0 8px; font-size: 12px; color: var(--cyan); letter-spacing: .4px; text-transform: uppercase; }
  .slider-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin: 6px 0; font-size: 12px; }
  .slider-row input[type=range] { flex: 1; accent-color: var(--cyan); }
  .chk-row { display: flex; gap: 14px; flex-wrap: wrap; margin-top: 8px; font-size: 12px; }
  .log-list { list-style: none; margin: 0; padding: 0; max-height: 150px; overflow-y: auto; }
  .log-item {
    padding: 7px 9px; border-radius: 9px; background: #0f1520; border-left: 3px solid var(--red);
    margin-bottom: 6px; font-size: 11px;
  }
  .log-item b { color: #fca5a5; }
  .log-item small { color: var(--muted); float: right; }
  .hint { font-size: 11px; color: var(--muted); line-height: 1.45; }
</style>
</head>
<body>
<div class="wrap">
  <div class="topbar">
    <div class="brand">ATA-PARS <small>MOBİL KOMUTA MERKEZİ</small></div>
    <div class="pills">
      <span id="pillConn" class="pill">BAĞLANIYOR</span>
      <button id="btnSound" class="sound-btn" onclick="toggleSound()">🔇 Alarm Aç</button>
    </div>
  </div>

  <div id="alertBanner" class="alert-banner">
    <div>
      <h3 id="alertTitle">⚠ DÜŞMAN TESPİT EDİLDİ!</h3>
      <p id="alertDetail">Açık el hedefi algılandı.</p>
    </div>
    <button onclick="dismissBanner()" style="background:rgba(0,0,0,.28);color:#fff;border:none;border-radius:8px;padding:6px 10px;font-weight:700;">Tamam</button>
  </div>

  <div id="camCard" class="cam-card">
    <img id="camImg" src="/stream" alt="Canlı Kamera" onload="onCamLoad()" onerror="onCamErr()">
    <div id="camFallback" class="cam-fallback">
      <strong style="color:#e2e8f0;margin-bottom:6px;">Canlı Kamera Bekleniyor...</strong>
      PC uygulamasında kamerayı (ESP32-CAM veya Webcam) açtığınızda görüntü anında burada görünecek.
    </div>
    <div id="camBadge" class="cam-badge">KAMERA BEKLENİYOR</div>
    <button class="cam-reload" onclick="reloadStream()">↻ Yenile</button>
  </div>

  <div class="mode-bar">
    <button id="btnManual" class="mode-btn active-manual" onclick="setMode('MANUAL')">🎮 MANUEL (YÖNLENDİR)</button>
    <button id="btnAuto" class="mode-btn" onclick="setMode('AUTO')">🎯 OTOMATİK (DÜŞMAN)</button>
  </div>

  <div class="ctrl-card">
    <div class="ctrl-grid">
      <div class="dpad">
        <div class="pad-empty"></div>
        <button class="pad-btn" data-dir="up">▲<span>YUKARI</span></button>
        <div class="pad-empty"></div>
        <button class="pad-btn" data-dir="left">◄<span>SOL</span></button>
        <div class="pad-btn pad-center" id="padState">DUR</div>
        <button class="pad-btn" data-dir="right">►<span>SAĞ</span></button>
        <div class="pad-empty"></div>
        <button class="pad-btn" data-dir="down">▼<span>AŞAĞI</span></button>
        <div class="pad-empty"></div>
      </div>

      <div class="fire-col">
        <button class="fire-btn" id="btnFire">🔴 LAZER ATEŞLE<br><span style="font-size:10px;opacity:.85;">(BASILI TUT)</span></button>
        <button class="toggle-btn" id="btnLaserToggle" onclick="toggleLaserPerm()">⚡ Lazer İzni: KAPALI</button>
        <button class="toggle-btn" onclick="sendTestAlert()">🔔 Test Bildirimi</button>
      </div>
    </div>
    <button class="stop-btn" onclick="emergencyStop()">🛑 ACİL DURDUR (SERVOLAR + LAZER)</button>
  </div>

  <div class="card">
    <h4>Düşman Bildirim Geçmişi</h4>
    <ul id="alertList" class="log-list">
      <li class="hint">Henüz düşman tespiti yok. PC kamerasında elini açtığında burada ve bildirimde anında görünür.</li>
    </ul>
  </div>

  <div class="card">
    <h4>Hız & Eksen Ayarları</h4>
    <div class="slider-row">
      <span>Alt 360° Hız</span>
      <input id="sldPan" type="range" min="5" max="45" value="20" oninput="pushSettings()">
      <strong id="valPan">20</strong>
    </div>
    <div class="slider-row">
      <span>Üst 360° Hız</span>
      <input id="sldTilt" type="range" min="5" max="35" value="14" oninput="pushSettings()">
      <strong id="valTilt">14</strong>
    </div>
    <div class="chk-row">
      <label><input id="chkInvPan" type="checkbox" onchange="pushSettings()"> A/D Tersle</label>
      <label><input id="chkInvTilt" type="checkbox" onchange="pushSettings()"> W/S Tersle</label>
      <label><input id="chkBuzzer" type="checkbox" checked onchange="pushSettings()"> Buzzer (D8)</label>
    </div>
    <p class="hint" style="margin-top:8px;">
      💡 <b>Kilit ekranı bildirimi:</b> Telefonuna ücretsiz <b>ntfy</b> uygulamasını kurup PC'de yazan kanala abone olursan, ekran kapalıyken bile DÜŞMAN bildirimi gelir. Bu sayfayı da tarayıcı menüsünden <b>"Ana Ekrana Ekle"</b> diyerek uygulama yapabilirsin.
    </p>
  </div>
</div>

<script>
  let state = { pan: 0, tilt: 0, fire: false };
  let activeDirs = new Set();
  let soundEnabled = false;
  let audioCtx = null;
  let lastAlertId = 0;
  let laserPerm = false;
  let hbTimer = null;

  function toggleSound() {
    soundEnabled = !soundEnabled;
    const btn = document.getElementById('btnSound');
    if (soundEnabled) {
      try { audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)(); audioCtx.resume(); } catch(e){}
      btn.classList.add('on'); btn.textContent = '🔊 Alarm Açık';
      playAlarmBeep(1);
    } else {
      btn.classList.remove('on'); btn.textContent = '🔇 Alarm Aç';
    }
  }

  function playAlarmBeep(count = 2) {
    if (!soundEnabled || !audioCtx) return;
    try {
      const now = audioCtx.currentTime;
      for (let i = 0; i < count; i++) {
        const osc = audioCtx.createOscillator();
        const gain = audioCtx.createGain();
        osc.type = 'sawtooth';
        osc.frequency.setValueAtTime(920, now + i * 0.22);
        osc.frequency.linearRampToValueAtTime(1420, now + i * 0.22 + 0.14);
        gain.gain.setValueAtTime(0.18, now + i * 0.22);
        gain.gain.exponentialRampToValueAtTime(0.001, now + i * 0.22 + 0.17);
        osc.connect(gain); gain.connect(audioCtx.destination);
        osc.start(now + i * 0.22); osc.stop(now + i * 0.22 + 0.18);
      }
    } catch(e){}
  }

  function showEnemyAlert(alert) {
    document.getElementById('alertTitle').textContent = '⚠ ' + alert.title;
    document.getElementById('alertDetail').textContent = '[' + alert.time + '] ' + alert.detail;
    document.getElementById('alertBanner').classList.add('show');
    if (navigator.vibrate) { try { navigator.vibrate([260, 100, 260, 100, 260]); } catch(e){} }
    playAlarmBeep(3);
  }
  function dismissBanner() { document.getElementById('alertBanner').classList.remove('show'); }

  function onCamLoad() { document.getElementById('camFallback').style.display = 'none'; }
  function onCamErr() { document.getElementById('camFallback').style.display = 'flex'; }
  function reloadStream() {
    document.getElementById('camImg').src = '/stream?t=' + Date.now();
  }

  function recomputeControl() {
    const l = activeDirs.has('left'), r = activeDirs.has('right');
    const u = activeDirs.has('up'), d = activeDirs.has('down');
    state.pan = (l && !r) ? -1 : ((r && !l) ? 1 : 0);
    state.tilt = (u && !d) ? 1 : ((d && !u) ? -1 : 0);
    sendControlNow();
    if (state.pan !== 0 || state.tilt !== 0 || state.fire) {
      if (!hbTimer) hbTimer = setInterval(sendControlNow, 110);
    } else if (hbTimer) {
      clearInterval(hbTimer); hbTimer = null;
    }
  }

  function sendControlNow() {
    fetch('/api/control', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ pan: state.pan, tilt: state.tilt, laser_hold: state.fire })
    }).catch(() => {});
  }

  function bindHoldButton(el, onDown, onUp) {
    const start = (e) => { e.preventDefault(); el.classList.add('pressed'); onDown(); };
    const end = (e) => { e.preventDefault(); el.classList.remove('pressed'); onUp(); };
    el.addEventListener('pointerdown', start);
    el.addEventListener('pointerup', end);
    el.addEventListener('pointercancel', end);
    el.addEventListener('pointerleave', (e) => { if (el.classList.contains('pressed')) end(e); });
  }

  document.querySelectorAll('.pad-btn[data-dir]').forEach(btn => {
    const dir = btn.dataset.dir;
    bindHoldButton(btn, () => { activeDirs.add(dir); recomputeControl(); }, () => { activeDirs.delete(dir); recomputeControl(); });
  });

  bindHoldButton(
    document.getElementById('btnFire'),
    () => { state.fire = true; recomputeControl(); },
    () => { state.fire = false; recomputeControl(); }
  );

  window.addEventListener('blur', () => {
    activeDirs.clear(); state.fire = false; recomputeControl();
  });

  function setMode(m) {
    fetch('/api/mode', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode: m })
    }).then(() => pollStatus()).catch(() => {});
  }

  function toggleLaserPerm() {
    laserPerm = !laserPerm;
    fetch('/api/settings', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ laser_enabled: laserPerm })
    }).then(() => pollStatus()).catch(() => {});
  }

  function pushSettings() {
    const ps = parseInt(document.getElementById('sldPan').value, 10);
    const ts = parseInt(document.getElementById('sldTilt').value, 10);
    document.getElementById('valPan').textContent = ps;
    document.getElementById('valTilt').textContent = ts;
    fetch('/api/settings', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        pan_speed: ps,
        tilt_speed: ts,
        invert_pan: document.getElementById('chkInvPan').checked,
        invert_tilt: document.getElementById('chkInvTilt').checked,
        buzzer_enabled: document.getElementById('chkBuzzer').checked
      })
    }).catch(() => {});
  }

  function emergencyStop() {
    activeDirs.clear(); state = { pan: 0, tilt: 0, fire: false };
    if (hbTimer) { clearInterval(hbTimer); hbTimer = null; }
    fetch('/api/stop', { method: 'POST' }).then(() => pollStatus()).catch(() => {});
  }

  function sendTestAlert() {
    fetch('/api/test_alert', { method: 'POST' }).catch(() => {});
  }

  function renderAlerts(alerts) {
    const ul = document.getElementById('alertList');
    if (!alerts || alerts.length === 0) return;
    ul.innerHTML = alerts.slice(0, 10).map(a =>
      `<li class="log-item"><small>${a.time}</small><b>⚠ ${a.title}</b><div>${a.detail}</div></li>`
    ).join('');
  }

  function applyStatus(s) {
    const pill = document.getElementById('pillConn');
    if (s.arduino_connected && !s.simulation_mode) {
      pill.textContent = 'ARDUINO AKTİF'; pill.className = 'pill ok';
    } else if (s.simulation_mode) {
      pill.textContent = 'SİMÜLASYON'; pill.className = 'pill sim';
    } else {
      pill.textContent = 'BAĞLI DEĞİL'; pill.className = 'pill err';
    }

    const bManual = document.getElementById('btnManual');
    const bAuto = document.getElementById('btnAuto');
    bManual.className = 'mode-btn' + (s.mode === 'MANUAL' ? ' active-manual' : '');
    bAuto.className = 'mode-btn' + (s.mode === 'AUTO' ? ' active-auto' : '');

    const camCard = document.getElementById('camCard');
    const camBadge = document.getElementById('camBadge');
    if (s.enemy_detected) {
      camCard.classList.add('enemy');
      camBadge.textContent = s.enemy_locked ? '🎯 DÜŞMAN KİLİTLENDİ!' : '⚠ DÜŞMAN TESPİT (' + s.open_fingers + '/5)';
      camBadge.style.color = s.enemy_locked ? '#4ade80' : '#fca5a5';
    } else {
      camCard.classList.remove('enemy');
      camBadge.textContent = s.cam_connected ? ('CANLI • ' + Math.round(s.fps) + ' FPS') : 'KAMERA BEKLENİYOR';
      camBadge.style.color = s.cam_connected ? '#38bdf8' : '#f59e0b';
    }

    const pLbl = s.pan_dir < 0 ? 'SOL' : (s.pan_dir > 0 ? 'SAĞ' : '');
    const tLbl = s.tilt_dir > 0 ? 'YUK' : (s.tilt_dir < 0 ? 'AŞA' : '');
    document.getElementById('padState').textContent = (pLbl || tLbl) ? (pLbl + ' ' + tLbl).trim() : 'DUR';

    laserPerm = !!s.laser_enabled;
    const lBtn = document.getElementById('btnLaserToggle');
    lBtn.textContent = '⚡ Lazer İzni: ' + (laserPerm ? 'AÇIK' : 'KAPALI');
    lBtn.className = 'toggle-btn' + (laserPerm ? ' on' : '');

    if (s.alerts && s.alerts.length > 0) {
      renderAlerts(s.alerts);
      if (lastAlertId > 0 && s.alerts[0].id > lastAlertId) {
        showEnemyAlert(s.alerts[0]);
      }
      lastAlertId = Math.max(lastAlertId, s.alerts[0].id);
    }
  }

  function pollStatus() {
    fetch('/api/status').then(r => r.json()).then(applyStatus).catch(() => {
      const pill = document.getElementById('pillConn');
      pill.textContent = 'PC BAĞLANTI YOK'; pill.className = 'pill err';
    });
  }

  function connectSSE() {
    if (!window.EventSource) return;
    const es = new EventSource('/api/events');
    es.addEventListener('alert', (e) => {
      try {
        const a = JSON.parse(e.data);
        lastAlertId = Math.max(lastAlertId, a.id);
        showEnemyAlert(a);
        pollStatus();
      } catch(err){}
    });
    es.onerror = () => { es.close(); setTimeout(connectSSE, 3000); };
  }

  pollStatus();
  setInterval(pollStatus, 700);
  connectSSE();
</script>
</body>
</html>
"""


# -----------------------------------------------------------------------------
# HTTP / MJPEG / SSE SUNUCUSU
# -----------------------------------------------------------------------------
class _MobileRequestHandler(http.server.BaseHTTPRequestHandler):
    hub: MobileCommandHub  # Sunucu tarafından atanır

    def log_message(self, format: str, *args: Any) -> None:
        return  # Konsolu HTTP loglarıyla boğma

    def _send_json(self, data: Dict[str, Any], code: int = 200) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0 or length > 65536:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]

        if path == "/" or path == "/index.html":
            raw = MOBILE_APP_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)
            return

        if path == "/manifest.json":
            manifest = {
                "name": "ATA-PARS Mobil Komuta",
                "short_name": "ATA-PARS",
                "start_url": "/",
                "display": "standalone",
                "background_color": "#0b0f16",
                "theme_color": "#0d1117",
                "icons": [{"src": "/icon.svg", "sizes": "192x192", "type": "image/svg+xml"}],
            }
            self._send_json(manifest)
            return

        if path == "/icon.svg":
            raw = PWA_ICON_SVG.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "image/svg+xml")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if path == "/api/status":
            self._send_json(self.hub.get_status_snapshot())
            return

        if path == "/api/events":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            q = self.hub.register_sse()
            try:
                self.wfile.write(b": connected\n\n")
                self.wfile.flush()
                while True:
                    try:
                        msg = q.get(timeout=12.0)
                        self.wfile.write(msg.encode("utf-8"))
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
            except Exception:
                pass
            finally:
                self.hub.unregister_sse(q)
            return

        if path == "/stream":
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=ataparsframe")
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.end_headers()
            self.hub.change_stream_clients(1)
            last_seq = -1
            try:
                while True:
                    jpg, seq = self.hub.get_next_jpeg(last_seq, timeout=1.5)
                    if jpg is None or seq == last_seq:
                        continue
                    last_seq = seq
                    header = (
                        b"--ataparsframe\r\n"
                        b"Content-Type: image/jpeg\r\n"
                        + f"Content-Length: {len(jpg)}\r\n\r\n".encode("ascii")
                    )
                    self.wfile.write(header)
                    self.wfile.write(jpg)
                    self.wfile.write(b"\r\n")
                    self.wfile.flush()
            except Exception:
                pass
            finally:
                self.hub.change_stream_clients(-1)
            return

        self.send_error(404)

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        body = self._read_json_body()

        if path == "/api/control":
            pan = int(body.get("pan", 0))
            tilt = int(body.get("tilt", 0))
            laser_hold = bool(body.get("laser_hold", False))
            self.hub.set_mobile_control(pan, tilt, laser_hold)
            self._send_json({"ok": True})
            return

        if path == "/api/mode":
            mode = str(body.get("mode", "MANUAL")).upper()
            if mode in ("MANUAL", "AUTO"):
                self.hub.push_action("set_mode", mode)
            self._send_json({"ok": True, "mode": mode})
            return

        if path == "/api/stop":
            self.hub.set_mobile_control(0, 0, False)
            self.hub.push_action("emergency_stop", None)
            self._send_json({"ok": True})
            return

        if path == "/api/settings":
            self.hub.push_action("update_settings", body)
            self._send_json({"ok": True})
            return

        if path == "/api/test_alert":
            alert = self.hub.emit_alert(
                title="TEST BİLDİRİMİ (DÜŞMAN SİMÜLASYONU)",
                detail="ATA-PARS mobil alarm ve bildirim bağlantısı aktif!",
                kind="test",
            )
            self._send_json({"ok": True, "alert": alert})
            return

        self.send_error(404)


class MobileBridgeServer:
    """ATA-PARS Mobil web/PWA sunucusunu arka planda yönetir."""

    def __init__(self, hub: MobileCommandHub, host: str = "0.0.0.0", port: int = DEFAULT_MOBILE_PORT) -> None:
        self.hub = hub
        self.host = host
        self.port = port
        self._httpd: Optional[http.server.ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self.running = False
        self.error: Optional[str] = None

    def start(self) -> Tuple[bool, str]:
        if self.running:
            return True, self.hub.server_url

        handler_cls = type(
            "BoundMobileHandler",
            (_MobileRequestHandler,),
            {"hub": self.hub},
        )
        try:
            self._httpd = http.server.ThreadingHTTPServer((self.host, self.port), handler_cls)
            self._httpd.daemon_threads = True
            self.port = self._httpd.server_address[1]
            self.hub.port = self.port
            self.hub.update_status(server_url=self.hub.server_url)

            self._thread = threading.Thread(
                target=self._httpd.serve_forever, daemon=True, name="MobileBridgeServer"
            )
            self._thread.start()
            self.running = True
            self.error = None
            return True, self.hub.server_url
        except Exception as exc:
            self.error = str(exc)
            self.running = False
            return False, f"Mobil sunucu başlatılamadı (port {self.port}): {exc}"

    def stop(self) -> None:
        self.running = False
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
                self._httpd.server_close()
            except Exception:
                pass
            self._httpd = None
        self._thread = None
