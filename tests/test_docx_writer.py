import re
import zipfile

import docx
from docx.oxml.ns import qn
from lxml import etree

from doctranslate.docx.reader import read_docx
from doctranslate.docx.writer import write_docx
from doctranslate.inline import plain_text
from doctranslate.model import BlockStatus
from tests.helpers.docx_factory import rich_doc, simple_doc


def _block(doc, needle):
    return next(b for b in doc.blocks if needle in plain_text(b.source))


def _set(block, target):
    block.target, block.status = target, BlockStatus.TRANSLATED


def _all_text(path):
    with zipfile.ZipFile(path) as z:
        return " ".join(z.read(n).decode("utf-8") for n in z.namelist() if n.endswith(".xml"))


def test_writer_replaces_text_and_keeps_bold_group(tmp_path):
    doc, s = read_docx(simple_doc(tmp_path), "en", "ur")
    _set(_block(doc, "bold"), "X <g1>BOLD</g1> Y")
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    p = next(p for p in docx.Document(out).paragraphs if "BOLD" in p.text)
    assert p.text == "X BOLD Y"
    assert [(r.text, bool(r.bold)) for r in p.runs] == [("X ", False), ("BOLD", True), (" Y", False)]


def test_writer_keeps_untranslated_blocks_byte_identical(tmp_path):
    doc, s = read_docx(simple_doc(tmp_path), "en", "ur")
    failed, skipped = _block(doc, "Plain paragraph"), _block(doc, "Bullet one")
    failed.status, failed.target = BlockStatus.FAILED, failed.source
    skipped.status, skipped.target = BlockStatus.SKIPPED, skipped.source
    before = etree.tostring(s.handles[failed.id].p)
    write_docx(doc, s, tmp_path / "out.docx")
    assert etree.tostring(s.handles[failed.id].p) == before  # failed: untouched, incl. direction
    skipped_texts = [t.text for t in s.handles[skipped.id].p.iter(qn("w:t"))]
    assert skipped_texts == ["Bullet one"]  # skipped: text untouched (direction may follow target)


def test_writer_preserves_hyperlink_target(tmp_path):
    doc, s = read_docx(rich_doc(tmp_path), "en", "ur")
    b = _block(doc, "example link")
    g = re.search(r"<g(\d+)>", b.source).group(1)
    _set(b, f"VISIT <g{g}>OUR LINK</g{g}> TODAY.")
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    d = docx.Document(out)
    def text(el):  # python-docx element classes repeat text in itertext(); read w:t directly
        return "".join(t.text or "" for t in el.iter(qn("w:t")))

    links = d.element.body.findall(f".//{qn('w:hyperlink')}")
    link = next(h for h in links if "OUR LINK" in text(h))
    assert d.part.rels[link.get(qn("r:id"))].target_ref == "https://example.org"
    assert text(link) == "OUR LINK"


def test_writer_reinserts_atoms_in_new_order(tmp_path):
    doc, s = read_docx(rich_doc(tmp_path), "en", "ur")
    b = _block(doc, "Name:")
    atom = re.search(r"<x\d+/>", b.source).group(0)
    _set(b, f"{atom}ALI KHAN NAME:")
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    p = next(p for p in docx.Document(out).paragraphs if "NAME:" in p.text)
    tags = [etree.QName(el).localname for el in p._p.iter() if etree.QName(el).localname in ("tab", "t")]
    assert tags == ["tab", "t"]


def test_writer_keeps_fields_and_footnote_references(tmp_path):
    doc, s = read_docx(rich_doc(tmp_path), "en", "ur")
    page = _block(doc, "of the report")
    atom = re.search(r"<x\d+/>", page.source).group(0)
    _set(page, f"PAGE-WORD {atom} OF REPORT")
    claim = _block(doc, "A claim")
    ref = re.search(r"<x\d+/>", claim.source).group(0)
    _set(claim, f"CLAIM{ref} MORE")
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    xml = _all_text(out)
    assert "PAGE-WORD" in xml and " PAGE " in xml and 'fldCharType="end"' in xml
    assert 'w:footnoteReference w:id="1"' in xml


