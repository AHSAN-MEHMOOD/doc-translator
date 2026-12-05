"""Group extracted lines into blocks (one translation unit each) and turn a block into tagged text."""

from __future__ import annotations

import re
import statistics
from collections import Counter
from dataclasses import dataclass, field

import pymupdf

from doctranslate.inline import Text, serialize
from doctranslate.model import BlockKind
from doctranslate.pdf.extract import Line
from doctranslate.pdf.session import Box, SpanStyle

SPLIT_GAP = 1.5  # a line pitch above this multiple of the block's first pitch starts a new block
SIZE_CHANGE = 0.15  # a dominant font size change above this ratio starts a new block
DEFAULT_PITCH = 1.25  # assumed line pitch (× size) while a block has a single line
ALIGN_TOL = 2.0  # points
UNREADABLE_BAD_SHARE = 0.3  # U+FFFD / private-use share of non-space characters
UNREADABLE_CTRL_SHARE = 0.05  # C0 control characters (glyph ids leaking through a broken ToUnicode map)

_C0_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_INNER_C0_RE = re.compile(r"(?<=\S)[\x00-\x08\x0b\x0c\x0e-\x1f](?=\S)")
_SYMBOL_FONT_RE = re.compile(r"dingbat|wingding|webding|zapf|marlett|symbol", re.I)

LIST_MARKER_RE = re.compile(
    r"^\s*([•◦▪●○■·\-–—*]|\d{1,3}\s+[-–]|\(?\d{1,3}[.)]|\(?[a-zA-Z][.)]|\(?[ivxlc]{1,6}[.)])\s+"
)


@dataclass
class RawBlock:
    page: int
    lines: list[Line]
    kind: BlockKind = BlockKind.PARAGRAPH
    level: int | None = None
    marker: str | None = None
    cell: int | None = None  # index of the table cell the block sits in
    _marker_chars: int = field(default=0, repr=False)  # characters of the first line taken by the marker

    @property
    def bbox(self) -> Box:
        r = pymupdf.Rect(self.lines[0].bbox)
        for ln in self.lines[1:]:
            r |= ln.bbox
        return tuple(r)

    @property
    def text(self) -> str:
        """Raw text without unmapped symbol glyphs (control characters kept, for the readability check)."""
        return " ".join("".join(s.text for s in ln.spans if not _symbol_glyphs(s.style.font, s.text)).strip()
                        for ln in self.lines)


def line_size(line: Line) -> float:
    sizes: Counter = Counter()
    for s in line.spans:
        sizes[s.style.size] += len(s.text.strip()) or 0
    return sizes.most_common(1)[0][0] if sum(sizes.values()) else line.spans[0].style.size


def _all_bold(line: Line) -> bool:
    spans = [s for s in line.spans if s.text.strip()]
    return bool(spans) and all(s.style.bold for s in spans)


def _cell_of(line: Line, cells: list[Box]) -> int | None:
    r = pymupdf.Rect(line.bbox)
    centre = (r.tl + r.br) / 2
    for i, c in enumerate(cells):
        if pymupdf.Rect(c).contains(centre):
            return i
    return None


def _ruled_between(a: Line, b: Line, rules: list[Box]) -> bool:
    """True when a drawn horizontal rule (or a box edge) runs between line a and the line b below it."""
    lo, hi = a.baseline + 0.5, b.baseline - 0.6 * line_size(b)
    x0, x1 = max(a.bbox[0], b.bbox[0]), min(a.bbox[2], b.bbox[2])
    return any(lo < (r[1] + r[3]) / 2 < hi and min(x1, r[2]) - max(x0, r[0]) > 0 for r in rules)


