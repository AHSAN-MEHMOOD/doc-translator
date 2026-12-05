"""Make the home page's before/after examples from real translations (web app, Task 6).

    python tools/make_showcase.py [--pages FILE:PAGE[:SRC:TGT] ...] [--provider gemini|fake] [--allow-fake]
                                  [--out DIR]

For each page it cuts a one-page PDF from corpus/pdf/FILE, translates it with the real pipeline
(translate_file), renders the original and the translation at 110 dpi into DIR (default
src/doctranslate/web/static/showcase/), and writes DIR/showcase.json, which the home page reads.

The home page must never show text the tool did not produce as a translation, so the fake provider
(which only changes the letters) is refused unless --allow-fake is given; its entries then say
"demo output". Directions default to en:fr.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

DEFAULT_PAGES = [
    "udhr-en-word.pdf:1:en:fr",
    "commonpaper-mutual-nda-en.pdf:1:en:fr",
    "udhr-ar-word.pdf:1:ar:en",
]
TITLES = {
    "udhr-en-word": "Universal Declaration, page 1",
    "commonpaper-mutual-nda-en": "Mutual NDA, cover page",
    "udhr-ar-word": "Universal Declaration in Arabic, page 1",
}
DPI = 110


def parse_page(spec: str) -> tuple[Path, int, str, str]:
    parts = spec.split(":")
    if len(parts) not in (2, 4) or not parts[1].isdigit() or int(parts[1]) < 1:
        raise argparse.ArgumentTypeError(f"expected FILE:PAGE or FILE:PAGE:SRC:TGT, got {spec!r}")
    src, tgt = (parts[2], parts[3]) if len(parts) == 4 else ("en", "fr")
    path = Path(parts[0])
    if not path.is_absolute() and not path.exists():
        path = ROOT / "corpus" / "pdf" / path
    return path, int(parts[1]), src, tgt


def provider_factory(name: str):
    if name == "fake":
        from doctranslate.translate.providers import FakeProvider

        return FakeProvider

    def gemini(tgt):
        from doctranslate.translate.gemini_provider import GeminiProvider

        return GeminiProvider()

    return gemini


def make_example(pdf: Path, page: int, src: str, tgt: str, factory, out: Path, fake: bool) -> dict:
    import pymupdf

    from doctranslate.pipeline import translate_file

    stem = f"{pdf.stem}-p{page}-{src}-{tgt}"
    with tempfile.TemporaryDirectory() as tmp:
        one = Path(tmp) / f"{pdf.stem}.pdf"
        with pymupdf.open(pdf) as doc:
            if page > doc.page_count:
                raise SystemExit(f"{pdf.name} has {doc.page_count} page(s), not {page}")
            cut = pymupdf.open()
            cut.insert_pdf(doc, from_page=page - 1, to_page=page - 1)
            cut.save(one)
            cut.close()
        translated = Path(tmp) / f"{pdf.stem}.{tgt}.pdf"
        result = translate_file(one, translated, src, tgt, factory)
        if result.nothing_translated:
            raise SystemExit(f"{pdf.name}: nothing could be translated ({result.first_error})")
        for path, name in ((one, f"{stem}-before.png"), (translated, f"{stem}-after.png")):
            with pymupdf.open(path) as doc:
                doc[0].get_pixmap(dpi=DPI).save(out / name)
    return {"title": TITLES.get(pdf.stem, f"{pdf.stem}, page {page}"), "source_lang": src, "target_lang": tgt,
            "before": f"{stem}-before.png", "after": f"{stem}-after.png", "note": "demo output" if fake else ""}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pages", nargs="+", type=parse_page, default=[parse_page(p) for p in DEFAULT_PAGES])
    ap.add_argument("--provider", choices=["gemini", "fake"], default="gemini")
    ap.add_argument("--allow-fake", action="store_true",
                    help="allow the fake provider; its pages are marked 'demo output'")
    ap.add_argument("--out", type=Path, default=ROOT / "src" / "doctranslate" / "web" / "static" / "showcase")
    args = ap.parse_args(argv)

    fake = args.provider == "fake"
    if fake and not args.allow_fake:
        print("The fake provider does not translate; the home page must show real output. "
              "Use --provider gemini, or pass --allow-fake to make marked demo examples.", file=sys.stderr)
        return 2

    args.out.mkdir(parents=True, exist_ok=True)
    factory = provider_factory(args.provider)
    entries = [make_example(pdf, page, src, tgt, factory, args.out, fake) for pdf, page, src, tgt in args.pages]
    (args.out / "showcase.json").write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(entries)} example(s) to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
