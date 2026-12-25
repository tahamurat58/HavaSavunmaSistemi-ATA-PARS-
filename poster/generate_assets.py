# =============================================================================
# ATA-PARS Poster Yüksek Çözünürlüklü (300 DPI) Görsel & Grafik Üretici
# =============================================================================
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
    """Şekil 1: Sistem blok diyagramı (örnek poster stili, 300 DPI)."""
    fig, ax = plt.subplots(figsize=(10.5, 1.28), dpi=300)
    ax.set_xlim(0, 10.5)
    ax.set_ylim(0, 1.28)
    ax.axis("off")

    blocks = [
        (0.08, 1.48, "ESP32-CAM", "OV2640, 640×480\n160 MHz / 11 dBm", C_BLUE_FILL, C_BLUE_EDGE, "-"),
        (1.86, 1.24, "Wi-Fi", "MJPEG akışı\n~18 FPS", C_GRAY_FILL, C_GRAY_EDGE, "--"),
        (3.40, 1.52, "Ön İşleme", "Python + OpenCV\nYön, ayna, HUD", C_AMBER_FILL, C_AMBER_EDGE, "-"),
        (5.22, 1.56, "El & Avuç Tespiti", "MediaPipe 21-Nokta\nAçık el, (cx, cy)", C_AMBER_FILL, C_AMBER_EDGE, "-"),
        (7.08, 1.54, "Adım-ve-Bekle", "360° hız, fren\nMobil + ntfy uyarı", C_AMBER_FILL, C_AMBER_EDGE, "-"),
        (8.92, 1.50, "Arduino Uno", "2×MG996R (D9/D10)\nLazer D7, Buzzer D8", C_BLUE_FILL, C_BLUE_EDGE, "-"),
    ]

    y0, bh = 0.34, 0.80
    for (x, w, title, sub, fill, edge, ls) in blocks:
        box = patches.FancyBboxPatch(
            (x, y0), w, bh,
            boxstyle="round,pad=0.03,rounding_size=0.07",
            facecolor=fill, edgecolor=edge, linewidth=1.35, linestyle=ls,
        )
        ax.add_patch(box)
        ax.text(x + w / 2, y0 + bh * 0.72, title, ha="center", va="center",
                fontsize=9.3, fontweight="bold", color=C_TEXT)
        ax.text(x + w / 2, y0 + bh * 0.27, sub, ha="center", va="center",
                fontsize=7.5, color="#2D3748", linespacing=1.18)

    for i in range(len(blocks) - 1):
        x_start = blocks[i][0] + blocks[i][1] + 0.04
        x_end = blocks[i + 1][0] - 0.04
        y_mid = y0 + bh / 2
        ax.annotate(
            "", xy=(x_end, y_mid), xytext=(x_start, y_mid),
            arrowprops=dict(arrowstyle="-|>,head_length=0.45,head_width=0.24", color="#2D3748", lw=1.3),
        )

    ax.text(8.77, y0 + bh + 0.04, "USB", ha="center", va="bottom", fontsize=7.0, color="#4A5568", style="italic")

    leg_y = 0.05
    legend_items = [
        (5.95, C_BLUE_FILL, C_BLUE_EDGE, "-", "Kule donanımı üzerinde"),
        (7.72, C_AMBER_FILL, C_AMBER_EDGE, "-", "Bilgisayarda"),
        (8.98, C_GRAY_FILL, C_GRAY_EDGE, "--", "Kablosuz bağlantı"),
    ]
    for lx, lf, le, lls, ltxt in legend_items:
        r = patches.Rectangle((lx, leg_y), 0.22, 0.14, facecolor=lf, edgecolor=le, lw=1.1, ls=lls)
        ax.add_patch(r)
        ax.text(lx + 0.28, leg_y + 0.07, ltxt, ha="left", va="center", fontsize=8.0, color="#2D3748")

    fig.tight_layout(pad=0.03)
    fig.savefig(out_path, dpi=300, facecolor="white")
    plt.close(fig)


