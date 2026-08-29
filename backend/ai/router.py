"""
backend/ai/router.py
--------------------
Centralized AI Router for Groq and NVIDIA NIM.
Dispatches requests based on task type with automatic fallback, mid-stream interruption protection,
and structured observability logging.
"""
from __future__ import annotations

import base64
import logging
import time
from typing import AsyncGenerator, Literal

from ai.config import TaskType, get_routing_table
from ai.exceptions import (
    AIProviderError,
    AllProvidersFailedError,
    ProviderInvalidResponse,
    ProviderRateLimited,
    ProviderTimeout,
    ProviderUnavailable,
)
from ai.providers.base import AIProvider
from ai.providers.groq_provider import GroqProvider
from ai.providers.nvidia_provider import NvidiaProvider
from pathlib import Path

logger = logging.getLogger("ai.router")
logger.setLevel(logging.INFO)
# Also log to a persistent file for easy auditing
_log_file = Path(__file__).parent.parent / "ai_router.log"
_fh = logging.FileHandler(_log_file, mode="a", encoding="utf-8")
_fh.setLevel(logging.INFO)
_fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
logger.addHandler(_fh)

# Registry of providers
_PROVIDERS: dict[str, AIProvider] = {
    "groq": GroqProvider(),
    "nvidia": NvidiaProvider(),
}


def _get_provider(name: str) -> AIProvider:
    provider = _PROVIDERS.get(name)
    if not provider:
        raise AIProviderError(f"Unknown AI provider '{name}'. Only 'groq' and 'nvidia' are supported.")
    return provider


def _log_event(
    task: str,
    provider: str,
    model: str,
    status: str | int,
    latency_ms: int | None = None,
    is_fallback: bool = False,
    error_cat: str | None = None,
) -> None:
    """Emits structured observability log line."""
    prefix = "[AI] fallback" if is_fallback else f"[AI] task={task}"
    lat_str = f" latency={latency_ms}ms" if latency_ms is not None else ""
    fb_str = " fallback_used=true" if is_fallback else ""
    err_str = f" error_category={error_cat}" if error_cat else ""
    log_line = f"{prefix} provider={provider} model={model} status={status}{lat_str}{fb_str}{err_str}"
    if str(status) in ("success", "200"):
        logger.info(log_line)
    else:
        logger.warning(log_line)


# ── Chat & Reasoning Dispatchers ───────────────────────────────────────────────

def _execute_sync_chat(
    task_type: TaskType,
    messages: list[dict],
    temperature: float = 0.2,
    max_tokens: int = 2048,
    response_format: dict | None = None,
) -> str:
    """Executes synchronous chat with automated fallback cascading."""
    routes = get_routing_table()
    route = routes.get(task_type, routes["chat"])

    primary = route.primary
    fallback = route.fallback

    # 1. Try Primary Provider
    t0 = time.time()
    primary_prov = _get_provider(primary.provider)
    try:
        res = primary_prov.chat(
            messages=messages,
            model=primary.model,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format=response_format,
        )
        latency = int((time.time() - t0) * 1000)
        _log_event(task=task_type, provider=primary.provider, model=primary.model, status="success", latency_ms=latency)
        return res
    except Exception as exc:
        latency = int((time.time() - t0) * 1000)
        status_code = getattr(exc, "status_code", "error")
        _log_event(
            task=task_type,
            provider=primary.provider,
            model=primary.model,
            status=status_code,
            latency_ms=latency,
            error_cat=exc.__class__.__name__,
        )
        if not fallback:
            raise AllProvidersFailedError(errors=[exc]) from exc

    # 2. Try Fallback Provider
    t1 = time.time()
    fallback_prov = _get_provider(fallback.provider)
    try:
        res = fallback_prov.chat(
            messages=messages,
            model=fallback.model,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format=response_format,
        )
        latency = int((time.time() - t1) * 1000)
        _log_event(task=task_type, provider=fallback.provider, model=fallback.model, status="success", latency_ms=latency, is_fallback=True)
        return res
    except Exception as exc:
        latency = int((time.time() - t1) * 1000)
        status_code = getattr(exc, "status_code", "error")
        _log_event(
            task=task_type,
            provider=fallback.provider,
            model=fallback.model,
            status=status_code,
            latency_ms=latency,
            is_fallback=True,
            error_cat=exc.__class__.__name__,
        )
        raise AllProvidersFailedError(errors=[exc]) from exc


