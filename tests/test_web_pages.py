from fastapi.testclient import TestClient

from doctranslate.web.app import Settings, create_app
from tests.helpers.docx_factory import rich_doc


def _client(tmp_path, demo=True):
    return TestClient(create_app(Settings(tmp_path / "data", demo=demo, start_worker=False)))


def test_translate_page_lists_languages_and_profiles(tmp_path):
    html = _client(tmp_path).get("/translate").text
    assert '<option value="ur"' in html and ">Urdu<" in html
    for name in ("general", "legal", "ngo", "academic"):
        assert f'value="{name}"' in html
    assert 'accept=".docx,.pdf' in html
    assert "/static/translate.js" in html


def test_rtl_targets_are_marked_for_pdf(tmp_path):
    html = _client(tmp_path).get("/translate").text
    assert '<option value="ur" data-rtl="1"' in html and '<option value="fr" data-rtl="0"' in html


def test_demo_banner_shown_in_demo_mode(tmp_path):
    html = _client(tmp_path).get("/translate").text
    assert "Demo mode" in html and "it is not a translation" in html


def test_no_banner_with_key(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    html = _client(tmp_path, demo=False).get("/translate").text
    assert "Demo mode" not in html


def test_job_page_renders_for_existing_job(tmp_path):
    client = _client(tmp_path)
    r = client.post("/api/jobs", files={"file": ("a.docx", rich_doc(tmp_path).read_bytes())},
                    data={"source": "en", "target": "ur", "profile": "general"})
    job_id = r.json()["id"]
    page = client.get(f"/jobs/{job_id}")
    assert page.status_code == 200 and job_id in page.text and "/static/job.js" in page.text


def test_unknown_job_page_is_friendly_404(tmp_path):
    page = _client(tmp_path).get("/jobs/abcdefghijklmnopqrstuv")
    assert page.status_code == 404 and "not found or already deleted" in page.text
    assert "Traceback" not in page.text and "/translate" in page.text


def test_privacy_page_states_retention_and_paid_key_training(tmp_path):
    html = _client(tmp_path).get("/privacy").text
    assert "24 hours" in html and "paid Gemini" in html


def test_static_kit_is_served(tmp_path):
    client = _client(tmp_path)
    assert client.get("/static/assets/system.css").status_code == 200
    assert client.get("/static/site.css").status_code == 200
