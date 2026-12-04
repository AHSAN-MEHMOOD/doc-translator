"""M0 spike (throwaway): can PyMuPDF's insert_htmlbox render Urdu/Arabic correctly into a fixed box?

Usage:
    python spikes/rtl_pdf_render.py --fonts-dir spikes/fonts --out spikes/output/rtl_render.pdf [--png]

Writes one A4 page per case, each with a fixed box (border drawn) and the text placed via insert_htmlbox.
Prints (spare_height, scale) returned by insert_htmlbox for each case.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pymupdf

URDU = (
    "یہ معاہدہ فریقین کے درمیان طے پایا ہے اور اس کی تمام شرائط دونوں فریقوں پر لازم ہوں گی۔ "
    "کسی بھی تنازع کی صورت میں معاملہ ثالثی کے ذریعے حل کیا جائے گا۔"
)
ARABIC = (
    "تم إبرام هذه الاتفاقية بين الطرفين، وتكون جميع شروطها ملزمة لكلا الطرفين. "
    "وفي حالة نشوء أي نزاع، تتم تسويته عن طريق التحكيم."
)
MIXED = "کمپنی Acme Ltd نے سال 2026 میں اپنی رپورٹ https://example.org پر شائع کی، جس میں 45% اضافہ دکھایا گیا۔"

CSS = """
@font-face {font-family: nastaliq; src: url(NotoNastaliqUrdu-Regular.ttf);}
@font-face {font-family: naskh; src: url(NotoNaskhArabic-Regular.ttf);}
@font-face {font-family: notosans; src: url(NotoSans-Regular.ttf);}
* {font-family: naskh, notosans; font-size: 13px;}
.nastaliq {font-family: nastaliq, notosans;}
table {border-collapse: collapse;} td {border: 1px solid #444; padding: 3px;}
"""


def cases() -> list[tuple[str, str, pymupdf.Rect]]:
    box = pymupdf.Rect(100, 150, 500, 270)  # 400 x 120 pt
    small = pymupdf.Rect(100, 150, 300, 210)  # half width, half height
    return [
        ("1. Urdu, Nastaliq", f'<p dir="rtl" class="nastaliq" style="text-align:right">{URDU}</p>', box),
        ("2. Urdu, Naskh", f'<p dir="rtl" style="text-align:right">{URDU}</p>', box),
        ("3. Arabic, Naskh", f'<p dir="rtl" style="text-align:right">{ARABIC}</p>', box),
        ("4. Urdu + English name, number, URL (Nastaliq)", f'<p dir="rtl" class="nastaliq" style="text-align:right">{MIXED}</p>', box),
        (
            "5. Urdu bulleted list (Naskh)",
            '<ul dir="rtl" style="text-align:right"><li>پہلا نکتہ: رپورٹ کا خلاصہ</li>'
            "<li>دوسرا نکتہ: مالی تفصیلات</li><li>تیسرا نکتہ: Acme کی سفارشات</li></ul>",
            box,
        ),
        (
            "6. Urdu 3x3 table, dir=rtl (Naskh)",
            '<table dir="rtl"><tr><td>نام</td><td>شہر</td><td>رقم</td></tr>'
            "<tr><td>علی</td><td>لاہور</td><td>1,200</td></tr>"
            "<tr><td>سارہ</td><td>کراچی</td><td>3,450</td></tr></table>",
            box,
        ),
        ("7. Urdu Nastaliq forced into a box 50% smaller", f'<p dir="rtl" class="nastaliq" style="text-align:right">{URDU}</p>', small),
        # --- fix attempts for problems seen in cases 1, 5, 6 ---
        ("8. Nastaliq with line-height 2.2", f'<p dir="rtl" class="nastaliq" style="text-align:right;line-height:2.2">{URDU}</p>', box),
        (
            "9. List with CSS direction:rtl on ul and li",
            '<ul style="direction:rtl;text-align:right"><li style="direction:rtl">پہلا نکتہ: رپورٹ کا خلاصہ</li>'
            '<li style="direction:rtl">دوسرا نکتہ: مالی تفصیلات</li></ul>',
            box,
        ),
        (
            "10. List drawn as paragraphs with our own bullet",
            '<p dir="rtl" style="text-align:right">• پہلا نکتہ: رپورٹ کا خلاصہ</p>'
            '<p dir="rtl" style="text-align:right">• دوسرا نکتہ: مالی تفصیلات</p>',
            box,
        ),
        (
            "11. Table with CSS direction:rtl",
            '<table style="direction:rtl"><tr><td>نام</td><td>شہر</td><td>رقم</td></tr>'
            "<tr><td>علی</td><td>لاہور</td><td>1,200</td></tr></table>",
            box,
        ),
    ]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fonts-dir", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--png", action="store_true", help="also write one PNG per page next to the PDF")
    args = ap.parse_args()

    archive = pymupdf.Archive(str(args.fonts_dir))
    doc = pymupdf.open()
    for title, html, rect in cases():
        page = doc.new_page(width=595, height=842)
        page.insert_text((100, 120), title, fontsize=11)
        page.draw_rect(rect, color=(0.8, 0, 0), width=0.5)
        spare, scale = page.insert_htmlbox(rect, html, css=CSS, archive=archive)
        print(f"{title}: spare_height={spare:.1f} scale={scale:.2f}" + ("  (DID NOT FIT)" if spare < 0 else ""))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    doc.subset_fonts()
    doc.save(str(args.out), garbage=3, deflate=True)
    print(f"wrote {args.out} ({args.out.stat().st_size // 1024} KB)")
    if args.png:
        for i, page in enumerate(doc):
            png = args.out.with_name(f"{args.out.stem}-p{i + 1}.png")
            page.get_pixmap(dpi=110, clip=pymupdf.Rect(80, 100, 520, 290)).save(str(png))
        print("wrote PNG previews")


if __name__ == "__main__":
    main()
