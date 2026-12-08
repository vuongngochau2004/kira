# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Operating context for AI coding assistants and maintainers. `AGENTS.md` and `GEMINI.md` are symlinks to this file.

## Communication Policy

- Respond to user-facing questions in Vietnamese unless the user asks otherwise.
- Keep code, identifiers, comments, commit messages and technical documentation in English unless requested.
- Be concise, factual and implementation-oriented.

## Project Snapshot

KIRA is an **on-prem document Q&A assistant** for Vietnamese internal documents (scanned PDFs, digital
PDF/DOCX): authenticated upload, ingestion, hybrid retrieval and answers whose citations point to the exact page.
Every model runs self-hosted. See `docs/kira-architecture.md` for the current system architecture and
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
  auth/            login/register/JWT cookie/rate limit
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
    knowledge/     document Q&A: plugin.py, answer.py (AnswerQuestion), citations.py (marker check), prompts.py,
                   text.py (Vietnamese text normalisation for ingestion and search)
      documents/   upload.py, delete.py, cancel.py, pages.py (page info, page images, original file),
                   reading.py, ingest.py (ParseDocument, IndexDocument), tasks.py, cli.py (reindex), schemas.py
        ingestion/ model.py (DocumentModel), pdf.py, office.py, layout.py, headings.py, quality.py, chunk.py
      search/      sparse.py (Vietnamese BM25 vectors), service.py (SearchDocuments), router (POST /search)
      comparison/  two-PDF comparison through its own Harness run (cli.py, harness.py, mcp_server.py)
    weather/       plugin.py (Open-Meteo, optional)
    diagrams/      plugin.py (process diagram tool), routing.py (worker hints for diagram requests)
  evaluation/      cli.py (`make eval-docs`)
    knowledge/     golden.py (golden set + evidence matching), runner.py (per-question scoring),
                   judge.py (LLM judge), report.py (metrics), comparison.py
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
- Keep per-user isolation for documents, conversations, retrieval and citations (`user_id` on every query).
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

### Document upload

```text
POST /api/v1/documents/upload -> knowledge/documents/router.py (rejects types outside SUPPORTED_TYPES) -> documents/upload.py
  -> MinIO (providers/storage.py) + documents row (documents/repository.py)
  -> Celery documents.parse: file -> ingestion.parse_file -> DocumentModel JSON in MinIO (<file>.model.json)
       PDF pages: PyMuPDF text layer, or OCR when the page is a scan / its text layer is damaged
  -> Celery documents.index: DocumentModel -> ingestion.chunk (sections, heading path, pages, boxes)
       -> TEI embeddings -> Qdrant + document_chunks rows -> status completed
```

Requires Redis and a running worker: `make dev-worker`. `documents.index` can be re-run from the stored model
without parsing or OCR again (`python -m kira.capabilities.knowledge.documents.cli reindex`). The parser temporarily stages the
original file on local disk and stores the resulting document model in MinIO.

### Search

```text
POST /api/v1/search -> knowledge/search/router.py -> search/service.py SearchDocuments
  -> TEI embed(query) + sparse.encode_query -> Qdrant prefetch dense + sparse (user_id filter) -> RRF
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
  -> SSE: status{stage} -> token{text}* -> parts{version,parts} -> citations{citations[number,...]} -> done{conversation_id,message_id}
     (or error{message}); messages are saved only when the answer completed
```

The frontend turns `[n]` into a button for the citation with `number == n` (`StreamingText.linkCitations`).
Citations carry `boxes` (page + bbox in PDF points); the source panel shows the page image from
`GET /api/v1/documents/{id}/pages/{n}/image?zoom=` with the boxes highlighted (`sources/CitationPagePreview.tsx`).
Documents: `GET /{id}/pages` (per-page OCR info), `POST /{id}/process` (parse + index again),
`POST /{id}/reindex` (index only). Personal folders: `GET`/`POST /folders`, `PATCH /folder` (move files).

### Harness chat