async def _execute_stream_chat(
    task_type: TaskType,
    messages: list[dict],
    temperature: float = 0.2,
    max_tokens: int = 2048,
) -> AsyncGenerator[str, None]:
    """
    Executes streaming chat with pre-stream fallback and mid-stream interruption protection.
    """
    routes = get_routing_table()
    route = routes.get(task_type, routes["chat"])

    primary = route.primary
    fallback = route.fallback

    t0 = time.time()
    tokens_yielded = 0
    primary_prov = _get_provider(primary.provider)

    try:
        async for token in primary_prov.stream_chat(
            messages=messages,
            model=primary.model,
            temperature=temperature,
            max_tokens=max_tokens,
        ):
            tokens_yielded += 1
            yield token

        latency = int((time.time() - t0) * 1000)
        _log_event(task=task_type, provider=primary.provider, model=primary.model, status="success", latency_ms=latency)
        return
    except Exception as exc:
        latency = int((time.time() - t0) * 1000)
        status_code = getattr(exc, "status_code", "error")
        _log_event(
            task=task_type,
            provider=primary.provider,
            model=primary.model,
            status=status_code,
            latency_ms=latency,
            error_cat=exc.__class__.__name__,
        )

        # If interrupted mid-stream (already yielded tokens), do NOT restart a fresh stream
        if tokens_yielded > 0:
            yield "\n\n[ERROR: Stream interrupted due to provider capacity. Please retry.]\n"
            return

        if not fallback:
            yield "\n[ERROR: All configured AI providers are temporarily unavailable. Please try again later.]\n"
            return

    # Fallback Stream
    t1 = time.time()
    fallback_prov = _get_provider(fallback.provider)
    fb_tokens = 0
    try:
        async for token in fallback_prov.stream_chat(
            messages=messages,
            model=fallback.model,
            temperature=temperature,
            max_tokens=max_tokens,
        ):
            fb_tokens += 1
            yield token

        latency = int((time.time() - t1) * 1000)
        _log_event(task=task_type, provider=fallback.provider, model=fallback.model, status="success", latency_ms=latency, is_fallback=True)
    except Exception as exc:
        latency = int((time.time() - t1) * 1000)
        status_code = getattr(exc, "status_code", "error")
        _log_event(
            task=task_type,
            provider=fallback.provider,
            model=fallback.model,
            status=status_code,
            latency_ms=latency,
            is_fallback=True,
            error_cat=exc.__class__.__name__,
        )
        if fb_tokens > 0:
            yield "\n\n[ERROR: Fallback stream interrupted. Please retry.]\n"
        else:
            yield "\n[ERROR: Both free AI providers are temporarily unavailable. Please try again later.]\n"


# ── Public Router API ─────────────────────────────────────────────────────────

