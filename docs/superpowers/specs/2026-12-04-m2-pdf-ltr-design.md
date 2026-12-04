# M2: PDF → PDF for Left-to-Right Targets — Design

**Date:** 2026-12-04
**Status:** Approved by owner, 2026-12-04
**Parent spec:** `2026-12-04-document-translator-design.md` (§5, §7.2, §7.5, §9 M2). Where this document is silent, the parent spec applies.

## 1. Intent

The goal is to translate a **text-based PDF** into a **left-to-right language** and get back a PDF that looks like the original: the same pages, the same page size, and each text block in its original place, styled the same way. Every translatable block is translated or listed in the QA report.

M2 is the first half of the PDF path. M3 adds RTL targets (Urdu and Arabic output) and PDF → Word. M2 still has to **read** Urdu and Arabic correctly, because Urdu → English and Arabic → English are M2 directions. Extraction from RTL PDFs is a known weak spot in the market and part of our edge.

## 2. Exit criteria (from parent spec §3 and §9)

All of these are measured on the corpus in `corpus/README.md`.

1. **Coverage:** every block ends as TRANSLATED, SKIPPED (no letters) or FAILED, and every FAILED block is listed in the QA report.
2. **Page fidelity:** the output has the same page count, page sizes and rotation as the input. Images and vector graphics (table borders, backgrounds, rules) are unchanged.
3. **Layout:** the owner scores each output 1–5 against the original. The average is 4 or higher, and the score is recorded next to BabelDOC's for the same file.
4. **Overflow:** a block that doesn't fit its box is never cut off. Every block that needed overflow handling appears in the QA report with the step of the ladder used (§5.4).
5. **RTL source extraction:** extracted Urdu and Arabic text from `udhr-ur-word.pdf` and `udhr-ar-word.pdf`, compared against the UDHR HTML ground truth, has a **character error rate of 2% or less** after normalisation (whitespace collapsed, Unicode NFC).
6. **Scanned input** (`undp-ruleoflaw-ur-SCANNED.pdf`) is refused with a clear message and exit code 2. Nothing is produced.
7. **Speed:** a 20-page document takes under 3 minutes end to end with `gemini-3.8-flash`.

