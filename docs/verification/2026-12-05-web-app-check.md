# Web app check (2026-12-05)

The website (`doctranslate serve --demo`) was run on this machine and taken through the whole flow. Every job went through the real upload form's API (`POST /api/jobs`), the background worker and the job page. The pages were shot in headless Chrome at 1440 px.

Demo mode means the fake translator. The checks below test the flow, the layout and the error handling, **not translation quality**.

## The flow

| Check | Input | Result |
|---|---|---|
| Word into Urdu | `corpus/wordsrc/nda-template.docx`, en → ur, legal | **Done.** 42 of 42 paragraphs translated. The download is `nda-template.ur.docx`, served as a Word file starting with the `PK` zip header. The job page notes that Word files have no page picture. ![](../images/web-job-docx-done.jpg) |
| PDF into French | `corpus/pdf/udhr-en-word.pdf`, en → fr | **Done.** 92 of 92 blocks translated, 31 set a little smaller to fit. The first page is shown, and the download is `udhr-en-word.fr.pdf`. ![](../images/web-job-pdf-done.jpg) |
| PDF into Urdu | `udhr-en-word.pdf`, en → ur | **Refused at upload (400):** "PDF output in Urdu/Arabic arrives in M3; use a .docx input or an LTR target". In the form, right-to-left targets are disabled once a PDF is chosen, with a note. This is covered by `test_rtl_targets_are_marked_for_pdf`. It was not clicked by hand. |
| Scanned PDF | `corpus/pdf/undp-ruleoflaw-ur-SCANNED.pdf`, ur → en | **Failed with the reader's message:** "This PDF is scanned (no text layer); scanned PDFs are not supported." The page shows "Translate another file". ![](../images/web-job-scanned-failed.jpg) |
| Delete now | The Word job above | `DELETE` → 204. After it, `/api/jobs/<id>` and `/jobs/<id>` both give 404, and the job's folder is gone from `web-data/jobs/`. |
| Restart mid-job | `un-pakistan-report-en-landscape.pdf` (53 pages), en → fr | The server was stopped with the job `running` (phase: reading), then started again. It logged "1 interrupted job(s) queued again", ran the job from the start, and finished it 3 min 28 s later: 1,941 blocks translated, 0 failed. ![](../images/web-job-after-restart.jpg) |

The log lines for these jobs hold only the job id, file type, language codes and counts. No document text or file name appears in them.

## The pages

![home](../images/web-home-hero.jpg) ![translate](../images/web-translate.jpg)

- The home page was built with the design skill (`design-taste-frontend`) and passed its finish gate (`GATE: PASS`), with five waivers, each with its reason:
  - the final h1 sets in three lines;
  - the questions section is text by nature;
  - the heading check does not know reader groups or document titles;
  - two waivers for the marquee row of language names, a moment that loops by design.
- Its layout was checked at 1440×900, 1280×800, 1024×768, 820×1180, 768×1024 and 390×844, and walked at 320 px for overflow.
- **Figures on the page come only from measured results.** "NIST CSF 2.0 pages 1–20 in 57 s" is from [the M2 PDF check](2026-12-05-m2-pdf-check.md). The "263 / 15 / 0 blocks" in the steps are the same run's row. A test checks the time against this file.
- **The only translated pages shown are real tool output:** the Urdu agreement and report from M1 (`docs/images/m1-*-ur*.png`).

## What still needs Gemini credit

- **The home page's before/after examples.** `corpus/out/` holds untranslated copies from the out-of-credit run, so `tools/make_showcase.py` has not been run. The section shows the original pages and "Translated example appears here after the first real run". Run `python tools/make_showcase.py` once a key with credit is in `.env`.
- **A real translation through the website.** The Gemini path is the same `translate_file` the CLI uses (checked in M1/M2), but it has not been run through the web worker yet.

## Tests

`.venv/Scripts/python -m pytest -q`: 258 passed.
