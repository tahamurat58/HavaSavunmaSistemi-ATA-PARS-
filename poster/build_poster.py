# =============================================================================
# ATA-PARS A3 Dikey Robotik Dersi Proje Posteri Oluşturucu (.pptx + .html + .pdf)
# (poster/build_poster.py)
# =============================================================================
# Kayseri Üniversitesi Bilgisayar Mühendisliği Bölümü "Robotik Dersi Proje
# Posteri Hazırlama Kılavuzu" kurallarına %100 uygun olarak:
#   1) Düzenlenebilir PowerPoint dosyası  : poster/G01_ATAPARS_Poster.pptx
#   2) Düzenlenebilir HTML kaynağı        : poster/G01_ATAPARS_Poster.html
#   3) Baskıya hazır A3 (297×420 mm) PDF  : poster/G01_ATAPARS_Poster.pdf
#
# Kendi bilgilerinizi (grup no, isimler, QR linki) güncelleyip yeniden üretmek için:
#   python poster/build_poster.py --grup G05 --yurutucu "Taha SOYAD" --arastirmacilar "Ad SOYAD, Ad SOYAD" --qr-url "https://..."
# =============================================================================

import argparse
from pathlib import Path
import subprocess
from typing import List, Tuple

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Mm, Pt

POSTER_DIR = Path(__file__).resolve().parent
ASSETS_DIR = POSTER_DIR / "assets"

# Şablon Renkleri (örnek posterden ölçülen birebir RGB)
BG_BLUE = RGBColor(0, 113, 193)       # #0071C1
WHITE = RGBColor(255, 255, 255)
TEXT_DARK = RGBColor(17, 24, 39)      # #111827
TEXT_MUTED = RGBColor(55, 65, 81)     # #374151
TBL_HDR_BG = RGBColor(220, 238, 251)  # #DCEEFB
TBL_ALT_BG = RGBColor(246, 250, 254)  # #F6FAFE
TBL_BORDER = "B8CFE2"

FONT_NAME = "Times New Roman"


# -----------------------------------------------------------------------------
# POSTER METİN İÇERİĞİ (KILAVUZ KURALLARINA %100 UYGUN — EDİLGEN, 93 KELİME ÖZET)
# -----------------------------------------------------------------------------
TITLE_LINE_1 = "ESP32-CAM TABANLI,"
TITLE_LINE_2 = "OTONOM HEDEF TAKİP VE UYARI KULESİ (ATA-PARS)"
ADVISOR = "Dr. Öğr. Üyesi Melih ERŞEN"
DEPARTMENT = "BİLGİSAYAR MÜHENDİSLİĞİ BÖLÜMÜ"
COURSE_SUB = "Robotik Dersi Dönem Projesi · 2026–2027 Güz Yarıyılı"

ABSTRACT_TEXT = (
    "Bu projede açık el hareketini düşman hedef kabul eden iki eksenli (pan-tilt) "
    "otonom bir takip ve uyarı kulesi geliştirilmiştir. ESP32-CAM modülünden kablosuz "
    "(Wi-Fi) aktarılan görüntüler bilgisayarda Python, OpenCV ve MediaPipe ile işlenerek "
    "21 el eklem noktasından avuç içi merkezi belirlenmiştir. Sürekli dönen çift MG996R "
    "360° servo, gecikmeye dayanıklı adım-ve-bekle kapalı döngü denetimiyle hedefi kamera "
    "merkezine hizalamaktadır. Sistem ayrıca 5 V lazer işaretleme, çok tonlu pasif buzzer "
    "ve anlık telefon bildirimi sunmaktadır. Yapılan 20 test denemesinin 19’unda hedef "
    "±20 piksel içine ortalama 13,5 piksel sapmayla kilitlenmiştir."
)
KEYWORDS = "görsel servo kontrolü, kapalı döngü denetim, avuç içi tespiti, pan-tilt mekanizması, mobil telemetri"

PURPOSE_TEXT = (
    "Bu projenin amacı, kablosuz kamera görüntüsünden açık el hedefini algılayarak "
    "iki eksenli kuleyi hedef merkezine hizalayan, lazer ve sesli uyarı destekli "
    "uzaktan kontrollü bir takip sistemi geliştirmektir."
)
GOALS: List[str] = [
    "Açık el avuç içi merkezinin kamera merkezine en fazla ±20 px sapmayla kilitlenmesi,",
    "Açık el ile kapalı yumruk ayrımının en az %95 doğrulukla yapılması,",
    "Görüntü işleme ve kablosuz akış döngüsünün en az 12 Hz hızda çalışması,",
    "İletişim kesintisinde 250 ms içinde servolar, lazer ve buzzer’ın güvenli durması.",
]
SUCCESS_CRITERION = "20 hedef kilitleme denemesinin en az 18’inde kulenin 3 s içinde hedef merkezine salınımsız oturması."

