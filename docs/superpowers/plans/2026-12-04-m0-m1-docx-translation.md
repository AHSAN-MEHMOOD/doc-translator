# M0 Spikes + M1 Word→Word Translation: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A command-line tool that translates a `.docx` file into another language. The output keeps the input's structure and formatting and gets correct RTL/LTR direction. Two throwaway spikes are included that answer M0's open questions: how Urdu and Arabic render in a PDF, and what the LLM costs per page.

**Architecture:**
- A format-neutral **Document Model** of blocks whose text carries inline tags.
- A **DOCX reader** that turns paragraphs into blocks while remembering each one's XML location.
- A **translation engine** that batches, masks protected text, calls the LLM provider, validates the response, retries and caches.
- A **DOCX writer** that rebuilds runs from the translated tagged text and then applies the target direction.
- A **QA report** written next to the output.
- The PDF path (M2/M3) will plug into the same Document Model and engine later.

**Tech Stack:** Python 3.12 in a project venv (`.venv`), python-docx, lxml, google-genai SDK (Gemini), sqlite3 (stdlib), tomllib (stdlib), pytest. The spikes only use PyMuPDF.

**Spec:** `docs/superpowers/specs/2026-12-04-document-translator-design.md`

## Global Constraints

- **Python version:** 3.12. The package is named `doctranslate`, in a `src/` layout.
- **No silent loss.** Every block ends as `TRANSLATED`, `SKIPPED` (nothing translatable) or `FAILED`. A failed block keeps its original text and appears in the QA report. Translation never deletes text.
- **Protected text** (URLs, emails, glossary do-not-translate terms) never reaches the LLM in plain form and comes back unchanged.
- **Inline tag formats:**
  - formatting group: `<gN>…</gN>`
  - atom (non-text item): `<xN/>`
  - protected token: `⟦PN⟧`
  - escape `&`, `<` and `>` in text as `&amp;`, `&lt;` and `&gt;`
- **LLM provider:** Google Gemini, using the `google-genai` SDK.
  - Default model: `gemini-4-hydrogen`, which Google recommends for new projects. It can be changed with `--model`. The M0 cost probe compares `gemini-4-hydrogen`, `gemini-4-carbon` and `gemini-3.8-flash`.
  - Default thinking level: `low`.
  - Calls go through `client.models.generate_content` with `GenerateContentConfig(system_instruction=..., response_mime_type="application/json", response_json_schema=OUTPUT_SCHEMA, max_output_tokens=16000, thinking_config=...)`.
  - Credentials come from the `GEMINI_API_KEY` env var.
  - Check `finish_reason` before reading text. Only `STOP` is accepted.
  - Before writing `GeminiProvider`, confirm in the installed SDK that `types.ThinkingConfig` has a `thinking_level` field. If it lacks one, fall back to `thinking_budget`.
- **No document text in logs.** Log ids and counts only.
- **Engine defaults:** batch size 30 blocks, max retries 2, 4 worker threads, 3 context blocks.
- **PyMuPDF (AGPL)** is only for `spikes/` and is not a dependency of the `doctranslate` package in this plan.
- **Git:**
  - Commit at the end of every task and push to `origin main` (`https://github.com/AHSAN-MEHMOOD/doc-translator.git`).
  - **No AI or Claude attribution lines in commit messages.**
  - After each task, stop and get the owner's approval before starting the next one.

## Review Focus

1. **Word splits runs inside a word.** Spell-check and editing history do this. Runs with the same formatting must merge, so the LLM never sees a tag in the middle of a word. Test: `test_reader_merges_runs_with_same_formatting` (Task 6).
2. **Paragraphs with no letters** (empty, whitespace, "1.", "—", page numbers) are never sent to the LLM. They stay unchanged and are marked SKIPPED. Test: `test_engine_skips_blocks_without_letters` (Task 5).
3. **The LLM drops a tag, adds an id or omits an item.** We retry, then fall back to the original text with a QA entry. The tool never crashes and never empties a paragraph. Test: `test_engine_retries_then_marks_failed_keeping_source` (Task 5).
4. **Text outside the main body:** headers, footers, nested tables, text boxes and footnotes must all be translated. Test: `test_reader_finds_text_in_headers_footnotes_nested_tables_textboxes` (Task 6).
5. **Hyperlinks and mixed English inside Urdu.** Hyperlink targets survive, and runs that contain Urdu or Arabic letters get `w:rtl` while the paragraph gets `w:bidi`. Tests: `test_writer_preserves_hyperlink_target` (Task 7), `test_rtl_target_sets_bidi_and_run_rtl` (Task 8).

---

## File Structure

```
pyproject.toml                      package, deps, pytest config
.gitignore
README.md                           setup + CLI usage
spikes/rtl_pdf_render.py            M0 throwaway: render Urdu/Arabic into PDF with PyMuPDF
spikes/llm_cost_probe.py            M0 throwaway: measure tokens/cost per page for en→ur, en→ar
spikes/README.md                    how to run spikes, what to check
src/doctranslate/__init__.py
src/doctranslate/languages.py       Language table, direction, Word complex-script font
src/doctranslate/model.py           Document, Block, BlockKind, BlockStatus
src/doctranslate/inline.py          tagged-text parse/serialize/escape + tag validation
src/doctranslate/protect.py         mask/unmask protected spans
src/doctranslate/glossary.py        CSV glossary loading
src/doctranslate/profiles.py        load translation profiles
src/doctranslate/profiles/*.toml    general, legal, ngo, academic
src/doctranslate/translate/prompt.py      system prompt + user payload
src/doctranslate/translate/providers.py   Provider protocol, BatchRequest/BatchResult, FakeProvider
src/doctranslate/translate/gemini_provider.py
src/doctranslate/translate/cache.py       sqlite translation memory
src/doctranslate/translate/engine.py      TranslationEngine
src/doctranslate/docx/reader.py     read_docx → (Document, DocxSession)
src/doctranslate/docx/writer.py     write_docx
src/doctranslate/docx/direction.py  bidi/rtl/alignment/table/section direction
src/doctranslate/qa.py              QAReport
src/doctranslate/cli.py             `doctranslate translate ...`
tests/...                           mirrors src; tests build .docx files in code (no binary fixtures)
tests/helpers/docx_factory.py       builders for test documents
```

