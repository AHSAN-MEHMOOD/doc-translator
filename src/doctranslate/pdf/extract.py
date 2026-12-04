"""Low-level text extraction: preflight checks, and characters/spans/lines with their styles."""

from __future__ import annotations

from dataclasses import dataclass

import pymupdf

from doctranslate.pdf.fonts import family_for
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
        for s in self.spans:
            if s.chars:
                return s.chars[0].origin[1]
        return self.bbox[3]


def _letters(text: str) -> int:
    return sum(ch.isalpha() for ch in text)


def _visible(span: dict) -> bool:
    # PyMuPDF reports render mode 3 (invisible, e.g. an OCR layer) as alpha 0.
    return span.get("alpha", 255) > 0


def _span_text(span: dict) -> str:
    return "".join(ch["c"] for ch in span["chars"])


def preflight(pdf: pymupdf.Document) -> list[int]:
    """Return the 1-based numbers of scanned pages; raise ScannedPdfError if every page is scanned."""
    scanned: list[int] = []
    letters_total = 0
    for pno, page in enumerate(pdf, start=1):
        visible = invisible = 0
        for block in page.get_text("rawdict", flags=TEXT_FLAGS)["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    n = _letters(_span_text(span))
                    if _visible(span):
                        visible += n
                    else:
                        invisible += n
        area = abs(page.rect)
        big_image = any(abs(pymupdf.Rect(i["bbox"]) & page.rect) > SCANNED_MIN_IMAGE_AREA * area
                        for i in page.get_image_info())
        if (visible < SCANNED_MIN_LETTERS and big_image) or (invisible and not visible):
            scanned.append(pno)
        letters_total += visible
    if pdf.page_count and (len(scanned) == pdf.page_count or letters_total < SCANNED_MIN_LETTERS * pdf.page_count):
        # every page scanned, or so little text overall that the content must be images or vector outlines
        raise ScannedPdfError()
    return scanned


def _style(span: dict, link: str | None) -> SpanStyle:
    font, flags = span["font"], span["flags"]
    name = font.lower()
    return SpanStyle(
        font=font,
        size=round(span["size"], 2),
        color=span["color"],
        bold=bool(flags & _BOLD_FLAG) or "bold" in name or "black" in name,
        italic=bool(flags & _ITALIC_FLAG) or "italic" in name or "oblique" in name,
        superscript=bool(flags & _SUPERSCRIPT_FLAG),
        family=family_for(font, flags),
        link=link,
    )


def _link_at(rect: pymupdf.Rect, links: list[dict]) -> str | None:
    centre = (rect.tl + rect.br) / 2
    for lk in links:
        if lk.get("kind") == pymupdf.LINK_URI and lk["from"].contains(centre):
            return lk.get("uri")
    return None


def page_lines(page: pymupdf.Page) -> list[Line]:
    """All visible text lines of a page, in MuPDF's block order."""
    links = page.get_links()
    lines: list[Line] = []
    for block in page.get_text("rawdict", flags=TEXT_FLAGS)["blocks"]:
        for line in block.get("lines", []):
            spans = []
            for sp in line["spans"]:
                if not _visible(sp) or not sp["chars"]:
                    continue
                chars = [Char(ch["c"], tuple(ch["bbox"]), tuple(ch["origin"])) for ch in sp["chars"]]
                bbox = tuple(sp["bbox"])
                spans.append(Span("".join(c.c for c in chars), bbox, _style(sp, _link_at(pymupdf.Rect(bbox), links)),
                                  chars))
            if not spans:
                continue
            dx, dy = line["dir"]
            box = pymupdf.Rect(spans[0].bbox)
            for s in spans[1:]:
                box |= s.bbox
            lines.append(Line(spans, tuple(box), abs(dy) < 1e-3 and dx > 0, block["number"]))
    return lines
