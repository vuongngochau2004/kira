# Legal corpus and chat attachments

Status: implemented on 2026-11-29 (see §9 for where the implementation differs from the plan). Supersedes the "kho văn bản pháp luật" non-goal in
`kira-repositioning.md`.

## 1. Goal

KIRA answers questions about current Vietnamese law from a **shared corpus that admins build from vbpl.vn**,
citing the exact article (Điều/Khoản) and the document's validity. Files a user uploads in chat are
**attachments of that conversation**: parsed so the model can read them, never indexed, deleted with the
conversation. The personal document library and the two-PDF comparison are removed.

"Accurate" is defined by checks, not by a promise:

- every claim about the law cites a provision of a corpus document: number, Điều/Khoản, validity status;
- no eligible source means the fixed "not found" answer, never a guess;
- the UI adds a fixed line under legal answers: "Thông tin chỉ mang tính tham khảo, không thay thế ý kiến
  của cơ quan có thẩm quyền." (QĐ 35/2026/QĐ-TTg Điều 5 khoản 4 says the same of AI output);
- measured on a legal golden set (section 8): citation correctness and correct refusals.

## 2. Scope

| In (phase 1) | Out |
|---|---|
| Admin imports vbpl.vn documents by URL, or uploads a file with metadata | Site-wide crawl, sitemap crawl, schedules |
| Pilot domain: labour law, ~10-20 documents (Bộ luật Lao động 45/2019/QH14, NĐ 145/2020, guidance) | Other domains until the pilot passes its golden set |
| Validity from vbpl.vn (`effStatus`), HHL excluded from search, VBHN preferred | Amendment/replacement relations, "which version applied on date X" |
| Chat attachments read through the existing `read_document` tool | Embedding or storing attachments in Qdrant |
| One `ADMIN` role, promoted by CLI | User management UI |

Bulk or scheduled ingestion needs a data-sharing request to the Ministry of Justice first (QĐ 35/2026
Điều 12 khoản 4); it is not part of this plan.

## 3. Source: vbpl.vn

Verified on 2026-11-29 with plain HTTP (no JS, no login):

- `robots.txt` disallows only `/api/` and `/Pages/`. The detail pages are allowed.
- `GET https://vbpl.vn/van-ban/chi-tiet/<id>` (or `/van-ban/chi-tiet/<slug>--<id>`) is a Next.js App Router
  page. Its `self.__next_f.push([1,"..."])` scripts, joined, contain `"initialDoc":{...}`:
  - `docNum`, `title`, `docType{name,code}`, `docGroup`, `agencyName`,
    `documentIssues[]{agencyName,personName,jobTitleName}`, `issueDate`, `effFrom`, `effTo`, `publicDate`,
    `effStatus{name,code}` (`CHL` còn hiệu lực, `HHL1P` hết hiệu lực một phần, `HHL` hết hiệu lực),
    `isConsolidatedDocument`, `documentFields[]{name}`;
  - `documentContent.content` points to another flight row (`"$2b"`), written as `2b:T<hexlen>,<html>` where
    the length is in bytes. That row is the full text as HTML (413 KB for the Labour Code).
- The original PDF (on `vbpl-bientap-gateway.moj.gov.vn`, an API host) is a scan with no text layer for the
  Labour Code. **We do not download it**; the HTML is exact digital text.
- Relations (sửa đổi, thay thế, hướng dẫn) load through Next.js server actions whose IDs change with every
  site build. **We do not fetch them.**
- `<id>` is the old vbpl ItemID (Labour Code 45/2019/QH14 = `139264`). It is our duplicate key.

When the page no longer contains `initialDoc` (site redesign), the import fails with a clear error on the admin
page and the admin falls back to uploading the file.

## 4. Data model (one migration, no new table)

The current `documents` table already tracks what the admin page needs (`status`, `stage`, `error_message`,
`processing_task_id`, `page_count`, `ocr_page_count`) and `document_chunks.metadata` is JSONB. What blocks reuse
is that every query is scoped by `user_id` and nothing links a document to a conversation. So:

