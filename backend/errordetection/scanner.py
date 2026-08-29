"""
errordetection/scanner.py
--------------------------
Lightweight, heuristic error-detection scanner.

Scans every Symbol in a repo and flags common code smells / anti-patterns
using regex rules — intentionally zero LLM API calls so it runs fast.

Issue dict shape:
    {
        "symbol_id": int,
        "symbol_name": str,
        "symbol_type": str,
        "file_path": str,
        "language": str | None,
        "rule_id": str,
        "severity": "error" | "warning" | "info",
        "message": str,
        "line": int | None,
    }
"""
from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────
# Rule definitions per language group
# ─────────────────────────────────────────────

# Each rule: (rule_id, severity, pattern, message)
_PYTHON_RULES: list[tuple[str, str, re.Pattern, str]] = [
    (
        "PY001",
        "error",
        re.compile(r"\bexcept\s*:", re.MULTILINE),
        "Bare 'except:' clause catches all exceptions including SystemExit.",
    ),
    (
        "PY002",
        "warning",
        re.compile(r"\bprint\s*\(", re.MULTILINE),
        "Use logging instead of print() in production code.",
    ),
    (
        "PY003",
        "warning",
        re.compile(r"\beval\s*\(", re.MULTILINE),
        "Use of eval() is a security risk.",
    ),
    (
        "PY004",
        "warning",
        re.compile(r"\bexec\s*\(", re.MULTILINE),
        "Use of exec() is a security risk.",
    ),
    (
        "PY005",
        "info",
        re.compile(r"#\s*TODO", re.IGNORECASE | re.MULTILINE),
        "TODO comment found — track in issue tracker.",
    ),
    (
        "PY006",
        "info",
        re.compile(r"#\s*FIXME", re.IGNORECASE | re.MULTILINE),
        "FIXME comment found — needs attention.",
    ),
    (
        "PY007",
        "warning",
        re.compile(r"\bpassword\s*=\s*['\"][^'\"]+['\"]", re.IGNORECASE),
        "Hard-coded password detected.",
    ),
    (
        "PY008",
        "error",
        re.compile(r"def\s+\w+\s*\([^)]*\)\s*:\s*\n\s*pass\s*$", re.MULTILINE),
        "Empty function body (only 'pass').",
    ),
]

_JS_RULES: list[tuple[str, str, re.Pattern, str]] = [
    (
        "JS001",
        "warning",
        re.compile(r"\bconsole\.log\s*\(", re.MULTILINE),
        "Remove console.log() before production.",
    ),
    (
        "JS002",
        "error",
        re.compile(r"\beval\s*\(", re.MULTILINE),
        "Use of eval() is a security risk.",
    ),
    (
        "JS003",
        "info",
        re.compile(r"//\s*TODO", re.IGNORECASE | re.MULTILINE),
        "TODO comment found — track in issue tracker.",
    ),
    (
        "JS004",
        "info",
        re.compile(r"//\s*FIXME", re.IGNORECASE | re.MULTILINE),
        "FIXME comment found — needs attention.",
    ),
    (
        "JS005",
        "warning",
        re.compile(r"password\s*[:=]\s*['\"][^'\"]+['\"]", re.IGNORECASE),
        "Hard-coded password detected.",
    ),
    (
        "JS006",
        "warning",
        re.compile(r"\bdebugger\b", re.MULTILINE),
        "debugger statement left in code.",
    ),
]

_GENERAL_RULES: list[tuple[str, str, re.Pattern, str]] = [
    (
        "GEN001",
        "warning",
        re.compile(r"(secret|api_key|apikey|token)\s*[:=]\s*['\"][^'\"]{8,}['\"]", re.IGNORECASE),
        "Potential hardcoded secret / API key detected.",
    ),
]

_LANG_RULES: dict[str, list] = {
    "python": _PYTHON_RULES + _GENERAL_RULES,
    "javascript": _JS_RULES + _GENERAL_RULES,
    "typescript": _JS_RULES + _GENERAL_RULES,
    "vue": _JS_RULES + _GENERAL_RULES,
    "svelte": _JS_RULES + _GENERAL_RULES,
}


def _scan_symbol(sym, file_path: str, language: str | None) -> list[dict]:
    """Run applicable rules against a single symbol's source_code."""
    issues: list[dict] = []
    rules = _LANG_RULES.get(language or "", _GENERAL_RULES)

    lines = sym.source_code.splitlines()

    for rule_id, severity, pattern, message in rules:
        for m in pattern.finditer(sym.source_code):
            # Find the line number within the symbol
            line_no = sym.source_code[: m.start()].count("\n") + 1
            issues.append(
                {
                    "symbol_id": sym.id,
                    "symbol_name": sym.name,
                    "symbol_type": sym.symbol_type,
                    "file_path": file_path,
                    "language": language,
                    "rule_id": rule_id,
                    "severity": severity,
                    "message": message,
                    "line": line_no,
                }
            )

    return issues


def detect_errors(repo_id: str, db: "Session") -> dict:
    """
    Scan all symbols in a repo for code issues.

    Returns:
        {
            "total_symbols_scanned": int,
            "total_issues": int,
            "issues": [issue_dict, ...]
        }
    """
    from models import Repo, RepoFile, Symbol  # local import avoids circular deps

    repo = db.query(Repo).filter(Repo.id == repo_id).first()
    if repo is None:
        raise ValueError(f"Repo {repo_id!r} not found")

    symbols = db.query(Symbol).filter(Symbol.repo_id == repo_id).all()
    if not symbols:
        logger.warning("detect_errors: no symbols for repo %s", repo_id)
        return {"total_symbols_scanned": 0, "total_issues": 0, "issues": []}

    # Build a file_id → (path, language) cache to avoid N+1 queries
    file_ids = {sym.file_id for sym in symbols}
    rf_rows = db.query(RepoFile).filter(RepoFile.id.in_(list(file_ids))).all()
    file_map = {rf.id: (rf.path, rf.language) for rf in rf_rows}

    all_issues: list[dict] = []
    for sym in symbols:
        file_path, language = file_map.get(sym.file_id, ("unknown", None))
        issues = _scan_symbol(sym, file_path, language)
        all_issues.extend(issues)

    result = {
        "total_symbols_scanned": len(symbols),
        "total_issues": len(all_issues),
        "issues": all_issues,
    }
    logger.info(
        "Error detection done for %s: %d symbols, %d issues",
        repo_id,
        len(symbols),
        len(all_issues),
    )
    return result
