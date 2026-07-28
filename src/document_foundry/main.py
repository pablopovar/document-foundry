from __future__ import annotations

import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

from bs4 import BeautifulSoup
from docx import Document
from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from starlette.background import BackgroundTask
from markdownify import markdownify
from pydantic import BaseModel, Field

from . import __version__
from .dashboard import DASHBOARD_HTML
from .website_crawler import router as website_crawler_router

DATA_ROOT = Path(os.getenv("DOCUMENT_FOUNDRY_DATA_ROOT", "./data")).resolve()
MAX_UPLOAD_BYTES = int(os.getenv("DOCUMENT_FOUNDRY_MAX_UPLOAD_BYTES", str(100 * 1024 * 1024)))
SUPPORTED = {".pdf", ".docx", ".html", ".htm", ".md", ".markdown", ".txt"}
DEFAULT_FOLDER_ID = "inbox"
ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")

app = FastAPI(
    title="Nerdo's Document Foundry",
    version=__version__,
    description="Document intake, validation, extraction, cleaning, and Markdown production.",
)
app.include_router(website_crawler_router)



class FolderPayload(BaseModel):
    name: str = Field(min_length=1, max_length=120)


FolderState = Literal["all", "unprocessed", "processed"]


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def validate_id(value: str, label: str) -> str:
    if not ID_PATTERN.fullmatch(value):
        raise HTTPException(status_code=400, detail=f"Invalid {label}")
    return value


def folders_root() -> Path:
    root = DATA_ROOT / "folders"
    root.mkdir(parents=True, exist_ok=True)
    return root


def folder_root(folder_id: str) -> Path:
    validate_id(folder_id, "folder id")
    return folders_root() / folder_id


def folder_jobs_root(folder_id: str) -> Path:
    root = folder_root(folder_id) / "jobs"
    root.mkdir(parents=True, exist_ok=True)
    return root


def folder_record_path(folder_id: str) -> Path:
    return folder_root(folder_id) / "folder.json"


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def save_folder(folder: dict) -> dict:
    folder["updated_at"] = now()
    write_json(folder_record_path(folder["id"]), folder)
    folder_jobs_root(folder["id"])
    return folder


def create_folder_record(name: str, folder_id: str | None = None) -> dict:
    cleaned = name.strip()
    if not cleaned:
        raise HTTPException(status_code=422, detail="Folder name cannot be empty")
    identifier = folder_id or str(uuid4())
    if folder_record_path(identifier).exists():
        raise HTTPException(status_code=409, detail="Folder already exists")
    timestamp = now()
    return save_folder(
        {
            "id": identifier,
            "name": cleaned,
            "created_at": timestamp,
            "updated_at": timestamp,
        }
    )


def load_folder(folder_id: str) -> dict:
    path = folder_record_path(folder_id)
    if not path.is_file():
        raise FileNotFoundError(folder_id)
    return json.loads(path.read_text(encoding="utf-8"))


