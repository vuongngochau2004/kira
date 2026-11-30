# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Operating context for AI coding assistants and maintainers. `AGENTS.md` and `GEMINI.md` are symlinks to this file.

## Communication Policy

- Respond to user-facing questions in Vietnamese unless the user asks otherwise.
- Keep code, identifiers, comments, commit messages and technical documentation in English unless requested.
- Be concise, factual and implementation-oriented.

## Project Snapshot

KIRA is an **on-prem assistant for Vietnamese law and the user's own files**. Admins build a shared legal
corpus from vbpl.vn pages (or uploaded files); answers about the law cite the exact Điều/khoản, number and
validity. Files a user attaches in chat (scanned PDFs, digital PDF/DOCX) are parsed for the model to read,
never indexed, and deleted with the conversation. Every model runs self-hosted. See `docs/legal-corpus.md` for
the legal corpus design. See `docs/kira-architecture.md` for the current system architecture and
`docs/kira-repositioning.md` for the rebuild proposal.

**Rebuild** (`rebuild/v2`, now merged into `main`; pre-rebuild state tagged `pre-rebuild`). Only files listed in
`docs/rebuild/keep.txt` survived; the plan's phases and their status are in `docs/kira-repositioning.md` §7.

- Backend: FastAPI, Python 3.12, SQLAlchemy asyncio, Alembic (`backend/`)
- Frontend: Next.js 16, React 19, TypeScript, Tailwind CSS (`frontend/`)
- Storage: PostgreSQL 16, Qdrant, MinIO
- Jobs: Celery + Redis
- Models (self-hosted): TEI embeddings (bge-m3) and reranker (bge-reranker-v2-m3), the OCR server (`ocr/`);
  an OpenAI-compatible LLM server (vLLM / llama.cpp), called with thinking disabled
- PDF parsing: PyMuPDF for text-layer pages, the OCR server for scanned/damaged pages (no Docling; torch and
  Paddle live only in `ocr/`, never in the backend)

## Repository Layout

```text
backend/                 Python service (pyproject.toml, alembic.ini, Dockerfile; no lockfile is tracked)
  kira/                  the application package
  tests/unit/<feature>/  unit tests, mirroring kira/<feature>/
  tests/integration/     tests that need Docker services (marker: integration)
frontend/                Next.js app (src/app routes, src/features, src/components, src/lib)
ocr/                     OCR server: PaddleOCR line detection + VietOCR recognition on the GPU (FastAPI, own pyproject)
docs/                    repositioning proposal, deployment guide, rebuild allowlist
eval/                    golden set (golden.json) and how to run it (README.md)
docker-compose.yml       infrastructure + app profile (api, worker, frontend, ocr); model servers are external
Makefile                 all common commands (run `make help`)
```

## Backend Structure (feature-first)

