# Layout-Preserving Document Translator — Project Objective & Design

**Date:** 2026-12-04
**Status:** Draft, awaiting owner approval
**Purpose of this document:** This is the reference for what we are building and why. Check every feature, shortcut and "nice idea" against it. If something is not covered here, it is out of scope until this document is updated.

---

## 1. The one-sentence objective

Build a commercial web service that takes a **Word (.docx) or text-based PDF** document, translates all of its text with a paid LLM, and returns the **same document in the target language** with its structure and layout preserved. That includes headings, bullets, numbered lists, tables, captions, headers and footers, columns and text boxes. Both directions are **first-class**, including full right-to-left (RTL) support for Urdu and Arabic.

## 2. Why we are building it

- **The product:** document translation that keeps the layout. Translating the text is easy now. The value is giving the customer a file they can use straight away, not one they spend hours re-formatting.
- **The edge:** RTL. Existing tools such as DeepL, Google, iLovePDF and BabelDOC are strongest on left-to-right languages and academic PDFs. Urdu, Arabic and other RTL output with correct shaping, mirroring and mixed-direction text is a weak spot in the market. That is where we compete.
- **The business model:** one engine sold to several customer groups. Law firms, NGOs, students and businesses differ mainly in translation style and a few features (glossary, protected text, bilingual output). We sell to all of them by adding **translation profiles** on top of one engine.

## 3. Success: what "done and good" means for v1

v1 is successful when all of the following hold on our **test corpus** (Section 10):

1. **No silent loss.** 100% of translatable text blocks are either translated or listed in the QA report. A missing paragraph that nobody is told about is a critical bug.
2. **Structure preserved.** Headings stay headings, list items stay list items with the same numbering or bullet style, and every table keeps the same rows, columns and merged cells.
3. **Layout fidelity.** Text stays on the same page within its original region. PDF output scores **4 out of 5 or higher** on average in human review on the corpus. Word output reflows naturally and needs no manual repair.
4. **RTL correctness.** Urdu and Arabic text is correctly shaped with joined letters, in the right direction, right-aligned, and with bullets and numbering on the right. Mixed text such as English names, numbers and URLs inside Urdu displays in the correct order. A native reader confirms this on every RTL test document.
5. **Usable speed.** A 20-page document is translated in under 3 minutes.
6. **Viable cost.** We measure LLM cost per page, and our price per page is at least 5× that cost.

## 4. Goals, non-goals, anti-goals

### Goals (v1)
- Input: `.docx` and **text-based** `.pdf` files where text can be selected.
- Output rules:
  - **Word in → Word out.**
  - **PDF in → PDF out** by default. **Word out** is available as an option.
- Preserve the following elements: paragraphs, headings, inline styling (bold, italic, underline, colour, links), bulleted and numbered lists, tables (including merged cells), image positions and their captions, headers and footers, footnotes, multi-column layout, text boxes, and page size and margins.
- Direction pairs: LTR→LTR, LTR→RTL, RTL→LTR and RTL→RTL.
- **Primary test languages:** English ↔ Urdu and English ↔ Arabic. Other LLM-supported languages work but get less testing.
- **Translation profiles:** General, Legal, NGO/Humanitarian, Academic. A profile is a system prompt plus default settings.
- **Glossary:** customer-supplied term pairs that are enforced throughout the document.
- **Protected text:** content that must never be translated, such as equations, code, URLs, emails, citation keys, numbers in references and customer-named terms.
- **QA report** with every document: untranslated blocks, overflow fixes applied, and any warnings.
- Web app: upload, pick languages and profile, optionally add a glossary, track progress, preview and download.
- Usage-based billing, such as credits per page.

### Non-goals (deliberately not in v1)
- Scanned or image-only PDFs, and OCR.
- Translating text that is part of an image, chart or diagram.
- PowerPoint, Excel, HTML and other formats. These can come later because the engine design allows them.
- An in-browser editor for fixing the translation. v1 offers download only, plus a bilingual output to review against.
- A human translator marketplace or certified translations.
- Real-time collaboration.

### Anti-goals (failures even if the output "looks fine")
- **Silently dropping, duplicating or garbling text.** Accuracy matters more than prettiness.
- **Translating protected content:** a defined term in a contract, a formula, a party name.
- **Reversing letters or breaking shaping in RTL**, so the output looks like Arabic but is unreadable.
- **Customer documents used to train a model, or kept longer than needed.** Confidentiality is a selling point, especially for law firms.
- **Fragile one-off hacks** for a single document that break others. Every fix is checked against the whole corpus.

