"""M0 spike (throwaway): tokens and cost per page for Gemini models translating English -> Urdu/Arabic.

Usage:
    set GEMINI_API_KEY=...            (PowerShell: $env:GEMINI_API_KEY="...")
    python spikes/llm_cost_probe.py --target ur --pages 3 \
        --models gemini-4-hydrogen,gemini-4-carbon,gemini-3.8-flash \
        --prices gemini-4-hydrogen=IN:OUT,gemini-4-carbon=4:20,gemini-3.8-flash=IN:OUT

Prices are USD per 1M tokens (input:output, output price applies to thinking tokens too); take them
from https://ai.google.dev/gemini-api/docs/pricing. Models without a price still report tokens.
Translations are saved to spikes/output/<model>-<target>.txt for a native reader to compare.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

PAGES = [
    # 1. legal clause
    "1. Definitions. In this Agreement, unless the context otherwise requires, \"Licensor\" means Acme "
    "Software Ltd, a company incorporated under the laws of Pakistan, and \"Licensee\" means the party "
    "identified in Schedule A. 2. Grant of Licence. Subject to the terms of this Agreement, the Licensor "
    "grants the Licensee a non-exclusive, non-transferable licence to use the Software solely for its "
    "internal business purposes during the Term. 3. Fees. The Licensee shall pay the fees set out in "
    "Schedule B within thirty (30) days of the date of each invoice. Late payments shall accrue interest "
    "at the rate of 1.5% per month. 4. Confidentiality. Each party shall keep confidential all information "
    "disclosed by the other party and shall not use such information except for the purposes of this "
    "Agreement. This obligation shall survive termination for a period of five (5) years. 5. Termination. "
    "Either party may terminate this Agreement by giving ninety (90) days' written notice. The Licensor may "
    "terminate immediately if the Licensee commits a material breach that is not remedied within fourteen "
    "(14) days of notice. 6. Governing Law. This Agreement shall be governed by the laws of Pakistan and the "
    "courts of Lahore shall have exclusive jurisdiction. 7. Limitation of Liability. Neither party shall be "
    "liable for any indirect or consequential loss, and the Licensor's total liability shall not exceed the "
    "fees paid in the twelve (12) months preceding the claim. 8. Entire Agreement. This Agreement "
    "constitutes the entire agreement between the parties and supersedes all prior understandings.",
    # 2. NGO paragraph
    "Clean water saves lives. In 2026, our community water programme reached 48,000 people across 62 "
    "villages in southern Punjab and Sindh. Families who once walked more than two hours each day to collect "
    "water now have a safe hand pump or filtration point within ten minutes of their homes. Children, "
    "especially girls, are spending more time in school, and clinics report a 35% fall in cases of "
    "diarrhoea among children under five. Our approach is simple: we work with village committees to choose "
    "the location of each water point, train local technicians to maintain it, and set up small savings "
    "groups so that repairs never depend on outside funding. Women make up at least half of every "
    "committee. Training sessions cover hygiene, safe storage of drinking water, and how to recognise early "
    "signs of dehydration. This year we also piloted solar-powered pumps in twelve villages where the water "
    "table has fallen sharply. Early results are encouraging: running costs dropped by 70% and the pumps "
    "kept working through the summer heatwave. Next year we aim to reach 80,000 more people. We cannot do "
    "this alone. Every donation of PKR 5,000 provides safe water for one family for a full year. Visit "
    "www.example.org/water to learn how you can help, or contact our team at info@example.org.",
    # 3. table-like list
    "Project Budget Summary (PKR). Item: Hand pumps — Quantity: 120 — Unit cost: 45,000 — Total: "
    "5,400,000. Item: Filtration units — Quantity: 40 — Unit cost: 180,000 — Total: 7,200,000. Item: "
    "Solar pumps — Quantity: 12 — Unit cost: 650,000 — Total: 7,800,000. Item: Technician training — "
    "Sessions: 30 — Cost per session: 25,000 — Total: 750,000. Item: Hygiene workshops — Sessions: 90 — "
    "Cost per session: 12,000 — Total: 1,080,000. Item: Monitoring and evaluation — Lump sum — Total: "
    "1,500,000. Item: Administration (7%) — Total: 1,672,650. Grand total: 25,402,650. Notes: Unit costs "
    "include transport and installation. Prices are estimates as of March 2026 and may change with "
    "inflation. The solar pump line depends on approval from the district water authority. Training "
    "sessions are held in Urdu, Sindhi and Saraiki. Workshop materials are printed locally. Monitoring "
    "visits take place every quarter and results are shared with donors in the annual report.",
]

SYSTEM = (
    "You are a professional translator. Translate each item from English to {lang}. Preserve numbers, "
    "URLs, emails and the names 'Acme Software Ltd'. Return JSON: {{\"translations\": [{{\"id\": ..., \"text\": ...}}]}}."
)
SCHEMA = {
    "type": "object",
    "properties": {
        "translations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "string"}, "text": {"type": "string"}},
                "required": ["id", "text"],
            },
        }
    },
    "required": ["translations"],
}
LANG_NAMES = {"ur": "Urdu", "ar": "Arabic"}


def load_dotenv(path: Path = Path(".env")) -> None:
    """Minimal .env reader: KEY=value lines; existing environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            value = value.strip().strip('"').strip("'")
            if value:
                os.environ.setdefault(key.strip(), value)


