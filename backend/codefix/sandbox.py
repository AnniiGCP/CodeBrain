"""
codefix/sandbox.py
------------------
Sandboxed test runner — applies a patch to a throwaway copy of the repo
in a temp directory and runs the auto-detected test suite.

No Docker dependency — uses subprocess + tempfile for isolation.
Runtime is hard-capped at 60 seconds.

Public API
----------
validate_patch(repo_id, file_path, patched_content, db) -> ValidationResult
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

STORAGE_ROOT = Path(__file__).parent.parent / "storage"
_TIMEOUT_S = 60


@dataclass
class ValidationResult:
    passed: bool
    test_command: str
    output: str          # combined stdout + stderr
    exit_code: int
    error: str = ""      # set if sandbox itself failed (e.g. no test runner found)


# ── Test runner detection ─────────────────────────────────────────────────────

def _detect_test_command(repo_root: Path) -> str | None:
    """
    Heuristic: inspect the repo root for well-known test config files
    and return the appropriate test command string.
    """
    # Quote the python executable if it contains spaces (common in venvs on Windows)
    py = f'"{sys.executable}"' if " " in sys.executable else sys.executable
    checks: list[tuple[str, str]] = [
        # Python
        ("pytest.ini", f"{py} -m pytest -x -q"),
        ("setup.cfg", f"{py} -m pytest -x -q"),
        ("pyproject.toml", f"{py} -m pytest -x -q"),
        ("conftest.py", f"{py} -m pytest -x -q"),
        # JavaScript / TypeScript
        ("package.json", "npm test -- --watchAll=false"),
        # Java Maven
        ("pom.xml", "mvn test -q"),
        # Java Gradle
        ("build.gradle", "gradle test -q"),
        ("build.gradle.kts", "gradle test -q"),
        # Go
        ("go.mod", "go test ./..."),
        # Rust
        ("Cargo.toml", "cargo test -q"),
    ]
    for filename, cmd in checks:
        if (repo_root / filename).exists():
            return cmd

    # Fallback: if there are any .py files with test_ prefix, try pytest
    if list(repo_root.rglob("test_*.py")):
        return f"{py} -m pytest -x -q"

    return None


# ── Patch applicator ──────────────────────────────────────────────────────────

def _apply_direct_content(sandbox_root: Path, file_path: str, patched_content: str) -> None:
    """
    Write patched_content directly to the file — used when a unified diff
    is not available but the caller already has the full new file content.
    """
    target = sandbox_root / file_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(patched_content, encoding="utf-8", errors="replace")


def _apply_unified_diff(sandbox_root: Path, diff_text: str) -> tuple[bool, str]:
    """
    Apply a unified diff using the system `patch` command.
    Returns (success, error_message).
    """
    patch_bin = shutil.which("patch")
    if not patch_bin:
        # patch not available on Windows by default — apply manually
        return _apply_diff_manually(sandbox_root, diff_text)

    try:
        result = subprocess.run(
            [patch_bin, "-p1", "--batch", "--forward"],
            input=diff_text,
            capture_output=True,
            text=True,
            cwd=str(sandbox_root),
            timeout=10,
        )
        if result.returncode == 0:
            return True, ""
        return False, result.stderr or result.stdout
    except subprocess.TimeoutExpired:
        return False, "patch command timed out"
    except Exception as exc:
        return False, str(exc)


def _apply_diff_manually(sandbox_root: Path, diff_text: str) -> tuple[bool, str]:
    """
    Robust pure-Python unified diff applicator (works on Windows and without patch binary).
    Handles single-file and multi-file diffs, fuzzy context matching, and line offset tolerances.
    """
    import re

    lines = diff_text.splitlines()

    # Split into file sections
    file_diffs: list[dict] = []
    current_diff: dict | None = None

    for line in lines:
        if line.startswith("--- "):
            if current_diff and current_diff.get("target"):
                file_diffs.append(current_diff)
            raw_orig = line[4:].strip().split("\t")[0]
            if raw_orig.startswith("a/"):
                raw_orig = raw_orig[2:]
            current_diff = {"orig": raw_orig, "target": None, "hunk_text": []}
        elif line.startswith("+++ "):
            if current_diff is not None:
                raw_target = line[4:].strip().split("\t")[0]
                if raw_target.startswith("b/"):
                    raw_target = raw_target[2:]
                current_diff["target"] = raw_target
        elif current_diff is not None:
            current_diff["hunk_text"].append(line)

    if current_diff and current_diff.get("target"):
        file_diffs.append(current_diff)

    if not file_diffs:
        return False, "No valid unified diff headers (--- and +++) found."

    for fd in file_diffs:
        target_name = fd["target"] or fd["orig"]
        if not target_name:
            continue

        target_path = sandbox_root / target_name
        if not target_path.exists():
            # Try finding the file by basename if relative path differs
            matches = list(sandbox_root.rglob(Path(target_name).name))
            if matches:
                target_path = matches[0]
            else:
                return False, f"Target file not found in repo: {target_name}"

        try:
            orig_text = target_path.read_text(encoding="utf-8", errors="replace")
        except Exception as exc:
            return False, f"Could not read {target_name}: {exc}"

        orig_lines = orig_text.splitlines(keepends=True)
        hunk_lines_list = fd["hunk_text"]

        # Parse hunks for this file
        hunks: list[tuple[int, list[str]]] = []
        current_hunk: list[str] = []
        old_start = 1

        for hl in hunk_lines_list:
            if hl.startswith("@@ "):
                if current_hunk:
                    hunks.append((old_start, current_hunk))
                m = re.search(r"-(\d+)(?:,\d+)?", hl)
                old_start = int(m.group(1)) if m else 1
                current_hunk = []
            elif current_hunk is not None and (hl.startswith((" ", "-", "+", "\\")) or not hl):
                current_hunk.append(hl)

        if current_hunk:
            hunks.append((old_start, current_hunk))

        if not hunks:
            return False, f"No @@ hunks found for {target_name}"

        result_lines = list(orig_lines)

        # Apply hunks in reverse order (bottom to top)
        for old_start, hunk in reversed(hunks):
            old_hunk_lines = [
                l[1:] if l.startswith((" ", "-")) else ("" if not l else l)
                for l in hunk
                if not l.startswith("+") and not l.startswith("\\")
            ]
            new_hunk_lines = [
                l[1:] if l.startswith((" ", "+")) else ("" if not l else l)
                for l in hunk
                if not l.startswith("-") and not l.startswith("\\")
            ]

            old_norm = [l.rstrip("\r\n") for l in old_hunk_lines]
            file_norm = [l.rstrip("\r\n") for l in result_lines]

            pos = max(0, old_start - 1)
            n = len(old_norm)
            matched_pos: int | None = None

            # 1. Exact position
            if 0 <= pos <= len(file_norm) - n and file_norm[pos : pos + n] == old_norm:
                matched_pos = pos
            else:
                # 2. Search anywhere in the file
                for i in range(len(file_norm) - n + 1):
                    if file_norm[i : i + n] == old_norm:
                        matched_pos = i
                        break

            # 3. Fallback: match by '-' (removed) lines alone
            if matched_pos is None:
                rem_lines = [l[1:].rstrip("\r\n") for l in hunk if l.startswith("-")]
                if rem_lines:
                    rn = len(rem_lines)
                    for i in range(len(file_norm) - rn + 1):
                        if file_norm[i : i + rn] == rem_lines:
                            matched_pos = i
                            n = rn
                            new_hunk_lines = [l[1:] for l in hunk if l.startswith("+")]
                            break

            # 4. Fallback: fuzzy whitespace stripped match
            if matched_pos is None:
                old_stripped = [l.strip() for l in old_hunk_lines if l.strip()]
                sn = len(old_stripped)
                for i in range(len(file_norm) - sn + 1):
                    cand = [l.strip() for l in file_norm[i : i + sn] if l.strip()]
                    if cand == old_stripped:
                        matched_pos = i
                        n = sn
                        break

            if matched_pos is None:
                return False, f"Could not locate matching context in {target_name} for hunk @@ -{old_start}..."

            # Detect line ending from original file
            eol = "\r\n" if orig_text.count("\r\n") > orig_text.count("\n") // 2 else "\n"
            formatted_new = [
                (l.rstrip("\r\n") + eol) for l in new_hunk_lines
            ]
            result_lines[matched_pos : matched_pos + n] = formatted_new

        try:
            target_path.write_text("".join(result_lines), encoding="utf-8")
        except Exception as exc:
            return False, f"Could not write patched content to {target_name}: {exc}"

    return True, ""


# ── Public API ────────────────────────────────────────────────────────────────

def validate_patch(
    repo_id: str,
    file_path: str,
    patched_content: str,   # the full new file content (already patched)
    db,
    test_command: str | None = None,
) -> ValidationResult:
    """
    1. Copy the repo's storage dir to a temp sandbox.
    2. Overwrite `file_path` with `patched_content`.
    3. Auto-detect (or use provided) test command.
    4. Run tests, return ValidationResult.
    """
    from models import Repo

    repo = db.query(Repo).filter(Repo.id == repo_id).first()
    if not repo:
        return ValidationResult(
            passed=False, test_command="", output="", exit_code=-1,
            error=f"Repo {repo_id} not found",
        )

    # Locate repo source on disk
    storage_dir = STORAGE_ROOT / repo_id
    if not storage_dir.exists():
        return ValidationResult(
            passed=False, test_command="", output="", exit_code=-1,
            error="Repo source not found on disk. Re-upload the repository.",
        )

    # Find the actual repo root (may be a nested subdir if uploaded as zip)
    repo_root = storage_dir
    children = [c for c in storage_dir.iterdir() if c.is_dir() and c.name not in ("docs", "faiss.index")]
    if len(children) == 1:
        repo_root = children[0]

    with tempfile.TemporaryDirectory(prefix="codefix_sandbox_") as tmp:
        sandbox = Path(tmp) / "repo"
        try:
            shutil.copytree(str(repo_root), str(sandbox))
        except Exception as exc:
            return ValidationResult(
                passed=False, test_command="", output="", exit_code=-1,
                error=f"Failed to copy repo to sandbox: {exc}",
            )

        # Apply patch (write the full new content)
        _apply_direct_content(sandbox, file_path, patched_content)

        # Detect or use provided test command
        cmd_str = test_command or _detect_test_command(sandbox)
        if not cmd_str:
            return ValidationResult(
                passed=False,
                test_command="(none detected)",
                output="",
                exit_code=-1,
                error=(
                    "No test runner detected. Add pytest.ini, package.json, pom.xml, "
                    "go.mod, or Cargo.toml to the repo root."
                ),
            )

        logger.info("Running tests in sandbox: %s", cmd_str)
        env = {**os.environ, "CI": "true", "PYTHONPATH": str(sandbox)}

        try:
            proc = subprocess.run(
                cmd_str,
                shell=True,
                capture_output=True,
                text=True,
                cwd=str(sandbox),
                timeout=_TIMEOUT_S,
                env=env,
            )
            output = (proc.stdout or "") + (proc.stderr or "")
            # Trim to last 4000 chars so payload stays manageable
            if len(output) > 4000:
                output = "...[truncated]\n" + output[-4000:]

            return ValidationResult(
                passed=proc.returncode == 0,
                test_command=cmd_str,
                output=output,
                exit_code=proc.returncode,
            )
        except subprocess.TimeoutExpired:
            return ValidationResult(
                passed=False,
                test_command=cmd_str,
                output="",
                exit_code=-1,
                error=f"Test run timed out after {_TIMEOUT_S} seconds",
            )
        except Exception as exc:
            return ValidationResult(
                passed=False,
                test_command=cmd_str,
                output="",
                exit_code=-1,
                error=str(exc),
            )


def validate_diff(
    repo_id: str,
    diff_text: str,
    db,
    test_command: str | None = None,
) -> ValidationResult:
    """
    Apply a unified diff (instead of full file content) to the sandbox,
    then run tests.
    """
    from models import Repo

    repo = db.query(Repo).filter(Repo.id == repo_id).first()
    if not repo:
        return ValidationResult(passed=False, test_command="", output="", exit_code=-1, error="Repo not found")

    storage_dir = STORAGE_ROOT / repo_id
    repo_root = storage_dir
    children = [c for c in storage_dir.iterdir() if c.is_dir() and c.name not in ("docs",)]
    if len(children) == 1:
        repo_root = children[0]

    with tempfile.TemporaryDirectory(prefix="codefix_sandbox_") as tmp:
        sandbox = Path(tmp) / "repo"
        try:
            shutil.copytree(str(repo_root), str(sandbox))
        except Exception as exc:
            return ValidationResult(passed=False, test_command="", output="", exit_code=-1, error=str(exc))

        ok, err = _apply_unified_diff(sandbox, diff_text)
        if not ok:
            return ValidationResult(
                passed=False, test_command="", output="",
                exit_code=-1,
                error=f"Patch failed to apply: {err}",
            )

        cmd_str = test_command or _detect_test_command(sandbox)
        if not cmd_str:
            # No test suite — treat a clean apply as a pass
            return ValidationResult(
                passed=True,
                test_command="(none)",
                output="Patch applied cleanly. No test suite detected.",
                exit_code=0,
            )

        env = {**os.environ, "CI": "true", "PYTHONPATH": str(sandbox)}
        try:
            proc = subprocess.run(
                cmd_str, shell=True, capture_output=True, text=True,
                cwd=str(sandbox), timeout=_TIMEOUT_S, env=env,
            )
            output = (proc.stdout or "") + (proc.stderr or "")
            if len(output) > 4000:
                output = "...[truncated]\n" + output[-4000:]
            return ValidationResult(
                passed=proc.returncode == 0,
                test_command=cmd_str,
                output=output,
                exit_code=proc.returncode,
            )
        except subprocess.TimeoutExpired:
            return ValidationResult(passed=False, test_command=cmd_str, output="", exit_code=-1,
                                    error=f"Timed out after {_TIMEOUT_S}s")
        except Exception as exc:
            return ValidationResult(passed=False, test_command=cmd_str, output="", exit_code=-1, error=str(exc))
