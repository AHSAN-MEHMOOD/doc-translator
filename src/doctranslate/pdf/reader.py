"""PDF reader: text-based PDF → Document (tagged blocks) + PdfSession (geometry and styles)."""

from __future__ import annotations

import logging
import re
from collections import Counter
from pathlib import Path

import pymupdf

from doctranslate.model import Block, BlockStatus, Document
from doctranslate.pdf.classify import body_size, classify
from doctranslate.pdf.extract import (
    DOT_GLYPH_SHARE, NASTALIQ_DOTS_WARNING, EncryptedPdfError, Line, detached_dot_share, has_rtl_text, page_lines,
    preflight,
)
from doctranslate.pdf.fonts import font_for
from doctranslate.pdf.group import RawBlock, align_of, group_lines, line_height_of, to_tagged, unreadable_block
from doctranslate.pdf.rtl import is_rtl_text
from doctranslate.pdf.session import BlockGeo, Box, PdfSession

log = logging.getLogger(__name__)

FIGURE_MAX_AREA = 0.3  # images covering less of the page than this may be figures ...
FIGURE_MAX_LINES = 6  # ... and text over a figure is kept only if it is a few labels, not a story
FIT_MIN = 0.8  # the width fit never sets text smaller than this share of the original size
NASTALIQ_FIT = 0.75  # Nastaliq sizes run large next to Latin text (Urdu Typesetting 16pt ~ Latin 12pt)
_NASTALIQ_RE = re.compile(r"nastaliq|nastaleeq|urdu ?typesetting|jameel|nafees|noori", re.I)


def _inside_any(line: Line, boxes: list[Box]) -> bool:
    r = pymupdf.Rect(line.bbox)
    centre = (r.tl + r.br) / 2
    return any(pymupdf.Rect(b).contains(centre) for b in boxes)


def _on_screen(page: pymupdf.Page, box) -> Box:
    """Unrotated page space (images, drawings, tables) -> screen coordinates, where the text lines are."""
    return tuple(pymupdf.Rect(box) * page.rotation_matrix) if page.rotation else tuple(box)


def _tables(page: pymupdf.Page) -> tuple[list[Box], list[Box]]:
    """(cell boxes, table boxes) of the page."""
    try:
        tables = page.find_tables().tables
    except Exception:  # table detection is a heuristic; never let it stop the read
        log.warning("table detection failed on page %d", page.number + 1)
        return [], []
    return ([_on_screen(page, c) for t in tables for c in t.cells if c],
            [_on_screen(page, t.bbox) for t in tables])


def _short_rules(page: pymupdf.Page) -> list[Box]:
    """Thin horizontal lines narrower than half the page (footnote separators and the like)."""
    out = []
    for d in page.get_drawings():
        r = pymupdf.Rect(_on_screen(page, d["rect"]))
        if r.height <= 2 and 10 < r.width < page.rect.width / 2:
            out.append(tuple(r))
    return out


def _h_edges(page: pymupdf.Page) -> list[Box]:
    """Every horizontal line drawn on the page: rules, and the top and bottom edges of boxes."""
    out: list[Box] = []
    m = page.rotation_matrix if page.rotation else pymupdf.Identity  # to screen coordinates
    for d in page.get_drawings():
        for item in d["items"]:
            if item[0] == "l":
                a, b = item[1] * m, item[2] * m
                if abs(a.y - b.y) < 1 and abs(a.x - b.x) > 5:
                    out.append((min(a.x, b.x), a.y - 0.5, max(a.x, b.x), a.y + 0.5))
            elif item[0] == "re":
                r = pymupdf.Rect(item[1]) * m
                if r.width > 5:
                    out.append((r.x0, r.y0 - 0.5, r.x1, r.y0 + 0.5))
                    out.append((r.x0, r.y1 - 0.5, r.x1, r.y1 + 0.5))
    return out


def _measure_widths(lines: list[Line], ink: Counter, bundled: Counter) -> None:
    """Add each span's drawn width and its width in the bundled font, per original font."""
    for ln in lines:
        for sp in ln.spans:
            chars = [c for c in sp.chars if not c.c.isspace()]
            if len(chars) < 3:
                continue
            st = sp.style
            ink[st.font] += chars[-1].bbox[2] - chars[0].bbox[0]
            bundled[st.font] += font_for(st.family, st.bold, st.italic).text_length(sp.text.strip(), fontsize=st.size)


