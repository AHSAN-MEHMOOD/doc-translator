import docx
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Pt

from doctranslate.docx.direction import is_on
from doctranslate.docx.reader import read_docx
from doctranslate.docx.writer import write_docx
from doctranslate.inline import plain_text
from doctranslate.model import BlockStatus
from tests.helpers.docx_factory import rich_doc, simple_doc

W = nsdecls("w")


def _block(doc, needle):
    return next(b for b in doc.blocks if needle in plain_text(b.source))


def _set(block, target):
    block.target, block.status = target, BlockStatus.TRANSLATED


def _para(d, needle):
    return next(p for p in d.paragraphs if needle in p.text)


def _ppr_flag(p, tag):
    ppr = p._p.pPr
    return ppr is not None and is_on(ppr.find(qn(tag)))


def _rpr(run):
    return run._r.find(qn("w:rPr"))


def test_rtl_target_sets_bidi_and_run_rtl(tmp_path):
    doc, s = read_docx(simple_doc(tmp_path), "en", "ur")
    _set(_block(doc, "bold"), "سلام <g1>Acme</g1> 2026")
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    p = _para(docx.Document(out), "سلام")
    assert _ppr_flag(p, "w:bidi")
    urdu_run = next(r for r in p.runs if "سلام" in r.text)
    acme_run = next(r for r in p.runs if r.text == "Acme")
    rpr = _rpr(urdu_run)
    assert is_on(rpr.find(qn("w:rtl")))
    assert rpr.find(qn("w:rFonts")).get(qn("w:cs")) == "Noto Nastaliq Urdu"
    assert rpr.find(qn("w:lang")).get(qn("w:bidi")) == "ur-PK"
    assert not is_on(_rpr(acme_run).find(qn("w:rtl")))


def test_rtl_target_copies_bold_italic_size_to_complex_script(tmp_path):
    d = docx.Document()
    p = d.add_paragraph()
    r = p.add_run("Strong words")
    r.bold, r.italic, r.font.size = True, True, Pt(14)
    path = tmp_path / "fmt.docx"
    d.save(path)
    doc, s = read_docx(path, "en", "ar")
    _set(doc.blocks[0], "كلمات قوية")
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    rpr = _rpr(_para(docx.Document(out), "كلمات").runs[0])
    assert is_on(rpr.find(qn("w:bCs"))) and is_on(rpr.find(qn("w:iCs")))
    assert rpr.find(qn("w:szCs")).get(qn("w:val")) == "28"
    assert rpr.find(qn("w:rFonts")).get(qn("w:cs")) == "Noto Naskh Arabic"


def test_rtl_target_sets_table_bidivisual_and_section_bidi(tmp_path):
    doc, s = read_docx(rich_doc(tmp_path), "en", "ur")
    _set(_block(doc, "Cell A"), "خانہ")
    _set(_block(doc, "Nested cell"), "اندرونی")
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    d = docx.Document(out)
    outer = d.tables[0]._tbl
    inner = d.tables[0].cell(1, 1).tables[0]._tbl
    for tbl in (outer, inner):
        assert is_on(tbl.tblPr.find(qn("w:bidiVisual")))
    assert all(is_on(sp.find(qn("w:bidi"))) for sp in d.element.body.iter(qn("w:sectPr")))


def test_alignment_value_is_kept_because_word_reads_it_logically_in_rtl(tmp_path):
    # Verified with Word: in a bidi paragraph jc="right" renders on the LEFT (mirrored), center stays center.
    d = docx.Document()
    d.add_paragraph("Right aligned").alignment = 2
    d.add_paragraph("Centered").alignment = 1
    path = tmp_path / "align.docx"
    d.save(path)
    doc, s = read_docx(path, "en", "ur")
    _set(doc.blocks[0], "دائیں")
    _set(doc.blocks[1], "درمیان")
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    d2 = docx.Document(out)
    for needle, jc in [("دائیں", "right"), ("درمیان", "center")]:
        p = _para(d2, needle)
        assert _ppr_flag(p, "w:bidi") and p._p.pPr.find(qn("w:jc")).get(qn("w:val")) == jc


