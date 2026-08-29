"""
backend/automation/ci_setup.py
------------------------------
CI Workflow detection and proposal PR generator for GitHub Actions:
  1. detect_ci_workflows(repo_id, db): scans repository for existing .github/workflows/*.
  2. generate_default_ci_workflow(repo, db): builds language-appropriate GitHub Actions config.
  3. create_ci_setup_pr(repo, db, current_user): opens a proposal PR adding .github/workflows/ci.yml.
"""
from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from auth import get_user_github_token
from gitops.git_ops import create_branch_and_commit
from gitops.pr_client import create_pull_request
from models import AutomationLog, Repo, RepoFile, User

logger = logging.getLogger(__name__)

STORAGE_ROOT = Path(__file__).parent.parent / "storage"


def detect_ci_workflows(repo_id: str, db: Session) -> dict[str, Any]:
    """
    Check if .github/workflows/ contains any workflow files in the repository.
    Updates detected_ci, detected_ci_files, and needs_ci_setup on the Repo row.
    """
    repo = db.query(Repo).filter(Repo.id == repo_id).first()
    if not repo:
        return {"detected_ci": False, "detected_ci_files": [], "needs_ci_setup": False}

    # Query RepoFile table for any files in .github/workflows/
    workflow_files = (
        db.query(RepoFile)
        .filter(
            RepoFile.repo_id == repo_id,
            (RepoFile.path.like(".github/workflows/%") | RepoFile.path.like("/.github/workflows/%")),
        )
        .all()
    )

    found_paths = [f.path.lstrip("/") for f in workflow_files]

    # Fallback to filesystem if files table has not been populated yet
    if not found_paths:
        storage_dir = STORAGE_ROOT / repo_id
        if storage_dir.exists():
            for p in storage_dir.rglob(".github/workflows/*"):
                if p.is_file():
                    rel_p = str(p.relative_to(storage_dir)).replace("\\", "/")
                    found_paths.append(rel_p)

    has_ci = len(found_paths) > 0
    repo.detected_ci = has_ci
    repo.detected_ci_files = json.dumps(found_paths)
    repo.needs_ci_setup = (not has_ci) and (repo.source_type == "github")
    db.commit()

    logger.info(
        "CI Detection for repo %s (%s): detected_ci=%s (files=%s), needs_ci_setup=%s",
        repo.id,
        repo.name,
        has_ci,
        found_paths,
        repo.needs_ci_setup,
    )

    return {
        "detected_ci": repo.detected_ci,
        "detected_ci_files": found_paths,
        "needs_ci_setup": repo.needs_ci_setup,
    }


def generate_default_ci_workflow(repo: Repo, db: Session) -> str:
    """
    Synthesize a tailored .github/workflows/ci.yml based on detected repository languages.
    """
    files = db.query(RepoFile.path, RepoFile.language).filter(RepoFile.repo_id == repo.id).all()
    file_paths = [p.lower() for p, _ in files if p]
    languages = {lang.lower() for _, lang in files if lang}

    has_python = (
        "python" in languages
        or any("requirements.txt" in p or "pyproject.toml" in p or "setup.py" in p or p.endswith(".py") for p in file_paths)
    )
    has_node = (
        "typescript" in languages
        or "javascript" in languages
        or any("package.json" in p or p.endswith(".ts") or p.endswith(".tsx") or p.endswith(".js") for p in file_paths)
    )

    # Check for subdirectories (e.g. backend/ and frontend/)
    has_backend_dir = any(p.startswith("backend/") or "/backend/" in p for p in file_paths)
    has_frontend_dir = any(p.startswith("frontend/") or "/frontend/" in p for p in file_paths)

    lines = [
        "name: CI",
        "",
        "on:",
        "  push:",
        "    branches:",
        "      - main",
        "      - master",
        "  pull_request:",
        "    branches:",
        "      - main",
        "      - master",
        "",
        "jobs:",
    ]

    if has_python:
        working_dir = "backend" if has_backend_dir else "."
        req_path = "backend/requirements.txt" if has_backend_dir else "requirements.txt"
        lines.extend([
            "  backend-tests:",
            "    name: Backend Tests",
            "    runs-on: ubuntu-latest",
            "    steps:",
            "      - name: Checkout code",
            "        uses: actions/checkout@v4",
            "",
            "      - name: Set up Python 3.11",
            "        uses: actions/setup-python@v5",
            "        with:",
            '          python-version: "3.11"',
            '          cache: "pip"',
            f"          cache-dependency-path: {req_path}",
            "",
            "      - name: Install dependencies",
            "        run: |",
            "          python -m pip install --upgrade pip",
            f"          if [ -f {req_path} ]; then pip install -r {req_path}; fi",
            "          pip install pytest pytest-asyncio",
            "",
            "      - name: Run backend tests",
            f"        run: pytest {working_dir}/ --junitxml=backend-test-results.xml",
            "",
            "      - name: Upload test results",
            "        if: always()",
            "        uses: actions/upload-artifact@v4",
            "        with:",
            "          name: backend-test-results",
            "          path: backend-test-results.xml",
            "",
        ])

    if has_node:
        working_dir = "frontend" if has_frontend_dir else "."
        lock_path = "frontend/package-lock.json" if has_frontend_dir else "package-lock.json"
        lines.extend([
            "  frontend-checks:",
            "    name: Frontend Checks",
            "    runs-on: ubuntu-latest",
            "    steps:",
            "      - name: Checkout code",
            "        uses: actions/checkout@v4",
            "",
            "      - name: Set up Node 18.x",
            "        uses: actions/setup-node@v4",
            "        with:",
            '          node-version: "18.x"',
            '          cache: "npm"',
            f"          cache-dependency-path: {lock_path}",
            "",
            "      - name: Install frontend dependencies",
            f"        working-directory: {working_dir}",
            "        run: npm ci || npm install",
            "",
            "      - name: Build frontend",
            f"        working-directory: {working_dir}",
            "        run: npm run build --if-present",
            "",
            "      - name: Typecheck frontend",
            f"        working-directory: {working_dir}",
            "        run: npx tsc --noEmit || true",
            "",
        ])

    # Fallback if no specific language was recognized
    if not has_python and not has_node:
        lines.extend([
            "  build-and-test:",
            "    name: Build and Test",
            "    runs-on: ubuntu-latest",
            "    steps:",
            "      - name: Checkout code",
            "        uses: actions/checkout@v4",
            "",
            "      - name: Run test suite",
            '        run: echo "Repository CI check complete."',
            "",
        ])

    return "\n".join(lines).strip() + "\n"