def test_writer_keeps_table_shape_and_header_footer(tmp_path):
    doc, s = read_docx(rich_doc(tmp_path), "en", "ur")
    for needle in ["Cell A", "Nested cell", "Header text", "Footer text"]:
        _set(_block(doc, needle), needle.upper())
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    d = docx.Document(out)
    assert len(d.tables) == 1 and len(d.tables[0].rows) == 2 and len(d.tables[0].columns) == 2
    assert d.tables[0].cell(0, 0).text == "CELL A"
    assert d.tables[0].cell(1, 1).tables[0].cell(0, 0).text == "NESTED CELL"
    assert d.sections[0].header.paragraphs[0].text == "HEADER TEXT"
    assert d.sections[0].footer.paragraphs[0].text == "FOOTER TEXT"


def test_writer_saves_footnote_part(tmp_path):
    doc, s = read_docx(rich_doc(tmp_path), "en", "ur")
    fn = _block(doc, "Footnote text")
    atom = re.search(r"<x\d+/>", fn.source).group(0)
    _set(fn, f"{atom} FOOTNOTE TRANSLATED")
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    with zipfile.ZipFile(out) as z:
        xml = z.read("word/footnotes.xml").decode("utf-8")
    assert "FOOTNOTE TRANSLATED" in xml and "footnoteRef" in xml and "Footnote text" not in xml


def test_writer_translates_textbox_and_its_owner_paragraph(tmp_path):
    doc, s = read_docx(rich_doc(tmp_path), "en", "ur")
    owner, inner = _block(doc, "Before box"), _block(doc, "Box text")
    atom = re.search(r"<x\d+/>", owner.source).group(0)
    _set(owner, f"{atom} BEFORE-BOX")
    _set(inner, "BOX-TRANSLATED")
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    xml = _all_text(out)
    assert "BOX-TRANSLATED" in xml and "BEFORE-BOX" in xml and "Box text" not in xml


def test_writer_escaped_text_is_written_literally(tmp_path):
    doc, s = read_docx(simple_doc(tmp_path), "en", "ur")
    _set(_block(doc, "Plain paragraph"), "A &lt; B &amp; C")
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    assert any(p.text == "A < B & C" for p in docx.Document(out).paragraphs)


def _sdt_doc(tmp_path, inner_runs):
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    d = docx.Document()
    d.element.body.insert(0, parse_xml(
        f'<w:p {nsdecls("w")}><w:r><w:t xml:space="preserve">Signed by </w:t></w:r>'
        '<w:sdt><w:sdtPr><w:alias w:val="Author"/><w:id w:val="42"/></w:sdtPr>'
        f'<w:sdtContent>{inner_runs}</w:sdtContent></w:sdt>'
        '<w:r><w:t xml:space="preserve"> on behalf of the board.</w:t></w:r></w:p>'
    ))
    path = tmp_path / "sdt.docx"
    d.save(path)
    return path


def test_inline_content_control_text_is_translatable_and_control_is_kept(tmp_path):
    path = _sdt_doc(tmp_path, '<w:r><w:t>the programme team</w:t></w:r>')
    doc, s = read_docx(path, "en", "ur")
    b = _block(doc, "Signed by")
    assert "the programme team" in plain_text(b.source)
    g = re.search(r"<g(\d+)>the programme team</g\1>", b.source).group(1)
    _set(b, f"SIGNED BY <g{g}>THE TEAM</g{g}> FOR THE BOARD.")
    out = tmp_path / "out.docx"
    write_docx(doc, s, out)
    body = docx.Document(out).element.body
    sdts = list(body.iter(qn("w:sdt")))
    assert len(sdts) == 1
    assert sdts[0].find(f"{qn('w:sdtPr')}/{qn('w:id')}").get(qn("w:val")) == "42"
    content = sdts[0].find(qn("w:sdtContent"))
    assert "".join(t.text for t in content.iter(qn("w:t"))) == "THE TEAM"
    assert "the programme team" not in _all_text(out)


def test_inline_content_control_with_field_stays_one_atom(tmp_path):
    runs = ('<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText> DATE </w:instrText></w:r>'
            '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>1 May</w:t></w:r>'
            '<w:r><w:fldChar w:fldCharType="end"/></w:r>')
    doc, s = read_docx(_sdt_doc(tmp_path, runs), "en", "ur")
    b = _block(doc, "Signed by")
    assert "1 May" not in plain_text(b.source) and re.search(r"<x\d+/>", b.source)
