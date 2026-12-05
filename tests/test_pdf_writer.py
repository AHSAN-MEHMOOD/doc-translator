from pathlib import Path

import pymupdf
import pytest

from doctranslate.inline import plain_text
from doctranslate.model import BlockStatus
from doctranslate.pdf.reader import read_pdf
from doctranslate.pdf.writer import write_pdf
from tests.helpers.pdf_factory import PARA_1, _lines, _new, _save, rotated_page_pdf, simple_pdf, table_pdf, tight_pdf


def _fix_tags(text):
    for a, b in (("<G", "<g"), ("</G", "</g"), ("<X", "<x"), ("&AMP;", "&amp;"), ("&LT;", "&lt;"), ("&GT;", "&gt;")):
        text = text.replace(a, b)
    return text


def translate_by_hand(src: Path, tmp_path: Path, only=None, fail=(), mutate=str.upper):
    """Read, give every chosen block an uppercase 'translation', write. Returns (out, doc, session)."""
    doc, s = read_pdf(src, "en", "fr")
    for i, b in enumerate(doc.blocks):
        if i in fail:
            b.status, b.target, b.error = BlockStatus.FAILED, b.source, "test"
        elif only is None or i in only:
            b.status, b.target = BlockStatus.TRANSLATED, _fix_tags(mutate(b.source))
        else:
            b.status, b.target = BlockStatus.SKIPPED, b.source
    out = tmp_path / f"{src.stem}.out.pdf"
    write_pdf(doc, s, out)
    return out, doc, s


def test_writer_replaces_text_and_keeps_pages(tmp_path):
    src = simple_pdf(tmp_path)
    out, _, s = translate_by_hand(src, tmp_path)
    a, b = pymupdf.open(src), pymupdf.open(out)
    assert b.page_count == a.page_count == s.pages_out and b[0].rect == a[0].rect
    txt = b[0].get_text()
    assert "INTRODUCTION" in txt and "Introduction" not in txt
    assert "THE FINAL FIGURES ARE PUBLISHED ON OUR WEBSITE" in " ".join(txt.split())


def _first_span(path, text):
    for b in pymupdf.open(path)[0].get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            for sp in ln["spans"]:
                if sp["text"].startswith(text):
                    return sp
    raise AssertionError(text)


def test_writer_places_first_baseline_where_it_was(tmp_path):
    src = simple_pdf(tmp_path)
    out, doc, s = translate_by_hand(src, tmp_path, mutate=lambda t: t)  # same text: it fits at full size
    for word in ("Introduction", "This report"):
        new, old = _first_span(out, word), _first_span(src, word)
        assert "Noto" in new["font"]
        assert abs(new["origin"][1] - old["origin"][1]) < 1.0 and abs(new["origin"][0] - old["origin"][0]) < 1.5
        assert abs(new["size"] - old["size"]) <= 0.1 * old["size"]  # Noto runs a little wider than Helvetica


def test_writer_keeps_first_baseline_when_shrinking(tmp_path):
    src = simple_pdf(tmp_path)
    # upper case runs longer, and the next paragraph leaves no room below: the first paragraph is shrunk
    # (the one-line heading "INTRODUCTION" widens into its free row instead)
    out, doc, s = translate_by_hand(src, tmp_path)
    para = next(b for b in doc.blocks if plain_text(b.source).startswith("This report"))
    assert any(e.block_id == para.id and e.step == "shrunk" for e in s.overflow)
    new, old = _first_span(out, "THIS REPORT"), _first_span(src, "This report")
    assert new["size"] < old["size"] and abs(new["origin"][1] - old["origin"][1]) < 1.0
    head = _first_span(out, "INTRODUCTION")
    assert abs(head["size"] - _first_span(src, "Introduction")["size"]) <= 0.1 * head["size"]


def test_writer_keeps_list_markers_and_drawings(tmp_path):
    out, _, _ = translate_by_hand(simple_pdf(tmp_path), tmp_path)
    assert pymupdf.open(out)[0].get_text().count("•") == 3
    src = table_pdf(tmp_path)
    out, _, _ = translate_by_hand(src, tmp_path)
    assert len(pymupdf.open(out)[0].get_drawings()) == len(pymupdf.open(src)[0].get_drawings())
    assert "ROW 2 COLUMN 3" in pymupdf.open(out)[0].get_text()


def test_writer_keeps_neighbouring_untranslated_text(tmp_path):
    out, doc, _ = translate_by_hand(tight_pdf(tmp_path), tmp_path, only={0})
    txt = " ".join(pymupdf.open(out)[0].get_text().split())
    assert "Second paragraph stays exactly as it was Second paragraph second line" in txt
    assert "FIRST PARAGRAPH LINE ONE" in txt and "First paragraph" not in txt