```text
kira/
  main.py          FastAPI app: lifespan, CORS, error handlers, include_router - nothing else
  config.py        Settings (pydantic, env + repo-root .env); REPO_ROOT
  deps.py          THE wiring file: provider singletons and service factories
  worker.py        Celery app (+ CeleryTaskQueue for revoking tasks)
  health.py        startup dependency report (probes every provider and the Celery worker)
  constants.py     enums (DocumentStatus, MessageRole, UserRole) and shared constants
  core/            bottom layer, reads only config: logging, cors, errors, egress policy, request tracing,
                   the Celery worker event loop
  db/              session.py, models.py (all ORM, utc_now), migrate.py, migrations/ (Alembic)
  providers/       embedding.py (TEI), rerank.py (TEI), llm.py (OpenAI-compatible), ocr.py (OCR server client), storage.py (MinIO),
                   vector_store.py (Qdrant: dense + sparse named vectors, hybrid RRF query)
  auth/            login/register/JWT cookie/rate limit, require_admin, cli.py (`promote <email>`)
  assistant/       THE CORE, never imports capabilities/: service.py (chat turn), registry.py (plugins from
                   AGENT_PLUGINS), scope.py (turn authority), diagrams.py (host-owned diagram versions),
                   plugin SDK: schemas.py, events.py, citations.py ([n] grammar), errors.py, sources.py
    harness/       runtime.py (API side: worker process + tool host), worker.py (isolated SDK session),
                   mcp_bridge.py (the worker's stdio MCP entry point)
    actions/       service.py (prepare/decide confirmed actions), repository.py (preview locking SQL)
    conversations/ router (conversation CRUD + stream), sse.py, messages.py (persistence), repository,
                   history, turns
    mcp/           builtin.py (in-process servers), router.py (HTTP endpoints), client.py (outbound
                   connections and tool discovery), schema.py (bounded JSON Schema validation)
  capabilities/    one package per capability; services.py is what every plugin factory receives
    knowledge/     legal Q&A + attachments: plugin.py, answer.py (AnswerQuestion), citations.py (marker check),
                   prompts.py, text.py (Vietnamese text normalisation for ingestion and search)
      documents/   upload.py, delete.py, cancel.py, pages.py (page info, page images, original file),
                   reading.py (attachments, no index), ingest.py (ParseDocument, IndexDocument), fetch.py +
                   vbpl.py (read a vbpl.vn page), tasks.py, cli.py (reindex, purge-user-library), schemas.py
        ingestion/ model.py (DocumentModel), pdf.py, office.py, html.py, layout.py, headings.py, quality.py,
                   chunk.py, legal.py (Chương/Mục/Điều/Khoản parser, one chunk per article)
      legal/       admin API of the shared corpus: router.py (/admin/legal), service.py (LegalCorpus), schemas.py
      search/      sparse.py (Vietnamese BM25 vectors), service.py (SearchDocuments), router (POST /search)
    weather/       plugin.py (Open-Meteo, optional)
    diagrams/      plugin.py (process diagram tool), routing.py (worker hints for diagram requests)
  evaluation/      cli.py (`make eval-docs`)
    knowledge/     golden.py (golden set + evidence matching), runner.py (per-question scoring),
                   judge.py (LLM judge), report.py (metrics)
    assistant/     agent_routing.py (tool routing eval), diagram_fixtures.py
```

Every feature uses the same file names where they apply:

| File | Holds |
|---|---|
| `router.py` | HTTP endpoints only: parse request, call a service, return a response |
| `service.py` or one file per operation (`upload.py`, `delete.py`, ...) | business logic |
| `repository.py` | all SQL for the feature |
| `schemas.py` | Pydantic request bodies, result dataclasses and the feature's exceptions |
| `tasks.py` | Celery tasks |

## Architecture Rules

Enforced by `backend/tests/unit/test_architecture.py`:

1. Routers are leaves: only `kira/main.py` imports `*.router`.
2. No SQL in routers (`select(`, `db.execute(`, `from sqlalchemy import`); queries go in `repository.py`.
3. Only entry points (`router.py`, `sse.py`, `dependencies.py`, `tasks.py`, `cli.py`, `main.py`) read
   `kira.deps`. Services receive dependencies as constructor/function arguments.
4. Interfaces (ABC/Protocol) only where several real implementations exist. None exist today; add the path to
   `INTERFACE_FILES` together with the second implementation. Tests use fakes or monkeypatch.
5. `tests/unit/<x>/` must match a `kira/<x>/` folder.
6. `kira/assistant/` never imports `kira.capabilities` and never names a capability's tool; `kira.deps` and
   `AGENT_PLUGINS` connect them (e.g. `TurnScope` gets the knowledge reader as a callable, `deps.published_workflows`
   lists what `/mcp/*` serves). A capability declares its behaviour on its `Plugin` (`context_kind`,
   `private_results`, `route`) and its in-process MCP server as a `BuiltinServer`.
7. `capabilities/<x>/` does not import another capability (only `capabilities/services.py`).
8. `kira/core/` imports nothing from `kira` except `kira.config`, and `kira/config.py` imports only `kira.core`:
   no providers, features or wiring below them. Settings shapes such as `RemoteServer` (`MCP_SERVERS`) live in
   `config.py`.

Also:

- Features call each other through their public entry points, not internals.
- Keep per-user isolation for attachments and conversations (`user_id` on every query; attachments also by
  `conversation_id`). The legal corpus is shared: search filters on the `legal` and `in_force` payload, not users.
- No DI container, no new global mutable state. Add singletons in `deps.py` with `functools.cache`.
- Nothing speculative: no interface "for later", no setting or feature flag without code that reads it, no
  provider that calls a host outside the deployment.
- Keep files under ~400 lines and functions under ~60 lines when you touch them (Boy Scout Rule: leave code
  cleaner than you found it, but do not mix large refactors into feature changes).