Every authenticated chat turn enters `assistant/service.py`. Each
turn starts an isolated worker and exposes only the configured and role-authorized plugins over
MCP. The API assembles canonical parts, preserves their document markers and emits a versioned
`parts` event. Message metadata stores the parts for reload. `capabilities/knowledge/plugin.py` delegates
to `AnswerQuestion`. The optional weather plugin resolves places locally and checks the public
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
make install-ocr / dev-ocr   # OCR server on :8889 (ocr/)
make db-migrate        # alembic upgrade head
make db-revision MSG="add column x"
make test-backend      # pytest -m "not integration"
make test-integration  # needs make infra
make test-frontend     # vitest
make lint-ocr test-ocr # OCR lint, formatting check and tests (no models needed)
make lint              # ruff + eslint
make format            # ruff format + eslint --fix
make deploy / deploy-stop   # app + OCR in Docker; TEI and LLM via URLs in .env
make eval-docs EVAL_USER=you@org   # golden set against the running stack (eval/README.md)
```

Run `make eval-docs` before and after any change to ingestion, retrieval or prompts and compare the reports.

### Toolchains

| Component | Local setup | CI setup |
|---|---|---|
| Backend | Python 3.12, FastAPI, uv via `make install-backend` | Python 3.12, `pip install -e ".[dev]"` and `pip install types-redis` |
| OCR | Python 3.12, FastAPI, uv. `make test-ocr` installs the dev extra for tests. | Python 3.12, `pip install -e ".[dev]"` |
| Frontend | Next.js 16, React 19, TypeScript, npm via `make install-frontend` | Node 20, `npm ci --legacy-peer-deps` in `frontend/` |

Each Python service declares dependencies in its own `pyproject.toml`. The only tracked dependency
lockfile is `frontend/package-lock.json`. Ignore the pre-rebuild `src/`, `tests/` and `uv.lock` at the repo root.

### Running tests

Run each example from the repo root. The backend Makefile prefers `backend/.venv` and falls back to
the root `.venv`. If using the root venv, replace `.venv/bin/python` with `../.venv/bin/python` in the backend example.

```bash
(cd backend && .venv/bin/python -m pytest tests/unit/capabilities/knowledge/search/test_sparse.py::test_empty_text_gives_an_empty_vector)
(cd frontend && npm test -- src/features/chat/api.test.ts -t 'uses backend limit/offset')
(cd ocr && uv run --extra dev pytest tests/test_segments.py::test_short_line_is_not_cut)
```

| Suite | Location and naming | Root command |
|---|---|---|
| Backend unit | `backend/tests/unit/<feature>/test_*.py` mirrors `kira/<feature>/`. Use `test_*` functions. | `make test-backend` |
| Backend integration | `backend/tests/integration/**/test_*.py`, marked `pytest.mark.integration` | `make test-integration` |
| Frontend | Colocate `*.test.ts` or `*.test.tsx` with source in `frontend/src/`. Vitest uses jsdom. | `make test-frontend` |
| OCR | `ocr/tests/test_*.py`, with `test_*` functions | `make test-ocr` |

`make test` runs backend unit and frontend tests. Run all four suites locally with the following commands.

```bash
make infra
make test test-ocr test-integration
```

Three integration checks require explicit opt-in. Set `RUN_INTEGRATION=1` for the Docker provider check,
`RUN_EMBEDDING_INTEGRATION=1` for a running TEI embedding server, and `RUN_COMPARISON_INTEGRATION=1`
for the synthetic document pair with `KIRA_COMPARE_USER`, `KIRA_COMPARE_A` and `KIRA_COMPARE_B` configured.

## Verification Before Committing

GitHub Actions runs the following checks on pushes and PRs targeting `main` or `develop`.
The exact commands and environment are in [the CI workflow](.github/workflows/ci.yml).

**Backend** — run in `backend/` with the backend venv active. CI supplies Redis, `APP_ENV=test`
and a test `JWT_SECRET_KEY`. It exercises two Harness integration files separately, then checks
that the shared API/worker image loads the MCP and Harness packages and registers the documents plugin.

```bash
ruff check kira tests
ruff format --check kira tests
mypy kira
pytest -m "not integration"
pytest -q tests/integration/test_agent_harness.py tests/integration/test_comparison_harness.py
docker build -t kira-backend:ci .
docker run --rm -e APP_ENV=test -e JWT_SECRET_KEY=ci-test-secret-key-32-characters-minimum kira-backend:ci \
  python -c 'import mcp, deepseek_harness; from kira.deps import agent_registry; assert "documents" in agent_registry().authorized("user")'
```

**OCR** — use `make lint-ocr test-ocr` from the repo root. CI runs `ruff check .`,
`ruff format --check .` and `pytest` in `ocr/`. The OCR job has no separate typecheck or image build.

**Frontend** — run in `frontend/`.

```bash
npm run lint
npx tsc --noEmit
npm test
npm run build
```

From the repo root, `make lint` runs backend Ruff lint and frontend ESLint. `make build` runs the frontend build.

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

- `origin/HEAD` points to `main`. Start feature branches from the latest `main`, name them
  `feat/<topic>` (for example, `feat/ocr-server`), and open the PR against `main`.
  Use the same `<type>/<topic>` naming convention for other changes (`fix/...`, `docs/...`).
- Conventional Commits (`feat:`, `fix:`, `refactor:`, `docs:`, `test:`, `chore:`), imperative mood.
- Check `git status --short` before editing; never revert unrelated user changes.
- Never commit `.env`, credentials or tokens.
- No destructive commands (`git reset --hard`, broad deletes, `make db-reset`) unless explicitly requested.
- Do not add dependencies unless the existing stack cannot reasonably solve the task.
- If a command fails because infrastructure is down, name the missing service.
