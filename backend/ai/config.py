"""
backend/ai/config.py
--------------------
Configuration and routing matrix for the centralized AI router.
All models and endpoints can be customized via environment variables.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal

ProviderType = Literal["groq", "nvidia"]
TaskType = Literal[
    "chat",
    "code",
    "debug",
    "simple",
    "hard_reasoning",
    "large_repo",
    "document",
    "vision",
    "transcribe",
    "tts",
    "realtime_voice",
]


@dataclass(frozen=True)
class RouteTarget:
    provider: ProviderType
    model: str


@dataclass(frozen=True)
class TaskRoute:
    primary: RouteTarget
    fallback: RouteTarget | None = None


def get_large_context_threshold() -> int:
    """Character/token threshold to switch from code to hard_reasoning."""
    return int(os.environ.get("AI_LARGE_CONTEXT_THRESHOLD", "12000"))


def get_routing_table() -> dict[str, TaskRoute]:
    """
    Returns the task routing table with env-configured model names.
    """
    # Environment variable overrides
    chat_model = os.environ.get("AI_CHAT_MODEL", "openai/gpt-oss-120b")
    code_model = os.environ.get("AI_CODE_MODEL", "openai/gpt-oss-120b")
    debug_model = os.environ.get("AI_DEBUG_MODEL", "openai/gpt-oss-120b")
    simple_model = os.environ.get("AI_SIMPLE_MODEL", "openai/gpt-oss-20b")
    reasoning_model = os.environ.get("AI_REASONING_MODEL", "nvidia/nemotron-3-ultra-550b-a55b")
    document_model = os.environ.get("AI_DOCUMENT_MODEL", "nvidia/nemotron-3-ultra-550b-a55b")
    large_repo_model = os.environ.get("AI_LARGE_REPO_MODEL", "nvidia/nemotron-3-ultra-550b-a55b")
    
    # Vision models
    vision_primary = os.environ.get("AI_VISION_PRIMARY_MODEL", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning")
    vision_fallback = os.environ.get("AI_VISION_FALLBACK_MODEL", "qwen/qwen3.6-27b")

    # STT / TTS models
    stt_primary = os.environ.get("AI_STT_MODEL", "whisper-large-v3-turbo")
    stt_fallback = os.environ.get("AI_STT_FALLBACK_MODEL", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning")
    tts_primary = os.environ.get("AI_TTS_MODEL", "canopylabs/orpheus-v1-english")

    return {
        "chat": TaskRoute(
            primary=RouteTarget(provider="groq", model=chat_model),
            fallback=RouteTarget(provider="nvidia", model=reasoning_model),
        ),
        "code": TaskRoute(
            primary=RouteTarget(provider="groq", model=code_model),
            fallback=RouteTarget(provider="nvidia", model=reasoning_model),
        ),
        "debug": TaskRoute(
            primary=RouteTarget(provider="groq", model=debug_model),
            fallback=RouteTarget(provider="nvidia", model=reasoning_model),
        ),
        "simple": TaskRoute(
            primary=RouteTarget(provider="groq", model=simple_model),
            fallback=RouteTarget(provider="groq", model=chat_model),
        ),
        "hard_reasoning": TaskRoute(
            primary=RouteTarget(provider="nvidia", model=reasoning_model),
            fallback=RouteTarget(provider="groq", model=chat_model),
        ),
        "large_repo": TaskRoute(
            primary=RouteTarget(provider="nvidia", model=large_repo_model),
            fallback=RouteTarget(provider="groq", model=chat_model),
        ),
        "document": TaskRoute(
            primary=RouteTarget(provider="nvidia", model=document_model),
            fallback=RouteTarget(provider="groq", model=chat_model),
        ),
        "vision": TaskRoute(
            primary=RouteTarget(provider="nvidia", model=vision_primary),
            fallback=RouteTarget(provider="groq", model=vision_fallback),
        ),
        "transcribe": TaskRoute(
            primary=RouteTarget(provider="groq", model=stt_primary),
            fallback=RouteTarget(provider="nvidia", model=stt_fallback),
        ),
        "tts": TaskRoute(
            primary=RouteTarget(provider="groq", model=tts_primary),
            fallback=None,
        ),
        "realtime_voice": TaskRoute(
            primary=RouteTarget(provider="nvidia", model="nemotron-voicechat"),
            fallback=RouteTarget(provider="groq", model=chat_model),
        ),
    }
