"""Prompts sent to the LLM: a stable system prompt and a JSON user payload per batch."""

from __future__ import annotations

import json

from doctranslate.glossary import GlossaryEntry
from doctranslate.languages import Language
from doctranslate.profiles import Profile

_RULES = """You are a professional document translator. You receive a JSON object with "items" to translate,
optional "context" and an optional "glossary".

Rules:
1. Translate the "text" of every item from {src} to {tgt}. Return every item id exactly once, with its
   translation, in the JSON format requested. Never merge, split or skip items.
2. The text contains formatting tags. Keep every <gN>...</gN> pair and every <xN/> marker. You may move
   them to fit natural {tgt} word order, and you may repeat a <gN>...</gN> pair if the formatted words
   become separated, but never invent, drop or nest tags.
3. Tokens like ⟦P0⟧ stand for protected content (names, URLs, emails). Copy each one exactly once,
   unchanged, into the translation at the natural position.
4. Keep the escapes &lt; &gt; &amp; exactly as written; never output a bare < or & in text.
5. When a glossary entry's source term appears, translate it with exactly the glossary's target term.
6. "context" holds the text around the items, for reference only. Do not translate or return it.
7. If an item is already in {tgt} or is not translatable (a code, a name), return it unchanged.

{instructions}"""


def build_system_prompt(profile: Profile, src: Language, tgt: Language) -> str:
    return _RULES.format(src=src.name, tgt=tgt.name, instructions=profile.instructions)


def build_user_payload(
    items: list[tuple[str, str]], context: list[str], glossary: list[GlossaryEntry]
) -> str:
    payload = {
        "context": context,
        "glossary": [{"source": e.source, "target": e.target} for e in glossary],
        "items": [{"id": i, "text": t} for i, t in items],
    }
    return json.dumps(payload, ensure_ascii=False)