---

### Task 1: Project scaffold, languages, Document Model, tagged-text codec

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `README.md`, `src/doctranslate/__init__.py`, `src/doctranslate/languages.py`, `src/doctranslate/model.py`, `src/doctranslate/inline.py`
- Test: `tests/test_languages.py`, `tests/test_inline.py`

**Interfaces:**
- Produces:
  - `languages.Language(frozen dataclass)`:
    - fields: `code: str`, `name: str`, `rtl: bool`, `docx_cs_font: str | None`, `docx_lang: str`
    - `get_language(code: str) -> Language`, which raises `UnknownLanguageError(ValueError)`.
  - `RTL_CHAR_RE: re.Pattern`, which matches Hebrew/Arabic-script code points (U+0590–U+08FF, U+FB1D–U+FDFF, U+FE70–U+FEFF).
  - `model.BlockKind(StrEnum)` = HEADING, PARAGRAPH, LIST_ITEM, TABLE_CELL, CAPTION, HEADER, FOOTER, FOOTNOTE, TEXTBOX.
  - `model.BlockStatus(StrEnum)` = PENDING, TRANSLATED, SKIPPED, FAILED.
  - `model.Block(dataclass)`:
    - `id: str`, `kind: BlockKind`, `source: str` (tagged text);
    - `target: str | None = None`, `status: BlockStatus = PENDING`, `level: int | None = None`, `error: str | None = None`.
  - `model.Document(dataclass)`: `format: Literal["docx","pdf"]`, `source_lang: str`, `target_lang: str`, `blocks: list[Block]`.
  - `inline.Text(frozen dataclass)`: `text: str`, `group: int | None`.
  - `inline.Atom(frozen dataclass)`: `id: int`.
  - `inline.serialize(chunks: list[Text | Atom]) -> str`.
  - `inline.parse(tagged: str) -> list[Text | Atom]`, which raises `TagError(ValueError)`.
  - `inline.check_tags(source: str, target: str) -> list[str]`, which returns error messages; an empty list means OK.
  - `inline.plain_text(tagged: str) -> str`.

- [ ] **Step 1: Scaffold**

  `pyproject.toml`:
  - setuptools, `src` layout;
  - dependencies `python-docx>=1.1`, `lxml>=5`, `google-genai>=3.0`;
  - extras `dev = ["pytest>=8"]` and `spike = ["pymupdf>=1.24"]`;
  - console script `doctranslate = "doctranslate.cli:main"`;
  - `[tool.pytest.ini_options] testpaths=["tests"]`.

  `.gitignore`: Python defaults plus `*.sqlite`, `out/`, `.env` and `spikes/output/`.

  `README.md`: one paragraph that links to the spec, plus an install line `pip install -e .[dev]`.

  Create the venv with `python -m venv .venv`, then run `.venv/Scripts/python -m pip install -e .[dev]`. Expected: installs without errors. All later commands use `.venv/Scripts/python -m pytest`.

- [ ] **Step 2: Write failing tests**

```python
# tests/test_languages.py
def test_urdu_is_rtl_with_cs_font():
    ur = get_language("ur")
    assert ur.rtl and ur.docx_cs_font and ur.docx_lang == "ur-PK"
def test_english_is_ltr():
    assert get_language("en").rtl is False
def test_unknown_language_raises():
    with pytest.raises(UnknownLanguageError): get_language("xx")
def test_rtl_char_re_detects_urdu_not_latin():
    assert RTL_CHAR_RE.search("یہ") and not RTL_CHAR_RE.search("abc 123")

# tests/test_inline.py
def test_roundtrip_with_groups_atoms_and_escaping():
    chunks = [Text("a < b & ", None), Text("bold", 1), Atom(2), Text(" end", None)]
    s = serialize(chunks)
    assert s == "a &lt; b &amp; <g1>bold</g1><x2/> end"
    assert parse(s) == chunks
def test_parse_rejects_nested_or_unbalanced():
    for bad in ["<g1><g2>x</g2></g1>", "<g1>x", "x</g1>", "<q>x</q>"]:
        with pytest.raises(TagError): parse(bad)
def test_check_tags_accepts_reordered_and_split_groups():
    assert check_tags("<g1>a</g1> b <x2/>", "b <x2/> <g1>a</g1> <g1>c</g1>") == []
def test_check_tags_reports_missing_unknown_and_duplicate_atoms():
    errs = check_tags("<g1>a</g1><x2/>", "<g3>a</g3><x2/><x2/>")
    assert any("g1" in e for e in errs) and any("g3" in e for e in errs) and any("x2" in e for e in errs)
def test_plain_text_strips_tags_and_unescapes():
    assert plain_text("a &lt; <g1>b</g1><x1/>") == "a < b"
```

- [ ] **Step 3: Run the tests to make sure they fail.** Run `pytest tests/test_languages.py tests/test_inline.py -v`. Expected: FAIL on ImportError.

- [ ] **Step 4: Implement `languages.py`, `model.py` and `inline.py`**

  Language table:

  | Code | Language | RTL | `docx_cs_font` |
  |---|---|---|---|
  | `en` | English | no | None |
  | `ur` | Urdu | yes | `"Noto Nastaliq Urdu"` |
  | `ar` | Arabic | yes | `"Noto Naskh Arabic"` |
  | `fa` | Persian | yes | `"Noto Naskh Arabic"` |
  | `ps` | Pashto | yes | `"Noto Naskh Arabic"` |
  | `sd` | Sindhi | yes | `"Noto Naskh Arabic"` |
  | `he` | Hebrew | yes | `"Noto Sans Hebrew"` |
  | `fr` | French | no | None |
  | `de` | German | no | None |
  | `es` | Spanish | no | None |
  | `tr` | Turkish | no | None |
  | `zh` | Chinese | no | None |
  | `hi` | Hindi | no | None |

  `docx_lang` is a BCP-47 tag such as `ur-PK`, `ar-SA` or `en-US`.

  `inline.parse`: a single regex tokenizer for `<g\d+>`, `</g\d+>`, `<x\d+/>` and text. Anything else that starts with `<` is a `TagError`.

  `check_tags` rules:
  - every group id in the source appears at least once in the target;
  - the target has no group or atom ids that the source lacks;
  - each atom appears exactly once;
  - the target parses.