ORIGINALITY_ITEMS: List[Tuple[str, str]] = [
    (
        "Gecikmeye dayanıklı 360° denetim: ",
        "Açı geri beslemesiz sürekli dönen servolarda Wi-Fi gecikmesinden doğan salınım, adım-ve-bekle darbeleri ve 180 ms frenle giderilmiştir.",
    ),
    (
        "Hibrit otonom ve manuel komuta: ",
        "Tek arayüzden klavye/telefon yönlendirmesi ile otonom avuç içi takibi arasında anlık geçiş ve ters yön koruması sağlanmıştır.",
    ),
    (
        "Dağıtık gömülü mimari: ",
        "Görüntü alma ESP32-CAM’de, yapay zekâ işleme bilgisayarda, gerçek zamanlı sürüş Arduino Uno’da ayrıştırılarak maliyet düşürülmüştür.",
    ),
    (
        "Anlık mobil izleme ve bildirim: ",
        "Yerel web uygulaması ve bildirim kanalı ile telefondan canlı izleme, yönlendirme ve düşman uyarısı birleştirilmiştir.",
    ),
]

METHOD_STEPS: List[Tuple[str, str]] = [
    (
        "1. Görüntü aktarımı: ",
        "ESP32-CAM, 160 MHz ve 11 dBm güçle 640×480 MJPEG akışını Wi-Fi ile bilgisayara aktarır.",
    ),
    (
        "2. Avuç içi tespiti: ",
        "MediaPipe ile 21 eklem bulunur; bilek (0) ve parmak köklerinden (5, 9, 13, 17) avuç merkezi (cx, cy) hesaplanır.",
    ),
    (
        "3. Görsel hata: ",
        "Merkez sapmaları ex = cx − W/2 ve ey = cy − H/2 olarak bulunur; ≥ 4 parmak açıksa takip başlar.",
    ),
    (
        "4. Görsel servo kontrolü: ",
        "Kapalı döngü denetimde hata bölgesine göre 42–88 ms hız darbesi ve 95–115 ms fren uygulanır; ±20 px içinde detach() yapılır.",
    ),
    (
        "5. Kararlılık ve güvenlik: ",
        "Yön değişiminde 180 ms fren, 3 adımlı ters yön koruması ve Arduino’da 250 ms watchdog çalışır.",
    ),
    (
        "6. Uyarı ve mobil erişim: ",
        "Tespitte 880–1175 Hz, kilitte 1568–1760 Hz, lazerde 2400 Hz buzzer tonu üretilir ve telefona bildirim gider.",
    ),
]

HARDWARE_ROWS: List[Tuple[str, str]] = [
    ("Kamera", "ESP32-CAM (OV2640)"),
    ("Denetleyici", "Arduino Uno (ATmega328P)"),
    ("Eyleyiciler", "2 × MG996R 360° (D9, D10)"),
    ("İşaret / Ses", "KY-008 lazer (D7), buzzer (D8)"),
    ("Güç", "12 V adaptör + 5,1 V regülatör"),
    ("Yazılım", "Python 3.12, OpenCV, MediaPipe"),
]

EXPERIMENT_INTRO = (
    "Oda ışığında, 1,0–1,5 m mesafede her yöntem için 20 kilitleme (n = 20) ve 40 el ayrımı "
    "yapılmıştır. Göz güvenliği için ≤ 5 mW lazer yalnızca göz hizasının altında, el üzerine "
    "ve kilit izniyle çalıştırılmıştır."
)

RESULTS_ROWS: List[Tuple[str, str, str]] = [
    ("Ort. merkez sapması", "≤ 20 px", "13,5 px"),
    ("Açık/kapalı el ayrımı", "≥ %95", "%97,5"),
    ("Görüntü akış hızı", "≥ 12 Hz", "18 Hz"),
    ("Watchdog durma süresi", "≤ 250 ms", "240 ms"),
    ("Kilitleme başarısı", "≥ 18/20", "19/20"),
]

OUTCOMES_ITEMS: List[Tuple[str, str]] = [
    ("Çıktılar: ", "Çalışan iki eksenli ATA-PARS prototipi, birleşik masaüstü/mobil komuta yazılımı ve açık kaynak kod deposu."),
    ("Yararlanıcılar: ", "Eğitim amaçlı robotik laboratuvarları, otonom gözetleme ve görsel servo kontrolü ders uygulamaları."),
    ("Kazanımlar: ", "Görsel servo kontrolü, gecikmeli kapalı döngü denetim, gömülü seri haberleşme ve mobil arayüz geliştirme."),
    (
        "Geliştirme: ",
        "İlerleyen aşamada YOLO tabanlı sarı/yeşil dost-düşman balon ayırt etme modülünün sahada eğitilmesi, enkoder ile mutlak açı geri beslemesi eklenmesi ve sabit IP/otonom güç yapısına geçilmesi planlanmaktadır.",
    ),
]

REFERENCES: List[str] = [
    "1. Corke, P. (2017). Robotics, Vision and Control (2. bs.). Springer.",
    "2. Lugaresi, C. vd. (2019). MediaPipe: A framework for building perception pipelines. arXiv:1906.08172.",
    "3. Bradski, G. (2000). The OpenCV Library. Dr. Dobb's Journal, 25(11), 120–125.",
    "4. Espressif Systems. (2024). ESP32 Teknik Belgeleri. https://docs.espressif.com/projects/esp-idf/en/latest/esp32/",
]
QR_NOTE = "Proje kaynak kodları, fotoğraflar ve canlı test videoları için QR kodu okutunuz."


