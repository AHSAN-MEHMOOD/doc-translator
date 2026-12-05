import json
import re
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from doctranslate.web.app import Settings, create_app

ROOT = Path(__file__).resolve().parents[1]
SECTIONS = ["hero", "rtl", "how", "examples", "keeps", "who", "privacy", "faq"]


def _client(tmp_path, showcase_dir=None):
    settings = Settings(tmp_path / "data", demo=True, start_worker=False,
                        showcase_dir=showcase_dir or tmp_path / "no-showcase")
    return TestClient(create_app(settings))


def _visible_text(html: str) -> str:
    html = re.sub(r"<(style|script)\b.*?</\1>", " ", html, flags=re.S | re.I)
    html = re.sub(r"<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", html)


def _section(html: str, section_id: str) -> str:
    m = re.search(rf'<section[^>]*\bid="{section_id}".*?</section>', html, flags=re.S)
    assert m, section_id
    return m.group(0)


def test_home_has_all_sections(tmp_path):
    html = _client(tmp_path).get("/").text
    positions = [html.find(f'id="{s}"') for s in SECTIONS]
    assert all(p > 0 for p in positions), dict(zip(SECTIONS, positions))
    assert positions == sorted(positions)
    assert 'href="/translate"' in html


def test_home_without_showcase_shows_placeholder(tmp_path):
    html = _client(tmp_path).get("/").text
    assert "Translated example appears here after the first real run" in html


def test_home_with_showcase_lists_examples(tmp_path):
    showcase = tmp_path / "showcase"
    showcase.mkdir()
    entries = [
        {"title": "Universal Declaration, page 1", "source_lang": "en", "target_lang": "fr",
         "before": "udhr-before.png", "after": "udhr-after.png", "note": ""},
        {"title": "Mutual NDA, cover page", "source_lang": "en", "target_lang": "fr",
         "before": "nda-before.png", "after": "nda-after.png", "note": ""},
    ]
    (showcase / "showcase.json").write_text(json.dumps(entries), encoding="utf-8")
    client = _client(tmp_path, showcase_dir=showcase)
    html = client.get("/").text
    assert "Universal Declaration, page 1" in html and "Mutual NDA, cover page" in html
    assert '<img src="/showcase/udhr-after.png"' in html and '<img src="/showcase/nda-after.png"' in html
    assert "Translated example appears here after the first real run" not in html


def test_showcase_files_are_served_and_paths_cannot_escape(tmp_path):
    showcase = tmp_path / "showcase"
    showcase.mkdir()
    (showcase / "a.png").write_bytes(b"\x89PNG\r\n\x1a\nxx")
    (tmp_path / "secret.png").write_bytes(b"secret")
    client = _client(tmp_path, showcase_dir=showcase)
    assert client.get("/showcase/a.png").status_code == 200
    assert client.get("/showcase/..%2Fsecret.png").status_code == 404
    assert client.get("/showcase/showcase.json").status_code == 404


def test_home_makes_no_unbacked_claims(tmp_path):
    text = _visible_text(_client(tmp_path).get("/").text)
    for word in ("testimonial", "★", "trusted by", "customers", "%"):
        assert word.lower() not in text.lower(), word
    verification = (ROOT / "docs/verification/2026-12-05-m2-pdf-check.md").read_text(encoding="utf-8")
    figure = "NIST CSF 2.0 pages 1–20 in 57 s"
    assert figure in verification
    assert figure in text


def test_profile_copy_says_asks(tmp_path):
    who = _section(_client(tmp_path).get("/").text, "who")
    cards = re.findall(r'<li class="who-item"[^>]*>.*?</li>', who, flags=re.S)
    assert len(cards) == 4
    for card in cards:
        assert " asks " in _visible_text(card)


def test_make_showcase_refuses_fake_without_flag(tmp_path):
    r = subprocess.run([sys.executable, str(ROOT / "tools/make_showcase.py"), "--provider", "fake",
                        "--out", str(tmp_path / "out")], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 2
    assert "--allow-fake" in r.stderr
    assert not (tmp_path / "out" / "showcase.json").exists()
