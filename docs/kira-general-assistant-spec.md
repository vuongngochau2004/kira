# KIRA general assistant and process diagrams

**Status.** Product behavior agreed on 28 November 2026. The contracts, storage choices and rollout below are proposed for implementation. This is a target specification for product, backend, frontend and evaluation contributors.

## 1. Product behavior

KIRA helps a signed-in user accomplish the task expressed in their message. A turn may need only the model, one tool, or several tools across domains. Messages, conversation history, selected documents, library evidence and previous results can all supply context. Uploading a file is optional. Each new capability starts with a concrete user request and an observable result.

| User request | Expected behavior |
|---|---|
| “Explain why bread dough rises.” | Answer directly when the model has sufficient stable knowledge. |
| “What does our travel policy say about train tickets?” | Use document Q&A to retrieve user-owned evidence and cite the relevant pages. |
| “Draw this approval process: submit, review, approve or return for changes.” | Build a graph from the message and call the diagram tool. Document retrieval adds no value here. |
| “Draw the cake-making process in this attachment.” | Read the selected document in order, extract the process and call the same diagram tool. |
| “Add a cooling step before decorating the cake.” | Resolve the prior diagram in this conversation, revise its graph and show a new version. |
| “Edit section two of this Word document.” | A future editing capability could return a revised DOCX. Until it exists, offer revised wording and identify exactly what was produced. |

**Decision policy.** The agent may choose tools and make low-impact choices such as diagram layout. It should ask a focused question when ambiguity materially changes the target, result or effect. If safe, do useful independent work first. For example, it can look up available time slots before asking which of two people named Minh should receive an invitation. When a capability fails or is missing, preserve completed work, name the missing outcome and return a useful alternative when possible. A text outline is a fallback for a drawing. It must be identified as an outline. Claims such as “sent”, “edited the file” or “exported PNG” require a successful result for that action.

## 2. Capability model and ownership

| Owner | Responsibility |
|---|---|
| KIRA host | Authenticate the turn, resolve references in the user's scope, expose permitted tools, enforce permissions at dispatch, assemble and persist results, and deliver them to the UI. |
| Harness agent | Interpret intent, choose direct response or tools, sequence dependent calls, ask for essential clarification, and interpret tool outcomes. |
| Domain MCP server | Publish named tools with a purpose, input schema, output contract, effect and failure behavior. One server may own several related tools. |
| Workflow | Implement the operation behind a tool. Use a dedicated workflow when the task has required steps or invariants. RAG is the workflow behind document Q&A. |
| Frontend | Render a recognized result type, preserve a readable fallback and let the user select a source or prior result. |

Use product-independent domain identifiers such as `documents`, `diagrams`, `calendar` and `weather`. Use action-oriented tool names such as `read_document`, `create_diagram` and `find_free_time`. In this spec, `diagrams.create_diagram` denotes a domain and native tool name. Harness may expose a different transport alias. A new operation can join an existing domain. The agent composes across domains, so the diagrams server does not need a documents, RAG or calendar client.

**Extension rule.** An operator can expose a compatible, approved read tool using connection configuration and an allowlist. Once the host supports a result type, any authorized tool explicitly bound to that type can use its renderer. Introducing a new result type requires a host validator and a UI renderer once. Adding a new side effect requires an execution and authorization path appropriate to that effect. The configuration-only promise applies to contracts the host already supports.

For example, an operator could bind the pair `(facilities, map_evacuation_route)` to diagram schema v1. The same renderer used by `(diagrams, create_diagram)` would then display the route. The binding is host-owned and scoped to the connection and advertised tool. A remote tool returning a field named `diagram` cannot opt itself in. A connection approved to read a shared catalog needs separate deployment authorization before receiving private source-derived content.

**Authority follows the effect.** Reads use the current user's permitted scope. An explicit request to draw or revise a diagram authorizes creating a draft result in that conversation. Replacing a source file, sending a message or sharing outside that scope requires clear authorization for the actual target and operation. A tool's name, description or read-only hint cannot grant that permission. The existing confirmation flow for prepared actions is a starting point for future writes.

## 3. Current implementation and changes needed

