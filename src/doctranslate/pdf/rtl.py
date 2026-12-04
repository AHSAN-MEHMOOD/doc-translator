"""Logical-order repair of Arabic-script text extracted from PDFs.

Word and most other producers draw a right-to-left line as glyphs in *visual* order (left to right). MuPDF
re-orders them character by character, which breaks two things: ligature glyphs that map to two characters
(lam-alef, lam-meem) come out swapped, and Nastaliq fonts draw zero-width space glyphs inside words. Here we
start from the content-stream glyphs instead, keep each glyph's characters together, drop zero-width spaces,
reverse, and put left-to-right runs (Latin, digits) back the right way round.
"""

from __future__ import annotations

import re
import unicodedata

from doctranslate.languages import RTL_CHAR_RE

ZERO_SPACE = 0.02  # a space glyph narrower than this × font size is not a word break
SOUP_SHARE = 0.4  # Arabic-script text where more words than this are a single letter is not readable

_LTR_RE = re.compile(r"[A-Za-z0-9À-ɏ]")
_NEUTRAL_RE = re.compile(r"[\s.,:;/@%&+\-_'\"#*=]")
_MIRROR = str.maketrans("()[]{}<>«»", ")(][}{><»«")


def is_rtl_text(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(bool(RTL_CHAR_RE.match(c)) for c in letters) > len(letters) / 2


def _clusters(chars: list) -> list[list]:
    """Group consecutive characters that come from one glyph (same origin)."""
    out: list[list] = []
    for ch in chars:
        if out and _same_origin(out[-1][-1].origin, ch.origin) and not ch.c.isspace() and not out[-1][-1].c.isspace():
            out[-1].append(ch)
        else:
            out.append([ch])
    return out


def _same_origin(a, b) -> bool:
    return abs(a[0] - b[0]) < 0.01 and abs(a[1] - b[1]) < 0.01


def repair_line(chars: list, size: float) -> list:
    """Visual-order characters (left to right) of an RTL line → characters in logical order."""
    clusters = [cl for cl in _clusters(chars)
                if not (len(cl) == 1 and cl[0].c == " " and cl[0].bbox[2] - cl[0].bbox[0] < ZERO_SPACE * size)]
    clusters.reverse()
    # put left-to-right runs back: a run starts and ends with an LTR character, neutrals may sit inside
    kinds = ["L" if _LTR_RE.match(cl[0].c) else ("N" if _NEUTRAL_RE.match(cl[0].c) else "R") for cl in clusters]
    out: list[list] = []
    i = 0
    while i < len(clusters):
        if kinds[i] != "L":
            out.append(clusters[i])
            i += 1
            continue
        j = i
        end = i
        while j < len(clusters) and kinds[j] != "R":
            if kinds[j] == "L":
                end = j
            j += 1
        out.extend(reversed(clusters[i:end + 1]))
        i = end + 1
    result = []
    for cl in out:
        for ch in cl:
            if not _LTR_RE.match(ch.c) and ch.c in "()[]{}<>«»":
                ch = type(ch)(ch.c.translate(_MIRROR), ch.bbox, ch.origin)
            result.append(ch)
    return result


def unreadable(text: str) -> bool:
    """Arabic-script text that is still letter soup after repair."""
    if not is_rtl_text(text):
        return False
    words = [w for w in text.split() if any(c.isalpha() for c in w)]
    return len(words) >= 4 and sum(len(w) == 1 for w in words) > SOUP_SHARE * len(words)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()


def cer(ref: str, hyp: str) -> float:
    """Character error rate: edit distance / reference length, after NFC and collapsing whitespace."""
    from rapidfuzz.distance import Levenshtein  # dev dependency: only tools and tests measure CER

    r, h = _norm(ref), _norm(hyp)
    return Levenshtein.distance(r, h) / max(1, len(r))