def width_fit(font: str, ink: float, bundled: float) -> float:
    """Size factor at which the bundled font matches the original's text width (FIT_MIN..1). Nastaliq fonts get
    a fixed factor: their widths cannot be compared with Latin text."""
    if _NASTALIQ_RE.search(font):
        return NASTALIQ_FIT
    if bundled <= 0:
        return 1.0
    return min(1.0, max(FIT_MIN, ink / bundled))


def reading_order(blocks: list[RawBlock], page_width: float, rtl: bool = False) -> list[RawBlock]:
    """Top to bottom; between full-width blocks, the left column before the right one (right first on
    right-to-left pages)."""
    mid = page_width / 2
    out: list[RawBlock] = []
    band: list[RawBlock] = []

    def flush():
        out.extend(sorted(band, key=lambda b: ((b.bbox[0] >= mid) != rtl, b.bbox[1])))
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

    pages: list[list[RawBlock]] = []
    page_rects: list[pymupdf.Rect] = []
    objects: list[list[Box]] = []
    rules: list[list[Box]] = []
    ink: Counter = Counter()
    bundled: Counter = Counter()
    for page in pdf:
        page_rects.append(page.rect)
        if page.number + 1 in scanned:
            pages.append([]), objects.append([]), rules.append([])
            continue
        area = abs(page.rect)
        page_text = page_lines(page)
        all_images = [_on_screen(page, i["bbox"]) for i in page.get_image_info()]
        # text over a figure is kept; text over a large (background) picture or a story panel is ordinary text
        figures = [b for b in all_images if abs(pymupdf.Rect(b) & page.rect) < FIGURE_MAX_AREA * area
                   and sum(_inside_any(ln, [b]) for ln in page_text) <= FIGURE_MAX_LINES]
        lines: list[Line] = []
        for ln in page_text:
            if not ln.horizontal:
                session.kept["rotated"] += 1
            elif _inside_any(ln, figures):
                session.kept["in_image"] += 1
            else:
                lines.append(ln)
                continue
            session.kept_boxes.setdefault(page.number, []).append(ln.bbox)
            session.kept_glyphs.setdefault(page.number, []).extend(
                ch.bbox for sp in ln.spans for ch in sp.chars if not ch.c.isspace())
        if (has_rtl_text(page) and NASTALIQ_DOTS_WARNING not in session.warnings
                and detached_dot_share(page) > DOT_GLYPH_SHARE):
            session.warnings.append(NASTALIQ_DOTS_WARNING)
        if not has_rtl_text(page):
            _measure_widths(lines, ink, bundled)
        cells, table_boxes = _tables(page)
        grouped = group_lines(lines, cells, page.number, _h_edges(page) if cells else [])
        pages.append(reading_order(grouped, page.rect.width, has_rtl_text(page)))
        objects.append(all_images + table_boxes)
        rules.append(_short_rules(page))

    classify(pages, page_rects, body_size(pages), objects, rules)
    # Noto is wider than most fonts (Calibri, Times): one factor per font keeps paragraphs at one size
    fit_cache: dict[str, float] = {}

    for pno, blocks in enumerate(pages):
        width = page_rects[pno].width
        for n, rb in enumerate(blocks):
            rtl = is_rtl_text(rb.text)
            tagged, base, groups, rects = to_tagged(rb)
            if not tagged:
                continue
            block = Block(id=f"p{pno + 1}-b{n}", kind=rb.kind, source=tagged, level=rb.level)
            if unreadable_block(rb):
                block.status, block.target, block.error = BlockStatus.FAILED, tagged, "unreadable source text"
            doc.blocks.append(block)
            session.geo[block.id] = BlockGeo(
                page=pno, box=rb.bbox, span_rects=rects, base=base, groups=groups,
                align=align_of(rb, width, rtl), line_height=line_height_of(rb), marker=rb.marker,
                baseline=rb.lines[0].baseline, lines=len(rb.lines), rtl=rtl,
                fit=fit_cache.setdefault(base.font, round(width_fit(base.font, ink[base.font], bundled[base.font]), 3)),
            )
    pdf.close()
    log.info("read %d blocks from %d pages (%d scanned)", len(doc.blocks), session.page_count, len(scanned))
    return doc, session
