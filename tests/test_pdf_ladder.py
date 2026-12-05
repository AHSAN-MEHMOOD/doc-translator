"""Overflow ladder (M2 design §5.5 step 3): original size, shrunk, tightened, grown, forced. Never truncated."""

import pymupdf

from doctranslate.model import Block, BlockKind, BlockStatus, Document
from doctranslate.pdf.session import BlockGeo, OverflowEvent, PdfSession, SpanStyle
from doctranslate.pdf.writer import block_css, build_html, fit_block, free_below, needed_height
from doctranslate.languages import get_language
from doctranslate.qa import build_report
from doctranslate.translate.engine import EngineStats
from tests.helpers.pdf_factory import simple_pdf

SIZE = 10.0
WORDS = "alpha beta gamma delta epsilon zeta theta iota kappa lambda omicron sigma upsilon omega".split()


def _geo(lines: int, line_height: float, y0: float = 100.0, width: float = 200.0) -> BlockGeo:
    base = SpanStyle("Times-Roman", SIZE, 0, False, False, False, "serif")
    h = lines * line_height * SIZE
    box = (72.0, y0, 72.0 + width, y0 + h)
    return BlockGeo(0, box, [box], base, {}, align="left", line_height=line_height, baseline=y0 + 0.8 * SIZE,
                    lines=lines)


def _text(geo: BlockGeo, lines: int) -> str:
    """Shortest text that takes ``lines`` lines at full size and the block's line height."""
    css = block_css(geo)
    width = geo.box[2] - geo.box[0] + 1
    words: list[str] = []
    while True:
        words.append(WORDS[len(words) % len(WORDS)])
        h = needed_height(build_html(" ".join(words), geo), css, width)
        if h > (lines - 0.5) * geo.line_height * SIZE:
            return " ".join(words)


def _page():
    return pymupdf.open().new_page(width=595, height=842)


def test_ladder_fits_at_original_size_without_event():
    geo = _geo(3, 1.2)
    rect, ev = fit_block(_page(), geo, build_html(_text(geo, 3), geo), [], 780)
    assert ev is None
    assert rect[3] <= geo.box[3] + 1


def test_ladder_shrinks_before_anything_else():
    geo = _geo(3, 1.2)
    _, ev = fit_block(_page(), geo, build_html(_text(geo, 4), geo), [], 780)  # a third longer: needs ~87%
    assert ev.step == "shrunk" and 0.75 <= ev.scale < 1


def test_ladder_tightens_line_height_when_shrink_is_not_enough():
    geo = _geo(3, 1.6)
    _, ev = fit_block(_page(), geo, build_html(_text(geo, 6), geo), [], 780)  # shrinking alone would need ~71%
    assert ev.step == "tightened" and 0.75 <= ev.scale <= 1


def test_ladder_grows_into_free_space_below():
    geo = _geo(3, 1.0)
    rect, ev = fit_block(_page(), geo, build_html(_text(geo, 9), geo), [], 780)
    assert ev.step == "grown" and ev.scale >= 0.75
    assert rect[3] > geo.box[3]


def test_ladder_does_not_grow_into_obstacle():
    geo = _geo(3, 1.0)
    below = (60.0, geo.box[3] + 2, 300.0, geo.box[3] + 40)
    rect, ev = fit_block(_page(), geo, build_html(_text(geo, 9), geo), [below], 780)
    assert ev.step == "forced"
    assert rect[3] <= below[1] + 0.01


def test_free_below_ignores_obstacles_beside_or_around_the_box():
    box = (100.0, 100.0, 200.0, 130.0)
    beside = (210.0, 140.0, 300.0, 160.0)  # no horizontal overlap
    around = (90.0, 90.0, 210.0, 400.0)  # a panel behind the text
    under = (150.0, 300.0, 400.0, 320.0)
    assert free_below(box, [beside, around, under], 780) == 300.0
    assert free_below(box, [], 780) == 780
    cell = (90.0, 95.0, 210.0, 250.0)  # a table cell (or panel) border: the text stays inside it
    assert free_below(box, [cell, under], 780) == 250.0


def test_ladder_forced_below_half_is_needs_review(tmp_path):
    geo = _geo(1, 1.2)
    page = _page()
    _, ev = fit_block(page, geo, build_html(_text(_geo(6, 1.2), 6), geo), [(60, geo.box[3] + 1, 300, 300)], 780,
                      block_id="p1-b0")
    assert ev.step == "forced" and ev.scale < 0.5
    s = PdfSession(path=tmp_path / "x.pdf", page_count=1, overflow=[ev], pages_out=1)
    doc = Document(format="pdf", source_lang="en", target_lang="fr",
                   blocks=[Block(id="p1-b0", kind=BlockKind.PARAGRAPH, source="a", target="b",
                                 status=BlockStatus.TRANSLATED)])
    r = build_report(doc, EngineStats(translated=1), get_language("fr"), [], pdf_info=s.qa_info())
    issue = next(i for i in r.issues if i["type"] == "needs_review")
    assert issue["block_id"] == "p1-b0" and "%" in issue["detail"]


