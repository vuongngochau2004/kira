# Document comparison agent implementation plan

Use one DeepSeek Harness agent for an explicit **Đối chiếu tài liệu** mode in KIRA. A user asks a specific question about two versions, such as who approves leave. KIRA owns document access, retrieval, page evidence, citations and conversation history. Harness owns the tool-calling loop for one comparison turn.

**Pilot decision (2026-11-27).** The fixed-pair CLI and both document tools ran against the deployed model. Ordinary Q&A passed 2/2 fixture questions and Harness passed 1/2. The one-sided case failed the evidence requirement. Chat integration and rollout remain pending. [Measured results and reproduction steps](../eval/comparison/README.md#measured-fixed-pair-result-2026-11-27)

## 1. Establish the baseline and prove the two-PDF path

- Prepare two indexed Vietnamese PDFs owned by one evaluation user. Mark the expected answer and exact supporting passage and page in each. Include one question with a changed provision and one where evidence exists on only one side. Start with PDFs because KIRA can open their exact pages in the source panel.
- Capture the current `AnswerQuestion` answers on those questions. Also run `make eval-docs EVAL_USER=<eval-user>` and archive its report before changing retrieval or prompts. Use the same model, corpus and questions in subsequent comparisons.
- Pin a compatible Harness Python SDK, runtime and MCP plugin. Start with a dedicated SDK profile on the target on-prem platform. Expose only the KIRA document tools to the model and select the existing self-hosted endpoint. Verify an actual structured tool call and continuation from its result. Record versions, model and decoding settings. [SDK examples](https://github.com/deepseek-ai/deepseek-harness/blob/master/python/sdk/examples/README.md) · [MCP configuration](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/mcp/mcp-client/README.md)
- Wire the two tools below through a local stdio MCP server for the spike. Bind the authenticated user and two approved document IDs to the run on the host. Model-visible arguments use the aliases `A` and `B`. Recheck ownership on access.

| Proposed tool | KIRA implementation | Result |
|---|---|---|
| `search_documents(side, query)` | Extend `SearchDocuments` and Qdrant hybrid search with an optional document filter. Apply owner and document filters to both prefetches and the fusion query. | Ranked passages from the requested version, with source references and page numbers. |
| `read_document_page(side, page)` | Extend `DocumentPages` to read the stored `DocumentModel` blocks for one physical page, using its 1-based page number and OCR status. | Page text with evidence references, block boxes when available, or an explicit unavailable-page result. |

**Exit check.** From a test runner, supply the two IDs and a question. Observe the real model search both versions, read the relevant pages and return evidence from each. Open both citations against the original PDFs. For the one-sided case, require an explicit evidence gap. Record whether failure came from tool calling, retrieval, OCR, or the conclusion before investing in the UI.

## 2. Enforce evidence and execution limits

- Keep one source registry per turn. Assign stable citation numbers across tool calls and bind each entry to its document, physical page, excerpt and available boxes. Reuse KIRA's citation payload and source panel. The current marker checker validates number membership. For a change claim, also require evidence from both versions for that claim. Score whether the cited text supports the conclusion during evaluation.
- Start with one search per side. After that, allow **two additional searches total** for the selected pair. Enforce the counter in the tool host across both sides and parallel calls. Page reads have a separate finite bound. Set a total step limit, token budget and deadline using spike traces. When evidence runs out, return supported observations and identify the missing side.
- Test changed and unchanged provisions, missing or unreadable pages, invalid citations, duplicate tool calls, exhaustion and cancellation. Exercise simultaneous users with identically named files and attempted access outside the selected pair. Close the run and its temporary session data on completion, timeout or disconnect.

**Exit check.** Cross-user and out-of-pair lookups return no document content. A third supplementary search cannot run. A one-sided finding never becomes an unsupported claim that a provision was added or removed.

## 3. Add the chat mode and pair selection

- First connect the fixed-pair path to the chat composer and `POST /chat/stream`. Add an optional mode and pair selection, with ordinary Q&A as the default. Translate Harness progress into KIRA events. Show progress while collecting evidence, then render the validated answer and citations. Save the completed turn once through the existing message persistence path.
- Then add candidate discovery over the user's completed documents. Use filename, title page, issuing unit, version or effective date, and explicit replacement language. Only compare within the selected pair. If several pairs fit, show filenames and supporting details and let the user pick. If a candidate amends a single provision, ask whether to compare that provision. Revalidate both selections before resuming.
- Store the chosen pair and comparison scope with the completed answer so a reopened conversation shows what was compared. Keep chat request, SSE and frontend parsing changes together.

**Exit check.** A user can select the mode, resolve an ambiguous pair, see which versions were compared, and open each citation on the right page after reloading. Ordinary Q&A passes its existing regression suite.

## 4. Evaluate and decide on rollout

Build a labeled comparison set covering renamed clauses, provisions moved to an appendix, drafts and issued versions from the same year, amendments, unchanged text and missing evidence. Include the expected pair or clarification, acceptable conclusion, and source page on each applicable side.

Run the current workflow and comparison mode on identical inputs. Report case-level outcomes for pair selection or clarification, conclusion correctness, and exact supporting pages. Count a comparison as correct only if all applicable checks pass. Report first-token and end-to-end latency, total input/output tokens across calls, and search count. If provider usage is unavailable, identify estimated counts and the tokenizer used. Report fixed-pair and discovery cases separately so selection errors are visible.

**Rollout decision.** Expand only if the comparison mode improves fully correct answers over the baseline, passes isolation and evidence-limit tests, and its measured latency and token costs are acceptable. Rerun the existing golden set and the full affected backend and frontend suites. For broader adoption, the [rebuild proposal, §4.4](kira-repositioning.md) also calls for evidence that multi-hop or multi-document questions exceed 15% of representative usage and that the current workflow misses them. Measure that share on representative questions, separately from the comparison-focused test set.

## Implementation map

| Area | Starting points |
|---|---|
| Scoped retrieval and page access | [SearchDocuments](../backend/kira/search/service.py), [Qdrant filters](../backend/kira/providers/vector_store.py), [DocumentPages](../backend/kira/documents/pages.py), [DocumentModel](../backend/kira/documents/ingestion/model.py) |
| Orchestration, citations and persistence | [Dependency wiring](../backend/kira/deps.py), [current answer workflow](../backend/kira/chat/answer.py), [citation payload](../backend/kira/chat/citations.py), [SSE adapter](../backend/kira/chat/sse.py) |
| Chat interaction | [Request schema](../backend/kira/chat/schemas.py), [chat input](../frontend/src/features/chat/components/ChatInput.tsx), [stream client](../frontend/src/features/chat/api.ts), [page preview](../frontend/src/features/chat/sources/CitationPagePreview.tsx) |
| Paired evaluation | [Golden set guidance](../eval/README.md), [evidence matching](../backend/kira/evaluation/golden.py), [reporting](../backend/kira/evaluation/report.py) |
