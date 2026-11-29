# KIRA system architecture

KIRA is an on-prem assistant for Vietnamese law and the user's own files. A Celery worker fetches legal
documents from vbpl.vn (or parses admin uploads) and indexes them per article into a shared corpus. FastAPI
retrieves evidence from the legal documents in force and streams answers to the Next.js frontend. Files a user
attaches in chat are only parsed, so the model can read them in order; they are never indexed. The
[legal corpus design](legal-corpus.md) records the decisions.

## System overview

For the design decision and release criteria, see the
[agent orchestration plan](kira-multifunction-agent-plan.md#one-agent-for-every-chat-turn).

```mermaid
flowchart TD
    UI["Next.js · signed-in user"] --> API["FastAPI"]
    API -->|Upload| Queue["Redis → Celery · parse and index"]
    Queue -->|Scanned PDF pages| OCR["PaddleOCR + VietOCR"]
    Queue -->|Persist chunks and vectors| Index[("Qdrant")]
    API -->|Every chat turn via AgentChat| Agent["Harness agent worker · selects tools per turn"]
    Agent <-->|MCP bridge| Executor["Tool executor in FastAPI"]
    Executor -->|In-process MCP| Docs["documents-server · ask_documents"]
    Docs --> RAG["AnswerQuestion"]
    Executor -.->|In-process MCP| Weather["weather-server · get_weather"]
    Weather --> Forecast["Open-Meteo"]
    Executor -.->|Streamable HTTP| Extensions["Configured read-only MCP servers"]
    API -->|Search| Search["SearchDocuments · user-scoped retrieval"]
    RAG --> Search
    Search -->|Dense + BM25| Index
    RAG -->|Generate from eligible sources| LLM["Self-hosted LLM"]
```

The deployment selects packaged workflows with `AGENT_PLUGINS` and external read tools with `MCP_SERVERS`. The [deployment diagram](kira-architecture.html) maps the API and
worker to their stores and model endpoints.

## Runtime components

| Component | Responsibility |
|---|---|
| Next.js | Authenticated document and chat UI. Proxies browser requests under `/api/` to FastAPI. |
| FastAPI | Authentication, document operations, hybrid search, chat SSE, and PDF page rendering. |
| Celery worker and Redis | Run `documents.parse` and `documents.index`. Redis is the task broker and result backend. |
| PostgreSQL | Users, document ownership and processing state, chunk rows, conversations, and messages with citations. |
| MinIO | Original uploads and versioned `DocumentModel` JSON stored beside each original object. |
| Qdrant | Searchable chunk text and metadata, with named dense and sparse vectors per chunk. |
| OCR server | Detects text lines with PaddleOCR and reads them with VietOCR. Runs on GPU by default. |
| Text Embeddings Inference (TEI) | Serves `BAAI/bge-m3` embeddings for indexing and search, and `BAAI/bge-reranker-v2-m3` for search reranking. |
| OpenAI-compatible LLM | Optionally rewrites follow-up questions and streams answers. The model is configured with `LLM_MODEL`. |

The [deployment topology diagram](kira-architecture.html) shows where these components connect.
`make deploy` runs the UI, API, worker, data stores, and OCR server via Compose. TEI and the LLM run on
self-hosted servers reachable from the deployment. See the [deployment guide](deployment.md) for configuration
and the OCR contract.

## Upload and parsing

`POST /api/v1/documents/upload` accepts PDF, DOCX, TXT, and Markdown as chat attachments (optionally with the
`conversation_id`; otherwise the first turn that uses the file binds it). FastAPI validates the upload, stores
the original in MinIO, creates the user's document row, and enqueues parsing. An attachment is complete once
parsed; only legal-corpus documents continue to indexing. The response identifies the queued
document. PostgreSQL tracks the task ID, stage, counts, and any processing error.

```mermaid
flowchart TD
    UI["Next.js · PDF, DOCX, TXT, or Markdown"] --> API["FastAPI · authenticate and validate upload"]
    API -->|Store original| MinIO[("MinIO")]
    API -->|Create document row| PG[("PostgreSQL")]
    API --> ParseJob["Redis · documents.parse"]
    ParseJob --> Worker["Celery worker · ParseDocument"]
    MinIO -->|Read original| Worker
    Worker --> Kind{"File type"}
    Kind -->|DOCX, TXT, MD| Office["Format-specific parser"]
    Kind -->|PDF| PDF{"Scanned page or unusable text layer?"}
    PDF -->|No| Text["PyMuPDF · text, tables, and positions"]
    PDF -->|Yes| OCR["Render page to PNG<br/>PaddleOCR detects lines · VietOCR reads text"]
    Office --> Model["DocumentModel · ordered blocks and page metadata"]
    Text --> Model
    OCR --> Model
    Model -->|Store JSON| MinIO
    Model -->|Record parse metadata| PG
    Model -->|After parse succeeds| IndexJob["Redis · documents.index"]
```

The worker stages the original in a temporary directory while parsing. PDF parsing makes the OCR decision for
each page. If OCR raises an error, KIRA records it and falls back to the page's existing text layer when
text is available. Positioned OCR results are converted from image pixels to PDF coordinates. DOCX, TXT, and
Markdown produce structured blocks without PDF page locations. If the parsed document has no readable text,
the worker marks it failed before scheduling indexing.
See [ingestion orchestration](../backend/kira/capabilities/knowledge/documents/ingest.py),
[PDF parsing](../backend/kira/capabilities/knowledge/documents/ingestion/pdf.py), and
[DOCX and text parsing](../backend/kira/capabilities/knowledge/documents/ingestion/office.py).

## Legal corpus

Admins post vbpl.vn document URLs to `POST /api/v1/admin/legal/import`. `documents.fetch` reads the page once:
the Next.js flight data holds `initialDoc` (number, type, agency, dates, validity `CHL`/`HHL1P`/`HHL`) and a text
row with the full text as HTML, which becomes the original file. Parsing (`ingestion/html.py`) and indexing
follow. Legal documents are chunked per Điều, split by khoản when long (`ingestion/legal.py`), and their vectors
carry `legal`, `in_force`, the number and the provision key. Search reads only `legal` points `in_force`; an
admin's validity change updates the payload without re-indexing. See the
[vbpl reader](../backend/kira/capabilities/knowledge/documents/vbpl.py) and the
[admin API](../backend/kira/capabilities/knowledge/legal/router.py).

## Chunking and indexing

The index worker reads the saved `DocumentModel` and packs blocks into chunks within heading sections, with a
default budget of 400 estimated tokens per chunk. It skips headers and footers, keeps the heading path,
and carries forward the page range and bounding boxes where available. The filename and heading path are
prepended to the text used to build the vectors. The chunk text and citation metadata are stored separately in
the Qdrant payload.

```mermaid
flowchart LR
    Job["Redis · documents.index"] --> Chunk["Celery worker · read model and split into chunks"]
    Model[("MinIO · DocumentModel JSON")] --> Chunk
    Chunk -->|Context and text| Dense["TEI · bge-m3 batch embeddings"]
    Chunk -->|Context and text| Sparse["Worker · Vietnamese BM25 encoding"]
    Chunk -->|Text and citation metadata| Write["Worker · assemble and write points"]
    Dense -->|Dense vectors| Write
    Sparse -->|Sparse vectors| Write
    Write -->|Replace document points| Vector[("Qdrant · dense cosine and sparse with IDF")]
    Write -->|After vector write succeeds| PG[("PostgreSQL · replace chunk rows and mark completed")]
```

Each point is keyed by a stable ID derived from the document ID and chunk index. Its payload includes
`user_id`, `document_id`, filename, section and chunk indexes, heading path, text, `page_start`, `page_end`,
and `boxes`. The dense vector dimension must match `TEI_EMBEDDING_DIM` (default 1024). See the
[chunker](../backend/kira/capabilities/knowledge/documents/ingestion/chunk.py),
[index writer](../backend/kira/capabilities/knowledge/documents/ingest.py), and
[Qdrant provider](../backend/kira/providers/vector_store.py).

## Retrieval, answer streaming, and citations

`POST /api/v1/search` and the document Q&A workflow use the same retrieval service. Qdrant prefetches up to
40 candidates per enabled branch by default, using dense cosine similarity and sparse BM25. Each branch
and the fused query are scoped by `user_id`. Reciprocal rank fusion (RRF) combines the candidates. TEI scores up
to `SEARCH_RERANK_TOP` fused chunks (default 12) against the query. If reranking fails, the service keeps
the fused order.

```mermaid
sequenceDiagram
    actor U as User
    participant UI as Next.js
    participant API as FastAPI
    participant PG as PostgreSQL
    participant L as LLM
    participant S as SearchDocuments
    participant T as TEI
    participant Q as Qdrant
    participant M as MinIO

    U->>UI: Ask a question
    UI->>API: POST /api/v1/chat/stream
    opt Existing conversation
        API->>PG: Check ownership and read recent history
    end
    API->>L: Harness selects the documents workflow
    API-->>UI: SSE status tool
    opt History is available
        API->>L: Rewrite as a standalone question
        L-->>API: Search query
        Note over API,L: Use original question if rewrite fails or returns empty text
    end
    API->>S: Retrieve by query and user_id
    S->>T: Embed query with bge-m3
    T-->>S: Dense vector
    S->>S: Encode sparse BM25 query
    S->>Q: Prefetch dense and sparse with user_id filter
    Q-->>S: RRF results with chunk text and metadata
    opt Candidates found
        S->>T: Rerank query and candidate chunks
        T-->>S: Cross-encoder scores
        Note over S,T: Keep RRF order if reranking fails
    end
    S-->>API: Up to 6 chunks by default
    alt Eligible sources found
        API->>L: Original question, history, and numbered sources
        loop While the LLM generates
            L-->>API: Text delta
            API->>API: Collect document answer
        end
        API->>API: Check citation markers against the source list
    else No eligible sources
        API->>API: Create a missing-evidence part
    end
    API->>L: Harness receives the tool receipt and completes the turn
    API-->>UI: SSE token, parts and citations
    API->>PG: Save completed turn and citations
    API-->>UI: SSE done with conversation_id and message_id
    opt User opens a citation with a PDF page
        U->>UI: Select the citation marker
        UI->>API: GET /api/v1/documents/{id}/pages/{page}/image
        API->>PG: Check document ownership
        API->>M: Read the original PDF
        API-->>UI: PyMuPDF page image as PNG
        UI-->>U: Show page and highlight available boxes
    end
```

With chat history, the LLM can rewrite the question for retrieval. Answer generation uses the original
question and up to `ANSWER_MAX_SOURCES` hits (default 6). Hits scored by the reranker must reach
`ANSWER_MIN_SCORE` (default `0.15`). When the reranker is unavailable, the answer workflow accepts the
fused hits without applying that threshold. If no source qualifies, it returns a fixed response without
an answer-generation call. Thinking is disabled by default in LLM requests.
See [retrieval](../backend/kira/capabilities/knowledge/search/service.py) and the [answer workflow](../backend/kira/capabilities/knowledge/answer.py).

After generation, KIRA removes out-of-range `[n]` markers and builds citation records from the retrieved
chunks they reference. The marker check verifies source references. Evidence quality is measured in the golden
set evaluation. FastAPI emits `citations`, commits the user and assistant messages together, and emits `done`.
Streaming or persistence failures handled by the chat stream emit `error` instead of `done`.

The UI links markers to their citation records. For a PDF preview, FastAPI checks ownership, loads the original
file, and renders the requested 1-based page. The UI scales each bounding box from PDF points using the same
`zoom` as the image. A citation can identify a PDF page even when no boxes are available. Non-PDF citations
retain the source text and any heading path.
See [marker validation](../backend/kira/capabilities/knowledge/citations.py), [SSE](../backend/kira/assistant/conversations/sse.py), and
[page rendering](../backend/kira/capabilities/knowledge/documents/pages.py).

## Data boundaries and operations

- FastAPI uses JWTs in HttpOnly cookies. Attachment and conversation access is checked against the
  authenticated user (attachments also against the conversation). The legal corpus is shared and only admins
  change it (`require_admin`).
- Model calls and document storage stay within the deployment. Production settings reject known default JWT
  secrets and configured service hosts outside the permitted network and host list.
- API startup runs Alembic migrations and logs dependency health. The API's `/health` endpoint reports process
  liveness. The dependency report helps diagnose failures in requests and jobs that call those services.
- `POST /api/v1/documents/{id}/process` parses an attachment again. `POST /api/v1/admin/legal/{id}/refresh`
  fetches a legal document again (or re-parses an uploaded one) and re-indexes it.
- PostgreSQL and MinIO are the backup sources. Qdrant can be rebuilt with the reindex CLI. See
  [deployment operations](deployment.md#operations) for the commands.
- Run `make eval-docs` before and after changes to ingestion, retrieval, or prompts. Compare retrieval recall,
  citation precision, answer correctness, not-found behavior, and latency using the
  [golden set](../eval/README.md).

## Backend code boundaries

FastAPI routers authenticate requests, validate input, call services, and return HTTP responses. Services
implement use cases and receive their dependencies from `kira/deps.py`. Repositories own database queries.
Providers wrap model and storage clients. Celery tasks are the worker entry points into the same service
layer. See [repository conventions](../CLAUDE.md#architecture-rules).


## Chat orchestration

The authenticated streaming endpoint always uses the Harness agent. Inside the KIRA API process, the chat turn coordinator
(`AgentChat`) starts a turn and assembles its answer. The tool executor (`TurnTools`) checks and
executes calls against the authorized plugins. The Harness agent worker runs the SDK decision
loop in a separate process and calls tools through the MCP bridge. The document plugin delegates
retrieval and citations to the ordinary answer service. The opt-in weather plugin resolves public
locations locally. Both run as distinct in-process MCP servers. The host discovers remote tools through Streamable HTTP and binds each function name to its configured connection and tool. Confirmed actions are bound to an already-saved assistant message.

When enabled, `diagrams.create_diagram` validates a process graph in the API process. The agent can
build the graph from the request, ordered source blocks or an owned saved parent. Ordered reading
uses the stored `DocumentModel` after parsing and carries bounded continuation and coverage data.
The host admits typed results, commits graph versions with their assistant message and replays
completed keyed turns from PostgreSQL. The frontend renders the same graph from SSE or saved
message metadata. Configured remote tools can reuse the diagram contract through an explicit
connection-and-tool binding.

```mermaid
flowchart LR
    subgraph Backend["KIRA API process · FastAPI"]
        API["Chat endpoint and SSE stream"] --> Turn["Chat turn coordinator · AgentChat"]
        Tools["Tool executor · TurnTools"] --> Docs["documents-server · ask_documents → AnswerQuestion"]
        Tools --> Weather["weather-server · get_weather · opt-in"]
        Tools -->|Completed parts| Turn
        Turn -->|Answer and citations| API
    end
    UI["Next.js chat"] <-->|Request and SSE| API
    Turn -->|Start via Runtime| Worker["Harness agent worker"]
    Worker <-->|Tool call and receipt via MCP bridge| Tools
    Worker <--> Model["Self-hosted LLM"]
    Worker -->|Completion| Turn
    Tools <-->|Streamable HTTP| MCP["Configured read-only MCP servers"]
    Weather --> Provider["Open-Meteo forecast"]
    API --> DB["PostgreSQL"]
```

[Deployment configuration](deployment.md#chat-workflows) · [Evaluations and release decision](../eval/agent/README.md)