## Where To Change Things

| Change | Files |
|---|---|
| Parsing / chunking | `backend/kira/capabilities/knowledge/documents/ingestion/` |
| OCR models, line splitting | `ocr/ocr_server/` (`engine.py`, `segments.py`), contract in `docs/deployment.md` |
| Retrieval (hybrid, rerank, BM25 terms) | `backend/kira/capabilities/knowledge/search/`, `providers/vector_store.py`, `providers/rerank.py` |
| Qdrant collection layout | `providers/vector_store.py`, then `python -m kira.capabilities.knowledge.documents.cli reindex --recreate` |
| Supported upload types | `backend/kira/capabilities/knowledge/documents/ingestion/parse.py` (`SUPPORTED_TYPES`) |
| Legal corpus (vbpl.vn import, validity, admin API) | `knowledge/documents/vbpl.py`, `fetch.py`, `knowledge/legal/`, `ingestion/legal.py` |
| New DB column | `backend/kira/db/models.py` + `make db-revision MSG="..."` |
| Settings | `backend/kira/config.py` (every field must be read by code) + `.env.example` |
| Wiring of anything | `backend/kira/deps.py` |
| SSE event shape | `backend/kira/assistant/conversations/sse.py` + `frontend/src/features/chat/streaming/` + `features/chat/api.ts` |
| Answer prompt / thresholds | `backend/kira/capabilities/knowledge/prompts.py`, `answer.py`, `ANSWER_*` settings |
| Golden set / eval metrics | `eval/golden.json`, `backend/kira/evaluation/` |
| Deployment, production checks | `docker-compose.yml`, `docs/deployment.md`, `kira/core/egress.py` |

## Runtime Behavior

### Backend startup (`kira/main.py` lifespan)

1. `init_db()` runs Alembic migrations (`kira/db/migrate.py`).
2. Logs a dependency health table (PostgreSQL, Qdrant, MinIO, Redis, Celery, TEI embedding, TEI reranker,
   PaddleOCR). A DOWN service does not stop startup; it fails when used.

### Chat attachment upload

```text
POST /api/v1/documents/upload [conversation_id] -> knowledge/documents/router.py (rejects types outside SUPPORTED_TYPES)
  -> MinIO (providers/storage.py) + documents row (documents/repository.py)
  -> Celery documents.parse: file -> ingestion.parse_file -> DocumentModel JSON in MinIO (<file>.model.json)
       PDF pages: PyMuPDF text layer, or OCR when the page is a scan / its text layer is damaged
  -> status completed: never indexed
```

A new chat uploads before its conversation exists; the first turn that sends the file in `document_ids` binds it
to the conversation, and every later turn can read all of the conversation's attachments (`deps.chat_turn_scope`).
Deleting the conversation deletes them. Requires Redis and a running worker: `make dev-worker`.

### Legal corpus (admin)

```text
POST /api/v1/admin/legal/import {urls} (require_admin) -> knowledge/legal/router.py -> legal/service.py LegalCorpus
  -> documents row with legal={source_url, vbpl_id} (re-importing a URL refreshes the same row)
  -> Celery documents.fetch: GET the vbpl.vn page -> initialDoc metadata into documents.legal, full-text HTML to MinIO
  -> documents.parse (ingestion/html.py) -> documents.index: ingestion/legal.py one chunk per Điều (split by khoản)
       -> Qdrant payload legal, in_force (status != HHL), number, title, provision, status_name, source_url
```

`POST /admin/legal/upload` takes a file with the metadata instead; `PATCH /admin/legal/{id}` changes the validity
(Qdrant `set_payload`, no reindex); `POST /{id}/refresh` fetches or parses again. Production needs `vbpl.vn` in
`EGRESS_ALLOWED_HOSTS`. `documents.index` can be re-run from the stored model without fetching or OCR
(`python -m kira.capabilities.knowledge.documents.cli reindex`).

### Search

```text
POST /api/v1/search -> knowledge/search/router.py -> search/service.py SearchDocuments
  -> TEI embed(query) + sparse.encode_query -> Qdrant prefetch dense + sparse (legal + in_force filter) -> RRF
  -> TEI /rerank of the top SEARCH_RERANK_TOP fused candidates -> top-k hits (filename, pages, heading path)
```

### Chat answer

