"""PDF writer: erase the original text of translated blocks and set the translation in the same place."""

from __future__ import annotations

import dataclasses
import functools
import html as _html
import logging
import re
from collections import defaultdict
from pathlib import Path

import pymupdf

from doctranslate.inline import Atom, parse
from doctranslate.model import BlockStatus, Document
from doctranslate.pdf.links import restore as restore_links
from doctranslate.pdf.fonts import font_archive, font_css, font_for
from doctranslate.pdf.session import BlockGeo, Box, OverflowEvent, PdfSession, SpanStyle

log = logging.getLogger(__name__)

REDACT_INSET = 1.0  # points trimmed off the top and bottom of each erased span (protects neighbouring lines)
DEFAULT_LINE_HEIGHT = 1.2  # × size, for blocks that had a single line
FIT_EPSILON = 0.01  # points
SCALE_STEPS = 7  # bisection steps when searching a scale
PLACE_MARGIN = 0.5  # points added below the measured height when inserting
WORD_SLACK = 2.0  # points kept free beside the widest word (body margin, rounding)
SHRINK_MIN = 0.75  # ladder steps 2-4 shrink no further than this
TIGHT_LINE_HEIGHT = 1.0  # ladder step 3
FORCED_MIN = 0.05  # step 5 searches down to this scale
OBSTACLE_MIN_HEIGHT = 2.0  # drawings at most this tall (rules, underlines) do not stop a block growing
EDGE_TOL = 0.5  # points
RTL_SOURCE_LINE_HEIGHT = 1.3  # most line height kept from a right-to-left source block
_BREAK_RE = re.compile(r"[ \t\n\r]+")  # where the layout may break a line (U+00A0 is not one)


def _hex(color: int) -> str:
    return f"#{color & 0xFFFFFF:06x}"


def _style_css(st: SpanStyle, base: SpanStyle) -> str:
    parts = []
    if st.family != base.family:
        parts.append(f"font-family: ds-{st.family}")
    if st.bold != base.bold:
        parts.append(f"font-weight: {'bold' if st.bold else 'normal'}")
    if st.italic != base.italic:
        parts.append(f"font-style: {'italic' if st.italic else 'normal'}")
    if st.color != base.color:
        parts.append(f"color: {_hex(st.color)}")
    # sizes relative to the paragraph's (em), so scaling the paragraph's font-size scales everything
    if st.superscript:
        parts.append(f"vertical-align: super; font-size: {st.size / base.size:.3g}em")
    elif abs(st.size - base.size) > 0.25:
        parts.append(f"font-size: {st.size / base.size:.3g}em")
    return "; ".join(parts)


def _link(uri: str, color: int, inner: str) -> str:
    # MuPDF draws <a> blue and underlined and ignores stylesheet rules for it; only an inline style wins
    return f'<a href="{_html.escape(uri)}" style="color: {_hex(color)}; text-decoration: none">{inner}</a>'


def build_html(target: str, geo: BlockGeo) -> str:
    """HTML for the tagged translation; each tag group gets the style its source span had."""
    out = []
    for chunk in parse(target):
        if isinstance(chunk, Atom):
            continue  # PDF blocks carry no atoms
        text = _html.escape(chunk.text, quote=False)
        st = geo.groups.get(chunk.group) if chunk.group is not None else None
        if st is None:
            out.append(text)
            continue
        css = _style_css(st, geo.base)
        piece = f'<span style="{css}">{text}</span>' if css else text
        if st.link and st.link != geo.base.link:
            piece = _link(st.link, st.color, piece)
        out.append(piece)
    body = "".join(out)
    if geo.base.link:
        body = _link(geo.base.link, geo.base.color, body)
    return f"<p>{body}</p>"


def _faces(geo: BlockGeo) -> frozenset[tuple[str, bool, bool]]:
    return frozenset((st.family, st.bold, st.italic) for st in [geo.base, *geo.groups.values()])


def block_css(geo: BlockGeo, line_height: float | None = None, scale: float = 1.0) -> str:
    b = geo.base
    lh = line_height or line_height_for(geo)
    return font_css(_faces(geo)) + (
        "\nbody {margin: 0}"
        f"\np {{margin: 0; padding: 0; font-family: ds-{b.family}; font-size: {b.size * scale:.4g}px;"
        f" color: {_hex(b.color)};"
        f" text-align: {geo.align}; line-height: {lh:g}; font-weight: {'bold' if b.bold else 'normal'};"
        f" font-style: {'italic' if b.italic else 'normal'}}}"
    )