# USD per 1M tokens (input, output). Sources: Google pricing pages, checked 2026-12-04.
# gemini-3.8-flash is an introductory price valid through 2026-12-31. gemini-4-hydrogen: price not found.
DEFAULT_PRICES = "gemini-4-carbon=4:20,gemini-3.8-flash=0.75:3.75"


def parse_prices(spec: str) -> dict[str, tuple[float, float]]:
    out = {}
    for part in filter(None, spec.split(",")):
        model, _, io = part.partition("=")
        i, _, o = io.partition(":")
        out[model.strip()] = (float(i), float(o))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=sorted(LANG_NAMES), default="ur")
    ap.add_argument("--pages", type=int, default=3)
    ap.add_argument("--models", default="gemini-4-hydrogen,gemini-4-carbon,gemini-3.8-flash")
    ap.add_argument("--prices", default=DEFAULT_PRICES, help="model=IN:OUT,... in USD per 1M tokens")
    ap.add_argument("--thinking", default="low")
    args = ap.parse_args()

    load_dotenv()
    if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
        print("no credentials: put GEMINI_API_KEY=... in .env (create a key in Google AI Studio) and re-run")
        return 0

    from google import genai
    from google.genai import types

    client = genai.Client()
    prices = parse_prices(args.prices)
    pages = PAGES[: args.pages]
    items = [{"id": f"p{i + 1}", "text": t} for i, t in enumerate(pages)]
    words = sum(len(t.split()) for t in pages)
    out_dir = Path("spikes/output")
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"{len(pages)} pages, {words} English words, target={LANG_NAMES[args.target]}, thinking={args.thinking}\n")
    for model in filter(None, args.models.split(",")):
        t0 = time.time()
        try:
            resp = client.models.generate_content(
                model=model,
                contents=json.dumps({"items": items}, ensure_ascii=False),
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM.format(lang=LANG_NAMES[args.target]),
                    response_mime_type="application/json",
                    response_json_schema=SCHEMA,
                    max_output_tokens=16000,
                    thinking_config=types.ThinkingConfig(thinking_level=args.thinking),
                ),
            )
        except Exception as e:  # spike: report and move on
            print(f"{model}: ERROR {type(e).__name__}: {str(e)[:200]}\n")
            continue
        u = resp.usage_metadata
        inp, out, think = u.prompt_token_count or 0, u.candidates_token_count or 0, u.thoughts_token_count or 0
        finish = resp.candidates[0].finish_reason if resp.candidates else None
        line = (f"{model}: {time.time() - t0:.1f}s finish={finish} | per page: input {inp / len(pages):.0f}, "
                f"output {out / len(pages):.0f}, thinking {think / len(pages):.0f} tokens")
        if model in prices:
            pi, po = prices[model]
            cost = (inp * pi + (out + think) * po) / 1_000_000 / len(pages)
            line += f" | ${cost:.4f}/page (${cost * 1000:.2f} per 1,000 pages)"
        print(line)
        try:
            data = json.loads(resp.text)
            text = "\n\n".join(f"[{t['id']}]\n{t['text']}" for t in data["translations"])
        except Exception:
            text = resp.text or ""
        (out_dir / f"{model}-{args.target}.txt").write_text(text, encoding="utf-8")
    print(f"\ntranslations saved in {out_dir}/ for native review")
    return 0


if __name__ == "__main__":
    sys.exit(main())