```text
POST /api/v1/chat/stream -> conversations/router.py (conversation ownership) -> conversations/sse.py stream_chat_events
  -> assistant/service.py AgentChat -> Harness worker -> knowledge plugin (when selected)
  -> knowledge/answer.py AnswerQuestion: [LLM rewrite if history] -> SearchDocuments
     -> keep hits with rerank score >= ANSWER_MIN_SCORE, or fused hits if reranking failed
     -> no eligible source: fixed "not found" text, no answer-generation call
     -> LLM stream with numbered sources -> citations.check_citations keeps only valid [n] markers
  -> AgentChat assembles canonical answer parts
  -> SSE: status{stage} + step{index,label,state,detail}* -> token{text}* -> parts{version,parts}
     -> citations{citations[number,...]} -> done{conversation_id,message_id}
     (or error{message}); messages are saved only when the answer completed, the answer with its
     `steps` (one per tool call) and the question with its `attachments`
```

The frontend turns `[n]` into a button for the citation with `number == n` (`StreamingText.linkCitations`).
Citations carry `boxes` (page + bbox in PDF points); the source panel shows the page image from
`GET /api/v1/documents/{id}/pages/{n}/image?zoom=` with the boxes highlighted (`sources/CitationPagePreview.tsx`).
Legal citations also carry `document_number`, `provision` (e.g. `D35.K2`), `status_name` and `source_url`; the
panel shows "Điều 35 khoản 2 · 45/2019/QH14 · validity" with a vbpl.vn link and answers get the fixed
reference-only note (`features/chat/legal-citation.ts`). Attachments: `GET /{id}/pages` (per-page OCR info),
`GET /{id}/text` (parsed Markdown, 409 while reading), `POST /{id}/process` (parse again). A question shows its
attachments; clicking one opens it in the side panel (`sources/DocumentView.tsx`).

### Harness chat

