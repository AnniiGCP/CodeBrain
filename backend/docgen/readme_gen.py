"""
docgen/readme_gen.py
--------------------
Generate a README.md for an entire repository.

Public API
----------
generate_repo_readme(repo_id, db) -> str   (complete markdown string)
"""
from __future__ import annotations

import logging
from collections import Counter, defaultdict
from pathlib import Path

logger = logging.getLogger(__name__)

# ── Prompt ────────────────────────────────────────────────────────────────────

_SYSTEM = """\
You are a senior software engineer writing developer documentation.
Your task is to produce a high-quality README.md for the repository described below.

Requirements:
- Write ONLY what is supported by the provided code context.
- Do NOT invent features, endpoints, or dependencies that are not visible in the code.
- Structure: Title, Badges row (language badges only), Overview, Project Structure,
  Key Modules (one subsection per main file/module), Setup & Installation,
  Usage Examples (derived from the code — not invented), and Contributing.
- Use GitHub-flavoured Markdown.
- Code blocks must use fenced syntax with the correct language tag.
- Keep each section concise. Prefer bullet points over prose walls.
"""

_USER_TEMPLATE = """\
## Repository: {repo_name}

### File tree
```
{file_tree_text}
```

### Detected languages
{languages_text}

### Key symbols (functions, classes, modules)
{symbols_text}

Now write the complete README.md for this repository.
"""

# ── Context builders ──────────────────────────────────────────────────────────

_MAX_SYMBOLS = 40          # cap to stay within token limit
_MAX_SOURCE_LINES = 25     # max lines per symbol in the context


def _build_file_tree_text(files: list) -> str:
    """Render a simple indented file tree from RepoFile rows."""
    lines: list[str] = []
    for rf in sorted(files, key=lambda f: f.path):
        depth = rf.path.count("/")
        indent = "  " * depth
        name = rf.path.split("/")[-1]
        lines.append(f"{indent}{name}")
    return "\n".join(lines) if lines else "(no files)"


def _build_languages_text(files: list) -> str:
    counts: Counter[str] = Counter()
    for rf in files:
        lang = rf.language or "unknown"
        counts[lang] += 1
    parts = [f"{lang}: {n} file{'s' if n > 1 else ''}" for lang, n in counts.most_common()]
    return "\n".join(f"- {p}" for p in parts)


def _truncate_source(source: str, max_lines: int) -> str:
    lines = source.splitlines()
    if len(lines) <= max_lines:
        return source
    return "\n".join(lines[:max_lines]) + f"\n... ({len(lines) - max_lines} more lines)"


def _build_symbols_text(db, repo_id: str) -> str:
    from models import Symbol, RepoFile

    # Prefer top-level functions/classes (not methods); limit total
    symbols = (
        db.query(Symbol)
        .filter(Symbol.repo_id == repo_id)
        .order_by(Symbol.symbol_type)
        .limit(_MAX_SYMBOLS * 3)  # fetch extra, then filter
        .all()
    )

    # Group by file for context
    by_file: dict[str, list] = defaultdict(list)
    for sym in symbols:
        rf = db.query(RepoFile).filter(RepoFile.id == sym.file_id).first()
        path = rf.path if rf else "unknown"
        by_file[path].append(sym)

    parts: list[str] = []
    total = 0
    for path, syms in by_file.items():
        for sym in syms:
            if total >= _MAX_SYMBOLS:
                break
            source_snippet = _truncate_source(sym.source_code, _MAX_SOURCE_LINES)
            parts.append(
                f"### [{sym.symbol_type}] `{sym.name}` in `{path}`\n"
                f"```\n{source_snippet}\n```"
            )
            total += 1

    return "\n\n".join(parts) if parts else "(no symbols extracted yet — embed the repo first)"


# ── Public function ────────────────────────────────────────────────────────────

def generate_repo_readme(repo_id: str, db) -> str:
    """
    Gather repo context and call Groq synchronously to generate README.md.
    Returns the full markdown string.
    """
    from models import Repo, RepoFile
    from docgen.groq_client import call_groq

    repo = db.query(Repo).filter(Repo.id == repo_id).first()
    if not repo:
        raise ValueError(f"Repo {repo_id!r} not found")

    files = db.query(RepoFile).filter(RepoFile.repo_id == repo_id).order_by(RepoFile.path).all()

    file_tree_text = _build_file_tree_text(files)
    languages_text = _build_languages_text(files)
    symbols_text = _build_symbols_text(db, repo_id)

    user_msg = _USER_TEMPLATE.format(
        repo_name=repo.name,
        file_tree_text=file_tree_text,
        languages_text=languages_text,
        symbols_text=symbols_text,
    )

    messages = [
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": user_msg},
    ]

    logger.info("Generating README for repo %s (%d files)", repo_id, len(files))
    readme = call_groq(messages, max_tokens=4096, temperature=0.2)
    return readme
