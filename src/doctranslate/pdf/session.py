"""PDF-side state kept outside the Document Model: geometry and styles per block, QA facts."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

Box = tuple[float, float, float, float]  # x0, y0, x1, y1 in page.rect space (as get_text returns)


@dataclass(frozen=True)
class SpanStyle:
    font: str
    size: float
    color: int  # sRGB integer, as PyMuPDF reports it
    bold: bool
    italic: bool
    superscript: bool
    family: str  # "sans" | "serif" | "mono"
    link: str | None = None  # URI if the span lies under a URI link


@dataclass
class BlockGeo:
    page: int  # 0-based page index
    box: Box
    span_rects: list[Box]
    base: SpanStyle
    groups: dict[int, SpanStyle]  # tag group N -> style
    align: str = "left"  # left | center | right | justify
    line_height: float = 1.2  # baseline distance / font size
    marker: str | None = None  # list marker kept on the page, not in the text
    baseline: float | None = None  # baseline of the first line
    lines: int = 1  # number of text lines in the original
    fit: float = 1.0  # size factor at which the bundled font matches the original font's text width
    rtl: bool = False  # the source block is right-to-left text


@dataclass
class OverflowEvent:
    block_id: str
    page: int
    step: str  # shrunk | tightened | grown | forced
    scale: float


@dataclass
class PdfSession:
    path: Path
    page_count: int
    geo: dict[str, BlockGeo] = field(default_factory=dict)
    scanned_pages: list[int] = field(default_factory=list)  # 1-based
    kept: dict[str, int] = field(default_factory=lambda: {"rotated": 0, "in_image": 0})
    kept_boxes: dict[int, list[Box]] = field(default_factory=dict)  # page index -> kept text lines (obstacles)
    kept_glyphs: dict[int, list[Box]] = field(default_factory=dict)  # page index -> kept letters (never erased)
    warnings: list[str] = field(default_factory=list)
    overflow: list[OverflowEvent] = field(default_factory=list)
    pages_out: int | None = None

    def qa_info(self) -> dict:
        return {
            "pages_in": self.page_count,
            "pages_out": self.pages_out,
            "scanned_pages": list(self.scanned_pages),
            "kept": dict(self.kept),
            "overflow": [asdict(e) for e in self.overflow],
        }