## 5. Constraints and facts the design must respect

1. **A PDF has no structure.** It stores positioned glyphs and lines. Paragraphs, lists, tables and reading order must be **reconstructed** with heuristics plus a layout-detection model.
2. **Translated text changes length.** It can be 30% longer or shorter, and RTL scripts, especially Nastaliq Urdu, need more line height. Every block must have an **overflow strategy**.
3. **RTL is more than text direction.** It requires:
   - **Shaping:** joined letter forms, applied by HarfBuzz or an equivalent, never by reversing strings.
   - **The Unicode bidi algorithm** for mixed text.
   - **Fonts that cover the script.** Urdu uses letters beyond basic Arabic.
   - **Mirrored alignment, list markers and table column order.**
   - Optionally **mirroring the page layout**, such as swapping column order.
4. **Word RTL needs several flags:**
   - `w:bidi` on the paragraph, `w:rtl` on the run, and complex-script properties (`w:bCs`, `w:iCs`, `w:szCs`) so bold and size still apply.
   - **Table direction** (`w:bidiVisual`) set separately. Setting `font.rtl` alone does not work.
5. **Licensing is a hard business constraint.**
   - **PyMuPDF/MuPDF**, the best Python PDF engine, is **AGPL or a paid commercial licence** from Artifex. Running AGPL code in a closed SaaS requires releasing our source code. We need a commercial licence, or a different engine, before charging customers.
   - BabelDOC and PDFMathTranslate are open source and build on this stack. They are assumed to be AGPL, which still needs to be checked against their LICENSE files.
6. **LLM output is not trustworthy as structure.** The model may merge, split, skip or reorder segments, or drop formatting tags. Every response must be **validated** against what was sent, and retried or flagged on mismatch.
7. **Cost and rate limits.** Large documents mean many LLM calls. Batching, parallel calls within rate limits and caching of repeated strings such as headers and footers are required.

## 6. Approaches considered

### Output format strategy (decided with owner)
| Option | Trade-off | Decision |
|---|---|---|
| Everything converted to Word, then translated | Simplest, but complex PDFs convert imperfectly. pdf2docx struggles with merged and borderless tables. Customers expect a PDF back. | Rejected as the only path |
| Everything rebuilt as PDF | Highest fidelity, but Word users want an editable Word file back | Rejected |
| **Same format back; PDF→Word as an option** | Two writers to build, with each format matched to customer expectations | **Chosen** |

### PDF engine strategy (owner to confirm; recommendation marked)
| Option | What it is | Pros | Cons |
|---|---|---|---|
| **A. Our own pipeline on PyMuPDF + a layout model** *(recommended)* | Extract spans with font, size, colour and bounding box. Detect blocks with a layout model. Build our own document representation. Translate. Erase the original text with redaction. Re-insert translated text into each box with `insert_htmlbox`, which handles HTML/CSS, `dir="rtl"` and fit-to-box. | Full control over RTL, which is our edge. One representation shared with the Word path. The proven architecture, the same idea as BabelDOC's "intermediate representation". | The most engineering. Needs an Artifex commercial licence for SaaS. RTL rendering quality must be proven in the first spike. |
| B. Fork BabelDOC | Start from an existing open-source layout-preserving PDF translator | Fastest route to good LTR PDF results. Human evaluators rated its layout fidelity above DeepL's, though that figure comes from secondary coverage. | Assumed AGPL, so the code would have to be open-sourced. Built for academic, LTR documents. RTL would be bolted on. We would depend on someone else's architecture. |
| C. Commercial SDK (Apryse, Aspose, Nutrient) | Use a paid PDF SDK with translation and reflow features. Apryse added RTL reflow in Summer 2026. | Fast and supported | Expensive per server. The core of the product would belong to a vendor, leaving little edge. Margins suffer. |

**Recommendation: A.** Use BabelDOC (B) only as a **benchmark** in development, to compare our output against on the same test PDFs. Do not ship it. Settle the licence question in Milestone 0.

### Word engine strategy
Edit the `.docx` XML directly with `python-docx` and `lxml`, translating **at the paragraph level with inline-format placeholders**. Do not translate run by run, because one sentence split across runs would be translated in pieces. Word reflows text itself, so layout is preserved by construction. There is no real alternative worth building. LibreOffice round-tripping loses fidelity.

## 7. Architecture

