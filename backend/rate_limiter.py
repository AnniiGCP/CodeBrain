"""
backend/rate_limiter.py
-----------------------
Rate limiting, concurrency management, and abuse protection:
  1. GitHub API Rate Limit Guard: queries GET /rate_limit before dispatching requests.
  2. Per-User Concurrency Cap: limits parallel auto-fix executions per user.
  3. Abuse Protection: caps connected repositories and hourly pipeline runs per user.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session

from models import Repo

logger = logging.getLogger(__name__)

GITHUB_API_BASE = "https://api.github.com"

# Configuration defaults
DEFAULT_MIN_GITHUB_RATE_LIMIT = 50
MAX_CONCURRENT_FIXES_PER_USER = 5
MAX_REPOS_PER_USER = 10
MAX_PIPELINE_RUNS_PER_HOUR = 20


# ── 1. GitHub API Rate Limit Guard ───────────────────────────────────────────

class GitHubRateLimitExceededError(RuntimeError):
    """Raised when the user's GitHub API quota has less than the safe threshold."""
    def __init__(self, remaining: int, limit: int, reset_epoch: int):
        self.remaining = remaining
        self.limit = limit
        self.reset_epoch = reset_epoch
        self.reset_datetime = datetime.fromtimestamp(reset_epoch, tz=timezone.utc)
        super().__init__(
            f"GitHub API rate limit is low ({remaining}/{limit} remaining). "
            f"Automation paused until quota resets at {self.reset_datetime.isoformat()}."
        )


@dataclass
class RateLimitInfo:
    remaining: int
    limit: int
    reset_epoch: int
    reset_datetime: datetime
    is_low: bool


def get_user_github_rate_limit(token: str | None) -> RateLimitInfo:
    """
    Query GitHub's GET /rate_limit endpoint.
    This call is free and does not consume any rate limit quota.
    """
    if not token or token.startswith("your_"):
        return RateLimitInfo(
            remaining=5000,
            limit=5000,
            reset_epoch=int(time.time()) + 3600,
            reset_datetime=datetime.fromtimestamp(int(time.time()) + 3600, tz=timezone.utc),
            is_low=False,
        )

    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
    }

    try:
        with httpx.Client(timeout=10) as client:
            resp = client.get(f"{GITHUB_API_BASE}/rate_limit", headers=headers)
        if resp.is_success:
            data = resp.json()
            core = data.get("resources", {}).get("core", {})
            remaining = core.get("remaining", 5000)
            limit = core.get("limit", 5000)
            reset_epoch = core.get("reset", int(time.time()) + 3600)
            reset_dt = datetime.fromtimestamp(reset_epoch, tz=timezone.utc)
            return RateLimitInfo(
                remaining=remaining,
                limit=limit,
                reset_epoch=reset_epoch,
                reset_datetime=reset_dt,
                is_low=remaining < DEFAULT_MIN_GITHUB_RATE_LIMIT,
            )
    except Exception as exc:
        logger.warning("Could not query GitHub rate limit: %s", exc)

    # Default fallback if query fails
    return RateLimitInfo(
        remaining=5000,
        limit=5000,
        reset_epoch=int(time.time()) + 3600,
        reset_datetime=datetime.fromtimestamp(int(time.time()) + 3600, tz=timezone.utc),
        is_low=False,
    )


def ensure_github_rate_limit_available(token: str | None, min_remaining: int = DEFAULT_MIN_GITHUB_RATE_LIMIT) -> RateLimitInfo:
    """
    Check rate limit and raise GitHubRateLimitExceededError if below safe threshold.
    """
    info = get_user_github_rate_limit(token)
    if info.remaining < min_remaining:
        raise GitHubRateLimitExceededError(
            remaining=info.remaining,
            limit=info.limit,
            reset_epoch=info.reset_epoch,
        )
    return info


# ── 2. Per-User Concurrency Management ────────────────────────────────────────

_user_semaphores: dict[str, threading.Semaphore] = {}
_semaphore_lock = threading.Lock()


def get_user_fix_semaphore(user_id: str, max_concurrent: int = MAX_CONCURRENT_FIXES_PER_USER) -> threading.Semaphore:
    """Return a per-user Semaphore to limit parallel auto-fix operations."""
    with _semaphore_lock:
        if user_id not in _user_semaphores:
            _user_semaphores[user_id] = threading.Semaphore(max_concurrent)
        return _user_semaphores[user_id]


# ── 3. Abuse Protection & Quotas ──────────────────────────────────────────────

_user_pipeline_runs: dict[str, list[float]] = defaultdict(list)
_rate_track_lock = threading.Lock()


def check_user_repo_limit(user_id: str, db: Session, max_repos: int = MAX_REPOS_PER_USER) -> None:
    """Ensure a user cannot exceed the maximum number of connected repositories."""
    count = db.query(Repo).filter(Repo.user_id == user_id).count()
    if count >= max_repos:
        raise HTTPException(
            status_code=400,
            detail=f"Repository limit reached (maximum {max_repos} repositories per user). Please delete an existing repository to connect a new one.",
        )


def check_and_record_user_pipeline_run(user_id: str, max_runs_per_hour: int = MAX_PIPELINE_RUNS_PER_HOUR) -> None:
    """
    Sliding window rate limit for pipeline runs per hour per user.
    Raises HTTP 429 if the user exceeds the trigger limit.
    """
    now = time.time()
    one_hour_ago = now - 3600

    with _rate_track_lock:
        timestamps = _user_pipeline_runs[user_id]
        # Prune runs older than 1 hour
        timestamps = [t for t in timestamps if t > one_hour_ago]
        if len(timestamps) >= max_runs_per_hour:
            oldest = timestamps[0]
            retry_after_seconds = int(3600 - (now - oldest))
            raise HTTPException(
                status_code=429,
                detail=f"Pipeline trigger limit exceeded (maximum {max_runs_per_hour} runs per hour). Please wait {retry_after_seconds} seconds before triggering another run.",
                headers={"Retry-After": str(retry_after_seconds)},
            )
        timestamps.append(now)
        _user_pipeline_runs[user_id] = timestamps


def reset_rate_limit_tracking() -> None:
    """Helper for testing to reset in-memory counters."""
    with _rate_track_lock:
        _user_pipeline_runs.clear()
    with _semaphore_lock:
        _user_semaphores.clear()
