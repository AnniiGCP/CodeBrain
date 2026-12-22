"""
backend/ai/quota_manager.py
---------------------------
Persistent, thread-safe, and server-authoritative daily token quota manager
for Experimental Labs GPT-6 Luna (`gpt-6-luna:free`).

Key Specifications:
  - Configurable daily application budget (default 1,500,000 tokens via EXPLABS_DAILY_TOKEN_LIMIT).
  - Supports 2-API-key rotation across separate accounts (2,000,000 combined allowance).
  - Scope: UTC calendar day (resets strictly at UTC midnight 00:00:00).
  - Persistence: SQLite / SQLAlchemy database table `explabs_daily_usage`.
  - Concurrency Safety: Thread-safe in-flight token reservations and transaction-safe atomic DB increments.
  - Non-intrusive warning when usage reaches configurable threshold (default 80% = 1,200,000 tokens).
  - Quota exhaustion triggers automatic fallback routing to NVIDIA / Groq.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import text

logger = logging.getLogger("ai.quota_manager")

_RESERVATION_LOCK = threading.Lock()
_IN_FLIGHT_RESERVATIONS: Dict[str, int] = {}

DEFAULT_DAILY_TOKEN_LIMIT = 1500000


def get_today_utc() -> str:
    """Returns today's date formatted as YYYY-MM-DD in UTC timezone."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def get_daily_limit() -> int:
    """Reads the application's configured Experimental Labs daily token limit from environment."""
    val = os.environ.get("EXPLABS_DAILY_TOKEN_LIMIT", str(DEFAULT_DAILY_TOKEN_LIMIT)).strip()
    try:
        return max(1, int(val))
    except ValueError:
        logger.warning("Invalid EXPLABS_DAILY_TOKEN_LIMIT '%s'; defaulting to 1,500,000", val)
        return DEFAULT_DAILY_TOKEN_LIMIT


def get_warning_threshold() -> float:
    """Returns the ratio (0.0 - 1.0) at which to trigger a quota warning (default 0.80 = 80%)."""
    val = os.environ.get("EXPLABS_WARNING_THRESHOLD", "0.80").strip()
    try:
        parsed = float(val)
        return max(0.01, min(1.0, parsed))
    except ValueError:
        return 0.80


def is_hard_limit_enforced() -> bool:
    """
    Returns True if CodeBrain should strictly block requests locally when the 1.5M daily budget is reached.
    When False (default), permits pass-through to upstream Experimental Labs while healthy, tracking usage.
    """
    val = os.environ.get("EXPLABS_ENFORCE_HARD_LIMIT", "false").lower().strip()
    return val in ("true", "1", "yes")


def _get_configured_keys() -> List[str]:
    candidates: List[str] = []
    for env_name in ("EXPLABS_API_KEY_1", "EXPLABS_API_KEY_2", "EXPLABS_API_KEY"):
        val = os.environ.get(env_name, "").strip()
        if val:
            candidates.append(val)
    multi = os.environ.get("EXPLABS_API_KEYS", "").strip()
    if multi:
        for part in multi.split(","):
            p = part.strip()
            if p:
                candidates.append(p)
    seen: set[str] = set()
    valid: List[str] = []
    for k in candidates:
        if k.startswith("your_") or k in seen:
            continue
        seen.add(k)
        valid.append(k)
    return valid


def get_in_flight_tokens(target_date: Optional[str] = None) -> int:
    """Returns total tokens currently reserved by in-flight requests for the given UTC date."""
    d = target_date or get_today_utc()
    with _RESERVATION_LOCK:
        return _IN_FLIGHT_RESERVATIONS.get(d, 0)