@functools.cache
def _baseline_offset(family: str, bold: bool, italic: bool, line_height: float) -> float:
    """Distance from the top of a line box to the baseline, per unit of font size (measured once)."""
    probe = pymupdf.open()
    page = probe.new_page()
    geo = BlockGeo(0, (0, 0, 0, 0), [], SpanStyle("", 100.0, 0, bold, italic, False, family), {}, lines=2,
                   line_height=line_height)
    page.insert_htmlbox(pymupdf.Rect(0, 0, 500, 500), "<p>H</p>", css=block_css(geo), archive=font_archive())
    spans = [s for b in page.get_text("dict")["blocks"] for ln in b.get("lines", []) for s in ln["spans"]]
    return spans[0]["origin"][1] / 100.0 if spans else 0.9


def line_height_for(geo: BlockGeo) -> float:
    lh = geo.line_height if geo.lines > 1 else DEFAULT_LINE_HEIGHT
    # Arabic-script leading (Nastaliq ~2x the size) would leave Latin text double-spaced
    return min(lh, RTL_SOURCE_LINE_HEIGHT) if geo.rtl else lh


def text_rect(geo: BlockGeo, line_height: float | None = None, scale: float = 1.0) -> pymupdf.Rect:
    """Where the translation goes: the original lines' area, with the first baseline of text set at ``scale``
    on the original first baseline."""
    lh = line_height or line_height_for(geo)
    size = geo.base.size
    x0 = min(r[0] for r in geo.span_rects) if geo.span_rects else geo.box[0]
    if not geo.marker:
        x0 = min(x0, geo.box[0])
    baseline = geo.baseline if geo.baseline is not None else geo.box[1] + 0.8 * size
    y0 = baseline - _baseline_offset(geo.base.family, geo.base.bold, geo.base.italic, round(lh, 2)) * size * scale
    y1 = max(y0 + geo.lines * lh * size, geo.box[3])
    return pymupdf.Rect(x0, y0, geo.box[2] + 1, y1)


def needed_height(html: str, css: str, width: float) -> float:
    """Height the HTML takes when laid out at full size in the given width."""
    story = pymupdf.Story(html, user_css="body {margin:1px;}" + css, archive=font_archive())
    fit = story.fit_height(width)
    return fit.filled[3] if fit.big_enough else float("inf")


def widest_word(target: str, geo: BlockGeo) -> float:
    """Width of the longest word at full size: a word cannot wrap, so the text must shrink until it fits."""
    # breaks only at ordinary spaces (not U+00A0), and a word runs on across tags ("ELEVATION" + "[B]")
    widest = current = 0.0
    for chunk in parse(target):
        if isinstance(chunk, Atom):
            continue
        st = geo.groups.get(chunk.group, geo.base) if chunk.group is not None else geo.base
        font = font_for(st.family, st.bold, st.italic)
        pieces = _BREAK_RE.split(chunk.text)
        for i, piece in enumerate(pieces):
            if i > 0:  # a break came before this piece
                current = 0.0
            current += font.text_length(piece, fontsize=st.size)
            widest = max(widest, current)
    return widest


def best_scale(html: str, css: str, width: float, height: float, scale_min: float, word: float = 0.0,
               scale_max: float = 1.0) -> float | None:
    """Largest scale in [scale_min, scale_max] at which the HTML fits width × height (to within 1/2**SCALE_STEPS of
    the bracket), or None. ``word``: width of the widest word at full size.

    Each layout costs milliseconds, so the search starts from an estimate: at scale s the text takes about
    s² of its full-size height (the lines are s times as tall and s times as many), and a word must fit."""

    def fits(scale: float) -> bool:
        if word * scale > width - WORD_SLACK:
            return False
        return needed_height(html, css, width / scale) * scale <= height + FIT_EPSILON

    if fits(scale_max):
        return scale_max
    full = needed_height(html, css, width)
    guess = (height / full) ** 0.5 if full > 0 else scale_max
    if word > 0:
        guess = min(guess, (width - WORD_SLACK) / word)
    guess = min(max(guess, scale_min), scale_max)
    if fits(guess):
        lo, hi = guess, min(scale_max, guess * 1.15)
        if hi > lo and fits(hi):
            lo, hi = hi, scale_max
    else:
        lo, hi = max(scale_min, guess * 0.85), guess
        if not fits(lo):
            if lo <= scale_min or not fits(scale_min):
                return None
            lo, hi = scale_min, lo
    for _ in range(SCALE_STEPS):
        if hi - lo < 0.005:
            break
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if fits(mid) else (lo, mid)
    return lo


