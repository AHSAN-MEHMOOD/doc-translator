# Test corpus

These are the documents we measure the translator on (spec §10). The PDFs are not committed. `corpus/pdf/` is git-ignored. To rebuild it, run `python corpus/fetch.py` for the files that can be downloaded. The Word-exported files are made from the sources in `corpus/wordsrc/` (see below); `fetch.py` lists any that are missing.

The corpus is for internal testing only. Customer documents never go in this folder.

## PDF corpus (M2 starter set, collected 2026-12-04)

| File | What it tests | Language | Source | Licence |
|---|---|---|---|---|
| `acl-bert-2col.pdf` | Academic two-column layout, equations, references, tables | en | https://aclanthology.org/N19-1423.pdf | CC BY 4.0 |
| `acl-babeldoc-2col.pdf` | Two-column paper with figures, hyphenation, ligatures | en | https://aclanthology.org/2026.acl-demo.25.pdf | CC BY 4.0 |
| `irs-w9-form.pdf` | Government form: dense tables, form fields, small print, two-column instructions | en | https://www.irs.gov/pub/irs-pdf/fw9.pdf | US government, public domain |
| `nist-csf2-report.pdf` | Report: headings, tables, footnotes, links | en | https://nvlpubs.nist.gov/nistpubs/CSWP/NIST.CSWP.29.pdf | US government, public domain |
| `unicef-pk-sitrep-2024-en.pdf` | NGO situation report: callouts, tables, coloured boxes | en | https://www.unicef.org/pakistan/media/6981/file/UNICEF%20Pakistan%20Humanitarian%20Situation%20Report%20No.%2004%20-%2001%20January%20to%2031%20December%202024.pdf.pdf | © UNICEF, internal testing only |
| `un-pakistan-report-en-landscape.pdf` | Landscape NGO report, designed layout, large file | en | https://pakistan.un.org/ur/download/47494/86386 (filed under `/ur/`, but the content is English) | © United Nations, internal testing only |
| `un-agenda2030-en.pdf` | UN resolution: numbered paragraphs, footnotes | en | https://documents.un.org/api/symbol/access?s=A/RES/70/1&l=en&t=pdf | © United Nations, internal testing only |
| `un-agenda2030-ar.pdf` | Same resolution in Arabic. **Hard case:** visual-order text and ligature glyphs (fixed by `pdf/rtl.py`). Its ToUnicode map is lossy: final ي extracts as a space and غ as ا, so some words stay damaged | ar | https://documents.un.org/api/symbol/access?s=A/RES/70/1&l=ar&t=pdf | © United Nations, internal testing only |
| `wiki-en-lahore.pdf` | Wikipedia print layout: infobox table, images, captions, many links | en | https://en.wikipedia.org/api/rest_v1/page/pdf/Lahore | CC BY-SA 4.0 |
| `commonpaper-mutual-nda-en.pdf` | Contract cover page with a form table (Word → PDF) | en | Word export of `template.docx` from npm `open-agreements@0.10.2` (Common Paper Mutual NDA v1.0) | CC BY 4.0 |
| `udhr-en-word.pdf` | Plain headings and articles (Word → PDF) | en | Word export of https://unpkg.com/udhr@6.0.0/declaration/eng.html | UN, freely reproducible |
| `udhr-ur-word.pdf` | **Urdu source** in Nastaliq (Urdu Typesetting). **Hard case:** the font draws letter dots as separate zero-width glyphs mapped to spaces, so the text layer loses dots (CER 10.9% after repair; reported as a QA warning) | ur | Word export of https://unpkg.com/udhr@6.0.0/declaration/urd.html | UN, freely reproducible |
| `udhr-ar-word.pdf` | **Arabic source** (Arial). **Hard case:** lam-alef extracted reversed | ar | Word export of https://unpkg.com/udhr@6.0.0/declaration/arb.html | UN, freely reproducible |
| `undp-ruleoflaw-ur-SCANNED.pdf` | **Negative case:** Urdu set as vector outlines (InPage-style; no images, no text layer except page numbers). Must be refused with a clear message, not "translated" | ur | https://www.undp.org/sites/g/files/zskgke326/files/migration/pk/DAP-Vol4-TheRuleofLaw-URDU_Part1.pdf | © UNDP Pakistan, internal testing only |

The UDHR HTML sources are the **ground truth** for measuring how accurately Urdu and Arabic text is extracted from the PDFs.

### Word-exported files

These were made on Windows with Microsoft Word: open the source, then *Export → PDF*. Before export, the UDHR HTML files had one CSS line added to set the font: Urdu Typesetting 16pt, Arial 13pt and Calibri 11pt respectively. Most customer PDFs in Urdu and Arabic are produced this way.

### Gaps (to fill as the corpus grows to 40–60 documents)
- A real signed contract PDF with numbered clauses and defined terms.
- A text-based Urdu PDF that was not made in Word, such as an InPage export or a government notice.
- Invoices and letters.
- French source documents.

OHCHR's own UDHR PDFs returned HTTP 403 to scripted downloads.

## Running the corpus

```
python corpus/fetch.py                                     # download missing PDFs
python tools/corpus_run.py --directions en:fr,ur:en,ar:en  # translate with Gemini (needs GEMINI_API_KEY)
python tools/corpus_run.py --provider fake                 # pipeline check without the API
python tools/corpus_run.py --only nist-csf2-report.pdf --pages 1-20   # the 20-page timing check
python tools/babeldoc_run.py                               # BabelDOC on the en→fr set (see its docstring)
python tools/corpus_run.py --images-only                   # redo the images once BabelDOC output exists
```

Output goes to `corpus/out/` (git-ignored):
- `<name>.<tgt>.pdf` and its QA file;
- `<name>.<tgt>/page-NNN.png`: original | ours | BabelDOC, side by side;
- `summary.csv`: one row per file and direction, with timing, tokens, block counts, overflow steps, and two empty columns for the owner's layout scores (1–5).
