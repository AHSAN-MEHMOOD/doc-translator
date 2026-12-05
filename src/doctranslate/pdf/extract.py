"""Low-level text extraction: preflight checks, and characters/spans/lines with their styles."""

from __future__ import annotations

from dataclasses import dataclass

import pymupdf

from doctranslate.pdf import links as links_mod

from doctranslate.languages import RTL_CHAR_RE
from doctranslate.pdf.fonts import family_for
from doctranslate.pdf.rtl import ZERO_SPACE, is_rtl_text, repair_line
from doctranslate.pdf.session import Box, SpanStyle

# rawdict without TEXT_PRESERVE_LIGATURES, so MuPDF expands ligatures (ﬁ → f, i)
TEXT_FLAGS = pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_LIGATURES

SCANNED_MIN_LETTERS = 20  # a page with fewer visible letters than this ...
SCANNED_MIN_IMAGE_AREA = 0.5  # ... and one image covering more than this share of the page is scanned

_BOLD_FLAG = 16
_ITALIC_FLAG = 2
_SUPERSCRIPT_FLAG = 1


class ScannedPdfError(Exception):
    def __init__(self) -> None:
        super().__init__("This PDF is scanned (no text layer); scanned PDFs are not supported.")


class EncryptedPdfError(Exception):
    def __init__(self) -> None:
        super().__init__("This PDF is password-protected; remove the password and try again.")


@dataclass
class Char:
    c: str
    bbox: Box
    origin: tuple[float, float]


@dataclass
class Span:
    text: str
    bbox: Box
    style: SpanStyle
    chars: list[Char]