def place(page: pymupdf.Page, rect: pymupdf.Rect, html: str, css: str) -> pymupdf.Rect:
    """Insert the HTML as sized by ``css`` (the scale is in its font-size), top-left at rect's. Returns the rect
    the text takes.

    The box handed to insert_htmlbox is the measured height plus a margin: PyMuPDF's own fit search can accept
    a box that is an exact multiple of the line height and silently drop the lines that follow. scale_low=1
    keeps insert_htmlbox from choosing a size of its own."""
    height = needed_height(html, css, rect.width)
    box = _unrotated(page, pymupdf.Rect(rect.x0, rect.y0, rect.x1, rect.y0 + height + PLACE_MARGIN))
    spare, _ = page.insert_htmlbox(box, html, css=css, scale_low=1, rotate=page.rotation, archive=font_archive())
    if spare < 0:  # should not happen after measuring; never lose text
        page.insert_htmlbox(box, html, css=css, scale_low=0, rotate=page.rotation, archive=font_archive())
    return pymupdf.Rect(rect.x0, rect.y0, rect.x1, rect.y0 + height)


def _unrotated(page: pymupdf.Page, rect: pymupdf.Rect) -> pymupdf.Rect:
    """Screen coordinates (the reader's) -> the unrotated page space that redactions and insert_htmlbox use."""
    return rect * page.derotation_matrix if page.rotation else rect


def _on_screen(page: pymupdf.Page, box) -> Box:
    """Unrotated page space (images, drawings) -> screen coordinates."""
    return tuple(pymupdf.Rect(box) * page.rotation_matrix) if page.rotation else tuple(box)


def _cut_around(rect: pymupdf.Rect, keep: list[Box]) -> list[pymupdf.Rect]:
    """rect minus the x-ranges of the kept letters that touch it: a redaction removes every glyph it touches,
    so a kept letter (a diagonal watermark over a paragraph) must lie outside every erase rect."""
    gaps = sorted((max(k[0], rect.x0), min(k[2], rect.x1)) for k in keep
                  if k[0] < rect.x1 and k[2] > rect.x0 and k[1] < rect.y1 and k[3] > rect.y0)
    pieces, x = [], rect.x0
    for a, b in gaps:
        if a > x:
            pieces.append(pymupdf.Rect(x, rect.y0, a, rect.y1))
        x = max(x, b)
    if x < rect.x1:
        pieces.append(pymupdf.Rect(x, rect.y0, rect.x1, rect.y1))
    return pieces


def _erase(page: pymupdf.Page, geos: list[BlockGeo], keep: list[Box] = (), warnings: list[str] | None = None) -> None:
    boxes = [pymupdf.Rect(g.box) for g in geos]
    for link in page.get_links():
        if any(link["from"].intersects(b) for b in boxes):
            page.delete_link(link)  # re-created from the <a> tags (internal links: see pdf/links.py)
    cut = False
    for g in geos:
        for r in g.span_rects:
            rr = pymupdf.Rect(r)
            rr.y0 += REDACT_INSET
            rr.y1 -= REDACT_INSET
            if rr.is_empty:
                continue
            pieces = _cut_around(rr, list(keep))
            cut = cut or len(pieces) != 1 or pieces[0] != rr
            for piece in pieces:
                page.add_redact_annot(_unrotated(page, piece))
    if cut and warnings is not None:
        warnings.append(f"kept text overlaps translated text on page {page.number + 1}; "
                        "some original letters may remain under it")
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                          text=pymupdf.PDF_REDACT_TEXT_REMOVE)


def free_below(box: Box, obstacles: list[Box], page_bottom: float) -> float:
    """The y coordinate a block may grow down to: the top of the nearest obstacle below it that overlaps it
    horizontally, the bottom of an obstacle around it (a table cell, a panel), or ``page_bottom``."""
    x0, y0, x1, y1 = box
    limit = page_bottom
    for ox0, oy0, ox1, oy1 in obstacles:
        if min(x1, ox1) - max(x0, ox0) <= 0:
            continue
        if oy0 >= y1 - EDGE_TOL:
            limit = min(limit, oy0)
        elif oy0 <= y0 + EDGE_TOL and oy1 >= y1 - EDGE_TOL:
            limit = min(limit, oy1)
    return max(limit, y1)