- [ ] **Step 5: Run the tests to make sure they pass.** Run `pytest -v`. Expected: all PASS.

- [ ] **Step 6: Commit and push**

```bash
git add -A && git commit -m "feat: scaffold package, languages, document model, inline tag codec" && git push -u origin main
```

---

### Task 2: M0 spikes (throwaway; no tests)

**Files:**
- Create: `spikes/README.md`, `spikes/rtl_pdf_render.py`, `spikes/llm_cost_probe.py`

**Interfaces:** none. Nothing in `src/` imports `spikes/`.

- [ ] **Step 1: Write `spikes/rtl_pdf_render.py`**

  Usage: `python spikes/rtl_pdf_render.py --fonts-dir <dir> --out spikes/output/rtl_render.pdf`.

  The script loads `NotoNastaliqUrdu-Regular.ttf`, `NotoNaskhArabic-Regular.ttf` and `NotoSans-Regular.ttf` from `--fonts-dir`, via `pymupdf.Archive` plus CSS `@font-face`. It writes one A4 page per case with `page.insert_htmlbox(rect, html, css=..., archive=...)`, inside a fixed 400×120pt box with its border drawn. Cases:
  1. Urdu paragraph in Nastaliq.
  2. Urdu paragraph in Naskh.
  3. Arabic paragraph.
  4. Urdu with an embedded English name, a number "2026" and a URL.
  5. A right-aligned bulleted list in Urdu.
  6. A 3×3 table with `dir="rtl"`.
  7. The same Urdu paragraph forced to fit a box 50% smaller, to see how `insert_htmlbox`'s scale-down behaves.

  It prints the return value of `insert_htmlbox` (spare height and scale) for each case.

  `spikes/README.md` says where to download the fonts (Google Fonts / notofonts GitHub) and lists what a native reader checks: joined letters, correct order, mixed text order, bullets on the right, legibility at the shrink scale.

- [ ] **Step 2: Run it.** Run `pip install -e .[spike]`, then the script. Expected: the PDF is written with 7 pages, and the console prints a scale value for each case. Open the PDF and take screenshots for the owner.

- [ ] **Step 3: Write `spikes/llm_cost_probe.py`**

  Usage: `python spikes/llm_cost_probe.py --target ur|ar --pages 3`.

  Usage: `python spikes/llm_cost_probe.py --target ur|ar --pages 3 --models gemini-4-hydrogen,gemini-4-carbon,gemini-3.8-flash`.

  The script uses a built-in sample of English text of about 500 words a page across 3 pages: a legal clause, an NGO paragraph and a table-like list. It calls `client.models.generate_content` with the parameters in Global Constraints. For each model it prints input, output and thinking tokens per page from `response.usage_metadata`, plus the cost per page. The per-million-token prices come from a `--prices` argument so they are never hard-coded. It saves each model's translation to `spikes/output/<model>-<target>.txt` for a native reader to compare.

  `spikes/README.md` covers credentials: set `GEMINI_API_KEY`, which you create in Google AI Studio.

- [ ] **Step 4: Run it if credentials are available.** Expected: the script prints a per-page cost. If credentials are unavailable, it prints "no credentials" and exits with code 0. Record the numbers in `spikes/README.md` under "Results" when run.

- [ ] **Step 5: Commit and push**

```bash
git add spikes && git commit -m "spike: M0 RTL PDF rendering and LLM cost probes" && git push
```

---

### Task 3: Protection, glossary, profiles, prompt

**Files:**
- Create: `src/doctranslate/protect.py`, `src/doctranslate/glossary.py`, `src/doctranslate/profiles.py`, `src/doctranslate/profiles/{general,legal,ngo,academic}.toml`, `src/doctranslate/translate/__init__.py`, `src/doctranslate/translate/prompt.py`
- Test: `tests/test_protect.py`, `tests/test_glossary_profiles.py`, `tests/test_prompt.py`

**Interfaces:**
- Consumes: `inline.parse/serialize/Text`, `languages.Language`.
- Produces:
  - Protection:
    - `protect.Masked(dataclass)`: `text: str`, `tokens: dict[str, str]`.
    - `protect.mask(tagged: str, dnt_terms: list[str]) -> Masked`. It replaces URLs, emails and the dnt terms (case-sensitive, whole word) in **text chunks only** with `⟦P0⟧`, `⟦P1⟧` and so on.
    - `protect.unmask(text: str, tokens: dict[str, str]) -> str`.
    - `protect.missing_tokens(text: str, tokens: dict[str, str]) -> list[str]`.
  - Glossary:
    - `glossary.GlossaryEntry(frozen)`: `source: str`, `target: str | None`. A `None` target means do-not-translate.
    - `glossary.Glossary`: `entries`, `dnt_terms() -> list[str]`, `for_text(text: str) -> list[GlossaryEntry]` (case-insensitive substring match), `fingerprint() -> str` (sha256).
    - `glossary.load_glossary(path: Path) -> Glossary`: a UTF-8 CSV with header `source,target`.
  - Profiles:
    - `profiles.Profile(frozen)`: `name: str`, `instructions: str`.
    - `profiles.load_profile(name: str) -> Profile`, which raises `UnknownProfileError(ValueError)`.
  - Prompt:
    - `prompt.build_system_prompt(profile: Profile, src: Language, tgt: Language) -> str`.
    - `prompt.build_user_payload(items: list[tuple[str, str]], context: list[str], glossary: list[GlossaryEntry]) -> str`. It returns JSON text: `{"context": [...], "glossary": [{"source","target"}], "items": [{"id","text"}]}`.

