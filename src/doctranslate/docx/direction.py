"""Set right-to-left / left-to-right direction on translated Word content.

Alignment (w:jc) is deliberately left unchanged. Verified with Word (2026-12-04, PDF export):
in a bidi paragraph Word reads jc logically: none/"left"/"start" render on the RIGHT, "right"/"end"
render on the LEFT, "center" stays centered. Keeping jc while flipping w:bidi therefore mirrors the
visual alignment, which is what a translated document needs.
"""

from __future__ import annotations

from docx.oxml.ns import qn
from lxml import etree

from doctranslate.docx.reader import DocxSession
from doctranslate.languages import RTL_CHAR_RE, Language
from doctranslate.model import BlockStatus, Document

_OFF = {"0", "false", "off"}

# Schema child orders (ECMA-376), used to insert new elements in a valid position.
_PPR_ORDER = [
    "pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr", "widowControl", "numPr",
    "suppressLineNumbers", "pBdr", "shd", "tabs", "suppressAutoHyphens", "kinsoku", "wordWrap",
    "overflowPunct", "topLinePunct", "autoSpaceDE", "autoSpaceDN", "bidi", "adjustRightInd",
    "snapToGrid", "spacing", "ind", "contextualSpacing", "mirrorIndents", "suppressOverlap", "jc",
    "textDirection", "textAlignment", "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr",
    "sectPr", "pPrChange",
]
_RPR_ORDER = [
    "rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "smallCaps", "strike", "dstrike", "outline",
    "shadow", "emboss", "imprint", "noProof", "snapToGrid", "vanish", "webHidden", "color", "spacing",
    "w", "kern", "position", "sz", "szCs", "highlight", "u", "effect", "bdr", "shd", "fitText",
    "vertAlign", "rtl", "cs", "em", "lang", "eastAsianLayout", "specVanish", "oMath",
]
_TBLPR_ORDER = [
    "tblStyle", "tblpPr", "tblOverlap", "bidiVisual", "tblStyleRowBandSize", "tblStyleColBandSize",
    "tblW", "jc", "tblCellSpacing", "tblInd", "tblBorders", "shd", "tblLayout", "tblCellMar", "tblLook",
    "tblCaption", "tblDescription", "tblPrChange",
]
_SECTPR_ORDER = [
    "headerReference", "footerReference", "footnotePr", "endnotePr", "type", "pgSz", "pgMar",
    "paperSrc", "pgBorders", "lnNumType", "pgNumType", "cols", "formProt", "vAlign", "noEndnote",
    "titlePg", "textDirection", "bidi", "rtlGutter", "docGrid", "printerSettings", "sectPrChange",
]


def is_on(el: etree._Element | None) -> bool:
    """True for an OOXML on/off element that is present and not switched off."""
    return el is not None and el.get(qn("w:val"), "1").lower() not in _OFF


def _get_or_add(parent: etree._Element, local: str, order: list[str]) -> etree._Element:
    tag = qn(f"w:{local}")
    el = parent.find(tag)
    if el is not None:
        return el
    el = etree.Element(tag)
    rank = order.index(local)
    for i, child in enumerate(parent):
        name = etree.QName(child).localname
        if name in order and order.index(name) > rank:
            parent.insert(i, el)
            return el
    parent.append(el)
    return el


def _set_flag(parent: etree._Element, local: str, order: list[str], on: bool) -> None:
    el = _get_or_add(parent, local, order)
    if on:
        el.attrib.pop(qn("w:val"), None)
    else:
        el.set(qn("w:val"), "0")


def _child_first(parent: etree._Element, local: str) -> etree._Element:
    """Get or create a required first child such as w:pPr / w:rPr / w:tblPr."""
    tag = qn(f"w:{local}")
    el = parent.find(tag)
    if el is None:
        el = etree.Element(tag)
        parent.insert(0, el)
    return el


def _own_runs(p: etree._Element):
    """Runs whose nearest enclosing paragraph is `p` (text-box paragraphs are their own blocks)."""
    for r in p.iter(qn("w:r")):
        if next(r.iterancestors(qn("w:p")), None) is p:
            yield r


def _run_text(r: etree._Element) -> str:
    return "".join(t.text or "" for t in r.findall(qn("w:t")))


