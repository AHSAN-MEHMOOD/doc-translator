from doctranslate.inline import plain_text
from doctranslate.model import BlockKind
from doctranslate.pdf.reader import read_pdf
from tests.helpers.pdf_factory import captions_footnotes_pdf, multipage_pdf, simple_pdf, table_pdf


def _kinds(doc):
    return {plain_text(b.source): b.kind for b in doc.blocks}


def test_headers_and_footers_detected_on_repeat(tmp_path):
    doc, _ = read_pdf(multipage_pdf(tmp_path, n=3), "en", "fr")
    kinds = _kinds(doc)
    assert kinds["ACME Annual Report"] == BlockKind.HEADER
    assert kinds["Page 2"] == BlockKind.FOOTER
    assert kinds["Body text of page number 2 explains the programme results in some detail for the readers of this "
                 "annual report."] == BlockKind.PARAGRAPH


def test_single_page_has_no_header(tmp_path):
    doc, _ = read_pdf(simple_pdf(tmp_path), "en", "fr")
    assert BlockKind.HEADER not in _kinds(doc).values()


def test_heading_level_by_size(tmp_path):
    doc, _ = read_pdf(simple_pdf(tmp_path), "en", "fr")
    h = doc.blocks[0]
    assert h.kind == BlockKind.HEADING and h.level == 1
    assert doc.blocks[1].kind == BlockKind.PARAGRAPH


def test_list_marker_kept_out_of_text(tmp_path):
    doc, s = read_pdf(simple_pdf(tmp_path), "en", "fr")
    items = [b for b in doc.blocks if b.kind == BlockKind.LIST_ITEM]
    assert len(items) == 3 and all(s.geo[b.id].marker == "•" for b in items)
    assert [plain_text(b.source) for b in items] == [
        "Clean water for every school", "Training for local health staff", "Emergency shelter kits"]
    for b in items:
        g = s.geo[b.id]
        assert all(r[0] > g.box[0] + 5 for r in g.span_rects)  # the bullet is not among the erased rects


def test_table_cells_kind(tmp_path):
    doc, _ = read_pdf(table_pdf(tmp_path), "en", "fr")
    assert {b.kind for b in doc.blocks} == {BlockKind.TABLE_CELL}


def test_caption_next_to_image(tmp_path):
    doc, _ = read_pdf(captions_footnotes_pdf(tmp_path), "en", "fr")
    assert _kinds(doc)["Figure 1: Water points built in 2024"] == BlockKind.CAPTION


def test_footnote_small_bottom_text(tmp_path):
    doc, _ = read_pdf(captions_footnotes_pdf(tmp_path), "en", "fr")
    assert _kinds(doc)["1 Source: district water office records for the year."] == BlockKind.FOOTNOTE


def test_header_whose_parts_swap_sides_is_detected(tmp_path):
    from tests.helpers.pdf_factory import alternating_header_pdf
    doc, _ = read_pdf(alternating_header_pdf(tmp_path), "en", "fr")
    assert [b.kind for b in doc.blocks if "Transforming" in plain_text(b.source)] == [BlockKind.HEADER] * 5