- [ ] **Step 1: Write failing tests**

```python
def test_mask_url_email_and_dnt_only_outside_tags():
    m = mask("Visit <g1>https://x.org</g1> or a@b.com, Acme Ltd agrees.", ["Acme Ltd"])
    assert "https://x.org" not in m.text and "a@b.com" not in m.text and "Acme Ltd" not in m.text
    assert "<g1>" in m.text and len(m.tokens) == 3
    assert unmask(m.text, m.tokens) == "Visit <g1>https://x.org</g1> or a@b.com, Acme Ltd agrees."
def test_missing_tokens_detects_dropped_token():
    m = mask("see https://x.org", [])
    assert missing_tokens("دیکھیں", m.tokens) == ["⟦P0⟧"]
def test_glossary_csv_dnt_and_lookup(tmp_path):
    p = tmp_path / "g.csv"; p.write_text("source,target\nLicensor,لائسنس دہندہ\nAcme,\n", encoding="utf-8")
    g = load_glossary(p)
    assert g.dnt_terms() == ["Acme"] and [e.source for e in g.for_text("the licensor shall")] == ["Licensor"]
def test_all_four_profiles_load():
    for n in ["general", "legal", "ngo", "academic"]: assert load_profile(n).instructions
def test_system_prompt_names_languages_and_tag_rules():
    s = build_system_prompt(load_profile("legal"), get_language("en"), get_language("ur"))
    assert "English" in s and "Urdu" in s and "<g" in s and "⟦P" in s
def test_user_payload_is_json_with_items():
    d = json.loads(build_user_payload([("b1", "Hello")], ["prev"], []))
    assert d["items"] == [{"id": "b1", "text": "Hello"}] and d["context"] == ["prev"]
```

- [ ] **Step 2: Run the tests to make sure they fail.** Run `pytest tests/test_protect.py tests/test_glossary_profiles.py tests/test_prompt.py -v`. Expected: FAIL.

- [ ] **Step 3: Implement**

  Profile TOML: `name = "..."` plus `instructions = """..."""`, with the style rules from spec §8.

  The system prompt has these fixed rules:
  1. Translate each item from {src.name} to {tgt.name}. Return every id exactly once.
  2. Keep every `<gN>…</gN>` and `<xN/>` tag. You may move tags to fit the target word order. Never invent, drop or nest tags.
  3. Copy every `⟦PN⟧` token unchanged.
  4. Keep `&lt;`, `&gt;` and `&amp;` escaped.
  5. Use glossary targets exactly.
  6. Context entries are for reference only. Do not translate them.
  7. Output only the JSON object.

  After the rules comes the profile's instructions.

- [ ] **Step 4: Run the tests to make sure they pass.** Expected: PASS.

- [ ] **Step 5: Commit and push**: `feat: protection masking, glossary, profiles, prompt builder`.

---

### Task 4: Providers (protocol, fake, Gemini)

**Files:**
- Create: `src/doctranslate/translate/providers.py`, `src/doctranslate/translate/gemini_provider.py`
- Test: `tests/test_providers.py`

**Interfaces:**
- Produces:
  - `providers.BatchRequest(dataclass)`: `system: str`, `user: str`, `ids: list[str]`.
  - `providers.BatchResult(dataclass)`: `translations: dict[str, str]`, `input_tokens: int = 0`, `output_tokens: int = 0`.
  - `providers.ProviderError(RuntimeError)`.
  - `providers.Provider(Protocol)`: `name: str`, `model: str`, `translate_batch(req: BatchRequest) -> BatchResult`.
  - `providers.FakeProvider(target: Language, fail_ids: set[str] = frozenset(), drop_tags_ids: set[str] = frozenset(), error_first_call: bool = False)`:
    - It records `calls: list[BatchRequest]`.
    - When `error_first_call` is set, it raises `ProviderError` on the first call only.
    - It parses `req.user` JSON.
    - For each item, it maps a–z/A–Z text outside tags and tokens to the target script if `target.rtl`. Use the fixed mapping `"abcdefghijklmnopqrstuvwxyz"` → `"ابپتٹثجچحخدڈذرڑزژسشصضطظعغف"`. Otherwise it uppercases.
    - It omits the ids in `fail_ids` and strips tags from the ids in `drop_tags_ids`.
    - `name="fake"`, `model="fake"`.
  - `gemini_provider.GeminiProvider(model: str = "gemini-4-hydrogen", thinking_level: str = "low", client=None)`. `name` is `"gemini"`.
  - `gemini_provider.OUTPUT_SCHEMA`: `{"type":"object","properties":{"translations":{"type":"array","items":{"type":"object","properties":{"id":{"type":"string"},"text":{"type":"string"}},"required":["id","text"],"additionalProperties":False}}},"required":["translations"],"additionalProperties":False}`.

- [ ] **Step 1: Write failing tests**

```python
def test_fake_provider_rtl_maps_letters_and_keeps_tags():
    req = BatchRequest("sys", json.dumps({"context": [], "glossary": [], "items": [{"id": "b1", "text": "hi <g1>you</g1> ⟦P0⟧"}]}), ["b1"])
    out = FakeProvider(get_language("ur")).translate_batch(req).translations["b1"]
    assert "<g1>" in out and "</g1>" in out and "⟦P0⟧" in out and RTL_CHAR_RE.search(out) and "hi" not in out
def test_fake_provider_fail_ids_are_omitted(): ...  # translations lacks the id
def test_gemini_provider_sends_schema_system_and_parses():
    client = MagicMock()
    client.models.generate_content.return_value = SimpleNamespace(
        text='{"translations":[{"id":"b1","text":"سلام"}]}',
        candidates=[SimpleNamespace(finish_reason=types.FinishReason.STOP)],
        usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=5, thoughts_token_count=2))
    r = GeminiProvider(client=client).translate_batch(BatchRequest("sys", "{}", ["b1"]))
    kw = client.models.generate_content.call_args.kwargs
    assert kw["model"] == "gemini-4-hydrogen" and kw["contents"] == "{}"
    cfg = kw["config"]
    assert cfg.system_instruction == "sys" and cfg.response_mime_type == "application/json"
    assert cfg.response_json_schema == OUTPUT_SCHEMA
    assert r.translations == {"b1": "سلام"} and r.input_tokens == 10 and r.output_tokens == 7   # output includes thinking tokens
def test_gemini_provider_non_stop_finish_raises_provider_error(): ...   # finish_reason MAX_TOKENS / SAFETY → ProviderError
def test_gemini_provider_api_error_raises_provider_error_without_text(): ...  # client raises google.genai.errors.APIError → ProviderError whose message has no request text
```