def test_ladder_never_truncates():
    geo = _geo(1, 1.2)
    page = _page()
    text = _text(_geo(6, 1.2), 6)
    fit_block(page, geo, build_html(text, geo), [(60, geo.box[3] + 1, 300, 300)], 780)
    assert page.get_text().split() == text.split()


def test_report_pdf_section(tmp_path):
    from tests.test_pdf_writer import translate_by_hand

    out, doc, s = translate_by_hand(simple_pdf(tmp_path), tmp_path)
    r = build_report(doc, EngineStats(), get_language("fr"), [], pdf_info=s.qa_info())
    assert r.pdf["pages_in"] == r.pdf["pages_out"] == 1
    assert "overflow" in r.pdf and r.pdf["kept"] == {"rotated": 0, "in_image": 0}
    assert '"pdf"' in r.to_json()
    assert build_report(doc, EngineStats(), get_language("fr"), []).pdf is None


def test_single_line_widens_into_free_space_on_its_row_before_shrinking():
    geo = _geo(1, 1.2, width=100)
    from doctranslate.pdf.fonts import font_for

    font, words = font_for("serif", False, False), []
    while font.text_length(" ".join(words), fontsize=SIZE) < 130:
        words.append(WORDS[len(words) % len(WORDS)])
    wide = build_html(" ".join(words), geo)  # about 1.3 × the box width
    rect, ev = fit_block(_page(), geo, wide, [], 780, text_x=(72, 523))
    assert ev is None and rect[2] > geo.box[2]
    neighbour = (geo.box[2] + 25, geo.box[1], 400, geo.box[3])  # something else on the same row
    rect, ev = fit_block(_page(), geo, wide, [neighbour], 780, text_x=(72, 523))
    assert ev is not None and geo.box[2] + 1 < rect[2] <= neighbour[0] - SIZE + 0.01  # gutter kept clear


def test_ladder_starts_at_the_width_fit_size():
    import dataclasses

    geo = dataclasses.replace(_geo(3, 1.2), fit=0.9)
    page = _page()
    rect, ev = fit_block(page, geo, build_html(_text(_geo(3, 1.2), 3), geo), [], 780)
    assert ev is None
    sizes = {round(s["size"], 1) for b in page.get_text("dict")["blocks"] for ln in b["lines"] for s in ln["spans"]}
    assert sizes == {9.0}


def test_rtl_source_right_aligned_block_is_set_left_in_ltr_target():
    # an Arabic heading sits at the right edge; its English translation starts at the left margin
    import dataclasses

    geo = dataclasses.replace(_geo(1, 1.2), box=(430.0, 100.0, 523.0, 112.0), span_rects=[(430.0, 100.0, 523.0, 112.0)],
                              align="right", rtl=True)
    page = _page()
    fit_block(page, geo, build_html("Preamble", geo), [], 780, text_x=(72, 523))
    span = page.get_text("dict")["blocks"][0]["lines"][0]["spans"][0]
    assert span["bbox"][0] < 80


def test_reader_marks_rtl_blocks():
    from tests.helpers.pdf_factory import simple_pdf
    from doctranslate.pdf.reader import read_pdf

    from pathlib import Path
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        _, s = read_pdf(simple_pdf(Path(d)), "en", "fr")
    assert not any(g.rtl for g in s.geo.values())


def test_rtl_source_line_height_is_capped_for_latin_text():
    # Nastaliq leading (~2x the size) would leave English double-spaced
    import dataclasses

    from doctranslate.pdf.writer import line_height_for

    geo = dataclasses.replace(_geo(3, 2.0), rtl=True)
    assert line_height_for(geo) == 1.3
    assert line_height_for(_geo(3, 2.0)) == 2.0


def _one_path_table(page):
    """A 2×2 table drawn as ONE path (outer box plus inner rules), as many generators do."""
    sh = page.new_shape()
    sh.draw_rect(pymupdf.Rect(60, 90, 400, 200))
    sh.draw_line((180, 90), (180, 200))
    sh.draw_line((60, 125), (400, 125))
    sh.finish(color=(0, 0, 0), width=0.5)
    sh.commit()


def test_widening_and_growing_stay_inside_the_table_cell():
    from doctranslate.pdf.fonts import font_for
    from doctranslate.pdf.writer import _page_obstacles

    page = _page()
    _one_path_table(page)
    obstacles = _page_obstacles(page)
    geo = _geo(1, 1.2, y0=100, width=100)  # a label in the top-left cell: x 72-172, cell ends at x 180, y 125
    font, words = font_for("serif", False, False), []
    while font.text_length(" ".join(words), fontsize=SIZE) < 160:
        words.append(WORDS[len(words) % len(WORDS)])
    rect, _ = fit_block(page, geo, build_html(" ".join(words), geo), obstacles, 780, text_x=(60, 523))
    assert rect[2] <= 180 and rect[3] <= 125 + 0.5
    geo2 = _geo(1, 1.2, y0=100, width=100)
    rect, ev = fit_block(_page(), geo2, build_html(_text(geo2, 1) + " " + " ".join(WORDS * 2), geo2),
                         obstacles, 780, text_x=(60, 523))
    assert rect[3] <= 125 + 0.5 and rect[2] <= 180
