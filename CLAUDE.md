# CLAUDE.md - KIRA Development Guide

Operating context for AI coding assistants and maintainers. `AGENTS.md` and `GEMINI.md` are symlinks to this file.

## Communication Policy

- Respond to user-facing questions in Vietnamese unless the user asks otherwise.
- Keep code, identifiers, comments, commit messages and technical documentation in English unless requested.
- Be concise, factual and implementation-oriented.

## Project Snapshot

KIRA is an **on-prem document Q&A assistant** for Vietnamese internal documents (scanned PDFs, digital
PDF/DOCX): authenticated upload, ingestion, hybrid retrieval and answers whose citations point to the exact page.
Every model runs self-hosted; KIRA calls no external API. Positioning and target design:
`docs/kira-repositioning.md`.

**Rebuild in progress** (branch `rebuild/v2`, pre-rebuild state tagged `pre-rebuild`). Only files listed in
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
backend/                 Python service (pyproject.toml, uv.lock, alembic.ini, Dockerfile)
  kira/                  the application package
  tests/unit/<feature>/  unit tests, mirroring kira/<feature>/
  tests/integration/     tests that need Docker services (marker: integration)
frontend/                Next.js app (src/app routes, src/features, src/components, src/lib)
ocr/                     OCR server: PaddleOCR line detection + VietOCR recognition (FastAPI, own pyproject)
docs/                    repositioning proposal, deployment guide, rebuild allowlist
eval/                    golden set (golden.json) and how to run it (README.md)
docker-compose.yml       infrastructure + app profile
docker-compose.onprem.yml  model servers (TEI x2, vLLM) for `make deploy-onprem`
Makefile                 all common commands (run `make help`)
```

## Backend Structure (feature-first)

```text
kira/
  main.py          FastAPI app: lifespan, CORS, error handlers, include_router - nothing else
  config.py        Settings (pydantic, env + repo-root .env); REPO_ROOT
  deps.py          THE wiring file: provider singletons and service factories
  worker.py        Celery app (+ CeleryTaskQueue for revoking tasks)
  constants.py     enums (DocumentStatus, MessageRole, UserRole) and shared constants
  core/            technical helpers without business logic (logging, health, cors, errors, tracing)
  db/              session.py, models.py (all ORM, utc_now), migrate.py, migrations/ (Alembic)
  providers/       embedding.py (TEI), rerank.py (TEI), llm.py (OpenAI-compatible), ocr.py (OCR server client), storage.py (MinIO),
                   vector_store.py (Qdrant: dense + sparse named vectors, hybrid RRF query)
  auth/            login/register/JWT cookie/rate limit
  documents/       upload.py, delete.py, cancel.py, pages.py (page info, page images, original file),
                   ingest.py (ParseDocument, IndexDocument), tasks.py, cli.py (reindex), schemas.py (errors)
    ingestion/     model.py (DocumentModel), pdf.py, office.py, layout.py, headings.py, quality.py, chunk.py
  search/          sparse.py (Vietnamese BM25 vectors), service.py (SearchDocuments), router (POST /search)
  chat/            answer.py (AnswerQuestion workflow), citations.py (marker check), prompts.py, sse.py,
                   router (conversation CRUD + stream), messages.py (persistence), repository, history
  evaluation/      golden.py (golden set + evidence matching), runner.py (per-question scoring),
                   judge.py (LLM judge), report.py (metrics), cli.py (`make eval-docs`)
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
| Parsing / chunking | `backend/kira/documents/ingestion/` |
| OCR models, line splitting | `ocr/ocr_server/` (`engine.py`, `segments.py`), contract in `docs/deployment.md` |
| Retrieval (hybrid, rerank, BM25 terms) | `backend/kira/search/`, `providers/vector_store.py`, `providers/rerank.py` |
| Qdrant collection layout | `providers/vector_store.py`, then `python -m kira.documents.cli reindex --recreate` |
| Supported upload types | `backend/kira/documents/ingestion/parse.py` (`SUPPORTED_TYPES`) |
| New DB column | `backend/kira/db/models.py` + `make db-revision MSG="..."` |
| Settings | `backend/kira/config.py` (every field must be read by code) + `.env.example` |
| Wiring of anything | `backend/kira/deps.py` |
| SSE event shape | `backend/kira/chat/sse.py` + `frontend/src/features/chat/streaming/` + `features/chat/api.ts` |
| Answer prompt / thresholds | `backend/kira/chat/prompts.py`, `chat/answer.py`, `ANSWER_*` settings |
| Golden set / eval metrics | `eval/golden.json`, `backend/kira/evaluation/` |
| Deployment, production checks | `docker-compose*.yml`, `docs/deployment.md`, `kira/core/egress.py` |

