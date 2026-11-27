"""Request-local timing and model-call counters for chat workflows."""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from uuid import uuid4

from loguru import logger


@dataclass
class RequestTrace:
    """Bounded counters that never contain user or document content."""

    request_id: str = field(default_factory=lambda: str(uuid4()))
    started: float = field(default_factory=time.perf_counter)
    capture_usage: bool = False
    input_tokens: int | None = 0
    output_tokens: int | None = 0
    first_model_token_ms: int | None = None
    search_calls: int = 0
    model_calls: int = 0
    calls_by_stage: dict[str, int] = field(default_factory=dict)


_trace: ContextVar[RequestTrace | None] = ContextVar("chat_request_trace", default=None)
_stage: ContextVar[str] = ContextVar("chat_request_stage", default="unknown")


@contextmanager
def request_trace(*, capture_usage: bool = False) -> Iterator[RequestTrace]:
    """Create one trace for a non-stream or stream chat request."""
    trace = RequestTrace(capture_usage=capture_usage)
    token = _trace.set(trace)
    try:
        yield trace
    finally:
        logger.info(
            "chat_trace request_id={} model_calls={} calls_by_stage={}",
            trace.request_id,
            trace.model_calls,
            trace.calls_by_stage,
        )
        _trace.reset(token)


@contextmanager
def request_stage(name: str) -> Iterator[None]:
    """Record stage wall time while preserving the current async request trace."""
    started = time.perf_counter()
    token = _stage.set(name)
    try:
        yield
    finally:
        trace = _trace.get()
        if trace is not None:
            logger.info(
                "chat_stage request_id={} stage={} duration_ms={}",
                trace.request_id,
                name,
                round((time.perf_counter() - started) * 1000),
            )
        _stage.reset(token)


def capturing_usage() -> bool:
    trace = _trace.get()
    return trace is not None and trace.capture_usage


def record_search_call() -> None:
    trace = _trace.get()
    if trace is not None:
        trace.search_calls += 1


def record_model_delta() -> None:
    trace = _trace.get()
    if trace is not None and trace.first_model_token_ms is None:
        trace.first_model_token_ms = round((time.perf_counter() - trace.started) * 1000)


def record_model_call(
    duration_ms: float, outcome: str, usage: tuple[int, int] | None = None
) -> None:
    """Count one provider invocation in the active stage."""
    trace = _trace.get()
    if trace is None:
        return
    if usage is None:
        trace.input_tokens = trace.output_tokens = None
    elif trace.input_tokens is not None and trace.output_tokens is not None:
        trace.input_tokens += usage[0]
        trace.output_tokens += usage[1]
    stage = _stage.get()
    trace.model_calls += 1
    trace.calls_by_stage[stage] = trace.calls_by_stage.get(stage, 0) + 1
    logger.info(
        "chat_model_call request_id={} stage={} duration_ms={} outcome={}",
        trace.request_id,
        stage,
        round(duration_ms),
        outcome,
    )