@dataclass
class Line:
    spans: list[Span]
    bbox: Box
    horizontal: bool
    block_no: int

    @property
    def text(self) -> str:
        return "".join(s.text for s in self.spans)

    @property
    def baseline(self) -> float:
        """Median glyph baseline (Nastaliq glyphs cascade, so the first glyph is not representative)."""
        ys = sorted(c.origin[1] for s in self.spans for c in s.chars if not c.c.isspace())
        return ys[len(ys) // 2] if ys else self.bbox[3]


def _letters(text: str) -> int:
    return sum(ch.isalpha() for ch in text)


def _visible(span: dict) -> bool:
    # PyMuPDF reports render mode 3 (invisible, e.g. an OCR layer) as alpha 0.
    return span.get("alpha", 255) > 0


def _span_text(span: dict) -> str:
    return "".join(ch["c"] for ch in span["chars"])


def _hidden_text(page: pymupdf.Page) -> list[pymupdf.Rect]:
    """Text drawn before an image that covers it (a scan laid over its own OCR layer): not what the reader sees."""
    log = page.get_bboxlog()
    hidden = []
    for i, (kind, box) in enumerate(log):
        if "text" not in kind:
            continue
        r = pymupdf.Rect(box)
        if any(k == "fill-image" and pymupdf.Rect(b).contains(r) for k, b in log[i + 1:]):
            hidden.append(r)
    return hidden


def preflight(pdf: pymupdf.Document) -> list[int]:
    """Return the 1-based numbers of scanned pages; raise ScannedPdfError if every page is scanned."""
    scanned: list[int] = []
    letters_total = 0
    for pno, page in enumerate(pdf, start=1):
        visible = invisible = 0
        hidden = _hidden_text(page)
        for block in page.get_text("rawdict", flags=TEXT_FLAGS)["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    n = _letters(_span_text(span))
                    r = pymupdf.Rect(span["bbox"])
                    if _visible(span) and not any(h.contains((r.tl + r.br) / 2) for h in hidden):
                        visible += n
                    else:
                        invisible += n
        area = abs(page.rect)
        big_image = any(abs(pymupdf.Rect(i["bbox"]) & page.rect) > SCANNED_MIN_IMAGE_AREA * area
                        for i in page.get_image_info())
        if (visible < SCANNED_MIN_LETTERS and big_image) or (invisible and not visible):
            scanned.append(pno)
        letters_total += visible
    text_pages = pdf.page_count - len(scanned)
    if pdf.page_count and (text_pages == 0 or letters_total < SCANNED_MIN_LETTERS * text_pages):
        # every page scanned, or so little text on the other pages that their content must be vector outlines
        raise ScannedPdfError()
    return scanned


def _style(span: dict, link: str | None) -> SpanStyle:
    return _make_style(span["font"], span["size"], span["color"], span["flags"], link)


def _make_style(font: str, size: float, color: int, flags: int, link: str | None) -> SpanStyle:
    name = font.lower()
    return SpanStyle(
        font=font,
        size=round(size, 2),
        color=color,
        bold=bool(flags & _BOLD_FLAG) or "bold" in name or "black" in name,
        italic=bool(flags & _ITALIC_FLAG) or "italic" in name or "oblique" in name,
        superscript=bool(flags & _SUPERSCRIPT_FLAG),
        family=family_for(font, flags),
        link=link,
    )


def _link_at(rect: pymupdf.Rect, links: list[dict]) -> str | None:
    """The link under a span: its URI, or for an internal link a private URI (doctranslate.pdf.links)."""
    centre = (rect.tl + rect.br) / 2
    for lk in links:
        if not lk["from"].contains(centre):
            continue
        if lk.get("kind") == pymupdf.LINK_URI:
            return lk.get("uri")
        internal = links_mod.encode(lk)
        if internal:
            return internal
    return None


class _View:
    """Maps PyMuPDF's unrotated text coordinates to what is seen on screen (page.rect space). On a /Rotate page
    the text that reads upright runs vertically in unrotated space; everything downstream works on screen."""

    def __init__(self, page: pymupdf.Page) -> None:
        self.m = page.rotation_matrix if page.rotation else None

    def box(self, b) -> Box:
        return tuple(pymupdf.Rect(b) * self.m) if self.m else tuple(b)

    def point(self, p) -> tuple[float, float]:
        return tuple(pymupdf.Point(p) * self.m) if self.m else tuple(p)

    def horizontal(self, d) -> bool:
        if self.m:
            v = pymupdf.Point(d) * self.m - pymupdf.Point(0, 0) * self.m
            d = (v.x, v.y)
        return abs(d[1]) < 1e-3 and d[0] > 0


def _split_by_links(sp: dict, chars: list[Char], links: list[dict]) -> list[Span]:
    """One span per run of characters under the same link: a link often covers a few words of a span."""
    runs: list[tuple[str | None, list[Char]]] = []
    for c in chars:
        link = _link_at(pymupdf.Rect(c.bbox), links) if links else None
        if c.c.isspace() and runs:
            link = runs[-1][0]  # a space joins the run before it
        if runs and runs[-1][0] == link:
            runs[-1][1].append(c)
        else:
            runs.append((link, [c]))
    out = []
    for link, run in runs:
        box = pymupdf.Rect(run[0].bbox)
        for c in run[1:]:
            box |= c.bbox
        out.append(Span("".join(c.c for c in run), tuple(box), _style(sp, link), run))
    return out


def page_lines(page: pymupdf.Page) -> list[Line]:
    """All visible text lines of a page. Pages with Arabic-script text are rebuilt from the content stream
    (see doctranslate.pdf.rtl); other pages use MuPDF's lines, in its block order."""
    links = page.get_links()  # already in screen coordinates
    view = _View(page)
    if has_rtl_text(page):
        return _trace_lines(page, links, view)
    lines: list[Line] = []
    for block in page.get_text("rawdict", flags=TEXT_FLAGS)["blocks"]:
        for line in block.get("lines", []):
            spans = []
            for sp in line["spans"]:
                if not _visible(sp) or not sp["chars"]:
                    continue
                chars = [Char(ch["c"], view.box(ch["bbox"]), view.point(ch["origin"])) for ch in sp["chars"]]
                spans.extend(_split_by_links(sp, chars, links))
            if not spans:
                continue
            box = pymupdf.Rect(spans[0].bbox)
            for s in spans[1:]:
                box |= s.bbox
            # MuPDF's blocks are unreliable for text turned against the page (/Rotate): group by geometry alone
            block_no = 0 if view.m else block["number"]
            lines.append(Line(spans, tuple(box), view.horizontal(line["dir"]), block_no))
    return _join_row_pieces(lines, page)


def _v_rules(page: pymupdf.Page) -> list[Box]:
    """Every vertical line drawn on the page (rules, and the left and right edges of boxes), screen coordinates."""
    out: list[Box] = []
    m = page.rotation_matrix if page.rotation else pymupdf.Identity
    for d in page.get_drawings():
        for item in d["items"]:
            if item[0] == "l":
                a, b = item[1] * m, item[2] * m
                if abs(a.x - b.x) < 1 and abs(a.y - b.y) > 5:
                    out.append((a.x, min(a.y, b.y), a.x, max(a.y, b.y)))
            elif item[0] == "re":
                r = pymupdf.Rect(item[1]) * m
                if r.height > 5 and r.width > 1:
                    out += [(r.x0, r.y0, r.x0, r.y1), (r.x1, r.y0, r.x1, r.y1)]
    return out


def _ruled_gap(rules: list[Box], x0: float, x1: float, y0: float, y1: float) -> bool:
    """A vertical rule crosses the gap between two row pieces (a table cell border): they stay apart."""
    return any(x0 - 0.5 <= r[0] <= x1 + 0.5 and r[1] < y1 and r[3] > y0 for r in rules)


def _join_row_pieces(lines: list[Line], page: pymupdf.Page | None = None) -> list[Line]:
    """Join neighbouring lines of one block that share a baseline: justified output (LaTeX) often draws a row
    in pieces, and MuPDF makes a line of each piece when the gap between them is wide. Pieces with a vertical
    rule between them are separate table cells and stay apart."""
    out: list[Line] = []
    rules: list[Box] | None = None
    for ln in lines:
        prev = out[-1] if out else None
        if prev is not None and prev.block_no == ln.block_no and prev.horizontal and ln.horizontal:
            size = prev.spans[-1].style.size
            gap = ln.bbox[0] - prev.bbox[2]
            if abs(ln.baseline - prev.baseline) <= ROW_TOLERANCE * size and -0.5 <= gap <= COLUMN_GAP * size:
                if rules is None:
                    rules = _v_rules(page) if page is not None else []
                y0, y1 = max(prev.bbox[1], ln.bbox[1]), min(prev.bbox[3], ln.bbox[3])
                if _ruled_gap(rules, prev.bbox[2], ln.bbox[0], y0, y1):
                    out.append(ln)
                    continue
                last = prev.spans[-1]
                if not last.text.endswith(" ") and not ln.text.startswith(" "):
                    y0, y1 = last.bbox[1], last.bbox[3]
                    last.chars.append(Char(" ", (prev.bbox[2], y0, ln.bbox[0], y1), (prev.bbox[2], prev.baseline)))
                    last.text += " "
                prev.spans.extend(ln.spans)
                prev.bbox = tuple(pymupdf.Rect(prev.bbox) | ln.bbox)
                continue
        out.append(ln)
    return out


RTL_PAGE_MIN_LETTERS = 20  # a page is read through the content stream when it has this many ...
RTL_PAGE_MIN_SHARE = 0.3  # ... Arabic-script letters, making up at least this share of its letters
ROW_TOLERANCE = 0.3  # × size: spans whose baselines differ less than this share a row
COLUMN_GAP = 2.0  # × size: a horizontal gap wider than this splits a row into separate lines
SMALL_PIECE = 0.8  # a piece smaller than this × a neighbouring row's size ...
SMALL_PIECE_REACH = 0.6  # ... whose baseline is within this × that size joins that row (footnote references)


def has_rtl_text(page: pymupdf.Page) -> bool:
    text = page.get_text()
    letters = sum(c.isalpha() for c in text)
    rtl = len(RTL_CHAR_RE.findall(text))
    return rtl >= RTL_PAGE_MIN_LETTERS and rtl >= RTL_PAGE_MIN_SHARE * max(1, letters)


def _color_int(color) -> int:
    if isinstance(color, int):
        return color
    vals = list(color or [0, 0, 0])
    if len(vals) == 1:
        vals = vals * 3
    if len(vals) == 4:  # CMYK
        c, m, y, k = vals
        vals = [(1 - c) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k)]
    r, g, b = (max(0, min(255, round(v * 255))) for v in vals[:3])
    return (r << 16) | (g << 8) | b


def visual_order(chars: list[Char], size: float) -> list[Char]:
    """Characters of one content-stream span, left to right. Producers that draw right to left are reversed;
    glyphs drawn on top of each other (a space and a full stop at the same place) keep their stream order."""
    xs = [c.origin[0] for c in chars]
    back = sum(max(0.0, a - b) for a, b in zip(xs, xs[1:]))
    forward = sum(max(0.0, b - a) for a, b in zip(xs, xs[1:]))
    if back > forward and back > 0.5 * size:
        return list(reversed(chars))
    return chars


def _trace_lines(page: pymupdf.Page, links: list[dict], view: _View | None = None) -> list[Line]:
    view = view or _View(page)
    pieces = []  # (baseline, x0, size, chars in visual order, style, horizontal)
    for sp in page.get_texttrace():
        if sp.get("type") == 3 or sp.get("opacity", 1) == 0:
            continue  # invisible text (an OCR layer)
        chars = [Char(chr(c[0]) if c[0] >= 0 else "�", view.box(c[3]), view.point(c[2])) for c in sp["chars"]]
        if not chars:
            continue
        chars = visual_order(chars, sp["size"])
        box = pymupdf.Rect(chars[0].bbox)
        for c in chars[1:]:
            box |= c.bbox
        style = _make_style(sp["font"], sp["size"], _color_int(sp.get("color")), sp.get("flags", 0),
                            _link_at(box, links))
        ys = sorted(c.origin[1] for c in chars)
        pieces.append((ys[len(ys) // 2], box.x0, sp["size"], chars, style, view.horizontal(sp["dir"])))

    lines: list[Line] = []
    for row in rows_of(pieces):
        group: list = []
        for pc in row:
            if group:
                prev_x1 = max(c.bbox[2] for c in group[-1][3])
                if pc[1] - prev_x1 > COLUMN_GAP * pc[2]:
                    lines.extend(_line_from(group))
                    group = []
            group.append(pc)
        lines.extend(_line_from(group))
    return lines


def rows_of(pieces: list[tuple]) -> list[list[tuple]]:
    """Cluster pieces (baseline, x0, size, ...) into rows by baseline. A small raised or lowered piece
    (a footnote reference) joins the row of the larger text it sits in."""
    rows: list[list] = []
    for pc in sorted(pieces, key=lambda p: (p[0], p[1])):
        if rows and abs(rows[-1][0][0] - pc[0]) < ROW_TOLERANCE * max(pc[2], rows[-1][0][2]):
            rows[-1].append(pc)
        else:
            rows.append([pc])
    merged: list[list] = []
    for i, row in enumerate(rows):
        size = max(p[2] for p in row)
        base = row[0][0]
        hosts = [r for r in (merged[-1] if merged else None, rows[i + 1] if i + 1 < len(rows) else None) if r]
        host = next((r for r in hosts if size < SMALL_PIECE * max(p[2] for p in r)
                     and abs(r[0][0] - base) < SMALL_PIECE_REACH * max(p[2] for p in r)), None)
        if host is not None:
            host.extend(row)
        else:
            merged.append(row)
    for row in merged:
        row.sort(key=lambda p: p[1])
    return merged


def _line_from(group: list) -> list[Line]:
    style_of: dict[int, SpanStyle] = {}
    visual: list[Char] = []
    for _, _, _, chars, style, _ in group:
        for c in chars:
            style_of[id(c)] = style
        visual.extend(chars)
    text = "".join(c.c for c in visual)
    size = max(p[2] for p in group)
    logical = repair_line(visual, size) if is_rtl_text(text) else visual
    spans: list[Span] = []
    last_style = group[0][4]
    for c in logical:
        st = style_of.get(id(c), last_style)
        last_style = st
        if spans and spans[-1].style == st:
            spans[-1].chars.append(c)
        else:
            spans.append(Span("", c.bbox, st, [c]))
    for s in spans:
        s.text = "".join(c.c for c in s.chars)
        r = pymupdf.Rect(s.chars[0].bbox)
        for c in s.chars[1:]:
            r |= c.bbox
        s.bbox = tuple(r)
    spans = [s for s in spans if s.text]
    if not spans or not "".join(s.text for s in spans).strip():
        return []
    box = pymupdf.Rect(spans[0].bbox)
    for s in spans[1:]:
        box |= s.bbox
    return [Line(spans, tuple(box), all(p[5] for p in group), 0)]


DOT_GLYPH_SHARE = 0.03  # zero-width "space" glyphs above this share of an RTL page's glyphs are detached dots

NASTALIQ_DOTS_WARNING = (
    "Nastaliq text layer: this PDF stores letter dots as separate glyphs, so some Urdu letters are read without "
    "their dots (for example ب/ت/ن/ی, ح/ج/چ, س/ش). The translation may contain mistakes there; please check it."
)


def detached_dot_share(page: pymupdf.Page) -> float:
    """Share of glyphs that are zero-width glyphs mapped to a space: how Word's Nastaliq fonts store dots."""
    total = dots = 0
    for sp in page.get_texttrace():
        for c in sp["chars"]:
            total += 1
            if c[0] == 32 and c[3][2] - c[3][0] < ZERO_SPACE * sp["size"]:
                dots += 1
    return dots / total if total else 0.0
