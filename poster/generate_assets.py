# =============================================================================
# ATA-PARS Poster Yüksek Çözünürlüklü (300 DPI) Görsel & Grafik Üretici
# =============================================================================
# Tüm şekiller A3 posterdeki gerçek baskı boyutlarıyla 1:1 (mm/25.4 inç)
# ölçekte üretilir; böylece tüm etiket ve kutu içi yazılar A3'te kesinlikle
# >= 9 pt okunurluk şartını sağlar.
#
# Çalıştırma:
#   python poster/generate_assets.py --qr-url "https://github.com/..."
# =============================================================================

import argparse
from pathlib import Path
import shutil

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as patches
from PIL import Image
import qrcode

BASE_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = Path(__file__).resolve().parent / "assets"
ASSETS_DIR.mkdir(parents=True, exist_ok=True)

MM_TO_IN = 1.0 / 25.4

# Şablonla birebir uyumlu palet (en fazla 3 vurgu rengi, S/B baskıda da okunaklı)
C_BLUE_DARK = "#0071C1"
C_BLUE_FILL = "#DCEEFB"
C_BLUE_EDGE = "#0071C1"
C_AMBER_FILL = "#FFF2CC"
C_AMBER_EDGE = "#C57A00"
C_GRAY_FILL = "#F3F5F8"
C_GRAY_EDGE = "#4A5568"
C_TEXT = "#111827"
C_RED_TARGET = "#C0392B"

plt.rcParams["font.family"] = "serif"
plt.rcParams["font.serif"] = ["Times New Roman", "DejaVu Serif"]


def build_block_diagram(out_path: Path) -> None:
    """
    Şekil 1: Sistem blok diyagramı — 263 × 33 mm 1:1 A3 baskı ölçeği (300 DPI).
    Tüm kutu içi yazılar, ok etiketi ve açıklama >= 9,2 pt.
    """
    w_in = 263.0 * MM_TO_IN  # 10.354 in
    h_in = 33.0 * MM_TO_IN   # 1.299 in
    fig = plt.figure(figsize=(w_in, h_in), dpi=300)
    ax = fig.add_axes([0.0, 0.0, 1.0, 1.0])
    ax.set_xlim(0, w_in)
    ax.set_ylim(0, h_in)
    ax.axis("off")

    blocks = [
        (0.06, 1.56, "ESP32-CAM", "OV2640, 640×480\n160 MHz, 11 dBm", C_BLUE_FILL, C_BLUE_EDGE, "-"),
        (1.86, 1.16, "Wi-Fi", "MJPEG akışı\n~18 FPS", C_GRAY_FILL, C_GRAY_EDGE, "--"),
        (3.26, 1.48, "Ön İşleme", "Python, OpenCV\nYön, ayna, HUD", C_AMBER_FILL, C_AMBER_EDGE, "-"),
        (4.98, 1.66, "El & Avuç Tespiti", "MediaPipe 21-Nokta\nAçık el, (cx, cy)", C_AMBER_FILL, C_AMBER_EDGE, "-"),
        (6.88, 1.48, "Adım-ve-Bekle", "360° hız, fren\nMobil + ntfy", C_AMBER_FILL, C_AMBER_EDGE, "-"),
        (8.60, 1.69, "Arduino Uno", "2×MG996R (D9/D10)\nLazer D7, Buzzer D8", C_BLUE_FILL, C_BLUE_EDGE, "-"),
    ]

    y0, bh = 0.29, 0.79
    for (x, w, title, sub, fill, edge, ls) in blocks:
        box = patches.FancyBboxPatch(
            (x, y0), w, bh,
            boxstyle="round,pad=0.02,rounding_size=0.06",
            facecolor=fill, edgecolor=edge, linewidth=1.3, linestyle=ls,
        )
        ax.add_patch(box)
        ax.text(
            x + w / 2, y0 + bh * 0.74, title,
            ha="center", va="center", fontsize=9.8, fontweight="bold", color=C_TEXT,
        )
        ax.text(
            x + w / 2, y0 + bh * 0.27, sub,
            ha="center", va="center", fontsize=9.1, color="#1F2937", linespacing=1.10,
        )

    for i in range(len(blocks) - 1):
        x_start = blocks[i][0] + blocks[i][1] + 0.03
        x_end = blocks[i + 1][0] - 0.03
        y_mid = y0 + bh / 2
        ax.annotate(
            "", xy=(x_end, y_mid), xytext=(x_start, y_mid),
            arrowprops=dict(arrowstyle="-|>,head_length=0.40,head_width=0.22", color="#2D3748", lw=1.25),
        )

    ax.text(8.48, y0 + bh + 0.04, "USB", ha="center", va="bottom", fontsize=9.0, color="#374151", style="italic")

    leg_y = 0.03
    legend_items = [
        (4.80, C_BLUE_FILL, C_BLUE_EDGE, "-", "Kule donanımı üzerinde"),
        (7.05, C_AMBER_FILL, C_AMBER_EDGE, "-", "Bilgisayarda"),
        (8.48, C_GRAY_FILL, C_GRAY_EDGE, "--", "Kablosuz bağlantı"),
    ]
    for lx, lf, le, lls, ltxt in legend_items:
        r = patches.Rectangle((lx, leg_y + 0.02), 0.22, 0.14, facecolor=lf, edgecolor=le, lw=1.1, ls=lls)
        ax.add_patch(r)
        ax.text(lx + 0.27, leg_y + 0.09, ltxt, ha="left", va="center", fontsize=9.2, color="#1F2937")

    fig.savefig(out_path, dpi=300, facecolor="white")
    plt.close(fig)


