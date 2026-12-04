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

What is translated: body text, headings, lists, tables (nested too), headers, footers, footnotes, endnotes and text boxes. Formatting, links, tabs, images and fields are kept. For Urdu, Arabic and other right-to-left targets, paragraphs, tables and pages are switched to right-to-left; going the other way switches them back.

**The QA file** (`*.qa.json`) lists:
- the counts: translated, skipped (nothing to translate) and failed;
- the tokens used;
- issues per paragraph:
  - `failed`: the original text was kept;
  - `unchanged`: the translation is identical to the source;
  - `no_target_script`: for example, no Urdu letters in an Urdu translation;
- warnings, such as tracked changes being present.

Exit codes: `0` done, `2` usage error (bad language, missing file, PDF input, no API key), `1` unexpected error.

PDF input arrives in milestone M2.
