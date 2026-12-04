"""LLM provider interface, plus a deterministic fake provider for tests and offline runs."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Protocol

from doctranslate.inline import Atom, Text, parse, serialize
from doctranslate.languages import Language
from doctranslate.protect import TOKEN_RE


class ProviderError(RuntimeError):
    """A batch could not be translated (API error, refusal, truncation, bad JSON). Never carries document text."""


@dataclass
class BatchRequest:
    system: str
    user: str  # JSON payload from prompt.build_user_payload
    ids: list[str]


@dataclass
class BatchResult:
    translations: dict[str, str]
    input_tokens: int = 0
    output_tokens: int = 0


class Provider(Protocol):
    name: str
    model: str

    def translate_batch(self, req: BatchRequest) -> BatchResult: ...


_LATIN = "abcdefghijklmnopqrstuvwxyz"
_URDU = "ابپتٹثجچحخدڈذرڑزژسشصضطظعغف"
_TO_RTL = str.maketrans({**dict(zip(_LATIN, _URDU)), **dict(zip(_LATIN.upper(), _URDU))})


@dataclass
class FakeProvider:
    """Deterministic stand-in for an LLM: maps Latin letters to Urdu script (RTL targets) or uppercases.

    Tags, atoms, escapes and ⟦PN⟧ tokens are preserved, like a well-behaved LLM. Knobs simulate failures.
    """

    target: Language
    fail_ids: set[str] = field(default_factory=set)  # omitted from the response
    drop_tags_ids: set[str] = field(default_factory=set)  # returned with tags stripped
    error_first_call: bool = False
    name: str = "fake"
    model: str = "fake"
    calls: list[BatchRequest] = field(default_factory=list)

    def _convert(self, text: str) -> str:
        parts = TOKEN_RE.split(text)
        tokens = TOKEN_RE.findall(text)
        conv = [p.translate(_TO_RTL) if self.target.rtl else p.upper() for p in parts]
        return "".join(c + (tokens[i] if i < len(tokens) else "") for i, c in enumerate(conv))

    def translate_batch(self, req: BatchRequest) -> BatchResult:
        self.calls.append(req)
        if self.error_first_call and len(self.calls) == 1:
            raise ProviderError("simulated provider failure")
        out: dict[str, str] = {}
        for item in json.loads(req.user)["items"]:
            if item["id"] in self.fail_ids:
                continue
            chunks = [Text(self._convert(c.text), c.group) if isinstance(c, Text) else c for c in parse(item["text"])]
            if item["id"] in self.drop_tags_ids:
                chunks = [Text(c.text, None) for c in chunks if not isinstance(c, Atom)]
            out[item["id"]] = serialize(chunks)
        return BatchResult(out)