def _rtl_source_doc(tmp_path):
    d = docx.Document()
    body = d.element.body
    body.insert(0, parse_xml(
        f'<w:p {W}><w:pPr><w:bidi/></w:pPr><w:r><w:rPr><w:rtl/><w:lang w:bidi="ur-PK"/></w:rPr>'
        '<w:t>یہ ایک جملہ ہے</w:t></w:r></w:p>'
    ))
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text = "خانہ"
    t._tbl.tblPr.append(parse_xml(f'<w:bidiVisual {W}/>'))
    sect = body.find(qn("w:sectPr"))
    sect.append(parse_xml(f'<w:bidi {W}/>'))
    path = tmp_path / "rtl_src.docx"
    d.save(path)
    return path


def test_ltr_target_from_rtl_source_turns_direction_off(tmp_path):
    doc, s = read_docx(_rtl_source_doc(tmp_path), "ur", "en")
    _set(_block(doc, "جملہ"), "This is a sentence")
    _set(_block(doc, "خانہ"), "Cell")
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    d = docx.Document(out)
    p = _para(d, "This is a sentence")
    assert not _ppr_flag(p, "w:bidi")
    rpr = _rpr(p.runs[0])
    assert not is_on(rpr.find(qn("w:rtl"))) and rpr.find(qn("w:lang")).get(qn("w:val")) == "en-US"
    assert not is_on(d.tables[0]._tbl.tblPr.find(qn("w:bidiVisual")))
    assert not is_on(d.element.body.find(qn("w:sectPr")).find(qn("w:bidi")))


def test_untranslated_paragraphs_direction_untouched(tmp_path):
    doc, s = read_docx(simple_doc(tmp_path), "en", "ur")
    failed = _block(doc, "Plain paragraph")
    failed.status, failed.target = BlockStatus.FAILED, failed.source
    _set(_block(doc, "bold"), "سلام")
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    p = _para(docx.Document(out), "Plain paragraph")
    assert not _ppr_flag(p, "w:bidi") and all(not is_on((_rpr(r) or p._p).find(qn("w:rtl"))) for r in p.runs)


def test_skipped_paragraphs_follow_target_direction(tmp_path):
    d = docx.Document()
    d.add_paragraph("Annual licence")
    d.add_paragraph("250,000")
    path = tmp_path / "num.docx"
    d.save(path)
    doc, s = read_docx(path, "en", "ur")
    _set(doc.blocks[0], "سالانہ لائسنس")
    doc.blocks[1].status, doc.blocks[1].target = BlockStatus.SKIPPED, doc.blocks[1].source
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    assert _ppr_flag(_para(docx.Document(out), "250,000"), "w:bidi")


def test_rtl_target_replaces_theme_complex_script_fonts_in_styles(tmp_path):
    doc, s = read_docx(simple_doc(tmp_path), "en", "ur")
    _set(_block(doc, "Title text"), "عنوان")
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    styles = docx.Document(out).styles.element
    fonts = list(styles.iter(qn("w:rFonts")))
    assert fonts and all(f.get(qn("w:cstheme")) is None for f in fonts)
    heading = next(st for st in styles.iter(qn("w:style")) if st.get(qn("w:styleId")) == "Heading1")
    assert heading.find(f".//{qn('w:rFonts')}").get(qn("w:cs")) == "Noto Nastaliq Urdu"


def test_ltr_target_leaves_style_fonts_alone(tmp_path):
    doc, s = read_docx(simple_doc(tmp_path), "en", "fr")
    _set(_block(doc, "Title text"), "Titre")
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    styles = docx.Document(out).styles.element
    assert any(f.get(qn("w:cstheme")) for f in styles.iter(qn("w:rFonts")))


def test_textbox_inner_runs_are_handled_by_their_own_block(tmp_path):
    doc, s = read_docx(rich_doc(tmp_path), "en", "ur")
    owner = _block(doc, "Before box")
    atom = owner.source.split("Before box ")[1]
    _set(owner, f"باکس سے پہلے {atom}")  # inner "Box text" block left untranslated
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    d = docx.Document(out)
    inner = next(p for p in d.element.body.iter(qn("w:txbxContent"))).find(qn("w:p"))
    assert "".join(t.text or "" for t in inner.iter(qn("w:t"))) == "Box text"
    assert inner.find(f"{qn('w:pPr')}/{qn('w:bidi')}") is None
    assert all(r.find(f"{qn('w:rPr')}/{qn('w:rtl')}") is None for r in inner.iter(qn("w:r")))
