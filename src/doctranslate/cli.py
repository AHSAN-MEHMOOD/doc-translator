"""Command line: doctranslate translate INPUT [-o OUTPUT] --source en --target ur [...]

Exit codes: 0 done (failed paragraphs, if any, are listed in the QA file), 2 usage error,
3 nothing could be translated (for example the API refused every request), 1 unexpected error.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from doctranslate.docx.reader import read_docx
from doctranslate.docx.writer import write_docx
from doctranslate.glossary import load_glossary
from doctranslate.languages import UnknownLanguageError, get_language
from doctranslate.profiles import UnknownProfileError, load_profile
from doctranslate.qa import build_report
from doctranslate.translate.cache import TranslationCache
from doctranslate.translate.engine import TranslationEngine


class UsageError(Exception):
    pass


def load_dotenv(path: Path = Path(".env")) -> None:
    """Read KEY=value lines; variables already in the environment win; empty values are ignored."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        if key.strip() and value:
            os.environ.setdefault(key.strip(), value)


def _utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="doctranslate", description="Layout-preserving document translation")
    sub = ap.add_subparsers(dest="command", required=True)
    t = sub.add_parser("translate", help="translate a .docx file")
    t.add_argument("input", type=Path)
    t.add_argument("-o", "--output", type=Path, help="default: <input>.<target>.docx next to the input")
    t.add_argument("--source", required=True, help="source language code, e.g. en")
    t.add_argument("--target", required=True, help="target language code, e.g. ur")
    t.add_argument("--profile", default="general", help="general | legal | ngo | academic")
    t.add_argument("--glossary", type=Path, help="CSV with header source,target (empty target = keep as is)")
    t.add_argument("--provider", choices=["gemini", "fake"], default="gemini")
    t.add_argument("--model", default="gemini-3.8-flash")
    t.add_argument("--thinking", default="low", help="Gemini thinking level")
    t.add_argument("--cache", default=str(Path.home() / ".cache" / "doctranslate" / "tm.sqlite"))
    return ap


def _provider(args, tgt):
    if args.provider == "fake":
        from doctranslate.translate.providers import FakeProvider

        return FakeProvider(tgt)
    if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
        raise UsageError("no Gemini API key: put GEMINI_API_KEY=... in a .env file or set the environment variable")
    from doctranslate.translate.gemini_provider import GeminiProvider

    return GeminiProvider(model=args.model, thinking_level=args.thinking)


def _translate(args) -> int:
    src_path: Path = args.input
    if not src_path.is_file():
        raise UsageError(f"input file not found: {src_path}")
    suffix = src_path.suffix.lower()
    if suffix == ".pdf":
        raise UsageError("PDF support arrives in milestone M2; for now convert the PDF to .docx or use a .docx")
    if suffix != ".docx":
        raise UsageError(f"unsupported file type {suffix!r}; supported: .docx")
    try:
        src, tgt = get_language(args.source), get_language(args.target)
        profile = load_profile(args.profile)
        glossary = load_glossary(args.glossary) if args.glossary else None
    except (UnknownLanguageError, UnknownProfileError, ValueError, OSError) as e:
        raise UsageError(str(e)) from None
    provider = _provider(args, tgt)
    out: Path = args.output or src_path.with_name(f"{src_path.stem}.{tgt.code}.docx")

    if args.cache != ":memory:":
        Path(args.cache).parent.mkdir(parents=True, exist_ok=True)
    cache = TranslationCache(args.cache)

    doc, session = read_docx(src_path, src.code, tgt.code)
    print(f"{src_path.name}: {len(doc.blocks)} paragraphs, {src.name} -> {tgt.name}, profile {profile.name}", file=sys.stderr)
    engine = TranslationEngine(provider, profile, src, tgt, glossary=glossary, cache=cache)
    stats = engine.translate_document(
        doc, progress=lambda done, total: print(f"\rtranslated {done}/{total}", end="", file=sys.stderr)
    )
    print(file=sys.stderr)
    write_docx(doc, session, out)
    report = build_report(doc, stats, tgt, session.warnings, glossary, session.locked_text)
    qa_path = out.with_name(out.name + ".qa.json")
    qa_path.write_text(report.to_json(), encoding="utf-8")
    cache.close()

    print(
        f"wrote {out}\n"
        f"  translated {report.translated}, skipped {report.skipped}, failed {report.failed}, "
        f"from cache {report.cached}; tokens in {report.input_tokens} / out {report.output_tokens}\n"
        f"  QA: {len(report.issues)} issue(s), {len(report.warnings)} warning(s) -> {qa_path}",
        file=sys.stderr,
    )
    if report.failed and not report.translated:
        first = next(b.error for b in doc.blocks if b.status.value == "failed")
        print(f"error: no paragraph could be translated ({first}); the output is an untranslated copy", file=sys.stderr)
        return 3
    return 0


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    load_dotenv()
    args = _parser().parse_args(argv)
    try:
        return _translate(args)
    except UsageError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # never print document text; type and message only
        print(f"unexpected error: {type(e).__name__}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
