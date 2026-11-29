"""Benchmark helper, invoked in a clean subprocess by test_agent_harness."""

import json
import sys
import time

from kira.assistant.harness.worker import build_sdk
from kira.providers.harness_transport import RelaySettings, TurnPolicy, model_transport


def sample(job: dict) -> dict:
    model = RelaySettings(**job["model"])
    policy = TurnPolicy(tools=frozenset({"mcp__kira__weather"}), first_tool=None)
    timings = []
    sessions = []
    with model_transport(model, policy) as (url, token, _):
        sdk = build_sdk(job, model, url, token)
        try:
            for i in range(3):
                start = time.monotonic()
                # run() starts lazily and creates a fresh session for each input.
                result = sdk.run(f"Startup measurement {i}")
                assert result.finish_reason == "completed"
                timings.append(round((time.monotonic() - start) * 1000))
                sessions.append(result.session_id)
        finally:
            sdk.close()
    assert len(set(sessions)) == len(sessions)
    return {"cold_ms": timings[0], "warm_ms": timings[1:]}


if __name__ == "__main__":
    print(json.dumps(sample(json.load(sys.stdin))))
