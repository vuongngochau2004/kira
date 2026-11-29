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

Importing legal documents by URL calls `https://vbpl.vn` from the worker; in production list `vbpl.vn` in
`EGRESS_ALLOWED_HOSTS`, or upload the files on the admin page when the machine has no internet access.
Give the first admin its role with `python -m kira.auth.cli promote <email>` (from `backend/`). After the
upgrade that removed the personal library, back up PostgreSQL and MinIO and run
`python -m kira.capabilities.knowledge.documents.cli purge-user-library --yes` to delete the old library files.

## Chat workflows

Every authenticated chat turn runs through the Harness agent worker. Install the backend with
`make install-backend` on a platform supported by the pinned SDK runtime. The standard API
and Celery image includes the SDK, MCP and timezone data. The documents plugin is enabled by
default. To also offer weather lookups, configure the installed workflows in the deployment:

```dotenv
AGENT_PLUGINS=kira.capabilities.knowledge.plugin,kira.capabilities.weather.plugin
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

### Upgrading: AGENT_PLUGINS module paths

The packaged plugins moved out of the assistant core. A deployment that sets `AGENT_PLUGINS` must
switch to the new module paths before it starts the new image. With an old path, the API stops at
startup with `Cannot initialize agent plugin <name>`. Tool names, saved conversations and Celery
task names are unchanged.

| Before | After |
|---|---|
| `kira.agent.plugins.documents` | `kira.capabilities.knowledge.plugin` |
| `kira.agent.plugins.weather` | `kira.capabilities.weather.plugin` |
| `kira.agent.plugins.diagrams` | `kira.capabilities.diagrams.plugin` |

The command-line modules moved as well: `python -m kira.capabilities.knowledge.documents.cli reindex` and
`python -m kira.evaluation.assistant.agent_routing`.

## Register an MCP server

On the API deployment, set `MCP_SERVERS` to a JSON object. Each key is a connection ID
chosen by the operator. The following example grants admins access to a catalog lookup.

```dotenv
MCP_SERVERS={"catalog":{"url":"https://catalog.internal/mcp","allowedTools":["lookup"],"roles":["admin"],"bearerEnv":"KIRA_MCP_CATALOG_TOKEN"}}
```

Supply the value of `KIRA_MCP_CATALOG_TOKEN` through the API process environment or its
secret manager. Compose imports the deployment env file. A local process must export the
referenced secret. Omit `bearerEnv` for a service that allows unauthenticated reads.
Access is shared under this remote service credential across the configured roles and users;
register data that everyone in those roles is entitled to read. Built-in documents use the
current user's identity for each call. For bearer authentication use HTTPS, or loopback
HTTP for local development. In production the existing egress checks also apply to MCP URLs.

Restart the API to apply additions, renames or removals. The host initializes the configured
connections concurrently and follows paginated tool discovery. It advertises approved tools
only for the permitted roles. For the example above the host identifies the operation as
`catalog__lookup`. The connection ID distinguishes tools with the same name across servers.
Disabling or removing a connection does not affect already-saved conversations.

Supported remote tools use Streamable HTTP, an object input schema, affirmative
`readOnlyHint`, and text content in the result. Destructive tools are excluded. The host
validates arguments against the advertised schema and checks the tool again at dispatch.
Results are bounded text attributed to the connection. Only the trusted document adapter
supplies page citations. Fresh discovery is cached by connection and credential; failed
connections retry independently. On first discovery failure the server contributes no tools.
If a previously discovered server is unavailable, its calls report an unavailable result.
Each call opens a fresh MCP session. Use tools that can complete from their arguments and
the connection credential without relying on session state from a previous call.

For remote tools, the input schema and any declared output schema must describe an object.
Nested objects and arrays, scalar types and enums, nullable fields, and basic numeric,
length and size constraints are supported. Inline definitions are required. References,
regular expressions, formats, conditionals and general schema unions are unsupported.
The host skips individual incompatible tools. Tool definitions are limited to 32 KiB,
schemas to 16 levels and 512 nodes, and text results to 65,536 characters.

The built-in `documents-server` and optional `weather-server` run inside FastAPI. A chat
tool call opens an MCP SDK session over memory streams with the authenticated turn context.
Their native tools are `ask_documents` and `get_weather`; existing chat aliases are
`documents` and `weather`. Use `AGENT_PLUGINS` above to enable these packaged workflows.
FastAPI also serves the enabled resources at `POST /mcp/documents` and `POST /mcp/weather`
using stateless Streamable HTTP, an existing KIRA access bearer and an active user account.
Each request has its own user context. Browser origins, when present, must match
`CORS_ORIGINS`. Expose these routes only to the clients allowed by the deployment.
A separate read server needs only a connection entry. Rich result rendering and writes
require explicit host support.


### Process diagrams

Enable the packaged diagrams tool alongside document Q&A in the chat deployment.

```dotenv
AGENT_PLUGINS=kira.capabilities.knowledge.plugin,kira.capabilities.diagrams.plugin
```

The web client renders process graphs locally using Mermaid. Build the frontend with Node.js 22.12 or later, as in the Docker image and frontend CI. A saved diagram remains readable after the plugin is disabled. The preview and tool errors retain a text fallback. The new graph and ordered reading operations are internal to chat.

For an approved Streamable HTTP tool that returns a process graph, bind its native name to the versioned host contract on that connection.

```dotenv
MCP_SERVERS={"facilities":{"url":"https://facilities.internal/mcp","allowedTools":["map_route"],"roles":["admin"],"resultBindings":{"map_route":"diagram.v1"}}}
```

The tool returns MCP structured content with `kind: "diagram"`, `schema_version: 1` and a validated `graph` object. It should also return short readable text for clients or payloads that cannot display a graph. Keep tool schemas in the supported inline object subset. A connection without a type binding uses attributed literal text. Generic outbound tools are blocked once a turn is scoped to managed private source data or after those data enter model context.

Selected documents use their stored parse and can be read while indexing runs. A detected scan shows OCR progress. Read the affected location again after processing finishes. Existing upload, reprocess and indexing settings apply.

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
  `docker exec kira-simple-api python -m kira.capabilities.knowledge.documents.cli reindex` (add `--recreate` after a Qdrant layout
  change).
- **Backups**: PostgreSQL (`pg_dump`) and the MinIO bucket hold everything. Qdrant can be rebuilt from them with
  `reindex --recreate`, since every document's parsed model is stored in MinIO.
- **Updates**: `git pull && make deploy`; migrations run when the API starts.
- **Logs**: `make deploy-logs` (API, worker, OCR, frontend). Each chat turn logs its stages and model calls with their latency
  (`chat_stage`, `chat_model_call`); no document text leaves the deployment.
