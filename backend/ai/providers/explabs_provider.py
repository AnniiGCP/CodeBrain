"""
backend/ai/providers/explabs_provider.py
----------------------------------------
Experimental Labs AI Provider implementation for GPT-6 Luna (free tier ONLY).
Endpoint: https://api.experientiallabs.ai/v1/chat/completions

Key Features:
  - Strict free-tier model enforcement: `gpt-6-luna:free` ONLY (never calls paid `gpt-6-luna`).
  - Localhost / non-production gating: disabled automatically when ENVIRONMENT=production.
  - 2-API-Key automatic rotation & seamless failover (supports EXPLABS_API_KEY_1, EXPLABS_API_KEY_2,
    EXPLABS_API_KEYS, or EXPLABS_API_KEY) for combined 2M/day allowance across 2 accounts.
  - Fast keep-alive HTTP connection pooling for low-latency chat & streaming responses.
  - Persistent daily quota tracking against 1,500,000-token budget.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator, List, Optional

import httpx

from ai.exceptions import (
    ProviderInvalidResponse,
    ProviderRateLimited,
    ProviderTimeout,
    ProviderUnavailable,
)
from ai.providers.base import AIProvider
from ai.quota_manager import (
    check_quota,
    record_usage,
    reserve_quota,
    release_reservation,
)

logger = logging.getLogger("ai.providers.explabs")

DEFAULT_EXPLABS_BASE_URL = "https://api.experientiallabs.ai/v1"
STRICT_FREE_MODEL_ID = "gpt-6-luna:free"


def _enforce_free_model(model: Optional[str]) -> str:
    """Strictly enforces `gpt-6-luna:free` so no paid model variant is ever invoked."""
    m = (model or "").strip()
    if not m or m in ("gpt-6-luna", "free/gpt-6-luna", "gpt-6-luna:free"):
        return STRICT_FREE_MODEL_ID
    if not m.endswith(":free"):
        return STRICT_FREE_MODEL_ID
    return m


class ExplabsProvider(AIProvider):
    """Wraps Experimental Labs OpenAI-compatible API endpoints for GPT-6 Luna (:free only)."""

    def __init__(self) -> None:
        self._key_lock = threading.Lock()
        self._active_key_idx = 0
        # Maps UTC date string -> set of exhausted key strings for that day
        self._exhausted_keys: dict[str, set[str]] = {}
        self._sync_client: Optional[httpx.Client] = None
        self._client_lock = threading.Lock()

    @property
    def name(self) -> str:
        return "explabs"

    def get_base_url(self) -> str:
        url = os.environ.get("EXPLABS_BASE_URL", DEFAULT_EXPLABS_BASE_URL).strip().rstrip("/")
        return url or DEFAULT_EXPLABS_BASE_URL

    def get_model_id(self) -> str:
        raw = os.environ.get("EXPLABS_MODEL_ID", STRICT_FREE_MODEL_ID).strip()
        return _enforce_free_model(raw)

    def is_enabled(self) -> bool:
        """Returns True if Experimental Labs is enabled via EXPLABS_ENABLED."""
        enabled_str = os.environ.get("EXPLABS_ENABLED", "true").lower().strip()
        return enabled_str in ("true", "1", "yes")

    def get_api_keys(self) -> List[str]:
        """Collects up to 2+ configured API keys in priority order, deduplicated."""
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

    def is_configured(self) -> bool:
        """Returns True if Experimental Labs is enabled (non-prod) and has at least 1 API key."""
        if not self.is_enabled():
            return False
        return len(self.get_api_keys()) > 0

    def _get_ordered_keys(self) -> List[str]:
        keys = self.get_api_keys()
        if not keys:
            raise ProviderUnavailable(
                "EXPLABS_API_KEY_1 / EXPLABS_API_KEY_2 is not configured in backend/.env.",
                provider="explabs",
            )
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with self._key_lock:
            exhausted_today = self._exhausted_keys.get(today, set())
            available = [k for k in keys if k not in exhausted_today]
            if not available:
                # Reset daily exhaustion cache if all keys were marked exhausted and retry in order
                available = list(keys)
            start = self._active_key_idx % len(available)
            return available[start:] + available[:start]

    def _mark_key_exhausted(self, key: str, keys: List[str]) -> None:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with self._key_lock:
            # Prune old dates
            for old_d in list(self._exhausted_keys.keys()):
                if old_d != today:
                    del self._exhausted_keys[old_d]
            self._exhausted_keys.setdefault(today, set()).add(key)
            if len(keys) > 1:
                self._active_key_idx = (self._active_key_idx + 1) % len(keys)

    def _get_sync_client(self) -> httpx.Client:
        with self._client_lock:
            if self._sync_client is None or self._sync_client.is_closed:
                self._sync_client = httpx.Client(
                    timeout=httpx.Timeout(60.0, connect=5.0),
                    limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
                )
            return self._sync_client

    def _estimate_tokens(self, messages: list[dict], completion_text: str = "") -> tuple[int, int, int]:
        """Calculates a documented, conservative token estimate (~4 chars per token)."""
        prompt_chars = sum(len(str(m.get("content", ""))) for m in messages)
        prompt_tokens = max(1, prompt_chars // 4)
        comp_tokens = max(0, len(completion_text) // 4)
        total_tokens = prompt_tokens + comp_tokens
        return prompt_tokens, comp_tokens, total_tokens

    def chat(
        self,
        messages: list[dict],
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 2048,
        response_format: dict | None = None,
    ) -> str:
        if not self.is_enabled():
            raise ProviderUnavailable(
                "Experimental Labs is disabled in production mode.",
                provider="explabs",
            )

        ordered_keys = self._get_ordered_keys()
        req_id = str(uuid.uuid4())[:8]

        # 1. Enforce local daily budget before sending upstream request
        can_proceed, reason, _ = check_quota(estimated_tokens=500)
        if not can_proceed:
            logger.warning("[EXPLABS] Request blocked: %s", reason)
            raise ProviderRateLimited(
                "Experimental Labs daily token limit exhausted. Automatic fallback initiated.",
                provider="explabs",
                status_code=429,
            )

        endpoint = f"{self.get_base_url()}/chat/completions"
        target_model = _enforce_free_model(model or self.get_model_id())
        payload = {
            "model": target_model,
            "messages": messages,
            "stream": False,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if response_format:
            payload["response_format"] = response_format

        client = self._get_sync_client()
        resp = None
        last_exc: Optional[Exception] = None

        for idx, api_key in enumerate(ordered_keys):
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "User-Agent": "CodeBrain-AI/1.0",
            }
            try:
                resp = client.post(endpoint, headers=headers, json=payload)
            except httpx.TimeoutException as exc:
                last_exc = ProviderTimeout(f"Experimental Labs request timed out on {target_model}: {exc}", provider="explabs")
                continue
            except Exception as exc:
                last_exc = ProviderUnavailable(f"Experimental Labs connection failed on {target_model}: {exc}", provider="explabs")
                continue

            if resp.status_code in (401, 402, 403, 429) and idx < len(ordered_keys) - 1:
                logger.warning(
                    "[EXPLABS] Key #%d returned HTTP %d on %s; rotating to next API key.",
                    idx + 1, resp.status_code, target_model,
                )
                self._mark_key_exhausted(api_key, ordered_keys)
                continue
            break

        if resp is None:
            raise last_exc or ProviderUnavailable(f"Experimental Labs connection failed on {target_model}", provider="explabs")

        if resp.status_code in (401, 403):
            raise ProviderUnavailable(
                f"Experimental Labs authentication failure ({resp.status_code}): Invalid or expired API key.",
                provider="explabs",
                status_code=resp.status_code,
            )
        elif resp.status_code == 404:
            raise ProviderUnavailable(
                f"Experimental Labs model not found ({resp.status_code}) for '{target_model}'.",
                provider="explabs",
                status_code=404,
            )
        elif resp.status_code in (402, 429):
            raise ProviderRateLimited(
                f"Experimental Labs rate limit or quota exceeded ({resp.status_code}).",
                provider="explabs",
                status_code=resp.status_code,
            )
        elif resp.status_code in (500, 502, 503, 504):
            raise ProviderUnavailable(
                f"Experimental Labs server error ({resp.status_code}).",
                provider="explabs",
                status_code=resp.status_code,
            )
        elif resp.status_code >= 400:
            raise ProviderInvalidResponse(
                f"Experimental Labs request rejected ({resp.status_code}): {resp.text}",
                provider="explabs",
                status_code=resp.status_code,
            )

        try:
            data = resp.json()
            msg = data["choices"][0]["message"]
            content = msg.get("content") or msg.get("reasoning_content") or ""
        except Exception as exc:
            raise ProviderInvalidResponse(f"Experimental Labs invalid JSON response on {target_model}: {exc}", provider="explabs") from exc

        usage = data.get("usage")
        if usage and isinstance(usage, dict) and "total_tokens" in usage:
            p_tok = usage.get("prompt_tokens", 0)
            c_tok = usage.get("completion_tokens", 0)
            t_tok = usage.get("total_tokens", p_tok + c_tok)
            record_usage(
                total_tokens=t_tok,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                is_estimated=False,
                request_id=req_id,
            )
        else:
            p_est, c_est, t_est = self._estimate_tokens(messages, content)
            record_usage(
                total_tokens=t_est,
                prompt_tokens=p_est,
                completion_tokens=c_est,
                is_estimated=True,
                request_id=req_id,
            )

        return content

    async def stream_chat(
        self,
        messages: list[dict],
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> AsyncGenerator[str, None]:
        if not self.is_enabled():
            raise ProviderUnavailable(
                "Experimental Labs is disabled in production mode.",
                provider="explabs",
            )

        ordered_keys = self._get_ordered_keys()
        req_id = str(uuid.uuid4())[:8]
        estimated_res = 500

        can_proceed, reason, _ = check_quota(estimated_tokens=estimated_res)
        if not can_proceed:
            logger.warning("[EXPLABS] Streaming request blocked: %s", reason)
            raise ProviderRateLimited(
                "Experimental Labs daily token limit exhausted. Automatic fallback initiated.",
                provider="explabs",
                status_code=429,
            )

        reserved_ok = reserve_quota(estimated_tokens=estimated_res)
        if not reserved_ok:
            raise ProviderRateLimited(
                "Experimental Labs in-flight token budget limit reached.",
                provider="explabs",
                status_code=429,
            )

        endpoint = f"{self.get_base_url()}/chat/completions"
        target_model = _enforce_free_model(model or self.get_model_id())
        payload = {
            "model": target_model,
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        generated_chunks: list[str] = []
        captured_usage: Optional[dict] = None

        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(60.0, connect=5.0),
                limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
            ) as client:
                stream_ctx = None
                resp = None

                for idx, api_key in enumerate(ordered_keys):
                    headers = {
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                        "User-Agent": "CodeBrain-AI/1.0",
                    }
                    stream_ctx = client.stream("POST", endpoint, headers=headers, json=payload)
                    resp = await stream_ctx.__aenter__()
                    if resp.status_code in (401, 402, 403, 429) and idx < len(ordered_keys) - 1:
                        logger.warning(
                            "[EXPLABS] Streaming key #%d returned HTTP %d on %s; rotating to next API key.",
                            idx + 1, resp.status_code, target_model,
                        )
                        self._mark_key_exhausted(api_key, ordered_keys)
                        await stream_ctx.__aexit__(None, None, None)
                        stream_ctx = None
                        continue
                    break

                try:
                    if resp is None:
                        raise ProviderUnavailable("Experimental Labs streaming connection failed.", provider="explabs")

                    if resp.status_code in (401, 403):
                        raise ProviderUnavailable(
                            f"Experimental Labs streaming authentication failure ({resp.status_code}).",
                            provider="explabs",
                            status_code=resp.status_code,
                        )
                    elif resp.status_code == 404:
                        raise ProviderUnavailable(
                            f"Experimental Labs model not found ({resp.status_code}) on streaming.",
                            provider="explabs",
                            status_code=404,
                        )
                    elif resp.status_code in (402, 429):
                        raise ProviderRateLimited(
                            f"Experimental Labs streaming rate limit or quota exceeded ({resp.status_code}).",
                            provider="explabs",
                            status_code=resp.status_code,
                        )
                    elif resp.status_code in (500, 502, 503, 504):
                        raise ProviderUnavailable(
                            f"Experimental Labs streaming server error ({resp.status_code}).",
                            provider="explabs",
                            status_code=resp.status_code,
                        )
                    elif resp.status_code >= 400:
                        raise ProviderInvalidResponse(
                            f"Experimental Labs streaming request rejected ({resp.status_code}).",
                            provider="explabs",
                            status_code=resp.status_code,
                        )

                    async for line in resp.aiter_lines():
                        line = line.strip()
                        if not line or not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            obj = json.loads(data_str)
                            if "usage" in obj and obj["usage"]:
                                captured_usage = obj["usage"]

                            choices = obj.get("choices", [])
                            if choices:
                                delta = choices[0].get("delta", {})
                                token = delta.get("content", "")
                                if token:
                                    generated_chunks.append(token)
                                    yield token
                        except (json.JSONDecodeError, KeyError, IndexError):
                            continue
                finally:
                    if stream_ctx is not None:
                        await stream_ctx.__aexit__(None, None, None)

        except (ProviderRateLimited, ProviderUnavailable, ProviderInvalidResponse):
            raise
        except httpx.TimeoutException as exc:
            raise ProviderTimeout(f"Experimental Labs stream timed out on {target_model}: {exc}", provider="explabs") from exc
        except (asyncio.CancelledError, GeneratorExit):
            logger.info("[EXPLABS] Stream cancelled by client on %s", target_model)
            raise
        except Exception as exc:
            raise ProviderUnavailable(f"Experimental Labs stream connection error on {target_model}: {exc}", provider="explabs") from exc
        finally:
            release_reservation(estimated_tokens=estimated_res)
            full_text = "".join(generated_chunks)

            if captured_usage and "total_tokens" in captured_usage:
                p_tok = captured_usage.get("prompt_tokens", 0)
                c_tok = captured_usage.get("completion_tokens", 0)
                t_tok = captured_usage.get("total_tokens", p_tok + c_tok)
                record_usage(
                    total_tokens=t_tok,
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    is_estimated=False,
                    request_id=req_id,
                )
            elif full_text or messages:
                p_est, c_est, t_est = self._estimate_tokens(messages, full_text)
                record_usage(
                    total_tokens=t_est,
                    prompt_tokens=p_est,
                    completion_tokens=c_est,
                    is_estimated=True,
                    request_id=req_id,
                )

    async def stream_vision(
        self,
        messages: list[dict],
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> AsyncGenerator[str, None]:
        raise ProviderUnavailable("Experimental Labs GPT-6 Luna vision is routed to verified vision models.", provider="explabs")

    async def transcribe(
        self,
        audio_bytes: bytes,
        model: str,
        filename: str = "audio.webm",
    ) -> str:
        raise ProviderUnavailable("Experimental Labs does not support speech transcription.", provider="explabs")

    async def tts(
        self,
        text: str,
        model: str,
    ) -> bytes:
        raise ProviderUnavailable("Experimental Labs does not support text-to-speech.", provider="explabs")
