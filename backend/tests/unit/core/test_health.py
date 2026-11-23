"""Tests for startup dependency status reporting."""

from unittest.mock import AsyncMock, patch

import httpx
import pytest

from kira.core import health as startup_health
from kira.core.health import _check_celery_worker, _check_service


@pytest.mark.asyncio
async def test_check_service_reports_up_with_detail() -> None:
    async def healthy() -> str:
        return "ready"

    result = await _check_service("Example", healthy)

    assert result.name == "Example"
    assert result.state == "UP"
    assert result.detail == "ready"
    assert result.latency_ms is not None


@pytest.mark.asyncio
async def test_check_service_reports_down_without_raising() -> None:
    async def unavailable() -> bool:
        return False

    result = await _check_service("Example", unavailable)

    assert result.state == "DOWN"
    assert result.detail == "health check returned false"


@pytest.mark.asyncio
async def test_celery_health_check_uses_its_own_short_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: dict[str, float] = {}

    def ping(*, timeout: float) -> list[dict[str, str]]:
        observed["timeout"] = timeout
        return [{"worker@example": "pong"}]

    async def run_inline(function, *args, **kwargs):
        return function(*args, **kwargs)

    monkeypatch.setattr(startup_health.celery_app.control, "ping", ping)
    monkeypatch.setattr(startup_health.asyncio, "to_thread", run_inline)

    result = await _check_celery_worker()

    assert result == "1 worker(s) replied"
    assert observed["timeout"] == 1.0


@pytest.mark.asyncio
async def test_tei_health_uses_the_gateway_path_for_the_model_kind() -> None:
    response = httpx.Response(503)
    with patch("httpx.AsyncClient.get", new_callable=AsyncMock, return_value=response) as get:
        result = await _check_service(
            "TEI reranker", lambda: startup_health._check_tei("http://tei.local/", "rerank")
        )

    assert result.state == "DOWN"
    assert "HTTP 503" in result.detail
    assert [call.args[0] for call in get.await_args_list] == ["http://tei.local/health/rerank"]


@pytest.mark.asyncio
async def test_tei_health_falls_back_to_plain_health_on_404() -> None:
    responses = [httpx.Response(404), httpx.Response(200)]
    with patch("httpx.AsyncClient.get", new_callable=AsyncMock, side_effect=responses) as get:
        result = await _check_service(
            "TEI embedding", lambda: startup_health._check_tei("http://tei.local", "embedding")
        )

    assert result.state == "UP"
    assert [call.args[0] for call in get.await_args_list] == [
        "http://tei.local/health/embedding",
        "http://tei.local/health",
    ]


@pytest.mark.asyncio
async def test_startup_report_covers_the_on_prem_stack(monkeypatch: pytest.MonkeyPatch) -> None:
    observed: list[str] = []

    async def fake_check_service(name, check):
        observed.append(name)
        return startup_health.ServiceHealth(name, "UP", "ready")

    monkeypatch.setattr(startup_health, "_check_service", fake_check_service)

    await startup_health.log_startup_service_health()

    assert {"Qdrant", "MinIO", "Redis", "TEI embedding", "TEI reranker", "PaddleOCR"} <= set(
        observed
    )
