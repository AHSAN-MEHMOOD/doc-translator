"""Word constructs found in real documents (final review): fields, bound controls, equations,
comment ranges, bookmarks inside links, tracked moves, comments, RTL-to-LTR formatting."""

import re
import zipfile

import docx
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from lxml import etree

from doctranslate.docx.direction import is_on
from doctranslate.docx.reader import read_docx
from doctranslate.docx.writer import write_docx
from doctranslate.inline import plain_text
from doctranslate.languages import get_language
from doctranslate.model import BlockStatus
from doctranslate.qa import build_report
from doctranslate.translate.engine import EngineStats

NS = nsdecls("w", "m")


def _doc_with(tmp_path, *paragraph_xml, name="c.docx"):
    d = docx.Document()
    body = d.element.body
    for i, xml in enumerate(paragraph_xml):
        body.insert(i, parse_xml(xml))
    path = tmp_path / name
    d.save(path)
    return path


def _block(doc, needle):
    return next(b for b in doc.blocks if needle in plain_text(b.source))


def _set(block, target):
    block.target, block.status = target, BlockStatus.TRANSLATED


def _locals(el):
    return [etree.QName(c).localname for c in el]


def _text(el):
    return "".join(t.text or "" for t in el.iter(qn("w:t")))


def _first_p(path):
    return docx.Document(path).element.body.find(qn("w:p"))


def _field_p(instr, result):
    return (
        f'<w:p {NS}><w:r><w:t xml:space="preserve">Visit </w:t></w:r>'
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        f'<w:r><w:instrText xml:space="preserve">{instr}</w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        f'<w:r><w:rPr><w:u w:val="single"/></w:rPr><w:t>{result}</w:t></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        '<w:r><w:t xml:space="preserve"> for details.</w:t></w:r></w:p>'
    )


def test_hyperlink_field_display_text_is_translated_in_place(tmp_path):
    path = _doc_with(tmp_path, _field_p(' HYPERLINK "https://example.org" ', "our project website"))
    doc, s = read_docx(path, "en", "ur")
    outer, display = _block(doc, "Visit"), _block(doc, "our project website")
    assert outer.id != display.id and "our project website" not in plain_text(outer.source)
    atom = re.search(r"<x\d+/>", outer.source).group(0)
    _set(outer, f"VISIT {atom} FOR DETAILS.")
    _set(display, "OUR SITE")
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    p = _first_p(out)
    seq = []
    for r in p.iter(qn("w:r")):
        fc = r.find(qn("w:fldChar"))
        seq.append(fc.get(qn("w:fldCharType")) if fc is not None else _text(r) or "instr")
    assert seq == ["VISIT ", "begin", "instr", "separate", "OUR SITE", "end", " FOR DETAILS."]
    assert "our project website" not in _text(p)


def test_text_left_inside_fields_is_reported(tmp_path):
    path = _doc_with(tmp_path, _field_p(" TOC \\o ", "Annual Report"))
    doc, s = read_docx(path, "en", "ur")
    b = _block(doc, "Visit")
    assert "Annual Report" not in plain_text(b.source)
    assert "Annual Report" in s.locked_text[b.id]
    r = build_report(doc, EngineStats(), get_language("ur"), [], locked_text=s.locked_text)
    issue = next(i for i in r.issues if i["type"] == "untranslated_text")
    assert issue["block_id"] == b.id and "Annual Report" in issue["detail"]


def test_textbox_text_is_not_reported_as_locked(tmp_path):
    from tests.helpers.docx_factory import rich_doc

    doc, s = read_docx(rich_doc(tmp_path), "en", "ur")
    owner = _block(doc, "Before box")
    assert owner.id not in s.locked_text


def test_data_bound_content_control_is_unbound_when_translated(tmp_path):
    path = _doc_with(tmp_path, (
        f'<w:p {NS}><w:sdt><w:sdtPr><w:alias w:val="Title"/><w:id w:val="7"/>'
        '<w:dataBinding w:prefixMappings="" w:xpath="/ns1:coreProperties[1]/ns0:title[1]" w:storeItemID="{6C3C8BC8-F283-45AE-878A-BAB7291924A1}"/>'
        '</w:sdtPr><w:sdtContent><w:r><w:t>Annual Water Report</w:t></w:r></w:sdtContent></w:sdt></w:p>'
    ))
    doc, s = read_docx(path, "en", "ur")
    b = _block(doc, "Annual Water Report")
    _set(b, re.sub(r"Annual Water Report", "ANNUAL", b.source))
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    sdt = next(_first_p(out).iter(qn("w:sdt")))
    assert sdt.find(f"{qn('w:sdtPr')}/{qn('w:dataBinding')}") is None
    assert sdt.find(f"{qn('w:sdtPr')}/{qn('w:id')}").get(qn("w:val")) == "7"
    assert _text(sdt) == "ANNUAL"


