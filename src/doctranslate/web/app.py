"""The website: pages, the job API and the background worker (doctranslate serve).

Runs locally; binds to 127.0.0.1 by default. Never logs document text.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from doctranslate.glossary import load_glossary
from doctranslate.languages import all_languages, get_language
from doctranslate.pipeline import SUPPORTED, UsageError, check_request
from doctranslate.web.jobs import Job, JobStore
from doctranslate.web.worker import Worker

log = logging.getLogger(__name__)

PACKAGE = Path(__file__).resolve().parent
MAGIC = {".pdf": b"%PDF", ".docx": b"PK\x03\x04"}
MEDIA = {".pdf": "application/pdf",
         ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
CHUNK = 1024 * 1024
_UNSAFE = re.compile(r"[^\w\- ]", re.UNICODE)
PROFILES = [  # what each profile asks the translator to do (profile_data/*.toml); never a promised result
    {"id": "general", "label": "General",
     "note": "Asks for natural, faithful wording in the tone of the original."},
    {"id": "legal", "label": "Legal",
     "note": "Asks for literal wording and the same translation of every defined term each time."},
    {"id": "ngo", "label": "NGO and public information",
     "note": "Asks for plain words and short sentences a general reader understands."},
    {"id": "academic", "label": "Academic",
     "note": "Asks for the field's standard terms, with citations, equations and units left as written."},
]


_SHOWCASE_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\.png")

# The examples section before tools/make_showcase.py has run: the original page, never a made-up result.
PLACEHOLDER_EXAMPLES = [
    {"title": "Universal Declaration, page 1", "source_lang": "English", "target_lang": "French",
     "before": "/static/img/original-udhr-en.png"},
    {"title": "Mutual NDA, cover page", "source_lang": "English", "target_lang": "French",
     "before": "/static/img/original-nda-en.png"},
    {"title": "Universal Declaration in Arabic, page 1", "source_lang": "Arabic",
     "target_lang": "English", "before": "/static/img/original-udhr-ar.png"},
]


def _asset_version() -> str:
    """A number that changes when any static file changes, so browsers fetch the new CSS and scripts."""
    files = [p for p in (PACKAGE / "static").rglob("*") if p.is_file()]
    return str(int(max((p.stat().st_mtime for p in files), default=0)))


def load_showcase(directory: Path) -> list[dict]:
    """The before/after pairs tools/make_showcase.py wrote; [] when there are none or the file is unreadable."""
    try:
        entries = json.loads((directory / "showcase.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    examples = []
    for e in entries if isinstance(entries, list) else []:
        try:
            before, after = str(e["before"]), str(e["after"])
            if not (_SHOWCASE_FILE.fullmatch(before) and _SHOWCASE_FILE.fullmatch(after)):
                continue
            examples.append({"title": str(e["title"]), "note": str(e.get("note") or ""),
                             "source_lang": get_language(e["source_lang"]).name,
                             "target_lang": get_language(e["target_lang"]).name,
                             "before": f"/showcase/{before}", "after": f"/showcase/{after}"})
        except (KeyError, TypeError, ValueError):
            continue
    return examples


def _default_cache() -> str:
    return str(Path.home() / ".cache" / "doctranslate" / "tm.sqlite")


@dataclass
class Settings:
    data_dir: Path
    demo: bool = False
    retention_hours: float = 24
    max_upload_mb: int = 50
    start_worker: bool = True
    cache: str = field(default_factory=_default_cache)
    showcase_dir: Path = PACKAGE / "static" / "showcase"
    model: str = "gemini-3.8-flash"
    thinking: str = "low"


def has_api_key() -> bool:
    return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))


def download_name(filename: str, target: str, ext: str) -> str:
    """A safe, readable name for the translated file: the upload's own name without any path, quotes or
    symbols (letters of every script are kept), then .<target><ext>."""
    base = re.split(r"[\\/]", filename)[-1]
    stem = base[: -len(ext)] if base.lower().endswith(ext) else base.rsplit(".", 1)[0]
    stem = _UNSAFE.sub("_", stem).strip(" ._")[:80].strip(" ._")
    return f"{stem or 'document'}.{target}{ext}"


def _provider_factory(settings: Settings, demo: bool):
    if demo:
        from doctranslate.translate.providers import FakeProvider

        return FakeProvider

    def gemini(tgt):
        from doctranslate.translate.gemini_provider import GeminiProvider

        return GeminiProvider(model=settings.model, thinking_level=settings.thinking)

    return gemini


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


async def _read_limited(upload: UploadFile, limit: int) -> bytes | None:
    """The upload's bytes, or None when it is larger than ``limit``."""
    parts, size = [], 0
    while chunk := await upload.read(CHUNK):
        size += len(chunk)
        if size > limit:
            return None
        parts.append(chunk)
    return b"".join(parts)


