"""Request-scoped model-call accounting without prompt logging."""

from kira.core.request_trace import record_model_call, request_stage, request_trace


def test_trace_counts_model_calls_per_stage() -> None:
    with request_trace() as trace:
        with request_stage("rewrite"):
            record_model_call(12.0, "ok")
        with request_stage("generation"):
            record_model_call(30.0, "ok")
            record_model_call(5.0, "error")

        assert trace.model_calls == 3
        assert trace.calls_by_stage == {"rewrite": 1, "generation": 2}


def test_calls_outside_a_trace_are_ignored() -> None:
    record_model_call(1.0, "ok")

    with request_trace() as trace:
        assert trace.model_calls == 0
