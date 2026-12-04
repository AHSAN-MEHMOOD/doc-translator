from pathlib import Path

import pytest

from doctranslate.pdf.extract import Char
from doctranslate.pdf.rtl import cer, repair_line, unreadable

CORPUS = Path(__file__).resolve().parents[1] / "corpus"


def chars_for(items, size=16.0, y=100.0):
    """Visual-order chars, left to right. An item is (text, width); a multi-char text is one glyph (ligature)."""
    out, x = [], 50.0
    for text, w in items:
        for c in text:
            out.append(Char(c, (x, y - size * 0.8, x + w, y + size * 0.2), (x, y)))
        x += w
    return out


def _text(chars):
    return "".join(c.c for c in chars)


def test_repair_reverses_visual_order_and_drops_zero_width_spaces():
    # logical "حقوق کا": visual order is "اک" + real space + "قو" + zero-width space + "قح"
    visual = chars_for([("ا", 4), ("ک", 6), (" ", 2.3), ("ق", 5), ("و", 4), (" ", 0), ("ق", 5), ("ح", 6)])
    assert _text(repair_line(visual, 16)) == "حقوق کا"


def test_repair_keeps_ligature_clusters_in_order():
    # visual "ناسنلإا": the lam-alef ligature is one glyph mapped to "لإ"
    visual = chars_for([("ن", 5), ("ا", 3), ("س", 7), ("ن", 5), ("لإ", 6), ("ا", 3)])
    assert _text(repair_line(visual, 24)) == "الإنسان"


def test_repair_restores_left_to_right_runs():
    # logical "عام 2030" shows as "2030 ماع"
    visual = chars_for([("2", 5), ("0", 5), ("3", 5), ("0", 5), (" ", 3), ("م", 5), ("ا", 3), ("ع", 6)])
    assert _text(repair_line(visual, 13)) == "عام 2030"


def test_repair_mirrors_brackets_in_rtl_text():
    # logical "(الف)" shows with the glyphs of ")" on the left and "(" on the right
    visual = chars_for([("(", 3), ("ف", 5), ("ل", 3), ("ا", 3), (")", 3)])
    assert _text(repair_line(visual, 13)) == "(الف)"


def test_unreadable_detects_single_letter_soup():
    assert unreadable("ی ح ق و ق ک ا ن ہ")
    assert not unreadable("انسانی حقوق کا عالمی منشور")
    assert not unreadable("Plain English text")


def test_cer_basic():
    assert cer("abcd", "abxd") == 0.25
    assert cer("a  b\nc", "a b c") == 0.0


# Arabic (Naskh) meets the M2 target of 2%. Urdu Nastaliq from Word stores letter dots as separate glyphs, so
# the text layer itself loses them (ledger ruling, Task 4): 10.9% today; the guard stops regressions.
@pytest.mark.corpus
@pytest.mark.parametrize("pdf,html,lang,limit", [("udhr-ur-word.pdf", "udhr_urd.html", "ur", 0.12),
                                                 ("udhr-ar-word.pdf", "udhr_arb.html", "ar", 0.02)])
def test_corpus_rtl_extraction_cer(pdf, html, lang, limit):
    from tools.extract_cer import extracted_cer

    if not (CORPUS / "pdf" / pdf).exists():
        pytest.skip("corpus not downloaded")
    assert extracted_cer(CORPUS / "pdf" / pdf, CORPUS / "wordsrc" / html, lang) <= limit


def test_visual_order_keeps_overlapping_glyphs_as_drawn():
    from doctranslate.pdf.extract import visual_order
    space_then_period = [Char(" ", (148.5, 172, 152.1, 185), (148.5, 182)), Char(".", (148.3, 172, 151.9, 185), (148.3, 182))]
    assert [c.c for c in visual_order(space_then_period, 13)] == [" ", "."]
    drawn_rtl = [Char(c, (x, 0, x + 5, 10), (x, 8)) for c, x in (("a", 120), ("b", 110), ("c", 100))]
    assert [c.c for c in visual_order(drawn_rtl, 13)] == ["c", "b", "a"]


def test_ground_truth_does_not_count_nested_paragraphs_twice(tmp_path):
    from tools.extract_cer import ground_truth
    page = tmp_path / "g.html"
    page.write_text("<html><body><h1>T</h1><ol><li><p>one</p></li><li>two</li></ol><p>three</p></body></html>",
                    encoding="utf-8")
    assert ground_truth(page).split() == ["T", "one", "two", "three"]


def test_raised_footnote_reference_joins_its_line():
    from doctranslate.pdf.extract import rows_of
    line = (300.0, 120.0, 13.0, "body")
    ref = (296.0, 180.0, 8.0, "ref")  # 8pt, baseline 4pt higher, inside the body line's height
    next_line = (320.0, 120.0, 13.0, "next")
    rows = rows_of([line, ref, next_line])
    assert [[p[3] for p in r] for r in rows] == [["body", "ref"], ["next"]]


def test_un_style_paragraph_number_is_a_marker():
    from doctranslate.pdf.group import LIST_MARKER_RE
    assert LIST_MARKER_RE.match("10 - يُسترشد في الخطة").group(1).strip() == "10 -"
    assert not LIST_MARKER_RE.match("2020 - 2030 plan")


@pytest.mark.corpus
def test_corpus_nastaliq_dot_loss_is_reported():
    from doctranslate.pdf.reader import read_pdf

    if not (CORPUS / "pdf" / "udhr-ur-word.pdf").exists():
        pytest.skip("corpus not downloaded")
    _, ur = read_pdf(CORPUS / "pdf" / "udhr-ur-word.pdf", "ur", "en")
    _, ar = read_pdf(CORPUS / "pdf" / "udhr-ar-word.pdf", "ar", "en")
    assert any("dots" in w for w in ur.warnings) and not any("dots" in w for w in ar.warnings)