def build_prototype_figure(out_path: Path, source_img: Path) -> None:
    """Şekil 2: ATA-PARS 3B prototip tasarımı ve eksen şeması (300 DPI)."""
    fig, ax = plt.subplots(figsize=(3.85, 2.50), dpi=300)
    fig.patch.set_facecolor("white")

    img = Image.open(source_img).convert("RGB")
    w_img, h_img = img.size
    crop_box = (int(w_img * 0.12), int(h_img * 0.01), int(w_img * 0.88), int(h_img * 0.98))
    cropped = img.crop(crop_box)
    cw, ch = cropped.size
    # Etiketlerin kuleyi örtmemesi için sol/sağ temiz beyaz kenar boşluğu
    pad_l, pad_r, pad_t = int(cw * 0.24), int(cw * 0.34), int(ch * 0.05)
    canvas = Image.new("RGB", (cw + pad_l + pad_r, ch + pad_t), (255, 255, 255))
    canvas.paste(cropped, (pad_l, pad_t))
    ax.imshow(canvas)
    ax.axis("off")

    bbox_style = dict(boxstyle="round,pad=0.25", fc="white", ec=C_BLUE_DARK, lw=1.1, alpha=0.96)
    bbox_red = dict(boxstyle="round,pad=0.25", fc="#FFF5F5", ec=C_RED_TARGET, lw=1.1, alpha=0.96)

    # Üst 360° TILT servo etiketi (sağ üst boşlukta, kuleyi örtmez)
    ax.annotate(
        "Üst Eksen (TILT)\nMG996R 360° (D9)",
        xy=(pad_l + cw * 0.62, pad_t + ch * 0.14),
        xytext=(pad_l + cw * 1.07, pad_t + ch * 0.12),
        fontsize=7.2, fontweight="bold", color=C_TEXT, ha="center", va="center", bbox=bbox_style,
        arrowprops=dict(arrowstyle="-|>", color=C_BLUE_DARK, lw=1.2),
    )
    # Kamera + Lazer namlu etiketi (sağ orta boşlukta)
    ax.annotate(
        "ESP32-CAM +\n5 V Lazer (D7)",
        xy=(pad_l + cw * 0.68, pad_t + ch * 0.36),
        xytext=(pad_l + cw * 1.08, pad_t + ch * 0.48),
        fontsize=7.2, fontweight="bold", color=C_RED_TARGET, ha="center", va="center", bbox=bbox_red,
        arrowprops=dict(arrowstyle="-|>", color=C_RED_TARGET, lw=1.2),
    )
    # Alt 360° PAN servo etiketi (sol alt boşlukta)
    ax.annotate(
        "Alt Eksen (PAN)\nMG996R 360° (D10)",
        xy=(pad_l + cw * 0.34, pad_t + ch * 0.68),
        xytext=(pad_l * 0.56, pad_t + ch * 0.84),
        fontsize=7.2, fontweight="bold", color=C_TEXT, ha="center", va="center", bbox=bbox_style,
        arrowprops=dict(arrowstyle="-|>", color=C_BLUE_DARK, lw=1.2),
    )

    fig.tight_layout(pad=0.04)
    fig.savefig(out_path, dpi=300, facecolor="white")
    plt.close(fig)


def build_performance_chart(out_path: Path) -> None:
    """Şekil 3: Denetim yöntemine göre ortalama merkez sapması (px) grafiği (300 DPI)."""
    fig, ax = plt.subplots(figsize=(3.55, 1.85), dpi=300)
    fig.patch.set_facecolor("white")

    labels = ["Sürekli Hız\n(Gecikmeli)", "Sabit Darbe", "Adım-ve-Bekle\n(Önerilen)"]
    values = [46.2, 23.8, 13.5]
    colors = ["#94B8D7", "#4A93C9", C_BLUE_DARK]

    y_pos = [2, 1, 0]
    bars = ax.barh(y_pos, values, height=0.52, color=colors, edgecolor="#1E3A5F", linewidth=0.7)

    # Hedef çizgisi (20 px)
    ax.set_ylim(-0.55, 2.75)
    ax.axvline(20.0, color=C_RED_TARGET, linestyle="--", linewidth=1.3)
    ax.text(21.2, 2.66, "Hedef: 20 px", color=C_RED_TARGET, fontsize=8.8, fontweight="bold", va="top")

    # Değer etiketleri (virgüllü Türkçe ondalık!)
    for bar, val in zip(bars, values):
        txt = f"{val:.1f}".replace(".", ",")
        ax.text(
            val + 1.1, bar.get_y() + bar.get_height() / 2,
            txt, va="center", ha="left", fontsize=9.0, fontweight="bold", color=C_TEXT
        )

    ax.set_yticks(y_pos)
    ax.set_yticklabels(labels, fontsize=8.8, color=C_TEXT)
    ax.set_xlim(0, 56)
    ax.set_xlabel("Ortalama merkez sapması (px)", fontsize=9.2, fontweight="bold", color=C_TEXT)
    ax.tick_params(axis="x", labelsize=8.5, colors=C_TEXT)
    ax.grid(axis="x", linestyle=":", alpha=0.5, color="#94A3B8")
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#475569")
    ax.spines["bottom"].set_color("#475569")

    fig.tight_layout(pad=0.25)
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
        default="https://github.com/kullanici/ATA-PARS",
        help="QR kodun yönlendireceği proje/video bağlantısı",
    )
    parser.add_argument(
        "--proto-img",
        type=str,
        default=str(ASSETS_DIR / "ata_pars_cad.png"),
        help="Prototip fotoğrafı veya 3B CAD görseli yolu",
    )
    args = parser.parse_args()

    proto_src = Path(args.proto_img)
    if not proto_src.exists():
        # Daha önce yüklenen ATA-PARS CAD görselini kopyala
        fallback_cad = Path(
            r"C:\Users\taha\.gemini\antigravity\brain\104c8c6c-83d2-4adb-96c5-5f1da518244f\.user_uploaded\media_1797886641452_edee1040.png"
        )
        if fallback_cad.exists():
            shutil.copy2(fallback_cad, proto_src)
        else:
            raise FileNotFoundError(f"Prototip görseli bulunamadı: {proto_src}")

    build_block_diagram(ASSETS_DIR / "sekil1_blok_diyagrami.png")
    build_prototype_figure(ASSETS_DIR / "sekil2_prototip.png", proto_src)
    build_performance_chart(ASSETS_DIR / "sekil3_grafik.png")
    build_qr_code(ASSETS_DIR / "qr_kod.png", args.qr_url)
    print("[OK] Tum 300 DPI poster gorselleri uretildi ->", ASSETS_DIR)


if __name__ == "__main__":
    main()
