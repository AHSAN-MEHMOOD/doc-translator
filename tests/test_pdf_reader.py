import re

import pytest

from doctranslate.inline import plain_text
from doctranslate.model import BlockStatus
from doctranslate.pdf.extract import EncryptedPdfError, ScannedPdfError
from doctranslate.pdf.reader import read_pdf
from tests.helpers.pdf_factory import (
    encrypted_pdf, ocr_layer_pdf, scanned_pdf, simple_pdf, special_pdf, table_pdf, tight_pdf, two_column_pdf,
    unmapped_pdf, outlined_pdf, background_pdf, sidebar_pdf, text_under_image_pdf, mostly_scanned_pdf,
)
from doctranslate.pdf.extract import Char, Line, Span
from doctranslate.pdf.group import RawBlock, to_tagged, unreadable
from doctranslate.pdf.session import SpanStyle


def test_reader_one_block_per_paragraph(tmp_path):
    doc, s = read_pdf(simple_pdf(tmp_path), "en", "fr")
    texts = [plain_text(b.source) for b in doc.blocks]
    assert len(doc.blocks) == 6  # heading, 2 paragraphs, 3 list items
    assert all("\n" not in t for t in texts)
    assert texts[0] == "Introduction" and texts[1].startswith("This report") and texts[1].endswith("learned.")
    assert doc.format == "pdf" and set(s.geo) == {b.id for b in doc.blocks}


def test_reader_tags_bold_link_and_superscript(tmp_path):
    doc, s = read_pdf(simple_pdf(tmp_path), "en", "fr")
    linked = next(b for b in doc.blocks if any(st.link for st in s.geo[b.id].groups.values()))
    assert re.search(r"<g\d+>our website</g\d+>", linked.source)
    assert any(st.link == "https://example.org/results" for st in s.geo[linked.id].groups.values())
    assert any(st.superscript for st in s.geo[linked.id].groups.values())
    assert s.geo[doc.blocks[0].id].base.bold and s.geo[doc.blocks[0].id].base.size == 18


def test_reader_expands_ligatures(tmp_path):
    doc, _ = read_pdf(simple_pdf(tmp_path), "en", "fr")
    assert "The final figures" in plain_text(doc.blocks[2].source)


def test_reader_dehyphenates_and_keeps_columns_apart(tmp_path):
    doc, s = read_pdf(two_column_pdf(tmp_path), "en", "fr")
    assert any("difficult, especially for terminology consistency" in plain_text(b.source) for b in doc.blocks)
    assert all(s.geo[b.id].box[2] < 300 or s.geo[b.id].box[0] > 300 for b in doc.blocks)
    assert len(doc.blocks) == 4
    # reading order: the left column first
    assert [s.geo[b.id].box[0] < 300 for b in doc.blocks] == [True, True, False, False]


def test_reader_table_cells_are_separate_blocks(tmp_path):
    doc, _ = read_pdf(table_pdf(tmp_path), "en", "fr")
    assert sorted(plain_text(b.source) for b in doc.blocks) == sorted(
        f"Row {r} column {c}" for r in range(1, 4) for c in range(1, 4))


def test_reader_splits_on_font_size_change(tmp_path):
    doc, _ = read_pdf(tight_pdf(tmp_path), "en", "fr")
    assert [plain_text(b.source) for b in doc.blocks] == [
        "First paragraph line one with words First paragraph line two with words",
        "Second paragraph stays exactly as it was Second paragraph second line",
    ]


def test_reader_keeps_rotated_and_in_image_text(tmp_path):
    doc, s = read_pdf(special_pdf(tmp_path), "en", "fr")
    assert s.kept == {"rotated": 1, "in_image": 1}
    assert [plain_text(b.source) for b in doc.blocks] == ["This ordinary paragraph is translated as usual by the tool."]


def test_preflight_refuses_scanned(tmp_path):
    with pytest.raises(ScannedPdfError):
        read_pdf(scanned_pdf(tmp_path), "en", "fr")


def test_preflight_treats_invisible_text_layer_as_scanned(tmp_path):
    with pytest.raises(ScannedPdfError):
        read_pdf(ocr_layer_pdf(tmp_path), "en", "fr")


def test_text_hidden_under_a_page_image_counts_as_scanned(tmp_path):
    # the reader cannot see the page image's words; translating the hidden layer would print over the scan
    doc, s = read_pdf(text_under_image_pdf(tmp_path), "en", "fr")
    assert s.scanned_pages == [2]
    assert {s.geo[b.id].page for b in doc.blocks} == {0}


def test_mostly_scanned_document_translates_its_text_pages(tmp_path):
    # one typed page among nine scans: translate the typed page, report the scans; do not refuse the file
    doc, s = read_pdf(mostly_scanned_pdf(tmp_path), "en", "fr")
    assert s.scanned_pages == list(range(2, 11))
    assert len(doc.blocks) == 1


def test_reader_refuses_encrypted(tmp_path):
    with pytest.raises(EncryptedPdfError):
        read_pdf(encrypted_pdf(tmp_path), "en", "fr")


