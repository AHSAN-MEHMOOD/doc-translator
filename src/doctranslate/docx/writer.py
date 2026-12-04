"""Write translated blocks back into the .docx, rebuilding each paragraph's runs.

Only TRANSLATED blocks are touched; FAILED and SKIPPED paragraphs keep their original XML.
Atom nodes are MOVED from their old position (never copied), see reader.py.
"""

from __future__ import annotations

import copy
from pathlib import Path

from docx.oxml.ns import qn
from lxml import etree

from doctranslate.docx.direction import apply_direction
from doctranslate.docx.reader import DocxSession, ParagraphHandle, RunGroup, wrapper_key
from doctranslate.inline import Atom, parse
from doctranslate.languages import get_language
from doctranslate.model import BlockStatus, Document

_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


def _text_run(group: RunGroup, text: str) -> etree._Element:
    run = etree.Element(qn("w:r"))
    if group.rpr is not None:
        run.append(copy.deepcopy(group.rpr))
    t = etree.SubElement(run, qn("w:t"))
    t.text = text
    t.set(_XML_SPACE, "preserve")
    return run


def _new_wrapper(template: etree._Element) -> tuple[etree._Element, etree._Element]:
    """A fresh wrapper from its template, and the element its runs go into."""
    wrapper = copy.deepcopy(template)
    inner = wrapper.find(qn("w:sdtContent")) if wrapper.tag == qn("w:sdt") else None
    return wrapper, (wrapper if inner is None else inner)


def rebuild_paragraph(h: ParagraphHandle, target: str) -> None:
    """Replace the paragraph's content nodes with runs built from `target`."""
    # the container is the paragraph, or for a field's display text the element holding its runs
    p = h.content_nodes[0].getparent() if h.content_nodes else h.p
    insert_at = p.index(h.content_nodes[0]) if h.content_nodes else len(p)

    built: list[tuple[etree._Element, etree._Element | None]] = []  # (node, hyperlink template)
    for chunk in parse(target):
        if isinstance(chunk, Atom):
            spec = h.atoms[chunk.id]
            if spec.wrap:
                run = etree.Element(qn("w:r"))
                if spec.rpr is not None:
                    run.append(copy.deepcopy(spec.rpr))
                run.append(spec.nodes[0])  # move
                built.append((run, spec.hyperlink))
            else:
                built.extend((node, spec.hyperlink) for node in spec.nodes)
        elif chunk.text:
            group = h.groups[0 if chunk.group is None else chunk.group]
            built.append((_text_run(group, chunk.text), group.hyperlink))

    # wrap consecutive nodes that share a wrapper (hyperlink or content control)
    final: list[etree._Element] = []
    current_key, wrapper = None, None
    for node, hl in built:
        key = wrapper_key(hl)
        if key is None:
            final.append(node)
            current_key, wrapper = None, None
            continue
        if key != current_key:
            outer, wrapper = _new_wrapper(hl)
            final.append(outer)
            current_key = key
        wrapper.append(node)

    for node in h.content_nodes:
        if node.getparent() is p:
            p.remove(node)
    for offset, node in enumerate(final):
        p.insert(insert_at + offset, node)


def write_docx(doc: Document, session: DocxSession, out_path: Path) -> None:
    for block in doc.blocks:
        if block.status == BlockStatus.TRANSLATED and block.target is not None:
            rebuild_paragraph(session.handles[block.id], block.target)
            for sdt in session.handles[block.id].p.iterancestors(qn("w:sdt")):  # bound controls revert text
                for binding in sdt.findall(f"{qn('w:sdtPr')}/{qn('w:dataBinding')}"):
                    binding.getparent().remove(binding)
    apply_direction(doc, session, get_language(doc.source_lang), get_language(doc.target_lang))
    for part, root in session.raw_parts:
        part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    session.docx.save(str(out_path))
