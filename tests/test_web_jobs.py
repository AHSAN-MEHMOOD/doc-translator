import re
import time

from doctranslate.web.jobs import JobStore

URLSAFE = re.compile(r"^[A-Za-z0-9_-]{22,}$")


def _make(store, name="a.docx", **kw):
    return store.create(name, ".docx", "en", "ur", "general", b"PK-bytes", kw.get("glossary"))


def test_create_get_roundtrip(tmp_path):
    store = JobStore(tmp_path)
    job = _make(store, glossary=b"source,target\n")
    assert URLSAFE.match(job.id)
    got = store.get(job.id)
    assert got.status == "queued" and got.filename == "a.docx" and got.ext == ".docx"
    assert got.source == "en" and got.target == "ur" and got.profile == "general"
    d = store.job_dir(job.id)
    assert (d / "input.docx").read_bytes() == b"PK-bytes"
    assert (d / "glossary.csv").exists()
    assert store.get("nope") is None


def test_claim_next_is_fifo_and_marks_running(tmp_path):
    store = JobStore(tmp_path)
    a, b = _make(store), _make(store)
    first = store.claim_next()
    assert first.id == a.id and first.status == "running" and first.started is not None
    assert store.claim_next().id == b.id
    assert store.claim_next() is None


def test_update_and_qa_roundtrip(tmp_path):
    store = JobStore(tmp_path)
    job = _make(store)
    store.update(job.id, phase="translating", done=3, total=9, qa={"translated": 3})
    got = store.get(job.id)
    assert (got.phase, got.done, got.total, got.qa) == ("translating", 3, 9, {"translated": 3})


def test_requeue_running_after_restart(tmp_path):
    store = JobStore(tmp_path)
    job = _make(store)
    store.claim_next()
    again = JobStore(tmp_path)  # a new process on the same folder
    assert again.get(job.id).status == "running"
    assert again.requeue_running() == 1
    assert again.get(job.id).status == "queued"


def test_expired_and_delete_remove_files(tmp_path):
    store = JobStore(tmp_path)
    now = time.time()
    old, new, waiting = _make(store), _make(store), _make(store)
    store.update(old.id, status="done", finished=now - 25 * 3600)
    store.update(new.id, status="failed", finished=now - 3600)
    assert store.expired(now, 24) == [old.id]
    assert store.expires_at(store.get(new.id), 24) == now - 3600 + 24 * 3600
    assert store.expires_at(store.get(waiting.id), 24) is None
    store.delete(old.id)
    assert store.get(old.id) is None and not store.job_dir(old.id).exists()


def test_purge_orphans(tmp_path):
    store = JobStore(tmp_path)
    keep = _make(store)
    (tmp_path / "jobs" / "stray").mkdir()
    (tmp_path / "jobs" / "stray" / "input.pdf").write_bytes(b"x")
    assert store.purge_orphans() == 1
    assert store.job_dir(keep.id).exists() and not (tmp_path / "jobs" / "stray").exists()
