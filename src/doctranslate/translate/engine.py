"""Translation engine: batching, protection, validation, retries, dedup and caching.

Guarantee: every block ends TRANSLATED, SKIPPED or FAILED. FAILED and SKIPPED blocks keep their
original text as target. Logs never contain document text.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass

from doctranslate.glossary import Glossary
from doctranslate.inline import TagError, check_tags, plain_text
from doctranslate.languages import Language
from doctranslate.model import Block, BlockStatus, Document
from doctranslate.profiles import Profile
from doctranslate.protect import TOKEN_RE, Masked, mask, missing_tokens, unmask
from doctranslate.translate.cache import TranslationCache, make_key
from doctranslate.translate.prompt import build_system_prompt, build_user_payload
from doctranslate.translate.providers import BatchRequest, Provider, ProviderError

_XML_ILLEGAL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")  # not allowed in XML 1.0

log = logging.getLogger(__name__)


@dataclass
class EngineConfig:
    batch_size: int = 30
    max_retries: int = 2
    workers: int = 4
    context_blocks: int = 3
    retry_delay: float = 2.0  # seconds before the first retry round after provider errors; doubles


@dataclass
class EngineStats:
    translated: int = 0
    skipped: int = 0
    failed: int = 0
    cached: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class _Unit:
    """One unique source text to translate, shared by every block that has that text."""

    id: str  # id of the first block with this source
    source: str
    masked: Masked
    blocks: list[Block]
    position: int  # index of the first block in the document
    error: str = "not attempted"


def _has_letters(text: str) -> bool:
    return any(ch.isalpha() for ch in text)


class TranslationEngine:
    def __init__(
        self,
        provider: Provider,
        profile: Profile,
        src: Language,
        tgt: Language,
        glossary: Glossary | None = None,
        cache: TranslationCache | None = None,
        config: EngineConfig = EngineConfig(),
    ):
        self.provider = provider
        self.profile = profile
        self.src = src
        self.tgt = tgt
        self.glossary = glossary or Glossary()
        self.cache = cache
        self.config = config
        self._system = build_system_prompt(profile, src, tgt)

    # ---- public ----

    def translate_document(
        self, doc: Document, progress: Callable[[int, int], None] | None = None
    ) -> EngineStats:
        stats = EngineStats()
        plain = [plain_text(b.source) for b in doc.blocks]
        units = self._collect_units(doc, stats)

        pending: list[_Unit] = []
        for u in units:
            hit = self.cache.get(self._key(u.source)) if self.cache else None
            if hit is not None:
                self._accept(u, hit, stats, cached=True)
            else:
                pending.append(u)

        total, done = len(pending), 0
        size = self.config.batch_size
        provider_errors = False
        for round_no in range(self.config.max_retries + 1):
            if not pending:
                break
            if round_no and provider_errors and self.config.retry_delay:
                time.sleep(self.config.retry_delay * 2 ** (round_no - 1))
            provider_errors = False
            if round_no:
                size = max(1, self.config.batch_size // 2**round_no)
                log.info("retry round %d: %d items, batch size %d", round_no, len(pending), size)
            batches = [pending[i:i + size] for i in range(0, len(pending), size)]
            retry: list[_Unit] = []
            with ThreadPoolExecutor(max_workers=self.config.workers) as pool:
                futures = {pool.submit(self._call, batch, plain): batch for batch in batches}
                for fut in as_completed(futures):
                    batch = futures[fut]
                    try:
                        result = fut.result()
                    except ProviderError as e:
                        provider_errors = True
                        for u in batch:
                            u.error = str(e)
                        retry.extend(batch)
                        continue
                    stats.input_tokens += result.input_tokens
                    stats.output_tokens += result.output_tokens
                    for u in batch:
                        error = self._validate(u, result.translations.get(u.id))
                        if error is None:
                            final = unmask(result.translations[u.id], u.masked.tokens)
                            if self.cache:
                                self.cache.put(self._key(u.source), final)
                            self._accept(u, final, stats, cached=False)
                            done += 1
                        else:
                            u.error = error
                            retry.append(u)
                    if progress:
                        progress(done, total)
            pending = sorted(retry, key=lambda u: u.position)

        for u in pending:
            for b in u.blocks:
                b.target, b.status, b.error = b.source, BlockStatus.FAILED, u.error
                stats.failed += 1
            log.warning("block %s failed after retries: %s", u.id, u.error)
        if progress and total:
            progress(total, total)
        return stats

    # ---- internals ----

    def _key(self, source: str) -> str:
        return make_key(
            self.provider.model, self.src.code, self.tgt.code, self.profile.name,
            self.glossary.fingerprint(), source,
        )

    def _collect_units(self, doc: Document, stats: EngineStats) -> list[_Unit]:
        units: dict[str, _Unit] = {}
        dnt = self.glossary.dnt_terms()
        for pos, b in enumerate(doc.blocks):
            if b.status != BlockStatus.PENDING:  # decided by the reader (e.g. unreadable source text)
                continue
            if b.source in units:
                units[b.source].blocks.append(b)
                continue
            masked = mask(b.source, dnt) if _has_letters(plain_text(b.source)) else None
            if masked is None or not _has_letters(TOKEN_RE.sub("", plain_text(masked.text))):
                b.target, b.status = b.source, BlockStatus.SKIPPED
                stats.skipped += 1
                continue
            units[b.source] = _Unit(b.id, b.source, masked, [b], pos)
        return list(units.values())

    def _call(self, batch: list[_Unit], plain: list[str]):
        first = batch[0].position
        n = self.config.context_blocks
        context = [t for t in plain[max(0, first - n):first] if t.strip()]
        batch_text = " ".join(plain_text(u.source) for u in batch)
        payload = build_user_payload(
            [(u.id, u.masked.text) for u in batch], context, self.glossary.for_text(batch_text)
        )
        return self.provider.translate_batch(BatchRequest(self._system, payload, [u.id for u in batch]))

    @staticmethod
    def _validate(u: _Unit, translated: str | None) -> str | None:
        if translated is None:
            return "missing from LLM response"
        if not translated.strip():
            return "empty translation"
        if _XML_ILLEGAL.search(translated):
            return "control character in translation"
        try:
            text = plain_text(translated)
        except TagError as e:  # a malformed reply is this unit's failure, never the whole document's
            return f"invalid tags in translation: {e}"
        if not _has_letters(TOKEN_RE.sub("", text)):
            return "translation has no text (only tags or symbols)"
        missing = missing_tokens(translated, u.masked.tokens)
        if missing:
            return f"protected content dropped: {', '.join(missing)}"
        try:
            problems = check_tags(u.source, unmask(translated, u.masked.tokens))
        except TagError as e:
            return f"source tags invalid: {e}"
        return "; ".join(problems) if problems else None

    @staticmethod
    def _accept(u: _Unit, target: str, stats: EngineStats, cached: bool) -> None:
        for b in u.blocks:
            b.target, b.status, b.error = target, BlockStatus.TRANSLATED, None
            stats.translated += 1
            if cached:
                stats.cached += 1