- [ ] **Step 2: Run the tests to make sure they fail.** Expected: FAIL.

- [ ] **Step 3: Implement**

  `GeminiProvider.translate_batch` calls `client.models.generate_content(model=..., contents=req.user, config=types.GenerateContentConfig(...))` with the config fields in Global Constraints.

  The client defaults to `genai.Client()`, which reads `GEMINI_API_KEY`.

  Error handling:
  - Catch `google.genai.errors.APIError` and re-raise it as `ProviderError` with its status code only, never the request text.
  - A `finish_reason` other than `STOP` raises `ProviderError`.
  - Parse `response.text` with `json.loads`. Duplicate ids: keep the first.
  - Token counts: `input_tokens` is `prompt_token_count`. `output_tokens` is `candidates_token_count` plus `thoughts_token_count`, with None treated as 0.

- [ ] **Step 4: Run the tests to make sure they pass.** Expected: PASS.

- [ ] **Step 5: Commit and push**: `feat: provider protocol, fake provider, Gemini provider`.

---

### Task 5: Translation cache and engine

**Files:**
- Create: `src/doctranslate/translate/cache.py`, `src/doctranslate/translate/engine.py`
- Test: `tests/test_engine.py`

**Interfaces:**
- Consumes: Tasks 1, 3 and 4 as declared.
- Produces:
  - `cache.TranslationCache(path: Path | str)`, with `":memory:"` allowed:
    - `get(key: str) -> str | None`;
    - `put(key: str, value: str) -> None`;
    - `cache.make_key(model: str, src: str, tgt: str, profile: str, glossary_fp: str, text: str) -> str` (sha256 hex).
  - `engine.EngineConfig(dataclass)`: `batch_size=30`, `max_retries=2`, `workers=4`, `context_blocks=3`.
  - `engine.EngineStats(dataclass)`: `translated=0`, `skipped=0`, `failed=0`, `cached=0`, `input_tokens=0`, `output_tokens=0`.
  - `engine.TranslationEngine(provider: Provider, profile: Profile, src: Language, tgt: Language, glossary: Glossary | None = None, cache: TranslationCache | None = None, config: EngineConfig = EngineConfig())`.
  - `engine.TranslationEngine.translate_document(doc: Document, progress: Callable[[int, int], None] | None = None) -> EngineStats`. It mutates the blocks' `target`, `status` and `error` in place.

- [ ] **Step 1: Write failing tests**, all with `FakeProvider`:

```python
def test_engine_translates_all_blocks_and_keeps_tags(): ...           # 3 blocks → all TRANSLATED, check_tags(source,target)==[]
def test_engine_skips_blocks_without_letters():                       # "", "  ", "1.", "—", "12" → SKIPPED, target == source, provider never sees them
def test_engine_retries_then_marks_failed_keeping_source():           # fail_ids={"b2"} → b2 FAILED, target == source, error set; stats.failed == 1; others TRANSLATED
def test_engine_rejects_dropped_tags_as_failed():                     # drop_tags_ids={"b1"} → FAILED with "g1" in error
def test_engine_restores_protected_tokens():                          # source with URL → target contains the exact URL, no ⟦P
def test_engine_dedups_identical_sources_and_uses_cache():            # two blocks same text → provider called with 1 item; second run with same cache → stats.cached == 2 and provider not called
def test_engine_batches_by_batch_size():                              # 65 blocks, batch_size=30 → provider called 3 times
def test_engine_provider_error_on_batch_retries_smaller_batches():    # provider raising ProviderError once → still all TRANSLATED
```

- [ ] **Step 2: Run the tests to make sure they fail.** Expected: FAIL.

- [ ] **Step 3: Implement `translate_document`**

  Algorithm:
  1. A block whose `plain_text` contains no `str.isalpha()` character is marked `SKIPPED` with `target = source`.
  2. Group the remaining blocks by source text, for dedup.
  3. Look up each unique source in the cache, keyed with `make_key`.
  4. Split the cache misses into batches of `batch_size`. For each item, mask it with `glossary.dnt_terms()`. The context is the plain text of the preceding `context_blocks` blocks in document order. The glossary entries are `for_text` of the batch's text.
  5. Run the batches on a `ThreadPoolExecutor(workers)`.
  6. For each returned id:
     - `unmask`, then validate: `missing_tokens` must be empty and `check_tags` must return `[]`.
     - Valid: store the result in the cache and assign it to all blocks with that source.
     - Invalid, missing, or the whole batch raised `ProviderError`: put it back in the retry pool.
  7. Retry rounds, up to `max_retries`: re-batch the pool with size `max(1, batch_size // 2**round)`.
  8. Anything still failing is marked `FAILED`, with `target = source` and `error` set to the last error.
  9. Add up the tokens. Call `progress(done, total)` after each batch.

- [ ] **Step 4: Run the tests to make sure they pass.** Expected: PASS.

- [ ] **Step 5: Commit and push**: `feat: translation engine with validation, retries, dedup and cache`.

---

### Task 6: DOCX reader