Directions tested: **en → fr** on every English corpus file, plus **ur → en** and **ar → en** on the Urdu and Arabic files. *(Builder's call: French is the second LTR language. LLM quality for French is high, it runs about 15–20% longer than English so overflow gets exercised, and its accents test font coverage.)*

## 3. Goals, non-goals and anti-goals for M2

**Goals:**
- PDF reader and PDF writer that use the existing Document Model, engine, cache, glossary, profiles and QA unchanged wherever possible.
- `doctranslate input.pdf --to fr` works like the DOCX path does today.

**Non-goals (later milestones or never):**
- RTL target output, and mirroring of bullets and table columns (M3).
- PDF → Word output (M3).
- Page-layout mirroring.
- OCR and scanned pages (parent spec non-goal).
- Text inside raster images.
- Filling or translating **form field widgets** (AcroForm values). The printed labels around them are translated.
- Rebuilding a table's logical structure (rows, columns, spans). M2 only needs to know cell boxes, so text never crosses a cell border. The full table model comes with PDF → Word in M3.
- A layout-detection model (see §4.2).

**Anti-goals (failures even if the page looks fine):**
- Original text left underneath the translation, or text removed without a replacement.
- Text silently shrunk to an unreadable size, or cut off.
- Removing neighbouring text that wasn't translated, as a side effect of erasing a block.
- Sending garbled RTL extraction to the LLM and presenting the result as a translation.

## 4. Decisions

### 4.1 PDF engine: PyMuPDF core (owner, 2026-12-04)
- PyMuPDF (`pymupdf`, AGPL or Artifex commercial) becomes a runtime dependency of `doctranslate`.
- The licence choice (Artifex commercial versus releasing under AGPL) stays open until before M4, when customers first pay. AGPL places no limits on development or internal testing.

### 4.2 No `pymupdf_layout` and no layout model in M2 (builder's call, changed after recon)
- `pymupdf_layout` and `pymupdf4llm` are dual-licensed **PolyForm Noncommercial** or Artifex commercial. PolyForm Noncommercial forbids commercial use even if we open-source, so it would remove the AGPL option. It is **not used**, and it should be uninstalled from the dev venv so it can't be imported by accident.
- M2 groups text by **geometry**: PyMuPDF's own blocks and lines, font changes, spacing, `find_tables()` cell boxes, and repetition across pages for headers and footers.
- For PDF → PDF this is enough, because each block is rewritten in its own box, so a wrong block type rarely changes the output.
- A permissively licensed layout model (candidates in parent §7.2) is evaluated in M3, where PDF → Word needs real block types. The reader keeps a seam for it: a `classify(page, blocks)` step that is geometry-only for now.

### 4.3 Fonts (builder's call)
- Bundle **Noto Sans, Noto Serif and Noto Sans Mono** (regular, bold, italic, bold-italic) under SIL OFL in `src/doctranslate/fonts/`, with `OFL.txt`.
- Each block gets the family that matches its original font:
  - serif if the name contains Times, Serif, Georgia, Cambria, Garamond or Minion, or the span's serif flag is set;
  - mono if the name contains Mono, Courier or Consolas;
  - sans otherwise.
- Fonts are subset when the file is saved (`doc.subset_fonts()`).

### 4.4 Test corpus (owner: "download the PDFs from the web")
- 14 files are collected and listed with source and licence in `corpus/README.md`.
- The PDFs are git-ignored. A `corpus/fetch.py` script downloads them again. The Word-exported files are rebuilt from `corpus/wordsrc/`.

## 5. Design

```
PDF ─► preflight ─► extract spans ─► group into blocks ─► classify ─► RTL-source repair ─► tagged Blocks + PdfSession
                                                                                                 │
                                       Engine (unchanged: protect, glossary, batch, validate, cache)
                                                                                                 ▼
PDF' ◄─ save (subset fonts) ◄─ restore links ◄─ insert with overflow ladder ◄─ erase original spans ◄─ translated Blocks
```

The Document Model gains **no PDF internals**. As in the DOCX reader, the reader returns `(Document, PdfSession)`. The session maps block id → page number, box, span rectangles, style, alignment and links. `Block` gains nothing: kinds already cover heading, paragraph, list item, table cell, caption, header, footer and footnote.

### 5.1 Preflight
- An encrypted PDF without a password: exit 2 with a message.
- A page is treated as **scanned** when it has fewer than 20 extractable letters **and** one image covers more than 50% of it.
  - All pages scanned: exit 2, "This PDF is scanned (no text layer); scanned PDFs are not supported."
  - Some pages scanned: translate the rest and list the scanned pages in the QA report.
- Glyphs that can't be mapped to Unicode (U+FFFD, or a run of private-use characters) mark their block **FAILED, "unreadable source text"**. Such a block is never sent to the LLM.

### 5.2 Grouping into blocks
1. Read spans with `page.get_text("dict")`, expanding ligatures (ﬁ → fi).
2. Start from PyMuPDF's blocks. **Split** a block where:
   - line spacing jumps to more than 1.5× the block's median;
   - font size changes by more than 15%;
   - a line starts with a list marker;
   - a table cell border separates lines.
3. **Don't merge** across columns or pages. A paragraph that continues into the next column or page becomes two blocks. The engine's neighbour context (3 blocks) keeps the meaning, and the QA report doesn't flag it. *(Builder's call. Splitting one translation back across two boxes is unreliable; BabelDOC has the same limitation.)*
4. Join lines with a space. Remove a line-end hyphen when the next line starts with a lowercase letter ("termi-" + "nology" → "terminology").
5. **Kept, not translated** (reported in the QA report under a count, not as failures):
   - text rotated away from horizontal;
   - text inside an image's rectangle;
   - text in a block with no letters, as in M1.
6. Inline formatting tags use the M1 format (`<gN>…</gN>`). A group is a run of spans that share bold, italic, colour, superscript and link target. Protected text and the glossary go through the existing `protect` and `glossary` modules.
7. **List items:** the marker ("•", "1.", "a)") is kept out of the translated text. It stays in place in the original drawing, and only the text after it is erased and rewritten.

### 5.3 Classification (geometry only)
- **Header or footer:** a block in the top or bottom 8% of the page whose text, with digits removed, repeats on at least half the pages.
- **Heading:** font size at least 1.2× the page's body size, or a short bold line (fewer than 12 words) followed by body text.
- **Caption:** starts with Figure, Fig., Table or Chart and sits next to an image or table.
- **Footnote:** at least 20% smaller than the body text, in the bottom 25% of the page, below a short horizontal rule or starting with a superscript number.
- **Table cell:** inside a `find_tables()` cell.
- Everything else is a **paragraph**.

