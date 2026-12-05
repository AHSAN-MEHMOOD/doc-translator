"""Generated PDF fixtures for the PDF reader/writer tests (no corpus files needed).

Every function takes pytest's ``tmp_path`` and returns the path of a new PDF. Text is placed line by line
with ``insert_text`` so the tests control exactly where lines break.
"""

from __future__ import annotations

from pathlib import Path

import pymupdf

FONTS = Path(__file__).resolve().parents[2] / "src" / "doctranslate" / "fonts"
A4 = (595, 842)

PARA_1 = [
    "This report describes the work of the programme during the year and",
    "the results that were achieved in every district where the teams were",
    "active, together with the lessons that the partners learned.",
]
PARA_2 = [
    "The final figures are published on our website and in the annex",
    "attached to this report, which lists every activity by district and",
    "explains how the indicators were measured by the field teams.",
]
LIST_ITEMS = ["Clean water for every school", "Training for local health staff", "Emergency shelter kits"]


def _new(pages: int = 1) -> pymupdf.Document:
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page(width=A4[0], height=A4[1])
    return doc


def _lines(page, x: float, y: float, lines: list[str], size: float = 11, font: str = "helv", leading: float = 1.3,
           **kw) -> float:
    """Write lines with baselines starting at y; return the baseline after the last line."""
    for line in lines:
        page.insert_text((x, y), line, fontsize=size, fontname=font, **kw)
        y += size * leading
    return y


def _save(doc: pymupdf.Document, path: Path, **kw) -> Path:
    doc.save(path, **kw)
    doc.close()
    return path


def _gray_pixmap() -> pymupdf.Pixmap:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 60), 0)
    pix.clear_with(200)
    return pix


def simple_pdf(tmp_path: Path) -> Path:
    """Heading "Introduction", two paragraphs (the second with a link, a superscript and a ﬁ ligature), 3 bullets."""
    path = tmp_path / "simple.pdf"
    doc = _new()
    page = doc[0]
    page.insert_text((72, 90), "Introduction", fontsize=18, fontname="hebo")
    y = _lines(page, 72, 130, PARA_1)
    # paragraph 2: line 1 is built from pieces: "The " + "ﬁnal" (Noto Sans, ligature glyph) + rest, link, superscript
    y += 14
    x = 72.0
    page.insert_text((x, y), "The ", fontsize=11, fontname="helv")
    x += pymupdf.get_text_length("The ", "helv", 11)
    page.insert_font(fontname="noto", fontfile=str(FONTS / "NotoSans-Regular.ttf"))
    page.insert_text((x, y), "ﬁnal", fontsize=11, fontname="noto")
    x += pymupdf.Font(fontfile=str(FONTS / "NotoSans-Regular.ttf")).text_length("ﬁnal", 11)
    rest = " figures are published on "
    page.insert_text((x, y), rest, fontsize=11, fontname="helv")
    x += pymupdf.get_text_length(rest, "helv", 11)
    link_text = "our website"
    page.insert_text((x, y), link_text, fontsize=11, fontname="helv", color=(0, 0, 0.8))
    w = pymupdf.get_text_length(link_text, "helv", 11)
    page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(x, y - 9, x + w, y + 3),
                      "uri": "https://example.org/results"})
    x += w
    page.insert_text((x, y - 4), "1", fontsize=7, fontname="helv")
    x += pymupdf.get_text_length("1", "helv", 7)
    page.insert_text((x, y), " and in the annex", fontsize=11, fontname="helv")
    y = _lines(page, 72, y + 11 * 1.3, PARA_2[1:])
    y += 14
    for item in LIST_ITEMS:  # the bullet is drawn with Noto Sans: base-14 Helvetica would extract it as "·"
        page.insert_text((72, y), "•", fontsize=11, fontname="noto")
        page.insert_text((84, y), item, fontsize=11, fontname="helv")
        y += 11 * 1.3
    return _save(doc, path)


def two_column_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "two_column.pdf"
    doc = _new()
    page = doc[0]
    left = ["Machine translation of long documents is", "difficult, especially for termi-",
            "nology consistency across many pages", "and between different sections."]
    left2 = ["A second paragraph in the left column", "talks about layout and reading order",
             "and how columns must stay apart."]
    right = ["The right column holds its own text that", "must never be merged with the left one",
             "even though the lines share baselines."]
    right2 = ["Another paragraph on the right side", "closes the page with a short remark."]
    y = _lines(page, 50, 100, left, size=10)
    _lines(page, 50, y + 12, left2, size=10)
    y = _lines(page, 310, 100, right, size=10)
    _lines(page, 310, y + 12, right2, size=10)
    return _save(doc, path)


