"""Rebuild corpus/pdf/ from the sources listed in corpus/README.md.

    python corpus/fetch.py            # download every missing file
    python corpus/fetch.py --only irs-w9-form.pdf

Files that already exist are skipped. Word-exported files cannot be downloaded: the script says which are
missing and how to rebuild them.
"""

from __future__ import annotations

import argparse
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
PDF_DIR = HERE / "pdf"
USER_AGENT = "Mozilla/5.0 (compatible; doctranslate-corpus-fetch)"  # some sites refuse Python's default agent

DOWNLOADS = {
    "acl-bert-2col.pdf": "https://aclanthology.org/N19-1423.pdf",
    "acl-babeldoc-2col.pdf": "https://aclanthology.org/2026.acl-demo.25.pdf",
    "irs-w9-form.pdf": "https://www.irs.gov/pub/irs-pdf/fw9.pdf",
    "nist-csf2-report.pdf": "https://nvlpubs.nist.gov/nistpubs/CSWP/NIST.CSWP.29.pdf",
    "unicef-pk-sitrep-2024-en.pdf": (
        "https://www.unicef.org/pakistan/media/6981/file/UNICEF%20Pakistan%20Humanitarian%20Situation%20Report"
        "%20No.%2004%20-%2001%20January%20to%2031%20December%202024.pdf.pdf"
    ),
    "un-pakistan-report-en-landscape.pdf": "https://pakistan.un.org/ur/download/47494/86386",
    "un-agenda2030-en.pdf": "https://documents.un.org/api/symbol/access?s=A/RES/70/1&l=en&t=pdf",
    "un-agenda2030-ar.pdf": "https://documents.un.org/api/symbol/access?s=A/RES/70/1&l=ar&t=pdf",
    "wiki-en-lahore.pdf": "https://en.wikipedia.org/api/rest_v1/page/pdf/Lahore",
    "undp-ruleoflaw-ur-SCANNED.pdf": (
        "https://www.undp.org/sites/g/files/zskgke326/files/migration/pk/DAP-Vol4-TheRuleofLaw-URDU_Part1.pdf"
    ),
}

WORD_EXPORTS = {
    "commonpaper-mutual-nda-en.pdf": "corpus/wordsrc/nda-template.docx",
    "udhr-en-word.pdf": "corpus/wordsrc/udhr_eng.html (Calibri 11pt)",
    "udhr-ur-word.pdf": "corpus/wordsrc/udhr_urd.html (Urdu Typesetting 16pt)",
    "udhr-ar-word.pdf": "corpus/wordsrc/udhr_arb.html (Arial 13pt)",
}


def fetch(name: str, url: str) -> bool:
    dest = PDF_DIR / name
    if dest.exists():
        print(f"have     {name}")
        return True
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    tmp = dest.with_suffix(".part")
    try:
        with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, "wb") as f:
            while chunk := resp.read(1 << 16):
                f.write(chunk)
    except OSError as e:
        tmp.unlink(missing_ok=True)
        print(f"FAILED   {name}: {type(e).__name__}: {e}")
        return False
    if not tmp.read_bytes()[:5] == b"%PDF-":
        tmp.unlink()
        print(f"FAILED   {name}: the server did not return a PDF")
        return False
    tmp.replace(dest)
    print(f"fetched  {name} ({dest.stat().st_size:,} bytes)")
    return True


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--only", help="fetch just this file name")
    args = ap.parse_args(argv)
    PDF_DIR.mkdir(exist_ok=True)
    names = [args.only] if args.only else list(DOWNLOADS)
    ok = True
    for name in names:
        if name in DOWNLOADS:
            ok &= fetch(name, DOWNLOADS[name])
        elif name not in WORD_EXPORTS:
            print(f"unknown file {name!r}")
            ok = False
    for name, source in WORD_EXPORTS.items():
        if (args.only in (None, name)) and not (PDF_DIR / name).exists():
            print(f"MISSING  {name}: open {source} in Microsoft Word and Export → PDF to corpus/pdf/{name}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
