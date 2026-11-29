import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from kira.capabilities.knowledge.comparison.cli import mcp_environment, run_comparison
from kira.capabilities.knowledge.comparison.harness import tool_summary
from kira.config import settings
from kira.providers.harness_transport import MAX_STEPS, ModelTrace, check_endpoint


def test_runtime_does_not_copy_shell_credentials_to_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-model-key")
    monkeypatch.setenv("GITHUB_TOKEN", "test-github-token")
    monkeypatch.setenv("KIRA_COMPARE_A", str(uuid4()))
    monkeypatch.setenv("QDRANT_HOST", "private-qdrant")
    a, b, user_id = uuid4(), uuid4(), uuid4()
    env = mcp_environment(user_id, a, b, tmp_path / "ledger")
    assert env["QDRANT_HOST"] == "private-qdrant"
    assert [env[k] for k in ("KIRA_COMPARE_USER", "KIRA_COMPARE_A", "KIRA_COMPARE_B")] == [
        str(user_id),
        str(a),
        str(b),
    ]
    assert not {"LLM_API_KEY", "GITHUB_TOKEN"}.intersection(env)


def test_comparison_requires_distinct_pdfs():
    a = uuid4()
    with pytest.raises(ValueError, match="different PDFs"):
        run_comparison(uuid4(), a, a, "question", settings)


@pytest.mark.parametrize(
    "url",
    [
        "",
        "file:///tmp/model",
        "https://name:secret@host/v1",
        "https://host/v1?key=secret",
        "https://host/v1#other",
    ],
)
def test_relay_rejects_invalid_model_routes(url):
    with pytest.raises(ValueError, match="LLM_BASE_URL"):
        check_endpoint(settings.model_copy(update={"llm_model": "test", "llm_base_url": url}))


def test_model_budget_is_atomic_and_usage_is_provider_reported():
    trace = ModelTrace()
    with ThreadPoolExecutor(max_workers=8) as pool:
        admitted = list(pool.map(lambda _: trace.reserve_call(), range(100)))
    assert sorted(step for step in admitted if step is not None) == list(range(1, MAX_STEPS + 1))
    assert trace.calls == MAX_STEPS
    assert trace.observe("data: [DONE]") is None
    event = {
        "choices": [{"delta": {"content": "x"}}],
        "usage": {"prompt_tokens": 7, "completion_tokens": 2},
    }
    assert trace.observe("data: " + json.dumps(event)) == (7, 2)
    assert trace.first_token_ms is not None


def test_trace_ignores_malformed_tool_arguments():
    events = [
        {"type": "tool/call", "data": {"name": "unexpected", "arguments": value}}
        for value in ("{", "[]", {"side": "invalid", "page": "private"})
    ]
    assert tool_summary(events) == [{"tool": "unknown", "side": None, "page": None}] * 3


def test_cancelled_worker_kills_and_reaps_its_process_group(tmp_path, monkeypatch):
    from kira.capabilities.knowledge.comparison import cli

    cleanup = []

    class Worker:
        pid = 4321

        def communicate(self, request, timeout):
            assert json.loads(request)["root"] == str(tmp_path)
            cli.terminate(15, None)

        def wait(self):
            cleanup.append("reaped")

    def launch(*args, **kwargs):
        assert kwargs["start_new_session"] is True
        return Worker()

    monkeypatch.setattr(cli.subprocess, "Popen", launch)
    monkeypatch.setattr(cli.os, "killpg", lambda pid, signum: cleanup.append((pid, signum)))
    with pytest.raises(SystemExit) as exc:
        cli.run_sdk({"root": str(tmp_path)}, "local-test-token", {})
    assert exc.value.code == 143
    assert cleanup == [(4321, cli.signal.SIGKILL), "reaped"]


@pytest.mark.parametrize(
    ("worker_reply", "stage"),
    [
        ((1, ""), "runtime"),
        ((0, "bad json"), "runtime"),
        ((0, "{}"), "runtime"),
        ((0, json.dumps({"raw": "{}", "tools": [], "finish_reason": "completed"})), "evidence"),
    ],
)
def test_cli_reports_failed_worker_stage_without_publishing_an_answer(
    monkeypatch, worker_reply, stage
):
    from contextlib import nullcontext

    from kira.capabilities.knowledge.comparison import cli

    trace = ModelTrace()
    monkeypatch.setattr(cli.metadata, "version", lambda key: "0.2.2rc2")
    monkeypatch.setattr(
        cli,
        "model_transport",
        lambda config, policy: nullcontext(("http://localhost/v1", "token", trace)),
    )
    monkeypatch.setattr(cli, "run_sdk", lambda *args: worker_reply)
    with pytest.raises(cli.ComparisonError) as error:
        run_comparison(uuid4(), uuid4(), uuid4(), "question", settings)
    assert error.value.stage == stage
    assert error.value.trace["tools"] == []
