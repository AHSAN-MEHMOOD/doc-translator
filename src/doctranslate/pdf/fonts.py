"""Bundled Noto fonts (SIL OFL) and the CSS that insert_htmlbox uses to reach them."""

from __future__ import annotations

import functools
import re
from pathlib import Path

import pymupdf

FONTS_DIR = Path(__file__).resolve().parent.parent / "fonts"
FAMILIES = ("sans", "serif", "mono")
_SANS_RE = re.compile(r"sans|arial|helvetica|helv|calibri|verdana|tahoma|segoe|aptos|roboto", re.I)
_SERIF_RE = re.compile(r"times|serif|georgia|cambria|garamond|minion|tiro|palatino|book ?antiqua", re.I)
_MONO_RE = re.compile(r"mono|courier|consolas|menlo|cour\b", re.I)
_SERIF_FLAG = 4  # PyMuPDF span flag bit 2
_MONO_FLAG = 8  # PyMuPDF span flag bit 3

_FILES = {
    "sans": {"normal normal": "NotoSans-Regular.ttf", "bold normal": "NotoSans-Bold.ttf",
             "normal italic": "NotoSans-Italic.ttf", "bold italic": "NotoSans-BoldItalic.ttf"},
    "serif": {"normal normal": "NotoSerif-Regular.ttf", "bold normal": "NotoSerif-Bold.ttf",
              "normal italic": "NotoSerif-Italic.ttf", "bold italic": "NotoSerif-BoldItalic.ttf"},
    # Noto Sans Mono has no italic: italic mono text uses the upright files.
    "mono": {"normal normal": "NotoSansMono-Regular.ttf", "bold normal": "NotoSansMono-Bold.ttf",
             "normal italic": "NotoSansMono-Regular.ttf", "bold italic": "NotoSansMono-Bold.ttf"},
}


def family_for(fontname: str, flags: int) -> str:
    """Pick the bundled family closest to the original font."""
    name = fontname.split("+", 1)[-1]
    if _MONO_RE.search(name) or flags & _MONO_FLAG:
        return "mono"
    if _SANS_RE.search(name):  # checked before the flag: PyMuPDF marks some embedded sans fonts "serifed"
        return "sans"
    if _SERIF_RE.search(name) or flags & _SERIF_FLAG:
        return "serif"
    return "sans"


@functools.cache
def font_archive() -> pymupdf.Archive:
    return pymupdf.Archive(str(FONTS_DIR))


@functools.cache
def font_css(faces: frozenset[tuple[str, bool, bool]] | None = None) -> str:
    """@font-face rules for the given (family, bold, italic) faces, or all of them. Every declared face is
    loaded on each layout, so callers should declare only the faces they use."""
    rules = []
    for fam, files in _FILES.items():
        for key, file in files.items():
            weight, style = key.split()
            if faces is not None and (fam, weight == "bold", style == "italic") not in faces:
                continue
            rules.append(f"@font-face {{font-family: ds-{fam}; src: url({file}); "
                         f"font-weight: {weight}; font-style: {style};}}")
    return "\n".join(rules)


@functools.cache
def font_for(family: str, bold: bool, italic: bool) -> pymupdf.Font:
    key = f"{'bold' if bold else 'normal'} {'italic' if italic else 'normal'}"
    return pymupdf.Font(fontfile=str(FONTS_DIR / _FILES[family][key]))
