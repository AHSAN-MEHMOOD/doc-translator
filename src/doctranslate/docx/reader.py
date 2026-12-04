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
_FLATTEN = {qn("w:smartTag"), qn("w:ins"), qn("w:moveTo"), qn("w:customXml")}
_IGNORED_CHILDREN = {qn("w:pPr"), qn("w:proofErr")}
_TEXT_RESULT_FIELDS = {"HYPERLINK", "REF"}  # fields whose display text is ordinary prose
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
    locked_text: dict[str, str] = field(default_factory=dict)  # block id -> text left inside fields/controls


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
    for binding in tpl.findall(f"{qn('w:sdtPr')}/{qn('w:dataBinding')}"):
        binding.getparent().remove(binding)  # a bound control would show the stored source text again
    etree.SubElement(tpl, qn("w:sdtContent"))
    return tpl


# ---------------------------------------------------------------- paragraph walk

@dataclass
class _Piece:
    text: str | None  # None for atoms
    atom: AtomSpec | None
    rpr: etree._Element | None
    hyperlink: etree._Element | None
    marker: bool = False  # position-only node (bookmark, comment range, equation) directly in w:p


def _fld_type(run: etree._Element) -> str | None:
    fc = run.find(qn("w:fldChar"))
    return fc.get(qn("w:fldCharType")) if fc is not None else None


def _field_result(nodes: list[etree._Element]) -> list[etree._Element] | None:
    """Display-text runs of a complete top-level field whose result is ordinary text (HYPERLINK, REF)."""
    if not nodes or any(n.tag != qn("w:r") for n in nodes) or _fld_type(nodes[-1]) != "end":
        return None
    depth, instr, sep = 0, [], None
    for i, run in enumerate(nodes):
        ftype = _fld_type(run)
        if ftype == "begin":
            depth += 1
        elif ftype == "end":
            depth -= 1
        elif ftype == "separate" and depth == 1 and sep is None:
            sep = i
        elif depth == 1 and sep is None:
            instr.extend(t.text or "" for t in run.findall(qn("w:instrText")))
    words = "".join(instr).split()
    if sep is None or not words or words[0].upper() not in _TEXT_RESULT_FIELDS:
        return None
    result = nodes[sep + 1:-1]
    if not result or any(r.find(f".//{qn('w:fldChar')}") is not None for r in result):
        return None
    if not any(r.find(qn("w:t")) is not None for r in result):
        return None
    return result


def _run_pieces(run: etree._Element, hyperlink: etree._Element | None) -> list[_Piece]:
    rpr = _clean_rpr(run.find(qn("w:rPr")))
    out = []
    for child in run:
        if child.tag in _RUN_IGNORED:
            continue
        if child.tag == qn("w:t"):
            out.append(_Piece(child.text or "", None, rpr, hyperlink))
        else:
            out.append(_Piece(None, AtomSpec([child], True, rpr, hyperlink), rpr, hyperlink))
    return out


def _depth_delta(node: etree._Element) -> int:
    delta = 0
    for fc in node.iter(qn("w:fldChar")):
        ftype = fc.get(qn("w:fldCharType"))
        delta += 1 if ftype == "begin" else -1 if ftype == "end" else 0
    return delta