```
Upload ──► Parser (DOCX | PDF) ──► Document Model ──► Translation Engine ──► Document Model' ──► Writer (DOCX | PDF) ──► QA check ──► Download
                                   (shared)          (LLM, profiles,       (translated)
                                                      glossary, cache)
```

### 7.1 Document Model (the core shared representation)
Every parser produces it and every writer consumes it. Neither the translation engine nor the writers ever see raw PDF or Word internals.

- `Document` contains pages (PDF) or sections (Word), the source and target language, and the direction.
- `Block` types:
  - `heading(level)`, `paragraph`, `list_item(level, marker, numbering)`
  - `table` → `row` → `cell` (with span)
  - `caption`, `header`, `footer`, `footnote`, `textbox`
  - `image` (position only, never translated)
  - `formula`/`code`, which are protected
- Each block has:
  - **Segments:** text with inline formatting written as placeholder tags, for example `This is <b1>important</b1> and <a2>a link</a2>`.
  - **Style:** font, size, colour, alignment, line spacing.
  - **Geometry**, for PDF only: page, bounding box and rotation.
  - **Protected spans**, **reading-order index** and a **source reference** for writing back.

### 7.2 PDF parser
1. Extract spans with PyMuPDF (`get_text("rawdict")`): text, font, size, colour, flags and bounding box.
2. Run **layout detection** to classify regions as title, text, list, table, figure, caption, header or footer.
   - Candidates: DocLayout-YOLO, Docling's models (permissive licence), PP-DocLayout.
   - Choose by license and accuracy on our corpus.
3. **Group** spans into lines, then paragraphs, then blocks, using the layout regions plus geometry (indent, spacing, font change).
4. **Determine reading order**, including for multiple columns and RTL source documents.
5. **Reconstruct tables:** cell grid and merged cells, from ruling lines plus the layout model's table region.
6. **Detect list markers** (•, -, 1., a), i.) and convert them to `list_item` blocks.
7. Mark protected spans: formulas (math fonts and symbol density), URLs, emails and glossary "do not translate" terms.

### 7.3 Translation engine
- **Unit of work:** one block's segments. Batch about 20–50 blocks per LLM call, with the neighbouring blocks included as read-only context.
- **Prompt** = profile system prompt + glossary + rules:
  - Keep every placeholder tag exactly.
  - Never touch protected spans, which are swapped for opaque tokens before sending.
  - Return JSON as `{id: translation}`.
- **Validation** on every response:
  - Each id is returned exactly once and no response is empty.
  - Every placeholder tag survives and stays balanced.
  - Every protected token survives, and glossary terms are used.
  - A failure triggers a retry with the error message, up to N times, and is then flagged in the QA report.
- **Cache / translation memory:** the same source string in the same language pair and profile returns the cached result. This catches repeated headers and footers for free.
- **Provider abstraction:** one interface with adapters, so we can switch or mix LLM vendors and models by language and cost.
- **Default provider: Google Gemini** (owner decision, 2026-12-04: strong multilingual translation). Model after the Milestone 0 test: `gemini-3.8-flash` (about $0.005 per page), changeable.
- **Confidentiality:** use only API tiers that do not train on our data, delete documents after a retention window (default 24h, configurable for paid tiers), and keep no document text in logs.

### 7.4 DOCX parser and writer
- Walk the body, tables (nested included), headers, footers, footnotes, endnotes, text boxes (`w:txbxContent`) and comments.
- Merge each paragraph's runs into one segment, with placeholder tags marking where formatting changes. After translation, split it back into runs that carry the original formatting.
- For an RTL target, set:
  - paragraph `w:bidi` and run `w:rtl`;
  - complex-script font (`w:rFonts/@w:cs`) and size and bold (`w:szCs`, `w:bCs`);
  - alignment swap (left↔right; justified stays);
  - table `w:bidiVisual`;
  - section `w:bidi` for page-level direction.
- The reverse applies for an RTL→LTR target.
- Leave fields, bookmarks and tables of contents structurally intact. Translate their text, and let Word update the field codes.
- **PDF→Word option:** we generate a new `.docx` from the translated Document Model (headings, lists, real Word tables, images placed inline in reading order, page size and margins). We do *not* use pdf2docx, because the Document Model already knows the structure better. Exact positioning is not promised for this option; editability is the goal.

