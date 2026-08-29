"""
gitops/git_ops.py
-----------------
Branch-and-commit helper using GitPython.

Public API
----------
create_branch_and_commit(repo_id, patch, branch_name, commit_message)
    -> BranchResult(branch_name, commit_sha, remote_url, provider)

The function:
  1. Opens the GitPython Repo at storage/<repo_id>.
  2. Creates (or resets) <branch_name> from the default branch HEAD.
  3. Applies the unified diff patch (or full-file content) to the working tree.
  4. Stages + commits all changes.
  5. Pushes the branch to origin using the configured credentials.
  6. Returns structured metadata including the detected remote provider.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

logger = logging.getLogger(__name__)

STORAGE_ROOT = Path(__file__).parent.parent / "storage"

Provider = Literal["github", "unknown"]


# ── Result dataclass ──────────────────────────────────────────────────────────

@dataclass
class BranchResult:
    branch_name: str
    commit_sha: str
    remote_url: str        # sanitised (no embedded token)
    provider: Provider


# ── Provider detection ────────────────────────────────────────────────────────

def _detect_provider(remote_url: str) -> Provider:
    """Infer hosting platform from the remote URL."""
    url = remote_url.lower()
    if "github.com" in url:
        return "github"
    return "unknown"


def _sanitise_url(url: str) -> str:
    """Strip embedded credentials from a URL for logging/returning."""
    return re.sub(r"https?://[^@]+@", "https://", url)


def _inject_credentials(remote_url: str, provider: Provider, token: str | None = None) -> str:
    """
    Return a push-ready URL with credentials embedded.
    Prefers user-specific token when provided; falls back to env vars.
    """
    if "://" not in remote_url:
        # SSH URL — return as-is; credential injection only works for HTTPS
        return remote_url

    if provider == "github":
        gh_token = token or os.environ.get("GITHUB_TOKEN", "")
        if gh_token and remote_url.startswith("https://"):
            return remote_url.replace("https://", f"https://{gh_token}@", 1)

    return remote_url


# ── Diff application ──────────────────────────────────────────────────────────

def _apply_unified_diff(repo_root: Path, diff_text: str) -> None:
    """
    Apply a unified diff to the working tree.
    Tries the system `patch` binary first; falls back to a pure-Python applicator.
    Raises RuntimeError on failure.
    """
    patch_bin = shutil.which("patch")
    if patch_bin:
        import subprocess
        result = subprocess.run(
            [patch_bin, "-p1", "--batch", "--forward"],
            input=diff_text,
            capture_output=True,
            text=True,
            cwd=str(repo_root),
            timeout=15,
        )
        if result.returncode == 0:
            return
        raise RuntimeError(f"patch failed: {result.stderr or result.stdout}")

    # Pure-Python fallback (Windows / no patch binary)
    _apply_diff_python(repo_root, diff_text)


def _apply_diff_python(repo_root: Path, diff_text: str) -> None:
    """Minimal Python unified-diff applicator."""
    import re as _re

    lines = diff_text.splitlines()
    target_file: str | None = None
    hunks: list[tuple[int, list[str]]] = []
    hunk_lines: list[str] = []
    orig_start = 0

    for line in lines:
        if line.startswith("+++ "):
            raw = line[4:].strip()
            if raw.startswith("b/"):
                raw = raw[2:]
            target_file = raw.split("\t")[0]
        elif line.startswith("@@ "):
            if hunk_lines:
                hunks.append((orig_start, hunk_lines))
            m = _re.search(r"-(\d+)(?:,\d+)?", line)
            orig_start = int(m.group(1)) - 1 if m else 0
            hunk_lines = []
        elif not line.startswith("---"):
            hunk_lines.append(line)

    if hunk_lines:
        hunks.append((orig_start, hunk_lines))

    if not target_file:
        raise RuntimeError("Could not determine target file from diff")

    target_path = repo_root / target_file
    if not target_path.exists():
        raise RuntimeError(f"Target file not found in working tree: {target_file}")

    orig_lines = target_path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
    result_lines = list(orig_lines)
    offset = 0

    for hunk_start, hunk in hunks:
        out_pos = hunk_start + offset
        removes: list[str] = []
        adds: list[str] = []
        for hl in hunk:
            if hl.startswith("-"):
                removes.append(hl[1:])
            elif hl.startswith("+"):
                adds.append(hl[1:])
        end_pos = out_pos + len(removes)
        result_lines[out_pos:end_pos] = [
            l if l.endswith("\n") else l + "\n" for l in adds
        ]
        offset += len(adds) - len(removes)

    target_path.write_text("".join(result_lines), encoding="utf-8")


# ── Public API ────────────────────────────────────────────────────────────────

def create_branch_and_commit(
    repo_id: str,
    patch: str,
    branch_name: str,
    commit_message: str,
    *,
    author_name: str = "CodeBrain Bot",
    author_email: str = "codebrain@noreply.local",
    token: str | None = None,
) -> BranchResult:
    """
    Create a new Git branch, apply the diff patch, commit, and push to origin.

    Args:
        repo_id:        Internal repo UUID (maps to storage/<repo_id>).
        patch:          Unified diff string (git format) produced by Phase 6 fixer.
        branch_name:    Name for the new branch (e.g. "codebrain/fix-auth-module").
        commit_message: Git commit message.
        author_name:    Commit author display name.
        author_email:   Commit author email.
        token:          Optional user-specific GitHub token for authentication.

    Returns:
        BranchResult with branch_name, commit_sha, sanitised remote_url, provider.

    Raises:
        RuntimeError:   If the repo storage is missing, git is unavailable,
                        or the push fails.
    """
    try:
        from git import Repo as GitRepo, GitCommandError, Actor
    except ImportError:
        raise RuntimeError("gitpython is not installed — run: pip install gitpython")

    storage_dir = STORAGE_ROOT / repo_id
    if not storage_dir.exists():
        raise RuntimeError(f"Repo storage not found at {storage_dir}. Re-upload the repository.")

    # Resolve repo root (may be a nested subdir for zip-uploaded repos)
    repo_root = storage_dir
    children = [
        c for c in storage_dir.iterdir()
        if c.is_dir() and c.name not in ("__pycache__", ".venv", "faiss.index")
    ]
    if len(children) == 1 and (children[0] / ".git").exists():
        repo_root = children[0]
    elif not (repo_root / ".git").exists():
        raise RuntimeError(
            "No .git directory found in the stored repo. "
            "Only repositories cloned from GitHub support branch/PR creation. "
            "Zip-uploaded repos without a .git directory are not supported."
        )

    git_repo = GitRepo(str(repo_root))

    # Detect provider from origin URL
    try:
        remote_url = git_repo.remotes["origin"].url
    except (IndexError, KeyError, AttributeError):
        remote_url = ""

    provider = _detect_provider(remote_url)
    push_url = _inject_credentials(remote_url, provider, token=token)
    sanitised_url = _sanitise_url(remote_url)

    # Resolve default branch (main / master)
    default_branch = "main"
    try:
        head_ref = git_repo.git.symbolic_ref("refs/remotes/origin/HEAD")
        default_branch = head_ref.split("/")[-1]
    except Exception:
        try:
            default_branch = git_repo.active_branch.name
        except Exception:
            pass

    # Create / reset branch from default HEAD
    try:
        if branch_name in [b.name for b in git_repo.branches]:
            git_repo.git.branch("-D", branch_name)
        git_repo.git.checkout("-b", branch_name, f"origin/{default_branch}")
    except Exception:
        try:
            git_repo.git.checkout("-b", branch_name)
        except Exception as exc:
            raise RuntimeError(f"Could not create branch '{branch_name}': {exc}")

    # Apply the diff
    try:
        _apply_unified_diff(repo_root, patch)
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(f"Failed to apply patch: {exc}")

    # Stage all changes
    git_repo.git.add("-A")

    # Commit
    author = Actor(author_name, author_email)
    commit = git_repo.index.commit(
        commit_message,
        author=author,
        committer=author,
    )
    commit_sha = commit.hexsha

    # Push with credentials
    try:
        git_repo.git.push(push_url, f"{branch_name}:{branch_name}", "--force-with-lease")
    except Exception as exc:
        raise RuntimeError(
            f"Push failed for branch '{branch_name}' to {sanitised_url}: {exc}"
        )

    logger.info(
        "Pushed branch '%s' (commit %s) to %s [%s]",
        branch_name,
        commit_sha[:8],
        sanitised_url,
        provider,
    )

    return BranchResult(
        branch_name=branch_name,
        commit_sha=commit_sha,
        remote_url=sanitised_url,
        provider=provider,
    )


def commit_and_push_documentation(
    repo_id: str,
    docs_dir: Path,
    branch_name: str,
    commit_message: str,
    *,
    author_name: str = "CodeBrain Bot",
    author_email: str = "codebrain@noreply.local",
    token: str | None = None,
) -> BranchResult:
    """
    Create a new Git branch, copy the generated README and docs folder into the repo, commit, and push to origin.
    """
    try:
        from git import Repo as GitRepo, GitCommandError, Actor
    except ImportError:
        raise RuntimeError("gitpython is not installed — run: pip install gitpython")

    storage_dir = STORAGE_ROOT / repo_id
    if not storage_dir.exists():
        raise RuntimeError(f"Repo storage not found at {storage_dir}. Re-upload the repository.")

    repo_root = storage_dir
    children = [
        c for c in storage_dir.iterdir()
        if c.is_dir() and c.name not in ("__pycache__", ".venv", "faiss.index", "docs")
    ]
    if len(children) == 1 and (children[0] / ".git").exists():
        repo_root = children[0]
    elif not (repo_root / ".git").exists():
        raise RuntimeError(
            "No .git directory found in the stored repo. "
            "Only repositories cloned from GitHub support branch/PR creation."
        )

    git_repo = GitRepo(str(repo_root))

    try:
        remote_url = git_repo.remotes["origin"].url
    except (IndexError, KeyError, AttributeError):
        remote_url = ""

    provider = _detect_provider(remote_url)
    push_url = _inject_credentials(remote_url, provider, token=token)
    sanitised_url = _sanitise_url(remote_url)

    default_branch = "main"
    try:
        head_ref = git_repo.git.symbolic_ref("refs/remotes/origin/HEAD")
        default_branch = head_ref.split("/")[-1]
    except Exception:
        try:
            default_branch = git_repo.active_branch.name
        except Exception:
            pass

    try:
        if branch_name in [b.name for b in git_repo.branches]:
            git_repo.git.branch("-D", branch_name)
        git_repo.git.checkout("-b", branch_name, f"origin/{default_branch}")
    except Exception:
        try:
            git_repo.git.checkout("-b", branch_name)
        except Exception as exc:
            raise RuntimeError(f"Could not create branch '{branch_name}': {exc}")

    # Copy README.md to repo root
    readme_src = docs_dir / "README.md"
    if readme_src.exists():
        shutil.copy2(readme_src, repo_root / "README.md")

    # Copy all doc files into repo_root / "docs"
    target_docs = repo_root / "docs"
    target_docs.mkdir(parents=True, exist_ok=True)
    for doc_file in docs_dir.glob("*"):
        if doc_file.is_file():
            shutil.copy2(doc_file, target_docs / doc_file.name)

    git_repo.git.add("-A")

    author = Actor(author_name, author_email)
    commit = git_repo.index.commit(
        commit_message,
        author=author,
        committer=author,
    )
    commit_sha = commit.hexsha

    try:
        git_repo.git.push(push_url, f"{branch_name}:{branch_name}", "--force-with-lease")
    except Exception as exc:
        raise RuntimeError(
            f"Push failed for branch '{branch_name}' to {sanitised_url}: {exc}"
        )

    logger.info(
        "Pushed docs branch '%s' (commit %s) to %s [%s]",
        branch_name,
        commit_sha[:8],
        sanitised_url,
        provider,
    )

    return BranchResult(
        branch_name=branch_name,
        commit_sha=commit_sha,
        remote_url=sanitised_url,
        provider=provider,
    )