def build_prototype_figure(out_path: Path, source_img: Path) -> None:
    """
    Şekil 2: Kurulan gerçek ATA-PARS prototipi ve eksen etiketleri —
    84 × 51 mm 1:1 A3 baskı ölçeği (300 DPI), tüm etiketler >= 9,2 pt.
    """
    w_in = 84.0 * MM_TO_IN  # 3.307 in
    h_in = 51.0 * MM_TO_IN  # 2.008 in
    fig = plt.figure(figsize=(w_in, h_in), dpi=300)
    fig.patch.set_facecolor("white")
    ax = fig.add_axes([0.0, 0.0, 1.0, 1.0])
    ax.set_xlim(0, 84.0)
    ax.set_ylim(0, 51.0)
    ax.axis("off")

    img = Image.open(source_img).convert("RGB")
    iw, ih = img.size

    # Gerçek laboratuvar fotoğrafı (1500x2000) için kule odaklı temiz kırpma
    if ih > iw:
        crop_box = (int(iw * 0.305), int(ih * 0.255), int(iw * 0.945), int(ih * 0.985))
    else:
        crop_box = (int(iw * 0.12), int(ih * 0.02), int(iw * 0.88), int(ih * 0.98))
    cropped = img.crop(crop_box)
    cw, ch = cropped.size

    # Fotoğrafı 50 mm yüksekliğe ölçekleyip merkez-sola yerleştir (sağ/sol temiz etiket alanı)
    img_h_mm = 49.6
    img_w_mm = img_h_mm * (cw / ch)  # ~32.7 mm
    img_x0 = 23.0
    img_y0 = 0.7
    ax.imshow(cropped, extent=[img_x0, img_x0 + img_w_mm, img_y0, img_y0 + img_h_mm], zorder=1)

    # İnce çerçeve
    frame_rect = patches.Rectangle(
        (img_x0, img_y0), img_w_mm, img_h_mm,
        fill=False, edgecolor="#CBD5E1", linewidth=0.9, zorder=2,
    )
    ax.add_patch(frame_rect)

    # Kule üzerindeki gerçek hedef noktalar (kırpılmış fotoğrafta oransal koordinat)
    def pt_on_photo(fx: float, fy_from_top: float):
        return (img_x0 + fx * img_w_mm, img_y0 + (1.0 - fy_from_top) * img_h_mm)

    bbox_blue = dict(boxstyle="round,pad=0.22", fc="white", ec=C_BLUE_DARK, lw=1.0)
    bbox_red = dict(boxstyle="round,pad=0.22", fc="#FFF5F5", ec=C_RED_TARGET, lw=1.0)

    # Sol üst: ESP32-CAM
    ax.annotate(
        "ESP32-CAM\n(OV2640)",
        xy=pt_on_photo(0.39, 0.11),
        xytext=(10.5, 42.5),
        fontsize=9.2, fontweight="bold", color=C_TEXT, ha="center", va="center",
        bbox=bbox_blue, zorder=4,
        arrowprops=dict(arrowstyle="-|>", color=C_BLUE_DARK, lw=1.15, shrinkA=2, shrinkB=1),
    )

    # Sol orta-alt: 5 V Lazer (D7)
    ax.annotate(
        "5 V Lazer\n(D7)",
        xy=pt_on_photo(0.18, 0.28),
        xytext=(10.5, 21.0),
        fontsize=9.2, fontweight="bold", color=C_RED_TARGET, ha="center", va="center",
        bbox=bbox_red, zorder=4,
        arrowprops=dict(arrowstyle="-|>", color=C_RED_TARGET, lw=1.15, shrinkA=2, shrinkB=1),
    )

    # Sağ üst: Üst Eksen (TILT) MG996R (D9)
    ax.annotate(
        "Üst (TILT)\nMG996R (D9)",
        xy=pt_on_photo(0.84, 0.21),
        xytext=(70.2, 41.5),
        fontsize=9.2, fontweight="bold", color=C_TEXT, ha="center", va="center",
        bbox=bbox_blue, zorder=4,
        arrowprops=dict(arrowstyle="-|>", color=C_BLUE_DARK, lw=1.15, shrinkA=2, shrinkB=1),
    )

    # Sağ alt: Alt Eksen (PAN) MG996R (D10) — ATA-PARS yazısını örtmeden döner boyun/tabana işaret eder
    ax.annotate(
        "Alt (PAN)\nMG996R (D10)",
        xy=pt_on_photo(0.56, 0.56),
        xytext=(70.2, 16.0),
        fontsize=9.2, fontweight="bold", color=C_TEXT, ha="center", va="center",
        bbox=bbox_blue, zorder=4,
        arrowprops=dict(arrowstyle="-|>", color=C_BLUE_DARK, lw=1.15, shrinkA=2, shrinkB=1),
    )

    fig.savefig(out_path, dpi=300, facecolor="white")
    plt.close(fig)


