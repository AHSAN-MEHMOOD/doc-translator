# doctranslate

Layout-preserving document translator for Word (`.docx`) and text-based PDF files. It keeps headings, lists, tables, captions, headers and footers, and handles right-to-left languages such as Urdu and Arabic. The project's goals and design are in [docs/superpowers/specs/2026-12-04-document-translator-design.md](docs/superpowers/specs/2026-12-04-document-translator-design.md).

## Setup

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e .[dev]     # Windows; on macOS/Linux use .venv/bin/python
.venv/Scripts/python -m pytest
```

Put your Gemini API key in a `.env` file in the folder you run the command from. Copy `.env.example`, then fill in `GEMINI_API_KEY=...`. The `.env` file is never committed. Keys are created in [Google AI Studio](https://aistudio.google.com/apikey).

## Translate a Word document

```bash
.venv/Scripts/doctranslate translate contract.docx --source en --target ur --profile legal
# writes contract.ur.docx and contract.ur.docx.qa.json next to the input
```

| Option | Meaning |
|---|---|
| `-o OUTPUT` | Output path. Default: `<input>.<target>.docx` |
| `--source`, `--target` | Language codes: `en ur ar fa ps sd he fr de es tr zh hi` |
| `--profile` | `general` (default), `legal`, `ngo`, `academic` |
| `--glossary terms.csv` | CSV with header `source,target`. An empty target means "never translate this term". |
| `--model` | Gemini model. Default: `gemini-3.8-flash` |
| `--provider fake` | Offline fake translator, for testing without an API key |
| `--cache PATH` | Translation memory. Default: `~/.cache/doctranslate/tm.sqlite`. Re-running a document costs nothing. |

What is translated: body text, headings, lists, tables (nested too), headers, footers, footnotes, endnotes, comments, text boxes, content controls and the display text of hyperlink and cross-reference fields. Formatting, links, bookmarks, comment anchors, equations, tabs, images and fields are kept in place. Other field text (for example a table of contents) is kept as is and listed in the QA file; Word rebuilds a table of contents from the translated headings when you update fields. For Urdu, Arabic and other right-to-left targets, paragraphs, tables and pages are switched to right-to-left; going the other way switches them back.

**The QA file** (`*.qa.json`) lists:
- the counts: translated, skipped (nothing to translate) and failed;
- the tokens used;
- issues per paragraph:
  - `failed`: the original text was kept;
  - `unchanged`: the translation is identical to the source;
  - `no_target_script`: for example, no Urdu letters in an Urdu translation;
  - `empty_translation`: the translation lost all its text (should not happen; the engine rejects these);
  - `glossary_term_missing`: a glossary term's required translation does not appear;
  - `untranslated_text`: text inside a field or content control that was kept in the source language;
- warnings, such as tracked changes being present.

Exit codes: `0` done, `2` usage error (bad language, missing file, PDF input, no API key), `3` nothing could be translated (for example the API refused every request; see the QA file), `1` unexpected error.

Gemini requests are retried with backoff on rate limits (429) and server errors, and time out after 3 minutes.

PDF input arrives in milestone M2.

## Licences of what we ship

- **PyMuPDF** (the PDF engine) is AGPL-3.0 or Artifex commercial. It is fine for development and internal testing. Before customers pay (milestone M4), either buy the Artifex commercial licence or release the service's source under AGPL. `pymupdf_layout` and `pymupdf4llm` must never be used: they are PolyForm Noncommercial, which rules out commercial use even under AGPL.
- **Noto Sans, Noto Serif and Noto Sans Mono** in `src/doctranslate/fonts/` are under the SIL Open Font License (`OFL.txt`). Bundling and embedding them in output PDFs is allowed.
