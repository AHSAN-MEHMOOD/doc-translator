"""Run BabelDOC on the en→fr corpus set, for the layout comparison (M2 Task 8). Not part of the product.

BabelDOC (https://github.com/funstory-ai/BabelDOC, AGPL-3.0) lives in its own virtual environment so its
dependencies never mix with ours:

    py -3.12 -m venv .venv-babeldoc
    .venv-babeldoc\\Scripts\\python -m pip install babeldoc
    python tools/babeldoc_run.py [--only NAME] [--target fr]

It calls Gemini through Google's OpenAI-compatible endpoint with GEMINI_API_KEY (from the environment or .env)
and writes corpus/out/babeldoc/<name>.<tgt>.pdf. Then `python tools/corpus_run.py --images-only` adds the
BabelDOC column to the page images.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from corpus_run import LANGUAGE, OUT, PDF_DIR  # noqa: E402
from doctranslate.cli import load_dotenv  # noqa: E402

BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
MODEL = "gemini-3.8-flash"
EXE = ROOT / ".venv-babeldoc" / "Scripts" / "babeldoc.exe"


def run(src: Path, target: str, key: str) -> tuple[int, float]:
    dest = OUT / "babeldoc" / f"{src.stem}.{target}.pdf"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        t0 = time.time()
        # the key is handed to BabelDOC (flag and environment) but never printed: errors are shown with it masked
        env = {**os.environ, "OPENAI_API_KEY": key}
        cmd = [str(EXE), "--files", str(src), "--lang-in", "en", "--lang-out", target, "--openai",
               "--openai-model", MODEL, "--openai-base-url", BASE_URL, "--openai-api-key", key,
               "--output", tmp, "--no-dual"]
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        seconds = time.time() - t0
        made = sorted(Path(tmp).glob("*.pdf"))
        if proc.returncode != 0 or not made:
            tail = (proc.stderr or proc.stdout).strip().splitlines()[-5:]
            print(f"  failed (exit {proc.returncode}): " + " | ".join(tail).replace(key, "***"), file=sys.stderr)
            return proc.returncode or 1, seconds
        shutil.copyfile(made[0], dest)
    print(f"  wrote {dest} in {seconds:.0f} s", file=sys.stderr)
    return 0, seconds


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run BabelDOC on the English corpus files.")
    ap.add_argument("--target", default="fr")
    ap.add_argument("--only", help="just this corpus file name")
    args = ap.parse_args(argv)
    load_dotenv(ROOT / ".env")
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        print("no GEMINI_API_KEY", file=sys.stderr)
        return 2
    if not EXE.exists():
        print(f"BabelDOC is not installed: see the docstring of {Path(__file__).name}", file=sys.stderr)
        return 2
    failures = 0
    for name, lang in LANGUAGE.items():
        if lang != "en" or (args.only and name != args.only) or not (PDF_DIR / name).exists():
            continue
        print(f"{name}: BabelDOC en -> {args.target}", file=sys.stderr)
        code, _ = run(PDF_DIR / name, args.target, key)
        failures += code != 0
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