Every authenticated chat turn enters `assistant/service.py`. Each
turn starts an isolated worker and exposes only the configured and role-authorized plugins over
MCP. The API assembles canonical parts, preserves their document markers and emits a versioned
`parts` event. Message metadata stores the parts for reload. `capabilities/knowledge/plugin.py`: `ask_documents`
searches the legal corpus through `AnswerQuestion`; `read_document` reads the turn's attachments in order. The optional weather plugin resolves places locally and checks the public
destination against its deployment policy. Plugin factories, including test-only prepare capabilities,
are configured with `AGENT_PLUGINS`. Built-in documents and weather run through native
MCP sessions bound to the authenticated turn. Add external read tools through `MCP_SERVERS`
(connection URL, allowlist, roles and optional credential reference).
[Configuration](docs/deployment.md#chat-workflows)

## Configuration Notes

- `.env` lives at the repo root; `kira/config.py` reads it from there (or from the working directory).
- `JWT_SECRET_KEY` is required. `APP_ENV=production` rejects known default secrets and any service host outside
  private networks that is not listed in `EGRESS_ALLOWED_HOSTS` (`kira/core/egress.py`).
- Ports: backend `8006`, frontend dev `3001`, Docker frontend `3002`, PostgreSQL host port from `.env`.
- Qdrant vector size (`TEI_EMBEDDING_DIM`, default 1024) must match the embedding output.

## Commands

```bash
make help              # list everything
make infra             # docker compose up -d (infrastructure)
make install-backend   # cd backend && uv sync --extra dev
make dev-backend       # python -m kira.main (from backend/)
make dev-worker        # celery -A kira.worker.celery_app worker
make dev-frontend      # next dev on :3001
make start / stop / status / logs   # backend + worker + frontend in the background, logs in backend/logs/
make logs-rotate / logs-clean      # archive logs > LOG_MAX_MB (10); delete archives > LOG_RETENTION_DAYS (14)
make install-ocr / dev-ocr   # OCR server on :8889 (ocr/)
make db-migrate        # alembic upgrade head
make db-revision MSG="add column x"
make test-backend      # pytest -m "not integration"
make test-integration  # needs make infra
make test-frontend     # vitest
make test-ocr / lint-ocr     # OCR server (no models needed)
make lint              # ruff + eslint
make format            # ruff format + eslint --fix
make deploy / deploy-stop   # app + OCR in Docker; TEI and LLM via URLs in .env
make eval-docs EVAL_USER=you@org   # golden set against the running stack (eval/README.md)
```

Run `make eval-docs` before and after any change to ingestion, retrieval or prompts and compare the reports.

Package managers: backend uses uv locally (`uv sync --extra dev`) but CI installs with `pip install -e ".[dev]"`;
the venv may be `backend/.venv` or the repo-root `.venv` (the Makefile picks whichever exists). Frontend uses
npm (`package-lock.json`; CI runs `npm ci --legacy-peer-deps`, Node 22). OCR uses `uv run --extra dev`.
The repo-root `src/`, `tests/`, `uv.lock` are untracked pre-rebuild leftovers - ignore them.

Running one test:

```bash
cd backend && ../.venv/bin/python -m pytest tests/unit/capabilities/knowledge/search/test_sparse.py::test_name   # or backend/.venv
cd frontend && npx vitest run src/features/chat/api.test.ts -t "name"
cd ocr && uv run --extra dev pytest tests/test_segments.py -k name
```

Test layout: backend `backend/tests/unit/<feature>/test_*.py` (pytest, `asyncio_mode = auto`, integration tests
in `tests/integration/` marked `@pytest.mark.integration`); frontend `*.test.ts(x)` colocated under `src/`
(vitest, jsdom); OCR `ocr/tests/test_*.py`.

## Verification Before Committing

These mirror `.github/workflows/ci.yml` (runs on push/PR to `main` and `develop`), which gates merges.

Backend (from `backend/`, CI env sets `JWT_SECRET_KEY` and `APP_ENV=test`, plus a Redis service):

```bash
ruff check kira tests
ruff format --check kira tests
mypy kira
pytest -m "not integration"
# Harness integration tests that CI runs without Docker services:
pytest -q tests/integration/test_agent_harness.py tests/integration/test_mcp_chat_harness.py
```

CI also builds `backend/Dockerfile` and checks inside the image that `mcp` and `deepseek_harness` import and that
the `documents` plugin is authorized for role `user`.

OCR (from `ocr/`): `ruff check .`, `ruff format --check .`, `pytest` (or `make lint-ocr test-ocr`).

Frontend (from `frontend/`):

```bash
npm run lint          # eslint src/
npx tsc --noEmit
npm test              # vitest run
npm run build
```

Run the full suites when touching auth, DB models, document processing, retrieval, SSE shapes,
providers or the frontend API clients.

## Code Standards

- Python 3.12 syntax, absolute imports from `kira...`, type hints on public functions, async I/O kept async.
- Ruff rules: E, F, W, I, B, UP, N, SIM, RET, C4 (see `backend/pyproject.toml`). Line length 100.
- Do not swallow exceptions silently; log context and return safe API errors.
- Services take plain arguments (no request DTOs) and raise the feature's exceptions (`schemas.py`);
  routers map them to HTTP status codes. Blocking clients (MinIO, PyMuPDF) run in `asyncio.to_thread`.
- Frontend: component files `PascalCase.tsx`, other modules `kebab-case.ts`, imports via `@/`.
  Feature code lives in `src/features/<feature>/` (components, hooks, stores, `api.ts`);
  shared UI in `src/components/{ui,layout,common}`; shared helpers in `src/lib/` (`lib/api/http.ts`).
  Signed-in routes live in `src/app/(app)/` (`conversation`, `documents`), wrapped by `AuthGuard` + `AppShell`
  (sidebar, ⌘K `CommandPalette`, `SourcesPane`); login is `/`. UI is monochrome: colour only for
  `--success` / `--destructive`, light + dark from `globals.css` tokens.
- Docs: setup/product changes in `README.md`, assistant/developer guidance here, design in `docs/`.

## Git

- Default branch `main`. Branch off `main` as `<type>/<topic>` (`feat/ocr-server`, `fix/...`, `docs/...`) and
  open a PR to `main`. `develop` still exists but is stale (last commit 2026-10-18, 52 commits behind `main`).
- Conventional Commits (`feat:`, `fix:`, `refactor:`, `docs:`, `test:`, `chore:`), imperative mood.
- Check `git status --short` before editing; never revert unrelated user changes.
- Never commit `.env`, credentials or tokens.
- No destructive commands (`git reset --hard`, broad deletes, `make db-reset`) unless explicitly requested.
- Do not add dependencies unless the existing stack cannot reasonably solve the task.
- If a command fails because infrastructure is down, name the missing service.
