"""
POST /repos/{repo_id}/docs/readme  — generate + return README.md
POST /repos/{repo_id}/docs/master  — generate 16-section docs
GET  /repos/{repo_id}/docs/sections — get generated sections
POST /repos/{repo_id}/docs/export  — bulk export (background task)
GET  /repos/{repo_id}/docs/export/status — poll export job
GET  /repos/{repo_id}/docs/export/download — download docs as zip
POST /symbols/{symbol_id}/docs     — generate docstring for one symbol
"""
from __future__ import annotations

import io
import logging
import re
import threading
import zipfile
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy.orm import Session

from auth import get_current_user, get_user_repo, get_user_symbol
from database import get_db
from models import User

logger = logging.getLogger(__name__)

# Two routers — one for /repos, one for /symbols
repos_router = APIRouter(prefix="/repos", tags=["docs"])
symbols_router = APIRouter(prefix="/symbols", tags=["docs"])

STORAGE_ROOT = Path(__file__).parent.parent / "storage"

# ── In-process export job tracker ─────────────────────────────────────────────
_export_jobs: dict[str, dict] = {}
_job_lock = threading.Lock()


# ── POST /repos/{repo_id}/docs/readme ─────────────────────────────────────────

@repos_router.post("/{repo_id}/docs/readme", status_code=200)
def generate_readme_endpoint(
    repo_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Generate and return a README.md for the repository (scoped to owner)."""
    from docgen.readme_gen import generate_repo_readme

    repo = get_user_repo(repo_id, db, current_user)

    try:
        readme = generate_repo_readme(repo.id, db)
    except EnvironmentError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except Exception as exc:
        logger.exception("README generation failed for %s", repo.id)
        raise HTTPException(status_code=500, detail=str(exc))

    # Also persist it
    out_path = STORAGE_ROOT / repo.id / "docs" / "README.md"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(readme, encoding="utf-8")

    return {"repo_id": repo.id, "readme": readme}


# ── POST /repos/{repo_id}/docs/master ─────────────────────────────────────────

@repos_router.post("/{repo_id}/docs/master", status_code=200)
def generate_master_docs_endpoint(
    repo_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Generate complete 16-Section Project Documentation Suite with validation metadata (scoped)."""
    from docgen.master_doc_gen import generate_full_project_documentation

    repo = get_user_repo(repo_id, db, current_user)

    try:
        suite = generate_full_project_documentation(repo.id, db)
        return {
            "repo_id": repo.id,
            "master_readme": suite.master_readme,
            "validation_summary": suite.validation_summary,
            "sections": [
                {
                    "section_number": s.section_number,
                    "title": s.title,
                    "filename": s.filename,
                    "content": s.content,
                    "status": s.status,
                    "has_diagram": s.has_diagram,
                    "warnings": s.warnings,
                }
                for s in suite.sections
            ],
        }
    except Exception as exc:
        logger.exception("Master doc generation failed for %s", repo.id)
        raise HTTPException(status_code=500, detail=str(exc))


# ── POST /repos/{repo_id}/docs/commit-to-repo ─────────────────────────────────

@repos_router.post("/{repo_id}/docs/commit-to-repo", status_code=200)
def commit_docs_to_repo_endpoint(
    repo_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Commit and push generated documentation + README to the repository.
    - For GitHub repos: creates branch 'docs/update-documentation-<id>', commits README + docs,
      pushes to origin, opens PR, and enables auto-merge with zero manual git steps.
    - For Zip uploads: directly commits/applies README + docs to local disk storage.
    """
    from automation.auto_fix_pipeline import commit_docs_to_repo
    from auth import get_user_github_token

    repo = get_user_repo(repo_id, db, current_user)
    token = get_user_github_token(current_user)

    res = commit_docs_to_repo(repo.id, db, user_token=token)
    if res.get("status") == "error":
        raise HTTPException(status_code=500, detail=res.get("message", "Failed to commit docs to repo"))

    return {
        "repo_id": repo.id,
        **res,
    }


# ── GET /repos/{repo_id}/docs/sections ─────────────────────────────────────────

@repos_router.get("/{repo_id}/docs/sections", status_code=200)
def get_doc_sections_endpoint(
    repo_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve existing generated 16 documentation sections if available (scoped)."""
    repo = get_user_repo(repo_id, db, current_user)

    docs_dir = STORAGE_ROOT / repo.id / "docs"
    if not docs_dir.exists():
        return {"repo_id": repo.id, "has_docs": False, "sections": []}

    sections = []
    for md_file in sorted(docs_dir.glob("*.md")):
        if md_file.name in ("README.md", "FULL_PROJECT_DOCUMENTATION.md"):
            continue
        try:
            content = md_file.read_text(encoding="utf-8")
            num_match = re.match(r"^(\d+)_", md_file.name)
            sec_num = int(num_match.group(1)) if num_match else None
            title = md_file.name.replace(".md", "").replace("_", " ").title()
            if num_match:
                title = title[len(num_match.group(0)):].strip().title()

            has_diag = "```mermaid" in content
            sections.append({
                "section_number": sec_num,
                "filename": md_file.name,
                "title": title,
                "content": content,
                "status": "fully_generated",
                "has_diagram": has_diag,
            })
        except Exception:
            pass

    master_content = ""
    full_doc_path = docs_dir / "FULL_PROJECT_DOCUMENTATION.md"
    if full_doc_path.exists():
        master_content = full_doc_path.read_text(encoding="utf-8")

    return {
        "repo_id": repo.id,
        "has_docs": len(sections) > 0 or bool(master_content),
        "master_content": master_content,
        "sections": sections,
    }


# ── POST /symbols/{symbol_id}/docs ────────────────────────────────────────────

@symbols_router.post("/{symbol_id}/docs", status_code=200)
def generate_symbol_doc_endpoint(
    symbol_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Generate a docstring/comment for a single symbol (scoped to symbol repo owner)."""
    from docgen.symbol_doc import generate_symbol_doc

    symbol = get_user_symbol(symbol_id, db, current_user)

    try:
        docstring = generate_symbol_doc(symbol.id, db)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except EnvironmentError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except Exception as exc:
        logger.exception("Symbol doc generation failed for symbol %d", symbol.id)
        raise HTTPException(status_code=500, detail=str(exc))

    return {"symbol_id": symbol.id, "docstring": docstring}


# ── POST /repos/{repo_id}/docs/export ─────────────────────────────────────────

def _run_export(repo_id: str) -> None:
    """Background export job."""
    from database import SessionLocal
    from docgen.exporter import export_repo_docs

    db = SessionLocal()
    try:
        with _job_lock:
            _export_jobs[repo_id] = {"status": "running", "result": None, "error": None}

        result = export_repo_docs(repo_id, db)

        with _job_lock:
            _export_jobs[repo_id] = {
                "status": "done",
                "result": {
                    "total_symbols": result.total_symbols,
                    "documented_symbols": result.documented_symbols,
                    "doc_files": [
                        {"path": f.relative_path, "size": len(f.content)}
                        for f in result.doc_files
                    ],
                    "errors": result.errors,
                },
                "error": None,
            }
    except Exception as exc:
        logger.exception("Export job failed for %s", repo_id)
        with _job_lock:
            _export_jobs[repo_id] = {"status": "error", "result": None, "error": str(exc)}
    finally:
        db.close()


@repos_router.post("/{repo_id}/docs/export", status_code=202)
def trigger_export(
    repo_id: str,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Trigger a background bulk-documentation export job (scoped)."""
    repo = get_user_repo(repo_id, db, current_user)

    with _job_lock:
        current = _export_jobs.get(repo.id, {})
        if current.get("status") == "running":
            return {"repo_id": repo.id, "status": "already_running"}

    background_tasks.add_task(_run_export, repo.id)
    return {
        "repo_id": repo.id,
        "status": "accepted",
        "message": "Documentation export started. Poll /docs/export/status for progress.",
    }


# ── GET /repos/{repo_id}/docs/export/status ───────────────────────────────────

@repos_router.get("/{repo_id}/docs/export/status", status_code=200)
def export_status(
    repo_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Poll the status of a running docs export job (scoped)."""
    repo = get_user_repo(repo_id, db, current_user)
    with _job_lock:
        job = _export_jobs.get(repo.id)
    if job is None:
        return {"repo_id": repo.id, "status": "not_started"}
    return {"repo_id": repo.id, **job}


# ── GET /repos/{repo_id}/docs/download/{fmt} ─────────────────────────────────

@repos_router.get("/{repo_id}/docs/download/{fmt}")
def download_doc_format(
    repo_id: str,
    fmt: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Stream documentation in specified format: md, pdf, or zip bundle (scoped).
    """
    repo = get_user_repo(repo_id, db, current_user)

    docs_dir = STORAGE_ROOT / repo.id / "docs"
    if not docs_dir.exists():
        raise HTTPException(status_code=404, detail="No documentation generated yet. Generate docs first.")

    fmt = fmt.lower()
    if fmt == "pdf":
        file_path = docs_dir / "FULL_PROJECT_DOCUMENTATION.pdf"
        if not file_path.exists():
            raise HTTPException(status_code=404, detail="PDF documentation not generated yet.")
        return FileResponse(
            path=str(file_path),
            media_type="application/pdf",
            filename=f"{repo.name}-documentation.pdf",
        )
    elif fmt == "md":
        file_path = docs_dir / "FULL_PROJECT_DOCUMENTATION.md"
        if not file_path.exists():
            file_path = docs_dir / "README.md"
        if not file_path.exists():
            raise HTTPException(status_code=404, detail="Markdown documentation not generated yet.")
        return FileResponse(
            path=str(file_path),
            media_type="text/markdown",
            filename=f"{repo.name}-documentation.md",
        )
    elif fmt == "zip":
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in sorted(docs_dir.rglob("*")):
                if f.is_file() and f.suffix.lower() in (".md", ".pdf", ".txt"):
                    arc_name = f.relative_to(docs_dir)
                    zf.write(f, arcname=str(arc_name))
        buf.seek(0)
        return StreamingResponse(
            buf,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{repo.name}-docs-bundle.zip"'},
        )
    else:
        raise HTTPException(status_code=400, detail="Invalid format. Supported: md, pdf, zip")


# ── GET /repos/{repo_id}/docs/export/download ─────────────────────────────────

@repos_router.get("/{repo_id}/docs/export/download")
def download_docs(
    repo_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return download_doc_format(repo_id, "zip", current_user, db)