**Files:**
- Create: `src/doctranslate/docx/__init__.py`, `src/doctranslate/docx/reader.py`, `tests/helpers/__init__.py`, `tests/helpers/docx_factory.py`
- Test: `tests/test_docx_reader.py`

**Interfaces:**
- Consumes: `model`, `inline`.
- Produces:
  - `reader.RunGroup(dataclass)`: `rpr: lxml element | None`, `hyperlink: lxml element | None` (a childless copy of the `w:hyperlink` element with its attributes).
  - `reader.ParagraphHandle(dataclass)`:
    - `p` (the lxml `w:p` element);
    - `groups: dict[int, RunGroup]`, where group 0 is the base group and is left untagged;
    - `atoms: dict[int, lxml element]` (a full `w:r` copy holding the atom);
    - `content_nodes: list[lxml element]` (the original `w:r`, `w:hyperlink` and `w:fldSimple` children to replace).
  - `reader.DocxSession(dataclass)`: `docx` (a python-docx `Document`), `handles: dict[str, ParagraphHandle]`, `tables_touched: list[lxml element]`, `warnings: list[str]`.
  - `reader.read_docx(path: Path, source_lang: str, target_lang: str) -> tuple[Document, DocxSession]`.

- [ ] **Step 1: Write the test document builders in `tests/helpers/docx_factory.py`**

  Each builder uses python-docx and inserts raw XML with `parse_xml` where python-docx has no API. They return a `Path`:
  - `simple_doc(tmp)`: a heading, two paragraphs, one with **bold** mid-sentence, and a bulleted list (style "List Bullet").
  - `split_runs_doc(tmp)`: one paragraph whose word "important" is split over 3 runs with identical `rPr` but different `w:rsidR` attributes.
  - `rich_doc(tmp)`:
    - a header and a footer with text;
    - a 2×2 table containing a nested 1×2 table;
    - a paragraph with a hyperlink to `https://example.org`;
    - a paragraph with a footnote reference, plus a footnotes part with one footnote, inserted via a raw part;
    - a paragraph containing a DrawingML text box with the text "Box text";
    - a paragraph containing a tab inside a run;
    - a `PAGE` field.
  - `empty_paras_doc(tmp)`: paragraphs containing "", " ", "1." and "—".

- [ ] **Step 2: Write failing tests**

```python
def test_reader_extracts_heading_list_and_bold_group(tmp_path):
    doc, s = read_docx(simple_doc(tmp_path), "en", "ur")
    kinds = [b.kind for b in doc.blocks]
    assert BlockKind.HEADING in kinds and BlockKind.LIST_ITEM in kinds
    assert any("<g1>bold</g1>" in b.source for b in doc.blocks)
def test_reader_merges_runs_with_same_formatting(tmp_path):
    doc, _ = read_docx(split_runs_doc(tmp_path), "en", "ur")
    assert "important" in doc.blocks[0].source and "<g" not in doc.blocks[0].source
def test_reader_finds_text_in_headers_footnotes_nested_tables_textboxes(tmp_path):
    doc, _ = read_docx(rich_doc(tmp_path), "en", "ur")
    texts = " | ".join(plain_text(b.source) for b in doc.blocks)
    for t in ["Header text", "Footer text", "Nested cell", "Footnote text", "Box text"]: assert t in texts
    assert {BlockKind.HEADER, BlockKind.FOOTER, BlockKind.FOOTNOTE, BlockKind.TABLE_CELL, BlockKind.TEXTBOX} <= {b.kind for b in doc.blocks}
def test_reader_turns_tabs_fields_and_footnote_refs_into_atoms(tmp_path):
    doc, s = read_docx(rich_doc(tmp_path), "en", "ur")
    tab_block = next(b for b in doc.blocks if "Name:" in b.source)
    assert re.search(r"Name:<x\d+/>", tab_block.source)
    assert all("PAGE" not in b.source for b in doc.blocks)   # field instruction never translatable
def test_reader_hyperlink_becomes_group_with_hyperlink(tmp_path):
    doc, s = read_docx(rich_doc(tmp_path), "en", "ur")
    b = next(b for b in doc.blocks if "example" in plain_text(b.source) or "link" in b.source)
    h = s.handles[b.id]
    assert any(g.hyperlink is not None for g in h.groups.values())
def test_block_ids_are_unique_and_stable(tmp_path):               # read twice → same ids in same order
```

- [ ] **Step 3: Run the tests to make sure they fail.** Expected: FAIL.

- [ ] **Step 4: Implement `read_docx`**

  **Parts, in this order:**
  1. The main document.
  2. For each section, header and footer parts of types default, first and even. Visit each distinct part once; dedup by `part.partname`.
  3. The footnotes and endnotes parts, if present. Find them through `docx.part.package.iter_parts()` by partname `/word/footnotes.xml` and `/word/endnotes.xml`, and parse with `part._element` or `parse_xml(part.blob)`. If a part is a generic `Part`, keep the parsed element and write it back in Task 7 via `part._blob = etree.tostring(...)`.

  **Paragraphs:** for each part's root element, use `root.iter(qn("w:p"))` in document order, which covers tables, nested tables, `w:sdt` and `w:txbxContent`.
  - Skip paragraphs under `mc:Fallback`, and add a warning once.
  - In footnotes, skip separator footnotes (`w:type` of `separator` or `continuationSeparator`).

  **Block id:** `f"{part_tag}:{index}"`, where `part_tag` is `body`, `hdr{n}`, `ftr{n}`, `fn` or `en`.

  **Kind**, first match wins:
  1. In a header part → HEADER; in a footer part → FOOTER; in a footnote or endnote part → FOOTNOTE.
  2. Ancestor `w:txbxContent` → TEXTBOX.
  3. Ancestor `w:tc` → TABLE_CELL.
  4. Style id or name starting `Heading` or `Title` → HEADING, with `level` taken from the trailing digit.
  5. `w:numPr` in `pPr` or the style name containing "List" → LIST_ITEM.
  6. Style "Caption" → CAPTION.
  7. Anything else → PARAGRAPH.

  **Run walk:** iterate the `w:p` children:
  - `w:r` → its pieces;
  - `w:hyperlink` → its inner `w:r` pieces, carrying the hyperlink;
  - `w:smartTag`, `w:ins` → their inner runs, flattened;
  - `w:fldSimple` → one atom (the whole element).

  Everything else (`pPr`, bookmarks, `proofErr`, `w:del`, comments) is untouched and not a content node.

  **Pieces within a run:**
  - `w:t` → text;
  - `w:tab`, `w:br`, `w:cr`, `w:drawing`, `w:pict`, `w:sym`, `w:footnoteReference`, `w:endnoteReference`, `w:object`, `mc:AlternateContent` → an atom (a copy of the run with only `rPr` plus that child);
  - complex fields: from `fldChar begin` to `fldChar end`, every run is atoms, including the instrText and the result text.

  **Group signature:** `(canonical rPr bytes with w:rsid* attributes removed, hyperlink attrs tuple or None)`.
  - Consecutive text pieces with equal signatures merge.
  - The base group (id 0, untagged) is the signature with the most text characters.
  - Other signatures get ids 1, 2, … in order of first appearance.
  - Atom ids continue the same counter, so `<gN>` and `<xN/>` ids never collide.

  If a paragraph contains `w:ins` or `w:del`, add the warning "tracked changes present: output accepts insertions".