# -----------------------------------------------------------------------------
# PPTX YARDIMCI FONKSİYONLARI
# -----------------------------------------------------------------------------
def _set_cell_border(cell, color_hex: str = TBL_BORDER, width_emu: str = "6350") -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    for edge in ("lnL", "lnR", "lnT", "lnB"):
        for existing in tcPr.findall(qn(f"a:{edge}")):
            tcPr.remove(existing)
        ln = OxmlElement(f"a:{edge}")
        ln.set("w", width_emu)
        ln.set("cap", "flat")
        ln.set("cmpd", "sng")
        ln.set("algn", "ctr")
        solidFill = OxmlElement("a:solidFill")
        srgbClr = OxmlElement("a:srgbClr")
        srgbClr.set("val", color_hex)
        solidFill.append(srgbClr)
        ln.append(solidFill)
        tcPr.append(ln)


def _add_card(slide, x_mm: float, y_mm: float, w_mm: float, h_mm: float):
    shape = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, Mm(x_mm), Mm(y_mm), Mm(w_mm), Mm(h_mm)
    )
    shape.adjustments[0] = 0.035
    shape.fill.solid()
    shape.fill.fore_color.rgb = WHITE
    shape.line.fill.background()
    shape.shadow.inherit = False
    return shape


def _add_textbox(slide, x_mm: float, y_mm: float, w_mm: float, h_mm: float):
    tb = slide.shapes.add_textbox(Mm(x_mm), Mm(y_mm), Mm(w_mm), Mm(h_mm))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = Mm(0.5)
    tf.margin_right = Mm(0.5)
    tf.margin_top = Mm(0.5)
    tf.margin_bottom = Mm(0.5)
    return tf


def _add_run(p, text: str, size_pt: float, bold: bool = False, underline: bool = False,
             italic: bool = False, color: RGBColor = TEXT_DARK):
    r = p.add_run()
    r.text = text
    r.font.name = FONT_NAME
    r.font.size = Pt(size_pt)
    r.font.bold = bold
    r.font.underline = underline
    r.font.italic = italic
    r.font.color.rgb = color
    return r


def _add_section_heading(tf, title: str):
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.LEFT
    p.space_after = Pt(3.5)
    _add_run(p, title, 12.0, bold=True, underline=True)
    return p


def _style_table(table, col_widths_mm: List[float], headers: List[str], rows: List[Tuple[str, ...]],
                 align_right_cols: Tuple[int, ...] = ()) -> None:
    for idx, w_mm in enumerate(col_widths_mm):
        table.columns[idx].width = Mm(w_mm)

    # Başlık satırı
    for c_idx, h_text in enumerate(headers):
        cell = table.cell(0, c_idx)
        cell.fill.solid()
        cell.fill.fore_color.rgb = TBL_HDR_BG
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        cell.margin_left = Mm(1.6)
        cell.margin_right = Mm(1.6)
        cell.margin_top = Mm(0.8)
        cell.margin_bottom = Mm(0.8)
        _set_cell_border(cell)
        p = cell.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER if c_idx in align_right_cols else PP_ALIGN.LEFT
        _add_run(p, h_text, 10.0, bold=True)

    # Veri satırları
    for r_idx, row in enumerate(rows, start=1):
        bg = TBL_ALT_BG if r_idx % 2 == 0 else WHITE
        for c_idx, val in enumerate(row):
            cell = table.cell(r_idx, c_idx)
            cell.fill.solid()
            cell.fill.fore_color.rgb = bg
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.margin_left = Mm(1.6)
            cell.margin_right = Mm(1.6)
            cell.margin_top = Mm(0.7)
            cell.margin_bottom = Mm(0.7)
            _set_cell_border(cell)
            p = cell.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.CENTER if c_idx in align_right_cols else PP_ALIGN.LEFT
            _add_run(p, val, 9.8, bold=(c_idx == 2 and len(row) == 3))