def _walk(
    p: etree._Element, warnings: set[str]
) -> tuple[list[_Piece], list[etree._Element], list[list[etree._Element]]]:
    """Pieces in reading order, the direct children the writer replaces, and field display-text runs."""
    pieces: list[_Piece] = []
    content: list[etree._Element] = []
    subfields: list[list[etree._Element]] = []
    field_nodes: list[etree._Element] = []
    field_depth = 0
    field_ctx: tuple = (None, None)

    def atom(nodes, rpr=None, hyperlink=None, marker=False):
        pieces.append(_Piece(None, AtomSpec(list(nodes), False, rpr, hyperlink), rpr, hyperlink, marker))

    def finish_field(complete: bool):
        nonlocal field_depth
        atom(field_nodes, *field_ctx)
        result = _field_result(field_nodes) if complete else None
        if result:
            subfields.append(result)
        field_nodes.clear()
        field_depth = 0

    def collect(node):
        """Inside a complex field everything belongs to the field's atom."""
        nonlocal field_depth
        field_nodes.append(node)
        field_depth += _depth_delta(node)
        if field_depth <= 0:
            finish_field(True)

    def handle_run(run, hyperlink):
        nonlocal field_depth, field_ctx
        if field_depth:
            collect(run)
            return
        if _fld_type(run) == "begin":
            field_ctx = (_clean_rpr(run.find(qn("w:rPr"))), hyperlink)
            collect(run)
            return
        pieces.extend(_run_pieces(run, hyperlink))

    def inner(node, hyperlink):
        """Children of a hyperlink, flattened wrapper or plain content control."""
        for child in node:
            if child.tag == qn("w:r"):
                handle_run(child, hyperlink)
            elif child.tag in _FLATTEN:
                inner(child, hyperlink)
            elif child.tag == qn("w:proofErr"):
                continue
            elif field_depth:
                collect(child)
            else:
                atom([child], None, hyperlink)

    for node in p:
        tag = node.tag
        if tag in _IGNORED_CHILDREN:
            continue
        content.append(node)
        if tag == qn("w:r"):
            handle_run(node, None)
        elif field_depth:
            collect(node)
        elif tag == qn("w:hyperlink"):
            inner(node, _link_copy(node))
        elif tag in _FLATTEN:
            if tag in (qn("w:ins"), qn("w:moveTo")):
                warnings.add("tracked changes present: output accepts insertions")
            inner(node, None)
        elif tag == qn("w:sdt") and (sdt_content := _plain_sdt_content(node)) is not None:
            inner(sdt_content, _sdt_template(node))
        elif tag in _WHOLE_ATOM or tag == qn("w:sdt"):
            atom([node])
        else:  # bookmarks, comment ranges, equations, tracked deletions: keep their place
            if tag in (qn("w:del"), qn("w:moveFrom")):
                warnings.add("tracked changes present: output accepts insertions")
            atom([node], marker=True)
    if field_nodes:  # unterminated field (spans paragraphs): keep what we saw as one atom
        finish_field(False)
    # markers before the first or after the last real content stay where they are, untagged
    while pieces and pieces[0].marker:
        content.remove(pieces.pop(0).atom.nodes[0])
    while pieces and pieces[-1].marker:
        content.remove(pieces.pop().atom.nodes[0])
    return pieces, content, subfields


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
    notes = {
        "/word/footnotes.xml": ("fn", BlockKind.FOOTNOTE),
        "/word/endnotes.xml": ("en", BlockKind.FOOTNOTE),
        "/word/comments.xml": ("cmt", BlockKind.COMMENT),
    }
    for part in d.part.package.iter_parts():
        tag, kind = notes.get(str(part.partname), (None, None))
        if tag:
            el = getattr(part, "_element", None)
            raw = el is None
            if raw:
                el = etree.fromstring(part.blob)
            out.append((tag, kind, el, part, raw))
    return out


def _locked_text(atoms: dict[int, AtomSpec], exclude: set[etree._Element]) -> str:
    """Text inside atoms (fields, complex controls) that will not be translated; text boxes excluded."""
    parts = []
    for spec in atoms.values():
        for node in spec.nodes:
            if node in exclude or node.tag in (qn("w:del"), qn("w:moveFrom")):
                continue
            for t in node.iter(qn("w:t")):
                hidden = False
                for a in t.iterancestors():
                    if a is node:
                        break
                    if a.tag in (qn("w:txbxContent"), MC_FALLBACK) or a in exclude:
                        hidden = True
                        break
                if not hidden and t.text:
                    parts.append(t.text)
    text = " ".join(" ".join(parts).split())
    return text if any(ch.isalpha() for ch in text) else ""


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
            pieces, content, subfields = _walk(p, warnings)
            chunks, groups, atoms = _build(pieces)
            if not chunks:
                continue
            kind, level = _kind(p, part_kind, style_names)
            block = Block(f"{tag}:{index}", kind, serialize(chunks), level=level)
            index += 1
            blocks.append(block)
            session.handles[block.id] = ParagraphHandle(p, groups, atoms, content)
            result_runs = {r for runs in subfields for r in runs}
            locked = _locked_text(atoms, result_runs)
            if locked:
                session.locked_text[block.id] = locked
            for k, runs in enumerate(subfields):  # after their paragraph: the writer moves the field first
                sub_chunks, sub_groups, sub_atoms = _build([pc for r in runs for pc in _run_pieces(r, None)])
                sub = Block(f"{block.id}.f{k}", kind, serialize(sub_chunks), level=level)
                blocks.append(sub)
                session.handles[sub.id] = ParagraphHandle(p, sub_groups, sub_atoms, list(runs))
    session.warnings = sorted(warnings)
    return Document("docx", source_lang, target_lang, blocks), session