def _starts_new(cur: RawBlock, ln: Line, cell: int | None, rules: list[Box]) -> bool:
    prev = cur.lines[-1]
    if ln.block_no != prev.block_no:
        return True
    # find_tables may take a whole form frame for one table and make every unruled text row a cell: a new
    # cell starts a new block only where something is drawn between the lines
    if cell != cur.cell and (cell is None or cur.cell is None or _ruled_between(prev, ln, rules)):
        return True
    if min(ln.bbox[2], prev.bbox[2]) <= max(ln.bbox[0], prev.bbox[0]):  # no horizontal overlap: another column
        return True
    if _all_bold(prev) != _all_bold(ln):  # a bold heading line at body size, then the paragraph
        return True
    ps, ls = line_size(prev), line_size(ln)
    if abs(ls - ps) / ps > SIZE_CHANGE:
        return True
    pitch = ln.baseline - prev.baseline
    if len(cur.lines) >= 2:
        ref = cur.lines[1].baseline - cur.lines[0].baseline
    else:
        ref = DEFAULT_PITCH * ps
    if pitch > SPLIT_GAP * ref or pitch < 0:
        return True
    return bool(LIST_MARKER_RE.match(ln.text))


def group_lines(lines: list[Line], cells: list[Box], page: int = 0, rules: list[Box] = ()) -> list[RawBlock]:
    """``rules``: thin horizontal lines and box edges drawn on the page."""
    blocks: list[RawBlock] = []
    cur: RawBlock | None = None
    for ln in lines:
        cell = _cell_of(ln, cells)
        if cur is not None and not _starts_new(cur, ln, cell, list(rules)):
            cur.lines.append(ln)
            continue
        cur = RawBlock(page, [ln], cell=cell)
        blocks.append(cur)
    return blocks


def _symbol_glyphs(font: str, text: str) -> bool:
    """Symbol-font glyphs without a real Unicode mapping (they extract as control or private-use chars)."""
    return bool(_SYMBOL_FONT_RE.search(font)) and all(
        ord(c) < 32 or "" <= c <= "" or c.isspace() for c in text)


def _key(st: SpanStyle) -> tuple:
    return (round(st.size * 2) / 2, st.color, st.bold, st.italic, st.superscript, st.family, st.link)


def to_tagged(rb: RawBlock) -> tuple[str, SpanStyle, dict[int, SpanStyle], list[Box]]:
    """Tagged text, base style, group styles and the rectangles to erase for a block."""
    pieces: list[list] = []  # [text, style | None]; None = whitespace, styled later
    rects: list[Box] = []
    for i, ln in enumerate(rb.lines):
        spans = list(ln.spans)
        line_pieces: list[list] = []
        skip = rb._marker_chars if i == 0 else 0
        run: pymupdf.Rect | None = None  # one erase rectangle per run of translated spans (redactions are slow)
        for s in spans:
            text, chars = s.text, s.chars
            if skip:
                take = min(skip, len(text))
                text, chars, skip = text[take:], chars[take:], skip - take
            if text and _symbol_glyphs(s.style.font, text):
                if run is not None:  # unmapped symbol glyphs (check marks...) stay on the page as they are
                    rects.append(tuple(run))
                    run = None
                continue
            text = _C0_RE.sub("", text)  # stray control characters (tab leaders...) are not text
            if not text:
                continue
            line_pieces.append([text, s.style if text.strip() else None])
            for c in chars:
                if not c.c.isspace():
                    run = pymupdf.Rect(c.bbox) if run is None else run | c.bbox
        if run is not None:
            rects.append(tuple(run))
        if not line_pieces:
            continue
        line_pieces[0][0] = line_pieces[0][0].lstrip()
        line_pieces[-1][0] = line_pieces[-1][0].rstrip()
        line_pieces = [p for p in line_pieces if p[0]]
        if not line_pieces:
            continue
        if pieces:
            last = pieces[-1][0]
            first = line_pieces[0][0]
            if last.endswith("-") and len(last) > 1 and last[-2].isalpha() and first[:1].islower():
                pieces[-1][0] = last[:-1]
            else:
                pieces.append([" ", None])
        pieces.extend(line_pieces)

    weights: Counter = Counter()
    first_style: dict[tuple, SpanStyle] = {}
    for text, st in pieces:
        if st is not None:
            k = _key(st)
            weights[k] += len(text.strip())
            first_style.setdefault(k, st)
    if not weights:
        base_style = rb.lines[0].spans[0].style
        return "", base_style, {}, rects
    base_key = weights.most_common(1)[0][0]
    base = first_style[base_key]

    keys: list[tuple] = []
    for idx, (text, st) in enumerate(pieces):
        if st is not None:
            keys.append(_key(st))
            continue
        before = next((_key(p[1]) for p in reversed(pieces[:idx]) if p[1] is not None), None)
        after = next((_key(p[1]) for p in pieces[idx + 1:] if p[1] is not None), None)
        keys.append(before if before == after and before is not None else base_key)

    chunks: list[Text] = []
    groups: dict[int, SpanStyle] = {}
    run_text, run_key = "", None
    gid = 0

    def flush():
        nonlocal gid
        if not run_text:
            return
        if run_key == base_key:
            chunks.append(Text(run_text, None))
        else:
            gid += 1
            groups[gid] = first_style[run_key]
            chunks.append(Text(run_text, gid))

    for (text, _), k in zip(pieces, keys):
        if k != run_key:
            flush()
            run_text, run_key = "", k
        run_text += text
    flush()
    tagged = re.sub(r" {2,}", " ", serialize(chunks))
    return tagged, base, groups, rects


