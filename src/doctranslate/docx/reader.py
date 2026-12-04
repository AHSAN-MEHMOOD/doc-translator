"""Read a .docx into the Document Model, remembering where each paragraph lives for the writer.

Every w:p in the main document, headers, footers, footnotes and endnotes becomes a Block (tables,
nested tables, content controls and text boxes included). Inside a paragraph:
  - text runs with identical formatting are merged; the most-used formatting is the untagged base,
    other formatting becomes <gN>...</gN> groups (hyperlinks are part of the formatting signature);
  - inline content controls (w:sdt) holding plain runs are wrappers like hyperlinks: their text is
    translated and the control (its w:sdtPr) is rebuilt around it;
  - non-text items (tabs, breaks, images, footnote marks, whole fields, complex content controls)
    become <xN/> atoms. Atoms keep the ORIGINAL XML nodes so the writer moves them, never copies:
    a text box's inner paragraphs therefore stay the same elements the reader registered.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from pathlib import Path

import docx
from docx.oxml.ns import qn
from lxml import etree

from doctranslate.inline import Atom, Chunk, Text, serialize
from doctranslate.model import Block, BlockKind, Document

MC_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
_NOTE_SKIP_TYPES = {"separator", "continuationSeparator", "continuationNotice"}
_RUN_IGNORED = {qn("w:rPr"), qn("w:lastRenderedPageBreak")}
_FLATTEN = {qn("w:smartTag"), qn("w:ins"), qn("w:customXml")}
_WHOLE_ATOM = {qn("w:fldSimple")}


@dataclass
class RunGroup:
    rpr: etree._Element | None
    hyperlink: etree._Element | None  # wrapper template: attribute-only w:hyperlink, or w:sdt with sdtPr


@dataclass
class AtomSpec:
    nodes: list[etree._Element]  # original nodes, moved by the writer
    wrap: bool  # True: nodes[0] is a run child; writer wraps it in a new w:r with `rpr`
    rpr: etree._Element | None
    hyperlink: etree._Element | None


@dataclass
class ParagraphHandle:
    p: etree._Element
    groups: dict[int, RunGroup]  # 0 = base (untagged) group
    atoms: dict[int, AtomSpec]
    content_nodes: list[etree._Element]  # direct w:p children the writer replaces


@dataclass
class DocxSession:
    docx: object  # python-docx Document
    handles: dict[str, ParagraphHandle] = field(default_factory=dict)
    raw_parts: list[tuple[object, etree._Element]] = field(default_factory=list)  # generic parts to re-serialize
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- formatting signatures

def _clean_rpr(rpr: etree._Element | None) -> etree._Element | None:
    if rpr is None:
        return None
    c = copy.deepcopy(rpr)
    for el in c.iter():
        for attr in [a for a in el.attrib if etree.QName(a).localname.startswith("rsid")]:
            del el.attrib[attr]
    return c


def wrapper_key(wrapper: etree._Element | None):
    """Identity of a wrapper template: consecutive nodes with the same key share one wrapper."""
    if wrapper is None:
        return None
    if wrapper.tag == qn("w:sdt"):
        return "sdt", etree.tostring(wrapper)
    return tuple(sorted(wrapper.attrib.items()))


def _signature(rpr: etree._Element | None, hyperlink: etree._Element | None) -> tuple:
    rpr_key = etree.tostring(rpr) if rpr is not None else b""
    return rpr_key, wrapper_key(hyperlink)


def _link_copy(hl: etree._Element | None) -> etree._Element | None:
    return None if hl is None else etree.Element(hl.tag, attrib=dict(hl.attrib), nsmap=hl.nsmap)


def _plain_sdt_content(sdt: etree._Element) -> etree._Element | None:
    """The w:sdtContent of an inline content control holding only plain runs (no fields), else None."""
    content = sdt.find(qn("w:sdtContent"))
    if content is None or content.find(f".//{qn('w:fldChar')}") is not None:
        return None
    if any(child.tag != qn("w:r") and child.tag not in _FLATTEN for child in content):
        return None
    return content


def _sdt_template(sdt: etree._Element) -> etree._Element:
    tpl = etree.Element(sdt.tag, attrib=dict(sdt.attrib), nsmap=sdt.nsmap)
    for child in sdt:
        if child.tag != qn("w:sdtContent"):
            tpl.append(copy.deepcopy(child))
    etree.SubElement(tpl, qn("w:sdtContent"))
    return tpl


# ---------------------------------------------------------------- paragraph walk

@dataclass
class _Piece:
    text: str | None  # None for atoms
    atom: AtomSpec | None
    rpr: etree._Element | None
    hyperlink: etree._Element | None


def _fld_type(run: etree._Element) -> str | None:
    fc = run.find(qn("w:fldChar"))
    return fc.get(qn("w:fldCharType")) if fc is not None else None


def _walk(p: etree._Element, warnings: set[str]) -> tuple[list[_Piece], list[etree._Element]]:
    pieces: list[_Piece] = []
    content: list[etree._Element] = []
    field_nodes: list[etree._Element] = []
    field_depth = 0
    field_ctx: tuple = (None, None)

    def runs_of(node, hyperlink):
        for child in node:
            if child.tag == qn("w:r"):
                yield child, hyperlink
            elif child.tag in _FLATTEN:
                yield from runs_of(child, hyperlink)

    def handle_run(run, hyperlink):
        nonlocal field_depth, field_ctx
        rpr = _clean_rpr(run.find(qn("w:rPr")))
        ftype = _fld_type(run)
        if field_depth or ftype == "begin":
            if not field_depth:
                field_ctx = (rpr, hyperlink)
            field_nodes.append(run)
            if ftype == "begin":
                field_depth += 1
            elif ftype == "end":
                field_depth -= 1
                if not field_depth:
                    pieces.append(_Piece(None, AtomSpec(list(field_nodes), False, *field_ctx), *field_ctx))
                    field_nodes.clear()
            return
        for child in run:
            if child.tag in _RUN_IGNORED:
                continue
            if child.tag == qn("w:t"):
                pieces.append(_Piece(child.text or "", None, rpr, hyperlink))
            else:
                pieces.append(_Piece(None, AtomSpec([child], True, rpr, hyperlink), rpr, hyperlink))

    for node in p:
        tag = node.tag
        if tag == qn("w:r"):
            content.append(node)
            handle_run(node, None)
        elif tag == qn("w:hyperlink"):
            content.append(node)
            link = _link_copy(node)
            for run, hl in runs_of(node, link):
                handle_run(run, hl)
        elif tag in _FLATTEN:
            content.append(node)
            if tag == qn("w:ins"):
                warnings.add("tracked changes present: output accepts insertions")
            for run, hl in runs_of(node, None):
                handle_run(run, hl)
        elif tag == qn("w:sdt") and not field_depth and (sdt_content := _plain_sdt_content(node)) is not None:
            content.append(node)
            for run, hl in runs_of(sdt_content, _sdt_template(node)):
                handle_run(run, hl)
        elif tag in _WHOLE_ATOM or tag == qn("w:sdt"):
            content.append(node)
            pieces.append(_Piece(None, AtomSpec([node], False, None, None), None, None))
        elif tag in (qn("w:del"), qn("w:moveFrom"), qn("w:moveTo")):
            warnings.add("tracked changes present: output accepts insertions")
    if field_nodes:  # unterminated field (spans paragraphs): keep what we saw as one atom
        pieces.append(_Piece(None, AtomSpec(list(field_nodes), False, *field_ctx), *field_ctx))
    return pieces, content


def _build(pieces: list[_Piece]) -> tuple[list[Chunk], dict[int, RunGroup], dict[int, AtomSpec]]:
    # merge consecutive text pieces with the same signature
    merged: list[tuple[str | None, AtomSpec | None, tuple, _Piece]] = []
    for pc in pieces:
        sig = _signature(pc.rpr, pc.hyperlink)
        if pc.text is not None and merged and merged[-1][0] is not None and merged[-1][2] == sig:
            prev = merged[-1]
            merged[-1] = (prev[0] + pc.text, None, sig, prev[3])
        else:
            merged.append((pc.text, pc.atom, sig, pc))

    weight: dict[tuple, int] = {}
    for text, _, sig, _ in merged:
        if text:
            weight[sig] = weight.get(sig, 0) + len(text)
    base_sig = max(weight, key=weight.get) if weight else None

    groups: dict[int, RunGroup] = {}
    atoms: dict[int, AtomSpec] = {}
    sig_ids: dict[tuple, int] = {}
    chunks: list[Chunk] = []
    counter = 0
    if base_sig is not None:
        first = next(m[3] for m in merged if m[2] == base_sig and m[0])
        groups[0] = RunGroup(first.rpr, first.hyperlink)
    for text, atom, sig, pc in merged:
        if atom is not None:
            counter += 1
            atoms[counter] = atom
            chunks.append(Atom(counter))
        elif not text:
            continue
        elif sig == base_sig:
            chunks.append(Text(text, None))
        else:
            if sig not in sig_ids:
                counter += 1
                sig_ids[sig] = counter
                groups[counter] = RunGroup(pc.rpr, pc.hyperlink)
            chunks.append(Text(text, sig_ids[sig]))
    return chunks, groups, atoms


# ---------------------------------------------------------------- classification

def _style_id(p: etree._Element) -> str:
    ps = p.find(f"{qn('w:pPr')}/{qn('w:pStyle')}")
    return ps.get(qn("w:val")) if ps is not None else ""


def _kind(p: etree._Element, part_kind: BlockKind | None, style_names: dict[str, str]) -> tuple[BlockKind, int | None]:
    if part_kind is not None:
        return part_kind, None
    ancestors = {a.tag for a in p.iterancestors()}
    if qn("w:txbxContent") in ancestors:
        return BlockKind.TEXTBOX, None
    if qn("w:tc") in ancestors:
        return BlockKind.TABLE_CELL, None
    sid = _style_id(p)
    name = style_names.get(sid, sid)
    for label in (sid, name):
        m = re.match(r"(?i)(heading|title)\s*(\d*)", label)
        if m:
            return BlockKind.HEADING, int(m.group(2)) if m.group(2) else (0 if m.group(1).lower() == "title" else None)
    if p.find(f"{qn('w:pPr')}/{qn('w:numPr')}") is not None or "list" in name.lower():
        return BlockKind.LIST_ITEM, None
    if "caption" in name.lower():
        return BlockKind.CAPTION, None
    return BlockKind.PARAGRAPH, None


def _skip(p: etree._Element) -> bool:
    for a in p.iterancestors():
        if a.tag == MC_FALLBACK:
            return True
        if a.tag in (qn("w:footnote"), qn("w:endnote")) and a.get(qn("w:type")) in _NOTE_SKIP_TYPES:
            return True
    return False


# ---------------------------------------------------------------- parts

def _parts(d) -> list[tuple[str, BlockKind | None, etree._Element, object, bool]]:
    """(tag, kind, root element, part, is_raw) in reading order."""
    out = [("body", None, d.element, d.part, False)]
    seen: set[str] = set()
    hdr = ftr = 0
    for section in d.sections:
        for attr in ("header", "first_page_header", "even_page_header", "footer", "first_page_footer", "even_page_footer"):
            hf = getattr(section, attr)
            if hf.is_linked_to_previous:
                continue
            part = hf.part
            if str(part.partname) in seen:
                continue
            seen.add(str(part.partname))
            if "header" in attr:
                out.append((f"hdr{hdr}", BlockKind.HEADER, part.element, part, False))
                hdr += 1
            else:
                out.append((f"ftr{ftr}", BlockKind.FOOTER, part.element, part, False))
                ftr += 1
    notes = {"/word/footnotes.xml": "fn", "/word/endnotes.xml": "en"}
    for part in d.part.package.iter_parts():
        tag = notes.get(str(part.partname))
        if tag:
            el = getattr(part, "_element", None)
            raw = el is None
            if raw:
                el = etree.fromstring(part.blob)
            out.append((tag, BlockKind.FOOTNOTE, el, part, raw))
    return out


def read_docx(path: Path, source_lang: str, target_lang: str) -> tuple[Document, DocxSession]:
    d = docx.Document(str(path))
    session = DocxSession(docx=d)
    style_names = {s.style_id: s.name for s in d.styles if s.style_id}
    blocks: list[Block] = []
    warnings: set[str] = set()
    for tag, part_kind, root, part, raw in _parts(d):
        if raw:
            session.raw_parts.append((part, root))
        index = 0
        for p in root.iter(qn("w:p")):
            if _skip(p):
                if next(p.iterancestors(MC_FALLBACK), None) is not None:
                    warnings.add("legacy (VML fallback) copies of text boxes are not translated")
                continue
            pieces, content = _walk(p, warnings)
            chunks, groups, atoms = _build(pieces)
            if not chunks:
                continue
            kind, level = _kind(p, part_kind, style_names)
            block = Block(f"{tag}:{index}", kind, serialize(chunks), level=level)
            index += 1
            blocks.append(block)
            session.handles[block.id] = ParagraphHandle(p, groups, atoms, content)
    session.warnings = sorted(warnings)
    return Document("docx", source_lang, target_lang, blocks), session
