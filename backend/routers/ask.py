"""
POST /repos/{repo_id}/ask — streaming RAG endpoint (supports text, voice, and screenshot/image inputs)
"""
from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from auth import get_current_user, get_user_repo
from database import get_db
from models import User
from rag.answer import answer_question

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/repos", tags=["rag"])


@router.post("/{repo_id}/ask")
async def ask_repo(
    repo_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Stream an LLM answer grounded in the repo's code. Scoped to repo owner.
    Supports:
      - application/json: {"query": "...", "top_k": 8}
      - multipart/form-data: query, top_k, and optional image UploadFile

    Response is a text/event-stream.
    First line: JSON metadata with citations and matched error reports (prefixed 'data: [CONTEXT]').
    Subsequent lines: raw LLM tokens.
    """
    repo = get_user_repo(repo_id, db, current_user)

    content_type = request.headers.get("content-type", "")
    query = ""
    top_k = 8
    image_bytes = None
    image_mime_type = None

    if "multipart" in content_type or "form-data" in content_type:
        form = await request.form()
        query = str(form.get("query", "") or "").strip()
        try:
            top_k = int(form.get("top_k", 8))
        except (ValueError, TypeError):
            top_k = 8

        image_item = form.get("image")
        if image_item is not None and hasattr(image_item, "read"):
            read_fn = image_item.read
            import inspect
            if inspect.iscoroutinefunction(read_fn):
                image_bytes = await read_fn()
            else:
                image_bytes = read_fn()
            image_mime_type = getattr(image_item, "content_type", None) or "image/png"
    else:
        try:
            body_json = await request.json()
            query = str(body_json.get("query", "") or "").strip()
            top_k = int(body_json.get("top_k", 8))
        except Exception:
            try:
                form = await request.form()
                query = str(form.get("query", "") or "").strip()
                image_item = form.get("image")
                if image_item is not None and hasattr(image_item, "read"):
                    read_fn = image_item.read
                    import inspect
                    if inspect.iscoroutinefunction(read_fn):
                        image_bytes = await read_fn()
                    else:
                        image_bytes = read_fn()
                    image_mime_type = getattr(image_item, "content_type", None) or "image/png"
            except Exception:
                pass

    if not query and not image_bytes:
        raise HTTPException(
            status_code=422,
            detail="Either a text query or an image attachment must be provided.",
        )

    gen = await answer_question(
        repo_id=repo.id,
        query=query,
        db=db,
        top_k=top_k,
        image_bytes=image_bytes,
        image_mime_type=image_mime_type,
    )

    return StreamingResponse(
        gen,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # disable nginx buffering
        },
    )

