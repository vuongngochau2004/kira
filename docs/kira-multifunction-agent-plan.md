# KIRA multifunction agent implementation plan

## One agent for every chat turn

**Architecture decision accepted on 27 November 2026.** The working tree implements the single chat path. Production promotion is subject to the
[release checks](#refactor-plan). The [refactor evaluation](../eval/agent/README.md#single-path-refactor-results)
records the remaining routing, evidence and latency failures.

Every authenticated `POST /api/v1/chat/stream` turn enters `AgentChat`. Remove `CHAT_ENGINE`
from the application and deployment. The Harness worker owns the decision loop for one turn.
The KIRA API process authenticates requests, runs workflow handlers and returns the answer.
Document RAG becomes one callable workflow. The pilot results below provide the baseline.
[Current runtime architecture](kira-architecture.md)

| Architecture name | Implementation | Responsibility |
|---|---|---|
| KIRA API process | FastAPI | Contains the chat endpoint, coordinator, tool executor and workflow handlers. |
| Chat turn coordinator | `AgentChat` | Creates the turn context, starts the agent worker through `Runtime` and assembles answer parts and citations. |
| Tool executor | `TurnTools` | Checks each call against the authorized tools and argument schema, runs the handler and retains its result. |
| Harness agent worker | `kira.agent.worker` | Runs the Harness SDK decision loop in an isolated process. The self-hosted LLM selects the next tool or finishes the turn. |

```mermaid
flowchart TD
    UI["Next.js chat"]
    subgraph Backend["KIRA API process · FastAPI"]
        Endpoint["Chat endpoint and SSE stream"]
        Turn["Chat turn coordinator · AgentChat"]
        Tools["Tool executor · TurnTools"]
        Docs["documents · document Q&A"]
        Weather["weather · optional"]
        Compare["compare_documents · proposed"]
        Endpoint -->|Authenticated turn| Turn
        Tools --> Docs
        Tools --> Weather
        Tools -.-> Compare
        Tools -->|Completed parts and citations| Turn
        Turn -->|Answer events| Endpoint
    end
    UI -->|Question| Endpoint
    Endpoint -->|SSE| UI
    Endpoint -->|Save completed turn| DB[("PostgreSQL")]
    Turn -->|Start via Runtime| Worker["Harness agent worker · SDK decision loop"]
    Worker <-->|Model request and decision| Model["Self-hosted LLM"]
    Worker <-->|Tool call and receipt via MCP bridge| Tools
    Worker -->|Completion| Turn
```

### Extending KIRA with MCP servers

**Goal.** An operator can add a compatible read-only tool server to KIRA by changing deployment configuration. Claude Code and Codex provide the design inspiration. External client access is optional. The acceptance client for the first release is KIRA chat.

```mermaid
flowchart LR
    Worker["Harness · chooses a tool"] <-->|Allowed schemas and call receipts| Host["KIRA host · tool registry and executor"]
    Host <-->|MCP list and call| Docs["documents-server · in the API process"]
    Host <-->|MCP list and call| Weather["weather-server · opt-in"]
    Host <-->|Configured MCP connection| Catalog["catalog-server · extension example"]
    Docs --> RAG["AnswerQuestion and existing retrieval"]
    Weather --> Provider["Weather provider"]
```

#### Contracts and deployment

- A **server** owns a set of tools. A **connection** is the host's configured reference to a server. A **tool** is a named operation with an input schema. A **workflow** is the implementation behind a tool. An operator can register a server directly. A plugin can optionally bundle connection configuration and skills for distribution.
- Use domain and action names: `documents-server` exposes `ask_documents(query)`; `weather-server` exposes `get_weather(location, when)`. A server may expose additional operations later. Keep chat-specific SSE, stored parts and Harness naming inside KIRA.
- Host the document MCP application alongside FastAPI in the first release and reuse the existing RAG dependencies. The optional weather application can also run in the same deployment. Use distinct logical MCP endpoints. A future move of documents to a separate process also needs user-scoped credentials and a trusted citation adapter on the HTTP connection. Support Streamable HTTP first. Access by external clients, a public ingress, separately managed containers and local stdio process supervision are independent deployment choices.
- For documents, bind the authenticated user to the document resource. Validate the identity at the document handler and enforce ownership during retrieval. For remote resources, bind credentials to the individual connection. Connection names and advertised server names are labels; credential and citation handling must be configured independently of those labels. Preserve the existing egress policy for weather and send only the resolved place and time required by the provider.
- A generic tool produces a bounded text result with server attribution. The document result also carries numbered citations, document IDs and page locations. A host adapter renders those as existing citation parts. Domain-specific UI and actions with side effects need explicit support.

#### Registering an existing server

Example value of the `MCP_SERVERS` deployment setting for an existing service:

```json
{
  "catalog": {
    "url": "https://catalog.internal/mcp",
    "allowedTools": ["lookup"],
    "roles": ["admin"]
  }
}
```

After restart or configuration reload the host initializes the connection, follows paginated `tools/list` and exposes only tools permitted for that user. Preserve the pair `(connection ID, advertised tool name)` internally and map it to a unique Harness function name. Recheck permissions and validate inputs at dispatch, then issue `tools/call` to that connection. Reuse discoveries only within compatible authorization scopes; do not wait for every remote server on every turn. Use separate timeouts and mark unavailable tools explicitly. A server outage must leave unrelated tools usable.

#### Implementation order and acceptance

1. **Baseline.** Measure direct, document, weather and mixed turns. Capture routing, evidence recall, citation pages and time to first visible answer on the existing model and corpus.
2. **Registry and MCP client.** Build one discovery and dispatch path in the host. Test overlapping tool names, role filtering, denied calls, expired credentials, cancellation and a slow or unavailable server. Limit the initial capability to operator-approved read operations.
3. **Documents.** Wrap the existing answer workflow; select the host adapter and credential binding by configuration. Verify two users querying identically named files, follow-up questions, grounded citations, provider failures, and live versus reloaded conversations. Retain compatibility with previously persisted citation parts.
4. **Weather.** Wrap the existing lookup as an opt-in MCP server using the same connection mechanism. Verify attribution, forecast validity, and a mixed turn that uses a document to identify a place. An offline weather endpoint must not delay a direct answer by its connection timeout.
5. **Extension acceptance.** Add the independently running catalog fixture using the configuration above. An admin can call it through the normal chat endpoint; an ordinary user cannot. Rename the connection, test a second server with the same bare tool name, then remove the connection. Require zero changes to the worker, registry code, UI or the existing two services. Repeat the baseline with both healthy and degraded connections.

If external clients become a product requirement, add a separate acceptance suite for client credential acquisition and renewal, private-network reachability and document data handling. The following sections describe the earlier chat rollout and its local plugin mechanism.

### What the agent decides

- A general question can finish in the worker. A question about internal policy calls
  `documents`. Its handler runs `AnswerQuestion`, including hybrid search, reranking, evidence
  thresholds and page citations. The chat turn coordinator preserves the workflow's answer and source markers.
- A mixed request can call multiple authorized workflows. For example, the agent can ask
  `documents` for a meeting location, then pass the city from its receipt to `weather` when
  enabled. If the location is missing, the agent can ask for it. A failed lookup produces
  an unavailable part and the chat turn coordinator can retain other completed parts.
- Explicit uploads still schedule Celery parsing and indexing. Document management, PDF previews
  and the standalone search endpoint retain their own authenticated entry points. The single
  agent entry applies to conversational requests.

### How to add a local workflow in the earlier implementation

Use the existing `Plugin` factory and `AGENT_PLUGINS` deployment list. Each workflow supplies a
stable name, a description explaining when to call it, a Pydantic argument schema, permitted
roles, effect and a handler. The handler receives validated arguments and the coordinator's
`TurnContext` and returns a `Part` with text, status and any citations or action preview.
The model receives a compact receipt for its next decision. The tool executor retains the full result.
The chat turn coordinator remaps citation numbers across parts. For workflows with effects, the model can prepare a
preview and the authenticated confirmation endpoint executes the saved operation.
[Registry](../backend/kira/agent/registry.py) · [Turn execution](../backend/kira/agent/service.py)

To add a workflow, implement the handler in its owning feature, expose it through a plugin
factory, register it and add routing and result-quality cases. Move workflow-specific routing
instructions from the shared worker prompt into plugin descriptions. The shared prompt should
cover tool selection, follow-up calls, clarification and completion. A new workflow that returns
an existing part type should require changes only to its module, wiring and evaluation cases.

For a first extension, expose the comparison capability as `compare_documents` once the chat UI
can bind two selected PDF IDs to the turn. The comparison handler checks ownership and indexed status for both
files. If the pair is ambiguous, ask the user to select it. Reuse the scoped search, page-read
and evidence validation logic behind the current CLI. Return verified findings as a cited part.
Keep the CLI as an independent evaluation entry point. [Existing comparison tools](../backend/kira/comparison/tools.py)

## Refactor plan

Apply the changes to the working tree that contains the multifunction pilot. Its agent package,
integration tests and frontend support are prerequisites for the changes below. When splitting
PRs, include or land those prerequisite changes first. Each PR below builds on the previous one.

### Before PR 1 · capture a reproducible baseline

Record the source revision and working-tree patch, model, enabled plugins, test account, indexed
document versions and test commands. With the same account and model, archive the direct RAG
golden report and the current Harness chat report. Exercise both through the existing evaluator
and smoke-test the authenticated HTTP stream separately. Save a legacy conversation with
citations and an agent conversation with parts for the reload test. Use synthetic accounts and
documents. Capture a deployable pre-cutover image and its matching Compose and plugin settings.
[Evaluation commands](../eval/agent/README.md#reproduce)

### PR 1 · package the runtime

- Move the existing pinned Harness SDK and MCP dependencies from the comparison extra into the
  backend runtime dependencies. Install the timezone data in the shared API/Celery image.
  Remove the Dockerfile build switch and both Compose build arguments. Update installation
  commands and SDK error messages for chat and the comparison CLI in the same PR.
- Keep the application-level selector until PR 2 so this packaging change can ship independently.
  Verify a clean local uv install, CI's editable pip install, and the normal Linux image build.
  Confirm the API and Celery worker start from that image.
- **Merge check.** CI currently excludes integration tests. Run the existing local-model,
  real-SDK MCP test explicitly against the ordinary backend install. Make missing SDK/MCP
  packages fail this check. Exercise the CLI's separate comparison profile as well.
  [Backend packaging](../backend/pyproject.toml) · [SDK integration tests](../backend/tests/integration/test_agent_harness.py)

### PR 2 · route every chat turn through the coordinator

- In `deps.py`, make `chat_service` return `AgentChat` for every user and conversation. Bind
  the confirmation endpoint to the same registry and update its test dependency override.
  Initialize the registry unconditionally in the FastAPI lifespan. Delete `Settings.chat_engine`,
  the environment example, and the active deployment and developer instructions for switching engines.
  Retain `AGENT_PLUGINS` for choosing installed workflows and the existing document-only default plugin list.
- Narrow the chat SSE dependency to the coordinator. Keep `AnswerQuestion` behind the document
  plugin and the direct evaluator. Preserve the public stream URL, existing event payloads and
  message metadata. Save one completed turn before emitting `done`. Use a partial answer when
  a workflow produced usable content and a turn error when the turn cannot complete or persist.
- **Merge check.** Through the authenticated HTTP endpoint, exercise a direct reply and a cited
  document reply with the selector absent. Verify role-scoped tools, cross-user isolation,
  confirmation ownership and replay, disconnect cleanup, and citation numbers/pages/boxes after
  reload for both saved fixtures. Run the backend and frontend CI suites. Confirm uploads still
  enqueue Celery work and standalone search still applies the owner filter.
  [Wiring](../backend/kira/deps.py) · [Stream and persistence](../backend/kira/chat/sse.py) · [Confirmation tests](../backend/tests/integration/test_action_confirmation.py)

### PR 3 · make workflows independently extensible

- Keep the existing roles and plugin contract. The KIRA API process owns execution. The chat
  turn coordinator (`AgentChat`) creates per-turn state. The tool executor (`TurnTools`) checks
  calls and runs handlers. The Harness agent worker selects the next tool using only the schemas
  authorized for that turn.
- Move document- and weather-specific routing instructions from the shared worker prompt into
  their plugin descriptions. Keep general instructions for dependent calls, clarification,
  missing capabilities and completion in the worker. Chat and the comparison CLI both use
  the relay in `comparison/transport.py`. Move shared relay code alongside the shared Harness
  profile in `providers/`, with each caller supplying its own tool policy explicitly. Preserve
  the comparison CLI's required first search and chat's automatic selection.
- **Merge check.** Use the existing test-only third plugin to prove registration works from
  configuration. Verify zero, one, multiple and role-denied tool cases plus a dependent call and
  a partial failure. Freeze the descriptions and rerun routing and document-quality evaluations
  against the baseline. The two-PDF web workflow is a follow-up feature with its own UI and
  evidence requirements. [Extension tests](../backend/tests/unit/agent/test_extensions.py) ·
  [Existing model relay](../backend/kira/providers/harness_transport.py)

### PR 4 · measure latency and prepare the release

- Keep direct RAG evaluation available for diagnosis. Run both `make eval-docs` and its
  `--chat` variant on the same indexed corpus. Run the routing splits and an authenticated
  browser smoke test. Compare routing, evidence recall, citation precision, answer correctness
  and missing-evidence behavior with the archived runs.
- Measure p50/p95 time to first visible **answer text**, total latency, model calls and tokens
  per request class. Record sample size, concurrency, and cold/warm conditions. Time worker
  startup, first routing decision, workflow execution and finalization separately. On the prior
  two-question sample, RAG first text took 2.22–2.29 s and agent first text took 9.95–11.20 s.
  This sample motivates profiling and is too small to establish production p95.
- If startup dominates, measure prestarted, unassigned workers with a fresh isolated turn
  and cancellation cleanup. If output buffering dominates, prototype earlier delivery of
  completed parts and test citation numbering, ordering and reload. Carry an optimization
  forward only after measuring its user-visible effect.
- **Release check.** Demonstrate the existing document first-answer p95 target of 3 s under
  representative load, pass the existing golden and routing acceptance checks, and verify
  ownership and saved-message compatibility. Record the candidate image, versions and reports.
  If a gate fails, keep the candidate in pilot and address the measured failure.
  Promote by application version. Rehearse rollback using the baseline image and matching
  configuration, including opening a conversation written by the candidate. Update the runtime
  architecture, deployment guide and release decision to match the version actually promoted.
  [Pilot measurements](../eval/agent/README.md#real-retrieval-and-release-decision)

## Historical pilot · implementation status on 27 November 2026

The following sections record the original pilot plan and its release decision. The accepted
refactor above supersedes the pilot's engine-switch and rollback instructions.

The optional read-only chat path, registry, document and weather adapters, saved answer parts and
authenticated confirmation contract are implemented. Invitations use a fake provider in tests.
The final candidate selected the expected tools on 10/10 regression prompts and 5/5 additional
validation prompts. It also handled the two degraded cases. On the two-PDF rerun its three
citations were correct. First-visible-answer p95 was 11.20 seconds against the existing 3-second
target. The default remains `CHAT_ENGINE=rag`; rollout awaits improved, verified latency and
agreed per-class budgets. [Evaluation results and limitations](../eval/agent/README.md)

## Product outcome

A user opens the existing chat and asks a question in Vietnamese. One DeepSeek Harness agent can answer directly, ask a clarification, or use one or more capabilities enabled by the deployment administrator. The first release includes internal document Q&A and weather. The same conversation can move between them. Adding another read capability with a supported result type requires a plugin and configuration entry. It requires zero edits to the agent loop, chat endpoint or composer.

| User request | Expected behavior |
|---|---|
| “Bắc Âu gồm những nước nào?” | Answer the geography question directly, explaining the regional definition if relevant. No tool call is needed. |
| “Thời tiết ở Bắc Âu hiện tại thế nào?” | Give a sampled regional overview. For example, name Oslo, Stockholm and Helsinki, with local time and provider for each result. Label them as examples. Ask for a destination if the user needs a travel decision for a particular place. |
| “Theo quy chế công ty, khoản nào được hoàn khi đi công tác?” | Search the signed-in user's documents. Return the existing grounded answer and clickable page citations, or state the evidence gap. |
| “Ngày mai tôi đi Oslo. Theo quy chế công ty, tôi được thanh toán những khoản nào, và thời tiết ở đó thế nào?” | Resolve tomorrow in the destination's time zone. Return the policy answer and the Oslo forecast as distinct parts. Each part carries its own source. If either lookup fails, deliver the other part and explain the gap. |
| “Còn Bergen thì sao?” | Use the conversation to resolve the relevant prior topic and date. Ask one focused question if more than one interpretation would materially change the answer. |

## Reuse and ownership

KIRA owns authentication, conversation history, tool permissions, outbound requests, evidence rendering and message persistence. Harness owns tool selection and the bounded model/tool loop. Keep one agent for the first release. Internal services continue to use the self-hosted model and the existing retrieval stack.

The comparison CLI demonstrated real tool calling, cancellation and page access. On the two-PDF pilot, ordinary Q&A passed 2/2 cases and comparison passed 1/2. In the failed case the agent read an approval clause and inferred a submission channel. That result supports keeping the established Q&A service responsible for policy answers. Evaluate general tool selection as a separate capability. [Comparison results](../eval/comparison/README.md#measured-fixed-pair-result-2026-11-27)

Build a dedicated general-chat Harness profile from the pinned SDK and runtime. The comparison profile mandates searching PDF A first, advertises exactly two tools, and expects a comparison-specific JSON answer. Share the proven process isolation, relay and cleanup where the contracts match. Give general chat its own prompt, automatic tool selection, runtime tool schema list and completion contract. Preserve the fixed-pair CLI as an independently runnable experiment. [Current profile](../backend/kira/comparison/harness.py) · [Current relay](../backend/kira/providers/harness_transport.py) · [Upstream SDK examples](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.2.2-rc.2/python/sdk/examples/README.md)

### One turn, from prompt to saved answer

1. The existing API checks the user and conversation owner. The chat stream loads conversation history. The chat turn coordinator creates a tool executor scoped to the user's role and enabled plugins.
2. Harness receives the user's request and the tool descriptions. Stable general knowledge may finish directly. Questions about company policy require document evidence. Current conditions and forecasts require a weather result for the requested place and time. A disabled or unavailable capability produces a specific limitation or clarification.
3. The tool executor validates each call and executes it with the authenticated turn context. Tools return typed results. The tool executor retains the original answer parts and provenance. Harness can receive a compact acknowledgement or summary for deciding what work is still owed.
4. KIRA assembles completed parts in question order and emits a single answer. It carries the document answer through without model paraphrasing and renders weather facts from structured provider data. A failed part remains visible next to the successful one. Persist the final assistant message once; cancel outstanding work on disconnect.

### Plugin contract

Use an operator-maintained list of trusted, installed plugins. At boot, resolve each enabled entry, validate its arguments and settings, and register its tool schema and handler in the plugin registry. Expose those registrations through the Harness MCP client. Reject duplicate names and invalid configurations with the plugin name in diagnostics. The runtime relay checks against the tools actually authorized for this turn. [Upstream MCP registration](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.2.2-rc.2/packages/mcp/mcp-client/README.md)

| Contract element | Implementation rule |
|---|---|
| Declaration | Stable name, description with examples of when to use it, input schema, result type, and effect class such as read, prepare or execute. Deployment config selects the plugin, allowed destination, timeout and credential reference when needed. |
| Execution context | KIRA supplies the owner, conversation, clock, time zone and cancellation signal server-side. Model arguments contain task data. Each handler rechecks applicable access rights before fetching data or executing an action. |
| Result | A result identifies its part, outcome (success, missing evidence, clarification or unavailable), content and source records. Support generic text and attributed facts plus KIRA's existing document citations. A new capability can reuse these renderers. |
| Operating limits | Bound calls, model steps, output tokens, provider timeout and elapsed turn time. Limit regional weather fan-out and retry transient reads within the same budget. Capture counts, timing and error classes without logging prompts, document excerpts or credentials. |

## Historical pilot implementation sequence

### 1. Prove tool selection before wiring it into chat

Write a labeled Vietnamese routing set and reserve held-out prompts before tuning descriptions. Include paraphrases, stable geography, current weather, private policy, mixed questions in either order, ambiguous places and follow-ups. Record the acceptable tool set, required answer parts and when a clarification is appropriate. Capture the existing RAG golden baseline on an authorized evaluation corpus.

Run the general-chat profile with deterministic document and weather test tools over real MCP. Verify that the deployed model can select zero, one or both tools and continue after a failure. Exercise concurrent calls, deadline expiry, disconnect and cleanup. Compare per-turn startup latency with a warm runtime before deciding whether to reuse a process. Conversation state and user permissions must remain isolated under either lifecycle.

**Exit check:** end-to-end traces show a direct answer without search, a current-weather question routed to weather, an internal policy question routed to documents, and a mixed turn that calls both tools. Failure of one tool leaves the other result available. If the model cannot reliably select both tools, improve and retest the profile here.

### 2. Ship the document and weather adapters in the test runner

- **Documents.** Wrap `AnswerQuestion` with a read tool that accepts the document subquestion. Supply the authenticated owner and relevant bounded history. Adapt its final answer, source numbers, PDF page ranges and boxes into an answer part. Keep an explicit missing-evidence result scoped to this part. When several document calls contribute to a turn, remap marker numbers and source records together, with stable references after reload. [Answer workflow](../backend/kira/chat/answer.py) · [Citation mapping](../backend/kira/chat/citations.py)
- **Weather.** Implement both current conditions and forecasts behind one read tool. Resolve place and date locally where possible. Send only the approved location fields and required weather parameters, such as date range and units. Resolve city ambiguity before making a request. Return location, units, observation or forecast validity time, time zone, provider attribution and retrieval time. Treat stale data, unsupported forecast dates and provider outages as distinct outcomes.
- **Deployment.** Use a weather fixture first. Choose a provider or an internal weather proxy at this milestone and verify its coverage, freshness and attribution requirements. External weather access is an explicit, per-plugin deployment choice. Enforce exact configured HTTPS destinations, including any approved geocoder, at request time. Build outgoing requests from validated fields; a public provider receives neither the original prompt nor document content, identity, conversation history or documents' credentials. Test the captured outbound payload for the mixed Oslo request. Update the production egress policy and deployment docs together. [Current egress rules](../backend/kira/core/egress.py) · [Deployment guide](deployment.md)

**Exit check:** with a fixed clock and provider fixtures, current conditions and tomorrow's forecast have correct dates and attribution. Each document marker opens the expected page. Repeat with two users owning identically named PDFs. Run a live weather smoke test only against the provider approved for that deployment.

### 3. Connect the agent to the existing chat

Wire the general-chat service in `kira/deps.py`. Keep the existing chat route, auth, history and composer. Add backward-compatible SSE support for answer parts, tool progress and per-part outcomes. Keep canonical answer text and document citations for legacy readers; persist versioned part metadata for newer clients. Use the same part renderer for live and reopened messages. A historical weather answer retains its original values and timestamps. An explicit refresh starts a new lookup.

The spike reads SDK events after the worker exits. Add a cancellable event channel from the worker or tool host for live progress. The current frontend appends token text and maps most status events to retrieval. Emit progress while collecting results, then emit each part's canonical text exactly once. Extend the message repository's metadata allowlist with a validated parts schema so that save and reload preserve the same result. [Backend stream](../backend/kira/chat/sse.py) · [Message metadata filter](../backend/kira/chat/repository.py) · [Frontend stream](../frontend/src/features/chat/streaming/streaming-state-builder.ts) · [History hydration](../frontend/src/features/chat/hooks/use-chat.ts)

Complete and save a partially successful turn when the two tasks are independent. When weather depends on finding a destination in an itinerary and the document lookup yields no location, ask for the destination. Use turn-level errors for failures that prevent a usable or persistable response. Test cancellation, duplicate events and reload using the normal browser entry point.

**Exit check:** the Oslo example works in one chat before and after reload. Disable weather or simulate a timeout and repeat. The reimbursement answer still opens the correct PDF page, and the weather part reports its own status. Existing conversations created before this change still open.

### 4. Prove extension and confirmation

Add a **test-only** third read plugin through its module and deployment config. Assert it appears only when enabled and authorized, can run alongside documents, and requires no change to the loop, endpoint, SSE parser or composer when using an existing result type.

Exercise a future write capability with a fake invitation provider. A prepare call may draft a proposed action. The KIRA API process stores the exact arguments, owner, conversation, expiry and operation ID, and the UI previews recipients, time and content. Execute only on an authenticated confirmation bound to that preview. Editing the draft invalidates prior approval. Recheck permissions and make retries idempotent. For providers without idempotent writes, reconcile an uncertain outcome before any retry. The model cannot approve its own call.

**Exit check:** cancel, expiry, changed recipients and confirmation by another user each cause zero sends. A valid confirmation replay causes exactly one send. Implement a real calendar or email integration as a subsequent plugin.

### 5. Evaluate and enable for a pilot deployment

Score routing separately from answer quality. Compare RAG-only quality and cost against ordinary KIRA, and score weather and mixed turns against dated fixtures. Measure first visible answer, total latency, model calls, tool calls and provider-reported tokens for each request class. Include cold and warm runtime samples.

| Release decision | Evidence to record |
|---|---|
| Correct capability selection | Expected vs. observed tool sets on the held-out prompts. Report direct, single-tool, mixed and clarification cases separately. Proposed initial target: at least 90% correct within each class; publish case counts. |
| Grounded output | Mandatory cases all pass: exact PDF pages, current weather from a successful fresh lookup, correctly labeled regional samples, and both parts on mixed turns. A provider failure produces no invented forecast or company policy. Existing RAG golden gates pass. |
| Isolation and extensions | Zero cross-user disclosures, private fields in captured weather requests, or unconfirmed writes across the acceptance suite. The test plugin passes the configuration-only registration check. |
| Operational fit | Record latency and token distributions and agree on per-class budgets with the deployment owner before enabling the pilot. Compare the document-only path directly with its archived baseline. |

Enable the agent in a pilot deployment after these checks. Keep the existing RAG service selectable by deployment configuration for rollback. Reopening a saved mixed answer must continue to work after rollback. The first shippable milestone is the read-only chat with documents and weather; the confirmation contract is exercised with a fake provider before any external write plugin is enabled.