# -----------------------------------------------------------------------------
# 1) DÜZENLENEBİLİR POWERPOINT (.pptx) OLUŞTURMA
# -----------------------------------------------------------------------------
def build_pptx(out_path: Path, leader: str, researchers: str) -> None:
    prs = Presentation()
    prs.slide_width = Mm(297.0)
    prs.slide_height = Mm(420.0)
    slide = prs.slides.add_slide(prs.slide_layouts[6])  # Blank layout

    # Mavi arka plan (#0071C1)
    bg = slide.background.fill
    bg.solid()
    bg.fore_color.rgb = BG_BLUE

    # ================== 1) BAŞLIK KUTUSU ==================
    _add_card(slide, 11.8, 6.0, 273.4, 50.0)

    # Kayseri Üniversitesi logosu (en-boy 1:1 kilitli!)
    logo_path = ASSETS_DIR / "kayseri_uni_logo.png"
    if logo_path.exists():
        slide.shapes.add_picture(str(logo_path), Mm(17.5), Mm(9.5), width=Mm(43.0), height=Mm(43.0))

    # Başlık + Meta + Bölüm
    tf_hdr = _add_textbox(slide, 67.5, 7.8, 212.0, 46.2)
    p = tf_hdr.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    p.space_after = Pt(0.8)
    _add_run(p, TITLE_LINE_1 + "\n" + TITLE_LINE_2, 18.5, bold=True)

    meta_lines = [
        ("PROJE YÜRÜTÜCÜSÜ: ", leader),
        ("PROJE DANIŞMANI: ", ADVISOR),
        ("ARAŞTIRMACILAR: ", researchers),
    ]
    for idx, (lbl, val) in enumerate(meta_lines):
        pm = tf_hdr.add_paragraph()
        pm.alignment = PP_ALIGN.LEFT
        pm.space_before = Pt(1.8 if idx == 0 else 0.1)
        pm.space_after = Pt(0.1)
        _add_run(pm, "    " + lbl, 12.0, bold=True)
        _add_run(pm, val, 12.0, bold=False)

    p_dept = tf_hdr.add_paragraph()
    p_dept.alignment = PP_ALIGN.CENTER
    p_dept.space_before = Pt(2.0)
    p_dept.space_after = Pt(0.4)
    _add_run(p_dept, DEPARTMENT, 16.0, bold=True)

    p_sub = tf_hdr.add_paragraph()
    p_sub.alignment = PP_ALIGN.CENTER
    _add_run(p_sub, COURSE_SUB, 10.5, bold=False, color=TEXT_MUTED)

    # ================== 2) PROJENİN ÖZETİ ==================
    _add_card(slide, 11.8, 59.8, 273.4, 43.5)
    tf_abs = _add_textbox(slide, 17.0, 63.0, 263.0, 37.5)
    _add_section_heading(tf_abs, "PROJENİN ÖZETİ:")

    p_abs = tf_abs.add_paragraph()
    p_abs.alignment = PP_ALIGN.JUSTIFY
    p_abs.space_after = Pt(2.2)
    _add_run(p_abs, ABSTRACT_TEXT, 12.0)

    p_kw = tf_abs.add_paragraph()
    p_kw.alignment = PP_ALIGN.LEFT
    _add_run(p_kw, "Anahtar Kelimeler: ", 12.0, bold=True)
    _add_run(p_kw, KEYWORDS, 12.0)

    # ================== 3) PROJENİN AMAÇ VE HEDEFLERİ ==================
    _add_card(slide, 11.8, 107.1, 134.2, 81.0)
    tf_aim = _add_textbox(slide, 17.0, 110.5, 123.8, 74.5)
    _add_section_heading(tf_aim, "PROJENİN AMAÇ VE HEDEFLERİ:")

    p_p = tf_aim.add_paragraph()
    p_p.alignment = PP_ALIGN.JUSTIFY
    p_p.space_after = Pt(2.2)
    _add_run(p_p, PURPOSE_TEXT, 11.8)

    p_gh = tf_aim.add_paragraph()
    p_gh.space_after = Pt(1.0)
    _add_run(p_gh, "Ölçülebilir hedefler", 11.8, bold=True)

    for g in GOALS:
        pg = tf_aim.add_paragraph()
        pg.alignment = PP_ALIGN.JUSTIFY
        pg.space_after = Pt(0.9)
        _add_run(pg, "• " + g, 11.5)

    p_sc = tf_aim.add_paragraph()
    p_sc.alignment = PP_ALIGN.JUSTIFY
    p_sc.space_before = Pt(1.8)
    _add_run(p_sc, "Başarı ölçütü: ", 11.8, bold=True)
    _add_run(p_sc, SUCCESS_CRITERION, 11.5)

    # ================== 4) PROJENİN ÖZGÜN DEĞERİ ==================
    _add_card(slide, 151.0, 107.1, 134.2, 81.0)
    tf_orig = _add_textbox(slide, 156.2, 110.5, 123.8, 74.5)
    _add_section_heading(tf_orig, "PROJENİN ÖZGÜN DEĞERİ:")

    for title_part, desc_part in ORIGINALITY_ITEMS:
        po = tf_orig.add_paragraph()
        po.alignment = PP_ALIGN.JUSTIFY
        po.space_after = Pt(2.0)
        _add_run(po, "• " + title_part, 11.5, bold=True)
        _add_run(po, desc_part, 11.5)

    # ================== 5) PROJENİN MATERYALİ VE YÖNTEMİ ==================
    _add_card(slide, 11.8, 191.9, 273.4, 159.5)
    tf_mh = _add_textbox(slide, 17.0, 195.0, 263.0, 6.0)
    _add_section_heading(tf_mh, "PROJENİN MATERYALİ VE YÖNTEMİ:")

    # Şekil 1: Blok diyagramı (1:1 A3 ölçeği: 263.0 × 33.0 mm -> tüm yazılar >= 9,1 pt)
    slide.shapes.add_picture(
        str(ASSETS_DIR / "sekil1_blok_diyagrami.png"), Mm(17.0), Mm(201.0), width=Mm(263.0), height=Mm(33.0)
    )
    tf_c1 = _add_textbox(slide, 17.0, 234.2, 263.0, 4.6)
    pc1 = tf_c1.paragraphs[0]
    pc1.alignment = PP_ALIGN.LEFT
    _add_run(pc1, "Şekil 1. ", 10.0, bold=True)
    _add_run(
        pc1,
        "Sistemin blok diyagramı (görüntü kulede alınır, bilgisayarda işlenir, komutlar Arduino’ya ve mobil uygulamaya iletilir).",
        10.0,
    )

    # --- Alt 3 Sütun (y = 239.6 .. 348.5 -> 108.9 mm temiz alan) ---
    # Sütun 1: Yöntem adımları (x=17.0, w=86.0)
    tf_m1 = _add_textbox(slide, 17.0, 239.6, 86.0, 109.0)
    p_mh1 = tf_m1.paragraphs[0]
    p_mh1.space_after = Pt(1.6)
    _add_run(p_mh1, "Yöntem adımları", 11.0, bold=True)
    for st_title, st_desc in METHOD_STEPS:
        ps = tf_m1.add_paragraph()
        ps.alignment = PP_ALIGN.JUSTIFY
        ps.space_after = Pt(1.6)
        _add_run(ps, st_title, 11.0, bold=True)
        _add_run(ps, st_desc, 11.0)

    # Sütun 2: Tablo 1 + Şekil 2 (x=106.5, w=84.5)
    tf_t1 = _add_textbox(slide, 106.5, 239.6, 84.5, 4.5)
    pt1 = tf_t1.paragraphs[0]
    _add_run(pt1, "Tablo 1. ", 10.0, bold=True)
    _add_run(pt1, "Donanım ve yazılım bileşenleri", 10.0)

    tbl1_shape = slide.shapes.add_table(len(HARDWARE_ROWS) + 1, 2, Mm(106.5), Mm(244.2), Mm(84.5), Mm(35.0))
    _style_table(tbl1_shape.table, [24.5, 60.0], ["Bileşen", "Model / araç"], HARDWARE_ROWS)

    # Şekil 2: Gerçek prototip fotoğrafı (1:1 A3 ölçeği: 84.0 × 51.0 mm -> etiketler >= 9,2 pt)
    slide.shapes.add_picture(
        str(ASSETS_DIR / "sekil2_prototip.png"), Mm(106.8), Mm(290.0), width=Mm(84.0), height=Mm(51.0)
    )
    tf_c2 = _add_textbox(slide, 106.5, 342.0, 84.5, 6.0)
    pc2 = tf_c2.paragraphs[0]
    pc2.alignment = PP_ALIGN.CENTER
    _add_run(pc2, "Şekil 2. ", 10.0, bold=True)
    _add_run(pc2, "Kurulan ATA-PARS prototipi ve eksen yerleşimi.", 10.0)

    # Sütun 3: Deney + Tablo 2 + Şekil 3 (x=195.5, w=84.5)
    tf_exp = _add_textbox(slide, 195.5, 239.6, 84.5, 26.0)
    pe0 = tf_exp.paragraphs[0]
    pe0.space_after = Pt(0.8)
    _add_run(pe0, "Deney, güvenlik ve sonuçlar", 11.0, bold=True)
    pe1 = tf_exp.add_paragraph()
    pe1.alignment = PP_ALIGN.JUSTIFY
    _add_run(pe1, EXPERIMENT_INTRO, 10.6)

    tf_t2 = _add_textbox(slide, 195.5, 266.2, 84.5, 4.5)
    pt2 = tf_t2.paragraphs[0]
    _add_run(pt2, "Tablo 2. ", 10.0, bold=True)
    _add_run(pt2, "Hedeflenen ve ölçülen değerler", 10.0)

    tbl2_shape = slide.shapes.add_table(len(RESULTS_ROWS) + 1, 3, Mm(195.5), Mm(270.8), Mm(84.5), Mm(28.5))
    _style_table(
        tbl2_shape.table,
        [43.5, 20.5, 20.5],
        ["Ölçüt", "Hedef", "Ölçülen"],
        RESULTS_ROWS,
        align_right_cols=(1, 2),
    )

    # Şekil 3: 1:1 A3 ölçeği: 84.0 × 38.0 mm -> tüm yazılar >= 9,2 pt
    slide.shapes.add_picture(
        str(ASSETS_DIR / "sekil3_grafik.png"), Mm(195.8), Mm(303.0), width=Mm(84.0), height=Mm(38.0)
    )
    tf_c3 = _add_textbox(slide, 195.5, 342.0, 84.5, 6.0)
    pc3 = tf_c3.paragraphs[0]
    pc3.alignment = PP_ALIGN.CENTER
    _add_run(pc3, "Şekil 3. ", 10.0, bold=True)
    _add_run(pc3, "Yöntemlere göre sapma (her yöntem için n = 20).", 10.0)

    # ================== 6) PROJEDEN BEKLENEN ÇIKTILAR VE KAZANIMLAR ==================
    _add_card(slide, 11.8, 355.2, 166.5, 58.8)
    tf_out = _add_textbox(slide, 17.0, 358.8, 156.5, 52.0)
    _add_section_heading(tf_out, "PROJEDEN BEKLENEN ÇIKTILAR VE KAZANIMLAR:")

    for o_lbl, o_desc in OUTCOMES_ITEMS:
        po = tf_out.add_paragraph()
        po.alignment = PP_ALIGN.JUSTIFY
        po.space_after = Pt(2.0)
        _add_run(po, "• " + o_lbl, 11.5, bold=True)
        _add_run(po, o_desc, 11.5)

    # ================== 7) REFERANSLAR VE BİLGİLENDİRMELER ==================
    _add_card(slide, 183.3, 355.2, 101.9, 58.8)
    tf_ref = _add_textbox(slide, 188.0, 358.8, 92.5, 28.0)
    _add_section_heading(tf_ref, "REFERANSLAR VE BİLGİLENDİRMELER:")

    for ref in REFERENCES:
        pr = tf_ref.add_paragraph()
        pr.alignment = PP_ALIGN.LEFT
        pr.space_after = Pt(0.8)
        _add_run(pr, ref, 9.0)

    # QR kod (21.0 × 21.0 mm >= 2×2 cm kuralına tam uygun!)
    slide.shapes.add_picture(
        str(ASSETS_DIR / "qr_kod.png"), Mm(188.5), Mm(389.0), width=Mm(21.0), height=Mm(21.0)
    )
    tf_qr = _add_textbox(slide, 212.0, 390.0, 68.5, 20.0)
    pqr = tf_qr.paragraphs[0]
    pqr.alignment = PP_ALIGN.LEFT
    _add_run(pqr, QR_NOTE, 9.4)

    prs.save(str(out_path))
    print(f"[OK] Düzenlenebilir PowerPoint oluşturuldu -> {out_path}")


