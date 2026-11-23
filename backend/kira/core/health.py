"""Startup dependency checks with a concise Loguru report."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx
from loguru import logger

from kira.config import settings
from kira.providers.embedding import tei_health_status
from kira.providers.ocr import PaddleOCR
from kira.providers.storage import get_client as get_minio_client
from kira.providers.vector_store import QdrantVectorStore
from kira.worker import celery_app


@dataclass(frozen=True)
class ServiceHealth:
    """Outcome of one startup dependency check."""

    name: str
    state: str
    detail: str
    latency_ms: float | None = None


async def _check_service(
    name: str,
    check: Callable[[], Awaitable[bool | str | ServiceHealth]],
) -> ServiceHealth:
    started_at = time.perf_counter()
    try:
        result = await asyncio.wait_for(check(), timeout=settings.service_health_timeout_seconds)
        latency_ms = (time.perf_counter() - started_at) * 1000
        if isinstance(result, ServiceHealth):
            return ServiceHealth(result.name, result.state, result.detail, latency_ms)
        if result is False:
            return ServiceHealth(name, "DOWN", "health check returned false", latency_ms)
        return ServiceHealth(
            name, "UP", result if isinstance(result, str) else "reachable", latency_ms
        )
    except Exception as exc:
        latency_ms = (time.perf_counter() - started_at) * 1000
        return ServiceHealth(name, "DOWN", f"{type(exc).__name__}: {exc}", latency_ms)


async def _check_minio() -> bool:
    return await asyncio.to_thread(lambda: get_minio_client().bucket_exists(settings.minio_bucket))


async def _check_redis() -> bool:
    def ping() -> bool:
        from redis import Redis

        client = Redis.from_url(
            settings.celery_broker_url,
            socket_connect_timeout=settings.service_health_timeout_seconds,
            socket_timeout=settings.service_health_timeout_seconds,
        )
        try:
            return bool(client.ping())
        finally:
            client.close()

    return await asyncio.to_thread(ping)


async def _check_celery_worker() -> str | bool:
    timeout = min(
        settings.celery_health_timeout_seconds,
        max(0.1, settings.service_health_timeout_seconds - 0.5),
    )
    replies = await asyncio.to_thread(
        celery_app.control.ping,
        timeout=timeout,
    )
    if not replies:
        return False
    return f"{len(replies)} worker(s) replied"


async def _check_ocr() -> bool | ServiceHealth:
    if not settings.ocr_enabled:
        return ServiceHealth("PaddleOCR", "SKIP", "disabled")
    if not settings.ocr_base_url:
        return ServiceHealth("PaddleOCR", "SKIP", "not configured")
    return await PaddleOCR().health_check()


async def _check_tei(base_url: str, kind: str) -> str:
    """Probe a self-hosted TEI server (or gateway) for one model kind."""
    timeout = max(0.1, settings.service_health_timeout_seconds - 0.5)
    status = await tei_health_status(base_url, kind, settings.tei_api_key, timeout)
    if status != 200:
        raise RuntimeError(f"HTTP {status}")
    return "HTTP 200"


async def _check_llm() -> str:
    """The OpenAI-compatible server lists its models at ``{base}/models``."""
    headers = {"Authorization": f"Bearer {settings.llm_api_key}"} if settings.llm_api_key else {}
    timeout = max(0.1, settings.service_health_timeout_seconds - 0.5)
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.get(f"{settings.llm_base_url.rstrip('/')}/models", headers=headers)
    if response.status_code != 200:
        raise RuntimeError(f"HTTP {response.status_code}")
    return settings.llm_model or "reachable"


async def log_startup_service_health() -> list[ServiceHealth]:
    """Run non-database checks concurrently and emit their Loguru status report."""
    dependency_checks = await asyncio.gather(
        _check_service("Qdrant", QdrantVectorStore().health_check),
        _check_service("MinIO", _check_minio),
        _check_service("Redis", _check_redis),
        _check_service("Celery worker", _check_celery_worker),
        _check_service("TEI embedding", lambda: _check_tei(settings.tei_base_url, "embedding")),
        _check_service("TEI reranker", lambda: _check_tei(settings.tei_rerank_url, "rerank")),
        _check_service("LLM", _check_llm),
        _check_service("PaddleOCR", _check_ocr),
    )
    checks = [ServiceHealth("PostgreSQL", "UP", "schema initialized"), *dependency_checks]

    logger.info("Startup dependency health report:")
    for check in checks:
        latency = f" in {check.latency_ms:.0f} ms" if check.latency_ms is not None else ""
        message = f"{check.name:<15} {check.state:<4} {check.detail}{latency}"
        if check.state in {"UP", "SKIP"}:
            logger.info(message)
        else:
            logger.warning(message)

    return checks