def test_reader_marks_unmapped_glyph_blocks_failed(tmp_path):
    doc, _ = read_pdf(unmapped_pdf(tmp_path), "en", "fr")
    assert [b.status for b in doc.blocks] == [BlockStatus.PENDING, BlockStatus.FAILED]
    assert doc.blocks[1].error == "unreadable source text"


def test_preflight_refuses_outlined_text(tmp_path):
    with pytest.raises(ScannedPdfError):
        read_pdf(outlined_pdf(tmp_path), "ur", "en")


def test_reader_translates_text_over_background_image(tmp_path):
    doc, s = read_pdf(background_pdf(tmp_path), "en", "fr")
    assert len(doc.blocks) == 1 and s.kept == {"rotated": 0, "in_image": 0}


def _span(text, font, x):
    st = SpanStyle(font, 10.0, 0, False, False, False, "sans")
    chars = [Char(c, (x + 5 * i, 90, x + 5 * i + 5, 102), (x + 5 * i, 100)) for i, c in enumerate(text)]
    return Span(text, (x, 90, x + 5 * len(text), 102), st, chars)


def test_symbol_font_control_glyphs_stay_out_of_text():
    line = Line([_span("", "YCQRWY+Dingbats", 72), _span(" Partial", "Helvetica", 80)], (72, 90, 120, 102), True, 0)
    tagged, _, _, rects = to_tagged(RawBlock(0, [line]))
    assert tagged == "Partial"
    assert all(r[0] >= 80 for r in rects)  # the check mark is not erased


def test_reader_translates_story_on_picture_panel(tmp_path):
    doc, s = read_pdf(sidebar_pdf(tmp_path), "en", "fr")
    assert s.kept["in_image"] == 0 and any("sidebar" in plain_text(b.source) for b in doc.blocks)


def test_symbol_glyph_does_not_make_block_unreadable():
    line = Line([_span("", "YCQRWY+Dingbats", 72), _span(" Partial", "Helvetica", 80)], (72, 90, 120, 102), True, 0)
    assert not unreadable(RawBlock(0, [line]).text)


def test_stray_control_char_is_stripped_not_unreadable():
    line = Line([_span("FOREWORD", "Futura-Bold", 72)], (72, 90, 130, 102), True, 0)
    rb = RawBlock(0, [line])
    assert not unreadable(rb.text)
    assert to_tagged(rb)[0] == "FOREWORD"


def test_control_chars_between_letters_are_unreadable():
    assert unreadable("*O\SKVZLWKRXWDQ\XQLFRGHPDSSLQJ")


def _rb(x0, y0, x1, y1):
    line = Line([_span("x", "Helvetica", x0)], (x0, y0, x1, y1), True, 0)
    return RawBlock(0, [line])


def test_reading_order_single_column_keeps_short_right_aligned_lines_in_place():
    from doctranslate.pdf.reader import reading_order
    blocks = [_rb(80, 100, 520, 140), _rb(400, 150, 520, 162), _rb(80, 170, 520, 210)]  # para, heading at right, para
    assert [b.bbox[1] for b in reading_order(blocks, 595)] == [100, 150, 170]


def test_reading_order_two_columns_left_first_or_right_first_for_rtl():
    from doctranslate.pdf.reader import reading_order
    blocks = [_rb(50, 100, 280, 200), _rb(310, 100, 550, 200), _rb(50, 210, 280, 300), _rb(310, 210, 550, 300)]
    assert [(b.bbox[0], b.bbox[1]) for b in reading_order(blocks, 595)] == [(50, 100), (50, 210), (310, 100), (310, 210)]
    assert [(b.bbox[0], b.bbox[1]) for b in reading_order(blocks, 595, rtl=True)] == [
        (310, 100), (310, 210), (50, 100), (50, 210)]


def test_bold_heading_line_splits_from_following_paragraph():
    from doctranslate.pdf.group import group_lines
    bold = SpanStyle("Arial-Bold", 10.0, 0, True, False, False, "sans")

    def line(text, y, style=None):
        sp = _span(text, "Helvetica", 72)
        if style:
            sp = Span(sp.text, sp.bbox, style, sp.chars)
        sp.chars = [Char(c.c, (c.bbox[0], y - 10, c.bbox[2], y + 2), (c.origin[0], y)) for c in sp.chars]
        return Line([sp], (72, y - 10, 300, y + 2), True, 0)

    blocks = group_lines([line("Our shared principles", 100, bold), line("The new agenda is guided by", 112),
                          line("the purposes of the Charter.", 124)], [])
    assert [len(b.lines) for b in blocks] == [1, 2]


def test_pieces_of_one_row_stay_in_one_paragraph(tmp_path):
    from tests.helpers.pdf_factory import split_row_pdf

    doc, _ = read_pdf(split_row_pdf(tmp_path), "en", "fr")
    assert len(doc.blocks) == 1
    assert "approaches. The major limitation" in plain_text(doc.blocks[0].source)