`documents` gets two nullable columns:

| Column | Meaning |
|---|---|
| `legal JSONB` | set ⇒ the document is in the legal corpus. Keys: `source_url`, `vbpl_id`, `number`, `title`, `doc_type`, `agency`, `signer`, `issued`, `effective_from`, `effective_to`, `status` (`CHL`/`HHL1P`/`HHL`), `consolidated` (bool), `replaced_by` (free text, admin-entered), `fetched_at` |
| `conversation_id UUID FK conversations` | set ⇒ the document is an attachment of that conversation |

- `user_id` stays NOT NULL and means "who added it" (the admin for legal documents).
- Partial unique index on `(legal->>'vbpl_id') WHERE deleted_at IS NULL` so re-importing a URL updates the
  existing row.
- Both null ⇒ an old personal-library document (only until PR 7 purges them).
- Chunks of legal documents store `article`, `clause` and `point` in `document_chunks.metadata`.
- Qdrant keeps the one collection. Legal chunks get payload `legal: true`, `in_force: bool`, `number`; add
  `legal` and `in_force` to the payload indexes (`providers/vector_store.py`, created idempotently in
  `ensure_collection`). Changing a document's status updates `in_force` with `set_payload` filtered by
  `document_id`; no reindex.
- `document_folders` and `documents.folder_id` are dropped in PR 7.

## 5. Flows

### 5.1 Import by URL (admin)

```text
POST /api/v1/admin/legal/import {urls: [...]}    (admin only, ≤ 20 URLs per call)
  -> validate host == vbpl.vn and path /van-ban/chi-tiet/<..id>; normalise to vbpl_id
  -> existing vbpl_id: reuse that row (refresh); else new documents row (legal={source_url, vbpl_id})
  -> Celery documents.fetch: GET the page -> initialDoc + full-text HTML
       -> documents.legal filled from initialDoc; HTML stored in MinIO as the original file (file_type html)
  -> documents.parse (existing task): parse_file(html) -> DocumentModel (non-paginated, like DOCX)
  -> documents.index (existing task): legal chunker -> TEI -> Qdrant (legal, in_force) -> completed
```

- Stages shown to the admin: `fetching -> parsing -> indexing -> completed | failed` (+ `error_message`).
- The fetch respects `EGRESS_ALLOWED_HOSTS`: `require_plugin_host("https://vbpl.vn")` before the request, the
  same rule as the weather plugin. Deployments without internet use file upload only.
- Fetching runs one document at a time per worker with a fixed timeout; no retries beyond Celery's default,
  so a failing page is reported, not hammered.

### 5.2 Upload a legal file (admin fallback)

`POST /api/v1/admin/legal/upload` (file + number, title, doc type, agency, issued, effective from, status).
Same pipeline from `documents.parse` on; PDF scans go through OCR as today.

### 5.3 Admin maintenance

- `GET /admin/legal` lists corpus documents with stage, status, error, parser warnings, page/OCR counts. The
  page polls every few seconds while any row is not final.
- `PATCH /admin/legal/{id}` edits `status` and `replaced_by` (updates Qdrant `in_force`).
- `POST /admin/legal/{id}/refresh` re-runs fetch -> parse -> index (URL documents only).
- `POST /{id}/process` and `DELETE /{id}` reuse the existing document services.

### 5.4 Chat attachment (user)

```text
New chat + attach: frontend creates the conversation first (POST /chat/conversations exists)
POST /api/v1/documents/upload (file, conversation_id)   -> owner check on the conversation
  -> MinIO + documents row (conversation_id) -> documents.parse only (no index) -> completed
POST /chat/stream {document_ids}: the conversation's attachments, verified: owner + same conversation
  -> TurnScope.selected_documents -> read_document reads the stored DocumentModel (cursor/range)
Delete conversation -> remove_document_data for each attachment (MinIO file + model), rows soft-deleted
```

