# =============================================================================
# Arduino Seri Haberleşme ve Simülasyon Modülü (modules/serial_comm.py)
# =============================================================================
# Protokol: "PAN,TILT,LASER,BUZZER\n" (örnek: "90,75,1,2\n")
#   PAN    : 0..180 (tamsayı)
#   TILT   : 0..180 (tamsayı)
#   LASER  : 0 (kapalı) veya 1 (açık)
#   BUZZER : 0 (sessiz), 1 (yavaş bip), 2 (hızlı bip), 3 (dost kısa bip)
#
# Simülasyon modunda seri port açılmaz; komutlar terminale okunabilir şekilde yazılır.
# =============================================================================

import time
from typing import Optional

import config

try:
    import serial
except ImportError:
    serial = None


BUZZER_LABELS = {
    config.BUZZER_OFF: "SESSIZ",
    config.BUZZER_SLOW_BEEP: "YAVAS_BIP",
    config.BUZZER_FAST_BEEP: "HIZLI_BIP",
    config.BUZZER_FRIEND_BEEP: "DOST_BIP",
}


class TurretCommunicator:
    """Arduino Uno ile seri haberleşme veya donanımsız simülasyon çıktısı yönetir."""

    def __init__(
        self,
        simulation_mode: bool = config.SIMULATION_MODE,
        port: str = config.SERIAL_PORT,
        baudrate: int = config.SERIAL_BAUDRATE,
    ) -> None:
        self.simulation_mode = simulation_mode
        self.port = port
        self.baudrate = baudrate

        self._ser = None
        self.connected = False

        self._last_send_time = 0.0
        self._last_sim_log_time = 0.0
        self._last_laser_sent: Optional[bool] = None
        self._last_buzzer_sent: Optional[int] = None
        self._last_pan = int(round(config.PAN_CENTER))
        self._last_tilt = int(round(config.TILT_CENTER))

    @staticmethod
    def format_packet(pan: int, tilt: int, laser: bool, buzzer_code: int) -> str:
        """Arduino protokolüne uygun komut satırını üretir."""
        pan_safe = max(0, min(180, int(pan)))
        tilt_safe = max(0, min(180, int(tilt)))
        laser_int = 1 if laser else 0
        buzzer_int = max(0, min(3, int(buzzer_code)))
        return f"{pan_safe},{tilt_safe},{laser_int},{buzzer_int}\n"

    def connect(self) -> bool:
        """Seri bağlantıyı açar (simülasyon modunda sanal olarak bağlanır)."""
        if self.simulation_mode:
            self.connected = True
            print("[SIMULASYON] Donanım olmadan simülasyon modu başlatıldı.")
            print("[SIMULASYON] Servo, lazer ve buzzer komutları ekrana/terminale yazılacak.")
            return True

        if serial is None:
            print("[HATA] pyserial kurulu değil! Kurmak için: pip install pyserial")
            self.connected = False
            return False

        try:
            print(f"[BILGI] Arduino bağlantısı açılıyor: {self.port} @ {self.baudrate} baud...")
            self._ser = serial.Serial(
                port=self.port,
                baudrate=self.baudrate,
                timeout=config.SERIAL_TIMEOUT,
                write_timeout=config.SERIAL_TIMEOUT,
            )
            # Arduino Uno seri port açıldığında otomatik resetlenir; açılmasını bekle
            time.sleep(config.ARDUINO_BOOT_WAIT_SEC)
            self._ser.reset_input_buffer()
            self._ser.reset_output_buffer()

            self.connected = True
            print(f"[BILGI] Arduino bağlantısı başarılı ({self.port}).")

            # Başlangıçta lazer ve buzzer'ı kesinlikle kapalı konuma zorla
            self.send_command(
                int(round(config.PAN_CENTER)),
                int(round(config.TILT_CENTER)),
                laser=False,
                buzzer_code=config.BUZZER_OFF,
                force=True,
            )
            return True
        except Exception as exc:
            print(f"[HATA] Seri port açılamadı ({self.port}): {exc}")
            print(
                "[IPUCU] Aygıt Yöneticisi'nden COM portunu kontrol edin ve "
                "Arduino IDE Seri Monitör'ün kapalı olduğundan emin olun."
            )
            self.connected = False
            return False

    def send_command(
        self,
        pan: int,
        tilt: int,
        laser: bool,
        buzzer_code: int,
        force: bool = False,
    ) -> bool:
        """
        Arduino'ya (veya simülasyon loguna) komut gönderir.
        Lazer veya buzzer durumu değiştiğinde hız sınırını beklemeden ANINDA gönderir.
        """
        now = time.monotonic()
        state_changed = (
            laser != self._last_laser_sent or buzzer_code != self._last_buzzer_sent
        )

        # Gönderim aralığı kontrolü (güvenlik değişimleri gecikmesiz geçer)
        if not force and not state_changed:
            if (now - self._last_send_time) < config.SERIAL_SEND_INTERVAL:
                return self.connected

        packet = self.format_packet(pan, tilt, laser, buzzer_code)
        self._last_pan = max(0, min(180, int(pan)))
        self._last_tilt = max(0, min(180, int(tilt)))

        if self.simulation_mode:
            # Simülasyonda terminali boğmamak için periyodik veya durum değişince yaz
            if force or state_changed or (now - self._last_sim_log_time) >= config.SIM_LOG_INTERVAL_SEC:
                laser_txt = "ACIK" if laser else "KAPALI"
                buzzer_txt = BUZZER_LABELS.get(buzzer_code, str(buzzer_code))
                print(
                    f"[SIM] PAN={self._last_pan:3d}° | TILT={self._last_tilt:3d}° | "
                    f"LAZER={laser_txt:6s} | BUZZER={buzzer_txt:9s} | PAKET='{packet.strip()}'"
                )
                self._last_sim_log_time = now
            self._last_send_time = now
            self._last_laser_sent = laser
            self._last_buzzer_sent = buzzer_code
            return True

        if not self.connected or self._ser is None or not self._ser.is_open:
            self.connected = False
            return False

        try:
            self._ser.write(packet.encode("ascii"))
            self._last_send_time = now
            self._last_laser_sent = laser
            self._last_buzzer_sent = buzzer_code
            return True
        except Exception as exc:
            print(f"[HATA] Seri haberleşme koptu! Lazer güvenlik gereği kapatılıyor: {exc}")
            self.connected = False
            return False

    def safe_shutdown(self) -> None:
        """
        Program kapanırken (try/finally içinden) lazeri ve buzzer'ı güvenli şekilde
        kapatır ve seri portu serbest bırakır.
        """
        if self.simulation_mode:
            print(
                f"[SIM] GÜVENLİ KAPATMA -> PAN={self._last_pan}°, "
                f"TILT={self._last_tilt}°, LAZER=KAPALI, BUZZER=SESSIZ"
            )
            self.connected = False
            return

        if self._ser is not None and self._ser.is_open:
            try:
                # Lazer ve buzzer kapatma paketini garanti olması için 3 kez gönder
                off_packet = self.format_packet(
                    self._last_pan, self._last_tilt, laser=False, buzzer_code=config.BUZZER_OFF
                ).encode("ascii")
                for _ in range(3):
                    self._ser.write(off_packet)
                    self._ser.flush()
                    time.sleep(0.03)
                print("[BILGI] Lazer ve buzzer kapatıldı, seri port kapatılıyor.")
            except Exception as exc:
                print(f"[UYARI] Kapatma komutu gönderilirken hata (Arduino watchdog kapatacak): {exc}")
            finally:
                try:
                    self._ser.close()
                except Exception:
                    pass
        self.connected = False