def _row(x0, x1, y):
    st = SpanStyle("Times", 10.0, 0, False, False, False, "serif")
    return Line([Span("x", (x0, y - 8, x1, y + 2), st, [Char("x", (x0, y - 8, x1, y + 2), (x0, y))])],
                (x0, y - 8, x1, y + 2), True, 0)


def test_indented_justified_paragraph_is_justify_not_right():
    from doctranslate.pdf.group import align_of

    # first line indented; the paragraph runs on to the next column, so its last line is full too
    rb = RawBlock(0, [_row(312, 525, 100), _row(307, 525, 112), _row(307, 525, 124), _row(307, 525, 136)])
    assert align_of(rb, 595) == "justify"
    rb = RawBlock(0, [_row(312, 525, 100), _row(307, 525, 112), _row(307, 420, 124)])
    assert align_of(rb, 595) == "justify"
    rb = RawBlock(0, [_row(312, 480, 100), _row(307, 525, 112), _row(307, 420, 124)])
    assert align_of(rb, 595) == "left"


def test_cell_change_splits_only_where_a_rule_separates_the_lines():
    from doctranslate.pdf.group import group_lines

    # find_tables can take a whole form frame for one table and make each unruled text row a "cell"
    lines = [_row(36, 287, 100), _row(36, 280, 112)]
    cells = [(36, 90, 290, 104), (36, 104, 290, 118)]
    assert len(group_lines(lines, cells, 0)) == 1
    assert len(group_lines(lines, cells, 0, rules=[(36, 104, 290, 104.5)])) == 2


def test_two_line_centred_block_stays_centred():
    from doctranslate.pdf.group import align_of

    rb = RawBlock(0, [_row(259, 336, 160), _row(120, 475, 175)])  # "Google AI Language" / e-mail line
    assert align_of(rb, 595) == "center"


def test_reader_measures_one_width_fit_per_font(tmp_path):
    # Noto runs wider than most fonts (Calibri ~0.86, Times ~0.84): every block in a font gets the same
    # size factor, so paragraphs keep one size instead of each shrinking by its own amount
    _, s = read_pdf(simple_pdf(tmp_path), "en", "fr")
    fits = {g.fit for g in s.geo.values() if g.base.font == "Helvetica"}
    assert len(fits) == 1
    assert 0.8 <= fits.pop() < 1.0


def test_single_rtl_line_is_right_aligned_unless_centred():
    from doctranslate.pdf.group import align_of

    assert align_of(RawBlock(0, [_row(430, 523, 100)]), 595, rtl=True) == "right"
    assert align_of(RawBlock(0, [_row(250, 345, 100)]), 595, rtl=True) == "center"
    assert align_of(RawBlock(0, [_row(72, 165, 100)]), 595) == "left"


def test_width_fit_for_nastaliq_fonts_is_fixed():
    # Nastaliq sizes run large next to Latin text, and widths cannot be compared across scripts
    from doctranslate.pdf.reader import NASTALIQ_FIT, width_fit

    assert width_fit("UrduTypesetting", 0, 0) == NASTALIQ_FIT == 0.75
    assert width_fit("JameelNooriNastaleeq", 0, 0) == 0.75
    assert width_fit("Calibri", 86.0, 100.0) == 0.86
    assert width_fit("Calibri", 50.0, 100.0) == 0.8
    assert width_fit("Arial", 0, 0) == 1.0


def test_row_pieces_are_not_joined_across_a_cell_border(tmp_path):
    # two table cells on one baseline, a short gap with a vertical rule in it: two lines, not one
    import pymupdf
    from doctranslate.pdf.extract import page_lines
    from tests.helpers.pdf_factory import _new, _save
    doc = _new()
    page = doc[0]
    page.insert_text((72, 100), "Applicant name", fontsize=11, fontname="helv")
    page.draw_line((152, 85), (152, 105))
    page.insert_text((158, 100), "Ahmed Khan of Lahore", fontsize=11, fontname="helv")
    page = pymupdf.open(_save(doc, tmp_path / "cells.pdf"))[0]
    assert [ln.text.strip() for ln in page_lines(page)] == ["Applicant name", "Ahmed Khan of Lahore"]


GOOD = " This paragraph is ordinary text that reads normally and goes on for a while longer than that."


def test_one_unmapped_span_makes_the_block_unreadable():
    # a phrase in a font without a Unicode map, inside a long readable paragraph: the block share stays low,
    # but sending the garbage to the model would print nonsense in its place
    from doctranslate.pdf.group import unreadable_block
    for garbage in ("����", "", "*O\x03SKVZ\x03LWK"):
        line = Line([_span(garbage, "Broken", 72), _span(GOOD, "Helvetica", 120)], (72, 90, 500, 102), True, 0)
        assert unreadable_block(RawBlock(0, [line])), repr(garbage)
    one_icon = Line([_span("", "Icons", 72), _span(GOOD, "Helvetica", 80)], (72, 90, 500, 102), True, 0)
    assert not unreadable_block(RawBlock(0, [one_icon]))
