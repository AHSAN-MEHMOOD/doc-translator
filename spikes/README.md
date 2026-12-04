# M0 spikes (throwaway)

These scripts answer the open questions of milestone M0 (see the spec, §9). Nothing in `src/` imports them. PyMuPDF (AGPL or Artifex commercial) has been a runtime dependency of `doctranslate` since M2, so the normal install is enough:

```bash
.venv/Scripts/python -m pip install -e .[dev]
```

## 1. RTL rendering in PDF: `rtl_pdf_render.py`

**Fonts** (SIL Open Font License, not committed). Download into `spikes/fonts/`:

```bash
B=https://github.com/notofonts/notofonts.github.io/raw/main/fonts
for f in NotoNastaliqUrdu NotoNaskhArabic NotoSans; do
  curl -sSfL -o spikes/fonts/$f-Regular.ttf "$B/$f/hinted/ttf/$f-Regular.ttf"
done
```

**Run:**

```bash
.venv/Scripts/python spikes/rtl_pdf_render.py --fonts-dir spikes/fonts --out spikes/output/rtl_render.pdf --png
```

**What a native reader checks** in `spikes/output/rtl_render.pdf`:
- letters are joined correctly, with no isolated or broken forms;
- words are in the correct right-to-left order;
- English names, numbers and URLs sit in the right place inside the Urdu sentence;
- Nastaliq versus Naskh: which is preferred, and whether text at the 81% shrink in case 7 is still readable.

### Results (2026-12-04, PyMuPDF `insert_htmlbox`, Noto fonts)

| # | Case | Result |
|---|---|---|
| 1 | Urdu, Nastaliq | Letters shaped and joined correctly, right-aligned. **Lines collide vertically** at the default line height. |
| 2 | Urdu, Naskh | Clean. Shaped, right-aligned, no collisions. |
| 3 | Arabic, Naskh | Clean. |
| 4 | Mixed Urdu + "Acme Ltd", "2026", URL, "45%" | Correct order (bidi works). Latin falls back to MuPDF's built-in Noto Serif. |
| 5 | `<ul dir="rtl">` | Text right-aligned but **bullets drawn on the left**. |
| 6 | `<table dir="rtl">` | Cell text fine, but **columns not mirrored** (first column stays on the left). |
| 7 | Nastaliq in a box 50% smaller | Auto-shrank to scale 0.81 and fit. Lines still collide. |
| 8 | Nastaliq with `line-height: 2.2` | **Fixes the collisions.** Reads cleanly. Uses about 2× the height of Naskh. |
| 9 | List with CSS `direction: rtl` | Bullets still on the left. No fix. |
| 10 | Paragraphs with our own "•" bullet | Bullet appears on the right, but `text-align: right` was ignored here. Needs a look in M3. |
| 11 | Table with CSS `direction: rtl` | Columns still not mirrored. No fix. |

**Conclusions for M2 and M3:**
1. **Shaping and bidi work.** PyMuPDF `insert_htmlbox` is good enough for RTL text placed in a box.
2. **Nastaliq needs `line-height` of about 2.2.** It takes roughly twice the vertical space of Naskh, so PDF text overflows more often. That makes Naskh the safer default for PDF, and Nastaliq a user option that relies on the shrink-to-fit steps. The final call depends on the native reader's review.
3. **MuPDF does not mirror list markers or table columns.** Our PDF writer must place bullets and mirror table columns itself, using the original page geometry. This matches the spec's design, where each block is written into its own box.
4. Name a Latin font explicitly for mixed text, so the output doesn't depend on MuPDF's fallback.
5. Still to check: right alignment when a paragraph starts with a neutral character such as "•" (case 10).

**Owner review (2026-12-04):** the Urdu rendering looks good, with correct shaping and order. The choice between Nastaliq and Naskh for PDF is still open.

## 2. LLM cost per page: `llm_cost_probe.py`

Needs a Gemini API key, created in [Google AI Studio](https://aistudio.google.com/apikey). Paste it into `.env` in the repo root as `GEMINI_API_KEY=...`. That file is git-ignored; `.env.example` shows the format.

```bash
.venv/Scripts/python spikes/llm_cost_probe.py --target ur
.venv/Scripts/python spikes/llm_cost_probe.py --target ar
```

Built-in prices (USD per 1M tokens, checked 2026-12-04):
- `gemini-4-carbon`: $4 input / $20 output;
- `gemini-3.8-flash`: $0.75 input / $3.75 output (introductory price until 2026-12-31);
- `gemini-4-hydrogen`: price not found. Pass `--prices gemini-4-hydrogen=IN:OUT` from the [pricing page](https://ai.google.dev/gemini-api/docs/pricing), or read its token counts.

The script prints tokens and cost per page for each model, and saves each translation to `spikes/output/<model>-<target>.txt` for a native reader to compare.

### Results (2026-12-04, thinking level `low`, 3 sample pages of about 200 words each)

| Model | Time | Tokens per page (input / output / thinking) | Cost per sample page | Protected items kept |
|---|---|---|---|---|
| `gemini-3.8-flash`, en→ur | 13.9 s | 337 / 465 / 0 | **$0.0020** | All: name, URL, email, numbers |
| `gemini-3.8-flash`, en→ar | 8.3 s | 337 / 461 / 0 | **$0.0020** | All |
| `gemini-4-carbon`, en→ur | 27.8 s | 420 / 511 / 0 | $0.0119 | All |
| `gemini-4-hydrogen`, en→ur | 18.3 s | 421 / 513 / **956** | price unknown | All |

A real page holds about 500 words, roughly 2.5 times a sample page. So Flash costs about **$0.005 per real page, or $5 per 1,000 pages**, plus our prompt overhead. Hydrogen spends about twice its output in thinking tokens even at `low`.

**Decision (owner, 2026-12-04):** `gemini-3.8-flash` is the default model, changeable with `--model`. Translations are in `spikes/output/` for further native review.
