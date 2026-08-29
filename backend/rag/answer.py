"""
rag/answer.py
-------------
Core RAG pipeline: retrieve → prompt → stream.

Public API
----------
answer_question(repo_id, query, db, top_k=8, image_bytes=None, image_mime_type=None) -> AsyncGenerator[str, None]

Yields raw SSE-style text chunks that the router wraps in a StreamingResponse.
The first chunk is always a JSON metadata line prefixed with "data: [CONTEXT]"
so the frontend can parse citations and relevant error reports without a second round-trip.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import re
from typing import AsyncGenerator

from docgen import groq_client
from models import ErrorReport

logger = logging.getLogger(__name__)

# ── prompt templates ─────────────────────────────────────────────────────────

_SYSTEM_PROMPT = """\
You are an expert code assistant that answers questions and diagnoses errors about a software repository.

Rules:
- Answer using the code context provided below and any attached screenshot/image.
- Every claim about the code must be backed by a specific file path and starting line number, \
  formatted exactly as: [file_path:line_N] where N is the 1-based line number \
  where the relevant code begins.
- If the user asks about an error or problem and an error report is available in context, \
  reference the error report, explain why it happens, and explain how the fix addresses it.
- If the context does not contain enough information to answer, say so clearly \
  and suggest what additional files might help.
- Do NOT invent function names, classes, or behaviour not present in the context.
- Be concise, direct, and helpful. Prefer bullet points for steps or diagnostic findings.
"""

_CONTEXT_HEADER = "=== CODE CONTEXT ==="
_CONTEXT_FOOTER = "=== END CONTEXT ==="

_USER_TEMPLATE = """\
{context_block}

{errors_block}

