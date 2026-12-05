"""One document through the whole tool: read, translate, write, check. Used by the CLI and the web worker.

Never logs or prints document text.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from doctranslate.docx.reader import read_docx
from doctranslate.docx.writer import write_docx
from doctranslate.glossary import load_glossary
from doctranslate.languages import Language, UnknownLanguageError, get_language
from doctranslate.profiles import UnknownProfileError, load_profile
from doctranslate.qa import QAReport, build_report
from doctranslate.translate.cache import TranslationCache
from doctranslate.translate.engine import TranslationEngine

RTL_PDF_MESSAGE = "PDF output in Urdu/Arabic arrives in M3; use a .docx input or an LTR target"
SUPPORTED = (".docx", ".pdf")

ProviderFactory = Callable[[Language], object]
Progress = Callable[[str, int, int], None]  # phase, done, total


class UsageError(Exception):
    """The request cannot be carried out as given (bad file, language, profile, glossary...)."""


@dataclass
class TranslateResult:
    output: Path
    qa_path: Path
    report: QAReport
    nothing_translated: bool
    first_error: str | None
    unit: str  # "paragraphs" (Word) or "blocks" (PDF)
    source_name: str = ""
    target_name: str = ""
    profile_name: str = ""
    blocks: int = 0


def check_request(suffix: str, source: str, target: str, profile: str = "general") -> tuple[Language, Language]:
    """Validate what can be validated without reading the file; raise UsageError."""
    if suffix not in SUPPORTED:
        raise UsageError(f"unsupported file type {suffix!r}; supported: .docx, .pdf")
    try:
        src, tgt = get_language(source), get_language(target)
        load_profile(profile)
    except (UnknownLanguageError, UnknownProfileError, ValueError) as e:
        raise UsageError(str(e)) from None
    if suffix == ".pdf" and tgt.rtl:
        raise UsageError(RTL_PDF_MESSAGE)
    return src, tgt


def translate_file(
    input: Path,
    output: Path,
    source: str,
    target: str,
    provider_factory: ProviderFactory,
    profile: str = "general",
    glossary: Path | None = None,
    cache: str = ":memory:",
    progress: Progress | None = None,
    on_start: Callable[["TranslateResult"], None] | None = None,
) -> TranslateResult:
    def phase(name: str, done: int = 0, total: int = 0) -> None:
        if progress is not None:
            progress(name, done, total)

    input, output = Path(input), Path(output)
    if not input.is_file():
        raise UsageError(f"input file not found: {input}")
    suffix = input.suffix.lower()
    src, tgt = check_request(suffix, source, target, profile)
    try:
        prof = load_profile(profile)
        gloss = load_glossary(glossary) if glossary else None
    except (UnknownProfileError, ValueError, OSError) as e:
        raise UsageError(str(e)) from None
    is_pdf = suffix == ".pdf"

    phase("reading")
    if is_pdf:
        from doctranslate.pdf.extract import EncryptedPdfError, ScannedPdfError
        from doctranslate.pdf.reader import read_pdf

        try:
            doc, session = read_pdf(input, src.code, tgt.code)
        except (ScannedPdfError, EncryptedPdfError) as e:
            raise UsageError(str(e)) from None
    else:
        doc, session = read_docx(input, src.code, tgt.code)
    provider = provider_factory(tgt)  # after reading: refusals need no API key

    if cache != ":memory:":
        Path(cache).parent.mkdir(parents=True, exist_ok=True)
    tm = TranslationCache(cache)
    unit = "blocks" if is_pdf else "paragraphs"
    info = TranslateResult(output, output.with_name(output.name + ".qa.json"), None, False, None, unit,  # type: ignore[arg-type]
                           src.name, tgt.name, prof.name, len(doc.blocks))
    if on_start is not None:
        on_start(info)
    try:
        engine = TranslationEngine(provider, prof, src, tgt, glossary=gloss, cache=tm)
        phase("translating", 0, len(doc.blocks))
        stats = engine.translate_document(doc, progress=lambda done, total: phase("translating", done, total))
        phase("writing")
        if is_pdf:
            from doctranslate.pdf.writer import write_pdf

            write_pdf(doc, session, output)
        else:
            write_docx(doc, session, output)
        phase("checking")
        if is_pdf:
            report = build_report(doc, stats, tgt, session.warnings, gloss, pdf_info=session.qa_info())
        else:
            report = build_report(doc, stats, tgt, session.warnings, gloss, session.locked_text)
        info.qa_path.write_text(report.to_json(), encoding="utf-8")
    finally:
        tm.close()

    info.report = report
    if report.failed and not report.translated:
        info.nothing_translated = True
        info.first_error = next((b.error for b in doc.blocks if b.status.value == "failed"), None)
    return info
