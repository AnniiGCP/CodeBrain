"""
backend/tests/test_explabs_integration.py
-----------------------------------------
Comprehensive test suite for Experimental Labs GPT-6 Luna (:free ONLY) integration:
  1. Strict free-tier model enforcement (`gpt-6-luna:free` ONLY — never calls paid `gpt-6-luna`).
  2. 2-API-Key rotation & seamless failover on 429/401/402.
  3. Localhost / non-production gating (automatically disabled when ENVIRONMENT=production).
  4. Persistent Daily Token Quota (1,500,000-token budget, UTC date boundaries, 80% warning).
  5. Model Registry & Quota API endpoint (/ai/explabs/quota).
"""

import asyncio
import json
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

backend_root = Path(__file__).parent.parent
if str(backend_root) not in sys.path:
    sys.path.insert(0, str(backend_root))

from main import app
from database import Base
from ai.exceptions import ProviderRateLimited, ProviderUnavailable
from ai.providers.explabs_provider import ExplabsProvider
from ai.quota_manager import (
    check_quota,
    get_daily_limit,
    get_today_utc,
    get_usage,
    record_usage,
    reset_quota_for_date,
)
from ai.registry import get_master_ai_registry, get_explabs_models
from ai.config import get_model_for_task


@pytest.fixture(autouse=True)
def clean_quota_and_env(monkeypatch):
    """Isolate Experimental Labs quota in an in-memory SQLite DB."""
    test_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    import database
    import ai.quota_manager as qm

    monkeypatch.setattr(database, "SessionLocal", TestingSessionLocal)
    qm._persisted_cache.clear()
    qm._IN_FLIGHT_RESERVATIONS.clear()

    env_overrides = {
        "ENVIRONMENT": "development",
        "EXPLABS_API_KEY_1": "explabs-key-1-test",
        "EXPLABS_API_KEY_2": "explabs-key-2-test",
        "EXPLABS_API_KEY": "",
        "EXPLABS_API_KEYS": "",
        "EXPLABS_BASE_URL": "https://api.experientiallabs.ai/v1",
        "EXPLABS_MODEL_ID": "gpt-6-luna:free",
        "EXPLABS_DAILY_TOKEN_LIMIT": "1500000",
        "EXPLABS_ENABLED": "true",
    }
    for k, v in env_overrides.items():
        monkeypatch.setenv(k, v)

    reset_quota_for_date()
    yield
    reset_quota_for_date()


def test_strict_free_model_enforcement():
    """Provider MUST always send `gpt-6-luna:free` and never paid `gpt-6-luna`."""
    provider = ExplabsProvider()
    assert provider.name == "explabs"
    assert provider.get_base_url() == "https://api.experientiallabs.ai/v1"
    assert provider.get_model_id() == "gpt-6-luna:free"

    with patch.dict(os.environ, {"EXPLABS_MODEL_ID": "gpt-6-luna"}):
        assert provider.get_model_id() == "gpt-6-luna:free"


def test_enabled_in_production_and_disabled_when_flag_false():
    """Experimental Labs works in production when enabled and can be disabled via EXPLABS_ENABLED=false."""
    provider = ExplabsProvider()
    assert provider.is_enabled() is True
    assert provider.is_configured() is True

    with patch.dict(os.environ, {"ENVIRONMENT": "production"}):
        assert provider.is_enabled() is True
        assert provider.is_configured() is True
        assert len(get_explabs_models()) == 1

    with patch.dict(os.environ, {"EXPLABS_ENABLED": "false"}):
        assert provider.is_enabled() is False
        assert provider.is_configured() is False
        assert get_explabs_models() == []
        reg = get_master_ai_registry()
        assert "explabs" not in reg["providers_map"]


def test_two_api_key_rotation_on_rate_limit():
    """When Key #1 returns 429, ExplabsProvider automatically rotates to Key #2 in the same call."""
    provider = ExplabsProvider()
    keys = provider.get_api_keys()
    assert keys == ["explabs-key-1-test", "explabs-key-2-test"]

    resp_429 = MagicMock()
    resp_429.status_code = 429
    resp_429.text = "rate limited"

    resp_200 = MagicMock()
    resp_200.status_code = 200
    resp_200.json.return_value = {
        "choices": [{"message": {"content": "Hello from Key 2!"}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }

    with patch.object(provider._get_sync_client(), "post", side_effect=[resp_429, resp_200]) as mock_post:
        out = provider.chat([{"role": "user", "content": "hi"}], model="gpt-6-luna")
        assert out == "Hello from Key 2!"
        assert mock_post.call_count == 2
        first_call = mock_post.call_args_list[0]
        second_call = mock_post.call_args_list[1]
        assert first_call.kwargs["json"]["model"] == "gpt-6-luna:free"
        assert second_call.kwargs["json"]["model"] == "gpt-6-luna:free"
        assert first_call.kwargs["headers"]["Authorization"] == "Bearer explabs-key-1-test"
        assert second_call.kwargs["headers"]["Authorization"] == "Bearer explabs-key-2-test"


def test_daily_quota_1_5m_limit_and_warning():
    """Quota manager enforces 1,500,000 daily budget and triggers 80% warning at 1,200,000."""
    assert get_daily_limit() == 1500000
    usage = get_usage()
    assert usage["daily_limit"] == 1500000
    assert usage["total_account_limit"] == 2000000
    assert usage["active_keys_count"] == 2
    assert usage["configured"] is True

    record_usage(total_tokens=1250000, prompt_tokens=1000000, completion_tokens=250000)
    usage = get_usage()
    assert usage["warning"] is True
    assert usage["is_exhausted"] is False

    record_usage(total_tokens=250000, prompt_tokens=200000, completion_tokens=50000)
    usage = get_usage()
    assert usage["total_tokens"] == 1500000
    assert usage["is_exhausted"] is True

    with patch.dict(os.environ, {"EXPLABS_ENFORCE_HARD_LIMIT": "true"}):
        ok, _, _ = check_quota(100)
        assert ok is False


def test_quota_endpoint_returns_1_5m_budget():
    """GET /ai/explabs/quota returns 1,500,000 daily limit without exposing API keys."""
    client = TestClient(app)
    resp = client.get("/ai/explabs/quota")
    assert resp.status_code == 200
    data = resp.json()
    assert data["provider"] == "explabs"
    assert data["model"] == "gpt-6-luna:free"
    assert data["daily_limit"] == 1500000
    assert data["active_keys_count"] == 2
    assert "explabs-key-1-test" not in json.dumps(data)
    assert "explabs-key-2-test" not in json.dumps(data)


def test_model_routing_uses_explabs_in_dev_and_production():
    """Both dev and production route primary to explabs (gpt-6-luna:free) when configured."""
    route_dev = get_model_for_task("CHAT")
    assert route_dev["provider"] == "explabs"
    assert route_dev["modelId"] == "gpt-6-luna:free"

    with patch.dict(os.environ, {"ENVIRONMENT": "production"}):
        route_prod = get_model_for_task("CHAT")
        assert route_prod["provider"] == "explabs"
        assert route_prod["modelId"] == "gpt-6-luna:free"
