# KIRA

KIRA is a self-hosted Vietnamese AI assistant for everyday work, conversation, and document research.
Use **+** in the chat composer to upload PDFs, DOCX, TXT, or Markdown files, or to pick files from your
library. Up to five attached files scope that turn to those files. PDF citations open the source page and
highlight the relevant passages.

Open **Tài liệu** in the left sidebar to see all your uploads, including files already in folders. Select
one or more files to organize them into a folder. Open a folder to see just its files.

The rebuild is merged into `main`. See the [system architecture](docs/kira-architecture.md) for the upload,
indexing, and chat flows. The [rebuild proposal](docs/kira-repositioning.md) records the design decisions and
phase plan. The previous system is tagged `pre-rebuild`.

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

Every chat turn runs through DeepSeek Harness. The agent can answer directly or invoke installed
workflows. The documents workflow returns answers with page citations. Administrators can also
enable the weather workflow. Add a compatible read-only MCP server to chat by setting
`MCP_SERVERS` and restarting the API. Its text tools appear for the configured roles.
[Register a server](docs/deployment.md#register-an-mcp-server) · [Configuration](docs/deployment.md#chat-workflows) · [Evaluation](eval/agent/README.md)

## Development

`make help` lists every command. Checks to run before committing are in [CLAUDE.md](CLAUDE.md).