def _free_across(box: Box, obstacles: list[Box], text_x: tuple[float, float]) -> tuple[float, float]:
    """How far a single line may widen left and right: up to the nearest obstacle on its row, or the page's
    text margins."""
    x0, y0, x1, y1 = box
    left, right = min(text_x[0], x0), max(text_x[1], x1)
    for ox0, oy0, ox1, oy1 in obstacles:
        if min(y1, oy1) - max(y0, oy0) <= EDGE_TOL:
            continue
        if ox1 <= x0 + EDGE_TOL:
            left = max(left, ox1)
        elif ox0 >= x1 - EDGE_TOL:
            right = min(right, ox0)
        elif ox0 <= x0 + EDGE_TOL and ox1 >= x1 - EDGE_TOL and oy0 <= y0 + EDGE_TOL and oy1 >= y1 - EDGE_TOL:
            left, right = max(left, ox0), min(right, ox1)  # a cell or panel around the line: stay inside it
    return left, right


def _widened(geo: BlockGeo, rect: pymupdf.Rect, obstacles: list[Box], text_x: tuple[float, float] | None
             ) -> pymupdf.Rect:
    """A one-line block (a title, a heading, a label) may use free space on its row before it shrinks:
    the bundled fonts are often wider than the original."""
    if geo.lines != 1 or text_x is None:
        return rect
    left, right = _free_across(geo.box, obstacles, text_x)
    gutter = geo.base.size  # keep a neighbour's gutter clear
    left = min(left + gutter if left > text_x[0] else left, geo.box[0])
    right = max(right - gutter if right < text_x[1] else right, geo.box[2])
    r = pymupdf.Rect(rect)
    if geo.align == "left" or geo.align == "justify":
        r.x1 = max(r.x1, right)
    elif geo.align == "right":
        r.x0 = min(r.x0, left)
    else:
        grow = max(0.0, min(r.x0 - left, right - r.x1))
        r.x0, r.x1 = r.x0 - grow, r.x1 + grow
    return r


def _mirrored(geo: BlockGeo, obstacles: list[Box], text_x: tuple[float, float] | None
              ) -> tuple[BlockGeo, pymupdf.Rect]:
    """A right-aligned right-to-left block translated into a left-to-right language: set it left-aligned,
    from the free space on its left (the page's text margin when nothing is in the way)."""
    geo = dataclasses.replace(geo, align="left")
    rect = text_rect(geo)
    if text_x is not None:
        left, _ = _free_across(geo.box, obstacles, text_x)
        if left > text_x[0]:
            left += geo.base.size  # keep a neighbour's gutter clear
        rect.x0 = min(rect.x0, left)
    return geo, rect


def _try(geo: BlockGeo, html: str, rect: pymupdf.Rect, y1: float, scale_min: float, word: float
         ) -> tuple[float, float] | None:
    """(line height, scale) of the first of ladder steps 1-3 that fits between rect's sides and y1.
    Scales are relative to the original size; "full size" is geo.fit (the bundled font at the original width)."""
    lh0 = line_height_for(geo)
    for lh in [lh0] + ([TIGHT_LINE_HEIGHT] if lh0 > TIGHT_LINE_HEIGHT else []):
        scale = _scale_in(geo, html, rect, y1, lh, scale_min, word)
        if scale is not None:
            return lh, scale
    return None


def _scale_in(geo: BlockGeo, html: str, rect: pymupdf.Rect, y1: float, lh: float, scale_min: float, word: float
              ) -> float | None:
    css = block_css(geo, lh)
    top = text_rect(geo, lh, geo.fit).y0
    scale = best_scale(html, css, rect.width, y1 - top, scale_min, word, geo.fit)
    if scale is None or scale >= geo.fit:
        return scale
    # shrinking lowers the first line's top a little (the baseline stays put): check the text still ends by y1
    while scale >= scale_min:
        top = text_rect(geo, lh, scale).y0
        if needed_height(html, css, rect.width / scale) * scale <= y1 - top + FIT_EPSILON:
            return scale
        scale *= 0.98
    return None