def unreadable(text: str) -> bool:
    """True when the extracted text is not real text (unmapped glyphs)."""
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return False
    bad = sum(c == "�" or "" <= c <= "" for c in chars)
    # control characters *between* other characters: glyph ids leaking through a broken ToUnicode map
    ctrl = len(_INNER_C0_RE.findall(text))
    return bad > UNREADABLE_BAD_SHARE * len(chars) or ctrl >= UNREADABLE_CTRL_SHARE * len(text)


_BAD_RUN_RE = re.compile("[�-]{2,}")  # two or more unmapped / private-use glyphs in a row
SPAN_MIN_CHARS = 4  # shorter spans (an icon, a check mark) are judged only with their block


def unreadable_block(rb: RawBlock) -> bool:
    """The block's text, or any one span of it, is not real text. One broken span inside a long readable
    paragraph keeps the block's share of bad characters low, yet the model would turn it into nonsense."""
    if unreadable(rb.text):
        return True
    for ln in rb.lines:
        for sp in ln.spans:
            if _BAD_RUN_RE.search(sp.text):
                return True
            if sum(not c.isspace() for c in sp.text) >= SPAN_MIN_CHARS and unreadable(sp.text):
                return True
    return False


def align_of(rb: RawBlock, page_width: float, rtl: bool = False) -> str:
    """Alignment measured from the line extents; a single line follows its script's direction unless it is
    centred on the page."""
    x0s = [ln.bbox[0] for ln in rb.lines]
    x1s = [ln.bbox[2] for ln in rb.lines]
    if len(rb.lines) == 1:
        centre = (x0s[0] + x1s[0]) / 2
        if abs(centre - page_width / 2) < 3 and x0s[0] > 0.15 * page_width:
            return "center"
        return "right" if rtl else "left"

    def tight(vals):
        return max(vals) - min(vals) <= ALIGN_TOL

    body_x0s = x0s[1:] if len(x0s) > 2 else x0s  # a first-line indent says nothing about the alignment
    if tight(body_x0s) and tight(x1s[:-1]) and len(rb.lines) > 2:
        return "justify"
    if tight(body_x0s):
        return "left"
    if tight(x1s):
        return "right"
    if tight([(a + b) / 2 for a, b in zip(x0s, x1s)]):
        return "center"
    return "left"


def line_height_of(rb: RawBlock) -> float:
    if len(rb.lines) < 2:
        return 1.2
    pitches = [b.baseline - a.baseline for a, b in zip(rb.lines, rb.lines[1:])]
    return round(statistics.median(pitches) / line_size(rb.lines[0]), 3)
