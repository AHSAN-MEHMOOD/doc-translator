"""Exit criterion 5 of M2: character error rate of text extracted from an RTL PDF against its HTML source.

    .venv/Scripts/python -m tools.extract_cer --pdf corpus/pdf/udhr-ur-word.pdf --html corpus/wordsrc/udhr_urd.html --lang ur
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pymupdf
from lxml import html as lxml_html

from doctranslate.inline import plain_text
from doctranslate.pdf.reader import read_pdf
from doctranslate.pdf.rtl import cer

_TAGS = {"h1", "h2", "h3", "h4", "p", "li"}


def ground_truth(html_path: Path) -> str:
    tree = lxml_html.parse(str(html_path))
    leaves = [el for el in tree.iter() if isinstance(el.tag, str) and el.tag in _TAGS
              and not any(isinstance(d.tag, str) and d.tag in _TAGS for d in el.iterdescendants())]
    return " ".join(el.text_content() for el in leaves)


def extracted_text(pdf_path: Path, lang: str) -> str:
    doc, _ = read_pdf(pdf_path, lang, "en")
    return " ".join(plain_text(b.source) for b in doc.blocks)


def baseline_text(pdf_path: Path) -> str:
    with pymupdf.open(pdf_path) as d:
        return " ".join(p.get_text() for p in d)


def extracted_cer(pdf_path: Path, html_path: Path, lang: str) -> float:
    return cer(ground_truth(html_path), extracted_text(pdf_path, lang))


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", type=Path, required=True)
    ap.add_argument("--html", type=Path, required=True)
    ap.add_argument("--lang", required=True)
    ap.add_argument("--baseline", action="store_true", help="also report plain get_text()")
    a = ap.parse_args()
    truth = ground_truth(a.html)
    print(f"reader CER: {cer(truth, extracted_text(a.pdf, a.lang)):.4f}")
    if a.baseline:
        print(f"get_text CER: {cer(truth, baseline_text(a.pdf)):.4f}")


if __name__ == "__main__":
    main()
