"""
POST /repos/upload  — accepts a zip file
POST /repos/github  — accepts a GitHub URL + optional token
GET  /repos/        — list authenticated user's repositories
GET  /repos/{repo_id}/files — returns the file tree (scoped)
DELETE /repos/{repo_id}     — deletes a repository (scoped)
"""
import logging
import os
import re
import shutil
import uuid
import zipfile
from pathlib import Path
from typing import Optional

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

try:
    from git import Repo as GitRepo, GitCommandError, InvalidGitRepositoryError
except ImportError:
    GitRepo = None  # type: ignore

from auth import get_current_user, get_user_github_token, get_user_repo
from database import get_db
from file_walker import walk_repo
from gitops.pr_client import _extract_owner_repo
from models import Repo, RepoFile, User
from routers.pipeline import run_pipeline

logger = logging.getLogger(__name__)

STORAGE_ROOT = Path(__file__).parent.parent / "storage"
STORAGE_ROOT.mkdir(parents=True, exist_ok=True)

router = APIRouter(prefix="/repos", tags=["repos"])


# ──────────────────────────────────────────────
# Shared helpers
# ──────────────────────────────────────────────

def _create_repo(db: Session, name: str, source_type: str, user_id: str) -> Repo:
    repo = Repo(
        id=str(uuid.uuid4()),
        user_id=user_id,
        name=name,
        source_type=source_type,
        pipeline_status="CLONING",
    )
    db.add(repo)
    db.flush()  # get the id without committing
    return repo


def _ingest_files(db: Session, repo: Repo, repo_root: Path) -> None:
    """Walk repo_root and insert RepoFile rows."""
    for file_info in walk_repo(repo_root):
        rf = RepoFile(
            id=str(uuid.uuid4()),
            repo_id=repo.id,
            path=file_info["path"],
            language=file_info["language"],
            size=file_info["size"],
            content_hash=file_info["content_hash"],
        )
        db.add(rf)
    db.commit()


# ──────────────────────────────────────────────
# POST /repos/upload
# ──────────────────────────────────────────────

