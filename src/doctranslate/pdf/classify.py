"""Geometry-only block classification (no layout model in M2; see the M2 design §4.2)."""

from __future__ import annotations

import re
from collections import Counter

import pymupdf

from doctranslate.model import BlockKind
from doctranslate.pdf.group import LIST_MARKER_RE, RawBlock, line_size
from doctranslate.pdf.session import Box

__all__ = ["LIST_MARKER_RE", "body_size", "classify"]

HEADER_BAND = 0.08  # top/bottom share of the page height where headers and footers live
HEADER_REPEAT = 0.5  # ... repeated (digits ignored) on at least this share of the pages
HEADING_SIZE = 1.2  # × body size
HEADING_MAX_WORDS = 12  # a bold line shorter than this is a heading
FOOTNOTE_SIZE = 0.8  # × body size, at most
FOOTNOTE_ZONE = 0.75  # starts below this share of the page height
CAPTION_GAP = 40.0  # points between a caption and its figure or table
CAPTION_RE = re.compile(r"^(figure|fig\.|table|chart|graph|map|photo)\s*[\dIVX]", re.I)


def body_size(pages: list[list[RawBlock]]) -> float:
    sizes: Counter = Counter()
    for blocks in pages:
        for rb in blocks:
            for ln in rb.lines:
                for s in ln.spans:
                    sizes[s.style.size] += len(s.text.strip())
    return sizes.most_common(1)[0][0] if sizes else 10.0


def _norm(text: str) -> str:
    """Digits ignored and word order ignored: running headers swap their parts on facing pages."""
    return " ".join(sorted(re.sub(r"\d+", "", text).lower().split()))


def _block_size(rb: RawBlock) -> float:
    return Counter(line_size(ln) for ln in rb.lines).most_common(1)[0][0]


def _all_bold(rb: RawBlock) -> bool:
    spans = [s for ln in rb.lines for s in ln.spans if s.text.strip()]
    return bool(spans) and all(s.style.bold for s in spans)


def _near(box: Box, objects: list[Box]) -> bool:
    b = pymupdf.Rect(box)
    for o in objects:
        r = pymupdf.Rect(o)
        overlap_x = min(b.x1, r.x1) - max(b.x0, r.x0)
        gap = max(b.y0 - r.y1, r.y0 - b.y1)
        if overlap_x > 0 and gap <= CAPTION_GAP:
            return True
    return False


def _rule_above(box: Box, rules: list[Box]) -> bool:
    b = pymupdf.Rect(box)
    return any(r[3] <= b.y0 + 1 and b.y0 - r[3] < 30 and r[0] <= b.x0 + 5 for r in rules)


def classify(
    pages: list[list[RawBlock]],
    page_rects: list[pymupdf.Rect],
    body: float,
    objects: list[list[Box]] | None = None,
    rules: list[list[Box]] | None = None,
) -> None:
    """Set kind, level and marker of every block in place. ``objects``: images and tables per page;
    ``rules``: short horizontal lines per page."""
    objects = objects or [[] for _ in pages]
    rules = rules or [[] for _ in pages]
    n_pages = len(pages)

    band_texts: Counter = Counter()
    for pno, blocks in enumerate(pages):
        h = page_rects[pno].height
        seen = {_norm(rb.text) for rb in blocks if rb.bbox[3] <= HEADER_BAND * h or rb.bbox[1] >= (1 - HEADER_BAND) * h}
        band_texts.update(t for t in seen if t)

    headings: list[tuple[RawBlock, float]] = []
    for pno, blocks in enumerate(pages):
        h = page_rects[pno].height
        for rb in blocks:
            size = _block_size(rb)
            x0, y0, x1, y1 = rb.bbox
            marker = LIST_MARKER_RE.match(rb.lines[0].text)
            if rb.cell is not None:
                rb.kind = BlockKind.TABLE_CELL
            elif n_pages > 1 and band_texts[_norm(rb.text)] >= max(2, HEADER_REPEAT * n_pages) and (
                    y1 <= HEADER_BAND * h or y0 >= (1 - HEADER_BAND) * h):
                rb.kind = BlockKind.HEADER if y1 <= HEADER_BAND * h else BlockKind.FOOTER
            elif size <= FOOTNOTE_SIZE * body and y0 >= FOOTNOTE_ZONE * h and (
                    _rule_above(rb.bbox, rules[pno]) or rb.text[:1].isdigit()
                    or rb.lines[0].spans[0].style.superscript):
                rb.kind = BlockKind.FOOTNOTE
            elif CAPTION_RE.match(rb.text) and _near(rb.bbox, objects[pno]):
                rb.kind = BlockKind.CAPTION
            elif marker:
                rb.kind = BlockKind.LIST_ITEM
                rb.marker = marker.group(1)
                rb._marker_chars = len(marker.group(0))
            elif size >= HEADING_SIZE * body or (
                    _all_bold(rb) and len(rb.lines) == 1 and len(rb.text.split()) < HEADING_MAX_WORDS):
                rb.kind = BlockKind.HEADING
                headings.append((rb, size))
            else:
                rb.kind = BlockKind.PARAGRAPH

    sizes = sorted({round(s, 1) for _, s in headings}, reverse=True)
    for rb, size in headings:
        rb.level = sizes.index(round(size, 1)) + 1