- [ ] **Step 5: Run the tests to make sure they pass.** Expected: PASS.

- [ ] **Step 6: Commit and push**: `feat: DOCX reader with run grouping, atoms and full-part coverage`.

---

### Task 7: DOCX writer

**Files:**
- Create: `src/doctranslate/docx/writer.py`
- Test: `tests/test_docx_writer.py`

**Interfaces:**
- Consumes: `read_docx`, `DocxSession`, `ParagraphHandle`, `inline.parse`, `Document`.
- Produces: `writer.write_docx(doc: Document, session: DocxSession, out_path: Path) -> None`. It rewrites only blocks with status `TRANSLATED` and saves the file. Direction is applied by Task 8, which `write_docx` calls just before saving.

- [ ] **Step 1: Write failing tests.** Each builds a document, reads it, sets the targets by hand (no engine), writes it and re-reads with python-docx:

```python
def test_writer_replaces_text_and_keeps_bold_group(tmp_path): ...          # target "X <g1>BOLD</g1> Y" → a run with b=True has text "BOLD"
def test_writer_keeps_untranslated_blocks_byte_identical(tmp_path): ...    # FAILED/SKIPPED paragraphs' XML unchanged (etree.tostring equality)
def test_writer_preserves_hyperlink_target(tmp_path): ...                  # rel target "https://example.org" still referenced by a w:hyperlink containing the new text
def test_writer_reinserts_atoms_in_new_order(tmp_path): ...                # tab atom moved before text → w:tab precedes the w:t in output
def test_writer_keeps_table_shape_and_header_footer(tmp_path): ...         # same row/col counts; header/footer paragraphs show new text
def test_writer_saves_footnote_part(tmp_path): ...                         # translated footnote text present when re-read from /word/footnotes.xml
```

- [ ] **Step 2: Run the tests to make sure they fail.** Expected: FAIL.

- [ ] **Step 3: Implement**

  For each TRANSLATED block's handle:
  1. Parse `block.target` into chunks.
  2. Build the new nodes. A text chunk becomes `w:r` with `deepcopy(groups[g].rpr)` and `w:t xml:space="preserve"` (text already unescaped by `parse`). An atom becomes `deepcopy(atoms[id])`. Consecutive nodes whose group has the same `hyperlink` are wrapped in `deepcopy(hyperlink)`.
  3. Insert the new nodes at the index of the first content node, then remove all `content_nodes`.

  Footnote and endnote generic parts: serialize back into the part blob before `docx.save(out_path)`.

- [ ] **Step 4: Run the tests to make sure they pass.** Expected: PASS.

- [ ] **Step 5: Commit and push**: `feat: DOCX writer rebuilding runs from tagged translations`.

---

### Task 8: Direction (RTL ↔ LTR) for DOCX

**Files:**
- Create: `src/doctranslate/docx/direction.py`
- Modify: `src/doctranslate/docx/writer.py` (call `apply_direction` before save)
- Test: `tests/test_docx_direction.py`

**Interfaces:**
- Consumes: `DocxSession`, `Document`, `Language`, `RTL_CHAR_RE`.
- Produces:
  - `direction.apply_direction(doc: Document, session: DocxSession, src: Language, tgt: Language) -> None`.
  - `direction.ALIGN_FLIP: dict[str, str]`.

- [ ] **Step 1: Verify Word's alignment encoding (checkable)**

  In Word, or LibreOffice Writer saving as .docx, make an RTL paragraph that is right-aligned and one that is left-aligned. Save, unzip, and read `w:jc` in `word/document.xml`. Record the observed values in a comment at the top of `direction.py`, and set `ALIGN_FLIP` so that a paragraph's **visual** alignment mirrors when its direction flips:
  - left text in an LTR source becomes right-aligned in an RTL target;
  - `center` and `both` stay unchanged.

  If neither Word nor LibreOffice is available, use: no `w:jc` or `left` → remove `w:jc`, because a bidi paragraph's default start is the right; `right` → `left`.

- [ ] **Step 2: Write failing tests**

```python
def test_rtl_target_sets_bidi_and_run_rtl(tmp_path):
    # en→ur, translated paragraph target "سلام <g1>Acme</g1> 2026"
    # → pPr has w:bidi; run with Urdu text has w:rtl and w:rFonts/@w:cs == "Noto Nastaliq Urdu" and w:lang/@w:bidi == "ur-PK";
    #   run containing only "Acme" has no w:rtl
def test_rtl_target_copies_bold_to_complex_script(tmp_path): ...       # run with w:b gets w:bCs; w:sz gets w:szCs with same val
def test_rtl_target_sets_table_bidivisual_and_section_bidi(tmp_path): ...
def test_alignment_flips_per_align_flip(tmp_path): ...                # explicit right in LTR source → mirrored value in RTL output; center unchanged
def test_ltr_target_from_rtl_source_removes_bidi(tmp_path): ...        # ur→en: w:bidi, w:rtl, bidiVisual removed from touched paragraphs/tables/sections
def test_untranslated_paragraphs_direction_untouched(tmp_path): ...    # FAILED block keeps original pPr
```

