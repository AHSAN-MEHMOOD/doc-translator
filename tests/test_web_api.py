import pytest
from fastapi.testclient import TestClient

from doctranslate.web.app import Settings, create_app
from tests.helpers.docx_factory import rich_doc
from tests.helpers.pdf_factory import simple_pdf

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _client(tmp_path, **kw):
    app = create_app(Settings(tmp_path / "data", demo=True, start_worker=False, **kw))
    return TestClient(app), app


def _post(client, name, data, source="en", target="ur", profile="general", glossary=None):
    files = {"file": (name, data, "application/octet-stream")}
    if glossary is not None:
        files["glossary"] = ("g.csv", glossary, "text/csv")
    return client.post("/api/jobs", files=files, data={"source": source, "target": target, "profile": profile})


def test_upload_status_download_docx(tmp_path):
    client, app = _client(tmp_path)
    r = _post(client, "Report 2024.docx", rich_doc(tmp_path).read_bytes())
    assert r.status_code == 201
    job_id = r.json()["id"]
    s = client.get(f"/api/jobs/{job_id}").json()
    assert s["status"] == "queued" and s["filename"] == "Report 2024.docx" and s["download_name"] == "Report 2024.ur.docx"
    assert app.state.worker.process_one()
    s = client.get(f"/api/jobs/{job_id}").json()
    assert s["status"] == "done" and s["qa"]["translated"] > 0 and s["expires_at"] is not None
    d = client.get(f"/api/jobs/{job_id}/download")
    assert d.status_code == 200 and ".ur.docx" in d.headers["content-disposition"]
    assert d.content[:2] == b"PK"


def test_upload_pdf_and_preview(tmp_path):
    client, app = _client(tmp_path)
    job_id = _post(client, "a.pdf", simple_pdf(tmp_path).read_bytes(), target="fr").json()["id"]
    app.state.worker.process_one()
    p = client.get(f"/api/jobs/{job_id}/preview.png")
    assert p.status_code == 200 and p.headers["content-type"] == "image/png" and p.content[:4] == b"\x89PNG"


@pytest.mark.parametrize("name,data,source,target,profile,code,needle", [
    ("a.txt", b"hello", "en", "ur", "general", 400, "supported"),
    ("a.pdf", b"PK\x03\x04 not a pdf", "en", "fr", "general", 400, "does not look like"),
    ("a.docx", b"%PDF-1.7", "en", "ur", "general", 400, "does not look like"),
    ("a.docx", b"PK\x03\x04", "en", "xx", "general", 400, "xx"),
    ("a.docx", b"PK\x03\x04", "en", "en", "general", 400, "same"),
    ("a.pdf", b"%PDF-1.7", "en", "ur", "general", 400, "arrives in M3"),
    ("a.docx", b"PK\x03\x04", "en", "ur", "poetry", 400, "poetry"),
    ("a.docx", b"", "en", "ur", "general", 400, "empty"),
])
def test_upload_validation(tmp_path, name, data, source, target, profile, code, needle):
    client, _ = _client(tmp_path)
    r = _post(client, name, data, source, target, profile)
    assert r.status_code == code and needle in r.json()["error"]
    assert not any((tmp_path / "data" / "jobs").iterdir())


def test_upload_too_large_is_413(tmp_path):
    client, _ = _client(tmp_path, max_upload_mb=1)
    r = _post(client, "big.docx", b"PK\x03\x04" + b"0" * (1024 * 1024 + 512 * 1024))
    assert r.status_code == 413 and "50" not in r.json()["error"] and "1 MB" in r.json()["error"]


def test_bad_glossary_is_rejected_at_upload(tmp_path):
    client, _ = _client(tmp_path)
    r = _post(client, "a.docx", rich_doc(tmp_path).read_bytes(), glossary=b"english,urdu\nfoo,bar\n")
    assert r.status_code == 400 and "source,target" in r.json()["error"] and str(tmp_path) not in r.json()["error"]
    # more fields than the header, and a field over the csv module's limit: still a plain 400, never a 500
    for bad in (b"source,target\nfoo,bar,baz\n", b"source,target\n" + b"x" * 140000 + b",y\n"):
        r = _post(client, "a.docx", rich_doc(tmp_path).read_bytes(), glossary=bad)
        assert r.status_code == 400, bad[:40]
        assert "glossary" in r.json()["error"].lower()
    ok =_post(client, "a.docx", rich_doc(tmp_path).read_bytes(), glossary=b"source,target\nIntro,\n")
    assert ok.status_code == 201


def test_unknown_job_404(tmp_path):
    client, _ = _client(tmp_path)
    for method, url in [("get", "/api/jobs/nope"), ("get", "/api/jobs/nope/download"),
                        ("get", "/api/jobs/nope/preview.png"), ("delete", "/api/jobs/nope")]:
        assert getattr(client, method)(url).status_code == 404


def test_download_before_done_is_409(tmp_path):
    client, _ = _client(tmp_path)
    job_id = _post(client, "a.docx", rich_doc(tmp_path).read_bytes()).json()["id"]
    assert client.get(f"/api/jobs/{job_id}/download").status_code == 409


def test_delete_running_job_is_refused(tmp_path):
    client, app = _client(tmp_path)
    job_id = _post(client, "a.docx", rich_doc(tmp_path).read_bytes()).json()["id"]
    app.state.store.claim_next()
    assert client.delete(f"/api/jobs/{job_id}").status_code == 409
    assert app.state.store.job_dir(job_id).exists()


def test_delete_done_job_removes_files(tmp_path):
    client, app = _client(tmp_path)
    job_id = _post(client, "a.docx", rich_doc(tmp_path).read_bytes()).json()["id"]
    app.state.worker.process_one()
    assert client.delete(f"/api/jobs/{job_id}").status_code == 204
    assert not app.state.store.job_dir(job_id).exists()
    assert client.get(f"/api/jobs/{job_id}").status_code == 404


def test_upload_with_hostile_filename_is_stored_safely(tmp_path):
    client, app = _client(tmp_path)
    job_id = _post(client, '../../ev"il\\name.docx', rich_doc(tmp_path).read_bytes()).json()["id"]
    assert sorted(p.name for p in app.state.store.job_dir(job_id).iterdir()) == ["input.docx"]
    assert client.get(f"/api/jobs/{job_id}").json()["download_name"] == "name.ur.docx"


def test_demo_when_no_key(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    app = create_app(Settings(tmp_path / "d", demo=False, start_worker=False))
    assert app.state.demo is True
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    app = create_app(Settings(tmp_path / "d2", demo=False, start_worker=False))
    assert app.state.demo is False


def test_serve_without_web_extra_exits_2(monkeypatch, capsys):
    import builtins

    from doctranslate import cli

    real_import = builtins.__import__

    def no_fastapi(name, *a, **kw):
        if name.startswith(("fastapi", "uvicorn", "doctranslate.web.app")):
            raise ImportError(name)
        return real_import(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", no_fastapi)
    assert cli.main(["serve"]) == 2
    assert "pip install -e .[web]" in capsys.readouterr().err


@pytest.mark.parametrize("name,expected", [
    ('C:\\Users\\me\\Q3 "final".docx', "Q3 _final.ur.docx"),
    ("قرارداد.docx", "قرارداد.ur.docx"),
    ("....docx", "document.ur.docx"),
])
def test_download_names(name, expected):
    from doctranslate.web.app import download_name
    assert download_name(name, "ur", ".docx") == expected
