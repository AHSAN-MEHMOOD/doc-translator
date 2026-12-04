"""PDF reader: text-based PDF → Document (tagged blocks) + PdfSession (geometry and styles)."""

from __future__ import annotations

import logging
from pathlib import Path

import pymupdf

from doctranslate.model import Block, BlockStatus, Document
from doctranslate.pdf.extract import EncryptedPdfError, Line, page_lines, preflight
from doctranslate.pdf.group import RawBlock, align_of, group_lines, line_height_of, to_tagged, unreadable
from doctranslate.pdf.session import BlockGeo, Box, PdfSession

log = logging.getLogger(__name__)

FIGURE_MAX_AREA = 0.3  # images covering less of the page than this may be figures ...
FIGURE_MAX_LINES = 6  # ... and text over a figure is kept only if it is a few labels, not a story


def _inside_any(line: Line, boxes: list[Box]) -> bool:
    r = pymupdf.Rect(line.bbox)
    centre = (r.tl + r.br) / 2
    return any(pymupdf.Rect(b).contains(centre) for b in boxes)


def _table_cells(page: pymupdf.Page) -> list[Box]:
    try:
        tables = page.find_tables().tables
    except Exception:  # table detection is a heuristic; never let it stop the read
        log.warning("table detection failed on page %d", page.number + 1)
        return []
    return [tuple(c) for t in tables for c in t.cells if c]


def reading_order(blocks: list[RawBlock], page_width: float) -> list[RawBlock]:
    """Top to bottom; between full-width blocks, the left column before the right column."""
    mid = page_width / 2
    out: list[RawBlock] = []
    band: list[RawBlock] = []

    def flush():
        out.extend(sorted(band, key=lambda b: (b.bbox[0] >= mid, b.bbox[1])))
        band.clear()

    for b in sorted(blocks, key=lambda b: (b.bbox[1], b.bbox[0])):
        x0, _, x1, _ = b.bbox
        if x0 < mid < x1:  # crosses the middle: full width
            flush()
            out.append(b)
        else:
            band.append(b)
    flush()
    return out


def read_pdf(path: Path, source_lang: str, target_lang: str) -> tuple[Document, PdfSession]:
    pdf = pymupdf.open(path)
    if pdf.needs_pass:
        raise EncryptedPdfError()
    scanned = preflight(pdf)
    session = PdfSession(path=Path(path), page_count=pdf.page_count, scanned_pages=scanned)
    doc = Document(format="pdf", source_lang=source_lang, target_lang=target_lang)

    for page in pdf:
        if page.number + 1 in scanned:
            continue
        area = abs(page.rect)
        # text over a figure is kept; text over a large (background) picture is ordinary text
        page_text = page_lines(page)
        images = [tuple(i["bbox"]) for i in page.get_image_info()
                  if abs(pymupdf.Rect(i["bbox"]) & page.rect) < FIGURE_MAX_AREA * area]
        images = [b for b in images if sum(_inside_any(ln, [b]) for ln in page_text) <= FIGURE_MAX_LINES]
        lines: list[Line] = []
        for ln in page_text:
            if not ln.horizontal:
                session.kept["rotated"] += 1
            elif _inside_any(ln, images):
                session.kept["in_image"] += 1
            else:
                lines.append(ln)
        raw = group_lines(lines, _table_cells(page), page.number)
        for n, rb in enumerate(reading_order(raw, page.rect.width)):
            tagged, base, groups, rects = to_tagged(rb)
            if not tagged:
                continue
            block = Block(id=f"p{page.number + 1}-b{n}", kind=rb.kind, source=tagged, level=rb.level)
            if unreadable(rb.text):
                block.status, block.target, block.error = BlockStatus.FAILED, tagged, "unreadable source text"
            doc.blocks.append(block)
            session.geo[block.id] = BlockGeo(
                page=page.number, box=rb.bbox, span_rects=rects, base=base, groups=groups,
                align=align_of(rb, page.rect.width), line_height=line_height_of(rb), marker=rb.marker,
            )
    pdf.close()
    log.info("read %d blocks from %d pages (%d scanned)", len(doc.blocks), session.page_count, len(scanned))
    return doc, session