def table_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "table.pdf"
    doc = _new()
    page = doc[0]
    x0, y0, cw, ch = 72, 100, 150, 30
    for i in range(4):
        page.draw_line((x0, y0 + i * ch), (x0 + 3 * cw, y0 + i * ch))
        page.draw_line((x0 + i * cw, y0), (x0 + i * cw, y0 + 3 * ch))
    for r in range(3):
        for c in range(3):
            page.insert_text((x0 + c * cw + 6, y0 + r * ch + 19), f"Row {r + 1} column {c + 1}", fontsize=10)
    return _save(doc, path)


def multipage_pdf(tmp_path: Path, n: int = 3) -> Path:
    path = tmp_path / f"multipage{n}.pdf"
    doc = _new(n)
    for i, page in enumerate(doc, start=1):
        page.insert_text((72, 40), "ACME Annual Report", fontsize=9)
        _lines(page, 72, 120, [f"Body text of page number {i} explains the programme results",
                                "in some detail for the readers of this annual report."])
        page.insert_text((280, 815), f"Page {i}", fontsize=9)
    return _save(doc, path)


def special_pdf(tmp_path: Path) -> Path:
    """A normal paragraph, a rotated label, text over an image and an invisible line."""
    path = tmp_path / "special.pdf"
    doc = _new()
    page = doc[0]
    _lines(page, 72, 100, ["This ordinary paragraph is translated as usual by the tool."])
    page.insert_text((40, 500), "Rotated label", fontsize=10, rotate=90)
    page.insert_image(pymupdf.Rect(300, 300, 500, 400), pixmap=_gray_pixmap())
    page.insert_text((360, 350), "Text on picture", fontsize=10)
    page.insert_text((72, 600), "invisible hidden words", fontsize=10, render_mode=3)
    return _save(doc, path)


def scanned_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "scanned.pdf"
    doc = _new()
    doc[0].insert_image(doc[0].rect, pixmap=_gray_pixmap())
    return _save(doc, path)


def ocr_layer_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "ocr_layer.pdf"
    doc = _new()
    page = doc[0]
    page.insert_image(page.rect, pixmap=_gray_pixmap())
    _lines(page, 72, 100, PARA_1 + PARA_2, render_mode=3)
    return _save(doc, path)


def text_under_image_pdf(tmp_path: Path) -> Path:
    """Page 1 ordinary text; page 2 a scan whose (visible-mode) OCR text was drawn first, under the page image."""
    path = tmp_path / "under_image.pdf"
    doc = _new(2)
    _lines(doc[0], 72, 100, PARA_1)
    _lines(doc[1], 72, 100, PARA_1 + PARA_2)
    doc[1].insert_image(doc[1].rect, pixmap=_gray_pixmap(), keep_proportion=False)
    return _save(doc, path)


def mostly_scanned_pdf(tmp_path: Path, scans: int = 9) -> Path:
    """One short text page followed by scanned pages (a typed cover sheet on a scanned report)."""
    path = tmp_path / "mostly_scanned.pdf"
    doc = _new(1 + scans)
    _lines(doc[0], 72, 100, ["Annual report of the district programme for the year"])
    for page in doc.pages(1):
        page.insert_image(page.rect, pixmap=_gray_pixmap(), keep_proportion=False)
    return _save(doc, path)


def rotated_page_pdf(tmp_path: Path, rotation: int = 90) -> Path:
    """A landscape page as pdflscape or a viewer's "rotate and save" makes it: /Rotate 90 (or 270), with the
    text drawn turned the other way so that it reads upright on screen."""
    path = tmp_path / f"rotated_page_{rotation}.pdf"
    doc = _new()
    page = doc[0]
    x, y = (100.0, 700.0) if rotation == 90 else (100.0, 100.0)
    for line in PARA_1:
        page.insert_text((x, y) if rotation == 90 else (x, y), line, fontsize=11, fontname="helv", rotate=rotation)
        if rotation == 90:
            x += 11 * 1.3
        else:
            x -= 11 * 1.3
    page.set_rotation(rotation)
    return _save(doc, path)


def sideways_text_pdf(tmp_path: Path) -> Path:
    """/Rotate 90 page whose text was drawn for the unrotated page: on screen it runs top to bottom."""
    path = tmp_path / "sideways.pdf"
    doc = _new()
    page = doc[0]
    _lines(page, 72, 100, PARA_1)
    page.set_rotation(90)
    return _save(doc, path)


def encrypted_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "encrypted.pdf"
    doc = _new()
    _lines(doc[0], 72, 100, PARA_1)
    return _save(doc, path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="user", owner_pw="owner")


def tight_pdf(tmp_path: Path) -> Path:
    """Two paragraphs (11pt and 9pt) whose line boxes are about 1pt apart."""
    path = tmp_path / "tight.pdf"
    doc = _new()
    page = doc[0]
    y = _lines(page, 72, 100, ["First paragraph line one with words", "First paragraph line two with words"],
               leading=1.15)
    _lines(page, 72, y - 1.5, ["Second paragraph stays exactly as it was", "Second paragraph second line"],
           size=9, leading=1.15)
    return _save(doc, path)