def reserve_quota(estimated_tokens: int = 500, target_date: Optional[str] = None) -> bool:
    """Attempts to reserve in-flight tokens against the daily budget."""
    d = target_date or get_today_utc()
    limit = get_daily_limit()

    with _RESERVATION_LOCK:
        current_in_flight = _IN_FLIGHT_RESERVATIONS.get(d, 0)
        persisted = _get_persisted_usage(d)
        projected = persisted["total_tokens"] + current_in_flight + estimated_tokens

        if is_hard_limit_enforced() and projected > limit:
            logger.warning(
                "[QUOTA] Reservation denied on %s: projected %d exceeds budget %d (persisted=%d, in_flight=%d)",
                d, projected, limit, persisted["total_tokens"], current_in_flight
            )
            return False

        _IN_FLIGHT_RESERVATIONS[d] = current_in_flight + estimated_tokens
        return True


def release_reservation(estimated_tokens: int = 500, target_date: Optional[str] = None) -> None:
    """Releases previously reserved in-flight tokens after request completion or error."""
    d = target_date or get_today_utc()
    with _RESERVATION_LOCK:
        current_in_flight = _IN_FLIGHT_RESERVATIONS.get(d, 0)
        _IN_FLIGHT_RESERVATIONS[d] = max(0, current_in_flight - estimated_tokens)


_persisted_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_CACHE_TTL = 5.0


