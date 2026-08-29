"""
docgen/groq_client.py
---------------------
Compatibility facade redirecting through the centralized AI router (backend/ai/router.py).
Maintains exact backward-compatible interfaces for all docgen callers.
"""
from __future__ import annotations

import logging
from typing import AsyncGenerator

from ai.router import route_chat, route_reasoning, route_vision

logger = logging.getLogger(__name__)


def call_groq(
    messages: list[dict],
    max_tokens: int = 3500,
    temperature: float = 0.2,
) -> str:
    """
    Synchronous AI call routed through the centralized router (defaults to document/reasoning).
    """
    return route_reasoning(
        messages=messages,
        task_type="document",
        stream=False,
        temperature=temperature,
        max_tokens=max_tokens,
    )


async def stream_groq(
    messages: list[dict],
    max_tokens: int = 2048,
    temperature: float = 0.2,
) -> AsyncGenerator[str, None]:
    """
    Async streaming routed through the centralized router (chat task).
    """
    async for token in route_chat(
        messages=messages,
        task_type="chat",
        stream=True,
        temperature=temperature,
        max_tokens=max_tokens,
    ):
        yield token


async def stream_groq_vision(
    messages: list[dict],
    max_tokens: int = 2048,
    temperature: float = 0.2,
) -> AsyncGenerator[str, None]:
    """
    Async vision streaming routed through the centralized router (vision task).
    """
    async for token in route_vision(
        messages=messages,
        stream=True,
        temperature=temperature,
        max_tokens=max_tokens,
    ):
        yield token