def test_writer_restores_uri_link(tmp_path):
    out, doc, s = translate_by_hand(simple_pdf(tmp_path), tmp_path)
    links = pymupdf.open(out)[0].get_links()
    assert links and all(lk.get("uri") == "https://example.org/results" for lk in links)  # old one gone, new set
    assert len(links) == 1  # one link over "our website", not one per word
    para = next(b for b in doc.blocks if "website" in plain_text(b.source))
    assert all(lk["from"].intersects(pymupdf.Rect(s.geo[para.id].box)) for lk in links)


def test_writer_failed_block_keeps_original(tmp_path):
    out, _, _ = translate_by_hand(simple_pdf(tmp_path), tmp_path, fail={1})
    txt = pymupdf.open(out)[0].get_text()
    assert "This report describes the work" in txt and "THIS REPORT DESCRIBES" not in txt


def test_writer_uses_matching_family(tmp_path):
    doc = _new()
    _lines(doc[0], 72, 100, ["A serif paragraph set in Times for the test."], font="tiro")
    src = _save(doc, tmp_path / "serif.pdf")
    out, _, _ = translate_by_hand(src, tmp_path)
    assert any("Noto Serif" in f[3] for f in pymupdf.open(out)[0].get_fonts())


def _visual_lines(path):
    page = pymupdf.open(path)[0]
    m = page.rotation_matrix
    out = []
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            d = pymupdf.Point(ln["dir"]) * m - pymupdf.Point(0, 0) * m
            out.append(("".join(s["text"] for s in ln["spans"]), pymupdf.Rect(ln["bbox"]) * m, d))
    return page, out


@pytest.mark.parametrize("rotation", [90, 270])
def test_writer_handles_rotated_page(tmp_path, rotation):
    # upright text on a landscape (/Rotate) page is translated and set upright in the same place
    src = rotated_page_pdf(tmp_path, rotation)
    out, doc, s = translate_by_hand(src, tmp_path)
    assert s.kept["rotated"] == 0 and len(doc.blocks) == 1
    _, before = _visual_lines(src)
    page, after = _visual_lines(out)
    first_src = next(r for t, r, _ in before if t.startswith("This report"))
    first_out = next((r, d) for t, r, d in after if t.startswith("THIS REPORT"))
    assert abs(first_out[1].x - 1) < 0.01  # reads left to right on screen
    assert abs(first_out[0].x0 - first_src.x0) < 3 and abs(first_out[0].y0 - first_src.y0) < 4
    assert "This report" not in page.get_text() and page.rotation == rotation


def test_sideways_text_on_rotated_page_is_kept(tmp_path):
    from tests.helpers.pdf_factory import sideways_text_pdf

    doc, s = read_pdf(sideways_text_pdf(tmp_path), "en", "fr")
    assert not doc.blocks and s.kept["rotated"] == 3


def test_writer_subsets_fonts(tmp_path):
    out, _, _ = translate_by_hand(simple_pdf(tmp_path), tmp_path)
    assert out.stat().st_size < 300_000


def test_writer_never_drops_wrapped_lines(tmp_path):
    out, doc, _ = translate_by_hand(table_pdf(tmp_path), tmp_path)
    txt = " ".join(pymupdf.open(out)[0].get_text().split())
    assert all(f"ROW {r} COLUMN {c}" in txt for r in range(1, 4) for c in range(1, 4))


def test_block_css_declares_only_the_faces_the_block_uses():
    # every @font-face is loaded on each layout (~2 ms a face): declaring all ten made writing a page take seconds
    from doctranslate.pdf.session import BlockGeo, SpanStyle
    from doctranslate.pdf.writer import block_css

    base = SpanStyle("Helvetica", 10.0, 0, False, False, False, "sans")
    italic = SpanStyle("Helvetica-Oblique", 10.0, 0, False, True, False, "sans")
    css = block_css(BlockGeo(0, (0, 0, 100, 20), [], base, {1: italic}))
    assert css.count("@font-face") == 2
    assert "NotoSans-Regular.ttf" in css and "NotoSans-Italic.ttf" in css
    assert "Serif" not in css


