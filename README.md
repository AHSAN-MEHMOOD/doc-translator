# doctranslate

Layout-preserving document translator for Word (`.docx`) and text-based PDF files. It keeps headings, lists, tables, captions, headers and footers, and handles right-to-left languages such as Urdu and Arabic. The project's goals and design are in [docs/superpowers/specs/2026-12-04-document-translator-design.md](docs/superpowers/specs/2026-12-04-document-translator-design.md).

## Setup

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e .[dev]     # Windows; on macOS/Linux use .venv/bin/python
.venv/Scripts/python -m pytest
```
