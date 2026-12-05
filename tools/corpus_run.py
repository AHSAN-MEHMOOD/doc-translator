"""Translate the PDF corpus and make side-by-side page images for layout scoring (M2 Task 8).

    python tools/corpus_run.py --directions en:fr,ur:en,ar:en [--provider gemini|fake] [--only NAME]
                               [--pages 1-20]

For every corpus file (scanned ones excepted) whose language is a direction's source, it writes into
corpus/out/:
  <name>.<tgt>.pdf and its QA file, and
  <name>.<tgt>/page-NNN.png: original | ours | BabelDOC (when corpus/out/babeldoc/<name>.<tgt>.pdf exists), 80 dpi
and updates corpus/out/summary.csv (one row per file and direction; the layout score columns are for the owner).
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from doctranslate.cli import main as cli_main  # noqa: E402

PDF_DIR = ROOT / "corpus" / "pdf"
OUT = ROOT / "corpus" / "out"
DPI = 80
LANGUAGE = {  # file -> source language (corpus/README.md)
    "acl-bert-2col.pdf": "en",
    "acl-babeldoc-2col.pdf": "en",
    "irs-w9-form.pdf": "en",
    "nist-csf2-report.pdf": "en",
    "unicef-pk-sitrep-2024-en.pdf": "en",
    "un-pakistan-report-en-landscape.pdf": "en",
    "un-agenda2030-en.pdf": "en",
    "un-agenda2030-ar.pdf": "ar",
    "wiki-en-lahore.pdf": "en",
    "commonpaper-mutual-nda-en.pdf": "en",
    "udhr-en-word.pdf": "en",
    "udhr-ur-word.pdf": "ur",
    "udhr-ar-word.pdf": "ar",
}
COLUMNS = ["file", "direction", "pages", "seconds", "input_tokens", "output_tokens", "translated", "skipped",
           "failed", "overflow_shrunk", "overflow_tightened", "overflow_grown", "overflow_forced", "needs_review",
           "layout_score_ours", "layout_score_babeldoc"]


def side_by_side(pdfs: list[Path], folder: Path) -> int:
    folder.mkdir(parents=True, exist_ok=True)
    docs = [pymupdf.open(p) for p in pdfs]
    for pno in range(docs[0].page_count):
        pix = [d[pno].get_pixmap(dpi=DPI) for d in docs if pno < d.page_count]
        width = sum(p.width for p in pix) + 10 * (len(pix) - 1)
        sheet = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, width, max(p.height for p in pix)), 0)
        sheet.clear_with(255)
        x = 0
        for p in pix:
            if p.alpha or p.colorspace.n != 3:
                p = pymupdf.Pixmap(pymupdf.csRGB, p, 0)
            p.set_origin(x, 0)
            sheet.copy(p, p.irect)
            x += p.width + 10
        sheet.save(folder / f"page-{pno + 1:03d}.png")
    n = docs[0].page_count
    for d in docs:
        d.close()
    return n


def page_range(src: Path, pages: str, tmp: Path) -> Path:
    a, b = (int(x) for x in pages.split("-"))
    doc = pymupdf.open(src)
    doc.select(list(range(a - 1, min(b, doc.page_count))))
    out = tmp / f"{src.stem}.p{a}-{b}.pdf"
    doc.save(out)
    return out


def run_one(src: Path, name: str, source: str, target: str, provider: str) -> dict | None:
    """Translate one file; None when it failed (earlier output, images and summary row are then kept)."""
    out = OUT / f"{Path(name).stem}.{target}.pdf"
    trial = out.with_name(out.stem + ".new.pdf")
    t0 = time.time()
    code = cli_main(["translate", str(src), "-o", str(trial), "--source", source, "--target", target,
                     "--provider", provider, "--cache", ":memory:"])
    seconds = round(time.time() - t0, 1)
    trial_qa = trial.with_name(trial.name + ".qa.json")
    if code != 0:
        print(f"  exit code {code}: earlier output kept", file=sys.stderr)
        trial.unlink(missing_ok=True)
        trial_qa.unlink(missing_ok=True)
        return None
    trial.replace(out)
    trial_qa.replace(out.with_name(out.name + ".qa.json"))
    row = {"file": name, "direction": f"{source}:{target}", "seconds": seconds}
    r = json.loads(out.with_name(out.name + ".qa.json").read_text(encoding="utf-8"))
    steps = Counter(e["step"] for e in r["pdf"]["overflow"])
    row.update(pages=r["pdf"]["pages_in"], input_tokens=r["input_tokens"], output_tokens=r["output_tokens"],
               translated=r["translated"], skipped=r["skipped"], failed=r["failed"],
               needs_review=sum(i["type"] == "needs_review" for i in r["issues"]),
               **{f"overflow_{s}": steps.get(s, 0) for s in ("shrunk", "tightened", "grown", "forced")})
    if r["pdf"]["pages_in"] != r["pdf"]["pages_out"] or r["translated"] + r["skipped"] + r["failed"] != r["total"]:
        print(f"  CHECK: pages {r['pdf']['pages_in']}->{r['pdf']['pages_out']}, blocks not accounted for",
              file=sys.stderr)
    babel = OUT / "babeldoc" / out.name
    images = [src, out] + ([babel] if babel.exists() else [])
    side_by_side(images, OUT / f"{Path(name).stem}.{target}")
    return row


def update_summary(rows: list[dict]) -> Path:
    path = OUT / "summary.csv"
    old: dict[tuple, dict] = {}
    if path.exists():
        with open(path, newline="", encoding="utf-8") as f:
            old = {(r["file"], r["direction"]): r for r in csv.DictReader(f)}
    for r in rows:
        prev = old.get((r["file"], r["direction"]), {})
        keep = {k: prev.get(k, "") for k in ("layout_score_ours", "layout_score_babeldoc")}  # owner's scores
        old[(r["file"], r["direction"])] = {**{c: "" for c in COLUMNS}, **keep, **r}
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(sorted(old.values(), key=lambda r: (r["file"], r["direction"])))
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Translate the PDF corpus and make side-by-side page images.")
    ap.add_argument("--directions", default="en:fr,ur:en,ar:en")
    ap.add_argument("--provider", choices=["gemini", "fake"], default="gemini")
    ap.add_argument("--only", help="just this corpus file name")
    ap.add_argument("--pages", help="page range such as 1-20 (copied to a temporary PDF first)")
    ap.add_argument("--images-only", action="store_true", help="redo the side-by-side images from existing output")
    args = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    directions = [d.split(":") for d in args.directions.split(",")]
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for name, lang in LANGUAGE.items():
            if args.only and name != args.only:
                continue
            src = PDF_DIR / name
            if not src.exists():
                print(f"missing {name} (run corpus/fetch.py)", file=sys.stderr)
                continue
            if args.pages:
                src = page_range(src, args.pages, Path(tmp))
            for source, target in directions:
                if source != lang:
                    continue
                label = name + (f" pages {args.pages}" if args.pages else "")
                print(f"{label}: {source} -> {target}", file=sys.stderr)
                if args.images_only:
                    out = OUT / f"{Path(name).stem}.{target}.pdf"
                    babel = OUT / "babeldoc" / out.name
                    side_by_side([src, out] + ([babel] if babel.exists() else []), OUT / f"{Path(name).stem}.{target}")
                    continue
                row = run_one(src, label, source, target, args.provider)
                if row is not None:
                    rows.append(row)
                    print(f"  {row}", file=sys.stderr)
    if rows:
        print(f"summary: {update_summary(rows)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
