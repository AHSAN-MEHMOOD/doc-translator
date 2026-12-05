import logging
import time

import pymupdf

from doctranslate.translate.providers import FakeProvider, ProviderError
from doctranslate.web.jobs import JobStore
from doctranslate.web.worker import Worker, run_job
from tests.helpers.docx_factory import rich_doc
from tests.helpers.pdf_factory import simple_pdf


def _job(store, path, target="ur", ext=None):
    ext = ext or path.suffix
    store.create(path.name, ext, "en", target, "general", path.read_bytes())
    return store.claim_next()


def _worker(store, factory=FakeProvider):
    return Worker(store, factory, ":memory:")


def test_docx_job_runs_to_done(tmp_path):
    store = JobStore(tmp_path / "data")
    phases = []
    real_update = store.update

    def spy(job_id, **values):
        if "phase" in values:
            phases.append(values["phase"])
        real_update(job_id, **values)

    store.update = spy
    job = _job(store, rich_doc(tmp_path))
    run_job(store, job, FakeProvider, ":memory:")
    got = store.get(job.id)
    assert got.status == "done" and got.finished is not None and got.error is None
    assert (store.job_dir(job.id) / "output.docx").exists()
    assert got.qa["translated"] > 0 and got.qa["failed"] == 0 and got.qa["overflow"] == {}
    assert {"reading", "translating", "writing", "checking"} <= set(phases)


def test_pdf_job_writes_preview(tmp_path):
    store = JobStore(tmp_path / "data")
    job = _job(store, simple_pdf(tmp_path), target="fr")
    run_job(store, job, FakeProvider, ":memory:")
    assert store.get(job.id).status == "done"
    preview = store.job_dir(job.id) / "preview.png"
    pix = pymupdf.Pixmap(str(preview))
    assert pix.width > 500


def test_rtl_pdf_job_fails_with_m3_message(tmp_path):
    store = JobStore(tmp_path / "data")
    job = _job(store, simple_pdf(tmp_path), target="ur")
    run_job(store, job, FakeProvider, ":memory:")
    got = store.get(job.id)
    assert got.status == "failed" and "arrives in M3" in got.error and got.finished is not None


def test_corrupt_file_fails_job_and_worker_continues(tmp_path):
    store = JobStore(tmp_path / "data")
    store.create("broken.pdf", ".pdf", "en", "fr", "general", b"%PDF-1.7 garbage")
    store.create("ok.docx", ".docx", "en", "ur", "general", rich_doc(tmp_path).read_bytes())
    w = _worker(store)
    assert w.process_one() and w.process_one() and not w.process_one()
    broken, ok = sorted((store.get(i) for i in _ids(store)), key=lambda j: j.created)
    assert broken.status == "failed" and broken.error.startswith("This file could not be processed")
    assert ok.status == "done"


def _ids(store):
    return [p.name for p in (store.data_dir / "jobs").iterdir()]


def test_nothing_translated_job_fails_with_plain_message(tmp_path):
    class Down:
        name = model = "down"

        def translate_batch(self, req):
            raise ProviderError("Gemini API error 402")

    store = JobStore(tmp_path / "data")
    job = _job(store, rich_doc(tmp_path))
    run_job(store, job, lambda tgt: Down(), ":memory:")
    got = store.get(job.id)
    assert got.status == "failed" and "Nothing could be translated" in got.error and "402" in got.error
    assert got.qa is not None


def test_cleanup_deletes_expired(tmp_path):
    store = JobStore(tmp_path / "data")
    job = _job(store, rich_doc(tmp_path))
    store.update(job.id, status="done", finished=time.time() - 25 * 3600)
    assert _worker(store).cleanup() == 1
    assert store.get(job.id) is None and not store.job_dir(job.id).exists()


def test_start_requeues_and_runs_interrupted_job(tmp_path):
    store = JobStore(tmp_path / "data")
    job = _job(store, rich_doc(tmp_path))  # left "running" by a stopped server
    w = _worker(JobStore(tmp_path / "data"))
    w.start()
    try:
        deadline = time.time() + 60
        while store.get(job.id).status != "done" and time.time() < deadline:
            time.sleep(0.1)
    finally:
        w.stop()
    assert store.get(job.id).status == "done"


def test_logs_have_no_document_text(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    store = JobStore(tmp_path / "data")
    job = _job(store, rich_doc(tmp_path))
    run_job(store, job, FakeProvider, ":memory:")
    for text in ("Intro paragraph", "Cell A", "Nested cell", "Header text"):
        assert text not in caplog.text


def test_preview_failure_still_finishes_job(tmp_path, monkeypatch):
    import doctranslate.web.worker as worker_mod

    def broken_preview(output, path):
        raise RuntimeError("cannot render")

    monkeypatch.setattr(worker_mod, "_write_preview", broken_preview)
    store = JobStore(tmp_path / "data")
    job = _job(store, simple_pdf(tmp_path), target="fr")
    run_job(store, job, FakeProvider, ":memory:")
    got = store.get(job.id)
    assert got.status == "done" and got.finished is not None
    assert not (store.job_dir(job.id) / "preview.png").exists()


def test_error_after_translation_marks_job_failed(tmp_path, monkeypatch):
    import doctranslate.web.worker as worker_mod

    def broken_summary(report):
        raise KeyError("translated")

    monkeypatch.setattr(worker_mod, "qa_summary", broken_summary)
    store = JobStore(tmp_path / "data")
    store.create("ok.docx", ".docx", "en", "ur", "general", rich_doc(tmp_path).read_bytes())
    assert _worker(store).process_one()
    (got,) = [store.get(i) for i in _ids(store)]
    assert got.status == "failed" and got.finished is not None
    assert got.error.startswith("This file could not be processed")