def _check_glossary(data: bytes) -> str | None:
    """An error message for a glossary the translator would refuse, else None."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "glossary.csv"
        path.write_bytes(data)
        try:
            load_glossary(path)
        except UnicodeDecodeError:
            return "The glossary must be a UTF-8 CSV file."
        except (ValueError, OSError):
            return "The glossary CSV needs a header row 'source,target' and two fields on every row."
    return None


def job_json(job: Job, settings: Settings) -> dict:
    return {
        "id": job.id,
        "status": job.status,
        "phase": job.phase,
        "done": job.done,
        "total": job.total,
        "error": job.error,
        "qa": job.qa,
        "filename": job.filename,
        "source": job.source,
        "target": job.target,
        "profile": job.profile,
        "ext": job.ext,
        "expires_at": JobStore.expires_at(job, settings.retention_hours),
        "download_name": download_name(job.filename, job.target, job.ext),
    }


def create_app(settings: Settings) -> FastAPI:
    store = JobStore(settings.data_dir)
    demo = settings.demo or not has_api_key()
    worker = Worker(store, _provider_factory(settings, demo), settings.cache, settings.retention_hours)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if settings.start_worker:
            worker.start()
        yield
        if settings.start_worker:
            worker.stop()

    app = FastAPI(title="DocTranslate", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.settings, app.state.store, app.state.worker, app.state.demo = settings, store, worker, demo

    templates = Jinja2Templates(directory=str(PACKAGE / "templates"))
    templates.env.globals.update(demo=demo, retention_hours=settings.retention_hours,
                                 max_upload_mb=settings.max_upload_mb, asset_v=_asset_version())
    app.mount("/static", StaticFiles(directory=str(PACKAGE / "static")), name="static")
    app.state.templates = templates

    def page(request: Request, name: str, status: int = 200, **context):
        return templates.TemplateResponse(request, name, {"page": name.removesuffix(".html"), **context},
                                          status_code=status)

    @app.get("/", response_class=HTMLResponse)
    def home_page(request: Request):
        return page(request, "home.html", examples=load_showcase(settings.showcase_dir),
                    placeholders=PLACEHOLDER_EXAMPLES, profiles={p["id"]: p for p in PROFILES},
                    languages=all_languages())

    @app.get("/showcase/{name}")
    def showcase_file(name: str):
        path = settings.showcase_dir / name
        if not _SHOWCASE_FILE.fullmatch(name) or not path.is_file():
            return _error(404, "Not found.")
        return FileResponse(path, media_type="image/png")

    @app.get("/translate", response_class=HTMLResponse)
    def translate_page(request: Request):
        return page(request, "translate.html", languages=all_languages(), profiles=PROFILES,
                    profile_notes={p["id"]: p["note"] for p in PROFILES})

    @app.get("/jobs/{job_id}", response_class=HTMLResponse)
    def job_page(request: Request, job_id: str):
        job = _get(job_id)
        if job is None:
            return page(request, "not_found.html", status=404)
        labels = {p["id"]: p["label"] for p in PROFILES}
        return page(request, "job.html", job=job, job_data=job_json(job, settings),
                    download_name=download_name(job.filename, job.target, job.ext),
                    source_name=get_language(job.source).name, target_name=get_language(job.target).name,
                    profile_label=labels.get(job.profile, job.profile))

    @app.get("/privacy", response_class=HTMLResponse)
    def privacy_page(request: Request):
        return page(request, "privacy.html")

    @app.exception_handler(StarletteHTTPException)
    async def not_found(request: Request, exc: StarletteHTTPException):
        if exc.status_code == 404 and not request.url.path.startswith(("/api/", "/static/")):
            return page(request, "not_found.html", status=404)
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)

    @app.post("/api/jobs", status_code=201)
    async def create_job(file: UploadFile = File(...), source: str = Form(...), target: str = Form(...),
                         profile: str = Form("general"), glossary: UploadFile | None = File(None)):
        name = file.filename or "document"
        ext = Path(re.split(r"[\\/]", name)[-1]).suffix.lower()
        if ext not in SUPPORTED:
            return _error(400, "Only Word (.docx) and PDF (.pdf) files are supported.")
        if source == target:
            return _error(400, "The source and target languages are the same.")
        try:
            check_request(ext, source, target, profile)
        except UsageError as e:
            return _error(400, str(e))
        data = await _read_limited(file, settings.max_upload_mb * 1024 * 1024)
        if data is None:
            return _error(413, f"The file is larger than {settings.max_upload_mb} MB.")
        if not data:
            return _error(400, "The file is empty.")
        if not data.startswith(MAGIC[ext]):
            return _error(400, f"The file does not look like a {ext} file.")
        gloss = None
        if glossary is not None and glossary.filename:
            gloss = await _read_limited(glossary, CHUNK)
            if gloss is None:
                return _error(413, "The glossary is larger than 1 MB.")
            problem = _check_glossary(gloss)
            if problem:
                return _error(400, problem)
        job = store.create(name, ext, source, target, profile, data, gloss)
        log.info("job %s queued (%s, %s -> %s)", job.id, ext, source, target)
        return {"id": job.id}

    def _get(job_id: str) -> Job | None:
        return store.get(job_id) if re.fullmatch(r"[A-Za-z0-9_-]{16,64}", job_id) else None

    @app.get("/api/jobs/{job_id}")
    def job_status(job_id: str):
        job = _get(job_id)
        return job_json(job, settings) if job else _error(404, "Job not found or already deleted.")

    @app.get("/api/jobs/{job_id}/download")
    def download(job_id: str):
        job = _get(job_id)
        if job is None:
            return _error(404, "Job not found or already deleted.")
        out = store.job_dir(job.id) / f"output{job.ext}"
        if job.status != "done" or not out.exists():
            return _error(409, "The translation is not ready.")
        return FileResponse(out, media_type=MEDIA[job.ext],
                            filename=download_name(job.filename, job.target, job.ext))

    @app.get("/api/jobs/{job_id}/preview.png")
    def preview(job_id: str):
        job = _get(job_id)
        png = store.job_dir(job.id) / "preview.png" if job else None
        if png is None or not png.exists():
            return _error(404, "No preview.")
        return FileResponse(png, media_type="image/png")

    @app.delete("/api/jobs/{job_id}")
    def delete(job_id: str):
        job = _get(job_id)
        if job is None:
            return _error(404, "Job not found or already deleted.")
        if job.status == "running":
            return _error(409, "The job is running; it can be deleted when it finishes.")
        store.delete(job.id)
        log.info("job %s deleted on request", job.id)
        return Response(status_code=204)

    return app