def ensure_storage_layout() -> None:
    folders_root()
    if not folder_record_path(DEFAULT_FOLDER_ID).is_file():
        create_folder_record("Inbox", DEFAULT_FOLDER_ID)

    legacy_jobs = DATA_ROOT / "jobs"
    inbox_jobs = folder_jobs_root(DEFAULT_FOLDER_ID)
    if legacy_jobs.is_dir() and legacy_jobs.resolve() != inbox_jobs.resolve():
        for source in legacy_jobs.iterdir():
            if not source.is_dir() or not (source / "job.json").is_file():
                continue
            target = inbox_jobs / source.name
            if not target.exists():
                shutil.move(str(source), str(target))
        try:
            legacy_jobs.rmdir()
        except OSError:
            pass

    for metadata in folders_root().glob("*/folder.json"):
        folder_id = metadata.parent.name
        jobs = folder_jobs_root(folder_id)
        for job_path in jobs.glob("*/job.json"):
            try:
                job = json.loads(job_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if job.get("folder_id") != folder_id:
                job["folder_id"] = folder_id
                write_json(job_path, job)


def safe_name(name: str | None) -> str:
    value = Path(name or "document").name.strip()
    value = re.sub(r"[^A-Za-z0-9._-]+", "_", value)
    return value.strip("._") or "document"


def normalized_name(name: str) -> str:
    path = Path(name)
    stem = re.sub(r"[^a-z0-9]+", "_", path.stem.lower())
    stem = re.sub(r"_+", "_", stem).strip("_") or "document"
    return stem + path.suffix.lower()


def locate_job(job_id: str) -> tuple[str, Path]:
    validate_id(job_id, "job id")
    for folder in folders_root().iterdir():
        if not folder.is_dir():
            continue
        root = folder / "jobs" / job_id
        if (root / "job.json").is_file():
            return folder.name, root
    raise FileNotFoundError(job_id)


def job_root(job_id: str) -> Path:
    return locate_job(job_id)[1]


def load_job(job_id: str) -> dict:
    _, root = locate_job(job_id)
    return json.loads((root / "job.json").read_text(encoding="utf-8"))


def save_job(job: dict) -> dict:
    folder_id = job.get("folder_id") or DEFAULT_FOLDER_ID
    validate_id(folder_id, "folder id")
    validate_id(job["id"], "job id")
    job["folder_id"] = folder_id
    job["updated_at"] = now()
    write_json(folder_jobs_root(folder_id) / job["id"] / "job.json", job)
    return job


def list_folder_jobs(folder_id: str, state: FolderState = "all") -> list[dict]:
    try:
        load_folder(folder_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Folder not found") from exc

    records: list[dict] = []
    for path in folder_jobs_root(folder_id).glob("*/job.json"):
        try:
            job = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        processed = job.get("status") == "complete"
        if state == "processed" and not processed:
            continue
        if state == "unprocessed" and processed:
            continue
        records.append(job)
    records.sort(key=lambda job: job.get("created_at", ""), reverse=True)
    return records


def folder_summary(folder: dict) -> dict:
    jobs = list_folder_jobs(folder["id"], "all")
    processed = sum(job.get("status") == "complete" for job in jobs)
    return {
        **folder,
        "document_count": len(jobs),
        "unprocessed_count": len(jobs) - processed,
        "processed_count": processed,
    }


def list_folder_summaries() -> list[dict]:
    records: list[dict] = []
    for path in folders_root().glob("*/folder.json"):
        try:
            records.append(folder_summary(json.loads(path.read_text(encoding="utf-8"))))
        except Exception:
            continue
    records.sort(key=lambda folder: (folder["id"] != DEFAULT_FOLDER_ID, folder.get("created_at", "")))
    return records


def run(command: list[str], accepted: set[int] | None = None) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        command,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    if result.returncode not in (accepted or {0}):
        raise RuntimeError(
            f"Command failed ({result.returncode}): {' '.join(command)}\n{result.stdout}"
        )
    return result


def require(command: str) -> None:
    if not shutil.which(command):
        raise RuntimeError(f"Required command is unavailable: {command}")


def clean_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(line.rstrip() for line in text.splitlines())
    text = re.sub(r"\n{4,}", "\n\n\n", text)
    return text.strip()


def provenance(job: dict, processor: str) -> str:
    return (
        "---\n"
        f"source_filename: {json.dumps(job['original_filename'], ensure_ascii=False)}\n"
        f"source_sha256: {json.dumps(job['sha256'])}\n"
        f"document_foundry_folder: {json.dumps(job['folder_id'])}\n"
        f"document_foundry_job: {json.dumps(job['id'])}\n"
        f"processor: {json.dumps(processor)}\n"
        "---\n\n"
    )


def plain_to_markdown(job: dict, text: str, processor: str) -> str:
    cleaned = clean_text(text)
    title = Path(job["original_filename"]).stem.replace("_", " ").replace("-", " ").strip()
    pages = [page.strip() for page in cleaned.split("\f")]
    body = [f"# {title or 'Document'}"]
    if len(pages) > 1:
        for number, page in enumerate(pages, start=1):
            body.extend([f"## Page {number}", page or "*No extractable text on this page.*"])
    else:
        body.append(pages[0] if pages else "")
    return provenance(job, processor) + "\n\n".join(body).rstrip() + "\n"


def extract_pdf(source: Path, work: Path, job: dict) -> tuple[str, str, list[str]]:
    require("qpdf")
    require("pdftotext")
    warnings: list[str] = []

    checked = run(["qpdf", "--check", str(source)], accepted={0, 3})
    if checked.returncode == 3:
        warnings.append("qpdf reported recoverable PDF warnings.")

    text_path = work / "extracted.txt"
    run(["pdftotext", "-layout", str(source), str(text_path)])
    text = text_path.read_text(encoding="utf-8", errors="replace")

    if len(re.sub(r"\s+", "", text)) >= 20:
        return text, "pdftotext-layout", warnings

    warnings.append("No usable embedded text was found; OCR fallback was used.")
    require("pdftoppm")
    require("tesseract")
    prefix = work / "ocr-page"
    run(["pdftoppm", "-r", "200", "-png", str(source), str(prefix)])
    images = sorted(
        work.glob("ocr-page-*.png"),
        key=lambda p: int(re.search(r"-(\d+)\.png$", p.name).group(1)),
    )
    if not images:
        raise RuntimeError("OCR fallback produced no page images.")

    pages: list[str] = []
    for image in images:
        pages.append(run(["tesseract", str(image), "stdout"]).stdout.strip())
        image.unlink(missing_ok=True)

    text = "\f".join(pages)
    text_path.write_text(text, encoding="utf-8")
    return text, "tesseract-ocr", warnings


def extract_docx(source: Path, job: dict) -> tuple[str, str, list[str]]:
    document = Document(source)
    out: list[str] = []
    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style = (paragraph.style.name or "").lower()
        match = re.match(r"heading\s+([1-6])", style)
        if match:
            out.append(f"{'#' * int(match.group(1))} {text}")
        elif "list bullet" in style:
            out.append(f"- {text}")
        elif "list number" in style:
            out.append(f"1. {text}")
        else:
            out.append(text)

    for table in document.tables:
        rows = [[cell.text.strip().replace("|", "\\|") for cell in row.cells] for row in table.rows]
        if not rows:
            continue
        width = max(len(row) for row in rows)
        rows = [row + [""] * (width - len(row)) for row in rows]
        out.append("| " + " | ".join(rows[0]) + " |")
        out.append("| " + " | ".join(["---"] * width) + " |")
        for row in rows[1:]:
            out.append("| " + " | ".join(row) + " |")

    body = "\n\n".join(out).strip()
    if not body.startswith("#"):
        body = f"# {Path(job['original_filename']).stem}\n\n{body}".rstrip()
    return body, "python-docx", []


def extract_html(source: Path, job: dict) -> tuple[str, str, list[str]]:
    soup = BeautifulSoup(source.read_text(encoding="utf-8", errors="replace"), "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    body = clean_text(markdownify(str(soup), heading_style="ATX"))
    if not body.startswith("#"):
        body = f"# {Path(job['original_filename']).stem}\n\n{body}".rstrip()
    return body, "beautifulsoup-markdownify", []


def process_job(job_id: str) -> dict:
    job = load_job(job_id)
    root = job_root(job_id)
    source = root / job["artifacts"]["source"]
    work = root / "work"
    output = root / "output"
    logs = root / "logs"
    quarantine = root / "quarantine"
    for directory in (work, output, logs, quarantine):
        directory.mkdir(parents=True, exist_ok=True)

    working_source = work / job["normalized_filename"]
    if not working_source.exists():
        shutil.copy2(source, working_source)
    job["artifacts"]["normalized_source"] = str(working_source.relative_to(root))

    job.update(status="processing", error=None, warnings=[])
    save_job(job)

    try:
        extension = job["extension"]
        extracted = work / "extracted.txt"

        if extension == ".pdf":
            text, processor, warnings = extract_pdf(working_source, work, job)
            markdown = plain_to_markdown(job, text, processor)
            extracted.write_text(text, encoding="utf-8")
        elif extension == ".docx":
            body, processor, warnings = extract_docx(working_source, job)
            markdown = provenance(job, processor) + body.rstrip() + "\n"
            extracted.write_text(body, encoding="utf-8")
        elif extension in {".html", ".htm"}:
            body, processor, warnings = extract_html(working_source, job)
            markdown = provenance(job, processor) + body.rstrip() + "\n"
            extracted.write_text(body, encoding="utf-8")
        elif extension in {".txt", ".md", ".markdown"}:
            text = working_source.read_text(encoding="utf-8", errors="replace")
            processor = "markdown-pass-through" if extension != ".txt" else "text-pass-through"
            warnings = []
            markdown = (
                provenance(job, processor) + text.strip() + "\n"
                if extension != ".txt"
                else plain_to_markdown(job, text, processor)
            )
            extracted.write_text(text, encoding="utf-8")
        else:
            raise RuntimeError(
                f"Unsupported extension: {extension or '(none)'}. "
                "Current support: PDF, DOCX, HTML, Markdown, and plain text."
            )

        markdown_path = output / "document.md"
        markdown_path.write_text(markdown, encoding="utf-8")
        log_path = logs / "pipeline.log"
        log_path.write_text(
            f"status=complete\nprocessor={processor}\nwarnings={len(warnings)}\n",
            encoding="utf-8",
        )
        job.update(
            status="complete",
            processor=processor,
            warnings=warnings,
            artifacts={
                **job["artifacts"],
                "extracted_text": str(extracted.relative_to(root)),
                "markdown": str(markdown_path.relative_to(root)),
                "log": str(log_path.relative_to(root)),
            },
            details={
                "markdown_bytes": markdown_path.stat().st_size,
                "extracted_text_bytes": extracted.stat().st_size,
            },
        )
    except Exception as exc:
        status = "failed"
        if job.get("extension") == ".pdf" and source.is_file():
            quarantined = quarantine / source.name
            shutil.copy2(source, quarantined)
            job["artifacts"]["quarantine"] = str(quarantined.relative_to(root))
            status = "quarantined"
        (logs / "pipeline.log").write_text(
            f"status={status}\nerror={exc}\n",
            encoding="utf-8",
        )
        job.update(status=status, error=str(exc))

    return save_job(job)


def create_job_record(file: UploadFile, folder_id: str, process: bool) -> dict:
    try:
        load_folder(folder_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Folder not found") from exc

    job_id = str(uuid4())
    root = folder_jobs_root(folder_id) / job_id
    for name in ("source", "work", "output", "logs", "quarantine"):
        (root / name).mkdir(parents=True, exist_ok=True)

    original = safe_name(file.filename)
    source = root / "source" / original
    digest = hashlib.sha256()
    size = 0

    with source.open("wb") as target:
        while chunk := file.file.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_UPLOAD_BYTES:
                source.unlink(missing_ok=True)
                shutil.rmtree(root, ignore_errors=True)
                raise HTTPException(status_code=413, detail="Upload exceeds configured size limit")
            digest.update(chunk)
            target.write(chunk)

    timestamp = now()
    job = {
        "id": job_id,
        "folder_id": folder_id,
        "status": "received",
        "original_filename": original,
        "normalized_filename": normalized_name(original),
        "media_type": file.content_type,
        "extension": Path(original).suffix.lower(),
        "size_bytes": size,
        "sha256": digest.hexdigest(),
        "created_at": timestamp,
        "updated_at": timestamp,
        "processor": None,
        "warnings": [],
        "error": None,
        "artifacts": {"source": str(source.relative_to(root))},
        "details": {},
    }
    save_job(job)
    return process_job(job_id) if process else job


def markdown_artifact(job_id: str) -> tuple[dict, Path]:
    try:
        job = load_job(job_id)
        root = job_root(job_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Job not found") from exc

    relative = job.get("artifacts", {}).get("markdown")
    if not relative:
        raise HTTPException(status_code=409, detail="Markdown is not available")

    path = root / relative
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Markdown artifact is missing")
    return job, path


def unique_markdown_name(job: dict, used: set[str]) -> str:
    stem = safe_name(Path(job["original_filename"]).stem)
    candidate = f"{stem}.md"
    if candidate.casefold() in used:
        candidate = f"{stem}__{job['id'][:8]}.md"
    used.add(candidate.casefold())
    return candidate


def delete_file(path: Path) -> None:
    path.unlink(missing_ok=True)


@app.on_event("startup")
def startup() -> None:
    ensure_storage_layout()


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def home() -> str:
    return DASHBOARD_HTML


@app.get("/health")
def health() -> dict:
    folders = list_folder_summaries()
    return {
        "status": "ok",
        "service": "document-foundry",
        "version": __version__,
        "data_root": str(DATA_ROOT),
        "folder_count": len(folders),
        "document_count": sum(folder["document_count"] for folder in folders),
    }


@app.get("/v1/formats")
def formats() -> dict:
    return {"supported_extensions": sorted(SUPPORTED)}


@app.get("/v1/folders")
def get_folders() -> list[dict]:
    return list_folder_summaries()


@app.post("/v1/folders", status_code=201)
def post_folder(payload: FolderPayload) -> dict:
    return folder_summary(create_folder_record(payload.name))


@app.get("/v1/folders/{folder_id}")
def get_folder(folder_id: str) -> dict:
    try:
        return folder_summary(load_folder(folder_id))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Folder not found") from exc


@app.patch("/v1/folders/{folder_id}")
def patch_folder(folder_id: str, payload: FolderPayload) -> dict:
    try:
        folder = load_folder(folder_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Folder not found") from exc
    folder["name"] = payload.name.strip()
    return folder_summary(save_folder(folder))


@app.get("/v1/folders/{folder_id}/jobs")
def get_folder_jobs(folder_id: str, state: FolderState = Query("all")) -> list[dict]:
    return list_folder_jobs(folder_id, state)


@app.post("/v1/folders/{folder_id}/jobs")
def post_folder_job(
    folder_id: str,
    file: UploadFile = File(...),
    process: bool = Query(False),
) -> dict:
    return create_job_record(file, folder_id, process)


@app.post("/v1/folders/{folder_id}/process-unprocessed")
def process_unprocessed(folder_id: str) -> dict:
    jobs = list_folder_jobs(folder_id, "unprocessed")
    results = [process_job(job["id"]) for job in jobs]
    return {
        "folder_id": folder_id,
        "processed_count": len(results),
        "complete_count": sum(job.get("status") == "complete" for job in results),
        "failed_count": sum(job.get("status") != "complete" for job in results),
        "jobs": results,
    }


@app.get("/v1/jobs")
def get_jobs(
    folder_id: str | None = Query(None),
    state: FolderState = Query("all"),
) -> list[dict]:
    if folder_id:
        return list_folder_jobs(folder_id, state)
    jobs: list[dict] = []
    for folder in list_folder_summaries():
        jobs.extend(list_folder_jobs(folder["id"], state))
    jobs.sort(key=lambda job: job.get("created_at", ""), reverse=True)
    return jobs


@app.post("/v1/jobs")
def create_job(
    file: UploadFile = File(...),
    process: bool = Query(True),
    folder_id: str = Query(DEFAULT_FOLDER_ID),
) -> dict:
    return create_job_record(file, folder_id, process)


@app.get("/v1/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    try:
        return load_job(job_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Job not found") from exc


@app.post("/v1/jobs/{job_id}/run")
def rerun_job(job_id: str) -> dict:
    try:
        load_job(job_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Job not found") from exc
    return process_job(job_id)


@app.get("/v1/jobs/{job_id}/source")
def get_source(job_id: str) -> FileResponse:
    try:
        job = load_job(job_id)
        root = job_root(job_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Job not found") from exc
    path = root / job["artifacts"]["source"]
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Source artifact is missing")
    return FileResponse(path, media_type=job.get("media_type") or "application/octet-stream", filename=job["original_filename"])


@app.get("/v1/jobs/{job_id}/markdown")
def get_markdown(job_id: str) -> FileResponse:
    job, path = markdown_artifact(job_id)
    return FileResponse(
        path,
        media_type="text/markdown",
        filename=f"{Path(job['original_filename']).stem}.md",
    )


@app.get("/v1/jobs/{job_id}/markdown/view", response_class=HTMLResponse)
def view_markdown(job_id: str) -> HTMLResponse:
    job, path = markdown_artifact(job_id)
    markdown = path.read_text(encoding="utf-8", errors="replace")
    title = html.escape(job["original_filename"])
    body = html.escape(markdown)
    download_url = f"/v1/jobs/{job['id']}/markdown"
    return HTMLResponse(
        f'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title} — Document Foundry</title>
  <style>
    body {{ margin: 0; font: 16px/1.55 system-ui, sans-serif; color: #17191d; background: #f5f6f8; }}
    header {{ position: sticky; top: 0; display: flex; align-items: center; justify-content: space-between; gap: 1rem; padding: 1rem 1.5rem; border-bottom: 1px solid #d8dce3; background: rgba(255,255,255,.96); }}
    h1 {{ margin: 0; overflow: hidden; font-size: 1rem; text-overflow: ellipsis; white-space: nowrap; }}
    a {{ flex: 0 0 auto; border: 1px solid #20242b; border-radius: .35rem; padding: .55rem .8rem; color: #fff; background: #20242b; text-decoration: none; }}
    main {{ max-width: 1100px; margin: 0 auto; padding: 2rem; }}
    pre {{ margin: 0; padding: 1.5rem; overflow: auto; border: 1px solid #d8dce3; border-radius: .5rem; background: #fff; white-space: pre-wrap; overflow-wrap: anywhere; font: 14px/1.55 ui-monospace, SFMono-Regular, Consolas, monospace; }}
  </style>
</head>
<body>
  <header><h1>{title}</h1><a href="{download_url}">Download Markdown</a></header>
  <main><pre>{body}</pre></main>
</body>
</html>''',
        headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"},
    )


@app.get("/v1/folders/{folder_id}/markdown.zip")
def download_folder_markdown(folder_id: str) -> FileResponse:
    try:
        folder = load_folder(folder_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Folder not found") from exc

    jobs = list_folder_jobs(folder_id, "processed")
    if not jobs:
        raise HTTPException(status_code=409, detail="This folder has no processed documents")

    export_root = DATA_ROOT / ".exports"
    export_root.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        prefix=f"{folder_id}-",
        suffix=".zip",
        dir=export_root,
        delete=False,
    )
    archive_path = Path(handle.name)
    handle.close()

    used: set[str] = set()
    manifest: list[dict] = []
    try:
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for job in jobs:
                try:
                    _, markdown_path = markdown_artifact(job["id"])
                except HTTPException:
                    continue
                archive_name = unique_markdown_name(job, used)
                archive.write(markdown_path, archive_name)
                manifest.append(
                    {
                        "job_id": job["id"],
                        "source_filename": job["original_filename"],
                        "source_sha256": job["sha256"],
                        "processor": job.get("processor"),
                        "markdown_file": archive_name,
                    }
                )

            if not manifest:
                raise HTTPException(status_code=409, detail="No Markdown artifacts are available")

            archive.writestr(
                "manifest.json",
                json.dumps(
                    {
                        "folder_id": folder["id"],
                        "folder_name": folder["name"],
                        "exported_at": now(),
                        "document_count": len(manifest),
                        "documents": manifest,
                    },
                    indent=2,
                    ensure_ascii=False,
                ) + "\n",
            )
    except Exception:
        archive_path.unlink(missing_ok=True)
        raise

    archive_name = f"{safe_name(folder['name']).lower()}-markdown.zip"
    return FileResponse(
        archive_path,
        media_type="application/zip",
        filename=archive_name,
        background=BackgroundTask(delete_file, archive_path),
    )
