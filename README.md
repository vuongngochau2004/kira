# KIRA

On-prem document Q&A for Vietnamese internal documents. Users upload scanned or digital PDFs and DOCX files,
KIRA ingests them, and answers questions with citations that point to the exact page. Every model runs on the
organization's own servers; no document text leaves the deployment.

> **Status: rebuild in progress** on branch `rebuild/v2`. Upload, structured ingestion, hybrid search and
> streaming answers with page-level citations work end to end, and an evaluation harness measures them. OCR for
> scanned pages runs in the OCR server (`ocr/`).
> The design and the phase plan are in [docs/kira-repositioning.md](docs/kira-repositioning.md). The previous
> system is tagged `pre-rebuild`.

## Stack

| Layer | Technology |
|---|---|
| Backend | FastAPI, Python 3.12, SQLAlchemy asyncio, Alembic, Celery + Redis |
| Frontend | Next.js 16, React 19, TypeScript, Tailwind CSS |
| Storage | PostgreSQL 16, Qdrant, MinIO |
| Models (self-hosted) | TEI: `BAAI/bge-m3` embeddings, `BAAI/bge-reranker-v2-m3` reranker; OCR server (PaddleOCR detection + VietOCR); an OpenAI-compatible LLM (vLLM, llama.cpp) running on your own servers |

## Quickstart

Requirements: Docker, Python 3.12 with [uv](https://docs.astral.sh/uv/), Node.js 20, and reachable TEI servers
and an OpenAI-compatible LLM server (see `.env.example`). For scanned PDFs, run the OCR server too
(`make install-ocr && make dev-ocr`).

```bash
cp .env.example .env          # set JWT_SECRET_KEY and the TEI / OCR URLs
make infra                    # Postgres, Qdrant, MinIO, Redis
make install                  # backend (uv) + frontend (npm)
make dev-backend              # API on http://localhost:8006 (docs at /docs)
make dev-worker               # Celery worker for document ingestion
make dev-frontend             # web app on http://localhost:3001
```

PDFs are read with PyMuPDF; scanned pages (and pages whose text layer is damaged) go through the OCR server (`make dev-ocr`), so most
real administrative documents need the OCR server.

## Deployment and evaluation

- [docs/deployment.md](docs/deployment.md): Docker deployment (`make deploy`: app, stores and the OCR server in
  one compose file; TEI and the LLM on your own servers), production checks, offline machines, the OCR server
  and its contract.
- [eval/README.md](eval/README.md): the golden set and `make eval-docs`, which measures retrieval recall,
  citation precision, answer correctness, "not found" accuracy and latency.

## Development

`make help` lists every command. Checks to run before committing are in [CLAUDE.md](CLAUDE.md).
