"""Builders for test .docx files. Raw XML is used where python-docx has no API."""

from __future__ import annotations

from pathlib import Path

import docx
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

W = nsdecls("w")
VML = 'xmlns:v="urn:schemas-microsoft-com:vml"'
R = nsdecls("r")


def simple_doc(tmp: Path) -> Path:
    d = docx.Document()
    d.add_heading("Title text", level=1)
    p = d.add_paragraph("This is ")
    p.add_run("bold").bold = True
    p.add_run(" text.")
    d.add_paragraph("Plain paragraph")
    d.add_paragraph("Bullet one", style="List Bullet")
    out = tmp / "simple.docx"
    d.save(out)
    return out


def split_runs_doc(tmp: Path) -> Path:
    d = docx.Document()
    p = d.add_paragraph()
    for i, piece in enumerate(["This is imp", "ort", "ant text"]):
        p._p.append(parse_xml(
            f'<w:r {W} w:rsidR="00A1B2C{i}" w:rsidRPr="00FF00{i}"><w:rPr><w:i/></w:rPr><w:t xml:space="preserve">{piece}</w:t></w:r>'
        ))
    out = tmp / "split.docx"
    d.save(out)
    return out


def _add_footnotes_part(d: docx.document.Document) -> None:
    xml = (
        f'<w:footnotes {W}>'
        '<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
        '<w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>'
        '<w:footnote w:id="1"><w:p><w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:footnoteRef/></w:r>'
        '<w:r><w:t xml:space="preserve"> Footnote text</w:t></w:r></w:p></w:footnote>'
        '</w:footnotes>'
    )
    part = Part(
        PackURI("/word/footnotes.xml"),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml",
        xml.encode("utf-8"),
        d.part.package,
    )
    d.part.relate_to(part, RT.FOOTNOTES)


def alternate_content_doc(tmp: Path) -> Path:
    """A text box the way Word writes it: DrawingML in mc:Choice, a VML copy in mc:Fallback."""
    d = docx.Document()
    p = d.add_paragraph("Shape owner ")
    mc = 'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
    box = f'<w:txbxContent {W}><w:p><w:r><w:t>Shape text</w:t></w:r></w:p></w:txbxContent>'
    p._p.append(parse_xml(
        f'<w:r {W}><mc:AlternateContent {mc}>'
        f'<mc:Choice Requires="wps"><w:drawing>{box}</w:drawing></mc:Choice>'
        f'<mc:Fallback><w:pict><v:shape {VML}><v:textbox>{box}</v:textbox></v:shape></w:pict></mc:Fallback>'
        '</mc:AlternateContent></w:r>'
    ))
    out = tmp / "altcontent.docx"
    d.save(out)
    return out


def rich_doc(tmp: Path) -> Path:
    d = docx.Document()
    sec = d.sections[0]
    sec.header.paragraphs[0].text = "Header text"
    sec.footer.paragraphs[0].text = "Footer text"

    d.add_paragraph("Intro paragraph")
    table = d.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Cell A"
    table.cell(0, 1).text = "Cell B"
    table.cell(1, 0).text = "Cell C"
    nested = table.cell(1, 1).add_table(rows=1, cols=2)
    nested.cell(0, 0).text = "Nested cell"
    nested.cell(0, 1).text = "Nested two"

    # hyperlink
    r_id = d.part.relate_to("https://example.org", RT.HYPERLINK, is_external=True)
    p = d.add_paragraph("Please visit ")
    p._p.append(parse_xml(
        f'<w:hyperlink {W} {R} r:id="{r_id}"><w:r><w:rPr><w:u w:val="single"/></w:rPr>'
        '<w:t>our example link</w:t></w:r></w:hyperlink>'
    ))
    p.add_run(" today for more details.")

    # footnote reference
    p = d.add_paragraph("A claim with a source")
    p._p.append(parse_xml(f'<w:r {W}><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:footnoteReference w:id="1"/></w:r>'))
    p.add_run(" and more words.")
    _add_footnotes_part(d)

    # VML text box
    p = d.add_paragraph("Before box ")
    p._p.append(parse_xml(
        f'<w:r {W}><w:pict><v:shape {VML} style="width:100pt;height:40pt"><v:textbox>'
        f'<w:txbxContent {W}><w:p><w:r><w:t>Box text</w:t></w:r></w:p></w:txbxContent>'
        '</v:textbox></v:shape></w:pict></w:r>'
    ))

    # tab inside a run
    p = d.add_paragraph()
    p._p.append(parse_xml(f'<w:r {W}><w:t>Name:</w:t><w:tab/><w:t>Ali Khan</w:t></w:r>'))

    # complex PAGE field
    p = d.add_paragraph("Page ")
    for xml in [
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>',
        '<w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>',
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>',
        '<w:r><w:t>1</w:t></w:r>',
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>',
    ]:
        p._p.append(parse_xml(xml.replace("<w:r>", f"<w:r {W}>", 1)))
    p.add_run(" of the report")

    out = tmp / "rich.docx"
    d.save(out)
    return out