def route_chat(
    messages: list[dict],
    task_type: Literal["chat", "code", "debug", "simple"] = "chat",
    stream: bool = False,
    temperature: float = 0.2,
    max_tokens: int = 2048,
    response_format: dict | None = None,
):
    """
    Route a chat or code task to the appropriate provider + model.
    """
    if stream:
        return _execute_stream_chat(
            task_type=task_type,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
    return _execute_sync_chat(
        task_type=task_type,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
        response_format=response_format,
    )


def route_reasoning(
    messages: list[dict],
    task_type: Literal["hard_reasoning", "large_repo", "document"] = "document",
    stream: bool = False,
    temperature: float = 0.2,
    max_tokens: int = 4096,
):
    """
    Route complex reasoning, documentation, or large codebase tasks to high-capacity reasoning models.
    """
    if stream:
        return _execute_stream_chat(
            task_type=task_type,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
    return _execute_sync_chat(
        task_type=task_type,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
    )


async def route_vision(
    image_bytes: bytes | None = None,
    prompt: str = "",
    messages: list[dict] | None = None,
    mime_type: str = "image/png",
    stream: bool = True,
    temperature: float = 0.2,
    max_tokens: int = 2048,
) -> AsyncGenerator[str, None]:
    """
    Route multimodal image/screenshot queries.
    Builds the vision content payload if image_bytes is provided.
    """
    if messages is None:
        messages = []

    if image_bytes:
        b64_img = base64.b64encode(image_bytes).decode("utf-8")
        data_uri = f"data:{mime_type};base64,{b64_img}"
        vision_user_msg = {
            "role": "user",
            "content": [
                {"type": "text", "text": prompt or "Analyze this image and explain any errors or code issues found."},
                {"type": "image_url", "image_url": {"url": data_uri}},
            ],
        }
        # Prepend system message if any was present
        sys_msgs = [m for m in messages if m.get("role") == "system"]
        messages = sys_msgs + [vision_user_msg]

    routes = get_routing_table()
    route = routes["vision"]
    primary = route.primary
    fallback = route.fallback

    t0 = time.time()
    tokens_yielded = 0
    primary_prov = _get_provider(primary.provider)

    try:
        async for token in primary_prov.stream_vision(
            messages=messages,
            model=primary.model,
            temperature=temperature,
            max_tokens=max_tokens,
        ):
            tokens_yielded += 1
            yield token

        latency = int((time.time() - t0) * 1000)
        _log_event(task="vision", provider=primary.provider, model=primary.model, status="success", latency_ms=latency)
        return
    except Exception as exc:
        latency = int((time.time() - t0) * 1000)
        status_code = getattr(exc, "status_code", "error")
        _log_event(
            task="vision",
            provider=primary.provider,
            model=primary.model,
            status=status_code,
            latency_ms=latency,
            error_cat=exc.__class__.__name__,
        )

        if tokens_yielded > 0:
            yield "\n\n[ERROR: Vision stream interrupted. Please retry.]\n"
            return

        if not fallback:
            yield "\n[ERROR: Both free AI vision providers are temporarily unavailable. Please try again later.]\n"
            return

    # Fallback Vision Stream
    t1 = time.time()
    fallback_prov = _get_provider(fallback.provider)
    fb_tokens = 0
    try:
        async for token in fallback_prov.stream_vision(
            messages=messages,
            model=fallback.model,
            temperature=temperature,
            max_tokens=max_tokens,
        ):
            fb_tokens += 1
            yield token

        latency = int((time.time() - t1) * 1000)
        _log_event(task="vision", provider=fallback.provider, model=fallback.model, status="success", latency_ms=latency, is_fallback=True)
    except Exception as exc:
        latency = int((time.time() - t1) * 1000)
        status_code = getattr(exc, "status_code", "error")
        _log_event(
            task="vision",
            provider=fallback.provider,
            model=fallback.model,
            status=status_code,
            latency_ms=latency,
            is_fallback=True,
            error_cat=exc.__class__.__name__,
        )
        if fb_tokens > 0:
            yield "\n\n[ERROR: Vision fallback stream interrupted. Please retry.]\n"
        else:
            yield "\n[ERROR: Both free AI providers are temporarily unavailable. Please try again later.]\n"


async def route_transcribe(audio_bytes: bytes, filename: str = "audio.webm") -> str:
    """
    Route audio transcription (Speech-to-Text).
    """
    routes = get_routing_table()
    route = routes["transcribe"]
    primary = route.primary
    fallback = route.fallback

    t0 = time.time()
    primary_prov = _get_provider(primary.provider)
    try:
        res = await primary_prov.transcribe(audio_bytes=audio_bytes, model=primary.model, filename=filename)
        latency = int((time.time() - t0) * 1000)
        _log_event(task="transcribe", provider=primary.provider, model=primary.model, status="success", latency_ms=latency)
        return res
    except Exception as exc:
        latency = int((time.time() - t0) * 1000)
        status_code = getattr(exc, "status_code", "error")
        _log_event(task="transcribe", provider=primary.provider, model=primary.model, status=status_code, latency_ms=latency, error_cat=exc.__class__.__name__)
        if not fallback:
            raise AllProvidersFailedError("Audio transcription unavailable.", errors=[exc]) from exc

    t1 = time.time()
    fallback_prov = _get_provider(fallback.provider)
    try:
        res = await fallback_prov.transcribe(audio_bytes=audio_bytes, model=fallback.model, filename=filename)
        latency = int((time.time() - t1) * 1000)
        _log_event(task="transcribe", provider=fallback.provider, model=fallback.model, status="success", latency_ms=latency, is_fallback=True)
        return res
    except Exception as exc:
        latency = int((time.time() - t1) * 1000)
        status_code = getattr(exc, "status_code", "error")
        _log_event(task="transcribe", provider=fallback.provider, model=fallback.model, status=status_code, latency_ms=latency, is_fallback=True, error_cat=exc.__class__.__name__)
        raise AllProvidersFailedError("Both audio transcription providers are temporarily unavailable.", errors=[exc]) from exc


async def route_tts(text: str) -> bytes:
    """
    Route text-to-speech audio synthesis.
    """
    routes = get_routing_table()
    route = routes["tts"]
    primary = route.primary
    primary_prov = _get_provider(primary.provider)
    return await primary_prov.tts(text=text, model=primary.model)