### 7.5 PDF writer
1. **Remove the original text** in each translated block with redaction, keeping images and vector graphics: table borders, backgrounds, lines.
2. **Insert the translated text** into the block's box with `insert_htmlbox`, using CSS built from the block style (font, size, colour, alignment, `dir`).
3. **Embed fonts** that cover the target script:
   - Noto Sans and Noto Serif for Latin;
   - Noto Naskh Arabic for Arabic;
   - Noto Nastaliq Urdu or Noto Naskh for Urdu (owner preference, see Section 12).
   - Subset the fonts to keep file size down.
4. **Overflow ladder** for text that doesn't fit its box. Stop at the first step that works:
   1. Fit at the original size.
   2. Shrink the font, down to a minimum of 75% of the original.
   3. Tighten line spacing.
   4. Grow the box into empty space below or beside it, if the layout detection shows it is free.
   5. Place it at the minimum size and **flag it in the QA report**. Never truncate silently.
5. **RTL mirroring:**
   - Right-align, put list markers on the right, and reverse table column order.
   - Optionally mirror the whole page layout, including column order and image positions. This is off by default and a user setting.
6. Keep links (re-anchored to the new text positions), the page size and the page count.

### 7.6 QA check (runs automatically on every job)
- Compare source and target block counts. Every block is translated, protected or flagged.
- Detect untranslated text: the target text matches the source text, or the language detector says it is the source language.
- Report the overflow events and the level of the ladder that was used.
- For RTL: check for missing glyphs, meaning characters the embedded font does not cover.
- Produce a short report shown in the UI and included as a JSON file.

### 7.7 Product and service
- **Web app**, with a public API later:
  - Upload a file.
  - Choose the source language (auto-detect available), target language, profile, optional glossary (CSV) and output format.
  - Watch progress, preview the first page, then download.
- **Bilingual output** option: source and target side by side (Word table) or on alternating pages (PDF), for review and legal checks.
- **Background job queue:** translation takes minutes, and jobs must survive restarts and resume after a failure.
- **Accounts and billing:** credits per page, a free trial of a few pages, and invoices. Local payment options should be considered for the Pakistan market.

