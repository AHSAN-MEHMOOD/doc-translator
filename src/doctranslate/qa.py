"""QA report written next to every translated file."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

from doctranslate.glossary import Glossary
from doctranslate.inline import plain_text
from doctranslate.languages import RTL_CHAR_RE, Language
from doctranslate.model import BlockStatus, Document
from doctranslate.translate.engine import EngineStats

_PREVIEW = 80
NEEDS_REVIEW_SCALE = 0.5  # a block forced below this scale is listed for review


@dataclass
class QAReport:
    total: int
    translated: int
    skipped: int
    failed: int
    cached: int
    input_tokens: int
    output_tokens: int
    issues: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    pdf: dict | None = None  # PDF input: pages in/out, scanned pages, kept text, overflow events

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2)


def _letters(text: str) -> bool:
    return any(ch.isalpha() for ch in text)


def build_report(
    doc: Document,
    stats: EngineStats,
    tgt: Language,
    warnings: list[str],
    glossary: Glossary | None = None,
    locked_text: dict[str, str] | None = None,
    pdf_info: dict | None = None,
) -> QAReport:
    issues: list[dict] = []
    warnings = list(warnings)
    forced = {e["block_id"]: e["scale"] for e in (pdf_info or {}).get("overflow", []) if e["step"] == "forced"}
    if forced:
        warnings.append(f"{len(forced)} block(s) had to be shrunk below 75% to fit; see pdf.overflow")
    for b in doc.blocks:
        src_plain = plain_text(b.source)

        def add(kind: str, detail: str) -> None:
            issues.append({
                "block_id": b.id, "kind": b.kind.value, "type": kind, "detail": detail,
                "preview": src_plain[:_PREVIEW],
            })

        if b.status == BlockStatus.FAILED:
            add("failed", b.error or "unknown error")
            continue
        if locked_text and b.id in locked_text:
            add("untranslated_text", f"text inside a field or content control was kept: {locked_text[b.id][:_PREVIEW]!r}")
        if b.status != BlockStatus.TRANSLATED or b.target is None:
            continue
        if b.id in forced and forced[b.id] < NEEDS_REVIEW_SCALE:
            add("needs_review", f"text shrunk to {forced[b.id]:.0%} to fit")
        tgt_plain = plain_text(b.target)
        if b.target == b.source and _letters(src_plain):
            add("unchanged", "translation is identical to the source")
            continue
        if not _letters(tgt_plain):
            if _letters(src_plain):
                add("empty_translation", "the translation has no text")
            continue
        for entry in glossary.for_text(src_plain) if glossary else []:
            if entry.target not in tgt_plain:
                add("glossary_term_missing", f"expected {entry.target!r} for {entry.source!r}")
        has_rtl = bool(RTL_CHAR_RE.search(tgt_plain))
        if tgt.rtl and not has_rtl:
            add("no_target_script", f"no {tgt.name} letters in the translation")
        elif not tgt.rtl and has_rtl:
            add("no_target_script", f"right-to-left letters remain in the {tgt.name} translation")
    return QAReport(
        total=len(doc.blocks),
        translated=sum(b.status == BlockStatus.TRANSLATED for b in doc.blocks),
        skipped=sum(b.status == BlockStatus.SKIPPED for b in doc.blocks),
        failed=sum(b.status == BlockStatus.FAILED for b in doc.blocks),
        cached=stats.cached,
        input_tokens=stats.input_tokens,
        output_tokens=stats.output_tokens,
        issues=issues,
        warnings=warnings,
        pdf=pdf_info,
    )
