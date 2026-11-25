# Deploying KIRA on-prem

KIRA runs entirely inside the deployment: the app (API, Celery worker, frontend), its stores (PostgreSQL,
Qdrant, MinIO, Redis) and the model servers (TEI for embeddings and reranking, an OpenAI-compatible LLM server,
PaddleOCR). It calls no external API, and `APP_ENV=production` refuses to start when a service URL points
elsewhere.

## Two ways to run the models

| | Models on this machine | Models on existing servers |
|---|---|---|
| Command | `make deploy-onprem` | `make deploy` |
| Compose files | `docker-compose.yml` + `docker-compose.onprem.yml` | `docker-compose.yml` |
| TEI / LLM / OCR URLs | set by the override (`http://tei-embed:80`, `http://tei-rerank:80`, `http://vllm:8000/v1`, `http://ocr:8889`) | `TEI_BASE_URL`, `TEI_RERANK_BASE_URL`, `LLM_BASE_URL`, `DEPLOY_OCR_BASE_URL` in `.env` |
| GPU | one NVIDIA GPU + NVIDIA Container Toolkit | none on the app machine |

Scanned pages need the OCR server (`ocr/`, see "OCR server" below). `make deploy-onprem` builds and runs it;
with `make deploy`, run it on the host (`make install-ocr && make dev-ocr`, reached through
`host.docker.internal:8889`) or elsewhere and set `DEPLOY_OCR_BASE_URL`. Without it, scanned pages fail with
"… N page(s) need OCR", and scans with a garbage text layer are indexed as that garbage.

## Machine

- Docker with Compose v2; for `deploy-onprem` the NVIDIA driver and Container Toolkit.
- GPU memory: bge-m3 and bge-reranker-v2-m3 need about 2–3 GiB each; the LLM gets
  `VLLM_GPU_MEMORY_UTILIZATION` (default 0.6) of the GPU. Pick the LLM size so its weights and KV cache fit
  in that share, and lower `VLLM_MAX_MODEL_LEN` if vLLM reports too little KV cache memory.
- TEI images are built per GPU architecture. Set `TEI_IMAGE` to match the card:

  | GPU | `TEI_IMAGE` |
  |---|---|
  | A100, A30 (Ampere 8.0) | `ghcr.io/huggingface/text-embeddings-inference:1.9` |
  | A10, A40, RTX 30xx (Ampere 8.6) | `ghcr.io/huggingface/text-embeddings-inference:86-1.9` |
  | L4, L40, RTX 40xx (Ada 8.9) | `ghcr.io/huggingface/text-embeddings-inference:89-1.9` |
  | H100 (Hopper) | `ghcr.io/huggingface/text-embeddings-inference:hopper-1.9` |
  | T4, RTX 20xx (Turing, experimental) | `ghcr.io/huggingface/text-embeddings-inference:turing-1.9` |
  | no GPU | `ghcr.io/huggingface/text-embeddings-inference:cpu-1.9` (reranking becomes the bottleneck) |

## Steps

1. `cp .env.example .env` and set at least:
   - `APP_ENV=production`, a random `JWT_SECRET_KEY` (`openssl rand -hex 32`), new `POSTGRES_PASSWORD` and
     `MINIO_SECRET_KEY`;
   - `CORS_ORIGINS` with the URL users open;
   - `VLLM_MODEL` (and `HF_TOKEN` for a gated model) for `deploy-onprem`, or the three model URLs for `deploy`;
   - `OCR_BASE_URL`.
2. `make deploy-onprem` (or `make deploy`). The first start downloads the models into the `models` volume;
   `docker compose -f docker-compose.yml -f docker-compose.onprem.yml logs -f vllm` shows progress.
3. Check the dependency table the API logs at startup (`docker logs kira-simple-api | grep -A15 "health
   report"`): every row should be UP. A DOWN service does not stop the API; requests that need it fail.
4. Register the first user in the UI, upload a few documents and ask a question.
5. Run the evaluation against this deployment (`eval/README.md`) and keep its report as the baseline.

## Production checks

At startup with `APP_ENV=production` the API, the worker and the CLIs refuse to run when:

- `JWT_SECRET_KEY` is a known default;
- a service host is outside the deployment. Checked: `POSTGRES_HOST`, `QDRANT_HOST`, `MINIO_ENDPOINT`,
  `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`, `TEI_BASE_URL`, `TEI_RERANK_BASE_URL`, `LLM_BASE_URL` and
  `OCR_BASE_URL` (when OCR is enabled). Allowed: private and loopback IPs, names without a dot (compose
  services), `*.internal`, `*.local`, `*.lan`, and the hosts in `EGRESS_ALLOWED_HOSTS` (for self-hosted
  servers under a public domain; `.example.vn` allows its subdomains).

## Offline models

On a machine without internet access, fill the `models` volume before the first start and set
`HF_HUB_OFFLINE=1`:

```bash
# on a connected machine
pip install -U "huggingface_hub[cli]"
huggingface-cli download BAAI/bge-m3 --cache-dir ./models/hub
huggingface-cli download BAAI/bge-reranker-v2-m3 --cache-dir ./models/hub
huggingface-cli download <VLLM_MODEL> --cache-dir ./models/hub
# copy ./models to the target and load it into the volume
docker volume create kira_models
docker run --rm -v kira_models:/data -v "$PWD/models":/src alpine cp -a /src/. /data/
```

TEI reads the cache from `/data` and vLLM from `/root/.cache/huggingface`; both mount the same volume. The
volume name is `<project>_models`, where the project is the repository folder name unless
`COMPOSE_PROJECT_NAME` is set.

## OCR server

`ocr/` is a small FastAPI service. PaddleOCR (`PP-OCRv5_server_det`) finds the text lines and VietOCR
(`vgg_transformer`, Apache-2.0) reads them. PaddleOCR's own recognition models (PP-OCRv5 latin, PP-OCRv6) lack
most Vietnamese letters (ạ, ậ, ộ, ự, ế, ...), so they are not used. Lines wider than 12:1 are cut at a space
between words first, because VietOCR squeezes wider inputs and then drops or invents words.

- Runs on the CPU: about 12 s for a dense A4 page at 216 dpi (5 s detection, 7 s recognition), one page at a
  time. Raise `OCR_TIMEOUT` if several workers send pages at once.
- The Docker image downloads every model at build time (VietOCR weights are checked against a SHA-256), so the
  container needs no internet access. For local runs, `make dev-ocr` downloads them on first start into
  `~/.cache/kira-ocr` and `~/.paddlex`.
- Only `lang=vi` is accepted (VietOCR also reads unaccented Latin text).
- Test page: open `http://localhost:8889/` and drop an image or a PDF (pick the page). It shows the lines
  read, their boxes on the page coloured by score, and the timings. PDFs are rendered at 216 dpi, as KIRA
  renders them (`POST /render`). `make dev-ocr` listens on 127.0.0.1 and on the Docker bridge, so KIRA
  containers reach it as `host.docker.internal:8889` without the port being open to the network.

### Contract

KIRA renders each scanned page to PNG and calls the server once per page:

```text
POST {OCR_BASE_URL}/ocr        multipart: file=<page.png>, lang=<OCR_LANG, default "vi">
200 {"lines": [{"text": "...", "box": [[x, y], [x, y], [x, y], [x, y]], "score": 0.97}, ...]}
GET  {OCR_BASE_URL}/health     200 when ready
```

`box` holds the corner points in image pixels; KIRA converts them to PDF coordinates for the citation highlight.
A server that only returns `{"text": "...", "confidence": 0.9}` works too, but its citations highlight no box.
Timeouts, 429 and 5xx are retried `OCR_MAX_RETRIES` times.

## Operations

- **Reprocess**: the documents page has "Xử lý lại" (parse and index again). After changing chunking or the
  embedding model, re-run only the index stage for every document:
  `docker exec kira-simple-api python -m kira.documents.cli reindex` (add `--recreate` after a Qdrant layout
  change).
- **Backups**: PostgreSQL (`pg_dump`) and the MinIO bucket hold everything. Qdrant can be rebuilt from them with
  `reindex --recreate`, since every document's parsed model is stored in MinIO.
- **Updates**: `git pull && make deploy-onprem`; migrations run when the API starts.
- **Logs**: `make deploy-logs`. Each chat turn logs its stages and model calls with their latency
  (`chat_stage`, `chat_model_call`); no document text leaves the deployment.
