"""
docgen/json_exporter.py
-----------------------
Exports structured repository documentation and Knowledge Graph to JSON format.

Public API:
-----------
generate_json_documentation(repo_id: str, repo_name: str, sections: list, master_md: str, output_path: Path) -> Path
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)


def generate_json_documentation(repo_id: str, repo_name: str, sections: list, master_md: str, output_path: Path) -> Path:
    """Generates structured JSON representation of the entire documentation suite."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    sec_list = []
    for sec in sections:
        num = getattr(sec, "section_number", "") or (sec.get("section_number") if isinstance(sec, dict) else 0)
        title = getattr(sec, "title", "") or (sec.get("title") if isinstance(sec, dict) else "")
        filename = getattr(sec, "filename", "") or (sec.get("filename") if isinstance(sec, dict) else "")
        content = getattr(sec, "content", "") or (sec.get("content") if isinstance(sec, dict) else "")
        sec_list.append({
            "section_number": num,
            "title": title,
            "filename": filename,
            "content": content,
        })

    data = {
        "repo_id": repo_id,
        "repo_name": repo_name,
        "total_sections": len(sec_list),
        "sections": sec_list,
        "master_markdown": master_md,
    }

    output_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    logger.info("JSON documentation generated successfully at %s", output_path)
    return output_path