The current agent enters through `AgentChat`. Packaged documents and weather servers run in the API process. The host can discover approved read tools from configured Streamable HTTP servers. Document Q&A already preserves per-user evidence and page citations. [Chat architecture](kira-architecture.md#chat-orchestration) · [Deployment registration](deployment.md#register-an-mcp-server)

| Current behavior | Change for the first capability |
|---|---|
| Upload stores the original and schedules parsing and indexing. Chat accepts a message and an optional conversation ID. | Bind explicit document selections to a turn. Use the existing upload or library picker. Read a selected source once its ordered content is available, even if search indexing is incomplete. [Upload](../backend/kira/capabilities/knowledge/documents/router.py) · [Chat request](../backend/kira/assistant/conversations/schemas.py) |
| The native `ask_documents` workflow answers from retrieved passages. The host gives the agent a short receipt for a tool invocation. | Add an ordered `read_document` capability for a selected file. Give the agent access to the relevant source pages across bounded calls. A short receipt or a handful of search hits cannot establish that the whole process has been covered. [Document workflow](../backend/kira/capabilities/knowledge/plugin.py) · [Turn dispatch](../backend/kira/assistant/service.py) |
| The generic remote adapter accepts text for display. Chat stores versioned answer parts and bounded text history. | Introduce a validated diagram result, preserve its canonical graph on save/reload, and explicitly resolve that graph when the user requests an edit. [Remote adapter](../backend/kira/assistant/mcp/client.py) · [Answer parts](../frontend/src/features/chat/answer-parts.ts) · [Message history](../backend/kira/assistant/conversations/messages.py) |

The first release covers process flowcharts, including labeled branches. PNG/SVG export, general image generation, DOCX editing, calendar actions, a new attachment retention policy and public MCP hosting are separate product decisions. Direct Claude Code or Codex connectivity is optional. The existing authenticated library upload can continue to index documents in the background.

## 4. First capability — process diagrams

### Four turn paths

1. **From a message.** Extract steps and relationships from the supplied description. Call `diagrams.create_diagram` directly. Do not require an attachment, library membership or document search.
2. **From a selected file.** Resolve the explicit file by ID and owner, read all relevant pages or sections in source order, then construct the graph. Preserve conditions, ordering and meaningful branches. “Bake until cooked” must stay “bake until cooked” unless the source specifies a temperature or duration. If a scan is waiting for OCR, report that state. If coverage is incomplete after available reads, identify the missing material or ask the user to narrow the scope before presenting a complete diagram.
3. **From an unspecified library source.** If the user asks for the company's procedure, finding the correct source may require search. After source selection, use ordered reading to recover the process. Ask for a choice when two plausible editions materially change the diagram. An explicitly selected file takes precedence over similarly named library documents.
4. **From a previous diagram.** Use the explicitly selected version, or the most recent unambiguous diagram referenced by the message. Load its graph, apply the requested change and call the same diagram tool. Preserve unaffected steps and branches. If two diagrams plausibly match “that diagram”, ask which one. The original version remains visible.

### Tool contract

The agent owns semantic interpretation. The tool performs deterministic graph validation and normalization. It needs no LLM, account credentials, file bytes or conversation history. The UI generates Mermaid from the validated graph. The proposed v1 contract below can run as a packaged MCP server in the existing FastAPI process.

The following arguments represent “Submit the request for review. If approved, record the approval. Otherwise return it for changes.”

```json
{
  "title": "Request approval",
  "nodes": [
    {"id": "submit", "kind": "step", "label": "Submit request"},
    {"id": "review", "kind": "decision", "label": "Approve request?"},
    {"id": "record", "kind": "step", "label": "Record approval"},
    {"id": "revise", "kind": "step", "label": "Return for changes"}
  ],
  "edges": [
    {"from": "submit", "to": "review"},
    {"from": "review", "to": "record", "label": "Yes"},
    {"from": "review", "to": "revise", "label": "No"}
  ]
}
```

| Contract element | Proposed v1 behavior |
|---|---|
| Input | A title, at least one labeled node, and an edge list. A single-step process may have zero edges. Node IDs are unique within the graph. Each edge refers to two existing IDs. Branch labels preserve the source conditions. Back edges are valid for explicit rework loops. |
| Success | MCP `structuredContent` carries `kind = diagram`, `schema_version = 1` and `graph` containing the normalized title, nodes and edges above. Include a short plain-text description for clients that display text. |
| Invalid graph | Return a tool error identifying the invalid field or reference. The agent can correct it within the existing turn budget. If it cannot, return a labeled outline or ask for missing information. Persist a successful diagram only after validation. |
| Display | The host checks the configured tool's permitted result type and validates the payload before creating a diagram part. The renderer treats titles and labels as text and generates its own Mermaid syntax. For an unsupported payload, show usable fallback text as text. If the tool supplies neither a supported result nor usable text, report the tool as unavailable and save no diagram version. |
| Effect | The tool computes a value. The host controls saving the conversation result, assigning its identity and enforcing access. A second diagram-producing tool can reuse this contract. |

### Source binding, persistence and editing

- **Selected documents.** A proposed optional `document_ids` field on the chat request contains explicitly chosen files. Omission preserves ordinary chat. The host checks ownership and availability and binds the permitted IDs to the authenticated turn. A tool argument or a filename cannot extend that selection. For library discovery, the host likewise verifies any resolved document against the current user. Use ordered page ranges or section ranges appropriate to the format and report progress and remaining coverage.
- **Multiple selections.** If the user identifies one selected file, use it. If they explicitly ask to combine sources, retain source attribution and surface conflicting instructions. Ask which rule takes precedence when the conflict changes the flow. If the user says “this process” and several selected documents describe different processes, ask which document they mean before drawing.
- **Context for composition.** The reading tool returns ordered text with source locations and a continuation indicator. The host must make those bounded results available to the agent even where the existing compact tool receipt would truncate them. For long documents, narrow to a relevant section or assemble bounded reads with explicit coverage. Send only the resulting graph to the diagrams tool. The initial in-process deployment keeps document contents within the installation.
- **Saved diagram.** Each saved version has a host-issued identifier, an optional parent version identifier, a validated graph, readable fallback text and an owning message/conversation. For document-derived diagrams also store the source references used, scoped to the owner. Keep diagram lineage separate from the JSON contract version. Existing answer markers retain their original citation semantics.
- **Live and reloaded UI.** Send the diagram in a versioned chat part with the existing text fallback. Save the canonical graph and the completed turn consistently. Reopening a saved turn renders the same graph without a model or tool call. Older plain-text and cited answers still render. If rendering fails, show the fallback and identify the preview failure.
- **Revisions.** An edit references the exact saved parent. Commit a new version with its new assistant message. Interrupted turns must not leave an editable version that looks saved. A retry of the same completed save must not duplicate the version. Two edits from the same parent keep their parent reference and cannot overwrite one another. Storage in message metadata versus a separate table is an implementation choice provided these invariants hold.

## 5. Delivery and acceptance

| Stage | Deliverable | Exit criterion |
|---|---|---|
| 1. Domain tool | `diagrams.create_diagram`, object schemas, deterministic validation and discovery | A described process with a decision produces the expected graph through the normal agent path with no document call. |
| 2. Typed chat result | Host admission, SSE part, Mermaid renderer and persistence | A user can see and reopen the drawing. A separate approved fixture tool returning the same diagram contract uses the same renderer without tool-specific frontend changes. Stages 1–2 form the first usable increment. |
| 3. Selected document | File selection, turn binding, scoped ordered read and cross-domain composition | The same drawing tool receives grounded steps from the selected file, including a branch on a later page. |
| 4. Follow-up edit | Version resolution, full graph retrieval and immutable revisions | The user can insert a step in the right place, see both versions and reopen either after reload. |

Run deterministic contract and integration tests plus representative Vietnamese prompts through the installed Harness and the deployment's self-hosted model. A successful render alone does not establish semantic correctness.

| Acceptance case | Observable check |
|---|---|
| Direct answer and description-only drawing | Ordinary general knowledge can complete with zero tool calls. A complete inline process uses the diagram tool with zero document calls. |
| Branches, loops and validation | Compare actual nodes, edge directions and labels to the expected process. Exercise a real return-for-rework loop, a duplicate node ID and a dangling edge. An invalid graph never appears as a successful rendering. |
| Source fidelity and isolation | Use a multipage procedure and two accounts with identically named files. Verify the selected owner's steps only, a late-page exception, and the absence of invented temperatures or durations. A foreign or deleted selection produces no source disclosure or silent substitution. |
| Ambiguity and degraded execution | Two plausible source files or parent diagrams trigger one focused clarification. Missing OCR, an unavailable tool or an exhausted budget produces an explicit partial outcome. A failed diagram preview cannot be reported as a delivered image file. |
| Revision and compatibility | Edit after reload, cancel before save, retry and exercise concurrent edits. Verify parent and child graphs, fallback text, historical v1 text parts and clickable RAG citations. |
| Extension and effects | Register an approved text tool by configuration only. Once diagram support ships, bind another approved tool to the diagram type and render its output. Verify unauthorized roles cannot discover or invoke either tool. A request to send/share uses the appropriate authorization path. |

Record tool selection and order, graph fidelity, citation regressions, time to first visible result, time to rendered diagram and model-call count. Compare like-for-like runs on the same model, fixtures and corpus. The graph validator and renderer add zero model calls. This specification sets no new latency threshold. [Agent evaluation and existing measurements](../eval/agent/README.md)