def _apply_run(r: etree._Element, tgt: Language) -> None:
    rpr = _child_first(r, "rPr")
    rtl_el = rpr.find(qn("w:rtl"))
    if tgt.rtl and RTL_CHAR_RE.search(_run_text(r)):
        _set_flag(rpr, "rtl", _RPR_ORDER, True)
    elif rtl_el is not None:
        rpr.remove(rtl_el)
    lang = _get_or_add(rpr, "lang", _RPR_ORDER)
    if tgt.rtl:
        lang.set(qn("w:bidi"), tgt.docx_lang)
        if tgt.docx_cs_font:
            _get_or_add(rpr, "rFonts", _RPR_ORDER).set(qn("w:cs"), tgt.docx_cs_font)
        for plain, cs in (("b", "bCs"), ("i", "iCs")):
            if is_on(rpr.find(qn(f"w:{plain}"))) and rpr.find(qn(f"w:{cs}")) is None:
                _set_flag(rpr, cs, _RPR_ORDER, True)
        sz = rpr.find(qn("w:sz"))
        if sz is not None and rpr.find(qn("w:szCs")) is None:
            _get_or_add(rpr, "szCs", _RPR_ORDER).set(qn("w:val"), sz.get(qn("w:val")))
    else:
        lang.set(qn("w:val"), tgt.docx_lang)
        # formatting that existed only for complex script (common in RTL documents) must carry over
        for plain, cs in (("b", "bCs"), ("i", "iCs")):
            if is_on(rpr.find(qn(f"w:{cs}"))) and rpr.find(qn(f"w:{plain}")) is None:
                _set_flag(rpr, plain, _RPR_ORDER, True)
        sz_cs = rpr.find(qn("w:szCs"))
        if sz_cs is not None and rpr.find(qn("w:sz")) is None:
            _get_or_add(rpr, "sz", _RPR_ORDER).set(qn("w:val"), sz_cs.get(qn("w:val")))


def _replace_theme_cs_fonts(session: DocxSession, font: str) -> None:
    """Theme complex-script fonts (w:cstheme) in styles override the font set on runs; pin them to `font`."""
    styles = session.docx.styles.element
    for rfonts in styles.iter(qn("w:rFonts")):
        if rfonts.get(qn("w:cstheme")) is not None:
            del rfonts.attrib[qn("w:cstheme")]
            rfonts.set(qn("w:cs"), font)
    for style in styles.iter(qn("w:style")):
        rfonts = style.find(f"{qn('w:rPr')}/{qn('w:rFonts')}")
        if rfonts is not None and rfonts.get(qn("w:cs")) is None:
            rfonts.set(qn("w:cs"), font)


def apply_direction(doc: Document, session: DocxSession, src: Language, tgt: Language) -> None:
    """Direction for TRANSLATED and SKIPPED blocks (skipped ones are numbers/symbols that sit in the
    translated layout); FAILED blocks keep their source text, so they keep their source direction."""
    flip = src.rtl != tgt.rtl
    if tgt.rtl and tgt.docx_cs_font and any(b.status == BlockStatus.TRANSLATED for b in doc.blocks):
        _replace_theme_cs_fonts(session, tgt.docx_cs_font)
    tables: dict[int, etree._Element] = {}
    for block in doc.blocks:
        if block.status not in (BlockStatus.TRANSLATED, BlockStatus.SKIPPED):
            continue
        p = session.handles[block.id].p
        if flip:
            _set_flag(_child_first(p, "pPr"), "bidi", _PPR_ORDER, tgt.rtl)
            for tbl in p.iterancestors(qn("w:tbl")):
                tables[id(tbl)] = tbl
        for r in _own_runs(p):
            _apply_run(r, tgt)
    if not flip:
        return
    for tbl in tables.values():
        _set_flag(_child_first(tbl, "tblPr"), "bidiVisual", _TBLPR_ORDER, tgt.rtl)
    if any(b.status == BlockStatus.TRANSLATED for b in doc.blocks):
        for sect in session.docx.element.body.iter(qn("w:sectPr")):
            _set_flag(sect, "bidi", _SECTPR_ORDER, tgt.rtl)