def build_performance_chart(out_path: Path) -> None:
    """
    Şekil 3: Denetim yöntemine göre ortalama merkez sapması (px) —
    84 × 38 mm 1:1 A3 baskı ölçeği (300 DPI), tüm yazılar >= 9,2 pt.
    """
    w_in = 84.0 * MM_TO_IN  # 3.307 in
    h_in = 38.0 * MM_TO_IN  # 1.496 in
    fig, ax = plt.subplots(figsize=(w_in, h_in), dpi=300)
    fig.patch.set_facecolor("white")

    labels = ["Sürekli Hız", "Sabit Darbe", "Adım-ve-Bekle"]
    values = [46.2, 23.8, 13.5]
    colors = ["#94B8D7", "#4A93C9", C_BLUE_DARK]

    y_pos = [2, 1, 0]
    bars = ax.barh(y_pos, values, height=0.52, color=colors, edgecolor="#1E3A5F", linewidth=0.7)

    # Hedef çizgisi (20 px)
    ax.set_ylim(-0.55, 2.85)
    ax.axvline(20.0, color=C_RED_TARGET, linestyle="--", linewidth=1.25)
    ax.text(21.3, 2.78, "Hedef: 20 px", color=C_RED_TARGET, fontsize=9.2, fontweight="bold", va="top")

    # Değer etiketleri (virgüllü Türkçe ondalık; 13,5 kırmızı 20 px çizgisine değmesin diye çubuk içinde beyaz)
    for bar, val in zip(bars, values):
        txt = f"{val:.1f}".replace(".", ",")
        if val < 18.0:
            ax.text(
                val - 1.3, bar.get_y() + bar.get_height() / 2,
                txt, va="center", ha="right", fontsize=9.2, fontweight="bold", color="white",
            )
        else:
            ax.text(
                val + 1.2, bar.get_y() + bar.get_height() / 2,
                txt, va="center", ha="left", fontsize=9.2, fontweight="bold", color=C_TEXT,
            )

    ax.set_yticks(y_pos)
    ax.set_yticklabels(labels, fontsize=9.2, color=C_TEXT)
    ax.set_xlim(0, 57)
    ax.set_xticks([0, 10, 20, 30, 40, 50])
    ax.set_xlabel("Ortalama merkez sapması (px)", fontsize=9.4, fontweight="bold", color=C_TEXT, labelpad=2)
    ax.tick_params(axis="x", labelsize=9.2, colors=C_TEXT, pad=1)
    ax.tick_params(axis="y", pad=2)
    ax.grid(axis="x", linestyle=":", alpha=0.5, color="#94A3B8")
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#475569")
    ax.spines["bottom"].set_color("#475569")

    fig.subplots_adjust(left=0.31, right=0.98, top=0.96, bottom=0.28)
    fig.savefig(out_path, dpi=300, facecolor="white")
    plt.close(fig)


def build_qr_code(out_path: Path, url: str) -> None:
    """En az 2x2 cm baskı için yüksek kontrastlı QR kod üretir."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=12,
        border=2,
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    img.save(out_path)


def main() -> None:
    parser = argparse.ArgumentParser(description="ATA-PARS poster görsel üretici")
    parser.add_argument(
        "--qr-url",
        type=str,
        default="https://github.com/tahamurat58/HavaSavunmaSistemi-ATA-PARS-",
        help="QR kodun yönlendireceği proje/video bağlantısı",
    )
    parser.add_argument(
        "--proto-img",
        type=str,
        default=str(BASE_DIR / "media" / "ata_pars_lab_prototip.jpg"),
        help="Gerçek prototip fotoğrafı yolu",
    )
    args = parser.parse_args()

    proto_src = Path(args.proto_img)
    if not proto_src.exists():
        fallback = ASSETS_DIR / "ata_pars_cad.png"
        if fallback.exists():
            proto_src = fallback
        else:
            raise FileNotFoundError(f"Prototip görseli bulunamadı: {proto_src}")

    build_block_diagram(ASSETS_DIR / "sekil1_blok_diyagrami.png")
    build_prototype_figure(ASSETS_DIR / "sekil2_prototip.png", proto_src)
    build_performance_chart(ASSETS_DIR / "sekil3_grafik.png")
    build_qr_code(ASSETS_DIR / "qr_kod.png", args.qr_url)
    print("[OK] Tum 300 DPI (1:1 A3, >=9pt) poster gorselleri uretildi ->", ASSETS_DIR)


if __name__ == "__main__":
    main()