def fit_block(page: pymupdf.Page, geo: BlockGeo, html: str, obstacles: list[Box], page_bottom: float,
              block_id: str = "", word: float = 0.0, text_x: tuple[float, float] | None = None
              ) -> tuple[Box, OverflowEvent | None]:
    """Run the overflow ladder (M2 design §5.5) and write the block at the first step that fits: original
    size, shrunk (to 75%), tightened (line height 1.0, to 75%), grown (into free space below, steps 1-3
    again), forced (any scale). Text is never cut off. Returns the rect used and the event (None at step 1)."""
    if geo.rtl and geo.align == "right":
        geo, rect = _mirrored(geo, obstacles, text_x)
    else:
        rect = _widened(geo, text_rect(geo), obstacles, text_x)
    lh0 = line_height_for(geo)

    def event(step: str, scale: float) -> OverflowEvent:
        return OverflowEvent(block_id, geo.page + 1, step, round(scale, 3))

    ev: OverflowEvent | None = None
    shrink_min = SHRINK_MIN * geo.fit
    got = _try(geo, html, rect, rect.y1, shrink_min, word)
    y1 = rect.y1
    if got is not None:
        lh, scale = got
        if lh != lh0:
            ev = event("tightened", scale)
        elif scale < geo.fit:
            ev = event("shrunk", scale)
    else:
        grown = free_below(geo.box, obstacles, page_bottom)
        if grown > rect.y1 + EDGE_TOL:
            got = _try(geo, html, rect, grown, shrink_min, word)
            if got is not None:
                y1 = grown
                ev = event("grown", got[1])
        if got is None:
            y1 = max(grown, rect.y1)
            lh = min(lh0, TIGHT_LINE_HEIGHT)
            scale = _scale_in(geo, html, rect, y1, lh, FORCED_MIN, word) or FORCED_MIN
            got = (lh, scale)
            ev = event("forced", scale)
    lh, scale = got
    r = text_rect(geo, lh, scale)
    r.x0, r.x1 = rect.x0, rect.x1
    used = place(page, r, html, block_css(geo, lh, scale))
    return tuple(used), ev


def write_block(page: pymupdf.Page, block_id: str, target: str, geo: BlockGeo, session: PdfSession,
                obstacles: list[Box], page_bottom: float, text_x: tuple[float, float] | None = None) -> Box:
    rect, ev = fit_block(page, geo, build_html(target, geo), obstacles, page_bottom, block_id,
                         widest_word(target, geo), text_x)
    if ev is not None:
        session.overflow.append(ev)
    return rect


def _page_obstacles(page: pymupdf.Page) -> list[Box]:
    """Images and drawings, screen coordinates. A path of several items (a whole table drawn as one path) gives
    each line and box on its own, so its rules become cell borders instead of one box around the table."""
    out = [_on_screen(page, i["bbox"]) for i in page.get_image_info()]
    for d in page.get_drawings():
        items = d["items"]
        if len(items) > 1 and all(it[0] in ("l", "re") for it in items):
            for it in items:
                r = pymupdf.Rect(it[1], it[2]) if it[0] == "l" else pymupdf.Rect(it[1])
                r = pymupdf.Rect(_on_screen(page, r))
                if r.height > OBSTACLE_MIN_HEIGHT or r.width > OBSTACLE_MIN_HEIGHT:  # a rule either way
                    out.append(tuple(r))
            continue
        r = pymupdf.Rect(_on_screen(page, d["rect"]))
        if r.height > OBSTACLE_MIN_HEIGHT:  # vertical lines count too (zero width)
            out.append(tuple(r))
    return out


def write_pdf(doc: Document, session: PdfSession, out_path: Path) -> None:
    pdf = pymupdf.open(session.path)
    by_page: dict[int, list] = defaultdict(list)
    for b in doc.blocks:
        if b.status == BlockStatus.TRANSLATED and b.target is not None and b.id in session.geo:
            by_page[session.geo[b.id].page].append(b)
    all_geo: dict[int, list[tuple[str, BlockGeo]]] = defaultdict(list)
    for bid, g in session.geo.items():
        all_geo[g.page].append((bid, g))
    for pno in sorted(by_page):
        page = pdf[pno]
        blocks = by_page[pno]
        text_boxes = [g.box for _, g in all_geo[pno]] + list(session.kept_boxes.get(pno, []))
        page_bottom = max(b[3] for b in text_boxes)  # the bottom margin is where the original text ended
        text_x = (min(b[0] for b in text_boxes), max(b[2] for b in text_boxes))
        drawn = _page_obstacles(page)  # read before erasing and writing
        _erase(page, [session.geo[b.id] for b in blocks], session.kept_glyphs.get(pno, []), session.warnings)
        placed: list[Box] = []
        for b in blocks:
            others = [g.box for bid, g in all_geo[pno] if bid != b.id]
            obstacles = others + list(session.kept_boxes.get(pno, [])) + drawn + placed
            placed.append(write_block(page, b.id, b.target, session.geo[b.id], session, obstacles, page_bottom,
                                      text_x))
        restore_links(pdf.reload_page(page))  # internal links travelled as private URIs (reload: new links)
    session.pages_out = pdf.page_count
    pdf.subset_fonts()
    pdf.save(out_path, garbage=3, deflate=True)
    pdf.close()
    log.info("wrote %d translated blocks on %d pages", sum(len(v) for v in by_page.values()), len(by_page))