User Query: {query}
"""


# ── context builder ───────────────────────────────────────────────────────────

def _count_lines(source: str) -> int:
    return source.count("\n") + 1


def build_context_block(results: list[dict]) -> tuple[str, list[dict]]:
    """
    Build a human-readable context block from search results.
    Also returns a structured list of citation metadata for the frontend.

    Each result dict (from vectorstore.search) has:
        symbol_type, name, file_path, language, score, source_code
    """
    lines = [_CONTEXT_HEADER]
    citations: list[dict] = []

    for idx, r in enumerate(results, start=1):
        file_path = r.get("file_path") or "unknown"
        sym_type = r.get("symbol_type", "symbol")
        name = r.get("name", "")
        source = r.get("source_code", "")
        n_lines = _count_lines(source)

        start_line = 1
        end_line = n_lines

        citation = {
            "index": idx,
            "file_path": file_path,
            "symbol_type": sym_type,
            "name": name,
            "start_line": start_line,
            "end_line": end_line,
            "language": r.get("language"),
            "score": r.get("score"),
            "source_code": source,
        }
        citations.append(citation)

        lines.append(
            f"\n[{idx}] {sym_type} `{name}` in {file_path}:{start_line}-{end_line}\n"
            f"```{r.get('language') or ''}\n{source}\n```"
        )

    lines.append(_CONTEXT_FOOTER)
    return "\n".join(lines), citations


def _find_matching_errors(repo_id: str, query: str, citations: list[dict], db) -> list[dict]:
    """Find relevant ErrorReport rows from the database matching the query or citations."""
    if not db:
        return []
    try:
        all_errors = (
            db.query(ErrorReport)
            .filter(ErrorReport.repo_id == repo_id, ErrorReport.fix_status != "REJECTED")
            .all()
        )
    except Exception as e:
        logger.warning("Failed to query ErrorReports in RAG: %s", e)
        return []

    if not all_errors:
        return []

    matched = []
    q_lower = (query or "").lower()
    citation_files = {c["file_path"].lower() for c in citations if c.get("file_path")}

    for err in all_errors:
        err_file = (err.file_path or "").lower()
        err_rule = (err.rule_id or "").lower()
        err_sym = (err.symbol_name or "").lower()
        err_msg = (err.message or "").lower()

        # Score matching
        is_hit = False
        if err_file and err_file in citation_files:
            is_hit = True
        elif err_file and (err_file in q_lower or os.path.basename(err_file) in q_lower):
            is_hit = True
        elif err_rule and err_rule in q_lower:
            is_hit = True
        elif err_sym and err_sym in q_lower:
            is_hit = True
        elif any(k in q_lower for k in ("error", "bug", "issue", "fix", "fail", "wrong", "crash", "screenshot")):
            # If the user is asking broadly about errors and we have errors in the repo, include them (up to 3)
            is_hit = True

        if is_hit:
            matched.append({
                "id": err.id,
                "repo_id": err.repo_id,
                "symbol_id": err.symbol_id,
                "rule_id": err.rule_id,
                "severity": err.severity,
                "message": err.message,
                "file_path": err.file_path,
                "symbol_name": err.symbol_name,
                "symbol_type": err.symbol_type,
                "language": err.language,
                "line": err.line,
                "explanation": err.explanation,
                "suggested_fix": err.suggested_fix,
                "fix_status": err.fix_status,
                "fix_model": err.fix_model,
                "fix_error": err.fix_error,
                "branch_name": getattr(err, "branch_name", None),
                "pr_url": getattr(err, "pr_url", None),
                "pr_id": getattr(err, "pr_id", None),
                "pr_status": getattr(err, "pr_status", "NONE"),
                "auto_fix_attempted": getattr(err, "auto_fix_attempted", 0),
                "created_at": err.created_at.isoformat() if err.created_at else None,
            })

    # Return top 3 matched errors
    return matched[:3]


# ── Public entry point ────────────────────────────────────────────────────────

async def answer_question(
    repo_id: str,
    query: str,
    db,
    top_k: int = 8,
    image_bytes: bytes | None = None,
    image_mime_type: str | None = None,
) -> AsyncGenerator[str, None]:
    """
    Full RAG pipeline — yields text chunks for a StreamingResponse.
    Supports text, voice-transcribed queries, and screenshots/images.

    Stream protocol:
      1. First yield: a single JSON line  "data: [CONTEXT] {...}\n\n"
         containing citation metadata and matched error reports.
      2. Subsequent yields: raw LLM token strings.
    """
    from vectorstore.index import search

    search_term = (query or "").strip()
    if not search_term:
        search_term = "main error exception entrypoint"

    # 1. Retrieve relevant symbols from vector index (grounding)
    try:
        results = search(repo_id, search_term, top_k=top_k, db=db)
    except FileNotFoundError as exc:
        err_msg = str(exc)
        async def _err():
            yield f"[ERROR] {err_msg}\n"
        return _err()
    except Exception as exc:
        logger.exception("Search failed in answer_question")
        err_msg = str(exc)
        async def _err():
            yield f"[ERROR] Search failed: {err_msg}\n"
        return _err()

    # 2. Build context + citation metadata
    context_block, citations = build_context_block(results)

    # 3. Match relevant detected error reports from DB
    matching_errors = _find_matching_errors(repo_id, query, citations, db)

    errors_block = ""
    if matching_errors:
        err_lines = ["=== RELEVANT DETECTED ISSUES IN REPO ==="]
        for e in matching_errors:
            err_lines.append(
                f"- Issue in `{e['file_path']}` (Rule {e['rule_id']}, Line {e.get('line') or '?'}, Status: {e['fix_status']}): {e['message']}"
            )
            if e.get("explanation"):
                err_lines.append(f"  AI Explanation: {e['explanation']}")
        err_lines.append("=== END DETECTED ISSUES ===")
        errors_block = "\n".join(err_lines)

    # 4. Yield metadata envelope (citations + error_reports)
    async def _generate():
        metadata_json = json.dumps({
            "citations": citations,
            "error_reports": matching_errors,
        })
        yield f"data: [CONTEXT] {metadata_json}\n\n"

        prompt_text = _USER_TEMPLATE.format(
            context_block=context_block,
            errors_block=errors_block,
            query=query or "Explain what is shown in this screenshot, diagnose any code error or stack trace, and correlate with the repository context.",
        )

        # 5. Multimodal vision vs Text-only streaming
        if image_bytes:
            b64_img = base64.b64encode(image_bytes).decode("utf-8")
            mime = image_mime_type or "image/png"
            data_url = f"data:{mime};base64,{b64_img}"

            messages = [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt_text},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                },
            ]
            async for token in groq_client.stream_groq_vision(messages):
                yield token
        else:
            messages = [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": prompt_text},
            ]
            async for token in groq_client.stream_groq(messages):
                yield token

    return _generate()