## Runtime Behavior

### Backend startup (`kira/main.py` lifespan)

1. `init_db()` runs Alembic migrations (`kira/db/migrate.py`).
2. Logs a dependency health table (PostgreSQL, Qdrant, MinIO, Redis, Celery, TEI embedding, TEI reranker,
   PaddleOCR). A DOWN service does not stop startup; it fails when used.

### Document upload

```text
POST /api/v1/documents/upload -> documents/router.py (rejects types outside SUPPORTED_TYPES) -> documents/upload.py
  -> MinIO (providers/storage.py) + documents row (documents/repository.py)
  -> Celery documents.parse: file -> ingestion.parse_file -> DocumentModel JSON in MinIO (<file>.model.json)
       PDF pages: PyMuPDF text layer, or OCR when the page is a scan / its text layer is damaged
  -> Celery documents.index: DocumentModel -> ingestion.chunk (sections, heading path, pages, boxes)
       -> TEI embeddings -> Qdrant + document_chunks rows -> status completed
```

Requires Redis and a running worker: `make dev-worker`. `documents.index` can be re-run from the stored model
without parsing or OCR again (`python -m kira.documents.cli reindex`). User document text is never written to
local disk.

### Search

```text
POST /api/v1/search -> search/router.py -> search/service.py SearchDocuments
  -> TEI embed(query) + sparse.encode_query -> Qdrant prefetch dense + sparse (user_id filter) -> RRF
  -> TEI /rerank of the top SEARCH_RERANK_TOP fused candidates -> top-k hits (filename, pages, heading path)
```

### Chat answer

```text
POST /api/v1/chat/stream -> chat/router.py (conversation ownership) -> chat/sse.py stream_chat_events
  -> chat/answer.py AnswerQuestion: [LLM rewrite if history] -> SearchDocuments
     -> no source with rerank score >= ANSWER_MIN_SCORE: fixed "not found" text, no LLM call
     -> LLM stream with numbered sources -> citations.check_citations keeps only valid [n] markers
  -> SSE: status{stage} -> token{text}* -> citations{citations[number,...]} -> done{conversation_id,message_id}
     (or error{message}); messages are saved only when the answer completed
```

The frontend turns `[n]` into a button for the citation with `number == n` (`StreamingText.linkCitations`).
Citations carry `boxes` (page + bbox in PDF points); the source panel shows the page image from
`GET /api/v1/documents/{id}/pages/{n}/image?zoom=` with the boxes highlighted (`sources/CitationPagePreview.tsx`).
Documents: `GET /{id}/pages` (per-page OCR info), `POST /{id}/process` (parse + index again),
`POST /{id}/reindex` (index only).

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
make test-ocr / lint-ocr     # OCR server (no models needed)
make lint              # ruff + eslint
make format            # ruff format + eslint --fix
make deploy / deploy-stop
make deploy-onprem     # app + TEI x2 + vLLM on this GPU machine (docs/deployment.md)
make eval-docs EVAL_USER=you@org   # golden set against the running stack (eval/README.md)
```

Run `make eval-docs` before and after any change to ingestion, retrieval or prompts and compare the reports.

## Verification Before Committing

Backend (from `backend/`):

```bash
.venv/bin/ruff check kira tests
.venv/bin/ruff format --check kira tests
.venv/bin/mypy kira
.venv/bin/pytest -m "not integration"
```

Frontend (from `frontend/`):

```bash
npx eslint src/
npx tsc --noEmit -p .
npx vitest run --maxWorkers=4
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

- Conventional Commits (`feat:`, `fix:`, `refactor:`, `docs:`, `test:`, `chore:`), imperative mood.
- Check `git status --short` before editing; never revert unrelated user changes.
- Never commit `.env`, credentials or tokens.
- No destructive commands (`git reset --hard`, broad deletes, `make db-reset`) unless explicitly requested.
- Do not add dependencies unless the existing stack cannot reasonably solve the task.
- If a command fails because infrastructure is down, name the missing service.