def _get_persisted_usage(target_date: Optional[str] = None) -> Dict[str, Any]:
    """Queries persisted usage from `explabs_daily_usage` with a 5-second in-memory cache."""
    d = target_date or get_today_utc()
    now = time.time()
    cached = _persisted_cache.get(d)
    if cached and (now - cached[0] < _CACHE_TTL):
        return cached[1]

    try:
        from database import SessionLocal
        from models import ExplabsDailyUsage

        with SessionLocal() as db:
            row = db.query(ExplabsDailyUsage).filter(ExplabsDailyUsage.date == d).first()
            if row:
                res = {
                    "date": row.date,
                    "prompt_tokens": row.prompt_tokens or 0,
                    "completion_tokens": row.completion_tokens or 0,
                    "total_tokens": row.total_tokens or 0,
                    "request_count": row.request_count or 0,
                    "is_estimated": bool(row.is_estimated),
                    "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                }
            else:
                res = {
                    "date": d,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                    "request_count": 0,
                    "is_estimated": False,
                    "updated_at": None,
                }
            _persisted_cache[d] = (now, res)
            return res
    except Exception as exc:
        logger.warning("Could not query Experimental Labs persisted usage from DB: %s", exc)
        return {
            "date": d,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "request_count": 0,
            "is_estimated": False,
            "updated_at": None,
        }


def get_usage(target_date: Optional[str] = None) -> Dict[str, Any]:
    """
    Returns full usage statistics for the given UTC date (default today UTC).
    Tracks tokens against the 1,500,000-token daily application budget.
    """
    limit = get_daily_limit()
    warn_thresh = get_warning_threshold()

    stats = _get_persisted_usage(target_date)
    total_used = stats["total_tokens"]
    remaining = max(0, limit - total_used)
    percent = round((total_used / limit) * 100, 2) if limit > 0 else 0.0
    is_exhausted = total_used >= limit
    is_warning = (total_used / limit) >= warn_thresh if limit > 0 else False

    enabled_str = os.environ.get("EXPLABS_ENABLED", "true").lower().strip()
    keys = _get_configured_keys()
    is_enabled = (enabled_str in ("true", "1", "yes")) and (len(keys) > 0)

    raw_model = os.environ.get("EXPLABS_MODEL_ID", "gpt-6-luna:free").strip()
    model_id = raw_model if raw_model.endswith(":free") else "gpt-6-luna:free"

    return {
        "provider": "explabs",
        "model": model_id,
        "date": stats["date"],
        "total_tokens": total_used,
        "prompt_tokens": stats["prompt_tokens"],
        "completion_tokens": stats["completion_tokens"],
        "request_count": stats["request_count"],
        "is_estimated": stats["is_estimated"],
        "daily_limit": limit,
        "total_account_limit": len(keys) * 1000000 if keys else 2000000,
        "active_keys_count": len(keys),
        "remaining_tokens": remaining,
        "percent_used": min(100.0, percent),
        "is_exhausted": is_exhausted,
        "warning": is_warning and not is_exhausted,
        "warning_threshold": warn_thresh,
        "configured": is_enabled,
        "updated_at": stats["updated_at"],
    }


def check_quota(estimated_tokens: int = 0) -> Tuple[bool, str, Dict[str, Any]]:
    """Checks if a new Experimental Labs request can proceed within the 1.5M daily budget."""
    summary = get_usage()
    if is_hard_limit_enforced():
        if summary["is_exhausted"]:
            msg = (
                f"Experimental Labs GPT-6 Luna has reached its daily token limit ({summary['total_tokens']:,} / "
                f"{summary['daily_limit']:,} tokens consumed today UTC). CodeBrain will fall back to another provider."
            )
            return False, msg, summary

        limit = summary["daily_limit"]
        in_flight = get_in_flight_tokens()
        projected = summary["total_tokens"] + in_flight + estimated_tokens

        if projected > limit:
            msg = (
                f"Experimental Labs daily token limit would be exceeded by in-flight operations ({projected:,} > {limit:,})."
            )
            return False, msg, summary

    return True, "Quota available (pass-through active)", summary


def record_usage(
    total_tokens: int,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    is_estimated: bool = False,
    request_id: Optional[str] = None,
    target_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Transaction-safe, concurrency-safe recording of tokens consumed by an Experimental Labs request."""
    if total_tokens <= 0:
        return get_usage(target_date)

    d = target_date or get_today_utc()
    now_utc = datetime.now(timezone.utc)

    try:
        from database import SessionLocal

        with SessionLocal() as db:
            upsert_sql = text("""
                INSERT INTO explabs_daily_usage (
                    date, prompt_tokens, completion_tokens, total_tokens, request_count, is_estimated, created_at, updated_at
                ) VALUES (
                    :date, :prompt, :comp, :tot, 1, :est, :created_at, :updated_at
                )
                ON CONFLICT(date) DO UPDATE SET
                    prompt_tokens = explabs_daily_usage.prompt_tokens + :prompt,
                    completion_tokens = explabs_daily_usage.completion_tokens + :comp,
                    total_tokens = explabs_daily_usage.total_tokens + :tot,
                    request_count = explabs_daily_usage.request_count + 1,
                    is_estimated = CASE WHEN :est THEN true ELSE explabs_daily_usage.is_estimated END,
                    updated_at = :updated_at;
            """)
            db.execute(
                upsert_sql,
                {
                    "date": d,
                    "prompt": max(0, prompt_tokens),
                    "comp": max(0, completion_tokens),
                    "tot": max(1, total_tokens),
                    "est": bool(is_estimated),
                    "created_at": now_utc,
                    "updated_at": now_utc,
                },
            )
            db.commit()

        logger.info(
            "[QUOTA] Recorded Experimental Labs usage on %s: +%d tokens (prompt=%d, comp=%d, estimated=%s, req_id=%s)",
            d, total_tokens, prompt_tokens, completion_tokens, is_estimated, request_id or "n/a"
        )
    except Exception as exc:
        logger.error("Failed recording Experimental Labs usage to database: %s", exc, exc_info=True)

    _persisted_cache.pop(d, None)
    return get_usage(target_date)


def reset_quota_for_date(target_date: Optional[str] = None) -> None:
    """Resets the usage counter for a date. Used primarily for deterministic test fixtures."""
    d = target_date or get_today_utc()
    try:
        from database import SessionLocal
        from models import ExplabsDailyUsage

        with SessionLocal() as db:
            db.query(ExplabsDailyUsage).filter(ExplabsDailyUsage.date == d).delete()
            db.commit()
    except Exception as exc:
        logger.error("Failed resetting quota for date %s: %s", d, exc)

    _persisted_cache.pop(d, None)
    with _RESERVATION_LOCK:
        _IN_FLIGHT_RESERVATIONS.pop(d, None)