**Suggested stack (builder's call; can change):**
- Python with FastAPI for the API and engine;
- a Redis-backed worker queue (RQ or Celery);
- PostgreSQL;
- S3-compatible object storage with lifecycle deletion;
- a Next.js frontend.

## 8. Translation profiles (v1)

| Profile | Style rules | Defaults |
|---|---|---|
| General | Natural, fluent, keep the tone | — |
| Legal | Literal and precise, keep defined terms and clause numbering, no paraphrase, keep capitalised defined terms consistent | Glossary strongly encouraged; bilingual output suggested |
| NGO / Humanitarian | Plain, accessible language, culturally appropriate, short sentences | — |
| Academic | Formal register, keep citations, references, equations and code untouched | Reference-list blocks protected |

Profiles are **data**, not code: a prompt, protection rules and default options. Adding a new vertical must not require changes to the engine.

## 9. Milestones (order of work)

| # | Milestone | Exit criteria |
|---|---|---|
| **M0** | **Spikes and decisions** (throwaway) | (a) Urdu (Nastaliq and Naskh) and Arabic render correctly in a PDF with PyMuPDF `insert_htmlbox`, with shaping, bidi and mixed English checked by a native reader. (b) Licence decision: Artifex commercial quote or alternative engine. (c) LLM cost and quality per page for 2–3 providers on Urdu and Arabic. (d) Test corpus assembled. |
| M1 | Document Model + translation engine + **DOCX→DOCX** | Corpus Word files pass the success criteria in Section 3, including RTL. Usable from the command line. |
| M2 | **PDF→PDF, LTR targets** | Corpus PDFs into English (and one other LTR language) pass the criteria. Compared against BabelDOC output. |
| M3 | **PDF→PDF, RTL targets** + PDF→DOCX option | Corpus PDFs into Urdu and Arabic pass the criteria, confirmed by a native reader. |
| M4 | Web app, job queue, accounts, credits, retention/deletion | A stranger can sign up, pay, translate and download without help. |
| M5 | Profiles, glossary UI, bilingual output, API | First paying pilot customers onboarded. |

Word comes first because it is the quickest to ship and sell. It also tests the Document Model, translation engine and RTL logic before the hard PDF work.

## 10. Test corpus and how quality is measured

- **About 40–60 real documents** with permission or public licence, spread across:
  - contracts and legal documents (numbered clauses, defined terms);
  - NGO reports and brochures (multi-column layouts, callouts, captions, infographics);
  - academic papers (equations, references, two-column layout);
  - business documents (invoices, forms with tables, letters);
  - **source documents already in Urdu or Arabic**, to test the RTL→LTR direction.
- Each document is run through the pipeline for every direction it applies to.
- **Automated measurements:** coverage (Section 3, item 1), structure match (block, list and table counts), overflow events, missing glyphs, time and cost.
- **Human review:** a 1–5 score for layout fidelity and for translation quality. RTL documents are reviewed by a native reader.
- **Regression:** the corpus is re-run before every release, and a change that lowers any document's score must be justified.

## 11. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Nastaliq Urdu rendering in PDF is poor or needs much more line height | Our main RTL edge suffers | Spike in M0. Fall back to Naskh for PDF while keeping Nastaliq for Word, where Word handles the rendering. |
| PyMuPDF commercial licence is too expensive | Margins or architecture affected | Get a quote in M0. Alternatives: AGPL compliance by open-sourcing the engine, or other PDF libraries (pdf_oxide, pypdfium2 plus our own writer). |
| Layout detection fails on unusual designs | Wrong grouping, garbled output | QA flags. Fall back to geometry-only grouping. Grow the corpus from customer failures. |
| LLM breaks tags or skips segments | Lost formatting or text | Strict validation, retry, flag. Smaller batches on retry. |
| Pashto, Sindhi and other low-resource languages translate poorly | Unhappy NGO customers | Label these languages "beta". Test LLM providers per language in M0. |
| Competitors (DeepL, Google, iLovePDF) improve RTL | Our edge shrinks | Compete on depth: glossary, legal and NGO profiles, bilingual review, confidentiality, local pricing. |

## 12. Open decisions (owner)

1. **Urdu font style** for PDF output: Nastaliq (traditional, preferred by readers, harder to fit) or Naskh (easier, more compact). Default proposal: Nastaliq in Word, with the PDF choice decided after the M0 spike.
2. **Licence path:** pay Artifex, or open-source the engine under AGPL and sell the hosted service. Decide after getting the quote in M0.
3. **First customer group for pilots.** The engine serves all groups, but marketing and the first profile to polish should follow whoever you can reach first.

## 13. Left to the builder
- Choice of layout-detection model, subject to a commercial-friendly licence and accuracy on the corpus.
- Batch size, retry counts, cache store.
- Exact grouping heuristics and table-reconstruction algorithm.
- Frontend design and UX details, within the flows in Section 7.7.
- Infrastructure and hosting choices.

## 14. References (research, 2026-12-04)
- BabelDOC, layout-preserving PDF translation through an intermediate representation, ACL 2026 demo: https://aclanthology.org/2026.acl-demo.25/
- PDFMathTranslate (open source, academic PDFs): https://arxiv.org/abs/2507.03009
- PyMuPDF `insert_htmlbox`, which handles RTL and mixed styling better than older text-insertion methods: https://artifex.com/blog/mastering-pdf-text-with-pymupdfs-insert-htmlbox-what-you-need-to-know
- PyMuPDF/MuPDF licensing (AGPL or commercial): https://artifex.com/licensing
- Docling (MIT, layout and table models): https://arxiv.org/abs/2501.17887 · Docling layout models: https://arxiv.org/abs/2509.11720
- MinerU: https://arxiv.org/abs/2409.18839 · OmniDocBench (reading-order weaknesses on multi-column layouts): https://arxiv.org/abs/2412.07626
- Word RTL properties (`w:bidi`, `w:rtl`, `*Cs`; `font.rtl` alone is not enough): https://github.com/python-openxml/python-docx/issues/1502 · https://docs.unidoc.io/unioffice/guides/document/text/right-to-left/
- W3C Urdu Layout Requirements: https://www.w3.org/TR/2024/DNOTE-arab-ur-lreq-20240618/
- pdf2docx limitations (tables, normal reading direction only): https://github.com/ArtifexSoftware/pdf2docx
- Competitors marketing RTL: Foxit (https://www.foxit.com/pdf-editor/translate-document/to-arabic/), Otranslator (https://otranslator.com/en/intro/ar), Apryse RTL reflow (https://apryse.com/blog/xliff-rtl-language-support-pdf-translation), iLovePDF (https://www.ilovepdf.com/ar/blog/introducing-translate-pdf-ai-pdf-translation)
- DeepL PDF translation and limits: https://www.deepl.com/en/pro-service-specifications