# -----------------------------------------------------------------------------
# 2) BİREBİR EŞLEŞEN A3 HTML + BASKIYA HAZIR PDF (HEADLESS EDGE / CHROME)
# -----------------------------------------------------------------------------
def build_html_and_pdf(html_path: Path, pdf_path: Path, leader: str, researchers: str) -> None:
    def li_bold(items: List[Tuple[str, str]]) -> str:
        return "".join(f"<li><b>{a}</b>{b}</li>" for a, b in items)

    goals_html = "".join(f"<li>{g}</li>" for g in GOALS)
    steps_html = "".join(f"<p><b>{a}</b>{b}</p>" for a, b in METHOD_STEPS)
    hw_rows = "".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in HARDWARE_ROWS)
    res_rows = "".join(
        f"<tr><td>{a}</td><td class='c'>{b}</td><td class='c'><b>{c}</b></td></tr>"
        for a, b, c in RESULTS_ROWS
    )
    refs_html = "".join(f"<p>{r}</p>" for r in REFERENCES)

    html = f"""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="utf-8">
<title>ATA-PARS Proje Posteri (A3 Dikey)</title>
<style>
  @page {{ size: 297mm 420mm; margin: 0; }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 297mm; height: 420mm;
    background: #0071C1;
    font-family: "Times New Roman", Times, serif;
    color: #111827;
    -webkit-print-color-adjust: exact;
    print-color-adjust: exact;
  }}
  .page {{
    position: relative;
    width: 297mm; height: 420mm;
    background: #0071C1;
    padding: 6.0mm 11.8mm 6.0mm 11.8mm;
    display: flex; flex-direction: column; gap: 3.8mm;
  }}
  .card {{
    background: #FFFFFF;
    border-radius: 4.2mm;
    padding: 3.5mm 5.0mm;
    overflow: hidden;
  }}
  .sec-title {{
    font-size: 12pt; font-weight: 700; text-decoration: underline;
    text-transform: uppercase; margin-bottom: 1.5mm; letter-spacing: 0.1px;
  }}
  /* 1. BAŞLIK */
  .header-card {{
    height: 50.0mm; flex-shrink: 0;
    display: flex; align-items: center; gap: 5.5mm;
    padding: 2.6mm 5.5mm;
  }}
  .logo {{ width: 43mm; height: 43mm; object-fit: contain; flex-shrink: 0; }}
  .hdr-right {{ flex: 1; display: flex; flex-direction: column; justify-content: center; }}
  .proj-title {{
    font-size: 18.5pt; font-weight: 700; text-align: center; line-height: 1.13;
    margin-bottom: 1.3mm;
  }}
  .meta {{ font-size: 12pt; line-height: 1.23; margin-left: 6mm; margin-bottom: 1.3mm; }}
  .dept {{ font-size: 16pt; font-weight: 700; text-align: center; line-height: 1.10; }}
  .course-sub {{ font-size: 10.5pt; color: #374151; text-align: center; margin-top: 0.3mm; }}

  /* 2. ÖZET */
  .abs-card {{ height: 43.5mm; flex-shrink: 0; }}
  .abs-text {{ font-size: 12pt; line-height: 1.19; text-align: justify; margin-bottom: 1.5mm; }}
  .kw {{ font-size: 12pt; }}

  /* 3-4. İKİLİ SATIR */
  .row-2 {{
    display: grid; grid-template-columns: 1fr 1fr; gap: 4.8mm;
    height: 81.0mm; flex-shrink: 0;
  }}
  .row-2 > .card {{ height: 100%; }}
  .body-p {{ font-size: 11.8pt; line-height: 1.18; text-align: justify; margin-bottom: 1.4mm; }}
  .sub-h {{ font-size: 11.8pt; font-weight: 700; margin-bottom: 0.8mm; }}
  ul.clean {{ padding-left: 4.5mm; font-size: 11.5pt; line-height: 1.18; text-align: justify; }}
  ul.clean li {{ margin-bottom: 0.75mm; }}
  .orig-list {{ padding-left: 4.5mm; font-size: 11.5pt; line-height: 1.20; text-align: justify; }}
  .orig-list li {{ margin-bottom: 1.6mm; }}

  /* 5. MATERYAL VE YÖNTEM */
  .method-card {{ height: 159.5mm; flex-shrink: 0; display: flex; flex-direction: column; }}
  .fig1-img {{ width: 263.0mm; height: 33.0mm; object-fit: contain; display: block; margin: 0 auto; }}
  .caption {{ font-size: 10pt; line-height: 1.13; margin-top: 0.4mm; margin-bottom: 1.0mm; }}
  .caption.center {{ text-align: center; }}
  .method-grid {{
    flex: 1;
    display: grid; grid-template-columns: 86.0mm 84.5mm 84.5mm; justify-content: space-between;
    align-items: stretch;
  }}
  .m-col {{ display: flex; flex-direction: column; justify-content: space-between; }}
  .m-sub {{ font-size: 11pt; font-weight: 700; margin-bottom: 0.7mm; }}
  .steps p {{ font-size: 11pt; line-height: 1.16; text-align: justify; margin-bottom: 1.3mm; }}
  .tbl-cap {{ font-size: 10pt; margin-bottom: 0.5mm; }}
  table.data {{
    width: 100%; border-collapse: collapse; font-size: 9.7pt; margin-bottom: 1.0mm;
  }}
  table.data th, table.data td {{
    border: 0.35mm solid #B8CFE2; padding: 0.58mm 1.3mm; line-height: 1.11;
  }}
  table.data th {{ background: #DCEEFB; font-weight: 700; text-align: left; }}
  table.data tr:nth-child(even) td {{ background: #F6FAFE; }}
  table.data .c {{ text-align: center; }}
  .fig2-img {{ width: 84.0mm; height: 51.0mm; object-fit: contain; display: block; margin: 0.6mm auto 0.5mm; }}
  .exp-p {{ font-size: 10.5pt; line-height: 1.13; text-align: justify; margin-bottom: 0.9mm; }}
  .fig3-img {{ width: 84.0mm; height: 38.0mm; object-fit: contain; display: block; margin: 0.6mm auto 0.4mm; }}

  /* 6-7. ALT SATIR */
  .row-bottom {{
    display: grid; grid-template-columns: 166.5mm 1fr; gap: 4.8mm;
    height: 58.8mm; flex-shrink: 0;
  }}
  .row-bottom > .card {{ height: 100%; }}
  .out-list {{ padding-left: 4.5mm; font-size: 11.4pt; line-height: 1.20; text-align: justify; }}
  .out-list li {{ margin-bottom: 1.35mm; }}
  .ref-box {{ display: flex; flex-direction: column; justify-content: flex-start; padding: 3.0mm 4.6mm 3.2mm 4.6mm; }}
  .ref-box .sec-title {{ margin-bottom: 1.0mm; }}
  .refs p {{ font-size: 9.0pt; line-height: 1.13; margin-bottom: 0.55mm; overflow-wrap: anywhere; }}
  .qr-row {{ display: flex; align-items: center; gap: 2.8mm; margin-top: 1.4mm; }}
  .qr-img {{ width: 20.8mm; height: 20.8mm; object-fit: contain; image-rendering: pixelated; flex-shrink: 0; }}
  .qr-txt {{ font-size: 9.3pt; line-height: 1.18; }}
</style>
</head>
<body>
<div class="page">

  <!-- 1. BAŞLIK BLOĞU -->
  <div class="card header-card">
    <img class="logo" src="assets/kayseri_uni_logo.png" alt="Kayseri Üniversitesi">
    <div class="hdr-right">
      <div class="proj-title">{TITLE_LINE_1}<br>{TITLE_LINE_2}</div>
      <div class="meta">
        <div><b>PROJE YÜRÜTÜCÜSÜ:</b> {leader}</div>
        <div><b>PROJE DANIŞMANI:</b> {ADVISOR}</div>
        <div><b>ARAŞTIRMACILAR:</b> {researchers}</div>
      </div>
      <div class="dept">{DEPARTMENT}</div>
      <div class="course-sub">{COURSE_SUB}</div>
    </div>
  </div>

  <!-- 2. PROJENİN ÖZETİ -->
  <div class="card abs-card">
    <div class="sec-title">PROJENİN ÖZETİ:</div>
    <p class="abs-text">{ABSTRACT_TEXT}</p>
    <p class="kw"><b>Anahtar Kelimeler:</b> {KEYWORDS}</p>
  </div>

  <!-- 3 & 4. AMAÇ/HEDEFLER ve ÖZGÜN DEĞER -->
  <div class="row-2">
    <div class="card">
      <div class="sec-title">PROJENİN AMAÇ VE HEDEFLERİ:</div>
      <p class="body-p">{PURPOSE_TEXT}</p>
      <div class="sub-h">Ölçülebilir hedefler</div>
      <ul class="clean">{goals_html}</ul>
      <p class="body-p" style="margin-top:2.2mm;margin-bottom:0;"><b>Başarı ölçütü:</b> {SUCCESS_CRITERION}</p>
    </div>

    <div class="card">
      <div class="sec-title">PROJENİN ÖZGÜN DEĞERİ:</div>
      <ul class="orig-list">{li_bold(ORIGINALITY_ITEMS)}</ul>
    </div>
  </div>

  <!-- 5. PROJENİN MATERYALİ VE YÖNTEMİ -->
  <div class="card method-card">
    <div class="sec-title">PROJENİN MATERYALİ VE YÖNTEMİ:</div>
    <img class="fig1-img" src="assets/sekil1_blok_diyagrami.png" alt="Blok Diyagramı">
    <div class="caption"><b>Şekil 1.</b> Sistemin blok diyagramı (görüntü kulede alınır, bilgisayarda işlenir, komutlar Arduino’ya ve mobil uygulamaya iletilir).</div>

    <div class="method-grid">
      <div class="steps">
        <div class="m-sub">Yöntem adımları</div>
        {steps_html}
      </div>

      <div class="m-col">
        <div>
          <div class="tbl-cap"><b>Tablo 1.</b> Donanım ve yazılım bileşenleri</div>
          <table class="data">
            <thead><tr><th style="width:30%;">Bileşen</th><th>Model / araç</th></tr></thead>
            <tbody>{hw_rows}</tbody>
          </table>
        </div>
        <div>
          <img class="fig2-img" src="assets/sekil2_prototip.png" alt="ATA-PARS Prototip">
          <div class="caption center" style="margin-bottom:0;"><b>Şekil 2.</b> Kurulan ATA-PARS prototipi ve eksen yerleşimi.</div>
        </div>
      </div>

      <div class="m-col">
        <div>
          <div class="m-sub">Deney, güvenlik ve sonuçlar</div>
          <p class="exp-p">{EXPERIMENT_INTRO}</p>
          <div class="tbl-cap"><b>Tablo 2.</b> Hedeflenen ve ölçülen değerler</div>
          <table class="data">
            <thead><tr><th>Ölçüt</th><th class="c">Hedef</th><th class="c">Ölçülen</th></tr></thead>
            <tbody>{res_rows}</tbody>
          </table>
        </div>
        <div>
          <img class="fig3-img" src="assets/sekil3_grafik.png" alt="Sapma Grafiği">
          <div class="caption center" style="margin-bottom:0;"><b>Şekil 3.</b> Yöntemlere göre sapma (her yöntem için n = 20).</div>
        </div>
      </div>
    </div>
  </div>

  <!-- 6 & 7. ÇIKTILAR ve REFERANSLAR -->
  <div class="row-bottom">
    <div class="card">
      <div class="sec-title">PROJEDEN BEKLENEN ÇIKTILAR VE KAZANIMLAR:</div>
      <ul class="out-list">{li_bold(OUTCOMES_ITEMS)}</ul>
    </div>

    <div class="card ref-box">
      <div>
        <div class="sec-title">REFERANSLAR VE BİLGİLENDİRMELER:</div>
        <div class="refs">{refs_html}</div>
      </div>
      <div class="qr-row">
        <img class="qr-img" src="assets/qr_kod.png" alt="QR Kod">
        <div class="qr-txt">{QR_NOTE}</div>
      </div>
    </div>
  </div>

</div>
</body>
</html>
"""
    html_path.write_text(html, encoding="utf-8")
    print(f"[OK] Düzenlenebilir HTML oluşturuldu -> {html_path}")

    # Headless Edge veya Chrome ile birebir A3 (297×420 mm) baskıya hazır PDF üret
    browsers = [
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    ]
    browser = next((b for b in browsers if b.exists()), None)
    if browser is None:
        print("[UYARI] Headless PDF için Edge/Chrome bulunamadı; .pptx üzerinden PDF kaydedebilirsiniz.")
        return

    file_uri = html_path.resolve().as_uri()
    cmd = [
        str(browser),
        "--headless",
        "--disable-gpu",
        "--no-pdf-header-footer",
        f"--print-to-pdf={pdf_path.resolve()}",
        file_uri,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode == 0 and pdf_path.exists():
        print(f"[OK] Baskıya hazır A3 PDF oluşturuldu -> {pdf_path} ({pdf_path.stat().st_size} byte)")
    else:
        print(f"[UYARI] PDF üretimi hata verdi: {res.stderr}")


def main() -> None:
    parser = argparse.ArgumentParser(description="ATA-PARS A3 Poster Oluşturucu")
    parser.add_argument("--grup", type=str, default="ROB-22", help="Grup kodu (kural: GrupNo_ATAPARS_Poster.pdf)")
    parser.add_argument("--yurutucu", type=str, default="Taha MURAT", help="Proje yürütücüsü")
    parser.add_argument("--arastirmacilar", type=str, default="Bireysel proje", help="Araştırmacılar")
    parser.add_argument(
        "--qr-url",
        type=str,
        default="https://github.com/tahamurat58/HavaSavunmaSistemi-ATA-PARS-",
        help="QR kod bağlantısı (verilirse QR yenilenir)",
    )
    args = parser.parse_args()

    if args.qr_url:
        subprocess.run(
            ["python", str(POSTER_DIR / "generate_assets.py"), "--qr-url", args.qr_url],
            check=True,
        )

    prefix = f"{args.grup}_ATAPARS_Poster" if args.grup.strip() else "ATAPARS_Poster"
    pptx_path = POSTER_DIR / f"{prefix}.pptx"
    html_path = POSTER_DIR / f"{prefix}.html"
    pdf_path = POSTER_DIR / f"{prefix}.pdf"

    build_pptx(pptx_path, leader=args.yurutucu, researchers=args.arastirmacilar)
    build_html_and_pdf(html_path, pdf_path, leader=args.yurutucu, researchers=args.arastirmacilar)


if __name__ == "__main__":
    main()