@router.post("/upload", status_code=201)
async def upload_repo(
    file: UploadFile = File(...),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Accept a zip archive and extract it as a new repository for current_user."""
    if not file.filename or not file.filename.endswith(".zip"):
        raise HTTPException(status_code=400, detail="Only .zip files are accepted.")

    # Abuse protection checks
    from rate_limiter import check_user_repo_limit, check_and_record_user_pipeline_run
    check_user_repo_limit(current_user.id, db)
    check_and_record_user_pipeline_run(current_user.id)

    repo_name = Path(file.filename).stem
    repo = _create_repo(db, name=repo_name, source_type="upload", user_id=current_user.id)

    repo_dir = STORAGE_ROOT / repo.id
    repo_dir.mkdir(parents=True, exist_ok=True)
    zip_path = repo_dir / "upload.zip"

    try:
        # Stream upload to disk
        content = await file.read()
        zip_path.write_bytes(content)

        with zipfile.ZipFile(zip_path, "r") as zf:
            # Security: strip any absolute paths / path traversal
            for member in zf.namelist():
                member_path = Path(member)
                if member_path.is_absolute() or ".." in member_path.parts:
                    raise HTTPException(status_code=400, detail=f"Unsafe path in zip: {member}")
            zf.extractall(repo_dir)

        zip_path.unlink(missing_ok=True)

        # Some zips nest everything inside a single top-level folder; detect & unwrap
        children = list(repo_dir.iterdir())
        if len(children) == 1 and children[0].is_dir():
            repo_root = children[0]
        else:
            repo_root = repo_dir

        _ingest_files(db, repo, repo_root)

    except zipfile.BadZipFile:
        shutil.rmtree(repo_dir, ignore_errors=True)
        db.rollback()
        raise HTTPException(status_code=400, detail="Invalid or corrupted zip file.")
    except Exception as exc:
        shutil.rmtree(repo_dir, ignore_errors=True)
        db.rollback()
        raise HTTPException(status_code=500, detail=str(exc))

    # Detect CI workflows if any exist
    from automation.ci_setup import detect_ci_workflows
    ci_info = detect_ci_workflows(repo.id, db)

    # Kick off the auto-pipeline in background
    background_tasks.add_task(run_pipeline, repo.id)

    file_count = db.query(RepoFile).filter(RepoFile.repo_id == repo.id).count()
    return {
        "repo_id": repo.id,
        "name": repo.name,
        "source_type": repo.source_type,
        "file_count": file_count,
        "pipeline_status": "PARSING",
        "detected_ci": ci_info["detected_ci"],
        "detected_ci_files": ci_info["detected_ci_files"],
        "needs_ci_setup": ci_info["needs_ci_setup"],
    }


# ──────────────────────────────────────────────
# POST /repos/github
# ──────────────────────────────────────────────

class GithubCloneRequest(BaseModel):
    url: str
    access_token: Optional[str] = None


@router.post("/github", status_code=201)
def clone_github_repo(
    body: GithubCloneRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Clone a GitHub repository and ingest its files for current_user."""
    if GitRepo is None:
        raise HTTPException(status_code=500, detail="gitpython is not installed.")

    url = body.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="url must not be empty.")

    # Abuse protection checks
    from rate_limiter import (
        check_user_repo_limit,
        check_and_record_user_pipeline_run,
        ensure_github_rate_limit_available,
        GitHubRateLimitExceededError,
    )
    check_user_repo_limit(current_user.id, db)
    check_and_record_user_pipeline_run(current_user.id)

    # 1. Resolve user token (body override -> current user encrypted token -> env fallback)
    user_token = body.access_token or get_user_github_token(current_user)
    if not user_token:
        env_token = os.environ.get("GITHUB_TOKEN", "").strip()
        if env_token and not env_token.startswith("your_"):
            user_token = env_token

    # 2. Check GitHub API rate limit for this user
    if user_token:
        try:
            ensure_github_rate_limit_available(user_token)
        except GitHubRateLimitExceededError as rle:
            raise HTTPException(
                status_code=429,
                detail=f"GitHub API rate limit is low ({rle.remaining}/{rle.limit} remaining). Please wait until quota resets at {rle.reset_datetime.strftime('%H:%M:%S UTC')}.",
            )

    # 3. Extract owner/repo and perform Pre-Flight Access Check against GitHub API
    owner, repo_slug = None, None
    try:
        owner, repo_slug = _extract_owner_repo(url)
    except Exception:
        pass

    if owner and repo_slug:
        gh_headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if user_token:
            gh_headers["Authorization"] = f"Bearer {user_token}"

        try:
            with httpx.Client(timeout=15) as client:
                check_resp = client.get(f"https://api.github.com/repos/{owner}/{repo_slug}", headers=gh_headers)
            if check_resp.status_code in (401, 403, 404):
                raise HTTPException(
                    status_code=400,
                    detail="You don't have access to this repository, or it doesn't exist.",
                )
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("Pre-flight check network warning for %s/%s: %s", owner, repo_slug, exc)

    # 3. Construct authenticated clone URL
    clone_url = url
    if user_token and url.startswith("https://"):
        # Strip any existing credentials before injecting
        clean_http = re.sub(r"https?://[^@]+@", "https://", url)
        clone_url = clean_http.replace("https://", f"https://{user_token}@", 1)

    # Derive a human-readable repo name from the URL
    repo_name = (repo_slug or url.rstrip("/").split("/")[-1]).removesuffix(".git")

    repo = _create_repo(db, name=repo_name, source_type="github", user_id=current_user.id)
    repo_dir = STORAGE_ROOT / repo.id
    repo_dir.mkdir(parents=True, exist_ok=True)

    try:
        GitRepo.clone_from(clone_url, str(repo_dir), depth=1)
        _ingest_files(db, repo, repo_dir)
    except GitCommandError as exc:
        shutil.rmtree(repo_dir, ignore_errors=True)
        db.rollback()
        # Sanitize exception message to ensure no tokens leak into response
        sanitized_err = re.sub(r"https?://[^@]+@", "https://***@", str(exc))
        raise HTTPException(status_code=400, detail=f"Git clone failed: {sanitized_err}")
    except Exception as exc:
        shutil.rmtree(repo_dir, ignore_errors=True)
        db.rollback()
        sanitized_err = re.sub(r"https?://[^@]+@", "https://***@", str(exc))
        raise HTTPException(status_code=500, detail=sanitized_err)

    # Detect CI workflows if any exist
    from automation.ci_setup import detect_ci_workflows
    ci_info = detect_ci_workflows(repo.id, db)

    # Kick off the auto-pipeline in background
    background_tasks.add_task(run_pipeline, repo.id)

    file_count = db.query(RepoFile).filter(RepoFile.repo_id == repo.id).count()
    return {
        "repo_id": repo.id,
        "name": repo.name,
        "source_type": repo.source_type,
        "file_count": file_count,
        "pipeline_status": "PARSING",
        "detected_ci": ci_info["detected_ci"],
        "detected_ci_files": ci_info["detected_ci_files"],
        "needs_ci_setup": ci_info["needs_ci_setup"],
    }


# ──────────────────────────────────────────────
# GET /repos — list current user's repos
# ──────────────────────────────────────────────