- [ ] **Step 3: Run the tests to make sure they fail.** Expected: FAIL.

- [ ] **Step 4: Implement**

  Touched paragraphs are those whose block is TRANSLATED.
  - **When `src.rtl != tgt.rtl`:**
    - Set or remove `w:bidi` in `pPr`, which is created if absent and kept in schema order using python-docx's `get_or_add_pPr` plus insertion.
    - Apply `ALIGN_FLIP` to `w:jc`.
    - Set or remove `w:bidiVisual` on every `w:tbl` ancestor of a touched paragraph.
    - Set or remove `w:bidi` on every `w:sectPr`.
  - **For every run in a touched paragraph when `tgt.rtl`:**
    - If the run's text matches `RTL_CHAR_RE`, set `w:rtl`.
    - Set `w:rFonts/@w:cs = tgt.docx_cs_font` and `w:lang/@w:bidi = tgt.docx_lang`.
    - Copy `w:b`→`w:bCs`, `w:i`→`w:iCs` and `w:sz`→`w:szCs` where present.
  - **When `not tgt.rtl`:** remove `w:rtl` and set `w:lang/@w:val = tgt.docx_lang`.

- [ ] **Step 5: Run the tests to make sure they pass.** Expected: PASS. Then call it from `write_docx` and re-run `pytest -v`. Expected: all PASS.

- [ ] **Step 6: Commit and push**: `feat: RTL/LTR direction handling for DOCX output`.

---

### Task 9: QA report, CLI, end-to-end

**Files:**
- Create: `src/doctranslate/qa.py`, `src/doctranslate/cli.py`
- Modify: `README.md` (usage section)
- Test: `tests/test_qa.py`, `tests/test_cli_e2e.py`

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `qa.QAReport(dataclass)`:
    - `total`, `translated`, `skipped`, `failed`, `cached`, `input_tokens`, `output_tokens`;
    - `issues: list[dict]`, each with keys `block_id`, `kind`, `type` and `detail`, where `type` is one of `failed`, `unchanged` or `no_target_script`;
    - `warnings: list[str]`;
    - `to_json() -> str`.
  - `qa.build_report(doc: Document, stats: EngineStats, tgt: Language, warnings: list[str]) -> QAReport`.
  - `cli.main(argv: list[str] | None = None) -> int`.

- [ ] **Step 1: Write failing tests**

```python
def test_qa_flags_failed_unchanged_and_missing_script():
    # blocks: FAILED; TRANSLATED with target==source (letters); TRANSLATED to ur with no RTL chars → three issues with those types
def test_cli_translates_docx_end_to_end_with_fake_provider(tmp_path):
    src = rich_doc(tmp_path); out = tmp_path / "out.docx"
    code = main(["translate", str(src), "-o", str(out), "--source", "en", "--target", "ur", "--provider", "fake", "--cache", ":memory:"])
    assert code == 0 and out.exists()
    report = json.loads((tmp_path / "out.docx.qa.json").read_text(encoding="utf-8"))
    assert report["failed"] == 0 and report["translated"] > 0
    d = docx.Document(out)
    assert len(d.tables) == 1 and len(d.tables[0].rows) == 2
    assert d.paragraphs[0]._p.pPr.find(qn("w:bidi")) is not None
def test_cli_rejects_pdf_with_clear_message(tmp_path, capsys):
    # input "x.pdf" → exit code 2, stderr contains "PDF support arrives in milestone M2"
def test_cli_unknown_language_exit_code_2(tmp_path, capsys): ...
```

- [ ] **Step 2: Run the tests to make sure they fail.** Expected: FAIL.

- [ ] **Step 3: Implement**

  The `doctranslate translate INPUT -o OUTPUT` command takes these options:
  - `--source` (required in M1);
  - `--target` (required);
  - `--profile` (default `general`);
  - `--glossary PATH`;
  - `--provider gemini|fake` (default `gemini`);
  - `--model` (default `gemini-4-hydrogen`);
  - `--thinking` (default `low`);
  - `--cache` (default `~/.cache/doctranslate/tm.sqlite`; the parent directory is created).

  Run flow: read → engine → write → QA, then write `OUTPUT + ".qa.json"`.

  Progress goes to stderr as `translated N/M blocks`.

  Exit codes:
  - 0 on success, including when some blocks failed; those are reported in the QA file and the summary line;
  - 2 for usage errors: PDF input, unknown language or profile, missing file;
  - 1 for unexpected errors, with the message only and no document text.

  README usage: setting up the venv, setting `GEMINI_API_KEY`, an example command block, and what the QA file contains.

- [ ] **Step 4: Run all tests.** Run `pytest -v`. Expected: all PASS.

- [ ] **Step 5: Manual smoke test with the real provider, if credentials are available.** Translate a real 2–3 page .docx from en to ur, then open it in Word or LibreOffice. Check:
  - Urdu right-aligned;
  - bullets on the right;
  - table columns mirrored;
  - bold and links kept;
  - header and footer translated.

  Note the results in the PR or commit message.

- [ ] **Step 6: Commit and push**: `feat: QA report and CLI; end-to-end DOCX translation`.

---

## Out of this plan (next plans)
- **M2:** the PDF parser (PyMuPDF plus a layout model) feeding the same `Document`, and the PDF writer for LTR targets.
- **M3:** RTL PDF output and the PDF→DOCX option.
- **M4:** web app, job queue, accounts and billing.
- **M5:** profile and glossary UI, bilingual output, API.
- Automatic source-language detection. M1 requires `--source`.
