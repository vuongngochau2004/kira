"""Run one host-scoped comparison of two indexed PDFs and emit validated JSON."""

import argparse
import json
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import suppress
from importlib import metadata
from pathlib import Path
from types import FrameType
from uuid import UUID

from pydantic import ValidationError

from kira.capabilities.knowledge.comparison.evidence import validate_result
from kira.capabilities.knowledge.comparison.harness import BACKEND, COMPARISON_POLICY
from kira.capabilities.knowledge.comparison.repository import tool_attempts
from kira.config import Settings, settings
from kira.providers.harness_transport import ModelTrace, model_transport


def mcp_environment(user_id: UUID, a: UUID, b: UUID, ledger: Path) -> dict[str, str]:
    # The stdio server independently loads the repo-root .env. Preserve deployment overrides
    # when e.g. container service names differ from those used by a local checkout.
    env = {
        key: value
        for key, value in os.environ.items()
        if key.startswith(
            ("POSTGRES_", "QDRANT_", "MINIO_", "TEI_", "CELERY_", "SEARCH_", "ANSWER_")
        )
        or key in {"APP_ENV", "JWT_SECRET_KEY", "EGRESS_ALLOWED_HOSTS"}
    }
    return {
        **env,
        "KIRA_COMPARE_USER": str(user_id),
        "KIRA_COMPARE_A": str(a),
        "KIRA_COMPARE_B": str(b),
        "KIRA_COMPARE_LEDGER": str(ledger),
    }


class ComparisonError(Exception):
    def __init__(self, stage: str, message: str, trace: dict):
        super().__init__(message)
        self.stage = stage
        self.trace = trace


def trace_data(config: Settings, trace: ModelTrace, tools: list[dict]) -> dict:
    complete = trace.calls > 0 and len(trace.input_tokens) == trace.calls
    return {
        "sdk": "0.2.2rc2",
        "runtime": "0.2.2rc2",
        "mcp_plugin": "0.2.2-rc.2",
        "model": config.llm_model,
        "temperature": 0.2,
        "max_tokens_per_call": config.answer_max_tokens,
        "disable_thinking": config.llm_disable_thinking,
        "model_calls": trace.calls,
        "first_token_ms": trace.first_token_ms,
        "elapsed_ms": round((time.monotonic() - trace.started) * 1000),
        "input_tokens": sum(trace.input_tokens) if complete else None,
        "output_tokens": sum(trace.output_tokens) if complete else None,
        "tools": tools,
    }


def run_sdk(job: dict, token: str, mcp_env: dict[str, str]) -> tuple[int, str]:
    child = subprocess.Popen(
        [sys.executable, "-m", "kira.capabilities.knowledge.comparison.harness"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        start_new_session=True,
        cwd=BACKEND,
        env={
            "PATH": os.defpath,
            "HOME": job["root"],
            "TMPDIR": job["root"],
            "PYTHONUTF8": "1",
            "KIRA_COMPARE_RELAY_KEY": token,
            "KIRA_COMPARE_MCP_ENV": json.dumps(mcp_env),
        },
    )
    try:
        stdout, _ = child.communicate(json.dumps(job), timeout=180)
    finally:
        with suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)
        child.wait()
    return child.returncode, stdout


def evidence_error(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return ", ".join(sorted({issue["type"] for issue in exc.errors(include_input=False)}))
    if isinstance(exc, ValueError):
        return str(exc)
    return "missing evidence ledger"


def run_comparison(user_id: UUID, a: UUID, b: UUID, question: str, config: Settings) -> dict:
    if a == b or not question.strip():
        raise ValueError("Select two different PDFs and provide a question")
    if os.name != "posix":
        raise ValueError("The KIRA comparison CLI needs a POSIX process group (Linux or macOS)")
    try:
        sdk = metadata.version("deepseek-harness-sdk")
        runtime = metadata.version("deepseek-harness-runtime-bin")
    except metadata.PackageNotFoundError:
        raise ValueError("Install the KIRA backend dependencies") from None
    if sdk != "0.2.2rc2" or runtime != sdk:
        raise ValueError("Install KIRA backend dependencies with the pinned Harness runtime")
    with (
        tempfile.TemporaryDirectory(prefix="kira-comparison-") as tmp,
        model_transport(config, COMPARISON_POLICY) as relay,
    ):
        url, token, trace = relay
        ledger = Path(tmp) / "evidence.sqlite"
        job = {
            "root": tmp,
            "base_url": url,
            "model": config.llm_model,
            "max_tokens": config.answer_max_tokens,
            "question": question,
        }
        try:
            code, stdout = run_sdk(job, token, mcp_environment(user_id, a, b, ledger))
        except subprocess.TimeoutExpired:
            raise ComparisonError(
                "timeout",
                "Comparison exceeded its 180-second deadline",
                trace_data(config, trace, tool_attempts(ledger)),
            ) from None
        fallback = trace_data(config, trace, tool_attempts(ledger))
        if trace.failure:
            raise ComparisonError("model", trace.failure, fallback)
        if code:
            raise ComparisonError(
                "runtime", "Harness failed to start its scoped tools or complete the turn", fallback
            )
        try:
            result = json.loads(stdout)
            if not isinstance(result["tools"], list) or not isinstance(result["raw"], str):
                raise TypeError
            finish_reason = result["finish_reason"]
        except (ValueError, TypeError, KeyError) as exc:
            raise ComparisonError(
                "runtime", "Invalid response from Harness worker", fallback
            ) from exc
        info = trace_data(config, trace, result["tools"])
        if finish_reason != "completed":
            raise ComparisonError("model", "Model did not complete the comparison", info)
        try:
            validated = validate_result(result["raw"], ledger)
        except (ValueError, OSError, sqlite3.Error) as exc:
            raise ComparisonError("evidence", evidence_error(exc), info) from exc
        return {**validated, "trace": info}


def terminate(signum: int, frame: FrameType | None) -> None:
    # Unwind the active run so its process group, credentials, and session directory close.
    raise SystemExit(128 + signum)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-id", required=True, type=UUID)
    parser.add_argument("--a", required=True, type=UUID)
    parser.add_argument("--b", required=True, type=UUID)
    parser.add_argument("--question", required=True)
    args = parser.parse_args()
    started = time.monotonic()
    signal.signal(signal.SIGTERM, terminate)
    try:
        output = run_comparison(args.user_id, args.a, args.b, args.question, settings)
    except ComparisonError as exc:
        exc.trace["elapsed_ms"] = exc.trace["user_visible_ms"] = round(
            (time.monotonic() - started) * 1000
        )
        error = {"error": str(exc), "failure_stage": exc.stage, "trace": exc.trace}
        parser.exit(1, json.dumps(error, ensure_ascii=False) + "\n")
    except (ValueError, OSError) as exc:
        message = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        parser.exit(
            1, json.dumps({"error": message, "failure_stage": "configuration", "trace": {}}) + "\n"
        )
    output["trace"]["elapsed_ms"] = output["trace"]["user_visible_ms"] = round(
        (time.monotonic() - started) * 1000
    )
    print(json.dumps(output, ensure_ascii=False))


if __name__ == "__main__":
    main()
