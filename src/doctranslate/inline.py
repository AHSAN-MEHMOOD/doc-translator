"""Tagged text: plain text plus inline formatting markers that survive translation.

Syntax:
  <gN>...</gN>   text in formatting group N (non-nested)
  <xN/>          atom N: a non-text item (tab, image, field, footnote mark) kept in place
  &amp; &lt; &gt;  escaped text characters
Untagged text belongs to the paragraph's base group (group None).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass


class TagError(ValueError):
    pass


@dataclass(frozen=True)
class Text:
    text: str
    group: int | None


@dataclass(frozen=True)
class Atom:
    id: int


Chunk = Text | Atom

_TOKEN_RE = re.compile(r"<g(\d+)>|</g(\d+)>|<x(\d+)/>|<|[^<]+")


def escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def unescape(text: str) -> str:
    return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def serialize(chunks: list[Chunk]) -> str:
    out: list[str] = []
    for c in chunks:
        if isinstance(c, Atom):
            out.append(f"<x{c.id}/>")
        elif c.group is None:
            out.append(escape(c.text))
        else:
            out.append(f"<g{c.group}>{escape(c.text)}</g{c.group}>")
    return "".join(out)


def parse(tagged: str) -> list[Chunk]:
    chunks: list[Chunk] = []
    open_group: int | None = None
    buf: list[str] = []

    def flush() -> None:
        if buf:
            chunks.append(Text(unescape("".join(buf)), open_group))
            buf.clear()

    for m in _TOKEN_RE.finditer(tagged):
        g_open, g_close, atom = m.group(1), m.group(2), m.group(3)
        if g_open is not None:
            if open_group is not None:
                raise TagError(f"nested tag <g{g_open}> inside <g{open_group}>")
            flush()
            open_group = int(g_open)
        elif g_close is not None:
            if open_group != int(g_close):
                raise TagError(f"unexpected </g{g_close}>")
            flush()
            open_group = None
        elif atom is not None:
            flush()
            chunks.append(Atom(int(atom)))
        elif m.group(0) == "<":
            raise TagError(f"unknown tag at position {m.start()}")
        else:
            buf.append(m.group(0))
    if open_group is not None:
        raise TagError(f"unclosed <g{open_group}>")
    flush()
    return chunks


def _ids(chunks: list[Chunk]) -> tuple[set[int], Counter]:
    groups = {c.group for c in chunks if isinstance(c, Text) and c.group is not None}
    atoms = Counter(c.id for c in chunks if isinstance(c, Atom))
    return groups, atoms


def check_tags(source: str, target: str) -> list[str]:
    """Return problems with the target's tags relative to the source; empty list means OK."""
    src_groups, src_atoms = _ids(parse(source))
    try:
        tgt_chunks = parse(target)
    except TagError as e:
        return [f"target does not parse: {e}"]
    tgt_groups, tgt_atoms = _ids(tgt_chunks)
    errors = [f"missing group g{g}" for g in sorted(src_groups - tgt_groups)]
    errors += [f"unknown group g{g}" for g in sorted(tgt_groups - src_groups)]
    for a in sorted(set(src_atoms) | set(tgt_atoms)):
        if a not in src_atoms:
            errors.append(f"unknown atom x{a}")
        elif tgt_atoms[a] != 1:
            errors.append(f"atom x{a} appears {tgt_atoms[a]} times, expected 1")
    return errors


def plain_text(tagged: str) -> str:
    return "".join(c.text for c in parse(tagged) if isinstance(c, Text))
