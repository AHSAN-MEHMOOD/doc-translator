"""Command line: doctranslate translate INPUT [-o OUTPUT] --source en --target ur [...]

Exit codes: 0 done (failed paragraphs, if any, are listed in the QA file), 2 usage error,
3 nothing could be translated (for example the API refused every request), 1 unexpected error.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from doctranslate.languages import UnknownLanguageError, get_language
from doctranslate.pipeline import UsageError, translate_file  # noqa: F401  (UsageError re-exported)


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
    t = sub.add_parser("translate", help="translate a .docx or .pdf file")
    t.add_argument("input", type=Path)
    t.add_argument("-o", "--output", type=Path, help="default: <input>.<target>.docx (or .pdf) next to the input")
    t.add_argument("--source", required=True, help="source language code, e.g. en")
    t.add_argument("--target", required=True, help="target language code, e.g. ur")
    t.add_argument("--profile", default="general", help="general | legal | ngo | academic")
    t.add_argument("--glossary", type=Path, help="CSV with header source,target (empty target = keep as is)")
    t.add_argument("--provider", choices=["gemini", "fake"], default="gemini")
    t.add_argument("--model", default="gemini-3.8-flash")
    t.add_argument("--thinking", default="low", help="Gemini thinking level")
    t.add_argument("--cache", default=str(Path.home() / ".cache" / "doctranslate" / "tm.sqlite"))
    s = sub.add_parser("serve", help="run the website on this computer")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--data", type=Path, default=Path("web-data"), help="where jobs and their files are kept")
    s.add_argument("--demo", action="store_true", help="use the demo translator (no API calls, not a translation)")
    s.add_argument("--retention-hours", type=float, default=24, help="delete files this long after a job ends")
    s.add_argument("--model", default="gemini-3.8-flash")
    s.add_argument("--thinking", default="low", help="Gemini thinking level")
    return ap


def _serve(args) -> int:
    try:
        import uvicorn

        from doctranslate.web.app import Settings, create_app
    except ImportError:
        raise UsageError("the website needs the web extra: pip install -e .[web]") from None
    import logging

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = create_app(Settings(args.data, demo=args.demo, retention_hours=args.retention_hours,
                              model=args.model, thinking=args.thinking))
    mode = "demo mode (no translation service)" if app.state.demo else f"Gemini {args.model}"
    print(f"DocTranslate on http://{args.host}:{args.port}  ({mode}; files in {args.data})", file=sys.stderr)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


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
    suffix = src_path.suffix.lower()
    out: Path = args.output or src_path.with_name(f"{src_path.stem}.{args.target}{suffix}")
    if args.output is None and src_path.is_file() and suffix in (".docx", ".pdf"):
        try:
            out = src_path.with_name(f"{src_path.stem}.{get_language(args.target).code}{suffix}")
        except UnknownLanguageError:
            pass  # reported by the pipeline

    def started(info) -> None:
        print(f"{src_path.name}: {info.blocks} {info.unit}, {info.source_name} -> {info.target_name}, "
              f"profile {info.profile_name}", file=sys.stderr)

    def progress(phase: str, done: int, total: int) -> None:
        if phase == "translating" and total:
            print(f"\rtranslated {done}/{total}", end="", file=sys.stderr)
        elif phase == "writing":
            print(file=sys.stderr)

    result = translate_file(src_path, out, args.source, args.target, lambda tgt: _provider(args, tgt),
                            profile=args.profile, glossary=args.glossary, cache=args.cache, progress=progress,
                            on_start=started)
    report = result.report
    print(
        f"wrote {result.output}\n"
        f"  translated {report.translated}, skipped {report.skipped}, failed {report.failed}, "
        f"from cache {report.cached}; tokens in {report.input_tokens} / out {report.output_tokens}\n"
        f"  QA: {len(report.issues)} issue(s), {len(report.warnings)} warning(s) -> {result.qa_path}",
        file=sys.stderr,
    )
    if result.nothing_translated:
        print(f"error: no paragraph could be translated ({result.first_error}); the output is an untranslated copy",
              file=sys.stderr)
        return 3
    return 0


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    load_dotenv()
    args = _parser().parse_args(argv)
    try:
        return _serve(args) if args.command == "serve" else _translate(args)
    except UsageError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # never print document text; type and message only
        print(f"unexpected error: {type(e).__name__}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
