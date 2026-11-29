# Multifunction chat evaluation

The candidate uses the pinned DeepSeek Harness 0.2.2rc2 runtime and real MCP. Every routing
case is synthetic. The document fixture provides a known passage and page. The weather plugin
uses a fixed clock and an in-process HTTP transport with recorded-shape current and forecast
responses. Users, documents and public weather hosts are never contacted by this routing suite.
The configured self-hosted LLM receives the prompts and tool receipts.

## Reproduce

From the repository root, use the backend environment described in the
[chat configuration](../../docs/deployment.md#chat-workflows).

```sh
cd backend
uv run python -m kira.evaluation.assistant.agent_routing --split dev --out ../reports/agent/dev.json
uv run python -m kira.evaluation.assistant.agent_routing --split heldout --out ../reports/agent/heldout.json
uv run python -m kira.evaluation.assistant.agent_routing --split degraded --out ../reports/agent/degraded.json
uv run python -m kira.evaluation.assistant.agent_routing --split validation --out ../reports/agent/validation.json
```

Freeze the candidate prompt and tool descriptions before running the held-out split. Report
the tool set, order, and grounded content separately. Repeated identical arguments share a
single host result. The trace still counts admitted MCP calls. Content checks use fixture
values, page numbers or Vietnamese answer anchors. A human should also read the direct
answers and clarifications. The routing suite measures the ability to select tools; its
synthetic passage cannot measure the quality of document retrieval.

For the real retrieval comparison use the **same** dedicated test account and indexed test
documents on both runs. This command pair exercises the ordinary workflow and the candidate
through chat service wiring. Both calls read the configured services.

```sh
mkdir -p reports/agent
make eval-docs EVAL_USER="$EVAL_USER" EVAL_ARGS="--golden ../eval/comparison/golden.json --no-judge --out ../reports/agent/rag-baseline.json"
AGENT_PLUGINS=kira.capabilities.knowledge.plugin make eval-docs EVAL_USER="$EVAL_USER" EVAL_ARGS="--chat --golden ../eval/comparison/golden.json --no-judge --out ../reports/agent/document-pilot.json"
```

The golden report stores the document workflow's provider usage in `trace`. The candidate
also records the outer agent's counts in `trace.routing`. Add the two for total model cost.
`first_visible_ms` in the routing suite measures the first answer text sent to the client.
Progress messages can arrive earlier. Reports record time to the first MCP tool listing
(`tools_ready_ms`), time to the first admitted call (`first_tool_call_ms`), cumulative handler
time (`tool_execution_ms`, overlapping calls count individually), and elapsed time from the
last receipt to runtime completion (`after_last_tool_ms`). Direct replies have no tool-call
timestamps. Routing runs are sequential and start a fresh worker per turn. The tool-free cold/warm benchmark uses a local mock
model and measures three new sessions in one SDK process:

```sh
cd backend
uv run --extra dev pytest -q tests/integration/test_agent_harness.py -k cold_and_warm -s
```

## Integration coverage

- The real Harness worker calls a configuration-only catalog tool through authenticated chat
  and Streamable HTTP, with a scripted model and an offline sibling server. The admin sees
  and calls the tool. A member receives a direct answer. Other cases check connection renaming
  and removal, two servers with the same tool name, and text rendering on stop and reload.
- A separate test plugin for office hours is enabled solely through module configuration.
  It runs between two document calls with two owners and identically named files. Reopening
  the messages preserves the owner-specific pages, boxes and renumbered references.
- The real SDK tests run against a local test model. They cover zero, one and two tools,
  simultaneous conversations with different permissions, cancellation, timeouts and cleanup.
- The PostgreSQL confirmation tests use disposable synthetic schemas and a fake invitation
  service. They exercise the chat SSE endpoint, persisted drafts, ownership, expiry, edits,
  cancellation, concurrent confirms and reconciliation of a lost provider acknowledgement.
- Frontend tests cover tool progress, canonical text, saved citations and confirmation
  previews. The browser smoke used the production Next.js build, Chromium and synthetic
  HTTP responses. It opened the cited PDF page before and after reload.

## MCP server rollout on 28 November 2026

The baseline was agent chat at `3ba5a31`. The candidate used the in-process MCP
document server with the same user, three indexed files, 21 golden questions and
self-hosted 4B model. Both runs completed all questions. The judge scored the 16
answerable questions. Each build ran once. The bundled tool names, descriptions and
parameter schemas supplied to the model were identical across builds.

| Golden metric | Before | After |
|---|---:|---:|
| Evidence recall on answerable questions | 59.4% | 53.1% |
| Correct citation pages | 10/14 | 9/14 |
| Correct or partly correct answers, LLM judge | 14/16 | 12/16 |
| Correct missing-evidence responses | 2/5 | 3/5 |
| First visible answer, p95 | 20.42 s | 19.57 s |

The candidate skipped the document lookup on `q08`, accounting for the decrease in
evidence recall and correct citations. Both builds skipped the lookup on `q07`,
where the judge changed from partial to wrong. These results support keeping chat in pilot.
A single run per build cannot establish a latency improvement or the cause of routing variance.

On the separate 21 synthetic routing turns, both builds selected the expected tools in
order in 20/21 cases. All routing and content checks passed in 20/21 before and 19/21 after.
Both missed the document lookup in mixed case `M4`. With weather disabled in `G1`,
the candidate returned the cited policy and omitted the requested forecast limitation.

Sixteen candidate turns called a tool. Median elapsed time from turn start to tool listing
was 2.66 s and to the first tool call was 6.50 s. Median time inside the document handler
was 9.18 s, including retrieval and answer generation. Median time from the last tool receipt
to runtime completion was 1.70 s. In a separate local measurement using a fixed document
response, a fresh in-process MCP session including discovery and dispatch took 5.95 ms
median and 7.87 ms p95 over 50 calls after one warm-up.

For reproduction, run the routing splits above and the following command at each revision
with the same indexed corpus and model. Local reports for these runs are in
`reports/agent/mcp-rollout/`.

```sh
mkdir -p reports/agent
make eval-docs EVAL_USER="$EVAL_USER" EVAL_ARGS="--chat --out ../reports/agent/golden.json"
```

## Single-path refactor results

**Release decision on 27 November 2026. Keep this build in pilot.** The standard backend
install runs every chat turn through `AgentChat`. Two conditions still block promotion:
the agent sometimes answers or asks for clarification before searching a relevant document,
and the time to first answer exceeds the 3 s p95 target.

All three runs below completed 21 questions against the same new test account and three
indexed golden documents, including the scanned PDF. The model was
`ggml-org/gemma-4-e4b-it-GGUF:Q4_0`. The baseline used the pre-refactor working tree.
The suites ran sequentially within each report. Other local checks could use the inference
server concurrently, so latency describes these runs rather than production capacity.

| Metric | Before, direct RAG | After, direct RAG | After, agent chat | Target |
|---|---:|---:|---:|---:|
| Evidence recall on answerable questions | 71.9% | 71.9% | 59.4% | ≥90% |
| Citation precision | 70.6% | 70.6% | 83.3% | ≥90% |
| Correct or partly correct, LLM judge | 15/16 | 15/16 | 13/16 | ≥85% |
| First visible answer, p95 | 16.06 s | 10.58 s | 20.60 s | ≤3 s |

On three answerable questions (`q06`, `q07`, `q08`), the worker completed the turn without
calling a tool. On two of five unanswerable questions, the document workflow explicitly
reported missing evidence. The other three finished without a library lookup. Agent
evaluation now distinguishes these outcomes.

On the synthetic routing splits, the worker selected the expected tools in order in 20/21
cases. All checks passed on 19/21. With weather disabled (`G1`), the agent completed the
document lookup but asked about the date instead of reporting the unavailable forecast.
On the mixed request `M4`, it returned the forecast and missed the requested policy lookup.
Across the synthetic turns the median time to advertise tools was 2.77 s. Among turns with
tool calls, median time to the first call was 6.83 s and median time from the last receipt to
runtime completion was 1.63 s.

The authenticated HTTP smoke test exercised direct and cited answers. Chromium opened the
cited PDF page before and after reload for both a legacy conversation and a new agent
conversation. The Linux image build is covered by CI and still needs a verified build result.

## Earlier pilot measurements on 27 November 2026

The production-candidate experiments used the deployment's self-hosted
`ggml-org/gemma-4-e4b-it-GGUF:Q4_0`. Document integration used two synthetic leave-policy PDFs
under one dedicated test account. The four development cases passed after the profile was
adjusted to remove coding-session reminders and request an explicit decision after tool output.

The first frozen profile passed 10/10 on the held-out prompts. Two additional stress cases
exposed repeated document calls when weather was disabled and an unnecessary request for an
itinerary filename. The final profile explicitly lists the tools available for the turn and how
to handle a missing capability or missing evidence. On retest it passed 4/4 development,
10/10 held-out regression and 2/2 stress cases. The disabled-weather turn executed one unique
document lookup and displayed the policy answer and the weather limitation. It took 4 MCP attempts
and 5 model calls. The missing-itinerary turn searched the library, then asked for the destination.

Five further prompts were reserved before running the final profile. It selected the expected
tools in order on 5/5. Four content checks initially passed. The fifth answer, “Vui lòng cho
tôi biết địa điểm bạn sẽ đi họp.”, correctly requested a location. The grader had required a
question mark. After verifying the answer and fixing that scoring rule, the same saved responses
passed 5/5. No model response or tool selection was changed by rescoring.

| Held-out regression class | Tool set and order | Fixture checks | First visible answer (s) | Outer model calls | MCP attempts | Input / output token ranges |
|---|---:|---:|---:|---:|---:|---|
| Direct | 2/2 | 2/2 | 6.64–8.33 | 1 | 0 | 765–769 / 10–93 |
| Weather | 2/2 | 2/2 | 7.96–8.81 | 2 | 1 | 1721–1762 / 31–32 |
| Documents | 2/2 | 2/2 | 7.62–7.97 | 2 | 1 | 1836–1849 / 31–38 |
| Mixed | 2/2 | 2/2 | 8.06–8.13 | 2 | 2 | 1911–1922 / 56–57 |
| Clarification | 2/2 | 2/2 | 6.89–7.99 | 1 | 0 | 764–766 / 16–35 |

Each range covers two turns. In the mixed outage case the answer retained its document citation
and reported the weather failure. A host regression test also checks that a model's structured
clarification appears as an ordinary question in the UI.

### Real retrieval and release decision

The existing RAG path passed the two-PDF check before and after implementation. On the final
candidate's first run, Qdrant returned a response-handling exception on the approval question;
retrieval recall fell to 50% for that run. The agent now preserves the host's outage message
when every tool fails. On a fresh sequential run both document paths retrieved every expected
passage, and all three citations pointed to the expected pages. Reading the final answers
confirmed the change of approver and the missing 2025 filing-channel evidence. No LLM judge ran.

| Question | Ordinary RAG first / final (s), after | Agent first / final (s), retry | Model calls RAG / agent | Total tokens RAG / agent (input + output) |
|---|---:|---:|---:|---|
| Compare approvers | 2.22 / 2.77 | 11.20 / 11.20 | 1 / 3 | 395 + 64 / 2390 + 117 |
| Compare filing channels | 2.29 / 2.78 | 9.95 / 9.95 | 1 / 3 | 392 + 57 / 2208 + 102 |

**Historical pilot decision.** The pilot retained direct RAG for deployed chat. The refactored backend uses one agent chat path. The existing p95 first-answer target is
3 seconds. RAG achieved 2.71 s before and 2.29 s after. The final agent achieved 11.20 s on the
successful retry. The real-document sample has only two questions. Existing latency gates and
the transient retrieval failure remain visible in the raw reports.

A loopback benchmark with the same tool permissions measured 7.855 s for the cold SDK session
and 0.146/0.153 s for two fresh sessions in the same process. These times exclude API-worker
setup and real retrieval. The implementation keeps a separate worker for each turn. The next
performance experiment is to prestart unassigned workers, measure first visible answer under
concurrent users and verify isolation before selecting per-class pilot budgets.

The independent live weather smoke used one GET with Oslo coordinates. Open-Meteo returned
cloudy conditions at −1.9 °C, valid at 08:00 Europe/Oslo, retrieved at 07:07 UTC on 27 November.
The weather results in the routing suite came from its local fixture.

### Verification environment

The final backend suite passed 308 tests with the real SDK and opted-in synthetic integration
services. Three existing PDF tests skipped in pytest because their font discovery checks Linux
directories on a macOS host. All three assertions passed separately with the test font
DejaVu Sans from the local environment. Ruff lint and format and mypy passed. The frontend
passed 53 Vitest cases, ESLint, TypeScript and a production build. TypeScript and the build
used an identical source copy to avoid obsolete Next.js development type-cache files.
Compose YAML, backend build arguments and Docker shell syntax were validated. The host had
no Docker CLI for building the new backend image.

## Process diagram routing

The same routing commands now include Vietnamese inline, selected-source, library-discovery, incomplete OCR and revision scenarios. The fixtures run the native in-process MCP tools and actual TurnScope coverage checks over synthetic documents and saved parents. They isolate routing and process understanding from retrieval and storage availability. Reports include ordered calls, expected branch steps and edges, graph fidelity, source and parent checks, and model timings.

Compare consistent runs on the same self-hosted 4B model and catalog. Review the rendered graph for unchanged branches and invented numbers. Run the golden document suite against the same indexed evaluation account and preserve its citation outcomes. Use authenticated browser checks to measure save-to-preview and reopen-to-preview separately from the model and tool stages.

A pilot run on 29 November 2026 with `ggml-org/gemma-4-e4b-it-GGUF:Q4_0` passed 5 of the
9 new scenarios end to end. Library discovery, explicit revision, incomplete OCR and both
ambiguity scenarios passed. Inline branches, the selected-file graph and implicit revision
varied across runs. The host rejected invalid graphs. The nine turn times ranged from 8.16
to 14.97 seconds, with a 12.01-second median. This is the synthetic Harness measurement.
The production-build Chromium smoke measured about 0.53 seconds from submit to the first
render with stubbed API responses and 0.51 seconds from reload to both previews. The golden
RAG run requires an evaluation account with the indexed corpus. The example account
`eval@example.org` was absent in this environment. Keep process diagrams opt-in for pilot.