def unmapped_pdf(tmp_path: Path) -> Path:
    """A readable paragraph plus a paragraph whose font has no Unicode mapping (extracts as U+FFFD)."""
    path = tmp_path / "unmapped.pdf"
    doc = _new()
    page = doc[0]
    _lines(page, 72, 100, ["This paragraph can be read normally by the tool."])
    page.insert_font(fontname="noto", fontfile=str(FONTS / "NotoSans-Regular.ttf"))
    _lines(page, 72, 200, ["Glyphs without any unicode mapping here", "and a second line of them"], font="noto")
    for f in page.get_fonts():
        xref, basefont = f[0], f[3]
        if "Noto" in basefont:
            doc.xref_set_key(xref, "ToUnicode", "null")
            for desc in ("DescendantFonts",):
                kind, val = doc.xref_get_key(xref, desc)
                if kind == "array":
                    dxref = int(val.strip("[]").split()[0])
                    doc.xref_set_key(dxref, "ToUnicode", "null")
    return _save(doc, path)


def outlined_pdf(tmp_path: Path) -> Path:
    """Text drawn as vector outlines (as InPage exports do): only curves and a page number per page."""
    path = tmp_path / "outlined.pdf"
    doc = _new(3)
    for i, page in enumerate(doc, start=1):
        for row in range(20):
            y = 100 + row * 25
            page.draw_bezier((72, y), (150, y - 10), (300, y + 10), (520, y), fill=(0, 0, 0))
        page.insert_text((290, 815), f"0{i}", fontsize=9)
    return _save(doc, path)


def background_pdf(tmp_path: Path) -> Path:
    """A designed page: a full-page background picture with ordinary text on top."""
    path = tmp_path / "background.pdf"
    doc = _new()
    page = doc[0]
    page.insert_image(page.rect, pixmap=_gray_pixmap(), keep_proportion=False)
    _lines(page, 72, 100, PARA_1)
    return _save(doc, path)


def sidebar_pdf(tmp_path: Path) -> Path:
    """A designed page: a story set on a picture panel covering the left quarter of the page."""
    path = tmp_path / "sidebar.pdf"
    doc = _new()
    page = doc[0]
    page.insert_image(pymupdf.Rect(0, 0, 150, A4[1]), pixmap=_gray_pixmap(), keep_proportion=False)
    _lines(page, 10, 100, ["A story told", "in the sidebar", "over a picture", "that spans the", "whole height",
                           "of the page and", "keeps going on", "for many lines."], size=10)
    _lines(page, 200, 100, PARA_1, size=9)
    return _save(doc, path)


def captions_footnotes_pdf(tmp_path: Path) -> Path:
    """Body text, a picture with a caption under it, and a footnote under a short rule."""
    path = tmp_path / "captions_footnotes.pdf"
    doc = _new()
    page = doc[0]
    _lines(page, 72, 100, PARA_1)
    page.insert_image(pymupdf.Rect(72, 200, 300, 350), pixmap=_gray_pixmap(), keep_proportion=False)
    page.insert_text((72, 368), "Figure 1: Water points built in 2024", fontsize=10)
    _lines(page, 72, 420, PARA_2)
    page.draw_line((72, 740), (200, 740), width=0.5)
    page.insert_text((72, 755), "1 Source: district water office records for the year.", fontsize=8)
    return _save(doc, path)


def alternating_header_pdf(tmp_path: Path, n: int = 5) -> Path:
    """Running header whose parts swap sides on even and odd pages (as in UN documents)."""
    path = tmp_path / "alternating.pdf"
    doc = _new(n)
    for i, page in enumerate(doc, start=1):
        page.insert_text((72, 40), "A/RES/70/1 Transforming our world" if i % 2 else "Transforming our world A/RES/70/1",
                         fontsize=9)
        _lines(page, 72, 120, [f"Body paragraph on page {i} with enough words to be a paragraph."])
    return _save(doc, path)


def split_row_pdf(tmp_path: Path) -> Path:
    """A paragraph whose second row is drawn as two text pieces with a gap (as justified LaTeX output is):
    "cially for the fine-tuning approaches." and "The ma-" share a baseline."""
    path = tmp_path / "split_row.pdf"
    doc = _new()
    page = doc[0]
    y = _lines(page, 72, 100, ["We argue that current techniques restrict the power of the pre-trained espe-"])
    page.insert_text((72, y), "cially for the fine-tuning approaches.", fontsize=11, fontname="helv")
    page.insert_text((72 + pymupdf.get_text_length("cially for the fine-tuning approaches.", "helv", 11) + 10, y),
                     "The ma-", fontsize=11, fontname="helv")
    _lines(page, 72, y + 11 * 1.3, ["jor limitation is that standard language models are unidirectional."])
    return _save(doc, path)
