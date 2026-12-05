# Web app (first slice of M4): explanation page + working translator, local

Date: 2026-12-05. Status: for owner approval.
Parent spec: `2026-12-04-document-translator-design.md` (§7.7 Product and service, §9 M4).

## 1. Intent
The owner cannot top up Gemini credit right now and wants visible progress on the product side: **a proper website, running on the owner's machine, where they can read what the tool is and does (explanation and marketing), and use it to translate a document.** This comes before M3 (right-to-left PDF output), by owner decision.

It is the first slice of M4. M4's exit criterion ("a stranger can sign up, pay, translate and download without help") is **not** the goal of this slice.

## 2. Goals, non-goals, anti-goals
**Goals**
- A home page that explains the product and markets it:
  - what it does: the same document back in another language, layout kept;
  - the edge: Urdu and Arabic done properly;
  - how it works in three steps;
  - before/after examples;
  - who it is for: law firms, NGOs, students, businesses;
  - what it handles: headings, lists, tables, columns, headers and footers, links;
  - privacy (files deleted after 24 hours, no training on documents);
  - a short FAQ.
- A translate page where the owner uploads a .docx or .pdf, chooses languages and profile, optionally adds a glossary, watches progress, sees a preview of the first page (PDF), reads the QA summary, and downloads the result.
- Translations run in the background and survive a server restart.
- Uploaded and translated files are deleted 24 hours after the job ends.
- The whole flow works with no Gemini credit (demo mode), and real translation works as soon as a key with credit is present.

**Non-goals (this slice)**
- Payments, credits, invoices.
- Accounts and login.
- Putting it online (hosting, domains, HTTPS).
- The public API.
- PDF→Word output.
- Bilingual output.
- Right-to-left PDF output (M3).
- Urdu translation of the site's own text.

**Anti-goals**
- Marketing claims the tool does not back up:
  - no invented testimonials, customer logos, user counts or ratings;
  - figures only from measured results (`docs/verification/`).
- Showing text the tool did not produce as its output. The before/after examples are real output or a clearly marked placeholder.
- Document text in logs (project rule).
- Files kept past the retention window.

## 3. Constraints
- **Python ≥ 3.12.** The existing package is `doctranslate` in `src/`, and the translator is used as it is.
- **Fake provider.** `FakeProvider` only changes letter case, so demo output is the same document with its text in capitals. The page must say so.
- **No right-to-left PDF output.** A PDF into Urdu, Arabic, Persian, Pashto, Sindhi or Hebrew is refused today. The page offers these targets for .docx only, and says PDF output in these languages is coming.
- **Refusals.**
  - Scanned and encrypted PDFs are refused, with the reader's message.
  - A reply of 402, or one that refuses every block, ends the job with "nothing could be translated" (cli exit code 3). The page shows a plain message.
- **Licence.** PyMuPDF is AGPL. Local use is fine. The licence decision is due before the site goes online (parent spec §12.2).

