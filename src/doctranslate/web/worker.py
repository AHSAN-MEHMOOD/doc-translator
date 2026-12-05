"""Runs queued translation jobs one at a time in a background thread, and deletes expired jobs.

Logs carry job ids, statuses and exception types only: never document text.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import Counter
from typing import Callable

import pymupdf

from doctranslate.pipeline import ProviderFactory, UsageError, translate_file
from doctranslate.qa import QAReport
from doctranslate.web.jobs import Job, JobStore

log = logging.getLogger(__name__)

PREVIEW_DPI = 100
UPDATES_PER_SECOND = 4


def qa_summary(report: QAReport) -> dict:
    overflow = Counter(e["step"] for e in (report.pdf or {}).get("overflow", []))
    return {
        "total": report.total,
        "translated": report.translated,
        "skipped": report.skipped,
        "failed": report.failed,
        "needs_review": sum(i.get("type") == "needs_review" for i in report.issues),
        "issues": len(report.issues),
        "warnings": list(report.warnings),
        "overflow": dict(overflow),
    }


def _throttled(store: JobStore, job_id: str) -> Callable[[str, int, int], None]:
    last = {"t": 0.0, "phase": None}

    def progress(phase: str, done: int, total: int) -> None:
        now = time.monotonic()
        final = total and done >= total
        if phase != last["phase"] or final or now - last["t"] >= 1 / UPDATES_PER_SECOND:
            store.update(job_id, phase=phase, done=done, total=total)
            last["t"], last["phase"] = now, phase

    return progress


def run_job(store: JobStore, job: Job, provider_factory: ProviderFactory, cache: str) -> None:
    folder = store.job_dir(job.id)
    output = folder / f"output{job.ext}"
    glossary = folder / "glossary.csv"
    try:
        result = translate_file(folder / f"input{job.ext}", output, job.source, job.target, provider_factory,
                                profile=job.profile, glossary=glossary if glossary.exists() else None, cache=cache,
                                progress=_throttled(store, job.id))
    except UsageError as e:
        store.update(job.id, status="failed", error=str(e), finished=time.time())
        log.info("job %s failed: usage error", job.id)
        return
    except Exception as e:  # a corrupt file, a bug: this job fails, the worker goes on
        _fail(store, job.id, e)
        return
    try:
        qa = qa_summary(result.report)
        if result.nothing_translated:
            store.update(job.id, status="failed", qa=qa, finished=time.time(),
                         error=f"Nothing could be translated: the translation service refused every request "
                               f"({result.first_error}).")
            log.info("job %s failed: nothing translated", job.id)
            return
        if job.ext == ".pdf":
            try:
                _write_preview(output, folder / "preview.png")
            except Exception as e:  # the preview is a nicety: the translated file is still there to download
                log.warning("job %s: no preview (%s)", job.id, type(e).__name__)
        store.update(job.id, status="done", qa=qa, finished=time.time())
        log.info("job %s done: %d translated, %d failed", job.id, qa["translated"], qa["failed"])
    except Exception as e:  # never leave a claimed job 'running': it could not be deleted or expire
        _fail(store, job.id, e)


def _write_preview(output, path) -> None:
    with pymupdf.open(output) as doc:
        doc[0].get_pixmap(dpi=PREVIEW_DPI).save(path)


def _fail(store: JobStore, job_id: str, e: Exception) -> None:
    store.update(job_id, status="failed", error=f"This file could not be processed ({type(e).__name__}).",
                 finished=time.time())
    log.warning("job %s failed: %s", job_id, type(e).__name__)


class Worker:
    def __init__(self, store: JobStore, provider_factory: ProviderFactory, cache: str,
                 retention_hours: float = 24, cleanup_every: float = 600):
        self.store = store
        self.provider_factory = provider_factory
        self.cache = cache
        self.retention_hours = retention_hours
        self.cleanup_every = cleanup_every
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def process_one(self) -> bool:
        """Run the next queued job; False when there is none."""
        job = self.store.claim_next()
        if job is None:
            return False
        log.info("job %s started", job.id)
        run_job(self.store, job, self.provider_factory, self.cache)
        return True

    def cleanup(self, now: float | None = None) -> int:
        expired = self.store.expired(time.time() if now is None else now, self.retention_hours)
        for job_id in expired:
            self.store.delete(job_id)
        orphans = self.store.purge_orphans()
        if expired or orphans:
            log.info("cleanup: %d expired job(s), %d orphan folder(s) deleted", len(expired), orphans)
        return len(expired)

    def start(self) -> None:
        requeued = self.store.requeue_running()
        if requeued:
            log.info("%d interrupted job(s) queued again", requeued)
        self.cleanup()
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="doctranslate-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _loop(self) -> None:
        next_cleanup = time.monotonic() + self.cleanup_every
        while not self._stop.is_set():
            try:
                busy = self.process_one()
                if time.monotonic() >= next_cleanup:
                    self.cleanup()
                    next_cleanup = time.monotonic() + self.cleanup_every
            except Exception as e:  # never let the loop die
                log.error("worker loop error: %s", type(e).__name__)
                busy = False
            if not busy:
                self._stop.wait(0.5)
