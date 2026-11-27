# Deploying KIRA on-prem

The default deployment keeps the app, stores, OCR, TEI and LLM within the organization.
An optional chat plugin can look up public weather data. Its destination and data contract are described below.

## What runs where

One compose file, `docker-compose.yml`:

| Part | Runs | Configured by |
|---|---|---|
| PostgreSQL, Qdrant, MinIO, Redis | `make infra` (also started by `make deploy`) | `.env` |
| API, worker, frontend, OCR server | `make deploy` (profile `app`) | `.env`; inside containers the hosts are the compose services, OCR is `http://ocr:8889` |
| TEI embeddings + reranker, LLM | your own servers, not in compose | `TEI_BASE_URL`, `TEI_RERANK_BASE_URL`, `LLM_BASE_URL` in `.env` |

The model servers run wherever there is a GPU: a TEI gateway, `text-embeddings-inference` and vLLM or
llama.cpp on another machine, or on this one (containers reach the host as `host.docker.internal`). They only
need to be reachable from the API and the worker.

## Machine

- Docker with Compose v2.
- An NVIDIA GPU for the OCR server, with a driver for CUDA 13 (>= 580) and the NVIDIA Container Toolkit.
  `make deploy` fails on a machine without one: compose reserves the GPU for the `ocr` container.
- The OCR server uses about 2 GB of GPU memory and about 1.5 GB of RAM; its image is large (PaddlePaddle and
  PyTorch with their CUDA libraries).

## Steps

1. `cp .env.example .env` and set at least:
   - `APP_ENV=production`, a random `JWT_SECRET_KEY` (`openssl rand -hex 32`), new `POSTGRES_PASSWORD` and
     `MINIO_SECRET_KEY`;
   - `CORS_ORIGINS` with the URL users open;
   - the model server URLs `TEI_BASE_URL`, `TEI_RERANK_BASE_URL` (if the reranker is elsewhere), `LLM_BASE_URL`
     and `LLM_MODEL`.
2. `make deploy`. The first build downloads the OCR models into the `kira-ocr` image.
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

## Chat workflows

Every authenticated chat turn runs through the Harness agent worker. Install the backend with
`make install-backend` on a platform supported by the pinned SDK runtime. The standard API
and Celery image includes the SDK, MCP and timezone data. The documents plugin is enabled by
default. To also offer weather lookups, configure the installed workflows in the deployment:

```dotenv
AGENT_PLUGINS=kira.agent.plugins.documents,kira.agent.plugins.weather
```

- The document plugin calls the existing authenticated retrieval and answer workflow. The same chat
  accepts general questions, follow-ups and work that requires more than one enabled tool.
- Weather uses a fixed HTTPS forecast endpoint at `api.open-meteo.com/v1/forecast`. Production requires
  adding the exact host `api.open-meteo.com` to the existing `EGRESS_ALLOWED_HOSTS` list. The public
  endpoint serves the provider's free non-commercial API. Commercial deployment requires a separately
  licensed and configured integration. Weather can stay disabled on offline or commercial deployments.
  [API documentation](https://open-meteo.com/en/docs) · [Terms](https://open-meteo.com/en/terms) · [Attribution](https://open-meteo.com/en/licence)
- The weather plugin resolves six Nordic cities locally. A regional lookup samples Oslo, Stockholm
  and Helsinki. A request carries coordinates, date/time parameters, units and requested weather
  variables. HTTPS redirects and environment proxies are disabled. The saved weather part includes
  local validity time, UTC retrieval time and provider attribution.
- Configure the per-turn deadline, model steps, tool calls and weather timeout using the `AGENT_*`
  variables in `.env.example`. `ANSWER_MAX_TOKENS` bounds model output per call. Each turn gets an
  isolated Harness worker and a list of role-authorized tools. The host validates tool arguments.
- Add a trusted Python module with a `create(services) -> Plugin` factory to the installed backend
  and include its dotted path in `AGENT_PLUGINS`. The server loads the list on startup.
  Read plugins return a `Part`. A prepare plugin returns a draft. Its executor is reachable through
  an authenticated confirmation tied to the stored arguments, message, conversation and expiry.
  The invitation executor in the tests is synthetic. The application ships two read plugins.
- Roll back by deploying the previous application image and its matching configuration. Verify
  that conversations saved by the candidate reopen with their citations. Pilot measurements and
  reproduction commands are in the [agent evaluation](../eval/agent/README.md).

## Offline machines

Build the images on a connected machine (`docker compose --profile app build`), then move them with
`docker save` / `docker load`. The `kira-ocr` image already holds its models and fetches nothing at run time.

## OCR server

`ocr/` is a small FastAPI service. PaddleOCR (`PP-OCRv5_server_det`) finds the text lines and VietOCR
(`vgg_transformer`, Apache-2.0) reads them. PaddleOCR's own recognition models (PP-OCRv5 latin, PP-OCRv6) lack
most Vietnamese letters (ạ, ậ, ộ, ự, ế, ...), so they are not used. Lines wider than 12:1 are cut at a space
between words first, because VietOCR squeezes wider inputs and then drops or invents words.

- Runs on the GPU (`OCR_DEVICE=gpu`, the default): about 1.5 s for a dense A4 page at 216 dpi on an
  RTX 5060 Ti (0.05 s detection, the rest recognition); a 22-page scan in 35 s. One page at a time.
- `OCR_DEVICE=cpu` gives the same text on every line of the test documents, in about 11 s per page (4 s
  detection, 7 s recognition). Use it for `make dev-ocr` on a machine without a GPU, and raise `OCR_TIMEOUT`
  if several workers send pages at once.
- PaddlePaddle 3.4.0 and PyTorch 2.14.1 (both CUDA 13.0 builds) pin different cuDNN versions;
  `ocr/pyproject.toml` overrides both to cuDNN 9.24. Re-check GPU against CPU output when upgrading either.
- `GET /health` reports the device: `{"status": "ok", "device": "gpu"}`. With `OCR_DEVICE=gpu` and no
  visible GPU the server refuses to start instead of falling back to the CPU.
- The Docker image downloads every model at build time (VietOCR weights are checked against a SHA-256), so the
  container needs no internet access. Without Docker, `make install-ocr && make dev-ocr` runs it on the host
  (models downloaded on first start into `~/.cache/kira-ocr` and `~/.paddlex`).
- Only `lang=vi` is accepted (VietOCR also reads unaccented Latin text).
- Test page: open `http://localhost:8889/` and drop an image or a PDF (pick the page). It shows the lines
  read, their boxes on the page coloured by score, and the timings. PDFs are rendered at 216 dpi, as KIRA
  renders them (`POST /render`). The `ocr` container publishes port 8889 on 127.0.0.1 only, so the test page
  and a backend run on the host (`OCR_BASE_URL=http://127.0.0.1:8889`) use it; the network does not see it.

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
- **Updates**: `git pull && make deploy`; migrations run when the API starts.
- **Logs**: `make deploy-logs` (API, worker, OCR, frontend). Each chat turn logs its stages and model calls with their latency
  (`chat_stage`, `chat_model_call`); no document text leaves the deployment.
