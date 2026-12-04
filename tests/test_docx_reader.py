import re

from doctranslate.docx.reader import read_docx
from doctranslate.inline import plain_text
from doctranslate.model import BlockKind
from tests.helpers.docx_factory import alternate_content_doc, rich_doc, simple_doc, split_runs_doc


def _by_text(doc, needle):
    return next(b for b in doc.blocks if needle in plain_text(b.source))


def test_reader_extracts_heading_list_and_bold_group(tmp_path):
    doc, _ = read_docx(simple_doc(tmp_path), "en", "ur")
    assert doc.format == "docx" and doc.source_lang == "en" and doc.target_lang == "ur"
    heading = _by_text(doc, "Title text")
    assert heading.kind == BlockKind.HEADING and heading.level == 1
    assert _by_text(doc, "Bullet one").kind == BlockKind.LIST_ITEM
    assert _by_text(doc, "Plain paragraph").kind == BlockKind.PARAGRAPH
    assert _by_text(doc, "bold").source == "This is <g1>bold</g1> text."


def test_reader_merges_runs_with_same_formatting(tmp_path):
    doc, _ = read_docx(split_runs_doc(tmp_path), "en", "ur")
    assert doc.blocks[0].source == "This is important text"


def test_reader_finds_text_in_headers_footnotes_nested_tables_textboxes(tmp_path):
    doc, _ = read_docx(rich_doc(tmp_path), "en", "ur")
    expected = {
        "Header text": BlockKind.HEADER,
        "Footer text": BlockKind.FOOTER,
        "Nested cell": BlockKind.TABLE_CELL,
        "Cell A": BlockKind.TABLE_CELL,
        "Footnote text": BlockKind.FOOTNOTE,
        "Box text": BlockKind.TEXTBOX,
    }
    for text, kind in expected.items():
        assert _by_text(doc, text).kind == kind, text


def test_reader_skips_footnote_separators_and_has_no_empty_blocks(tmp_path):
    doc, _ = read_docx(rich_doc(tmp_path), "en", "ur")
    assert all(b.source.strip() for b in doc.blocks)
    assert len([b for b in doc.blocks if b.kind == BlockKind.FOOTNOTE]) == 1


def test_reader_turns_tabs_fields_and_footnote_refs_into_atoms(tmp_path):
    doc, session = read_docx(rich_doc(tmp_path), "en", "ur")
    assert re.fullmatch(r"Name:<x\d+/>Ali Khan", _by_text(doc, "Name:").source)
    page = _by_text(doc, "of the report")
    assert re.fullmatch(r"Page <x\d+/> of the report", page.source)  # whole field is one atom
    assert all("PAGE" not in b.source for b in doc.blocks)
    assert re.search(r"source<x\d+/> and more", _by_text(doc, "A claim").source)
    assert re.fullmatch(r"<x\d+/> Footnote text", _by_text(doc, "Footnote text").source)
    box_owner = _by_text(doc, "Before box")
    assert re.fullmatch(r"Before box <x\d+/>", box_owner.source)


def test_reader_hyperlink_becomes_group_with_hyperlink(tmp_path):
    doc, session = read_docx(rich_doc(tmp_path), "en", "ur")
    b = _by_text(doc, "example link")
    assert re.fullmatch(r"Please visit <g(\d+)>our example link</g\1> today for more details\.", b.source)
    h = session.handles[b.id]
    linked = [g for g in h.groups.values() if g.hyperlink is not None]
    assert len(linked) == 1 and len(linked[0].hyperlink) == 0  # attribute-only copy


def test_reader_translates_textbox_choice_once_and_warns_about_fallback(tmp_path):
    doc, session = read_docx(alternate_content_doc(tmp_path), "en", "ur")
    assert len([b for b in doc.blocks if "Shape text" in b.source]) == 1
    assert any("fallback" in w for w in session.warnings)


def test_reader_no_fallback_warning_for_plain_footnote_separators(tmp_path):
    _, session = read_docx(rich_doc(tmp_path), "en", "ur")
    assert not any("fallback" in w for w in session.warnings)


def test_block_ids_are_unique_and_stable(tmp_path):
    path = rich_doc(tmp_path)
    ids1 = [b.id for b in read_docx(path, "en", "ur")[0].blocks]
    ids2 = [b.id for b in read_docx(path, "en", "ur")[0].blocks]
    assert ids1 == ids2 and len(set(ids1)) == len(ids1)
    assert any(i.startswith("hdr") for i in ids1) and any(i.startswith("fn") for i in ids1)