`read_document` (`assistant/scope.py`, `knowledge/documents/reading.py`) already reads parsed content without
the search index, in order, with a continuation cursor. That is the attachment reader. **No context-window
setting and no per-turn reranking are added.** This replaces the earlier idea of full-text-or-rerank.

### 5.5 Answering

- `ask_documents` becomes the legal-corpus tool ("Tra cứu pháp luật"): `SearchDocuments` filters on
  `legal == true AND in_force == true` instead of `user_id`. When several hits come from one document number and
  a consolidated version exists, prefer the consolidated one.
- `read_document` reads attachments. `find_documents` (library discovery) is removed. Diagrams read
  attachments only (`capabilities/diagrams/routing.py` drops `FIND`).
- The model picks the tools; one turn may use both ("hợp đồng này có trái Bộ luật Lao động không?").
- Prompt (`knowledge/prompts.py`): each source is labelled with number, title, Điều/Khoản and status. The answer
  must cite `[n]` per claim. The `NOT_FOUND` text speaks of the legal corpus, not "tài liệu bạn đã tải lên".
- Citations carry `legal` metadata (number, article, clause, status, source_url). The frontend shows "Điều 35
  khoản 2 – 45/2019/QH14 · Còn hiệu lực" with a link to vbpl.vn. There is no page image, because the HTML has no
  pages. File-backed legal documents keep the page preview.
- A question about an earlier date gets a fixed reply that only current rules are supported.

## 6. Code changes

All of it stays in `capabilities/knowledge/`, so no capability imports another (rule 7).

| Area | Files |
|---|---|
| Migration | `db/models.py` (`legal`, `conversation_id`), `make db-revision` |
| vbpl fetcher (new, ~150 lines) | `knowledge/documents/vbpl.py`: URL validation, `initialDoc` + flight-row extraction, mapping to `legal` |
| HTML parser (new) | `ingestion/html.py`: headings/paragraphs/tables → `DocumentModel`; `parse.py` adds `html` |
| Legal structure (ported) | `ingestion/legal.py` from tag `pre-rebuild`: `legal/parser.py`, `provision_key.py`, document-number regex, with their unit tests. Skip Neo4j, timeline, scraper, review services |
| Legal chunking | `ingestion/chunk.py`: when `document.legal` is set, one chunk per Điều, split by Khoản when longer than `CHUNK_SIZE`; heading path keeps Chương > Điều |
| Tasks | `documents/tasks.py`: `documents.fetch`; `documents.parse` queues `documents.index` only for legal documents |
| Search | `search/service.py`, `providers/vector_store.py` (legal filter, payload fields, `set_payload`) |
| Answer | `answer.py`, `prompts.py`, `citations.py` (legal fields on citations) |
| Plugin | `knowledge/plugin.py`: tool descriptions; drop `find_documents` |
| Admin API | `knowledge/legal/router.py` + `legal/service.py` (import, list, patch, refresh); `auth/dependencies.py` `require_admin` |
| Admin CLI | `auth/cli.py promote <email>`; Makefile target |
| Attachments | `documents/router.py` + `upload.py` (`conversation_id`), `documents/repository.py` (owner + conversation check), `deps.chat_turn_scope`, conversation delete cleanup through a callable in `deps.py` (rule 6) |
| Settings | `EGRESS_ALLOWED_HOSTS` gains `vbpl.vn` in `.env.example`; no new settings |
| Frontend | `features/chat/components/ComposerSources.tsx` (attach only, no library picker), legal citation + disclaimer in `features/chat/sources/`, new `app/(app)/admin/legal/page.tsx` + `features/legal-admin/`, nav item when `role === "admin"` |

## 7. Pull requests

Each branches from `main`, passes the full CI list in `CLAUDE.md`, and updates `CLAUDE.md`/`README.md` for what
it changes.