## 4. Approaches
| Approach | Trade-off | Decision |
|---|---|---|
| **One FastAPI app**. Server-rendered pages (Jinja2), plain CSS and a little JavaScript. One background worker thread in the same process. Jobs in SQLite. Files on disk. | Calls the translator directly. One install, one command, nothing extra on Windows. Not built for many users at once. | **Chosen** (the owner handed over the how) |
| FastAPI + Next.js + Redis/RQ + PostgreSQL + S3 (parent spec's suggested stack) | The shape the public service needs. Adds Node, Redis and Postgres to a single local machine with no accounts. | Later, when it goes online. The job store sits behind a small interface so it can be swapped. |
| Streamlit / Gradio | Fastest to build. Looks like a developer tool, and cannot carry a marketing page. | Rejected |

## 5. Design

### 5.1 Running it
- Start it with `doctranslate serve [--host 127.0.0.1] [--port 8000] [--data ./web-data] [--demo]`.
- It binds to `127.0.0.1` by default.
- The web dependencies are an optional extra, installed with `pip install -e .[web]`: `fastapi`, `uvicorn`, `jinja2`, `python-multipart`.
- The provider is chosen at start-up:
  - `--demo`, or no `GEMINI_API_KEY`/`GOOGLE_API_KEY`: the fake provider, and every page shows a "Demo mode" banner explaining capitals-only output;
  - otherwise Gemini, with the CLI's model and thinking defaults.

### 5.2 Shared pipeline
- The translate steps in `cli._translate` move to `doctranslate.pipeline.translate_file(...)`, which returns a result object: output path, QA report, and an exit status of done or nothing-translated.
- It reports progress through the callback the engine already has, plus phase names: reading, translating, writing, checking.
- It raises the same usage errors as today.
- The CLI calls it, and its behaviour, messages and exit codes stay unchanged. The existing CLI tests are the guard.

### 5.3 Jobs
- **Job record** (SQLite, `jobs` table):
  - an id: a random 128-bit token, URL-safe, which is the only key to a job;
  - status: queued | running | done | failed;
  - phase;
  - progress done and total;
  - the source and target language, the profile and the original file name;
  - an error message for the user;
  - a QA summary as JSON;
  - created, started and finished times.
- **Files** live in `<data>/jobs/<id>/`: `input.<ext>`, optional `glossary.csv`, `output.<ext>`, `qa.json` and `preview.png`.
- **Worker.** One worker thread takes queued jobs in order and runs one at a time.
- **Restarts.** On start-up, jobs left `running` go back to `queued` and run again from the start; the translation cache makes the re-run cheap.
- **Cleanup.** A cleanup pass runs at start-up and then every 10 minutes:
  - it deletes the folder and record of any job that finished more than `retention_hours` ago (default 24);
  - it removes orphan folders.
- **Store interface.** The store sits behind a small `JobStore` interface: create, get, claim_next, update, list_expired and delete. Redis or Postgres can replace it later.

### 5.4 Pages
- **`/`, the home page.** Its sections, in order:
  1. Hero: one line on what it does and a "Translate a document" button.
  2. Right-to-left done properly: the edge.
  3. How it works: upload, choose languages, download the same layout.
  4. Before/after.
  5. What it keeps.
  6. Who it's for: law firms, NGOs, students, businesses. Each comes with the profile it uses, for example the legal profile keeps defined terms consistent.
  7. Privacy.
  8. FAQ: formats, languages, scanned PDFs (not supported), file size, how long it takes, what "demo mode" means.
  9. Footer.
- **`/translate`, the tool.**
  - Drag and drop or choose a file (.docx or .pdf, at most 50 MB).
  - From and To lists from `languages.py`. Right-to-left targets are disabled for PDF, with a note.
  - A profile list (general, legal, ngo, academic), each with one line of explanation.
  - An optional glossary CSV, with a link to its format.
  - A Translate button.
  - Submitting goes to the job page.
- **`/jobs/<id>`, the job page.**
  - It polls `/api/jobs/<id>` every second.
  - While working it shows the phase, a progress bar and "block N of M".
  - When done it shows the download button, the preview of the first page (PDF only; for Word, a note that there is no preview), the QA summary (translated, skipped, failed, needs-review, warnings, in plain words) and when the files will be deleted, plus a "Delete now" button.
  - When failed it shows a plain message and a link back.
- **`/privacy`.** A short page on retention and logs. It states only what is true of this build.
  - **Training.** Google's terms say paid Gemini API traffic is not used for training, but free-tier traffic may be. So the page says documents are not used for training *when the service runs on a paid Gemini key*. The owner must use a paid key before telling customers so.
- **Profile copy** describes what each profile asks the translator to do, for example that the legal profile asks for every defined term to be translated the same way each time. It does not claim a guaranteed result.

### 5.5 API (used by the pages; JSON)
- `POST /api/jobs` takes a multipart form with `file`, `source`, `target`, `profile` and an optional `glossary`.
  - It answers 201 with `{id}`, or 400 with `{error}`.
  - It validates the extension and the leading bytes: `PK` for docx, `%PDF` for pdf.
  - It rejects files over 50 MB, an unknown language or profile, a right-to-left target for a PDF, and a source equal to the target.
- `GET /api/jobs/<id>` returns the status, phase, progress, error, QA summary, expiry time and download name. An unknown id gets 404.
- `GET /api/jobs/<id>/download` returns the translated file as `<original stem>.<target>.<ext>`.
- `GET /api/jobs/<id>/preview.png` returns page 1 of the output PDF, rendered at 100 dpi.
- `DELETE /api/jobs/<id>` removes the job and its files now.

### 5.6 Examples on the home page
- `tools/make_showcase.py` translates chosen corpus pages with the real translator and writes before/after images to `src/doctranslate/web/static/showcase/` with a small `showcase.json`.
- The home page shows whatever is there.
- With no showcase files, the section shows the original page and the label "Translated example appears here after the first real run". It never shows a fake result.
- Corpus files are public documents (UN, UDHR, IRS, NIST), so showing them is fine; `corpus/README.md` lists their sources.

### 5.7 Look
- Clean and professional, in the house style of a document tool:
  - light background, one accent colour, real document images;
  - one sans font for the interface, with Noto Naskh/Nastaliq for the Urdu/Arabic samples;
  - no stock illustrations.
- It is responsive down to phone width.
- The builder uses the frontend design skill for the home page.

## 6. Tests
- pytest with FastAPI's TestClient, the fake provider and a temporary data folder:
  - upload, then status, then download, for a .docx and a .pdf;
  - validation errors: wrong type, wrong leading bytes, too large, right-to-left target for a PDF, same language;
  - unknown job, 404;
  - a "nothing translated" job ends `failed` with the plain message;
  - a job left running at start-up re-runs;
  - expired jobs are deleted along with their files;
  - "Delete now";
  - the pages render, with the demo banner shown in demo mode;
  - no document text in log output.
- The CLI tests stay green after the pipeline move.
- Manual check: start the server, translate a corpus PDF and a .docx in a browser, look at the pages at desktop and phone widths.

## 7. Builder's calls (marked)
- Polling instead of WebSockets, because it is simpler and fine for one user.
- Running one job at a time, because there is one local user and Gemini's limits are per key.
- A 50 MB upload limit and no page limit, since it is local.
- Data in `./web-data`, which goes into `.gitignore`.
- Site text in English.
