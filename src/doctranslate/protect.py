"""Protect content that must never be translated (URLs, emails, do-not-translate terms).

Protected spans in text chunks are swapped for opaque tokens ⟦P0⟧, ⟦P1⟧, ... before the text goes
to the LLM, and swapped back afterwards. Tags (<gN>, <xN/>) are never touched.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from doctranslate.inline import Text, escape, parse, serialize

TOKEN_RE = re.compile(r"⟦P\d+⟧")
_EMAIL = r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"
_URL = r"(?:https?://|www\.)[^\s<>\"]+"
_TRAILING_PUNCT = ".,;:!?)]}'\"»”’"


@dataclass
class Masked:
    text: str  # tagged text with protected spans replaced by tokens
    tokens: dict[str, str]  # token -> original span, in tagged (escaped) form


def _pattern(dnt_terms: list[str]) -> re.Pattern:
    terms = sorted({t for t in dnt_terms if t.strip()}, key=len, reverse=True)
    parts = [rf"(?<!\w){re.escape(t)}(?!\w)" for t in terms]
    parts += [_EMAIL, _URL]
    return re.compile("|".join(f"(?:{p})" for p in parts))


def mask(tagged: str, dnt_terms: list[str]) -> Masked:
    pattern = _pattern(dnt_terms)
    tokens: dict[str, str] = {}

    def replace(m: re.Match) -> str:
        span = m.group(0)
        tail = ""
        if span.startswith(("http", "www.")):
            stripped = span.rstrip(_TRAILING_PUNCT)
            span, tail = stripped, span[len(stripped):]
        token = f"⟦P{len(tokens)}⟧"
        tokens[token] = escape(span)
        return token + tail

    chunks = [
        Text(pattern.sub(replace, c.text), c.group) if isinstance(c, Text) else c for c in parse(tagged)
    ]
    if not tokens:
        return Masked(tagged, {})
    # serialize() escapes text; tokens contain no escapable characters, so they survive intact.
    return Masked(serialize(chunks), tokens)


def unmask(text: str, tokens: dict[str, str]) -> str:
    return TOKEN_RE.sub(lambda m: tokens.get(m.group(0), m.group(0)), text)


def missing_tokens(text: str, tokens: dict[str, str]) -> list[str]:
    return [t for t in tokens if t not in text]