1. **`docs/legal-corpus-design`**: this document; `kira-repositioning.md` non-goal reversed.
2. **`refactor/remove-comparison`**: delete `knowledge/comparison/`, `evaluation/knowledge/comparison.py`,
   `eval/comparison/`, `docs/document-comparison-agent-plan.md`, their tests, and
   `tests/integration/test_comparison_harness.py` from the CI step.
3. **`feat/chat-attachments`**: `conversation_id`, parse-only uploads, owner + conversation check, cleanup on
   conversation delete, composer attaches instead of picking from the library. The library stays readable until
   PR 7.
4. **`feat/legal-ingestion`**: `legal` column, HTML parser, ported legal parser, legal chunker, Qdrant payload.
   Run `make eval-docs` before and after: the existing PDF/DOCX path must not regress.
5. **`feat/legal-corpus`**: vbpl fetcher, `documents.fetch`, admin API, `promote` CLI, legal search filter,
   prompt and citations.
6. **`feat/admin-legal-ui`**: admin page, legal citation display, disclaimer.
7. **`refactor/remove-personal-library`**: Documents page, folders (drop table and column), list/move
   endpoints, `find_documents`; `documents/cli.py purge-user-library` deletes rows with `legal IS NULL AND
   conversation_id IS NULL` plus their MinIO and Qdrant data. It is run by hand after a backup, never in a
   migration.
8. **`feat/legal-golden-set`**: pilot documents imported, ~40 draft questions (lookup by Điều/Khoản, no
   answer, multi-document, follow-up) reviewed by the owner or a legal expert, replacing `eval/golden.json`;
   `evaluation/knowledge/` updated to score legal citations.

## 8. Acceptance

- Unit tests: URL normalisation, `initialDoc` and flight-row extraction from a saved page fixture, HTML parser,
  legal chunker on the Labour Code fixture (Điều 35 khoản 2 lands in one chunk with its path), Qdrant filter
  excludes `HHL`, attachment owner and conversation check, conversation delete removes attachment data.
- Architecture test still passes (no capability imports another, `assistant/` names no capability tool).
- On the pilot golden set: every answered question cites at least one correct provision, and every no-answer
  question returns the fixed not-found text.

## 9. Implementation notes

What changed against the plan above while building it:

- **Attachments use the existing `read_document` tool.** It already reads a parsed `DocumentModel` in order with
  a continuation cursor, so there is no `LLM_CONTEXT_TOKENS` setting and no per-turn reranking.
- **Attachments stay in scope for the whole conversation.** A new chat uploads before its conversation exists;
  the first turn that sends the file binds it (`DocumentRepository.bind_attachments`), and every later turn can
  read all of the conversation's attachments.
- **The personal library was removed together with the attachments (PR 3), not in a later PR.** Binding an
  unbound upload on the first turn is only safe when no library document can be mistaken for one.
  `purge-user-library` skips documents younger than a day, so uploads of a chat still being written are kept.
- **The two-PDF comparison was removed** (PR 2), at the owner's request.
- **VBHN is not preferred automatically.** Nothing on the page links a consolidated text to the documents it
  consolidates, so admins import the VBHN when they want it searched.
- **Only the structure parser was ported** from `pre-rebuild`; reference extraction and the number regex had no
  caller. The parser also recognises `Mục` headings, which the old one folded into the previous article.
- The fetch stage lives in `knowledge/documents/fetch.py` and `vbpl.py` (next to the other ingestion stages),
  the admin API in `knowledge/legal/`.

Pull requests as built (stacked, each on the previous branch): `docs/legal-corpus-design`,
`refactor/remove-comparison`, `feat/chat-attachments`, `feat/legal-ingestion`, `feat/legal-corpus`,
`feat/admin-legal-ui`, `feat/legal-golden-set`.

Not verified on the development machine (no Docker): the integration tests, the migrations against PostgreSQL,
a live vbpl.vn import and `make eval-docs`. The vbpl reader was checked against saved pages of documents 139264
and 3851.