### 5.4 RTL source repair (only when the block's script is Arabic)
- Rebuild each line from its characters and their positions instead of trusting the extracted string:
  - order characters right to left by x position;
  - insert a word break only where the gap between characters is wider than a threshold relative to the font size (this fixes Nastaliq's spurious spaces);
  - put lam-alef in the right order.
- Apply the Unicode bidi algorithm in reverse only where the PDF stores visual order (detected per line).
- The thresholds are tuned against the UDHR ground truth, with a test for 2% character error rate or less (exit criterion 5).
- If a block's text still fails a sanity check (most "words" are one letter), it is marked FAILED, "unreadable source text", not translated.

### 5.5 Writer
1. **Erase:** add a redaction for each **span rectangle** of each TRANSLATED block, not the whole block box, so neighbouring text is safe. Apply once per page with `images=PDF_REDACT_IMAGE_NONE`, `graphics=PDF_REDACT_LINE_ART_NONE` and `text=PDF_REDACT_TEXT_REMOVE`. FAILED, SKIPPED and kept blocks are never erased.
2. **Insert** with `page.insert_htmlbox(box, html, css=…, archive=bundled fonts)`. The HTML is built from the target's tags (`<b>`, `<i>`, `<span style="color:…">`, `<sup>`). The CSS carries the font family, the dominant original size, the colour, the alignment (left, centre, right or justified, measured from line extents) and the original line spacing.
3. **Overflow ladder.** Stop at the first step that fits.

   | Step | Action | QA entry |
   |---|---|---|
   | 1 | Original size | none |
   | 2 | Shrink, down to 75% (`scale_low=0.75`) | `shrunk`, with scale |
   | 3 | Tighten line spacing to 1.0, retry down to 75% | `tightened` |
   | 4 | Grow the box downward into free space, up to the next text block, image, drawing or the bottom margin. Retry steps 1–3 | `grown` |
   | 5 | Shrink below 75% until it fits (`scale_low=0`) | `forced`, with scale, listed as a **warning** |

   Text is never cut off. A block at step 5 below 50% scale is also listed as "needs review".
4. **Links:** `insert_htmlbox` does not create link annotations. Each original link whose rectangle overlapped the block is re-added over the new text box: URI and internal links.
5. **Save:** keep the page count, sizes and rotation. Call `subset_fonts()` and save with `garbage=3, deflate=True`.
6. Page rotation of 90, 180 and 270 is handled with the page's derotation matrix and the `rotate` argument.

### 5.6 QA additions
- New entries:
  - overflow events (block id, page, ladder step, scale);
  - scanned pages;
  - kept text counts (rotated, inside images);
  - unreadable-source blocks;
  - page count before and after.
- The existing untranslated-text check applies unchanged.

### 5.7 CLI
- Replace the current "PDF support arrives in milestone M2" exit with the PDF path.
- `--to` must be an LTR language. An RTL target with PDF input exits 2: "PDF output in Urdu/Arabic arrives in M3."
- Output name, QA file and exit codes are the same as for DOCX.

### 5.8 Evaluation tooling (`tools/`, not shipped)
- `tools/corpus_run.py` translates the corpus and writes side-by-side page images (original | ours | BabelDOC) plus a scores sheet for the owner.
- `tools/extract_cer.py` computes exit criterion 5.
- **BabelDOC** is installed only in a separate `.venv-babeldoc` and called through Gemini's OpenAI-compatible endpoint with the same model. It is a benchmark and never a dependency.

## 6. Constraints carried over from M1
- No document text in logs.
- Commit and push after every task.
- No AI attribution in commits.
- The owner approves each task before the next one starts.
- TDD where it is practical. Rendering checks use generated PDFs built in tests with PyMuPDF, so no corpus file is needed in CI.

## 7. Left to the builder
- Exact thresholds (spacing ratios, header band, scanned-page rule), tuned on the corpus. Every change is checked against all corpus files, not just one.
- Batch sizes, and whether pages are processed in parallel.
- How free space is found for ladder step 4.

## 8. Risks

| Risk | Mitigation |
|---|---|
| Redaction removes neighbouring glyphs whose boxes overlap a span | Redact span rectangles shrunk by 1pt vertically. Test with tightly set lines. Compare the text of untouched blocks before and after. |
| RTL extraction stays above 2% on some fonts | Mark affected blocks FAILED rather than translate garbage. Widen the corpus in M3 with non-Word Urdu PDFs. |
| French grows past 75% shrink on dense forms (W-9) | Steps 4 and 5 of the ladder. QA reports these. The owner judges in scoring. |
| Bundled fonts lack glyphs for an LTR target such as Vietnamese or Polish | Noto Sans, Serif and Mono cover Latin Extended, Greek and Cyrillic. Anything else is a QA missing-glyph warning, as in the parent spec. |
