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

Exit codes: `0` done, `2` usage error (bad language, missing file, unsupported file type, scanned or password-protected PDF, PDF with an Urdu or Arabic target, no API key), `3` nothing could be translated (for example the API refused every request; see the QA file), `1` unexpected error.

Gemini requests are retried with backoff on rate limits (429) and server errors, and time out after 3 minutes.

## Translate a PDF

Text-based PDFs can be translated into left-to-right languages (for example English → French, or Urdu → English):

```
doctranslate translate report.pdf --source en --target fr
# writes report.fr.pdf and report.fr.pdf.qa.json next to the input
```

The original text of each translated block is erased and the translation is set in the same place with bundled Noto fonts, keeping size, colour, bold/italic, alignment and links. Pictures, drawings, tables and page sizes stay as they are. When a translation is longer than the original, the writer, in order: shrinks it (down to 75%), tightens the line spacing, grows the box into free space below, and as a last resort shrinks further. Text is never cut off. Every block that needed this is listed under `pdf.overflow` in the QA file. Blocks shrunk below 50% are flagged `needs_review`.

Kept untranslated, and counted under `pdf.kept`: rotated text, and labels inside pictures (figures). Text whose characters cannot be read (a broken font mapping) is kept as it is and reported as `failed`.

Not supported yet:
- scanned PDFs (no text layer): refused with exit code 2;
- password-protected PDFs: refused with exit code 2;
- Urdu or Arabic **output** from a PDF: arrives in milestone M3 (use a `.docx` input, or an LTR target).

Urdu PDFs made in Word with the Nastaliq font "Urdu Typesetting" store letter dots separately, so some letters are read without their dots. The QA file warns when this happens.

## Run the website

A local website explains the tool and runs it: upload a file, choose the languages, watch the progress, check the result and download it.

```bash
.venv/Scripts/python -m pip install -e .[web]      # FastAPI, Uvicorn, Jinja2, python-multipart
.venv/Scripts/doctranslate serve                  # http://127.0.0.1:8000
```

| Option | Meaning |
|---|---|
| `--host`, `--port` | Default `127.0.0.1` and `8000`. It listens on this machine only unless you change the host. |
| `--data DIR` | Where jobs live. Default `./web-data`: a `jobs.sqlite` file and one folder per job (`jobs/<id>/`). |
| `--demo` | Use the offline fake translator. This is also the mode when no `GEMINI_API_KEY`/`GOOGLE_API_KEY` is set. |
| `--retention-hours N` | Hours after a job ends before its files and record are deleted. Default `24`. |
| `--model`, `--thinking` | Gemini settings, as for `translate`. |

- **Demo mode.** Every page shows a "Demo mode" notice. Files go through every step, but their text only changes form: Latin text is put in capitals, or letters are swapped into the target script. The layout is real; the wording is not a translation.
- **Jobs.** One job runs at a time, in the background. A job that was running when the server stopped runs again from the start when it restarts; the translation cache makes that cheap.
- **Retention.** A cleanup pass runs at start and every 10 minutes. It deletes jobs that ended more than the retention time ago, and folders with no job. "Delete the files now" on the job page deletes them at once.
- **Logs** record job ids, file types, language codes and counts, never document text or file names.
- **Home page examples.** `python tools/make_showcase.py` translates one page each of three public corpus PDFs with Gemini and writes before/after images to `src/doctranslate/web/static/showcase/`. Until it has run, the examples section shows the original pages and says the translation appears after the first real run. It refuses the fake translator unless `--allow-fake` is given, and then marks the examples "demo output".
- **Before it goes online:** settle the PyMuPDF licence (below), and run on a paid Gemini key: the privacy page says documents are not used for training only when the service runs on a paid key.

## Licences of what we ship

- **PyMuPDF** (the PDF engine) is AGPL-3.0 or Artifex commercial. It is fine for development and internal testing. Before customers pay (milestone M4), either buy the Artifex commercial licence or release the service's source under AGPL. `pymupdf_layout` and `pymupdf4llm` must never be used: they are PolyForm Noncommercial, which rules out commercial use even under AGPL.
- **Noto Sans, Noto Serif and Noto Sans Mono** in `src/doctranslate/fonts/` are under the SIL Open Font License (`OFL.txt`). Bundling and embedding them in output PDFs is allowed.