def test_best_scale_finds_nearly_the_largest_scale_that_fits():
    from doctranslate.pdf.session import BlockGeo, SpanStyle
    from doctranslate.pdf.writer import best_scale, block_css, needed_height

    geo = BlockGeo(0, (0, 0, 200, 60), [], SpanStyle("Times", 10.0, 0, False, False, False, "serif"), {}, lines=4)
    html, css = "<p>" + "LOREM IPSUM DOLOR SIT AMET " * 12 + "</p>", block_css(geo)
    s = best_scale(html, css, 200, 60, 0.05)
    assert s is not None and s < 1

    def fits(x):
        return needed_height(html, css, 200 / x) * x <= 60.01

    assert fits(s)
    assert not fits(min(1.0, s * 1.03))


def test_erase_uses_one_rectangle_per_line(tmp_path):
    src = simple_pdf(tmp_path)
    _, session = read_pdf(src, "en", "fr")
    for geo in session.geo.values():
        assert len(geo.span_rects) <= geo.lines


def test_writer_keeps_link_colour_and_adds_no_underline(tmp_path):
    # MuPDF styles <a> blue and underlined, and ignores stylesheet rules (even color: inherit) for it;
    # a block that is a link as a whole (a URL in a page header) must keep its own colour
    doc = _new()
    page = doc[0]
    page.insert_text((72, 100), "www.example.org/reports", fontsize=11, fontname="helv", color=(0, 0.5, 0))
    w = pymupdf.get_text_length("www.example.org/reports", "helv", 11)
    page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 91, 72 + w, 103), "uri": "https://example.org"})
    out, _, _ = translate_by_hand(_save(doc, tmp_path / "hdr.pdf"), tmp_path)
    page = pymupdf.open(out)[0]
    sp = _first_span(out, "WWW.EXAMPLE")
    assert sp["color"] == 0x008000
    box = pymupdf.Rect(sp["bbox"]) + (0, 0, 0, 4)
    assert not [d for d in page.get_drawings() if d["rect"].height < 2 and d["rect"].intersects(box)]
    assert page.get_links()


def test_widest_word_keeps_no_break_spaces_and_runs_across_tags():
    # the layout cannot break at U+00A0 nor between "ELEVATION" and its footnote mark: one word for the bound
    from doctranslate.pdf.fonts import font_for
    from doctranslate.pdf.session import BlockGeo, SpanStyle
    from doctranslate.pdf.writer import widest_word

    base = SpanStyle("Helvetica-Bold", 10.0, 0, True, False, False, "sans")
    sup = SpanStyle("Helvetica", 8.0, 0, False, False, True, "sans")
    geo = BlockGeo(0, (0, 0, 100, 12), [], base, {1: sup})
    bold = font_for("sans", True, False)
    alone = bold.text_length("HIGHEST\xa0ELEVATION", fontsize=10)
    assert widest_word("HIGHEST\xa0ELEVATION<g1>[B]</g1>", geo) > alone + 5


def test_writer_restores_internal_links(tmp_path):
    # citation and table-of-contents links point inside the document (GOTO / named destinations)
    doc = _new(2)
    page = doc[0]
    _lines(page, 72, 100, ["See the results in section two for the figures that the teams measured."])
    w = pymupdf.get_text_length("See the results in ", "helv", 11)
    hit = pymupdf.Rect(72 + w, 91, 72 + w + 60, 103)
    page.insert_link({"kind": pymupdf.LINK_GOTO, "from": hit, "page": 1, "to": pymupdf.Point(72, 300)})
    _lines(doc[1], 72, 300, ["Section two describes what the teams measured in each district."])
    out, _, s = translate_by_hand(_save(doc, tmp_path / "goto.pdf"), tmp_path)
    links = pymupdf.open(out)[0].get_links()
    assert [lk["kind"] for lk in links] == [pymupdf.LINK_GOTO]
    assert links[0]["page"] == 1 and abs(links[0]["to"].y - 300) < 1
    assert links[0]["from"].intersects(pymupdf.Rect(s.geo["p1-b0"].box))


def test_writer_keeps_kept_text_that_crosses_a_translated_block(tmp_path):
    # a diagonal watermark is kept (not horizontal); erasing the paragraph under it must not take its letters
    doc = _new()
    page = doc[0]
    _lines(page, 72, 100, PARA_1)
    page.insert_text((120, 140), "DRAFT COPY", fontsize=40, fontname="helv", color=(0.7, 0.7, 0.7),
                     morph=(pymupdf.Point(120, 140), pymupdf.Matrix(-20)))
    out, _, s = translate_by_hand(_save(doc, tmp_path / "wm.pdf"), tmp_path, mutate=lambda t: t.lower())
    assert s.kept["rotated"] == 1
    assert "DRAFT COPY" in pymupdf.open(out)[0].get_text()
    assert any("kept text" in w for w in s.warnings)