def test_equation_and_comment_range_keep_their_place_in_the_sentence(tmp_path):
    path = _doc_with(tmp_path, (
        f'<w:p {NS}><w:bookmarkStart w:id="0" w:name="_Toc1"/>'
        '<w:r><w:t xml:space="preserve">The quick </w:t></w:r>'
        '<w:commentRangeStart w:id="5"/><w:r><w:t>brown</w:t></w:r><w:commentRangeEnd w:id="5"/>'
        '<w:r><w:t xml:space="preserve"> fox and the value </w:t></w:r>'
        '<m:oMath><m:r><m:t>x+1</m:t></m:r></m:oMath>'
        '<w:r><w:t xml:space="preserve"> is larger than zero.</w:t></w:r><w:bookmarkEnd w:id="0"/></w:p>'
    ))
    doc, s = read_docx(path, "en", "ur")
    b = doc.blocks[0]
    atoms = re.findall(r"<x\d+/>", b.source)
    assert len(atoms) == 3  # comment start, comment end, equation; edge bookmarks stay where they are
    cs, ce, eq = atoms
    _set(b, f"FAST {cs}BROWN{ce} FOX VALUE {eq} IS BIGGER.")
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    names = [n for n in _locals(_first_p(out)) if n not in ("pPr",)]
    assert names == ["bookmarkStart", "r", "commentRangeStart", "r", "commentRangeEnd", "r", "oMath", "r", "bookmarkEnd"]


def test_bookmark_inside_hyperlink_survives(tmp_path):
    d = docx.Document()
    d.add_paragraph("Read the guide here.")
    path = tmp_path / "bm.docx"
    d.save(path)
    d = docx.Document(path)
    p = d.paragraphs[0]._p
    for r in list(p.findall(qn("w:r"))):
        p.remove(r)
    p.append(parse_xml(
        f'<w:hyperlink {NS} w:anchor="ref9"><w:bookmarkStart w:id="9" w:name="ref9"/>'
        '<w:r><w:t>Read the guide here.</w:t></w:r><w:bookmarkEnd w:id="9"/></w:hyperlink>'
    ))
    d.save(path)
    doc, s = read_docx(path, "en", "ur")
    b = doc.blocks[0]
    _set(b, re.sub(r"Read the guide here\.", "READ IT.", b.source))
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    xml = zipfile.ZipFile(out).read("word/document.xml").decode()
    assert xml.count("<w:bookmarkStart") == 1 and xml.count("<w:bookmarkEnd") == 1 and "READ IT." in xml


def test_tracked_move_text_is_translated(tmp_path):
    path = _doc_with(tmp_path, (
        f'<w:p {NS}><w:r><w:t xml:space="preserve">Intro. </w:t></w:r>'
        '<w:moveTo w:id="3" w:author="A" w:date="2026-01-01T00:00:00Z"><w:r><w:t>Moved sentence here.</w:t></w:r></w:moveTo></w:p>'
    ))
    doc, s = read_docx(path, "en", "ur")
    assert "Moved sentence here." in plain_text(doc.blocks[0].source)
    assert any("tracked changes" in w for w in s.warnings)


def test_ltr_target_copies_complex_script_bold_and_size_to_plain(tmp_path):
    path = _doc_with(tmp_path, (
        f'<w:p {NS}><w:pPr><w:bidi/></w:pPr><w:r><w:rPr><w:bCs/><w:iCs/><w:rtl/><w:szCs w:val="32"/></w:rPr>'
        '<w:t>عنوان</w:t></w:r></w:p>'
    ))
    doc, s = read_docx(path, "ur", "en")
    _set(doc.blocks[0], "Title")
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    rpr = next(_first_p(out).iter(qn("w:r"))).find(qn("w:rPr"))
    assert is_on(rpr.find(qn("w:b"))) and is_on(rpr.find(qn("w:i")))
    assert rpr.find(qn("w:sz")).get(qn("w:val")) == "32"


def test_comments_are_translated(tmp_path):
    d = docx.Document()
    p = d.add_paragraph("Total cost is high.")
    d.add_comment(p.runs, text="Check this figure", author="Reviewer")
    path = tmp_path / "cm.docx"
    d.save(path)
    doc, s = read_docx(path, "en", "ur")
    b = _block(doc, "Check this figure")
    assert b.kind.value == "comment"
    _set(b, re.sub(r"Check this figure", "CHECK IT", b.source))
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    xml = zipfile.ZipFile(out).read("word/comments.xml").decode()
    assert "CHECK IT" in xml and "Check this figure" not in xml