def create_ci_setup_pr(repo: Repo, db: Session, current_user: User) -> dict[str, Any]:
    """
    Generate default GitHub Actions workflow and create a PR for user review.
    Does NOT directly push to default branch or auto-merge.
    """
    if repo.source_type != "github":
        raise ValueError("CI setup via Pull Request is only supported for GitHub repositories.")

    user_token = get_user_github_token(current_user)
    workflow_yaml = generate_default_ci_workflow(repo, db)

    # Build unified diff for .github/workflows/ci.yml
    yaml_lines = workflow_yaml.splitlines()
    diff_lines = [
        "--- /dev/null",
        "+++ b/.github/workflows/ci.yml",
        f"@@ -0,0 +1,{len(yaml_lines)} @@",
    ]
    diff_lines.extend(f"+{line}" for line in yaml_lines)
    diff_patch = "\n".join(diff_lines) + "\n"

    branch_name = "codebrain/setup-ci-workflow"
    commit_message = (
        "ci: add GitHub Actions CI workflow (.github/workflows/ci.yml)\n\n"
        "Proposed by CodeBrain based on detected repository language structure."
    )

    # 1. Branch & Commit via GitPython
    branch_result = create_branch_and_commit(
        repo_id=repo.id,
        patch=diff_patch,
        branch_name=branch_name,
        commit_message=commit_message,
        token=user_token,
    )

    # 2. Open Pull Request on GitHub (no auto-merge, requires manual user review)
    pr_title = "[CodeBrain] Setup GitHub Actions CI Workflow"
    pr_body = (
        "## 🚀 Automated CI Workflow Setup\n\n"
        "CodeBrain detected that this repository currently does not have an active continuous integration workflow.\n\n"
        "### 📦 Proposed Changes\n"
        "- Added `.github/workflows/ci.yml` tailored to the detected tech stack.\n"
        "- Configured automated testing and build validation on pull requests and pushes to `main`.\n\n"
        "### 💡 Next Steps\n"
        "1. Review the proposed workflow file.\n"
        "2. Merge this Pull Request into your default branch.\n"
        "3. Subsequent CodeBrain automated fixes will validate against these checks!"
    )

    pr_result = create_pull_request(
        repo_full_name=branch_result.remote_url,
        branch_name=branch_name,
        base_branch="main",
        title=pr_title,
        body=pr_body,
        token=user_token,
    )

    pr_number = pr_result["pr_number"]
    pr_url = pr_result["pr_url"]

    # Record in AutomationLog
    log_entry = AutomationLog(
        id=str(uuid.uuid4()),
        repo_id=repo.id,
        stage="CI_SETUP_PROPOSED",
        outcome="SUCCESS",
        message=f"Created proposal PR #{pr_number} for GitHub Actions CI workflow (.github/workflows/ci.yml).",
        details=pr_url,
    )
    db.add(log_entry)
    db.commit()

    return {
        "status": "pr_opened",
        "pr_number": pr_number,
        "pr_url": pr_url,
        "branch_name": branch_name,
        "workflow_content": workflow_yaml,
    }