@router.get("/", status_code=200)
def list_repos(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List all repositories owned by the current authenticated user."""
    import json
    repos = (
        db.query(Repo)
        .filter(Repo.user_id == current_user.id)
        .order_by(Repo.created_at.desc())
        .all()
    )
    res = []
    for r in repos:
        ci_files = []
        if r.detected_ci_files:
            try:
                ci_files = json.loads(r.detected_ci_files)
            except Exception:
                ci_files = []
        res.append({
            "repo_id": r.id,
            "name": r.name,
            "source_type": r.source_type,
            "created_at": r.created_at.isoformat(),
            "file_count": len(r.files),
            "pipeline_status": r.pipeline_status,
            "detected_ci": r.detected_ci,
            "detected_ci_files": ci_files,
            "needs_ci_setup": r.needs_ci_setup,
        })
    return res


# ──────────────────────────────────────────────
# POST /repos/{repo_id}/setup-ci (Propose CI PR)
# ──────────────────────────────────────────────

@router.post("/{repo_id}/setup-ci", status_code=201, summary="Propose GitHub Actions CI workflow via Pull Request")
def setup_ci_endpoint(
    repo_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Generate a tailored GitHub Actions CI workflow for this repository and
    open a proposal Pull Request on GitHub for user review. (Does NOT auto-merge).
    """
    from automation.ci_setup import create_ci_setup_pr
    repo = get_user_repo(repo_id, db, current_user)

    if repo.source_type != "github":
        raise HTTPException(
            status_code=400,
            detail="CI setup via Pull Request is only supported for GitHub repositories.",
        )

    from rate_limiter import (
        ensure_github_rate_limit_available,
        check_and_record_user_pipeline_run,
        GitHubRateLimitExceededError,
    )
    check_and_record_user_pipeline_run(current_user.id)
    user_token = get_user_github_token(current_user)
    if user_token:
        try:
            ensure_github_rate_limit_available(user_token)
        except GitHubRateLimitExceededError as rle:
            raise HTTPException(
                status_code=429,
                detail=f"GitHub API rate limit is low ({rle.remaining}/{rle.limit} remaining). Please wait until quota resets at {rle.reset_datetime.strftime('%H:%M:%S UTC')}.",
            )

    try:
        result = create_ci_setup_pr(repo, db, current_user)
        return {"repo_id": repo.id, **result}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.exception("Error proposing CI workflow PR for repo %s: %s", repo.id, exc)
        raise HTTPException(status_code=500, detail=f"Failed to create CI setup PR: {exc}")


# ──────────────────────────────────────────────
# GET /repos/{repo_id}/files
# ──────────────────────────────────────────────

@router.get("/{repo_id}/files", status_code=200)
def get_repo_files(
    repo_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return the file tree for a repository as JSON (scoped to owner)."""
    repo = get_user_repo(repo_id, db, current_user)

    files = (
        db.query(RepoFile)
        .filter(RepoFile.repo_id == repo_id)
        .order_by(RepoFile.path)
        .all()
    )

    # Build a nested tree structure
    tree: dict = {"name": repo.name, "type": "directory", "children": {}}

    for rf in files:
        parts = rf.path.split("/")
        node = tree["children"]
        for part in parts[:-1]:
            if part not in node:
                node[part] = {"name": part, "type": "directory", "children": {}}
            node = node[part]["children"]
        filename = parts[-1]
        node[filename] = {
            "name": filename,
            "type": "file",
            "path": rf.path,
            "language": rf.language,
            "size": rf.size,
        }

    def _flatten(node: dict) -> dict:
        """Convert dict-of-children to list-of-children (sorted: dirs first)."""
        if node.get("type") == "file":
            return node
        children_raw = node.get("children", {})
        children = [_flatten(v) for v in children_raw.values()]
        children.sort(key=lambda c: (0 if c["type"] == "directory" else 1, c["name"]))
        return {k: v for k, v in node.items() if k != "children"} | {"children": children}

    return {
        "repo_id": repo.id,
        "name": repo.name,
        "source_type": repo.source_type,
        "tree": _flatten(tree),
        "total_files": len(files),
    }


# ──────────────────────────────────────────────
# DELETE /repos/{repo_id}
# ──────────────────────────────────────────────

@router.delete("/{repo_id}", status_code=200)
def delete_repo(
    repo_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete a repository, its files, symbols, and disk storage (scoped to owner)."""
    from models import Symbol

    repo = get_user_repo(repo_id, db, current_user)

    # 1. Delete symbols
    db.query(Symbol).filter(Symbol.repo_id == repo_id).delete(synchronize_session=False)

    # 2. Delete files
    db.query(RepoFile).filter(RepoFile.repo_id == repo_id).delete(synchronize_session=False)

    # 3. Delete repo record
    db.delete(repo)
    db.commit()

    # 4. Remove on-disk storage
    repo_dir = STORAGE_ROOT / repo_id
    if repo_dir.exists():
        shutil.rmtree(repo_dir, ignore_errors=True)

    # 5. Clear status from memory if present
    try:
        from routers.embeddings import _embed_status, _status_lock
        with _status_lock:
            _embed_status.pop(repo_id, None)
    except Exception:
        pass

    return {"status": "deleted", "repo_id": repo_id}
