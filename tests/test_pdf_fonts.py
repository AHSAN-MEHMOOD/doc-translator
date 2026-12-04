from pathlib import Path

import pymupdf

from doctranslate.pdf.fonts import family_for, font_archive, font_css
from doctranslate.pdf.session import OverflowEvent, PdfSession
from tests.helpers.pdf_factory import (
    encrypted_pdf, multipage_pdf, ocr_layer_pdf, rotated_page_pdf, scanned_pdf, simple_pdf, special_pdf, table_pdf,
    tight_pdf, two_column_pdf, unmapped_pdf,
)


def test_family_for_matches_original_font():
    assert family_for("TimesNewRomanPSMT", 0) == "serif"
    assert family_for("CourierNewPS-BoldMT", 0) == "mono"
    assert family_for("Helvetica", 0) == "sans"
    assert family_for("ABCDEE+Calibri", 0) == "sans"
    assert family_for("XYZ+Unknown", 4) == "serif"  # PyMuPDF flag bit 2 = serifed
    assert family_for("NotoSans-Regular", 4) == "sans"  # a "Sans" name beats the serif flag
    assert family_for("ArialMT", 4) == "sans"


def test_bundled_fonts_render_latin_extended():
    d = pymupdf.open()
    p = d.new_page()
    spare, scale = p.insert_htmlbox(
        pymupdf.Rect(50, 50, 400, 200),
        "<p style='font-family:ds-serif'><b>Élève</b> <i>façade</i> Łódź</p>",
        css=font_css(), archive=font_archive(),
    )
    assert spare >= 0
    assert "Élève façade Łódź" in p.get_text().replace("\n", " ")
    assert any("Noto" in f[3] for f in p.get_fonts())


def test_session_qa_info_shape():
    s = PdfSession(path=Path("x.pdf"), page_count=2)
    s.overflow.append(OverflowEvent("p1-b0", 1, "shrunk", 0.8))
    assert s.qa_info() == {
        "pages_in": 2, "pages_out": None, "scanned_pages": [], "kept": {"rotated": 0, "in_image": 0},
        "overflow": [{"block_id": "p1-b0", "page": 1, "step": "shrunk", "scale": 0.8}],
    }


def test_factory_fixtures_open(tmp_path):
    for make in (simple_pdf, two_column_pdf, table_pdf, multipage_pdf, special_pdf, scanned_pdf,
                 ocr_layer_pdf, rotated_page_pdf, tight_pdf, unmapped_pdf):
        assert pymupdf.open(make(tmp_path)).page_count >= 1
    assert pymupdf.open(encrypted_pdf(tmp_path)).needs_pass
